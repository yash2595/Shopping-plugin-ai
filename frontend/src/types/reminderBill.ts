/**
 * Calendar+Reminder aur Bill+Recharge contracts — backend ke saath tay
 * API contract se exact liye gaye:
 * - POST/GET /v1/reminders, PATCH /v1/reminders/{id},
 *   POST /v1/reminders/{id}/delete {confirmed:true}
 * - POST/GET /v1/bills, PATCH /v1/bills/{id},
 *   POST /v1/bills/{id}/mark-paid {confirmed:true},
 *   POST /v1/bills/{id}/delete {confirmed:true}
 *
 * Imaandaari yahan bhi wahi hai: backend jawab garbage ho to normalize
 * null deta hai aur caller saaf galti dikhata hai — nakli reminder/bill
 * kabhi nahi banta. Bill ka matlab sirf jaankari aur yaad hai; paisa
 * yahan se kahin nahi jata, payment ka koi daava is file me nahi hai.
 */

export type ReminderRecurrence = 'none' | 'daily' | 'weekly' | 'monthly'
export type BillKind = 'bill' | 'recharge'
export type BillRecurrence = 'none' | 'monthly' | 'weekly'

export interface ReminderRead {
  id: string
  title: string
  /** ISO samay (backend deta hai); dikhate waqt Asia/Calcutta me badla jata hai. */
  remind_at: string
  recurrence: ReminderRecurrence
  note: string | null
  /** active | done | cancelled — anjaan haalat waisi hi dikhegi, guess nahi. */
  status: string
  next_remind_at: string | null
  created_at: string | null
}

export interface ReminderCreate {
  title: string
  remind_at: string
  recurrence: ReminderRecurrence
  note?: string
}

export interface ReminderPatch {
  title?: string
  remind_at?: string
  recurrence?: ReminderRecurrence
  note?: string
  status?: 'active' | 'done' | 'cancelled'
}

export interface BillRead {
  id: string
  name: string
  kind: BillKind
  /** Rakam pata na ho to null — rakam invent kabhi nahi hoti. */
  amount_inr: number | null
  /** YYYY-MM-DD */
  due_date: string
  recurrence: BillRecurrence
  note: string | null
  /** pending/unpaid | paid — anjaan haalat waisi hi dikhegi. */
  status: string
  created_at: string | null
}

export interface BillCreate {
  name: string
  kind: BillKind
  amount_inr?: number
  due_date: string
  recurrence: BillRecurrence
  note?: string
}

/** Backend BillUpdate ke asal field hi hain — kind/status usme hai
 *  hi nahi, bhejne par extra=forbid se 422 aata tha. Kism badalna
 *  ho to mita kar naya jodo; "bhar diya" mark-paid se hota hai. */
export interface BillPatch {
  name?: string
  amount_inr?: number | null
  due_date?: string
  recurrence?: BillRecurrence
  note?: string
}

/** Panel/App jis client se baat karte hain — test me fixture backend
 *  yahi shape dekar asal flow proof hota hai. */
export interface ReminderBillClient {
  listReminders(): Promise<ReminderRead[]>
  createReminder(payload: ReminderCreate, options: { confirmed: boolean }): Promise<ReminderRead>
  updateReminder(id: string, patch: ReminderPatch): Promise<ReminderRead>
  deleteReminder(id: string, options: { confirmed: boolean }): Promise<void>
  listBills(): Promise<BillRead[]>
  createBill(payload: BillCreate, options: { confirmed: boolean }): Promise<BillRead>
  updateBill(id: string, patch: BillPatch): Promise<BillRead>
  markBillPaid(id: string, options: { confirmed: boolean }): Promise<BillRead>
  deleteBill(id: string, options: { confirmed: boolean }): Promise<void>
}

const cleanText = (value: unknown, max = 300): string | null => {
  if (typeof value !== 'string') return null
  const text = value.replace(/\s+/g, ' ').trim()
  return text ? text.slice(0, max) : null
}

const isoOrNull = (value: unknown): string | null => {
  if (typeof value !== 'string' || !value.trim()) return null
  const parsed = Date.parse(value)
  return Number.isFinite(parsed) ? new Date(parsed).toISOString() : null
}

const amountOrNull = (value: unknown): number | null => {
  const amount = typeof value === 'string' ? Number(value.replace(/[₹,]/g, '')) : value
  return typeof amount === 'number' && Number.isFinite(amount) && amount >= 0
    ? Math.round(amount * 100) / 100
    : null
}

export const isReminderRecurrence = (value: unknown): value is ReminderRecurrence =>
  value === 'none' || value === 'daily' || value === 'weekly' || value === 'monthly'

