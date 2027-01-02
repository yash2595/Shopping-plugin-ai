/**
 * Brain parity route (shortcut / scheduled / buyer guide) ki shuddh
 * logic — koi network/DOM nahi. Backend schema asal code se:
 * - POST /v1/shortcuts {name, trigger_phrase, goal, skill, intent}
 *   (backend/app/schemas/parity.py ShortcutCreate; from_workflow_id
 *   na ho to goal+skill+intent teeno zaroori hain)
 * - POST /v1/shortcuts/run-by-phrase {phrase} (ShortcutRunByPhrase)
 * - POST /v1/scheduled-tasks {title, run_at, recurrence,
 *   timezone_name:'Asia/Kolkata', goal, skill, intent}
 *   (ScheduledTaskCreate; shortcut_id na ho to goal+skill+intent
 *   zaroori, run_at timezone-aware aur bhavishya ka)
 *
 * Brain slots me goal ki skill/intent nahi aati, isliye panel wala
 * tay default (general / general_question) jata hai aur confirmation
 * summary me saaf dikhta hai — chupke se kuch invent nahi hota.
 * Adhura draft yahan sawaal ban jata hai, API tak kabhi nahi jata.
 */

import type { BrainRouteResponse } from '../types/workflow.ts'
import {
  PARITY_DEFAULT_INTENT, SCHEDULE_RECURRENCE_LABELS,
  SCHEDULE_STATUS_LABELS, formatIstTime,
  type ScheduleRecurrence, type ScheduledTaskCreate,
  type ScheduledTaskRead, type ShortcutCreate, type ShortcutRead,
} from '../types/parity.ts'

export type ParityAction =
  | 'shortcut_create' | 'shortcut_run' | 'shortcut_list'
  | 'scheduled_create' | 'scheduled_list' | 'buyer_guide'

/** Brain intent/route se parity kaam. Exact intent pehle; route +
 *  dangerous mel ho tabhi dusra raasta, andaza kabhi nahi. */
export function parityActionFromBrain(
  intent: string, route?: string, dangerousAction?: string | null,
): ParityAction | null {
  const key = (intent || '').trim().toLowerCase()
  if (key === 'shortcut_create' || key === 'shortcut_run'
      || key === 'shortcut_list' || key === 'scheduled_create'
      || key === 'scheduled_list' || key === 'buyer_guide') {
    return key
  }
  if (route === 'shortcut' && dangerousAction === 'create_shortcut') {
    return 'shortcut_create'
  }
  if (route === 'shortcut' && dangerousAction === 'run_shortcut') {
    return 'shortcut_run'
  }
  if (route === 'scheduled' && dangerousAction === 'create_scheduled_task') {
    return 'scheduled_create'
  }
  if (route === 'buyer_guide') return 'buyer_guide'
  return null
}

const clean = (value: unknown): string =>
  typeof value === 'string' ? value.replace(/\s+/g, ' ').trim() : ''

export type ParityDraft<T> =
  | { ok: true; payload: T; summary: string }
  | { ok: false; question: string }

/**
 * Shortcut banana: naam ya bol, ek mile to dusra wahi rakha jata hai
 * (API ko dono chahiye) — summary me dono saaf dikhte hain, haan
 * usi par milti hai. Kaam (goal) na ho to sawaal, shortcut nahi.
 */
export function shortcutCreateDraft(
  route: BrainRouteResponse,
): ParityDraft<ShortcutCreate> {
  const slots = (route.slots || {}) as Record<string, unknown>
  const goal = clean(slots.shortcut_goal)
  const trigger = clean(slots.trigger_phrase) || clean(slots.shortcut_name)
  const name = clean(slots.shortcut_name) || trigger
  if (!goal && !trigger) {
    return {
      ok: false,
      question: 'Kaunsa kaam shortcut me rakhu, aur kis bol par chalau? '
        + "Jaise: 'subah wala' bol par news dikhana. Abhi kuch bana nahi hai.",
    }
  }
  if (!goal) {
    return {
      ok: false,
      question: 'Shortcut me kaunsa kaam rakhu? Kaam bata do — abhi kuch bana nahi hai.',
    }
  }
  if (!trigger) {
    return {
      ok: false,
      question: "Shortcut kis bol par chalau? Ek chhota bol bata do, jaise 'subah wala kaam'. "
        + 'Abhi kuch bana nahi hai.',
    }
  }
  if (name.length > 120 || trigger.length > 200 || goal.length > 500) {
    return {
      ok: false,
      question: 'Naam, bol ya kaam bahut lamba hai — chhota karke dobara bolo. '
        + 'Abhi kuch bana nahi hai.',
    }
  }
  const payload: ShortcutCreate = {
    name,
    trigger_phrase: trigger,
    goal,
    skill: 'general',
    intent: PARITY_DEFAULT_INTENT.general,
  }
  return {
    ok: true,
    payload,
    summary: `Maine ye suna hai — shortcut "${name}": "${trigger}" bolne par `
      + `"${goal}" chalega (aam kaam ki kism me save hoga). Sahi hai? `
      + '"Haan" bolo tabhi shortcut banaungi, "nahi" bolo to kuch nahi banega.',
  }
}

