/**
 * Privacy + memory contracts — backend schemas se exact liye gaye:
 * - /v1/privacy/*   (backend/app/schemas/privacy.py, routers/privacy.py)
 * - /v1/memory/*    (backend/app/schemas/memory.py, routers/memory.py)
 * - GET /health     (backend/app/routers/health.py + brain_health)
 *
 * Imaandaari yahan bhi wahi hai jo backend par hai: export me jo
 * section cap ki wajah se kata hai wo truncated flag ke saath dikhega,
 * account delete bahari identity provider ka account nahi mitaata, aur
 * mock/demo brain ko kabhi asli model nahi kaha jayega.
 */

// ---- Account delete ---------------------------------------------------

/** Backend ki explicit pushti. Iske alawa koi shabd chalega nahi (422). */
export const ACCOUNT_DELETE_CONFIRMATION = 'DELETE_MY_ACCOUNT' as const

export interface DeleteAccountRequest {
  confirmation: typeof ACCOUNT_DELETE_CONFIRMATION
}

export interface AccountDeletionRead {
  deleted: true
  /** Table ke naam se miti hui rows ki ginti. */
  deleted_counts: Record<string, number>
  /** Saaf seema: bahari identity provider (OIDC) ka account nahi mita. */
  external_identity_provider_account_deleted: false
  notice: string
}

// ---- Consent record ---------------------------------------------------

export type ConsentType = 'memory' | 'cloud_processing' | 'page_capture'
export type ConsentAction = 'granted' | 'revoked'

export interface ConsentEventRead {
  id: string
  consent_type: ConsentType
  action: ConsentAction
  previous_enabled: boolean
  new_enabled: boolean
  delete_existing: boolean
  deleted_count: number | null
  source: string
  policy_version: string | null
  created_at: string
}

export interface ConsentEventPage {
  items: ConsentEventRead[]
  total: number
  limit: number
  offset: number
  has_more: boolean
}

export interface ConsentEventsQuery {
  /** Backend cap: 1..200, default 50. */
  limit?: number
  /** Backend cap: 0..100000, default 0. */
  offset?: number
  consentType?: ConsentType
}

// ---- Data export --------------------------------------------------------

export interface PrivacyExportSection {
  items: Record<string, unknown>[]
  total: number
  returned: number
  /** Cap ya lambi text ki wajah se kuch kata hai to true — chhupa nahi. */
  truncated: boolean
}

export interface PrivacyExportData {
  export_format_version: number
  exported_at: string
  profile: {
    id: string
    is_anonymous: boolean
    created_at: string | null
  }
  memory_consent: {
    memory_enabled: boolean
    consented_at: string | null
    updated_at: string | null
  }
  limits: {
    max_rows_per_section: number
    max_text_chars_per_field: number
  }
  /** Jin sections ka data cap ki wajah se adhoora hai, unke naam. */
  truncated_sections: string[]
  sections: Record<string, PrivacyExportSection>
  notes: string[]
}

/**
 * exportOwnData() ka result. Browser download UI/parent karega —
 * yahan sirf taiyaar data hai: filename (Content-Disposition se),
 * Blob (download ke liye), text aur parse kiya hua data (flags
 * dikhane ke liye).
 */
export interface OwnDataExport {
  filename: string
  contentType: string
  blob: Blob
  text: string
  data: PrivacyExportData
  truncatedSections: string[]
  hasTruncatedSections: boolean
}

/**
 * Content-Disposition header se filename nikalo. Backend bhejta hai:
 *   attachment; filename="vaani-data-export-YYYYMMDD.json"
 * filename*=UTF-8''... wala roop bhi sambhalta hai. Header na ho ya
 * naam kharaab ho to aaj ki UTC date se wahi naam bana deta hai —
 * path separator wala naam kabhi wapas nahi deta.
 */
export function exportFilenameFromContentDisposition(
  header: string | null | undefined,
  now: Date = new Date(),
): string {
  const fallback = () => {
    const y = now.getUTCFullYear()
    const m = String(now.getUTCMonth() + 1).padStart(2, '0')
    const d = String(now.getUTCDate()).padStart(2, '0')
    return `vaani-data-export-${y}${m}${d}.json`
  }
  if (!header) return fallback()
  let name: string | null = null
  const encoded = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header)
  if (encoded) {
    try {
      name = decodeURIComponent(encoded[1].trim().replace(/^"|"$/g, ''))
    } catch {
      name = null
    }
  }
  if (!name) {
    const plain = /filename\s*=\s*(?:"([^"]+)"|([^;]+))/i.exec(header)
    if (plain) name = (plain[1] ?? plain[2] ?? '').trim()
  }
  if (!name) return fallback()
  // Sirf aakhri hissa rakho — "../../x" jaisa naam download path na bane.
  name = name.split(/[\\/]/).pop()?.trim() ?? ''
  if (!name || name === '.' || name === '..') return fallback()
  return name
}

// ---- Memory (lambi yaad) ------------------------------------------------

export interface MemoryConsentRead {
  memory_enabled: boolean
  /** Onboarding par izaazat poochhi gayi hai ya nahi (purana backend
   *  na de to absent — tab poochha hua hi maano, tang mat karo). */
  consent_asked?: boolean
  consented_at: string | null
  updated_at: string | null
  /** Is badlaav me kitni purani yaadein miti (band + delete_existing). */
  deleted_memories: number
}

export interface MemoryConsentUpdate {
  memory_enabled: boolean
  /** Consent band karte waqt purani yaadein bhi mita dein ya nahi. */
  delete_existing?: boolean
}

