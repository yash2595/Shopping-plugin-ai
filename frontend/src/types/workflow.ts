/**
 * Brain/orchestration contracts — backend schemas se exact liye gaye:
 * - POST /v1/brain/route            (backend/app/schemas/brain.py)
 * - /v1/workflows...                (backend/app/schemas/workflow.py)
 * - pending-actions + report        (backend/app/schemas/tool_flow.py)
 *
 * Imaandaari frontend par bhi wahi hai jo backend par hai: brain_source
 * rules hai to "rules" hi dikhega, model ka daava kabhi nahi; memory_used
 * false hai to "yaad istemal nahi hui" saaf dikhega.
 */

export type BrainSource =
  | 'model'
  | 'rules_fallback'
  | 'rules_only'
  | 'emergency_rules'
  | 'deterministic_route'
  | 'backend_rules'

export type BrainRouteName =
  | 'shopping' | 'email' | 'doctor' | 'form' | 'reminder' | 'bill' | 'travel'
  | 'emergency' | 'general' | 'shortcut' | 'scheduled' | 'buyer_guide'

export type DangerousAction =
  | 'add_to_cart'
  | 'purchase'
  | 'send_email'
  | 'book_appointment'
  | 'delete'
  | 'create_reminder'
  | 'create_bill'
  | 'mark_bill_paid'
  | 'create_travel_plan'

export interface BrainPlanStep {
  step_id: string
  title: string
  kind: string
  verification: string
  dangerous_action?: string | null
  requires_confirmation?: boolean
  status?: string
  attempts?: number
  /** Referential tool step par asal tool naam + ordinal (planner contract). */
  tool?: string | null
  ordinal?: number | null
  reference?: string | null
}

/** Brain slots — har field nullable hai; jo samjha nahi wo null, andaza nahi. */
export interface BrainSlots {
  category: string | null
  budget: string | number | null
  use_case: string | null
  colour: string | null
  size: string | null
  brand: string | null
  material?: string | null
  recipient: string | null
  subject: string | null
  symptom: string | null
  /** Reminder/bill slots — backend de to bhare milte hain, na de to
   *  null. Frontend inhe prathmikta deta hai, invent kabhi nahi karta. */
  reminder_title?: string | null
  remind_at?: string | null
  recurrence?: string | null
  bill_name?: string | null
  amount_inr?: string | number | null
  due_date?: string | null
  kind?: string | null
  note?: string | null
  title?: string | null
  name?: string | null
  /** Yatra slots — backend travel_mode naam se deta hai; mode purana
   *  naam hai jo kuch raaste ab bhi de sakte hain. Jo na mile wo
   *  null, invent kabhi nahi hota. */
  travel_mode?: string | null
  mode?: string | null
  origin?: string | null
  destination?: string | null
  travel_date?: string | null
  return_date?: string | null
  travellers?: string | number | null
  nights?: string | number | null
  budget_inr?: string | number | null
  dish?: string | null
  servings?: string | number | null
  have_at_home?: string[] | null
  excluded?: string[] | null
  /** Shortcut slots (backend BrainSlotsRead): naam, chalane wala
   *  bol, kaam, aur run-by-phrase ke liye poora bola hua bol. */
  shortcut_name?: string | null
  trigger_phrase?: string | null
  shortcut_goal?: string | null
  shortcut_phrase?: string | null
  /** Scheduled slots: kaam ka naam + timezone-aware ISO run_at;
   *  recurrence upar wala slot hai (none/daily/weekly). */
  schedule_title?: string | null
  run_at?: string | null
}

export const EMPTY_BRAIN_SLOTS: BrainSlots = {
  category: null, budget: null, use_case: null, colour: null, size: null,
  brand: null, material: null, recipient: null, subject: null, symptom: null,
}

/** Brain action: page par karne wala referential kaam. ordinal 1-based hai. */
export interface BrainAction {
  tool: string
  reference?: string | null
  ordinal?: number | null
}

