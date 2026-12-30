import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { parsePageActionCommand, routeSkill, isHealthEscape } from '../src/skills/saarthiSkills.ts'
import {
  executePageAction, analyzeReviewsLocally, dedupeReviews,
  MAX_REVIEWS_CAPTURED, MAX_LOAD_MORE_CLICKS, type PageActionHost,
} from '../src/services/pageActionExecutor.ts'
import {
  readPageStateInPage, scrollToReviewsInPage, captureReviewsInPage, clickLoadMoreReviewsInPage,
  type PageActionKind,
} from '../src/utils/pageActions.ts'
import { extractOfferCandidates, retailerProfile } from '../src/utils/offerExtractor.ts'
import { NavigationOrchestrator, type NavigationContext } from '../src/services/navigationOrchestrator.ts'
import { createExtensionController } from '../extension/worker.ts'
import { parseFixture, withFixture, type MiniWindow } from './fixtures/miniDom.ts'

const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8')
const SEARCH_URL = 'https://www.amazon.in/s?k=headphones'
const PRODUCT_URL = 'https://www.amazon.in/Fixture-Headphones-One/dp/B0FIXTURE1'

test('parser: Hinglish referential commands pehchane jaate hain, negation/cart nahi', () => {
  assert.deepEqual(parsePageActionCommand('pehla product open kar'), { kind: 'open_offer', index: 1 })
  assert.deepEqual(parsePageActionCommand('dusra wala'), { kind: 'open_offer', index: 2, bare: true })
  assert.deepEqual(parsePageActionCommand('teesra result kholo'), { kind: 'open_offer', index: 3 })
  assert.deepEqual(parsePageActionCommand('open the second product'), { kind: 'open_offer', index: 2 })
  assert.deepEqual(parsePageActionCommand('reviews par le chalo'), { kind: 'scroll_to_reviews' })
  assert.deepEqual(parsePageActionCommand('reviews dikhao'), { kind: 'scroll_to_reviews' })
  assert.deepEqual(parsePageActionCommand('reviews analyze karke batao, lena chahiye ya nahi'), { kind: 'analyze_reviews' })
  assert.deepEqual(parsePageActionCommand('lena chahiye ya nahi'), { kind: 'analyze_reviews' })
  assert.deepEqual(parsePageActionCommand('upar scroll karo'), { kind: 'scroll_up' })
  assert.deepEqual(parsePageActionCommand('wapas upar'), { kind: 'scroll_up' })
  assert.deepEqual(parsePageActionCommand('aur neeche'), { kind: 'scroll_down' })
  assert.equal(parsePageActionCommand('pehla product mat kholo'), null)
  assert.equal(parsePageActionCommand('cart me daal do'), null)
  // Market options wala purana flow page action me nahi ghusta.
  assert.equal(parsePageActionCommand('open option 2'), null)
  assert.equal(parsePageActionCommand('filter 1 star reviews'), null)
})

test('router trap fix: active email me emergency/health phansta nahi, email detail email me rehti hai', () => {
  assert.equal(routeSkill('seene me dard hai', 'email'), 'health')
  assert.equal(routeSkill('mujhe daant me dard hai, nearby doctor suggest karo', 'email'), 'health')
  assert.equal(isHealthEscape('doctor appointment ki wajah se kal chhutti chahiye'), false)
  assert.equal(routeSkill('doctor appointment ki wajah se kal chhutti chahiye', 'email'), 'email')
  assert.equal(routeSkill('hr@example.com', 'email'), 'email')
  assert.equal(routeSkill('pehla product open kar', 'email'), 'page')
  // Doctor options me bare "pehla wala" choice hai, product open nahi.
  assert.equal(routeSkill('pehla wala', 'health'), 'health')
  assert.equal(routeSkill('pehla product open kar', 'health'), 'page')
  assert.equal(routeSkill('dusra wala'), 'page')
  assert.equal(routeSkill('reviews analyze karo'), 'page')
})

