import { safeConversationUrl } from '../src/utils/browserConversation.ts'
import { extractStructuredOffers, extractOfferCandidates, extractShoppingListings, captureStructuredProduct, captureShoppingBenefits, readProductPricing, highlightObservedLink, filterRenderedReviews, retailerProfile } from '../src/utils/offerExtractor.ts'
import { captureProduct } from './capture.ts'
import { readPageStateInPage, scrollToReviewsInPage, captureReviewsInPage, clickLoadMoreReviewsInPage, captureDoctorsInPage, readFormInPage, fillFormFieldInPage, type PageActionRequest } from '../src/utils/pageActions.ts'
import { captureTravelOptionsInPage } from '../src/services/travelCapture.ts'
import { applyTabWorkOp, createTabWork, planTabGroup, syncTabs, whiteBoxLines, type TabWorkOp, type TabWorkState } from '../src/utils/multiTab.ts'
import { cursorPlanFor, hideAgentCursorInPage, showAgentCursorInPage } from '../src/utils/agentCursor.ts'
import type { ElectronAPI } from '../src/types/electron'
import { blockedDestination } from '../src/utils/sitePermissions.ts'
import {
  LIVE_BACKEND_URL, normalizeBackendUrl,
} from '../src/utils/backendConfig.ts'

type Command = Parameters<ElectronAPI['conversationNavigation']>[0]
const panelPath = 'extension/sidepanel.html'
export function trustedPanel(sender: chrome.runtime.MessageSender, extensionId: string) {
  return sender.id === extensionId && sender.url === `chrome-extension://${extensionId}/${panelPath}` && (!sender.tab || sender.tab.url === sender.url)
}

