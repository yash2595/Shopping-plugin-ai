/**
 * Privacy / memory settings ki shudh (pure) logic.
 *
 * Yahan koi API call, koi React, koi browser state nahi hai — sirf woh
 * jaanch aur plain Hinglish labels hain jo PrivacyMemorySettings
 * component dikhata hai. Isi liye ye sab node test me seedha test hota hai.
 *
 * Imaandaari ke niyam yahan bhi wahi hain:
 * - Account delete ka shabd exact hona chahiye, milta-julta nahi chalega.
 * - Email/booking provider ki haalat types/integrations.ts se aati hai;
 *   demo mode ka label saaf bolta hai ki asli model nahi chal raha.
 * - Yaad kab expire hogi / ho chuki hai, ye tareekh se hisaab karke
 *   bolta hai, andaza nahi lagata.
 */

/** Account delete ki exact pushti — backend bhi sirf yahi shabd maanta hai. */
export const ACCOUNT_DELETE_CONFIRMATION = 'DELETE_MY_ACCOUNT'

/** memory_used ka matlab, ek simple line me (har jagah yahi shabd). */
export const MEMORY_USED_EXPLANATION =
  'Jawab me yaad lagi thi matlab Vaani ne aapki save ki hui pasand dekhi thi; band ho to yaad istemal nahi hoti.'

/** Export file ke baare me imaandaar note — bada section kata to dikhega. */
export const EXPORT_TRUNCATION_NOTE =
  'Aapke data ki ek JSON file download hogi. Agar koi hissa bahut bada hua to file me uske saath saaf likha milega ki wo hissa kata (truncated) hai — chupke se kuch gayab nahi hoga.'

/** Demo/mock mode ka saaf label — asli model ka daava kabhi nahi. */
export const DEMO_MODE_LABEL = 'Demo mode — asli AI model nahi chal raha'

export const CONSENT_EMPTY_MESSAGE =
  'Abhi tak izaazat ka koi record nahi hai. Jab aap koi izaazat denge ya hatayenge, wo yahan tareekh ke saath dikhega.'

export const MEMORY_EMPTY_MESSAGE =
  'Abhi koi yaad save nahi hai. Jab Vaani aapki koi pasand ya baaton ka saar save karegi, wo yahan dikhega aur aap use badal ya mita sakenge.'

/** Memory value ki adhiktam lambai — backend bhi itni hi maanta hai. */
export const MEMORY_VALUE_MAX_LENGTH = 2000

/**
 * Account delete ka shabd exact hai ya nahi.
 * Chhote akshar, aage-peeche space, ya aadha shabd — sab galat.
 */
export function isAccountDeleteConfirmation(value: string): boolean {
  return value === ACCOUNT_DELETE_CONFIRMATION
}

/**
 * Delete wala shabd kyun nahi chal raha, plain shabdon me.
 * Sahi ho to null (koi wajah dikhane ki zaroorat nahi).
 */
export function accountDeleteConfirmationHint(value: string): string | null {
  if (isAccountDeleteConfirmation(value)) return null
  if (value.length === 0) {
    return `Aage badhne ke liye exact shabd ${ACCOUNT_DELETE_CONFIRMATION} type karo.`
  }
  if (value.trim() === ACCOUNT_DELETE_CONFIRMATION) {
    return 'Shabd sahi hai par aage-peeche khaali jagah (space) hai — use hata do, tabhi chalega.'
  }
  if (value.toUpperCase() === ACCOUNT_DELETE_CONFIRMATION) {
    return 'Shabd wahi hai par akshar chhote-bade galat hain — bilkul waise hi likho jaise upar dikh raha hai.'
  }
  return `Ye shabd galat hai. Exact ${ACCOUNT_DELETE_CONFIRMATION} type karo, tabhi delete wala button chalega.`
}

