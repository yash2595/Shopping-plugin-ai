import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ApiError, NetworkError, RateLimitError, ShoppingApiClient, type TokenProvider,
} from '../src/services/apiClient.ts'
import {
  BookingIntegrationFlow, EmailIntegrationFlow, appointmentPayloadFromHealth,
  type BookingIntegrationApi, type EmailIntegrationApi,
} from '../src/services/integrationsFlow.ts'
import {
  advanceEmailSkill, advanceHealthSkill, routeSkill,
  type EmailDraft, type HealthSkillState, type LedgerEntry,
} from '../src/skills/saarthiSkills.ts'
import {
  integrationsStatusLines, sanitizeIntegrationsStatus,
  type AppointmentBookResult, type EmailSendResult,
} from '../src/types/integrations.ts'

// Integrations frontend: backend gate (draft -> confirm summary -> dusra
// confirm -> send/book) fake apiClient/fetch se test hota hai. Asli
// email/booking live NOT VERIFIED hai — backend provider account judne
// par hi live hoga. Render framework nahi hai, isliye App/panel wiring
// source-assertion se bandhi hai; asal render live NOT VERIFIED.

const draft: EmailDraft = {
  recipient: 'hr@example.com',
  subject: 'Leave application',
  body: 'Hello,\n\nMujhe leave ke liye apply karna hai. Kal chhutti chahiye.\n\nDhanyavaad',
}

const SENDER = { sender_provider: 'outlook' as const, sender_from_address: 'yash@company.example' }
const healthState: HealthSkillState = {
  stage: 'summary',
  problem: 'daant me dard',
  specialty: 'Daant ke doctor (dentist)',
  specialtySearch: 'dentist',
  specialtyConfirmed: true,
  area: 'Rohini, Delhi',
  choice: 'Screen par dikha option 1',
  preferredTime: 'kal subah',
  patientName: 'Yash',
  phone: '9876543210',
  history: [],
}

function fakeEmailApi(sendResult: Partial<EmailSendResult> = {}) {
  const calls = { create: [] as unknown[], intent: [] as string[], send: [] as Array<[string, string, string]> }
  const api: EmailIntegrationApi = {
    async createEmailDraft(payload) {
      calls.create.push(payload)
      return {
        id: 'draft-1', recipient_email: payload.recipient_email, subject: payload.subject,
        body_text: payload.body_text, status: 'draft', content_hash: 'hash-1',
        sent_at: null, created_at: '2026-12-21T00:00:00Z', updated_at: '2026-12-21T00:00:00Z',
      }
    },
    async emailConfirmIntent(draftId, sender) {
      calls.intent.push(draftId)
      return {
        draft_id: draftId, recipient_email: draft.recipient, subject: draft.subject,
        body_length: draft.body.length, content_hash: 'hash-1',
        sender_provider: sender.sender_provider, sender_from_address: sender.sender_from_address,
        summary: `Email ${sender.sender_provider} se ${sender.sender_from_address} se ${draft.recipient} ko jayega. Subject: ${draft.subject}.`,
        confirm_token: `token-${calls.intent.length}`,
        expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
      }
    },
    async sendEmail(draftId, confirmToken, idempotencyKey, sender) {
      calls.send.push([draftId, confirmToken, idempotencyKey])
      return {
        draft_id: draftId, attempt_id: 'attempt-1', sent: true, status: 'sent',
        provider: 'smtp', provider_message_id: 'msg-123', error_code: null,
        reason: null, idempotent_replay: false, ...sendResult,
      }
    },
  }
  return { api, calls }
}

