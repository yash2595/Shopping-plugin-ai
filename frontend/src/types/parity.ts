/**
 * Parity API contract (backend/app/schemas/parity.py ka mirror):
 * saved shortcut (A7), scheduled browser task (A6), per-site
 * permission (A4). Backend ka jawab bina jaanche screen par kabhi
 * nahi jata — har read yahan normalize hota hai, gadbad ho to null
 * aur caller imaandaar fail bolta hai, nakli data kabhi nahi.
 */

import {
  normalizeSiteHost,
  type SitePermissionMode,
} from '../utils/sitePermissions.ts'

export type { SitePermissionMode }

/** Backend Skill literal (schemas/workflow.py) — 'form' isme nahi hai. */
export type ParitySkill =
  | 'shopping' | 'email' | 'doctor' | 'reminder' | 'bill'
  | 'travel' | 'emergency' | 'general' | 'social'

export const PARITY_SKILLS: ParitySkill[] = [
  'shopping', 'email', 'doctor', 'reminder', 'bill',
  'travel', 'emergency', 'general', 'social',
]

/**
 * Screen par shortcut/schedule banane layak skill. Emergency ka
 * shortcut/schedule matlab nahi rakhta (wo hamesha pehle, turant
 * wala kaam hai) aur social ka pakka intent abhi tay nahi hai,
 * isliye dono screen se nahi bante — API par hain, chhupaya nahi.
 */
export const PARITY_UI_SKILLS: ParitySkill[] = [
  'general', 'shopping', 'email', 'doctor', 'reminder', 'bill', 'travel',
]

export const PARITY_SKILL_LABELS: Record<ParitySkill, string> = {
  shopping: 'Shopping wala kaam',
  email: 'Email wala kaam',
  doctor: 'Doctor / hospital wala kaam',
  reminder: 'Yaad dilane wala kaam',
  bill: 'Bill wala kaam',
  travel: 'Yatra wala kaam',
  emergency: 'Emergency',
  general: 'Aam kaam',
  social: 'Social wala kaam',
}

/**
 * Skill ka pakka default intent (ai intents.py ke naam). Screen se
 * bana shortcut/schedule bina steps ke chalta hai, isliye intent
 * andaze se nahi, isi tay mel se jata hai.
 */
export const PARITY_DEFAULT_INTENT: Record<ParitySkill, string> = {
  shopping: 'market_search',
  email: 'email',
  doctor: 'doctor',
  reminder: 'reminder',
  bill: 'bill',
  travel: 'travel',
  emergency: 'emergency',
  general: 'general_question',
  social: 'general_question',
}

export type ScheduleRecurrence = 'none' | 'daily' | 'weekly'
export type ScheduleStatus = 'active' | 'paused' | 'done' | 'cancelled'

export const SCHEDULE_RECURRENCE_LABELS: Record<ScheduleRecurrence, string> = {
  none: 'Sirf ek baar',
  daily: 'Roz',
  weekly: 'Hafte me ek baar',
}

export const SCHEDULE_STATUS_LABELS: Record<ScheduleStatus, string> = {
  active: 'Chalu hai',
  paused: 'Ruka hua hai',
  done: 'Ho gaya',
  cancelled: 'Band kar diya',
}

export interface SitePermissionRead {
  id: string
  host: string
  permission: SitePermissionMode
  note: string | null
  financial: boolean
  created_at: string
  updated_at: string
}

export interface SiteCheckRead {
  host: string
  allowed: boolean
  needs_confirmation: boolean
  financial: boolean
  permission: SitePermissionMode | null
  reason: string
}

export interface ShortcutCreate {
  name: string
  trigger_phrase: string
  goal: string
  skill: ParitySkill
  intent: string
}

export interface ShortcutRead {
  id: string
  name: string
  trigger_phrase: string
  goal: string
  skill: ParitySkill
  intent: string
  dangerous_action: string | null
  has_dangerous_step: boolean
  run_count: number
  last_run_at: string | null
  created_at: string
  updated_at: string
}

export interface ShortcutRunRead {
  shortcut_id: string
  shortcut_name: string
  workflow_id: string
  workflow_status: string
  needs_confirmation: boolean
  message: string
}

export interface ScheduledTaskCreate {
  title: string
  run_at: string
  recurrence: ScheduleRecurrence
  timezone_name: 'Asia/Kolkata'
  goal: string
  skill: ParitySkill
  intent: string
}

export interface ScheduledTaskRead {
  id: string
  title: string
  goal: string
  skill: ParitySkill
  intent: string
  dangerous_action: string | null
  has_dangerous_step: boolean
  shortcut_id: string | null
  recurrence: ScheduleRecurrence
  run_at: string
  next_run_at: string | null
  timezone_name: string
  status: ScheduleStatus
  last_run_at: string | null
  last_result: string | null
  run_count: number
  created_at: string
  updated_at: string
}

