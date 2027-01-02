import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  answerBillQuery, answerReminderList, billDraftFromBrain, billDraftFromText,
  billDraftSummary, billDueInfo, dueNotifications, isNoAnswer, isYesAnswer,
  istParts, istToUtcMs, parseHinglishWhen, plainDateLabel, plainWhenLabel,
  reminderBillIntentFromText, reminderDraftFromBrain, reminderDraftFromText,
  reminderDraftSummary, reminderTitleFromText, sortBills, sortReminders,
} from '../src/utils/reminderBill.ts'
import {
  BILL_NO_PAYMENT_NOTE, normalizeBill, normalizeReminder,
  type BillRead, type ReminderRead,
} from '../src/types/reminderBill.ts'
import { ShoppingApiClient, AuthError, type TokenProvider } from '../src/services/apiClient.ts'
import { decideBrainTurn, normalizeBrainRoute, autoWorkflowReason } from '../src/services/brainTurn.ts'
import type { BrainRouteResponse } from '../src/types/workflow.ts'

const source = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

// Sthir "abhi": shukravaar 25 December 2026, subah 10 baje IST.
const NOW = istToUtcMs(2026, 12, 25, 10, 0)
const istIso = (y: number, m: number, d: number, h: number, min = 0) =>
  new Date(istToUtcMs(y, m, d, h, min)).toISOString()

/* ---------------- Hinglish samay parse ---------------- */

