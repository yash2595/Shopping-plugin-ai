/**
 * Pending-action polling/report wiring (Hissa D).
 *
 * Backend workflow browser-action tools (open_offer / scroll_to_reviews /
 * capture_reviews / doctor_search) khud execute nahi karta — wo pending
 * command banata hai (30 minute TTL) aur frontend visible browser me asal
 * me karke result report karta hai:
 *   GET  /v1/workflows/{id}/pending-actions?only_pending=true
 *   POST /v1/workflows/{id}/pending-actions/{action_id}/report
 *
 * Niyam:
 * - Nakli success kabhi nahi: har action ke baad page state padhkar verify,
 *   fail/timeout/expired par success=false wajah ke saath report.
 * - Ek command dobara nahi chalta (handled-id guard), chahe polling me
 *   wahi command phir dikhe. Report network par atke to sirf report retry
 *   hota hai, action kabhi repeat nahi hota.
 * - Polling seema ke saath: workflow active + command ki ummeed ho to tez
 *   (2s), khaali cycles par backoff (5s -> 30s), error par aur dheere
 *   (60s tak), tab hidden / consent band / browser bridge nahi to poll
 *   band jaisa (30s par sirf haalat check) — CPU/battery faltu nahi.
 * - Visible browser bridge (desktop/extension) na ho to command fail-report
 *   NAHI hota; wo backend par pending rehta hai taaki sahi jagah chal sake.
 */

import { ledgerEntry, type LedgerEntry, type SkillId } from '../skills/saarthiSkills.ts'
import {
  dedupeReviews, MAX_REVIEWS_CAPTURED, type PageActionHost,
} from './pageActionExecutor.ts'
import {
  isTerminalWorkflow, PENDING_TOOL_LABELS,
  type PendingActionRead, type PendingActionReport, type WorkflowRead,
} from '../types/workflow.ts'

export const POLL_FAST_MS = 2_000
export const POLL_IDLE_START_MS = 5_000
export const POLL_IDLE_MAX_MS = 30_000
export const POLL_ERROR_MAX_MS = 60_000
export const POLL_WAITING_MS = 15_000
export const EXECUTION_TIMEOUT_MS = 60_000
export const REPORT_ATTEMPTS = 3
const HANDLED_CAP = 500

export interface PendingActionApi {
  listPendingActions: (workflowId: string, onlyPending?: boolean) => Promise<PendingActionRead[]>
  reportPendingAction: (workflowId: string, actionId: string, report: PendingActionReport) => Promise<PendingActionRead>
  getWorkflow: (workflowId: string) => Promise<WorkflowRead>
  resumeWorkflow: (workflowId: string) => Promise<WorkflowRead>
}

/** PageActionHost + seedha URL kholna (backend command ka exact https URL). */
export interface PendingActionHost extends PageActionHost {
  navigate?: (url: string) => Promise<{ success: boolean; message: string }>
}

export interface PendingActionPollerOptions {
  api: PendingActionApi
  host: () => PendingActionHost
  emit: (entry: LedgerEntry) => void
  onWorkflow?: (workflow: WorkflowRead) => void
  /** Consent + panel + bridge: false ho to poll/execute/report kuch nahi. */
  enabled?: () => boolean
  /** User ka dusra page kaam chal raha hai to command rukega, takrayega nahi. */
  busy?: () => boolean
  /** Document visible hai ya nahi; hidden par polling so jaati hai. */
  visible?: () => boolean
  /** capture_reviews ke liye analysis permission. */
  analysisConsent?: () => boolean
  now?: () => number
  setTimer?: (fn: () => void, ms: number) => unknown
  clearTimer?: (handle: unknown) => void
  wait?: (ms: number) => Promise<void>
}

const skillFor = (tool: string): SkillId => (tool === 'doctor_search' ? 'health' : 'page')

function safeHttpsUrl(raw: unknown): string | null {
  if (typeof raw !== 'string' || !raw) return null
  try {
    const url = new URL(raw)
    if (url.protocol !== 'https:' || url.username || url.password) return null
    return url.href
  } catch {
    return null
  }
}

/** Origin + pathname match (query/fragment tracking ho sakta hai, wo match nahi maangte). */
function samePage(a: string, b: string): boolean {
  try {
    const left = new URL(a)
    const right = new URL(b)
    const path = (value: string) => value.replace(/\/+$/, '') || '/'
    return left.origin === right.origin && path(left.pathname) === path(right.pathname)
  } catch {
    return false
  }
}

