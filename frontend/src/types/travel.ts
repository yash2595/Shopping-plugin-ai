/**
 * Yatra (train/flight/hotel) contracts — backend ke asal contract se
 * exact liye gaye (backend/app/schemas/travel.py):
 * - POST/GET /v1/travel/plans, GET /v1/travel/plans/{id}
 * - POST /v1/travel/plans/{id}/options (page se padhe options jodna)
 * - GET  /v1/travel/plans/{id}/compare -> index wale options + salah
 * - POST /v1/travel/plans/{id}/select {option_index, confirmed:true}
 * - POST /v1/travel/plans/{id}/booking-intent {} -> summary +
 *   ek-baar ka confirm_token; booking-attempt {confirm_token} ->
 *   booked:false, status:not_configured
 * - POST /v1/travel/plans/{id}/reminder-link {confirmed:true}
 * - POST /v1/travel/plans/{id}/expense-note {confirmed:true}
 * - POST /v1/travel/plans/{id}/cancel {confirmed:true}
 *
 * Option ki backend id hoti hi nahi — plan ke options array me uska
 * index hi pehchan hai, aur pasand `selected_option` snapshot bankar
 * aati hai (selected_option_id jaisi cheez contract me hai hi nahi).
 * Isliye backend options ka kram/ginti normalize me kabhi nahi
 * badalta: ek bhi row samajh na aaye to poora plan jawab kharab mana
 * jata hai, warna index galat option ki taraf ishara kar sakta hai.
 *
 * Imaandaari yahan bhi wahi hai: backend jawab garbage ho to normalize
 * null deta hai aur caller saaf galti dikhata hai — nakli plan/option
 * kabhi nahi banta. Option ka jo field page/backend par nahi hai wo
 * null rehta hai, invent kabhi nahi hota. Booking ki seema saaf hai:
 * sahi token par bhi booking-attempt booked=false,
 * status=not_configured deta hai — asli booking/payment yahan nahi
 * hota, aur ye baat panel par hamesha likhi rehti hai.
 */

export type TravelMode = 'train' | 'flight' | 'hotel'

export const TRAVEL_MODE_LABELS: Record<TravelMode, string> = {
  train: 'Train',
  flight: 'Flight (hawai jahaaz)',
  hotel: 'Hotel (rukna)',
}

export const isTravelMode = (value: unknown): value is TravelMode =>
  value === 'train' || value === 'flight' || value === 'hotel'

/** Yatra khoj ke slots — jo user/brain ne diya wahi, baaki null. */
export interface TravelSlots {
  mode: TravelMode
  origin: string | null
  destination: string | null
  /** YYYY-MM-DD */
  travel_date: string | null
  /** YYYY-MM-DD, wapsi ho tabhi */
  return_date: string | null
  travellers: number | null
  nights: number | null
  budget_inr: number | null
}

export interface TravelPlanCreate {
  mode: TravelMode
  origin?: string
  destination: string
  travel_date: string
  return_date?: string
  travellers: number
  nights?: number
  budget_inr?: number
}

/**
 * Ek option jaisa page/backend par mila. Backend id hoti hi nahi —
 * plan ke options me index hi pehchan hai. Optional fields null ho
 * sakte hain — keemat/samay/rating page par na ho to null, invent
 * kabhi nahi.
 */
export interface TravelOption {
  name: string
  mode: TravelMode
  departure_text: string | null
  arrival_text: string | null
  duration_minutes: number | null
  price_inr: number | null
  rating: number | null
  source_url: string | null
  source_text: string | null
}

export interface TravelPlan {
  id: string
  mode: TravelMode
  origin: string | null
  destination: string | null
  travel_date: string | null
  return_date: string | null
  travellers: number | null
  nights: number | null
  budget_inr: number | null
  /** draft/options_ready/selected/cancelled... anjaan haalat waisi hi dikhegi. */
  status: string
  /** Pasand ka snapshot, jaisa backend ne diya; pasand na ho to null. */
  selected_option: TravelOption | null
  /**
   * Pasand snapshot ka options array me index — snapshot ke saare
   * field milakar nikala gaya. Snapshot options me na mile to null
   * (pasand phir bhi snapshot se dikhegi, index invent nahi hoga).
   */
  selected_option_index: number | null
  options: TravelOption[]
  reminder_id: string | null
  bill_id: string | null
  created_at: string | null
  updated_at: string | null
}