test('samay parse: kal/parso/aaj, subah-shaam-raat, IST hisaab pakka', () => {
  assert.deepEqual(parseHinglishWhen('kal subah 9 baje doctor ki yaad dila dena', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 9), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('parso shaam 6:30 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 27, 18, 30), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('aaj raat 9 baje dawai ki yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 25, 21), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('kal dopahar 1 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 13), recurrence: 'none' })
  // Hindi number + saade/sava/paune
  assert.deepEqual(parseHinglishWhen('kal subah nau baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 9), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('kal subah saade nau baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 9, 30), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('kal shaam paune saat baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 18, 45), recurrence: 'none' })
  // am/pm aur 24-ghante wala samay saaf hai
  assert.deepEqual(parseHinglishWhen('kal 9 am yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 9), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('kal 21 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 21), recurrence: 'none' })
  // Tareekh: is mahine ki beet gayi to agle mahine ki (summary me dikhega)
  assert.deepEqual(parseHinglishWhen('15 tareekh subah 9 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2027, 1, 15, 9), recurrence: 'none' })
  assert.deepEqual(parseHinglishWhen('28 December subah 9 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 28, 9), recurrence: 'none' })
})

test('samay parse: har somvaar/har roz/har mahine dohraav', () => {
  // 25 Dec 2026 shukravaar hai, agla somvaar 28 Dec.
  assert.deepEqual(parseHinglishWhen('har somvaar subah 10 baje meeting ki yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 28, 10), recurrence: 'weekly' })
  assert.deepEqual(parseHinglishWhen('somvaar ko subah 10 baje yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 28, 10), recurrence: 'none' })
  // Aaj ka samay baaki hai to har roz aaj se, beet gaya to kal se.
  assert.deepEqual(parseHinglishWhen('har roz raat 9 baje dawai ki yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 25, 21), recurrence: 'daily' })
  assert.deepEqual(parseHinglishWhen('har roz subah 8 baje dawai ki yaad dilana', NOW),
    { ok: true, remindAt: istIso(2026, 12, 26, 8), recurrence: 'daily' })
  assert.deepEqual(parseHinglishWhen('har mahine ki 5 tareekh subah 9 baje bill ki yaad dilana', NOW),
    { ok: true, remindAt: istIso(2027, 1, 5, 9), recurrence: 'monthly' })
})

test('adhura/galat/beeta samay: sawaal poochho, andaza kabhi nahi', () => {
  const noTime = parseHinglishWhen('kal doctor ki yaad dila dena', NOW)
  assert.equal(noTime.ok, false)
  if (!noTime.ok) {
    assert.equal(noTime.missing, 'time')
    assert.match(noTime.question, /Kitne baje/)
  }
  const ambiguous = parseHinglishWhen('kal 9 baje doctor ki yaad dila dena', NOW)
  assert.equal(ambiguous.ok, false)
  if (!ambiguous.ok) {
    assert.equal(ambiguous.missing, 'ampm')
    assert.match(ambiguous.question, /subah ya shaam/)
  }
  const past = parseHinglishWhen('aaj subah 9 baje yaad dilana', NOW)
  assert.equal(past.ok, false)
  if (!past.ok) assert.equal(past.missing, 'past')
  const invalid = parseHinglishWhen('kal subah 25 baje yaad dilana', NOW)
  assert.equal(invalid.ok, false)
  const weeklyNoDay = parseHinglishWhen('har hafte subah 9 baje yaad dilana', NOW)
  assert.equal(weeklyNoDay.ok, false)
  if (!weeklyNoDay.ok) assert.match(weeklyNoDay.question, /kis din/)
  const monthlyNoDay = parseHinglishWhen('har mahine subah 9 baje yaad dilana', NOW)
  assert.equal(monthlyNoDay.ok, false)
  if (!monthlyNoDay.ok) assert.match(monthlyNoDay.question, /kaunsi tareekh/)
})

test('plain bhasha: kal subah 9 baje, tareekh, IST hamesha', () => {
  assert.equal(plainWhenLabel(istIso(2026, 12, 26, 9), NOW), 'kal subah 9 baje')
  assert.equal(plainWhenLabel(istIso(2026, 12, 25, 18, 30), NOW), 'aaj shaam 6:30 baje')
  assert.equal(plainWhenLabel(istIso(2026, 12, 27, 22), NOW), 'parso raat 10 baje')
  assert.equal(plainWhenLabel(istIso(2026, 12, 28, 9), NOW), 'somvaar, 28 December, subah 9 baje')
  assert.equal(plainDateLabel('2026-12-25', NOW), 'aaj (shukravaar, 25 December)')
  assert.equal(plainDateLabel('2026-12-26', NOW), 'kal (shanivaar, 26 December)')
  assert.match(plainDateLabel('2026-12-23', NOW), /2 din pehle due tha/)
  // UTC samay bhi IST me hi dikhega: 03:30 UTC = subah 9 IST.
  assert.equal(plainWhenLabel('2026-12-26T03:30:00.000Z', NOW), 'kal subah 9 baje')
  assert.equal(istParts(NOW).weekday, 5)
})

test('title nikalo: samay wale shabd hate, asal baat bachi', () => {
  assert.equal(reminderTitleFromText('kal subah 9 baje doctor ki yaad dila dena'), 'Doctor')
  assert.equal(reminderTitleFromText('har roz raat 9 baje dawai khane ki yaad dilana'), 'Dawai khane')
  assert.equal(reminderTitleFromText('kal subah 9 baje yaad dila dena'), null)
  const draft = reminderDraftFromText('kal subah 9 baje doctor ki yaad dila dena', NOW)
  assert.equal(draft.ok, true)
  if (draft.ok) {
    assert.equal(draft.draft.title, 'Doctor')
    assert.match(reminderDraftSummary(draft.draft, NOW), /kal subah 9 baje/)
    assert.match(reminderDraftSummary(draft.draft, NOW), /Sahi hai\?/)
  }
})

/* ---------------- Baat pehchan ---------------- */

test('intent pehchan: reminder/bill, mana kiya kaam nahi, shopping nahi', () => {
  assert.deepEqual(reminderBillIntentFromText('kal subah 9 baje doctor ki yaad dila dena'),
    { kind: 'create_reminder' })
  assert.deepEqual(reminderBillIntentFromText('mere reminder dikhao'), { kind: 'list_reminders' })
  assert.deepEqual(reminderBillIntentFromText('bijli ka bill kitna hai, kab due hai?'),
    { kind: 'bill_query' })
  assert.deepEqual(reminderBillIntentFromText('bijli bill 850 rupaye 15 tareekh due hai, jod do'),
    { kind: 'add_bill' })
  assert.equal(reminderBillIntentFromText('reminder mat lagao'), null)
  assert.equal(reminderBillIntentFromText('10,000 ke andar ghadi dilwao'), null)
  assert.equal(reminderBillIntentFromText('mujhe daant me dard hai, doctor suggest karo'), null)
})

test('haan/na pehchan pakki hai', () => {
  assert.equal(isYesAnswer('haan'), true)
  assert.equal(isYesAnswer('sahi hai'), true)
  assert.equal(isYesAnswer('pakka'), true)
  assert.equal(isYesAnswer('kal subah'), false)
  assert.equal(isNoAnswer('nahi'), true)
  assert.equal(isNoAnswer('rehne do'), true)
  assert.equal(isNoAnswer('haan nahi'), false)
})

/* ---------------- Bill draft + chetaavni + grounded jawab ---------------- */

test('bill draft: rakam/tareekh boli ho tabhi, na ho to invent nahi', () => {
  const draft = billDraftFromText('bijli bill 850 rupaye 15 tareekh due hai, har mahine jod do', NOW)
  assert.equal(draft.ok, true)
  if (draft.ok) {
    assert.equal(draft.draft.name, 'Bijli ka bill')
    assert.equal(draft.draft.amountInr, 850)
    assert.equal(draft.draft.dueDate, '2027-01-15')
    assert.equal(draft.draft.recurrence, 'monthly')
    assert.match(billDraftSummary(draft.draft, NOW), /₹850/)
    assert.match(billDraftSummary(draft.draft, NOW), /Paisa yahan se nahi jayega/)
  }
  const noAmount = billDraftFromText('jio recharge 28 tareekh ko khatm hoga, yaad rakhna jod do', NOW)
  assert.equal(noAmount.ok, true)
  if (noAmount.ok) {
    assert.equal(noAmount.draft.kind, 'recharge')
    assert.equal(noAmount.draft.amountInr, null)
    assert.match(billDraftSummary(noAmount.draft, NOW), /rakam note nahi hai/)
  }
  const noDue = billDraftFromText('bijli bill jod do', NOW)
  assert.equal(noDue.ok, false)
  if (!noDue.ok) assert.match(noDue.question, /kab due/)
})

const bill = (patch: Partial<BillRead>): BillRead => ({
  id: 'b1', name: 'Bijli ka bill', kind: 'bill', amount_inr: 850,
  due_date: '2026-12-26', recurrence: 'monthly', note: null,
  status: 'pending', created_at: null, ...patch,
})

test('bill due chetaavni: beeta/aaj/kal/nazdeek/door/bhara', () => {
  assert.equal(billDueInfo(bill({ due_date: '2026-12-23' }), NOW).level, 'overdue')
  assert.match(billDueInfo(bill({ due_date: '2026-12-23' }), NOW).warning || '', /2 din pehle/)
  assert.equal(billDueInfo(bill({ due_date: '2026-12-25' }), NOW).level, 'today')
  assert.equal(billDueInfo(bill({ due_date: '2026-12-26' }), NOW).level, 'tomorrow')
  assert.equal(billDueInfo(bill({ due_date: '2026-12-28' }), NOW).level, 'soon')
  assert.equal(billDueInfo(bill({ due_date: '2027-01-15' }), NOW).warning, null)
  assert.equal(billDueInfo(bill({ status: 'paid', due_date: '2026-12-20' }), NOW).warning, null)
})

test('list kram aur grounded jawab: rakam invent kabhi nahi', () => {
  const bills = [
    bill({ id: 'paid', name: 'Pani ka bill', status: 'paid', due_date: '2026-12-20' }),
    bill({ id: 'later', name: 'Jio recharge', kind: 'recharge', amount_inr: 299, due_date: '2026-12-28' }),
    bill({ id: 'soon', due_date: '2026-12-26' }),
  ]
  assert.deepEqual(sortBills(bills).map((row) => row.id), ['soon', 'later', 'paid'])
  const answer = answerBillQuery(bills, 'bijli ka bill kitna hai', NOW)
  assert.match(answer, /₹850/)
  assert.match(answer, /kal/)
  assert.match(answer, /Paisa yahan se nahi jata/)
  const noAmount = answerBillQuery([bill({ amount_inr: null })], 'bill kitna hai', NOW)
  assert.match(noAmount, /rakam note nahi hai/)
  assert.doesNotMatch(noAmount, /₹\d/)
  const empty = answerBillQuery([], 'bill kitna hai', NOW)
  assert.match(empty, /invent nahi karungi/)
})

const reminder = (patch: Partial<ReminderRead>): ReminderRead => ({
  id: 'r1', title: 'Doctor', remind_at: istIso(2026, 12, 26, 9),
  recurrence: 'none', note: null, status: 'active',
  next_remind_at: null, created_at: null, ...patch,
})

test('reminder list kram aur jawab', () => {
  const rows = [
    reminder({ id: 'done', status: 'done', remind_at: istIso(2026, 12, 25, 11) }),
    reminder({ id: 'later', title: 'Meeting', remind_at: istIso(2026, 12, 28, 10) }),
    reminder({ id: 'soon', remind_at: istIso(2026, 12, 26, 9) }),
  ]
  assert.deepEqual(sortReminders(rows).map((row) => row.id), ['soon', 'later', 'done'])
  const answer = answerReminderList(rows, NOW)
  assert.match(answer, /Aane wale 2 reminder/)
  assert.match(answer, /Doctor — kal subah 9 baje/)
  assert.match(answerReminderList([], NOW), /koi aane wala reminder nahi/)
})

test('samay par notification: ek baar hi, bhara/band kabhi nahi', () => {
  const reminders = [
    reminder({ id: 'due', title: 'Dawai', remind_at: istIso(2026, 12, 25, 9) }),
    reminder({ id: 'future', remind_at: istIso(2026, 12, 26, 9) }),
    reminder({ id: 'done', status: 'done', remind_at: istIso(2026, 12, 25, 8) }),
  ]
  const bills = [
    bill({ id: 'today', due_date: '2026-12-25' }),
    bill({ id: 'paid', status: 'paid', due_date: '2026-12-24' }),
    bill({ id: 'far', due_date: '2027-01-15' }),
  ]
  const first = dueNotifications(reminders, bills, NOW)
  assert.equal(first.length, 2)
  assert.match(first[0].title, /Dawai/)
  assert.match(first[1].body, /Paisa yahan se nahi jata/)
  const shown = new Set(first.map((item) => item.key))
  assert.equal(dueNotifications(reminders, bills, NOW, shown).length, 0)
})

/* ---------------- Brain slots prathmikta ---------------- */

test('brain slots prathmik: title/samay brain ka, gayab hissa parse se', () => {
  const brain = {
    route: 'reminder', intent: 'create_reminder',
    slots: { reminder_title: 'Doctor appointment', remind_at: istIso(2026, 12, 27, 11), recurrence: 'weekly' },
  }
  const draft = reminderDraftFromBrain(brain, 'kal subah 9 baje doctor ki yaad dila dena', NOW)
  assert.equal(draft.ok, true)
  if (draft.ok) {
    assert.equal(draft.draft.title, 'Doctor appointment')
    assert.equal(draft.draft.remindAt, istIso(2026, 12, 27, 11))
    assert.equal(draft.draft.recurrence, 'weekly')
    assert.equal(draft.draft.source, 'brain')
  }
  const partial = reminderDraftFromBrain(
    { intent: 'create_reminder', slots: { reminder_title: 'Doctor' } },
    'kal subah 9 baje yaad dila dena', NOW)
  assert.equal(partial.ok, true)
  if (partial.ok) assert.equal(partial.draft.remindAt, istIso(2026, 12, 26, 9))
  const pastBrain = reminderDraftFromBrain(
    { intent: 'create_reminder', slots: { reminder_title: 'Doctor', remind_at: istIso(2026, 12, 24, 9) } },
    'doctor ki yaad dila dena', NOW)
  assert.equal(pastBrain.ok, false)

  const billDraft = billDraftFromBrain(
    { intent: 'add_bill', slots: { bill_name: 'Bijli ka bill', amount_inr: 920, due_date: '2027-01-15', kind: 'bill' } },
    'bijli bill jod do', NOW)
  assert.equal(billDraft.ok, true)
  if (billDraft.ok) {
    assert.equal(billDraft.draft.amountInr, 920)
    assert.equal(billDraft.draft.dueDate, '2027-01-15')
    assert.equal(billDraft.draft.source, 'brain')
  }
})

const brainRoute = (patch: Partial<BrainRouteResponse>): BrainRouteResponse => ({
  heard: 'test', understood: 'test samjha', route: 'general',
  intent: 'general_chat', reason: 'test', confidence: 0.9,
  brain_source: 'rules_only', ...patch,
} as BrainRouteResponse)

test('brain decision: reminder/bill ek raasta, negated/clarification pehle, workflow nahi', () => {
  assert.deepEqual(
    decideBrainTurn(brainRoute({ route: 'general' as never, intent: 'create_reminder' })),
    { kind: 'reminder_bill', section: 'reminder' })
  assert.deepEqual(
    decideBrainTurn(brainRoute({ intent: 'bill_query' })),
    { kind: 'reminder_bill', section: 'bill' })
  assert.equal(
    decideBrainTurn(brainRoute({ intent: 'create_reminder', negated: true })).kind, 'negated')
  assert.equal(
    decideBrainTurn(brainRoute({ intent: 'create_reminder', clarification_question: 'Kitne baje?' })).kind,
    'clarification')
  assert.equal(autoWorkflowReason(brainRoute({
    intent: 'create_reminder',
    plan: { goal: 'x', skill: 'reminder', status: 'ready', steps: [
      { step_id: '1', title: 't', kind: 'tool', verification: 'v', tool: 'search' },
    ] },
  })), null)
  const normalized = normalizeBrainRoute(brainRoute({
    intent: 'create_reminder',
    slots: { reminder_title: ' Doctor ', remind_at: istIso(2026, 12, 26, 9) } as never,
  }))
  assert.equal(normalized.slots?.reminder_title, 'Doctor')
  assert.equal(normalized.slots?.remind_at, istIso(2026, 12, 26, 9))
})

/* ---------------- Normalize: garbage par nakli nahi ---------------- */

test('normalize: zaroori cheez gayab ho to row nahi banti', () => {
  assert.equal(normalizeReminder({ id: '1', title: 'x' }), null)
  assert.equal(normalizeReminder(null), null)
  assert.equal(normalizeBill({ id: '1', name: 'x', due_date: '15-01-2027' }), null)
  assert.equal(normalizeBill({ id: '1', name: 'x', due_date: '2027-02-30' }), null)
  const ok = normalizeBill({ id: '1', name: 'Bijli', due_date: '2027-01-15', amount_inr: '850' })
  assert.equal(ok?.amount_inr, 850)
  assert.equal(ok?.status, 'pending')
})

/* ---------------- Fixture backend flow ---------------- */

function harness(
  handler: (url: string, method: string, body: string | undefined) => Response,
  token: string | null = 'tok',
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

test('fixture backend: reminder create/list/badlo/ho gaya/mitao poora flow', async () => {
  const rows: Array<Record<string, unknown>> = []
  const { client, calls } = harness((url, method, body) => {
    const payload = body ? JSON.parse(body) : {}
    if (url.endsWith('/v1/reminders') && method === 'POST') {
      const row = { id: 'r1', status: 'active', next_remind_at: payload.remind_at,
        created_at: istIso(2026, 12, 25, 10), note: null, ...payload }
      rows.push(row)
      return Response.json(row, { status: 201 })
    }
    if (url.endsWith('/v1/reminders') && method === 'GET') {
      return Response.json({ reminders: rows })
    }
    if (url.endsWith('/v1/reminders/r1') && method === 'PATCH') {
      Object.assign(rows[0], payload)
      return Response.json(rows[0])
    }
    if (url.endsWith('/v1/reminders/r1/delete') && method === 'POST') {
      assert.equal(payload.confirmed, true)
      rows.splice(0, 1)
      return Response.json({ deleted: true })
    }
    return Response.json({}, { status: 404 })
  })
  const created = await client.createReminder(
    { title: 'Doctor', remind_at: istIso(2026, 12, 26, 9), recurrence: 'none' },
    { confirmed: true })
  assert.equal(created.title, 'Doctor')
  assert.equal((await client.listReminders()).length, 1)
  const done = await client.updateReminder('r1', { status: 'done' })
  assert.equal(done.status, 'done')
  await client.deleteReminder('r1', { confirmed: true })
  assert.equal((await client.listReminders()).length, 0)
  assert.equal(calls.some((call) => call.url.includes('/v1/auth/register')), false)
})

test('fixture backend: bill jodo/list/bhar diya/mitao, rakam khaali to bheja nahi', async () => {
  const rows: Array<Record<string, unknown>> = []
  const { client, calls } = harness((url, method, body) => {
    const payload = body ? JSON.parse(body) : {}
    if (url.endsWith('/v1/bills') && method === 'POST') {
      assert.equal('amount_inr' in payload, false)
      const row = { id: 'b1', status: 'pending', amount_inr: null,
        created_at: istIso(2026, 12, 25, 10), note: null, ...payload }
      rows.push(row)
      return Response.json(row, { status: 201 })
    }
    if (url.endsWith('/v1/bills') && method === 'GET') return Response.json({ bills: rows })
    if (url.endsWith('/v1/bills/b1/mark-paid')) {
      assert.equal(payload.confirmed, true)
      rows[0].status = 'paid'
      return Response.json(rows[0])
    }
    if (url.endsWith('/v1/bills/b1/delete')) {
      assert.equal(payload.confirmed, true)
      rows.splice(0, 1)
      return Response.json({ deleted: true })
    }
    return Response.json({}, { status: 404 })
  })
  const created = await client.createBill(
    { name: 'Bijli ka bill', kind: 'bill', due_date: '2027-01-15', recurrence: 'monthly' },
    { confirmed: true })
  assert.equal(created.amount_inr, null)
  const paid = await client.markBillPaid('b1', { confirmed: true })
  assert.equal(paid.status, 'paid')
  await client.deleteBill('b1', { confirmed: true })
  assert.equal((await client.listBills()).length, 0)
  assert.equal(calls.length, 4)
})

test('bill edit: kind/status payload me nahi, rakam 0 aur lamba naam frontend roke', async () => {
  const { client, calls } = harness((url, method, body) => {
    const payload = body ? JSON.parse(body) : {}
    if (url.endsWith('/v1/bills/b1') && method === 'PATCH') {
      // Backend BillUpdate: name/amount_inr/due_date/recurrence/note hi.
      // kind/status extra=forbid se 422 deta tha.
      assert.deepEqual(Object.keys(payload).sort(),
        ['amount_inr', 'due_date', 'name', 'note', 'recurrence'])
      return Response.json({
        id: 'b1', kind: 'bill', status: 'pending',
        created_at: istIso(2026, 12, 25, 10), ...payload,
      })
    }
    return Response.json({}, { status: 404 })
  })
  const updated = await client.updateBill('b1', {
    name: 'Bijli ka bill', amount_inr: 900, due_date: '2027-01-15',
    recurrence: 'monthly', note: '',
  })
  assert.equal(updated.amount_inr, 900)
  assert.equal(calls.length, 1)

  // Rakam 0 (backend gt=0) aur 200 se lamba naam (backend max 200):
  // request bheje bina frontend rokega.
  const longName = 'x'.repeat(201)
  await assert.rejects(client.createBill(
    { name: 'Bijli', kind: 'bill', amount_inr: 0, due_date: '2027-01-15', recurrence: 'none' },
    { confirmed: true }), /0 se badi/)
  await assert.rejects(client.updateBill('b1', { amount_inr: 0 }), /0 se badi/)
  await assert.rejects(client.createBill(
    { name: longName, kind: 'bill', due_date: '2027-01-15', recurrence: 'none' },
    { confirmed: true }), /200 akshar/)
  await assert.rejects(client.updateBill('b1', { name: longName }), /200 akshar/)
  await assert.rejects(client.createReminder(
    { title: longName, remind_at: istIso(2026, 12, 26, 9), recurrence: 'none' },
    { confirmed: true }), /200 akshar/)
  await assert.rejects(client.updateReminder('r1', { title: longName }), /200 akshar/)
  assert.equal(calls.length, 1)

  // Brain/text se 0 rakam aaye to draft me rakam note hi nahi hoti.
  const brainZero = billDraftFromBrain(
    { intent: 'add_bill', slots: { bill_name: 'Bijli ka bill', amount_inr: 0, due_date: '2027-01-15', kind: 'bill' } },
    'bijli bill jod do', NOW)
  assert.equal(brainZero.ok, true)
  if (brainZero.ok) assert.equal(brainZero.draft.amountInr, null)

  const panel = source('src/components/saarthi/ReminderBillPanel.tsx')
  assert.match(panel, /id="reminder-title"[^>]*maxLength=\{200\}/)
  assert.match(panel, /id="bill-name"[^>]*maxLength=\{200\}/)
  assert.doesNotMatch(panel, /updateBill\(editingBillId, \{[^}]*kind:/)
})

test('confirmation bina create/delete/mark nahi — request bheji hi nahi jati', async () => {
  const { client, calls } = harness(() => Response.json({}))
  await assert.rejects(
    client.createReminder(
      { title: 'Doctor', remind_at: istIso(2026, 12, 26, 9), recurrence: 'none' },
      { confirmed: false }),
    /confirm karna zaroori/)
  await assert.rejects(
    client.createBill(
      { name: 'Bijli', kind: 'bill', due_date: '2027-01-15', recurrence: 'none' },
      { confirmed: false }),
    /confirm karna zaroori/)
  await assert.rejects(client.deleteReminder('r1', { confirmed: false }), /confirm/)
  await assert.rejects(client.markBillPaid('b1', { confirmed: false }), /confirm/)
  await assert.rejects(client.deleteBill('b1', { confirmed: false }), /confirm/)
  assert.equal(calls.length, 0)
})

test('bina token: naya anonymous account nahi, request bheji hi nahi', async () => {
  const { client, calls } = harness(() => Response.json({}), null)
  await assert.rejects(client.listReminders(), AuthError)
  await assert.rejects(
    client.createReminder(
      { title: 'Doctor', remind_at: istIso(2026, 12, 26, 9), recurrence: 'none' },
      { confirmed: true }),
    /naya account chupke se nahi banaya/)
  await assert.rejects(client.listBills(), AuthError)
  await assert.rejects(client.markBillPaid('b1', { confirmed: true }), AuthError)
  assert.equal(calls.length, 0)
})

test('backend garbage/na jude to imaandaar galti, nakli list nahi', async () => {
  const garbage = harness(() => Response.json({ hello: 'world' }))
  await assert.rejects(garbage.client.listReminders(), /nakli list nahi/)
  await assert.rejects(garbage.client.listBills(), /nakli list nahi/)
  const down = harness(() => { throw new Error('connect ECONNREFUSED') })
  await assert.rejects(down.client.listReminders(), /Backend tak baat nahi pahunchi/)
})

/* ---------------- Wiring: panel/App/apiClient sach bolte hain ---------------- */

test('wiring: panel me paisa-na-jane ki saaf baat, payment button nahi', () => {
  const panel = source('src/components/saarthi/ReminderBillPanel.tsx')
  assert.match(panel, /BILL_NO_PAYMENT_NOTE/)
  assert.match(BILL_NO_PAYMENT_NOTE, /paisa yahan se nahi jata/)
  assert.doesNotMatch(panel, /Pay now|Payment karo|Abhi pay|Checkout/)
  assert.match(panel, /Bhar diya/)
  assert.match(panel, /Pakki haan chahiye|pakki haan/)
  assert.match(panel, /dueNotifications/)
  assert.match(panel, /role="alert"/)
})

test('wiring: App pending confirmation brain se pehle, ek hi raasta', () => {
  const app = source('src/App.tsx')
  const pendingAt = app.indexOf('await handlePendingReminderBill(question)')
  const brainAt = app.indexOf('const brainTurn = await beginBrainTurn(question)')
  assert.ok(pendingAt > 0 && brainAt > pendingAt)
  assert.match(app, /case 'reminder_bill':/)
  assert.match(app, /reminderBillIntentFromText\(question\)/)
  assert.match(app, /<ReminderBillPanel/)
  assert.match(app, /reminderBillPanel=\{/)
  const shell = source('src/components/browser/BrowserShell.tsx')
  assert.match(shell, /reminderBillPanel=\{reminderBillPanel\}/)
  const panel = source('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /\{reminderBillPanel\}/)
})

test('wiring: apiClient reminder/bill raaste bootstrapAuth nahi bulate', () => {
  const api = source('src/services/apiClient.ts')
  const start = api.indexOf('Calendar+Reminder aur Bill+Recharge')
  const end = api.indexOf('GET /health se sirf integrations')
  assert.ok(start > 0 && end > start)
  const section = api.slice(start, end)
  assert.doesNotMatch(section, /this\.bootstrapAuth\(\)/)
  assert.doesNotMatch(section, /\/v1\/auth\/register/)
  assert.match(section, /requireConfirmed/)
  assert.match(section, /confirmed: true/)
})
