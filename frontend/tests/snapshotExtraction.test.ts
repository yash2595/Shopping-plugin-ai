import { test, describe } from 'node:test'
import assert from 'node:assert'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import { EventEmitter } from 'node:events'
import { extractStructuredOffers, extractOfferCandidates, readProductPricing, highlightObservedLink } from '../src/utils/offerExtractor.ts'

test('visible link preview outlines the observed product and never clicks arbitrary page controls', () => {
  const root = globalThis as any, original = { document: root.document, location: root.location, setTimeout: root.setTimeout }
  let scrolled = 0, clicked = 0, restore!: () => void
  const anchor = { href: 'https://www.amazon.in/dp/B09V3KXJPB?tag=tracking', style: { outline: '' }, getClientRects: () => [1],
    scrollIntoView: () => { scrolled++ }, click: () => { clicked++ }, setAttribute: () => {}, removeAttribute: () => {} }
  try {
    root.location = { origin: 'https://www.amazon.in', href: 'https://www.amazon.in/s?k=shoes' }
    root.document = { querySelectorAll: () => [anchor] }
    root.setTimeout = (callback: () => void) => { restore = callback; return 1 }
    assert.equal(highlightObservedLink('https://www.amazon.in/dp/B09V3KXJPB'), true)
    assert.equal(scrolled, 1); assert.equal(clicked, 0); assert.match(anchor.style.outline, /4px/)
    restore(); assert.equal(anchor.style.outline, '')
    assert.equal(highlightObservedLink('https://evil.test/dp/B09V3KXJPB'), false)
    assert.equal(highlightObservedLink('https://www.amazon.in/cart'), false)
  } finally { Object.assign(root, original) }
})

test('native permissions allow only foreground assistant audio and deny camera, unknown media and retailer frames', () => {
  const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8').replaceAll('\r\n', '\n')
  const start = source.indexOf('  // Speech needs audio only.')
  const end = source.indexOf('\n  createWindow()', start)
  assert.ok(start > 0 && end > start)
  const code = transformSync(source.slice(start, end), { loader: 'ts' }).code
  type Details = { mediaType?: string; mediaTypes?: string[]; isMainFrame: boolean; requestingUrl?: string }
  let check!: (contents: object | null, permission: string, origin: string, details: Details) => boolean
  let request!: (contents: object | null, permission: string, callback: (allowed: boolean) => void, details: Details) => void
  let focused = true
  const contents = { getURL: () => 'file:///app/index.html' }
  const window = { isFocused: () => focused, webContents: contents }
  new Function('session', 'mainWindow', code)({ defaultSession: {
    setPermissionCheckHandler: (handler: typeof check) => { check = handler },
    setPermissionRequestHandler: (handler: typeof request) => { request = handler },
  } }, window)
  const valid: Details = { mediaType: 'audio', mediaTypes: ['audio'], isMainFrame: true, requestingUrl: contents.getURL() }
  for (const scenario of ['audio', 'camera', 'mixed', 'unknown', 'missing', 'subframe', 'foreignUrl', 'missingUrl', 'retailer', 'nullContents', 'background', 'otherPermission']) {
    const details = { ...valid }
    let sender: object | null = contents, permission = 'media'
    focused = scenario !== 'background'
    if (scenario === 'camera') { details.mediaType = 'video'; details.mediaTypes = ['video'] }
    if (scenario === 'mixed') { details.mediaType = 'video'; details.mediaTypes = ['audio', 'video'] }
    if (scenario === 'unknown') { details.mediaType = 'unknown'; details.mediaTypes = [] }
    if (scenario === 'missing') { delete details.mediaType; delete details.mediaTypes }
    if (scenario === 'subframe') details.isMainFrame = false
    if (scenario === 'foreignUrl') details.requestingUrl = 'https://www.amazon.in/'
    if (scenario === 'missingUrl') delete details.requestingUrl
    if (scenario === 'retailer') sender = { getURL: contents.getURL }
    if (scenario === 'nullContents') sender = null
    if (scenario === 'otherPermission') permission = 'geolocation'
    assert.equal(check(sender, permission, 'file://', details), scenario === 'audio', scenario)
    let calls = 0
    request(sender, permission, (allowed) => { calls++; assert.equal(allowed, scenario === 'audio', scenario) }, details)
    assert.equal(calls, 1)
  }
})

