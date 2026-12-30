import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  captureTravelOptions, captureTravelOptionsInPage,
} from '../src/services/travelCapture.ts'
import {
  TRAVEL_BOOKING_LIMIT_NOTE, normalizeTravelBookingAttempt,
  normalizeTravelBookingIntent, normalizeTravelCompare,
  normalizeTravelExpenseNote, normalizeTravelPlan,
  normalizeTravelReminderLink, type TravelOption,
} from '../src/types/travel.ts'
import {
  compareTravelOptions, emptyTravelDraft, isTravelDraftComplete,
  placesFromText, travelBookingIntentSummary, travelBookingReply,
  travelDraftFromBrain, travelDraftFromText, travelDraftSummary,
  travelExpenseReply, travelIntentFromText, travelReminderReply,
  travelSectionFromBrain, validateTravelDraft,
} from '../src/utils/travel.ts'
import { ShoppingApiClient, AuthError, type TokenProvider } from '../src/services/apiClient.ts'
import {
  autoWorkflowReason, decideBrainTurn, normalizeBrainRoute,
} from '../src/services/brainTurn.ts'
import type { BrainRouteResponse } from '../src/types/workflow.ts'
import { parseFixture } from './fixtures/miniDom.ts'

const source = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')
const fixture = (name: string) => source(`tests/fixtures/${name}`)

/* ---------------- Capture: anjaana dhancha, invent kabhi nahi ---------------- */

test('capture train fixture: naam/samay/duration/keemat page se, duplicate hata', () => {
  const options = captureTravelOptions(fixture('travel-train.html'), {
    sourceUrl: 'https://example.invalid/search',
  })
  assert.equal(options.length, 3)
  assert.deepEqual(
    options.map((option) => [
      option.name, option.mode, option.departure_text, option.arrival_text,
      option.duration_minutes, option.price_inr, option.rating,
    ]),
    [
      ['12951 Mumbai Rajdhani Express', 'train', '16:55', '08:35', 940, 1999, null],
      ['22221 Vande Bharat Express', 'train', '06:00', '13:05', 425, 2850, 4.6],
      ['19020 Dehradun Express', 'train', '22:10', '18:45', null, null, null],
    ])
  assert.equal(options[0].source_url, 'https://example.invalid/train/12951')
  assert.match(options[0].source_text || '', /Rajdhani/)
  // Script/nav/footer ki nakli keemat kabhi option nahi banti.
  assert.equal(options.some((option) => option.name.includes('Fake')), false)
  assert.equal(options.some((option) => option.price_inr === 99), false)
})

test('capture hotel fixture: keemat/rating/check-in page se, na ho to null', () => {
  const options = captureTravelOptions(fixture('travel-hotel.html'), {
    sourceUrl: 'https://example.invalid/hotels',
  })
  assert.equal(options.length, 3)
  assert.deepEqual(
    options.map((option) => [
      option.name, option.mode, option.departure_text, option.arrival_text,
      option.duration_minutes, option.price_inr, option.rating,
    ]),
    [
      ['Hotel Gulab Niwas', 'hotel', '2:00 pm', '11:00 am', null, 2499, 4.3],
      ['Neel Kamal Residency', 'hotel', null, null, null, 1450, null],
      ['Amber Fort View Hotel', 'hotel', null, null, null, 5999, 8.4],
    ])
  assert.equal(options[1].source_url, 'https://example.invalid/stay/neel')
})

test('capture DOM node se bhi wahi, mode hint bina page shabdon se', () => {
  const window = parseFixture(
    fixture('travel-train.html'), 'https://example.invalid/search')
  const fromDom = captureTravelOptions(window.document.body, {
    sourceUrl: 'https://example.invalid/search',
  })
  assert.equal(fromDom.length, 3)
  assert.equal(fromDom[0].name, '12951 Mumbai Rajdhani Express')
  assert.equal(fromDom[2].price_inr, null)
  // In-page function seedha bhi chalega (electron/extension yahi chalate hain).
  const inPage = captureTravelOptionsInPage(
    'hotel', 'https://example.invalid/hotels',
    parseFixture(fixture('travel-hotel.html'), 'https://example.invalid/hotels')
      .document.body)
  assert.equal(inPage.length, 3)
  assert.equal(inPage[0].mode, 'hotel')
})