/** Shortcut chalana: phrase slot pehle, na mile to bola hua poora bol. */
export function shortcutRunDraft(
  route: BrainRouteResponse, question: string,
): ParityDraft<{ phrase: string }> {
  const slots = (route.slots || {}) as Record<string, unknown>
  const phrase = clean(slots.shortcut_phrase) || clean(question) || clean(route.heard)
  if (!phrase) {
    return {
      ok: false,
      question: 'Kaunsa saved shortcut chalau? Uska bol bata do — abhi kuch chala nahi hai.',
    }
  }
  if (phrase.length > 500) {
    return {
      ok: false,
      question: 'Bol bahut lamba hai — shortcut ka chhota bol bata do. Abhi kuch chala nahi hai.',
    }
  }
  return {
    ok: true,
    payload: { phrase },
    summary: `Maine ye suna hai — "${phrase}" wala saved shortcut chalana hai. `
      + 'Sahi hai? "Haan" bolo tabhi chalaungi, "nahi" bolo to kuch nahi chalega. '
      + 'Shortcut ke andar khatarnak kadam ho to wahan phir alag pakki haan maangegi.',
  }
}

/**
 * Scheduled task: title hi kaam hai (goal slot brain deta nahi),
 * run_at timezone-aware ISO aur bhavishya ka hona chahiye,
 * recurrence sirf none/daily/weekly — monthly API me hai hi nahi,
 * isliye chupke se badla nahi jata, sawaal poochha jata hai.
 */
export function scheduledCreateDraft(
  route: BrainRouteResponse, nowMs: number = Date.now(),
): ParityDraft<ScheduledTaskCreate> {
  const slots = (route.slots || {}) as Record<string, unknown>
  const title = clean(slots.schedule_title)
  const runAt = clean(slots.run_at)
  const recurrenceRaw = clean(slots.recurrence).toLowerCase()
  if (!title && !runAt) {
    return {
      ok: false,
      question: 'Kaunsa kaam, kis samay schedule karun? Kaam aur din-baje bata do — '
        + 'abhi kuch schedule nahi hua hai.',
    }
  }
  if (!title) {
    return {
      ok: false,
      question: 'Samay samajh gaya, par kaunsa kaam schedule karun? Kaam ka naam bata do — '
        + 'abhi kuch schedule nahi hua hai.',
    }
  }
  if (!runAt) {
    return {
      ok: false,
      question: 'Schedule kis samay chalun? Din aur baje bata do, andaza nahi lagaungi — '
        + 'abhi kuch schedule nahi hua hai.',
    }
  }
  if (title.length > 200) {
    return {
      ok: false,
      question: 'Kaam ka naam bahut lamba hai — chhota karke dobara bolo. '
        + 'Abhi kuch schedule nahi hua hai.',
    }
  }
  const whenMs = Date.parse(runAt)
  if (!Number.isFinite(whenMs) || !/(Z|[+-]\d{2}:?\d{2})$/i.test(runAt)) {
    return {
      ok: false,
      question: 'Schedule ka samay pakka samajh nahi aaya — din aur baje saaf bata do. '
        + 'Abhi kuch schedule nahi hua hai.',
    }
  }
  if (whenMs <= nowMs) {
    return {
      ok: false,
      question: `Ye samay (${formatIstTime(runAt)}) beet chuka hai — aane wala samay bata do. `
        + 'Abhi kuch schedule nahi hua hai.',
    }
  }
  if (recurrenceRaw && !['none', 'daily', 'weekly'].includes(recurrenceRaw)) {
    return {
      ok: false,
      question: `"${recurrenceRaw}" wala dohraav schedule me nahi chalega — `
        + 'sirf ek baar, roz, ya hafte me ek baar chalega. Kaunsa rakhu? '
        + 'Abhi kuch schedule nahi hua hai.',
    }
  }
  const recurrence = (recurrenceRaw || 'none') as ScheduleRecurrence
  const payload: ScheduledTaskCreate = {
    title,
    run_at: new Date(whenMs).toISOString(),
    recurrence,
    timezone_name: 'Asia/Kolkata',
    goal: title,
    skill: 'general',
    intent: PARITY_DEFAULT_INTENT.general,
  }
  return {
    ok: true,
    payload,
    summary: `Maine ye suna hai — "${title}" ${formatIstTime(payload.run_at)} chalega, `
      + `${SCHEDULE_RECURRENCE_LABELS[recurrence].toLowerCase()} (Bharat ki ghadi, aam kaam ki kism). `
      + 'Sahi hai? "Haan" bolo tabhi schedule banaungi, "nahi" bolo to kuch nahi banega. '
      + 'Samay aane par khatarnak kadam ho to tab bhi pakki haan maangegi.',
  }
}