test('native navigation refuses HTTP error documents and removes all completion listeners', async () => {
  const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8').replaceAll('\r\n', '\n')
  const start = source.indexOf('  return await new Promise<{ success: boolean; message: string }>((resolve) => {')
  const end = source.indexOf("\n}\n\nipcMain.handle('browser:conversation-navigation'", start)
  assert.ok(start > 0 && end > start)
  const code = transformSync('async function run(){' + source.slice(start, end) + '\n}', { loader: 'ts' }).code
  for (const status of [200, 403, 429, 503]) {
    const wc = Object.assign(new EventEmitter(), { loadURL: async () => { queueMicrotask(() => { wc.emit('did-navigate', {}, 'https://www.amazon.in/s?k=phone', status); wc.emit('did-finish-load') }) }, stop: () => {} })
    const outcome = await new Function('wc', 'data', 'destination', 'history', 'conversationNavigationCancels', code + ';return run()')(wc, { tabId: 'a' }, new URL('https://www.amazon.in/s?k=phone'), {}, new Map())
    assert.equal(outcome.success, status === 200)
    if (status !== 200) assert.match(outcome.message, new RegExp('HTTP ' + status))
    for (const event of ['did-navigate', 'did-finish-load', 'did-fail-load']) assert.equal(wc.listenerCount(event), 0)
  }
})

test('result reader accepts current Amazon anchor-wrapped headings', () => {
  const anchor = { getAttribute: () => '/dp/B09V3KXJPB?tracking=removed', getBoundingClientRect: () => ({ width: 100, height: 20 }) }
  const doc = { querySelectorAll: () => [{ closest: () => anchor }] } as unknown as Pick<Document, 'querySelectorAll'>
  assert.deepEqual(extractOfferCandidates(doc, 'https://www.amazon.in/s?k=phone'), ['https://www.amazon.in/dp/B09V3KXJPB'])
})

for (const scenario of ['related_only', 'main_after_related', 'wrong_offer_url', 'anonymous_multiple', 'conflicting_price', 'foreign_origin', 'matching_alias', 'graph', 'conflicting_stock']) {
  test(`PDP pricing is bound to the open product: ${scenario}`, () => {
    const url = 'https://www.amazon.in/dp/B09V3KXJPB'
    const main = { '@type': 'Product', url, offers: { price: '100.00', priceCurrency: 'INR', availability: 'https://schema.org/InStock' } }
    const related = { ...main, url: 'https://www.amazon.in/dp/B000000001', offers: { ...main.offers, price: '1.00' } }
    let data: unknown = related
    if (scenario === 'main_after_related') data = [related, main]
    if (scenario === 'wrong_offer_url') data = { ...main, offers: { ...main.offers, url: related.url } }
    if (scenario === 'anonymous_multiple') data = [{ ...main, url: undefined }, { ...related, url: undefined }]
    if (scenario === 'conflicting_price') data = [main, { ...main, offers: { ...main.offers, price: '200.00' } }]
    if (scenario === 'foreign_origin') data = { ...main, url: 'https://evil.test/dp/B09V3KXJPB' }
    if (scenario === 'matching_alias') data = { ...main, url: 'https://www.amazon.in/gp/product/B09V3KXJPB?ref=tracking' }
    if (scenario === 'graph') data = { '@graph': [related, main] }
    if (scenario === 'conflicting_stock') data = [main, { ...main, offers: { ...main.offers, availability: 'https://schema.org/OutOfStock' } }]
    const doc = { querySelector: () => null, querySelectorAll: () => [{ textContent: JSON.stringify(data) }] } as unknown as Pick<Document, 'querySelectorAll' | 'querySelector'>
    const read = readProductPricing(doc, url)
    if (['main_after_related', 'matching_alias', 'graph'].includes(scenario)) {
      assert.strictEqual(read.price, '100.00'); assert.strictEqual(read.currency, 'INR'); assert.strictEqual(read.in_stock, true)
    } else assert.deepStrictEqual(read, { price: null, currency: null, in_stock: null })
  })
}