function fakeBookingApi(bookResult: Partial<AppointmentBookResult> = {}) {
  const calls = { create: [] as unknown[], intent: [] as string[], book: [] as Array<[string, string, string]> }
  const api: BookingIntegrationApi = {
    async createAppointmentRequest(payload) {
      calls.create.push(payload)
      return {
        id: 'appt-1', provider_name: payload.provider_name, reason: payload.reason ?? null,
        preferred_start: null, preferred_end: null,
        contact_phone: payload.contact_phone ?? null, clinic_phone: null,
        notes: payload.notes ?? null, status: 'requested', confirmation_id: null,
        slot_start: null, slot_end: null,
        created_at: '2026-12-21T00:00:00Z', updated_at: '2026-12-21T00:00:00Z',
      }
    },
    async appointmentConfirmIntent(requestId) {
      calls.intent.push(requestId)
      return {
        appointment_request_id: requestId, provider_name: healthState.choice!,
        preferred_start: null, preferred_end: null, content_hash: 'hash-2',
        summary: `Appointment ${healthState.choice} ke liye book hogi, time pasand kal subah.`,
        confirm_token: `btoken-${calls.intent.length}`,
        expires_at: new Date(Date.now() + 5 * 60_000).toISOString(),
      }
    },
    async bookAppointment(requestId, confirmToken, idempotencyKey) {
      calls.book.push([requestId, confirmToken, idempotencyKey])
      return {
        appointment_request_id: requestId, attempt_id: 'battempt-1', booked: true,
        status: 'booked', provider: 'clinic-api', confirmation_id: 'CONF-789',
        slot_start: '2026-12-22T10:00:00+05:30', slot_end: '2026-12-22T10:30:00+05:30',
        error_code: null, reason: null, next_step: null, idempotent_replay: false,
        ...bookResult,
      }
    },
  }
  return { api, calls }
}

const hooks = () => {
  const ledger: LedgerEntry[] = []
  const statuses: string[] = []
  let seq = 0
  return {
    ledger, statuses,
    emit: (entry: LedgerEntry) => ledger.push(entry),
    onStatus: (status: string) => statuses.push(status),
    idFactory: () => `idem-${++seq}`,
  }
}

test('email safal: preview -> summary -> dusra confirm -> message id ke saath gaya', async () => {
  // Skill gate: preview par "bhej do" sirf prepare hai, sendConfirmed nahi.
  let turn = advanceEmailSkill(null, 'mujhe email draft karna hai')
  turn = advanceEmailSkill(turn.state, 'hr@example.com')
  turn = advanceEmailSkill(turn.state, 'leave application')
  turn = advanceEmailSkill(turn.state, 'kal chhutti chahiye')
  turn = advanceEmailSkill(turn.state, 'bhej do')
  assert.equal(turn.state.stage, 'collect_sender')
  assert.match(turn.reply, /Gmail se karna hai ya Outlook se/)
  turn = advanceEmailSkill(turn.state, 'Outlook se, yash@company.example se')
  assert.equal(turn.prepareSend, true)
  assert.equal(turn.sendConfirmed, undefined)

  const { api, calls } = fakeEmailApi()
  const h = hooks()
  const flow = new EmailIntegrationFlow(api, h)
  const prepared = await flow.prepare(turn.state.draft!, turn.state.sender)
  assert.equal(prepared.ok, true)
  if (prepared.ok) assert.match(prepared.message, /Backend ka confirm summary/)
  assert.match(prepared.message, /dusra aur antim confirm/)
  // Bina dusre confirm ke send call bilkul nahi gayi.
  assert.equal(calls.send.length, 0)
  assert.deepEqual(calls.create, [{
    recipient_email: 'hr@example.com', subject: 'Leave application',
    body_text: turn.state.draft!.body,
  }])

  const outcome = await flow.confirmSend()
  assert.equal(outcome.kind, 'sent')
  assert.equal(outcome.done, true)
  assert.match(outcome.message, /email bhej diya/)
  assert.match(outcome.message, /Message id: msg-123/)
  assert.equal(calls.send.length, 1)
  assert.equal(calls.send[0][1], 'token-1')
  assert.ok(h.ledger.some((e) => e.phase === 'doing' && /bhej rahi hoon/.test(e.message)))
  assert.ok(h.ledger.some((e) => e.phase === 'verified' && /msg-123/.test(e.message)))
  assert.match(h.statuses.at(-1)!, /msg-123/)
})

test('bina prepare/confirm ke send call nahi jaati', async () => {
  const { api, calls } = fakeEmailApi()
  const flow = new EmailIntegrationFlow(api, hooks())
  const outcome = await flow.confirmSend()
  assert.equal(outcome.kind, 'not_prepared')
  assert.equal(calls.send.length, 0)
  assert.equal(calls.create.length, 0)
})

