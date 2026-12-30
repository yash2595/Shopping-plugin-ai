/**
 * Yatra ki shuddh (pure) logic — koi network/DOM nahi, taaki har hissa
 * test ho sake. Panel/App sirf dikhate aur backend bulate hain; faisle
 * yahan hote hain:
 * - Draft jaanch aur "Maine suna ye, sahi hai?" summary.
 * - Tulna salah (sasta/tez/aaramdayak) sirf asal option data se, wajah
 *   ke saath; jo data page par nahi tha us par salah pakki nahi hoti.
 * - Brain slots milein to unhe prathmikta; na milein to imaandaar
 *   Hinglish parse. Ek draft ek hi baar banta hai — double-create
 *   rokna App ke ek-raasta flow ka kaam hai, yahan draft ek hi hai.
 * - Booking seema ka imaandaar jawab: booked=false ho to "booking
 *   nahi hui" saaf bola jata hai, chahe status kuch bhi ho.
 */

import {
  TRAVEL_MODE_LABELS, formatTravelDuration, formatTravelPrice,
  isTravelMode, isValidTravelDate,
  type TravelBookingAttempt, type TravelBookingIntent,
  type TravelExpenseNoteResult, type TravelMode, type TravelOption,
  type TravelPlan, type TravelPlanCreate, type TravelRecommendation,
  type TravelReminderLinkResult,
} from '../types/travel.ts'
import { plainDateLabel } from './reminderBill.ts'

export interface TravelDraft {
  mode: TravelMode
  origin: string
  destination: string
  travelDate: string
  returnDate: string
  travellers: number
  nights: string
  budgetInr: string
  source: 'brain' | 'text' | 'form'
}

export const emptyTravelDraft = (mode: TravelMode = 'train'): TravelDraft => ({
  mode,
  origin: '',
  destination: '',
  travelDate: '',
  returnDate: '',
  travellers: 1,
  nights: '',
  budgetInr: '',
  source: 'form',
})

const cleanPlace = (value: unknown, max = 120): string =>
  typeof value === 'string'
    ? value.replace(/\s+/g, ' ').trim().slice(0, max)
    : ''

const parseCount = (value: unknown, max: number): number | null => {
  const number = typeof value === 'string'
    ? Number(value.replace(/[^\d.]/g, ''))
    : value
  return typeof number === 'number' && Number.isFinite(number)
    && number > 0 && number <= max
    ? Math.round(number)
    : null
}

const parseBudget = (value: unknown): number | null => {
  if (typeof value === 'number') {
    return value > 0 && value <= 100_000_000 ? Math.round(value) : null
  }
  if (typeof value !== 'string' || !value.trim()) return null
  const text = value.toLowerCase().replace(/[₹,]/g, ' ')
  const scaled = /(\d+(?:\.\d+)?)\s*(hazar|thousand|k|lakh|lac)\b/.exec(text)
  if (scaled) {
    const amount = Number(scaled[1])
      * (scaled[2].startsWith('la') ? 100000 : 1000)
    return amount > 0 ? Math.round(amount) : null
  }
  const plain = Number(text.replace(/[^\d.]/g, ''))
  return plain > 0 && plain <= 100_000_000 ? Math.round(plain) : null
}