export interface AccountDeleteFlowState {
  /** Pehla kadam: "Account mitana hai" dabaya gaya tha. */
  started: boolean
  /** Dusra kadam: user ne jo shabd type kiya. */
  typedConfirmation: string
  /** Teesra kadam: antim confirm par haan bola gaya. */
  finalConfirmed: boolean
}

/** Account delete asal me chal sakta hai ya nahi — teeno kadam pure hon tabhi. */
export function canDeleteAccount(state: AccountDeleteFlowState): boolean {
  return (
    state.started &&
    state.finalConfirmed &&
    isAccountDeleteConfirmation(state.typedConfirmation)
  )
}

/** Delete abhi kyun nahi ho sakta — pehli ruki hui wajah, ya null agar taiyaar hai. */
export function accountDeleteBlockReason(
  state: AccountDeleteFlowState,
): string | null {
  if (!state.started) return 'Pehle "Account mitana hai" wala button dabao.'
  const hint = accountDeleteConfirmationHint(state.typedConfirmation)
  if (hint) return hint
  if (!state.finalConfirmed) {
    return 'Shabd sahi hai. Ab antim confirm par haan bolo, tabhi account mitega.'
  }
  return null
}

const CONSENT_TYPE_LABELS: Record<string, string> = {
  memory: 'Yaadein istemal karne ki izaazat',
  cloud_processing: 'Cloud par processing ki izaazat',
  page_capture: 'Page dekhne (capture) ki izaazat',
}

/** consent_type ka plain naam. Anjaan type ko chhupata nahi, saaf bolta hai. */
export function consentTypeLabel(consentType: string): string {
  return CONSENT_TYPE_LABELS[consentType] || `Doosri izaazat (${humanizeKey(consentType)})`
}

/** Izaazat di gayi ya hatayi gayi — plain shabdon me. */
export function consentActionLabel(action: string): string {
  if (action === 'granted') return 'Izaazat di'
  if (action === 'revoked') return 'Izaazat hatayi'
  return `Izaazat me badlav (${humanizeKey(action)})`
}

export interface ConsentEventLike {
  consent_type: string
  action: string
  delete_existing?: boolean
  deleted_count?: number | null
  source?: string
  policy_version?: string | null
  created_at: string
}

/** Ek consent event ki poori ek-line kahani: kab, kis cheez ki, di ya hatayi. */
export function consentEventLabel(event: ConsentEventLike): string {
  const parts = [
    formatSimpleDate(event.created_at),
    `${consentTypeLabel(event.consent_type)} — ${consentActionLabel(event.action)}`,
  ]
  if (event.delete_existing) {
    parts.push(
      typeof event.deleted_count === 'number'
        ? `purani yaadein bhi mitayi gayi (${event.deleted_count})`
        : 'purani yaadein bhi mitayi gayi',
    )
  }
  if (event.source) parts.push(`kahan se: ${consentSourceLabel(event.source)}`)
  if (event.policy_version) parts.push(`policy version ${event.policy_version}`)
  return parts.join(' · ')
}

const CONSENT_SOURCE_LABELS: Record<string, string> = {
  settings: 'settings se',
  web: 'web app se',
  app: 'app se',
  api: 'API se',
  system: 'system ne khud',
}

/** Consent kahan se aaya, plain shabdon me. */
export function consentSourceLabel(source: string): string {
  return CONSENT_SOURCE_LABELS[source] || humanizeKey(source)
}

const MEMORY_KIND_LABELS: Record<string, string> = {
  preference: 'Meri pasand',
  conversation_summary: 'Baaton ka saar',
}

/** Memory kind ka plain naam — preference matlab meri pasand, summary matlab baaton ka saar. */
export function memoryKindLabel(kind: string): string {
  return MEMORY_KIND_LABELS[kind] || `Doosri yaad (${humanizeKey(kind)})`
}

const MEMORY_SOURCE_LABELS: Record<string, string> = {
  user: 'Tumne bataya tha',
  assistant: 'Vaani ne baat se samjha tha',
  system: 'System ne banaya tha',
}