test('email not_configured: stub wala sach, draft copy kar sakte ho', async () => {
  const { api } = fakeEmailApi({
    sent: false, status: 'not_configured', provider: 'stub',
    provider_message_id: null, reason: 'Mail account juda nahi hai.',
  })
  const h = hooks()
  const flow = new EmailIntegrationFlow(api, h)
  await flow.prepare(draft, SENDER)
  const outcome = await flow.confirmSend()
  assert.equal(outcome.kind, 'not_configured')
  assert.equal(outcome.done, false)
  assert.equal(outcome.backToPreview, true)
  assert.match(outcome.message, /Email bheja nahi gaya/)
  assert.match(outcome.message, /account juda nahi hai/)
  assert.match(outcome.message, /copy karke/)
  assert.doesNotMatch(outcome.message, /bhej diya/)
  assert.ok(h.ledger.some((e) => e.phase === 'failed'))
})

test('failed koshish ke baad dobara try: naya confirm, nayi idempotency key', async () => {
  const { api, calls } = fakeEmailApi({
    sent: false, status: 'not_configured', provider_message_id: null,
    reason: 'Mail account juda nahi hai.',
  })
  const flow = new EmailIntegrationFlow(api, hooks())
  await flow.prepare(draft, SENDER)
  await flow.confirmSend()
  await flow.prepare(draft, SENDER)
  await flow.confirmSend()
  assert.equal(calls.create.length, 1)
  assert.equal(calls.intent.length, 2)
  assert.deepEqual(calls.send.map((row) => row[2]), ['idem-1', 'idem-2'])
})

test('booking duplicate click: ek hi book call', async () => {
  const { api, calls } = fakeBookingApi()
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  const slowApi: BookingIntegrationApi = {
    ...api,
    async bookAppointment(...args) {
      await gate
      return api.bookAppointment(...args)
    },
  }
  const flow = new BookingIntegrationFlow(slowApi, hooks())
  await flow.prepare(healthState)
  const first = flow.confirmBook()
  const second = flow.confirmBook()
  assert.equal(first, second)
  release()
  assert.equal((await first).kind, 'booked')
  assert.equal(calls.book.length, 1)
})

test('email failed: wajah saaf dikhti hai, nakli success nahi', async () => {
  const { api } = fakeEmailApi({
    sent: false, status: 'failed', provider_message_id: null,
    error_code: 'SMTP_REJECTED', reason: 'Recipient ka mailbox full hai.',
  })
  const flow = new EmailIntegrationFlow(api, hooks())
  await flow.prepare(draft, SENDER)
  const outcome = await flow.confirmSend()
  assert.equal(outcome.kind, 'failed')
  assert.match(outcome.message, /bheja nahi gaya/)
  assert.match(outcome.message, /mailbox full/)
})

test('duplicate click: ek hi send call, idempotency key sthir', async () => {
  const { api, calls } = fakeEmailApi()
  let release!: () => void
  const gate = new Promise<void>((resolve) => { release = resolve })
  const slowApi: EmailIntegrationApi = {
    ...api,
    async sendEmail(...args) {
      await gate
      return api.sendEmail(...args)
    },
  }
  const flow = new EmailIntegrationFlow(slowApi, hooks())
  await flow.prepare(draft, SENDER)
  const first = flow.confirmSend()
  const second = flow.confirmSend()
  assert.equal(first, second)
  release()
  const outcome = await first
  assert.equal(outcome.kind, 'sent')
  assert.equal(calls.send.length, 1)
})

test('jawab kho jaye to imaandaar unknown, retry par wahi idempotency key', async () => {
  const { api, calls } = fakeEmailApi()
  let attempts = 0
  const flakyApi: EmailIntegrationApi = {
    ...api,
    async sendEmail(...args) {
      attempts++
      if (attempts === 1) throw new NetworkError('backend jawab nahi aaya')
      return api.sendEmail(...args)
    },
  }
  const flow = new EmailIntegrationFlow(flakyApi, hooks())
  await flow.prepare(draft, SENDER)
  const first = await flow.confirmSend()
  assert.equal(first.kind, 'unknown')
  assert.match(first.message, /gaya ya nahi, ye pakka nahi/)
  assert.match(first.message, /duplicate email nahi jayega/)
  const second = await flow.confirmSend()
  assert.equal(second.kind, 'sent')
  assert.equal(calls.send.length, 1)
  assert.equal(calls.send[0][2], 'idem-1')
})