const pageLabel = (raw: string): string => {
  try {
    const url = new URL(raw)
    return `${url.origin}${url.pathname}`
  } catch {
    return 'dusra page'
  }
}

export class PendingActionPoller {
  private readonly options: Required<Omit<PendingActionPollerOptions, 'onWorkflow'>> &
    Pick<PendingActionPollerOptions, 'onWorkflow'>
  private workflowId: string | null = null
  private running = false
  private timer: unknown = null
  private cycleInFlight = false
  private wakeRequested = false
  private readonly handled = new Set<string>()
  private idleDelay = POLL_IDLE_START_MS
  private errorDelay = POLL_IDLE_START_MS
  private errorLedgerShown = false
  private lastWorkflow: WorkflowRead | null = null

  constructor(options: PendingActionPollerOptions) {
    this.options = {
      enabled: () => true,
      busy: () => false,
      visible: () => typeof document === 'undefined' || !document.hidden,
      analysisConsent: () => false,
      now: () => Date.now(),
      setTimer: (fn, ms) => setTimeout(fn, ms),
      clearTimer: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
      wait: (ms) => new Promise<void>((resolve) => setTimeout(resolve, ms)),
      ...options,
    }
  }

  get activeWorkflowId(): string | null {
    return this.running ? this.workflowId : null
  }

  /** Cycle (command execution/report) chal raha hai — user ka page kaam ruke. */
  get executing(): boolean {
    return this.cycleInFlight
  }

  /** Is workflow ke pending commands uthana shuru karo (turant pehla cycle). */
  start(workflowId: string): void {
    if (this.running && this.workflowId === workflowId) {
      this.wake()
      return
    }
    this.stopTimer()
    this.workflowId = workflowId
    this.running = true
    this.idleDelay = POLL_IDLE_START_MS
    this.errorDelay = POLL_IDLE_START_MS
    this.errorLedgerShown = false
    this.lastWorkflow = null
    this.schedule(0)
  }

  /** Polling band. Chal raha command/report beech me nahi rukta, par
   * consent band ho chuka ho to report bhi nahi jaata (enabled check). */
  stop(): void {
    this.running = false
    this.workflowId = null
    this.stopTimer()
  }

  /** Kuch badla hai (confirm/run/report) — agla cycle turant. */
  wake(): void {
    if (!this.running) return
    if (this.cycleInFlight) {
      this.wakeRequested = true
      return
    }
    this.schedule(0)
  }

  private stopTimer(): void {
    if (this.timer !== null) {
      this.options.clearTimer(this.timer)
      this.timer = null
    }
  }

  private schedule(ms: number): void {
    if (!this.running) return
    this.stopTimer()
    this.timer = this.options.setTimer(() => {
      this.timer = null
      void this.cycle()
    }, ms)
  }

  private say(phase: LedgerEntry['phase'], skill: SkillId, message: string): void {
    this.options.emit(ledgerEntry(phase, skill, message, this.options.now()))
  }

  private async cycle(): Promise<void> {
    if (!this.running || !this.workflowId || this.cycleInFlight) return
    const workflowId = this.workflowId
    this.cycleInFlight = true
    let nextDelay = POLL_FAST_MS
    try {
      nextDelay = await this.runCycle(workflowId)
    } catch {
      // runCycle apne errors khud sambhalta hai; ye sirf aakhri suraksha hai.
      nextDelay = POLL_IDLE_MAX_MS
    } finally {
      this.cycleInFlight = false
      if (this.running && this.workflowId === workflowId) {
        this.schedule(this.wakeRequested ? 0 : nextDelay)
        this.wakeRequested = false
      }
    }
  }