/** Buyer guide ke liye category zaroori; budget bola ho tabhi jata hai. */
export function buyerGuideSeedFromBrain(
  route: BrainRouteResponse, budget: number | undefined,
): { ok: true; category: string; budgetMax: number | null; summary: string }
  | { ok: false; question: string } {
  const slots = (route.slots || {}) as Record<string, unknown>
  const category = clean(slots.category)
  if (!category) {
    return {
      ok: false,
      question: 'Kis cheez ka buyer guide banau? Cheez ka naam bata do.',
    }
  }
  const budgetMax = budget && budget > 0 ? Math.round(budget) : null
  return {
    ok: true,
    category,
    budgetMax,
    summary: `${category} ka buyer guide khol diya hai`
      + `${budgetMax ? `, budget ₹${budgetMax.toLocaleString('en-IN')} ke andar` : ''}. `
      + 'Guide sirf page/backend saboot wale options par banti hai — saboot wala '
      + 'option na ho to panel imaandaari se wahi bolega, keemat invent nahi hogi.',
  }
}

export function shortcutListReply(rows: ShortcutRead[]): string {
  if (!rows.length) {
    return 'Abhi koi shortcut save nahi hai. Banana ho to bolo — jaise '
      + "\"'subah wala' bol par news dikhane ka shortcut banao\"."
  }
  const lines = rows.slice(0, 10).map((row) =>
    `"${row.name}" — "${row.trigger_phrase}" bolne par: ${row.goal} `
    + `(ab tak ${row.run_count} baar chala)`)
  const extra = rows.length > 10 ? ` Aur ${rows.length - 10} shortcut panel me dikh rahe hain.` : ''
  return `Aapke ${rows.length} saved shortcut hain:\n${lines.join('\n')}${extra}`
}

export function scheduledListReply(rows: ScheduledTaskRead[]): string {
  if (!rows.length) {
    return 'Abhi koi kaam samay par rakha nahi hai. Rakhna ho to bolo — jaise '
      + '"news roz subah 8 baje schedule karo".'
  }
  const lines = rows.slice(0, 10).map((row) =>
    `"${row.title}" — ${SCHEDULE_RECURRENCE_LABELS[row.recurrence].toLowerCase()}, `
    + `agli baar ${formatIstTime(row.next_run_at ?? row.run_at)}, `
    + `${SCHEDULE_STATUS_LABELS[row.status].toLowerCase()}`)
  const extra = rows.length > 10 ? ` Aur ${rows.length - 10} kaam panel me dikh rahe hain.` : ''
  return `Samay par rakhe ${rows.length} kaam hain:\n${lines.join('\n')}${extra}`
}

/** Galti ka plain Hinglish matlab — wajah ke saath, nakli success kabhi nahi. */
export function parityErrorMessage(error: unknown, kaam: string): string {
  const status = (error as { statusCode?: unknown } | null)?.statusCode
  const name = (error as { name?: unknown } | null)?.name
  const detail = error instanceof Error ? error.message : ''
  if (name === 'NetworkError' || status === 502 || status === 503) {
    return `${kaam} nahi ho paya — backend abhi juda nahi hai. Kuch hua nahi hai; `
      + 'backend jud jaye to dobara bolo.'
  }
  if (status === 401 || name === 'AuthError') {
    return `${kaam} nahi ho paya — pehle Vaani se judna hoga. `
      + 'Naya account chupke se nahi banaya hai; izaazat on karke pehle ek baat-cheet karo, phir dobara bolo.'
  }
  if (status === 404) {
    return `${kaam} nahi ho paya — ${detail || 'ye cheez backend par mili nahi'}. Kuch chala/bana nahi hai.`
  }
  if (status === 409) {
    return `${kaam} nahi ho paya — ${detail || 'pehle se aisa hi kuch hai ya haan baaki hai'}.`
  }
  if (status === 429) {
    return `${kaam} nahi ho paya — seema poori ho gayi hai. ${detail}`.trim()
  }
  if (status === 422 || status === 400 || status === 403) {
    return `${kaam} nahi ho paya — ${detail || 'di gayi jaankari theek nahi lagi'}. Kuch save/chala nahi hai.`
  }
  return `${kaam} nahi ho paya${detail ? ` — ${detail}` : ''}. `
    + 'Hua hai ya nahi, pakka nahi hai — list dekh kar check karo.'
}