/** Tulna ki ek kataar: index backend wala hi hai, pehchan wahi hai. */
export interface TravelCompareOption {
  index: number
  option: TravelOption
  /** Budget ya keemat na ho to null — andaza nahi lagta. */
  within_budget: boolean | null
  over_budget_by_inr: number | null
}

/** Backend ki salah: kis index wala option, kyun. Data na ho to null. */
export interface TravelRecommendation {
  index: number
  name: string
  reason: string
  price_inr: number | null
  duration_minutes: number | null
  rating: number | null
}

/** GET compare ka asal jawab, jaisa backend deta hai. */
export interface TravelCompare {
  plan_id: string
  budget_inr: number | null
  options: TravelCompareOption[]
  within_budget_indexes: number[]
  over_budget_indexes: number[]
  cheapest: TravelRecommendation | null
  fastest: TravelRecommendation | null
  most_comfortable: TravelRecommendation | null
  notes: string[]
}

/**
 * Booking-intent ka jawab: summary + ek-baar ka confirm token.
 * booking_execution/payment_execution backend hamesha false deta hai —
 * asli booking/payment juda hi nahi hai.
 */
export interface TravelBookingIntent {
  plan_id: string
  summary: string
  mode: TravelMode
  origin: string | null
  destination: string | null
  travel_date: string | null
  return_date: string | null
  travellers: number | null
  nights: number | null
  budget_inr: number | null
  selected_option: TravelOption | null
  price_inr: number | null
  confirm_token: string
  confirm_expires_at: string | null
  booking_execution: boolean
  payment_execution: boolean
  next_step: string | null
}

/**
 * Booking-attempt ka jawab. booked sirf tab true mana jayega jab
 * backend saaf true bole; warna booking NAHI hui hai — yehi sach
 * dikhega, chahe status kuch bhi ho.
 */
export interface TravelBookingAttempt {
  plan_id: string | null
  booked: boolean
  status: string
  booking_execution: boolean
  payment_execution: boolean
  selected_option: TravelOption | null
  price_inr: number | null
  reason: string | null
  next_step: string | null
}

/** Reminder-link ka jawab: asal Reminder bana/juda, samay backend wala. */
export interface TravelReminderLinkResult {
  plan_id: string | null
  reminder_id: string
  /** Isi baar bana ho to true; pehle se juda tha to false. */
  created: boolean
  title: string | null
  remind_at: string | null
}

/**
 * Expense-note ka jawab — plan NAHI, kharch note wala Bill record.
 * Rakam sirf pasand option ki asal keemat; na ho to null.
 */
export interface TravelExpenseNoteResult {
  plan_id: string | null
  bill_id: string
  /** Isi baar bana ho to true; pehle se note tha to false. */
  created: boolean
  name: string | null
  amount_inr: number | null
  due_date: string | null
  note: string | null
}

/** Panel/App jis client se baat karte hain — test me fixture backend
 *  yahi shape dekar asal flow proof hota hai. */
export interface TravelClient {
  listTravelPlans(): Promise<TravelPlan[]>
  createTravelPlan(
    payload: TravelPlanCreate, options: { confirmed: boolean },
  ): Promise<TravelPlan>
  getTravelPlan(id: string): Promise<TravelPlan>
  addTravelOptions(
    id: string, options: TravelOption[], gate: { confirmed: boolean },
  ): Promise<TravelPlan>
  compareTravelPlan(id: string): Promise<TravelCompare>
  selectTravelOption(
    id: string, optionIndex: number, gate: { confirmed: boolean },
  ): Promise<TravelPlan>
  /** Summary + ek-baar token; kuch book nahi hota, isliye gate nahi. */
  travelBookingIntent(id: string): Promise<TravelBookingIntent>
  travelBookingAttempt(
    id: string, confirmToken: string, gate: { confirmed: boolean },
  ): Promise<TravelBookingAttempt>
  linkTravelReminder(
    id: string, gate: { confirmed: boolean },
  ): Promise<TravelReminderLinkResult>
  addTravelExpenseNote(
    id: string, gate: { confirmed: boolean },
  ): Promise<TravelExpenseNoteResult>
  cancelTravelPlan(id: string, gate: { confirmed: boolean }): Promise<TravelPlan>
}