test('capture seema: zyada se zyada 30, keemat invent nahi, khaali page khaali', () => {
  const cards = Array.from({ length: 40 }, (_unused, index) =>
    `<div><strong>Train Number ${index} Express</strong>`
    + `<p>0${index % 10}:00 se 12:00, ₹${1000 + index}</p></div>`).join('')
  const options = captureTravelOptions(`<body>${cards}</body>`, { mode: 'train' })
  assert.equal(options.length, 30)

  const noPrice = captureTravelOptions(
    '<body><div><strong>Slow Passenger Train</strong>'
    + '<p>Departs 09:15, arrives 21:45</p></div></body>',
    { mode: 'train' })
  assert.equal(noPrice.length, 1)
  assert.equal(noPrice[0].price_inr, null)
  assert.equal(noPrice[0].rating, null)
  assert.equal(noPrice[0].duration_minutes, null)

  assert.deepEqual(
    captureTravelOptions('<body><p>Namaste, kuch nahi hai yahan.</p></body>'),
    [])
  // Mode na hint se mile na shabdon se, to guess nahi — option nahi banta.
  assert.deepEqual(
    captureTravelOptions(
      '<body><div><strong>Kuch Cheez</strong><p>₹500, 10:00</p></div></body>'),
    [])
})

/* ---------------- Draft, summary, tulna ---------------- */

test('draft jaanch: adhura/galat par plain wajah, poora ho to payload pakka', () => {
  const empty = validateTravelDraft(emptyTravelDraft())
  assert.equal(empty.ok, false)
  const draft = {
    ...emptyTravelDraft('train'),
    origin: 'Delhi', destination: 'Mumbai', travelDate: '2027-01-15',
    travellers: 2, budgetInr: '5 hazar',
  }
  const checked = validateTravelDraft(draft)
  assert.equal(checked.ok, true)
  if (checked.ok) {
    assert.deepEqual(checked.payload, {
      mode: 'train', origin: 'Delhi', destination: 'Mumbai',
      travel_date: '2027-01-15', travellers: 2, budget_inr: 5000,
    })
  }
  assert.equal(isTravelDraftComplete(draft), true)
  const summary = travelDraftSummary(draft)
  assert.match(summary, /Maine suna ye hai/)
  assert.match(summary, /Delhi se Mumbai/)
  assert.match(summary, /Sahi hai\?/)
  assert.match(summary, /asli booking\/payment yahan nahi hoga/)
  const badReturn = validateTravelDraft({
    ...draft, returnDate: '2027-01-10',
  })
  assert.equal(badReturn.ok, false)
})

const option = (patch: Partial<TravelOption>): TravelOption => ({
  name: 'Option', mode: 'train', departure_text: null,
  arrival_text: null, duration_minutes: null, price_inr: null,
  rating: null, source_url: null, source_text: null, ...patch,
})

test('tulna salah: sasta/tez/aaramdayak asal number se, wajah ke saath', () => {
  const options = [
    option({ name: 'Sasti Train', price_inr: 900, duration_minutes: 900, rating: 3.9 }),
    option({ name: 'Tez Train', price_inr: 2400, duration_minutes: 420, rating: 4.4 }),
    option({ name: 'Aaram Train', price_inr: 1800, duration_minutes: 600, rating: 4.8 }),
    option({ name: 'Bina Keemat Train', duration_minutes: 500 }),
  ]
  const comparison = compareTravelOptions(options, 2000)
  const byKind = Object.fromEntries(
    comparison.advice.map((advice) => [advice.kind, advice]))
  assert.equal(byKind.sasta.index, 0)
  assert.equal(byKind.sasta.option?.name, 'Sasti Train')
  assert.match(byKind.sasta.wajah, /₹900/)
  assert.match(byKind.sasta.wajah, /keemat page par nahi mili/)
  assert.equal(byKind.tez.index, 1)
  assert.match(byKind.tez.wajah, /7 ghante/)
  assert.equal(byKind.aaramdayak.index, 2)
  assert.match(byKind.aaramdayak.wajah, /4\.8/)
  assert.match(comparison.budgetNote || '', /2\/3/)

  // Backend compare ki salah (index + wajah) mile to wahi jeetegi,
  // chahe sthaniya hisaab kuch aur kahe.
  const backendPick = compareTravelOptions(options, 2000, {
    cheapest: {
      index: 2, name: 'Aaram Train', reason: 'Budget ke andar sabse aaramdayak hai.',
      price_inr: 1800, duration_minutes: 600, rating: 4.8,
    },
    fastest: null,
    most_comfortable: null,
  })
  assert.equal(backendPick.advice[0].index, 2)
  assert.match(backendPick.advice[0].wajah, /Backend ki wajah/)
  // Seema se bahar index wali salah nakli hai — sthaniya hisaab chalega.
  const badPick = compareTravelOptions(options, 2000, {
    cheapest: {
      index: 9, name: 'Nakli', reason: 'galat',
      price_inr: null, duration_minutes: null, rating: null,
    },
  })
  assert.equal(badPick.advice[0].index, 0)

  const noData = compareTravelOptions([option({ name: 'Khali' })])
  assert.equal(noData.advice.every((advice) => advice.option === null), true)
  assert.match(noData.advice[0].wajah, /pakka nahi bol sakti/)
})

