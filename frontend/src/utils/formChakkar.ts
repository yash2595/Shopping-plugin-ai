/**
 * Page-form chakkar ki shuddh state machine — koi network/DOM nahi.
 *
 * Kram pakka hai: sawaal (asking) -> jawab suna, "kya ye sahi hai?"
 * (confirming) -> Haan par hi page par bharna (filling) -> bhara hua
 * verify ho to agli field, na ho to wahi field dobara. Nahi/correction
 * par wahi field phir se. "Roko" kabhi bhi — wahin ruk jata hai, aage
 * nahi badhta. Bina Haan ke page par kuch final nahi bharta; submit is
 * machine me hai hi nahi — wo explicit confirmation ke bina kabhi nahi.
 */

import type { PageFormField } from './pageActions.ts'
import { maskSensitiveValue } from './uniqueSaarthi.ts'

export type ChakkarStage = 'asking' | 'confirming' | 'filling' | 'done' | 'stopped'

export interface ChakkarFilled {
  fieldKey: string
  label: string
  /** Screen ke liye masked roop; asal value yahan rakhi hi nahi jati. */
  maskedValue: string
  verified: boolean
  khudBhara: boolean
}

export interface ChakkarState {
  fields: PageFormField[]
  index: number
  stage: ChakkarStage
  pendingValue: string | null
  filled: ChakkarFilled[]
}

export function startChakkar(fields: PageFormField[]): ChakkarState {
  const bounded = fields.slice(0, 40)
  return {
    fields: bounded,
    index: 0,
    stage: bounded.length ? 'asking' : 'done',
    pendingValue: null,
    filled: [],
  }
}

export function currentChakkarField(state: ChakkarState): PageFormField | null {
  if (state.stage === 'done' || state.stage === 'stopped') return null
  return state.fields[state.index] || null
}

export function isStopPhrase(text: string): boolean {
  return /^(roko|ruk jao|rukjao|band karo|band kar do|stop|bas karo|rehne do)[.!?]*$/i
    .test(text.trim())
}

/** Aam English label ka Hinglish sawaal; anjaan label waisa ka waisa. */
export function hinglishQuestion(field: PageFormField): string {
  const label = field.label.trim()
  const key = label.toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim()
  const known: Array<[RegExp, string]> = [
    [/^(first name|given name)$/, 'Aapka pehla naam batao'],
    [/^(last name|surname|family name)$/, 'Aapka upnaam (surname) batao'],
    [/^(full name|name|applicant name|candidate name)$/, 'Aapka poora naam batao'],
    [/^(father s name|father name|fathers name)$/, 'Pita ji ka naam batao'],
    [/^(mother s name|mother name|mothers name)$/, 'Mata ji ka naam batao'],
    [/^(date of birth|dob|birth date)$/, 'Aapki janm tareekh batao'],
    [/^(email|e mail|email address|email id)$/, 'Aapka email batao'],
    [/^(mobile|mobile number|phone|phone number|contact number|whatsapp number)$/,
      'Aapka mobile number batao'],
    [/^(address|full address|permanent address|correspondence address)$/,
      'Aapka poora pata batao'],
    [/^(city|town)$/, 'Aapka sheher batao'],
    [/^(state)$/, 'Aapka rajya (state) batao'],
    [/^(pin code|pincode|postal code|zip code)$/, 'Aapke ilaake ka PIN code batao'],
    [/^(gender|sex)$/, 'Gender chuno'],
    [/^(category|caste category)$/, 'Category chuno'],
    [/^(aadhaar|aadhar|aadhaar number|aadhar number)$/, 'Aadhaar number batao'],
    [/^(course|programme|program)$/, 'Kaunsa course chahiye, batao'],
    [/^(college|school|institute)$/, 'College/school ka naam batao'],
  ]
  for (const [pattern, question] of known) {
    if (pattern.test(key)) return question
  }
  if (field.options.length) return `"${label}" me se ek chuno`
  return `"${label}" me kya bharna hai, batao`
}

/** Jawab ki buniyadi jaanch. Galat ho to wajah, sahi ho to null.
 *  Options wale field me jawab option se milna chahiye (value ya label). */
export function validateChakkarAnswer(field: PageFormField, raw: string): string | null {
  const value = raw.trim()
  if (!value) {
    return field.required
      ? 'Ye sawaal zaroori hai, jawab likho. Kuch bhara nahi gaya.'
      : 'Jawab khaali hai — bharna hai to likho, nahi to "Ye chhod do" dabao.'
  }
  if (value.length > 2000) return 'Jawab bahut lamba hai. Chhota karke dobara batao.'
  if (field.options.length) {
    const match = field.options.some((option) =>
      option.value.toLowerCase() === value.toLowerCase()
      || option.label.toLowerCase() === value.toLowerCase())
    if (!match) {
      return `Ye chunav options me nahi hai. In me se ek chuno: ${field.options.map((o) => o.label).join(', ')}.`
    }
  }
  if (field.input_type === 'email' && !/^\S+@\S+\.\S+$/.test(value)) {
    return 'Email sahi nahi laga — jaise naam@example.com. Dobara batao, kuch bhara nahi gaya.'
  }
  if (field.input_type === 'tel' && value.replace(/\D/g, '').length < 10) {
    return 'Mobile number 10 ank se kam laga. Dobara batao, kuch bhara nahi gaya.'
  }
  if (field.input_type === 'number' && !Number.isFinite(Number(value))) {
    return 'Yahan sirf number chalega. Dobara batao, kuch bhara nahi gaya.'
  }
  if (field.input_type === 'date' && !normalizeChakkarDate(value)) {
    return 'Tareekh samajh nahi aayi — aise bolo: "15 august 2005" ya "15/08/2005". Kuch bhara nahi gaya.'
  }
  return null
}

