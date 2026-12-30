import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  parsePastedReviews, validateReviews, uniqueIntentFromText,
  uniqueSectionFromBrain, maskSensitiveValue, confirmationMatches,
  uniqueErrorMessage, FALLBACK_CONFIRM_PHRASE,
} from '../src/utils/uniqueSaarthi.ts'
import {
  normalizeReviewTrust, normalizePriceGuardian, normalizePriceAlert,
  normalizeFormSession, normalizeCertainty,
} from '../src/types/unique.ts'
import { ShoppingApiClient, AuthError, type TokenProvider } from '../src/services/apiClient.ts'
import { decideBrainTurn, normalizeBrainRoute, autoWorkflowReason } from '../src/services/brainTurn.ts'
import type { BrainRouteResponse } from '../src/types/workflow.ts'
import { readFormInPage, fillFormFieldInPage } from '../src/utils/pageActions.ts'
import {
  startChakkar, currentChakkarField, proposeChakkarAnswer,
  rejectChakkarAnswer, confirmChakkarAnswer, markChakkarFilled,
  skipChakkarField, hinglishQuestion, isStopPhrase,
} from '../src/utils/formChakkar.ts'
import { parseFixture, withFixture, type MiniElement } from './fixtures/miniDom.ts'

const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8')
const source = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

/* ---------------- Review paste + labels ---------------- */

test('paste reviews: rating roop, verified, bina rating wali line skipped', () => {
  const parsed = parsePastedReviews([
    '5 - battery bahut achi hai',
    '1 star: do din me kharab',
    '4★ verified, theek hai',
    '3/5 average hai',
    'bina rating wali line',
    '',
  ].join('\n'))
  assert.equal(parsed.reviews.length, 4)
  assert.equal(parsed.skipped, 1)
  assert.deepEqual(parsed.reviews.map((r) => r.rating), [5, 1, 4, 3])
  assert.equal(parsed.reviews[2].verified, true)
  assert.equal(validateReviews([])?.includes('bheja nahi gaya'), true)
  assert.equal(validateReviews([{ rating: 9, text: 'x' }])?.includes('1 se 5'), true)
  assert.equal(validateReviews([{ rating: 5, text: 'acha' }]), null)
})

test('certainty: shak kabhi pakka nahi banta', () => {
  assert.equal(normalizeCertainty('high'), 'pakka')
  assert.equal(normalizeCertainty('pakka'), 'pakka')
  assert.equal(normalizeCertainty('medium'), 'shak')
  assert.equal(normalizeCertainty('low'), 'shak')
  assert.equal(normalizeCertainty(undefined), 'shak')
  assert.equal(normalizeCertainty('bahut zyada'), 'shak')
})

test('normalize review trust: saboot, seema, garbage par null', () => {
  const result = normalizeReviewTrust({
    trust_score: 42, trust_level: 'low',
    signals: [
      { label: 'Ek hi din me bahut reviews', evidence: '12 reviews ek tareekh par', certainty: 'high' },
      { label: 'Shabd dohraaye gaye', evidence: '"best product" 8 baar', certainty: 'low' },
    ],
    limitations: ['Sirf diye gaye reviews dekhe'],
    spoken_text: 'Bharosa kam hai.',
  })
  assert.equal(result?.trustScore, 42)
  assert.equal(result?.signals[0].certainty, 'pakka')
  assert.equal(result?.signals[1].certainty, 'shak')
  assert.equal(result?.limitations.length, 1)
  assert.equal(normalizeReviewTrust({ hello: 'world' }), null)
  assert.equal(normalizeReviewTrust(null), null)
})

