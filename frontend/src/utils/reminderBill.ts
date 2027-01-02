/**
 * Reminder + Bill ki shuddh (pure) logic — koi network/DOM nahi, taaki
 * har hissa test ho sake. Panel/App sirf dikhate aur backend bulate
 * hain; faisle yahan hote hain:
 * - Hinglish samay samajhna (kal/parso/har somvaar/subah 9 baje),
 *   Asia/Calcutta ke hisaab se. Adhura/galat samay ho to sawaal —
 *   andaza kabhi nahi lagta.
 * - Plain bhasha me samay bolna ("kal subah 9 baje").
 * - Bill due chetaavni, list ka kram, list se hi grounded jawab
 *   (rakam invent kabhi nahi).
 * - Brain slots milein to unhe prathmikta; na milein to imaandaar
 *   Hinglish parse. Ek draft ek hi baar banta hai — double-create
 *   rokna App ke ek-raasta flow ka kaam hai, yahan draft ek hi hai.
 */

import {
  BILL_KIND_LABELS, BILL_RECURRENCE_LABELS, REMINDER_RECURRENCE_LABELS,
  isBillPaid, isBillRecurrence, isReminderActive, isReminderRecurrence,
  isValidDueDate,
  type BillCreate, type BillKind, type BillRead, type BillRecurrence,
  type ReminderCreate, type ReminderRead, type ReminderRecurrence,
} from '../types/reminderBill.ts'

/* ------------------------------------------------------------------ */
/* Asia/Calcutta samay — IST hamesha UTC+5:30 hai, DST nahi hota,     */
/* isliye seedha hisaab pakka aur test me sthir hai.                   */
/* ------------------------------------------------------------------ */

const IST_OFFSET_MS = 5.5 * 60 * 60 * 1000

export interface IstParts {
  year: number
  month: number // 1-12
  day: number
  hour: number // 0-23
  minute: number
  /** 0 = ravivaar ... 6 = shanivaar (IST din ke hisaab se) */
  weekday: number
}

export function istParts(ms: number): IstParts {
  const shifted = new Date(ms + IST_OFFSET_MS)
  return {
    year: shifted.getUTCFullYear(),
    month: shifted.getUTCMonth() + 1,
    day: shifted.getUTCDate(),
    hour: shifted.getUTCHours(),
    minute: shifted.getUTCMinutes(),
    weekday: shifted.getUTCDay(),
  }
}

export function istToUtcMs(
  year: number, month: number, day: number, hour: number, minute: number,
): number {
  return Date.UTC(year, month - 1, day, hour, minute) - IST_OFFSET_MS
}

/** IST tareekh me din jodo/ghato (mahina/saal khud sambhalta hai). */
export function addIstDays(
  parts: Pick<IstParts, 'year' | 'month' | 'day'>, days: number,
): { year: number; month: number; day: number; weekday: number } {
  const date = new Date(Date.UTC(parts.year, parts.month - 1, parts.day + days))
  return {
    year: date.getUTCFullYear(),
    month: date.getUTCMonth() + 1,
    day: date.getUTCDate(),
    weekday: date.getUTCDay(),
  }
}

export const WEEKDAY_NAMES = [
  'ravivaar', 'somvaar', 'mangalvaar', 'budhvaar', 'guruvaar', 'shukravaar', 'shanivaar',
] as const

const MONTH_NAMES = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
]

const pad2 = (value: number) => String(value).padStart(2, '0')

export const dueDateOf = (parts: { year: number; month: number; day: number }): string =>
  `${parts.year}-${pad2(parts.month)}-${pad2(parts.day)}`

/** Din ka hissa plain bhasha me. */
export function partOfDayLabel(hour: number): string {
  if (hour >= 5 && hour < 12) return 'subah'
  if (hour >= 12 && hour < 17) return 'dopahar'
  if (hour >= 17 && hour < 21) return 'shaam'
  return 'raat'
}

const hour12 = (hour: number) => (hour % 12 === 0 ? 12 : hour % 12)

export function plainTimeLabel(hour: number, minute: number): string {
  const minutes = minute ? `:${pad2(minute)}` : ''
  return `${partOfDayLabel(hour)} ${hour12(hour)}${minutes} baje`
}

/** Do IST tareekhon ke beech din ka antar (b - a). */
function istDayDiff(
  a: { year: number; month: number; day: number },
  b: { year: number; month: number; day: number },
): number {
  const ms = Date.UTC(b.year, b.month - 1, b.day) - Date.UTC(a.year, a.month - 1, a.day)
  return Math.round(ms / 86_400_000)
}

/**
 * Samay plain Hinglish me: "kal subah 9 baje", "aaj shaam 6:30 baje",
 * "parso raat 10 baje", door ho to "somvaar, 29 December, subah 9 baje".
 * Hamesha Asia/Calcutta ke hisaab se, chahe device kahin bhi ho.
 */
export function plainWhenLabel(iso: string, nowMs = Date.now()): string {
  const ms = Date.parse(iso)
  if (!Number.isFinite(ms)) return 'samay samajh nahi aaya'
  const parts = istParts(ms)
  const today = istParts(nowMs)
  const diff = istDayDiff(today, parts)
  const time = plainTimeLabel(parts.hour, parts.minute)
  if (diff === 0) return `aaj ${time}`
  if (diff === 1) return `kal ${time}`
  if (diff === 2) return `parso ${time}`
  if (diff === -1) return `kal (beeta hua) ${time}`
  const dateLabel = `${WEEKDAY_NAMES[parts.weekday]}, ${parts.day} ${MONTH_NAMES[parts.month - 1]}`
  return `${dateLabel}, ${time}`
}

/** Sirf tareekh plain bhasha me (bill due ke liye). */
export function plainDateLabel(dueDate: string, nowMs = Date.now()): string {
  if (!isValidDueDate(dueDate)) return 'tareekh samajh nahi aayi'
  const [year, month, day] = dueDate.split('-').map(Number)
  const today = istParts(nowMs)
  const diff = istDayDiff(today, { year, month, day })
  const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay()
  const full = `${WEEKDAY_NAMES[weekday]}, ${day} ${MONTH_NAMES[month - 1]}`
  if (diff === 0) return `aaj (${full})`
  if (diff === 1) return `kal (${full})`
  if (diff === 2) return `parso (${full})`
  if (diff === -1) return `kal due tha (${full})`
  if (diff < -1) return `${-diff} din pehle due tha (${full})`
  return full
}