test('email 409 par naya summary, 429 par limit ka Hinglish matlab', async () => {
  const { api, calls } = fakeEmailApi()
  let mode: 'conflict' | 'limit' | 'ok' = 'conflict'
  const gatedApi: EmailIntegrationApi = {
    ...api,
    async sendEmail(...args) {
      if (mode === 'conflict') {
        throw new ApiError(
          'Pehle confirm karna zaroori hai — bina aapke confirm kiye ye kaam nahi hoga. Summary dekh ke dobara confirm karo.',
          409, null, 'CONFIRMATION_REQUIRED')
      }
      if (mode === 'limit') {
        throw new RateLimitError('Limit lag gayi hai — bahut zyada koshish ho gayi. Thodi der ruk ke dobara try karo, abhi ye kaam nahi hua hai.')
      }
      return api.sendEmail(...args)
    },
  }
  const flow = new EmailIntegrationFlow(gatedApi, hooks())
  await flow.prepare(draft, SENDER)
  const conflict = await flow.confirmSend()
  assert.equal(conflict.kind, 'needs_reconfirm')
  assert.match(conflict.message, /bheja nahi gaya/)
  // Naya summary laao (naya token, wahi draft, wahi idempotency key).
  const prepared = await flow.prepare(draft, SENDER)
  assert.equal(prepared.ok, true)
  assert.equal(calls.intent.length, 2)
  mode = 'limit'
  const limited = await flow.confirmSend()
  assert.equal(limited.kind, 'rate_limited')
  assert.match(limited.message, /Limit lag gayi hai/)
  assert.match(limited.message, /bheja nahi gaya/)
  mode = 'ok'
  const sent = await flow.confirmSend()
  assert.equal(sent.kind, 'sent')
  assert.equal(calls.send[0][1], 'token-2')
  assert.equal(calls.send[0][2], 'idem-1')
})

test('booking booked: confirmation id aur slot, token invent nahi', async () => {
  // Skill gate: summary par "book kar do" sirf prepare hai.
  let turn = advanceHealthSkill(null, 'daant me dard hai, Rohini Delhi me dentist dikhana hai')
  turn = advanceHealthSkill(turn.state, 'pehla wala')
  turn = advanceHealthSkill(turn.state, 'kal subah')
  turn = advanceHealthSkill(turn.state, 'Yash')
  turn = advanceHealthSkill(turn.state, '9876543210')
  assert.equal(turn.state.stage, 'summary')
  turn = advanceHealthSkill(turn.state, 'book kar do')
  assert.equal(turn.prepareBooking, true)
  assert.equal(turn.bookingConfirmed, undefined)

  const { api, calls } = fakeBookingApi()
  const h = hooks()
  const flow = new BookingIntegrationFlow(api, h)
  const prepared = await flow.prepare(turn.state)
  assert.equal(prepared.ok, true)
  assert.match(prepared.message, /dusra aur antim confirm/)
  assert.equal(calls.book.length, 0)
  // Payload: Hinglish time notes me, pakki tareekh/clinic number invent nahi.
  const payload = calls.create[0] as Record<string, unknown>
  assert.equal(payload.preferred_start, undefined)
  assert.equal(payload.clinic_phone, undefined)
  assert.match(String(payload.notes), /Time pasand: kal subah/)
  assert.equal(payload.contact_phone, '9876543210')

  const outcome = await flow.confirmBook()
  assert.equal(outcome.kind, 'booked')
  assert.match(outcome.message, /appointment book ho gayi/)
  assert.match(outcome.message, /Confirmation id: CONF-789/)
  assert.match(outcome.message, /Slot:/)
  assert.ok(h.ledger.some((e) => e.phase === 'verified' && /CONF-789/.test(e.message)))
  assert.match(h.statuses.at(-1)!, /CONF-789/)
})

test('appointment payload: choice/reason/notes imaandaar mapping', () => {
  const payload = appointmentPayloadFromHealth(healthState)
  assert.equal(payload.provider_name, 'Screen par dikha option 1')
  assert.equal(payload.reason, 'daant me dard')
  assert.equal(payload.preferred_start, undefined)
  assert.match(payload.notes!, /Patient ka naam: Yash/)
  assert.match(payload.notes!, /Area: Rohini, Delhi/)
})