/** Draft ki jaanch: galti ho to plain Hinglish wajah, kuch banta nahi. */
export function validateTravelDraft(
  draft: TravelDraft,
): { ok: true; payload: TravelPlanCreate } | { ok: false; problem: string } {
  if (!isTravelMode(draft.mode)) {
    return { ok: false, problem: 'Kya chahiye — train, flight ya hotel — pehle ye chuno. Kuch bana nahi hai.' }
  }
  const destination = cleanPlace(draft.destination)
  if (!destination) {
    return {
      ok: false,
      problem: draft.mode === 'hotel'
        ? 'Kahan rukna hai, wo jagah likho. Kuch bana nahi hai.'
        : 'Kahan jana hai, wo jagah likho. Kuch bana nahi hai.',
    }
  }
  const origin = cleanPlace(draft.origin)
  if (draft.mode !== 'hotel' && !origin) {
    return { ok: false, problem: 'Kahan se chalna hai, wo jagah likho. Kuch bana nahi hai.' }
  }
  if (!isValidTravelDate(draft.travelDate)) {
    return { ok: false, problem: 'Jaane ki tareekh chuno. Kuch bana nahi hai.' }
  }
  if (draft.returnDate && !isValidTravelDate(draft.returnDate)) {
    return { ok: false, problem: 'Wapsi ki tareekh sahi nahi lagi. Kuch bana nahi hai.' }
  }
  if (draft.returnDate && draft.returnDate < draft.travelDate) {
    return { ok: false, problem: 'Wapsi ki tareekh jaane se pehle ki hai — tareekh check karo. Kuch bana nahi hai.' }
  }
  const travellers = parseCount(draft.travellers, 20)
  if (!travellers) {
    return { ok: false, problem: 'Kitne log jayenge, wo number likho (1 se 20 tak). Kuch bana nahi hai.' }
  }
  const nights = draft.nights.trim() ? parseCount(draft.nights, 60) : null
  if (draft.nights.trim() && !nights) {
    return { ok: false, problem: 'Kitni raat rukna hai, wo number sahi nahi laga. Kuch bana nahi hai.' }
  }
  const budget = draft.budgetInr.trim() ? parseBudget(draft.budgetInr) : null
  if (draft.budgetInr.trim() && !budget) {
    return { ok: false, problem: 'Budget sahi nahi laga — budget khaali bhi chhod sakte hain, main invent nahi karungi. Kuch bana nahi hai.' }
  }
  return {
    ok: true,
    payload: {
      mode: draft.mode,
      ...(origin ? { origin } : {}),
      destination,
      travel_date: draft.travelDate,
      ...(draft.returnDate ? { return_date: draft.returnDate } : {}),
      travellers,
      ...(nights ? { nights } : {}),
      ...(budget ? { budget_inr: budget } : {}),
    },
  }
}

/** Draft poora hai ya nahi — brain turn par confirmation raasta tabhi
 *  khulega jab poora ho, warna panel me adhura hissa bharna hoga. */
export const isTravelDraftComplete = (draft: TravelDraft): boolean =>
  validateTravelDraft(draft).ok

/** "Maine suna ye, sahi hai?" — jo suna wahi, kuch joda nahi. */
export function travelDraftSummary(draft: TravelDraft): string {
  const parts: string[] = []
  const mode = TRAVEL_MODE_LABELS[draft.mode].toLowerCase()
  if (draft.mode === 'hotel') {
    parts.push(`${draft.destination || 'jagah abhi nahi boli'} me hotel`)
  } else {
    parts.push(`${draft.origin || 'kahan se, abhi nahi bola'} se `
      + `${draft.destination || 'kahan, abhi nahi bola'} tak ${mode}`)
  }
  if (isValidTravelDate(draft.travelDate)) {
    parts.push(`jaana ${plainDateLabel(draft.travelDate)}`)
  }
  if (isValidTravelDate(draft.returnDate)) {
    parts.push(`wapsi ${plainDateLabel(draft.returnDate)}`)
  }
  if (draft.travellers > 0) parts.push(`${draft.travellers} log`)
  if (draft.nights.trim()) parts.push(`${draft.nights.trim()} raat`)
  const budget = parseBudget(draft.budgetInr)
  if (budget) parts.push(`budget ₹${budget.toLocaleString('en-IN')} ke andar`)
  return `Maine suna ye hai — ${parts.join(', ')}. Sahi hai? `
    + '"Haan" bolo ya neeche Yatra hisse me "Haan, plan banao" dabao, '
    + 'tabhi plan banega. "Nahi" bolo to kuch nahi banega. '
    + 'Saaf baat: asli booking/payment yahan nahi hoga.'
}

export function travelPlanLine(plan: TravelPlan): string {
  const mode = TRAVEL_MODE_LABELS[plan.mode].toLowerCase()
  const route = plan.mode === 'hotel'
    ? `${plan.destination || 'jagah pata nahi'} me hotel`
    : `${plan.origin || '?'} se ${plan.destination || '?'} tak ${mode}`
  const when = plan.travel_date ? `, ${plainDateLabel(plan.travel_date)}` : ''
  const who = plan.travellers ? `, ${plan.travellers} log` : ''
  const budget = plan.budget_inr
    ? `, budget ₹${plan.budget_inr.toLocaleString('en-IN')}`
    : ''
  return `${route}${when}${who}${budget}`
}

/* ------------------------------------------------------------------ */
/* Tulna salah — sirf asal data se, wajah ke saath                     */
/* ------------------------------------------------------------------ */

