import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { BrowserShell } from './components/browser/BrowserShell'
import { INITIAL_TABS } from './data/mockBrowserData'
import type { AgentEvent, AgentRunState } from './types/agentEvents'
import type { BackendConnectionStatus } from './types/assistant'
import type { BrowserTab } from './types/browser'
import type { OrbOverlayBounds } from './types/electron'
import type { AnalysisProduct, ShoppingAnalysis } from './types/assistant'
import { apiClient, NetworkError } from './services/apiClient'
import { NavigationOrchestrator, drainRuntimeNavigation, localNavigationPlan, type NavigationRunSnapshot } from './services/navigationOrchestrator'
import type { BrowserCommand } from './utils/browserConversation'
import { planConversation, socialConversationReply, shoppingOptionUrl, updateShoppingPreferences, planBrowserFeedback, rememberBrowserOutcome, isMarketShoppingRequest, describeBrowserCommand, requestedReviewRating, type BrowserDialogue } from './utils/browserConversation'
import type { RuntimeReply } from './types/assistant'
import type { ConversationTurn } from './types/assistant'
import { buildReadDiagnostic, isSupportedProductAddress, rawCaptureFallback } from './utils/snapshotExtractor'

function App({ initialTabs = INITIAL_TABS }: { initialTabs?: BrowserTab[] }) {
  const [tabs, setTabs] = useState<BrowserTab[]>(initialTabs)
  const [activeTabId, setActiveTabId] = useState<string>((initialTabs.find((tab) => tab.isActive) || initialTabs[0]).id)
  const [agentEvents, setAgentEvents] = useState<AgentEvent[]>([])
  const lastVoiceTurnFailed = useRef(false)
  const recordEvent = (type: AgentEvent['type'], message: string) => {
    if (type === 'action_failed' || type === 'agent_failed') lastVoiceTurnFailed.current = true
    if (type === 'agent_completed') lastVoiceTurnFailed.current = false
    setAgentEvents((events) => [...events, { id: crypto.randomUUID(), type, message, timestamp: Date.now(), stepId: type.startsWith('action_') ? `command-${analysisGeneration.current}` : undefined }].slice(-100))
  }
  const [agentRunState, setAgentRunState] = useState<AgentRunState>('idle')
  const [userRequest, setUserRequest] = useState<string | undefined>(undefined)
  const [parsedIntent, setParsedIntent] = useState<string | undefined>(undefined)
  const [backendStatus, setBackendStatus] = useState<BackendConnectionStatus>('pending')
  const [conversation, setConversation] = useState<ConversationTurn[]>([])
  const [shoppingJourney, setShoppingJourney] = useState<RuntimeReply | null>(null)
  const runtimeConversation = useRef<RuntimeReply | null>(null)
  const runtimeCancellation = useRef<Promise<void> | null>(null)
  const runtimeBusy = useRef(false)
  const marketDialogue = useRef(false)
  const pendingSearch = useRef<string | undefined>(undefined)
  const navigationPending = useRef(false)
  const navigationController = useRef(new NavigationOrchestrator())
  const [navigationRun, setNavigationRun] = useState<NavigationRunSnapshot | null>(null)
  const lastAssistantReply = useRef('')
  const browserDialogue = useRef<BrowserDialogue>({})
  const appendTurn = (role: 'user' | 'assistant', text: string) => {
    if (role === 'assistant') lastAssistantReply.current = text
    setConversation((turns) => [...turns, { id: crypto.randomUUID(), role, text }].slice(-40))
  }
  const [analysis, setAnalysis] = useState<ShoppingAnalysis | null>(null)
  const [analysisError, setAnalysisError] = useState('')
  const [analysisConsent, setAnalysisConsent] = useState(false)
  const [cloudFallbackConsent, setCloudFallbackConsent] = useState(false)
  const [privacyStatus, setPrivacyStatus] = useState('')
  const analysisGeneration = useRef(0)
  const capturedProducts = useRef(new Map<string, AnalysisProduct>())
  const confirmedBudget = useRef<string | undefined>(undefined)
  const confirmedSpecs = useRef<Record<string, string>>({})
  const activeContext = useRef({ id: activeTabId, url: '' })

  // SAARTHI is adaptive and voice-first: closed by default so webpage gets full width
  const [isSaarthiPanelOpen, setIsSaarthiPanelOpen] = useState(location.protocol === 'chrome-extension:')
  const [searchQuery, setSearchQuery] = useState('')
  const handleVoiceListening = useCallback((listening: boolean) => setAgentRunState(listening ? 'listening' : 'idle'), [])

  const activeTab = tabs.find((tab) => tab.id === activeTabId) || tabs[0]
  const currentUrl = activeTab?.url || 'https://www.google.com'
  useLayoutEffect(() => { activeContext.current = { id: activeTabId, url: currentUrl } }, [activeTabId, currentUrl])

  const handleStopShopping = (cancelSavedWork = true) => {
    navigationController.current.cancel()
    setAgentEvents((events) => events.map((event) => event.type === 'action_started' ? { ...event, type: 'action_failed', message: 'Stopped before outcome confirmation' } : event))
    const owned = runtimeConversation.current
    if (cancelSavedWork && owned) {
      const previous = runtimeCancellation.current || Promise.resolve()
      const cancelled = previous.catch(() => {}).then(async () => {
        const latest = await apiClient.getAiConversation(owned.conversation_id)
        const reply = await apiClient.sendAiEvent(owned.conversation_id, { event_id: crypto.randomUUID(), expected_version: latest.version, kind: 'cancel' })
        if (runtimeConversation.current?.conversation_id === reply.conversation_id) runtimeConversation.current = reply
      }).catch(() => { setAnalysisError('Local browser work stopped; backend cancellation could not be confirmed. Check the conversation before starting more work.') })
      runtimeCancellation.current = cancelled
    }
    marketDialogue.current = false
    if (navigationPending.current) recordEvent('action_failed', 'Browser command stopped')
    analysisGeneration.current += 1
    if (navigationPending.current) {
      const target = activeContext.current
      void window.electronAPI?.conversationNavigation({ kind: 'stop', tabId: target.id, expectedUrl: target.url }).catch(() => {})
      navigationPending.current = false
    }
    window.speechSynthesis?.cancel()
    window.electronAPI?.setOrbSpeaking(false)
    setAgentRunState('idle')
  }

  const runNavigation = async (commands: BrowserCommand[], generation: number) => {
    const native = window.electronAPI
    if (!native) { appendTurn('assistant', 'Browser navigation requires the desktop app.'); setAgentRunState('failed'); return }
    navigationPending.current = true
    setParsedIntent('Navigation orchestration')
    let observed = { tabId: activeContext.current.id, url: activeContext.current.url }
    try {
      const result = await navigationController.current.start(commands, {
        observe: () => native.getNavigationContext(),
        execute: (command, before, stepId) => native.conversationNavigation({
          ...(command.kind === 'switch' ? { kind: 'switch' as const, targetTabId: command.tabId } : command),
          tabId: before.tabId, expectedUrl: before.url, expectedDocumentId: before.target.document_id, executionId: stepId,
        }),
        stop: () => { const active = activeContext.current; void native.conversationNavigation({ kind: 'stop', tabId: active.id, expectedUrl: active.url }).catch(() => {}) },
        observed: (context) => {
          if (generation !== analysisGeneration.current) return
          observed = { tabId: context.tabId, url: context.url }
          setActiveTabId(context.tabId)
          setTabs((previous) => previous.map((tab) => ({ ...tab, isActive: tab.id === context.tabId, ...(tab.id === context.tabId ? { url: context.url } : {}) })))
        },
        changed: (run) => {
          if (generation !== analysisGeneration.current) return
          setNavigationRun(run)
          setAgentRunState(run.status === 'completed' ? 'completed' : run.status === 'failed' ? 'failed' : run.status === 'executing' || run.status === 'planned' ? 'executing' : 'idle')
          setAgentEvents(run.steps.map((step) => ({ id: step.step_id, stepId: step.step_id, timestamp: Date.now(),
            type: step.status === 'executing' ? 'action_started' : step.status === 'completed' ? 'action_completed' : ['unknown', 'failed'].includes(step.status) ? 'action_failed' : 'navigation_planned',
            action: step.command.kind, message: describeBrowserCommand(step.command) + ' · ' + step.status })))
        },
      })
      if (generation === analysisGeneration.current) {
        if (result.status === 'completed') {
          browserDialogue.current = rememberBrowserOutcome(browserDialogue.current, commands, observed)
          const last = commands.at(-1)
          appendTurn('assistant', last?.kind === 'open_result'
            ? `Result ${last.index} khul gaya. Yeh pasand hai, doosra dekhein, ya iski details poochhni hain?`
            : browserDialogue.current.searchUrl === observed.url
              ? 'Search results aa gaye. Pehla result kholun, ya budget aur preference badalni hai?'
              : 'Ho gaya. Ab aage kya dekhna hai?')
        } else appendTurn('assistant', result.message)
      }
    } catch (error) {
      if (generation === analysisGeneration.current) { appendTurn('assistant', error instanceof Error ? error.message : 'Navigation plan failed.'); setAgentRunState('failed') }
    } finally { if (generation === analysisGeneration.current) navigationPending.current = false }
  }

  const drainShopping = (reply: RuntimeReply, generation: number) => drainRuntimeNavigation(apiClient, reply, {
    observe: () => window.electronAPI!.getNavigationContext(),
    capture: (tabId) => window.electronAPI!.extractPageSnapshot(tabId),
    searchOffers: (tabId) => window.electronAPI!.extractSearchOffers(tabId),
    navigate: (url, before, stepId) => window.electronAPI!.conversationNavigation({ kind: 'navigate', url,
      tabId: before.tabId, expectedUrl: before.url, expectedDocumentId: before.target.document_id, executionId: stepId }),
    alive: () => generation === analysisGeneration.current,
    replied: (update) => { if (generation === analysisGeneration.current) setShoppingJourney(update) },
    progress: (message, dispatchId, status) => {
      if (generation !== analysisGeneration.current) return
      setAgentRunState('executing')
      setAgentEvents((events) => [...events, { id: crypto.randomUUID(), stepId: dispatchId, timestamp: Date.now(), message,
        type: status === 'executing' ? 'action_started' : status === 'completed' ? 'action_completed' : 'action_failed' }].slice(-100))
    },
  })

  const handleRestoreShopping = async () => {
    if (!analysisConsent) { setPrivacyStatus('Allow shopping analysis before restoring stored shopping data.'); return }
    if (runtimeBusy.current || navigationPending.current) return
    const generation = ++analysisGeneration.current
    setAgentRunState('processing')
    setAnalysis(null); setAnalysisError(''); setUserRequest('Restore previous shopping')
    try {
      const saved = await apiClient.restoreAiConversation()
      if (generation !== analysisGeneration.current) return
      if (!saved) { appendTurn('assistant', 'Is identity ke liye saved shopping nahi mili. Apni shopping need batayein.'); setAgentRunState('idle'); return }
      runtimeConversation.current = saved
      setShoppingJourney(saved)
      marketDialogue.current = !!(saved.market_draft || saved.market_result)
      setNavigationRun(null)
      setBackendStatus('connected')
      appendTurn('assistant', saved.market_draft
        ? 'Pichli shopping details mil gayi hain. Missing detail batayein; koi browser action dobara nahi chala.'
        : saved.work_ids.length ? 'Pichli shopping mil gayi hai. Pending read-only checks ke liye “continue saved search” boliye. Unconfirmed purana action repeat nahi hoga.'
        : 'Pichli shopping mil gayi hai. Saved prices purane ho sakte hain. Fresh store checks ke liye “refresh prices” boliye; purana browser action replay nahi hua.')
      recordEvent('agent_paused', 'Saved shopping restored; prices may be old. No browser work replayed; waiting for your request.')
      setAgentRunState('idle')
    } catch (error) {
      if (generation !== analysisGeneration.current) return
      const message = error instanceof Error ? error.message : 'Saved shopping could not be restored.'
      setAnalysisError(message); appendTurn('assistant', message); setAgentRunState('failed')
    }
  }

  const handleContinueShopping = async () => {
    if (!analysisConsent) { setPrivacyStatus('Allow shopping analysis before continuing stored shopping checks.'); return }
    if (runtimeBusy.current || navigationPending.current) return
    const generation = ++analysisGeneration.current
    setUserRequest('Continue saved search'); setAgentRunState('processing'); setAnalysisError('')
    try {
      await runtimeCancellation.current
      if (generation !== analysisGeneration.current) return
      const current = runtimeConversation.current || await apiClient.restoreAiConversation()
      if (generation !== analysisGeneration.current) return
      if (!current) { appendTurn('assistant', 'Saved shopping nahi mili. Apni shopping need batayein.'); setAgentRunState('idle'); return }
      const latest = await apiClient.getAiConversation(current.conversation_id)
      if (generation !== analysisGeneration.current) return
      runtimeConversation.current = latest; setShoppingJourney(latest)
      marketDialogue.current = !!(latest.market_draft || latest.market_result)
      if (!latest.work_ids.length) {
        appendTurn('assistant', latest.market_draft ? 'Saved details mil gayi hain. Agli missing detail batayein.' : 'Koi pending browser check nahi hai. Fresh store prices ke liye “refresh prices” boliye.')
        setAgentRunState('idle'); return
      }
      navigationPending.current = true
      const completed = await drainShopping(latest, generation)
      if (generation !== analysisGeneration.current) return
      runtimeConversation.current = completed.reply; setShoppingJourney(completed.reply)
      appendTurn('assistant', [completed.reply.speech_text || completed.reply.message, completed.note].filter(Boolean).join(' '))
      setAgentRunState(completed.reply.work_ids.length ? 'idle' : completed.reply.status === 'error' ? 'failed' : 'completed')
    } catch (error) {
      if (generation !== analysisGeneration.current) return
      const message = error instanceof Error ? error.message : 'Saved browser checks could not be continued.'
      setAnalysisError(message); appendTurn('assistant', message); setAgentRunState('failed')
    } finally { if (generation === analysisGeneration.current) navigationPending.current = false }
  }

  const handleAskShopping = async (question: string) => {
    const social = socialConversationReply(question)
    if (/^(?:continue|resume) (?:saved )?(?:search|browser checks)[.!?]*$/i.test(question.trim())) { await handleContinueShopping(); return }
    if (/^(?:restore|resume|continue)(?: (?:previous|saved))? shopping[.!?]*$|^(?:pichli|purani) shopping (?:kholo|dikhao|continue karo)[.!?]*$/i.test(question.trim())) {
      await handleRestoreShopping(); return
    }
    if (navigationPending.current || navigationController.current.snapshot()?.status === 'paused') handleStopShopping()
    const generation = ++analysisGeneration.current
    const target = { ...activeContext.current }
    window.speechSynthesis?.cancel()
    setAgentRunState('processing')
    setUserRequest(question)
    setAgentEvents([{ id: crypto.randomUUID(), type: 'agent_started', message: 'Understanding your request', timestamp: Date.now() }])
    const reviewRating = requestedReviewRating(question)
    if (reviewRating === null && !social) setAnalysis(null)
    if (!social) setNavigationRun(null)
    setAnalysisError('')
    setParsedIntent(undefined)
    appendTurn('user', question)
    if (/^(?:(?:open|show) (?:shopping )?option [1-9]\d?|option [1-9]\d? kholo)[.!?।]*$/i.test(question.trim())) {
      const current = runtimeConversation.current
      if (!analysisConsent || !current?.market_result?.discovery) { appendTurn('assistant', 'Pehle shopping options ki fresh search karte hain.'); setAgentRunState('idle'); return }
      try {
        const latest = await apiClient.getAiConversation(current.conversation_id)
        if (generation !== analysisGeneration.current) return
        if (latest.version !== current.version) { runtimeConversation.current = latest; setShoppingJourney(latest); appendTurn('assistant', 'Options update hue hain. Screen dekhkar option number phir bataiye.'); setAgentRunState('idle'); return }
        const url = shoppingOptionUrl(question, current.market_result)
        if (!url) { appendTurn('assistant', 'Woh option available ya fresh nahi hai. Fresh search karte hain.'); setAgentRunState('idle'); return }
        marketDialogue.current = false
        confirmedBudget.current = current.market_result.max_total || undefined
        confirmedSpecs.current = { ...current.market_result.discovery!.preferences }
        await runNavigation([{ kind: 'navigate', url }], generation)
      } catch { if (generation === analysisGeneration.current) { appendTurn('assistant', 'Option verify nahi ho saka. Koi page nahi khola.'); setAgentRunState('failed') } }
      return
    }
    if (reviewRating !== null) {
      if (!analysisConsent) { appendTurn('assistant', 'Allow shopping analysis before reading or filtering review cards.'); setAgentRunState('idle'); return }
      try {
        const native = window.electronAPI
        if (!native) throw new Error('Review filtering needs the browser plugin.')
        const before = await native.getNavigationContext()
        if (generation !== analysisGeneration.current) return
        if (!isSupportedProductAddress(before.url)) throw new Error('Open a supported product page and load its reviews first.')
        const source = new URL(before.url)
        recordEvent('action_started', reviewRating ? `Show only loaded ${reviewRating}-star reviews` : 'Clear the local review filter')
        setAgentRunState('executing')
        const result = await native.showAnalysisEvidence({ skill: 'filter_reviews', rating: reviewRating, document_id: before.target.document_id, source_url: source.origin + source.pathname, expected_text: '' })
        if (generation !== analysisGeneration.current) return
        const message = result.message || result.error || 'Review filter outcome could not be confirmed.'
        recordEvent(result.success ? 'action_completed' : 'action_failed', message)
        appendTurn('assistant', message)
        setAgentRunState(result.success ? 'completed' : 'failed')
      } catch (error) {
        if (generation !== analysisGeneration.current) return
        const message = error instanceof Error ? error.message : 'Review filtering is unavailable.'
        recordEvent('action_failed', message); appendTurn('assistant', message); setAgentRunState('failed')
      }
      return
    }
    const preferences = updateShoppingPreferences(question, { budget: confirmedBudget.current, specs: confirmedSpecs.current })
    confirmedBudget.current = preferences.budget
    confirmedSpecs.current = preferences.specs
    const feedback = runtimeConversation.current?.market_result?.discovery ? null : planBrowserFeedback(question, browserDialogue.current, { tabId: target.id, url: target.url })
    if (feedback) {
      if (feedback.budget) confirmedBudget.current = feedback.budget
      if (feedback.stopped) handleStopShopping()
      if (feedback.commands) await runNavigation(feedback.commands, generation)
      else { browserDialogue.current = { ...browserDialogue.current, prompt: feedback.prompt }; appendTurn('assistant', feedback.reply || 'Aage kya badalna hai?'); setAgentRunState('completed') }
      return
    }
    if (!social) browserDialogue.current = { ...browserDialogue.current, prompt: undefined }
    const marketIntent = isMarketShoppingRequest(question)
    if (marketIntent) { marketDialogue.current = true; capturedProducts.current.clear() }
    const savedDiscovery = runtimeConversation.current?.market_result?.discovery
    const cameraFeedback = savedDiscovery && Object.keys(savedDiscovery.preferences || {}).some((key) => key.startsWith('priority_camera')) && /^(?:mainly |mostly |focus on |zyada |ज़्यादा )?(?:selfies?|photos?|photography|video|सेल्फी|फोटो|वीडियो)(?: quality| zyada| chahiye| ज़्यादा| चाहिए)?[.!?।]*$/i.test(question.trim())
    const discoveryFeedback = !!savedDiscovery && (!!cameraFeedback || /^(?:(?:something cheaper|show cheaper|cheaper|thoda sasta|sasta|सस्ता)(?: dikhao| chahiye| दिखाओ)?|(?:refine search|change preferences)\s+.+)[.!?।]*$/i.test(question.trim()))
    const forceRuntime = social ? analysisConsent : discoveryFeedback || (marketDialogue.current && !isSupportedProductAddress(target.url)) || marketIntent || runtimeConversation.current?.market_draft != null || runtimeConversation.current?.market_result != null && /\b(open|offers?|discounts?|coupons?|cashback|deals?|cheapest|excluded|coverage|refresh|refine)\b|ऑफर|डिस्काउंट|कूपन/i.test(question)
    const localSteps = marketIntent ? null : localNavigationPlan(question, tabs, target.id, pendingSearch.current)
    const plan: ReturnType<typeof planConversation> = forceRuntime ? { analyze: true } : planConversation(question, tabs, pendingSearch.current, target.id)
    if (!social) pendingSearch.current = plan.pendingSearch
    if (plan.pendingSearch) browserDialogue.current = {}
    if (localSteps) { pendingSearch.current = undefined; await runNavigation(localSteps, generation); return }
    const compound = /\b(then|phir|aur phir)\b|;|और फिर/i.test(question)
    const navigationGoal = !forceRuntime && (compound || /\b(open|navigate|search|kholo|dhoondo|dikhao|dikhado|take me|browser)\b/i.test(question) && (/\b(amazon|flipkart|google)\b/i.test(question) || plan.analyze))
    if (navigationGoal && /\b(do not|dont|don't|mat|nahi|buy|checkout|pay|payment|delete|login|purchase|add to cart)\b|नहीं|मत/i.test(question)) {
      appendTurn('assistant', 'No browser steps were executed. Negated requests, checkout, payment, login and cart changes are not navigation permissions.')
      setAgentRunState('idle')
      return
    }
    if (navigationGoal) {
      if (!analysisConsent) { appendTurn('assistant', 'Allow analysis in Data and privacy to plan this navigation request. Simple direct browser commands remain available locally.'); setAgentRunState('idle'); return }
      try {
        const context = await window.electronAPI?.getNavigationContext()
        if (generation !== analysisGeneration.current) return
        const host = context ? new URL(context.url).hostname : ''
        const site = /(^|\.)amazon\.in$/.test(host) ? 'amazon' : /(^|\.)flipkart\.com$/.test(host) ? 'flipkart' : /(^|\.)google\.com$/.test(host) ? 'google' : null
        const proposed = await apiClient.planBrowserNavigation(question, tabs.map((tab) => tab.id), site)
        if (generation !== analysisGeneration.current) return
        if (proposed.inference_fallback) appendTurn('assistant', proposed.inference_fallback === 'cloud' ? 'The configured cloud fallback was used for navigation planning.' : 'The navigation model was unavailable; only explicit rule-based planning remains available.')
        if (proposed.status === 'ready') {
          const commands: BrowserCommand[] = proposed.steps.map((step) => {
            if (step.kind === 'navigate' && step.url) return { kind: 'navigate', url: step.url }
            if (step.kind === 'switch' && step.tab_id) return { kind: 'switch', tabId: step.tab_id }
            if (step.kind === 'open_result' && step.index) return { kind: 'open_result', index: step.index }
            if (['back', 'forward', 'reload', 'scroll_down', 'scroll_up'].includes(step.kind)) return { kind: step.kind } as BrowserCommand
            throw new Error('Navigation planner returned an unsupported step.')
          })
          pendingSearch.current = undefined
          await runNavigation(commands, generation)
          return
        }
        if (proposed.status === 'needs_input') { appendTurn('assistant', 'Please specify the website and the browser steps you want. No part of this request was executed. Checkout, payments, login and cart actions are disabled.'); setAgentRunState('idle'); return }
      } catch (error) { if (generation === analysisGeneration.current) { appendTurn('assistant', error instanceof Error ? error.message : 'Navigation planning is unavailable.'); setAgentRunState('failed') }; return }
    }
    if (!plan.analyze) {
      appendTurn('assistant', plan.reply || 'Please clarify your browser request.')
      setAgentRunState('completed')
      return
    }
    let requestedBackend = false
    let localCapture: AnalysisProduct | null = null
    try {
      if (!analysisConsent) {
        appendTurn('assistant', 'Please read Data and privacy and allow analysis before sending questions or captured product details to the backend. Browser commands still work without this permission.')
        recordEvent('agent_completed', 'Waiting for analysis permission')
        setAgentRunState('idle')
        return
      }
      if (!window.electronAPI) throw new Error('Open this assistant in the desktop browser to read a product page.')
      const captured = forceRuntime ? { success: false, snapshot: undefined } : await window.electronAPI.extractPageSnapshot(target.id)
      if (generation !== analysisGeneration.current || activeContext.current.id !== target.id || activeContext.current.url !== target.url) return
      if (!captured.success || !captured.snapshot) {
        if (!forceRuntime && isSupportedProductAddress(target.url)) throw new Error('This product page could not be read. Refresh it and retry, or use Report a page-reading problem. No product answer was generated.')
        requestedBackend = true
        await runtimeCancellation.current
        if (generation !== analysisGeneration.current) return
        let current = runtimeConversation.current
        if (!current) {
          const session = await apiClient.createSession()
          if (generation !== analysisGeneration.current) return
          current = await apiClient.startAiConversation(session.id)
          if (generation !== analysisGeneration.current) return
          runtimeConversation.current = current
        }
        // Only the user's words enter dialogue; page text cannot become commands.
        const browserContext = await window.electronAPI.getNavigationContext()
        if (generation !== analysisGeneration.current) return
        const capabilities = await apiClient.getAiCapabilities()
        if (generation !== analysisGeneration.current) return
        const contextAllowed = capabilities.browser_origins.includes(new URL(browserContext.url).origin)
        runtimeBusy.current = true
        let reply: RuntimeReply
        try {
          reply = await apiClient.sendAiEvent(current.conversation_id, {
            event_id: crypto.randomUUID(), expected_version: current.version, kind: 'text', message: question,
            ...(contextAllowed ? { target: browserContext.target, origin: new URL(browserContext.url).origin } : {}),
          })
        } finally { runtimeBusy.current = false }
        if (runtimeConversation.current?.conversation_id === reply.conversation_id) runtimeConversation.current = reply
        if (generation !== analysisGeneration.current) return
        setShoppingJourney(reply)
        if (reply.market_draft) {
          confirmedBudget.current = reply.market_draft.budget || undefined
          confirmedSpecs.current = { ...reply.market_draft.attributes }
        } else if (reply.market_result?.discovery) {
          confirmedBudget.current = reply.market_result.max_total || undefined
          confirmedSpecs.current = { ...reply.market_result.discovery.preferences }
        }
        let workNote: string | undefined
        if (reply.work_ids.length && !social) {
          navigationPending.current = true
          try {
            const completed = await drainShopping(reply, generation)
            reply = completed.reply; workNote = completed.note
            if (runtimeConversation.current?.conversation_id === reply.conversation_id) runtimeConversation.current = reply
          } finally { if (generation === analysisGeneration.current) navigationPending.current = false }
        }
        if (generation !== analysisGeneration.current) return
        appendTurn('assistant', [reply.speech_text || reply.message, workNote].filter(Boolean).join(' '))
        setBackendStatus('connected')
        const pendingWork = reply.status === 'paused' || reply.work_ids.length > 0
        recordEvent(pendingWork ? 'agent_paused' : 'agent_completed', pendingWork ? 'Waiting for verified browser work' : 'Conversation reply ready')
        setAgentRunState(pendingWork ? 'idle' : reply.status === 'error' ? 'failed' : 'completed')
        return
      }
      const source = captured.snapshot
      const id = `${source.retailer}:${source.retailer_product_id}`.slice(0, 100)
      const knownPrice = /^\d{1,12}(?:\.\d{1,2})?$/.test(source.price) && Number(source.price) > 0 && /^[A-Z]{3}$/.test(source.currency)
      const product: AnalysisProduct = {
        source_url: source.url, reviews: source.reviews || [],
        product: {
          product_id: id, snapshot_id: crypto.randomUUID(), document_id: source.document_id,
          title: source.title, observed_at: source.captured_at,
          price: knownPrice ? source.price : null, currency: knownPrice ? source.currency : null,
          in_stock: source.availability === 'in_stock' ? true : source.availability === 'out_of_stock' ? false : null,
          selected_variant_id: null, variants: [], specs: source.specs || {},
        },
      }
      capturedProducts.current.set(id, product)
      localCapture = product
      while (capturedProducts.current.size > 4) capturedProducts.current.delete(capturedProducts.current.keys().next().value!)
      const candidateBudget = preferences.budget
      const requirements = Object.fromEntries(Object.entries(preferences.specs).filter(([key]) => !key.startsWith('priority_')))
      requestedBackend = true
      const result = await apiClient.analyzeShopping(question, [...capturedProducts.current.values()], { selected_product_id: id, budget: candidateBudget, required_specs: requirements })
      if (generation !== analysisGeneration.current || activeContext.current.id !== target.id || activeContext.current.url !== target.url) return
      setAnalysis(result)
      appendTurn('assistant', [result.answer, result.follow_up].filter(Boolean).join(' '))
      if (result.status !== 'needs_input') { confirmedSpecs.current = requirements; confirmedBudget.current = candidateBudget }
      recordEvent('agent_completed', 'Product evidence answer ready')
      setParsedIntent('Product evidence analysis')
      setBackendStatus('connected')
      setAgentRunState('completed')
    } catch (error) {
      if (generation !== analysisGeneration.current) return
      if (error instanceof NetworkError && localCapture) setAnalysis(rawCaptureFallback(localCapture))
      const message = error instanceof Error ? error.message : 'Shopping analysis is unavailable. Please retry.'
      setAnalysisError(message)
      appendTurn('assistant', message)
      recordEvent('action_failed', 'The request could not be completed')
      if (runtimeConversation.current) {
        const id = runtimeConversation.current.conversation_id
        void apiClient.getAiConversation(id).then((reply) => { if (runtimeConversation.current?.conversation_id === id) runtimeConversation.current = reply }).catch(() => {})
      }
      if (requestedBackend) setBackendStatus(error instanceof NetworkError ? 'disconnected' : 'connected')
      setAgentRunState('failed')
    }
  }
  const isRefreshing = activeTab?.isLoading ?? false
  const canGoBack = activeTab?.canGoBack ?? false
  const canGoForward = activeTab?.canGoForward ?? false

  useEffect(() => {
    if (!window.electronAPI) return
    const electronAPI = window.electronAPI
    let disposed = false
    const startingGeneration = analysisGeneration.current
    if (electronAPI.restoreBrowserTabs) {
      void electronAPI.restoreBrowserTabs().then((state) => {
        if (disposed || startingGeneration !== analysisGeneration.current) return
        if (!state.tabs.some((tab) => tab.id === state.activeTabId)) throw new Error('No active browser tab')
        setTabs(state.tabs)
        setActiveTabId(state.activeTabId)
      }).catch(() => { if (!disposed) setAnalysisError('The browser tabs could not be restored. Restart the preview before asking Saarthi to navigate.') })
    }

    const unsubUrl = electronAPI.onPageUrlChange(({ tabId, url }) => {
      if (tabId === activeContext.current.id && url !== activeContext.current.url && !navigationPending.current) {
        browserDialogue.current = {}
        analysisGeneration.current += 1
        setAnalysis(null)
        setAgentRunState('idle')
        window.speechSynthesis?.cancel()
      }
      setTabs((previous) => previous.map((tab) => (tab.id === tabId ? { ...tab, url } : tab)))
    })
    const unsubTitle = electronAPI.onPageTitleChange(({ tabId, title }) => {
      setTabs((previous) => previous.map((tab) => (tab.id === tabId ? { ...tab, title } : tab)))
    })
    const unsubLoading = electronAPI.onPageLoading(({ tabId, isLoading }) => {
      setTabs((previous) => previous.map((tab) => (tab.id === tabId ? { ...tab, isLoading } : tab)))
    })
    const unsubNavigation = electronAPI.onNavigationState(({ tabId, canGoBack, canGoForward }) => {
      setTabs((previous) => previous.map((tab) => (
        tab.id === tabId ? { ...tab, canGoBack, canGoForward } : tab
      )))
    })
    const unsubNewTab = electronAPI.onNewTabRequested(({ url }) => {
      analysisGeneration.current += 1
      setAnalysis(null)
      setAgentRunState('idle')
      window.speechSynthesis?.cancel()
      const tabId = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
      const newTab: BrowserTab = { id: tabId, title: 'New Tab', url, isActive: true }
      setTabs((previous) => [...previous.map((tab) => ({ ...tab, isActive: false })), newTab])
      setActiveTabId(tabId)
      setSearchQuery('')
      electronAPI.createTab(tabId, url)
    })
    if (location.protocol !== 'chrome-extension:') for (const tab of INITIAL_TABS.slice(1)) electronAPI.createTab(tab.id, tab.url, false)

    return () => {
      disposed = true
      unsubUrl()
      unsubTitle()
      unsubLoading()
      unsubNavigation()
      unsubNewTab()
    }
  }, [])

  useEffect(() => {
    if (location.protocol !== 'chrome-extension:') return
    let disposed = false
    let sequence = 0
    const refreshTabs = async () => {
      const request = ++sequence
      const generation = analysisGeneration.current
      const active = activeContext.current.id
      try {
        const state = await window.electronAPI?.restoreBrowserTabs?.()
        if (!state || disposed || request !== sequence || generation !== analysisGeneration.current || active !== activeContext.current.id) return
        if (!state.tabs.some((tab) => tab.id === state.activeTabId)) return
        setTabs(state.tabs); setActiveTabId(state.activeTabId)
      } catch { if (!disposed) setAnalysisError('Browser tabs could not be refreshed. Work remains paused; check the active tab.') }
    }
    const changed = () => { handleStopShopping(runtimeBusy.current); void refreshTabs() }
    const listed = () => { void refreshTabs() }
    window.addEventListener('saarthi:browser-context-changed', changed)
    window.addEventListener('saarthi:browser-tabs-changed', listed)
    return () => { disposed = true; sequence++; window.removeEventListener('saarthi:browser-context-changed', changed); window.removeEventListener('saarthi:browser-tabs-changed', listed) }
  }, [])

  const handleSelectTab = (tabId: string) => {
    if (tabId === activeTabId) return
    handleStopShopping()
    setAnalysis(null)
    window.electronAPI?.switchTab(tabId)
    setActiveTabId(tabId)
    setTabs((previous) => previous.map((tab) => ({ ...tab, isActive: tab.id === tabId })))
  }

  const handleCloseTab = (tabId: string, event: React.MouseEvent) => {
    event.stopPropagation()
    if (tabs.length <= 1) return
    if (tabId === activeTabId) handleStopShopping()

    const tabIndex = tabs.findIndex((tab) => tab.id === tabId)
    const remainingTabs = tabs.filter((tab) => tab.id !== tabId)
    const nextActive = tabId === activeTabId ? remainingTabs[Math.max(0, tabIndex - 1)] : undefined

    if (nextActive) {
      window.electronAPI?.switchTab(nextActive.id)
      setActiveTabId(nextActive.id)
    }
    window.electronAPI?.closeTab(tabId)
    setTabs(remainingTabs.map((tab) => ({ ...tab, isActive: tab.id === (nextActive?.id || activeTabId) })))
  }

  const handleNewTab = () => {
    handleStopShopping()
    setAnalysis(null)
    const tabId = `tab-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    const newTab: BrowserTab = { id: tabId, title: 'Google', url: 'https://www.google.com', isActive: true }
    setTabs((previous) => [...previous.map((tab) => ({ ...tab, isActive: false })), newTab])
    setActiveTabId(tabId)
    setSearchQuery('')
    window.electronAPI?.createTab(tabId, newTab.url)
  }

  const handleNavigate = (url: string) => {
    handleStopShopping()
    setAnalysis(null)
    if (window.electronAPI) {
      window.electronAPI.navigate(url, activeTabId)
      return
    }
    setTabs((previous) => previous.map((tab) => tab.id === activeTabId ? { ...tab, url, isLoading: true } : tab))
    window.setTimeout(() => {
      setTabs((previous) => previous.map((tab) => {
        if (tab.id !== activeTabId) return tab
        try {
          return { ...tab, url, title: new URL(url).hostname, isLoading: false }
        } catch {
          return { ...tab, url, title: url, isLoading: false }
        }
      }))
    }, 350)
  }

  const handleSearch = (query: string) => {
    setSearchQuery(query)
    handleNavigate(`https://www.google.com/search?q=${encodeURIComponent(query)}`)
  }

  // The avatar opens the shared browser conversation panel.
  const handleActivateAssistant = useCallback(() => {
    setIsSaarthiPanelOpen(true)
  }, [])

  useEffect(() => {
    if (!window.electronAPI) return
    return window.electronAPI.onOrbActivated(handleActivateAssistant)
  }, [handleActivateAssistant])

  const handleIdleOrbBoundsChange = useCallback((bounds: OrbOverlayBounds | null) => {
    window.electronAPI?.updateOrbOverlay(bounds)
  }, [])

  useEffect(() => {
    window.electronAPI?.updateOrbOverlayState(agentRunState, isSaarthiPanelOpen)
  }, [agentRunState, isSaarthiPanelOpen])

  const handleClosePanel = () => {
    // Closing pauses local effects; explicit Stop still cancels saved work.
    handleStopShopping(false)
    apiClient.setCloudFallbackConsent(false); setCloudFallbackConsent(false)
    setIsSaarthiPanelOpen(false)
    setAgentRunState('idle')
  }

  const handleClearExecution = () => {
    handleStopShopping()
    apiClient.setCloudFallbackConsent(false); setCloudFallbackConsent(false)
    runtimeConversation.current = null
    setNavigationRun(null)
    setConversation([])
    setShoppingJourney(null)
    pendingSearch.current = undefined
    browserDialogue.current = {}
    lastAssistantReply.current = ''
    capturedProducts.current.clear()
    confirmedBudget.current = undefined
    confirmedSpecs.current = {}
    setAnalysis(null)
    setAnalysisError('')
    setAgentEvents([])
    setUserRequest(undefined)
    setParsedIntent(undefined)
    setAgentRunState('idle')
  }

  const handleAnalysisConsent = (allowed: boolean) => {
    handleClearExecution()
    setAnalysisConsent(allowed)
    setPrivacyStatus(allowed ? 'Analysis allowed for this app session. You can withdraw it here.' : 'Analysis stopped. Existing server records are removed only by Delete stored shopping data.')
  }
  const handleCheckUsage = async () => {
    if (!analysisConsent) { setPrivacyStatus('Allow analysis before connecting to the backend.'); return }
    const generation = analysisGeneration.current
    try {
      const usage = await apiClient.getOwnUsage()
      if (generation !== analysisGeneration.current) return
      setPrivacyStatus(`Today: ${usage.ai_requests}/${usage.ai_limit} AI turns; ${usage.ai_remaining} remaining. Resets ${new Date(usage.resets_at).toLocaleString()}. Provider: ${usage.processing_provider}${usage.cloud_fallback_enabled ? ' with cloud fallback' : ''}. Counts measure admitted turns, not provider calls, tokens or billed cost.`)
    } catch (error) { if (generation === analysisGeneration.current) setPrivacyStatus(error instanceof Error ? error.message : 'Usage is unavailable.') }
  }
  const handleEraseStoredData = async () => {
    handleClearExecution()
    setAnalysisConsent(false)
    setPrivacyStatus('Deleting stored shopping data…')
    try {
      await apiClient.eraseShoppingData()
      setPrivacyStatus('Stored shopping sessions, checkpoints, snapshots, price observations, alerts and owned review summaries deleted from the active database. Account identity, authentication and usage limits remain. Backups and external provider records follow their retention policies.')
    } catch (error) { setPrivacyStatus(error instanceof Error ? error.message : 'Deletion failed. Stored data may remain; retry.') }
  }

  // Developer verification hook to test UI failure state handling
  const handleSimulateAgentFailure = () => {
    const timestamp = Date.now()
    setIsSaarthiPanelOpen(true)
    setUserRequest('Demonstration failure test')
    setParsedIntent('Simulate agent failure handling for UI validation')
    setAgentRunState('executing')
    setAgentEvents([
      {
        id: `test-started-${timestamp}`,
        type: 'agent_started',
        message: 'Initializing test execution',
        timestamp,
      },
      {
        id: `test-nav-${timestamp}`,
        type: 'navigation',
        action: 'navigate',
        stepId: 'nav-test',
        message: 'Target action simulation',
        timestamp: timestamp + 200,
      },
      {
        id: `test-failed-${timestamp}`,
        type: 'action_failed',
        action: 'navigate',
        stepId: 'nav-test',
        message: 'Simulated connection failure (Test Verification)',
        timestamp: timestamp + 500,
      },
    ])
    setAgentRunState('failed')
  }

  return (
    <BrowserShell
      navigationRun={navigationRun}
      onPauseNavigation={() => navigationController.current.pause()}
      onResumeNavigation={async () => {
        navigationPending.current = true
        try { const run = await navigationController.current.resume(); if (run) appendTurn('assistant', run.message) }
        finally { navigationPending.current = false }
      }}
      analysisConsent={analysisConsent}
      cloudFallbackConsent={cloudFallbackConsent}
      onCloudFallbackConsent={(allowed) => { handleStopShopping(runtimeBusy.current); apiClient.setCloudFallbackConsent(allowed); setCloudFallbackConsent(allowed); setPrivacyStatus(allowed ? 'Optional cloud AI fallback allowed for future requests if the server provider is configured. Inworld voice is separate.' : 'Cloud AI fallback disabled. Earlier provider requests cannot be recalled.') }}
      onAnalysisConsent={handleAnalysisConsent}
      onEraseStoredData={handleEraseStoredData}
      onCheckUsage={handleCheckUsage}
      privacyStatus={privacyStatus}
      diagnosticReport={buildReadDiagnostic(currentUrl, analysisError ? 'read_failed' : 'check_page')}
      conversation={conversation}
      runtimeReply={shoppingJourney}
      onVoiceListening={handleVoiceListening}
      analysis={analysis}
      analysisError={analysisError}
      onAskShopping={handleAskShopping}
      onRestoreShopping={handleRestoreShopping}
      onContinueShopping={handleContinueShopping}
      onVoiceTurn={async (text) => {
        lastAssistantReply.current = ''
        lastVoiceTurnFailed.current = false
        const before = runtimeConversation.current?.version
        await handleAskShopping(text)
        const after = runtimeConversation.current
        return { text: lastAssistantReply.current,
          failed: lastVoiceTurnFailed.current || after?.status === 'error',
          needsInput: !!after && after.version !== before && after.status === 'needs_input',
          progressKey: JSON.stringify(after?.market_draft ?? null) }
      }}
      onStopShopping={handleStopShopping}
      onInterruptShopping={() => handleStopShopping(runtimeBusy.current)}
      tabs={tabs}
      activeTabId={activeTabId}
      onSelectTab={handleSelectTab}
      onCloseTab={handleCloseTab}
      onNewTab={handleNewTab}
      currentUrl={currentUrl}
      onNavigate={handleNavigate}
      onRefresh={() => window.electronAPI?.reload(activeTabId)}
      onGoBack={() => window.electronAPI?.goBack(activeTabId)}
      onGoForward={() => window.electronAPI?.goForward(activeTabId)}
      canGoBack={canGoBack}
      canGoForward={canGoForward}
      isRefreshing={isRefreshing}
      agentEvents={agentEvents}
      agentRunState={agentRunState}
      onActivateAssistant={handleActivateAssistant}
      backendStatus={backendStatus}
      onSimulateAgentFailure={import.meta.env.DEV ? handleSimulateAgentFailure : undefined}
      onClearExecution={handleClearExecution}
      isSaarthiPanelOpen={isSaarthiPanelOpen}
      onToggleSaarthiPanel={() => { if (isSaarthiPanelOpen) handleStopShopping(); setIsSaarthiPanelOpen((open) => !open) }}
      onCloseSaarthiPanel={handleClosePanel}
      searchQuery={searchQuery}
      onSearch={handleSearch}
      userRequest={userRequest}
      parsedIntent={parsedIntent}
      onIdleOrbBoundsChange={handleIdleOrbBoundsChange}
    />
  )
}

export default App