/* ---------------- Brain / boli gayi baat ---------------- */

const brainRoute = (patch: Partial<BrainRouteResponse>): BrainRouteResponse => ({
  heard: 'test', understood: 'test samjha', route: 'general',
  intent: 'general_chat', reason: 'test', confidence: 0.9,
  brain_source: 'rules_only', ...patch,
} as BrainRouteResponse)

test('brain decision: yatra ek raasta, reminder pehle, negated/workflow nahi', () => {
  assert.deepEqual(
    decideBrainTurn(brainRoute({ intent: 'travel_train_search' })),
    { kind: 'travel', section: 'train' })
  assert.deepEqual(
    decideBrainTurn(brainRoute({ route: 'travel' as never, intent: 'plan_trip' })),
    { kind: 'travel', section: 'travel' })
  assert.deepEqual(
    decideBrainTurn(brainRoute({ intent: 'hotel_search' })),
    { kind: 'travel', section: 'hotel' })
  // "train ki yaad" reminder hi rahegi, yatra nahi banegi.
  assert.deepEqual(
    decideBrainTurn(brainRoute({ intent: 'create_reminder' })),
    { kind: 'reminder_bill', section: 'reminder' })
  assert.equal(
    decideBrainTurn(brainRoute({ intent: 'travel_train_search', negated: true })).kind,
    'negated')
  assert.equal(autoWorkflowReason(brainRoute({
    intent: 'travel_train_search',
    plan: { goal: 'x', skill: 'travel', status: 'ready', steps: [
      { step_id: '1', title: 't', kind: 'tool', verification: 'v', tool: 'search' },
    ] },
  } as never)), null)
  assert.equal(travelSectionFromBrain('general_chat', 'general'), null)

  // Asal backend jawab: route=travel, intent=travel_search,
  // slots me travel_mode (mode nahi).
  assert.deepEqual(
    decideBrainTurn(brainRoute({
      route: 'travel' as never, intent: 'travel_search',
    })),
    { kind: 'travel', section: 'travel' })
  const normalized = normalizeBrainRoute(brainRoute({
    route: 'travel' as never,
    intent: 'travel_search',
    slots: {
      travel_mode: 'train', origin: ' Delhi ', destination: 'Jaipur',
      travel_date: '2026-12-26', travellers: 2, budget_inr: 5000,
    } as never,
  }))
  assert.equal(normalized.slots?.travel_mode, 'train')
  assert.equal(normalized.slots?.origin, 'Delhi')
  assert.equal(normalized.slots?.destination, 'Jaipur')
  assert.equal(normalized.slots?.travellers, 2)
  const brainDraft = travelDraftFromBrain(normalized, 'Delhi se Jaipur kal train dikhao')
  assert.equal(brainDraft.mode, 'train')
  assert.equal(brainDraft.origin, 'Delhi')
  assert.equal(brainDraft.destination, 'Jaipur')
  assert.equal(isTravelDraftComplete(brainDraft), true)
})

test('brain slots draft me bhare, galat tareekh khaali — andaza nahi', () => {
  const draft = travelDraftFromBrain({
    intent: 'travel_train_search', route: 'travel',
    slots: {
      travel_mode: 'train', origin: 'Delhi', destination: 'Mumbai',
      travel_date: '2027-01-15', travellers: 2, budget_inr: '5000',
    },
  }, 'Delhi se Mumbai train chahiye')
  assert.equal(isTravelDraftComplete(draft), true)
  assert.equal(draft.source, 'brain')

  const badDate = travelDraftFromBrain({
    intent: 'hotel_search',
    slots: { travel_mode: 'hotel', destination: 'Jaipur', travel_date: 'kal' },
  }, 'Jaipur me hotel chahiye')
  assert.equal(badDate.travelDate, '')
  assert.equal(badDate.destination, 'Jaipur')

  assert.deepEqual(placesFromText('mujhe Delhi se Mumbai jana hai'),
    { origin: 'Delhi', destination: 'Mumbai' })
  assert.equal(travelIntentFromText('Delhi se Mumbai train chahiye'), 'train')
  assert.equal(travelIntentFromText('Jaipur me hotel book karna hai'), 'hotel')
  assert.equal(travelIntentFromText('train mat book karo'), null)
  assert.equal(travelIntentFromText('doctor ki yaad dila dena'), null)
  const fromText = travelDraftFromText('Delhi se Mumbai train, 3 log, budget 4000')
  assert.equal(fromText.origin, 'Delhi')
  assert.equal(fromText.destination, 'Mumbai')
  assert.equal(fromText.travellers, 3)
})