/* ------------------------------------------------------------------ */
/* Normalize — garbage jawab par null, nakli data kabhi nahi          */
/* ------------------------------------------------------------------ */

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

export const TRAVEL_DATE_RE = /^\d{4}-\d{2}-\d{2}$/

export function isValidTravelDate(value: unknown): value is string {
  if (typeof value !== 'string' || !TRAVEL_DATE_RE.test(value)) return false
  const [year, month, day] = value.split('-').map(Number)
  const date = new Date(Date.UTC(year, month - 1, day))
  return date.getUTCFullYear() === year
    && date.getUTCMonth() === month - 1
    && date.getUTCDate() === day
}

const dateOrNull = (value: unknown): string | null => {
  if (isValidTravelDate(value)) return value
  // Backend ISO datetime de to tareekh wala hissa hi rakho.
  if (typeof value === 'string' && isValidTravelDate(value.slice(0, 10))) {
    return value.slice(0, 10)
  }
  return null
}

const positiveIntOrNull = (value: unknown, max: number): number | null => {
  const number = typeof value === 'string' ? Number(value) : value
  return typeof number === 'number' && Number.isFinite(number)
    && number > 0 && number <= max
    ? Math.round(number)
    : null
}

const moneyOrNull = (value: unknown): number | null => {
  const amount = typeof value === 'string'
    ? Number(value.replace(/[₹,]/g, ''))
    : value
  return typeof amount === 'number' && Number.isFinite(amount)
    && amount > 0 && amount <= 100_000_000
    ? Math.round(amount * 100) / 100
    : null
}

const ratingOrNull = (value: unknown): number | null => {
  const rating = typeof value === 'string' ? Number(value) : value
  // Backend rating seema 0..5 hai. Page par 10-wala scale (8.4) mila
  // ho to wo backend ja hi nahi sakta — null rahega, scale badalkar
  // nakli rating nahi banegi. Asal likha source_text me rehta hai.
  return typeof rating === 'number' && Number.isFinite(rating)
    && rating > 0 && rating <= 5
    ? Math.round(rating * 10) / 10
    : null
}

const httpsOrHttpUrl = (value: unknown): string | null => {
  if (typeof value !== 'string' || !value.trim()) return null
  try {
    const url = new URL(value.trim())
    if ((url.protocol !== 'https:' && url.protocol !== 'http:')
      || url.username || url.password) return null
    return url.href.slice(0, 2000)
  } catch {
    return null
  }
}

/** Ek option pakka karo; naam hi na ho to null (row kharab hai). */
export function normalizeTravelOption(
  value: unknown, fallbackMode?: TravelMode,
): TravelOption | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const name = cleanText(row.name ?? row.title, 200)
  if (!name) return null
  const mode = isTravelMode(row.mode) ? row.mode : fallbackMode
  if (!mode) return null
  return {
    name,
    mode,
    departure_text: cleanText(row.departure_text ?? row.departure, 120),
    arrival_text: cleanText(row.arrival_text ?? row.arrival, 120),
    duration_minutes: positiveIntOrNull(row.duration_minutes, 10080),
    price_inr: moneyOrNull(row.price_inr ?? row.price),
    rating: ratingOrNull(row.rating),
    source_url: httpsOrHttpUrl(row.source_url ?? row.url),
    source_text: cleanText(row.source_text, 500),
  }
}

/**
 * Page se padhe / bhejne wale options saaf karo (duplicate hata kar).
 * Backend jawab ke options par ye MAT chalao — wahan index pehchan
 * hai, kram/ginti badalna galat option chunwa sakta hai.
 */