/* ------------------------------------------------------------------ */
/* Hinglish samay parse — adhura ho to sawaal, andaza kabhi nahi       */
/* ------------------------------------------------------------------ */

export type WhenParse =
  | { ok: true; remindAt: string; recurrence: ReminderRecurrence }
  | { ok: false; question: string; missing: 'time' | 'ampm' | 'date' | 'past' | 'invalid' }

const HINDI_NUMBERS: Record<string, number> = {
  ek: 1, do: 2, teen: 3, chaar: 4, char: 4, paanch: 5, panch: 5,
  chhe: 6, chhah: 6, saat: 7, aath: 8, nau: 9, dus: 10, das: 10,
  gyarah: 11, barah: 12,
}
const NUMBER_WORDS = Object.keys(HINDI_NUMBERS).join('|')

const WEEKDAY_WORDS: Record<string, number> = {
  ravivaar: 0, ravivar: 0, sunday: 0,
  somvaar: 1, somvar: 1, monday: 1,
  mangalvaar: 2, mangalvar: 2, tuesday: 2,
  budhvaar: 3, budhvar: 3, wednesday: 3,
  guruvaar: 4, guruvar: 4, thursday: 4,
  shukravaar: 5, shukravar: 5, friday: 5,
  shanivaar: 6, shanivar: 6, saturday: 6,
}
const WEEKDAY_WORD_RE = Object.keys(WEEKDAY_WORDS).join('|')

const MONTH_WORDS: Record<string, number> = {
  january: 1, janvari: 1, february: 2, farvari: 2, march: 3,
  april: 4, may: 5, mai: 5, june: 6, july: 7, julaai: 7,
  august: 8, agast: 8, september: 9, october: 10, november: 11,
  december: 12, disambar: 12,
}

interface TimeHit { hour: number; minute: number; rawHour: number; ambiguous: boolean }

function convertHour(rawHour: number, part: string | null, ampm: string | null): number | null {
  if (rawHour > 23) return null
  if (ampm) {
    if (rawHour < 1 || rawHour > 12) return null
    if (ampm === 'am') return rawHour % 12
    return rawHour % 12 + 12
  }
  if (rawHour > 12) return rawHour // 24-ghante wala samay saaf hai
  if (!part) return null // "9 baje" — subah ya raat? andaza nahi
  switch (part) {
    case 'subah': return rawHour % 12
    case 'dopahar': return rawHour === 12 ? 12 : rawHour + 12
    case 'shaam': return rawHour === 12 ? null : rawHour + 12
    case 'raat':
      if (rawHour === 12) return 0
      return rawHour <= 4 ? rawHour : rawHour + 12
    default: return null
  }
}

/** Samay wala hissa dhoondho. Samay hi na mile to null. */
function findTime(q: string): TimeHit | 'invalid' | null {
  const part = /\b(subah|dopahar|shaam|raat)\b/.exec(q)?.[1] || null
  const ampm = /\b(am|pm)\b/.exec(q)?.[1] || null

  // "saade nau baje" 9:30, "sava nau" 9:15, "paune dus" 9:45,
  // "dedh baje" 1:30, "dhai baje" 2:30.
  const special = new RegExp(
    `\\b(saade|sade|sava|paune|pauna)\\s+(\\d{1,2}|${NUMBER_WORDS})\\s*(?:baje)?\\b`,
  ).exec(q)
  if (special) {
    const base = /^\d+$/.test(special[2]) ? Number(special[2]) : HINDI_NUMBERS[special[2]]
    let rawHour = base
    let minute = 0
    if (special[1].startsWith('saade') || special[1] === 'sade') minute = 30
    else if (special[1] === 'sava') minute = 15
    else { rawHour = base - 1; minute = 45 }
    if (rawHour < 0 || rawHour > 23) return 'invalid'
    const hour = convertHour(rawHour, part, ampm)
    return hour === null
      ? { hour: rawHour, minute, rawHour, ambiguous: true }
      : { hour, minute, rawHour, ambiguous: false }
  }
  if (/\bdedh\s+baje\b/.test(q)) {
    const hour = convertHour(1, part, ampm)
    return hour === null
      ? { hour: 1, minute: 30, rawHour: 1, ambiguous: true }
      : { hour, minute: 30, rawHour: 1, ambiguous: false }
  }
  if (/\bdhai\s+baje\b/.test(q)) {
    const hour = convertHour(2, part, ampm)
    return hour === null
      ? { hour: 2, minute: 30, rawHour: 2, ambiguous: true }
      : { hour, minute: 30, rawHour: 2, ambiguous: false }
  }

  const numeric = new RegExp(
    `(\\d{1,2})(?::(\\d{2}))?\\s*(?:baje|am|pm)\\b`
    + `|\\b(?:subah|dopahar|shaam|raat)\\s+(\\d{1,2})(?::(\\d{2}))?\\b`
    + `|\\b(${NUMBER_WORDS})\\s+baje\\b`,
  ).exec(q)
  if (!numeric) return null
  const rawHour = numeric[1] ? Number(numeric[1])
    : numeric[3] ? Number(numeric[3])
      : HINDI_NUMBERS[numeric[5]]
  const minute = numeric[2] ? Number(numeric[2]) : numeric[4] ? Number(numeric[4]) : 0
  if (rawHour > 23 || minute > 59 || (rawHour === 0 && !part && !ampm)) return 'invalid'
  const hour = convertHour(rawHour, part, ampm)
  return hour === null
    ? { hour: rawHour, minute, rawHour, ambiguous: true }
    : { hour, minute, rawHour, ambiguous: false }
}

/**
 * Hinglish baat se reminder ka samay + dohraav.
 * "kal subah 9 baje", "parso shaam 6:30 baje", "har somvaar subah 10 baje",
 * "har roz raat 9 baje", "har mahine ki 5 tareekh subah 9 baje",
 * "15 January subah 9 baje". Samay adhura/galat/beeta ho to sawaal.
 */