/* ---------------- Normalize + booking seema ---------------- */

test('normalize: garbage par nakli plan nahi, booking booked=false hi sach', () => {
  assert.equal(normalizeTravelPlan(null), null)
  assert.equal(normalizeTravelPlan({ mode: 'train' }), null)
  assert.equal(normalizeTravelPlan({ id: 'p1', mode: 'rocket' }), null)
  const plan = normalizeTravelPlan({
    id: 'p1', mode: 'hotel', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 2, status: 'planned',
    options: [{ name: 'Hotel X', mode: 'hotel', price_inr: null }],
  })
  assert.equal(plan?.options[0].price_inr, null)
  assert.equal(plan?.selected_option, null)
  assert.equal(plan?.selected_option_index, null)

  // Pasand snapshot hai, id nahi: index snapshot milakar niklega.
  const sasti = {
    name: 'Sasti Train', mode: 'train', departure_text: '06:00',
    arrival_text: '13:05', duration_minutes: 425, price_inr: 900,
    rating: 3.9, source_url: null, source_text: null,
  }
  const tez = { ...sasti, name: 'Tez Train', price_inr: 2400 }
  const selected = normalizeTravelPlan({
    id: 'p1', mode: 'train', origin: 'Delhi', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 1, status: 'selected',
    options: [sasti, tez], selected_option: tez,
    reminder_id: 'r1', bill_id: null,
  })
  assert.equal(selected?.selected_option?.name, 'Tez Train')
  assert.equal(selected?.selected_option_index, 1)
  assert.equal(selected?.reminder_id, 'r1')
  // Options ka kram/ginti kabhi nahi badalta — duplicate bhi rahenge,
  // warna index galat option par lagega.
  const dup = normalizeTravelPlan({
    id: 'p1', mode: 'train', origin: 'Delhi', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 1, status: 'options_ready',
    options: [sasti, sasti], selected_option: null,
  })
  assert.equal(dup?.options.length, 2)
  // Ek bhi option row kharab ho to poora plan jawab kharab hai.
  assert.equal(normalizeTravelPlan({
    id: 'p1', mode: 'train', origin: 'Delhi', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 1, status: 'options_ready',
    options: [sasti, { mode: 'train' }], selected_option: null,
  }), null)

  // Compare: index wale options + salah + notes, jaisa backend deta hai.
  const compare = normalizeTravelCompare({
    plan_id: 'p1', budget_inr: 2000,
    options: [
      { index: 0, option: sasti, within_budget: true, over_budget_by_inr: null },
      { index: 1, option: tez, within_budget: false, over_budget_by_inr: 400 },
    ],
    within_budget_indexes: [0], over_budget_indexes: [1],
    cheapest: {
      index: 0, name: 'Sasti Train', reason: 'Sabse kam keemat hai.',
      price_inr: 900, duration_minutes: 425, rating: 3.9,
    },
    fastest: null, most_comfortable: null,
    notes: ['Ek option ki rating nahi mili.'],
  })
  assert.equal(compare?.cheapest?.index, 0)
  assert.equal(compare?.options[1].within_budget, false)
  assert.equal(compare?.options[1].over_budget_by_inr, 400)
  assert.deepEqual(compare?.within_budget_indexes, [0])
  assert.equal(compare?.notes.length, 1)
  assert.equal(normalizeTravelCompare({ options: [] }), null)
  assert.equal(normalizeTravelCompare(null), null)

  // Booking-intent: summary + token dono chahiye, warna null.
  const intent = normalizeTravelBookingIntent({
    plan_id: 'p1', summary: 'Delhi se Jaipur train, pasand Tez Train.',
    mode: 'train', origin: 'Delhi', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 1, selected_option: tez,
    price_inr: 2400, confirm_token: 'tok-123',
    confirm_expires_at: '2027-01-15T04:30:00.000Z',
    booking_execution: false, payment_execution: false,
    next_step: 'Confirm karo.',
  })
  assert.equal(intent?.confirm_token, 'tok-123')
  assert.equal(intent?.booking_execution, false)
  const summary = travelBookingIntentSummary(intent!)
  assert.match(summary, /Tez Train/)
  assert.match(summary, /asli booking\/payment yahan nahi hoga/)
  assert.equal(summary.includes('tok-123'), false)
  assert.equal(normalizeTravelBookingIntent({
    plan_id: 'p1', summary: 'x', mode: 'train',
  }), null)

  const attempt = normalizeTravelBookingAttempt({
    plan_id: 'p1', booked: false, status: 'not_configured',
    booking_execution: false, payment_execution: false,
    selected_option: tez, price_inr: 2400,
    reason: 'Booking provider juda nahi hai.',
    next_step: 'Usi site par khud book karo.',
  })
  assert.equal(attempt?.booked, false)
  const reply = travelBookingReply(attempt!)
  assert.match(reply, /^Booking nahi hui hai/)
  assert.match(reply, /not_configured/)
  assert.match(reply, /Paisa kahin nahi gaya/)
  assert.match(TRAVEL_BOOKING_LIMIT_NOTE, /asli booking\/payment yahan nahi hoga/)
  assert.equal(normalizeTravelBookingAttempt({}), null)
  assert.equal(normalizeTravelBookingAttempt(null), null)

  // Reminder/expense jawab: created pehchano, garbage par null.
  const reminder = normalizeTravelReminderLink({
    plan_id: 'p1', reminder_id: 'r1', created: true,
    title: 'Yatra: Delhi se Jaipur', remind_at: '2027-01-14T03:30:00.000Z',
  })
  assert.equal(reminder?.created, true)
  assert.match(travelReminderReply(reminder!, 'kal subah'), /Yaad jud gayi/)
  assert.match(
    travelReminderReply({ ...reminder!, created: false }, null),
    /pehle se judi hai/)
  assert.equal(normalizeTravelReminderLink({ plan_id: 'p1' }), null)

  const expense = normalizeTravelExpenseNote({
    plan_id: 'p1', bill_id: 'b1', created: true,
    name: 'Yatra kharch: Jaipur (train)', amount_inr: 2400,
    due_date: '2027-01-15', note: 'Kharch note hai.',
  })
  assert.equal(expense?.bill_id, 'b1')
  assert.match(travelExpenseReply(expense!), /Kharch note ho gaya/)
  assert.match(travelExpenseReply(expense!), /₹2,400/)
  const noAmount = normalizeTravelExpenseNote({
    plan_id: 'p1', bill_id: 'b1', created: false,
    name: 'Yatra kharch', amount_inr: null, due_date: '2027-01-15',
    note: null,
  })
  assert.match(travelExpenseReply(noAmount!), /pehle se hai/)
  assert.match(travelExpenseReply(noAmount!), /rakam khaali rakhi hai/)
  assert.equal(normalizeTravelExpenseNote({ plan_id: 'p1' }), null)
})