export interface TravelAdvice {
  kind: 'sasta' | 'tez' | 'aaramdayak'
  option: TravelOption | null
  /** Options array me index — backend pehchan yahi hai. */
  index: number | null
  wajah: string
}

export interface TravelComparison {
  advice: TravelAdvice[]
  /** Budget ho to kitne option budget ke andar hain (keemat wale hi). */
  budgetNote: string | null
}

const byPrice = (a: TravelOption, b: TravelOption) =>
  (a.price_inr ?? Infinity) - (b.price_inr ?? Infinity)
const byDuration = (a: TravelOption, b: TravelOption) =>
  (a.duration_minutes ?? Infinity) - (b.duration_minutes ?? Infinity)

/**
 * Sasta = sabse kam keemat (keemat wale options me), tez = sabse kam
 * samay, aaramdayak = sabse achhi rating (barabar ho to sasta wala).
 * Jo data hi nahi hai us par salah nahi banti — wajah me saaf likha
 * jayega ki kya nahi mila. Backend compare ki salah (index + wajah)
 * mile to wahi prathmikta payegi; index options array ki pehchan hai,
 * isliye salah wala option wahi hoga jo backend ne chuna tha.
 */
export function compareTravelOptions(
  options: TravelOption[],
  budgetInr: number | null = null,
  backendPicks: {
    cheapest?: TravelRecommendation | null
    fastest?: TravelRecommendation | null
    most_comfortable?: TravelRecommendation | null
  } = {},
): TravelComparison {
  const pickByIndex = (pick: TravelRecommendation | null | undefined) =>
    pick && Number.isInteger(pick.index)
      && pick.index >= 0 && pick.index < options.length
      ? { option: options[pick.index], index: pick.index, reason: pick.reason }
      : null
  const localPick = (
    rows: Array<{ option: TravelOption; index: number }>,
  ) => rows.length
    ? { option: rows[0].option, index: rows[0].index, reason: null }
    : null
  const indexed = options.map((option, index) => ({ option, index }))

  const priced = indexed.filter((row) => row.option.price_inr !== null)
  const cheapest = pickByIndex(backendPicks.cheapest)
    || localPick([...priced].sort((a, b) => byPrice(a.option, b.option)))
  const timed = indexed.filter(
    (row) => row.option.duration_minutes !== null)
  const fastest = pickByIndex(backendPicks.fastest)
    || localPick([...timed].sort(
      (a, b) => byDuration(a.option, b.option)))
  const rated = indexed.filter((row) => row.option.rating !== null)
  const comfortable = pickByIndex(backendPicks.most_comfortable)
    || localPick([...rated].sort((a, b) =>
      (b.option.rating ?? 0) - (a.option.rating ?? 0)
      || byPrice(a.option, b.option)))

  const backendWajah = (pick: { reason: string | null } | null) =>
    pick?.reason ? ` Backend ki wajah: ${pick.reason}` : ''

  const advice: TravelAdvice[] = [
    {
      kind: 'sasta',
      option: cheapest?.option || null,
      index: cheapest?.index ?? null,
      wajah: cheapest
        ? `${cheapest.option.name} sabse sasta hai — ${formatTravelPrice(cheapest.option.price_inr)}`
          + `${priced.length < options.length
            ? ` (${options.length - priced.length} option ki keemat page par nahi mili, wo is tulna me nahi hain)`
            : ''}.${backendWajah(cheapest)}`
        : 'Kisi option ki keemat page par nahi mili, isliye sasta wala pakka nahi bol sakti.',
    },
    {
      kind: 'tez',
      option: fastest?.option || null,
      index: fastest?.index ?? null,
      wajah: fastest
        ? `${fastest.option.name} sabse tez hai — ${formatTravelDuration(fastest.option.duration_minutes)} lagega`
          + `${fastest.option.departure_text && fastest.option.arrival_text
            ? ` (${fastest.option.departure_text} se ${fastest.option.arrival_text})`
            : ''}.${backendWajah(fastest)}`
        : 'Kisi option ka samay page par nahi mila, isliye tez wala pakka nahi bol sakti.',
    },
    {
      kind: 'aaramdayak',
      option: comfortable?.option || null,
      index: comfortable?.index ?? null,
      wajah: comfortable
        ? `${comfortable.option.name} ki rating sabse achhi hai — ${comfortable.option.rating}`
          + `${comfortable.option.price_inr !== null
            ? `, keemat ${formatTravelPrice(comfortable.option.price_inr)}`
            : ', keemat page par nahi mili'}.${backendWajah(comfortable)}`
        : 'Kisi option ki rating page par nahi mili, isliye aaramdayak wala pakka nahi bol sakti.',
    },
  ]

  let budgetNote: string | null = null
  if (budgetInr) {
    const inside = priced.filter(
      (row) => (row.option.price_inr ?? Infinity) <= budgetInr)
    budgetNote = priced.length
      ? `Budget ₹${budgetInr.toLocaleString('en-IN')} ke andar `
        + `${inside.length}/${priced.length} keemat wale option hain.`
      : 'Keemat hi nahi mili, isliye budget ke andar hai ya nahi, pakka nahi bol sakti.'
  }
  return { advice, budgetNote }
}