test('detail candidates are bounded visible same-store product links, never account or foreign links', () => {
  const anchor = (href: string, visible = true) => ({ getAttribute: () => href, getBoundingClientRect: () => ({ width: visible ? 100 : 0, height: 20 }) })
  const doc = { querySelectorAll: () => [anchor('https://evil.test/dp/B09V3KXJPB'), anchor('/ap/signin'), anchor('/dp/B000000001', false),
    anchor('/dp/B000000002?ref=private'), anchor('/dp/B000000002#dup'), anchor('/dp/B000000003'), anchor('/dp/B000000004'), anchor('/dp/B000000005')] } as unknown as Pick<Document, 'querySelectorAll'>
  assert.deepStrictEqual(extractOfferCandidates(doc, 'https://www.amazon.in/s?k=phone'), ['https://www.amazon.in/dp/B000000002', 'https://www.amazon.in/dp/B000000003', 'https://www.amazon.in/dp/B000000004'])
  assert.deepStrictEqual(extractOfferCandidates(doc, 'https://www.amazon.in/ap/signin'), [])
  assert.deepStrictEqual(extractOfferCandidates(doc, 'https://evil.test/s'), [])
})

test('structured offers use observed identity and leave delivered costs unknown', () => {
  const product = { '@type': 'Product', brand: { name: 'Example' }, model: 'Phone', color: 'Black',
    offers: { '@type': 'Offer', price: '1999.00', priceCurrency: 'INR', seller: { name: 'Observed seller' }, itemCondition: 'https://schema.org/NewCondition',
      availability: 'https://schema.org/InStock', url: 'https://www.amazon.in/dp/B09V3KXJPB?tracking=secret' } }
  const doc = (value: unknown) => ({ querySelectorAll: () => [{ textContent: JSON.stringify(value) }] }) as unknown as Pick<Document, 'querySelectorAll'>
  const observed = extractStructuredOffers(doc({ '@type': 'ItemList', itemListElement: [{ '@type': 'ListItem', item: product }] }), 'https://www.amazon.in/s?k=phone')
  assert.strictEqual(observed.length, 1)
  assert.strictEqual(observed[0].url, 'https://www.amazon.in/dp/B09V3KXJPB')
  assert.strictEqual(observed[0].shipping, null)
  assert.strictEqual(observed[0].extra_tax_and_fees, null)
  const conditional = extractStructuredOffers(doc({ ...product, offers: { ...product.offers, description: '10% discount with eligible bank card; minimum spend applies' } }), 'https://www.amazon.in/s?k=phone')[0]
  assert.strictEqual(conditional.conditional_discount_note, '10% discount with eligible bank card; minimum spend applies')
  assert.strictEqual(conditional.price, '1999.00')
  assert.strictEqual(conditional.shipping, null)
  assert.deepStrictEqual({ ...(observed[0].identity as { attributes: object }).attributes }, { colour: 'Black' })
  for (const patch of [{ seller: null }, { itemCondition: null }, { url: 'https://evil.test/dp/B09V3KXJPB' }, { price: '1e3' }, { '@type': 'AggregateOffer' }]) {
    assert.strictEqual(extractStructuredOffers(doc({ ...product, offers: { ...product.offers, ...patch } }), 'https://www.amazon.in/s?k=phone').length, 0)
  }
  assert.strictEqual(extractStructuredOffers(doc(product), 'https://evil.test/').length, 0)
  assert.strictEqual(extractStructuredOffers(doc({ ...product, brand: undefined }), 'https://www.amazon.in/s?k=phone').length, 0)
  assert.strictEqual(extractStructuredOffers(doc([product, product]), 'https://www.amazon.in/s?k=phone').length, 1)
  const oversized = { ...product, additionalProperty: Array.from({ length: 21 }, (_, index) => ({ name: 'colour', value: index === 20 ? 'White' : 'Black' })) }
  assert.strictEqual(extractStructuredOffers(doc(oversized), 'https://www.amazon.in/s?k=phone').length, 0)
  // The same bounded parser handles Flipkart evidence without accepting Amazon URLs.
  assert.strictEqual(extractStructuredOffers(doc({ ...product, offers: { ...product.offers, url: 'https://www.flipkart.com/phone/p/itm123abc' } }), 'https://www.flipkart.com/search?q=phone').length, 1)
})
import {
  extractSnapshotFromDocument,
  rawCaptureFallback,
  buildReadDiagnostic,
  isSupportedProductAddress,
  type MinimalDocument,
} from '../src/utils/snapshotExtractor.ts'