/* ---------------- Fixture backend flow ---------------- */

function harness(
  handler: (url: string, method: string, body: string | undefined) => Response,
  token: string | null = 'test-token',
) {
  const calls: Array<{ url: string; method: string; body?: string }> = []
  const tokenProvider: TokenProvider = {
    get: async () => token, set: async () => {}, clear: async () => {},
  }
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test', tokenProvider,
    customFetch: async (input, init) => {
      const url = typeof input === 'string' ? input : (input as Request).url
      calls.push({ url, method: init?.method || 'GET', body: init?.body as string | undefined })
      return handler(url, init?.method || 'GET', init?.body as string | undefined)
    },
  })
  return { client, calls }
}

test('fixture backend: plan/options/tulna/pasand/booking seema/yaad/kharch/band poora flow', async () => {
  // Fixture backend asal backend contract bolta hai: option bina id,
  // pasand snapshot, select index se, booking token flow, reminder/
  // expense sirf confirmed, expense jawab plan nahi bill record.
  const plan: Record<string, unknown> = {
    id: 'p1', mode: 'train', origin: 'Delhi', destination: 'Mumbai',
    travel_date: '2027-01-15', return_date: null, travellers: 2,
    nights: null, budget_inr: 5000, status: 'draft',
    options: [], selected_option: null, reminder_id: null, bill_id: null,
    created_at: '2026-12-25T04:30:00.000Z',
    updated_at: '2026-12-25T04:30:00.000Z',
  }
  const { client, calls } = harness((url, method, body) => {
    const payload = body ? JSON.parse(body) : {}
    if (url.endsWith('/v1/travel/plans') && method === 'POST') {
      assert.deepEqual(Object.keys(payload).sort(), [
        'budget_inr', 'confirmed', 'destination', 'mode', 'origin',
        'travel_date', 'travellers',
      ])
      assert.equal(payload.confirmed, true)
      assert.equal(payload.origin, 'Delhi')
      return Response.json(plan, { status: 201 })
    }
    if (url.endsWith('/v1/travel/plans') && method === 'GET') {
      return Response.json({ plans: [plan] })
    }
    if (url.endsWith('/v1/travel/plans/p1') && method === 'GET') {
      return Response.json(plan)
    }
    if (url.endsWith('/v1/travel/plans/p1/options') && method === 'POST') {
      assert.equal(payload.options.length, 2)
      assert.equal(payload.options[1].price_inr, null)
      // Option ke saath id kabhi nahi jati — backend me hoti hi nahi.
      assert.equal('id' in payload.options[0], false)
      plan.options = payload.options
      plan.status = 'options_ready'
      return Response.json(plan)
    }
    if (url.endsWith('/v1/travel/plans/p1/compare') && method === 'GET') {
      const options = plan.options as Array<Record<string, unknown>>
      return Response.json({
        plan_id: 'p1', budget_inr: 5000,
        options: options.map((row, index) => ({
          index, option: row,
          within_budget: index === 0 ? true : null,
          over_budget_by_inr: null,
        })),
        within_budget_indexes: [0], over_budget_indexes: [],
        cheapest: {
          index: 0, name: options[0].name,
          reason: 'Sabse kam keemat hai.',
          price_inr: options[0].price_inr,
          duration_minutes: options[0].duration_minutes,
          rating: options[0].rating,
        },
        fastest: null, most_comfortable: null,
        notes: ['Ek option ki keemat nahi mili.'],
      })
    }
    if (url.endsWith('/v1/travel/plans/p1/select') && method === 'POST') {
      // Sirf option_index + confirmed — option_id kabhi nahi.
      assert.deepEqual(payload, { option_index: 0, confirmed: true })
      plan.selected_option = (plan.options as unknown[])[0]
      plan.status = 'selected'
      return Response.json(plan)
    }
    if (url.endsWith('/v1/travel/plans/p1/booking-intent') && method === 'POST') {
      // Body khaali {} hai — option/confirmed kuch nahi jata.
      assert.deepEqual(payload, {})
      return Response.json({
        plan_id: 'p1',
        summary: 'Delhi se Mumbai train, pasand Rajdhani.',
        mode: 'train', origin: 'Delhi', destination: 'Mumbai',
        travel_date: '2027-01-15', return_date: null, travellers: 2,
        nights: null, budget_inr: 5000,
        selected_option: plan.selected_option, price_inr: 1999,
        confirm_token: 'tok-fixture',
        confirm_expires_at: '2027-01-15T04:40:00.000Z',
        booking_execution: false, payment_execution: false,
        next_step: 'Summary dekh kar confirm karo.',
      })
    }
    if (url.endsWith('/v1/travel/plans/p1/booking-attempt') && method === 'POST') {
      assert.deepEqual(payload, { confirm_token: 'tok-fixture' })
      return Response.json({
        plan_id: 'p1', booked: false, status: 'not_configured',
        booking_execution: false, payment_execution: false,
        selected_option: plan.selected_option, price_inr: 1999,
        reason: 'Booking provider juda nahi hai.',
        next_step: 'Usi site par khud book karo.',
      })
    }
    if (url.endsWith('/v1/travel/plans/p1/reminder-link') && method === 'POST') {
      // Sirf confirmed — remind_at/title frontend bhejta hi nahi.
      assert.deepEqual(payload, { confirmed: true })
      plan.reminder_id = 'r1'
      return Response.json({
        plan_id: 'p1', reminder_id: 'r1', created: true,
        title: 'Yatra: Delhi se Mumbai (train)',
        remind_at: '2027-01-14T03:30:00.000Z',
      })
    }
    if (url.endsWith('/v1/travel/plans/p1/expense-note') && method === 'POST') {
      // Sirf confirmed — note/amount frontend bhejta hi nahi.
      assert.deepEqual(payload, { confirmed: true })
      plan.bill_id = 'b1'
      return Response.json({
        plan_id: 'p1', bill_id: 'b1', created: true,
        name: 'Yatra kharch: Mumbai (train)', amount_inr: 1999,
        due_date: '2027-01-15', note: 'Kharch note hai.',
      })
    }
    if (url.endsWith('/v1/travel/plans/p1/cancel') && method === 'POST') {
      assert.deepEqual(payload, { confirmed: true })
      plan.status = 'cancelled'
      return Response.json(plan)
    }
    return Response.json({}, { status: 404 })
  })

  const created = await client.createTravelPlan({
    mode: 'train', origin: 'Delhi', destination: 'Mumbai',
    travel_date: '2027-01-15', travellers: 2, budget_inr: 5000,
  }, { confirmed: true })
  assert.equal(created.id, 'p1')
  assert.equal((await client.listTravelPlans()).length, 1)
  assert.equal((await client.getTravelPlan('p1')).destination, 'Mumbai')

  const captured = captureTravelOptions(fixture('travel-train.html'), {
    mode: 'train', sourceUrl: 'https://example.invalid/search',
  }).slice(0, 2)
  captured[1] = { ...captured[1], price_inr: null }
  const withOptions = await client.addTravelOptions(
    'p1', captured, { confirmed: true })
  assert.equal(withOptions.options.length, 2)
  assert.equal(withOptions.options[1].price_inr, null)
  assert.equal(withOptions.selected_option, null)

  const compare = await client.compareTravelPlan('p1')
  assert.equal(compare.plan_id, 'p1')
  assert.equal(compare.cheapest?.index, 0)
  assert.equal(compare.options[0].within_budget, true)
  assert.deepEqual(compare.within_budget_indexes, [0])

  const selected = await client.selectTravelOption(
    'p1', 0, { confirmed: true })
  assert.equal(selected.selected_option?.name, captured[0].name)
  assert.equal(selected.selected_option_index, 0)

  const intent = await client.travelBookingIntent('p1')
  assert.equal(intent.confirm_token, 'tok-fixture')
  assert.equal(intent.booking_execution, false)
  assert.equal(intent.payment_execution, false)
  const attempt = await client.travelBookingAttempt(
    'p1', intent.confirm_token, { confirmed: true })
  assert.equal(attempt.booked, false)
  assert.equal(attempt.status, 'not_configured')
  assert.match(travelBookingReply(attempt), /Booking nahi hui hai/)

  const reminder = await client.linkTravelReminder(
    'p1', { confirmed: true })
  assert.equal(reminder.created, true)
  assert.equal(reminder.reminder_id, 'r1')
  const expense = await client.addTravelExpenseNote(
    'p1', { confirmed: true })
  assert.equal(expense.bill_id, 'b1')
  assert.equal(expense.amount_inr, 1999)
  const cancelled = await client.cancelTravelPlan('p1', { confirmed: true })
  assert.equal(cancelled.status, 'cancelled')
  assert.equal(calls.some((call) => call.url.includes('/v1/auth/register')), false)
  // Kisi bhi request me purane contract ke field nahi gaye.
  const bodies = calls.map((call) => call.body || '').join(' ')
  assert.equal(bodies.includes('option_id'), false)
  assert.equal(bodies.includes('remind_at'), false)
})