export function parseHinglishWhen(rawText: string, nowMs = Date.now()): WhenParse {
  const q = ` ${rawText.trim().toLowerCase().replace(/\s+/g, ' ')} `
  const today = istParts(nowMs)
  const time = findTime(q)

  // Dohraav pehle pehchano.
  let recurrence: ReminderRecurrence = 'none'
  let weekday: number | null = null
  let monthDay: number | null = null
  const harWeekday = new RegExp(`\\bhar\\s+(${WEEKDAY_WORD_RE})\\b`).exec(q)
  if (/\bhar\s+(roz|din)\b|\brozana\b|\bdaily\b/.test(q)) recurrence = 'daily'
  else if (harWeekday) {
    recurrence = 'weekly'
    weekday = WEEKDAY_WORDS[harWeekday[1]]
  } else if (/\bhar\s+hafte\b|\bweekly\b/.test(q)) {
    recurrence = 'weekly'
    const named = new RegExp(`\\b(${WEEKDAY_WORD_RE})\\b`).exec(q)
    if (named) weekday = WEEKDAY_WORDS[named[1]]
  } else if (/\bhar\s+mahine\b|\bmonthly\b/.test(q)) {
    recurrence = 'monthly'
    const dayMatch = /\b(?:ki\s+)?(\d{1,2})\s+tareekh\b/.exec(q)
    if (dayMatch) monthDay = Number(dayMatch[1])
  }

  if (time === 'invalid') {
    return { ok: false, missing: 'invalid',
      question: 'Samay samajh nahi aaya — ghanta sahi nahi laga. Dobara bolo, jaise "kal subah 9 baje".' }
  }
  if (!time) {
    return { ok: false, missing: 'time',
      question: 'Kitne baje yaad dilau? Samay bolo, jaise "subah 9 baje" ya "shaam 6 baje" — main andaza nahi lagaungi.' }
  }
  if (time.ambiguous) {
    return { ok: false, missing: 'ampm',
      question: `${time.rawHour} baje subah ya shaam/raat? Ye saaf bolo, main andaza nahi lagaungi.` }
  }

  // Din tay karo.
  let date: { year: number; month: number; day: number } | null = null
  let explicitPastCheck = true
  if (recurrence === 'daily') {
    // Aaj ka samay baaki ho to aaj se, warna kal se shuru — summary me
    // pehla samay saaf dikhega, confirm aap karenge.
    const todayMs = istToUtcMs(today.year, today.month, today.day, time.hour, time.minute)
    date = todayMs > nowMs ? today : addIstDays(today, 1)
    explicitPastCheck = false
  } else if (recurrence === 'weekly') {
    if (weekday === null) {
      return { ok: false, missing: 'date',
        question: 'Har hafte kis din yaad dilau? Din bolo, jaise "har somvaar".' }
    }
    let ahead = (weekday - today.weekday + 7) % 7
    const candidate = addIstDays(today, ahead)
    if (ahead === 0
      && istToUtcMs(candidate.year, candidate.month, candidate.day, time.hour, time.minute) <= nowMs) {
      ahead = 7
    }
    date = addIstDays(today, ahead)
    explicitPastCheck = false
  } else if (recurrence === 'monthly') {
    if (monthDay === null || monthDay < 1 || monthDay > 31) {
      return { ok: false, missing: 'date',
        question: 'Har mahine ki kaunsi tareekh ko yaad dilau? Jaise "har mahine ki 5 tareekh".' }
    }
    const thisMonth = { year: today.year, month: today.month, day: monthDay }
    const thisMs = istToUtcMs(thisMonth.year, thisMonth.month, thisMonth.day, time.hour, time.minute)
    date = thisMs > nowMs
      ? thisMonth
      : { year: today.month === 12 ? today.year + 1 : today.year,
          month: today.month === 12 ? 1 : today.month + 1, day: monthDay }
    explicitPastCheck = false
  } else {
    const relative = /\b(aaj|kal|parso|narso)\b/.exec(q)?.[1]
    const namedWeekday = new RegExp(`\\b(${WEEKDAY_WORD_RE})\\b`).exec(q)
    const monthName = Object.keys(MONTH_WORDS).find((name) =>
      new RegExp(`\\b\\d{1,2}\\s+${name}\\b`).test(q))
    const tareekh = /\b(\d{1,2})\s+tareekh\b/.exec(q)
    if (relative) {
      const ahead = relative === 'aaj' ? 0 : relative === 'kal' ? 1 : relative === 'parso' ? 2 : 3
      date = addIstDays(today, ahead)
    } else if (monthName) {
      const day = Number(new RegExp(`\\b(\\d{1,2})\\s+${monthName}\\b`).exec(q)![1])
      const month = MONTH_WORDS[monthName]
      if (day < 1 || day > 31) {
        return { ok: false, missing: 'invalid', question: 'Tareekh sahi nahi lagi. Dobara bolo, jaise "15 January subah 9 baje".' }
      }
      date = { year: today.year, month, day }
      if (istToUtcMs(date.year, date.month, date.day, time.hour, time.minute) <= nowMs
        && istDayDiff(today, date) < -180) {
        date = { ...date, year: today.year + 1 } // saal ke aakhir me agle saal ki January
        explicitPastCheck = false
      }
    } else if (tareekh) {
      const day = Number(tareekh[1])
      if (day < 1 || day > 31) {
        return { ok: false, missing: 'invalid', question: 'Tareekh sahi nahi lagi. Dobara bolo, jaise "15 tareekh subah 9 baje".' }
      }
      // Is mahine ki tareekh aane wali ho to wahi, beet gayi ho to agle
      // mahine ki — summary me poori tareekh dikhegi, confirm aap karenge.
      const thisMonth = { year: today.year, month: today.month, day }
      date = istToUtcMs(thisMonth.year, thisMonth.month, day, time.hour, time.minute) > nowMs
        ? thisMonth
        : { year: today.month === 12 ? today.year + 1 : today.year,
            month: today.month === 12 ? 1 : today.month + 1, day }
      explicitPastCheck = false
    } else if (namedWeekday) {
      weekday = WEEKDAY_WORDS[namedWeekday[1]]
      const ahead = (weekday - today.weekday + 7) % 7
      date = addIstDays(today, ahead)
    } else {
      // Sirf samay bola, din nahi: aaj ka samay baaki ho to aaj,
      // beet gaya ho to sawaal — kal ka andaza nahi.
      const todayMs = istToUtcMs(today.year, today.month, today.day, time.hour, time.minute)
      if (todayMs <= nowMs) {
        return { ok: false, missing: 'past',
          question: `Aaj ${plainTimeLabel(time.hour, time.minute)} ka samay nikal gaya hai. Kal ${plainTimeLabel(time.hour, time.minute)} kar doon, ya koi aur din bolo?` }
      }
      date = today
    }
  }

  const remindMs = istToUtcMs(date.year, date.month, date.day, time.hour, time.minute)
  if (explicitPastCheck && remindMs <= nowMs) {
    return { ok: false, missing: 'past',
      question: `Ye samay beet chuka hai (${plainWhenLabel(new Date(remindMs).toISOString(), nowMs)}). Aane wala samay bolo, main beete samay par reminder nahi banaungi.` }
  }
  return { ok: true, remindAt: new Date(remindMs).toISOString(), recurrence }
}

