import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  COUPON_CONFIRM_PHRASE, couponGateMessage, couponGateNext,
  couponStatusLabel, uniqueIntentFromText, uniqueOpenReply,
  uniqueSectionFromBrain, validateCouponRequest,
} from '../src/utils/uniqueSaarthi.ts'
import { normalizeCouponAnalysis } from '../src/types/unique.ts'
import { ShoppingApiClient, AuthError, type TokenProvider } from '../src/services/apiClient.ts'

const source = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

const BACKEND_JAWAB = {
  cart_amount: '5000.00',
  coupons_received: 2,
  results: [
    {
      code: 'SAVE10', title: '10% off', status: 'lag_sakta_hai',
      confidence: 'pakka', instant_saving: '300.00', cashback_amount: null,
      payable_after: '4700.00', cap_applied: true, saving_is_estimate: false,
      conditions_hi: ['Bachat zyada se zyada 300 rupaye tak hi milegi (cap).'],
      unknowns_hi: [], reasons_hi: ['Asal bachat 300 rupaye hai.'], signals: [],
    },
    {
      code: 'FREE95', title: '95% off', status: 'shak_wala',
      confidence: 'shak_wala', instant_saving: '4750.00',
      cashback_amount: null, payable_after: '250.00', cap_applied: false,
      saving_is_estimate: true, conditions_hi: [], unknowns_hi: ['Shartein nahi mili.'],
      reasons_hi: ['Daava bada hai, shartein saaf nahi.'],
      signals: [{
        code: 'bada_daava_bina_shart', label_hi: 'Bahut bada percent, shartein saaf nahi',
        severity: 'high', certainty: 'shak',
        detail_hi: 'Ye shak ka sanket hai, pakka ilzaam nahi.',
        evidence: ['discount_percent: 95'],
      }],
    },
  ],
  best_code: 'SAVE10',
  best_reason_hi: "Sabse accha code 'SAVE10' hai: asal bachat 300 rupaye.",
  apply_proposal: {
    code: 'SAVE10', expected_saving: '300.00', payable_after: '4700.00',
    confirmation_text_hi: "Kya main code 'SAVE10' lagau? Maine abhi kuch lagaya nahi hai.",
    confirmation_phrase: 'HAAN COUPON LAGAO',
    requires_confirmation: true, executed: false,
  },
  verdict_hi: 'Cart 5,000 rupaye ka hai, hisaab kar liya hai.',
  limitations_hi: ['Asal bachat lagane par hi pakki hogi.'],
  coupon_applied: false, payment_done: false,
}

test('normalize: hisaab exact, cashback/shak alag, executed hamesha false', () => {
  const result = normalizeCouponAnalysis(BACKEND_JAWAB)
  assert.ok(result)
  assert.equal(result.cartAmount, 5000)
  assert.equal(result.results[0].instantSaving, 300)
  assert.equal(result.results[0].payableAfter, 4700)
  assert.equal(result.results[0].capApplied, true)
  assert.equal(result.bestCode, 'SAVE10')
  assert.equal(result.applyProposal?.code, 'SAVE10')
  assert.equal(result.applyProposal?.executed, false)
  // Shak kabhi pakka nahi banta.
  assert.equal(result.results[1].signals[0].certainty, 'shak')
  assert.match(result.results[1].signals[0].evidence, /Saboot:/)
  assert.equal(couponStatusLabel('shak_wala'), 'Shak wala hai — pehle jaancho')
})

test('normalize: garbage aur jhootha prastaav gira diya jata hai', () => {
  assert.equal(normalizeCouponAnalysis(null), null)
  assert.equal(normalizeCouponAnalysis({ cart_amount: 'x', results: [] }), null)
  // Prastaav us code ka jo lag hi nahi sakta -> prastaav nahi banta.
  const jhootha = structuredClone(BACKEND_JAWAB)
  jhootha.apply_proposal.code = 'FREE95'
  assert.equal(normalizeCouponAnalysis(jhootha)?.applyProposal, null)
  // Cart se badi bachat invent nahi dikhti.
  const bada = structuredClone(BACKEND_JAWAB)
  bada.results[0].instant_saving = '99999'
  assert.equal(normalizeCouponAnalysis(bada)?.results[0].instantSaving, null)
})

test('validate: cart/coupon ki seema, invent nahi', () => {
  const sahi = [{ code: 'SAVE10', discountType: 'percent' as const, value: 10, valueIsPercent: true }]
  assert.equal(validateCouponRequest(2000, sahi), null)
  assert.match(validateCouponRequest(0, sahi) || '', /Cart/)
  assert.match(validateCouponRequest(2000, []) || '', /invent nahi/)
  assert.match(
    validateCouponRequest(2000, [{ ...sahi[0], value: 150 }]) || '', /100/)
  assert.match(
    validateCouponRequest(2000, [{ code: 'bura code!', discountType: 'flat', value: 100, valueIsPercent: false }]) || '',
    /code/)
})