export function normalizeTravelOptions(
  value: unknown, fallbackMode?: TravelMode,
): TravelOption[] {
  if (!Array.isArray(value)) return []
  const seen = new Set<string>()
  const options: TravelOption[] = []
  for (const row of value) {
    const option = normalizeTravelOption(row, fallbackMode)
    if (!option) continue
    const key = `${option.name.toLowerCase()}|${option.price_inr ?? ''}|${option.departure_text ?? ''}`
    if (seen.has(key)) continue
    seen.add(key)
    options.push(option)
    if (options.length >= 30) break
  }
  return options
}

/**
 * Backend options jaisi aayi waisi: kram aur ginti bilkul wahi,
 * kyunki index hi pehchan hai. Ek bhi row samajh na aaye to null —
 * kataar chhodne se index khisak jayega aur pasand galat option par
 * lag sakti hai.
 */
function normalizeBackendOptions(
  value: unknown, fallbackMode: TravelMode,
): TravelOption[] | null {
  if (value === undefined || value === null) return []
  if (!Array.isArray(value)) return null
  const options: TravelOption[] = []
  for (const row of value) {
    const option = normalizeTravelOption(row, fallbackMode)
    if (!option) return null
    options.push(option)
  }
  return options
}

const sameTravelOption = (a: TravelOption, b: TravelOption): boolean =>
  a.name === b.name && a.mode === b.mode
  && a.departure_text === b.departure_text
  && a.arrival_text === b.arrival_text
  && a.duration_minutes === b.duration_minutes
  && a.price_inr === b.price_inr
  && a.rating === b.rating
  && a.source_url === b.source_url
  && a.source_text === b.source_text

/** Plan pakka karo; id/mode hi na ho ya options kharab hon to null. */
export function normalizeTravelPlan(value: unknown): TravelPlan | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  // Kuch jawab {plan: {...}} lapete ho sakte hain.
  const inner = (row.plan && typeof row.plan === 'object')
    ? row.plan as Record<string, unknown>
    : row
  const id = cleanText(inner.id ?? inner.plan_id, 200)
  if (!id || !isTravelMode(inner.mode)) return null
  const options = normalizeBackendOptions(inner.options, inner.mode)
  if (!options) return null
  const selected = inner.selected_option
    ? normalizeTravelOption(inner.selected_option, inner.mode)
    : null
  // Pasand snapshot aaya par samajh nahi aaya to poora jawab kharab
  // hai — pasand chhupa kar "koi pasand nahi" bolna jhooth hoga.
  if (inner.selected_option && !selected) return null
  const selectedIndex = selected
    ? options.findIndex((option) => sameTravelOption(option, selected))
    : -1
  return {
    id,
    mode: inner.mode,
    origin: cleanText(inner.origin ?? inner.from, 200),
    destination: cleanText(inner.destination ?? inner.to, 200),
    travel_date: dateOrNull(inner.travel_date ?? inner.date),
    return_date: dateOrNull(inner.return_date),
    travellers: positiveIntOrNull(inner.travellers ?? inner.travelers, 20),
    nights: positiveIntOrNull(inner.nights, 60),
    budget_inr: moneyOrNull(inner.budget_inr ?? inner.budget),
    status: cleanText(inner.status, 40)?.toLowerCase() || 'planned',
    selected_option: selected,
    selected_option_index: selectedIndex >= 0 ? selectedIndex : null,
    options,
    reminder_id: cleanText(inner.reminder_id, 200),
    bill_id: cleanText(inner.bill_id, 200),
    created_at: isoOrNull(inner.created_at),
    updated_at: isoOrNull(inner.updated_at),
  }
}

/** GET jawab {plans:[...]} hai; seedha array bhi chalega. Shape hi
 *  galat ho to null — caller nakli khaali list nahi dikhayega. */
export function normalizeTravelPlanList(value: unknown): TravelPlan[] | null {
  const rows = Array.isArray(value)
    ? value
    : (value as { plans?: unknown } | null)?.plans
  if (!Array.isArray(rows)) return null
  return rows
    .map((row) => normalizeTravelPlan(row))
    .filter((row): row is TravelPlan => row !== null)
    .slice(0, 100)
}

