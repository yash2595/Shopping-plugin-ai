import { planConversation, safeConversationUrl, describeBrowserCommand, type BrowserCommand } from '../utils/browserConversation.ts'
import { retailerProfile, type ShoppingListing } from '../utils/offerExtractor.ts'
import type { ClaimedRuntimeWork, RuntimeReceipt, RuntimeReply, RuntimeTarget, RuntimeWork, RuntimeProduct } from '../types/assistant.ts'

export interface NavigationContext { tabId: string; url: string; target: RuntimeTarget }
export interface NavigationRunSnapshot {
  run_id: string; status: 'planned' | 'executing' | 'paused' | 'completed' | 'cancelled' | 'failed';
  message: string; can_resume: boolean;
  steps: { step_id: string; command: BrowserCommand; status: 'pending' | 'executing' | 'completed' | 'failed' | 'unknown' }[];
}
export interface NavigationExecutor {
  observe: () => Promise<NavigationContext>
  execute: (command: BrowserCommand, before: NavigationContext, stepId: string) => Promise<{ success: boolean; message: string }>
  stop: () => void
  changed: (run: NavigationRunSnapshot) => void
  observed?: (context: NavigationContext) => void
}
const visible = (context: NavigationContext) => context.target.active && context.target.window_focused
const sameDocument = (a: NavigationContext, b: NavigationContext) => a.tabId === b.tabId && a.url === b.url && a.target.document_id === b.target.document_id && a.target.tab_id === b.target.tab_id
export function validateNavigationCommands(commands: readonly BrowserCommand[]): BrowserCommand[] {
  if (!commands.length || commands.length > 8) throw new Error('A browser plan needs one to eight steps.')
  return commands.map((step) => {
    const required: Record<string, string[]> = { navigate: ['kind', 'url'], open_result: ['kind', 'index'], switch: ['kind', 'tabId'], back: ['kind'], forward: ['kind'], reload: ['kind'], scroll_down: ['kind'], scroll_up: ['kind'] }
    if (!required[step.kind] || Object.keys(step).sort().join() !== required[step.kind].sort().join()) throw new Error('Unsupported browser plan arguments.')
    if (step.kind === 'navigate' && safeConversationUrl(step.url) !== step.url) throw new Error('Unsafe navigation destination.')
    if (step.kind === 'open_result' && (!Number.isInteger(step.index) || step.index < 1 || step.index > 5)) throw new Error('Invalid result number.')
    if (step.kind === 'switch' && !/^[a-zA-Z0-9_.:-]{1,100}$/.test(step.tabId)) throw new Error('Invalid tab identity.')
    return Object.freeze({ ...step })
  })
}
function verified(command: BrowserCommand, before: NavigationContext, after: NavigationContext): boolean {
  if (!visible(after)) return false
  if (command.kind === 'switch') return after.tabId === command.tabId
  if (after.tabId !== before.tabId || after.target.tab_id !== before.target.tab_id) return false
  if (command.kind === 'navigate') {
    const expected = new URL(command.url), actual = new URL(after.url)
    return after.target.document_id !== before.target.document_id && expected.origin === actual.origin && expected.pathname === actual.pathname &&
      [...expected.searchParams].every(([key, value]) => actual.searchParams.get(key) === value)
  }
  if (command.kind === 'open_result') {
    const source = new URL(before.url), actual = new URL(after.url)
    return actual.origin === source.origin && retailerProfile(actual.href)?.search === false && after.target.document_id !== before.target.document_id
  }
  if (command.kind === 'scroll_down' || command.kind === 'scroll_up') return sameDocument(before, after)
  if (command.kind === 'reload') return before.url === after.url && before.target.document_id !== after.target.document_id
  return after.target.document_id !== before.target.document_id
}