test('confirmation gate: bina exact phrase ready kabhi nahi, ready par bhi apply nahi', () => {
  assert.equal(couponGateNext('summary', '', COUPON_CONFIRM_PHRASE), 'phrase')
  assert.equal(couponGateNext('phrase', 'haan', COUPON_CONFIRM_PHRASE), 'phrase')
  assert.equal(couponGateNext('phrase', 'HAAN COUPON LAGA DO', COUPON_CONFIRM_PHRASE), 'phrase')
  assert.equal(couponGateNext('phrase', COUPON_CONFIRM_PHRASE, COUPON_CONFIRM_PHRASE), 'ready')
  const ready = couponGateMessage('ready', 'SAVE10')
  assert.match(ready, /khud lagana hai/)
  assert.match(ready, /apply nahi kiya/)
  assert.match(ready, /payment bilkul nahi/)
  assert.match(couponGateMessage('summary', 'SAVE10'), /laga nahi hai/)
})

test('brain/rules routing: coupon intent panel kholta hai, mana kiya to nahi', () => {
  assert.equal(uniqueIntentFromText('coupon ka hisaab karo'), 'coupon_saathi')
  assert.equal(uniqueIntentFromText('kaunsa coupon best hai'), 'coupon_saathi')
  assert.equal(uniqueIntentFromText('ye coupon nakli hai kya'), 'coupon_saathi')
  assert.equal(uniqueIntentFromText('cashback kitna milega'), 'coupon_saathi')
  assert.equal(uniqueIntentFromText('coupon mat lagao'), null)
  assert.equal(uniqueSectionFromBrain('coupon_saathi'), 'coupon_saathi')
  assert.equal(uniqueSectionFromBrain('coupon_analysis'), 'coupon_saathi')
  assert.match(uniqueOpenReply('coupon_saathi'), /payment to bilkul nahi/)
})

function harness(handler: (url: string, body: string | undefined) => Response, token: string | null = 'tok') {
  const calls: Array<{ url: string; method: string; auth: string | null; body: string | undefined }> = []
  const tokenProvider: TokenProvider = {
    get: async () => token,
    set: async () => { throw new Error('unique methods must never register/set a token') },
    clear: async () => {},
  }
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test', tokenProvider,
    customFetch: async (input, init) => {
      const call = {
        url: String(input), method: init?.method || 'GET',
        auth: new Headers(init?.headers).get('Authorization'),
        body: typeof init?.body === 'string' ? init.body : undefined,
      }
      calls.push(call)
      return handler(call.url, call.body)
    },
  })
  return { client, calls }
}

test('apiClient: coupon hisaab sahi payload se, bina token request nahi', async () => {
  const { client, calls } = harness((url, body) => {
    assert.ok(url.endsWith('/v1/unique/coupon-analysis'))
    const payload = JSON.parse(body || '{}')
    assert.equal(payload.cart_amount, '5000')
    assert.equal(payload.coupons[0].code, 'SAVE10')
    assert.equal(payload.coupons[0].discount_type, 'percent')
    assert.equal(payload.coupons[0].value_is_percent, true)
    assert.equal(payload.coupons[0].max_discount_cap, '300')
    return Response.json(BACKEND_JAWAB)
  })
  const result = await client.couponAnalysis(5000, [{
    code: 'SAVE10', discountType: 'percent', value: 10, valueIsPercent: true,
    maxDiscountCap: 300, minOrderAmount: 499,
  }])
  assert.equal(result.bestCode, 'SAVE10')
  assert.equal(calls.length, 1)
  assert.ok(calls[0].auth?.startsWith('Bearer '))

  const binaToken = harness(() => new Response('{}'), null)
  await assert.rejects(
    binaToken.client.couponAnalysis(5000, [{
      code: 'SAVE10', discountType: 'percent', value: 10, valueIsPercent: true,
    }]),
    (error: unknown) => error instanceof AuthError)
  assert.equal(binaToken.calls.length, 0)
})

test('panel source: seema saaf likhi hai, gate bina code nahi dikhta', () => {
  const panel = source('src/components/saarthi/UniqueSaarthiPanel.tsx')
  assert.match(panel, /Coupon ka hisaab/)
  assert.match(panel, /payment bilkul nahi karungi/)
  assert.match(panel, /invent bhi nahi karungi/)
  assert.match(panel, /gateStage === 'ready'/)
  assert.match(panel, /site par aap khud lagaoge|Site par khud lagao/)
  // Kharidna/payment ka koi button/action panel me hai hi nahi.
  assert.doesNotMatch(panel, /payment karo|pay now|checkout karo/i)
})