  private async runCycle(workflowId: string): Promise<number> {
    // Consent band / bridge nahi / tab hidden: kuch mat karo, dheere check.
    // Command fail-report bilkul nahi — wo sahi jagah ke liye pending rahe.
    if (!this.options.enabled() || !this.options.host().available) {
      return POLL_IDLE_MAX_MS
    }
    if (!this.options.visible()) return POLL_IDLE_MAX_MS
    if (this.options.busy()) return POLL_FAST_MS

    let pending: PendingActionRead[]
    try {
      pending = await this.options.api.listPendingActions(workflowId, true)
      this.errorDelay = POLL_IDLE_START_MS
      this.errorLedgerShown = false
    } catch (error) {
      if (!this.errorLedgerShown) {
        this.errorLedgerShown = true
        this.say('failed', 'page',
          `Backend se pending commands nahi mil paaye (${error instanceof Error ? error.message : 'jawab nahi aaya'}). Thodi der me dobara try karungi, koi action execute nahi hua.`)
      }
      const delay = this.errorDelay
      this.errorDelay = Math.min(POLL_ERROR_MAX_MS, this.errorDelay * 2)
      return delay
    }

    const fresh = pending.filter(
      (action) => action.status === 'pending' && !this.handled.has(action.id),
    )
    if (!fresh.length) {
      // Khaali cycle: backoff, aur kabhi-kabhi workflow ki haalat bhi
      // refresh taaki terminal/waiting-confirmation panel par sach dikhe.
      const delay = this.idleDelay
      this.idleDelay = Math.min(POLL_IDLE_MAX_MS, this.idleDelay * 2)
      if (!this.lastWorkflow || delay >= POLL_WAITING_MS) {
        const workflow = await this.refreshWorkflow(workflowId)
        if (workflow && isTerminalWorkflow(workflow.status)) {
          this.say(workflow.status === 'done' ? 'verified' : 'failed', 'page',
            workflow.status === 'done'
              ? 'Workflow poora ho gaya. Pending commands ki polling band kar di hai.'
              : `Workflow ${workflow.status === 'cancelled' ? 'band kar diya gaya' : 'poora nahi ho paya'}. Polling band kar di hai.`)
          this.running = false
          this.workflowId = null
          return POLL_IDLE_MAX_MS
        }
        if (workflow?.status === 'waiting_confirmation') return POLL_WAITING_MS
        // waiting_external par polling tez rakho: report baaki hai,
        // command aate hi uthna chahiye, done samajh kar rukna nahi hai.
        if (workflow?.status === 'waiting_external') return POLL_FAST_MS
      }
      return delay
    }

    this.idleDelay = POLL_IDLE_START_MS
    for (const action of fresh) {
      if (!this.running || this.workflowId !== workflowId) break
      if (!this.options.enabled()) break
      // Idempotent guard: execution shuru hote hi handled — ye command
      // is poller me dobara kabhi nahi chalega, report jo bhi ho.
      this.markHandled(action.id)
      const report = await this.executeCommand(action)
      await this.reportWithRetry(workflowId, action, report)
    }

    // Reports ke baad workflow ki asal haalat lo; steps bache hon aur koi
    // pending command/gate na ho to ek baar resume karke chain aage badhao
    // (jaise capture ke baad analyze). Resume loop nahi banta: har report
    // batch par zyada se zyada ek resume.
    const workflow = await this.refreshWorkflow(workflowId)
    if (!workflow) return POLL_FAST_MS
    if (isTerminalWorkflow(workflow.status)) {
      this.running = false
      this.workflowId = null
      return POLL_IDLE_MAX_MS
    }
    if (workflow.status === 'waiting_confirmation') return POLL_WAITING_MS
    if (workflow.pending_actions?.some((action) => action.status === 'pending' && !this.handled.has(action.id))) {
      return 0
    }
    const hasPendingStep = workflow.steps.some((step) => step.status === 'pending')
    // waiting_external: command gaya hai, report baaki hai — done bilkul
    // nahi. Report jaane ke baad bache steps resume se aage badhte hain.
    if (hasPendingStep && ['pending', 'running', 'paused', 'waiting_external'].includes(workflow.status)
        && this.options.enabled()) {
      try {
        const resumed = await this.options.api.resumeWorkflow(workflowId)
        this.lastWorkflow = resumed
        this.options.onWorkflow?.(resumed)
        if (isTerminalWorkflow(resumed.status)) {
          this.running = false
          this.workflowId = null
          return POLL_IDLE_MAX_MS
        }
        if (resumed.status === 'waiting_confirmation') return POLL_WAITING_MS
        if (resumed.pending_actions?.some((action) => action.status === 'pending')) return 0
      } catch (error) {
        this.say('failed', 'page',
          `Workflow aage badhana nahi ho paya (${error instanceof Error ? error.message : 'backend jawab nahi aaya'}). Jo report gaya hai wo gaya hai, kuch dobara execute nahi hoga.`)
        return POLL_WAITING_MS
      }
    }
    return POLL_FAST_MS
  }