/* ------------------------------------------------------------------ */
/* Brain / boli gayi baat se draft                                     */
/* ------------------------------------------------------------------ */

export interface TravelBrainLike {
  route?: string
  intent?: string
  slots?: object | null
}

/** Brain intent/route se yatra pehchano. Anjaan naam par null. */
export function travelSectionFromBrain(
  intent: string, route?: string,
): TravelMode | 'travel' | null {
  const key = `${intent || ''} ${route || ''}`
    .toLowerCase().replace(/[\s-]+/g, '_')
  if (/(^|_)(train|rail)(_|$)/.test(key)) return 'train'
  if (/(^|_)(flight|hawai|plane)(_|$)/.test(key)) return 'flight'
  if (/(^|_)(hotel|stay|rukna)(_|$)/.test(key)) return 'hotel'
  if (/(^|_)(travel|yatra|trip|journey|ticket)(_|$)/.test(key)) return 'travel'
  return null
}

const slotText = (slots: Record<string, unknown>, keys: string[]): string => {
  for (const key of keys) {
    const value = slots[key]
    if (typeof value === 'string' && value.trim()) {
      return value.trim().slice(0, 200)
    }
    if (typeof value === 'number' && Number.isFinite(value)) {
      return String(value)
    }
  }
  return ''
}

const modeFromText = (text: string): TravelMode | null => {
  const lower = text.toLowerCase()
  if (/\bhotel\b|rukna|stay/.test(lower)) return 'hotel'
  if (/\bflight\b|hawai jahaaz|plane/.test(lower)) return 'flight'
  if (/\btrain\b|rail/.test(lower)) return 'train'
  return null
}

/** "Delhi se Mumbai" / "Jaipur me hotel" jaisa seedha parse. Na mile
 *  to khaali — jagah invent kabhi nahi hoti. */
export function placesFromText(text: string): { origin: string; destination: string } {
  const route = /\b([A-Za-z][A-Za-z .]{1,40}?)\s+se\s+([A-Za-z][A-Za-z .]{1,40}?)(?:\s+(?:tak|jana|jaana|ki|ka|ke|train|flight|ticket|kal|parso|aaj)\b|[,.?!]|$)/i
    .exec(text)
  if (route) {
    const origin = cleanPlace(route[1].replace(/^(mujhe|mujhko|hamein|humein)\s+/i, ''))
    const destination = cleanPlace(route[2])
    if (origin && destination) return { origin, destination }
  }
  const hotel = /\b([A-Za-z][A-Za-z .]{1,40}?)\s+(?:me|mein)\s+hotel\b/i.exec(text)
  if (hotel) return { origin: '', destination: cleanPlace(hotel[1]) }
  return { origin: '', destination: '' }
}

/**
 * Brain jawab se yatra draft. Brain slots (travel_mode/origin/
 * destination/travel_date/return_date/travellers/nights/budget_inr)
 * milein to wahi
 * sach hai; jo slot gayab hai wahi hissa boli gayi baat se bharta hai.
 * Galat tareekh slot me ho to khaali rahegi — panel me user bharega,
 * andaza nahi lagega.
 */