export interface BrainRouteResponse {
  heard: string
  understood: string
  route: BrainRouteName
  intent: string
  reason: string
  /** Khula jawab: sirf general sawaal par samjhaya hua jawab.
   *  answer_source imaandaar hai — model ya rules, saaf dikhta hai. */
  answer?: string | null
  answer_kind?: string | null
  answer_source?: 'model' | 'rules' | 'rules_fallback' | null
  answer_disclaimer?: string | null
  needs_fresh_info?: boolean
  emergency?: boolean
  active_flow_overridden?: boolean
  confidence: number
  brain_source: BrainSource
  provider?: string
  fallback_used?: boolean
  fallback_reason?: string | null
  attempts?: number
  requires_confirmation?: boolean
  dangerous_action?: string | null
  plan?: {
    goal: string
    skill: string
    status: string
    steps: BrainPlanStep[]
  } | null
  white_box?: {
    heard: string
    understood: string
    doing: string
    done?: string | null
    failed?: string | null
  } | null
  memory_used?: boolean
  memory_count?: number
  /** Is turn me baat-cheet se kya seekha/mitaya (auto-capture ka
   *  white-box hisaab). Purana backend na de to absent. */
  memory_capture?: MemoryCapture | null
  /** Naye contract fields — purane backend par absent ho sakte hain,
   *  apiClient inhe hamesha bharke deta hai (slots nulls, actions []). */
  slots?: BrainSlots
  actions?: BrainAction[]
  negated?: boolean
  correction?: boolean
  clarification_question?: string | null
  goal?: string | null
  constraints?: string[]
  excluded_constraints?: string[]
  conditions?: string[]
  pending_tasks?: { skill: string; intent: string; text: string }[]
  alternatives?: string[]
  latency_ms?: number
  admission_units?: number
  cost_status?: string
}

export interface MemoryCapture {
  memory_enabled: boolean
  consent_asked: boolean
  command: 'remember' | 'forget' | null
  captured: { kind: string; key: string; value: string; created: boolean }[]
  forgotten: string[]
  forgotten_all: boolean
  summary_updated: boolean
  note: string | null
}

export type WorkflowStatus =
  | 'pending'
  | 'running'
  | 'waiting_confirmation'
  /** Command frontend ko gaya hai, report baaki hai — done bilkul nahi. */
  | 'waiting_external'
  | 'paused'
  | 'done'
  | 'failed'
  | 'cancelled'

export type WorkflowStepStatus =
  | 'pending'
  | 'running'
  | 'waiting_confirmation'
  /** Command gaya, frontend report baaki — step ho gaya nahi hai. */
  | 'waiting_external'
  | 'done'
  | 'failed'
  | 'cancelled'

export interface WorkflowStepRead {
  step_id: string
  title: string
  kind: string
  tool: string
  verification: string
  depends_on: string[]
  dangerous_action?: string | null
  requires_confirmation: boolean
  confirmed: boolean
  status: WorkflowStepStatus
  attempts: number
  max_retries: number
  timeout_seconds: number
  detail?: string | null
  error_code?: string | null
}

export interface WorkflowRecordRead {
  seq: number
  step_id: string
  status: WorkflowStepStatus
  attempt: number
  white_box: {
    heard: string
    understood: string
    doing: string
    done?: string | null
    failed?: string | null
  }
}

export type PendingActionTool =
  | 'open_offer'
  | 'scroll_to_reviews'
  | 'capture_reviews'
  | 'doctor_search'

export type PendingActionStatus =
  | 'pending'
  | 'reported'
  | 'failed'
  | 'expired'
  | 'cancelled'

/** Backend command dict (workflow_tool_handlers.py se exact shape). */
export interface PendingActionCommand {
  action?: string
  /** open_offer: 0-based offer index, title, retailer, https url. */
  offer_index?: number
  title?: string | null
  retailer?: string | null
  url?: string | null
  /** scroll_to_reviews */
  target?: string
  /** capture_reviews */
  max_reviews?: number
  fields?: string[]
  /** doctor_search */
  query?: string
  area?: string | null
  max_results?: number
  [key: string]: unknown
}

export interface PendingActionRead {
  id: string
  workflow_id: string
  step_id: string
  tool: PendingActionTool
  status: PendingActionStatus
  command: PendingActionCommand
  result?: Record<string, unknown> | null
  detail?: string | null
  expires_at: string
  reported_at?: string | null
  created_at: string
}