  private markHandled(actionId: string): void {
    this.handled.add(actionId)
    while (this.handled.size > HANDLED_CAP) {
      const oldest = this.handled.values().next().value
      if (oldest === undefined) break
      this.handled.delete(oldest)
    }
  }

  private async refreshWorkflow(workflowId: string): Promise<WorkflowRead | null> {
    try {
      const workflow = await this.options.api.getWorkflow(workflowId)
      this.lastWorkflow = workflow
      this.options.onWorkflow?.(workflow)
      return workflow
    } catch {
      return null
    }
  }

  private async reportWithRetry(
    workflowId: string,
    action: PendingActionRead,
    report: PendingActionReport,
  ): Promise<void> {
    const label = PENDING_TOOL_LABELS[action.tool] || action.tool
    if (!this.options.enabled()) {
      this.say('failed', skillFor(action.tool),
        `"${label}" ka result backend ko report nahi kiya, kyunki permission band ho gayi hai. Command backend par samay-seema ke baad expire ho jayega; action dobara nahi chalega.`)
      return
    }
    let lastError: unknown = null
    for (let attempt = 1; attempt <= REPORT_ATTEMPTS; attempt++) {
      try {
        const saved = await this.options.api.reportPendingAction(workflowId, action.id, report)
        this.say(report.success ? 'verified' : 'failed', skillFor(action.tool),
          report.success
            ? `"${label}" ho gaya aur backend ko asal result report kar diya (haalat: ${saved.status}).`
            : `"${label}" nahi ho paya, aur wahi imaandaar fail backend ko report kar diya. Wajah: ${report.detail || 'page par kaam nahi hua'}`)
        return
      } catch (error) {
        lastError = error
        const status = (error as { statusCode?: number } | null)?.statusCode
        if (status === 409) {
          // Dobara report / expired / cancelled: backend ne purana result
          // surakshit rakha hai. Retry kabhi nahi, action dobara kabhi nahi.
          this.say('failed', skillFor(action.tool),
            `"${label}" ka report backend ne nahi liya — command pehle hi report/expire/band ho chuka hai (409). Kuch dobara execute nahi kiya.`)
          return
        }
        if (status === 404 || status === 422) {
          this.say('failed', skillFor(action.tool),
            `"${label}" ka report backend ne mana kar diya (${status}). Action dobara nahi chalega; workflow ki haalat panel me dekho.`)
          return
        }
        if (attempt < REPORT_ATTEMPTS) await this.options.wait(attempt * 1_000)
      }
    }
    this.say('failed', skillFor(action.tool),
      `"${label}" ka action ho chuka hai par report backend tak nahi pahuncha (${lastError instanceof Error ? lastError.message : 'network dikkat'}). Action dobara nahi chalega; command samay-seema ke baad expire ho sakta hai.`)
  }

  /** Ek command asal me karo; result hamesha imaandaar report shape me. */
  private async executeCommand(action: PendingActionRead): Promise<PendingActionReport> {
    const label = PENDING_TOOL_LABELS[action.tool] || action.tool
    const expiresAt = Date.parse(action.expires_at)
    const remaining = Number.isFinite(expiresAt) ? expiresAt - this.options.now() : EXECUTION_TIMEOUT_MS
    if (remaining <= 0) {
      this.say('failed', skillFor(action.tool),
        `Backend command "${label}" ki samay-seema khatm ho chuki thi, isliye execute nahi kiya.`)
      return {
        success: false,
        detail: 'Command ki samay-seema khatm ho gayi thi, isliye frontend ne execute nahi kiya. Step dobara chalao.',
      }
    }
    this.say('doing', skillFor(action.tool),
      `Backend se command mila — ${label}. Visible browser me asal me kar rahi hoon…`)
    const timeoutMs = Math.min(EXECUTION_TIMEOUT_MS, remaining)
    let timer: unknown = null
    try {
      const report = await Promise.race([
        this.executeTool(action),
        new Promise<PendingActionReport>((resolve) => {
          timer = this.options.setTimer(() => resolve({
            success: false,
            detail: `"${label}" samay par poora nahi hua (${Math.round(timeoutMs / 1000)} second ki seema), isliye success report nahi kar sakti. Kuch aadha hua ho to screen par dikhega.`,
          }), timeoutMs)
        }),
      ])
      return { ...report, detail: report.detail?.slice(0, 500) }
    } catch (error) {
      return {
        success: false,
        detail: `"${label}" nahi ho paya — ${error instanceof Error ? error.message : 'page se jawab nahi aaya'}`.slice(0, 500),
      }
    } finally {
      if (timer !== null) this.options.clearTimer(timer)
    }
  }