export function travelDraftFromBrain(
  brain: TravelBrainLike, text: string,
): TravelDraft {
  const slots = (brain.slots || {}) as Record<string, unknown>
  const section = travelSectionFromBrain(brain.intent || '', brain.route)
  const slotMode = slotText(slots, ['travel_mode', 'mode'])
  const mode: TravelMode = isTravelMode(slotMode)
    ? slotMode
    : section && section !== 'travel'
      ? section
      : modeFromText(text) || 'train'
  const places = placesFromText(text)
  const travelDate = slotText(slots, ['travel_date', 'date', 'departure_date'])
  const returnDate = slotText(slots, ['return_date', 'wapsi_date'])
  const travellers = parseCount(
    slots.travellers ?? slots.travelers ?? slots.passengers ?? slots.log, 100)
  const nights = parseCount(slots.nights ?? slots.raat, 365)
  const budget = parseBudget(slots.budget_inr ?? slots.budget)
  return {
    mode,
    origin: cleanPlace(slotText(slots, ['origin', 'from', 'kahan_se']))
      || places.origin,
    destination: cleanPlace(
      slotText(slots, ['destination', 'to', 'kahan', 'city']))
      || places.destination,
    travelDate: isValidTravelDate(travelDate) ? travelDate : '',
    returnDate: isValidTravelDate(returnDate) ? returnDate : '',
    travellers: travellers || 1,
    nights: nights ? String(nights) : '',
    budgetInr: budget ? String(budget) : '',
    source: 'brain',
  }
}