/** Fixture pages par chalne wala host: search -> product -> reviews. */
function fixtureHost() {
  const pages: Record<string, MiniWindow> = {
    [SEARCH_URL]: parseFixture(fixture('search-results.html'), SEARCH_URL),
    [PRODUCT_URL]: parseFixture(fixture('product-reviews.html'), PRODUCT_URL),
  }
  let currentUrl = SEARCH_URL
  let documentSerial = 0
  const host: PageActionHost = {
    available: true,
    observe: async () => ({
      tabId: 'tab-1', url: currentUrl,
      target: { document_id: `document-${documentSerial}` },
    }),
    openResult: async (index) => {
      const links = withFixture(pages[currentUrl], () =>
        extractOfferCandidates(pages[currentUrl].document as unknown as Document, currentUrl, retailerProfile(currentUrl)))
      const destination = links[index - 1]
      if (!destination || !pages[destination]) return { success: false, message: 'Result unavailable.' }
      currentUrl = destination
      documentSerial++
      return { success: true, message: 'Result khul gaya.' }
    },
    scroll: async (direction) => {
      const page = pages[currentUrl]
      const before = page.scrollY
      page.scrollY = Math.max(0, page.scrollY + (direction === 'down' ? 600 : -600))
      return { success: page.scrollY !== before, message: 'scroll' }
    },
    pageAction: async (kind: PageActionKind) => {
      const page = pages[currentUrl]
      return withFixture(page, () => {
        if (kind === 'page_state') return { success: true, state: readPageStateInPage() }
        if (kind === 'scroll_to_reviews') {
          const result = scrollToReviewsInPage()
          return { success: true, found: result.found, label: result.label, state: readPageStateInPage() }
        }
        if (kind === 'capture_reviews') {
          const result = captureReviewsInPage(MAX_REVIEWS_CAPTURED)
          return { success: true, reviews: result.reviews, total_cards: result.total_cards }
        }
        const result = clickLoadMoreReviewsInPage()
        return { success: true, clicked: result.clicked, label: result.label, href: result.href }
      })
    },
    captureProductTitle: async () => pages[currentUrl].document.title,
    wait: async () => {},
  }
  return { host, pages, url: () => currentUrl }
}

test('fixture flow: results se pehla open, reviews scroll, capture, analyze, suggestion card', async () => {
  const { host, url } = fixtureHost()
  const emitted: string[] = []
  const emit = (entry: { phase: string }) => emitted.push(entry.phase)

  const opened = await executePageAction({ kind: 'open_offer', index: 1 }, 'pehla product open kar', host, emit, { analysisConsent: true })
  assert.equal(opened.ok, true)
  assert.equal(url(), PRODUCT_URL)
  assert.match(opened.reply, /Ho gaya, pehla product khul gaya/)
  assert.deepEqual(opened.ledger.map((entry) => entry.phase), ['heard', 'understood', 'doing', 'verified'])

  const scrolled = await executePageAction({ kind: 'scroll_to_reviews' }, 'reviews par le chalo', host, emit, { analysisConsent: true })
  assert.equal(scrolled.ok, true)
  assert.match(scrolled.reply, /reviews par aa gaye/)
  assert.match(scrolled.reply, /6 review cards/)

  const analyzed = await executePageAction({ kind: 'analyze_reviews' }, 'reviews analyze karke batao, lena chahiye ya nahi', host, emit, { analysisConsent: true })
  assert.equal(analyzed.ok, true)
  assert.ok(analyzed.card)
  const card = analyzed.card!
  // Exact fixture numbers: 10 cards, 8 unique, 2 duplicate, 1 load-more click.
  assert.equal(card.sampleSize, 8)
  assert.equal(card.totalCardsSeen, 10)
  assert.equal(card.duplicatesRemoved, 2)
  assert.equal(card.loadMoreClicks, 1)
  assert.deepEqual(card.distribution, { 1: 1, 2: 1, 3: 1, 4: 2, 5: 3 })
  assert.equal(card.average, 3.6)
  assert.equal(card.positive, 5)
  assert.equal(card.negative, 2)
  assert.equal(card.suggestion.verdict, 'soch_ke')
  assert.match(card.boundNote, /saare reviews nahi/)
  assert.ok(card.praise.some((row) => row.theme === 'battery' && row.count === 2))
  assert.ok(card.complaints.some((row) => row.theme === 'battery' && row.count === 1))
  // Ledger me capture count aur seema dono dikhte hain.
  const ledgerText = analyzed.ledger.map((entry) => entry.message).join('\n')
  assert.match(ledgerText, /duplicate hata ke 8 reviews mile/)
  assert.match(ledgerText, /Seema 30 reviews tak hai/)
  assert.equal(analyzed.ledger[0].phase, 'heard')
  assert.equal(analyzed.ledger.at(-1)?.phase, 'verified')
})

test('fixture flow: dusra wala dusra hi kholta hai, seema se bahar ordinal imaandaari se fail', async () => {
  const { host, url } = fixtureHost()
  // Dusra product fixture page host me nahi hai, isliye open verify fail hoga —
  // nakli success nahi. Pehle ordinal bound check karo.
  const fourth = await executePageAction({ kind: 'open_offer', index: 4 }, 'chautha product open kar', host, () => {}, { analysisConsent: true })
  assert.equal(fourth.ok, false)
  assert.match(fourth.reply, /sirf pehle 3 verified results/)
  assert.equal(url(), SEARCH_URL)

  const second = await executePageAction({ kind: 'open_offer', index: 2 }, 'dusra wala', host, () => {}, { analysisConsent: true })
  assert.equal(second.ok, false)
  assert.match(second.reply, /nahi ho paya|confirm nahi/)
})

