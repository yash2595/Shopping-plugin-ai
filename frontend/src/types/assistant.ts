import type { ReactNode } from 'react'
import type { AgentEvent, AgentRunState } from './agentEvents'

export interface AnalysisProduct {
  product: RuntimeProduct
  source_url: string
  reviews: { review_id: string; rating: number; text: string; verified_purchase_observed?: boolean | null }[]
}

export interface ShoppingAnalysis {
  status: 'answered' | 'needs_input' | 'no_evidence'
  answer: string
  evidence: { evidence_id: string; product_id: string; product_title: string; snapshot_id: string; document_id: string;
    source_url: string; observed_at: string; kind: string; label: string; value: string;
    review_id: string | null; rating: number | null; verified_purchase_observed: boolean | null }[]
  comparison: { label: string; values: Record<string, string | null>; evidence_ids: Record<string, string | null> }[]
  shortlist: string[]
  lowest_observed_price_product_id: string | null
  review_sample_size: number
  review_match_count: number
  coverage: string
  warnings: string[]
  follow_up: string | null
  skills: { skill: 'highlight_spec' | 'scroll_to_reviews'; product_id: string;
    document_id: string; source_url: string; spec_key: string | null; review_id: string | null }[]
  processing: 'local_extractive' | 'grounded_model_selection' | 'local_capture_fallback'
  inference_fallback?: 'deterministic' | 'cloud' | null
}

export interface ConversationTurn { id: string; role: 'user' | 'assistant'; text: string; /** Brain route jis par ye jawab bana (feedback ke liye). */ route?: string }
export interface BrowserGoalPlan {
  plan_id: string; status: 'ready' | 'needs_input' | 'not_navigation'; processing: 'rules' | 'model';
  inference_fallback: 'deterministic' | 'cloud' | null;
  steps: { kind: 'navigate' | 'search' | 'back' | 'forward' | 'reload' | 'scroll_down' | 'scroll_up' | 'open_result' | 'switch';
    url: string | null; query: string | null; site: string | null; index: number | null; tab_id: string | null }[];
}
export interface ShoppingPanelIntegration {
  runtimeReply?: RuntimeReply | null
  navigationRun?: import('../services/navigationOrchestrator').NavigationRunSnapshot | null
  onPauseNavigation?: () => void
  onResumeNavigation?: () => Promise<void>
  analysisConsent?: boolean
  cloudFallbackConsent?: boolean
  onCloudFallbackConsent?: (allowed: boolean) => void
  onAnalysisConsent?: (allowed: boolean) => void
  onEraseStoredData?: () => Promise<void>
  onCheckUsage?: () => Promise<void>
  privacyStatus?: string
  /** Settings jagah: data export, izaazat record, yaadein, account delete (App banata hai). */
  privacySettings?: ReactNode
  /** Vaani ki khaas madad panel: review bharosa, daam rakshak, form madad (App banata hai). */
  uniquePanel?: ReactNode
  /** Reminder + bill panel: yaad dilana, bill/recharge yaad (App banata hai). */
  reminderBillPanel?: ReactNode
  /** Yatra panel: train/flight/hotel plan, tulna, booking seema (App banata hai). */
  travelPanel?: ReactNode
  diagnosticReport?: string
  conversation?: ConversationTurn[]
  onVoiceListening?: (listening: boolean) => void
  analysis?: ShoppingAnalysis | null
  analysisError?: string
  onAskShopping?: (question: string) => Promise<void>
  onRestoreShopping?: () => Promise<void>
  onContinueShopping?: () => Promise<void>
  onVoiceTurn?: (question: string) => Promise<string | import('../services/voiceConversation').VoiceTurnResult>
  onStopShopping?: () => void
  onInterruptShopping?: () => void
  ledger?: import('../skills/saarthiSkills.ts').LedgerEntry[]
  /** Save kiya kaam / samay wala kaam bhi white-box ledger me jaye. */
  onShortcutLedger?: (phase: import('../skills/saarthiSkills.ts').LedgerPhase, message: string) => void
  /** Kisi bhi feature ka kadam sahi feature naam ke saath hisaab me. */
  onLedger?: (phase: import('../skills/saarthiSkills.ts').LedgerPhase,
    skill: import('../skills/saarthiSkills.ts').SkillId, message: string) => void
  /** Save kiye kaam ki taaza list — boli hui line se wahi kaam chale. */
  onShortcutsChanged?: (rows: import('./parity.ts').ShortcutRead[]) => void
  /** Bolkar shortcut/schedule bane/chale to panel list taaza ho. */
  shortcutScheduleRefresh?: number
  /** Brain buyer-guide seed: panel category/budget ke saath khule. */
  buyerGuideSeed?: { category: string; budgetMax: number | null; nonce: number } | null
  /** Site niyam ki taaza list — band site asal navigation par bhi ruke. */
  onSiteRulesChanged?: (rules: import('../utils/sitePermissions.ts').SitePermissionRule[]) => void
  refinementChips?: Array<{ key: string; label: string; value: string }>
  emailDraft?: import('../skills/saarthiSkills.ts').EmailDraft | null
  emailStage?: import('../skills/saarthiSkills.ts').EmailStage
  /** Email card par antim haalat (bhej raha/gaya/nahi gaya + wajah), tika rehta hai. */
  emailStatus?: string | null
  /** Appointment card par antim haalat (book kar raha/book hua/nahi hua + wajah). */
  healthStatus?: string | null
  /** Send/book koshish chal rahi hai — confirm button band rahega, duplicate nahi jayega. */
  integrationBusy?: boolean
  healthChips?: Array<{ key: string; label: string; value: string }>
  healthSummary?: string | null
  healthStage?: import('../skills/saarthiSkills.ts').HealthStage
  reviewCard?: import('../services/pageActionExecutor.ts').ReviewSuggestionCard | null
  onDismissReviewCard?: () => void
  onDismissEmailDraft?: () => void
  onDismissHealthSummary?: () => void
  brainRoute?: import('./workflow.ts').BrainRouteResponse | null
  workflow?: import('./workflow.ts').WorkflowRead | null
  workflowBusy?: boolean
  workflowError?: string
  onStartWorkflow?: () => void
  onConfirmWorkflowStep?: (stepId: string, approved: boolean) => void
  onCancelWorkflow?: () => void
  /** Har assistant jawab par Sahi tha/Galat tha — haalat ka message wapas. */
  onSubmitFeedback?: (turn: ConversationTurn, userMessage: string,
    verdict: import('../services/feedbackKnowledge.ts').FeedbackVerdict,
    correction: string) => Promise<string>
  /** 'Apne data me khojo' — grounded jawab source ke saath. */
  onSearchKnowledge?: (query: string) => Promise<import('../services/feedbackKnowledge.ts').KnowledgeAnswer>
  onListFeedback?: () => Promise<import('../services/feedbackKnowledge.ts').FeedbackRead[]>
}

