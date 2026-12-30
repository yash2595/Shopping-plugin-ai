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
  if (!commands.length || commands.length > 8) throw new Error('Browser plan me ek se aath step hone chahiye. Kuch chalaya nahi gaya.')
  return commands.map((step) => {
    const required: Record<string, string[]> = { navigate: ['kind', 'url'], open_result: ['kind', 'index'], switch: ['kind', 'tabId'], back: ['kind'], forward: ['kind'], reload: ['kind'], scroll_down: ['kind'], scroll_up: ['kind'] }
    if (!required[step.kind] || Object.keys(step).sort().join() !== required[step.kind].sort().join()) throw new Error('Browser plan ka ek step samajh nahi aaya. Kuch chalaya nahi gaya.')
    if (step.kind === 'navigate' && safeConversationUrl(step.url) !== step.url) throw new Error('Ye jagah kholna surakshit nahi laga. Kuch khola nahi gaya.')
    if (step.kind === 'open_result' && (!Number.isInteger(step.index) || step.index < 1 || step.index > 5)) throw new Error('Result ka number sahi nahi hai.')
    if (step.kind === 'switch' && !/^[a-zA-Z0-9_.:-]{1,100}$/.test(step.tabId)) throw new Error('Tab ki pehchan sahi nahi hai.')
    return Object.freeze({ ...step })
  })
}
function verified(command: BrowserCommand, before: NavigationContext, after: NavigationContext): boolean {
  if (!visible(after)) return false
  if (command.kind === 'switch') return after.tabId === command.tabId
  if (after.tabId !== before.tabId || after.target.tab_id !== before.target.tab_id) return false
  if (command.kind === 'navigate') {
    const expected = new URL(command.url), actual = new URL(after.url)
    if (after.target.document_id === before.target.document_id) return false
    // Google Maps search URL hamesha redirect hota hai (/maps/search/?api=1&query=…
    // -> /maps/search/<query>/@lat,lng ya /maps/place/…), exact-match wahan
    // hamesha fail hoga. Sirf Maps ke liye redirect-tolerant; baaki exact.
    const mapsRedirect = /(^|\.)google\.[a-z.]+$/.test(expected.hostname)
      && expected.pathname.startsWith('/maps/search')
      && /(^|\.)google\.[a-z.]+$/.test(actual.hostname)
      && /^\/maps\/(search|place|dir)\b/.test(actual.pathname)
    if (mapsRedirect) return true
    return expected.origin === actual.origin && expected.pathname === actual.pathname &&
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
    this.run = { run_id: id, status: 'planned', can_resume: false, message: 'Browser ka plan taiyaar hai.',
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
      this.run.status = 'cancelled'; this.run.can_resume = false; this.run.message = 'Browser ka plan band kar diya; baaki step nahi chalenge.'; this.publish()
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
        if (this.clock() >= this.deadline) throw new Error('Browser plan purana ho gaya. Nayi baat bolkar phir shuru karo.')
        const before = await executor.observe()
        if (epoch !== this.epoch) return structuredClone(run)
        if (this.paused || !visible(before) || this.expected && !sameDocument(this.expected, before)) {
          this.expected ??= before
          run.status = 'paused'; run.can_resume = sameDocument(this.expected, before)
          run.message = this.expected && !sameDocument(this.expected, before) ? 'Browser ka page badal gaya hai. Screen dekh kar nayi baat bolkar phir shuru karo.' : 'Browser ka plan ruka hai. Wahi tab saamne lao, phir “Browser plan aage badhao” dabao.'
          this.publish(); return structuredClone(run)
        }
        this.expected = before
        step.status = 'executing'; run.status = 'executing'; run.can_resume = false
        run.message = 'Browser ka ek step kar rahi hoon, ho jaye to check karungi.'; this.publish()
        let timer: ReturnType<typeof setTimeout> | undefined
        try {
          const outcome = await Promise.race([executor.execute(step.command, before, step.step_id),
            new Promise<never>((_resolve, reject) => { timer = setTimeout(() => reject(new Error('Browser step me samay khatm ho gaya; hua ya nahi, pakka nahi hai.')), Math.min(31000, this.deadline - this.clock())) })])
          if (epoch !== this.epoch) return structuredClone(run)
          if (this.clock() >= this.deadline) throw new Error('Browser plan purana ho gaya; aakhri step hua ya nahi, pakka nahi hai.')
          if (!outcome.success) { step.status = 'failed'; throw new Error(outcome.message) }
          const after = await executor.observe()
          if (epoch !== this.epoch) return structuredClone(run)
          if (!verified(step.command, before, after)) {
            step.status = 'unknown'; run.status = 'paused'; run.can_resume = false
            run.message = 'Browser step hua ya nahi, check nahi ho paya. Screen dekh kar nayi baat bolkar phir shuru karo.'
            this.publish(); return structuredClone(run)
          }
          step.status = 'completed'; this.expected = after
          executor.observed?.(after); this.publish()
        } finally { if (timer) clearTimeout(timer) }
      }
      run.status = 'completed'; run.can_resume = false; run.message = 'Browser ka plan ho gaya, har step check kar liya.'; this.publish()
    } catch (error) {
      if (epoch === this.epoch) {
        const pending = run.steps.find((step) => step.status === 'executing')
        if (pending) pending.status = 'unknown'
        run.status = 'failed'; run.can_resume = false; run.message = error instanceof Error ? error.message : 'Browser ka plan poora nahi ho paya.'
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
      if (!executor.alive()) return { reply, note: 'Browser ka kaam bhejne se pehle hi ruk gaya.' }
      const available = await api.getAiWork(reply.conversation_id)
      const work = available.find((item) => reply.work_ids.includes(item.dispatch_id))
      if (!work) return { reply, note: 'Bhejne ke liye koi kaam taiyaar nahi hai. Baat-cheet dekh kar aage badho.' }
      if (Date.now() >= Math.min(deadline, Date.parse(work.deadline_at))) return { reply, note: 'Khojne ka samay khatm ho gaya. Baaki dukaanon ka pakka nahi hai; taaza daam mangkar aage badho.' }
      if (work.status === 'claimed') return { reply, note: 'Pehle wala browser kaam pakka nahi hua tha, use dobara nahi karungi. Thoda ruko, phir taaza daam mango, ya kaam rok do.' }
      const before = await executor.observe()
      if (!executor.alive() || !visible(before)) return { reply, note: 'Baaki kaam ke liye wahi tab saamne chahiye. Abhi kuch kiya nahi gaya hai.' }
      const key = reply.conversation_id + ':' + work.dispatch_id
      if (runtimeClaims.has(key)) return { reply, note: 'Ye kaam pehle try ho chuka hai, dobara nahi chalega. Baat-cheet dekh lo ya kaam rok do.' }
      if (runtimeClaims.size >= 500) return { reply, note: 'Browser kaam ka record bhar gaya hai. Baaki kaam rok kar app dobara kholo, phir nayi baat bolo.' }
      const claimId = crypto.randomUUID()
      runtimeClaims.set(key, claimId)
      const claimed = await api.claimAiWork(reply.conversation_id, work.dispatch_id, { claim_id: claimId, expected_version: reply.version, target: before.target, origin: new URL(before.url).origin })
      if (!executor.alive()) return { reply, note: 'Liya hua kaam browser me karne se pehle ruk gaya.' }
      progress('Liye hue browser kaam ki jaanch kar rahi hoon.', work.dispatch_id, 'executing')
      const receipt: RuntimeReceipt = { event_id: crypto.randomUUID(), expected_version: reply.version, claim_token: claimed.claim_token, origin: new URL(before.url).origin }
      if (claimed.kind === 'browser') {
        const tool = (claimed.work.tool as { name?: string } | undefined)?.name
        if (tool === 'read_product' || tool === 'read_specs') {
          progress('Saamne wale page se product ki detail padh rahi hoon.', work.dispatch_id, 'executing')
          const capture = await executor.capture(before.tabId)
          const after = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Capture stopped; no result was submitted.' }
          if (capture.success && capture.snapshot && sameDocument(before, after) && visible(after) && capture.snapshot.document_id === after.target.document_id) {
            receipt.browser = { outcome: 'observed', target: after.target, observed_at: capture.snapshot.captured_at, product: capturedRuntimeProduct(capture.snapshot) }
          } else receipt.browser = { outcome: 'failed', target: before.target, observed_at: new Date().toISOString(), error_code: 'PRODUCT_READ_UNAVAILABLE' }
        } else {
          receipt.browser = { outcome: 'failed', target: before.target, observed_at: new Date().toISOString(), error_code: 'READ_ONLY_EXECUTOR' }
          note = 'Vaani cart, variant ya kharid wala button nahi dabati.'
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
          if (!executor.alive()) return { reply, note: 'Offer ki jaanch ruk gayi.' }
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
        if (!executor.alive()) return { reply, note: 'Offer ki jaanch pakki hone se pehle ruk gayi.' }
        receipt.origin = new URL(after.url).origin
        if (product && matches && observedAt && sameDocument(after, final) && visible(final)) {
          receipt.navigation = { status: 'opened', observed_at: observedAt, url,
            target: final.target, identity: { ...identity, condition: normalize(identity.condition) }, product }
        } else {
          receipt.navigation = { status: 'failed', observed_at: new Date().toISOString() }
          note = 'Khula page chune hue offer se mel khata hai ya nahi, pakka nahi hua. Product wahi hai, ye daava nahi kiya gaya.'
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
          if (!executor.alive()) return { reply, note: 'Khoj wala page kholna ruk gaya.' }
          after = await executor.observe()
          verifiedLoad = result.success && verified({ kind: 'navigate', url }, before, after)
        }
        progress(searchDescription + (verifiedLoad ? ' · page load verified.' : ' · page load unconfirmed.'), searchActivity, verifiedLoad ? 'completed' : 'failed')
        const captureActivity = work.dispatch_id + ':capture'
        if (verifiedLoad) progress('Saamne wali dukaan ke page se daam, variant aur offer ki shartein padh rahi hoon.', captureActivity, 'executing')
        const captured = verifiedLoad && executor.searchOffers ? await executor.searchOffers(after.tabId) : null
        let final = await executor.observe()
        if (!executor.alive()) return { reply, note: 'Khoj ki detail pakki hone se pehle ruk gayi.' }
        let stable = !!(captured?.success && captured.document_id === after.target.document_id && sameDocument(after, final) && visible(final))
        if (verifiedLoad) progress(stable ? 'Dukaan ke page se padhi detail khule page se mel kha gayi.' : 'Dukaan ke page se padhi detail pakki nahi ho payi.', captureActivity, stable ? 'completed' : 'failed')
        const offers = stable && Array.isArray(captured?.offers) && captured.offers.length <= 20 ? [...captured.offers] : []
        const listings = stable && Array.isArray(captured?.listings) ? [...captured.listings].slice(0, 3) : []
        const searchOrigin = new URL(after.url).origin
        const candidates = stable && Array.isArray(captured?.candidates) ? [...new Set(captured.candidates)].slice(0, 3) : []
        const discovery = !!reply.market_result?.discovery
        let storeDetailReads = 0
        for (const candidate of candidates) {
          if (!executor.alive()) return { reply, note: 'Product detail ki jaanch ruk gayi.' }
          if (storeDetailReads >= 3 || Date.now() >= Math.min(deadline, Date.parse(work.deadline_at))) break
          if (typeof candidate !== 'string' || safeConversationUrl(candidate) !== candidate || new URL(candidate).origin !== searchOrigin ||
              !retailerProfile(candidate) || retailerProfile(candidate)!.search) continue
          // Recheck the preceding observed document before every additional effect.
          const source = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Product detail ki jaanch ruk gayi.' }
          if (!sameDocument(final, source) || !visible(source)) { stable = false; break }
          detailReads++; storeDetailReads++
          const detailActivity = `${work.dispatch_id}:detail:${detailReads}`
          progress(describeBrowserCommand({ kind: 'navigate', url: candidate }) + ' — observed result; checking exact product details.', detailActivity, 'executing')
          const loaded = await executor.navigate(candidate, source, `${work.dispatch_id}:detail:${detailReads}`)
          if (!executor.alive()) return { reply, note: 'Product page kholna ruk gaya.' }
          after = await executor.observe()
          if (!loaded.success || !verified({ kind: 'navigate', url: candidate }, source, after)) {
            progress('Product page khulna pakka nahi ho paya.', detailActivity, 'failed')
            stable = false; break
          }
          const detail = await executor.searchOffers!(after.tabId)
          final = await executor.observe()
          if (!executor.alive()) return { reply, note: 'Product detail padhna ruk gaya.' }
          if (!sameDocument(after, final) || !visible(final)) {
            progress('Product page changed; its details are unconfirmed.', detailActivity, 'failed')
            stable = false; break
          }
          let personalFacts = false
          if (discovery) {
            progress('Is product ki detail, kuch reviews aur offer ki shartein aapki pasand ke hisaab se padh rahi hoon.', detailActivity, 'executing')
            const read = await executor.capture(after.tabId)
            final = await executor.observe()
            if (!executor.alive()) return { reply, note: 'Product detail padhna ruk gaya.' }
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
          progress(personalFacts ? 'Product ki detail aur offer ki shartein padh li; offer milega ya nahi aur delivery ka antim kharch pakka nahi hai.' : exactCount ? `${new URL(candidate).hostname} par ${exactCount} detail check kar li.` : 'Is result se product ka pakka saboot nahi mila.', detailActivity, exactCount || personalFacts ? 'completed' : 'failed')
        }
        const accepted = stable && (offers.length > 0 || discovery && listings.some((item) => item.details)) && offers.length <= 20
        receipt.origin = new URL(after.url).origin
        receipt.search = { status: accepted ? 'complete' : 'blocked', target: final.target, observed_at: new Date().toISOString(), offers: accepted ? offers : [], listings: stable ? listings.filter((item) => item.details || !offers.some((offer) => offer.url === item.url)) : [] }
        note = accepted ? 'Dukaanon ke daam product detail se jaanch kar liye; delivery aur upar ka kharch abhi pata nahi hai. Ye har dukaan ki khoj nahi hai, aur sabse sasta pakka nahi hai.' :
          'Is page se pakke daam nahi padhe ja sakte. Khoj wala page khul sakta hai, par sabse saste ka daava nahi kiya gaya hai.'
      }
      if (!executor.alive()) return { reply, note: 'Browser ka kaam pakka hone se pehle ruk gaya.' }
      try {
        reply = await api.submitAiReceipt(reply.conversation_id, work.dispatch_id, receipt)
        executor.replied?.(reply)
        const observed = receipt.browser?.outcome === 'observed' || receipt.navigation?.status === 'opened' || receipt.search?.status === 'complete'
        progress(observed ? 'Browser ka saboot mil gaya.' : 'Browser ka kaam mila, par result pakka nahi hua.', work.dispatch_id, observed ? 'completed' : 'failed')
      } catch (error) {
        progress('Browser ka kaam pakka nahi ho paya.', work.dispatch_id, 'failed')
        throw error
      }
    }
    if (reply.work_ids.length) note = 'Browser me dukaan dekhne ki seema poori ho gayi. Aage badhne se pehle baat-cheet dekh lo.'
    return { reply, note }
  } finally {
    // Stop, extraction errors and late callbacks cannot leave a visible row spinning.
    for (const id of pendingActivity) progress('Kaam pakka hone se pehle ruk gaya.', id, 'failed')
  }
}