export const SITE_PERMISSIONS_SERVER_NOTE =
  'Ye niyam server par save hain — panel band karke kholo, yahi list wapas milegi.'

export const SHORTCUT_SCHEDULE_OFFLINE_NOTE =
  'Backend se baat nahi hui, isliye shortcut aur samay wale kaam abhi nahi dikh rahe. Ye server par hi save hote hain — is screen par nakli list nahi bana raha. Backend judte hi "Dobara dekho" dabao.'

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value)

const cleanId = (value: unknown): string | null =>
  typeof value === 'string' && /^[A-Za-z0-9-]{1,64}$/.test(value) ? value : null

const cleanText = (value: unknown, max: number): string | null =>
  typeof value === 'string' && value.trim() && value.length <= max
    ? value : null

const cleanOptionalText = (value: unknown, max: number): string | null =>
  value === null || value === undefined
    ? null
    : cleanText(value, max)

const cleanCount = (value: unknown): number | null =>
  typeof value === 'number' && Number.isSafeInteger(value) && value >= 0
    ? value : null

const cleanMode = (value: unknown): SitePermissionMode | null =>
  value === 'allow' || value === 'block' || value === 'confirm' ? value : null

const cleanSkill = (value: unknown): ParitySkill | null =>
  typeof value === 'string' && (PARITY_SKILLS as string[]).includes(value)
    ? value as ParitySkill : null

export function normalizeSitePermission(value: unknown): SitePermissionRead | null {
  if (!isRecord(value)) return null
  const id = cleanId(value.id)
  const host = typeof value.host === 'string' ? normalizeSiteHost(value.host) : null
  const permission = cleanMode(value.permission)
  const note = cleanOptionalText(value.note, 500)
  if (!id || !host || !permission || typeof value.financial !== 'boolean'
      || (value.note !== null && value.note !== undefined && note === null)
      || !cleanText(value.created_at, 64) || !cleanText(value.updated_at, 64)) {
    return null
  }
  return {
    id, host, permission, note, financial: value.financial,
    created_at: value.created_at as string,
    updated_at: value.updated_at as string,
  }
}

export function normalizeSitePermissionList(value: unknown): SitePermissionRead[] | null {
  if (!isRecord(value) || !Array.isArray(value.site_permissions)
      || value.site_permissions.length > 500) return null
  const rows = value.site_permissions.map(normalizeSitePermission)
  return rows.every((row) => row !== null) ? rows as SitePermissionRead[] : null
}

export function normalizeSiteCheck(value: unknown): SiteCheckRead | null {
  if (!isRecord(value)) return null
  const host = typeof value.host === 'string' ? normalizeSiteHost(value.host) : null
  const permission = value.permission === null || value.permission === undefined
    ? null : cleanMode(value.permission)
  if (!host || typeof value.allowed !== 'boolean'
      || typeof value.needs_confirmation !== 'boolean'
      || typeof value.financial !== 'boolean'
      || (value.permission !== null && value.permission !== undefined && !permission)
      || !cleanText(value.reason, 1000)) return null
  return {
    host, allowed: value.allowed,
    needs_confirmation: value.needs_confirmation,
    financial: value.financial, permission,
    reason: value.reason as string,
  }
}

export function normalizeShortcut(value: unknown): ShortcutRead | null {
  if (!isRecord(value)) return null
  const id = cleanId(value.id)
  const skill = cleanSkill(value.skill)
  const runCount = cleanCount(value.run_count)
  if (!id || !skill || runCount === null
      || !cleanText(value.name, 120) || !cleanText(value.trigger_phrase, 200)
      || !cleanText(value.goal, 500) || !cleanText(value.intent, 60)
      || typeof value.has_dangerous_step !== 'boolean'
      || !cleanText(value.created_at, 64) || !cleanText(value.updated_at, 64)) {
    return null
  }
  return {
    id, skill, run_count: runCount,
    name: value.name as string,
    trigger_phrase: value.trigger_phrase as string,
    goal: value.goal as string,
    intent: value.intent as string,
    dangerous_action: cleanOptionalText(value.dangerous_action, 60),
    has_dangerous_step: value.has_dangerous_step,
    last_run_at: cleanOptionalText(value.last_run_at, 64),
    created_at: value.created_at as string,
    updated_at: value.updated_at as string,
  }
}

export function normalizeShortcutList(value: unknown): ShortcutRead[] | null {
  if (!isRecord(value) || !Array.isArray(value.shortcuts)
      || value.shortcuts.length > 500) return null
  const rows = value.shortcuts.map(normalizeShortcut)
  return rows.every((row) => row !== null) ? rows as ShortcutRead[] : null
}

