import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildToolContextCapture } from '../src/services/toolContextCapture.ts'
import { ShoppingApiClient } from '../src/services/apiClient.ts'

const product = (title: string, url: string, reviews: Array<{ rating: number; text: string }>) => ({
  source_url: url,
  reviews: reviews.map((review, index) => ({ review_id: `r-${index}`, ...review })),
  product: {
    product_id: title, snapshot_id: 'snap', document_id: 'doc', title,
    observed_at: '2026-12-21T10:00:00Z', price: '1499', currency: 'INR',
    in_stock: true, selected_variant_id: null, variants: [], specs: {},
  },
}) as never

test('capture builder: offers/reviews asal capture se, duplicate hate, selected sahi', () => {
  const capture = buildToolContextCapture({
    goal: '10 hazaar ke andar ghadi',
    route: 'shopping',
    currentUrl: 'https://www.flipkart.com/watch-two/p/itm222?pid=abc',
    listings: [
      { title: 'Watch One', url: 'https://www.flipkart.com/watch-one/p/itm111', price: '1999', currency: 'INR', observed_at: '2026-12-21T10:00:00Z' },
      { title: 'Watch One', url: 'https://www.flipkart.com/watch-one/p/itm111', price: '1999', currency: 'INR', observed_at: '2026-12-21T10:00:00Z' },
      { title: 'Watch Two', url: 'https://www.flipkart.com/watch-two/p/itm222', price: '1499', currency: 'INR', observed_at: '2026-12-21T10:00:00Z' },
      { title: 'Dollar Watch', url: 'https://www.amazon.in/dp/B0FIXTURE2', price: '20', currency: 'USD', observed_at: '2026-12-21T10:00:00Z' },
    ],
    capturedProducts: [
      product('Purana Product', 'https://www.amazon.in/dp/B0OLDOLD01', [{ rating: 1, text: 'purana review' }]),
      product('Watch Two', 'https://www.flipkart.com/watch-two/p/itm222', [
        { rating: 5, text: 'Bahut badhiya hai' },
        { rating: 5, text: 'Bahut badhiya hai' },
        { rating: 2, text: 'Strap kamzor hai' },
      ]),
    ],
    refinement: { query: 'ghadi', budget: 10000, brand: 'Fixture', colour: 'black', history: [] },
  })
  assert.ok(capture)
  assert.equal(capture.offersCount, 4)
  assert.equal(capture.payload.selected_offer_index, 1)
  assert.equal(capture.payload.budget_inr, '10000')
  assert.match(capture.payload.use_case || '', /brand: Fixture/)
  // Reviews sirf sabse taaza product ke, duplicate hata kar.
  assert.equal(capture.reviewsCount, 2)
  assert.ok(!capture.payload.reviews?.some((review) => review.text === 'purana review'))
  // USD keemat price_inr nahi bani — invent/convert nahi hua.
  assert.equal(capture.payload.offers?.find((offer) => offer.title === 'Dollar Watch')?.price_inr, null)
})

test('capture builder: doctor state aur khaali capture imaandaar', () => {
  const doctor = buildToolContextCapture({
    route: 'doctor',
    health: {
      stage: 'options_shown', specialty: 'Daant ke doctor (dentist)',
      specialtySearch: 'dentist', area: 'Muzaffarnagar', history: [],
    },
  })
  assert.equal(doctor?.payload.doctor_query, 'dentist')
  assert.equal(doctor?.payload.doctor_area, 'Muzaffarnagar')
  assert.equal(buildToolContextCapture({ route: 'general' }), null)
})

test('apiClient putToolContext: exact PUT path aur seema', async () => {
  const calls: Array<{ url: string; method: string; body: string }> = []
  const client = new ShoppingApiClient({
    tokenProvider: {
      get: async () => 'token',
      set: async () => {},
      clear: async () => {},
    },
    customFetch: async (url: string, init?: RequestInit) => {
      calls.push({ url: String(url), method: String(init?.method), body: String(init?.body || '') })
      return new Response(JSON.stringify({
        workflow_id: 'wf-1', offers: [], captured_reviews_count: 0,
      }), { status: 200, headers: { 'content-type': 'application/json' } })
    },
  })
  const offers = Array.from({ length: 25 }, (_, index) => ({ title: `Offer ${index}` }))
  await client.putToolContext('wf-1', { query: 'ghadi', offers })
  assert.equal(calls.length, 1)
  assert.match(calls[0].url, /\/v1\/workflows\/wf-1\/tool-context$/)
  assert.equal(calls[0].method, 'PUT')
  assert.equal(JSON.parse(calls[0].body).offers.length, 20)
})
