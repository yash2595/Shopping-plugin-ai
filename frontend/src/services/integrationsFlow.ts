/**
 * Integrations flow — email bhejna aur appointment booking ka frontend
 * orchestration, backend gate ke saath:
 *
 *   preview/summary par pehla confirm
 *     -> backend draft/request banao
 *     -> confirm-intent ka summary screen par dikhao
 *     -> dusra explicit confirm
 *     -> tabhi send/book (confirm_token + sthir idempotency key)
 *
 * Niyam jo kabhi nahi tootenge:
 * - Bina dusre confirm ke send/book call bilkul nahi jaati.
 * - Ek koshish ki idempotency key sthir rehti hai; dobara click ya
 *   retry par wahi key jaati hai, duplicate email/booking nahi hoti.
 *   Chalti koshish par dobara confirm aaye to wahi promise milta hai,
 *   dusri call nahi jaati.
 * - sent/booked sirf backend bole tabhi; not_configured/failed par
 *   wajah ke saath imaandaar sach, nakli success kahin nahi.
 * - Backend se jud na paye (offline/401/network) to purana stub
 *   vyavhaar: saaf bolkar ki backend se jud nahi paya, isliye
 *   bheja/book nahi hua. Send/book ke beech jawab kho jaye to
 *   "gaya ya nahi pakka nahi" — wahi key se dobara check hoga.
 * - Har step ledger me (doing/verified/failed) aur card par antim
 *   haalat tika rehta hai.
 */

import { ApiError, AuthError, NetworkError } from './apiClient.ts'
import {
  ledgerEntry, stubEmailProvider, stubHealthBookingProvider,
  type EmailDraft, type HealthSkillState, type LedgerEntry,
} from '../skills/saarthiSkills.ts'
import {
  formatSlotTime,
  type AppointmentBookResult, type AppointmentConfirmIntent,
  type AppointmentRequestCreate, type AppointmentRequestRead,
  type EmailConfirmIntent, type EmailDraftCreate, type EmailDraftRead,
  type EmailSendResult, type EmailSenderConfirmation,
} from '../types/integrations.ts'

export interface EmailIntegrationApi {
  createEmailDraft(payload: EmailDraftCreate): Promise<EmailDraftRead>
  emailConfirmIntent(draftId: string, sender: EmailSenderConfirmation): Promise<EmailConfirmIntent>
  sendEmail(draftId: string, confirmToken: string, idempotencyKey: string, sender: EmailSenderConfirmation): Promise<EmailSendResult>
}

export interface BookingIntegrationApi {
  createAppointmentRequest(payload: AppointmentRequestCreate): Promise<AppointmentRequestRead>
  appointmentConfirmIntent(requestId: string): Promise<AppointmentConfirmIntent>
  bookAppointment(requestId: string, confirmToken: string, idempotencyKey: string): Promise<AppointmentBookResult>
}

export interface IntegrationFlowHooks {
  emit?: (entry: LedgerEntry) => void
  /** Card par dikhne wali haalat; antim haalat yahi tika rehta hai. */
  onStatus?: (status: string) => void
  /** Tests ke liye; asal me crypto.randomUUID. */
  idFactory?: () => string
}

export type IntegrationPrepareResult =
  | { ok: true; summary: string; message: string }
  | { ok: false; offline: boolean; message: string }

export type IntegrationOutcomeKind =
  | 'sent' | 'booked' | 'not_configured' | 'failed' | 'in_progress'
  | 'needs_reconfirm' | 'rate_limited' | 'unknown' | 'offline_stub' | 'not_prepared'

export interface IntegrationOutcome {
  kind: IntegrationOutcomeKind
  /** Kaam asal me ho gaya (email gaya / appointment book hui). */
  done: boolean
  /**
   * true ho to flow preview/summary par wapas ja sakta hai aur user
   * dobara koshish kar sakta hai; false ho to awaiting-confirm par
   * rehta hai (dobara "haan" se wahi koshish aage badhegi/check hogi).
   */
  backToPreview: boolean
  message: string
}