export interface UsageRead {
  day: string; resets_at: string; ai_requests: number; ai_limit: number; ai_remaining: number;
  speech_requests: number; speech_limit: number; speech_remaining: number;
  processing_provider: 'mock' | 'local' | 'chat'; cloud_fallback_enabled: boolean;
  measurement: 'admitted_requests_not_tokens_or_billed_cost';
}

export type BackendConnectionStatus = 'connected' | 'disconnected' | 'pending'

export interface SpeechRecognitionService {
  startListening: () => Promise<void>
  stopListening: () => Promise<void>
  onTranscript: (callback: (transcript: string, isFinal: boolean) => void) => () => void
  onError: (callback: (error: Error) => void) => () => void
}

export interface TextToSpeechService {
  speak: (text: string) => Promise<void>
  stop: () => void
  isSpeaking: () => boolean
}

export interface AIEngineService {
  processIntent: (
    userRequest: string,
    context: { activeTabUrl: string; activeTabTitle: string }
  ) => Promise<{
    intent: string
    plan?: string[]
  }>
  executeNextAction?: (stepId: string) => Promise<void>
}

export interface AssistantState {
  runState: AgentRunState
  isPanelOpen: boolean
  isSpeaking: boolean
  userRequest?: string
  parsedIntent?: string
  backendStatus: BackendConnectionStatus
  events: AgentEvent[]
}

/** AI transport contracts; browser executors must validate work before acting. */
export interface RuntimeTarget {
  tab_id: number
  document_id: string
  active: boolean
  window_focused: boolean
}

export interface RuntimeProduct {
  snapshot_id: string
  product_id: string
  document_id: string
  title: string
  observed_at: string
  selected_variant_id: string | null
  variants: { variant_id: string; label: string }[]
  price: string | null
  currency: string | null
  in_stock: boolean | null
  specs: Record<string, string>
}