test('normalize price guardian: anjaan salah data_kam, nakli discount sanket', () => {
  const result = normalizePriceGuardian({
    advice: 'ruko', reasons: ['Daam aam se zyada hai'],
    fake_discount_signals: [{ label: 'MRP badha kar discount', evidence: 'MRP kal 999 tha, aaj 1999', certainty: 'high' }],
    history: { current_price: 1499, lowest_price: 999, highest_price: 1999, average_price: 1249, observation_count: 14 },
    spoken_text: 'Abhi ruko.',
  })
  assert.equal(result?.advice, 'ruko')
  assert.equal(result?.history.lowestPrice, 999)
  assert.equal(result?.fakeDiscountSignals[0].certainty, 'pakka')
  assert.equal(normalizePriceGuardian({ advice: 'turant_kharido', spoken_text: 'x' })?.advice, 'data_kam')
  assert.equal(normalizePriceGuardian({}), null)
  assert.equal(normalizePriceAlert({ duplicate: true, message: 'pehle se hai' })?.duplicate, true)
  assert.equal(normalizePriceAlert({ id: 'a1', created: true })?.created, true)
})

test('normalize form session: masked summary, phrase, submit-ready', () => {
  const session = normalizeFormSession({
    id: 's1', template: 'college', status: 'in_progress',
    current_field: { field_id: 'name', label: 'Poora naam', input_type: 'text', required: true },
    answered_count: 0, total_count: 3,
    summary: [{ field_id: 'mobile', label: 'Mobile', masked_value: '******3210' }],
    confirmation_phrase: 'HAAN, FORM SUBMIT KARO',
  })
  assert.equal(session?.currentField?.label, 'Poora naam')
  assert.equal(session?.summary[0].maskedValue, '******3210')
  assert.equal(session?.confirmationPhrase, 'HAAN, FORM SUBMIT KARO')
  assert.equal(session?.submitReady, false)
  assert.equal(normalizeFormSession({ status: 'x' }), null)
  assert.equal(confirmationMatches('HAAN, FORM SUBMIT KARO', FALLBACK_CONFIRM_PHRASE), true)
  assert.equal(confirmationMatches('haan form submit karo', FALLBACK_CONFIRM_PHRASE), false)
})

test('PII masking: lamba number/email masked, pehle se masked waisa hi', () => {
  assert.equal(maskSensitiveValue('9876543210'), '******3210')
  assert.equal(maskSensitiveValue('1234 5678 9012'), '******9012')
  assert.equal(maskSensitiveValue('yash@example.com'), 'y***@example.com')
  assert.equal(maskSensitiveValue('******3210'), '******3210')
  assert.equal(maskSensitiveValue('Meerut'), 'Meerut')
})

/* ---------------- Routing: brain + rules ---------------- */

const route = (overrides: Partial<BrainRouteResponse> = {}): BrainRouteResponse =>
  normalizeBrainRoute({
    heard: 'test', understood: 'test', route: 'general', intent: 'general_chat',
    reason: 'test', confidence: 0.9, brain_source: 'model', ...overrides,
  } as BrainRouteResponse)

test('brain intent se sahi panel, emergency/negated pehle, workflow nahi', () => {
  assert.deepEqual(decideBrainTurn(route({ intent: 'review_trust' })),
    { kind: 'unique', section: 'review_trust' })
  assert.deepEqual(decideBrainTurn(route({ intent: 'price_guardian' })),
    { kind: 'unique', section: 'price_guardian' })
  assert.deepEqual(decideBrainTurn(route({ intent: 'form_help' })),
    { kind: 'unique', section: 'form_help' })
  assert.equal(decideBrainTurn(route({ intent: 'form_help', emergency: true })).kind, 'emergency')
  assert.equal(decideBrainTurn(route({ intent: 'form_help', negated: true })).kind, 'negated')
  assert.equal(autoWorkflowReason(route({
    intent: 'review_trust',
    plan: { goal: 'x', skill: 'shopping', status: 'ready', steps: [{ step_id: 's', title: 't', kind: 'tool', verification: 'v', tool: 'analyze_reviews' }] },
  })), null)
  assert.equal(uniqueSectionFromBrain('form_saathi_start'), 'form_help')
})