const defaultId = (): string =>
  typeof crypto !== 'undefined' && crypto.randomUUID
    ? crypto.randomUUID()
    : `idem-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`

const errorText = (error: unknown): string =>
  error instanceof Error ? error.message : 'backend jawab nahi aaya'

/** Prepare-stage ki galti offline/auth wali hai ya validation wali. */
function isOfflineError(error: unknown): boolean {
  if (error instanceof NetworkError || error instanceof AuthError) return true
  if (error instanceof ApiError) return error.statusCode >= 500 || error.statusCode === 401
  return true
}

function isConfirmationRequired(error: unknown): boolean {
  return error instanceof ApiError
    && (error.statusCode === 409 || error.code === 'CONFIRMATION_REQUIRED')
}

function isRateLimited(error: unknown): boolean {
  return error instanceof ApiError && error.statusCode === 429
}

/* ------------------------------------------------------------------ */
/* Email                                                               */
/* ------------------------------------------------------------------ */

export class EmailIntegrationFlow {
  private readonly api: EmailIntegrationApi
  private readonly hooks: IntegrationFlowHooks
  private fingerprint = ''
  private draftId: string | null = null
  private confirmToken: string | null = null
  private confirmSummary = ''
  private confirmExpiresAt = ''
  private idempotencyKey: string | null = null
  private terminalAttempt = false
  private offline = false
  private sender: EmailSenderConfirmation | null = null
  private preparing: Promise<IntegrationPrepareResult> | null = null
  private sending: Promise<IntegrationOutcome> | null = null

  constructor(api: EmailIntegrationApi, hooks: IntegrationFlowHooks = {}) {
    this.api = api
    this.hooks = hooks
  }

  get busy(): boolean {
    return this.preparing !== null || this.sending !== null
  }

  /** Prepare backend se jud nahi paya tha — dusre confirm par pehle dobara judne ki koshish hogi. */
  get isOffline(): boolean {
    return this.offline
  }

  reset(): void {
    this.fingerprint = ''
    this.draftId = null
    this.confirmToken = null
    this.confirmSummary = ''
    this.confirmExpiresAt = ''
    this.idempotencyKey = null
    this.terminalAttempt = false
    this.offline = false
    this.sender = null
  }

  private emit(phase: LedgerEntry['phase'], message: string): void {
    this.hooks.emit?.(ledgerEntry(phase, 'email', message))
  }

  private status(message: string): void {
    this.hooks.onStatus?.(message)
  }

  /**
   * Pehla confirm milne par: backend draft + confirm-intent summary.
   * Send yahan kabhi nahi hota. Dobara call par chalti koshish hi milti hai.
   */
  prepare(draft: EmailDraft, sender?: EmailSenderConfirmation): Promise<IntegrationPrepareResult> {
    if (this.preparing) return this.preparing
    this.preparing = this.prepareOnce(draft, sender).finally(() => { this.preparing = null })
    return this.preparing
  }