test('confirmation bina koi badlaav nahi — request bheji hi nahi jati', async () => {
  const { client, calls } = harness(() => Response.json({}))
  const gate = { confirmed: false }
  await assert.rejects(client.createTravelPlan({
    mode: 'train', origin: 'Delhi', destination: 'Mumbai',
    travel_date: '2027-01-15', travellers: 1,
  }, gate), /confirm/)
  await assert.rejects(client.addTravelOptions('p1', [
    option({ name: 'Train X', price_inr: 100 }),
  ], gate), /confirm/)
  await assert.rejects(client.selectTravelOption('p1', 0, gate), /confirm/)
  // Booking-attempt pakki haan + token dono mangta hai.
  await assert.rejects(
    client.travelBookingAttempt('p1', 'tok', gate), /confirm/)
  await assert.rejects(
    client.travelBookingAttempt('p1', '', { confirmed: true }), /summary/)
  await assert.rejects(client.linkTravelReminder('p1', gate), /confirm/)
  await assert.rejects(client.addTravelExpenseNote('p1', gate), /confirm/)
  await assert.rejects(client.cancelTravelPlan('p1', gate), /confirm/)
  // Index seema se bahar ho to bhi request nahi jati.
  await assert.rejects(
    client.selectTravelOption('p1', -1, { confirmed: true }), /option/)
  await assert.rejects(
    client.selectTravelOption('p1', 30, { confirmed: true }), /option/)
  await assert.rejects(
    client.selectTravelOption('p1', 1.5, { confirmed: true }), /option/)
  assert.equal(calls.length, 0)
})