/** Yaad kahan se aayi, plain shabdon me. */
export function memorySourceLabel(source: string): string {
  return MEMORY_SOURCE_LABELS[source] || humanizeKey(source)
}

/** `favourite_colour` jaisi key ko padhne layak naam banao. */
export function humanizeKey(key: string): string {
  const words = key.trim().replace(/[_-]+/g, ' ').replace(/\s+/g, ' ')
  if (!words) return key
  return words.charAt(0).toUpperCase() + words.slice(1)
}

/**
 * Tareekh simple shabdon me: "21 Dec 2026, 11:07 am".
 * Samay Bharat (Asia/Kolkata) ke hisaab se dikhta hai taaki har screen par
 * ek jaisa rahe. Tareekh na mile ya galat ho to saaf bolta hai.
 */
export function formatSimpleDate(
  value: string | null | undefined,
  timeZone: string = 'Asia/Kolkata',
): string {
  if (!value) return 'Tareekh nahi mili'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return 'Tareekh nahi mili'
  const datePart = new Intl.DateTimeFormat('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    timeZone,
  }).format(date)
  const timePart = new Intl.DateTimeFormat('en-IN', {
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
    timeZone,
  })
    .format(date)
    .toLowerCase()
  return `${datePart}, ${timePart}`
}

/**
 * Yaad kab expire hogi, plain shabdon me.
 * - expires_at na ho: kabhi expire nahi hogi.
 * - beet chuki ho: expire ho chuki hai (tareekh ke saath).
 * - aane wali ho: tareekh + kitne din baaki hain.
 */
export function memoryExpiryLabel(
  expiresAt: string | null | undefined,
  now: Date = new Date(),
): string {
  if (!expiresAt) return 'Kabhi expire nahi hogi'
  const expiry = new Date(expiresAt)
  if (Number.isNaN(expiry.getTime())) return 'Expire hone ki tareekh nahi mili'
  const when = formatSimpleDate(expiresAt)
  const diffMs = expiry.getTime() - now.getTime()
  if (diffMs <= 0) return `Expire ho chuki hai (${when})`
  const daysLeft = Math.ceil(diffMs / (24 * 60 * 60 * 1000))
  if (daysLeft <= 1) return `${when} ko expire hogi (kal tak)`
  return `${when} ko expire hogi (${daysLeft} din baaki)`
}

export interface MemoryEditCheck {
  ok: boolean
  /** Save karne layak saaf value (aage-peeche ki khaali jagah hati hui). */
  trimmedValue: string
  /** Galat ho to wajah, sahi ho to null. */
  message: string | null
}

/** Yaad badalte waqt value ki jaanch — khaali ya bahut lambi value nahi chalegi. */
export function validateMemoryEdit(value: string): MemoryEditCheck {
  const trimmedValue = value.trim()
  if (!trimmedValue) {
    return {
      ok: false,
      trimmedValue,
      message: 'Yaad khaali nahi ho sakti — kuch likho, ya Cancel dabao.',
    }
  }
  if (trimmedValue.length > MEMORY_VALUE_MAX_LENGTH) {
    return {
      ok: false,
      trimmedValue,
      message: `Yaad bahut lambi hai (${trimmedValue.length} akshar). Zyada se zyada ${MEMORY_VALUE_MAX_LENGTH} akshar chalenge.`,
    }
  }
  return { ok: true, trimmedValue, message: null }
}

/**
 * Demo/mock mode hai ya nahi, aur hai to uska saaf label.
 * Provider ka naam "mock" ya "demo" ho, ya demoMode true ho — teeno par
 * wahi imaandaar label. Asli mode par null (koi jhootha label nahi).
 */
export function demoModeLabel(
  demoMode: boolean | string | null | undefined,
): string | null {
  if (demoMode === true) return DEMO_MODE_LABEL
  if (typeof demoMode === 'string') {
    const normalized = demoMode.trim().toLowerCase()
    if (normalized === 'mock' || normalized === 'demo') return DEMO_MODE_LABEL
  }
  return null
}