  private async prepareOnce(draft: EmailDraft, sender?: EmailSenderConfirmation): Promise<IntegrationPrepareResult> {
    if (!sender?.sender_provider || !sender?.sender_from_address?.trim()) {
      const message = 'Bhejne se pehle confirm karo — Gmail se karna hai ya Outlook se, aur kaun si email id se bhejna hai? Bina ye confirm kiye mail kabhi nahi jayega.'
      this.emit('needs_input', message)
      return { ok: false, offline: false, message }
    }
    if (this.sender && (this.sender.sender_provider !== sender.sender_provider
        || this.sender.sender_from_address.toLowerCase() !== sender.sender_from_address.toLowerCase())) {
      this.reset()
    }
    const fingerprint = `${draft.recipient}\n${draft.subject}\n${draft.body}`
    if (fingerprint !== this.fingerprint) {
      // Draft badal gaya — purana backend draft/token/key sab bekaar.
      this.reset()
      this.fingerprint = fingerprint
    }
    this.sender = sender
    if (this.terminalAttempt) {
      // Pichli koshish failed/not_configured par khatm hui thi; nayi
      // koshish ke liye nayi idempotency key, draft wahi chalega.
      this.idempotencyKey = null
      this.confirmToken = null
      this.terminalAttempt = false
    }
    if (this.confirmToken && this.confirmSummary
        && Date.parse(this.confirmExpiresAt) > Date.now()) {
      return { ok: true, summary: this.confirmSummary, message: this.confirmPrompt() }
    }
    this.offline = false
    this.emit('doing', 'Backend par email draft bana rahi hoon, phir confirm summary laungi. Abhi bheja nahi hai.')
    this.status('Backend par draft bana rahi hoon… abhi bheja nahi hai.')
    try {
      if (!this.draftId) {
        const created = await this.api.createEmailDraft({
          recipient_email: draft.recipient,
          subject: draft.subject,
          body_text: draft.body,
        })
        this.draftId = created.id
        this.emit('verified', `Backend par draft ban gaya (${draft.recipient} ke liye). Abhi bheja nahi hai.`)
      }
      const intent = await this.api.emailConfirmIntent(this.draftId, sender)
      this.confirmToken = intent.confirm_token
      this.confirmSummary = intent.summary
      this.confirmExpiresAt = intent.expires_at
      if (!this.idempotencyKey) this.idempotencyKey = (this.hooks.idFactory || defaultId)()
      this.emit('needs_input', 'Confirm summary screen par dikha rahi hoon — dusra confirm mile tabhi bhejungi.')
      this.status('Confirm summary aa gaya hai. Abhi bheja nahi hai — dusra confirm chahiye.')
      return { ok: true, summary: intent.summary, message: this.confirmPrompt() }
    } catch (error) {
      if (isOfflineError(error)) {
        this.offline = true
        this.confirmToken = null
        const message =
          `Backend se jud nahi paya (${errorText(error)}), isliye abhi email bheja nahi gaya hai. `
          + `Draft yahi screen par safe hai. Pakka bhej doon ${draft.recipient} ko? "Haan bhej do" bolo — `
          + 'backend jud gaya hoga to bhej dungi, nahi to saaf bol dungi ki nahi gaya.'
        this.emit('failed', 'Backend se jud nahi paya, isliye draft/confirm summary nahi bana. Email bheja nahi gaya.')
        this.status('Backend se jud nahi paya — email bheja nahi gaya. Draft yahi hai.')
        return { ok: false, offline: true, message }
      }
      const message = `Draft backend par nahi ban paya — ${errorText(error)} Email bheja nahi gaya hai. Draft dekh ke theek karo, phir "bhej do" bolo.`
      this.emit('failed', `Backend draft nahi bana — ${errorText(error)} Email bheja nahi gaya.`)
      this.status('Draft backend par nahi ban paya — email bheja nahi gaya.')
      return { ok: false, offline: false, message }
    }
  }

  private confirmPrompt(): string {
    return `Backend ka confirm summary ye hai:\n\n${this.confirmSummary}\n\n`
      + 'Ye dusra aur antim confirm hai — "Haan, pakka bhej do" bolo ya button dabao, tabhi email jayega. '
      + 'Bina is confirm ke main kabhi nahi bhejungi.'
  }

  /**
   * Dusra explicit confirm milne par hi send call jaati hai.
   * Chalti koshish par dobara confirm aaye to wahi promise — ek hi call.
   */
  confirmSend(): Promise<IntegrationOutcome> {
    if (this.sending) return this.sending
    this.sending = this.sendOnce().finally(() => { this.sending = null })
    return this.sending
  }