/* ------------------------------------------------------------------ */
/* Baat pehchanna: reminder banana / list / bill poochhna / bill jodna */
/* ------------------------------------------------------------------ */

export type ReminderBillSection = 'reminder' | 'bill'

export type ReminderBillIntent =
  | { kind: 'create_reminder' }
  | { kind: 'list_reminders' }
  | { kind: 'bill_query' }
  | { kind: 'add_bill' }
  | { kind: 'open'; section: ReminderBillSection }

const NEGATED_ACTION =
  /\b(mat|nahi|nahin|dont|don't|do not|rehne do)\b[^.?!]*\b(yaad|reminder|bill|recharge|jod|lagao|banao)\b/i

const cleanQuery = (text: string) =>
  text.trim().toLowerCase().replace(/\s+/g, ' ').replace(/[.!?।]+$/u, '')

/**
 * Rules-fallback pehchan. Mana kiya gaya kaam kabhi nahi banta.
 * Emergency caller pehle sambhalta hai — ye function wahan nahi bulta.
 */
export function reminderBillIntentFromText(text: string): ReminderBillIntent | null {
  const q = cleanQuery(text)
  if (!q || q.length > 400 || NEGATED_ACTION.test(q)) return null

  const wantsReminder = /\b(yaad dila|yaad dilana|yaad dilao|yaad dilwa|reminder)\b/.test(q)
  const wantsList = /\b(dikhao|dikha|list|batao|kya kya|kaun kaun|aane wale)\b/.test(q)
  if (wantsReminder && wantsList && !/\b(yaad dila dena|yaad dilana hai|reminder lagao|reminder banao|reminder set)\b/.test(q)) {
    return { kind: 'list_reminders' }
  }
  if (/\b(yaad dila|yaad dilana|yaad dilao|yaad dilwa)\b/.test(q)
    || /\breminder\s+(lagao|banao|set|kar do|rakh do)\b/.test(q)) {
    return { kind: 'create_reminder' }
  }
  if (/\breminder\b/.test(q) && wantsList) return { kind: 'list_reminders' }

  const billWord = /\b(bill|recharge)\b/.test(q)
  if (billWord) {
    if (/\b(jod do|jodna|note kar|note kar lo|yaad rakh|yaad rakhna|laga do|add kar|likh lo)\b/.test(q)
      && /\b(rupaye|rs|₹|\d)\b/.test(q)) {
      return { kind: 'add_bill' }
    }
    if (/\b(kitna|kitne|kab|due|baaki|baki|dikhao|list|batao|khatm|expire|bharna hai|bharne)\b/.test(q)) {
      return { kind: 'bill_query' }
    }
    return { kind: 'open', section: 'bill' }
  }
  if (/\b(reminder|calendar)\b/.test(q)) return { kind: 'open', section: 'reminder' }
  return null
}

/** Samay/dohraav wale shabd hata kar reminder ka title nikalo. */
export function reminderTitleFromText(text: string): string | null {
  let title = ` ${text.trim()} `
  title = title
    .replace(/\b(har\s+(roz|din|hafte|mahine|somvaar|somvar|mangalvaar|mangalvar|budhvaar|budhvar|guruvaar|guruvar|shukravaar|shukravar|shanivaar|shanivar|ravivaar|ravivar)|rozana|daily|weekly|monthly)\b/gi, ' ')
    .replace(/\b(aaj|kal|parso|narso)\b/gi, ' ')
    .replace(new RegExp(`\\b(${WEEKDAY_WORD_RE})\\s*(ko)?\\b`, 'gi'), ' ')
    .replace(/\b\d{1,2}\s+(tareekh|january|janvari|february|farvari|march|april|may|mai|june|july|julaai|august|agast|september|october|november|december|disambar)\s*(ko)?\b/gi, ' ')
    .replace(/\bki\s+\d{1,2}\s+tareekh\b/gi, ' ')
    .replace(new RegExp(`\\b(saade|sade|sava|paune|pauna)\\s+(\\d{1,2}|${NUMBER_WORDS})\\s*(baje)?\\b`, 'gi'), ' ')
    .replace(/\b(dedh|dhai)\s+baje\b/gi, ' ')
    .replace(/\b\d{1,2}(:\d{2})?\s*(baje|am|pm)\b/gi, ' ')
    .replace(new RegExp(`\\b(${NUMBER_WORDS})\\s+baje\\b`, 'gi'), ' ')
    .replace(/\b(subah|dopahar|shaam|raat)\s+\d{1,2}(:\d{2})?\b/gi, ' ')
    .replace(/\b(subah|dopahar|shaam|raat)\b/gi, ' ')
    .replace(/\b(yaad dila dena|yaad dila do|yaad dilana hai|yaad dilana|yaad dilao|yaad dilwa dena|yaad dilwa do|yaad dila|reminder lagao|reminder banao|reminder set karo|reminder set kar do|reminder rakho|reminder)\b/gi, ' ')
    .replace(/^(?:\s*(?:vaani|saarthi|bhai|mujhe|please|zara|ek)\b)+/gi, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .replace(/^(ko|par|me|mein|ki|ka|ke)\s+/i, '')
    .replace(/\s+(ko|par|ki|ka|ke|hai)$/i, '')
    .trim()
  if (!title || title.length < 2) return null
  return (title.charAt(0).toUpperCase() + title.slice(1)).slice(0, 200)
}

export interface ReminderDraft {
  title: string
  remindAt: string
  recurrence: ReminderRecurrence
  note?: string
  /** 'brain' matlab brain slots se aaya, 'rules' matlab Hinglish parse se. */
  source: 'brain' | 'rules'
}

export type DraftResult<T> =
  | { ok: true; draft: T }
  | { ok: false; question: string }

/** Bolne/text se reminder draft — samay adhura ho to sawaal, draft nahi. */
export function reminderDraftFromText(text: string, nowMs = Date.now()): DraftResult<ReminderDraft> {
  const when = parseHinglishWhen(text, nowMs)
  if (!when.ok) return { ok: false, question: when.question }
  const title = reminderTitleFromText(text)
  if (!title) {
    return { ok: false, question: 'Kis cheez ki yaad dilau? Naam bolo, jaise "doctor ki yaad dila dena".' }
  }
  return { ok: true, draft: { title, remindAt: when.remindAt, recurrence: when.recurrence, source: 'rules' } }
}

export interface BillDraft {
  name: string
  kind: BillKind
  amountInr: number | null
  dueDate: string
  recurrence: BillRecurrence
  note?: string
  source: 'brain' | 'rules'
}

const BILL_NAME_WORDS: Array<{ pattern: RegExp; name: string; kind: BillKind }> = [
  { pattern: /\bbijli\b/, name: 'Bijli ka bill', kind: 'bill' },
  { pattern: /\bpani\b/, name: 'Pani ka bill', kind: 'bill' },
  { pattern: /\bgas\b/, name: 'Gas ka bill', kind: 'bill' },
  { pattern: /\bbroadband|wifi|wi-fi|internet\b/, name: 'Internet/broadband bill', kind: 'bill' },
  { pattern: /\bdth\b/, name: 'DTH recharge', kind: 'recharge' },
  { pattern: /\bjio\b/, name: 'Jio recharge', kind: 'recharge' },
  { pattern: /\bairtel\b/, name: 'Airtel recharge', kind: 'recharge' },
  { pattern: /\b(vi|vodafone|idea)\b/, name: 'Vi recharge', kind: 'recharge' },
  { pattern: /\b(credit card|card)\b/, name: 'Credit card bill', kind: 'bill' },
  { pattern: /\b(kiraya|rent)\b/, name: 'Kiraya', kind: 'bill' },
  { pattern: /\b(school|college)\b.*\bfees?\b|\bfees?\b/, name: 'Fees', kind: 'bill' },
]

export function billNameFromText(text: string): { name: string; kind: BillKind } | null {
  const q = cleanQuery(text)
  const known = BILL_NAME_WORDS.find((row) => row.pattern.test(q))
  if (known) return { name: known.name, kind: known.kind }
  if (/\brecharge\b/.test(q)) return { name: 'Mobile recharge', kind: 'recharge' }
  if (/\bbill\b/.test(q)) return { name: 'Bill', kind: 'bill' }
  return null
}

/** Rakam boli gayi ho tabhi — na boli ho to null, invent kabhi nahi. */
export function amountFromText(text: string): number | null {
  const q = cleanQuery(text).replace(/,/g, '')
  const scaled = /(\d+(?:\.\d+)?)\s*(hazar|thousand)\b/.exec(q)
  if (scaled) {
    const value = Math.round(Number(scaled[1]) * 1000)
    return value > 0 ? value : null
  }
  const withUnit = /(?:₹|rs\.?|rupaye|rupees)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:₹|rs\.?|rupaye|rupees|ka|ki)\b/.exec(q)
  if (withUnit) {
    const value = Number(withUnit[1] || withUnit[2])
    return Number.isFinite(value) && value > 0 ? value : null
  }
  return null
}

/** Due tareekh: "15 tareekh", "15 January", "kal/parso". Na mile to null. */
export function dueDateFromText(text: string, nowMs = Date.now()): string | null {
  const q = cleanQuery(text)
  const today = istParts(nowMs)
  const relative = /\b(aaj|kal|parso)\b/.exec(q)?.[1]
  if (relative) {
    const ahead = relative === 'aaj' ? 0 : relative === 'kal' ? 1 : 2
    return dueDateOf(addIstDays(today, ahead))
  }
  const monthName = Object.keys(MONTH_WORDS).find((name) =>
    new RegExp(`\\b\\d{1,2}\\s+${name}\\b`).test(q))
  if (monthName) {
    const day = Number(new RegExp(`\\b(\\d{1,2})\\s+${monthName}\\b`).exec(q)![1])
    const month = MONTH_WORDS[monthName]
    if (day < 1 || day > 31) return null
    let date = { year: today.year, month, day }
    if (istDayDiff(today, date) < 0) date = { ...date, year: today.year + 1 }
    return dueDateOf(date)
  }
  const tareekh = /\b(\d{1,2})\s+tareekh\b/.exec(q)
  if (tareekh) {
    const day = Number(tareekh[1])
    if (day < 1 || day > 31) return null
    const thisMonth = { year: today.year, month: today.month, day }
    const date = istDayDiff(today, thisMonth) >= 0
      ? thisMonth
      : { year: today.month === 12 ? today.year + 1 : today.year,
          month: today.month === 12 ? 1 : today.month + 1, day }
    return dueDateOf(date)
  }
  return null
}

/** Bolne/text se bill draft — due tareekh na mile to sawaal, draft nahi. */
export function billDraftFromText(text: string, nowMs = Date.now()): DraftResult<BillDraft> {
  const named = billNameFromText(text)
  if (!named) {
    return { ok: false, question: 'Kaunsa bill ya recharge jodun? Naam bolo, jaise "bijli ka bill" ya "Jio recharge".' }
  }
  const dueDate = dueDateFromText(text, nowMs)
  if (!dueDate) {
    return { ok: false, question: `${named.name} kab due hai? Tareekh bolo, jaise "15 tareekh" — main andaza nahi lagaungi.` }
  }
  const q = cleanQuery(text)
  const recurrence: BillRecurrence = /\bhar\s+mahine\b|\bmonthly\b/.test(q)
    ? 'monthly'
    : /\bhar\s+hafte\b|\bweekly\b/.test(q) ? 'weekly' : 'none'
  return {
    ok: true,
    draft: {
      name: named.name, kind: named.kind,
      amountInr: amountFromText(text), dueDate, recurrence, source: 'rules',
    },
  }
}

/* ------------------------------------------------------------------ */
/* Brain slots — milein to prathmikta, na milein to Hinglish parse     */
/* ------------------------------------------------------------------ */

export interface BrainLike {
  route?: string
  intent?: string
  slots?: object | null
}

/** Brain intent/route se section. Brain ke naam reminder/bill/recharge/
 *  calendar jaise ho sakte hain; anjaan naam par null, guess nahi. */
export function reminderBillSectionFromBrain(
  intent: string, route?: string,
): ReminderBillSection | null {
  const key = `${intent || ''} ${route || ''}`.toLowerCase().replace(/[\s-]+/g, '_')
  if (/(^|_)(bill|recharge)(_|$)/.test(key)) return 'bill'
  if (/(^|_)(reminder|calendar|yaad)(_|$)/.test(key)) return 'reminder'
  return null
}

const slotText = (slots: Record<string, unknown>, keys: string[]): string | null => {
  for (const key of keys) {
    const value = slots[key]
    if (typeof value === 'string' && value.trim()) return value.trim().slice(0, 300)
    if (typeof value === 'number' && Number.isFinite(value)) return String(value)
  }
  return null
}

/**
 * Brain jawab se reminder draft. Brain slots (title/remind_at/recurrence)
 * milein to wahi sach hai; jo slot gayab hai wahi hissa Hinglish parse se
 * bharta hai. Brain ka samay galat/beeta ho to sawaal — chupke se dusra
 * samay nahi banta, aur ek draft hi banta hai (double-create kabhi nahi).
 */
export function reminderDraftFromBrain(
  brain: BrainLike, text: string, nowMs = Date.now(),
): DraftResult<ReminderDraft> {
  const slots = (brain.slots || {}) as Record<string, unknown>
  const brainTitle = slotText(slots, ['reminder_title', 'title', 'name'])
  const brainWhen = slotText(slots, ['remind_at', 'reminder_at', 'datetime', 'time'])
  const brainRecurrence = slotText(slots, ['recurrence', 'repeat'])
  const brainNote = slotText(slots, ['note']) || undefined

  if (brainWhen) {
    const ms = Date.parse(brainWhen)
    if (!Number.isFinite(ms)) {
      // Brain ne samay shabdon me diya ho ("kal subah 9 baje") to wahi
      // Hinglish parse se pakka karo; na bane to sawaal.
      const parsed = parseHinglishWhen(brainWhen, nowMs)
      if (!parsed.ok) return { ok: false, question: parsed.question }
      const title = brainTitle || reminderTitleFromText(text)
      if (!title) return { ok: false, question: 'Kis cheez ki yaad dilau? Naam bolo, jaise "doctor ki yaad dila dena".' }
      return { ok: true, draft: {
        title, remindAt: parsed.remindAt,
        recurrence: isReminderRecurrence(brainRecurrence) ? brainRecurrence : parsed.recurrence,
        note: brainNote, source: 'brain',
      } }
    }
    if (ms <= nowMs && (!isReminderRecurrence(brainRecurrence) || brainRecurrence === 'none')) {
      return { ok: false,
        question: `Brain ne jo samay diya wo beet chuka hai (${plainWhenLabel(new Date(ms).toISOString(), nowMs)}). Aane wala samay bolo, beete samay par reminder nahi banaungi.` }
    }
    const title = brainTitle || reminderTitleFromText(text)
    if (!title) return { ok: false, question: 'Kis cheez ki yaad dilau? Naam bolo, jaise "doctor ki yaad dila dena".' }
    return { ok: true, draft: {
      title, remindAt: new Date(ms).toISOString(),
      recurrence: isReminderRecurrence(brainRecurrence) ? brainRecurrence : 'none',
      note: brainNote, source: 'brain',
    } }
  }

  // Brain ne sirf title/recurrence diya: samay Hinglish parse se.
  const parsed = parseHinglishWhen(text, nowMs)
  if (!parsed.ok) return { ok: false, question: parsed.question }
  const title = brainTitle || reminderTitleFromText(text)
  if (!title) return { ok: false, question: 'Kis cheez ki yaad dilau? Naam bolo, jaise "doctor ki yaad dila dena".' }
  return { ok: true, draft: {
    title, remindAt: parsed.remindAt,
    recurrence: isReminderRecurrence(brainRecurrence) ? brainRecurrence : parsed.recurrence,
    note: brainNote, source: brainTitle ? 'brain' : 'rules',
  } }
}

/** Brain jawab se bill draft — slots prathmik, gayab hissa parse se. */
export function billDraftFromBrain(
  brain: BrainLike, text: string, nowMs = Date.now(),
): DraftResult<BillDraft> {
  const slots = (brain.slots || {}) as Record<string, unknown>
  const brainName = slotText(slots, ['bill_name', 'name', 'title'])
  const brainKind = slotText(slots, ['kind'])
  const brainDue = slotText(slots, ['due_date', 'due'])
  const brainRecurrence = slotText(slots, ['recurrence', 'repeat'])
  const rawAmount = slots.amount_inr ?? slots.amount
  // Rakam 0 backend nahi leta (gt=0) — 0 aaye to rakam note hi nahi,
  // invent bhi nahi; summary me "rakam note nahi hai" saaf dikhega.
  const parsedAmount = typeof rawAmount === 'number' && Number.isFinite(rawAmount)
    ? rawAmount
    : typeof rawAmount === 'string' && rawAmount.trim() && Number.isFinite(Number(rawAmount.replace(/[₹,]/g, '')))
      ? Number(rawAmount.replace(/[₹,]/g, ''))
      : null
  const brainAmount = parsedAmount !== null && parsedAmount > 0 ? parsedAmount : null

  const named = billNameFromText(text)
  const name = brainName || named?.name
  if (!name) {
    return { ok: false, question: 'Kaunsa bill ya recharge jodun? Naam bolo, jaise "bijli ka bill" ya "Jio recharge".' }
  }
  let dueDate: string | null = null
  if (brainDue) {
    dueDate = isValidDueDate(brainDue) ? brainDue : dueDateFromText(brainDue, nowMs)
    if (!dueDate) {
      return { ok: false, question: `${name} kab due hai? Tareekh saaf bolo, jaise "15 tareekh" — main andaza nahi lagaungi.` }
    }
  } else {
    dueDate = dueDateFromText(text, nowMs)
    if (!dueDate) {
      return { ok: false, question: `${name} kab due hai? Tareekh bolo, jaise "15 tareekh" — main andaza nahi lagaungi.` }
    }
  }
  const kind: BillKind = brainKind === 'recharge' || brainKind === 'bill'
    ? brainKind
    : named?.kind || 'bill'
  return { ok: true, draft: {
    name, kind,
    amountInr: brainAmount ?? amountFromText(text),
    dueDate,
    recurrence: isBillRecurrence(brainRecurrence) ? brainRecurrence : 'none',
    note: slotText(slots, ['note']) || undefined,
    source: brainName || brainDue ? 'brain' : 'rules',
  } }
}

/* ------------------------------------------------------------------ */
/* Confirmation — haan bina create/delete/mark kabhi nahi              */
/* ------------------------------------------------------------------ */

export const isYesAnswer = (text: string): boolean =>
  /^(haan|han|ha|yes|pakka|sahi hai|sahi|theek hai|thik hai|ok|okay|confirm|kar do|bana do|jod do|haan kar do|haan bana do|haan jod do)[.!?]*$/i
    .test(text.trim())

export const isNoAnswer = (text: string): boolean =>
  /^(nahi|nahin|na|no|rehne do|mat karo|mat banao|cancel|band karo|galat hai|galat)[.!?]*$/i
    .test(text.trim())

export function reminderDraftSummary(draft: ReminderDraft, nowMs = Date.now()): string {
  return `Maine ye suna hai — "${draft.title}" ki yaad ${plainWhenLabel(draft.remindAt, nowMs)} dilau`
    + `${draft.recurrence !== 'none' ? `, ${REMINDER_RECURRENCE_LABELS[draft.recurrence].toLowerCase()}` : ''}.`
    + ' Sahi hai? "Haan" bolo tabhi reminder banaungi, "nahi" bolo to kuch nahi banega.'
}

export function billDraftSummary(draft: BillDraft, nowMs = Date.now()): string {
  const amount = draft.amountInr !== null
    ? `₹${draft.amountInr.toLocaleString('en-IN')}`
    : 'rakam note nahi hai'
  return `Maine ye suna hai — ${draft.name} (${BILL_KIND_LABELS[draft.kind].toLowerCase()}), ${amount}, due ${plainDateLabel(draft.dueDate, nowMs)}`
    + `${draft.recurrence !== 'none' ? `, ${BILL_RECURRENCE_LABELS[draft.recurrence].toLowerCase()}` : ''}.`
    + ' Sahi hai? "Haan" bolo tabhi note karungi. Paisa yahan se nahi jayega, sirf jaankari aur yaad rahegi.'
}

export const reminderCreatePayload = (draft: ReminderDraft): ReminderCreate => ({
  title: draft.title,
  remind_at: draft.remindAt,
  recurrence: draft.recurrence,
  ...(draft.note ? { note: draft.note } : {}),
})

export const billCreatePayload = (draft: BillDraft): BillCreate => ({
  name: draft.name,
  kind: draft.kind,
  ...(draft.amountInr !== null ? { amount_inr: draft.amountInr } : {}),
  due_date: draft.dueDate,
  recurrence: draft.recurrence,
  ...(draft.note ? { note: draft.note } : {}),
})

/* ------------------------------------------------------------------ */
/* List ka kram, due chetaavni, grounded jawab                          */
/* ------------------------------------------------------------------ */

export const reminderEffectiveAt = (reminder: ReminderRead): string =>
  reminder.next_remind_at || reminder.remind_at

/** Aane wale pehle (samay ke kram me), ho gaye/band baad me. */
export function sortReminders(reminders: ReminderRead[]): ReminderRead[] {
  return [...reminders].sort((a, b) => {
    const activeDiff = Number(isReminderActive(b)) - Number(isReminderActive(a))
    if (activeDiff) return activeDiff
    return reminderEffectiveAt(a).localeCompare(reminderEffectiveAt(b))
  })
}

/** Bharna baaki wale pehle (due tareekh ke kram me), bhare hue baad me. */
export function sortBills(bills: BillRead[]): BillRead[] {
  return [...bills].sort((a, b) => {
    const paidDiff = Number(isBillPaid(a)) - Number(isBillPaid(b))
    if (paidDiff) return paidDiff
    return a.due_date.localeCompare(b.due_date)
  })
}

export type BillDueLevel = 'paid' | 'overdue' | 'today' | 'tomorrow' | 'soon' | 'ok'

export interface BillDueInfo {
  level: BillDueLevel
  /** Due tareekh se din ka antar: 0 = aaj, 1 = kal, -2 = 2 din pehle. */
  daysLeft: number
  /** Saaf chetaavni, jab due nazdeek/beeta ho; warna null. */
  warning: string | null
}

export function billDueInfo(bill: BillRead, nowMs = Date.now()): BillDueInfo {
  const today = istParts(nowMs)
  const [year, month, day] = bill.due_date.split('-').map(Number)
  const daysLeft = istDayDiff(today, { year, month, day })
  if (isBillPaid(bill)) return { level: 'paid', daysLeft, warning: null }
  if (daysLeft < 0) {
    return { level: 'overdue', daysLeft,
      warning: `Dhyaan do — ${bill.name} ${-daysLeft} din pehle due tha aur abhi bharna baaki hai.` }
  }
  if (daysLeft === 0) {
    return { level: 'today', daysLeft,
      warning: `Dhyaan do — ${bill.name} aaj hi due hai.` }
  }
  if (daysLeft === 1) {
    return { level: 'tomorrow', daysLeft,
      warning: `Dhyaan do — ${bill.name} kal due hai.` }
  }
  if (daysLeft <= 3) {
    return { level: 'soon', daysLeft,
      warning: `${bill.name} ${daysLeft} din me due hai — taiyaar rakho.` }
  }
  return { level: 'ok', daysLeft, warning: null }
}

export function formatAmount(amountInr: number | null): string {
  return amountInr === null
    ? 'rakam note nahi hai'
    : `₹${amountInr.toLocaleString('en-IN')}`
}

export function billLine(bill: BillRead, nowMs = Date.now()): string {
  const info = billDueInfo(bill, nowMs)
  const state = isBillPaid(bill) ? 'bhar diya hai' : 'bharna baaki hai'
  return `${bill.name} — ${formatAmount(bill.amount_inr)}, due ${plainDateLabel(bill.due_date, nowMs)}, ${state}`
    + `${info.warning && !isBillPaid(bill) ? `. ${info.warning}` : ''}`
}

export function reminderLine(reminder: ReminderRead, nowMs = Date.now()): string {
  const recurrence = reminder.recurrence !== 'none'
    ? ` (${REMINDER_RECURRENCE_LABELS[reminder.recurrence].toLowerCase()})`
    : ''
  return `${reminder.title} — ${plainWhenLabel(reminderEffectiveAt(reminder), nowMs)}${recurrence}`
}

/**
 * Bill poochhne par jawab sirf list se. Rakam note na ho to saaf bolo
 * note nahi hai — rakam invent kabhi nahi hoti.
 */
export function answerBillQuery(bills: BillRead[], text: string, nowMs = Date.now()): string {
  if (!bills.length) {
    return 'Abhi koi bill ya recharge note nahi hai, isliye rakam ya due tareekh main invent nahi karungi. Jodna hai to bolo, jaise "bijli bill 850 rupaye 15 tareekh due hai, jod do" — ya neeche wale hisse se jod lo.'
  }
  const named = billNameFromText(text)
  const q = cleanQuery(text)
  const matched = named && named.name !== 'Bill' && named.name !== 'Mobile recharge'
    ? bills.filter((bill) => {
        const firstWord = named.name.split(' ')[0].toLowerCase()
        return bill.name.toLowerCase().includes(firstWord)
          || q.split(' ').some((word) => word.length > 2 && bill.name.toLowerCase().includes(word))
      })
    : bills
  const rows = sortBills(matched.length ? matched : bills)
  const unpaid = rows.filter((bill) => !isBillPaid(bill))
  const shown = (unpaid.length ? unpaid : rows).slice(0, 8)
  const lines = shown.map((bill) => `• ${billLine(bill, nowMs)}`)
  const header = matched.length && named && named.name !== 'Bill'
    ? 'List me ye mila hai:'
    : unpaid.length
      ? `Bharna baaki wale ${unpaid.length} bill/recharge hain:`
      : 'Saare bill/recharge bhare hue hain:'
  return `${header}\n${lines.join('\n')}\nYe jaankari aapki note ki hui list se hai. Paisa yahan se nahi jata — bharna apne bank/app se khud hoga.`
}

export function answerReminderList(reminders: ReminderRead[], nowMs = Date.now()): string {
  const active = sortReminders(reminders).filter(isReminderActive)
  if (!active.length) {
    return 'Abhi koi aane wala reminder nahi hai. Banana hai to bolo, jaise "kal subah 9 baje doctor ki yaad dila dena".'
  }
  const lines = active.slice(0, 8).map((reminder) => `• ${reminderLine(reminder, nowMs)}`)
  return `Aane wale ${active.length} reminder hain:\n${lines.join('\n')}`
}

/* ------------------------------------------------------------------ */
/* Samay par notification — frontend me saaf banner, ek baar hi        */
/* ------------------------------------------------------------------ */

export interface DueNotification {
  /** Ek hi cheez dobara na dikhe, iske liye sthir pehchan. */
  key: string
  title: string
  body: string
}

/**
 * Jo reminder ka samay aa gaya, aur jo bill aaj/kal due hai ya beet
 * gaya — unki notification. shownKeys me jo pehle dikh chuka wo dobara
 * nahi aayega. Band/ho gaye reminder aur bhare bill kabhi nahi.
 */
export function dueNotifications(
  reminders: ReminderRead[],
  bills: BillRead[],
  nowMs = Date.now(),
  shownKeys: ReadonlySet<string> = new Set(),
): DueNotification[] {
  const out: DueNotification[] = []
  for (const reminder of sortReminders(reminders)) {
    if (!isReminderActive(reminder)) continue
    const at = Date.parse(reminderEffectiveAt(reminder))
    if (!Number.isFinite(at) || at > nowMs) continue
    const key = `reminder:${reminder.id}:${reminderEffectiveAt(reminder)}`
    if (shownKeys.has(key)) continue
    out.push({
      key,
      title: `Yaad dilana tha: ${reminder.title}`,
      body: `${reminder.title} — samay ho gaya hai (${plainWhenLabel(reminderEffectiveAt(reminder), nowMs)}).`,
    })
  }
  for (const bill of sortBills(bills)) {
    const info = billDueInfo(bill, nowMs)
    if (!info.warning || info.level === 'soon') continue
    const key = `bill:${bill.id}:${bill.due_date}:${info.level}`
    if (shownKeys.has(key)) continue
    out.push({
      key,
      title: `${bill.name} due hai`,
      body: `${billLine(bill, nowMs)} Paisa yahan se nahi jata — bharna apne bank/app se khud hoga.`,
    })
  }
  return out
}

/* ------------------------------------------------------------------ */
/* Galti ka Hinglish matlab — nakli success kabhi nahi                 */
/* ------------------------------------------------------------------ */

export function reminderBillErrorMessage(error: unknown, kaam: string): string {
  const status = (error as { statusCode?: unknown } | null)?.statusCode
  const name = (error as { name?: unknown } | null)?.name
  if (name === 'NetworkError' || status === 502 || status === 503) {
    return `${kaam} abhi nahi ho paya — backend abhi juda nahi hai. Nakli result nahi dikhaya hai. Backend jud jaye to dobara try karo.`
  }
  if (status === 401 || name === 'AuthError') {
    return `${kaam} abhi nahi ho paya — pehle Vaani se judna hoga. Naya account chupke se nahi banaya hai. Upar izaazat on karke pehle ek baat-cheet karo, phir dobara try karo.`
  }
  if (status === 404) {
    return `${kaam} nahi ho paya — ye cheez backend par mili nahi. List dobara load karke try karo.`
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
  return error instanceof Error && error.message
    ? `${kaam} nahi ho paya — ${error.message}`
    : `${kaam} nahi ho paya. Dobara try karo.`
}