export interface RuntimeReply {
  market_draft?: { mode?: 'exact' | 'discovery'; product_kind?: string | null; product_name?: string | null; budget?: string | null; brand: string | null; model: string | null; attributes: Record<string, string>; condition: string | null; postcode: string | null } | null
  inference_fallback: 'deterministic' | 'cloud' | null
  conversation_id: string
  session_id: string
  version: number
  event_id: string | null
  status: 'chat' | 'needs_input' | 'ready_for_search' | 'ready_to_navigate' | 'awaiting_browser' |
    'working' | 'complete' | 'paused' | 'cancelled' | 'error'
  message: string
  speech_text: string
  speech_available: boolean
  products: RuntimeProduct[]
  facts: { fact_id: string; key: string; value: string; snapshot_id: string }[]
  work_ids: string[]
  origin: string | null
  comparison: unknown
  market_result: MarketResult | null
  market_answer: unknown
}

export interface MarketResult {
  discovery?: { query: string; category: string; brand: string | null; preferences: Record<string, string> } | null
  max_total?: string | null
  search_id: string; status: 'searching' | 'complete' | 'partial'; message: string; speech_text: string
  requested_identity?: { brand: string; model: string; attributes: Record<string, string>; condition: string } | null
  cheapest_offer_ids: string[]; unresolved_store_ids: string[]
  store_coverage?: { store_id: string; url: string; status: string; observed_offer_count: number; unverified_listing_count?: number }[]
  unverified_listings?: { store_id: string; verification: 'identity_unverified'; listing: import('../utils/offerExtractor').ShoppingListing }[]
  preference_summary?: string | null
  recommendations?: { option_number: number; source: { store_id: string; listing: import('../utils/offerExtractor').ShoppingListing };
    priority_evidence: string[]; tradeoffs: string[]; advertised_saving: string | null; assessment: string }[]
  observed_offers?: { store_id: string; identity_match: boolean; reasons: string[]; offer: {
    offer_id: string; url: string; seller: string; observed_at: string; in_stock: boolean | null
    price: string; currency: string; shipping: string | null; extra_tax_and_fees: string | null; conditional_discount_note: string | null
    identity: { brand: string; model: string; attributes: Record<string, string>; condition: string }
  } }[]
}

export interface RuntimeEvent {
  event_id: string
  expected_version: number
  kind: 'text' | 'cancel' | 'advance' | 'resume'
  message?: string
  target?: RuntimeTarget
  origin?: string
}

export interface RuntimeConfirmation {
  event_id: string
  expected_version: number
  confirmed: true
  operation: 'select_variant' | 'add_to_cart'
  snapshot_id: string
  product_id: string
  variant_id: string
  quantity: number
  mode: 'ensure_quantity' | 'add_quantity'
  max_unit_price: string
  currency: string
  target: RuntimeTarget
  origin: string
}

export interface RuntimeCapabilities {
  provider: 'mock' | 'chat' | 'local'
  analysis_only: boolean
  local_fallback: 'deterministic' | 'cloud' | null
  authentication: 'anonymous' | 'oidc'
  mutations_enabled: boolean
  browser_origins: string[]
  speech_to_text_configured: boolean
  text_to_speech_configured: boolean
  limits: { json_bytes: number; audio_bytes: number; events_per_user_per_day: number; speech_per_user_per_day: number }
}

export interface RuntimeWork {
  dispatch_id: string
  kind: 'browser' | 'market' | 'navigation'
  status: 'pending' | 'claimed'
  version: number
  deadline_at: string
}

export interface ClaimedRuntimeWork extends Omit<RuntimeWork, 'status'> {
  claim_token: string
  origin: string
  work: Record<string, unknown>
  constraints: { max_unit_price: string; currency: string } | null
}

export interface RuntimeReceipt {
  event_id: string
  expected_version: number
  claim_token: string
  origin: string
  browser?: {
    outcome: 'observed' | 'failed' | 'unknown'
    target: RuntimeTarget
    observed_at: string
    product?: RuntimeProduct
    cart?: { observed_at: string; document_id: string; lines: { product_id: string; variant_id: string; quantity: number }[] }
    cart_coverage?: 'complete' | 'partial' | 'unknown'
    error_code?: string
  }
  search?: { status: 'complete' | 'failed' | 'blocked' | 'timed_out'; offers: Record<string, unknown>[]; listings?: import('../utils/offerExtractor').ShoppingListing[];
    target: RuntimeTarget; observed_at: string }
  navigation?: Record<string, unknown>
}