  private async sendOnce(): Promise<IntegrationOutcome> {
    if (this.offline) {
      // Purana imaandaar stub vyavhaar: backend juda hi nahi, kuch nahi gaya.
      const stub = await stubEmailProvider.send({ recipient: '', subject: '', body: '' })
      const message = `Backend se jud nahi paya, isliye email bheja nahi gaya. ${stub.message}`
      this.emit('failed', message)
      this.status('Email bheja nahi gaya — backend se jud nahi paya. Draft ready hai, copy kar sakte hain.')
      this.offline = false
      return { kind: 'offline_stub', done: false, backToPreview: true, message }
    }
    if (!this.draftId || !this.confirmToken || !this.idempotencyKey || !this.sender) {
      const message = 'Confirm summary abhi taiyaar nahi hai, isliye email bheja nahi gaya. Pehle summary dekh ke confirm karo.'
      this.emit('needs_input', message)
      return { kind: 'not_prepared', done: false, backToPreview: false, message }
    }
    this.emit('doing', 'Aapne dusra confirm de diya — ab email bhej rahi hoon…')
    this.status('Bhej rahi hoon…')
    try {
      const result = await this.api.sendEmail(this.draftId, this.confirmToken, this.idempotencyKey, this.sender)
      return this.mapSendResult(result)
    } catch (error) {
      if (isConfirmationRequired(error)) {
        this.confirmToken = null
        const message = `${errorText(error)} Email abhi bheja nahi gaya hai — naya summary la rahi hoon, use dekh ke phir confirm karna hoga.`
        this.emit('needs_input', message)
        this.status('Confirm dobara chahiye — email abhi bheja nahi gaya.')
        return { kind: 'needs_reconfirm', done: false, backToPreview: false, message }
      }
      if (isRateLimited(error)) {
        const message = `${errorText(error)} Email bheja nahi gaya hai.`
        this.emit('failed', message)
        this.status('Limit lag gayi hai — email bheja nahi gaya. Thodi der baad dobara confirm karo.')
        return { kind: 'rate_limited', done: false, backToPreview: false, message }
      }
      if (error instanceof AuthError) {
        const message = `${errorText(error)} Email bheja nahi gaya hai. Sign in theek karke dobara "haan bhej do" bolo.`
        this.emit('failed', message)
        this.status('Sign in ki dikkat hai — email bheja nahi gaya.')
        return { kind: 'unknown', done: false, backToPreview: false, message }
      }
      // Jawab kho gaya: gaya ya nahi pakka nahi. Wahi key se dobara
      // check hoga, duplicate nahi jayega — yehi imaandaar sach hai.
      const message =
        `Bhejte waqt backend se jawab nahi aaya (${errorText(error)}), isliye email gaya ya nahi, ye pakka nahi hai. `
        + 'Dobara "haan bhej do" bolo to wahi koshish check hogi — duplicate email nahi jayega.'
      this.emit('failed', message)
      this.status('Jawab nahi aaya — email gaya ya nahi pakka nahi. Dobara confirm karke check karo, duplicate nahi jayega.')
      return { kind: 'unknown', done: false, backToPreview: false, message }
    }
  }

  private mapSendResult(result: EmailSendResult): IntegrationOutcome {
    if (result.sent && result.status === 'sent') {
      const idNote = result.provider_message_id
        ? `Message id: ${result.provider_message_id}.`
        : 'Backend ne message id nahi di, par bhejna confirm kiya hai.'
      const message = `Ho gaya, email bhej diya. ${idNote}`
      this.emit('verified', message)
      this.status(message)
      this.reset()
      return { kind: 'sent', done: true, backToPreview: false, message }
    }
    if (result.status === 'sending') {
      const message =
        'Email bhej rahi hoon — backend par koshish chal rahi hai, abhi gaya pakka nahi hai. '
        + 'Thodi der me dobara "haan bhej do" bolo to wahi koshish check hogi, duplicate nahi jayega.'
      this.emit('doing', message)
      this.status('Bhej rahi hoon… abhi gaya pakka nahi hai.')
      return { kind: 'in_progress', done: false, backToPreview: false, message }
    }
    this.terminalAttempt = true
    this.confirmToken = null
    if (result.status === 'not_configured') {
      const reason = result.reason || 'Mail account juda nahi hai.'
      const message =
        `Email bheja nahi gaya — ${reason} Draft ready hai, aap copy karke khud bhej sakte ho. `
        + 'Server par mail account jud jaye to yahi se "bhej do" bolkar bhej dungi.'
      this.emit('failed', message)
      this.status('Email bheja nahi gaya — mail account juda nahi hai. Draft ready hai, copy kar sakte hain.')
      return { kind: 'not_configured', done: false, backToPreview: true, message }
    }
    const reason = result.reason || result.error_code || 'backend ne wajah nahi di'
    const message = `Email bheja nahi gaya — wajah: ${reason}. Draft yahi rakha hai, dobara "bhej do" bolkar koshish kar sakte hain.`
    this.emit('failed', message)
    this.status(`Email bheja nahi gaya — wajah: ${reason}.`)
    return { kind: 'failed', done: false, backToPreview: true, message }
  }
}