const indexOrNull = (value: unknown): number | null =>
  typeof value === 'number' && Number.isInteger(value)
    && value >= 0 && value <= 29
    ? value
    : null

const indexList = (value: unknown): number[] =>
  Array.isArray(value)
    ? value
      .map((row) => indexOrNull(row))
      .filter((row): row is number => row !== null)
    : []

function normalizeRecommendation(
  value: unknown,
): TravelRecommendation | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const index = indexOrNull(row.index)
  const name = cleanText(row.name, 200)
  const reason = cleanText(row.reason, 500)
  if (index === null || !name || !reason) return null
  return {
    index,
    name,
    reason,
    price_inr: moneyOrNull(row.price_inr),
    duration_minutes: positiveIntOrNull(row.duration_minutes, 10080),
    rating: ratingOrNull(row.rating),
  }
}

/** Compare jawab pakka karo; plan_id/options shape galat ho to null. */
export function normalizeTravelCompare(
  value: unknown, fallbackMode?: TravelMode,
): TravelCompare | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const planId = cleanText(row.plan_id ?? row.id, 200)
  if (!planId || !Array.isArray(row.options)) return null
  const options: TravelCompareOption[] = []
  for (const entry of row.options) {
    const item = entry as Record<string, unknown> | null
    if (!item || typeof item !== 'object') continue
    const index = indexOrNull(item.index)
    const option = normalizeTravelOption(item.option, fallbackMode)
    // Index saath hai, isliye kharab kataar chhodna surakshit hai —
    // baaki index apni jagah par hi rehte hain.
    if (index === null || !option) continue
    const overBy = item.over_budget_by_inr
    options.push({
      index,
      option,
      within_budget: typeof item.within_budget === 'boolean'
        ? item.within_budget
        : null,
      over_budget_by_inr: typeof overBy === 'number'
        && Number.isFinite(overBy) && overBy >= 0
        ? Math.round(overBy * 100) / 100
        : null,
    })
  }
  return {
    plan_id: planId,
    budget_inr: moneyOrNull(row.budget_inr),
    options,
    within_budget_indexes: indexList(row.within_budget_indexes),
    over_budget_indexes: indexList(row.over_budget_indexes),
    cheapest: normalizeRecommendation(row.cheapest),
    fastest: normalizeRecommendation(row.fastest),
    most_comfortable: normalizeRecommendation(row.most_comfortable),
    notes: Array.isArray(row.notes)
      ? row.notes
        .map((note) => cleanText(note, 500))
        .filter((note): note is string => note !== null)
        .slice(0, 20)
      : [],
  }
}

/**
 * Booking-intent jawab: summary + confirm_token dono hon tabhi pakka.
 * Token na ho to attempt ho hi nahi sakta, isliye null — caller saaf
 * galti dikhayega, nakli token kabhi nahi banega.
 */
export function normalizeTravelBookingIntent(
  value: unknown,
): TravelBookingIntent | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const planId = cleanText(row.plan_id ?? row.id, 200)
  const summary = cleanText(row.summary, 2000)
  const confirmToken = typeof row.confirm_token === 'string'
    && row.confirm_token.trim()
    ? row.confirm_token.trim().slice(0, 200)
    : null
  if (!planId || !summary || !confirmToken || !isTravelMode(row.mode)) {
    return null
  }
  return {
    plan_id: planId,
    summary,
    mode: row.mode,
    origin: cleanText(row.origin, 200),
    destination: cleanText(row.destination, 200),
    travel_date: dateOrNull(row.travel_date),
    return_date: dateOrNull(row.return_date),
    travellers: positiveIntOrNull(row.travellers, 20),
    nights: positiveIntOrNull(row.nights, 60),
    budget_inr: moneyOrNull(row.budget_inr),
    selected_option: row.selected_option
      ? normalizeTravelOption(row.selected_option, row.mode)
      : null,
    price_inr: moneyOrNull(row.price_inr),
    confirm_token: confirmToken,
    confirm_expires_at: isoOrNull(row.confirm_expires_at),
    booking_execution: row.booking_execution === true,
    payment_execution: row.payment_execution === true,
    next_step: cleanText(row.next_step, 1000),
  }
}

