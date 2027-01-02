/**
 * Backend API Client for Copilot Browser.
 * Integrates with Amita's FastAPI shopping-plugin backend.
 *
 * Security: Uses Electron IPC secure token vault when available, with an in-memory
 * fallback. Does NOT use localStorage for sensitive authentication bearer tokens.
 */

import type {
  AnalysisProduct, ShoppingAnalysis, UsageRead, BrowserGoalPlan,
  ClaimedRuntimeWork, RuntimeCapabilities, RuntimeConfirmation, RuntimeEvent, RuntimeReceipt, RuntimeReply,
  RuntimeTarget, RuntimeWork,
} from '../types/assistant'
import type {
  BrainRouteName, BrainRouteResponse, PendingActionRead, PendingActionReport,
  ToolContextPut, ToolContextRead, WorkflowCreateRequest, WorkflowRead,
} from '../types/workflow.ts'
import { normalizeBrainRoute } from './brainTurn.ts'
import type { VoiceStatusInfo } from './voiceConversation.ts'
import {
  normalizeFeedbackRoute,
  type FeedbackCreate, type FeedbackRead, type KnowledgeAnswer,
} from './feedbackKnowledge.ts'
import {
  ACCOUNT_DELETE_CONFIRMATION,
  exportFilenameFromContentDisposition,
} from '../types/privacy.ts'
import type {
  AccountDeletionRead, ConsentEventPage, ConsentEventsQuery, HealthRead,
  MemoryConsentRead, MemoryConsentUpdate, MemoryGreetingRead, MemoryKind, MemoryRead,
  MemoryUpdate, OwnDataExport, PrivacyExportData,
} from '../types/privacy.ts'
import {
  sanitizeIntegrationsStatus,
  type AppointmentBookResult, type AppointmentConfirmIntent,
  type AppointmentRequestCreate, type AppointmentRequestRead,
  type EmailConfirmIntent, type EmailDraftCreate, type EmailDraftRead, type EmailSenderConfirmation,
  type EmailSendResult, type IntegrationsStatus,
} from '../types/integrations.ts'
import {
  normalizeCouponAnalysis, normalizeFormSession, normalizePriceAlert,
  normalizePriceGuardian, normalizeReviewTrust,
  type CouponAnalysisResult, type CouponInput,
  type FormSession, type FormTemplate, type PageFormFieldPayload, type PriceAlertResult,
  type PriceGuardianResult, type ReviewTrustInput, type ReviewTrustResult,
} from '../types/unique.ts'
import { validateCouponRequest, validateReviews } from '../utils/uniqueSaarthi.ts'
import { normalizeGroceryPlan, type GroceryPlan } from '../utils/groceryList.ts'
import {
  BUYER_FEEDBACK_ROUTE, buyerFeedbackCorrection, buyerFeedbackFromRecords,
  buyerGuideRequestPayload, normalizeServerBuyerGuide,
  type BuyerGuide, type BuyerGuideFeedback, type BuyerGuideNeed, type BuyerGuideOffer,
} from '../utils/buyerGuide.ts'
import {
  isBillRecurrence, isReminderRecurrence, isValidDueDate,
  normalizeBill, normalizeBillList, normalizeReminder, normalizeReminderList,
  type BillCreate, type BillPatch, type BillRead,
  type ReminderCreate, type ReminderPatch, type ReminderRead,
} from '../types/reminderBill.ts'
import {
  isTravelMode, isValidTravelDate, normalizeTravelBookingAttempt,
  normalizeTravelBookingIntent, normalizeTravelCompare,
  normalizeTravelExpenseNote, normalizeTravelOption, normalizeTravelPlan,
  normalizeTravelPlanList, normalizeTravelReminderLink,
  type TravelBookingAttempt, type TravelBookingIntent, type TravelCompare,
  type TravelExpenseNoteResult, type TravelOption, type TravelPlan,
  type TravelPlanCreate, type TravelReminderLinkResult,
} from '../types/travel.ts'
import {
  PARITY_SKILLS, normalizeScheduledTask, normalizeScheduledTaskList,
  normalizeShortcut, normalizeShortcutList, normalizeShortcutRun,
  normalizeSiteCheck, normalizeSitePermission, normalizeSitePermissionList,
  type ParitySkill, type ScheduleRecurrence, type ScheduledTaskCreate,
  type ScheduledTaskRead, type ShortcutCreate, type ShortcutRead,
  type ShortcutRunRead, type SiteCheckRead, type SitePermissionMode,
  type SitePermissionRead,
} from '../types/parity.ts'
import { normalizeSiteHost } from '../utils/sitePermissions.ts'
import {
  normalizeBackendUrl, resolveBackendUrl, storedBackendUrl,
} from '../utils/backendConfig.ts'
import {
  normalizeNotification, normalizeNotificationList,
  normalizePriceAlertList,
  type NotificationRead, type PriceAlertRow,
} from '../types/notifications.ts'

export interface RegisterResponse {
  access_token: string
  token_type: string
  expires_at: string
}

export interface SessionCreate {
  title?: string
  carry_context_from?: string
}

export interface SessionRead {
  id: string
  title?: string | null
  created_at: string
  updated_at: string
}

export interface PriceAlertRead {
  id: string
  target_price: number
  active: boolean
  created_at: string
}

export interface MessageCreate {
  request_id: string
  snapshot_id?: string
  text: string
}

export interface MessageRead {
  id: string
  session_id: string
  role: string
  content: string
  kind?: string
  alert?: PriceAlertRead | null
  request_id?: string | null
  created_at: string
}

export interface SessionDetailRead extends SessionRead {
  messages: MessageRead[]
}

export interface SnapshotCreate {
  retailer: string
  retailer_product_id: string
  title: string
  url?: string
  price: number
  availability: string
  document_id?: string
  missing_fields?: string[]
}

export interface PriceSummary {
  verdict: string
  reason?: string | null
  tracking_since?: string | null
  lowest_price?: number | null
  highest_price?: number | null
  average_price?: number | null
  observation_count: number
}

export interface SnapshotResponse {
  snapshot_id: string
  listing_id: string
  price_recorded: boolean
  price_summary: PriceSummary
}

export class ApiError extends Error {
  public readonly statusCode: number
  public readonly detail?: unknown
  public readonly code?: string

  constructor(
    message: string,
    statusCode: number,
    detail?: unknown,
    code?: string
  ) {
    super(message)
    this.name = 'ApiError'
    this.statusCode = statusCode
    this.detail = detail
    this.code = code
  }
}

export class AuthError extends ApiError {
  constructor(message = 'Authentication failed', detail?: unknown) {
    super(message, 401, detail, 'AUTH_ERROR')
    this.name = 'AuthError'
  }
}

export class NotFoundError extends ApiError {
  constructor(message = 'Resource not found', detail?: unknown) {
    super(message, 404, detail, 'NOT_FOUND')
    this.name = 'NotFoundError'
  }
}

export class RateLimitError extends ApiError {
  constructor(message = 'Daily AI limit exceeded', detail?: unknown, code = 'RATE_LIMITED') {
    super(message, 429, detail, code)
    this.name = 'RateLimitError'
  }
}

export class NetworkError extends Error {
  public readonly originalError?: unknown

  constructor(message: string, originalError?: unknown) {
    super(message)
    this.name = 'NetworkError'
    this.originalError = originalError
  }
}

export interface TokenProvider {
  get: () => Promise<string | null>
  set: (token: string) => Promise<boolean | void>
  clear: () => Promise<boolean | void>
}

export interface ApiClientConfig {
  baseUrl?: string
  customFetch?: typeof fetch
  tokenProvider?: TokenProvider
  allowAnonymousRegistration?: boolean
  /** Server jagte samay (free tier cold start) dobara koshish ke
   *  beech ka rukna, millisecond me. Test me chhota rakha jata hai. */
  wakeRetryDelaysMs?: number[]
}

// In-memory fallback if Electron IPC is not accessible (e.g. unit tests or standalone browser mode)
let memoryTokenVault: string | null = null
const TOKEN_STORAGE_KEY = 'vaani.authToken'
// Anonymous token refresh par bhi wahi rahe: warna har refresh naya
// user + naya register banta tha aur shared register limit bhar jaati
// thi. sessionStorage tab band hote hi saaf ho jata hai.
function storedToken(): string | null {
  try { return typeof sessionStorage === 'undefined' ? null : sessionStorage.getItem(TOKEN_STORAGE_KEY) } catch { return null }
}
function storeToken(token: string | null) {
  try {
    if (typeof sessionStorage === 'undefined') return
    if (token) sessionStorage.setItem(TOKEN_STORAGE_KEY, token)
    else sessionStorage.removeItem(TOKEN_STORAGE_KEY)
  } catch { /* storage band ho to memory vault chalega */ }
}

export const defaultTokenProvider: TokenProvider = {
  get: async () => {
    if (typeof window !== 'undefined' && window.electronAPI?.getAuthToken) {
      try {
        return await window.electronAPI.getAuthToken()
      } catch {
        return memoryTokenVault
      }
    }
    return memoryTokenVault || storedToken()
  },
  set: async (token: string) => {
    if (typeof window !== 'undefined' && window.electronAPI?.setAuthToken) {
      try {
        await window.electronAPI.setAuthToken(token)
      } catch {
        // ignore and set memory vault
      }
    }
    memoryTokenVault = token; storeToken(token)
  },
  clear: async () => {
    if (typeof window !== 'undefined' && window.electronAPI?.clearAuthToken) {
      try {
        await window.electronAPI.clearAuthToken()
      } catch {
        // ignore
      }
    }
    memoryTokenVault = null; storeToken(null)
  },
}

export const desktopFetch: typeof fetch = async (input, init) => {
  if (typeof window !== 'undefined' && window.electronAPI?.requestBackend &&
      (init?.body === undefined || typeof init.body === 'string')) {
    const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url
    const result = await window.electronAPI.requestBackend({ url, method: init?.method || 'GET',
      headers: Object.fromEntries(new Headers(init?.headers)), body: init?.body as string | undefined })
    return new Response(result.status === 204 ? null : result.body, { status: result.status, headers: result.headers })
  }
  return fetch(input, init)
}

function defaultBaseUrl(): string {
  // User ka set kiya pata pehle; live web par same origin; local dev
  // par localhost; extension/packaged me live backend default —
  // pehle extension sirf localhost se bandha tha.
  const location = typeof window !== 'undefined' ? window.location : null
  return resolveBackendUrl(storedBackendUrl(), location)
}

export class ShoppingApiClient {
  public baseUrl: string
  private readonly fetchFn: typeof fetch
  private readonly tokenProvider: TokenProvider
  private readonly allowAnonymousRegistration: boolean
  private cloudFallbackConsent = false
  private bootstrapPromise: Promise<string> | null = null
  private readonly wakeRetryDelaysMs: number[]

  /**
   * Live server free tier par sota hai. Jagte samay pehli call par
   * 502/timeout aata hai (live saboot 2026-12-31: 502, phir 30s
   * timeout, phir ~47s par 200). Pehle frontend ek hi koshish karke
   * haar maan leta tha — shortcut panel "Backend se baat nahi hui"
   * par atka rehta tha aur voice bhi wahi girti thi, jabki server
   * thodi der me jag jata tha. Ab sirf surakshit dobara-koshish
   * wali call (register, GET, voice sunna/bolna) jagte server ka
   * intezaar karti hai. Paise/email/booking wali POST kabhi dobara
   * nahi bheji jati — wo do baar chal sakti hai.
   */
  private async withWakeRetry<T>(call: () => Promise<T>): Promise<T> {
    let lastError: unknown
    for (let attempt = 0; attempt <= this.wakeRetryDelaysMs.length; attempt++) {
      try {
        return await call()
      } catch (error) {
        lastError = error
        const status = error instanceof ApiError ? error.statusCode : 0
        // Sirf bina-code wala proxy 502/503/504 matlab server jag raha
        // hai. Hamare backend ke code wale 503 (GEMINI_STT_FAILED
        // jaise) asal jawab hain — wahi clip 6 baar bhejkar quota
        // aur samay barbaad nahi karna.
        const labelled = error instanceof ApiError && Boolean(error.code)
        const waking = (error instanceof NetworkError
          || (!labelled && (status === 502 || status === 503 || status === 504)))
          && !/localhost|127\.0\.0\.1/.test(this.baseUrl)
        if (!waking || attempt === this.wakeRetryDelaysMs.length) throw error
        await new Promise((resolve) => setTimeout(resolve, this.wakeRetryDelaysMs[attempt]))
      }
    }
    throw lastError
  }

  setCloudFallbackConsent(allowed: boolean) { this.cloudFallbackConsent = allowed === true }

  /** Panel se backend pata badlo — galat pata yahin rukta hai,
   *  purana pata chupke se nahi chal jata. */
  setBaseUrl(raw: string): string {
    const clean = normalizeBackendUrl(raw)
    if (!clean) {
      throw new ApiError(
        'Backend ka pata sahi nahi laga. Poora pata likho, jaise https://vaani-ai-tddf.onrender.com — http sirf localhost par chalega. Kuch badla nahi hai.', 422)
    }
    this.baseUrl = clean
    return clean
  }

  constructor(config: ApiClientConfig = {}) {
    this.baseUrl = (config.baseUrl || defaultBaseUrl()).replace(/\/+$/, '')
    this.fetchFn = config.customFetch || desktopFetch
    this.tokenProvider = config.tokenProvider || defaultTokenProvider
    this.allowAnonymousRegistration = config.allowAnonymousRegistration ?? true
    this.wakeRetryDelaysMs = config.wakeRetryDelaysMs ?? [3000, 6000, 12000, 20000, 30000]
  }

  /**
   * Ensures an authentication bearer token exists.
   * If not cached in the secure vault, registers an anonymous user with the backend.
   */
  async bootstrapAuth(): Promise<string> {
    // Ek saath kai call aayein to register ek hi baar: parallel race
    // me har call naya user bana raha tha aur limit tez bhar rahi thi.
    if (this.bootstrapPromise) return this.bootstrapPromise
    this.bootstrapPromise = this.withWakeRetry(() => this.bootstrapAuthOnce())
      .finally(() => { this.bootstrapPromise = null })
    return this.bootstrapPromise
  }