export const isBillRecurrence = (value: unknown): value is BillRecurrence =>
  value === 'none' || value === 'monthly' || value === 'weekly'

export const DUE_DATE_RE = /^\d{4}-\d{2}-\d{2}$/

export function isValidDueDate(value: unknown): value is string {
  if (typeof value !== 'string' || !DUE_DATE_RE.test(value)) return false
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(Date.UTC(year, month - 1, day))
  return date.getUTCFullYear() === year
    && date.getUTCMonth() === month - 1
    && date.getUTCDate() === day
}

/** Ek reminder row pakki karo; zaroori cheez gayab ho to null (row
 *  chhodi jayegi, ginti caller imaandaari se dikha sakta hai). */
export function normalizeReminder(value: unknown): ReminderRead | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const id = cleanText(row.id, 200)
  const title = cleanText(row.title, 300)
  const remindAt = isoOrNull(row.remind_at)
  if (!id || !title || !remindAt) return null
  return {
    id,
    title,
    remind_at: remindAt,
    recurrence: isReminderRecurrence(row.recurrence) ? row.recurrence : 'none',
    note: cleanText(row.note, 1000),
    status: cleanText(row.status, 40)?.toLowerCase() || 'active',
    next_remind_at: isoOrNull(row.next_remind_at),
    created_at: isoOrNull(row.created_at),
  }
}

export function normalizeBill(value: unknown): BillRead | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const id = cleanText(row.id, 200)
  const name = cleanText(row.name, 300)
  if (!id || !name || !isValidDueDate(row.due_date)) return null
  return {
    id,
    name,
    kind: row.kind === 'recharge' ? 'recharge' : 'bill',
    amount_inr: amountOrNull(row.amount_inr),
    due_date: row.due_date,
    recurrence: isBillRecurrence(row.recurrence) ? row.recurrence : 'none',
    note: cleanText(row.note, 1000),
    status: cleanText(row.status, 40)?.toLowerCase() || 'pending',
    created_at: isoOrNull(row.created_at),
  }
}

/** GET jawab {reminders:[...]} hai; purana/seedha array bhi chalega.
 *  Shape hi galat ho to null — caller nakli khaali list nahi dikhayega. */
export function normalizeReminderList(value: unknown): ReminderRead[] | null {
  const rows = Array.isArray(value)
    ? value
    : (value as { reminders?: unknown } | null)?.reminders
  if (!Array.isArray(rows)) return null
  return rows
    .map((row) => normalizeReminder(row))
    .filter((row): row is ReminderRead => row !== null)
    .slice(0, 500)
}

export function normalizeBillList(value: unknown): BillRead[] | null {
  const rows = Array.isArray(value)
    ? value
    : (value as { bills?: unknown } | null)?.bills
  if (!Array.isArray(rows)) return null
  return rows
    .map((row) => normalizeBill(row))
    .filter((row): row is BillRead => row !== null)
    .slice(0, 500)
}

/* ------------------------------------------------------------------ */
/* Plain Hinglish labels — pehli baar dekhne wale ko samajh aaye       */
/* ------------------------------------------------------------------ */

export const REMINDER_RECURRENCE_LABELS: Record<ReminderRecurrence, string> = {
  none: 'Sirf ek baar',
  daily: 'Har roz',
  weekly: 'Har hafte',
  monthly: 'Har mahine',
}

export const BILL_RECURRENCE_LABELS: Record<BillRecurrence, string> = {
  none: 'Sirf ek baar',
  weekly: 'Har hafte',
  monthly: 'Har mahine',
}

export const BILL_KIND_LABELS: Record<BillKind, string> = {
  bill: 'Bill',
  recharge: 'Recharge',
}

export function reminderStatusLabel(status: string): string {
  switch (status) {
    case 'active': return 'Aane wala hai'
    case 'done': return 'Ho gaya'
    case 'cancelled': return 'Band kar diya'
    default: return `Haalat: ${status}`
  }
}

export function billStatusLabel(status: string): string {
  switch (status) {
    case 'paid': return 'Bhar diya hai'
    case 'pending':
    case 'unpaid':
    case 'due': return 'Bharna baaki hai'
    default: return `Haalat: ${status}`
  }
}

export const isBillPaid = (bill: BillRead): boolean => bill.status === 'paid'
export const isReminderActive = (reminder: ReminderRead): boolean =>
  reminder.status === 'active'

/** Bill wale hisse par hamesha dikhne wali saaf baat — payment ka
 *  button ya daava bilkul nahi hai. */
export const BILL_NO_PAYMENT_NOTE =
  'Saaf baat: paisa yahan se nahi jata. Ye sirf bill/recharge ki jaankari aur samay par yaad hai — bharna aapko apne bank/app se khud hoga.'