test('rules fallback Hinglish phrase, mana kiya kaam aur aam shopping nahi', () => {
  assert.equal(uniqueIntentFromText('reviews nakli hain kya'), 'review_trust')
  assert.equal(uniqueIntentFromText('ye reviews asli hain kya batao'), 'review_trust')
  assert.equal(uniqueIntentFromText('abhi lu ya ruku'), 'price_guardian')
  assert.equal(uniqueIntentFromText('nakli discount lag raha hai'), 'price_guardian')
  assert.equal(uniqueIntentFromText('price alert lagao'), 'price_guardian')
  assert.equal(uniqueIntentFromText('form bharne me madad karo'), 'form_help')
  assert.equal(uniqueIntentFromText('college form bharna hai'), 'form_help')
  assert.equal(uniqueIntentFromText('form mat bharo'), null)
  assert.equal(uniqueIntentFromText('10,000 ke andar ghadi dilwao'), null)
  assert.equal(uniqueIntentFromText('pehla product open kar'), null)
})

/* ---------------- apiClient: token niyam + mock backend ---------------- */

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

test('bina token: naya account nahi, request bheji hi nahi, Hinglish wajah', async () => {
  const { client, calls } = harness(() => new Response('{}'), null)
  await assert.rejects(client.reviewTrust([{ rating: 5, text: 'acha' }]),
    (error: unknown) => error instanceof AuthError && /chupke se nahi banaya/.test((error as Error).message))
  await assert.rejects(client.priceGuardian('listing-1'), AuthError)
  await assert.rejects(client.startFormSession('college'), AuthError)
  assert.equal(calls.length, 0)
})

test('mock backend teeno flow: review, guardian+alert, form exact phrase', async () => {
  const { client, calls } = harness((url, body) => {
    if (url.endsWith('/v1/unique/review-trust')) {
      return Response.json({
        trust_score: 70, trust_level: 'medium', signals: [], limitations: ['seema'],
        spoken_text: 'Beech ka bharosa hai.',
      })
    }
    if (url.endsWith('/price-guardian')) {
      return Response.json({ advice: 'abhi_lo', reasons: ['daam kam hai'], history: { current_price: 999 }, spoken_text: 'Le sakte ho.' })
    }
    if (url.endsWith('/price-guardian/alert')) {
      return Response.json({ created: false, duplicate: true, message: 'Ye alert pehle se laga hai.' })
    }
    if (url.endsWith('/v1/form-saathi/sessions')) {
      const payload = JSON.parse(body || '{}')
      // Backend roop: template_id nahi, fields + field_type.
      assert.equal(payload.template, undefined)
      assert.equal(payload.template_id, undefined)
      assert.equal(payload.fields[0].label, 'First Name')
      assert.equal(payload.fields[0].field_type, 'text')
      return Response.json({ id: 'sess-1', template_id: 'custom', status: 'in_progress', summary: [] })
    }
    if (url.endsWith('/confirm-submit')) {
      const payload = JSON.parse(body || '{}')
      if (payload.confirmation !== 'HAAN, FORM SUBMIT KARO') {
        return Response.json({ error: { message: 'exact phrase chahiye', code: 'CONFIRMATION_REQUIRED' } }, { status: 409 })
      }
      return Response.json({ id: 'sess-1', status: 'submit_ready', submit_ready: true, summary: [] })
    }
    return Response.json({}, { status: 404 })
  })
  const trust = await client.reviewTrust([{ rating: 5, text: 'acha hai' }])
  assert.equal(trust.trustScore, 70)
  const guardian = await client.priceGuardian('listing-9')
  assert.equal(guardian.advice, 'abhi_lo')
  const alert = await client.createPriceGuardianAlert('listing-9', 899)
  assert.equal(alert.duplicate, true)
  assert.equal(alert.created, false)
  const session = await client.startPageFormSession(
    [{ field_id: 'f0', label: 'First Name', input_type: 'text', required: true, options: [], help: null }],
    'https://example.test/form')
  assert.equal(session.id, 'sess-1')
  await assert.rejects(client.confirmFormSubmit('sess-1', 'haan'), /confirm/)
  const ready = await client.confirmFormSubmit('sess-1', 'HAAN, FORM SUBMIT KARO')
  assert.equal(ready.submitReady, true)
  assert.equal(ready.submitted, false)
  assert.ok(calls.every((call) => call.auth === 'Bearer tok'))
})

test('backend na jude to imaandaar juda-nahi, nakli result nahi', async () => {
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: { get: async () => 'tok', set: async () => {}, clear: async () => {} },
    customFetch: async () => { throw new Error('connect ECONNREFUSED') },
  })
  await assert.rejects(client.priceGuardian('listing-1'),
    (error: unknown) => /abhi juda nahi/.test(uniqueErrorMessage(error, 'Daam ki salah')))
})