/* ------------------------------------------------------------------ */
/* Appointment booking                                                 */
/* ------------------------------------------------------------------ */

/**
 * Health state se backend payload. Din/time Hinglish me hai ("kal
 * subah") — use pakki ISO tareekh me badalna andaza hoga, isliye
 * preferred_start/end khaali rehte hain aur time pasand notes me
 * jaati hai. Clinic ka number capture nahi hua, wo bhi invent nahi.
 */
export function appointmentPayloadFromHealth(state: HealthSkillState): AppointmentRequestCreate {
  const notes = [
    state.patientName ? `Patient ka naam: ${state.patientName}` : undefined,
    state.specialty ? `Doctor type: ${state.specialty}` : undefined,
    state.area ? `Area: ${state.area}` : undefined,
    state.preferredTime ? `Time pasand: ${state.preferredTime}` : undefined,
    state.budget ? `Fee budget: ₹${state.budget.toLocaleString('en-IN')} tak` : undefined,
    state.preference ? `Preference: ${state.preference}` : undefined,
  ].filter(Boolean).join('\n')
  return {
    provider_name: state.choice || state.specialty || 'Doctor',
    ...(state.problem ? { reason: state.problem } : {}),
    ...(state.phone ? { contact_phone: state.phone } : {}),
    ...(notes ? { notes } : {}),
  }
}

export class BookingIntegrationFlow {
  private readonly api: BookingIntegrationApi
  private readonly hooks: IntegrationFlowHooks
  private fingerprint = ''
  private requestId: string | null = null
  private confirmToken: string | null = null
  private confirmSummary = ''
  private confirmExpiresAt = ''
  private idempotencyKey: string | null = null
  private terminalAttempt = false
  private offline = false
  private preparing: Promise<IntegrationPrepareResult> | null = null
  private booking: Promise<IntegrationOutcome> | null = null

  constructor(api: BookingIntegrationApi, hooks: IntegrationFlowHooks = {}) {
    this.api = api
    this.hooks = hooks
  }

  get busy(): boolean {
    return this.preparing !== null || this.booking !== null
  }

  get isOffline(): boolean {
    return this.offline
  }

  reset(): void {
    this.fingerprint = ''
    this.requestId = null
    this.confirmToken = null
    this.confirmSummary = ''
    this.confirmExpiresAt = ''
    this.idempotencyKey = null
    this.terminalAttempt = false
    this.offline = false
  }

  private emit(phase: LedgerEntry['phase'], message: string): void {
    this.hooks.emit?.(ledgerEntry(phase, 'health', message))
  }

  private status(message: string): void {
    this.hooks.onStatus?.(message)
  }

  prepare(state: HealthSkillState): Promise<IntegrationPrepareResult> {
    if (this.preparing) return this.preparing
    this.preparing = this.prepareOnce(state).finally(() => { this.preparing = null })
    return this.preparing
  }

