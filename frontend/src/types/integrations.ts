/**
 * Integrations contracts — backend email/booking hisse se exact shapes:
 * - POST /v1/email-drafts, /{id}/confirm-intent, /{id}/send
 * - POST /v1/appointment-requests, /{id}/confirm-intent, /{id}/book
 * - GET /health -> integrations block (secret kabhi nahi aata)
 *
 * Imaandaari ke niyam yahan bhi wahi hain:
 * - sent/booked sirf tab true maana jayega jab backend khud bole.
 *   not_configured matlab account juda hi nahi hai — draft/summary
 *   ready hai, par bheja/book NAHI hua, aur yahi screen par likhega.
 * - confirmation id / message id backend de tabhi dikhega, frontend
 *   kabhi token ya number invent nahi karega.
 * - Provider ki haalat me secret/host kabhi nahi dikhega; sirf
 *   juda hai ya nahi, aur na juda ho to server par account jodna
 *   hoga — key yahan mangna/dalna bilkul nahi hai.
 */

// ---- Email ---------------------------------------------------------------

export interface EmailDraftCreate {
  recipient_email: string
  subject: string
  body_text: string
}

export interface EmailDraftRead {
  id: string
  recipient_email: string
  subject: string
  body_text: string
  status: string
  content_hash: string
  sent_at: string | null
  created_at: string
  updated_at: string
}

export type EmailSenderProvider = 'gmail' | 'outlook'
export interface EmailSenderConfirmation {
  sender_provider: EmailSenderProvider
  sender_from_address: string
}
export interface EmailConfirmIntent {
  draft_id: string
  recipient_email: string
  sender_provider: EmailSenderProvider
  sender_from_address: string
  subject: string
  body_length: number
  content_hash: string
  summary: string
  confirm_token: string
  expires_at: string
}

export type EmailSendStatus = 'sending' | 'sent' | 'failed' | 'not_configured'

export interface EmailSendResult {
  draft_id: string
  attempt_id: string
  sent: boolean
  status: EmailSendStatus
  provider: string | null
  provider_message_id: string | null
  error_code: string | null
  reason: string | null
  idempotent_replay: boolean
}

// ---- Appointment booking ---------------------------------------------------

export interface AppointmentRequestCreate {
  provider_name: string
  reason?: string
  /** ISO time sirf tab jab user ne pakka din/time diya ho — andaza nahi. */
  preferred_start?: string
  preferred_end?: string
  contact_phone?: string
  clinic_phone?: string
  notes?: string
}

export interface AppointmentRequestRead {
  id: string
  provider_name: string
  reason: string | null
  preferred_start: string | null
  preferred_end: string | null
  contact_phone: string | null
  clinic_phone: string | null
  notes: string | null
  status: string
  confirmation_id: string | null
  slot_start: string | null
  slot_end: string | null
  created_at: string
  updated_at: string
}

export interface AppointmentConfirmIntent {
  appointment_request_id: string
  provider_name: string
  preferred_start: string | null
  preferred_end: string | null
  content_hash: string
  summary: string
  confirm_token: string
  expires_at: string
}

export type AppointmentBookStatus = 'booking' | 'booked' | 'failed' | 'not_configured'

export interface AppointmentBookResult {
  appointment_request_id: string
  attempt_id: string
  booked: boolean
  status: AppointmentBookStatus
  provider: string | null
  confirmation_id: string | null
  slot_start: string | null
  slot_end: string | null
  error_code: string | null
  reason: string | null
  next_step: string | null
  idempotent_replay: boolean
}

// ---- Provider haalat (GET /health -> integrations) -------------------------

export interface IntegrationsStatus {
  email_provider: string | null
  email_configured: boolean
  booking_provider: string | null
  booking_configured: boolean
}

const SAFE_PROVIDER = /^[a-zA-Z0-9][a-zA-Z0-9 _-]{0,39}$/

/**
 * Health ke integrations block ko saaf karke rakho: sirf chaar jaane-pehchane
 * field, provider naam bhi sirf saada shabd ho tabhi. Backend galti se koi
 * secret/host bhej bhi de to wo yahan se aage screen tak kabhi nahi jayega.
 * Block hi na ho (purana backend) to null — matlab "haalat pata nahi",
 * juda hone ka andaza bilkul nahi.
 */
export function sanitizeIntegrationsStatus(value: unknown): IntegrationsStatus | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  if (typeof row.email_configured !== 'boolean' || typeof row.booking_configured !== 'boolean') return null
  const provider = (raw: unknown): string | null =>
    typeof raw === 'string' && SAFE_PROVIDER.test(raw.trim()) ? raw.trim() : null
  return {
    email_provider: provider(row.email_provider),
    email_configured: row.email_configured,
    booking_provider: provider(row.booking_provider),
    booking_configured: row.booking_configured,
  }
}

export interface IntegrationStatusLine {
  key: 'email' | 'booking'
  label: string
  connected: boolean | null
  message: string
}

/**
 * Settings me dikhne wali provider haalat, plain Hinglish me.
 * Na juda ho to saaf: server par account jodna hoga, key yahan nahi dalti.
 */
export function integrationsStatusLines(
  status: IntegrationsStatus | null | undefined,
): IntegrationStatusLine[] {
  if (!status) {
    return [
      {
        key: 'email', label: 'Email bhejna', connected: null,
        message: 'Email account juda hai ya nahi, ye haalat abhi mili nahi — backend se health check nahi ho paya. Andaze se juda nahi bolungi.',
      },
      {
        key: 'booking', label: 'Appointment booking', connected: null,
        message: 'Booking account juda hai ya nahi, ye haalat abhi mili nahi — backend se health check nahi ho paya. Andaze se juda nahi bolungi.',
      },
    ]
  }
  const providerNote = (provider: string | null) =>
    provider && !/^(stub|none|not[-_ ]?configured)$/i.test(provider) ? ` (${provider})` : ''
  return [
    {
      key: 'email', label: 'Email bhejna', connected: status.email_configured,
      message: status.email_configured
        ? `Email account juda hai${providerNote(status.email_provider)} — confirm karne par Vaani asal me email bhej sakti hai.`
        : 'Email account abhi juda nahi hai — Vaani sirf draft banati hai, email bheja nahi jata. Bhejna chalu karne ke liye server par mail account jodna hoga; koi key ya password yahan mat dalo, wo server par hi lagta hai.',
    },
    {
      key: 'booking', label: 'Appointment booking', connected: status.booking_configured,
      message: status.booking_configured
        ? `Booking account juda hai${providerNote(status.booking_provider)} — confirm karne par Vaani asal me appointment book kar sakti hai.`
        : 'Booking account abhi juda nahi hai — Vaani sirf summary banati hai, appointment book nahi hota. Booking chalu karne ke liye server par booking account jodna hoga; koi key ya password yahan mat dalo, wo server par hi lagta hai.',
    },
  ]
}

/** ISO slot ko user ke samajh aane wale Hinglish samay me; kharaab ho to waisa hi. */
export function formatSlotTime(iso: string | null | undefined): string | null {
  if (!iso) return null
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso
  return date.toLocaleString('en-IN', {
    weekday: 'short', day: 'numeric', month: 'short',
    hour: 'numeric', minute: '2-digit', hour12: true,
  })
}