/** One serial controller for rule/model plans. No retries, selectors or model prose. */
export class NavigationOrchestrator {
  private run: NavigationRunSnapshot | null = null
  private expected: NavigationContext | null = null
  private executor: NavigationExecutor | null = null
  private epoch = 0
  private paused = false
  private deadline = 0
  private active = false
  private activeEpoch = -1
  private clock: () => number
  private maxDurationMs: number
  constructor(clock: () => number = Date.now, maxDurationMs = 120000) { this.clock = clock; this.maxDurationMs = maxDurationMs }
  private publish() {
    if (this.run) this.executor?.changed(structuredClone(this.run))
  }
  snapshot() { return this.run ? structuredClone(this.run) : null }
  async start(commands: readonly BrowserCommand[], executor: NavigationExecutor): Promise<NavigationRunSnapshot> {
    const safe = validateNavigationCommands(commands)
    this.cancel()
    this.executor = executor; this.expected = null; this.paused = false
    const id = crypto.randomUUID()
    this.run = { run_id: id, status: 'planned', can_resume: false, message: 'Navigation plan ready.',
      steps: safe.map((command, index) => ({ step_id: `${id}:${index}`, command, status: 'pending' })) }
    this.deadline = this.clock() + this.maxDurationMs
    this.publish()
    return this.drive(this.epoch)
  }
  pause() { this.paused = true }
  cancel() {
    this.epoch++
    if (this.run && ['planned', 'executing', 'paused'].includes(this.run.status)) this.executor?.stop()
    if (this.run && ['planned', 'executing', 'paused'].includes(this.run.status)) {
      for (const step of this.run.steps) if (step.status === 'executing') step.status = 'unknown'
      this.run.status = 'cancelled'; this.run.can_resume = false; this.run.message = 'Browser plan cancelled; remaining steps will not run.'; this.publish()
    }
  }
  async resume(): Promise<NavigationRunSnapshot | null> {
    if (!this.run || this.run.status !== 'paused' || !this.run.can_resume || this.active) return this.snapshot()
    this.paused = false
    return this.drive(this.epoch)
  }
  private async drive(epoch: number): Promise<NavigationRunSnapshot> {
    const run = this.run!, executor = this.executor!
    this.active = true; this.activeEpoch = epoch
    try {
      for (const step of run.steps) {
        if (step.status === 'completed') continue
        if (epoch !== this.epoch) return structuredClone(run)
        if (this.clock() >= this.deadline) throw new Error('Navigation plan expired. Start a fresh request.')
        const before = await executor.observe()
        if (epoch !== this.epoch) return structuredClone(run)
        if (this.paused || !visible(before) || this.expected && !sameDocument(this.expected, before)) {
          this.expected ??= before
          run.status = 'paused'; run.can_resume = sameDocument(this.expected, before)
          run.message = this.expected && !sameDocument(this.expected, before) ? 'The browser target changed. Check the page and start a fresh request.' : 'Browser plan paused. Bring the same tab to the foreground, then Resume.'
          this.publish(); return structuredClone(run)
        }
        this.expected = before
        step.status = 'executing'; run.status = 'executing'; run.can_resume = false
        run.message = 'Executing one browser step and waiting for evidence.'; this.publish()
        let timer: ReturnType<typeof setTimeout> | undefined
        try {
          const outcome = await Promise.race([executor.execute(step.command, before, step.step_id),
            new Promise<never>((_resolve, reject) => { timer = setTimeout(() => reject(new Error('Navigation timed out; its result is unconfirmed.')), Math.min(31000, this.deadline - this.clock())) })])
          if (epoch !== this.epoch) return structuredClone(run)
          if (this.clock() >= this.deadline) throw new Error('Navigation plan expired; its last result is unconfirmed.')
          if (!outcome.success) { step.status = 'failed'; throw new Error(outcome.message) }
          const after = await executor.observe()
          if (epoch !== this.epoch) return structuredClone(run)
          if (!verified(step.command, before, after)) {
            step.status = 'unknown'; run.status = 'paused'; run.can_resume = false
            run.message = 'Navigation outcome could not be verified. Check the page and start a fresh request.'
            this.publish(); return structuredClone(run)
          }
          step.status = 'completed'; this.expected = after
          executor.observed?.(after); this.publish()
        } finally { if (timer) clearTimeout(timer) }
      }
      run.status = 'completed'; run.can_resume = false; run.message = 'Browser plan completed and each step was verified.'; this.publish()
    } catch (error) {
      if (epoch === this.epoch) {
        const pending = run.steps.find((step) => step.status === 'executing')
        if (pending) pending.status = 'unknown'
        run.status = 'failed'; run.can_resume = false; run.message = error instanceof Error ? error.message : 'Browser plan failed.'
        executor.stop(); this.publish()
      }
    } finally { if (this.activeEpoch === epoch) this.active = false }
    return structuredClone(run)
  }
}