  private async bootstrapAuthOnce(): Promise<string> {
    const existing = await this.tokenProvider.get()
    if (existing && existing.trim().length > 0) {
      return existing.trim()
    }
    if (!this.allowAnonymousRegistration) {
      throw new AuthError('Sign in karna hoga, tabhi ye kaam hoga.')
    }

    try {
      const response = await this.fetchFn(`${this.baseUrl}/v1/auth/register`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Accept: 'application/json',
        },
      })

      if (!response.ok) {
        let detail: unknown
        try {
          detail = await response.json()
        } catch {
          detail = await response.text()
        }
        if (response.status === 429) throw new RateLimitError(
          'Naya account banane ki limit lag gayi hai. Thodi der ruk ke dobara try karo — refresh karne se limit aur bharegi.', detail, 'rate_limited')
        if (response.status >= 500) throw new NetworkError('Backend abhi nahi chal raha hai. Use chalu karke dobara try karo — abhi ye kaam nahi hua hai.')
        throw new AuthError('Sign in ya account setup chahiye, tabhi ye kaam hoga.', detail)
      }

      const data = (await response.json()) as RegisterResponse
      if (!data.access_token) {
        throw new AuthError('Account banne ka jawab adhoora aaya — sign in pakka nahi hua hai.')
      }

