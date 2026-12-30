import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { ShoppingApiClient, ApiError, AuthError, type TokenProvider } from '../src/services/apiClient.ts'
import {
  BUYER_GUIDE_LOCAL_FALLBACK_LABEL, BUYER_GUIDE_SERVER_LABEL,
  buildBuyerGuide, buyerGuideRequestPayload, normalizeServerBuyerGuide,
  type BuyerGuideOffer,
} from '../src/utils/buyerGuide.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')
const repoFile = (rel: string) => readFileSync(new URL(`../../${rel}`, import.meta.url), 'utf8')

const offer = (patch: Partial<BuyerGuideOffer> = {}): BuyerGuideOffer => ({
  title: 'Headphone A', price: 4499, currency: 'INR', rating: 4.3,
  ratingCount: 1200, sourceUrl: 'https://www.amazon.in/dp/B012345678',
  storeLabel: 'amazon', evidence: ['battery acchi hai'],
  observedAt: '2026-12-30T10:00:00Z', ...patch,
})

const serverGuide = {
  questions: ['Budget kitna rakhein?'],
  top_picks: [{
    title: 'Headphone A', price: 4499, rating: 4.3,
    source_url: 'https://www.amazon.in/dp/B012345678',
    reasons: ['budget ke andar hai (₹4,499)'],
  }],
  all_options: [{
    title: 'Headphone A', price: 4499, rating: 4.3,
    source_url: 'https://www.amazon.in/dp/B012345678',
    reasons: ['budget ke andar hai (₹4,499)'],
  }],
  tradeoffs: 'Sasta wala budget bachata hai.',
  honest_note: 'Keemat badal sakti hai.',
  checkout: 'Checkout par rukunga, pakki haan bina kharid kabhi nahi.',
  screened_out: 2,
}

const provider = (token: string | null): TokenProvider => ({
  get: async () => token,
  set: async () => { throw new Error('naya account kabhi nahi') },
  clear: async () => {},
})

test('buyer-guide payload: backend contract bilkul waisa, hadd aur http jaanch ke saath', () => {
  const payload = buyerGuideRequestPayload(
    { category: 'headphones', budgetMax: 5000, useCase: 'roz ka istemal' },
    [offer(), offer({
      title: 'Bina link wala', price: 3000, rating: 9,
      sourceUrl: 'javascript:alert(1)', storeLabel: null, evidence: [],
      observedAt: null, currency: 'USD',
    }), offer({ title: 'Bina keemat', price: 0 })],
    { notInterested: ['Purana'], moreLikeThis: ['Headphone A'] },
  )
  assert.deepEqual(payload.need, {
    category: 'headphones', budget_max: 5000, use_case: 'roz ka istemal',
  })
  assert.equal(payload.offers.length, 2)
  assert.deepEqual(payload.offers[0], {
    title: 'Headphone A', price: 4499, rating: 4.3,
    source_url: 'https://www.amazon.in/dp/B012345678',
    trust_note: 'battery acchi hai',
    price_note: 'dukaan: amazon; keemat check ki thi: 2026-12-30T10:00:00Z',
  })
  // javascript: link server tak jata hi nahi, hadd se bahar rating null.
  assert.equal(payload.offers[1].source_url, null)
  assert.equal(payload.offers[1].rating, null)
  assert.equal(payload.offers[1].price_note, 'keemat USD me hai')
  assert.deepEqual(payload.feedback, {
    not_interested: ['Purana'], more_like_this: ['Headphone A'],
  })
  // Budget pakka na ho to guess nahi: null jata hai, server sawaal poochhega.
  assert.equal(buyerGuideRequestPayload({ budgetMax: -5 }, []).need.budget_max, null)
  assert.equal(buyerGuideRequestPayload({}, []).need.category, null)
})

test('server jawab normalize: source server, screened_out, dukaan saboot wapas juda', () => {
  const guide = normalizeServerBuyerGuide(serverGuide, [offer()], 1)
  assert.ok(guide)
  assert.equal(guide.source, 'server')
  assert.equal(guide.screenedOut, 2)
  assert.equal(guide.skippedWithoutEvidence, 1)
  assert.equal(guide.checkoutNote, serverGuide.checkout)
  assert.equal(guide.honestNote, serverGuide.honest_note)
  assert.equal(guide.topPicks[0].storeLabel, 'amazon')
  assert.equal(guide.topPicks[0].ratingCount, 1200)
  assert.deepEqual(guide.topPicks[0].reasons, ['budget ke andar hai (₹4,499)'])
})