test('options bhejte waqt backend seema: 10-wali rating aur http link null', async () => {
  const bodies: string[] = []
  const { client } = harness((url, method, body) => {
    bodies.push(body || '')
    return Response.json({
      id: 'p1', mode: 'hotel', origin: null, destination: 'Jaipur',
      travel_date: '2027-01-15', return_date: null, travellers: 1,
      nights: 2, budget_inr: null, status: 'options_ready',
      options: JSON.parse(body || '{}').options,
      selected_option: null, reminder_id: null, bill_id: null,
      created_at: null, updated_at: null,
    })
  })
  await client.addTravelOptions('p1', [
    option({
      name: 'Amber Fort View Hotel', mode: 'hotel', price_inr: 5999,
      rating: 8.4, source_url: 'http://example.invalid/stay/amber',
    }),
    option({
      name: 'Hotel Gulab Niwas', mode: 'hotel', price_inr: 2499,
      rating: 4.3, source_url: 'https://example.invalid/stay/gulab',
    }),
  ], { confirmed: true })
  const sent = JSON.parse(bodies[0]).options
  // 8.4 rating backend seema (0..5) se bahar hai — scale badalkar
  // nakli rating nahi bani, null gaya. http link bhi null gaya warna
  // poora batch 422 par ruk jata.
  assert.equal(sent[0].rating, null)
  assert.equal(sent[0].source_url, null)
  assert.equal(sent[1].rating, 4.3)
  assert.equal(sent[1].source_url, 'https://example.invalid/stay/gulab')
})