test('booking not_configured: wajah + next_step call number, jhootha token nahi', async () => {
  const { api } = fakeBookingApi({
    booked: false, status: 'not_configured', provider: 'stub',
    confirmation_id: null, slot_start: null, slot_end: null,
    reason: 'Booking account juda nahi hai.',
    next_step: 'Clinic ke number par call karo: 011-4155-0000',
  })
  const flow = new BookingIntegrationFlow(api, hooks())
  await flow.prepare(healthState)
  const outcome = await flow.confirmBook()
  assert.equal(outcome.kind, 'not_configured')
  assert.equal(outcome.done, false)
  assert.match(outcome.message, /book nahi hui/)
  assert.match(outcome.message, /account juda nahi hai/)
  assert.match(outcome.message, /jhootha token number nahi dungi/)
  assert.match(outcome.message, /011-4155-0000/)
  assert.doesNotMatch(outcome.message, /Confirmation id:/)
})

test('booking failed: wajah aur next_step dikhta hai', async () => {
  const { api } = fakeBookingApi({
    booked: false, status: 'failed', confirmation_id: null,
    slot_start: null, slot_end: null, error_code: 'SLOT_FULL',
    reason: 'Us samay ke slot bhar gaye hain.',
    next_step: 'Doosra samay chun ke dobara koshish karo.',
  })
  const flow = new BookingIntegrationFlow(api, hooks())
  await flow.prepare(healthState)
  const outcome = await flow.confirmBook()
  assert.equal(outcome.kind, 'failed')
  assert.match(outcome.message, /book nahi hui/)
  assert.match(outcome.message, /slot bhar gaye/)
  assert.match(outcome.message, /Doosra samay/)
})

test('backend offline: imaandaar stub fallback, send/book call nahi', async () => {
  const email = fakeEmailApi()
  const offlineEmail: EmailIntegrationApi = {
    ...email.api,
    async createEmailDraft() { throw new NetworkError('backend tak nahi pahuncha') },
  }
  const emailFlow = new EmailIntegrationFlow(offlineEmail, hooks())
  const prepared = await emailFlow.prepare(draft, SENDER)
  assert.equal(prepared.ok, false)
  if (!prepared.ok) assert.equal(prepared.offline, true)
  assert.match(prepared.message, /Backend se jud nahi paya/)
  assert.match(prepared.message, /bheja nahi gaya/)
  assert.equal(emailFlow.isOffline, true)
  const outcome = await emailFlow.confirmSend()
  assert.equal(outcome.kind, 'offline_stub')
  assert.match(outcome.message, /Backend se jud nahi paya, isliye email bheja nahi gaya/)
  assert.match(outcome.message, /copy karke bhej sakte ho/)
  assert.equal(email.calls.send.length, 0)

  const booking = fakeBookingApi()
  const offlineBooking: BookingIntegrationApi = {
    ...booking.api,
    async createAppointmentRequest() { throw new NetworkError('backend tak nahi pahuncha') },
  }
  const bookingFlow = new BookingIntegrationFlow(offlineBooking, hooks())
  const preparedBooking = await bookingFlow.prepare(healthState)
  assert.equal(preparedBooking.ok, false)
  assert.match(preparedBooking.message, /appointment book nahi hui/)
  const bookOutcome = await bookingFlow.confirmBook()
  assert.equal(bookOutcome.kind, 'offline_stub')
  assert.match(bookOutcome.message, /book nahi hui/)
  assert.match(bookOutcome.message, /jhootha token number nahi dungi/)
  assert.equal(booking.calls.book.length, 0)
})

test('emergency active email flow me bhi pehle hai', () => {
  assert.equal(routeSkill('seene me dard ho raha hai', 'email'), 'health')
  assert.equal(routeSkill('haan bhej do', 'email'), 'email')
})