  private async prepareOnce(state: HealthSkillState): Promise<IntegrationPrepareResult> {
    const payload = appointmentPayloadFromHealth(state)
    const fingerprint = JSON.stringify(payload)
    if (fingerprint !== this.fingerprint) {
      this.reset()
      this.fingerprint = fingerprint
    }
    if (this.terminalAttempt) {
      this.idempotencyKey = null
      this.confirmToken = null
      this.terminalAttempt = false
    }
    if (this.confirmToken && this.confirmSummary
        && Date.parse(this.confirmExpiresAt) > Date.now()) {
      return { ok: true, summary: this.confirmSummary, message: this.confirmPrompt() }
    }
    this.offline = false
    this.emit('doing', 'Backend par appointment request bana rahi hoon, phir confirm summary laungi. Abhi book nahi hua hai.')
    this.status('Backend par appointment request bana rahi hoon… abhi book nahi hua hai.')
    try {
      if (!this.requestId) {
        const created = await this.api.createAppointmentRequest(payload)
        this.requestId = created.id
        this.emit('verified', `Backend par appointment request ban gayi (${payload.provider_name} ke liye). Abhi book nahi hua hai.`)
      }
      const intent = await this.api.appointmentConfirmIntent(this.requestId)
      this.confirmToken = intent.confirm_token
      this.confirmSummary = intent.summary
      this.confirmExpiresAt = intent.expires_at
      if (!this.idempotencyKey) this.idempotencyKey = (this.hooks.idFactory || defaultId)()
      this.emit('needs_input', 'Confirm summary screen par dikha rahi hoon — dusra confirm mile tabhi book karungi.')
      this.status('Confirm summary aa gaya hai. Abhi book nahi hua hai — dusra confirm chahiye.')
      return { ok: true, summary: intent.summary, message: this.confirmPrompt() }
    } catch (error) {
      if (isOfflineError(error)) {
        this.offline = true
        this.confirmToken = null
        const message =
          `Backend se jud nahi paya (${errorText(error)}), isliye appointment book nahi hui hai. `
          + `Summary yahi screen par safe hai. Pakka book kar doon ${payload.provider_name} ke liye? "Haan book kar do" bolo — `
          + 'backend jud gaya hoga to book kar dungi, nahi to saaf bol dungi ki nahi hua.'
        this.emit('failed', 'Backend se jud nahi paya, isliye request/confirm summary nahi bana. Appointment book nahi hui.')
        this.status('Backend se jud nahi paya — appointment book nahi hui. Summary yahi hai.')
        return { ok: false, offline: true, message }
      }
      const message = `Appointment request backend par nahi bani — ${errorText(error)} Book nahi hua hai. Summary dekh ke theek karo, phir "book kar do" bolo.`
      this.emit('failed', `Backend request nahi bani — ${errorText(error)} Appointment book nahi hui.`)
      this.status('Request backend par nahi bani — appointment book nahi hui.')
      return { ok: false, offline: false, message }
    }
  }

  private confirmPrompt(): string {
    return `Backend ka confirm summary ye hai:\n\n${this.confirmSummary}\n\n`
      + 'Ye dusra aur antim confirm hai — "Haan, pakka book kar do" bolo ya button dabao, tabhi booking hogi. '
      + 'Bina is confirm ke main kabhi book nahi karungi, aur token number main khud se nahi banaungi.'
  }

  confirmBook(): Promise<IntegrationOutcome> {
    if (this.booking) return this.booking
    this.booking = this.bookOnce().finally(() => { this.booking = null })
    return this.booking
  }