export interface WorkflowRead {
  id: string
  workflow_key: string
  skill: string
  intent: string
  goal: string
  status: WorkflowStatus
  pause_code?: string | null
  version: number
  heard: string
  understood: string
  steps: WorkflowStepRead[]
  records: WorkflowRecordRead[]
  pending_actions: PendingActionRead[]
  tool_context?: ToolContextRead | null
  created_at: string
  updated_at: string
}

export interface ToolOfferInput {
  title: string
  retailer?: string | null
  url?: string | null
  price_inr?: string | number | null
  rating?: string | number | null
  rating_count?: number | null
  in_stock?: boolean | null
  listing_id?: string | null
  source?: 'frontend_search' | 'own_snapshot' | 'own_observation'
}

/** PUT /v1/workflows/{id}/tool-context ka exact payload (tool_flow.py). */
export interface ToolContextPut {
  query?: string | null
  budget_inr?: string | number | null
  use_case?: string | null
  offers?: ToolOfferInput[] | null
  selected_offer_index?: number | null
  reviews?: Array<{ rating: number; title?: string | null; text: string }> | null
  doctor_query?: string | null
  doctor_area?: string | null
}

export interface ToolContextRead {
  workflow_id: string
  query?: string | null
  budget_inr?: string | number | null
  use_case?: string | null
  offers: ToolOfferInput[]
  selected_offer_index?: number | null
  selected_offer?: ToolOfferInput | null
  captured_reviews_count: number
  comparison?: Record<string, unknown> | null
  verdict?: Record<string, unknown> | null
  doctor_search?: Record<string, unknown> | null
  updated_at?: string | null
  [key: string]: unknown
}

export interface WorkflowCreateRequest {
  goal: string
  skill: 'shopping' | 'email' | 'doctor' | 'form' | 'reminder' | 'bill' | 'travel'
    | 'emergency' | 'general' | 'social'
  intent: string
  dangerous_action?: DangerousAction | null
  understood?: string | null
}

/** POST .../pending-actions/{id}/report ka exact payload (tool_flow.py). */
export interface PendingActionReport {
  success: boolean
  detail?: string
  opened_url?: string
  reviews_visible?: boolean
  reviews?: Array<{ rating: number; title?: string | null; text: string }>
  displayed_total_reviews?: number
  displayed_average_rating?: number
  doctors?: Array<{
    name: string
    specialty?: string | null
    area?: string | null
    rating?: number | null
    rating_count?: number | null
    distance_text?: string | null
    source_url?: string | null
  }>
}

export const TERMINAL_WORKFLOW_STATUSES: ReadonlySet<WorkflowStatus> = new Set([
  'done',
  'failed',
  'cancelled',
])

export const isTerminalWorkflow = (status: WorkflowStatus): boolean =>
  TERMINAL_WORKFLOW_STATUSES.has(status)

/** fallback_reason ka plain Hinglish matlab — raw code user ko nahi. */
export function fallbackReasonLabel(route: BrainRouteResponse): string | null {
  switch (route.fallback_reason) {
    case 'MODEL_NOT_CONFIGURED':
      return 'asli AI model laga hi nahi hai'
    case 'PROVIDER_NOT_CONFIGURED':
      return 'model chuna gaya hai par uski key/config lagi nahi hai'
    case 'MODEL_TIMEOUT':
      return 'model ne samay par jawab nahi diya'
    case 'MODEL_INVALID_OUTPUT':
      return 'model ka jawab sahi dhanche me nahi aaya'
    case 'BRAIN_UNAVAILABLE':
      return 'brain uplabdh nahi tha'
    case 'BRAIN_DAILY_CAP_REACHED':
    case 'BRAIN_USER_CAP_REACHED':
      return 'aaj ki model seema poori ho gayi hai'
    default:
      return route.fallback_reason ? `wajah: ${route.fallback_reason}` : null
  }
}

/** brain_source ka imaandaar Hinglish label — rules ko model kabhi nahi. */
export function brainSourceLabel(route: BrainRouteResponse): string {
  switch (route.brain_source) {
    case 'model':
      return `Asli AI model ne samjha${route.provider ? ` (${route.provider})` : ''}`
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
    default:
      return `Samajhne ka source: ${route.brain_source}`
  }
}