const NEGATED_TRAVEL =
  /\b(mat|nahi|nahin|dont|don't|do not|rehne do)\b[^.?!]*\b(train|flight|hotel|yatra|trip|ticket|book)\b/i

/** Rules-fallback pehchan. Mana kiya gaya kaam kabhi nahi banta.
 *  Emergency caller pehle sambhalta hai — ye function wahan nahi bulta. */
export function travelIntentFromText(text: string): TravelMode | 'travel' | null {
  const q = text.trim().toLowerCase().replace(/\s+/g, ' ')
  if (!q || q.length > 400 || NEGATED_TRAVEL.test(q)) return null
  const mode = modeFromText(q)
  const wantsTravel = /\b(yatra|trip|ticket|book|booking|khoj|dhundho|dhoondho|chahiye|jana hai|jaana hai|plan)\b/.test(q)
  if (mode && (wantsTravel || /\bse\b.+\b(tak|jana|jaana)\b/.test(q))) {
    return mode
  }
  if (/\b(yatra|trip)\b/.test(q) && wantsTravel) return 'travel'
  return null
}

/** Boli gayi baat se draft (rules fallback). Tareekh shabdon me ho to
 *  panel me bharni hogi — yahan tareekh invent nahi hoti. */
export function travelDraftFromText(text: string): TravelDraft {
  const mode = modeFromText(text) || 'train'
  const places = placesFromText(text)
  const people = /(\d{1,2})\s*(?:log|aadmi|person|people|travellers?)/i.exec(text)
  const nights = /(\d{1,3})\s*(?:raat|nights?)/i.exec(text)
  const budget = /(?:budget|ke andar|tak)\D{0,12}(₹?\s*[\d,]+(?:\s*(?:hazar|lakh|k))?)/i
    .exec(text)
  return {
    mode,
    origin: places.origin,
    destination: places.destination,
    travelDate: '',
    returnDate: '',
    travellers: people ? Math.min(100, Math.max(1, Number(people[1]))) : 1,
    nights: nights ? nights[1] : '',
    budgetInr: budget ? String(parseBudget(budget[1]) || '') : '',
    source: 'text',
  }
}

/* ------------------------------------------------------------------ */
/* Booking seema + galti ke plain jawab                                */
/* ------------------------------------------------------------------ */

/**
 * Booking summary (intent) pakki haan se pehle dikhane ke liye:
 * backend ki summary jaisi aayi waisi, saath me keemat aur seema.
 * Token yahan kabhi nahi dikhta — wo sirf attempt ke saath jata hai.
 */
export function travelBookingIntentSummary(
  intent: TravelBookingIntent,
): string {
  const price = intent.price_inr !== null
    ? ` Keemat ${formatTravelPrice(intent.price_inr)} hai.`
    : ' Pasand option ki keemat page par nahi mili thi, isliye rakam pakki nahi hai.'
  return `${intent.summary}${price} `
    + 'Saaf baat: asli booking/payment yahan nahi hoga, paisa kahin '
    + 'nahi jayega — haan ke baad backend jo seema batayega wahi '
    + 'sach dikhega.'
}

/**
 * Booking koshish ka imaandaar jawab. booked=false ho to pehli baat
 * yahi hogi ki booking NAHI hui — status/wajah uske baad. Nakli
 * "ho gaya" kabhi nahi.
 */
export function travelBookingReply(result: TravelBookingAttempt): string {
  if (result.booked) {
    return `Backend ne booking pakki boli hai (haalat: ${result.status}). `
      + 'Ticket/room ki asal jaankari usi site/app par jaanch lo.'
  }
  const wajah = result.status === 'not_configured'
    ? 'Asli booking wala hissa abhi juda hi nahi hai (not_configured), isliye booking ho hi nahi sakti thi.'
    : `Backend ki haalat: ${result.status}.`
  return `Booking nahi hui hai. ${wajah} `
    + `${result.reason ? `Backend ne kaha: ${result.reason} ` : ''}`
    + `${result.next_step ? `Aage ka kadam: ${result.next_step} ` : ''}`
    + 'Paisa kahin nahi gaya hai. Pasand wala option khol kar usi '
    + 'site/app par khud book karna hoga.'
}

/** Reminder-link ka imaandaar jawab: naya bana ya pehle se juda tha. */
export function travelReminderReply(
  result: TravelReminderLinkResult,
  whenLabel: string | null,
): string {
  const kab = whenLabel ? ` ${whenLabel} dila dungi.` : ''
  return result.created
    ? `Yaad jud gayi${result.title ? ` — ${result.title}` : ''}.${kab} Reminder wale hisse me bhi dikhega.`
    : `Yaad pehle se judi hai${result.title ? ` — ${result.title}` : ''}, dobara nahi banayi.${kab}`
}

/**
 * Expense-note ka imaandaar jawab. Rakam backend wali hi dikhegi;
 * keemat na mili ho to rakam khaali rahi, ye saaf bola jayega.
 */
export function travelExpenseReply(
  result: TravelExpenseNoteResult,
): string {
  const rakam = result.amount_inr !== null
    ? `Rakam ${formatTravelPrice(result.amount_inr)} note hui hai`
    : 'Pasand option ki keemat page par nahi mili thi, isliye rakam khaali rakhi hai — invent nahi ki'
  const due = result.due_date
    ? `, tareekh ${plainDateLabel(result.due_date)}`
    : ''
  return result.created
    ? `Kharch note ho gaya${result.name ? ` — ${result.name}` : ''}. ${rakam}${due}. Paisa kahin nahi gaya, sirf note hai.`
    : `Kharch note pehle se hai${result.name ? ` — ${result.name}` : ''}, dobara nahi banaya. ${rakam}${due}. Paisa kahin nahi gaya.`
}

export function travelErrorMessage(error: unknown, kaam: string): string {
  const status = (error as { statusCode?: unknown } | null)?.statusCode
  const name = (error as { name?: unknown } | null)?.name
  if (name === 'NetworkError' || status === 502 || status === 503) {
    return `${kaam} abhi nahi ho paya — backend abhi juda nahi hai. Nakli result nahi dikhaya hai. Backend jud jaye to dobara try karo.`
  }
  if (status === 401 || name === 'AuthError') {
    return `${kaam} abhi nahi ho paya — pehle Vaani se judna hoga. Naya account chupke se nahi banaya hai. Upar izaazat on karke pehle ek baat-cheet karo, phir dobara try karo.`
  }
  if (status === 404) {
    return `${kaam} nahi ho paya — ye yatra plan backend par mila nahi. List dobara load karke try karo.`
  }
  if (status === 429) {
    return `${kaam} abhi nahi ho paya — limit lag gayi hai, bahut zyada koshish ho gayi. Thodi der ruk ke dobara try karo.`
  }
  if (status === 409) {
    return `${kaam} abhi nahi hua — pehle summary dekh kar pakki haan bolo, bina confirm kiye ye kaam nahi hoga.`
  }
  if (status === 422 || status === 400) {
    const detail = error instanceof Error ? error.message : ''
    return detail || `${kaam} ke liye di gayi jaankari theek nahi lagi. Check karke dobara try karo — kuch bheja nahi gaya.`
  }
  const detail = error instanceof Error ? error.message : ''
  return `${kaam} nahi ho paya${detail ? ` — ${detail}` : ''}. Kuch hua hai ya nahi, pakka nahi hai — list load karke check karo.`
}

