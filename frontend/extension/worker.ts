import { safeConversationUrl } from '../src/utils/browserConversation.ts'
import { extractStructuredOffers, extractOfferCandidates, extractShoppingListings, captureStructuredProduct, captureShoppingBenefits, readProductPricing, highlightObservedLink, filterRenderedReviews, retailerProfile } from '../src/utils/offerExtractor.ts'
import { captureProduct } from './capture.ts'
import type { ElectronAPI } from '../src/types/electron'

type Command = Parameters<ElectronAPI['conversationNavigation']>[0]
const panelPath = 'extension/sidepanel.html'
export function trustedPanel(sender: chrome.runtime.MessageSender, extensionId: string) {
  return sender.id === extensionId && sender.url === `chrome-extension://${extensionId}/${panelPath}` && (!sender.tab || sender.tab.url === sender.url)
}

/** All browser and credential effects stay in this trusted extension context. */
export function createExtensionController(api: typeof chrome) {
  const jobs = new Map<string, { fingerprint: string; result: Promise<{ success: boolean; message: string }> }>()
  const epochs = new Map<number, number>()
  let activeExecution = false
  const storageReady = api.storage.session.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' })
  async function context(requireFocus = true) {
    const [tab] = await api.tabs.query({ active: true, lastFocusedWindow: true })
    if (!tab?.id || !tab.url) throw new Error('Open an active browser tab.')
    const win = await api.windows.get(tab.windowId)
    if (requireFocus && !win.focused) throw new Error('Bring the browser window to the foreground.')
    const frame = await api.webNavigation.getFrame({ tabId: tab.id, frameId: 0 })
    if (!frame?.documentId) throw new Error('The browser document is unavailable.')
    return { tabId: String(tab.id), url: tab.url, target: { tab_id: tab.id, document_id: `document-${frame.documentId}`, active: !!tab.active, window_focused: !!win.focused } }
  }
  async function runInDocument<T, A extends unknown[]>(before: Awaited<ReturnType<typeof context>>, func: (...args: A) => T, args: A = [] as unknown as A) {
    const results = await api.scripting.executeScript({ target: { tabId: before.target.tab_id, documentIds: [before.target.document_id.slice(9)] }, world: 'ISOLATED', func, args })
    const result = results.find((item) => item.documentId === before.target.document_id.slice(9) && item.frameId === 0)
    if (!result) throw new Error('Page reading failed. Check its permissions and document.')
    const after = await context()
    if (after.tabId !== before.tabId || after.url !== before.url || after.target.document_id !== before.target.document_id) throw new Error('The source tab or document changed.')
    return result.result
  }
  async function execute(data: Command) {
    const before = await context(data.kind !== 'stop')
    if (before.tabId !== data.tabId || data.kind !== 'stop' && (before.url !== data.expectedUrl || data.expectedDocumentId && before.target.document_id !== data.expectedDocumentId)) throw new Error('The source tab or document changed.')
    const tabId = before.target.tab_id, epoch = epochs.get(tabId) || 0
    if (data.kind === 'stop') {
      epochs.set(tabId, epoch + 1)
      await api.scripting.executeScript({ target: { tabId }, world: 'ISOLATED', func: () => window.stop() })
      return { success: true, message: 'Browser loading stopped; remaining steps are cancelled.' }
    }
    if (data.kind === 'switch') {
      const target = Number(data.targetTabId)
      if (!Number.isSafeInteger(target)) throw new Error('That browser tab is not available.')
      const tab = await api.tabs.get(target)
      if (tab.windowId !== (await api.tabs.get(tabId)).windowId) throw new Error('That browser tab is not available in this window.')
      const current = await context()
      if (current.tabId !== before.tabId || current.url !== before.url || current.target.document_id !== before.target.document_id || (epochs.get(tabId) || 0) !== epoch) throw new Error('The source changed or work stopped before switching tabs.')
      await api.tabs.update(target, { active: true })
      const after = await context()
      return { success: after.tabId === String(target), message: after.tabId === String(target) ? 'Active tab changed and verified.' : 'The requested tab switch could not be verified.' }
    }
    if (data.kind === 'scroll_down' || data.kind === 'scroll_up') {
      const func = data.kind === 'scroll_down' ? () => { const y = window.scrollY; window.scrollBy(0, 600); return window.scrollY !== y } : () => { const y = window.scrollY; window.scrollBy(0, -600); return window.scrollY !== y }
      const moved = await runInDocument(before, func)
      return { success: moved === true, message: moved === true ? 'Page scrolled.' : 'The page did not scroll; it may already be at its edge.' }
    }
    let destination = data.url
    if (data.kind === 'open_result') {
      if (!Number.isInteger(data.index) || data.index! < 1 || data.index! > 3) throw new Error('Choose one of the first three observed product results.')
      const links = await runInDocument(before, extractOfferCandidates)
      destination = links?.[data.index! - 1]
      if (!destination) throw new Error('That product result is unavailable.')
    }
    if (data.kind === 'navigate' || data.kind === 'open_result') {
      if (!destination || safeConversationUrl(destination) !== destination) throw new Error('Unsafe browser destination.')
      const profile = retailerProfile(destination)
      if (new URL(destination).origin === new URL(before.url).origin && profile && !profile.search) {
        const highlighted = await runInDocument(before, highlightObservedLink, [destination, profile])
        if (highlighted) await new Promise((resolve) => setTimeout(resolve, 650))
      }
      // Recheck after any awaited extraction, immediately before the effect.
      const current = await context()
      if (current.tabId !== before.tabId || current.target.document_id !== before.target.document_id || current.url !== before.url) throw new Error('The source changed before navigation.')
      if ((epochs.get(tabId) || 0) !== epoch) throw new Error('Browser work stopped before navigation.')
      await api.tabs.update(tabId, { url: destination })
    } else if (data.kind === 'back') await api.tabs.goBack(tabId)
    else if (data.kind === 'forward') await api.tabs.goForward(tabId)
    else if (data.kind === 'reload') await api.tabs.reload(tabId)
    else throw new Error('Unsupported browser command.')
    const until = Date.now() + 30000
    while (Date.now() < until) {
      if ((epochs.get(tabId) || 0) !== epoch) throw new Error('Browser work stopped; outcome is unconfirmed.')
      const after = await context()
      if (after.tabId !== before.tabId) throw new Error('The active browser tab changed.')
      const tab = await api.tabs.get(tabId)
      if (tab.status === 'complete' && after.target.document_id !== before.target.document_id) {
        if (destination) {
          const expected = new URL(destination), actual = new URL(after.url)
          if (expected.origin !== actual.origin || expected.pathname !== actual.pathname || [...expected.searchParams].some(([key, value]) => actual.searchParams.get(key) !== value)) throw new Error('The navigation destination could not be verified.')
        }
        return { success: true, message: 'Browser document loaded and verified.' }
      }
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
    throw new Error('Browser loading timed out; outcome is unconfirmed.')
  }
  function navigation(data: Command) {
    if (!data || typeof data.kind !== 'string') return Promise.resolve({ success: false, message: 'Invalid browser command.' })
    if (data.kind === 'stop') return execute(data).catch((e: Error) => ({ success: false, message: e.message }))
    if (!data.executionId || !/^[a-zA-Z0-9_.:-]{1,100}$/.test(data.executionId) || !data.expectedDocumentId) return Promise.resolve({ success: false, message: 'A document-bound execution identity is required.' })
    const fingerprint = JSON.stringify(data), existing = jobs.get(data.executionId)
    if (existing) return existing.fingerprint === fingerprint ? existing.result : Promise.resolve({ success: false, message: 'Execution identity was reused with different arguments.' })
    if (activeExecution || jobs.size >= 500) return Promise.resolve({ success: false, message: 'A browser step is active or the journal is full. Check the current plan.' })
    activeExecution = true
    const result = (async () => {
      await storageReady
      const { navigationJournal = {} } = await api.storage.session.get('navigationJournal')
      const journal = navigationJournal as Record<string, { fingerprint: string; outcome?: { success: boolean; message: string } }>
      const prior = journal[data.executionId!]
      if (prior) return prior.fingerprint === fingerprint ? prior.outcome || { success: false, message: 'A worker restart left this result unconfirmed. Start a fresh request.' } : { success: false, message: 'Execution identity conflict.' }
      if (Object.keys(journal).length >= 500) return { success: false, message: 'Execution journal is full. Reload the extension before new work.' }
      journal[data.executionId!] = { fingerprint }
      await api.storage.session.set({ navigationJournal: journal })
      const outcome = await execute(data).catch((e: Error) => ({ success: false, message: e.message }))
      const latest = ((await api.storage.session.get('navigationJournal')).navigationJournal || {}) as typeof journal
      latest[data.executionId!] = { fingerprint, outcome }
      await api.storage.session.set({ navigationJournal: latest })
      return outcome
    })().finally(() => { activeExecution = false })
    jobs.set(data.executionId, { fingerprint, result })
    return result
  }
  async function handle(action: string, payload: unknown) {
    await storageReady
    if (action === 'context') return context()
    if (action === 'navigation') return navigation(payload as Command)
    if (action === 'getToken') return (await api.storage.session.get('authToken')).authToken || null
    if (action === 'clearToken') { await api.storage.session.remove('authToken'); return true }
    if (action === 'setToken') {
      if (typeof payload !== 'string' || payload.length < 20 || payload.length > 16384 || /\s/.test(payload)) throw new Error('Invalid authentication token.')
      await api.storage.session.set({ authToken: payload }); return true
    }
    if (action === 'consent') { await api.storage.session.set({ analysisConsent: payload === true }); return true }
    if (action === 'highlight') {
      if (!(await api.storage.session.get('analysisConsent')).analysisConsent) throw new Error('Allow shopping analysis before reading the page.')
      const data = payload as Parameters<ElectronAPI['showAnalysisEvidence']>[0]
      if (!data) throw new Error('A page action is required.')
      const filtering = data.skill === 'filter_reviews'
      const before = await context(), source = new URL(before.url)
      if (source.protocol !== 'https:' || source.port || !['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname) ||
          data.document_id !== before.target.document_id || data.source_url !== source.origin + source.pathname ||
          !['highlight_spec', 'scroll_to_reviews', 'filter_reviews'].includes(data.skill) ||
          (filtering ? !Number.isInteger(data.rating) || data.rating! < 0 || data.rating! > 5 :
            typeof data.expected_text !== 'string' || !data.expected_text || data.expected_text.length > 1000)) throw new Error('The evidence source changed.')
      if (filtering) {
        if (!/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/p\/itm[a-z0-9]+/i.test(source.pathname)) throw new Error('Open an identified product page before filtering reviews.')
        return runInDocument(before, filterRenderedReviews, [data.rating!])
      }
      const results = await api.scripting.executeScript({ target: { tabId: before.target.tab_id, documentIds: [before.target.document_id.slice(9)] }, world: 'ISOLATED',
        func: (input: typeof data) => {
          const nodes = document.querySelectorAll(input.skill === 'highlight_spec' ? '#productDetails_techSpec_section_1 tr, #productDetails_detailBullets_sections1 tr, #technicalSpecifications_section_1 tr, table.specification tr, ._14cfVK tr' : '[data-hook="review"], ._27M-vq')
          const normal = (text: string) => text.trim().replace(/\s+/g, ' ')
          for (const node of Array.from(nodes).slice(0, 100)) {
            const value = input.skill === 'highlight_spec' ? node.querySelector('td:last-child') : node.querySelector('[data-hook="review-body"], .ZmyHeo')
            if (!value || normal(value.textContent || '') !== normal(input.expected_text)) continue
            if (input.spec_key && normal(node.querySelector('th, td')?.textContent || '').toLowerCase() !== normal(input.spec_key).toLowerCase()) continue
            node.scrollIntoView({ block: 'center' }); (node as HTMLElement).style.outline = '3px solid #22c55e'; return true
          }
          return false
        }, args: [data] })
      const after = await context()
      if (after.tabId !== before.tabId || after.target.document_id !== before.target.document_id || after.url !== before.url) return { success: false, error: 'The evidence source changed.' }
      return results[0]?.documentId === before.target.document_id.slice(9) && results[0]?.result ? { success: true } : { success: false, error: 'The exact evidence is no longer on this page.' }
    }
    if (action === 'capture' || action === 'offers') {
      if (!(await api.storage.session.get('analysisConsent')).analysisConsent) throw new Error('Allow shopping analysis before reading the page.')
      const before = await context()
      if (payload !== before.tabId) throw new Error('The active tab changed.')
      const profile = retailerProfile(before.url)
      if (!profile) throw new Error('Open a supported public search or identified product page.')
      if (action === 'capture') {
        if (!['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(new URL(before.url).hostname)) {
          const read = await runInDocument(before, captureStructuredProduct, [null, null, profile])
          const benefits = read?.success ? await runInDocument(before, captureShoppingBenefits, [null, null, profile]) : {}
          return read?.success && read.snapshot ? { ...read, snapshot: { ...read.snapshot, ...benefits, document_id: before.target.document_id } } : { success: false, error: 'Structured product details are unavailable.' }
        }
        const pricing = await runInDocument(before, readProductPricing)
        if (!pricing) throw new Error('Product pricing could not be read.')
        const read = await runInDocument(before, captureProduct, [pricing])
        const benefits = read?.success ? await runInDocument(before, captureShoppingBenefits, [null, null, profile]) : {}
        return read?.success && read.snapshot ? { ...read, snapshot: { ...read.snapshot, ...benefits, document_id: before.target.document_id } } : read
      }
      const offers = await runInDocument(before, extractStructuredOffers, [null, null, profile]) || []
      const candidates = await runInDocument(before, extractOfferCandidates, [null, null, profile]) || []
      const listings = await runInDocument(before, extractShoppingListings, [null, null, profile]) || []
      const observed_at = new Date().toISOString()
      return { success: true, document_id: before.target.document_id, candidates, listings: listings.map((item) => ({ ...item, observed_at })).filter((item) => !offers.some((offer) => offer.url === item.url)), offers: offers.map((offer) => ({ ...offer, offer_id: crypto.randomUUID(), snapshot_id: crypto.randomUUID(), observed_at })) }
    }
    if (action === 'backend') {
      const data = payload as Parameters<ElectronAPI['requestBackend']>[0]
      const requested = new URL(data.url)
      if (!['http://localhost:8000', 'http://127.0.0.1:8000'].includes(requested.origin) || requested.username || requested.password || !requested.pathname.startsWith('/v1/') ||
          !['GET', 'POST', 'PATCH', 'DELETE'].includes(data.method) || data.body !== undefined && (typeof data.body !== 'string' || new TextEncoder().encode(data.body).length > 262144)) throw new Error('Invalid backend request.')
      const token = (await api.storage.session.get('authToken')).authToken
      const headers: Record<string, string> = { Accept: 'application/json' }
      for (const [key, value] of Object.entries(data.headers || {})) {
        if (['content-type', 'x-event-id', 'x-expected-version'].includes(key.toLowerCase()) && typeof value === 'string') headers[key] = value
        if (key.toLowerCase() === 'x-shopping-cloud-opt-in' && value === 'true') headers['x-shopping-cloud-opt-in'] = value
        if (key.toLowerCase() === 'authorization' && token) headers.Authorization = `Bearer ${token}`
      }
      const response = await fetch('http://127.0.0.1:8000' + requested.pathname + requested.search, { method: data.method, headers, body: data.body, credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(120000) })
      if (response.status === 204 && data.method === 'DELETE' && requested.pathname === '/v1/auth/data') await api.storage.session.set({ analysisConsent: false })
      const reader = response.body?.getReader(), chunks: Uint8Array[] = []
      const responseLimit = data.method === 'POST' && requested.pathname === '/v1/ai/voice/synthesize' ? 1400000 : 1048576
      let size = 0
      if (reader) try { while (true) { const part = await reader.read(); if (part.done) break; size += part.value.byteLength; if (size > responseLimit) throw new Error('Backend response is too large.'); chunks.push(part.value) } } finally { await reader.cancel().catch(() => {}) }
      const bytes = new Uint8Array(size); let offset = 0
      for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
      return { status: response.status, headers: { 'content-type': response.headers.get('content-type') || 'application/json' }, body: new TextDecoder().decode(bytes) }
    }
    throw new Error('Unsupported extension request.')
  }
  return { handle }
}

if (typeof chrome !== 'undefined' && chrome.runtime?.onMessage) {
  const controller = createExtensionController(chrome)
  void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (!trustedPanel(sender, chrome.runtime.id) || !message || typeof message.action !== 'string') { respond({ ok: false, error: 'Untrusted extension sender.' }); return false }
    void controller.handle(message.action, message.payload).then((value) => respond({ ok: true, value }), (error: Error) => respond({ ok: false, error: error.message || 'Extension request failed.' }))
    return true
  })
}