export function normalizeShortcutRun(value: unknown): ShortcutRunRead | null {
  if (!isRecord(value)) return null
  const shortcutId = cleanId(value.shortcut_id)
  const workflowId = cleanId(value.workflow_id)
  if (!shortcutId || !workflowId || !cleanText(value.shortcut_name, 120)
      || !cleanText(value.workflow_status, 60)
      || typeof value.needs_confirmation !== 'boolean'
      || !cleanText(value.message, 1000)) return null
  return {
    shortcut_id: shortcutId, workflow_id: workflowId,
    shortcut_name: value.shortcut_name as string,
    workflow_status: value.workflow_status as string,
    needs_confirmation: value.needs_confirmation,
    message: value.message as string,
  }
}

export function normalizeScheduledTask(value: unknown): ScheduledTaskRead | null {
  if (!isRecord(value)) return null
  const id = cleanId(value.id)
  const skill = cleanSkill(value.skill)
  const runCount = cleanCount(value.run_count)
  const recurrence = value.recurrence === 'none' || value.recurrence === 'daily'
    || value.recurrence === 'weekly' ? value.recurrence : null
  const status = value.status === 'active' || value.status === 'paused'
    || value.status === 'done' || value.status === 'cancelled'
    ? value.status : null
  if (!id || !skill || runCount === null || !recurrence || !status
      || !cleanText(value.title, 200) || !cleanText(value.goal, 500)
      || !cleanText(value.intent, 60) || !cleanText(value.run_at, 64)
      || !cleanText(value.timezone_name, 64)
      || typeof value.has_dangerous_step !== 'boolean'
      || !cleanText(value.created_at, 64) || !cleanText(value.updated_at, 64)) {
    return null
  }
  return {
    id, skill, run_count: runCount, recurrence, status,
    title: value.title as string,
    goal: value.goal as string,
    intent: value.intent as string,
    dangerous_action: cleanOptionalText(value.dangerous_action, 60),
    has_dangerous_step: value.has_dangerous_step,
    shortcut_id: value.shortcut_id === null || value.shortcut_id === undefined
      ? null : cleanId(value.shortcut_id),
    run_at: value.run_at as string,
    next_run_at: cleanOptionalText(value.next_run_at, 64),
    timezone_name: value.timezone_name as string,
    last_run_at: cleanOptionalText(value.last_run_at, 64),
    last_result: cleanOptionalText(value.last_result, 1000),
    created_at: value.created_at as string,
    updated_at: value.updated_at as string,
  }
}

export function normalizeScheduledTaskList(value: unknown): ScheduledTaskRead[] | null {
  if (!isRecord(value) || !Array.isArray(value.scheduled_tasks)
      || value.scheduled_tasks.length > 500) return null
  const rows = value.scheduled_tasks.map(normalizeScheduledTask)
  return rows.every((row) => row !== null) ? rows as ScheduledTaskRead[] : null
}

/**
 * Screen ke datetime-local (user ki ghadi) ko timezone-aware ISO me
 * badlo. Galat ya beet chuka samay ho to null — guess kabhi nahi.
 * Roz/hafte ki ghadi backend Asia/Kolkata se chalata hai.
 */
export function scheduleRunAtIso(localValue: string, now: Date = new Date()): string | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/
    .exec((localValue || '').trim())
  if (!match) return null
  const [, year, month, day, hour, minute, second] = match
  // Screen par "Bharat ka samay" likha hai, isliye device ki ghadi
  // jo bhi ho, chuna samay Asia/Kolkata (UTC+5:30) ka hi mana
  // jata hai — label aur hisaab ek hi rahen.
  const wallUtc = Date.UTC(
    Number(year), Number(month) - 1, Number(day),
    Number(hour), Number(minute), Number(second || 0))
  const when = new Date(wallUtc - (5 * 60 + 30) * 60 * 1000)
  // 31 Feb jaisi galat tareekh Date.UTC aage badha deta hai; wapas
  // Bharat ke samay me badalkar wahi tareekh mile tabhi pakka hai.
  const back = new Date(when.getTime() + (5 * 60 + 30) * 60 * 1000)
  if (back.getUTCFullYear() !== Number(year)
      || back.getUTCMonth() !== Number(month) - 1
      || back.getUTCDate() !== Number(day)
      || back.getUTCHours() !== Number(hour)
      || back.getUTCMinutes() !== Number(minute)) return null
  if (when.getTime() <= now.getTime()) return null
  return when.toISOString()
}

/** Samay Bharat ki ghadi me saaf dikhao; galat ho to imaandaar label. */
export function formatIstTime(iso: string | null): string {
  if (!iso) return 'Samay tay nahi hai'
  const when = new Date(iso)
  if (Number.isNaN(when.getTime())) return 'Samay padh nahi paya'
  return new Intl.DateTimeFormat('en-IN', {
    timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short',
    hour: 'numeric', minute: '2-digit', hour12: true,
  }).format(when) + ' (Bharat ka samay)'
}