/** All browser and credential effects stay in this trusted extension context. */
export function createExtensionController(api: typeof chrome) {
  const jobs = new Map<string, { fingerprint: string; result: Promise<{ success: boolean; message: string }> }>()
  const epochs = new Map<number, number>()
  // Multi-tab kaam ki haalat (A3): kaun sa tab, kis par kaun sa kaam.
  // Asal tab badalna upar wale guarded navigation se hi hota hai;
  // ye sirf haalat rakhta hai, page par khud kuch nahi karta.
  let tabWork: TabWorkState = createTabWork([])
  async function refreshTabWork() {
    const tabs = await api.tabs.query({ currentWindow: true })
    const ownPrefix = typeof api.runtime?.getURL === 'function' ? api.runtime.getURL('') : ''
    const listed = tabs
      .filter((tab) => tab.id !== undefined && !(ownPrefix && tab.url?.startsWith(ownPrefix)))
      .map((tab) => ({ id: String(tab.id), title: tab.title || 'Browser tab', url: tab.url || '', isActive: !!tab.active }))
    const synced = syncTabs(tabWork, listed)
    tabWork = synced.state
    return synced
  }
  let activeExecution = false
  const storageReady = api.storage.session.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' })
  // Backend pata config se: default live server, user panel se
  // badal sakta hai (storage.local me rehta hai, browser band
  // karne par bhi). Pehle sirf localhost:8000 bandha tha.
  const configStorage = (api.storage as unknown as {
    local?: typeof api.storage.session
  }).local || api.storage.session
  async function backendUrl(): Promise<string> {
    try {
      const stored = (await configStorage.get('backendUrl')).backendUrl
      return normalizeBackendUrl(stored) || LIVE_BACKEND_URL
    } catch {
      return LIVE_BACKEND_URL
    }
  }
  // Back/forward ka destination Chrome API seedha nahi deta, isliye
  // worker dekhe hue page ka hisaab rakhta hai — band list wala
  // pichla/agla page kholne se pehle rukta hai. Hisaab na ho to
  // khulne ke baad check karke turant wapas aata hai aur imaandaar
  // galti deta hai; band site par kaam kabhi nahi hota.
  const tabHistory = new Map<number, { urls: string[]; index: number }>()
  function noteTabUrl(tabId: number, url: string) {
    if (!url || url.startsWith('chrome-extension://')) return
    const entry = tabHistory.get(tabId)
    if (!entry) { tabHistory.set(tabId, { urls: [url], index: 0 }); return }
    if (entry.urls[entry.index] === url) return
    if (entry.urls[entry.index - 1] === url) { entry.index -= 1; return }
    if (entry.urls[entry.index + 1] === url) { entry.index += 1; return }
    entry.urls = [...entry.urls.slice(0, entry.index + 1), url].slice(-50)
    entry.index = entry.urls.length - 1
  }
  function historyDestination(tabId: number, kind: string): string | null {
    const entry = tabHistory.get(tabId)
    if (!entry) return null
    return entry.urls[entry.index + (kind === 'back' ? -1 : 1)] || null
  }
  async function context(requireFocus = true) {
    const [tab] = await api.tabs.query({ active: true, lastFocusedWindow: true })
    if (!tab?.id || !tab.url) throw new Error('Browser me ek tab kholo, phir try karo.')
    const win = await api.windows.get(tab.windowId)
    if (requireFocus && !win.focused) throw new Error('Browser wali window saamne lao, phir try karo.')
    const frame = await api.webNavigation.getFrame({ tabId: tab.id, frameId: 0 })
    if (!frame?.documentId) throw new Error('Browser ka page abhi nahi mil raha.')
    noteTabUrl(tab.id, tab.url)
    return { tabId: String(tab.id), url: tab.url, target: { tab_id: tab.id, document_id: `document-${frame.documentId}`, active: !!tab.active, window_focused: !!win.focused } }
  }
  async function runInDocument<T, A extends unknown[]>(before: Awaited<ReturnType<typeof context>>, func: (...args: A) => T, args: A = [] as unknown as A) {
    const results = await api.scripting.executeScript({ target: { tabId: before.target.tab_id, documentIds: [before.target.document_id.slice(9)] }, world: 'ISOLATED', func, args })
    const result = results.find((item) => item.documentId === before.target.document_id.slice(9) && item.frameId === 0)
    if (!result) throw new Error('Page padha nahi gaya. Page ki izaazat aur khula page dekh lo.')
    const after = await context()
    if (after.tabId !== before.tabId || after.url !== before.url || after.target.document_id !== before.target.document_id) throw new Error('Tab ya page badal gaya hai, isliye ruk gaya. Nayi baat bolkar phir shuru karo.')
    return result.result
  }
  // Agent cursor: har kadam page par dikhe. Best-effort hai — cursor
  // na dikhe to asal kaam nahi rukta, aur band ho to kuch nahi dikhta.
  async function showCursor(before: Awaited<ReturnType<typeof context>>, kind: string, fieldKey?: string) {
    try {
      if ((await api.storage.session.get('agentCursorEnabled')).agentCursorEnabled === false) return false
      const plan = cursorPlanFor(kind, fieldKey)
      if (!plan) return false
      const result = await runInDocument(before, showAgentCursorInPage, [plan.action, plan.label, plan.selector]) as { shown?: boolean } | undefined
      return result?.shown === true
    } catch { return false }
  }
  async function execute(data: Command) {
    const before = await context(data.kind !== 'stop')
    if (before.tabId !== data.tabId || data.kind !== 'stop' && (before.url !== data.expectedUrl || data.expectedDocumentId && before.target.document_id !== data.expectedDocumentId)) throw new Error('Tab ya page badal gaya hai, isliye ruk gaya. Nayi baat bolkar phir shuru karo.')
    const tabId = before.target.tab_id, epoch = epochs.get(tabId) || 0
    if (data.kind === 'stop') {
      epochs.set(tabId, epoch + 1)
      await api.scripting.executeScript({ target: { tabId }, world: 'ISOLATED', func: () => window.stop() })
      return { success: true, message: 'Page khulna rok diya; baaki steps band ho gaye.' }
    }
    if (data.kind === 'switch') {
      const target = Number(data.targetTabId)
      if (!Number.isSafeInteger(target)) throw new Error('Wo tab abhi uplabdh nahi hai.')
      const tab = await api.tabs.get(target)
      if (tab.windowId !== (await api.tabs.get(tabId)).windowId) throw new Error('Wo tab is window me uplabdh nahi hai.')
      const blockedTab = blockedDestination(data.blockedHosts, tab.url || '')
      if (blockedTab.blocked) throw new Error(blockedTab.reason)
      const current = await context()
      if (current.tabId !== before.tabId || current.url !== before.url || current.target.document_id !== before.target.document_id || (epochs.get(tabId) || 0) !== epoch) throw new Error('Tab badalne se pehle page badal gaya ya kaam ruk gaya.')
      await api.tabs.update(target, { active: true })
      const after = await context()
      return { success: after.tabId === String(target), message: after.tabId === String(target) ? 'Tab badal gaya, check kar liya.' : 'Tab badalna pakka nahi ho paya — screen dekh lo.' }
    }
    if (data.kind === 'scroll_down' || data.kind === 'scroll_up') {
      await showCursor(before, data.kind)
      const func = data.kind === 'scroll_down' ? () => { const y = window.scrollY; window.scrollBy(0, 600); return window.scrollY !== y } : () => { const y = window.scrollY; window.scrollBy(0, -600); return window.scrollY !== y }
      const moved = await runInDocument(before, func)
      return { success: moved === true, message: moved === true ? 'Page ghuma diya.' : 'Page nahi ghuma; shayad pehle se kinare par hai.' }
    }
    let destination = data.url
    if (data.kind === 'open_result') {
      if (!Number.isInteger(data.index) || data.index! < 1 || data.index! > 3) throw new Error('Dikhe hue pehle teen product me se ek chuno.')
      const links = await runInDocument(before, extractOfferCandidates)
      destination = links?.[data.index! - 1]
      if (!destination) throw new Error('Wo product abhi uplabdh nahi hai.')
    }
    if (data.kind === 'back' || data.kind === 'forward') {
      const known = historyDestination(tabId, data.kind)
      if (known) {
        const blockedHistory = blockedDestination(data.blockedHosts, known)
        if (blockedHistory.blocked) throw new Error(blockedHistory.reason)
      }
    }
    if (data.kind === 'navigate' || data.kind === 'open_result') {
      if (!destination || safeConversationUrl(destination) !== destination) throw new Error('Ye jagah kholna surakshit nahi laga. Kuch khola nahi gaya.')
      // open_result ka destination yahi pata chalta hai — band
      // list wala result khulega hi nahi.
      const blockedDest = blockedDestination(data.blockedHosts, destination)
      if (blockedDest.blocked) throw new Error(blockedDest.reason)
      const profile = retailerProfile(destination)
      if (new URL(destination).origin === new URL(before.url).origin && profile && !profile.search) {
        await showCursor(before, 'open_result')
        const highlighted = await runInDocument(before, highlightObservedLink, [destination, profile])
        if (highlighted) await new Promise((resolve) => setTimeout(resolve, 650))
      }
      // Recheck after any awaited extraction, immediately before the effect.
      const current = await context()
      if (current.tabId !== before.tabId || current.target.document_id !== before.target.document_id || current.url !== before.url) throw new Error('Page kholne se pehle tab/page badal gaya, isliye ruk gaya.')
      if ((epochs.get(tabId) || 0) !== epoch) throw new Error('Page kholne se pehle browser ka kaam ruk gaya.')
      await api.tabs.update(tabId, { url: destination })
    } else if (data.kind === 'back') await api.tabs.goBack(tabId)
    else if (data.kind === 'forward') await api.tabs.goForward(tabId)
    else if (data.kind === 'reload') await api.tabs.reload(tabId)
    else throw new Error('Ye browser wala kaam main nahi kar sakti.')
    const until = Date.now() + 30000
    while (Date.now() < until) {
      if ((epochs.get(tabId) || 0) !== epoch) throw new Error('Browser ka kaam ruk gaya; ho gaya ya nahi, pakka nahi hai.')
      const after = await context()
      if (after.tabId !== before.tabId) throw new Error('Saamne wala tab badal gaya hai, isliye ruk gaya.')
      const tab = await api.tabs.get(tabId)
      if (tab.status === 'complete' && after.target.document_id !== before.target.document_id) {
        // Redirect/history se band site aa hi jaye to turant wapas
        // aur imaandaar galti — wahan koi kaam nahi hoga.
        const landed = blockedDestination(data.blockedHosts, after.url)
        if (landed.blocked) {
          if (data.kind === 'back') await api.tabs.goForward(tabId).catch(() => {})
          else if (data.kind === 'forward') await api.tabs.goBack(tabId).catch(() => {})
          throw new Error(landed.reason)
        }
        if (destination) {
          const expected = new URL(destination), actual = new URL(after.url)
          // Google Maps search URL hamesha redirect hota hai (/maps/search/?api=1&query=…
          // -> /maps/search/<query>/@lat,lng ya /maps/place/…). Sirf Maps ke liye
          // redirect-tolerant check; baaki har navigation exact-match hi rahega.
          const mapsRedirect = /(^|\.)google\.[a-z.]+$/.test(expected.hostname)
            && expected.pathname.startsWith('/maps/search')
            && /(^|\.)google\.[a-z.]+$/.test(actual.hostname)
            && /^\/maps\/(search|place|dir)\b/.test(actual.pathname)
          if (!mapsRedirect && (expected.origin !== actual.origin || expected.pathname !== actual.pathname || [...expected.searchParams].some(([key, value]) => actual.searchParams.get(key) !== value))) throw new Error('Khula page wahi hai jo manga tha, ye pakka nahi ho paya.')
        }
        return { success: true, message: 'Page khul gaya, check kar liya.' }
      }
      await new Promise((resolve) => setTimeout(resolve, 100))
    }
    throw new Error('Browser loading timed out; outcome is unconfirmed.')
  }
  function navigation(data: Command) {
    if (!data || typeof data.kind !== 'string') return Promise.resolve({ success: false, message: 'Browser wala kaam samajh nahi aaya.' })
    if (data.kind === 'stop') return execute(data).catch((e: Error) => ({ success: false, message: e.message }))
    if (!data.executionId || !/^[a-zA-Z0-9_.:-]{1,100}$/.test(data.executionId) || !data.expectedDocumentId) return Promise.resolve({ success: false, message: 'Page se bandhi kaam ki pehchan chahiye, bina uske kuch nahi karungi.' })
    const fingerprint = JSON.stringify(data), existing = jobs.get(data.executionId)
    if (existing) return existing.fingerprint === fingerprint ? existing.result : Promise.resolve({ success: false, message: 'Wahi kaam ki pehchan alag baat ke saath phir aayi hai, isliye kuch nahi kiya.' })
    if (activeExecution || jobs.size >= 500) return Promise.resolve({ success: false, message: 'Ek browser step chal raha hai ya record bhar gaya hai. Abhi wala plan dekh lo.' })
    activeExecution = true
    const result = (async () => {
      await storageReady
      const { navigationJournal = {} } = await api.storage.session.get('navigationJournal')
      const journal = navigationJournal as Record<string, { fingerprint: string; outcome?: { success: boolean; message: string } }>
      const prior = journal[data.executionId!]
      if (prior) return prior.fingerprint === fingerprint ? prior.outcome || { success: false, message: 'Extension dobara chalu hone se ye result pakka nahi raha. Nayi baat bolkar shuru karo.' } : { success: false, message: 'Kaam ki pehchan me gadbad hai, isliye kuch nahi kiya.' }
      if (Object.keys(journal).length >= 500) return { success: false, message: 'Kaam ka record bhar gaya hai. Naye kaam se pehle extension dobara load karo.' }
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
    if (action === 'tabs' || action === 'tabWork') {
      // Tab list hamesha taaza padho: band tab ka kaam sync par hi
      // imaandaar fail hota hai, purani list par kaam nahi chalta.
      const synced = await refreshTabWork()
      if (action === 'tabs') {
        return {
          tabs: tabWork.tabs, activeTabId: tabWork.activeTabId,
          steps: tabWork.steps, white_box: whiteBoxLines(tabWork),
          message: synced.message,
        }
      }
      // Asal tab badalna guarded navigation ('switch') se hota hai;
      // yahan sirf haalat likhne se "tab badal gaya" jhooth hoga.
      if ((payload as TabWorkOp)?.op === 'switch') {
        return {
          ok: false,
          message: 'Tab badalna guarded raaste se hoga; pehle tab badlo, phir kaam ki haalat yahan dikhegi.',
          tabs: tabWork.tabs, activeTabId: tabWork.activeTabId,
          steps: tabWork.steps, white_box: whiteBoxLines(tabWork),
        }
      }
      const result = applyTabWorkOp(tabWork, payload as TabWorkOp)
      tabWork = result.state
      return {
        ok: result.ok, message: result.message, tabs: tabWork.tabs,
        activeTabId: tabWork.activeTabId, steps: tabWork.steps,
        white_box: result.white_box,
      }
    }
    if (action === 'groupTabs') {
      // Tab-group sirf izaazat ke saath, sirf isi window ke khule tab.
      if (!(await api.storage.session.get('analysisConsent')).analysisConsent) {
        return { ok: false, message: 'Tab group ke liye pehle shopping analysis ki izaazat on karo.' }
      }
      await refreshTabWork()
      const input = payload as { tabIds?: string[]; title?: string; color?: string } | null
      const planned = planTabGroup(tabWork, input?.tabIds || [], input?.title, input?.color)
      if (!planned.ok) return { ok: false, message: planned.message }
      const numeric = planned.plan.tabIds.map(Number)
      if (numeric.some((id) => !Number.isSafeInteger(id))) {
        return { ok: false, message: 'Tab ki pehchan sahi nahi hai, group nahi banaya.' }
      }
      try {
        const groupId = await (api.tabs.group as unknown as (options: { tabIds: number[] }) => Promise<number>)({ tabIds: numeric })
        await (api.tabGroups.update as unknown as (id: number, props: { title: string; color: string; collapsed: boolean }) => Promise<unknown>)(groupId, {
          title: planned.plan.title,
          color: planned.plan.color as chrome.tabGroups.Color,
          collapsed: false,
        })
        const grouped = await (api.tabs.query as unknown as (query: { groupId: number }) => Promise<unknown[]>)({ groupId })
        const ok = grouped.length === numeric.length
        return {
          ok, groupId,
          message: ok
            ? `${numeric.length} tab "${planned.plan.title}" group me aa gaye, check kar liya.`
            : 'Group bana par saare tab usme pakke nahi hue — screen dekh lo.',
          white_box: whiteBoxLines(tabWork),
        }
      } catch {
        return { ok: false, message: 'Tab group nahi ban paya. Kuch badla nahi hai.' }
      }
    }
    if (action === 'navigation') return navigation(payload as Command)
    if (action === 'getToken') return (await api.storage.session.get('authToken')).authToken || null
    if (action === 'clearToken') { await api.storage.session.remove('authToken'); return true }
    if (action === 'setToken') {
      if (typeof payload !== 'string' || payload.length < 20 || payload.length > 16384 || /\s/.test(payload)) throw new Error('Pehchan sahi nahi hai.')
      await api.storage.session.set({ authToken: payload }); return true
    }
    if (action === 'agentCursor') {
      if (typeof payload === 'boolean') {
        await api.storage.session.set({ agentCursorEnabled: payload })
        if (!payload) {
          try { const before = await context(false); await runInDocument(before, hideAgentCursorInPage) } catch { /* page na mile to bhi band haalat darj hai */ }
        }
      }
      return { enabled: (await api.storage.session.get('agentCursorEnabled')).agentCursorEnabled !== false }
    }
    if (action === 'consent') { await api.storage.session.set({ analysisConsent: payload === true }); return true }
    if (action === 'highlight') {
      if (!(await api.storage.session.get('analysisConsent')).analysisConsent) throw new Error('Page padhne ke liye pehle "Shopping analysis ki izaazat" on karo.')
      const data = payload as Parameters<ElectronAPI['showAnalysisEvidence']>[0]
      if (!data) throw new Error('Page par kya karna hai, ye batana zaroori hai.')
      const filtering = data.skill === 'filter_reviews'
      const before = await context(), source = new URL(before.url)
      if (source.protocol !== 'https:' || source.port || !['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname) ||
          data.document_id !== before.target.document_id || data.source_url !== source.origin + source.pathname ||
          !['highlight_spec', 'scroll_to_reviews', 'filter_reviews'].includes(data.skill) ||
          (filtering ? !Number.isInteger(data.rating) || data.rating! < 0 || data.rating! > 5 :
            typeof data.expected_text !== 'string' || !data.expected_text || data.expected_text.length > 1000)) throw new Error('Saboot wala page badal gaya hai.')
      if (filtering) {
        if (!/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/p\/itm[a-z0-9]+/i.test(source.pathname)) throw new Error('Reviews chhantne se pehle pakka product page kholo.')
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
      if (after.tabId !== before.tabId || after.target.document_id !== before.target.document_id || after.url !== before.url) return { success: false, error: 'Saboot wala page badal gaya hai.' }
      return results[0]?.documentId === before.target.document_id.slice(9) && results[0]?.result ? { success: true } : { success: false, error: 'Wo saboot ab is page par nahi hai.' }
    }
    if (action === 'pageAction') {
      const data = payload as PageActionRequest
      const kinds = ['page_state', 'scroll_to_reviews', 'capture_reviews', 'load_more_reviews', 'capture_doctors', 'read_form', 'fill_form_field', 'capture_travel']
      if (!data || !kinds.includes(data.kind)) throw new Error('Page par ye kaam main nahi kar sakti.')
      // Reviews padhna/click karna analysis consent ke bina nahi; sirf
      // state/scroll bina content padhe chalta hai.
      if ((data.kind === 'capture_reviews' || data.kind === 'load_more_reviews' || data.kind === 'capture_doctors'
        || data.kind === 'read_form' || data.kind === 'fill_form_field'
        || data.kind === 'capture_travel')
        && !(await api.storage.session.get('analysisConsent')).analysisConsent) {
        throw new Error('Reviews padhne ke liye pehle "Shopping analysis ki izaazat" on karo.')
      }
      if (data.kind === 'fill_form_field'
        && (!/^f\d{1,3}$/.test(data.field_key || '')
          || typeof data.value !== 'string' || !data.value || data.value.length > 2000
          || typeof data.expected_label !== 'string' || data.expected_label.length > 300)) {
        throw new Error('Page par ye kaam main nahi kar sakti.')
      }
      const before = await context()
      if (before.tabId !== data.tabId || before.url !== data.expectedUrl || before.target.document_id !== data.expectedDocumentId) {
        throw new Error('Page badal gaya hai. Apni baat dobara bolo.')
      }
      const source = new URL(before.url)
      if (source.protocol !== 'https:' || source.username || source.password
        || /\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(source.pathname)) {
        throw new Error('Account, cart ya checkout page par Vaani kaam nahi karti.')
      }
      if (data.kind === 'capture_doctors') {
        const mapsPage = /(^|\.)google\.[a-z.]+$/i.test(source.hostname) && source.pathname.startsWith('/maps')
        if (!mapsPage) throw new Error('Pehle Google Maps par doctor khoj wala page kholo.')
      }
      if (data.kind === 'capture_reviews' || data.kind === 'load_more_reviews') {
        const productOrReviews = ['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname)
          && (/\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/product-reviews\/[a-z0-9]{10}|\/p\/itm[a-z0-9]+/i.test(source.pathname)
            || /review/i.test(source.pathname))
        if (!productOrReviews) throw new Error('Pehle Amazon ya Flipkart ka product page kholo.')
      }
      const cursorShown = await showCursor(before, data.kind, data.field_key)
      if (data.kind === 'capture_travel') {
        // Yatra options padhna: koi fixed site list nahi. Sirf padha
        // jata hai, page par click/type kuch nahi hota.
        const travelMode = ['train', 'flight', 'hotel'].includes(data.travel_mode || '')
          ? data.travel_mode! : null
        const result = await runInDocument(
          before, captureTravelOptionsInPage, [travelMode, before.url])
        return { success: true, cursor_shown: cursorShown, travel_options: (result || []).slice(0, 30) }
      }
      if (data.kind === 'page_state') {
        return { success: true, state: await runInDocument(before, readPageStateInPage) }
      }
      if (data.kind === 'scroll_to_reviews') {
        const result = await runInDocument(before, scrollToReviewsInPage)
        const state = await runInDocument(before, readPageStateInPage).catch(() => undefined)
        return { success: true, found: result?.found === true, label: result?.label || '', state }
      }
      if (data.kind === 'capture_reviews') {
        const result = await runInDocument(before, captureReviewsInPage, [30])
        return { success: true, reviews: (result?.reviews || []).slice(0, 30), total_cards: result?.total_cards || 0 }
      }
      if (data.kind === 'capture_doctors') {
        const result = await runInDocument(before, captureDoctorsInPage, [20])
        return { success: true, doctors: (result?.doctors || []).slice(0, 20), total_cards: result?.total_cards || 0 }
      }
      if (data.kind === 'read_form') {
        const result = await runInDocument(before, readFormInPage, [40])
        return { success: true, form: result && Array.isArray(result.fields)
          ? { url: String(result.url || ''), title: String(result.title || ''), fields: result.fields.slice(0, 40) }
          : { url: before.url, title: '', fields: [] } }
      }
      if (data.kind === 'fill_form_field') {
        const result = await runInDocument(before, fillFormFieldInPage,
          [data.field_key!, data.expected_label!, data.value!])
        return { success: result?.filled === true, filled: result?.filled === true,
          verified: result?.verified === true, message: String(result?.message || '') }
      }
      // Load-more click navigation shuru kar sakta hai, isliye document-bound
      // recheck nahi; executor baad me context observe karke verify karta hai.
      const results = await api.scripting.executeScript({
        target: { tabId: before.target.tab_id, documentIds: [before.target.document_id.slice(9)] },
        world: 'ISOLATED', func: clickLoadMoreReviewsInPage,
      })
      const result = results.find((item) => item.documentId === before.target.document_id.slice(9) && item.frameId === 0)?.result
      if (!result) throw new Error('Page padha nahi gaya. Page ki izaazat aur khula page dekh lo.')
      return { success: true, clicked: result.clicked === true, label: result.label || '', href: result.href || '' }
    }
    if (action === 'capture' || action === 'offers') {
      if (!(await api.storage.session.get('analysisConsent')).analysisConsent) throw new Error('Page padhne ke liye pehle "Shopping analysis ki izaazat" on karo.')
      const before = await context()
      if (payload !== before.tabId) throw new Error('Saamne wala tab badal gaya hai.')
      const profile = retailerProfile(before.url)
      if (!profile) throw new Error('Khoj wala ya pakka product page kholo, phir try karo.')
      if (action === 'capture') {
        if (!['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(new URL(before.url).hostname)) {
          const read = await runInDocument(before, captureStructuredProduct, [null, null, profile])
          const benefits = read?.success ? await runInDocument(before, captureShoppingBenefits, [null, null, profile]) : {}
          return read?.success && read.snapshot ? { ...read, snapshot: { ...read.snapshot, ...benefits, document_id: before.target.document_id } } : { success: false, error: 'Product ki pakki detail abhi nahi mil rahi.' }
        }
        const pricing = await runInDocument(before, readProductPricing)
        if (!pricing) throw new Error('Product ka daam padha nahi gaya.')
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
    if (action === 'getBackendUrl') return { url: await backendUrl() }
    if (action === 'setBackendUrl') {
      const clean = normalizeBackendUrl(payload)
      if (!clean) throw new Error('Backend ka pata sahi nahi laga — https wala poora pata likho, http sirf localhost par chalega. Kuch badla nahi hai.')
      await configStorage.set({ backendUrl: clean })
      return { url: clean }
    }
    if (action === 'backend') {
      const data = payload as Parameters<ElectronAPI['requestBackend']>[0]
      const requested = new URL(data.url)
      const configured = await backendUrl()
      // Panel configured pata bhejta hai; purana panel localhost
      // bhejta tha — dono maane jate hain, asal baat configured
      // backend se hi hoti hai. Bahari anjaan origin kabhi nahi.
      const allowedOrigins = [configured, 'http://localhost:8000', 'http://127.0.0.1:8000']
      if (!allowedOrigins.includes(requested.origin) || requested.username || requested.password || !requested.pathname.startsWith('/v1/') ||
          !['GET', 'POST', 'PATCH', 'DELETE'].includes(data.method) || data.body !== undefined && (typeof data.body !== 'string' || new TextEncoder().encode(data.body).length > 262144)) throw new Error('Backend wali baat sahi nahi lagi.')
      const token = (await api.storage.session.get('authToken')).authToken
      const headers: Record<string, string> = { Accept: 'application/json' }
      for (const [key, value] of Object.entries(data.headers || {})) {
        if (['content-type', 'x-event-id', 'x-expected-version'].includes(key.toLowerCase()) && typeof value === 'string') headers[key] = value
        if (key.toLowerCase() === 'x-shopping-cloud-opt-in' && value === 'true') headers['x-shopping-cloud-opt-in'] = value
        if (key.toLowerCase() === 'authorization' && token) headers.Authorization = `Bearer ${token}`
      }
      const response = await fetch(configured + requested.pathname + requested.search, { method: data.method, headers, body: data.body, credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(120000) })
      if (response.status === 204 && data.method === 'DELETE' && requested.pathname === '/v1/auth/data') await api.storage.session.set({ analysisConsent: false })
      const reader = response.body?.getReader(), chunks: Uint8Array[] = []
      const responseLimit = data.method === 'POST' && requested.pathname === '/v1/ai/voice/synthesize' ? 1400000 : 1048576
      let size = 0
      if (reader) try { while (true) { const part = await reader.read(); if (part.done) break; size += part.value.byteLength; if (size > responseLimit) throw new Error('Backend ka jawab bahut bada hai.'); chunks.push(part.value) } } finally { await reader.cancel().catch(() => {}) }
      const bytes = new Uint8Array(size); let offset = 0
      for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.length }
      return { status: response.status, headers: { 'content-type': response.headers.get('content-type') || 'application/json' }, body: new TextDecoder().decode(bytes) }
    }
    throw new Error('Extension se ye kaam nahi hoga.')
  }
  return { handle }
}

if (typeof chrome !== 'undefined' && chrome.runtime?.onMessage) {
  const controller = createExtensionController(chrome)
  void chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true })
  chrome.runtime.onMessage.addListener((message, sender, respond) => {
    if (!trustedPanel(sender, chrome.runtime.id) || !message || typeof message.action !== 'string') { respond({ ok: false, error: 'Ye baat bharosemand jagah se nahi aayi, isliye nahi maani.' }); return false }
    void controller.handle(message.action, message.payload).then((value) => respond({ ok: true, value }), (error: Error) => respond({ ok: false, error: error.message || 'Extension wala kaam nahi ho paya.' }))
    return true
  })
}