test('analyze bina consent aur galat page par imaandaari se rukta hai', async () => {
  const { host } = fixtureHost()
  const noConsent = await executePageAction({ kind: 'analyze_reviews' }, 'reviews analyze karo', host, () => {}, { analysisConsent: false })
  assert.equal(noConsent.ok, false)
  assert.match(noConsent.reply, /Shopping analysis ki izaazat/)

  const wrongPage = await executePageAction({ kind: 'analyze_reviews' }, 'reviews analyze karo', host, () => {}, { analysisConsent: true })
  assert.equal(wrongPage.ok, false)
  assert.match(wrongPage.reply, /product page par nahi ho/)

  const unavailable = await executePageAction({ kind: 'scroll_down' }, 'neeche scroll karo',
    { ...host, available: false }, () => {}, { analysisConsent: true })
  assert.equal(unavailable.ok, false)
  assert.match(unavailable.reply, /desktop app ya Chrome extension/)
})

test('scroll up/down verify hota hai, edge par nakli success nahi', async () => {
  const { host } = fixtureHost()
  const upAtTop = await executePageAction({ kind: 'scroll_up' }, 'upar scroll karo', host, () => {}, { analysisConsent: true })
  assert.equal(upAtTop.ok, false)
  assert.match(upAtTop.reply, /sabse upar/)
  const down = await executePageAction({ kind: 'scroll_down' }, 'neeche scroll karo', host, () => {}, { analysisConsent: true })
  assert.equal(down.ok, true)
  assert.match(down.reply, /scroll position 600px/)
  const up = await executePageAction({ kind: 'scroll_up' }, 'wapas upar', host, () => {}, { analysisConsent: true })
  assert.equal(up.ok, true)
})

test('Flipkart fixture capture profile: ._27M-vq cards se reviews', () => {
  const page = parseFixture(fixture('flipkart-product.html'), 'https://www.flipkart.com/fixture-watch/p/itmfixture1')
  const captured = withFixture(page, () => captureReviewsInPage(30))
  assert.equal(captured.total_cards, 3)
  assert.equal(captured.reviews.length, 3)
  assert.deepEqual(captured.reviews.map((review) => review.rating), [5, 4, 5])
  const state = withFixture(page, () => readPageStateInPage())
  assert.equal(state.review_cards, 3)
  assert.equal(state.has_reviews_section, true)
})

test('local grounded summary: kam data par pakka suggestion nahi, theme invent nahi', () => {
  const few = analyzeReviewsLocally(
    [{ review_id: 'review-0', text: 'Battery badhiya hai', rating: 5, verified_purchase_observed: null }],
    { productTitle: 'X', sourceUrl: PRODUCT_URL, totalCardsSeen: 1, duplicatesRemoved: 0, loadMoreClicks: 0 },
  )
  assert.equal(few.suggestion.verdict, 'data_kam')
  assert.equal(few.praise.length, 1)
  assert.equal(few.complaints.length, 0)

  const bad = analyzeReviewsLocally(
    [1, 1, 2, 2, 5].map((rating, index) => ({
      review_id: `review-${index}`, text: `Sound kharab hai ${index}`, rating, verified_purchase_observed: null,
    })),
    { productTitle: 'X', sourceUrl: PRODUCT_URL, totalCardsSeen: 5, duplicatesRemoved: 0, loadMoreClicks: 0 },
  )
  assert.equal(bad.suggestion.verdict, 'mat_lo')
  assert.ok(bad.complaints.some((row) => row.theme === 'sound' && row.count === 4))
  assert.ok(!bad.praise.some((row) => row.theme === 'camera'))

  const deduped = dedupeReviews([
    { review_id: 'a', text: 'Same  text', rating: 5, verified_purchase_observed: null },
    { review_id: 'b', text: 'same text', rating: 5, verified_purchase_observed: null },
    { review_id: 'c', text: 'same text', rating: 4, verified_purchase_observed: null },
  ])
  assert.equal(deduped.unique.length, 2)
  assert.equal(deduped.duplicates, 1)
  assert.equal(MAX_REVIEWS_CAPTURED, 30)
  assert.equal(MAX_LOAD_MORE_CLICKS, 2)
})