export function localNavigationPlan(message: string, tabs: { id: string; title: string; url: string }[], activeTabId: string, pendingSearch?: string): BrowserCommand[] | null {
  if (/\b(do not|dont|don't|mat|nahi|buy|checkout|pay|delete|login|purchase)\b|नहीं|मत/i.test(message)) return null
  const pieces = message.split(/\s*(?:;|\band then\b|\bthen\b|\baur phir\b|\bphir\b|और फिर|\s+और\s+|\s+aur\s+|\s+and\s+(?=(?:open|search|find|go|scroll|reload|refresh)\b))\s*/i)
  if (!pieces.length || pieces.length > 8) return null
  const commands: BrowserCommand[] = []
  let currentSite: 'amazon' | 'flipkart' | 'google' | null = null
  let plannedTabId = activeTabId
  for (const part of pieces) {
    const plan = planConversation(part, tabs, pieces.length === 1 ? pendingSearch : undefined, plannedTabId)
    if (plan.command) {
      commands.push(plan.command)
      if (plan.command.kind === 'switch') { plannedTabId = plan.command.tabId; currentSite = null }
      if (plan.command.kind === 'navigate') { const host = new URL(plan.command.url).hostname; currentSite = host.includes('amazon.in') ? 'amazon' : host.includes('flipkart.com') ? 'flipkart' : host.includes('google.com') ? 'google' : null }
    } else if (plan.pendingSearch && currentSite) {
      const bases = { amazon: 'https://www.amazon.in/s?k=', flipkart: 'https://www.flipkart.com/search?q=', google: 'https://www.google.com/search?q=' }
      commands.push({ kind: 'navigate', url: bases[currentSite] + encodeURIComponent(plan.pendingSearch) })
    } else return null
  }
  try { return validateNavigationCommands(commands) } catch { return null }
}


interface RuntimeWorkApi {
  getAiWork: (conversationId: string) => Promise<RuntimeWork[]>
  claimAiWork: (conversationId: string, dispatchId: string, claim: { claim_id: string; expected_version: number; target: RuntimeTarget; origin: string }) => Promise<ClaimedRuntimeWork>
  submitAiReceipt: (conversationId: string, dispatchId: string, receipt: RuntimeReceipt) => Promise<RuntimeReply>
}
interface CapturedProduct {
  url: string; document_id: string; captured_at: string; retailer: string; retailer_product_id: string;
  title: string; price: string; currency: string; availability: string; specs?: Record<string, string>
  reviews?: { text: string }[]; offer_terms?: string[]; list_price?: string | null; list_price_currency?: string | null
}
export interface RuntimeReadExecutor {
  replied?: (reply: RuntimeReply) => void
  searchOffers?: (tabId: string) => Promise<{ success: boolean; document_id?: string; offers?: Record<string, unknown>[]; candidates?: string[]; listings?: ShoppingListing[] }>
  observe: () => Promise<NavigationContext>
  capture: (tabId: string) => Promise<{ success: boolean; snapshot?: CapturedProduct; error?: string }>
  navigate: (url: string, before: NavigationContext, stepId: string) => Promise<{ success: boolean; message: string }>
  alive: () => boolean
  progress?: (message: string, dispatchId: string, status: 'executing' | 'completed' | 'failed') => void
}
export function capturedRuntimeProduct(capture: CapturedProduct): RuntimeProduct {
  const knownPrice = /^\d{1,12}(?:\.\d{1,2})?$/.test(capture.price) && Number(capture.price) > 0 && /^[A-Z]{3}$/.test(capture.currency)
  return { product_id: `${capture.retailer}:${capture.retailer_product_id}`.slice(0, 100), snapshot_id: crypto.randomUUID(),
    document_id: capture.document_id, title: capture.title, observed_at: capture.captured_at,
    price: knownPrice ? capture.price : null, currency: knownPrice ? capture.currency : null,
    in_stock: capture.availability === 'in_stock' ? true : capture.availability === 'out_of_stock' ? false : null,
    specs: capture.specs || {}, variants: [], selected_variant_id: null }
}
const runtimeClaims = new Map<string, string>()
/** Drain owned durable work serially. A missing site adapter is a failed receipt, never ignored work. */
export async function drainRuntimeNavigation(api: RuntimeWorkApi, initial: RuntimeReply, executor: RuntimeReadExecutor): Promise<{ reply: RuntimeReply; note?: string }> {
  let reply = initial
  let note: string | undefined
  let detailReads = 0
  const deadline = Date.now() + 600000
  const pendingActivity = new Set<string>()
  const progress = (message: string, id: string, status: 'executing' | 'completed' | 'failed') => {
    if (status === 'executing') pendingActivity.add(id)
    else pendingActivity.delete(id)
    executor.progress?.(message, id, status)
  }
  try {
    for (let step = 0; step < 32 && reply.work_ids.length; step++) {
      if (!executor.alive()) return { reply, note: 'Browser work stopped before dispatch.' }
      const available = await api.getAiWork(reply.conversation_id)
      const work = available.find((item) => reply.work_ids.includes(item.dispatch_id))
      if (!work) return { reply, note: 'No dispatch is available. Check the conversation before continuing.' }
      if (Date.now() >= Math.min(deadline, Date.parse(work.deadline_at))) return { reply, note: 'Search time limit reached. Remaining stores are unconfirmed; request fresh prices to continue.' }
      if (work.status === 'claimed') return { reply, note: 'An earlier browser attempt is unconfirmed and will not be repeated. Wait for its deadline, then request fresh prices, or Stop the task.' }
      const before = await executor.observe()
      if (!executor.alive() || !visible(before)) return { reply, note: 'Pending work needs the same foreground browser tab. Nothing was executed.' }
      const key = reply.conversation_id + ':' + work.dispatch_id
      if (runtimeClaims.has(key)) return { reply, note: 'This work was already attempted. Check or cancel the pending conversation; it will not be replayed.' }
      if (runtimeClaims.size >= 500) return { reply, note: 'Browser work journal is full. Stop pending work and restart before a new request.' }
      const claimId = crypto.randomUUID()
      runtimeClaims.set(key, claimId)
      const claimed = await api.claimAiWork(reply.conversation_id, work.dispatch_id, { claim_id: claimId, expected_version: reply.version, target: before.target, origin: new URL(before.url).origin })
      if (!executor.alive()) return { reply, note: 'Claimed work stopped before browser execution.' }
      progress('Checking claimed read-only browser work.', work.dispatch_id, 'executing')
      const receipt: RuntimeReceipt = { event_id: crypto.randomUUID(), expected_version: reply.version, claim_token: claimed.claim_token, origin: new URL(before.url).origin }
      if (claimed.kind === 'browser') {
        const tool = (claimed.work.tool as { name?: string } | undefined)?.name
        if (tool === 'read_product' || tool === 'read_specs') {
          progress('Reading product facts on the current visible page.', work.dispatch_id, 'executing')
          const capture = await executor.capture(before.tabId)
          const after = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Capture stopped; no result was submitted.' }
          if (capture.success && capture.snapshot && sameDocument(before, after) && visible(after) && capture.snapshot.document_id === after.target.document_id) {
            receipt.browser = { outcome: 'observed', target: after.target, observed_at: capture.snapshot.captured_at, product: capturedRuntimeProduct(capture.snapshot) }
          } else receipt.browser = { outcome: 'failed', target: before.target, observed_at: new Date().toISOString(), error_code: 'PRODUCT_READ_UNAVAILABLE' }
        } else {
          receipt.browser = { outcome: 'failed', target: before.target, observed_at: new Date().toISOString(), error_code: 'READ_ONLY_EXECUTOR' }
          note = 'This browser executor does not click cart, variant or purchase controls.'
        }
      } else if (claimed.kind === 'navigation') {
        const offer = claimed.work.offer as { url?: string; identity?: { brand: string; model: string; condition: string; attributes: Record<string, string> } } | undefined
        const url = offer?.url
        let after = before
        let capture: Awaited<ReturnType<RuntimeReadExecutor['capture']>> | null = null
        if (url && safeConversationUrl(url) === url) {
          progress(describeBrowserCommand({ kind: 'navigate', url }) + ' and verify its exact variant.', work.dispatch_id, 'executing')
          const result = await executor.navigate(url, before, work.dispatch_id)
          if (!executor.alive()) return { reply, note: 'Navigation stopped; its result is unconfirmed.' }
          after = await executor.observe()
          if (result.success && verified({ kind: 'navigate', url }, before, after)) capture = await executor.capture(after.tabId)
        }
        const specs = capture?.snapshot?.specs || {}
        const lower = Object.fromEntries(Object.entries(specs).map(([key, value]) => [key.toLowerCase(), value]))
        let identity = { brand: lower.brand, model: lower.model || lower['model name'] || lower['model number'], condition: lower.condition,
          attributes: Object.fromEntries(Object.keys(offer?.identity?.attributes || {}).map((key) => [key, lower[key.toLowerCase()]])) }
        const normalize = (value: unknown) => typeof value === 'string' ? value.trim().toLowerCase().replace(/\s+/g, ' ') : null
        let matches = offer?.identity && ['brand', 'model', 'condition'].every((key) => normalize(identity[key as 'brand']) && normalize(identity[key as 'brand']) === normalize(offer.identity![key as 'brand'])) &&
          Object.entries(offer.identity.attributes).every(([key, value]) => normalize(identity.attributes[key]) === normalize(value))
        let product = capture?.success && capture.snapshot && capture.snapshot.document_id === after.target.document_id ? capturedRuntimeProduct(capture.snapshot) : null
        let observedAt = capture?.snapshot?.captured_at
        if (!matches && url && offer?.identity && executor.searchOffers && retailerProfile(after.url)?.search === false) {
          const structured = await executor.searchOffers(after.tabId)
          const checked = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Offer verification stopped.' }
          if (structured.success && structured.document_id === after.target.document_id && sameDocument(after, checked) && visible(checked)) {
            const actual = structured.offers?.find((item) => item.url === url)
            const details = actual?.identity as typeof offer.identity | undefined
            if (actual && details && ['brand', 'model', 'condition'].every((key) => normalize(details[key as 'brand']) && normalize(details[key as 'brand']) === normalize(offer.identity![key as 'brand'])) &&
                details.attributes && Object.entries(offer.identity.attributes).every(([key, value]) => normalize(details.attributes[key]) === normalize(value)) &&
                typeof actual.price === 'string' && /^\d{1,12}(?:\.\d{1,2})?$/.test(actual.price) && typeof actual.currency === 'string' && /^[A-Z]{3}$/.test(actual.currency) && typeof actual.snapshot_id === 'string' && typeof actual.observed_at === 'string') {
              identity = details; matches = true; observedAt = actual.observed_at
              product = { product_id: String(actual.offer_id), snapshot_id: actual.snapshot_id, document_id: after.target.document_id,
                title: `${details.brand} ${details.model}`, observed_at: actual.observed_at, price: actual.price, currency: actual.currency,
                in_stock: typeof actual.in_stock === 'boolean' ? actual.in_stock : null, specs: { brand: details.brand, model: details.model, condition: details.condition, ...details.attributes }, variants: [], selected_variant_id: null }
            }
          }
        }
        const final = await executor.observe()
        if (!executor.alive()) return { reply, note: 'Offer verification stopped before receipt.' }
        receipt.origin = new URL(after.url).origin
        if (product && matches && observedAt && sameDocument(after, final) && visible(final)) {
          receipt.navigation = { status: 'opened', observed_at: observedAt, url,
            target: final.target, identity: { ...identity, condition: normalize(identity.condition) }, product }
        } else {
          receipt.navigation = { status: 'failed', observed_at: new Date().toISOString() }
          note = 'The destination could not be verified against the selected offer identity. No product-match claim was made.'
        }
      } else {
        const url = claimed.work.url
        const searchActivity = work.dispatch_id + ':search'
        const searchDescription = typeof url === 'string' && safeConversationUrl(url) === url ? describeBrowserCommand({ kind: 'navigate', url }) : 'Store search'
        if (typeof url === 'string' && safeConversationUrl(url) === url) progress(searchDescription, searchActivity, 'executing')
        let after = before
        let verifiedLoad = false
        if (typeof url === 'string' && safeConversationUrl(url) === url) {
          const result = await executor.navigate(url, before, work.dispatch_id)
          if (!executor.alive()) return { reply, note: 'Search navigation stopped.' }
          after = await executor.observe()
          verifiedLoad = result.success && verified({ kind: 'navigate', url }, before, after)
        }
        progress(searchDescription + (verifiedLoad ? ' · page load verified.' : ' · page load unconfirmed.'), searchActivity, verifiedLoad ? 'completed' : 'failed')
        const captureActivity = work.dispatch_id + ':capture'
        if (verifiedLoad) progress('Reading the visible store page for prices, variants and offer terms.', captureActivity, 'executing')
        const captured = verifiedLoad && executor.searchOffers ? await executor.searchOffers(after.tabId) : null
        let final = await executor.observe()
        if (!executor.alive()) return { reply, note: 'Search capture stopped before receipt submission.' }
        let stable = !!(captured?.success && captured.document_id === after.target.document_id && sameDocument(after, final) && visible(final))
        if (verifiedLoad) progress(stable ? 'Store-page capture verified against the open document.' : 'Store-page capture could not be verified.', captureActivity, stable ? 'completed' : 'failed')
        const offers = stable && Array.isArray(captured?.offers) && captured.offers.length <= 20 ? [...captured.offers] : []
        const listings = stable && Array.isArray(captured?.listings) ? [...captured.listings].slice(0, 3) : []
        const searchOrigin = new URL(after.url).origin
        const candidates = stable && Array.isArray(captured?.candidates) ? [...new Set(captured.candidates)].slice(0, 3) : []
        const discovery = !!reply.market_result?.discovery
        let storeDetailReads = 0
        for (const candidate of candidates) {
          if (!executor.alive()) return { reply, note: 'Product detail verification stopped.' }
          if (storeDetailReads >= 3 || Date.now() >= Math.min(deadline, Date.parse(work.deadline_at))) break
          if (typeof candidate !== 'string' || safeConversationUrl(candidate) !== candidate || new URL(candidate).origin !== searchOrigin ||
              !retailerProfile(candidate) || retailerProfile(candidate)!.search) continue
          // Recheck the preceding observed document before every additional effect.
          const source = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Product detail verification stopped.' }
          if (!sameDocument(final, source) || !visible(source)) { stable = false; break }
          detailReads++; storeDetailReads++
          const detailActivity = `${work.dispatch_id}:detail:${detailReads}`
          progress(describeBrowserCommand({ kind: 'navigate', url: candidate }) + ' — observed result; checking exact product details.', detailActivity, 'executing')
          const loaded = await executor.navigate(candidate, source, `${work.dispatch_id}:detail:${detailReads}`)
          if (!executor.alive()) return { reply, note: 'Product detail navigation stopped.' }
          after = await executor.observe()
          if (!loaded.success || !verified({ kind: 'navigate', url: candidate }, source, after)) {
            progress('Observed product page load could not be verified.', detailActivity, 'failed')
            stable = false; break
          }
          const detail = await executor.searchOffers!(after.tabId)
          final = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Product detail capture stopped.' }
          if (!sameDocument(after, final) || !visible(final)) {
            progress('Product page changed; its details are unconfirmed.', detailActivity, 'failed')
            stable = false; break
          }
          let personalFacts = false
          if (discovery) {
            progress('Reading this product’s specifications, review samples and public offer conditions for your preferences.', detailActivity, 'executing')
            const read = await executor.capture(after.tabId)
            final = await executor.observe()
            if (!executor.alive()) return { reply, note: 'Personal product capture stopped.' }
            if (!sameDocument(after, final) || !visible(final)) { stable = false; break }
            const snapshot = read.success ? read.snapshot : undefined
            const snapshotUrl = snapshot && safeConversationUrl(snapshot.url)
            if (snapshot && snapshot.document_id === final.target.document_id && snapshotUrl &&
                new URL(snapshotUrl).origin === new URL(candidate).origin && new URL(snapshotUrl).pathname === new URL(candidate).pathname &&
                /^\d{1,12}(?:\.\d{1,2})?$/.test(snapshot.price) && Number(snapshot.price) > 0 && /^[A-Z]{3}$/.test(snapshot.currency)) {
              const compact = (text: string, limit: number) => Array.from(text.trim()).slice(0, limit).join('')
              const specs = Object.fromEntries(Object.entries(snapshot.specs || {}).filter(([key, value]) => key.trim() && value.trim() && !['__proto__', 'constructor', 'prototype'].includes(key.toLowerCase())).slice(0, 20).map(([key, value]) => [compact(key, 80), compact(value, 240)]))
              const enriched: ShoppingListing = { url: candidate, title: compact(snapshot.title, 500), price: snapshot.price, currency: snapshot.currency, observed_at: snapshot.captured_at,
                details: { document_id: snapshot.document_id, specs,
                  review_snippets: (snapshot.reviews || []).filter((item) => item.text.trim() && Array.from(item.text).length <= 360).slice(0, 3).map((item) => item.text.trim()),
                  offer_terms: (snapshot.offer_terms || []).filter((term) => term.trim() && Array.from(term).length <= 500).slice(0, 4),
                  list_price: snapshot.list_price_currency === snapshot.currency && snapshot.list_price && /^\d{1,12}(?:\.\d{1,2})?$/.test(snapshot.list_price) ? snapshot.list_price : null,
                  in_stock: snapshot.availability === 'in_stock' ? true : snapshot.availability === 'out_of_stock' ? false : null } }
              const existing = listings.findIndex((item) => item.url === candidate)
              if (existing >= 0) listings[existing] = enriched
              else if (listings.length < 3) listings.push(enriched)
              else { const unread = listings.findIndex((item) => !item.details); if (unread >= 0) listings[unread] = enriched }
              personalFacts = listings.some((item) => item.url === candidate && item.details)
            }
          }
          let exactCount = 0
          if (detail.success && detail.document_id === final.target.document_id && Array.isArray(detail.offers) && detail.offers.length <= 20) {
            // Replace a listing observation only with evidence for the page actually opened.
            const exact = detail.offers.filter((offer) => offer.url === candidate)
            exactCount = exact.length
            if (exact.length) {
              for (let index = offers.length - 1; index >= 0; index--) if (offers[index].url === candidate) offers.splice(index, 1)
              offers.push(...exact)
            }
            for (const listing of detail.listings || []) {
              if (listing.url === candidate && listings.length < 3 && !listings.some((item) => item.url === listing.url)) listings.push(listing)
            }
          }
          progress(personalFacts ? 'Captured product facts and available public offer terms; eligibility and final delivery total remain unverified.' : exactCount ? `Verified ${exactCount} observation(s) for ${new URL(candidate).hostname}${new URL(candidate).pathname}.` : 'No exact product evidence was captured from this result.', detailActivity, exactCount || personalFacts ? 'completed' : 'failed')
        }
        const accepted = stable && (offers.length > 0 || discovery && listings.some((item) => item.details)) && offers.length <= 20
        receipt.origin = new URL(after.url).origin
        receipt.search = { status: accepted ? 'complete' : 'blocked', target: final.target, observed_at: new Date().toISOString(), offers: accepted ? offers : [], listings: stable ? listings.filter((item) => item.details || !offers.some((offer) => offer.url === item.url)) : [] }
        note = accepted ? 'Observed structured offers with bounded product-detail verification; shipping and extra fees remain unknown. This is not an exhaustive store search or a verified cheapest delivered price.' :
          'Verified cross-store offer extraction is unavailable for this page. Search pages may be opened, but no cheapest-price claim was made.'
      }
      if (!executor.alive()) return { reply, note: 'Browser work stopped before receipt submission.' }
      try {
        reply = await api.submitAiReceipt(reply.conversation_id, work.dispatch_id, receipt)
        executor.replied?.(reply)
        const observed = receipt.browser?.outcome === 'observed' || receipt.navigation?.status === 'opened' || receipt.search?.status === 'complete'
        progress(observed ? 'Browser evidence accepted.' : 'Browser work acknowledged without verified result.', work.dispatch_id, observed ? 'completed' : 'failed')
      } catch (error) {
        progress('Browser receipt could not be confirmed.', work.dispatch_id, 'failed')
        throw error
      }
    }
    if (reply.work_ids.length) note = 'The 32-store browser limit was reached. Check the conversation before continuing.'
    return { reply, note }
  } finally {
    // Stop, extraction errors and late callbacks cannot leave a visible row spinning.
    for (const id of pendingActivity) progress('Work stopped before its outcome was confirmed.', id, 'failed')
  }
}