test('server jawab bigda ho to null — aadhi guide server bolkar nahi chalegi', () => {
  assert.equal(normalizeServerBuyerGuide(null), null)
  assert.equal(normalizeServerBuyerGuide({ questions: [] }), null)
  assert.equal(normalizeServerBuyerGuide({
    ...serverGuide,
    top_picks: [{ title: 'X', price: 0, rating: null, source_url: null, reasons: [] }],
  }), null)
  // Khatarnak link pick se hat jata hai, guide imaandaar rehti hai.
  const guide = normalizeServerBuyerGuide({
    ...serverGuide,
    top_picks: [{ ...serverGuide.top_picks[0], source_url: 'javascript:alert(1)' }],
    all_options: [{ ...serverGuide.all_options[0], source_url: 'javascript:alert(1)' }],
  })
  assert.equal(guide?.topPicks[0].sourceUrl, null)
})

test('apiClient fetchBuyerGuide: POST /v1/buyer-guide, Bearer, exact body', async () => {
  const calls: Array<{ url: string; method?: string; auth?: string; body: unknown }> = []
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider('test-token'),
    customFetch: async (input, init) => {
      calls.push({
        url: String(input),
        method: init?.method,
        auth: (init?.headers as Record<string, string>)?.Authorization,
        body: JSON.parse(String(init?.body)),
      })
      return Response.json(serverGuide)
    },
  })
  const guide = await client.fetchBuyerGuide(
    { category: 'headphones', budgetMax: 5000, useCase: 'roz' },
    [offer()],
    { notInterested: [], moreLikeThis: ['Headphone A'] },
  )
  assert.equal(calls.length, 1)
  assert.equal(calls[0].url, 'http://backend.test/v1/buyer-guide')
  assert.equal(calls[0].method, 'POST')
  assert.equal(calls[0].auth, 'Bearer test-token')
  assert.deepEqual(Object.keys(calls[0].body as object).sort(), ['feedback', 'need', 'offers'])
  assert.equal(guide.source, 'server')
  assert.equal(guide.screenedOut, 2)
})

test('server na mile / jawab bigda / pehchan na ho: error, nakli guide nahi', async () => {
  const down = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider('test-token'),
    customFetch: async () => { throw new Error('network down') },
  })
  await assert.rejects(() => down.fetchBuyerGuide({}, [offer()]))

  const garbled = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider('test-token'),
    customFetch: async () => Response.json({ kuch: 'aur' }),
  })
  await assert.rejects(
    () => garbled.fetchBuyerGuide({}, [offer()]),
    (err: unknown) => err instanceof ApiError && err.statusCode === 502,
  )

  let calls = 0
  const noAuth = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider(null),
    allowAnonymousRegistration: false,
    customFetch: async () => { calls++; return Response.json(serverGuide) },
  })
  await assert.rejects(() => noAuth.fetchBuyerGuide({}, [offer()]), AuthError)
  assert.equal(calls, 0)
})

test('local fallback imaandaar label ke saath, panel server pehle mangta hai', () => {
  const local = buildBuyerGuide({ category: 'headphones', budgetMax: 5000 }, [offer()])
  assert.equal(local.source, 'local')
  assert.equal(local.screenedOut, 0)
  assert.match(BUYER_GUIDE_LOCAL_FALLBACK_LABEL, /local hisaab hai/)
  assert.match(BUYER_GUIDE_LOCAL_FALLBACK_LABEL, /server wali guide nahi hai/)
  assert.match(BUYER_GUIDE_SERVER_LABEL, /server \(Vaani backend\)/)
  const panel = src('src/components/saarthi/BuyerGuidePanel.tsx')
  assert.match(panel, /fetchBuyerGuide/)
  assert.match(panel, /BUYER_GUIDE_LOCAL_FALLBACK_LABEL/)
  assert.match(panel, /BUYER_GUIDE_SERVER_LABEL/)
  assert.match(panel, /screenedOut/)
})

test('Dockerfile: pip install constraints.txt se bandha hai', () => {
  const dockerfile = repoFile('Dockerfile')
  assert.match(dockerfile, /^COPY constraints\.txt /m)
  assert.match(dockerfile, /pip install -c constraints\.txt \/srv\/backend/)
})