/** Booking-attempt jawab: booked sirf saaf true par; baaki sab "nahi hui". */
export function normalizeTravelBookingAttempt(
  value: unknown,
): TravelBookingAttempt | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const status = cleanText(row.status, 60)?.toLowerCase()
  if (!status && row.booked === undefined) return null
  return {
    plan_id: cleanText(row.plan_id ?? row.id, 200),
    booked: row.booked === true,
    status: status || (row.booked === true ? 'booked' : 'not_booked'),
    booking_execution: row.booking_execution === true,
    payment_execution: row.payment_execution === true,
    selected_option: row.selected_option
      ? normalizeTravelOption(row.selected_option)
      : null,
    price_inr: moneyOrNull(row.price_inr),
    reason: cleanText(row.reason ?? row.message, 1000),
    next_step: cleanText(row.next_step, 1000),
  }
}

export function normalizeTravelReminderLink(
  value: unknown,
): TravelReminderLinkResult | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const reminderId = cleanText(row.reminder_id, 200)
  if (!reminderId) return null
  return {
    plan_id: cleanText(row.plan_id, 200),
    reminder_id: reminderId,
    created: row.created === true,
    title: cleanText(row.title, 300),
    remind_at: isoOrNull(row.remind_at),
  }
}

/** Expense-note jawab plan nahi hai — bill_id hi uski pehchan hai. */
export function normalizeTravelExpenseNote(
  value: unknown,
): TravelExpenseNoteResult | null {
  const row = value as Record<string, unknown> | null
  if (!row || typeof row !== 'object') return null
  const billId = cleanText(row.bill_id, 200)
  if (!billId) return null
  return {
    plan_id: cleanText(row.plan_id, 200),
    bill_id: billId,
    created: row.created === true,
    name: cleanText(row.name, 300),
    amount_inr: moneyOrNull(row.amount_inr),
    due_date: dateOrNull(row.due_date),
    note: cleanText(row.note, 1000),
  }
}

/* ------------------------------------------------------------------ */
/* Plain Hinglish labels — pehli baar dekhne wale ko samajh aaye       */
/* ------------------------------------------------------------------ */

export function travelPlanStatusLabel(status: string): string {
  switch (status) {
    case 'draft': return 'Abhi sirf socha hai'
    case 'options_ready': return 'Options aa gaye hain'
    case 'planned':
    case 'active':
    case 'open': return 'Yatra plan ban gaya hai'
    case 'selected': return 'Pasand chun li hai'
    case 'cancelled':
    case 'canceled': return 'Plan band kar diya hai'
    case 'completed':
    case 'done': return 'Yatra ho gayi'
    default: return `Haalat: ${status}`
  }
}

export const isTravelPlanCancelled = (plan: TravelPlan): boolean =>
  plan.status === 'cancelled' || plan.status === 'canceled'

/** Booking hisse par hamesha dikhne wali saaf seema. */
export const TRAVEL_BOOKING_LIMIT_NOTE =
  'Saaf baat: asli booking/payment yahan nahi hoga. Main options dikha sakti hoon, tulna kar sakti hoon aur pasand note kar sakti hoon — ticket/room book karna aur paisa dena aapko usi site/app par khud hoga.'

/** Keemat plain bhasha me; na ho to imaandaar "pata nahi". */
export function formatTravelPrice(priceInr: number | null): string {
  return priceInr === null
    ? 'keemat page par nahi mili'
    : `₹${priceInr.toLocaleString('en-IN')}`
}

export function formatTravelDuration(minutes: number | null): string {
  if (minutes === null) return 'samay kitna lagega, page par nahi mila'
  const hours = Math.floor(minutes / 60)
  const rest = minutes % 60
  if (!hours) return `${rest} minute`
  return rest ? `${hours} ghante ${rest} minute` : `${hours} ghante`
}