test('settings status: juda / na-juda / anjaan, secret kabhi nahi', () => {
  const connected = integrationsStatusLines({
    email_provider: 'smtp', email_configured: true,
    booking_provider: 'clinic-api', booking_configured: true,
  })
  assert.match(connected[0].message, /Email account juda hai/)
  assert.match(connected[1].message, /Booking account juda hai/)

  const notConnected = integrationsStatusLines({
    email_provider: 'stub', email_configured: false,
    booking_provider: null, booking_configured: false,
  })
  assert.match(notConnected[0].message, /abhi juda nahi hai/)
  assert.match(notConnected[0].message, /server par mail account jodna hoga/)
  assert.match(notConnected[0].message, /key ya password yahan mat dalo/)
  assert.match(notConnected[1].message, /server par booking account jodna hoga/)
  assert.doesNotMatch(notConnected[0].message, /stub/)

  const unknown = integrationsStatusLines(null)
  assert.equal(unknown[0].connected, null)
  assert.match(unknown[0].message, /haalat abhi mili nahi/)

  // Backend galti se secret/host bhej bhi de to sanitize rok deta hai.
  const sanitized = sanitizeIntegrationsStatus({
    email_provider: 'smtp.internal.example.com', email_configured: true,
    booking_provider: 'clinic-api', booking_configured: false,
    email_password: 'super-secret', smtp_host: 'mail.internal',
  })
  assert.deepEqual(Object.keys(sanitized!).sort(),
    ['booking_configured', 'booking_provider', 'email_configured', 'email_provider'])
  assert.equal(sanitized!.email_provider, null)
  assert.doesNotMatch(JSON.stringify(sanitized), /secret|internal/)
  assert.equal(sanitizeIntegrationsStatus(undefined), null)
  assert.equal(sanitizeIntegrationsStatus({ email_configured: 'yes' }), null)
})

const tokenProvider = (token: string | null): TokenProvider => ({
  get: async () => token,
  set: async () => {},
  clear: async () => {},
})

test('apiClient integrations: exact paths, bodies aur health status', async () => {
  const seen: Array<{ url: string; method: string; body: unknown; auth: string | null }> = []
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: tokenProvider('existing-token'),
    customFetch: async (input, init) => {
      const url = String(input)
      seen.push({
        url, method: init?.method || 'GET',
        body: init?.body ? JSON.parse(init.body as string) : undefined,
        auth: new Headers(init?.headers).get('Authorization'),
      })
      if (url.endsWith('/v1/email-drafts')) {
        return Response.json({ id: 'd1', recipient_email: 'hr@example.com', subject: 'S', body_text: 'B', status: 'draft', content_hash: 'h', sent_at: null, created_at: 'x', updated_at: 'x' }, { status: 201 })
      }
      if (url.endsWith('/v1/email-drafts/d1/confirm-intent')) {
        return Response.json({ draft_id: 'd1', recipient_email: 'hr@example.com', subject: 'S', body_length: 1, content_hash: 'h', summary: 'sum', confirm_token: 'tok', expires_at: 'x' })
      }
      if (url.endsWith('/v1/email-drafts/d1/send')) {
        return Response.json({ draft_id: 'd1', attempt_id: 'a1', sent: false, status: 'not_configured', provider: 'stub', provider_message_id: null, error_code: null, reason: 'Mail account juda nahi hai.', idempotent_replay: false })
      }
      if (url.endsWith('/v1/appointment-requests')) {
        return Response.json({ id: 'r1', provider_name: 'Clinic', status: 'requested', confirmation_id: null, slot_start: null, slot_end: null }, { status: 201 })
      }
      if (url.endsWith('/v1/appointment-requests/r1/confirm-intent')) {
        return Response.json({ appointment_request_id: 'r1', provider_name: 'Clinic', preferred_start: null, preferred_end: null, content_hash: 'h', summary: 'sum', confirm_token: 'btok', expires_at: 'x' })
      }
      if (url.endsWith('/v1/appointment-requests/r1/book')) {
        return Response.json({ appointment_request_id: 'r1', attempt_id: 'a2', booked: false, status: 'not_configured', provider: 'stub', confirmation_id: null, slot_start: null, slot_end: null, error_code: null, reason: 'Booking account juda nahi hai.', next_step: 'Clinic ka number nahi hai.', idempotent_replay: false })
      }
      if (url.endsWith('/health')) {
        return Response.json({
          status: 'ok', ai_provider: 'mock', ai_provider_is_mock: true,
          ai_runtime_enabled: false, ai_runtime_provider: 'mock', ai_runtime_is_mock: true,
          integrations: { email_provider: 'stub', email_configured: false, booking_provider: 'stub', booking_configured: false, secret: 'nahi-dikhna-chahiye' },
        })
      }
      throw new Error(`unexpected ${url}`)
    },
  })

  await client.createEmailDraft({ recipient_email: 'hr@example.com', subject: 'S', body_text: 'B' })
  await client.emailConfirmIntent('d1', SENDER)
  const sent = await client.sendEmail('d1', 'tok', 'idem-1', SENDER)
  assert.equal(sent.sent, false)
  assert.equal(sent.status, 'not_configured')
  await client.createAppointmentRequest({ provider_name: 'Clinic', reason: 'dard', notes: 'kal subah' })
  await client.appointmentConfirmIntent('r1')
  const booked = await client.bookAppointment('r1', 'btok', 'idem-2')
  assert.equal(booked.booked, false)
  assert.match(booked.next_step!, /number nahi hai/)
  const status = await client.getIntegrationsStatus()
  assert.deepEqual(status, {
    email_provider: 'stub', email_configured: false,
    booking_provider: 'stub', booking_configured: false,
  })

  assert.deepEqual(seen.map((row) => `${row.method} ${row.url.replace('http://backend.test', '')}`), [
    'POST /v1/email-drafts',
    'POST /v1/email-drafts/d1/confirm-intent',
    'POST /v1/email-drafts/d1/send',
    'POST /v1/appointment-requests',
    'POST /v1/appointment-requests/r1/confirm-intent',
    'POST /v1/appointment-requests/r1/book',
    'GET /health',
  ])
  assert.deepEqual(seen[2].body, { confirm_token: 'tok', idempotency_key: 'idem-1', ...SENDER })
  assert.deepEqual(seen[5].body, { confirm_token: 'btok', idempotency_key: 'idem-2' })
  assert.ok(seen.slice(0, 6).every((row) => row.auth === 'Bearer existing-token'))
  assert.equal(seen[6].auth, null)
})