  private async bookOnce(): Promise<IntegrationOutcome> {
    if (this.offline) {
      const stub = await stubHealthBookingProvider.book('')
      const message = `Backend se jud nahi paya, isliye appointment book nahi hui. ${stub.message}`
      this.emit('failed', message)
      this.status('Appointment book nahi hui — backend se jud nahi paya. Summary yahi rakha hai.')
      this.offline = false
      return { kind: 'offline_stub', done: false, backToPreview: true, message }
    }
    if (!this.requestId || !this.confirmToken || !this.idempotencyKey) {
      const message = 'Confirm summary abhi taiyaar nahi hai, isliye appointment book nahi hui. Pehle summary dekh ke confirm karo.'
      this.emit('needs_input', message)
      return { kind: 'not_prepared', done: false, backToPreview: false, message }
    }
    this.emit('doing', 'Aapne dusra confirm de diya — ab appointment book kar rahi hoon…')
    this.status('Book kar rahi hoon…')
    try {
      const result = await this.api.bookAppointment(this.requestId, this.confirmToken, this.idempotencyKey)
      return this.mapBookResult(result)
    } catch (error) {
      if (isConfirmationRequired(error)) {
        this.confirmToken = null
        const message = `${errorText(error)} Appointment abhi book nahi hui hai — naya summary la rahi hoon, use dekh ke phir confirm karna hoga.`
        this.emit('needs_input', message)
        this.status('Confirm dobara chahiye — appointment abhi book nahi hui.')
        return { kind: 'needs_reconfirm', done: false, backToPreview: false, message }
      }
      if (isRateLimited(error)) {
        const message = `${errorText(error)} Appointment book nahi hui hai.`
        this.emit('failed', message)
        this.status('Limit lag gayi hai — appointment book nahi hui. Thodi der baad dobara confirm karo.')
        return { kind: 'rate_limited', done: false, backToPreview: false, message }
      }
      if (error instanceof AuthError) {
        const message = `${errorText(error)} Appointment book nahi hui hai. Sign in theek karke dobara "haan book kar do" bolo.`
        this.emit('failed', message)
        this.status('Sign in ki dikkat hai — appointment book nahi hui.')
        return { kind: 'unknown', done: false, backToPreview: false, message }
      }
      const message =
        `Booking ke waqt backend se jawab nahi aaya (${errorText(error)}), isliye appointment book hui ya nahi, ye pakka nahi hai. `
        + 'Dobara "haan book kar do" bolo to wahi koshish check hogi — duplicate booking nahi hogi.'
      this.emit('failed', message)
      this.status('Jawab nahi aaya — book hua ya nahi pakka nahi. Dobara confirm karke check karo, duplicate nahi hoga.')
      return { kind: 'unknown', done: false, backToPreview: false, message }
    }
  }

  private mapBookResult(result: AppointmentBookResult): IntegrationOutcome {
    if (result.booked && result.status === 'booked') {
      const slot = formatSlotTime(result.slot_start)
      const slotEnd = formatSlotTime(result.slot_end)
      const parts = [
        'Ho gaya, appointment book ho gayi.',
        result.confirmation_id
          ? `Confirmation id: ${result.confirmation_id}.`
          : 'Backend ne confirmation id nahi di, par booking confirm ki hai.',
        slot ? `Slot: ${slot}${slotEnd ? ` se ${slotEnd}` : ''}.` : undefined,
      ].filter(Boolean)
      const message = parts.join(' ')
      this.emit('verified', message)
      this.status(message)
      this.reset()
      return { kind: 'booked', done: true, backToPreview: false, message }
    }
    if (result.status === 'booking') {
      const message =
        'Appointment book kar rahi hoon — backend par koshish chal rahi hai, abhi book hua pakka nahi hai. '
        + 'Thodi der me dobara "haan book kar do" bolo to wahi koshish check hogi, duplicate booking nahi hogi.'
      this.emit('doing', message)
      this.status('Book kar rahi hoon… abhi book hua pakka nahi hai.')
      return { kind: 'in_progress', done: false, backToPreview: false, message }
    }
    this.terminalAttempt = true
    this.confirmToken = null
    const nextStep = result.next_step ? ` Agla kadam: ${result.next_step}` : ''
    if (result.status === 'not_configured') {
      const reason = result.reason || 'Booking account juda nahi hai.'
      const message =
        `Appointment book nahi hui — ${reason} Main jhootha token number nahi dungi.${nextStep} `
        + 'Summary yahi rakha hai, taaki call par saari details ready rahein.'
      this.emit('failed', message)
      this.status(`Appointment book nahi hui — booking account juda nahi hai.${nextStep}`)
      return { kind: 'not_configured', done: false, backToPreview: true, message }
    }
    const reason = result.reason || result.error_code || 'backend ne wajah nahi di'
    const message = `Appointment book nahi hui — wajah: ${reason}.${nextStep} Summary yahi rakha hai, dobara "book kar do" bolkar koshish kar sakte hain.`
    this.emit('failed', message)
    this.status(`Appointment book nahi hui — wajah: ${reason}.${nextStep}`)
    return { kind: 'failed', done: false, backToPreview: true, message }
  }
}