/** memory_used ka imaandaar label — yaad lagi hai tabhi bolo lagi hai. */
export function memoryUsedLabel(route: BrainRouteResponse): string {
  if (route.memory_used) {
    const count = route.memory_count ?? 0
    return count > 0
      ? `Aapki ijazat wali ${count} purani baat${count === 1 ? '' : 'ein'} is jawab me istemal hui`
      : 'Aapki ijazat wali purani baat is jawab me istemal hui'
  }
  return 'Purani yaad is jawab me istemal nahi hui'
}

export const WORKFLOW_STATUS_LABELS: Record<WorkflowStatus, string> = {
  pending: 'Shuru hona baaki hai',
  running: 'Chal raha hai',
  waiting_confirmation: 'Aapki haan/na par ruka hai',
  waiting_external: 'Command gaya hai, report baaki hai — ho gaya nahi hai',
  paused: 'Ruka hua hai, aage badh sakta hai',
  done: 'Poora ho gaya',
  failed: 'Nahi ho paya',
  cancelled: 'Band kar diya gaya',
}

export const WORKFLOW_STEP_STATUS_LABELS: Record<WorkflowStepStatus, string> = {
  pending: 'Baaki hai',
  running: 'Chal raha hai',
  waiting_confirmation: 'Aapki haan/na ka intezaar hai',
  waiting_external: 'Command gaya hai, report baaki hai — ho gaya nahi hai',
  done: 'Ho gaya',
  failed: 'Nahi ho paya',
  cancelled: 'Band kar diya gaya',
}

export const DANGEROUS_ACTION_LABELS: Record<string, string> = {
  add_to_cart: 'Cart me daalna',
  purchase: 'Kharidna / order karna',
  send_email: 'Email bhejna',
  book_appointment: 'Appointment book karna',
  delete: 'Delete karna',
  create_reminder: 'Reminder banana',
  create_bill: 'Bill note karna',
  mark_bill_paid: 'Bill paid mark karna',
  create_travel_plan: 'Yatra plan banana',
  create_shortcut: 'Shortcut banana',
  run_shortcut: 'Saved shortcut chalana',
  create_scheduled_task: 'Scheduled task banana',
}

export const PENDING_TOOL_LABELS: Record<PendingActionTool, string> = {
  open_offer: 'Product kholna',
  scroll_to_reviews: 'Reviews tak scroll karna',
  capture_reviews: 'Reviews padhna',
  doctor_search: 'Doctor khojna',
}

/** Confirmation gate par khada step, agar koi hai. */
export function waitingConfirmationStep(
  workflow: WorkflowRead | null | undefined,
): WorkflowStepRead | null {
  if (!workflow) return null
  return (
    workflow.steps.find((step) => step.status === 'waiting_confirmation') || null
  )
}

/** pause_code ka imaandaar label — FRONTEND_REPORT_WAIT matlab command
 *  gaya hai, frontend ki report baaki hai, kaam ho gaya nahi hai. */
export function pauseCodeLabel(pauseCode: string | null | undefined): string | null {
  if (!pauseCode) return null
  if (pauseCode === 'FRONTEND_REPORT_WAIT') {
    return 'Command gaya hai, report baaki hai — ho gaya nahi hai (FRONTEND_REPORT_WAIT)'
  }
  return pauseCode
}

/** Workflow/step waiting_external hai ya nahi — done se kabhi confuse nahi. */
export const isWaitingExternal = (status: string): boolean =>
  status === 'waiting_external'

/** Auto-capture ka white-box note — backend jo bolta hai wahi dikhta
 *  hai; kuch seekha/mitaya na ho aur note bhi na ho to null. */
export function memoryCaptureNote(route: BrainRouteResponse): string | null {
  const note = route.memory_capture?.note
  return typeof note === 'string' && note.trim() ? note.trim() : null
}

/** Capture asal me hua (seekha/mitaya/saar) ya sirf sawaal/seema hai. */
export function memoryCaptureDone(route: BrainRouteResponse): boolean {
  const capture = route.memory_capture
  if (!capture) return false
  return capture.captured.length > 0
    || capture.forgotten.length > 0
    || capture.forgotten_all
    || capture.summary_updated
}