/* ---------------- Page form: do anjaane fixture ---------------- */

function fillViaChakkar(
  page: ReturnType<typeof parseFixture>, answers: Record<string, string>,
) {
  return withFixture(page, () => {
    const form = readFormInPage(40)
    let state = startChakkar(form.fields)
    const asked: string[] = []
    let guard = 0
    while (state.stage !== 'done' && state.stage !== 'stopped' && guard++ < 60) {
      const field = currentChakkarField(state)
      if (!field) break
      asked.push(hinglishQuestion(field))
      if (field.skip_reason) { state = skipChakkarField(state, true); continue }
      const answer = answers[field.label]
      assert.ok(answer !== undefined, `jawab nahi diya: ${field.label}`)
      const proposed = proposeChakkarAnswer(state, answer)
      assert.equal(proposed.error, null, `${field.label}: ${proposed.error}`)
      state = confirmChakkarAnswer(proposed.state)
      const result = fillFormFieldInPage(field.field_key, field.label, answer)
      state = markChakkarFilled(state, result.filled && result.verified)
      assert.equal(result.verified, true, `${field.label} verify nahi hua`)
    }
    return { form, state, asked }
  })
}

test('anjaana form 1 (library): fields khud padhe, ek-ek karke bhare, password khud', () => {
  const page = parseFixture(fixture('library-form.html'), 'https://library.example.test/join')
  const { form, state, asked } = fillViaChakkar(page, {
    'First Name': 'Ramesh',
    'Last Name': 'Kumar',
    'Email Address': 'ramesh@example.com',
    'Membership Plan': 'Yearly - 1800 rupaye',
    'Book Language': 'Hindi',
    'Newsletter bhejo': 'haan',
  })
  // Hidden csrf aur submit button fields me nahi; password skip_reason ke saath.
  assert.deepEqual(form.fields.map((f) => f.label), [
    'First Name', 'Last Name', 'Email Address', 'Membership Plan',
    'Book Language', 'Create Password', 'Newsletter bhejo',
  ])
  assert.equal(form.fields[2].help, 'Receipt isi email par jayegi')
  assert.equal(form.fields[3].options.length, 3)
  assert.equal(form.fields[4].options.map((o) => o.label).join(','), 'Hindi,English')
  assert.match(form.fields[5].skip_reason || '', /khud bharna/)
  assert.equal(asked[0], 'Aapka pehla naam batao')
  assert.equal(state.stage, 'done')
  assert.equal(state.filled.filter((row) => row.verified).length, 6)
  const valueOf = (id: string) => (page.document.getElementById(id) as MiniElement).value
  assert.equal(valueOf('lib-first'), 'Ramesh')
  assert.equal(valueOf('lib-plan'), 'yearly')
  assert.equal(valueOf('lib-pass'), '')
  assert.equal((page.document.getElementById('lib-news') as MiniElement).checked, true)
})

test('anjaana form 2 (ration): alag fields, Aadhaar masked, OTP khud', () => {
  const page = parseFixture(fixture('ration-form.html'), 'https://ration.example.test/sudhaar')
  const { form, state, asked } = fillViaChakkar(page, {
    'Mukhiya ka Naam': 'Sunita Devi',
    'Mobile Number': '9876543210',
    'Date of Birth': '1990-05-17',
    'Aadhaar Number': '1234 5678 9012',
    'District': 'Muzaffarnagar',
    'Sudhaar ki Wajah': 'Naam ki spelling theek karni hai',
  })
  assert.equal(form.fields.length, 7)
  assert.equal(form.fields[3].sensitive, true)
  assert.match(form.fields[6].skip_reason || '', /OTP/)
  assert.ok(asked.includes('Aapka mobile number batao'))
  assert.equal(state.stage, 'done')
  const aadhaarRow = state.filled.find((row) => row.label === 'Aadhaar Number')
  assert.equal(aadhaarRow?.maskedValue, '******9012')
  const mobileRow = state.filled.find((row) => row.label === 'Mobile Number')
  assert.equal(mobileRow?.maskedValue, '******3210')
  assert.equal((page.document.getElementById('rc-district') as MiniElement).value, 'muzaffarnagar')
  assert.equal((page.document.getElementById('rc-otp') as MiniElement).value, '')
})