      await this.tokenProvider.set(data.access_token)
      return data.access_token
    } catch (err) {
      if (err instanceof ApiError || err instanceof NetworkError) throw err
      throw new NetworkError('Backend tak baat nahi pahunchi. Setup check karke dobara try karo — abhi ye kaam nahi hua hai.', err)
    }
  }

  /**
   * Clears the current auth token from the secure vault.
   */
  async logout(): Promise<void> {
    const token = await this.tokenProvider.get()
    try {
      if (token) await this.authenticatedRequest('/v1/auth/logout', { method: 'POST', token })
    } finally {
      await this.tokenProvider.clear()
    }
  }

  async getOwnUsage(): Promise<UsageRead> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest('/v1/auth/usage', { method: 'GET', token })
    return await response.json() as UsageRead
  }

  async getPrivacyNotice(): Promise<{ operator_name: string | null; contact_email: string | null; operator_setup_complete: boolean; voice_output_provider: string; analysis_provider: string; legacy_analysis_provider: string; cloud_fallback_enabled: boolean; retention_cleanup: string; retention_days: Record<string, number>; deletion: string }> {
    const response = await this.fetchFn(`${this.baseUrl}/v1/auth/privacy`)
    if (!response.ok) throw new NetworkError('Data wali jaankari abhi nahi mili. Backend juda hai ya nahi, check karo.')
    return response.json()
  }

  async eraseShoppingData(): Promise<void> {
    // Deletion must never register a new anonymous identity or switch owners.
    const token = await this.tokenProvider.get()
    if (!token) throw new AuthError('Koi account juda nahi hai. Rakha hua data bilkul nahi badla hai.')
    await this.authenticatedRequest('/v1/auth/data', { method: 'DELETE', token, body: JSON.stringify({ confirm: true }) })
  }

  /**
   * Creates a new chat session.
   */
  async createSession(data: SessionCreate = {}): Promise<SessionRead> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest('/v1/sessions', {
      method: 'POST',
      token,
      body: JSON.stringify(data),
    })

    return (await response.json()) as SessionRead
  }

  /**
   * Retrieves an existing session and message history.
   */
  async getSession(sessionId: string): Promise<SessionDetailRead> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest(`/v1/sessions/${sessionId}`, {
      method: 'GET',
      token,
    })

    return (await response.json()) as SessionDetailRead
  }

  /**
   * Sends a user message to the session.
   * Includes idempotency request_id and optional snapshot_id.
   */
  async sendMessage(
    sessionId: string,
    params: {
      text: string
      snapshotId?: string
      requestId?: string
    }
  ): Promise<{ message: MessageRead; isReplay: boolean }> {
    if (!params.text || params.text.trim().length === 0) {
      throw new ApiError('Kuch bolo ya likho, khaali baat nahi bhej sakti.', 400)
    }

    const token = await this.bootstrapAuth()
    const payload: MessageCreate = {
      request_id: params.requestId || this.generateRequestId(),
      text: params.text.trim(),
      ...(params.snapshotId ? { snapshot_id: params.snapshotId } : {}),
    }

    const response = await this.authenticatedRequest(`/v1/sessions/${sessionId}/messages`, {
      method: 'POST',
      token,
      body: JSON.stringify(payload),
    })

    const isReplay = response.headers.get('Idempotent-Replay') === 'true'
    const message = (await response.json()) as MessageRead
    return { message, isReplay }
  }

  /**
   * Ingests a captured product snapshot.
   */
  async createSnapshot(data: SnapshotCreate): Promise<SnapshotResponse> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest('/v1/snapshots', {
      method: 'POST',
      token,
      body: JSON.stringify(data),
    })

    return (await response.json()) as SnapshotResponse
  }

  /**
   * Performs an authenticated request with standardized error translation.
   */
  private async authenticatedRequest(
    path: string,
    options: {
      method: string
      token: string
      body?: BodyInit
      contentType?: string
      headers?: Record<string, string>
    }
  ): Promise<Response> {
    let response: Response
    try {
      response = await this.fetchFn(`${this.baseUrl}${path}`, {
        method: options.method,
        headers: {
          'Content-Type': options.contentType || 'application/json',
          Accept: 'application/json',
          Authorization: `Bearer ${options.token}`,
          ...((path.startsWith('/v1/ai/') || path.startsWith('/v1/brain/')) && this.cloudFallbackConsent ? { 'X-Shopping-Cloud-Opt-In': 'true' } : {}),
          ...options.headers,
        },
        body: options.body,
      })
    } catch (err) {
      throw new NetworkError('Backend tak baat nahi pahunchi. Dobara try karo — abhi ye kaam nahi hua hai.', err)
    }

    if (!response.ok) {
      let detail: unknown
      try {
        detail = await response.json()
      } catch {
        try {
          detail = await response.text()
        } catch {
          detail = null
        }
      }

      const envelope = detail as { error?: { message?: unknown; code?: unknown } } | null
      const envelopeMessage = typeof envelope?.error?.message === 'string' && envelope.error.message.length <= 300
        ? envelope.error.message : undefined
      const code = typeof envelope?.error?.code === 'string' ? envelope.error.code : undefined
      if (response.status === 401) {
        // Sirf wahi token saaf karo jo fail hua — purani call ka late
        // 401 naye token ko na uda de.
        if (await this.tokenProvider.get() === options.token) await this.tokenProvider.clear()
        throw new AuthError('Sign in phir se karna hoga — purani pehchan backend ne nahi maani.', detail)
      }
      if (response.status === 404) {
        throw new NotFoundError('Mangi hui cheez backend par nahi mili. Kuch badla nahi hai.', detail)
      }
      if (response.status === 429) {
        // Cap/limit ka matlab UI tak saaf Hinglish me pahunche.
        throw new RateLimitError(
          'Limit lag gayi hai — bahut zyada koshish ho gayi. Thodi der ruk ke dobara try karo, abhi ye kaam nahi hua hai.',
          detail, code || 'RATE_LIMITED')
      }
      if (response.status === 409 && code === 'CONFIRMATION_REQUIRED') {
        // Bina explicit confirm ke dangerous action kabhi nahi hoga.
        throw new ApiError(
          'Pehle confirm karna zaroori hai — bina aapke confirm kiye ye kaam nahi hoga. Summary dekh ke dobara confirm karo.',
          409, detail, code)
      }
      const message = envelopeMessage || 'Shopping wala kaam poora nahi ho paya. Dobara try karo.'
      if (code === 'BACKEND_UNAVAILABLE') throw new NetworkError(message)
      throw new ApiError(message, response.status, detail, code)
    }

    return response
  }

  // IDs and versions come from committed replies. Keep event/claim IDs stable on
  // retries; the client deliberately does not retry or renumber browser mutations.
  private runtimePath(conversationId: string, suffix = ''): string {
    return `/v1/ai/conversations/${encodeURIComponent(conversationId)}${suffix}`
  }

  private async runtimeJson<T>(path: string, method: string, body?: unknown): Promise<T> {
    const call = async () => {
      const token = await this.bootstrapAuth()
      const response = await this.authenticatedRequest(path, {
        method, token, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
      })
      return await response.json() as T
    }
    // Voice aur panel list surakshit dobara-koshish hai: server
    // jag raha ho to intezaar karo, boli hui baat na phenko. Baaki
    // POST (email/booking/kaam) kabhi dobara nahi bhejte.
    const safeRetry = [
      '/v1/ai/voice/status', '/v1/ai/voice/transcribe',
      '/v1/ai/voice/synthesize', '/v1/shortcuts', '/v1/scheduled-tasks',
      // Brain route sirf samajhta hai, koi action execute nahi karta —
      // jagte server par 502 aaye to boli baat wahi na mare.
      '/v1/brain/route',
    ].includes(path)
    const run = () => safeRetry ? this.withWakeRetry(call) : call()
    try { return await run() } catch (error) {
      // Purana token server ne nahi mana (DB reset/expire): ek baar
      // naya register karke wahi call dobara — user ko pehli baar
      // me hi fail na dikhe. 401 matlab kaam shuru hi nahi hua tha.
      if (error instanceof AuthError) return run()
      throw error
    }
  }

  async getAiCapabilities(): Promise<RuntimeCapabilities> {
    return this.runtimeJson('/v1/ai/capabilities', 'GET')
  }

  async getLocalVoiceStatus(): Promise<VoiceStatusInfo> {
    return this.runtimeJson('/v1/ai/voice/status', 'GET')
  }

  async transcribeLocalAudio(audio: Blob): Promise<{ text: string; confidence: number | null; processing?: string }> {
    const contentType = audio.type.split(';')[0]
    if (!audio.size || audio.size > 960000 || !['audio/webm', 'audio/wav', 'audio/ogg'].includes(contentType)) throw new ApiError('Baat 90 second ki seema se lambi ho gayi — do hisso me bolo.', 413)
    const bytes = new Uint8Array(await audio.arrayBuffer())
    let binary = ''
    for (let i = 0; i < bytes.length; i += 8192) binary += String.fromCharCode(...bytes.subarray(i, i + 8192))
    return this.runtimeJson('/v1/ai/voice/transcribe', 'POST', { audio_base64: btoa(binary), content_type: contentType })
  }

  async synthesizeLocalSpeech(text: string): Promise<{ audio_base64: string; content_type: 'audio/wav' }> {
    if (!text.trim() || Array.from(text).length > 600) throw new ApiError('Jawab bolne ke liye bahut lamba hai.', 422)
    return this.runtimeJson('/v1/ai/voice/synthesize', 'POST', { text })
  }

  async analyzeShopping(question: string, products: AnalysisProduct[], options: {
    budget?: string; selected_product_id?: string; currency?: string; required_specs?: Record<string, string>; language?: 'en' | 'hi-Latn'
  } = {}): Promise<ShoppingAnalysis> {
    if (!question.trim() || question.length > 2000 || products.length > 4) {
      throw new ApiError('Sawaal bolo aur zyada se zyada chaar product ki jaankari bhejo.', 422)
    }
    const payload = { question, products, ...options }
    if (new Blob([JSON.stringify(payload)]).size > 262144) {
      throw new ApiError('Capture ki jaankari bahut badi hai. Purane product saaf karke kam detail bhejo.', 413)
    }
    return this.runtimeJson('/v1/ai/analysis', 'POST', payload)
  }

  async planBrowserNavigation(message: string, allowedTabIds: string[], currentSite: 'amazon' | 'flipkart' | 'google' | null): Promise<BrowserGoalPlan> {
    return this.runtimeJson('/v1/ai/navigation/plan', 'POST', { message, allowed_tab_ids: allowedTabIds.slice(0, 20), current_site: currentSite })
  }

  async startAiConversation(sessionId: string, language: 'en' | 'hi-Latn' = 'hi-Latn'): Promise<RuntimeReply> {
    return this.runtimeJson(`/v1/ai/sessions/${encodeURIComponent(sessionId)}/conversation`, 'POST', { language })
  }

  async getAiConversation(conversationId: string): Promise<RuntimeReply> {
    return this.runtimeJson(this.runtimePath(conversationId), 'GET')
  }

  async restoreAiConversation(): Promise<RuntimeReply | null> {
    // Restore must not create a fresh identity or dispatch/claim saved work.
    const token = await this.tokenProvider.get()
    if (!token) return null
    const response = await this.authenticatedRequest('/v1/ai/conversations/latest', { method: 'GET', token })
    const value = await response.json()
    if (value === null) return null
    if (!value || typeof value !== 'object' ||
        typeof value.conversation_id !== 'string' || !/^[a-zA-Z0-9_.:-]{1,100}$/.test(value.conversation_id) ||
        typeof value.session_id !== 'string' || !Number.isSafeInteger(value.version) || value.version < 0 ||
        !['chat', 'needs_input', 'ready_for_search', 'ready_to_navigate', 'awaiting_browser', 'working', 'complete', 'paused', 'cancelled', 'error'].includes(value.status) ||
        typeof value.message !== 'string' || typeof value.speech_text !== 'string' ||
        !Array.isArray(value.products) || value.products.length > 20 ||
        !Array.isArray(value.work_ids) || value.work_ids.length > 20 ||
        !value.work_ids.every((id: unknown) => typeof id === 'string' && /^[a-zA-Z0-9_.:-]{1,100}$/.test(id))) {
      throw new ApiError('Rakhi hui shopping ki haalat pakki nahi hui. Nayi baat se shuru karo.', 502)
    }
    return value as RuntimeReply
  }

  async sendAiEvent(conversationId: string, event: RuntimeEvent): Promise<RuntimeReply> {
    return this.runtimeJson(this.runtimePath(conversationId, '/events'), 'POST', event)
  }

  async confirmAiAction(conversationId: string, confirmation: RuntimeConfirmation): Promise<RuntimeReply> {
    return this.runtimeJson(this.runtimePath(conversationId, '/confirmations'), 'POST', confirmation)
  }

  async getAiWork(conversationId: string): Promise<RuntimeWork[]> {
    return this.runtimeJson(this.runtimePath(conversationId, '/work'), 'GET')
  }

  async claimAiWork(conversationId: string, dispatchId: string, claim: {
    claim_id: string; expected_version: number; target: RuntimeTarget; origin: string
  }): Promise<ClaimedRuntimeWork> {
    return this.runtimeJson(this.runtimePath(conversationId, `/work/${encodeURIComponent(dispatchId)}/claim`), 'POST', claim)
  }

  async submitAiReceipt(conversationId: string, dispatchId: string, receipt: RuntimeReceipt): Promise<RuntimeReply> {
    return this.runtimeJson(this.runtimePath(conversationId, `/work/${encodeURIComponent(dispatchId)}/receipts`), 'POST', receipt)
  }

  async deleteAiConversation(conversationId: string): Promise<void> {
    const token = await this.bootstrapAuth()
    await this.authenticatedRequest(this.runtimePath(conversationId), { method: 'DELETE', token })
  }

  async sendAiAudio(conversationId: string, eventId: string, version: number, audio: Blob,
    context?: { target: RuntimeTarget; origin: string }): Promise<RuntimeReply> {
    if (audio.size === 0 || audio.size > 5_000_000) throw new ApiError('Awaaz ki file sahi nahi lagi.', 413)
    const type = audio.type.split(';')[0]
    if (!['audio/wav', 'audio/webm', 'audio/ogg', 'audio/mpeg'].includes(type)) {
      throw new ApiError('Is type ki awaaz nahi chalegi.', 415)
    }
    if (context && (!context.target.active || !context.target.window_focused)) {
      throw new ApiError('Awaaz ke liye page saamne khula hona chahiye.', 409)
    }
    const query = context ? '?' + new URLSearchParams({ tab_id: String(context.target.tab_id),
      document_id: context.target.document_id, origin: context.origin }) : ''
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest(this.runtimePath(conversationId, '/audio' + query), {
      method: 'POST', token, body: audio, contentType: type,
      headers: { 'X-Event-ID': eventId, 'X-Expected-Version': String(version) },
    })
    return await response.json() as RuntimeReply
  }

  async synthesizeAiSpeech(conversationId: string, version: number): Promise<{ audio: Blob; version: number }> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest(this.runtimePath(conversationId, '/speech'), {
      method: 'POST', token, body: JSON.stringify({ expected_version: version }),
    })
    if (response.headers.get('X-Conversation-Version') !== String(version)) {
      throw new ApiError('Awaaz wala jawab abhi ke jawab se nahi mil raha — dobara try karo.', 409)
    }
    return { audio: await response.blob(), version }
  }

  // ---- Brain route + orchestration workflows (routers/brain.py, routers/workflows.py) ----

  /**
   * POST /v1/brain/route — suna/samjha/route/kyun/plan, white-box ke saath.
   * Koi action execute nahi hota. brain_source/memory_used backend imaandaari
   * se deta hai; frontend use waisa hi dikhata hai.
   */
  async routeBrain(message: string, activeFlow?: BrainRouteName | null, history: string[] = []): Promise<BrainRouteResponse> {
    const text = message.trim()
    if (!text || text.length > 2000) throw new ApiError('Message khaali ya bahut lamba hai', 422)
    const value = await this.runtimeJson<BrainRouteResponse>('/v1/brain/route', 'POST', {
      message: text,
      ...(activeFlow ? { active_flow: activeFlow } : {}),
      ...(history.length ? { history: history.slice(-12).map((item) => item.replace(/\s+/g, ' ').trim().slice(0, 1000)).filter(Boolean) } : {}),
    })
    if (!value || typeof value !== 'object' ||
        typeof value.heard !== 'string' || typeof value.understood !== 'string' ||
        typeof value.route !== 'string' || typeof value.intent !== 'string' ||
        typeof value.brain_source !== 'string') {
      throw new ApiError('Brain ka jawab samajh nahi aaya. Dobara bolo.', 502)
    }
    // Naye fields (slots/actions/negated/correction/clarification) hamesha
    // bhare milte hain — purana backend na de to imaandaar defaults.
    return normalizeBrainRoute(value, {
      activeSkill: activeFlow === 'email' ? 'email'
        : activeFlow === 'doctor' ? 'health'
          : activeFlow === 'shopping' ? 'shopping' : null,
    })
  }

  private validateWorkflow(value: unknown): WorkflowRead {
    const workflow = value as WorkflowRead | null
    if (!workflow || typeof workflow !== 'object' ||
        typeof workflow.id !== 'string' || !workflow.id ||
        typeof workflow.status !== 'string' ||
        !Array.isArray(workflow.steps) || !Array.isArray(workflow.records)) {
      throw new ApiError('Workflow ki haalat samajh nahi aayi. Dobara try karo.', 502)
    }
    return { ...workflow, pending_actions: Array.isArray(workflow.pending_actions) ? workflow.pending_actions : [] }
  }

  /** POST /v1/workflows — brain route (skill/intent) se plan-workflow banao. */
  async createWorkflow(payload: WorkflowCreateRequest): Promise<WorkflowRead> {
    if (!payload.goal.trim() || payload.goal.length > 500 || !payload.intent || payload.intent.length > 60) {
      throw new ApiError('Workflow ka goal/intent sahi nahi hai', 422)
    }
    return this.validateWorkflow(await this.runtimeJson('/v1/workflows', 'POST', payload))
  }

  /** GET /v1/workflows — apne workflows, naya pehle. */
  async listWorkflows(limit = 20): Promise<WorkflowRead[]> {
    const value = await this.runtimeJson<unknown>(`/v1/workflows?limit=${Math.max(1, Math.min(100, Math.floor(limit) || 20))}`, 'GET')
    if (!Array.isArray(value)) throw new ApiError('Workflow list samajh nahi aayi.', 502)
    return value.map((row) => this.validateWorkflow(row))
  }

  /** GET /v1/workflows/{id} — steps, white-box records, pending commands. */
  async getWorkflow(workflowId: string): Promise<WorkflowRead> {
    return this.validateWorkflow(await this.runtimeJson(`/v1/workflows/${encodeURIComponent(workflowId)}`, 'GET'))
  }

  /**
   * PUT /v1/workflows/{id}/tool-context — frontend ke asal capture kiye
   * offers/product/reviews backend workflow context me rakho, taaki
   * market_search/compare/analyze asal data par chalein. Owner-scoped
   * hai: dusre user ke workflow par backend 404 deta hai.
   */
  async putToolContext(workflowId: string, payload: ToolContextPut): Promise<ToolContextRead> {
    const bounded: ToolContextPut = {
      ...payload,
      offers: payload.offers ? payload.offers.slice(0, 20) : payload.offers,
      reviews: payload.reviews ? payload.reviews.slice(0, 30) : payload.reviews,
    }
    const value = await this.runtimeJson<ToolContextRead>(
      `/v1/workflows/${encodeURIComponent(workflowId)}/tool-context`, 'PUT', bounded)
    if (!value || typeof value !== 'object' || typeof value.workflow_id !== 'string'
        || !Array.isArray(value.offers)) {
      throw new ApiError('Tool context ka jawab samajh nahi aaya.', 502)
    }
    return value
  }

  /** GET /v1/workflows/{id}/tool-context — apna capture context wapas padho. */
  async getToolContext(workflowId: string): Promise<ToolContextRead> {
    const value = await this.runtimeJson<ToolContextRead>(
      `/v1/workflows/${encodeURIComponent(workflowId)}/tool-context`, 'GET')
    if (!value || typeof value !== 'object' || typeof value.workflow_id !== 'string'
        || !Array.isArray(value.offers)) {
      throw new ApiError('Tool context ka jawab samajh nahi aaya.', 502)
    }
    return value
  }

  /** POST /v1/workflows/{id}/run — backend tools chalte hain, browser-action
   * tools pending-action command banate hain; khatarnak step gate par rukta hai. */
  async runWorkflow(workflowId: string): Promise<WorkflowRead> {
    return this.validateWorkflow(await this.runtimeJson(`/v1/workflows/${encodeURIComponent(workflowId)}/run`, 'POST'))
  }

  /** POST /v1/workflows/{id}/resume — checkpoint se aage, done steps dobara nahi. */
  async resumeWorkflow(workflowId: string): Promise<WorkflowRead> {
    return this.validateWorkflow(await this.runtimeJson(`/v1/workflows/${encodeURIComponent(workflowId)}/resume`, 'POST'))
  }

  /**
   * POST /v1/workflows/{id}/confirm {step_id, approved} — khatarnak step par
   * haan/na. Haan ke baad run/resume se step chalega; na par workflow
   * surakshit cancelled, action kabhi nahi hua.
   */
  async confirmWorkflowStep(workflowId: string, stepId: string, approved: boolean): Promise<WorkflowRead> {
    return this.validateWorkflow(await this.runtimeJson(
      `/v1/workflows/${encodeURIComponent(workflowId)}/confirm`, 'POST',
      { step_id: stepId, approved },
    ))
  }

  /** POST /v1/workflows/{id}/cancel — pending browser commands bhi band. */
  async cancelWorkflow(workflowId: string): Promise<WorkflowRead> {
    return this.validateWorkflow(await this.runtimeJson(`/v1/workflows/${encodeURIComponent(workflowId)}/cancel`, 'POST'))
  }

  /**
   * GET /v1/workflows/{id}/pending-actions?only_pending=true — frontend
   * executor ke commands. status=pending matlab browser action abhi hua
   * NAHI hai; karke report karna hai. Backend naya-pehle deta hai, isliye
   * yahan purana-pehle karke dete hain taaki chain (open -> scroll ->
   * capture) sahi kram me chale.
   */
  async listPendingActions(workflowId: string, onlyPending = true): Promise<PendingActionRead[]> {
    const value = await this.runtimeJson<unknown>(
      `/v1/workflows/${encodeURIComponent(workflowId)}/pending-actions?only_pending=${onlyPending ? 'true' : 'false'}`, 'GET')
    if (!Array.isArray(value)) throw new ApiError('Pending commands samajh nahi aaye.', 502)
    const rows = value.filter((row): row is PendingActionRead => {
      const action = row as PendingActionRead | null
      return !!action && typeof action === 'object' &&
        typeof action.id === 'string' && !!action.id &&
        typeof action.tool === 'string' && typeof action.status === 'string' &&
        typeof action.expires_at === 'string'
    })
    return rows.sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)))
  }

  /**
   * POST /v1/workflows/{id}/pending-actions/{action_id}/report — browser
   * action ka asal result. success=false imaandaar fail hai. Dobara report
   * ya expired command par backend 409 deta hai (ApiError statusCode 409).
   */
  async reportPendingAction(workflowId: string, actionId: string, report: PendingActionReport): Promise<PendingActionRead> {
    const value = await this.runtimeJson<PendingActionRead>(
      `/v1/workflows/${encodeURIComponent(workflowId)}/pending-actions/${encodeURIComponent(actionId)}/report`,
      'POST', report)
    if (!value || typeof value !== 'object' || typeof value.id !== 'string' || typeof value.status !== 'string') {
      throw new ApiError('Report ka jawab samajh nahi aaya.', 502)
    }
    return value
  }

  // ---- Feedback + knowledge (routers/feedback.py, listings knowledge) ----

  /**
   * POST /v1/feedback — jawab sahi/galat tha, galat par correction/reason
   * zaroor (frontend pehle hi rokta hai, backend bhi). Consent ka faisla
   * caller (App) karta hai: consent band ho to ye call hoti hi nahi.
   */
  async submitFeedback(payload: FeedbackCreate): Promise<FeedbackRead> {
    if (payload.verdict === 'incorrect' && !payload.correction?.trim() && !payload.reason?.trim()) {
      throw new ApiError('Galat feedback ke saath sahi jawab ya wajah zaroori hai — kuch bheja nahi gaya.', 422)
    }
    const value = await this.runtimeJson<FeedbackRead>('/v1/feedback', 'POST', {
      ...payload, route: normalizeFeedbackRoute(payload.route),
    })
    if (!value || typeof value !== 'object' || typeof value.id !== 'string' || !value.id
        || (value.verdict !== 'correct' && value.verdict !== 'incorrect')) {
      throw new ApiError('Feedback ka jawab samajh nahi aaya.', 502)
    }
    return value
  }

  /** GET /v1/feedback — apna diya feedback, naya pehle. */
  async listFeedback(limit = 20): Promise<FeedbackRead[]> {
    const bounded = Math.max(1, Math.min(100, Math.floor(limit) || 20))
    const value = await this.runtimeJson<unknown>(`/v1/feedback?limit=${bounded}`, 'GET')
    if (!Array.isArray(value)) throw new ApiError('Feedback list samajh nahi aayi.', 502)
    return value.filter((row): row is FeedbackRead => {
      const item = row as FeedbackRead | null
      return !!item && typeof item === 'object' && typeof item.id === 'string' && !!item.id
        && (item.verdict === 'correct' || item.verdict === 'incorrect')
    })
  }

  /**
   * GET /v1/listings/knowledge/search?q=&limit= — apne capture kiye data
   * me grounded khoj. Jawab KnowledgeAnswer shape me hai: found/answer/
   * hits source ke saath, retrieval_mode imaandaar label ke liye.
   */
  async searchKnowledge(query: string, limit = 5): Promise<KnowledgeAnswer> {
    const text = query.trim()
    if (!text || text.length > 500) throw new ApiError('Khoj ke liye kuch likho, bahut lamba bhi nahi.', 422)
    const bounded = Math.max(1, Math.min(20, Math.floor(limit) || 5))
    const value = await this.runtimeJson<KnowledgeAnswer>(
      `/v1/listings/knowledge/search?q=${encodeURIComponent(text)}&limit=${bounded}`, 'GET')
    if (!value || typeof value !== 'object' || typeof value.found !== 'boolean'
        || typeof value.answer !== 'string' || !Array.isArray(value.hits)
        || (value.retrieval_mode !== 'semantic_hybrid' && value.retrieval_mode !== 'lexical_fallback')) {
      throw new ApiError('Knowledge khoj ka jawab samajh nahi aaya.', 502)
    }
    return value
  }

  // ---- Privacy + memory (routers/privacy.py, routers/memory.py) ----
  //
  // Zaroori niyam: in methods me bootstrapAuth() BILKUL nahi bulta.
  // Naya anonymous account banakar galat (khaali) account ka data
  // export/delete/consent badalna khatarnak hai. eraseShoppingData()
  // wala pattern: sirf maujooda token, na ho to AuthError aur request
  // bheji hi nahi jati.

  private async existingTokenOrThrow(): Promise<string> {
    const token = await this.tokenProvider.get()
    if (!token || !token.trim()) {
      throw new AuthError('Koi account juda nahi hai. Rakha hua data bilkul nahi badla hai.')
    }
    return token.trim()
  }

  private async privacyJson<T>(path: string, method: string, body?: unknown): Promise<T> {
    const token = await this.existingTokenOrThrow()
    const response = await this.authenticatedRequest(path, {
      method, token, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return await response.json() as T
  }

  private async privacyNoContent(path: string, method: string): Promise<void> {
    const token = await this.existingTokenOrThrow()
    await this.authenticatedRequest(path, { method, token })
  }

  /**
   * GET /v1/privacy/export?limit= — apna data JSON attachment me.
   * Download browser/UI karega; yahan filename + Blob + text + parse
   * kiya data (truncated flags samet) wapas milta hai. limit backend
   * cap 1..1000 ke andar rakha jata hai (default 500).
   */
  async exportOwnData(limit = 500): Promise<OwnDataExport> {
    const bounded = Math.max(1, Math.min(1000, Math.floor(limit) || 500))
    const token = await this.existingTokenOrThrow()
    const response = await this.authenticatedRequest(
      `/v1/privacy/export?limit=${bounded}`, { method: 'GET', token })
    const text = await response.text()
    let data: PrivacyExportData
    try {
      data = JSON.parse(text) as PrivacyExportData
    } catch {
      throw new ApiError('Export ki file samajh nahi aayi. Dobara try karo.', 502)
    }
    if (!data || typeof data !== 'object' ||
        typeof data.export_format_version !== 'number' ||
        !data.sections || typeof data.sections !== 'object' ||
        !Array.isArray(data.truncated_sections)) {
      throw new ApiError('Export ki file samajh nahi aayi. Dobara try karo.', 502)
    }
    const contentType = response.headers.get('Content-Type') || 'application/json'
    return {
      filename: exportFilenameFromContentDisposition(
        response.headers.get('Content-Disposition')),
      contentType,
      blob: new Blob([text], { type: contentType }),
      text,
      data,
      truncatedSections: data.truncated_sections,
      hasTruncatedSections: data.truncated_sections.length > 0,
    }
  }

  /** GET /v1/privacy/consent-events — kab kis cheez ki izaazat di/hatayi. */
  async listConsentEvents(query: ConsentEventsQuery = {}): Promise<ConsentEventPage> {
    const params = new URLSearchParams({
      limit: String(Math.max(1, Math.min(200, Math.floor(query.limit ?? 50) || 50))),
      offset: String(Math.max(0, Math.min(100_000, Math.floor(query.offset ?? 0) || 0))),
    })
    if (query.consentType) params.set('consent_type', query.consentType)
    const value = await this.privacyJson<ConsentEventPage>(
      `/v1/privacy/consent-events?${params}`, 'GET')
    if (!value || typeof value !== 'object' || !Array.isArray(value.items) ||
        typeof value.total !== 'number' || typeof value.has_more !== 'boolean') {
      throw new ApiError('Izaazat ka record samajh nahi aaya.', 502)
    }
    return value
  }

  /**
   * DELETE /v1/privacy/account — poora Vaani account mitao.
   * confirmation exact "DELETE_MY_ACCOUNT" na ho to request bheje
   * bina hi 422 ApiError (backend bhi wahi karta hai). Safal delete
   * ke baad token vault saaf ho jata hai — account hi nahi raha.
   * Bahari identity provider ka account isse nahi mit ta; jawab ka
   * notice/flag ye saaf kehta hai.
   */
  async deleteAccount(confirmation: string): Promise<AccountDeletionRead> {
    if (confirmation !== ACCOUNT_DELETE_CONFIRMATION) {
      throw new ApiError(
        `Account mitane ke liye exact "${ACCOUNT_DELETE_CONFIRMATION}" likhna zaroori hai. Kuch nahi mita.`,
        422)
    }
    const result = await this.privacyJson<AccountDeletionRead>(
      '/v1/privacy/account', 'DELETE', { confirmation })
    await this.tokenProvider.clear()
    return result
  }

  /** GET /v1/memory/consent — yaad ki izaazat ki haal (default OFF). */
  async getMemoryConsent(): Promise<MemoryConsentRead> {
    return this.privacyJson('/v1/memory/consent', 'GET')
  }

  /**
   * POST /v1/memory/consent — izaazat do ya wapas lo. Band karte
   * waqt delete_existing true ho to purani yaadein bhi mit jayengi
   * (ginti jawab ke deleted_memories me).
   */
  async setMemoryConsent(payload: MemoryConsentUpdate): Promise<MemoryConsentRead> {
    return this.privacyJson('/v1/memory/consent', 'POST', {
      memory_enabled: payload.memory_enabled === true,
      delete_existing: payload.delete_existing === true,
    })
  }

  /** GET /v1/memory — apni saari yaadein (kind se chhant sakte ho). */
  async listMemories(kind?: MemoryKind): Promise<MemoryRead[]> {
    const path = kind ? `/v1/memory?kind=${encodeURIComponent(kind)}` : '/v1/memory'
    const value = await this.privacyJson<unknown>(path, 'GET')
    if (!Array.isArray(value)) throw new ApiError('Yaadon ki list samajh nahi aayi.', 502)
    return value as MemoryRead[]
  }

  /** PATCH /v1/memory/{id} — key/value/expiry badlo. */
  async updateMemory(memoryId: string, patch: MemoryUpdate): Promise<MemoryRead> {
    if (!memoryId || !memoryId.trim()) throw new ApiError('Yaad ki id khaali hai.', 422)
    if (patch.value !== undefined && !patch.value.trim()) {
      throw new ApiError('Yaad ki value khaali nahi ho sakti.', 422)
    }
    if (patch.ttl_days !== undefined &&
        (!Number.isInteger(patch.ttl_days) || patch.ttl_days < 1 || patch.ttl_days > 3650)) {
      throw new ApiError('ttl_days 1 se 3650 ke beech hona chahiye.', 422)
    }
    return this.privacyJson(
      `/v1/memory/${encodeURIComponent(memoryId.trim())}`, 'PATCH', patch)
  }

  /** DELETE /v1/memory/{id} — ek yaad mitao (204). */
  async deleteMemory(memoryId: string): Promise<void> {
    if (!memoryId || !memoryId.trim()) throw new ApiError('Yaad ki id khaali hai.', 422)
    await this.privacyNoContent(
      `/v1/memory/${encodeURIComponent(memoryId.trim())}`, 'DELETE')
  }

  /** DELETE /v1/memory — apni saari yaadein mitao (204). */
  async deleteAllMemories(): Promise<void> {
    await this.privacyNoContent('/v1/memory', 'DELETE')
  }

  /**
   * GET /v1/memory/greeting — dusri baar pehchan wala salaam, sirf
   * asal rakhi yaad se. Consent band ho to backend aam greeting deta
   * hai. Maujooda token hi chalega (bootstrapAuth nahi): naya khaali
   * account banakar pehchan ka jhootha daava kabhi nahi.
   */
  async getMemoryGreeting(): Promise<MemoryGreetingRead> {
    const value = await this.privacyJson<unknown>('/v1/memory/greeting', 'GET')
    if (!value || typeof value !== 'object'
        || typeof (value as MemoryGreetingRead).recognized !== 'boolean'
        || typeof (value as MemoryGreetingRead).memory_enabled !== 'boolean'
        || typeof (value as MemoryGreetingRead).greeting !== 'string'
        || !(value as MemoryGreetingRead).greeting.trim()) {
      throw new ApiError('Greeting ka jawab samajh nahi aaya.', 502)
    }
    const greeting = value as MemoryGreetingRead
    return {
      ...greeting,
      based_on: Array.isArray(greeting.based_on)
        ? greeting.based_on.filter((item) => typeof item === 'string')
        : [],
    }
  }

  // ---- Parity: site permission (A4) + shortcut (A7) + schedule (A6) ----
  //
  // Privacy wala hi niyam: sirf maujooda token (privacyJson ->
  // existingTokenOrThrow), bootstrapAuth BILKUL nahi. Naya anonymous
  // account banakar uspar setting/shortcut save karna jhootha save
  // hota — token na ho to AuthError aur request bheji hi nahi jati.
  // Delete/cancel par confirmed asal true na ho to request se pehle
  // hi ruk jata hai; backend bhi wahi gate rakhta hai.

  private parityId(id: string, label: string): string {
    const clean = (id || '').trim()
    if (!/^[A-Za-z0-9-]{1,64}$/.test(clean)) {
      throw new ApiError(`${label} ki pehchan sahi nahi hai. Kuch badla nahi hai.`, 422)
    }
    return clean
  }

  private parityText(value: string, label: string, max: number): string {
    const clean = (value || '').trim().replace(/\s+/g, ' ')
    if (!clean || clean.length > max) {
      throw new ApiError(`${label} likho (zyada se zyada ${max} akshar). Kuch save nahi hua.`, 422)
    }
    return clean
  }

  private paritySkillIntent(skill: ParitySkill, intent: string): void {
    if (!PARITY_SKILLS.includes(skill)) {
      throw new ApiError('Kaam ki kism sahi nahi hai. Kuch save nahi hua.', 422)
    }
    this.parityText(intent, 'Kaam ka irada', 60)
  }

  /** GET /v1/site-permissions — server par save site niyam. */
  async listSitePermissions(): Promise<SitePermissionRead[]> {
    const value = await this.privacyJson<unknown>('/v1/site-permissions', 'GET')
    const rows = normalizeSitePermissionList(value)
    if (!rows) throw new ApiError('Site niyamo ki list samajh nahi aayi.', 502)
    return rows
  }

  /** PUT /v1/site-permissions {host, permission, note} — niyam rakho/badlo. */
  async setSitePermission(
    host: string, permission: SitePermissionMode, note?: string | null,
  ): Promise<SitePermissionRead> {
    const cleanHost = normalizeSiteHost(host || '')
    if (!cleanHost) {
      throw new ApiError('Site ka pata sahi nahi laga. Sirf site ka naam likho, jaise amazon.in — password wala link kabhi mat dalo.', 422)
    }
    if (!['allow', 'block', 'confirm'].includes(permission)) {
      throw new ApiError('Site ka niyam sahi nahi hai. Kuch save nahi hua.', 422)
    }
    const cleanNote = note?.trim() ? note.trim().slice(0, 500) : null
    const value = await this.privacyJson<unknown>('/v1/site-permissions', 'PUT', {
      host: cleanHost, permission, note: cleanNote,
    })
    const row = normalizeSitePermission(value)
    if (!row) throw new ApiError('Site niyam ka jawab samajh nahi aaya. Save pakka nahi hai.', 502)
    return row
  }

  /** POST /v1/site-permissions/check — is site par ja sakti hoon? Wajah samet. */
  async checkSitePermission(url: string, action = 'read'): Promise<SiteCheckRead> {
    const host = normalizeSiteHost(url || '')
    if (!host) {
      throw new ApiError('Site ka pata sahi nahi laga, check nahi hua.', 422)
    }
    const value = await this.privacyJson<unknown>('/v1/site-permissions/check', 'POST', {
      url: `https://${host}/`, action: this.parityText(action, 'Kaam', 60),
    })
    const check = normalizeSiteCheck(value)
    if (!check) throw new ApiError('Site check ka jawab samajh nahi aaya.', 502)
    return check
  }

  /** POST /v1/site-permissions/{id}/delete — sirf pakki haan par. */
  async deleteSitePermission(id: string, confirmed: boolean): Promise<void> {
    const cleanId = this.parityId(id, 'Site niyam')
    if (confirmed !== true) {
      throw new ApiError('Pehle pakki haan do — bina haan ke niyam nahi hatega.', 422)
    }
    await this.privacyJson(`/v1/site-permissions/${encodeURIComponent(cleanId)}/delete`,
      'POST', { confirmed: true })
  }

  /** GET /v1/shortcuts — save kiye hue kaam. */
  async listShortcuts(): Promise<ShortcutRead[]> {
    // Panel khulte hi ye list maangta hai, token banne se pehle.
    // privacyJson maujooda token na ho to turant fail kar deta tha,
    // isliye panel hamesha "Backend se baat nahi hui" dikhata tha
    // jabki server theek tha (live saboot: bina token 401, token
    // ke saath 200). List ke liye aam anonymous pehchan banao —
    // ye privacy export/delete nahi hai.
    const value = await this.runtimeJson<unknown>('/v1/shortcuts', 'GET')
    const rows = normalizeShortcutList(value)
    if (!rows) throw new ApiError('Save kiye kaamo ki list samajh nahi aayi.', 502)
    return rows
  }

  /** POST /v1/shortcuts — ek bol par dobara chalne wala kaam save karo. */
  async createShortcut(payload: ShortcutCreate): Promise<ShortcutRead> {
    this.paritySkillIntent(payload.skill, payload.intent)
    const value = await this.privacyJson<unknown>('/v1/shortcuts', 'POST', {
      name: this.parityText(payload.name, 'Kaam ka naam', 120),
      trigger_phrase: this.parityText(payload.trigger_phrase, 'Bolne wali line', 200),
      goal: this.parityText(payload.goal, 'Kaam', 500),
      skill: payload.skill,
      intent: payload.intent.trim(),
    })
    const row = normalizeShortcut(value)
    if (!row) throw new ApiError('Save kiye kaam ka jawab samajh nahi aaya. Save pakka nahi hai.', 502)
    return row
  }

  /**
   * POST /v1/shortcuts/{id}/run — save kaam dobara chalao. Khatarnak
   * kadam ho to backend workflow ko pakki haan par rokega; purani
   * haan kabhi dobara istemal nahi hoti.
   */
  async runShortcut(id: string): Promise<ShortcutRunRead> {
    const cleanId = this.parityId(id, 'Save kiya kaam')
    const value = await this.privacyJson<unknown>(
      `/v1/shortcuts/${encodeURIComponent(cleanId)}/run`, 'POST')
    const run = normalizeShortcutRun(value)
    if (!run) throw new ApiError('Kaam chalane ka jawab samajh nahi aaya.', 502)
    return run
  }

  /**
   * POST /v1/shortcuts/run-by-phrase — boli hui line se seedha
   * backend par shortcut chalao. Pehle UI sirf apni list me match
   * karke id se chalata tha; list taaza na ho to bol gum ho jati
   * thi. Ab phrase backend resolve karta hai; na mile to imaandaar
   * galti wapas aati hai, nakli chalana kabhi nahi.
   */
  async runShortcutByPhrase(phrase: string): Promise<ShortcutRunRead> {
    const clean = this.parityText(phrase, 'Bolne wali line', 500)
    const value = await this.privacyJson<unknown>(
      '/v1/shortcuts/run-by-phrase', 'POST', { phrase: clean })
    const run = normalizeShortcutRun(value)
    if (!run) throw new ApiError('Kaam chalane ka jawab samajh nahi aaya.', 502)
    return run
  }

  /** POST /v1/shortcuts/{id}/delete — sirf pakki haan par. */
  async deleteShortcut(id: string, confirmed: boolean): Promise<void> {
    const cleanId = this.parityId(id, 'Save kiya kaam')
    if (confirmed !== true) {
      throw new ApiError('Pehle pakki haan do — bina haan ke save kiya kaam nahi hatega.', 422)
    }
    await this.privacyJson(`/v1/shortcuts/${encodeURIComponent(cleanId)}/delete`,
      'POST', { confirmed: true })
  }

  /** GET /v1/scheduled-tasks — samay par chalne wale kaam. */
  async listScheduledTasks(): Promise<ScheduledTaskRead[]> {
    const value = await this.runtimeJson<unknown>('/v1/scheduled-tasks', 'GET')
    const rows = normalizeScheduledTaskList(value)
    if (!rows) throw new ApiError('Samay wale kaamo ki list samajh nahi aayi.', 502)
    return rows
  }

  /** POST /v1/scheduled-tasks — kaam samay par rakho (Bharat ki ghadi). */
  async createScheduledTask(payload: ScheduledTaskCreate): Promise<ScheduledTaskRead> {
    this.paritySkillIntent(payload.skill, payload.intent)
    const runAt = new Date(payload.run_at || '')
    if (!payload.run_at || Number.isNaN(runAt.getTime())
        || !/(Z|[+-]\d{2}:?\d{2})$/.test(payload.run_at.trim())) {
      throw new ApiError('Samay pakka nahi hai — tareekh aur ghadi dono chuno. Kuch save nahi hua.', 422)
    }
    if (runAt.getTime() <= Date.now()) {
      throw new ApiError('Ye samay beet chuka hai. Aane wala samay chuno — kuch save nahi hua.', 422)
    }
    const recurrence: ScheduleRecurrence = payload.recurrence
    if (!['none', 'daily', 'weekly'].includes(recurrence)) {
      throw new ApiError('Kitni baar chalega, ye sahi nahi hai. Kuch save nahi hua.', 422)
    }
    const value = await this.privacyJson<unknown>('/v1/scheduled-tasks', 'POST', {
      title: this.parityText(payload.title, 'Kaam ka naam', 200),
      run_at: runAt.toISOString(),
      recurrence,
      timezone_name: 'Asia/Kolkata',
      goal: this.parityText(payload.goal, 'Kaam', 500),
      skill: payload.skill,
      intent: payload.intent.trim(),
    })
    const row = normalizeScheduledTask(value)
    if (!row) throw new ApiError('Samay wale kaam ka jawab samajh nahi aaya. Save pakka nahi hai.', 502)
    return row
  }

  /** PATCH /v1/scheduled-tasks/{id} — roko (paused) ya phir chalu karo. */
  async setScheduledTaskStatus(
    id: string, status: 'active' | 'paused',
  ): Promise<ScheduledTaskRead> {
    const cleanId = this.parityId(id, 'Samay wala kaam')
    const value = await this.privacyJson<unknown>(
      `/v1/scheduled-tasks/${encodeURIComponent(cleanId)}`, 'PATCH', { status })
    const row = normalizeScheduledTask(value)
    if (!row) throw new ApiError('Samay wale kaam ka jawab samajh nahi aaya.', 502)
    return row
  }

  /** POST /v1/scheduled-tasks/{id}/cancel — sirf pakki haan par. */
  async cancelScheduledTask(id: string, confirmed: boolean): Promise<ScheduledTaskRead> {
    const cleanId = this.parityId(id, 'Samay wala kaam')
    if (confirmed !== true) {
      throw new ApiError('Pehle pakki haan do — bina haan ke samay wala kaam band nahi hoga.', 422)
    }
    const value = await this.privacyJson<unknown>(
      `/v1/scheduled-tasks/${encodeURIComponent(cleanId)}/cancel`,
      'POST', { confirmed: true })
    const row = normalizeScheduledTask(value)
    if (!row) throw new ApiError('Band karne ka jawab samajh nahi aaya.', 502)
    return row
  }

  // ---- Notifications + price alerts ----
  //
  // Due reminder/bill aur daam girne ki khabar backend par banti
  // thi par UI kahin maangta hi nahi tha — khabar screen tak
  // pahunchti hi nahi thi. Ab panel pending notifications aur
  // alerts dono laata hai. Privacy wala niyam: sirf maujooda
  // token, naya anonymous account kabhi nahi.

  /** GET /v1/notifications?status=pending — due khabar. */
  async listNotifications(
    status: 'pending' | 'delivered' | 'dismissed' = 'pending',
  ): Promise<NotificationRead[]> {
    if (!['pending', 'delivered', 'dismissed'].includes(status)) {
      throw new ApiError('Khabar ki kism sahi nahi hai.', 422)
    }
    const rows = normalizeNotificationList(
      await this.privacyJson(`/v1/notifications?status=${status}`, 'GET'))
    if (!rows) throw new ApiError('Khabar ki list samajh nahi aayi — nakli list nahi dikhayi hai.', 502)
    return rows
  }

  /** POST /v1/notifications/{id}/ack — dekh liya, pending se hatao. */
  async ackNotification(id: string): Promise<NotificationRead> {
    const cleanId = this.parityId(id, 'Khabar')
    const row = normalizeNotification(await this.privacyJson(
      `/v1/notifications/${encodeURIComponent(cleanId)}/ack`, 'POST'))
    if (!row) throw new ApiError('Khabar band karne ka jawab samajh nahi aaya.', 502)
    return row
  }

  /** GET /v1/alerts — daam wale alert, triggered samet. */
  async listPriceAlerts(
    status?: 'active' | 'triggered' | 'cancelled',
  ): Promise<PriceAlertRow[]> {
    if (status && !['active', 'triggered', 'cancelled'].includes(status)) {
      throw new ApiError('Alert ki kism sahi nahi hai.', 422)
    }
    const path = status ? `/v1/alerts?status=${status}` : '/v1/alerts'
    const rows = normalizePriceAlertList(await this.privacyJson(path, 'GET'))
    if (!rows) throw new ApiError('Daam alert ki list samajh nahi aayi — nakli list nahi dikhayi hai.', 502)
    return rows
  }

  // ---- Integrations: email bhejna + appointment booking ----
  //
  // Backend gate pakka hai: pehle draft/request, phir confirm-intent ka
  // summary + confirm_token, tabhi send/book. Bina token ke backend 409
  // CONFIRMATION_REQUIRED deta hai; cap par 429. sent/booked backend
  // khud bole tabhi sach hai — not_configured par kuch bheja/book nahi
  // hua hota. Idempotency key caller (flow) sthir rakhta hai taaki
  // dobara click/retry par duplicate na jaye.

  private async integrationJson<T>(path: string, body?: unknown): Promise<T> {
    const token = await this.bootstrapAuth()
    const response = await this.authenticatedRequest(path, {
      method: 'POST', token, ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return await response.json() as T
  }

  /** POST /v1/email-drafts — backend par draft banao (abhi bheja nahi). */
  async createEmailDraft(payload: EmailDraftCreate): Promise<EmailDraftRead> {
    if (!payload.recipient_email?.trim() || !payload.subject?.trim() || !payload.body_text?.trim()) {
      throw new ApiError('Email ke liye recipient, subject aur body teeno chahiye.', 422)
    }
    const value = await this.integrationJson<EmailDraftRead>('/v1/email-drafts', {
      recipient_email: payload.recipient_email.trim(),
      subject: payload.subject.trim(),
      body_text: payload.body_text,
    })
    if (!value || typeof value.id !== 'string' || !value.id) {
      throw new ApiError('Draft ka jawab samajh nahi aaya. Email bheja nahi gaya.', 502)
    }
    return value
  }

  /** POST /v1/email-drafts/{id}/confirm-intent — summary + confirm token. */
  async emailConfirmIntent(draftId: string, sender: EmailSenderConfirmation): Promise<EmailConfirmIntent> {
    if (!draftId?.trim()) throw new ApiError('Draft ki id khaali hai.', 422)
    if (!sender?.sender_provider || !sender?.sender_from_address?.trim()) throw new ApiError('Bhejne se pehle confirm karo: Gmail se karna hai ya Outlook se, aur kaun si email id se bhejna hai.', 409, undefined, 'SENDER_CONFIRMATION_REQUIRED')
    const value = await this.integrationJson<EmailConfirmIntent>(
      `/v1/email-drafts/${encodeURIComponent(draftId.trim())}/confirm-intent`, sender)
    if (!value || typeof value.confirm_token !== 'string' || !value.confirm_token
        || typeof value.summary !== 'string') {
      throw new ApiError('Confirm summary samajh nahi aaya. Email bheja nahi gaya.', 502)
    }
    return value
  }

  /**
   * POST /v1/email-drafts/{id}/send — sirf confirm token + sthir
   * idempotency key ke saath. Result ka sent/status hi sach hai.
   */
  async sendEmail(draftId: string, confirmToken: string, idempotencyKey: string, sender: EmailSenderConfirmation): Promise<EmailSendResult> {
    if (!draftId?.trim() || !confirmToken?.trim() || !idempotencyKey?.trim() || !sender?.sender_provider || !sender?.sender_from_address?.trim()) {
      throw new ApiError(
        'Pehle confirm karna zaroori hai — bina aapke confirm kiye email nahi bheja jayega.',
        409, undefined, 'CONFIRMATION_REQUIRED')
    }
    const value = await this.integrationJson<EmailSendResult>(
      `/v1/email-drafts/${encodeURIComponent(draftId.trim())}/send`,
      { confirm_token: confirmToken, idempotency_key: idempotencyKey, ...sender })
    if (!value || typeof value.sent !== 'boolean' || typeof value.status !== 'string') {
      throw new ApiError('Bhejne ka jawab samajh nahi aaya — gaya ya nahi, pakka nahi hai.', 502)
    }
    return value
  }

  /** POST /v1/appointment-requests — backend par request banao (book nahi). */
  async createAppointmentRequest(payload: AppointmentRequestCreate): Promise<AppointmentRequestRead> {
    if (!payload.provider_name?.trim()) {
      throw new ApiError('Appointment ke liye doctor/hospital ka naam chahiye.', 422)
    }
    const body: Record<string, string> = { provider_name: payload.provider_name.trim() }
    for (const key of ['reason', 'preferred_start', 'preferred_end', 'contact_phone', 'clinic_phone', 'notes'] as const) {
      const raw = payload[key]
      if (typeof raw === 'string' && raw.trim()) body[key] = raw.trim()
    }
    const value = await this.integrationJson<AppointmentRequestRead>('/v1/appointment-requests', body)
    if (!value || typeof value.id !== 'string' || !value.id) {
      throw new ApiError('Appointment request ka jawab samajh nahi aaya. Book nahi hua hai.', 502)
    }
    return value
  }

  /** POST /v1/appointment-requests/{id}/confirm-intent — summary + token. */
  async appointmentConfirmIntent(requestId: string): Promise<AppointmentConfirmIntent> {
    if (!requestId?.trim()) throw new ApiError('Appointment request ki id khaali hai.', 422)
    const value = await this.integrationJson<AppointmentConfirmIntent>(
      `/v1/appointment-requests/${encodeURIComponent(requestId.trim())}/confirm-intent`)
    if (!value || typeof value.confirm_token !== 'string' || !value.confirm_token
        || typeof value.summary !== 'string') {
      throw new ApiError('Confirm summary samajh nahi aaya. Appointment book nahi hui hai.', 502)
    }
    return value
  }

  /**
   * POST /v1/appointment-requests/{id}/book — sirf confirm token + sthir
   * idempotency key ke saath. confirmation_id backend de tabhi sach hai.
   */
  async bookAppointment(requestId: string, confirmToken: string, idempotencyKey: string): Promise<AppointmentBookResult> {
    if (!requestId?.trim() || !confirmToken?.trim() || !idempotencyKey?.trim()) {
      throw new ApiError(
        'Pehle confirm karna zaroori hai — bina aapke confirm kiye appointment book nahi hogi.',
        409, undefined, 'CONFIRMATION_REQUIRED')
    }
    const value = await this.integrationJson<AppointmentBookResult>(
      `/v1/appointment-requests/${encodeURIComponent(requestId.trim())}/book`,
      { confirm_token: confirmToken, idempotency_key: idempotencyKey })
    if (!value || typeof value.booked !== 'boolean' || typeof value.status !== 'string') {
      throw new ApiError('Booking ka jawab samajh nahi aaya — book hua ya nahi, pakka nahi hai.', 502)
    }
    return value
  }

  // ---- Vaani ki khaas madad: review bharosa, daam rakshak, form saathi ----
  //
  // Privacy wala niyam yahan bhi pakka hai: bootstrapAuth() BILKUL nahi
  // bulta. Naya anonymous account chupke se banakar form ki PII ya alert
  // galat (khaali) account par daalna khatarnak hai. Sirf maujooda token;
  // na ho to Hinglish AuthError aur request bheji hi nahi jati.
  // Backend na jude to NetworkError — nakli result kabhi nahi banta.

  private async uniqueJson<T>(path: string, method: string, body?: unknown): Promise<T> {
    const token = await this.tokenProvider.get()
    if (!token || !token.trim()) {
      throw new AuthError(
        'Pehle Vaani se judna hoga — naya account chupke se nahi banaya hai, isliye ye kaam abhi nahi hua.')
    }
    const response = await this.authenticatedRequest(path, {
      method, token: token.trim(),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return await response.json() as T
  }

  private boundedListingId(listingId: string): string {
    const id = listingId?.trim() || ''
    if (!id || id.length > 200 || /\s/.test(id)) {
      throw new ApiError('Listing ki id sahi nahi lagi. Id check karke dobara try karo — kuch bheja nahi gaya.', 422)
    }
    return id
  }

  /** POST /v1/unique/review-trust — sanket saboot ke saath, ilzaam nahi. */
  async reviewTrust(reviews: ReviewTrustInput[]): Promise<ReviewTrustResult> {
    const problem = validateReviews(reviews)
    if (problem) throw new ApiError(problem, 422)
    const payload = {
      reviews: reviews.map((review) => ({
        rating: review.rating,
        text: review.text.trim(),
        // Backend CapturedReviewInput ke asal naam — verified/date
        // bhejne par extra=forbid se 422 aata tha.
        ...(review.verifiedPurchase !== undefined
          ? { verified_purchase: review.verifiedPurchase === true } : {}),
        ...(review.reviewedAt ? { reviewed_at: review.reviewedAt } : {}),
      })),
    }
    const result = normalizeReviewTrust(
      await this.uniqueJson('/v1/unique/review-trust', 'POST', payload))
    if (!result) {
      throw new ApiError('Review jaanch ka jawab samajh nahi aaya — nakli result nahi dikhaya hai. Dobara try karo.', 502)
    }
    return result
  }

  /** POST /v1/unique/grocery-plan — recipe samagri list. Keemat
   *  yahan nahi aati; cart sirf confirmation gate tak prastaav hai. */
  async groceryPlan(input: {
    dish: string; servings: number; haveAtHome?: string[]; excluded?: string[]; cartRequested?: boolean
  }): Promise<GroceryPlan> {
    if (!/^[a-z][a-z0-9_]{0,59}$/.test(input.dish || '')
      || !Number.isInteger(input.servings) || input.servings < 1 || input.servings > 50) {
      throw new ApiError('Dish aur logo ki sankhya sahi batao — kuch bheja nahi gaya.', 422)
    }
    const result = normalizeGroceryPlan(await this.uniqueJson('/v1/unique/grocery-plan', 'POST', {
      dish: input.dish, servings: input.servings,
      have_at_home: (input.haveAtHome || []).slice(0, 40),
      excluded: (input.excluded || []).slice(0, 40),
      cart_requested: input.cartRequested === true,
    }))
    if (!result) throw new ApiError('Grocery list ka jawab samajh nahi aaya — nakli list nahi dikhayi hai.', 502)
    return result
  }

  /** Buyer pasand server par save (feedback record; route backend
   *  enum wala 'general', pehchan correction ke prefix se — dekho
   *  buyerGuide.ts).
   *  Save fail ho to caller imaandaar note dikhayega. */
  async saveBuyerFeedback(title: string, kind: 'not_interested' | 'more_like_this'): Promise<void> {
    await this.submitFeedback({
      verdict: 'correct', route: BUYER_FEEDBACK_ROUTE,
      user_message: 'Buyer guide pasand',
      assistant_response: title.trim().slice(0, 500),
      correction: buyerFeedbackCorrection(title, kind),
    })
  }

  async loadBuyerFeedback(): Promise<BuyerGuideFeedback> {
    return buyerFeedbackFromRecords(await this.listFeedback(100))
  }

  /**
   * POST /v1/buyer-guide — asli server guide (auth Bearer).
   * Need + page saboot wale offers + pasand jati hai; top picks,
   * trade-off, imaandaar note aur screened_out wapas aata hai.
   * Pehchan ka raasta buyer feedback wala hi hai (runtimeJson ->
   * bootstrapAuth; anonymous band ho to AuthError). Server na mile
   * ya jawab samajh na aaye to error — caller label ke saath local
   * fallback dikhayega, nakli server guide kabhi nahi banegi.
   */
  async fetchBuyerGuide(
    need: BuyerGuideNeed,
    offers: BuyerGuideOffer[],
    feedback: BuyerGuideFeedback = { notInterested: [], moreLikeThis: [] },
    skippedWithoutEvidence = 0,
  ): Promise<BuyerGuide> {
    const payload = buyerGuideRequestPayload(need, offers, feedback)
    const guide = normalizeServerBuyerGuide(
      await this.runtimeJson<unknown>('/v1/buyer-guide', 'POST', payload),
      offers,
      skippedWithoutEvidence,
    )
    if (!guide) {
      throw new ApiError('Buyer guide ka jawab samajh nahi aaya — nakli guide nahi dikhayi hai. Dobara try karo.', 502)
    }
    return guide
  }

  /**
   * POST /v1/unique/coupon-analysis — asal bachat hisaab saboot ke
   * saath. Ye sirf hisaab hai: coupon apply, kharidna ya payment
   * yahan kabhi nahi hota; apply prastaav confirmation gate tak hi hai.
   */
  async couponAnalysis(
    cartAmount: number, coupons: CouponInput[],
  ): Promise<CouponAnalysisResult> {
    const problem = validateCouponRequest(cartAmount, coupons)
    if (problem) throw new ApiError(problem, 422)
    const payload = {
      cart_amount: String(Math.round(cartAmount * 100) / 100),
      coupons: coupons.map((coupon) => ({
        ...(coupon.code?.trim() ? { code: coupon.code.trim() } : {}),
        ...(coupon.title?.trim() ? { title: coupon.title.trim().slice(0, 300) } : {}),
        discount_type: coupon.discountType,
        value: String(coupon.value),
        value_is_percent: coupon.valueIsPercent === true,
        ...(coupon.minOrderAmount !== undefined
          ? { min_order_amount: String(coupon.minOrderAmount) } : {}),
        ...(coupon.maxDiscountCap !== undefined
          ? { max_discount_cap: String(coupon.maxDiscountCap) } : {}),
        ...(coupon.expiryDate ? { expiry_date: coupon.expiryDate.slice(0, 40) } : {}),
        ...(coupon.expiryText ? { expiry_text: coupon.expiryText.slice(0, 200) } : {}),
        ...(coupon.termsText ? { terms_text: coupon.termsText.slice(0, 1000) } : {}),
        ...(coupon.bankCardCondition
          ? { bank_card_condition: coupon.bankCardCondition.slice(0, 300) } : {}),
        ...(coupon.source ? { source: coupon.source.slice(0, 200) } : {}),
        ...(coupon.claimedSaving !== undefined
          ? { claimed_saving: String(coupon.claimedSaving) } : {}),
      })),
    }
    const result = normalizeCouponAnalysis(
      await this.uniqueJson('/v1/unique/coupon-analysis', 'POST', payload))
    if (!result) {
      throw new ApiError('Coupon hisaab ka jawab samajh nahi aaya — nakli bachat nahi dikhayi hai. Dobara try karo.', 502)
    }
    return result
  }

  /** GET /v1/listings/{id}/price-guardian — salah, wajah, nakli discount sanket, purana daam. */
  async priceGuardian(listingId: string): Promise<PriceGuardianResult> {
    const id = this.boundedListingId(listingId)
    const result = normalizePriceGuardian(await this.uniqueJson(
      `/v1/listings/${encodeURIComponent(id)}/price-guardian`, 'GET'))
    if (!result) {
      throw new ApiError('Daam ki salah ka jawab samajh nahi aaya — nakli salah nahi di hai. Dobara try karo.', 502)
    }
    return result
  }

  /** POST /v1/listings/{id}/price-guardian/alert — duplicate par imaandaar jawab. */
  async createPriceGuardianAlert(listingId: string, targetPrice: number): Promise<PriceAlertResult> {
    const id = this.boundedListingId(listingId)
    if (!Number.isFinite(targetPrice) || targetPrice <= 0 || targetPrice > 100_000_000) {
      throw new ApiError('Alert wala daam sahi nahi laga — 0 se bada daam likho. Alert nahi laga hai.', 422)
    }
    const result = normalizePriceAlert(await this.uniqueJson(
      `/v1/listings/${encodeURIComponent(id)}/price-guardian/alert`, 'POST',
      { target_price: Math.round(targetPrice * 100) / 100 }))
    if (!result) {
      throw new ApiError('Alert ka jawab samajh nahi aaya — laga ya nahi, pakka nahi hai. Dobara check karo.', 502)
    }
    return result
  }

  /** POST /v1/form-saathi/sessions {template_id} — template se naya
   *  form shuru. Backend field ka naam template_id hai; pehle UI
   *  {template} bhejta tha aur har baar 422 aata tha. */
  async startFormSession(template: FormTemplate): Promise<FormSession> {
    if (!['college', 'sarkari', 'general'].includes(template)) {
      throw new ApiError('Form ki kism chuno — college, sarkari ya aam. Kuch shuru nahi hua.', 422)
    }
    const result = normalizeFormSession(
      await this.uniqueJson('/v1/form-saathi/sessions', 'POST', { template_id: template }))
    if (!result) throw new ApiError('Form shuru karne ka jawab samajh nahi aaya. Dobara try karo.', 502)
    return result
  }

  /**
   * POST /v1/form-saathi/sessions {fields, source_url} — page se
   * padhe asal fields backend ko bhejkar generic session. Backend
   * field_type/help_text maangta hai aur template_id ke saath
   * fields nahi chalta; pehle UI {template:'page', input_type}
   * bhejta tha, isliye page-form session bhi 422 par girta tha.
   * Sirf structure jata hai, bhari hui value nahi.
   */
  async startPageFormSession(fields: PageFormFieldPayload[], sourceUrl: string): Promise<FormSession> {
    if (!fields.length || fields.length > 40) {
      throw new ApiError('Page par form ke fields nahi mile. Kuch bheja nahi gaya.', 422)
    }
    const fieldType = (raw: string): string => {
      const kind = (raw || '').toLowerCase()
      if (kind === 'tel' || kind === 'phone' || kind === 'mobile') return 'phone'
      if (kind === 'radio' || kind === 'select') return 'select'
      if (['text', 'email', 'date', 'number', 'textarea', 'checkbox',
        'pincode', 'aadhaar'].includes(kind)) return kind
      return 'text'
    }
    const payload = {
      source_url: sourceUrl.slice(0, 2000),
      fields: fields.map((field) => ({
        // Backend field_id ka roop bandha hai (chhota akshar se
        // shuru); page wala key waisa na ho to backend khud banayega.
        ...(/^[a-z][a-z0-9_]{0,63}$/.test(field.field_id)
          ? { field_id: field.field_id } : {}),
        label: field.label.slice(0, 120),
        field_type: fieldType(field.input_type),
        required: field.required === true,
        options: field.options.slice(0, 20).map((option) => option.slice(0, 160)),
        ...(field.help ? { help_text: field.help.slice(0, 300) } : {}),
      })),
    }
    const result = normalizeFormSession(
      await this.uniqueJson('/v1/form-saathi/sessions', 'POST', payload))
    if (!result) throw new ApiError('Page-form session ka jawab samajh nahi aaya.', 502)
    return result
  }

  /** GET /v1/form-saathi/sessions/{id} — haalat, agla sawaal, masked summary. */
  async getFormSession(sessionId: string): Promise<FormSession> {
    if (!sessionId?.trim()) throw new ApiError('Form ki id khaali hai.', 422)
    const result = normalizeFormSession(await this.uniqueJson(
      `/v1/form-saathi/sessions/${encodeURIComponent(sessionId.trim())}`, 'GET'))
    if (!result) throw new ApiError('Form ki haalat samajh nahi aayi. Dobara try karo.', 502)
    return result
  }

  /** POST /v1/form-saathi/sessions/{id}/answer — ek sawaal ka jawab.
   *  Jawab PII ho sakta hai: ledger/log me kabhi nahi jata, sirf backend. */
  async answerFormField(sessionId: string, fieldId: string, value: string): Promise<FormSession> {
    if (!sessionId?.trim() || !fieldId?.trim()) {
      throw new ApiError('Form ya sawaal ki id khaali hai. Jawab bheja nahi gaya.', 422)
    }
    if (!value.trim() || value.length > 2000) {
      throw new ApiError('Jawab khaali ya bahut lamba hai. Jawab bheja nahi gaya.', 422)
    }
    const result = normalizeFormSession(await this.uniqueJson(
      `/v1/form-saathi/sessions/${encodeURIComponent(sessionId.trim())}/answer`, 'POST',
      { field_id: fieldId.trim(), value: value.trim() }))
    if (!result) throw new ApiError('Jawab ke baad ka haal samajh nahi aaya. Dobara check karo.', 502)
    return result
  }

  /** POST /v1/form-saathi/sessions/{id}/answer {skip:true} — optional
   *  sawaal khaali chhodna. Ye bhi pending confirmation par rukega;
   *  haan confirm-field se jayegi tabhi skip final hoga. */
  async skipFormField(sessionId: string, fieldId: string): Promise<FormSession> {
    if (!sessionId?.trim() || !fieldId?.trim()) {
      throw new ApiError('Form ya sawaal ki id khaali hai. Kuch bheja nahi gaya.', 422)
    }
    const result = normalizeFormSession(await this.uniqueJson(
      `/v1/form-saathi/sessions/${encodeURIComponent(sessionId.trim())}/answer`, 'POST',
      { field_id: fieldId.trim(), skip: true }))
    if (!result) throw new ApiError('Sawaal chhodne ke baad ka haal samajh nahi aaya. Dobara check karo.', 502)
    return result
  }

  /**
   * POST /v1/form-saathi/sessions/{id}/confirm-field {confirmed} —
   * har jawab ke baad backend awaiting_field_confirmation par rukta
   * hai; haan (true) par jawab final hokar agla sawaal, na (false)
   * par wahi sawaal dobara. Ye call na ho to pehle jawab par hi
   * form atak jata tha. Boolean na ho to request bheji hi nahi jati.
   */
  async confirmFormField(sessionId: string, confirmed: boolean): Promise<FormSession> {
    if (!sessionId?.trim()) throw new ApiError('Form ki id khaali hai.', 422)
    if (typeof confirmed !== 'boolean') {
      throw new ApiError('Haan ya na saaf bolo — kuch bheja nahi gaya.', 422)
    }
    const result = normalizeFormSession(await this.uniqueJson(
      `/v1/form-saathi/sessions/${encodeURIComponent(sessionId.trim())}/confirm-field`, 'POST',
      { confirmed }))
    if (!result) throw new ApiError('Haan/na ke baad ka haal samajh nahi aaya. Dobara check karo.', 502)
    return result
  }

  /**
   * POST /v1/form-saathi/sessions/{id}/confirm-submit — exact phrase bina
   * submit-ready nahi. Khaali phrase par request bheje bina 422; galat
   * phrase backend rokega aur woh galti imaandaari se dikhegi.
   */
  async confirmFormSubmit(sessionId: string, confirmation: string): Promise<FormSession> {
    if (!sessionId?.trim()) throw new ApiError('Form ki id khaali hai.', 422)
    if (!confirmation.trim()) {
      throw new ApiError('Pakki haan wala exact vaakya likhna zaroori hai — bina uske form submit-ready nahi hoga. Kuch bheja nahi gaya.', 422)
    }
    const result = normalizeFormSession(await this.uniqueJson(
      `/v1/form-saathi/sessions/${encodeURIComponent(sessionId.trim())}/confirm-submit`, 'POST',
      { confirmation_phrase: confirmation.trim() }))
    if (!result) throw new ApiError('Confirm ka jawab samajh nahi aaya — submit-ready hua ya nahi, pakka nahi hai.', 502)
    return result
  }

  // ---- Calendar+Reminder aur Bill+Recharge ----
  //
  // Privacy wala niyam yahan bhi pakka hai: bootstrapAuth() BILKUL nahi
  // bulta. Naya anonymous account chupke se banakar reminder/bill galat
  // (khaali) account par daalna khatarnak hai. Sirf maujooda token; na
  // ho to Hinglish AuthError aur request bheji hi nahi jati.
  // Create/delete/mark-paid bina pakki haan (confirmed) ke yahin ruk
  // jata hai — request backend tak jaati hi nahi. Bill ka matlab sirf
  // jaankari aur yaad hai; paisa yahan se kabhi nahi jata.

  private async reminderBillJson<T>(path: string, method: string, body?: unknown): Promise<T> {
    const token = await this.tokenProvider.get()
    if (!token || !token.trim()) {
      throw new AuthError(
        'Pehle Vaani se judna hoga — naya account chupke se nahi banaya hai, isliye ye kaam abhi nahi hua.')
    }
    const response = await this.authenticatedRequest(path, {
      method, token: token.trim(),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return await response.json() as T
  }

  private requireConfirmed(confirmed: boolean, kaam: string): void {
    if (confirmed !== true) {
      throw new ApiError(
        `Pehle confirm karna zaroori hai — bina aapki pakki haan ke ${kaam} nahi hoga. Summary dekh ke "haan" bolo.`,
        409, undefined, 'CONFIRMATION_REQUIRED')
    }
  }

  private boundedRowId(id: string, kaam: string): string {
    const clean = id?.trim() || ''
    if (!clean || clean.length > 200 || /\s/.test(clean)) {
      throw new ApiError(`${kaam} ki id sahi nahi lagi. List dobara load karke try karo — kuch bheja nahi gaya.`, 422)
    }
    return clean
  }

  /** GET /v1/reminders — apne reminder. */
  async listReminders(): Promise<ReminderRead[]> {
    const rows = normalizeReminderList(
      await this.reminderBillJson('/v1/reminders', 'GET'))
    if (!rows) throw new ApiError('Reminder list samajh nahi aayi — nakli list nahi dikhayi hai. Dobara try karo.', 502)
    return rows
  }

  /** POST /v1/reminders — sirf pakki haan ke baad. */
  async createReminder(
    payload: ReminderCreate, options: { confirmed: boolean },
  ): Promise<ReminderRead> {
    this.requireConfirmed(options?.confirmed === true, 'reminder banana')
    const title = payload.title?.trim() || ''
    if (!title || title.length > 200) {
      throw new ApiError('Reminder ka naam likho, 200 akshar tak — kuch bheja nahi gaya.', 422)
    }
    const remindMs = Date.parse(payload.remind_at || '')
    if (!Number.isFinite(remindMs)) {
      throw new ApiError('Reminder ka samay samajh nahi aaya. Samay check karke dobara try karo — kuch bheja nahi gaya.', 422)
    }
    if (!isReminderRecurrence(payload.recurrence)) {
      throw new ApiError('Dohraav chuno — sirf ek baar, har roz, har hafte ya har mahine. Kuch bheja nahi gaya.', 422)
    }
    const result = normalizeReminder(await this.reminderBillJson('/v1/reminders', 'POST', {
      title,
      remind_at: new Date(remindMs).toISOString(),
      recurrence: payload.recurrence,
      ...(payload.note?.trim() ? { note: payload.note.trim().slice(0, 1000) } : {}),
    }))
    if (!result) {
      throw new ApiError('Reminder banne ka jawab samajh nahi aaya — bana ya nahi, pakka nahi hai. List load karke check karo.', 502)
    }
    return result
  }

  /** PATCH /v1/reminders/{id} — badalna, ho gaya, band karna. */
  async updateReminder(id: string, patch: ReminderPatch): Promise<ReminderRead> {
    const cleanId = this.boundedRowId(id, 'Reminder')
    const body: Record<string, string> = {}
    if (patch.title !== undefined) {
      if (!patch.title.trim() || patch.title.trim().length > 200) {
        throw new ApiError('Reminder ka naam khaali ya 200 akshar se lamba nahi ho sakta — kuch bheja nahi gaya.', 422)
      }
      body.title = patch.title.trim()
    }
    if (patch.remind_at !== undefined) {
      const ms = Date.parse(patch.remind_at)
      if (!Number.isFinite(ms)) {
        throw new ApiError('Reminder ka samay samajh nahi aaya — kuch bheja nahi gaya.', 422)
      }
      body.remind_at = new Date(ms).toISOString()
    }
    if (patch.recurrence !== undefined) {
      if (!isReminderRecurrence(patch.recurrence)) {
        throw new ApiError('Dohraav sahi nahi laga — kuch bheja nahi gaya.', 422)
      }
      body.recurrence = patch.recurrence
    }
    if (patch.note !== undefined) body.note = patch.note.trim().slice(0, 1000)
    if (patch.status !== undefined) {
      if (!['active', 'done', 'cancelled'].includes(patch.status)) {
        throw new ApiError('Reminder ki haalat sahi nahi lagi — kuch bheja nahi gaya.', 422)
      }
      body.status = patch.status
    }
    if (!Object.keys(body).length) {
      throw new ApiError('Badalna kya hai, pehle wo bolo — kuch bheja nahi gaya.', 422)
    }
    const result = normalizeReminder(await this.reminderBillJson(
      `/v1/reminders/${encodeURIComponent(cleanId)}`, 'PATCH', body))
    if (!result) throw new ApiError('Reminder badalne ka jawab samajh nahi aaya. List load karke check karo.', 502)
    return result
  }

  /** POST /v1/reminders/{id}/delete {confirmed:true} — haan bina kabhi nahi. */
  async deleteReminder(id: string, options: { confirmed: boolean }): Promise<void> {
    this.requireConfirmed(options?.confirmed === true, 'reminder mitana')
    const cleanId = this.boundedRowId(id, 'Reminder')
    await this.reminderBillJson(
      `/v1/reminders/${encodeURIComponent(cleanId)}/delete`, 'POST', { confirmed: true })
  }

  /** GET /v1/bills — apne bill/recharge. */
  async listBills(): Promise<BillRead[]> {
    const rows = normalizeBillList(await this.reminderBillJson('/v1/bills', 'GET'))
    if (!rows) throw new ApiError('Bill list samajh nahi aayi — nakli list nahi dikhayi hai. Dobara try karo.', 502)
    return rows
  }

  /** POST /v1/bills — sirf pakki haan ke baad. Rakam na ho to bhejte
   *  hi nahi, rakam invent kabhi nahi hoti. */
  async createBill(
    payload: BillCreate, options: { confirmed: boolean },
  ): Promise<BillRead> {
    this.requireConfirmed(options?.confirmed === true, 'bill note karna')
    const name = payload.name?.trim() || ''
    if (!name || name.length > 200) {
      throw new ApiError('Bill/recharge ka naam likho, 200 akshar tak — kuch bheja nahi gaya.', 422)
    }
    if (payload.kind !== 'bill' && payload.kind !== 'recharge') {
      throw new ApiError('Kism chuno — bill ya recharge. Kuch bheja nahi gaya.', 422)
    }
    if (!isValidDueDate(payload.due_date)) {
      throw new ApiError('Due tareekh sahi nahi lagi. Tareekh check karke dobara try karo — kuch bheja nahi gaya.', 422)
    }
    if (!isBillRecurrence(payload.recurrence)) {
      throw new ApiError('Dohraav chuno — sirf ek baar, har hafte ya har mahine. Kuch bheja nahi gaya.', 422)
    }
    if (payload.amount_inr !== undefined
      && (!Number.isFinite(payload.amount_inr) || payload.amount_inr <= 0 || payload.amount_inr > 100_000_000)) {
      throw new ApiError('Rakam 0 se badi likho, ya khaali chhod do — main invent nahi karungi. Kuch bheja nahi gaya.', 422)
    }
    const result = normalizeBill(await this.reminderBillJson('/v1/bills', 'POST', {
      name,
      kind: payload.kind,
      ...(payload.amount_inr !== undefined
        ? { amount_inr: Math.round(payload.amount_inr * 100) / 100 } : {}),
      due_date: payload.due_date,
      recurrence: payload.recurrence,
      ...(payload.note?.trim() ? { note: payload.note.trim().slice(0, 1000) } : {}),
    }))
    if (!result) {
      throw new ApiError('Bill note hone ka jawab samajh nahi aaya — hua ya nahi, pakka nahi hai. List load karke check karo.', 502)
    }
    return result
  }

  /** PATCH /v1/bills/{id} — naam/rakam/due tareekh badalna. */
  async updateBill(id: string, patch: BillPatch): Promise<BillRead> {
    const cleanId = this.boundedRowId(id, 'Bill')
    const body: Record<string, string | number | null> = {}
    if (patch.name !== undefined) {
      if (!patch.name.trim() || patch.name.trim().length > 200) {
        throw new ApiError('Bill ka naam khaali ya 200 akshar se lamba nahi ho sakta — kuch bheja nahi gaya.', 422)
      }
      body.name = patch.name.trim()
    }
    // kind/status yahan bhejte hi nahi: backend BillUpdate me ye
    // field hain hi nahi, bhejne par 422 aata tha. Kism badalna ho
    // to bill mita kar naya jodna hoga; "bhar diya" mark-paid se hai.
    if (patch.amount_inr !== undefined) {
      if (patch.amount_inr !== null
        && (!Number.isFinite(patch.amount_inr) || patch.amount_inr <= 0 || patch.amount_inr > 100_000_000)) {
        throw new ApiError('Rakam 0 se badi likho, ya khaali karke rakam hata do. Kuch bheja nahi gaya.', 422)
      }
      body.amount_inr = patch.amount_inr === null
        ? null : Math.round(patch.amount_inr * 100) / 100
    }
    if (patch.due_date !== undefined) {
      if (!isValidDueDate(patch.due_date)) {
        throw new ApiError('Due tareekh sahi nahi lagi — kuch bheja nahi gaya.', 422)
      }
      body.due_date = patch.due_date
    }
    if (patch.recurrence !== undefined) {
      if (!isBillRecurrence(patch.recurrence)) {
        throw new ApiError('Dohraav sahi nahi laga — kuch bheja nahi gaya.', 422)
      }
      body.recurrence = patch.recurrence
    }
    if (patch.note !== undefined) body.note = patch.note.trim().slice(0, 1000)
    if (!Object.keys(body).length) {
      throw new ApiError('Badalna kya hai, pehle wo bolo — kuch bheja nahi gaya.', 422)
    }
    const result = normalizeBill(await this.reminderBillJson(
      `/v1/bills/${encodeURIComponent(cleanId)}`, 'PATCH', body))
    if (!result) throw new ApiError('Bill badalne ka jawab samajh nahi aaya. List load karke check karo.', 502)
    return result
  }

  /**
   * POST /v1/bills/{id}/mark-paid {confirmed:true} — "bhar diya" sirf
   * note hota hai. Paisa yahan se nahi jata; bharna user apne bank/app
   * se khud karta hai. Haan bina ye call jaati hi nahi.
   */
  async markBillPaid(id: string, options: { confirmed: boolean }): Promise<BillRead> {
    this.requireConfirmed(options?.confirmed === true, '"bhar diya" note karna')
    const cleanId = this.boundedRowId(id, 'Bill')
    const result = normalizeBill(await this.reminderBillJson(
      `/v1/bills/${encodeURIComponent(cleanId)}/mark-paid`, 'POST', { confirmed: true }))
    if (!result) {
      throw new ApiError('"Bhar diya" note hone ka jawab samajh nahi aaya. List load karke check karo.', 502)
    }
    return result
  }

  /** POST /v1/bills/{id}/delete {confirmed:true} — haan bina kabhi nahi. */
  async deleteBill(id: string, options: { confirmed: boolean }): Promise<void> {
    this.requireConfirmed(options?.confirmed === true, 'bill mitana')
    const cleanId = this.boundedRowId(id, 'Bill')
    await this.reminderBillJson(
      `/v1/bills/${encodeURIComponent(cleanId)}/delete`, 'POST', { confirmed: true })
  }

  // ---- Yatra (train/flight/hotel) ----
  //
  // Privacy wala niyam yahan bhi pakka hai: bootstrapAuth() BILKUL nahi
  // bulta. Naya anonymous account chupke se banakar yatra plan galat
  // (khaali) account par daalna khatarnak hai. Sirf maujooda token; na
  // ho to Hinglish AuthError aur request bheji hi nahi jati.
  // Create/options/select/booking-attempt/reminder/expense/cancel —
  // har badlaav bina pakki haan (confirmed) ke yahin ruk jata hai,
  // request backend tak jaati hi nahi. Booking-intent sirf summary +
  // ek-baar token laata hai, isliye us par gate nahi hai; attempt
  // pakki haan + wahi token dono mangta hai. Booking ki seema saaf
  // hai: sahi token par bhi backend booked=false,
  // status=not_configured deta hai — asli booking/payment yahan
  // kabhi nahi hota. Option ki pehchan index hai, id hoti hi nahi.

  private async travelJson<T>(path: string, method: string, body?: unknown): Promise<T> {
    const token = await this.tokenProvider.get()
    if (!token || !token.trim()) {
      throw new AuthError(
        'Pehle Vaani se judna hoga — naya account chupke se nahi banaya hai, isliye ye kaam abhi nahi hua.')
    }
    const response = await this.authenticatedRequest(path, {
      method, token: token.trim(),
      ...(body === undefined ? {} : { body: JSON.stringify(body) }),
    })
    return await response.json() as T
  }

  private travelPlanOrThrow(value: unknown, kaam: string): TravelPlan {
    const plan = normalizeTravelPlan(value)
    if (!plan) {
      throw new ApiError(
        `${kaam} ka jawab samajh nahi aaya — hua ya nahi, pakka nahi hai. List load karke check karo.`,
        502)
    }
    return plan
  }

  /** GET /v1/travel/plans — apne yatra plan. */
  async listTravelPlans(): Promise<TravelPlan[]> {
    const rows = normalizeTravelPlanList(
      await this.travelJson('/v1/travel/plans', 'GET'))
    if (!rows) {
      throw new ApiError(
        'Yatra plan ki list samajh nahi aayi — nakli list nahi dikhayi hai. Dobara try karo.', 502)
    }
    return rows
  }

  /** POST /v1/travel/plans {confirmed:true} — sirf pakki haan ke baad. */
  async createTravelPlan(
    payload: TravelPlanCreate, options: { confirmed: boolean },
  ): Promise<TravelPlan> {
    this.requireConfirmed(options?.confirmed === true, 'yatra plan banana')
    if (!isTravelMode(payload.mode)) {
      throw new ApiError('Kya chahiye — train, flight ya hotel — pehle ye chuno. Kuch bheja nahi gaya.', 422)
    }
    const destination = payload.destination?.trim() || ''
    if (!destination || destination.length > 120) {
      throw new ApiError('Kahan jana/rukna hai, wo jagah likho. Kuch bheja nahi gaya.', 422)
    }
    const origin = payload.origin?.trim() || ''
    if (payload.mode !== 'hotel' && !origin) {
      throw new ApiError('Kahan se chalna hai, wo jagah likho. Kuch bheja nahi gaya.', 422)
    }
    if (!isValidTravelDate(payload.travel_date)) {
      throw new ApiError('Jaane ki tareekh sahi nahi lagi. Tareekh check karke dobara try karo — kuch bheja nahi gaya.', 422)
    }
    if (payload.return_date !== undefined
      && (!isValidTravelDate(payload.return_date)
        || payload.return_date < payload.travel_date)) {
      throw new ApiError('Wapsi ki tareekh sahi nahi lagi. Kuch bheja nahi gaya.', 422)
    }
    if (!Number.isInteger(payload.travellers)
      || payload.travellers < 1 || payload.travellers > 20) {
      throw new ApiError('Kitne log jayenge, wo number likho (1 se 20 tak). Kuch bheja nahi gaya.', 422)
    }
    if (payload.nights !== undefined
      && (!Number.isInteger(payload.nights)
        || payload.nights < 1 || payload.nights > 60)) {
      throw new ApiError('Kitni raat rukna hai, wo number sahi nahi laga. Kuch bheja nahi gaya.', 422)
    }
    if (payload.budget_inr !== undefined
      && (!Number.isFinite(payload.budget_inr)
        || payload.budget_inr <= 0 || payload.budget_inr > 100_000_000)) {
      throw new ApiError('Budget sahi nahi laga — budget khaali bhi chhod sakte hain, main invent nahi karungi. Kuch bheja nahi gaya.', 422)
    }
    return this.travelPlanOrThrow(
      await this.travelJson('/v1/travel/plans', 'POST', {
        mode: payload.mode,
        ...(origin ? { origin } : {}),
        destination,
        travel_date: payload.travel_date,
        ...(payload.return_date ? { return_date: payload.return_date } : {}),
        travellers: payload.travellers,
        ...(payload.nights !== undefined ? { nights: payload.nights } : {}),
        ...(payload.budget_inr !== undefined
          ? { budget_inr: Math.round(payload.budget_inr * 100) / 100 } : {}),
        confirmed: true,
      }),
      'Yatra plan banana')
  }

  /** GET /v1/travel/plans/{id} — ek plan, options ke saath. */
  async getTravelPlan(id: string): Promise<TravelPlan> {
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    return this.travelPlanOrThrow(
      await this.travelJson(
        `/v1/travel/plans/${encodeURIComponent(cleanId)}`, 'GET'),
      'Yatra plan laana')
  }

  /**
   * POST /v1/travel/plans/{id}/options — page se padhe options jodna.
   * Jo field page par nahi tha wo null jayega, invent kabhi nahi.
   * Bina pakki haan ke page ka data backend jata hi nahi.
   */
  async addTravelOptions(
    id: string, options: TravelOption[], gate: { confirmed: boolean },
  ): Promise<TravelPlan> {
    this.requireConfirmed(gate?.confirmed === true, 'page wale options jodna')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const cleanOptions = (Array.isArray(options) ? options : [])
      .map((option) => normalizeTravelOption(option, option?.mode))
      .filter((option): option is TravelOption => option !== null)
      .slice(0, 30)
    if (!cleanOptions.length) {
      throw new ApiError(
        'Page par koi sahi option nahi mila — kuch bheja nahi gaya. Train/hotel wale results page par jaakar dobara try karo.',
        422)
    }
    return this.travelPlanOrThrow(
      await this.travelJson(
        `/v1/travel/plans/${encodeURIComponent(cleanId)}/options`, 'POST', {
          options: cleanOptions.map((option) => ({
            name: option.name,
            mode: option.mode,
            departure_text: option.departure_text,
            arrival_text: option.arrival_text,
            duration_minutes: option.duration_minutes,
            price_inr: option.price_inr,
            rating: option.rating,
            // Backend source_url sirf https leta hai; http wala link
            // null jayega warna poora batch ruk jayega.
            source_url: option.source_url?.startsWith('https://')
              ? option.source_url
              : null,
            source_text: option.source_text,
          })),
        }),
      'Options jodna')
  }

  /** GET /v1/travel/plans/{id}/compare — index wali tulna + salah. */
  async compareTravelPlan(id: string): Promise<TravelCompare> {
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const result = normalizeTravelCompare(await this.travelJson(
      `/v1/travel/plans/${encodeURIComponent(cleanId)}/compare`, 'GET'))
    if (!result) {
      throw new ApiError(
        'Tulna ka jawab samajh nahi aaya — nakli salah nahi di hai. Dobara try karo.', 502)
    }
    return result
  }

  /**
   * POST /v1/travel/plans/{id}/select {option_index, confirmed:true}.
   * Option ki backend id hoti hi nahi — options array ka index hi
   * pehchan hai. Index seema se bahar ho to request jaati hi nahi.
   */
  async selectTravelOption(
    id: string, optionIndex: number, gate: { confirmed: boolean },
  ): Promise<TravelPlan> {
    this.requireConfirmed(gate?.confirmed === true, 'pasand wala option chunna')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    if (!Number.isInteger(optionIndex)
      || optionIndex < 0 || optionIndex > 29) {
      throw new ApiError(
        'Kaunsa option pasand hai, wo pakka nahi hua — kuch bheja nahi gaya. List se option dobara chuno.', 422)
    }
    return this.travelPlanOrThrow(
      await this.travelJson(
        `/v1/travel/plans/${encodeURIComponent(cleanId)}/select`, 'POST',
        { option_index: optionIndex, confirmed: true }),
      'Pasand chunna')
  }

  /**
   * POST /v1/travel/plans/{id}/booking-intent {} — summary + ek-baar
   * ka confirm token milta hai, booking nahi hoti. Isliye yahan
   * confirmation gate nahi hai; pakki haan summary dekhne ke baad
   * booking-attempt par lagti hai, token ke saath.
   */
  async travelBookingIntent(id: string): Promise<TravelBookingIntent> {
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const result = normalizeTravelBookingIntent(await this.travelJson(
      `/v1/travel/plans/${encodeURIComponent(cleanId)}/booking-intent`,
      'POST', {}))
    if (!result) {
      throw new ApiError(
        'Booking summary ka jawab samajh nahi aaya — booking bilkul nahi hui hai, paisa kahin nahi gaya.', 502)
    }
    return result
  }

  /**
   * POST /v1/travel/plans/{id}/booking-attempt {confirm_token} —
   * summary dekh kar pakki haan + intent wala ek-baar token, dono
   * chahiye; ek bhi na ho to request jaati hi nahi. Sahi token par
   * bhi backend booked=false, status=not_configured deta hai. Asli
   * booking/payment yahan nahi hota; jawab jaisa aaya waisa hi
   * imaandaari se aage jata hai, "ho gaya" kabhi nahi banta.
   */
  async travelBookingAttempt(
    id: string, confirmToken: string, gate: { confirmed: boolean },
  ): Promise<TravelBookingAttempt> {
    this.requireConfirmed(gate?.confirmed === true, 'booking ki koshish')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const token = typeof confirmToken === 'string'
      ? confirmToken.trim()
      : ''
    if (!token || token.length > 200) {
      throw new ApiError(
        'Booking summary wala pakka sanket nahi mila — pehle summary laao, phir haan bolo. Kuch bheja nahi gaya.', 422)
    }
    const result = normalizeTravelBookingAttempt(await this.travelJson(
      `/v1/travel/plans/${encodeURIComponent(cleanId)}/booking-attempt`,
      'POST', { confirm_token: token }))
    if (!result) {
      throw new ApiError(
        'Booking koshish ka jawab samajh nahi aaya — booking nahi hui hai, paisa kahin nahi gaya.', 502)
    }
    return result
  }

  /**
   * POST /v1/travel/plans/{id}/reminder-link {confirmed:true} —
   * samay/title backend khud tay karta hai (yatra se pehle ka pal);
   * frontend sirf pakki haan bhejta hai, aur kuch nahi.
   */
  async linkTravelReminder(
    id: string, gate: { confirmed: boolean },
  ): Promise<TravelReminderLinkResult> {
    this.requireConfirmed(gate?.confirmed === true, 'yatra ki yaad jodna')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const result = normalizeTravelReminderLink(await this.travelJson(
      `/v1/travel/plans/${encodeURIComponent(cleanId)}/reminder-link`,
      'POST', { confirmed: true }))
    if (!result) {
      throw new ApiError(
        'Yaad jodne ka jawab samajh nahi aaya — juda ya nahi, pakka nahi hai. Reminder list me check karo.', 502)
    }
    return result
  }

  /**
   * POST /v1/travel/plans/{id}/expense-note {confirmed:true} —
   * kharch note backend pasand option ki asal keemat se banata hai;
   * frontend note/rakam bhejta hi nahi. Jawab plan nahi, bill record
   * hai. Paisa yahan se kahin nahi jata, sirf note hota hai.
   */
  async addTravelExpenseNote(
    id: string, gate: { confirmed: boolean },
  ): Promise<TravelExpenseNoteResult> {
    this.requireConfirmed(gate?.confirmed === true, 'kharch note karna')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    const result = normalizeTravelExpenseNote(await this.travelJson(
      `/v1/travel/plans/${encodeURIComponent(cleanId)}/expense-note`,
      'POST', { confirmed: true }))
    if (!result) {
      throw new ApiError(
        'Kharch note ka jawab samajh nahi aaya — note hua ya nahi, pakka nahi hai. Bill wale hisse me check karo.', 502)
    }
    return result
  }

  /** POST /v1/travel/plans/{id}/cancel {confirmed:true} — haan bina kabhi nahi. */
  async cancelTravelPlan(
    id: string, gate: { confirmed: boolean },
  ): Promise<TravelPlan> {
    this.requireConfirmed(gate?.confirmed === true, 'yatra plan band karna')
    const cleanId = this.boundedRowId(id, 'Yatra plan')
    return this.travelPlanOrThrow(
      await this.travelJson(
        `/v1/travel/plans/${encodeURIComponent(cleanId)}/cancel`, 'POST',
        { confirmed: true }),
      'Plan band karna')
  }

  /**
   * GET /health se sirf integrations haalat (juda/na-juda). Secret/host
   * kabhi nahi — sanitize karke sirf chaar field aage jaate hain.
   * Purana backend block na de to null (haalat pata nahi).
   */
  async getIntegrationsStatus(): Promise<IntegrationsStatus | null> {
    const health = await this.getHealth()
    return sanitizeIntegrationsStatus(health.integrations)
  }

  /**
   * GET /health — public hai, token bilkul nahi bheja jata. Brain
   * block (provider/mock/fallback/eval) ho sakta hai; mock/demo ka
   * sach types/privacy.ts ke brainModeLabel se dikhao.
   */
  async getHealth(): Promise<HealthRead> {
    let response: Response
    try {
      response = await this.fetchFn(`${this.baseUrl}/health`, {
        method: 'GET',
        headers: { Accept: 'application/json' },
      })
    } catch (err) {
      throw new NetworkError('Health check nahi ho paya. Backend connection dekho.', err)
    }
    if (!response.ok) {
      throw new NetworkError('Health check nahi ho paya. Backend connection dekho.')
    }
    const value = await response.json() as HealthRead
    if (!value || typeof value !== 'object' || typeof value.status !== 'string') {
      throw new ApiError('Health ka jawab samajh nahi aaya.', 502)
    }
    // Integrations block sanitize karke hi rakho — secret/host aage nahi jayega.
    return { ...value, integrations: sanitizeIntegrationsStatus(value.integrations) }
  }

  private generateRequestId(): string {
    if (typeof crypto !== 'undefined' && crypto.randomUUID) {
      return crypto.randomUUID()
    }
    return `req-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`
  }
}

export const apiClient = new ShoppingApiClient()