/** Boli/likhi tareekh ko ISO (saal-mahina-din) me badlo; na samjhe to null.
 *  "15 august 2005", "august 15 2005", "15/08/2005", "15-8-2005", ISO sab chalega.
 *  Galat tareekh (32/13/2005) null — nakli tareekh kabhi nahi banti. */
export function normalizeChakkarDate(raw: string): string | null {
  const value = raw.trim().toLowerCase().replace(/,/g, ' ').replace(/\s+/g, ' ')
  const months: Record<string, number> = {
    january: 1, jan: 1, february: 2, feb: 2, march: 3, mar: 3, april: 4, apr: 4,
    may: 5, june: 6, jun: 6, july: 7, jul: 7, august: 8, aug: 8,
    september: 9, sep: 9, sept: 9, october: 10, oct: 10, november: 11, nov: 11,
    december: 12, dec: 12,
  }
  let day = 0; let month = 0; let year = 0
  const iso = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(value)
  const dmy = /^(\d{1,2})[/-](\d{1,2})[/-](\d{4})$/.exec(value)
  const named = /^(\d{1,2})\s+([a-z]+)\s+(\d{4})$/.exec(value)
  const namedFirst = /^([a-z]+)\s+(\d{1,2})\s+(\d{4})$/.exec(value)
  if (iso) { year = +iso[1]; month = +iso[2]; day = +iso[3] }
  else if (dmy) { day = +dmy[1]; month = +dmy[2]; year = +dmy[3] }
  else if (named && months[named[2]]) { day = +named[1]; month = months[named[2]]; year = +named[3] }
  else if (namedFirst && months[namedFirst[1]]) { month = months[namedFirst[1]]; day = +namedFirst[2]; year = +namedFirst[3] }
  else return null
  if (year < 1900 || year > 2100 || month < 1 || month > 12 || day < 1 || day > 31) return null
  const date = new Date(Date.UTC(year, month - 1, day))
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) return null
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${year}-${pad(month)}-${pad(day)}`
}

/** Jawab suna — abhi page par kuch nahi bhara, pehle Haan/Nahi hoga. */
export function proposeChakkarAnswer(
  state: ChakkarState, raw: string,
): { state: ChakkarState; error: string | null } {
  const field = currentChakkarField(state)
  if (!field || state.stage !== 'asking') return { state, error: 'Abhi koi sawaal chal nahi raha.' }
  if (isStopPhrase(raw)) return { state: stopChakkar(state), error: null }
  const error = validateChakkarAnswer(field, raw)
  if (error) return { state, error }
  const pendingValue = field.input_type === 'date'
    ? normalizeChakkarDate(raw) || raw.trim() : raw.trim()
  return { state: { ...state, stage: 'confirming', pendingValue }, error: null }
}

/** Nahi/correction: wahi field dobara, page par kuch nahi bhara tha. */
export function rejectChakkarAnswer(state: ChakkarState): ChakkarState {
  if (state.stage !== 'confirming') return state
  return { ...state, stage: 'asking', pendingValue: null }
}

/** Haan: ab page par bharna hai. Isse pehle bharna mana hai. */
export function confirmChakkarAnswer(state: ChakkarState): ChakkarState {
  if (state.stage !== 'confirming' || !state.pendingValue) return state
  return { ...state, stage: 'filling' }
}

/** Bharna verify hua ya nahi — verify na ho to wahi field dobara. */
export function markChakkarFilled(state: ChakkarState, verified: boolean): ChakkarState {
  const field = currentChakkarField(state)
  if (!field || state.stage !== 'filling' || !state.pendingValue) return state
  if (!verified) return { ...state, stage: 'asking', pendingValue: null }
  const filled: ChakkarFilled = {
    fieldKey: field.field_key,
    label: field.label,
    maskedValue: maskSensitiveValue(state.pendingValue),
    verified: true,
    khudBhara: false,
  }
  const index = state.index + 1
  return {
    ...state,
    index,
    stage: index >= state.fields.length ? 'done' : 'asking',
    pendingValue: null,
    filled: [...state.filled, filled],
  }
}

/** Optional field chhodna, ya password/OTP khud bhar kar aage badhna. */
export function skipChakkarField(state: ChakkarState, khudBhara = false): ChakkarState {
  const field = currentChakkarField(state)
  if (!field || state.stage === 'filling') return state
  const index = state.index + 1
  return {
    ...state,
    index,
    stage: index >= state.fields.length ? 'done' : 'asking',
    pendingValue: null,
    filled: [...state.filled, {
      fieldKey: field.field_key,
      label: field.label,
      maskedValue: khudBhara ? 'khud bhara' : 'chhod diya',
      verified: false,
      khudBhara,
    }],
  }
}

export function stopChakkar(state: ChakkarState): ChakkarState {
  if (state.stage === 'done') return state
  return { ...state, stage: 'stopped', pendingValue: null }
}

/** Confirm screen par dikhne wala roop: sensitive/digits/email masked. */
export function chakkarDisplayValue(field: PageFormField, value: string): string {
  return field.sensitive ? maskSensitiveValue(value) : maskSensitiveValue(value)
}