test('token na ho to imaandaar AuthError — chupke se naya account kabhi nahi', async () => {
  const { client, calls } = harness(() => Response.json({}), null)
  await assert.rejects(client.listTravelPlans(), AuthError)
  await assert.rejects(client.createTravelPlan({
    mode: 'hotel', destination: 'Jaipur',
    travel_date: '2027-01-15', travellers: 1,
  }, { confirmed: true }), AuthError)
  assert.equal(calls.length, 0)
})

/* ---------------- Wiring ---------------- */

test('wiring: panel App/SaarthiPanel me, brain+rules raasta, capture host', () => {
  const app = source('src/App.tsx')
  assert.match(app, /<TravelPanel/)
  assert.match(app, /case 'travel':/)
  assert.match(app, /travelIntentFromText\(question\)/)
  assert.match(app, /handlePendingTravel/)
  assert.match(app, /kind: 'capture_travel'/)
  assert.match(app, /onPlanCreated/)
  const panel = source('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /\{travelPanel\}/)
  const travelPanel = source('src/components/saarthi/TravelPanel.tsx')
  assert.match(travelPanel, /TRAVEL_BOOKING_LIMIT_NOTE/)
  assert.match(travelPanel, /Maine suna ye, sahi hai\?/)
  assert.match(travelPanel, /Is page se options padho/)
  assert.match(travelPanel, /Tulna salah/)
  assert.match(travelPanel, /travelBookingReply/)
  const electron = source('electron/main.ts')
  assert.match(electron, /capture_travel/)
  assert.match(electron, /captureTravelOptionsInPage/)
  const worker = source('extension/worker.ts')
  assert.match(worker, /capture_travel/)
  assert.match(worker, /captureTravelOptionsInPage/)
  const api = source('src/services/apiClient.ts')
  const travelSection = api.slice(api.indexOf('// ---- Yatra'))
  assert.equal(travelSection.includes('await this.bootstrapAuth'), false)
  assert.match(travelSection, /this\.tokenProvider\.get\(\)/)
  // Backend exact contract: index se pasand, token se attempt,
  // reminder/expense sirf confirmed — purane field kahin nahi.
  assert.match(travelSection, /option_index: optionIndex/)
  assert.match(travelSection, /confirm_token: token/)
  assert.equal(travelSection.includes('option_id'), false)
  assert.match(travelPanel, /Booking summary dekho/)
  assert.match(travelPanel, /travelBookingIntentSummary/)
  assert.equal(travelPanel.includes('selected_option_id'), false)
  assert.equal(travelPanel.includes('backend id nahi hai'), false)
})