test('chakkar: haan bina page par kuch nahi, nahi par wahi field, roko par rukna', () => {
  const page = parseFixture(fixture('library-form.html'), 'https://library.example.test/join')
  withFixture(page, () => {
    const form = readFormInPage(40)
    let state = startChakkar(form.fields)
    const field = currentChakkarField(state)!
    // Jawab suna, par Haan nahi — page khaali rehna chahiye.
    let proposed = proposeChakkarAnswer(state, 'Galat Naam')
    state = proposed.state
    assert.equal(state.stage, 'confirming')
    assert.equal((page.document.getElementById('lib-first') as MiniElement).value, '')
    // Nahi: wahi field dobara.
    state = rejectChakkarAnswer(state)
    assert.equal(currentChakkarField(state)?.field_key, field.field_key)
    assert.equal(state.stage, 'asking')
    // Galat email par wajah, aage nahi.
    state = markChakkarFilled(
      confirmChakkarAnswer(proposeChakkarAnswer(state, 'Ramesh').state), true)
    state = markChakkarFilled(
      confirmChakkarAnswer(proposeChakkarAnswer(state, 'Kumar').state), true)
    proposed = proposeChakkarAnswer(state, 'galat-email')
    assert.match(proposed.error || '', /Email sahi nahi/)
    assert.equal(proposed.state.stage, 'asking')
    // Roko: wahin rukna.
    assert.equal(isStopPhrase('roko'), true)
    const stopped = proposeChakkarAnswer(state, 'roko').state
    assert.equal(stopped.stage, 'stopped')
    assert.equal(currentChakkarField(stopped), null)
  })
})

test('fill suraksha: label badla/password/anjaan option mana', () => {
  const page = parseFixture(fixture('library-form.html'), 'https://library.example.test/join')
  withFixture(page, () => {
    const form = readFormInPage(40)
    const first = form.fields[0]
    assert.equal(fillFormFieldInPage(first.field_key, 'Koi Aur Label', 'X').filled, false)
    const password = form.fields.find((f) => f.input_type === 'password')!
    assert.equal(fillFormFieldInPage(password.field_key, password.label, 'secret').filled, false)
    const plan = form.fields.find((f) => f.label === 'Membership Plan')!
    assert.equal(fillFormFieldInPage(plan.field_key, plan.label, 'Lifetime').filled, false)
    assert.equal(fillFormFieldInPage('f99', 'X', 'Y').filled, false)
  })
})

/* ---------------- Wiring source jaanch ---------------- */

test('wiring: panel teen hisse, App brain+rules, host document-bound', () => {
  const panel = source('src/components/saarthi/UniqueSaarthiPanel.tsx')
  for (const title of ['Review par bharosa', 'Daam ka rakshak', 'Form bharne me madad']) {
    assert.ok(panel.includes(title) || source('src/utils/uniqueSaarthi.ts').includes(title), title)
  }
  assert.match(panel, /aria-live="polite"/)
  assert.match(panel, /Maine suna ye/)
  assert.match(panel, /Kya ye sahi hai/)
  assert.match(panel, /Roko — yahin ruk jao/)
  assert.match(panel, /Page wala form padho/)
  const app = source('src/App.tsx')
  assert.match(app, /case 'unique':/)
  assert.match(app, /uniqueIntentFromText\(question\)/)
  assert.match(app, /pageFormHost=\{pageFormHost\}/)
  assert.match(app, /kind: 'read_form'/)
  assert.match(app, /kind: 'fill_form_field'/)
  // Emergency brain turn me unique se pehle hai.
  assert.ok(app.indexOf('detectEmergency(question)') < app.indexOf("case 'unique':"))
  const electron = source('electron/main.ts')
  assert.match(electron, /'read_form', 'fill_form_field'/)
  const worker = source('extension/worker.ts')
  assert.match(worker, /'read_form', 'fill_form_field'/)
})