/**
 * brain_source ka plain label jab sirf source ka naam haath me ho
 * (poora brainRoute ho to types/workflow.ts ka brainSourceLabel use karo —
 * dono ke shabd ek jaise rakhe gaye hain, rules ko model kabhi nahi bola).
 */
export function brainSourcePlainLabel(
  brainSource: string | null | undefined,
  provider?: string | null,
): string {
  switch (brainSource) {
    case 'model':
      return `Asli AI model ne samjha${provider ? ` (${provider})` : ''}`
    case 'rules_fallback':
      return 'AI model nahi chala, isliye taiyaar rules se samjha (model ka daava nahi)'
    case 'rules_only':
      return 'Sirf taiyaar rules se samjha, AI model istemal nahi hua'
    case 'backend_rules':
      return 'Backend ke taiyaar rules se samjha, AI model istemal nahi hua'
    case 'deterministic_route':
      return 'Pakke taiyaar raaste se samjha, AI model istemal nahi hua'
    case 'emergency_rules':
      return 'Emergency hai — model ka intezaar kiye bina turant madad wala raasta liya'
    case 'mock':
    case 'demo':
      return DEMO_MODE_LABEL
    default:
      return brainSource
        ? `Samajhne ka source: ${humanizeKey(brainSource)}`
        : 'Brain ki haalat abhi nahi mili hai'
  }
}

const WORKFLOW_STATUS_PLAIN_LABELS: Record<string, string> = {
  pending: 'Shuru hona baaki hai',
  running: 'Chal raha hai',
  waiting_confirmation: 'Aapki haan/na par ruka hai',
  paused: 'Ruka hua hai, aage badh sakta hai',
  done: 'Poora ho gaya',
  failed: 'Nahi ho paya',
  cancelled: 'Band kar diya gaya',
}

/** Workflow status ka plain label jab sirf status ka naam haath me ho. */
export function workflowStatusPlainLabel(
  status: string | null | undefined,
): string {
  if (!status) return 'Workflow ki haalat abhi nahi mili hai'
  return WORKFLOW_STATUS_PLAIN_LABELS[status] || humanizeKey(status)
}

/** Memory consent ki haalat ek line me. */
export function memoryConsentLabel(
  memoryEnabled: boolean | null | undefined,
): string {
  if (memoryEnabled === true) {
    return 'Yaadein chalu hain — Vaani aapki pasand save karke jawab me istemal kar sakti hai.'
  }
  if (memoryEnabled === false) {
    return 'Yaadein band hain — Vaani nayi yaad save nahi karegi aur purani yaad jawab me istemal nahi hogi.'
  }
  return 'Yaadon ki izaazat ki haalat abhi nahi mili hai.'
}

const DELETED_SECTION_LABELS: Record<string, string> = {
  memories: 'Yaadein',
  memory: 'Yaadein',
  consent_events: 'Izaazat ka record',
  conversations: 'Baatein',
  shopping_sessions: 'Shopping ka record',
  workflows: 'Workflow record',
  preferences: 'Pasand aur settings',
  identity: 'Vaani ke andar ki pehchan',
  user: 'Vaani ke andar ki pehchan',
}

/**
 * Account delete ke baad kya-kya mita, ginati ke saath plain lines me.
 * Section ka naam anjaan ho to use chhupata nahi, padhne layak bana kar
 * dikhata hai. Kuch bhi na mita ho to wo bhi saaf bolta hai.
 */
export function deletionSummaryLines(
  deletedCounts: Record<string, number> | null | undefined,
): string[] {
  if (!deletedCounts) return []
  const entries = Object.entries(deletedCounts)
  if (entries.length === 0) {
    return ['Mitane ke liye koi record nahi mila tha.']
  }
  return entries.map(([section, count]) => {
    const label = DELETED_SECTION_LABELS[section] || humanizeKey(section)
    return `${label}: ${count} mita`
  })
}