test('apiClient 409/429 ka Hinglish matlab, bina token send call hi nahi', async () => {
  let calls = 0
  const conflict = new ShoppingApiClient({
    baseUrl: 'http://backend.test', tokenProvider: tokenProvider('t'),
    customFetch: async () => {
      calls++
      return Response.json(
        { error: { code: 'CONFIRMATION_REQUIRED', message: 'confirmation required' } },
        { status: 409 })
    },
  })
  await assert.rejects(conflict.sendEmail('d1', 'tok', 'idem', SENDER),
    (error: unknown) => error instanceof ApiError && error.statusCode === 409
      && /Pehle confirm karna zaroori hai/.test(error.message))
  await assert.rejects(conflict.sendEmail('d1', '', 'idem', SENDER),
    (error: unknown) => error instanceof ApiError && error.code === 'CONFIRMATION_REQUIRED')
  assert.equal(calls, 1)

  const limited = new ShoppingApiClient({
    baseUrl: 'http://backend.test', tokenProvider: tokenProvider('t'),
    customFetch: async () => Response.json(
      { error: { code: 'DAILY_CAP', message: 'cap' } }, { status: 429 }),
  })
  await assert.rejects(limited.bookAppointment('r1', 'btok', 'idem'),
    (error: unknown) => error instanceof RateLimitError && error.statusCode === 429
      && /Limit lag gayi hai/.test(error.message) && error.code === 'DAILY_CAP')
})

test('wiring: App flow se juda, card status tika, button busy par band', () => {
  const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const panel = readFileSync(new URL('../src/components/saarthi/SaarthiPanel.tsx', import.meta.url), 'utf8')
  const settings = readFileSync(new URL('../src/components/saarthi/PrivacyMemorySettings.tsx', import.meta.url), 'utf8')
  assert.match(app, /turn\.prepareSend/)
  assert.match(app, /emailFlow\.prepare\(/)
  assert.match(app, /emailFlow\.confirmSend\(\)/)
  assert.match(app, /turn\.prepareBooking/)
  assert.match(app, /bookingFlow\.prepare\(/)
  assert.match(app, /bookingFlow\.confirmBook\(\)/)
  assert.match(app, /integrationBusy=\{integrationBusy\}/)
  assert.match(app, /emailStatus=\{emailCard\?\.status/)
  assert.match(app, /healthStatus=\{healthCard\?\.status/)
  assert.match(app, /integrationsStatus=\{healthInfo\?\.integrations \?\? null\}/)
  assert.doesNotMatch(app, /stubEmailProvider\.send|stubHealthBookingProvider\.book/)
  assert.match(panel, /disabled=\{busy \|\| integrationBusy\}/)
  assert.match(panel, /\{emailStatus/)
  assert.match(panel, /\{healthStatus/)
  assert.match(settings, /integrationsStatusLines\(integrationsStatus\)/)
})