describe('Browser Product Snapshot Extraction Unit Tests', () => {
  test('native offer capture checks trusted frame, foreground and document after executing the bounded parser', async () => {
    const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
    const start = source.indexOf("ipcMain.handle('browser:extract-offers'")
    const end = source.indexOf('// Safe Snapshot Extraction', start)
    const code = transformSync(source.slice(start, end), { loader: 'ts' }).code
    let handler: (event: string, tab: string) => Promise<{ success: boolean; offers?: Record<string, unknown>[] }>
    let focused = true, changed = false, reads = 0
    const versions = new Map([['a', 0]])
    const product = { '@type': 'Product', brand: 'Example', model: 'Phone', color: 'black', offers: { '@type': 'Offer', price: 100, priceCurrency: 'INR', seller: 'Seller', itemCondition: 'NewCondition', url: 'https://www.amazon.in/dp/B09V3KXJPB' } }
    const doc = { querySelectorAll: () => [{ textContent: JSON.stringify(product) }] }
    const wc = { id: 9, isDestroyed: () => false, getURL: () => 'https://www.amazon.in/s?k=phone', executeJavaScript: async (script: string) => {
      reads++; if (changed) versions.set('a', 1)
      return new Function('document', 'window', `return ${script}`)(doc, { location: { href: wc.getURL() } })
    } }
    new Function('ipcMain', 'assertTrustedUi', 'views', 'activeTabId', 'mainWindow', 'documentVersions', 'extractStructuredOffers', 'extractOfferCandidates', 'crypto', code)(
      { handle: (_name: string, fn: typeof handler) => { handler = fn } },
      (event: string) => { if (event !== 'trusted') throw new Error('Untrusted') }, new Map([['a', { webContents: wc }]]), 'a', { isFocused: () => focused }, versions, extractStructuredOffers, extractOfferCandidates, crypto)
    await assert.rejects(() => handler!('foreign', 'a'), /Untrusted/)
    focused = false
    assert.strictEqual((await handler!('trusted', 'a')).success, false)
    assert.strictEqual(reads, 0)
    focused = true
    const result = await handler!('trusted', 'a')
    assert.strictEqual(result.success, true)
    assert.strictEqual(result.offers?.length, 1)
    assert.ok(result.offers?.[0].offer_id)
    changed = true
    assert.strictEqual((await handler!('trusted', 'a')).success, false)
  })
  test('identified product read failures are distinct from general browser conversation', () => {
    assert.ok(isSupportedProductAddress('https://www.amazon.in/dp/B09V3KXJPB'))
    assert.ok(isSupportedProductAddress('https://www.flipkart.com/phone/p/itm123abc'))
    assert.ok(!isSupportedProductAddress('https://www.amazon.in/s?q=/dp/B09V3KXJPB'))
    assert.ok(!isSupportedProductAddress('https://attacker.test/dp/B09V3KXJPB'))
    assert.ok(!isSupportedProductAddress('https://user:secret@www.amazon.in/dp/B09V3KXJPB'))
  })
  test('local diagnostic reports exclude URLs, product identifiers, query secrets and page text', () => {
    const report = buildReadDiagnostic('https://www.amazon.in/dp/B09V3KXJPB?email=private@example.test&token=private-token', 'read_failed')
    assert.deepStrictEqual(JSON.parse(report), { report_version: 1, adapter_version: 'captured-dom-1', platform: 'electron_desktop', site: 'amazon_in', issue: 'read_failed' })
    for (const secret of ['B09V3KXJPB', 'private', 'email', 'token=', '/dp/', 'https://']) assert.ok(!report.includes(secret))
    assert.strictEqual(JSON.parse(buildReadDiagnostic('not an address', 'check_page')).site, 'unsupported')
  })
  test('native HTTP bridge rejects foreign origins/frames and never forwards retailer cookies', async () => {
    const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
    const start = source.indexOf("ipcMain.handle('backend:request'")
    const end = source.indexOf("ipcMain.handle('browser:extract-offers'", start)
    assert.ok(start > 0 && end > start)
    const code = transformSync(source.slice(start, end), { loader: 'ts' }).code
    let bridge: (event: unknown, data: unknown) => Promise<{ status: number; body: string }>
    const calls: { url: string; options: RequestInit }[] = []
    const nativeFetch = async (url: URL, options: RequestInit) => {
      calls.push({ url: String(url), options })
      return Response.json({ status: 'ok' })
    }
    new Function('ipcMain', 'assertTrustedUi', 'secureAuthToken', 'process', 'fetch', 'Buffer', code)(
      { handle: (_name: string, handler: typeof bridge) => { bridge = handler } },
      (event: string) => { if (event !== 'trusted') throw new Error('Untrusted frame') },
      'native-vault-token', { env: {} }, nativeFetch, Buffer,
    )
    const input = { url: 'http://localhost:8000/v1/ai/analysis', method: 'POST', headers: {}, body: '{}' }
    await assert.rejects(() => bridge!('foreign', input), /Untrusted frame/)
    assert.strictEqual((await bridge!('trusted', { ...input, url: 'https://attacker.test/v1/ai/analysis' })).status, 503)
    assert.strictEqual((await bridge!('trusted', { ...input, body: 'x'.repeat(262145) })).status, 503)
    assert.strictEqual(calls.length, 0)
    const result = await bridge!('trusted', { ...input, headers: { Cookie: 'retailer-session=private', Authorization: 'Bearer injected' } })
    assert.strictEqual(result.status, 200)
    assert.strictEqual(calls.length, 1)
    const headers = calls[0].options.headers as Record<string, string>
    assert.strictEqual(headers.Authorization, 'Bearer native-vault-token')
    assert.ok(!('Cookie' in headers))
    assert.strictEqual(calls[0].options.redirect, 'error')
    assert.strictEqual(calls[0].options.credentials, 'omit')
  })
  test('offline fallback displays fresh raw facts without inventing stock or a recommendation', () => {
    const time = '2026-10-28T10:00:00Z'
    const capture = { source_url: 'https://www.amazon.in/dp/B09V3KXJPB', reviews: [], product: {
      product_id: 'a', snapshot_id: 's', document_id: 'd', title: 'Observed phone', observed_at: time,
      price: null, currency: null, in_stock: null, selected_variant_id: null, variants: [], specs: { Battery: '5000 mAh' },
    } }
    const result = rawCaptureFallback(capture, Date.parse(time))
    assert.strictEqual(result.processing, 'local_capture_fallback')
    assert.strictEqual(result.shortlist.length, 0)
    assert.ok(result.answer.includes('has not been analyzed'))
    assert.ok(result.evidence.some((e) => e.value === '5000 mAh'))
    assert.ok(!result.evidence.some((e) => e.kind === 'stock' || e.kind === 'price'))
    assert.strictEqual(rawCaptureFallback(capture, Date.parse(time) + 121000).evidence.length, 0)
    assert.strictEqual(rawCaptureFallback({ ...capture, source_url: 'https://attacker.test/p' }, Date.parse(time)).evidence.length, 0)
  })
  test('packaged highlighting requires exact visible evidence and treats keys as data', () => {
    const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
    const raw = source.match(/return await view\.webContents\.executeJavaScript\(`([\s\S]*?)`, true\)/)
    assert.ok(raw)
    let scrolls = 0
    const row = { querySelectorAll: () => [{ textContent: 'Battery' }, { textContent: '5000 mAh' }],
      getClientRects: () => [1], scrollIntoView: () => { scrolls++ }, style: { outline: '' } }
    const document = { querySelectorAll: () => [row] }
    for (const [key, expected, success] of [
      ['Battery', '5000 mAh', true], ['Battery', '6000 mAh', false],
      ["Battery'); throw new Error('injected')", '5000 mAh', false],
    ] as const) {
      const args = { skill: 'highlight_spec', spec_key: key, expected_text: expected }
      const script = new Function('args', 'return `' + raw[1] + '`')(args)
      const result = new Function('document', 'setTimeout', 'return (' + script + ')')(document, (callback: () => void) => callback())
      assert.strictEqual(result.success, success)
    }
    assert.strictEqual(scrolls, 1)
  })
  test('packaged native extraction captures exact specs and reviews without inventing stock', () => {
    const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
    const raw = source.match(/const rawData = await targetView\.webContents\.executeJavaScript\(`([\s\S]*?)`, true\)/)
    assert.ok(raw)
    const script = new Function('readProductPricing', 'return `' + raw[1] + '`')(readProductPricing)
    let reviewText = 'Heats up during calls. Exact punctuation!'
    let ratingText = '1.0 out of 5'
    const document = {
      title: 'Synthetic phone',
      querySelector: () => null,
      querySelectorAll: (selector: string) => {
        if (selector.includes('techSpec_section')) return [{ querySelectorAll: () => [{ textContent: 'Battery' }, { textContent: '5000 mAh' }] }]
        if (selector.includes('data-hook="review"')) return [{ querySelector: (value: string) =>
          value.includes('review-body') ? { textContent: reviewText } : value.includes('review-star-rating') ? { textContent: ratingText } : null }]
        return []
      },
    }
    const result = new Function('document', 'window', 'return (' + script + ')')(document, {
      location: { href: 'https://www.amazon.in/dp/B09V3KXJPB', hostname: 'www.amazon.in', pathname: '/dp/B09V3KXJPB' },
    })
    assert.strictEqual(result.success, true)
    const privateAddress = new Function('document', 'window', 'return (' + script + ')')(document, {
      location: { href: 'https://www.amazon.in/dp/B09V3KXJPB?email=private@example.test&token=private-token#secret', hostname: 'www.amazon.in', pathname: '/dp/B09V3KXJPB' },
    })
    assert.strictEqual(privateAddress.snapshot.url, 'https://www.amazon.in/dp/B09V3KXJPB')
    assert.strictEqual(result.snapshot.availability, 'unknown')
    assert.strictEqual(result.snapshot.specs.Battery, '5000 mAh')
    assert.strictEqual(result.snapshot.reviews[0].text, reviewText)
    assert.strictEqual(result.snapshot.reviews[0].rating, 1)
    assert.strictEqual(result.snapshot.reviews[0].verified_purchase_observed, null)
    for (const malformed of ['4.5 stars', '10 stars']) {
      ratingText = malformed
      const rejected = new Function('document', 'window', 'return (' + script + ')')(document, {
        location: { href: 'https://www.amazon.in/dp/B09V3KXJPB', hostname: 'www.amazon.in', pathname: '/dp/B09V3KXJPB' },
      })
      assert.strictEqual(rejected.snapshot.reviews.length, 0)
    }
    ratingText = '1.0 out of 5'
    reviewText = '😀'.repeat(1001)
    const unicode = new Function('document', 'window', 'return (' + script + ')')(document, {
      location: { href: 'https://www.amazon.in/dp/B09V3KXJPB', hostname: 'www.amazon.in', pathname: '/dp/B09V3KXJPB' },
    })
    assert.strictEqual(Array.from(unicode.snapshot.reviews[0].text).length, 1000)
    for (const [offers, price, stock] of [
      [{ price: '1e3', priceCurrency: 'INR', availability: 'https://schema.org/InStock' }, '0.00', 'in_stock'],
      [{ price: '1,299.00', priceCurrency: 'INR', availability: 'https://schema.org/NotInStock' }, '1299.00', 'unknown'],
      [[{ price: '100', priceCurrency: 'INR' }, { price: '200', priceCurrency: 'INR' }], '0.00', 'unknown'],
    ] as const) {
      const structured = { ...document, querySelectorAll: (selector: string) => selector === 'script[type="application/ld+json"]'
        ? [{ textContent: JSON.stringify({ '@type': 'Product', offers }) }] : document.querySelectorAll(selector) }
      const observed = new Function('document', 'window', 'return (' + script + ')')(structured, {
        location: { href: 'https://www.amazon.in/dp/B09V3KXJPB', hostname: 'www.amazon.in', pathname: '/dp/B09V3KXJPB' },
      })
      assert.strictEqual(observed.snapshot.price, price)
      assert.strictEqual(observed.snapshot.availability, stock)
    }
  })
  test('Page 1: Amazon product page with JSON-LD and ASIN', () => {
    const amazonUrl = 'https://www.amazon.in/dp/B09V3KXJPB?ref=cm_sw_r_cp_ud_dp_test'
    const amazonDoc: MinimalDocument = {
      title: 'Sony WH-1000XM5 Wireless Noise Cancelling Headphones - Amazon.in',
      querySelectorAll: (selector: string) => {
        if (selector === 'script[type="application/ld+json"]') {
          return [
            {
              textContent: JSON.stringify({
                '@context': 'https://schema.org/',
                '@type': 'Product',
                name: 'Sony WH-1000XM5',
                offers: {
                  '@type': 'Offer',
                  price: 26990.0,
                  priceCurrency: 'INR',
                  availability: 'https://schema.org/InStock',
                },
              }),
            },
          ]
        }
        return []
      },
      querySelector: () => null,
    }

    const result = extractSnapshotFromDocument(amazonDoc, amazonUrl, '2026-10-22T14:00:00.000Z')
    assert.strictEqual(result.success, true)
    assert.ok(result.snapshot)
    assert.strictEqual(result.snapshot?.retailer, 'amazon_in')
    assert.strictEqual(result.snapshot?.retailer_product_id, 'B09V3KXJPB')
    assert.strictEqual(result.snapshot?.price, '26990')
    assert.strictEqual(result.snapshot?.currency, 'INR')
    assert.strictEqual(result.snapshot?.availability, 'in_stock')
    assert.strictEqual(result.snapshot?.captured_at, '2026-10-22T14:00:00.000Z')
  })

  test('Page 2: Flipkart product page with itm ID and OpenGraph meta fallback', () => {
    const flipkartUrl = 'https://www.flipkart.com/apple-iphone-15-black-128-gb/p/itm6ac6485515ae4?pid=MOBGTAGPTB3VS24W'
    const flipkartDoc: MinimalDocument = {
      title: 'Apple iPhone 15 (Black, 128 GB) Price in India - Flipkart',
      querySelectorAll: () => [],
      querySelector: (selector: string) => {
        if (selector.includes('product:price:amount') || selector.includes('og:price:amount')) {
          return {
            getAttribute: () => '69999.00',
          }
        }
        if (selector.includes('product:price:currency') || selector.includes('og:price:currency')) {
          return {
            getAttribute: () => 'INR',
          }
        }
        return null
      },
    }

    const result = extractSnapshotFromDocument(flipkartDoc, flipkartUrl, '2026-10-22T14:05:00.000Z')
    assert.strictEqual(result.success, true)
    assert.ok(result.snapshot)
    assert.strictEqual(result.snapshot?.retailer, 'flipkart')
    assert.strictEqual(result.snapshot?.retailer_product_id, 'itm6ac6485515ae4')
    assert.strictEqual(result.snapshot?.price, '69999.00')
    assert.strictEqual(result.snapshot?.currency, 'INR')
    assert.strictEqual(result.snapshot?.availability, 'in_stock')
  })

  test('Page 3: Non-product page (Google Search / News) safely handled', () => {
    const googleUrl = 'https://www.google.com/search?q=weather+today'
    const googleDoc: MinimalDocument = {
      title: 'weather today - Google Search',
      querySelectorAll: () => [],
      querySelector: () => null,
    }

    const result = extractSnapshotFromDocument(googleDoc, googleUrl, '2026-10-22T14:10:00.000Z')
    assert.strictEqual(result.success, true)
    assert.ok(result.snapshot)
    assert.strictEqual(result.snapshot?.retailer, 'unknown')
    assert.strictEqual(result.snapshot?.title, 'weather today - Google Search')
    assert.strictEqual(result.snapshot?.price, '0.00')
    assert.strictEqual(result.snapshot?.availability, 'in_stock')
  })

  test('Page with malformed JSON-LD recovers gracefully and does not throw', () => {
    const badDoc: MinimalDocument = {
      title: 'Corrupted Page',
      querySelectorAll: (selector: string) => {
        if (selector === 'script[type="application/ld+json"]') {
          return [
            { textContent: '{{{ INVALID JSON HERE }}}' },
            {
              textContent: JSON.stringify({
                '@type': 'Product',
                offers: { price: 1499, priceCurrency: 'USD' },
              }),
            },
          ]
        }
        return []
      },
      querySelector: () => null,
    }

    const result = extractSnapshotFromDocument(badDoc, 'https://example.com/product/123')
    assert.strictEqual(result.success, true)
    assert.strictEqual(result.snapshot?.price, '1499')
    assert.strictEqual(result.snapshot?.currency, 'USD')
  })
})