test('Maps confirmation redirect-tolerant hai, baaki navigation exact-match hi hai', async () => {
  const run = async (destination: string, landed: string) => {
    let context: NavigationContext = {
      tabId: 'a', url: 'https://www.google.com/',
      target: { tab_id: 7, document_id: 'd0', active: true, window_focused: true },
    }
    const runner = new NavigationOrchestrator()
    return runner.start([{ kind: 'navigate', url: destination }], {
      observe: async () => structuredClone(context),
      execute: async () => {
        context = { ...context, url: landed, target: { ...context.target, document_id: 'd1' } }
        return { success: true, message: 'loaded' }
      },
      stop: () => {}, changed: () => {},
    })
  }
  const maps = await run(
    'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent('dentist near Rohini'),
    'https://www.google.com/maps/search/dentist+near+Rohini/@28.7,77.1,14z',
  )
  assert.equal(maps.status, 'completed')
  const mapsPlace = await run(
    'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent('dentist near Rohini'),
    'https://www.google.com/maps/place/Some+Dental+Clinic/@28.7,77.1,17z',
  )
  assert.equal(mapsPlace.status, 'completed')
  const otherRedirect = await run('https://www.amazon.in/s?k=watch', 'https://www.amazon.in/s?k=phone')
  assert.notEqual(otherRedirect.status, 'completed')
  const mapsEscape = await run(
    'https://www.google.com/maps/search/?api=1&query=dentist',
    'https://evil.example/maps/search/dentist',
  )
  assert.notEqual(mapsEscape.status, 'completed')
})

test('extension worker: pageAction consent/document guard aur Maps redirect', async () => {
  const state = { url: PRODUCT_URL, document: 'd0', scripts: 0, updates: 0 }
  const values: Record<string, unknown> = {}
  const api = {
    storage: { session: {
      setAccessLevel: async () => {},
      get: async (key: string) => ({ [key]: structuredClone(values[key]) }),
      set: async (data: object) => { Object.assign(values, structuredClone(data)) },
      remove: async (key: string) => { delete values[key] },
    } },
    tabs: {
      query: async () => [{ id: 7, url: state.url, active: true, windowId: 1 }],
      get: async () => ({ id: 7, windowId: 1, status: 'complete' }),
      update: async (_id: number, data: { url?: string }) => {
        state.updates++
        // Maps redirect simulate karo.
        state.url = data.url?.includes('/maps/search/')
          ? 'https://www.google.com/maps/search/dentist+near+Rohini/@28.7,77.1,14z'
          : data.url || state.url
        state.document = 'd1'
      },
    },
    windows: { get: async () => ({ focused: true }) },
    webNavigation: { getFrame: async () => ({ documentId: state.document }) },
    scripting: { executeScript: async (data: { target: { documentIds: string[] } }) => {
      state.scripts++
      return [{ frameId: 0, documentId: data.target.documentIds[0], result: { reviews: [], total_cards: 0, found: true, label: 'reviews', clicked: false } }]
    } },
  } as unknown as typeof chrome
  const worker = createExtensionController(api)
  const request = { kind: 'capture_reviews', tabId: '7', expectedUrl: PRODUCT_URL, expectedDocumentId: 'document-d0' }
  await assert.rejects(worker.handle('pageAction', request), /Shopping analysis ki izaazat/)
  await worker.handle('consent', true)
  await assert.rejects(worker.handle('pageAction', { ...request, expectedDocumentId: 'document-old' }), /Page badal gaya/)
  assert.equal(state.scripts, 0)
  const captured = await worker.handle('pageAction', request) as { success: boolean }
  assert.equal(captured.success, true)
  // Agent cursor (1) + asal page action (1); consent se pehle 0 hi raha.
  assert.equal(state.scripts, 2)

  state.url = 'https://www.google.com/'
  state.document = 'd0'
  const maps = await worker.handle('navigation', {
    kind: 'navigate', tabId: '7', expectedUrl: 'https://www.google.com/', expectedDocumentId: 'document-d0',
    executionId: 'maps-1', url: 'https://www.google.com/maps/search/?api=1&query=' + encodeURIComponent('dentist near Rohini'),
  }) as { success: boolean; message: string }
  assert.equal(maps.success, true, maps.message)
})

test('demo blockers: text composer, card persist, avatar extension path (source checks)', () => {
  const panel = readFileSync(new URL('../src/components/saarthi/SaarthiPanel.tsx', import.meta.url), 'utf8')
  assert.match(panel, /aria-label="Vaani ko type karke bolo"/)
  assert.match(panel, /submitTyped/)
  assert.match(panel, /aria-label="Reviews ki salah"/)
  assert.match(panel, /Card band karo/)
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  assert.match(app, /setReviewCard\(outcome\.card\)/)
  // URL change par analysis clear hota hai, review card nahi.
  const urlChange = app.slice(app.indexOf('onPageUrlChange'), app.indexOf('onPageTitleChange'))
  assert.doesNotMatch(urlChange, /setReviewCard\(null\)/)
  assert.doesNotMatch(urlChange, /setEmailCard\(null\)/)
  assert.doesNotMatch(urlChange, /setHealthCard\(null\)/)
  const avatar = readFileSync(new URL('../src/components/saarthi/SaarthiAvatar.tsx', import.meta.url), 'utf8')
  assert.match(avatar, /chrome-extension:' \? '\.\.\/avatar\/'/)
  assert.doesNotMatch(avatar, /\w+: '\.\/avatar\//)
})