  private async navigateIfNeeded(
    host: PendingActionHost,
    targetUrl: string | null,
  ): Promise<{ ok: boolean; detail?: string; currentUrl: string }> {
    const before = await host.observe()
    if (!targetUrl || samePage(before.url, targetUrl)) {
      return { ok: true, currentUrl: before.url }
    }
    if (!host.navigate) {
      return {
        ok: false, currentUrl: before.url,
        detail: `Sahi page (${pageLabel(targetUrl)}) kholne ka raasta is browser me available nahi hai.`,
      }
    }
    const result = await host.navigate(targetUrl)
    const after = await host.observe()
    if (!result.success || !samePage(after.url, targetUrl)) {
      return {
        ok: false, currentUrl: after.url,
        detail: `Sahi page khulna verify nahi ho paya — abhi ${pageLabel(after.url)} par ho.`,
      }
    }
    return { ok: true, currentUrl: after.url }
  }

  private async executeTool(action: PendingActionRead): Promise<PendingActionReport> {
    const host = this.options.host()
    const command = action.command || {}

    if (action.tool === 'open_offer') {
      const url = safeHttpsUrl(command.url)
      if (!url) {
        return { success: false, detail: 'Kholne ke liye koi surakshit https link command me nahi tha, isliye kuch nahi khola.' }
      }
      const title = typeof command.title === 'string' && command.title ? command.title.slice(0, 120) : 'chuna product'
      const before = await host.observe()
      if (samePage(before.url, url)) {
        return {
          success: true, opened_url: before.url,
          detail: `"${title}" wala page pehle se khula tha, screen par check kar liya.`,
        }
      }
      if (!host.navigate) {
        return { success: false, detail: 'Visible browser me page kholne ka raasta available nahi hai (desktop app ya extension chahiye).' }
      }
      const result = await host.navigate(url)
      const after = await host.observe()
      if (!result.success || !samePage(after.url, url)) {
        return {
          success: false,
          detail: `"${title}" khulna verify nahi ho paya — abhi ${pageLabel(after.url)} par ho, isliye success report nahi karungi.`,
        }
      }
      return {
        success: true, opened_url: after.url,
        detail: `"${title}" khul gaya, screen par check kar liya.`,
      }
    }

    if (action.tool === 'scroll_to_reviews') {
      const moved = await this.navigateIfNeeded(host, safeHttpsUrl(command.url))
      if (!moved.ok) return { success: false, reviews_visible: false, detail: moved.detail }
      const context = await host.observe()
      const result = await host.pageAction('scroll_to_reviews', context)
      if (!result.success || !result.found) {
        return {
          success: false, reviews_visible: false,
          detail: result.error || 'Is page par reviews section nahi mila, isliye reviews dikhne ka daava nahi kar sakti.',
        }
      }
      return {
        success: true, reviews_visible: true,
        detail: `Reviews section screen par dikh gaya${result.label ? ` (${result.label})` : ''}, check kar liya.`,
      }
    }

    if (action.tool === 'capture_reviews') {
      if (!this.options.analysisConsent()) {
        return { success: false, detail: 'Reviews padhne ki izaazat (Shopping analysis ki izaazat) band hai, isliye reviews capture nahi kiye.' }
      }
      const moved = await this.navigateIfNeeded(host, safeHttpsUrl(command.url))
      if (!moved.ok) return { success: false, detail: moved.detail }
      const maxReviews = Math.max(1, Math.min(
        MAX_REVIEWS_CAPTURED,
        Math.floor(Number(command.max_reviews)) || MAX_REVIEWS_CAPTURED,
      ))
      // Reviews load hon isliye pehle section tak jao; na mile to jo cards
      // loaded hain wahi capture try karo — dono haalat me sach report hoga.
      let context = await host.observe()
      await host.pageAction('scroll_to_reviews', context).catch(() => null)
      context = await host.observe()
      const capture = await host.pageAction('capture_reviews', context)
      if (!capture.success) {
        return { success: false, detail: capture.error || 'Page se reviews padhna nahi ho paya.' }
      }
      const { unique } = dedupeReviews(capture.reviews || [])
      const reviews = unique
        .filter((review) => Number.isInteger(review.rating) && review.rating >= 1 && review.rating <= 5 && review.text.trim())
        .slice(0, maxReviews)
        .map((review) => ({ rating: review.rating, text: review.text.trim().slice(0, 5_000) }))
      if (!reviews.length) {
        return { success: false, detail: 'Is page par ek bhi padhne layak review card nahi mila, isliye khaali capture success nahi bolungi.' }
      }
      return {
        success: true,
        reviews,
        detail: `${reviews.length} reviews page se capture hue (seema ${maxReviews}; ye sample hai, site ke saare reviews nahi).`,
      }
    }

    if (action.tool === 'doctor_search') {
      const query = typeof command.query === 'string' ? command.query.trim().slice(0, 300) : ''
      if (!query) {
        return { success: false, detail: 'Doctor khoj ke liye kya dhoondhna hai, command me saaf nahi tha.' }
      }
      const area = typeof command.area === 'string' ? command.area.trim().slice(0, 200) : ''
      const searchText = area ? `${query} near ${area}` : query
      const mapsUrl = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(searchText)}`
      if (!host.navigate) {
        return { success: false, detail: 'Visible browser me doctor khoj ka page kholne ka raasta available nahi hai.' }
      }
      const result = await host.navigate(mapsUrl)
      const after = await host.observe()
      let onMaps = false
      try {
        const parsed = new URL(after.url)
        onMaps = /(^|\.)google\.[a-z.]+$/.test(parsed.hostname) && parsed.pathname.startsWith('/maps')
      } catch { onMaps = false }
      if (!result.success || !onMaps) {
        return { success: false, detail: 'Doctor khoj ka page khulna verify nahi ho paya, isliye koi doctor result report nahi kar sakti.' }
      }
      if (!this.options.analysisConsent()) {
        return {
          success: false,
          detail: `Doctor khoj ka page screen par khol diya hai ("${searchText.slice(0, 120)}"), lekin page ke results padhne ki permission band hai, isliye list backend ko report nahi kar sakti. Options screen par dekh lo.`,
        }
      }
      const maxResults = Math.max(1, Math.min(20, Math.floor(Number(command.max_results)) || 20))
      const context = await host.observe()
      const capture = await host.pageAction('capture_doctors', context)
      const doctors = (capture.doctors || [])
        .filter((doctor) => doctor && typeof doctor.name === 'string' && doctor.name.trim())
        .slice(0, maxResults)
        .map((doctor) => ({
          name: doctor.name.trim().slice(0, 200),
          specialty: doctor.specialty?.trim().slice(0, 200) || null,
          area: doctor.area?.trim().slice(0, 200) || null,
          rating: typeof doctor.rating === 'number' && doctor.rating >= 0 && doctor.rating <= 5 ? doctor.rating : null,
          rating_count: Number.isInteger(doctor.rating_count) && (doctor.rating_count as number) >= 0 ? doctor.rating_count : null,
          distance_text: doctor.distance_text?.trim().slice(0, 50) || null,
          source_url: safeHttpsUrl(doctor.source_url),
        }))
      if (!capture.success || !doctors.length) {
        return {
          success: false,
          detail: `Doctor khoj ka page screen par khol diya hai ("${searchText.slice(0, 120)}"), lekin page par ek bhi padhne layak doctor result card nahi mila, isliye khaali list ko success nahi bolungi. Options screen par dekh lo, ya page load hone par dobara bolo.`,
        }
      }
      return {
        success: true,
        doctors,
        detail: `${doctors.length} doctor result page par dikhe wahi capture karke backend ko bheje (seema ${maxResults}; rating/distance sirf page par tha tabhi liya, kuch invent nahi kiya).`,
      }
    }

    return { success: false, detail: `Ye command (${action.tool}) frontend samajh nahi paya, isliye execute nahi kiya.` }
  }
}