/** GET /v1/memory/greeting — dusri baar pehchan, sirf asal yaad se. */
export interface MemoryGreetingRead {
  recognized: boolean
  memory_enabled: boolean
  consent_asked?: boolean
  greeting: string
  based_on: string[]
}

export type MemoryKind = 'preference' | 'conversation_summary'
export type MemorySource = 'user' | 'assistant' | 'system'

export interface MemoryRead {
  id: string
  kind: MemoryKind
  key: string
  value: string
  source: MemorySource
  created_at: string
  updated_at: string
  expires_at: string | null
  last_used_at: string | null
  /** Is write me kaunsi PII mask hui (khaali = kuch mask nahi hua). */
  pii_masked: string[]
  /** Contradiction par purani jin keys ki yaad isse badli/miti. */
  replaced_keys: string[]
}

export interface MemoryUpdate {
  key?: string
  value?: string
  /** Expiry ab se utne din baad (backend cap 1..3650). */
  ttl_days?: number
  /** true ho to expiry hat jayegi; ttl_days ke saath aaye to ye jeetega. */
  clear_expiry?: boolean
}

// ---- Health / brain -------------------------------------------------------

export interface BrainEvalScore {
  total: number
  brain_passed: number
  rules_passed: number
  baseline_passed: number
  scope: string
  live_provider_verified: boolean
}

export interface BrainHealth {
  provider: string
  model: string | null
  is_mock: boolean
  is_real_model: boolean
  configured: boolean
  detail: string
  demo_mode: boolean
  environment: string
  max_attempts: number
  timeout_seconds: number
  fallback_count: number
  last_fallback_reason: string | null
  model_route_count: number
  rules_route_count: number
  emergency_route_count: number
  metrics?: {
    scope: string
    call_count: number
    average_latency_ms: number | null
    max_latency_ms: number | null
    last_latency_ms: number | null
    model_attempt_count: number
    admission_units: number
    cost_status: string
    by_provider: Record<string, unknown>
  }
  /** Eval score uplabdh ho tabhi; warna null. */
  eval: BrainEvalScore | null
  live_provider_verified: boolean
}

export interface HealthRead {
  /** Email/booking provider haalat; purane backend par ho hi na. Secret kabhi nahi. */
  integrations?: import('./integrations.ts').IntegrationsStatus | null
  status: string
  ai_provider: string
  ai_provider_is_mock: boolean
  ai_runtime_enabled: boolean
  ai_runtime_provider: string
  ai_runtime_is_mock: boolean
  /** Purane backend par brain block ho hi na, isliye optional. */
  brain?: BrainHealth | null
}

// ---- Hinglish labels ------------------------------------------------------

export function consentTypeLabel(type: ConsentType | string): string {
  switch (type) {
    case 'memory':
      return 'Yaad (memory)'
    case 'cloud_processing':
      return 'Cloud par processing'
    case 'page_capture':
      return 'Page capture'
    default:
      return `Anjaan izaazat (${type})`
  }
}

export function consentActionLabel(action: ConsentAction | string): string {
  switch (action) {
    case 'granted':
      return 'Izaazat di'
    case 'revoked':
      return 'Izaazat wapas li'
    default:
      return `Anjaan action (${action})`
  }
}

export function memoryKindLabel(kind: MemoryKind | string): string {
  switch (kind) {
    case 'preference':
      return 'Pasand'
    case 'conversation_summary':
      return 'Baaton ka summary'
    default:
      return `Anjaan yaad (${kind})`
  }
}

export function memorySourceLabel(source: MemorySource | string): string {
  switch (source) {
    case 'user':
      return 'Aapne bataya'
    case 'assistant':
      return 'Vaani ne rakha'
    case 'system':
      return 'System'
    default:
      return `Anjaan source (${source})`
  }
}

/** Health se sach: brain mock/demo hai ya nahi. Pata na ho to false
 *  ka matlab "asli hai" bilkul nahi — label ke liye brainModeLabel
 *  istemal karo, wo anjaan haalat ko anjaan hi kehta hai. */
export function isMockBrain(health: HealthRead | null | undefined): boolean {
  const brain = health?.brain
  if (brain) return brain.is_mock === true || brain.is_real_model !== true
  return health?.ai_provider_is_mock === true || health?.ai_runtime_is_mock === true
}

/**
 * Health se imaandaar ek-line label. Mock/demo ko demo hi kahega,
 * setup adhoora ho to wo bhi, aur asli model ho to bhi live verified
 * na hone ki baat nahi chhupayega.
 */
export function brainModeLabel(health: HealthRead | null | undefined): string {
  const brain = health?.brain
  if (!brain) {
    if (health && (health.ai_provider_is_mock || health.ai_runtime_is_mock)) {
      return 'Demo/mock mode: asli AI model band hai, jawab rules se aa raha hai.'
    }
    return 'Brain ki haalat abhi pata nahi — health check se pakka nahi hua.'
  }
  let label: string
  if (brain.is_mock || !brain.is_real_model) {
    label = 'Demo/mock mode: asli AI model band hai, jawab rules se aa raha hai.'
  } else if (!brain.configured) {
    label = `Asli model (${brain.provider}) chuna hai par setup pura nahi hai — rules fallback chal sakta hai.`
  } else {
    const model = brain.model ? ` · ${brain.model}` : ''
    label = `Asli AI model chal raha hai (${brain.provider}${model}).`
    if (!brain.live_provider_verified) {
      label += ' Live provider abhi verified nahi hai.'
    }
  }
  if (brain.fallback_count > 0) {
    label += ` Model fail hokar ${brain.fallback_count} baar rules fallback chala.`
  }
  return label
}
