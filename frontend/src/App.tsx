import { Suspense, lazy, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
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
import { routeSkill, parsePageActionCommand, detectEmergency, EMERGENCY_REPLY, type PageActionCommand, advanceEmailSkill, advanceShoppingRefinement, emptyRefinement, refinementChips, refinementVerifiedReply, advanceHealthSkill, healthChips, healthVerifiedReply, buildHealthSummary, ledgerEntry, type EmailDraft, type EmailSkillState, type EmailStage, type HealthSkillState, type HealthStage, type LedgerEntry, type ShoppingRefinement, type SkillId } from './skills/saarthiSkills.ts'
import { executePageAction, type ReviewSuggestionCard } from './services/pageActionExecutor.ts'
import { PendingActionPoller, type PendingActionHost } from './services/pendingActionRunner.ts'
import { buildToolContextCapture } from './services/toolContextCapture.ts'
import { BookingIntegrationFlow, EmailIntegrationFlow } from './services/integrationsFlow.ts'
import { brainSourceLabel, memoryUsedLabel, memoryCaptureNote, memoryCaptureDone, isTerminalWorkflow, type BrainRouteName, type BrainRouteResponse, type DangerousAction, type WorkflowRead } from './types/workflow.ts'
const PrivacyMemorySettings = lazy(() => import('./components/saarthi/PrivacyMemorySettings.tsx')
  .then((m) => ({ default: m.PrivacyMemorySettings })))
import type { PageFormHost } from './components/saarthi/UniqueSaarthiPanel.tsx'
const UniqueSaarthiPanel = lazy(() => import('./components/saarthi/UniqueSaarthiPanel.tsx')
  .then((m) => ({ default: m.UniqueSaarthiPanel })))
import {
  UNIQUE_SECTION_LABELS, uniqueIntentFromText, uniqueOpenReply,
} from './utils/uniqueSaarthi.ts'
import type { ReviewTrustInput, UniqueSection } from './types/unique.ts'
import {
  decideBrainTurn, seedRefinementFromSlots, slotsLabel, budgetFromSlot,
  openAnswerReply,
  rulesFallbackLabel, RULES_FALLBACK_NO_CONSENT, RULES_FALLBACK_BRAIN_FAILED,
} from './services/brainTurn.ts'
import {
  buildFeedbackPayload, retrievalModeLabel,
  FEEDBACK_NO_CONSENT, KNOWLEDGE_NO_CONSENT,
  type FeedbackVerdict,
} from './services/feedbackKnowledge.ts'
import { isMockBrain, type AccountDeletionRead, type ConsentEventRead, type HealthRead, type MemoryConsentRead, type MemoryRead } from './types/privacy.ts'
const ReminderBillPanel = lazy(() => import('./components/saarthi/ReminderBillPanel.tsx')
  .then((m) => ({ default: m.ReminderBillPanel })))
const TravelPanel = lazy(() => import('./components/saarthi/TravelPanel.tsx')
  .then((m) => ({ default: m.TravelPanel })))
import {
  isTravelDraftComplete, travelDraftFromBrain, travelDraftFromText,
  travelDraftSummary, travelErrorMessage, travelIntentFromText,
  travelPlanLine, validateTravelDraft, type TravelDraft,
} from './utils/travel.ts'
import type { TravelMode } from './types/travel.ts'
import {
  answerBillQuery, answerReminderList, billCreatePayload, billDraftFromBrain,
  billDraftFromText, billDraftSummary, isNoAnswer, isYesAnswer,
  plainDateLabel, plainWhenLabel, reminderBillErrorMessage,
  reminderBillIntentFromText, reminderCreatePayload, reminderDraftFromBrain,
  reminderDraftFromText, reminderDraftSummary, reminderEffectiveAt,
  type BillDraft, type ReminderBillIntent, type ReminderBillSection,
  type ReminderDraft, formatAmount,
} from './utils/reminderBill.ts'
import { LEDGER_LIMIT, gatedAvatarState } from './utils/whiteBox.ts'
import { siteBlockForUrl, type SitePermissionRule } from './utils/sitePermissions.ts'
import { maskSecrets } from './utils/secretMask.ts'
import {
  formatIstTime, SCHEDULE_RECURRENCE_LABELS,
  type ScheduledTaskCreate, type ShortcutCreate, type ShortcutRead,
} from './types/parity.ts'
import {
  buyerGuideSeedFromBrain, parityErrorMessage, scheduledCreateDraft,
  scheduledListReply, shortcutCreateDraft, shortcutListReply,
  shortcutRunDraft, type ParityAction,
} from './utils/parityBrain.ts'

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
  const lastRouteRef = useRef<string>('general')
  const browserDialogue = useRef<BrowserDialogue>({})
  const appendTurn = (role: 'user' | 'assistant', rawText: string) => {
    // Screen par secret kabhi plain nahi — bola hua OTP/password
    // conversation me mask hokar dikhega.
    const text = maskSecrets(rawText)
    if (role === 'assistant') lastAssistantReply.current = text
    setConversation((turns) => [...turns, {
      id: crypto.randomUUID(), role, text,
      ...(role === 'assistant' ? { route: lastRouteRef.current } : {}),
    }].slice(-40))
  }
  const [analysis, setAnalysis] = useState<ShoppingAnalysis | null>(null)
  const [analysisError, setAnalysisError] = useState('')
  const [analysisConsent, setAnalysisConsent] = useState(false)
  const [cloudFallbackConsent, setCloudFallbackConsent] = useState(false)
  const [privacyStatus, setPrivacyStatus] = useState('')
  const analysisGeneration = useRef(0)
  const capturedProducts = useRef(new Map<string, AnalysisProduct>())
  const [ledger, setLedger] = useState<LedgerEntry[]>([])
  const [emailSkill, setEmailSkill] = useState<EmailSkillState | null>(null)
  const emailSkillRef = useRef<EmailSkillState | null>(null)
  const [refinement, setRefinement] = useState<ShoppingRefinement>(emptyRefinement())
  const refinementRef = useRef<ShoppingRefinement>(emptyRefinement())
  const [healthSkill, setHealthSkill] = useState<HealthSkillState | null>(null)
  const healthSkillRef = useRef<HealthSkillState | null>(null)
  const activeSkill = useRef<SkillId | null>(null)
  const skillNeedsInput = useRef(false)
  // Summary/suggestion cards screen par tike rehte hain: navigation, naya
  // turn ya flow khatm hone par gayab nahi hote, sirf user band kare ya
  // Clear/consent-withdraw ho tab hatte hain.
  const [reviewCard, setReviewCard] = useState<ReviewSuggestionCard | null>(null)
  // Vaani ki khaas madad panel: brain intent ya rules phrase se sahi hissa khulta
  // hai; capture kiye reviews usi pal ki tasveer (snapshot) se jaate hain.
  const [uniqueSection, setUniqueSection] = useState<UniqueSection | null>(null)
  const [uniqueNonce, setUniqueNonce] = useState(0)
  // Reminder/bill panel + bolkar wala confirmation flow. Pending draft
  // ek hi rehta hai: "haan" par ek baar banta hai, "nahi" ya nayi baat
  // par chhod diya jata hai — double-create kabhi nahi.
  const [reminderBillSection, setReminderBillSection] = useState<ReminderBillSection | null>(null)
  const [reminderBillNonce, setReminderBillNonce] = useState(0)
  const [reminderBillRefresh, setReminderBillRefresh] = useState(0)
  type PendingReminderBill =
    | { stage: 'confirm_reminder'; draft: ReminderDraft }
    | { stage: 'confirm_bill'; draft: BillDraft }
    | { stage: 'clarify_reminder'; originalText: string; brainRoute: BrainRouteResponse | null }
    | { stage: 'clarify_bill'; originalText: string; brainRoute: BrainRouteResponse | null }
  const pendingReminderBill = useRef<PendingReminderBill | null>(null)
  const reminderBillBusy = useRef(false)
  // Yatra panel + bolkar wala confirmation. Pending draft ek hi rehta
  // hai: "haan" par ek baar plan banta hai, panel se ban jaye to
  // pending hat jata hai — double-plan kabhi nahi, booking kabhi nahi.
  const [travelNonce, setTravelNonce] = useState(0)
  const [travelSeed, setTravelSeed] = useState<TravelDraft | null>(null)
  const [travelRefresh, setTravelRefresh] = useState(0)
  const pendingTravel = useRef<{ draft: TravelDraft } | null>(null)
  const travelBusy = useRef(false)
  // Shortcut/scheduled bolkar wala confirmation. Pending ek hi
  // rehta hai: "haan" par ek baar asal API, "nahi"/nayi baat par
  // chhod diya jata hai — bina haan dangerous kabhi nahi.
  type PendingParity =
    | { action: 'shortcut_create'; payload: ShortcutCreate }
    | { action: 'shortcut_run'; payload: { phrase: string } }
    | { action: 'scheduled_create'; payload: ScheduledTaskCreate }
  const pendingParity = useRef<PendingParity | null>(null)
  const parityBusy = useRef(false)
  const [shortcutScheduleRefresh, setShortcutScheduleRefresh] = useState(0)
  // Buyer guide panel seed: brain category/budget wahi khulega,
  // nonce badle to panel saamne scroll bhi hoga.
  const [buyerGuideSeed, setBuyerGuideSeed] = useState<{
    category: string; budgetMax: number | null; nonce: number
  } | null>(null)
  const [uniqueCapturedReviews, setUniqueCapturedReviews] = useState<ReviewTrustInput[]>([])
  const [emailCard, setEmailCard] = useState<{ draft: EmailDraft; stage: EmailStage; status?: string } | null>(null)
  const [healthCard, setHealthCard] = useState<{ summary: string; stage: HealthStage; status?: string } | null>(null)
  const recordLedger = (entries: LedgerEntry[]) => setLedger((rows) => [...rows, ...entries].slice(-LEDGER_LIMIT))
  // Site niyam aur save kiye kaam panel se yahan aate hain, taaki
  // band site asal navigation par ruke aur boli hui line se save
  // kiya kaam chale — panel ke andar hi band na rahe.
  const siteRulesRef = useRef<SitePermissionRule[]>([])
  const shortcutsRef = useRef<ShortcutRead[]>([])
  const siteBlock = (url: string) => {
    const decision = siteBlockForUrl(siteRulesRef.current, url)
    return decision.blocked ? decision : null
  }
  // open_result/back/forward ka destination pehle se pata nahi hota,
  // isliye band list native hisse (Electron/extension worker) ko
  // bheji jati hai — wahi destination dekh kar kholne se pehle
  // rokta hai. Sirf navigate par check kaafi nahi tha.
  const blockedHosts = () => siteRulesRef.current
    .filter((rule) => rule.mode === 'block')
    .map((rule) => rule.host)
    .slice(0, 100)
  // Card band karna asal me band kare: wahi draft/summary fallback
  // se wapas na aaye. Naya draft/summary aaye to phir dikhega.
  const [dismissedEmailKey, setDismissedEmailKey] = useState('')
  const [dismissedHealthKey, setDismissedHealthKey] = useState('')
  // Email bhejna / appointment booking backend gate se: pehla confirm par
  // draft/request + confirm summary, dusre confirm par hi send/book.
  // Card par antim haalat flow ke onStatus se tika rehta hai.
  const [emailFlow] = useState(() => new EmailIntegrationFlow(apiClient, {
    emit: (entry) => recordLedger([entry]),
    onStatus: (status) => setEmailCard((card) => card ? { ...card, status } : card),
  }))
  const [bookingFlow] = useState(() => new BookingIntegrationFlow(apiClient, {
    emit: (entry) => recordLedger([entry]),
    onStatus: (status) => setHealthCard((card) => card ? { ...card, status } : card),
  }))
  const [integrationBusy, setIntegrationBusy] = useState(false)
  const integrationBusyRef = useRef(false)
  const setIntegrationBusyBoth = (busy: boolean) => {
    integrationBusyRef.current = busy
    setIntegrationBusy(busy)
  }
  // Brain/orchestration white-box: brain route ka jawab, workflow ki haalat,
  // aur pending-action poller jo backend commands visible browser me karke
  // asal result report karta hai.
  const [brainRoute, setBrainRoute] = useState<BrainRouteResponse | null>(null)
  const brainRouteRef = useRef<BrainRouteResponse | null>(null)
  const brainSeq = useRef(0)
  const [workflow, setWorkflow] = useState<WorkflowRead | null>(null)
  const workflowRef = useRef<WorkflowRead | null>(null)
  const [workflowBusy, setWorkflowBusy] = useState(false)
  // Double-execute rok: React state render ke baad badalta hai, tez
  // double-click dono handler chala sakta hai — ref turant band karta hai.
  const workflowBusyRef = useRef(false)
  const [workflowError, setWorkflowError] = useState('')
  // Privacy/memory settings screen ki haalat. Ye sab sirf maujooda account
  // par chalta hai — apiClient naya anonymous account kabhi nahi banata
  // in raasto par, isliye token na ho to imaandaar error dikhta hai.
  const [consentEvents, setConsentEvents] = useState<ConsentEventRead[]>([])
  const [consentHasMore, setConsentHasMore] = useState(false)
  const [consentTotal, setConsentTotal] = useState<number | undefined>(undefined)
  const [memories, setMemories] = useState<MemoryRead[]>([])
  const [memoryConsent, setMemoryConsent] = useState<MemoryConsentRead | null>(null)
  const [healthInfo, setHealthInfo] = useState<HealthRead | null>(null)
  const [accountDeletionResult, setAccountDeletionResult] = useState<AccountDeletionRead | null>(null)
  const [privacyError, setPrivacyError] = useState('')
  const [privacyBusy, setPrivacyBusy] = useState({ export: false, consent: false, memory: false, delete: false })
  const pendingPoller = useRef<PendingActionPoller | null>(null)
  const analysisConsentRef = useRef(false)
  const panelOpenRef = useRef(false)
  const confirmedBudget = useRef<string | undefined>(undefined)
  const confirmedSpecs = useRef<Record<string, string>>({})
  const activeContext = useRef({ id: activeTabId, url: '' })

  // VAANI is adaptive and voice-first: closed by default so webpage gets full width
  const [isSaarthiPanelOpen, setIsSaarthiPanelOpen] = useState(location.protocol === 'chrome-extension:')
  const [searchQuery, setSearchQuery] = useState('')
  useEffect(() => { analysisConsentRef.current = analysisConsent }, [analysisConsent])
  useEffect(() => { panelOpenRef.current = isSaarthiPanelOpen }, [isSaarthiPanelOpen])
  const handleVoiceListening = useCallback((listening: boolean) => setAgentRunState(listening ? 'listening' : 'idle'), [])
  // Server judav taaza rahe aur free-tier server pehle se jaga rahe:
  // page khulte hi health check (pre-warm), phir har 30 second me.
  // Pehle ye sirf panel khulne par hota tha — user panel kholkar
  // turant bolta tha aur pehli voice call 40+ second cold start me
  // atki rehti thi, screen par wajah bhi nahi dikhti thi.
  // Fail ho to purana "juda hai" nahi tika rahega.
  useEffect(() => {
    let live = true
    const check = () => {
      void apiClient.getHealth().then(
        () => { if (live) setBackendStatus('connected') },
        () => { if (live) setBackendStatus('disconnected') },
      )
    }
    check()
    const timer = setInterval(check, 30_000)
    return () => { live = false; clearInterval(timer) }
  }, [])

  const activeTab = tabs.find((tab) => tab.id === activeTabId) || tabs[0]
  const currentUrl = activeTab?.url || 'https://www.google.com'
  useLayoutEffect(() => { activeContext.current = { id: activeTabId, url: currentUrl } }, [activeTabId, currentUrl])

  const handleStopShopping = (cancelSavedWork = true) => {
    navigationController.current.cancel()
    setAgentEvents((events) => events.map((event) => event.type === 'action_started' ? { ...event, type: 'action_failed', message: 'Result pakka hone se pehle ruk gaya' } : event))
    const owned = runtimeConversation.current
    if (cancelSavedWork && owned) {
      const previous = runtimeCancellation.current || Promise.resolve()
      const cancelled = previous.catch(() => {}).then(async () => {
        const latest = await apiClient.getAiConversation(owned.conversation_id)
        const reply = await apiClient.sendAiEvent(owned.conversation_id, { event_id: crypto.randomUUID(), expected_version: latest.version, kind: 'cancel' })
        if (runtimeConversation.current?.conversation_id === reply.conversation_id) runtimeConversation.current = reply
      }).catch(() => { setAnalysisError('Browser ka kaam yahin rok diya, par backend par band hua ya nahi ye pakka nahi hai. Naya kaam shuru karne se pehle baat-cheet dekh lo.') })
      runtimeCancellation.current = cancelled
    }
    marketDialogue.current = false
    if (navigationPending.current) recordEvent('action_failed', 'Browser ka kaam rok diya')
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

  const runNavigation = async (commands: BrowserCommand[], generation: number, quietReply = false): Promise<boolean> => {
    // Band list wali site Vaani kabhi nahi kholegi — bolne par bhi
    // nahi. Navigation shuru hi nahi hota, wajah hisaab me jati hai.
    for (const command of commands) {
      const targetUrl = command.kind === 'navigate' ? command.url
        : command.kind === 'switch' ? tabs.find((tab) => tab.id === command.tabId)?.url : undefined
      const block = targetUrl ? siteBlock(targetUrl) : null
      if (block) {
        recordLedger([ledgerEntry('failed', 'navigation', block.reason)])
        if (!quietReply) appendTurn('assistant', block.reason)
        setAgentRunState('failed')
        return false
      }
    }
    const native = window.electronAPI
    if (!native) { if (!quietReply) appendTurn('assistant', 'Browser kholne ke liye desktop app chahiye, yahan se page nahi khul payega.'); setAgentRunState('failed'); return false }
    navigationPending.current = true
    setParsedIntent('Browser me kaam')
    let observed = { tabId: activeContext.current.id, url: activeContext.current.url }
    try {
      const result = await navigationController.current.start(commands, {
        observe: () => native.getNavigationContext(),
        execute: (command, before, stepId) => native.conversationNavigation({
          ...(command.kind === 'switch' ? { kind: 'switch' as const, targetTabId: command.tabId } : command),
          tabId: before.tabId, expectedUrl: before.url, expectedDocumentId: before.target.document_id, executionId: stepId,
          blockedHosts: blockedHosts(),
        }),
        stop: () => { const active = activeContext.current; void native.conversationNavigation({ kind: 'stop', tabId: active.id, expectedUrl: active.url }).catch(() => {}) },
        observed: (context) => {
          if (generation !== analysisGeneration.current) return
          const landed = siteBlock(context.url)
          if (landed) {
            recordLedger([ledgerEntry('failed', 'navigation',
              `Page band list wali site par ja pahuncha (${landed.host}) — redirect se hua hoga. Vaani wahan koi kaam nahi karegi; peeche jaane ko bolo ya tab band karo.`)])
          }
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
        if (quietReply) {
          if (result.status === 'completed') browserDialogue.current = rememberBrowserOutcome(browserDialogue.current, commands, observed)
          return result.status === 'completed'
        }
        if (result.status === 'completed') {
          browserDialogue.current = rememberBrowserOutcome(browserDialogue.current, commands, observed)
          const last = commands.at(-1)
          appendTurn('assistant', last?.kind === 'open_result'
            ? `Result ${last.index} khul gaya. Yeh pasand hai, doosra dekhein, ya iski details poochhni hain?`
            : browserDialogue.current.searchUrl === observed.url
              ? 'Search results aa gaye. Pehla result kholun, ya budget aur preference badalni hai?'
              : 'Ho gaya. Ab aage kya dekhna hai?')
        } else appendTurn('assistant', result.message)
        return result.status === 'completed'
      }
      return false
    } catch (error) {
      if (generation === analysisGeneration.current) { if (!quietReply) appendTurn('assistant', error instanceof Error ? error.message : 'Page kholne me dikkat aa gayi.'); setAgentRunState('failed') }
      return false
    } finally { if (generation === analysisGeneration.current) navigationPending.current = false }
  }


  // Page-action host ek hi jagah: user ke bole page actions aur backend
  // pending commands dono visible browser me isi raaste se hote hain.
  // generation user-turn ke liye hai; pending commands generation se bandhe
  // nahi hain, wo seedha navigate karke URL verify karte hain.
  const makePageActionHost = (generation: number | null): PendingActionHost => {
    const native = window.electronAPI
    return {
      available: !!native?.pageAction,
      observe: () => native!.getNavigationContext(),
      openResult: async (index) => {
        if (generation !== null) {
          const ok = await runNavigation([{ kind: 'open_result', index }], generation, true)
          return { success: ok, message: ok ? 'Result khul gaya.' : 'Result khulna confirm nahi hua — results page par ho ya nahi, screen dekh lo.' }
        }
        const before = await native!.getNavigationContext()
        return native!.conversationNavigation({
          kind: 'open_result', index, tabId: before.tabId, expectedUrl: before.url,
          expectedDocumentId: before.target.document_id,
          blockedHosts: blockedHosts(),
        })
      },
      scroll: async (direction) => {
        if (generation !== null) {
          const ok = await runNavigation([{ kind: direction === 'up' ? 'scroll_up' : 'scroll_down' }], generation, true)
          return { success: ok, message: ok ? 'Scroll ho gaya.' : 'Page scroll nahi hua.' }
        }
        const before = await native!.getNavigationContext()
        return native!.conversationNavigation({
          kind: direction === 'up' ? 'scroll_up' : 'scroll_down',
          tabId: before.tabId, expectedUrl: before.url,
          expectedDocumentId: before.target.document_id,
          blockedHosts: blockedHosts(),
        })
      },
      navigate: async (url) => {
        const block = siteBlock(url)
        if (block) {
          recordLedger([ledgerEntry('failed', 'navigation', block.reason)])
          return { success: false, message: block.reason }
        }
        const before = await native!.getNavigationContext()
        return native!.conversationNavigation({
          kind: 'navigate', url, tabId: before.tabId, expectedUrl: before.url,
          expectedDocumentId: before.target.document_id,
          blockedHosts: blockedHosts(),
        })
      },
      pageAction: (kind, context) => native!.pageAction!({
        kind, tabId: context.tabId, expectedUrl: context.url, expectedDocumentId: context.target.document_id,
      }),
      captureProductTitle: async (tabId) => {
        const captured = await native!.extractPageSnapshot(tabId)
        return captured.success && captured.snapshot ? captured.snapshot.title : null
      },
      analyzeBackend: analysisConsent ? async (reviews, context) => {
        const captured = await native!.extractPageSnapshot(context.tabId)
        if (!captured.success || !captured.snapshot) return null
        const source = captured.snapshot
        const id = `${source.retailer}:${source.retailer_product_id}`.slice(0, 100)
        const knownPrice = /^\d{1,12}(?:\.\d{1,2})?$/.test(source.price) && Number(source.price) > 0 && /^[A-Z]{3}$/.test(source.currency)
        const result = await apiClient.analyzeShopping(
          'In captured reviews ke hisaab se ye product lena chahiye ya nahi? Sirf reviews me mili baat batao, kuch invent mat karo.',
          [{
            source_url: source.url, reviews,
            product: {
              product_id: id, snapshot_id: crypto.randomUUID(), document_id: source.document_id,
              title: source.title, observed_at: source.captured_at,
              price: knownPrice ? source.price : null, currency: knownPrice ? source.currency : null,
              in_stock: source.availability === 'in_stock' ? true : source.availability === 'out_of_stock' ? false : null,
              selected_variant_id: null, variants: [], specs: source.specs || {},
            },
          }],
          { selected_product_id: id },
        )
        return result.answer || null
      } : undefined,
    }
  }

  const applyWorkflow = (next: WorkflowRead) => {
    workflowRef.current = next
    setWorkflow(next)
  }

  const workflowStatusReply = (current: WorkflowRead): string => {
    if (current.status === 'waiting_confirmation') {
      return 'Kadam wala kaam ek khatarnak kadam par ruka hai. Panel me saaf Haan ya Nahi dabao — bina haan ke wo action kabhi nahi hoga.'
    }
    if (current.status === 'waiting_external'
      || current.steps.some((step) => step.status === 'waiting_external')) {
      return 'Kadam wale kaam ka command gaya hai, report baaki hai — ho gaya nahi hai. Browser wala kaam karke asal result report karungi, haalat panel me dikhegi.'
    }
    if (current.status === 'done') return 'Kadam wala kaam poora ho gaya. Har kadam ki haalat panel me dikh rahi hai.'
    if (current.status === 'failed') return 'Kadam wala kaam poora nahi ho paya. Kaun sa kadam kahan atka, panel me wajah ke saath dikh raha hai.'
    if (current.status === 'cancelled') return 'Kadam wala kaam band kar diya gaya hai.'
    if (current.pending_actions?.some((action) => action.status === 'pending')) {
      return 'Kadam wala kaam chal raha hai — browser wale kadam main screen par karke backend ko asal result report karungi. Haalat panel me dikhegi.'
    }
    return 'Kadam wala kaam chal raha hai. Har kadam ki haalat panel me dikhegi.'
  }

  // Pending-action poller: consent + panel open + visible browser bridge ho
  // tabhi commands uthte hain. User ka dusra kaam chal raha ho to command
  // rukta hai, takrata nahi.
  useEffect(() => {
    const poller = new PendingActionPoller({
      api: apiClient,
      host: () => makePageActionHost(null),
      emit: (entry) => recordLedger([entry]),
      onWorkflow: (next) => applyWorkflow(next),
      enabled: () => analysisConsentRef.current && panelOpenRef.current && !!window.electronAPI?.pageAction,
      busy: () => navigationPending.current || runtimeBusy.current,
      analysisConsent: () => analysisConsentRef.current,
    })
    pendingPoller.current = poller
    return () => {
      poller.stop()
      if (pendingPoller.current === poller) pendingPoller.current = null
    }
    // makePageActionHost/recordLedger har render naye bante hain par refs aur
    // functional setState par chalte hain, isliye poller ek hi baar banta hai.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Consent milte hi / panel khulte hi pehle se chal raha workflow dhoondho,
  // taaki uske pending commands aur confirmation gate turant dikhein.
  useEffect(() => {
    if (!analysisConsent || !isSaarthiPanelOpen) return
    if (workflowRef.current && !isTerminalWorkflow(workflowRef.current.status)) {
      pendingPoller.current?.start(workflowRef.current.id)
      return
    }
    let disposed = false
    void apiClient.listWorkflows(10).then((rows) => {
      if (disposed) return
      const active = rows.find((row) => !isTerminalWorkflow(row.status))
      if (active) {
        applyWorkflow(active)
        setWorkflowError('')
        recordLedger([ledgerEntry('doing', 'general',
          `Pehle se chal raha kadam wala kaam mila — "${active.goal}". Uske pending commands aur haalat panel me dikha rahi hoon.`)])
        pendingPoller.current?.start(active.id)
      }
    }).catch((error) => {
      if (disposed) return
      setWorkflowError(`Kadam wale kaam ki haalat nahi mil payi — ${error instanceof Error ? error.message : 'backend jawab nahi aaya'}. Baaki kaam waise hi chalega.`)
    })
    return () => { disposed = true }
  }, [analysisConsent, isSaarthiPanelOpen])


  // Settings screen ka data: health public hai (demo/mock label ke liye),
  // baaki sab authenticated hai. Panel khulte hi aur analysis consent
  // milte hi taaza haalat laao; fail ho to wajah screen par, andaza nahi.
  const loadPrivacySettings = useCallback(async () => {
    void apiClient.getHealth().then(setHealthInfo).catch(() => setHealthInfo(null))
    try {
      const [consent, rows, events] = await Promise.all([
        apiClient.getMemoryConsent(),
        apiClient.listMemories(),
        apiClient.listConsentEvents({ limit: 50, offset: 0 }),
      ])
      setMemoryConsent(consent)
      setMemories(rows)
      setConsentEvents(events.items)
      setConsentHasMore(events.has_more)
      setConsentTotal(events.total)
      setPrivacyError('')
    } catch (error) {
      setPrivacyError(`Privacy settings ki haalat nahi mil payi — ${error instanceof Error ? error.message : 'backend jawab nahi aaya'}. Pehle upar analysis ki izaazat dekar account jodo, phir yahan taaza haalat dikhegi.`)
    }
  }, [])
  useEffect(() => {
    if (isSaarthiPanelOpen) void loadPrivacySettings()
  }, [isSaarthiPanelOpen, analysisConsent, loadPrivacySettings])

  const privacyFail = (error: unknown): never => {
    const message = error instanceof Error ? error.message : 'Kaam nahi ho paya, dobara koshish karo.'
    setPrivacyError(message)
    throw error instanceof Error ? error : new Error(message)
  }
  const handleExportOwnData = async () => {
    setPrivacyBusy((busy) => ({ ...busy, export: true })); setPrivacyError('')
    try {
      const exported = await apiClient.exportOwnData()
      const url = URL.createObjectURL(exported.blob)
      const link = document.createElement('a')
      link.href = url; link.download = exported.filename
      document.body.appendChild(link); link.click(); link.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 4000)
      setPrivacyStatus(exported.hasTruncatedSections
        ? `Data file download ho gayi (${exported.filename}). Kuch bade hisse cap ki wajah se kate hain — file me truncated saaf likha hai: ${exported.truncatedSections.join(', ')}.`
        : `Data file download ho gayi (${exported.filename}). Kuch kata nahi hai.`)
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, export: false }))
    }
  }
  const handleLoadMoreConsent = async () => {
    setPrivacyBusy((busy) => ({ ...busy, consent: true })); setPrivacyError('')
    try {
      const page = await apiClient.listConsentEvents({ limit: 50, offset: consentEvents.length })
      setConsentEvents((rows) => [...rows, ...page.items])
      setConsentHasMore(page.has_more); setConsentTotal(page.total)
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, consent: false }))
    }
  }
  const handleMemoryConsentChange = async (enabled: boolean, deleteExisting: boolean) => {
    setPrivacyBusy((busy) => ({ ...busy, memory: true })); setPrivacyError('')
    try {
      const consent = await apiClient.setMemoryConsent({ memory_enabled: enabled, delete_existing: deleteExisting })
      setMemoryConsent(consent)
      setPrivacyStatus(enabled
        ? 'Yaadon ki izaazat chalu ho gayi. Vaani ab aapki save ki hui pasand jawab me istemal kar sakti hai.'
        : deleteExisting
          ? `Yaadon ki izaazat band ho gayi aur purani yaadein bhi mit gayi (${consent.deleted_memories}).`
          : 'Yaadon ki izaazat band ho gayi. Purani yaadein save hain par jawab me istemal nahi hongi.')
      await loadPrivacySettings()
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, memory: false }))
    }
  }
  const handleUpdateMemory = async (memoryId: string, value: string) => {
    setPrivacyBusy((busy) => ({ ...busy, memory: true })); setPrivacyError('')
    try {
      const updated = await apiClient.updateMemory(memoryId, { value })
      setMemories((rows) => rows.map((row) => row.id === memoryId ? updated : row))
      setPrivacyStatus('Yaad badal gayi.')
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, memory: false }))
    }
  }
  const handleDeleteMemory = async (memoryId: string) => {
    setPrivacyBusy((busy) => ({ ...busy, memory: true })); setPrivacyError('')
    try {
      await apiClient.deleteMemory(memoryId)
      setMemories((rows) => rows.filter((row) => row.id !== memoryId))
      setPrivacyStatus('Wo yaad mit gayi.')
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, memory: false }))
    }
  }
  const handleDeleteAllMemories = async () => {
    setPrivacyBusy((busy) => ({ ...busy, memory: true })); setPrivacyError('')
    try {
      await apiClient.deleteAllMemories()
      setMemories([])
      setPrivacyStatus('Saari yaadein mit gayi.')
      await loadPrivacySettings()
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, memory: false }))
    }
  }
  const handleDeleteAccount = async (confirmation: string) => {
    setPrivacyBusy((busy) => ({ ...busy, delete: true })); setPrivacyError('')
    try {
      const result = await apiClient.deleteAccount(confirmation)
      setAccountDeletionResult(result)
      setConsentEvents([]); setMemories([]); setMemoryConsent(null)
      setConsentHasMore(false); setConsentTotal(undefined)
      setAnalysisConsent(false); setCloudFallbackConsent(false)
      apiClient.setCloudFallbackConsent(false)
      setConversation([]); setLedger([]); setBrainRoute(null); brainRouteRef.current = null
      emailFlow.reset(); bookingFlow.reset(); setIntegrationBusyBoth(false)
      setEmailCard(null); setHealthCard(null); setUniqueSection(null); setUniqueCapturedReviews([])
      pendingParity.current = null; pendingReminderBill.current = null; pendingTravel.current = null
      setBuyerGuideSeed(null); shortcutsRef.current = []
      setWorkflow(null); workflowRef.current = null
      setPrivacyStatus('Aapka Vaani account mit gaya. Bahari identity wala account isse nahi mita — wahi pehchan se dobara aao to naya khaali account ban sakta hai.')
    } catch (error) { privacyFail(error) } finally {
      setPrivacyBusy((busy) => ({ ...busy, delete: false }))
    }
  }

  // Page-form host: page wala form padhna/bharna pageAction raaste se,
  // document-bound. Padha gaya document yaad rehta hai; page badal jaye
  // to bharna mana ho jata hai, galat page par kuch nahi bharta.
  const formPageContext = useRef<{ tabId: string; url: string; documentId: string } | null>(null)
  const pageFormHost: PageFormHost = {
    readForm: async () => {
      const native = window.electronAPI
      if (!native?.pageAction) throw new Error('Page padhna is jagah uplabdh nahi hai.')
      const context = await native.getNavigationContext()
      const result = await native.pageAction({
        kind: 'read_form', tabId: context.tabId,
        expectedUrl: context.url, expectedDocumentId: context.target.document_id,
      })
      if (!result.success || !result.form) {
        throw new Error(result.error || 'Page par form nahi mila.')
      }
      formPageContext.current = {
        tabId: context.tabId, url: context.url, documentId: context.target.document_id,
      }
      return result.form
    },
    fillField: async (field, value) => {
      const native = window.electronAPI
      const bound = formPageContext.current
      if (!native?.pageAction || !bound) {
        return { filled: false, verified: false, message: 'Form pehle padho, phir bharungi. Kuch bhara nahi gaya.' }
      }
      const context = await native.getNavigationContext()
      if (context.tabId !== bound.tabId || context.url !== bound.url
          || context.target.document_id !== bound.documentId) {
        return { filled: false, verified: false, message: 'Page badal gaya hai — suraksha ke liye nahi bhara. Form dobara padho.' }
      }
      const result = await native.pageAction({
        kind: 'fill_form_field', tabId: bound.tabId,
        expectedUrl: bound.url, expectedDocumentId: bound.documentId,
        field_key: field.field_key, expected_label: field.label, value,
      })
      return {
        filled: result.filled === true,
        verified: result.verified === true,
        message: result.message || result.error || 'Bharna verify nahi hua.',
      }
    },
  }

  // Vaani ki khaas madad panel kholna: suna/samjha/kar raha/ho gaya ledger me,
  // panel asal me khula tabhi 'ho gaya'. Kaam panel ke andar hoga — yahan
  // koi backend call ya nakli result nahi. Ek turn me ek hi raasta, isliye
  // caller handled=true karke dusra raasta rokta hai.
  const openUniquePanel = (section: UniqueSection, question: string, source: 'brain' | 'rules') => {
    const captured = [...capturedProducts.current.values()]
      .flatMap((product) => product.reviews || [])
      .slice(0, 50)
      .map((review) => ({
        rating: review.rating,
        text: review.text,
        ...(review.verified_purchase_observed != null
          ? { verifiedPurchase: review.verified_purchase_observed } : {}),
      }))
    setUniqueCapturedReviews(captured)
    setUniqueSection(section)
    setUniqueNonce((nonce) => nonce + 1)
    setIsSaarthiPanelOpen(true)
    lastRouteRef.current = section
    appendTurn('user', question)
    recordLedger([
      ledgerEntry('heard', 'unique', `Aapne kaha: "${question}"`),
      ledgerEntry('understood', 'unique',
        source === 'brain'
          ? `Maine samjha ye "${UNIQUE_SECTION_LABELS[section].title}" wala kaam hai.`
          : `Rules fallback se samjha ye "${UNIQUE_SECTION_LABELS[section].title}" wala kaam hai — brain/model ka daava nahi hai.`),
      ledgerEntry('doing', 'unique', `"${UNIQUE_SECTION_LABELS[section].title}" wala hissa khol rahi hoon.`),
      ledgerEntry('verified', 'unique',
        `Panel khul gaya aur wahi hissa saamne hai${section === 'review_trust' && captured.length ? ` — page wale ${captured.length} reviews jaanch ke liye taiyaar hain` : ''}. Asal jaanch/salah panel ke button se hogi, abhi koi result nahi bana hai.`),
    ])
    appendTurn('assistant', uniqueOpenReply(section))
    skillNeedsInput.current = true
    setAgentRunState('completed')
  }

  // Reminder/bill bolkar/text se: suna -> samjha -> "sahi hai?" ->
  // haan par hi banta hai, ledger me har kadam. Brain slots milein to
  // prathmikta unki; na milein to imaandaar Hinglish parse. Adhura
  // samay ho to sawaal, andaza kabhi nahi. Bill ka jawab sirf list se,
  // rakam invent kabhi nahi. Izaazat band ho to backend ko kuch nahi
  // jata aur wajah saaf dikhti hai.
  const REMINDER_BILL_NO_CONSENT =
    'Pehle upar analysis ki izaazat on karo — tabhi reminder/bill backend jayega. Abhi kuch bheja nahi gaya hai aur kuch bana bhi nahi hai. Izaazat on karke dobara bolo.'

  const openReminderBillPanel = (section: ReminderBillSection) => {
    setReminderBillSection(section)
    setReminderBillNonce((nonce) => nonce + 1)
    setIsSaarthiPanelOpen(true)
    lastRouteRef.current = section
  }

  const handleReminderBillTurn = async (
    question: string,
    source: 'brain' | 'rules',
    section: ReminderBillSection,
    brainRoute: BrainRouteResponse | null,
  ): Promise<void> => {
    pendingTravel.current = null
    pendingParity.current = null
    // Brain intent naam se kaam tay karo; na mile to boli gayi baat se.
    const brainIntent = (brainRoute?.intent || '').toLowerCase()
    const fromText = reminderBillIntentFromText(question)
    let intent: ReminderBillIntent =
      /list|dikhao|show/.test(brainIntent) && section === 'reminder'
        ? { kind: 'list_reminders' }
        : /query|kitna|kab|due|status/.test(brainIntent) && section === 'bill'
          ? { kind: 'bill_query' }
          : /(add|create|jod|note)/.test(brainIntent) && section === 'bill'
            ? { kind: 'add_bill' }
            : /(create|add|set|lagao|banao)/.test(brainIntent) && section === 'reminder'
              ? { kind: 'create_reminder' }
              : fromText && (
                  (section === 'reminder' && (fromText.kind === 'create_reminder' || fromText.kind === 'list_reminders'))
                  || (section === 'bill' && (fromText.kind === 'bill_query' || fromText.kind === 'add_bill')))
                ? fromText
                : { kind: 'open', section }
    if (source === 'rules' && fromText) intent = fromText

    openReminderBillPanel(section)
    appendTurn('user', question)
    setParsedIntent(section === 'reminder' ? 'Yaad dilana (reminder)' : 'Bill / recharge yaad')
    recordLedger([
      ledgerEntry('heard', section, `Aapne kaha: "${question}"`),
      ledgerEntry('understood', section,
        source === 'brain'
          ? `Maine samjha ye ${section === 'reminder' ? 'reminder' : 'bill/recharge'} wala kaam hai.`
          : `Rules fallback se samjha ye ${section === 'reminder' ? 'reminder' : 'bill/recharge'} wala kaam hai — brain/model ka daava nahi hai.`),
    ])
    skillNeedsInput.current = true

    if (!analysisConsent) {
      recordLedger([ledgerEntry('needs_input', section, REMINDER_BILL_NO_CONSENT)])
      appendTurn('assistant', REMINDER_BILL_NO_CONSENT)
      setAgentRunState('completed')
      return
    }

    if (intent.kind === 'open') {
      recordLedger([ledgerEntry('verified', section,
        `${section === 'reminder' ? 'Yaad dilana' : 'Bill / recharge yaad'} wala hissa khul gaya hai. Abhi kuch bana nahi hai.`)])
      appendTurn('assistant', section === 'reminder'
        ? 'Yaad dilana wala hissa khol diya hai. Naya reminder wahan bana sakte ho, ya bol do — jaise "kal subah 9 baje doctor ki yaad dila dena".'
        : 'Bill / recharge yaad wala hissa khol diya hai. Wahan bill note kar sakte hain aur due chetaavni dikhegi. Saaf baat: paisa yahan se nahi jata, sirf jaankari aur yaad hai.')
      setAgentRunState('completed')
      return
    }

    if (intent.kind === 'create_reminder') {
      const result = brainRoute
        ? reminderDraftFromBrain(brainRoute, question)
        : reminderDraftFromText(question)
      if (!result.ok) {
        pendingReminderBill.current = {
          stage: 'clarify_reminder', originalText: question, brainRoute,
        }
        recordLedger([ledgerEntry('needs_input', 'reminder',
          'Samay/naam adhura hai — sawaal poochh rahi hoon, andaza nahi lagaya. Reminder abhi bana nahi hai.')])
        appendTurn('assistant', result.question)
        setAgentRunState('completed')
        return
      }
      pendingReminderBill.current = { stage: 'confirm_reminder', draft: result.draft }
      recordLedger([ledgerEntry('needs_input', 'reminder',
        `Samjha: "${result.draft.title}", ${plainWhenLabel(result.draft.remindAt)} (${result.draft.source === 'brain' ? 'brain slots se' : 'Hinglish parse se'}). Pakki haan ka intezaar hai — reminder abhi bana nahi hai.`)])
      appendTurn('assistant', reminderDraftSummary(result.draft))
      setAgentRunState('completed')
      return
    }

    if (intent.kind === 'add_bill') {
      const result = brainRoute
        ? billDraftFromBrain(brainRoute, question)
        : billDraftFromText(question)
      if (!result.ok) {
        pendingReminderBill.current = {
          stage: 'clarify_bill', originalText: question, brainRoute,
        }
        recordLedger([ledgerEntry('needs_input', 'bill',
          'Bill ki jaankari adhuri hai — sawaal poochh rahi hoon, andaza nahi lagaya. Kuch note nahi hua hai.')])
        appendTurn('assistant', result.question)
        setAgentRunState('completed')
        return
      }
      pendingReminderBill.current = { stage: 'confirm_bill', draft: result.draft }
      recordLedger([ledgerEntry('needs_input', 'bill',
        `Samjha: ${result.draft.name}, ${formatAmount(result.draft.amountInr)}, due ${plainDateLabel(result.draft.dueDate)} (${result.draft.source === 'brain' ? 'brain slots se' : 'Hinglish parse se'}). Pakki haan ka intezaar hai — kuch note nahi hua hai.`)])
      appendTurn('assistant', billDraftSummary(result.draft))
      setAgentRunState('completed')
      return
    }

    // List / bill sawaal: jawab sirf backend list se.
    setAgentRunState('processing')
    try {
      if (intent.kind === 'list_reminders') {
        recordLedger([ledgerEntry('doing', 'reminder', 'Aane wale reminder ki list la rahi hoon…')])
        const reminders = await apiClient.listReminders()
        const reply = answerReminderList(reminders)
        recordLedger([ledgerEntry('verified', 'reminder',
          `List aa gayi — ${reminders.filter((row) => row.status === 'active').length} aane wale reminder hain.`)])
        appendTurn('assistant', reply)
      } else {
        recordLedger([ledgerEntry('doing', 'bill', 'Bill/recharge ki list la rahi hoon — jawab wahi se dungi, rakam invent nahi karungi…')])
        const bills = await apiClient.listBills()
        const reply = answerBillQuery(bills, question)
        recordLedger([ledgerEntry('verified', 'bill',
          `List aa gayi — ${bills.length} bill/recharge note hain, jawab list se hi diya.`)])
        appendTurn('assistant', reply)
      }
      setReminderBillRefresh((nonce) => nonce + 1)
      setAgentRunState('completed')
    } catch (error) {
      const message = reminderBillErrorMessage(
        error, intent.kind === 'list_reminders' ? 'Reminder list laana' : 'Bill list laana')
      recordLedger([ledgerEntry('failed', section, message)])
      appendTurn('assistant', message)
      setAgentRunState('failed')
    }
  }

  // Pending confirmation/clarification ka jawab. Haan par ek hi baar
  // banta hai (busy guard double-haan rokta hai); nahi par kuch nahi
  // banta; nayi baat aaye to pending chhod kar aam raasta chalta hai.
  const handlePendingReminderBill = async (question: string): Promise<boolean> => {
    const pending = pendingReminderBill.current
    if (!pending) return false
    if (detectEmergency(question)) {
      pendingReminderBill.current = null
      recordLedger([ledgerEntry('failed', 'general',
        'Emergency wali baat hai — reminder/bill ka pending kaam chhod diya, kuch bana nahi hai.')])
      return false
    }
    const section: ReminderBillSection =
      pending.stage === 'confirm_reminder' || pending.stage === 'clarify_reminder'
        ? 'reminder' : 'bill'

    if (pending.stage === 'clarify_reminder' || pending.stage === 'clarify_bill') {
      if (isNoAnswer(question)) {
        pendingReminderBill.current = null
        appendTurn('user', question)
        recordLedger([ledgerEntry('failed', section,
          'Aapne mana kiya — kaam rok diya, kuch bana/note nahi hua.')])
        appendTurn('assistant', 'Theek hai, rok diya. Kuch bana ya note nahi hua hai. Aur kuch karna hai to bolo.')
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return true
      }
      const merged = `${pending.originalText} ${question}`
      const result = pending.stage === 'clarify_reminder'
        ? (pending.brainRoute
            ? reminderDraftFromBrain(pending.brainRoute, merged)
            : reminderDraftFromText(merged))
        : (pending.brainRoute
            ? billDraftFromBrain(pending.brainRoute, merged)
            : billDraftFromText(merged))
      appendTurn('user', question)
      recordLedger([ledgerEntry('heard', section, `Aapne kaha: "${question}"`)])
      if (!result.ok) {
        pendingReminderBill.current = { ...pending, originalText: merged }
        recordLedger([ledgerEntry('needs_input', section,
          'Abhi bhi adhura hai — phir sawaal poochh rahi hoon, andaza nahi lagaya.')])
        appendTurn('assistant', `${result.question} Rokna hai to "rehne do" bol do.`)
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return true
      }
      if (pending.stage === 'clarify_reminder') {
        const draft = result.draft as ReminderDraft
        pendingReminderBill.current = { stage: 'confirm_reminder', draft }
        recordLedger([ledgerEntry('needs_input', 'reminder',
          `Ab samjhi: "${draft.title}", ${plainWhenLabel(draft.remindAt)}. Pakki haan ka intezaar hai.`)])
        appendTurn('assistant', reminderDraftSummary(draft))
      } else {
        const draft = result.draft as BillDraft
        pendingReminderBill.current = { stage: 'confirm_bill', draft }
        recordLedger([ledgerEntry('needs_input', 'bill',
          `Ab samjhi: ${draft.name}, ${formatAmount(draft.amountInr)}, due ${plainDateLabel(draft.dueDate)}. Pakki haan ka intezaar hai.`)])
        appendTurn('assistant', billDraftSummary(draft))
      }
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }

    if (isNoAnswer(question)) {
      pendingReminderBill.current = null
      appendTurn('user', question)
      recordLedger([ledgerEntry('failed', section,
        'Aapne haan nahi kaha — kuch bana/note nahi hua.')])
      appendTurn('assistant', 'Theek hai, nahi banaya. Kuch bana ya note nahi hua hai. Sahi jaankari ke saath dobara bol sakte hain.')
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    if (!isYesAnswer(question)) {
      // Nayi baat: pending chhodo, aam raasta chalega. Kuch bana nahi.
      pendingReminderBill.current = null
      recordLedger([ledgerEntry('failed', section,
        'Nayi baat aa gayi, isliye pending confirmation chhod diya — kuch bana/note nahi hua.')])
      return false
    }
    if (reminderBillBusy.current) {
      appendTurn('user', question)
      appendTurn('assistant', 'Ek minute, pichli koshish chal rahi hai — duplicate nahi banega.')
      skillNeedsInput.current = true
      return true
    }

    pendingReminderBill.current = null
    reminderBillBusy.current = true
    appendTurn('user', question)
    setAgentRunState('processing')
    try {
      if (pending.stage === 'confirm_reminder') {
        recordLedger([ledgerEntry('doing', 'reminder',
          `Aapne haan kaha — "${pending.draft.title}" wala reminder bana rahi hoon…`)])
        const created = await apiClient.createReminder(
          reminderCreatePayload(pending.draft), { confirmed: true })
        recordLedger([ledgerEntry('verified', 'reminder',
          `Reminder ban gaya — "${created.title}", ${plainWhenLabel(reminderEffectiveAt(created))}. List me dikh raha hai.`)])
        appendTurn('assistant',
          `Ho gaya — "${created.title}" ki yaad ${plainWhenLabel(reminderEffectiveAt(created))} dila dungi. Neeche wale hisse me list me dikh raha hai.`)
      } else {
        recordLedger([ledgerEntry('doing', 'bill',
          `Aapne haan kaha — ${pending.draft.name} note kar rahi hoon…`)])
        const created = await apiClient.createBill(
          billCreatePayload(pending.draft), { confirmed: true })
        recordLedger([ledgerEntry('verified', 'bill',
          `Bill note ho gaya — ${created.name}, ${formatAmount(created.amount_inr)}, due ${plainDateLabel(created.due_date)}. Paisa yahan se nahi gaya.`)])
        appendTurn('assistant',
          `Note kar liya — ${created.name}, ${formatAmount(created.amount_inr)}, due ${plainDateLabel(created.due_date)}. Due nazdeek aaye to yaad dila dungi. Paisa yahan se nahi jata, bharna apne bank/app se khud hoga.`)
      }
      setReminderBillRefresh((nonce) => nonce + 1)
      skillNeedsInput.current = true
      setAgentRunState('completed')
    } catch (error) {
      const message = reminderBillErrorMessage(
        error, section === 'reminder' ? 'Reminder banana' : 'Bill note karna')
      recordLedger([ledgerEntry('failed', section, message)])
      appendTurn('assistant', message)
      skillNeedsInput.current = true
      setAgentRunState('failed')
    } finally {
      reminderBillBusy.current = false
    }
    return true
  }

  // Yatra bolkar/text se: suna -> samjha -> panel slots bhare hue khulta
  // hai -> "Maine suna ye, sahi hai?" -> haan (bolkar ya panel button)
  // par hi plan banta hai, ledger me har kadam. Brain slots milein to
  // prathmikta unki; na milein to imaandaar Hinglish parse. Adhura
  // draft ho to panel me bharna hoga, andaza kabhi nahi. Booking yahan
  // kabhi nahi hoti — seema har jawab me saaf rehti hai.
  const TRAVEL_NO_CONSENT =
    'Pehle upar analysis ki izaazat on karo — tabhi yatra plan backend jayega. Abhi kuch bheja nahi gaya hai aur kuch bana bhi nahi hai. Izaazat on karke dobara bolo.'

  const handleTravelTurn = async (
    question: string,
    source: 'brain' | 'rules',
    section: TravelMode | 'travel',
    brainRoute: BrainRouteResponse | null,
  ): Promise<void> => {
    pendingReminderBill.current = null
    pendingParity.current = null
    const draft = brainRoute
      ? travelDraftFromBrain(brainRoute, question)
      : travelDraftFromText(question)
    if (section !== 'travel') draft.mode = section
    setTravelSeed(draft)
    setTravelNonce((nonce) => nonce + 1)
    setIsSaarthiPanelOpen(true)
    lastRouteRef.current = 'travel'
    appendTurn('user', question)
    setParsedIntent('Yatra (train / flight / hotel)')
    recordLedger([
      ledgerEntry('heard', 'travel', `Aapne kaha: "${question}"`),
      ledgerEntry('understood', 'travel',
        source === 'brain'
          ? 'Maine samjha ye yatra wala kaam hai — slots panel me bhar diye hain.'
          : 'Rules fallback se samjha ye yatra wala kaam hai — brain/model ka daava nahi hai. Jo samjha wo panel me bhar diya hai.'),
    ])
    skillNeedsInput.current = true

    if (!analysisConsent) {
      pendingTravel.current = null
      recordLedger([ledgerEntry('needs_input', 'travel', TRAVEL_NO_CONSENT)])
      appendTurn('assistant', TRAVEL_NO_CONSENT)
      setAgentRunState('completed')
      return
    }

    if (isTravelDraftComplete(draft)) {
      pendingTravel.current = { draft }
      recordLedger([ledgerEntry('needs_input', 'travel',
        'Draft poora hai — pakki haan ka intezaar hai. Plan abhi bana nahi hai, booking to bilkul nahi.')])
      appendTurn('assistant', travelDraftSummary(draft))
    } else {
      pendingTravel.current = null
      const checked = validateTravelDraft(draft)
      const problem = checked.ok ? '' : checked.problem
      recordLedger([ledgerEntry('needs_input', 'travel',
        `Draft adhura hai (${problem}) — panel me bharna hoga, andaza nahi lagaya. Plan abhi bana nahi hai.`)])
      appendTurn('assistant',
        `${travelDraftSummary(draft)} Ek baat baaki hai: ${problem} `
        + 'Neeche Yatra hisse me wo bhar kar "Plan banao" dabao.')
    }
    setAgentRunState('completed')
  }

  // Pending yatra confirmation ka jawab. Haan par ek hi baar plan
  // banta hai (busy guard double-haan rokta hai); nahi par kuch nahi
  // banta; nayi baat aaye to pending chhod kar aam raasta chalta hai.
  const handlePendingTravel = async (question: string): Promise<boolean> => {
    const pending = pendingTravel.current
    if (!pending) return false
    if (detectEmergency(question)) {
      pendingTravel.current = null
      recordLedger([ledgerEntry('failed', 'general',
        'Emergency wali baat hai — yatra ka pending kaam chhod diya, kuch bana nahi hai.')])
      return false
    }
    if (isNoAnswer(question)) {
      pendingTravel.current = null
      appendTurn('user', question)
      recordLedger([ledgerEntry('failed', 'travel',
        'Aapne haan nahi kaha — yatra plan nahi bana.')])
      appendTurn('assistant', 'Theek hai, plan nahi banaya. Kuch bana nahi hai. Sahi jaankari ke saath dobara bol sakte hain.')
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    if (!isYesAnswer(question)) {
      pendingTravel.current = null
      recordLedger([ledgerEntry('failed', 'travel',
        'Nayi baat aa gayi, isliye pending yatra confirmation chhod diya — plan nahi bana.')])
      return false
    }
    if (travelBusy.current) {
      appendTurn('user', question)
      appendTurn('assistant', 'Ek minute, pichli koshish chal rahi hai — duplicate plan nahi banega.')
      skillNeedsInput.current = true
      return true
    }
    const checked = validateTravelDraft(pending.draft)
    pendingTravel.current = null
    if (!checked.ok) {
      appendTurn('user', question)
      appendTurn('assistant', `${checked.problem} Neeche Yatra hisse me theek karke "Plan banao" dabao.`)
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    travelBusy.current = true
    appendTurn('user', question)
    setAgentRunState('processing')
    try {
      recordLedger([ledgerEntry('doing', 'travel',
        'Aapne haan kaha — yatra plan bana rahi hoon…')])
      const created = await apiClient.createTravelPlan(
        checked.payload, { confirmed: true })
      recordLedger([ledgerEntry('verified', 'travel',
        `Plan ban gaya — ${travelPlanLine(created)}. Booking nahi hui hai, paisa kahin nahi gaya.`)])
      appendTurn('assistant',
        `Ho gaya — ${travelPlanLine(created)} ka plan ban gaya, neeche Yatra hisse me dikh raha hai. `
        + 'Train/hotel wale results page par jaakar "Is page se options padho" dabao, main tulna karke salah dungi. '
        + 'Saaf baat: asli booking/payment yahan nahi hoga.')
      setTravelRefresh((nonce) => nonce + 1)
      skillNeedsInput.current = true
      setAgentRunState('completed')
    } catch (error) {
      const message = travelErrorMessage(error, 'Yatra plan banana')
      recordLedger([ledgerEntry('failed', 'travel', message)])
      appendTurn('assistant', message)
      skillNeedsInput.current = true
      setAgentRunState('failed')
    } finally {
      travelBusy.current = false
    }
    return true
  }

  // Shortcut/scheduled/buyer-guide brain route se: suna -> samjha ->
  // summary -> "haan" par hi asal API (create/run/schedule). List
  // seedhi backend se, buyer-guide panel category/budget ke saath
  // khulta hai. Adhura draft sawaal hai, API kabhi nahi jata.
  const PARITY_NO_CONSENT =
    'Pehle upar analysis ki izaazat on karo — tabhi shortcut/schedule backend jayega. Abhi kuch bheja nahi gaya hai aur kuch bana/chala bhi nahi hai. Izaazat on karke dobara bolo.'

  const askParityConfirmation = (
    pending: PendingParity, summary: string, question: string,
  ) => {
    pendingReminderBill.current = null
    pendingTravel.current = null
    pendingParity.current = pending
    setIsSaarthiPanelOpen(true)
    lastRouteRef.current = pending.action === 'scheduled_create' ? 'scheduled' : 'shortcut'
    setParsedIntent(pending.action === 'shortcut_create'
      ? 'Shortcut banana'
      : pending.action === 'shortcut_run'
        ? 'Saved shortcut chalana'
        : 'Kaam samay par rakhna')
    recordLedger([
      ledgerEntry('heard', 'shortcut', `Aapne kaha: "${question}"`),
      ledgerEntry('needs_input', 'shortcut',
        `${summary} Pakki haan ka intezaar hai — abhi kuch bana/chala nahi hai.`),
    ])
    appendTurn('assistant', summary)
    skillNeedsInput.current = true
    setAgentRunState('completed')
  }

  const handleParityTurn = async (
    question: string,
    action: ParityAction,
    route: BrainRouteResponse,
  ): Promise<void> => {
    pendingReminderBill.current = null
    pendingTravel.current = null
    pendingParity.current = null
    setIsSaarthiPanelOpen(true)
    lastRouteRef.current = route.route
    appendTurn('user', question)
    const skill: SkillId = action === 'buyer_guide' ? 'shopping' : 'shortcut'
    setParsedIntent(action === 'shortcut_create' ? 'Shortcut banana'
      : action === 'shortcut_run' ? 'Saved shortcut chalana'
        : action === 'shortcut_list' ? 'Saved shortcut list'
          : action === 'scheduled_create' ? 'Kaam samay par rakhna'
            : action === 'scheduled_list' ? 'Samay wale kaam list'
              : 'Kharidne ki guide')
    recordLedger([
      ledgerEntry('heard', skill, `Aapne kaha: "${question}"`),
      ledgerEntry('understood', skill,
        `Maine samjha ye ${action === 'buyer_guide' ? 'buyer guide' : action.startsWith('scheduled') ? 'samay wala kaam' : 'saved shortcut'} wala kaam hai.`),
    ])
    skillNeedsInput.current = true

    if (action === 'buyer_guide') {
      const seed = buyerGuideSeedFromBrain(route, budgetFromSlot(route.slots?.budget))
      if (!seed.ok) {
        recordLedger([ledgerEntry('needs_input', skill,
          'Cheez ka naam adhura hai — sawaal poochh rahi hoon, guide abhi nahi khuli.')])
        appendTurn('assistant', seed.question)
        setAgentRunState('completed')
        return
      }
      setBuyerGuideSeed((current) => ({
        category: seed.category,
        budgetMax: seed.budgetMax,
        nonce: (current?.nonce ?? 0) + 1,
      }))
      recordLedger([
        ledgerEntry('doing', skill,
          `${seed.category} ka buyer guide panel khol rahi hoon${seed.budgetMax ? `, budget ₹${seed.budgetMax.toLocaleString('en-IN')} ke andar` : ''}.`),
        ledgerEntry('verified', skill,
          'Buyer guide panel khul gaya aur category/budget wahi bhara hai. Salah sirf saboot wale options par hogi — saboot na ho to panel imaandaari se wahi bolega.'),
      ])
      appendTurn('assistant', seed.summary)
      setAgentRunState('completed')
      return
    }

    if (!analysisConsent) {
      recordLedger([ledgerEntry('needs_input', skill, PARITY_NO_CONSENT)])
      appendTurn('assistant', PARITY_NO_CONSENT)
      setAgentRunState('completed')
      return
    }

    if (action === 'shortcut_list' || action === 'scheduled_list') {
      setAgentRunState('processing')
      try {
        if (action === 'shortcut_list') {
          recordLedger([ledgerEntry('doing', skill, 'Saved shortcut ki list la rahi hoon…')])
          const rows = await apiClient.listShortcuts()
          shortcutsRef.current = rows
          recordLedger([ledgerEntry('verified', skill,
            `List aa gayi — ${rows.length} saved shortcut hain.`)])
          appendTurn('assistant', shortcutListReply(rows))
        } else {
          recordLedger([ledgerEntry('doing', skill, 'Samay par rakhe kaamo ki list la rahi hoon…')])
          const rows = await apiClient.listScheduledTasks()
          recordLedger([ledgerEntry('verified', skill,
            `List aa gayi — ${rows.length} samay wale kaam hain.`)])
          appendTurn('assistant', scheduledListReply(rows))
        }
        setShortcutScheduleRefresh((nonce) => nonce + 1)
        setAgentRunState('completed')
      } catch (error) {
        const message = parityErrorMessage(error,
          action === 'shortcut_list' ? 'Shortcut list laana' : 'Samay wale kaamo ki list laana')
        recordLedger([ledgerEntry('failed', skill, message)])
        appendTurn('assistant', message)
        setAgentRunState('failed')
      }
      return
    }

    const draft = action === 'shortcut_create'
      ? shortcutCreateDraft(route)
      : action === 'shortcut_run'
        ? shortcutRunDraft(route, question)
        : scheduledCreateDraft(route)
    if (!draft.ok) {
      recordLedger([ledgerEntry('needs_input', skill,
        'Jaankari adhuri hai — sawaal poochh rahi hoon, andaza nahi lagaya. Kuch bana/chala nahi hai.')])
      appendTurn('assistant', draft.question)
      setAgentRunState('completed')
      return
    }
    // Summary + pending: asal API sirf "haan" par (handlePendingParity).
    // User turn upar jud chuka hai, isliye yahan sirf pending rakho.
    pendingParity.current = action === 'shortcut_create'
      ? { action, payload: draft.payload as ShortcutCreate }
      : action === 'shortcut_run'
        ? { action, payload: draft.payload as { phrase: string } }
        : { action, payload: draft.payload as ScheduledTaskCreate }
    recordLedger([ledgerEntry('needs_input', skill,
      `${draft.summary} Pakki haan ka intezaar hai — abhi kuch bana/chala nahi hai.`)])
    appendTurn('assistant', draft.summary)
    setAgentRunState('completed')
  }

  // Khule page se yatra options padhna: pageAction raasta, document-
  // bound. Sirf padha jata hai; page badal jaye to mana ho jata hai.
  // Izaazat panel pehle jaanchta hai, yahan bhi pakka hai.
  const travelCaptureHost = async (mode: TravelMode) => {
    const native = window.electronAPI
    if (!native?.pageAction) {
      throw new Error('Page padhna is jagah uplabdh nahi hai. Browser wale hisse me train/hotel page khol kar try karo.')
    }
    if (!analysisConsent) throw new Error(TRAVEL_NO_CONSENT)
    const context = await native.getNavigationContext()
    const result = await native.pageAction({
      kind: 'capture_travel', tabId: context.tabId,
      expectedUrl: context.url, expectedDocumentId: context.target.document_id,
      travel_mode: mode,
    })
    if (!result.success) {
      throw new Error(result.error || 'Page se options nahi padhe gaye.')
    }
    return result.travel_options || []
  }

  // Ek hi dimaag: har user turn par pehle brain route ka jawab, wahi asal
  // action chalata hai. Rules sirf tab jab consent band ho ya brain/backend
  // na mile — ledger me saaf 'rules fallback' label wajah ke saath.
  // Emergency local turant pehle hai, backend ka intezaar kabhi nahi.
  // Ek turn ek hi action raasta: handled=true matlab dusra raasta nahi
  // chalega; handled=false + rulesFallback=false matlab brain ne raasta
  // chuna hai aur neeche wala shopping/general body hi uska execution hai.
  const beginBrainTurn = async (
    question: string,
  ): Promise<{ handled: boolean; rulesFallback: boolean }> => {
    if (detectEmergency(question)) {
      lastRouteRef.current = 'emergency'
      recordLedger([ledgerEntry('understood', 'health',
        'Emergency wali baat hai — backend ka intezaar kiye bina turant madad wala raasta liya.')])
      await handleSkillTurn(question, { route: 'health' })
      return { handled: true, rulesFallback: false }
    }
    if (!analysisConsent) {
      lastRouteRef.current = 'general'
      recordLedger([ledgerEntry('understood', 'general',
        rulesFallbackLabel(RULES_FALLBACK_NO_CONSENT))])
      return { handled: false, rulesFallback: true }
    }
    const seq = ++brainSeq.current
    const generationAtStart = analysisGeneration.current
    setAgentRunState('processing')
    setUserRequest(question)
    const activeFlow: BrainRouteName | null =
      activeSkill.current === 'email' ? 'email'
        : activeSkill.current === 'health' ? 'doctor'
          : activeSkill.current === 'shopping' || activeSkill.current === 'page' ? 'shopping'
            : activeSkill.current === 'general' ? 'general'
              : null
    let route: BrainRouteResponse
    try {
      route = await apiClient.routeBrain(question, activeFlow,
        conversation.slice(-12).map((turn) => `${turn.role}: ${turn.text}`))
    } catch (error) {
      if (seq !== brainSeq.current || generationAtStart !== analysisGeneration.current) {
        return { handled: true, rulesFallback: false }
      }
      lastRouteRef.current = 'general'
      recordLedger([ledgerEntry('failed', 'general',
        `${rulesFallbackLabel(RULES_FALLBACK_BRAIN_FAILED)} (${error instanceof Error ? error.message : 'backend jawab nahi aaya'}) Baaki kaam rules se chal raha hai, aap atke nahi ho.`)])
      return { handled: false, rulesFallback: true }
    }
    // Generation guard: is beech naya turn ya Stop aa gaya ho to purana
    // brain jawab kuch execute nahi karega.
    if (seq !== brainSeq.current || generationAtStart !== analysisGeneration.current) {
      return { handled: true, rulesFallback: false }
    }
    brainRouteRef.current = route
    setBrainRoute(route)
    lastRouteRef.current = route.route
    const decision = decideBrainTurn(route, {
      activeSkill: activeSkill.current,
      workflowActive: !!workflowRef.current && !isTerminalWorkflow(workflowRef.current.status),
    })
    // Clarification gate band ho (sawaal/negated/emergency) to slots
    // pakke nahi hain: ledger me galat "samjhe hue points" nahi
    // dikhenge aur shopping chips/budget seed nahi hoga. Pehle
    // sawaal, phir kaam — galat kaam se sawaal behtar hai.
    const gateClosed = decision.kind === 'clarification'
      || decision.kind === 'negated' || decision.kind === 'emergency'
    const slots = gateClosed ? null : slotsLabel(route.slots)
    const routeSkill: SkillId = route.route === 'doctor' || route.route === 'emergency' ? 'health'
      : route.route === 'form' ? 'unique'
        : route.route === 'shortcut' || route.route === 'scheduled' ? 'shortcut'
          : route.route === 'buyer_guide' ? 'shopping'
            : route.route
    recordLedger([ledgerEntry('understood', routeSkill,
      `Maine samjha: ${route.understood} (${brainSourceLabel(route)}; ${memoryUsedLabel(route)}${slots ? `; ${slots}` : ''}${route.correction ? '; correction samjhi gayi' : ''})`)])
    // Auto-capture ka white-box hisaab: kya yaad kiya/mitaya, ya
    // izaazat/seema ki wajah se kyun nahi — backend ka note jaisa hai.
    // Grocery bhi white-box me alag dikhe: samagri wali baat general
    // me ghul kar gayab nahi hogi. Cart/kharid par pakki haan gate,
    // list verify hue bina "ho gaya" kabhi nahi.
    if (route.intent === 'grocery_recipe' && !gateClosed) {
      recordLedger([
        ledgerEntry('understood', 'grocery',
          `Grocery wali baat samjhi: ${route.understood}`),
        ledgerEntry(route.dangerous_action ? 'needs_input' : 'doing', 'grocery',
          route.dangerous_action
            ? 'Cart me dalna khatarnak kadam hai — pakki haan ke bina kuch cart me nahi jayega, kharidna to kabhi nahi.'
            : 'Samagri ki list bana rahi hoon — jo ghar me hai wo hat jayega, keemat page par mile tabhi dikhegi.'),
      ])
    }
    const captureNote = memoryCaptureNote(route)
    if (captureNote) {
      recordLedger([ledgerEntry(
        memoryCaptureDone(route) ? 'verified' : 'needs_input',
        'general', `Yaad: ${captureNote}`,
      )])
    }
    // Shopping chips brain slots se seed — correction par purani chip
    // nayi se badalti hai, khaali slot purani chip nahi mitata.
    if (!gateClosed && route.route === 'shopping' && route.slots) {
      const seeded = seedRefinementFromSlots(refinementRef.current, route.slots)
      refinementRef.current = seeded
      setRefinement(seeded)
      const budget = budgetFromSlot(route.slots.budget)
      if (budget) confirmedBudget.current = String(budget)
    }
    switch (decision.kind) {
      case 'emergency': {
        // Brain ne emergency kaha to frontend detector ke miss par
        // bhi 112+108 dono screen par — health flow ke bharose nahi.
        appendTurn('user', question)
        setUserRequest(question)
        recordLedger([
          ledgerEntry('heard', 'health', `Aapne kaha: "${question}"`),
          ledgerEntry('needs_input', 'health',
            'Emergency hai — turant 112 ya 108 par call karne ko kaha hai, baaki kaam rok diya hai.'),
        ])
        appendTurn('assistant', EMERGENCY_REPLY)
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return { handled: true, rulesFallback: false }
      }
      case 'negated':
      case 'workflow_blocked_active': {
        appendTurn('user', question)
        recordLedger([ledgerEntry('needs_input', 'general',
          decision.kind === 'negated'
            ? 'Aapne mana kiya hai — koi action execute nahi kiya.'
            : 'Kadam wala kaam pehle se chal raha hai — dusra nahi banaya, kuch execute nahi hua.')])
        appendTurn('assistant', decision.reply)
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return { handled: true, rulesFallback: false }
      }
      case 'clarification': {
        appendTurn('user', question)
        recordLedger([ledgerEntry('needs_input', 'general',
          'Mujhe ek baat aur chahiye — pehle sawaal poochh rahi hoon, action abhi nahi chalaya.')])
        appendTurn('assistant', decision.question)
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return { handled: true, rulesFallback: false }
      }
      case 'unique':
        openUniquePanel(decision.section, question, 'brain')
        return { handled: true, rulesFallback: false }
      case 'reminder_bill':
        await handleReminderBillTurn(question, 'brain', decision.section, route)
        return { handled: true, rulesFallback: false }
      case 'travel':
        await handleTravelTurn(question, 'brain', decision.section, route)
        return { handled: true, rulesFallback: false }
      case 'parity':
        await handleParityTurn(question, decision.action, route)
        return { handled: true, rulesFallback: false }
      case 'workflow':
        appendTurn('user', question)
        recordLedger([ledgerEntry('doing', 'general',
          `Aapne jo kaam manga hai (${decision.reason}), uska kadam wala kaam apne aap bana kar chala rahi hoon — alag se button dabana nahi padega. Khatarnak step aaya to gate par rukega.`)])
        await startWorkflowFromRoute(route, decision.reason)
        return { handled: true, rulesFallback: false }
      case 'page':
        await handleSkillTurn(question, { route: 'page', pageCommands: decision.commands })
        return { handled: true, rulesFallback: false }
      case 'skill': {
        if (decision.skill === 'shopping') {
          // Chips/refinement wali baat skill se; nayi market khoj neeche
          // wale shopping body se (brain ne hi raasta chuna hai, rules
          // dobara faisla nahi karte — double-execute kabhi nahi).
          const refinementTurn = decision.continuation || route.correction
            || activeSkill.current === 'shopping'
            || /refin|filter|colour|color|brand|budget|site|chip/i.test(route.intent)
          if (!refinementTurn) return { handled: false, rulesFallback: false }
        }
        await handleSkillTurn(question, { route: decision.skill })
        return { handled: true, rulesFallback: false }
      }
      default: {
        // General sawaal ka khula jawab backend se aaya ho to wahi
        // screen par, kisne jawab diya uske label ke saath. Jawab na
        // ho (greeting/aam baat) to neeche wala body hi chalega.
        const open = openAnswerReply(route)
        if (open) {
          appendTurn('user', question)
          recordLedger([
            ledgerEntry('doing', 'general',
              'Sawaal ka samjhaya hua jawab de rahi hoon.'),
            ledgerEntry('verified', 'general',
              `Jawab screen par de diya. ${open.sourceLabel}`),
          ])
          appendTurn('assistant', open.reply)
          skillNeedsInput.current = true
          setAgentRunState('completed')
          return { handled: true, rulesFallback: false }
        }
        return { handled: false, rulesFallback: false }
      }
    }
  }

  // Workflow user ke bolne/text se apne aap banta/chalta hai (beginBrainTurn
  // se). Manual button sirf retry ke liye hai, saaf label ke saath.
  const handleStartWorkflow = async () => {
    const route = brainRouteRef.current
    if (!route || workflowBusy) return
    // Parity route workflow nahi banta — uska confirmation/panel
    // wala raasta hai, retry yahan galat skill bhej deta.
    if (['shortcut', 'scheduled', 'buyer_guide'].includes(route.route)) {
      appendTurn('assistant',
        'Ye shortcut/schedule/buyer-guide wala kaam hai — workflow retry yahan nahi chalega. '
        + 'Kaam dobara bolo, main summary dikha kar pakki haan lekar hi aage badhungi.')
      return
    }
    if (workflowRef.current && !isTerminalWorkflow(workflowRef.current.status)) {
      appendTurn('assistant', 'Ek kadam wala kaam pehle se chal raha hai, isliye dusra nahi banaya. Pehle wala poora ho jaye ya band kar do, phir retry karo.')
      return
    }
    await startWorkflowFromRoute(route, 'retry')
  }

  // Capture kiye offers/reviews workflow context me rakho, taaki
  // data wale step asal data par chalein. Shortcut se bana
  // workflow pehle bina offers chalta tha — data step khaali haath
  // fail hota tha. Attach fail ho to galti upar jati hai, imaandaar
  // error dikhta hai, "ho gaya" kabhi nahi.
  const attachCapturedOffers = async (
    workflowId: string, goal: string, routeName: string,
  ): Promise<{ offers: number; attached: boolean }> => {
    if (!analysisConsent) return { offers: 0, attached: false }
    let listings: Awaited<ReturnType<NonNullable<typeof window.electronAPI>['extractSearchOffers']>>['listings'] = []
    if (routeName === 'shopping' && window.electronAPI?.extractSearchOffers) {
      const captured = await window.electronAPI.extractSearchOffers(activeContext.current.id).catch(() => null)
      listings = captured?.success ? captured.listings || [] : []
    }
    const capture = buildToolContextCapture({
      goal,
      route: routeName,
      currentUrl: activeContext.current.url,
      runtime: runtimeConversation.current,
      listings,
      capturedProducts: [...capturedProducts.current.values()],
      refinement: refinementRef.current,
      health: healthSkillRef.current,
    })
    if (!capture) return { offers: 0, attached: false }
    const saved = await apiClient.putToolContext(workflowId, capture.payload)
    recordLedger([ledgerEntry('verified', 'general',
      `Capture kiya data backend workflow context me bhej diya — ${saved.offers.length} offers, ${saved.captured_reviews_count} reviews (${capture.sources.join(', ') || 'capture state'} se). Ab steps asal data par chalenge.`)])
    return { offers: saved.offers.length, attached: true }
  }

  // Haan ke baad shortcut asal me chalao: phrase backend resolve
  // karta hai (POST /v1/shortcuts/run-by-phrase), phir capture
  // offers judkar workflow aage badhta hai. Haalat jo hai wahi
  // ledger/status me — waiting_confirmation par "ho gaya" kabhi nahi.
  const executeShortcutRun = async (phrase: string): Promise<void> => {
    recordLedger([ledgerEntry('doing', 'shortcut',
      `Aapne haan kaha — "${phrase}" wala saved shortcut chala rahi hoon…`)])
    const run = await apiClient.runShortcutByPhrase(phrase)
    const known = shortcutsRef.current.find((row) => row.id === run.shortcut_id)
    let workflowStatus = run.workflow_status
    let needsConfirmation = run.needs_confirmation
    let offersNote = ''
    if (!needsConfirmation
      && !['done', 'completed', 'failed', 'cancelled'].includes(workflowStatus)) {
      try {
        const attached = await attachCapturedOffers(
          run.workflow_id, known?.goal || run.shortcut_name, known?.skill || 'general')
        if (attached.attached) {
          const continued = await apiClient.runWorkflow(run.workflow_id)
          applyWorkflow(continued)
          workflowStatus = continued.status
          needsConfirmation = continued.status === 'waiting_confirmation'
          if (isTerminalWorkflow(continued.status)) pendingPoller.current?.stop()
          else {
            pendingPoller.current?.start(continued.id)
            pendingPoller.current?.wake()
          }
          offersNote = ` ${attached.offers} offers ke saath workflow aage badhaya hai.`
        } else {
          offersNote = ' Abhi capture kiya offers data nahi hai, isliye data wala step imaandaari se fail ho sakta hai — nakli result nahi aayega.'
          recordLedger([ledgerEntry('doing', 'shortcut',
            'Shortcut workflow bina capture offers ke chal raha hai — data wala step imaandaari se fail hoga, nakli result nahi aayega.')])
          const current = await apiClient.getWorkflow(run.workflow_id).catch(() => null)
          if (current) {
            applyWorkflow(current)
            workflowStatus = current.status
            needsConfirmation = current.status === 'waiting_confirmation'
            if (!isTerminalWorkflow(current.status)) {
              pendingPoller.current?.start(current.id)
              pendingPoller.current?.wake()
            }
          }
        }
      } catch (attachError) {
        const attachMessage = attachError instanceof Error
          ? attachError.message : 'offers workflow me nahi jude'
        offersNote = ` Offers workflow me nahi jud paye (${attachMessage}) — data wala step imaandaari se fail ho sakta hai.`
        recordLedger([ledgerEntry('failed', 'shortcut',
          `Offers shortcut workflow me nahi jude — ${attachMessage}. Data wala step imaandaari se fail ho sakta hai.`)])
      }
    } else if (needsConfirmation) {
      const current = await apiClient.getWorkflow(run.workflow_id).catch(() => null)
      if (current) {
        applyWorkflow(current)
        if (!isTerminalWorkflow(current.status)) {
          pendingPoller.current?.start(current.id)
          pendingPoller.current?.wake()
        }
      }
    }
    const done = ['done', 'completed'].includes(workflowStatus)
    const failed = ['failed', 'cancelled'].includes(workflowStatus)
    const message = (needsConfirmation
      ? `"${run.shortcut_name}" khatarnak kadam par ruka hai — pakki haan chahiye, bina haan aage nahi badhega. ${run.message}`
      : done
        ? `"${run.shortcut_name}" chal gaya — ${run.message}`
        : failed
          ? `"${run.shortcut_name}" poora nahi ho paya — ${run.message}`
          : `"${run.shortcut_name}" shuru ho gaya hai, poora hona baaki hai — ${run.message}`) + offersNote
    recordLedger([ledgerEntry(
      needsConfirmation ? 'needs_input' : done ? 'verified' : failed ? 'failed' : 'doing',
      'shortcut', message)])
    appendTurn('assistant', message)
    skillNeedsInput.current = needsConfirmation
    setAgentRunState(done ? 'completed' : failed ? 'failed' : 'executing')
    setShortcutScheduleRefresh((nonce) => nonce + 1)
  }

  // Pending parity confirmation ka jawab. Haan par ek hi baar asal
  // API (busy guard double-haan rokta hai, pending pehle hat jata
  // hai); nahi par kuch nahi hota; nayi baat aaye to pending chhod
  // kar aam raasta chalta hai. Bina haan dangerous kabhi nahi.
  const handlePendingParity = async (question: string): Promise<boolean> => {
    const pending = pendingParity.current
    if (!pending) return false
    if (detectEmergency(question)) {
      pendingParity.current = null
      recordLedger([ledgerEntry('failed', 'general',
        'Emergency wali baat hai — shortcut/schedule ka pending kaam chhod diya, kuch bana/chala nahi hai.')])
      return false
    }
    if (isNoAnswer(question)) {
      pendingParity.current = null
      appendTurn('user', question)
      recordLedger([ledgerEntry('failed', 'shortcut',
        'Aapne haan nahi kaha — kuch bana/chala/schedule nahi hua.')])
      appendTurn('assistant',
        'Theek hai, nahi kiya. Kuch bana, chala ya schedule nahi hua hai. Sahi jaankari ke saath dobara bol sakte hain.')
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    const isYes = isYesAnswer(question)
      || /^(haan\s+)?(chalao|chala do|schedule kar do|save kar do)[.!?]*$/i.test(question.trim())
    if (!isYes) {
      pendingParity.current = null
      recordLedger([ledgerEntry('failed', 'shortcut',
        'Nayi baat aa gayi, isliye pending confirmation chhod diya — kuch bana/chala/schedule nahi hua.')])
      return false
    }
    if (parityBusy.current) {
      appendTurn('user', question)
      appendTurn('assistant', 'Ek minute, pichli koshish chal rahi hai — duplicate nahi hoga.')
      skillNeedsInput.current = true
      return true
    }
    pendingParity.current = null
    appendTurn('user', question)
    if (!analysisConsent) {
      recordLedger([ledgerEntry('needs_input', 'shortcut', PARITY_NO_CONSENT)])
      appendTurn('assistant', PARITY_NO_CONSENT)
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    parityBusy.current = true
    setAgentRunState('processing')
    const kaam = pending.action === 'shortcut_create' ? 'Shortcut banana'
      : pending.action === 'shortcut_run' ? 'Shortcut chalana'
        : 'Schedule banana'
    try {
      if (pending.action === 'shortcut_create') {
        recordLedger([ledgerEntry('doing', 'shortcut',
          `Aapne haan kaha — "${pending.payload.name}" shortcut bana rahi hoon…`)])
        const created = await apiClient.createShortcut(pending.payload)
        shortcutsRef.current = [created,
          ...shortcutsRef.current.filter((row) => row.id !== created.id)]
        recordLedger([ledgerEntry('verified', 'shortcut',
          `Shortcut ban gaya — "${created.name}": "${created.trigger_phrase}" bolne par "${created.goal}" chalega. List me dikh raha hai.`)])
        appendTurn('assistant',
          `Ho gaya — "${created.name}" shortcut save ho gaya. Ab "${created.trigger_phrase}" bolo, `
          + 'main pehle summary dikha kar pakki haan lungi, phir wahi kaam chalaungi.')
        skillNeedsInput.current = true
        setAgentRunState('completed')
        setShortcutScheduleRefresh((nonce) => nonce + 1)
      } else if (pending.action === 'scheduled_create') {
        recordLedger([ledgerEntry('doing', 'shortcut',
          `Aapne haan kaha — "${pending.payload.title}" samay par rakh rahi hoon…`)])
        const created = await apiClient.createScheduledTask(pending.payload)
        recordLedger([ledgerEntry('verified', 'shortcut',
          `Schedule ban gaya — "${created.title}", agli baar ${formatIstTime(created.next_run_at ?? created.run_at)} chalega (${SCHEDULE_RECURRENCE_LABELS[created.recurrence].toLowerCase()}). List me dikh raha hai.`)])
        appendTurn('assistant',
          `Ho gaya — "${created.title}" samay par rakh diya. Agli baar `
          + `${formatIstTime(created.next_run_at ?? created.run_at)} chalega `
          + `(${SCHEDULE_RECURRENCE_LABELS[created.recurrence].toLowerCase()}). `
          + 'Khatarnak kadam aaya to us samay bhi pakki haan maangegi, chupke se nahi karegi.')
        skillNeedsInput.current = true
        setAgentRunState('completed')
        setShortcutScheduleRefresh((nonce) => nonce + 1)
      } else {
        await executeShortcutRun(pending.payload.phrase)
      }
    } catch (error) {
      const message = parityErrorMessage(error, kaam)
      recordLedger([ledgerEntry('failed', 'shortcut', message)])
      appendTurn('assistant', `${message} Dobara karna ho to poori baat phir bolo.`)
      skillNeedsInput.current = true
      setAgentRunState('failed')
    } finally {
      parityBusy.current = false
    }
    return true
  }

  const startWorkflowFromRoute = async (route: BrainRouteResponse, reason: string) => {
    if (workflowBusy || workflowBusyRef.current) return
    if (workflowRef.current && !isTerminalWorkflow(workflowRef.current.status)) return
    workflowBusyRef.current = true
    setWorkflowBusy(true)
    setWorkflowError('')
    try {
      const dangerous: DangerousAction | null =
        route.dangerous_action && ['add_to_cart', 'purchase', 'send_email', 'book_appointment', 'delete'].includes(route.dangerous_action)
          ? route.dangerous_action as DangerousAction
          : null
      const created = await apiClient.createWorkflow({
        goal: route.heard.slice(0, 500),
        // Backend Skill literal me form/shortcut/scheduled/
        // buyer_guide nahi hai — wo route yahan aaye to general.
        skill: (['shopping', 'email', 'doctor', 'reminder', 'bill',
          'travel', 'emergency', 'general'] as const)
          .includes(route.route as never)
          ? route.route as 'shopping' | 'email' | 'doctor' | 'reminder'
            | 'bill' | 'travel' | 'emergency' | 'general'
          : 'general',
        intent: route.intent.slice(0, 60),
        dangerous_action: dangerous,
        understood: route.understood.slice(0, 500),
      })
      applyWorkflow(created)
      recordLedger([ledgerEntry('doing', 'general',
        `Workflow ban gaya (${reason}) — ${created.steps.length} steps. Chala rahi hoon, har step ki haalat panel me dikhegi.`)])
      // Asal capture backend context me pehle bhejo, phir run karo —
      // warna market_search/compare khaali haath imaandaar fail honge.
      if (analysisConsent) {
        const attached = await attachCapturedOffers(created.id, route.heard, route.route)
        if (!attached.attached) {
          recordLedger([ledgerEntry('doing', 'general',
            'Abhi koi capture kiya offers/reviews data nahi hai, isliye workflow context khaali hai. Data wala step imaandaari se fail hoga, nakli result nahi aayega.')])
        }
      }
      const ran = await apiClient.runWorkflow(created.id)
      applyWorkflow(ran)
      // Pending poller auto start — browser commands apne aap uthenge.
      if (isTerminalWorkflow(ran.status)) pendingPoller.current?.stop()
      else {
        pendingPoller.current?.start(ran.id)
        pendingPoller.current?.wake()
      }
      appendTurn('assistant', workflowStatusReply(ran))
      setAgentRunState(isTerminalWorkflow(ran.status)
        ? (ran.status === 'done' ? 'completed' : 'failed') : 'executing')
      skillNeedsInput.current = ran.status === 'waiting_confirmation'
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Workflow shuru nahi ho paya.'
      setWorkflowError(message)
      recordLedger([ledgerEntry('failed', 'general', `Workflow shuru nahi ho paya — ${message}`)])
      appendTurn('assistant', `Workflow shuru nahi ho paya — ${message} Kuch execute nahi hua hai. Dobara bol sakte hain, ya panel se retry kar sakte hain.`)
      setAgentRunState('failed')
    } finally {
      workflowBusyRef.current = false
      setWorkflowBusy(false)
    }
  }

  const handleConfirmWorkflowStep = async (stepId: string, approved: boolean) => {
    const current = workflowRef.current
    if (!current || workflowBusy || workflowBusyRef.current) return
    workflowBusyRef.current = true
    setWorkflowBusy(true)
    setWorkflowError('')
    try {
      let updated = await apiClient.confirmWorkflowStep(current.id, stepId, approved)
      recordLedger([ledgerEntry(approved ? 'doing' : 'failed', 'general',
        approved
          ? 'Aapne haan kaha — workflow aage badha rahi hoon.'
          : 'Aapne nahi kaha — workflow band kar diya. Wo action bilkul nahi hua.')])
      if (approved && !isTerminalWorkflow(updated.status)) {
        updated = await apiClient.runWorkflow(current.id)
      }
      applyWorkflow(updated)
      if (isTerminalWorkflow(updated.status)) pendingPoller.current?.stop()
      else {
        pendingPoller.current?.start(updated.id)
        pendingPoller.current?.wake()
      }
      appendTurn('assistant', approved
        ? workflowStatusReply(updated)
        : 'Theek hai, nahi kiya. Workflow band kar diya hai aur wo action bilkul nahi hua.')
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Haan/na backend tak nahi pahuncha.'
      setWorkflowError(message)
      recordLedger([ledgerEntry('failed', 'general', `Confirmation backend tak nahi pahuncha — ${message}. Action execute nahi hua.`)])
    } finally {
      workflowBusyRef.current = false
      setWorkflowBusy(false)
    }
  }

  const handleCancelWorkflow = async () => {
    const current = workflowRef.current
    if (!current || workflowBusy || workflowBusyRef.current) return
    workflowBusyRef.current = true
    setWorkflowBusy(true)
    setWorkflowError('')
    try {
      const updated = await apiClient.cancelWorkflow(current.id)
      applyWorkflow(updated)
      pendingPoller.current?.stop()
      recordLedger([ledgerEntry('failed', 'general',
        'Workflow aapke kehne par band kar diya. Baaki pending browser commands bhi band ho gaye, kuch execute nahi hoga.')])
      appendTurn('assistant', 'Workflow band kar diya hai. Baaki steps aur pending browser commands ab nahi chalenge.')
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Workflow band nahi ho paya.'
      setWorkflowError(message)
      recordLedger([ledgerEntry('failed', 'general', `Workflow band karna nahi ho paya — ${message}`)])
    } finally {
      workflowBusyRef.current = false
      setWorkflowBusy(false)
    }
  }

  // Feedback: har assistant jawab par Sahi tha/Galat tha. Consent band ho
  // to backend ko kuch jaata hi nahi aur wajah saaf dikhti hai. Galat par
  // correction/reason zaroor hai, warna yahin ruk jata hai.
  const handleSubmitFeedback = async (
    turn: ConversationTurn,
    userMessage: string,
    verdict: FeedbackVerdict,
    correction: string,
  ): Promise<string> => {
    if (!analysisConsent) {
      recordLedger([ledgerEntry('needs_input', 'general', FEEDBACK_NO_CONSENT)])
      return FEEDBACK_NO_CONSENT
    }
    const built = buildFeedbackPayload({
      verdict,
      route: turn.route || brainRouteRef.current?.route || 'general',
      userMessage,
      assistantResponse: turn.text,
      correction,
    })
    if ('error' in built) return built.error
    const saved = await apiClient.submitFeedback(built.payload)
    recordLedger([ledgerEntry('verified', 'general',
      `Feedback backend ko bhej diya — ${saved.verdict === 'correct' ? 'Sahi tha' : 'Galat tha'} (${saved.route}).`)])
    return saved.verdict === 'correct'
      ? 'Dhanyavaad, feedback bhej diya — jawab sahi tha, note ho gaya.'
      : 'Feedback bhej diya — galat tha aur sahi jawab bhi note ho gaya. Agli baar dhyaan rakhungi.'
  }

  // Knowledge: apne capture kiye data me grounded khoj, source ke saath.
  // Consent band ho to khoj backend ko jaati hi nahi.
  const handleSearchKnowledge = async (query: string) => {
    if (!analysisConsent) {
      recordLedger([ledgerEntry('needs_input', 'general', KNOWLEDGE_NO_CONSENT)])
      throw new Error(KNOWLEDGE_NO_CONSENT)
    }
    const answer = await apiClient.searchKnowledge(query)
    recordLedger([ledgerEntry(answer.found ? 'verified' : 'failed', 'general',
      answer.found
        ? `Apne data me mila — ${answer.hits.length} source ke saath jawab diya. ${retrievalModeLabel(answer)}.`
        : `Apne data me nahi mila — grounded jawab nahi hai, invent nahi kiya. ${retrievalModeLabel(answer)}.`)])
    return answer
  }

  const handleListFeedback = async () => {
    if (!analysisConsent) throw new Error(FEEDBACK_NO_CONSENT)
    return apiClient.listFeedback(20)
  }

  // Universal skill router: email draft aur progressive shopping refinement
  // yahin chalte hain; baaki sab existing shopping/browser flow me jaata hai.
  // forced aaye to brain ne raasta chuna hai (rules dobara faisla nahi
  // karte); forced na ho to ye rules-fallback raasta hai.
  const handleSkillTurn = async (
    question: string,
    forced?: { route: SkillId; pageCommands?: PageActionCommand[] },
  ): Promise<boolean> => {
    const route = forced?.route ?? routeSkill(question, activeSkill.current)
    const correction = activeSkill.current === 'shopping' && !browserDialogue.current.searchUrl
      && /^(yeh nahi|ye nahi|nahi|doosra|dusra)(,?\s*(doosra|dusra|agla))?(\s*(dikhao|kholo))?[.!?]*$/i.test(question.trim())
    if (route === 'general' && !correction) return false
    if (navigationPending.current || navigationController.current.snapshot()?.status === 'paused') handleStopShopping()
    const generation = ++analysisGeneration.current
    window.speechSynthesis?.cancel()
    setAgentRunState('processing')
    setUserRequest(question)
    setAnalysisError('')
    appendTurn('user', question)
    if (integrationBusyRef.current && (route === 'email' || route === 'health')
      && !detectEmergency(question)) {
      // Send/book koshish chal rahi hai — dusra confirm/turn duplicate
      // nahi banega. Emergency isse kabhi nahi rukti, wo upar se jaati hai.
      appendTurn('assistant', 'Ek minute, pichli koshish abhi chal rahi hai — uska result aate hi bata rahi hoon. Duplicate nahi jayega.')
      recordLedger([ledgerEntry('needs_input', route === 'email' ? 'email' : 'health',
        'Chalti send/book koshish ke beech dusra turn roka — duplicate rokne ke liye.')])
      skillNeedsInput.current = true
      setAgentRunState('completed')
      return true
    }
    if (correction) {
      skillNeedsInput.current = true
      recordLedger([ledgerEntry('heard', 'shopping', `Aapne kaha: "${question}"`),
        ledgerEntry('needs_input', 'shopping', 'Kya badalna hai, poochh rahi hoon.')])
      appendTurn('assistant', 'Okay, ye wala nahi. Kya badal doon — brand, colour, material ya budget? Bolo, yahi search badal deti hoon.')
      setParsedIntent('Shopping ki pasand')
      setAgentRunState('completed')
      return true
    }
    if (route === 'page') {
      // Page actions brain actions se bante hain; rules fallback me parser se.
      const commands = forced?.pageCommands?.length
        ? forced.pageCommands
        : (() => { const parsed = parsePageActionCommand(question); return parsed ? [parsed] : [] })()
      if (!commands.length) return false
      if (pendingPoller.current?.executing) {
        appendTurn('assistant', 'Ek workflow command abhi screen par chal raha hai, isliye ye page action abhi nahi liya. Wo poora ho jaye, phir dobara bolo — dono kaam takrayenge nahi.')
        recordLedger([ledgerEntry('needs_input', 'page', 'Workflow command chal raha tha, isliye page action roka — dobara bolne par hoga.')])
        skillNeedsInput.current = true
        setAgentRunState('completed')
        return true
      }
      const previousSkill = activeSkill.current
      const host = makePageActionHost(generation)
      setParsedIntent('Page action')
      setAgentRunState('executing')
      // Chain (jaise open + reviews) ek ke baad ek, har step verify ke
      // saath; ek fail ho to chain wahi rukti hai, aage ka jhooth nahi.
      let lastOk = true
      for (const command of commands) {
        const outcome = await executePageAction(command, question, host,
          (entry) => { if (generation === analysisGeneration.current) recordLedger([entry]) },
          { analysisConsent })
        if (generation !== analysisGeneration.current) return true
        if (outcome.card) setReviewCard(outcome.card)
        appendTurn('assistant', outcome.reply)
        lastOk = outcome.ok
        if (!outcome.ok) break
      }
      skillNeedsInput.current = true
      // Page action transient hai: email/health flow waisa ka waisa rehta hai,
      // warna shopping context banta hai taaki refinement aage chal sake.
      activeSkill.current = previousSkill === 'email' || previousSkill === 'health' ? previousSkill : 'shopping'
      setAgentRunState(lastOk ? 'completed' : 'failed')
      return true
    }
    if (route === 'email') {
      const turn = advanceEmailSkill(emailSkillRef.current, question)
      recordLedger(turn.ledger)
      setParsedIntent('Email draft')
      const applyEmailState = (state: EmailSkillState, status?: string) => {
        emailSkillRef.current = state.stage === 'done' ? null : state
        setEmailSkill(emailSkillRef.current)
        if (state.draft) {
          const draft = state.draft
          setEmailCard((card) => ({
            draft, stage: state.stage,
            status: status ?? (card && card.draft.recipient === draft.recipient
              && card.draft.subject === draft.subject && card.draft.body === draft.body
              ? card.status : undefined),
          }))
        } else if (state.stage === 'done') {
          // Cancel par draft state se hatt jata hai, par card aur antim
          // haalat screen par tika rehta hai.
          setEmailCard((card) => card ? { ...card, stage: 'done', status: status ?? card.status } : card)
        } else setEmailCard(null)
        activeSkill.current = state.stage === 'done' ? null : 'email'
        skillNeedsInput.current = state.stage !== 'done'
      }
      if (turn.prepareSend && turn.state.draft) {
        // Pehla confirm: backend draft + confirm summary. Send abhi nahi.
        applyEmailState(turn.state)
        setIntegrationBusyBoth(true)
        try {
          const prepared = await emailFlow.prepare(turn.state.draft, turn.state.sender)
          appendTurn('assistant', prepared.message)
          if (!prepared.ok && !prepared.offline) {
            applyEmailState({ ...turn.state, stage: 'preview' })
          }
        } finally { setIntegrationBusyBoth(false) }
      } else if (turn.sendConfirmed && turn.state.draft) {
        // Dusra explicit confirm: tabhi send call jaati hai.
        applyEmailState({ ...turn.state, stage: 'awaiting_send_confirmation' })
        setIntegrationBusyBoth(true)
        try {
          let preparedOk = true
          if (emailFlow.isOffline) {
            // Backend jud gaya ho to summary laakar ek aur confirm lo;
            // na jude to imaandaar stub sach aayega.
            const prepared = await emailFlow.prepare(turn.state.draft, turn.state.sender)
            if (prepared.ok) {
              appendTurn('assistant', prepared.message)
              preparedOk = false
            }
          }
          if (preparedOk) {
            const outcome = await emailFlow.confirmSend()
            appendTurn('assistant', outcome.message)
            if (outcome.kind === 'needs_reconfirm' || outcome.kind === 'not_prepared') {
              const prepared = await emailFlow.prepare(turn.state.draft, turn.state.sender)
              appendTurn('assistant', prepared.message)
              if (!prepared.ok && !prepared.offline) {
                applyEmailState({ ...turn.state, stage: 'preview' })
              }
            } else if (outcome.done) {
              applyEmailState({ ...turn.state, stage: 'done' })
            } else if (outcome.backToPreview) {
              applyEmailState({ ...turn.state, stage: 'preview' })
            }
            // Warna awaiting-confirm par rehta hai: dobara "haan" se wahi
            // koshish (wahi idempotency key) aage badhegi/check hogi.
          }
        } finally { setIntegrationBusyBoth(false) }
      } else {
        if (turn.state.stage === 'done') emailFlow.reset()
        applyEmailState(turn.state,
          turn.state.stage === 'done' ? 'Email wala kaam band hai — bheja nahi gaya.' : undefined)
        appendTurn('assistant', turn.reply)
      }
      setAgentRunState('completed')
      return true
    }
    if (route === 'health') {
      const turn = advanceHealthSkill(healthSkillRef.current, question)
      recordLedger(turn.ledger)
      setParsedIntent('Doctor / hospital')
      const applyHealthState = (state: HealthSkillState, status?: string) => {
        healthSkillRef.current = state.stage === 'done' ? null : state
        setHealthSkill(healthSkillRef.current)
        if (state.stage === 'done') {
          // Cancel/emergency par summary card waisa ka waisa tika rehta
          // hai, sirf stage aur antim haalat badalti hai.
          setHealthCard((card) => card
            ? { ...card, stage: 'done', status: status ?? card.status }
            : state.choice
              ? { summary: buildHealthSummary(state), stage: 'done', status }
              : card)
        } else if (state.stage === 'summary' || state.stage === 'awaiting_booking_confirmation') {
          const summary = buildHealthSummary(state)
          setHealthCard((card) => ({
            summary, stage: state.stage,
            status: status ?? (card?.summary === summary ? card.status : undefined),
          }))
        } else setHealthCard(null)
        activeSkill.current = state.stage === 'done' ? null : 'health'
        skillNeedsInput.current = state.stage !== 'done'
      }
      if (turn.prepareBooking) {
        // Pehla confirm: backend request + confirm summary. Book abhi nahi.
        applyHealthState(turn.state)
        setIntegrationBusyBoth(true)
        try {
          const prepared = await bookingFlow.prepare(turn.state)
          appendTurn('assistant', prepared.message)
          if (!prepared.ok && !prepared.offline) {
            applyHealthState({ ...turn.state, stage: 'summary' })
          }
        } finally { setIntegrationBusyBoth(false) }
        setAgentRunState('completed')
        return true
      }
      if (turn.bookingConfirmed) {
        // Dusra explicit confirm: tabhi book call jaati hai.
        applyHealthState({ ...turn.state, stage: 'awaiting_booking_confirmation' })
        setIntegrationBusyBoth(true)
        try {
          let preparedOk = true
          if (bookingFlow.isOffline) {
            const prepared = await bookingFlow.prepare(turn.state)
            if (prepared.ok) {
              appendTurn('assistant', prepared.message)
              preparedOk = false
            }
          }
          if (preparedOk) {
            const outcome = await bookingFlow.confirmBook()
            appendTurn('assistant', outcome.message)
            if (outcome.kind === 'needs_reconfirm' || outcome.kind === 'not_prepared') {
              const prepared = await bookingFlow.prepare(turn.state)
              appendTurn('assistant', prepared.message)
              if (!prepared.ok && !prepared.offline) {
                applyHealthState({ ...turn.state, stage: 'summary' })
              }
            } else if (outcome.done) {
              applyHealthState({ ...turn.state, stage: 'done' })
            } else if (outcome.backToPreview) {
              applyHealthState({ ...turn.state, stage: 'summary' })
            }
          }
        } finally { setIntegrationBusyBoth(false) }
        setAgentRunState('completed')
        return true
      }
      if (turn.state.stage === 'done') bookingFlow.reset()
      applyHealthState(turn.state, turn.state.stage === 'done'
        ? turn.state.emergency
          ? 'Emergency ki wajah se booking rok di hai — book nahi hua.'
          : 'Appointment wala kaam band hai — book nahi hua.'
        : undefined)
      appendTurn('assistant', turn.reply)
      if (turn.navigateUrl) {
        const ok = await runNavigation([{ kind: 'navigate', url: turn.navigateUrl }], generation, true)
        if (generation !== analysisGeneration.current) return true
        recordLedger([ledgerEntry(ok ? 'verified' : 'failed', 'health',
          ok ? 'Options wala page khul gaya, screen par check kar liya.' : 'Options wala page khulna confirm nahi hua.')])
        appendTurn('assistant', healthVerifiedReply(turn.state, ok))
        skillNeedsInput.current = true
        setAgentRunState(ok ? 'completed' : 'failed')
      } else setAgentRunState('completed')
      return true
    }
    const turn = advanceShoppingRefinement(refinementRef.current, question)
    refinementRef.current = turn.state
    setRefinement(turn.state)
    activeSkill.current = 'shopping'
    skillNeedsInput.current = turn.needsInput
    recordLedger(turn.ledger)
    setParsedIntent('Shopping ki pasand')
    appendTurn('assistant', turn.reply)
    if (turn.navigateUrl) {
      const ok = await runNavigation([{ kind: 'navigate', url: turn.navigateUrl }], generation, true)
      if (generation !== analysisGeneration.current) return true
      recordLedger([ledgerEntry(ok ? 'verified' : 'failed', 'shopping',
        ok ? 'Search page khul gaya, screen par check kar liya.' : 'Search page khulna confirm nahi hua.')])
      appendTurn('assistant', refinementVerifiedReply(turn.state, ok))
      skillNeedsInput.current = true
      setAgentRunState(ok ? 'completed' : 'failed')
    } else setAgentRunState('completed')
    return true
  }

  const drainShopping = (reply: RuntimeReply, generation: number) => drainRuntimeNavigation(apiClient, reply, {
    observe: () => window.electronAPI!.getNavigationContext(),
    capture: (tabId) => window.electronAPI!.extractPageSnapshot(tabId),
    searchOffers: (tabId) => window.electronAPI!.extractSearchOffers(tabId),
    navigate: (url, before, stepId) => {
      const block = siteBlock(url)
      if (block) {
        recordLedger([ledgerEntry('failed', 'navigation', block.reason)])
        return Promise.resolve({ success: false, message: block.reason })
      }
      return window.electronAPI!.conversationNavigation({ kind: 'navigate', url,
        tabId: before.tabId, expectedUrl: before.url, expectedDocumentId: before.target.document_id, executionId: stepId })
    },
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
    if (!analysisConsent) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Pichli shopping laane ke liye jaanch ki izaazat band hai — kuch nahi aaya.')]); setPrivacyStatus('Pichli shopping laane ke liye pehle "Shopping analysis ki izaazat" on karo. Abhi kuch nahi aaya hai.'); return }
    if (runtimeBusy.current || navigationPending.current) return
    const generation = ++analysisGeneration.current
    setAgentRunState('processing')
    setAnalysis(null); setAnalysisError(''); setUserRequest('Pichli shopping wapas kholo')
    try {
      const saved = await apiClient.restoreAiConversation()
      if (generation !== analysisGeneration.current) return
      if (!saved) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Rakhi hui shopping nahi mili — kuch wapas nahi aaya.')]); appendTurn('assistant', 'Is pehchan ke liye rakhi hui shopping nahi mili. Batao kya chahiye.'); setAgentRunState('idle'); return }
      runtimeConversation.current = saved
      setShoppingJourney(saved)
      marketDialogue.current = !!(saved.market_draft || saved.market_result)
      setNavigationRun(null)
      setBackendStatus('connected')
      appendTurn('assistant', saved.market_draft
        ? 'Pichli shopping details mil gayi hain. Missing detail batayein; koi browser action dobara nahi chala.'
        : saved.work_ids.length ? 'Pichli shopping mil gayi hai. Bache hue sirf-padhne wale check ke liye “continue saved search” bolo. Bina pakki haan wala purana kaam dobara nahi hoga.'
        : 'Pichli shopping mil gayi hai. Rakhe hue daam purane ho sakte hain. Taaza daam ke liye “refresh prices” bolo; purana browser kaam dobara nahi chalaya gaya.')
      recordLedger([ledgerEntry('verified', 'shopping', 'Pichli shopping wapas mil gayi — purana browser kaam dobara nahi chalaya.')])
      recordEvent('agent_paused', 'Pichli shopping wapas khul gayi; daam purane ho sakte hain. Browser ka purana kaam dobara nahi chalaya; aapki baat ka intezaar hai.')
      setAgentRunState('idle')
    } catch (error) {
      if (generation !== analysisGeneration.current) return
      const message = error instanceof Error ? error.message : 'Pichli shopping wapas nahi khul payi.'
      setAnalysisError(message); appendTurn('assistant', message); setAgentRunState('failed')
    }
  }

  const handleContinueShopping = async () => {
    if (!analysisConsent) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Bache hue check ke liye jaanch ki izaazat band hai — kuch nahi hua.')]); setPrivacyStatus('Bache hue check aage badhane ke liye pehle "Shopping analysis ki izaazat" on karo. Abhi kuch nahi hua hai.'); return }
    if (runtimeBusy.current || navigationPending.current) return
    const generation = ++analysisGeneration.current
    setUserRequest('Bache hue browser check aage badhao'); setAgentRunState('processing'); setAnalysisError('')
    try {
      await runtimeCancellation.current
      if (generation !== analysisGeneration.current) return
      const current = runtimeConversation.current || await apiClient.restoreAiConversation()
      if (generation !== analysisGeneration.current) return
      if (!current) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Rakhi hui shopping nahi mili — bacha check nahi chala.')]); appendTurn('assistant', 'Rakhi hui shopping nahi mili. Batao kya chahiye.'); setAgentRunState('idle'); return }
      const latest = await apiClient.getAiConversation(current.conversation_id)
      if (generation !== analysisGeneration.current) return
      runtimeConversation.current = latest; setShoppingJourney(latest)
      marketDialogue.current = !!(latest.market_draft || latest.market_result)
      if (!latest.work_ids.length) {
        appendTurn('assistant', latest.market_draft ? 'Rakhi hui detail mil gayi hai. Agli jo detail baaki hai wo batao.' : 'Koi bacha hua browser check nahi hai. Taaza daam ke liye “refresh prices” bolo.')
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
      const message = error instanceof Error ? error.message : 'Bache hue browser check aage nahi badh paye.'
      setAnalysisError(message); appendTurn('assistant', message); setAgentRunState('failed')
    } finally { if (generation === analysisGeneration.current) navigationPending.current = false }
  }

  const handleAskShopping = async (question: string) => {
    // Reminder/bill ka pending confirmation/clarification sabse pehle:
    // "haan" wahi kaam poora karegi, brain/rules dobara faisla nahi
    // karenge — double-create kabhi nahi. Emergency isse bhi pehle hai
    // (pending chhod kar emergency raasta chalta hai).
    if (await handlePendingParity(question)) return
    if (await handlePendingReminderBill(question)) return
    if (await handlePendingTravel(question)) return
    // Save kiye kaam ki boli hui line pehchani jati hai, par chalti
    // pakki haan ke baad hi hai — dangerous run bina confirmation
    // kabhi nahi, chahe bol exact trigger hi kyun na ho.
    const normalizePhrase = (value: string) => value.toLowerCase().trim()
      .replace(/[.!?।,]+$/u, '').replace(/\s+/g, ' ')
    const spokenShortcut = shortcutsRef.current.find((row) =>
      row.trigger_phrase && normalizePhrase(row.trigger_phrase) === normalizePhrase(question))
    if (spokenShortcut && !detectEmergency(question)) {
      appendTurn('user', question)
      setUserRequest(question)
      askParityConfirmation(
        { action: 'shortcut_run', payload: { phrase: question } },
        `Maine ye suna hai — "${spokenShortcut.name}" shortcut chalana hai: `
          + `"${spokenShortcut.trigger_phrase}" bolne par "${spokenShortcut.goal}" chalega. `
          + 'Sahi hai? "Haan" bolo tabhi chalaungi, "nahi" bolo to kuch nahi chalega. '
          + 'Shortcut ke andar khatarnak kadam ho to wahan phir alag pakki haan maangegi.',
        question,
      )
      return
    }
    // Pehle brain (consent ho to), wahi asal action chalata hai. Rules
    // sirf labelled fallback me; brain ke chune general/shopping raaste par
    // neeche wala body hi execution hai — double-execute kabhi nahi.
    const brainTurn = await beginBrainTurn(question)
    if (brainTurn.handled) return
    // Rules fallback par bhi Reminder/bill aur Unique phrase pehchano
    // ("kal subah 9 baje doctor ki yaad dila dena", "reviews nakli hain
    // kya"). Reminder pehle, warna "doctor ki yaad" health flow me
    // chali jayegi. Emergency beginBrainTurn me sabse pehle ja chuki
    // hai, yahan tak aati hi nahi.
    if (brainTurn.rulesFallback) {
      const reminderBillIntent = reminderBillIntentFromText(question)
      if (reminderBillIntent) {
        const section: ReminderBillSection =
          reminderBillIntent.kind === 'bill_query' || reminderBillIntent.kind === 'add_bill'
            || (reminderBillIntent.kind === 'open' && reminderBillIntent.section === 'bill')
            ? 'bill' : 'reminder'
        await handleReminderBillTurn(question, 'rules', section, null)
        return
      }
      const travelSection = travelIntentFromText(question)
      if (travelSection) {
        await handleTravelTurn(question, 'rules', travelSection, null)
        return
      }
      const uniqueSection = uniqueIntentFromText(question)
      if (uniqueSection) { openUniquePanel(uniqueSection, question, 'rules'); return }
    }
    if (brainTurn.rulesFallback && await handleSkillTurn(question)) return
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
    setAgentEvents([{ id: crypto.randomUUID(), type: 'agent_started', message: 'Aapki baat samajh rahi hoon', timestamp: Date.now() }])
    const reviewRating = requestedReviewRating(question)
    if (reviewRating === null && !social) setAnalysis(null)
    if (!social) setNavigationRun(null)
    setAnalysisError('')
    setParsedIntent(undefined)
    appendTurn('user', question)
    recordLedger([ledgerEntry('heard', social ? 'general' : 'shopping', `Aapne kaha: "${question}"`)])
    if (/^(?:(?:open|show) (?:shopping )?option [1-9]\d?|option [1-9]\d? kholo)[.!?।]*$/i.test(question.trim())) {
      const current = runtimeConversation.current
      if (!analysisConsent || !current?.market_result?.discovery) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Option kholne ke liye pehle taaza shopping options chahiye — abhi kuch khola nahi.')]); appendTurn('assistant', 'Pehle shopping options ki fresh search karte hain.'); setAgentRunState('idle'); return }
      try {
        const latest = await apiClient.getAiConversation(current.conversation_id)
        if (generation !== analysisGeneration.current) return
        if (latest.version !== current.version) { runtimeConversation.current = latest; setShoppingJourney(latest); recordLedger([ledgerEntry('needs_input', 'shopping', 'Options badal gaye hain — purana option nahi khola, number phir batana hoga.')]); appendTurn('assistant', 'Options badal gaye hain. Screen dekh kar option number phir batao.'); setAgentRunState('idle'); return }
        const url = shoppingOptionUrl(question, current.market_result)
        if (!url) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Woh option ab uplabdh ya taaza nahi hai — kuch khola nahi.')]); appendTurn('assistant', 'Woh option available ya fresh nahi hai. Fresh search karte hain.'); setAgentRunState('idle'); return }
        marketDialogue.current = false
        confirmedBudget.current = current.market_result.max_total || undefined
        confirmedSpecs.current = { ...current.market_result.discovery!.preferences }
        recordLedger([ledgerEntry('doing', 'shopping', 'Chuna hua option khol rahi hoon.')])
        const opened = await runNavigation([{ kind: 'navigate', url }], generation)
        recordLedger([ledgerEntry(opened ? 'verified' : 'failed', 'shopping',
          opened ? 'Chuna hua option khul gaya, screen par check kar liya.' : 'Chuna hua option khulna pakka nahi hua — screen dekh lo.')])
      } catch { if (generation === analysisGeneration.current) { recordLedger([ledgerEntry('failed', 'shopping', 'Option ki jaanch nahi ho payi — koi page nahi khola.')]); appendTurn('assistant', 'Option verify nahi ho saka. Koi page nahi khola.'); setAgentRunState('failed') } }
      return
    }
    if (reviewRating !== null) {
      if (!analysisConsent) { recordLedger([ledgerEntry('needs_input', 'shopping', 'Reviews chhantne ke liye shopping jaanch ki izaazat band hai — kuch padha nahi gaya.')]); appendTurn('assistant', 'Reviews padhne/chhantne ke liye pehle "Shopping analysis ki izaazat" on karo. Abhi kuch padha nahi gaya hai.'); setAgentRunState('idle'); return }
      try {
        const native = window.electronAPI
        if (!native) throw new Error('Reviews chhantne ke liye desktop app ya extension chahiye.')
        const before = await native.getNavigationContext()
        if (generation !== analysisGeneration.current) return
        if (!isSupportedProductAddress(before.url)) throw new Error('Pehle product wala page kholo aur reviews load hone do, phir chhantungi.')
        const source = new URL(before.url)
        recordEvent('action_started', reviewRating ? `Sirf ${reviewRating} star wale reviews dikhao` : 'Reviews chhantna hatao')
        recordLedger([ledgerEntry('doing', 'shopping', reviewRating ? `Sirf ${reviewRating} star wale reviews chhant rahi hoon.` : 'Reviews chhantna hata rahi hoon.')])
        setAgentRunState('executing')
        const result = await native.showAnalysisEvidence({ skill: 'filter_reviews', rating: reviewRating, document_id: before.target.document_id, source_url: source.origin + source.pathname, expected_text: '' })
        if (generation !== analysisGeneration.current) return
        const message = result.message || result.error || 'Reviews chhantna pakka nahi ho paya — screen dekh lo.'
        recordEvent(result.success ? 'action_completed' : 'action_failed', message)
        recordLedger([ledgerEntry(result.success ? 'verified' : 'failed', 'shopping', message)])
        appendTurn('assistant', message)
        setAgentRunState(result.success ? 'completed' : 'failed')
      } catch (error) {
        if (generation !== analysisGeneration.current) return
        const message = error instanceof Error ? error.message : 'Reviews chhantna abhi uplabdh nahi hai.'
        recordEvent('action_failed', message)
        recordLedger([ledgerEntry('failed', 'shopping', message)])
        appendTurn('assistant', message); setAgentRunState('failed')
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
      if (feedback.commands) {
        recordLedger([ledgerEntry('doing', 'navigation', 'Aapke kahe hisaab se browser me badlav kar rahi hoon.')])
        const ok = await runNavigation(feedback.commands, generation)
        recordLedger([ledgerEntry(ok ? 'verified' : 'failed', 'navigation',
          ok ? 'Browser wala badlav ho gaya, screen par check kar liya.' : 'Browser wala badlav pakka nahi hua — screen dekh lo.')])
      } else { browserDialogue.current = { ...browserDialogue.current, prompt: feedback.prompt }; recordLedger([ledgerEntry('needs_input', 'shopping', feedback.reply || 'Aage kya badalna hai, ye poochh rahi hoon.')]); appendTurn('assistant', feedback.reply || 'Aage kya badalna hai?'); setAgentRunState('completed') }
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
    if (localSteps) {
      pendingSearch.current = undefined
      recordLedger([ledgerEntry('doing', 'navigation', 'Browser me aapka kaha kaam kar rahi hoon.')])
      const ok = await runNavigation(localSteps, generation)
      recordLedger([ledgerEntry(ok ? 'verified' : 'failed', 'navigation',
        ok ? 'Browser wala kaam ho gaya, screen par check kar liya.' : 'Browser wala kaam pakka nahi hua — screen dekh lo.')])
      return
    }
    const compound = /\b(then|phir|aur phir)\b|;|और फिर/i.test(question)
    const navigationGoal = !forceRuntime && (compound || /\b(open|navigate|search|kholo|dhoondo|dikhao|dikhado|take me|browser)\b/i.test(question) && (/\b(amazon|flipkart|google)\b/i.test(question) || plan.analyze))
    if (navigationGoal && /\b(do not|dont|don't|mat|nahi|buy|checkout|pay|payment|delete|login|purchase|add to cart)\b|नहीं|मत/i.test(question)) {
      recordLedger([ledgerEntry('needs_input', 'navigation', 'Mana kiya kaam ya checkout/payment/login/cart wala kaam hai — browser me kuch nahi kiya.')])
      appendTurn('assistant', 'Browser me kuch nahi kiya. Mana kiya kaam, checkout, payment, login aur cart badalna — ye sab browser chalane ki izaazat nahi hai.')
      setAgentRunState('idle')
      return
    }
    if (navigationGoal) {
      if (!analysisConsent) { recordLedger([ledgerEntry('needs_input', 'navigation', 'Browser ka plan banane ke liye jaanch ki izaazat band hai — plan nahi banaya.')]); appendTurn('assistant', 'Browser ka plan banane ke liye pehle “Data, privacy aur meri yaadein” me analysis ki izaazat do. Seedhe chhote browser command bina iske bhi chalte hain.'); setAgentRunState('idle'); return }
      try {
        const context = await window.electronAPI?.getNavigationContext()
        if (generation !== analysisGeneration.current) return
        const host = context ? new URL(context.url).hostname : ''
        const site = /(^|\.)amazon\.in$/.test(host) ? 'amazon' : /(^|\.)flipkart\.com$/.test(host) ? 'flipkart' : /(^|\.)google\.com$/.test(host) ? 'google' : null
        const proposed = await apiClient.planBrowserNavigation(question, tabs.map((tab) => tab.id), site)
        if (generation !== analysisGeneration.current) return
        if (proposed.inference_fallback) appendTurn('assistant', proposed.inference_fallback === 'cloud' ? 'Browser plan ke liye cloud wala dusra raasta use hua hai.' : 'Browser plan wala model nahi mila; sirf saaf rules wala plan chalega.')
        if (proposed.status === 'ready') {
          const commands: BrowserCommand[] = proposed.steps.map((step) => {
            if (step.kind === 'navigate' && step.url) return { kind: 'navigate', url: step.url }
            if (step.kind === 'switch' && step.tab_id) return { kind: 'switch', tabId: step.tab_id }
            if (step.kind === 'open_result' && step.index) return { kind: 'open_result', index: step.index }
            if (['back', 'forward', 'reload', 'scroll_down', 'scroll_up'].includes(step.kind)) return { kind: step.kind } as BrowserCommand
            throw new Error('Browser plan me aisa step aaya jo main nahi kar sakti. Kuch chalaya nahi gaya.')
          })
          pendingSearch.current = undefined
          recordLedger([ledgerEntry('doing', 'navigation', 'Browser ka plan chala rahi hoon — har kadam screen par dikhega.')])
          const ok = await runNavigation(commands, generation)
          recordLedger([ledgerEntry(ok ? 'verified' : 'failed', 'navigation',
            ok ? 'Browser ka plan poora ho gaya, screen par check kar liya.' : 'Browser ka plan poora nahi ho paya — screen dekh lo.')])
          return
        }
        if (proposed.status === 'needs_input') { recordLedger([ledgerEntry('needs_input', 'navigation', 'Browser me kya karna hai ye saaf nahi hai — kuch chalaya nahi, sawaal poochh rahi hoon.')]); appendTurn('assistant', 'Website aur browser me kya-kya karna hai, saaf batao. Abhi kuch chalaya nahi gaya hai. Checkout, payment, login aur cart wala kaam band hai.'); setAgentRunState('idle'); return }
      } catch (error) { if (generation === analysisGeneration.current) { const message = error instanceof Error ? error.message : 'Browser ka plan abhi nahi ban paya.'; recordLedger([ledgerEntry('failed', 'navigation', message)]); appendTurn('assistant', message); setAgentRunState('failed') }; return }
    }
    if (!plan.analyze) {
      recordLedger([ledgerEntry(social ? 'verified' : 'needs_input', social ? 'general' : 'navigation',
        plan.reply || 'Browser me kya karna hai, ye saaf poochh rahi hoon.')])
      appendTurn('assistant', plan.reply || 'Browser me kya karna hai, thoda saaf batao.')
      setAgentRunState('completed')
      return
    }
    let requestedBackend = false
    let localCapture: AnalysisProduct | null = null
    try {
      if (!analysisConsent) {
        recordLedger([ledgerEntry('needs_input', 'shopping', 'Shopping jaanch ki izaazat band hai — sawaal ya product ki detail server ko nahi bheji.')])
        appendTurn('assistant', 'Sawaal ya product ki detail server bhejne se pehle “Data, privacy aur meri yaadein” padhkar analysis ki izaazat do. Browser ke chhote command bina is izaazat ke bhi chalte hain.')
        recordEvent('agent_completed', 'Analysis ki izaazat ka intezaar hai')
        setAgentRunState('idle')
        return
      }
      if (!window.electronAPI) throw new Error('Product page padhne ke liye Vaani ko desktop app ya extension me kholo.')
      const captured = forceRuntime ? { success: false, snapshot: undefined } : await window.electronAPI.extractPageSnapshot(target.id)
      if (generation !== analysisGeneration.current || activeContext.current.id !== target.id || activeContext.current.url !== target.url) return
      if (!captured.success || !captured.snapshot) {
        if (!forceRuntime && isSupportedProductAddress(target.url)) throw new Error('Ye product page padha nahi gaya. Page dobara load karke try karo, ya “Page padhne me dikkat hai to batao” wala hissa kholo. Product ka koi jawab banaya nahi gaya hai.')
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
        recordLedger([ledgerEntry('doing', 'shopping', 'Shopping wali baat server ko bhej rahi hoon — jawab aane par yahin likhungi.')])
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
        recordLedger([ledgerEntry(
          reply.status === 'needs_input' ? 'needs_input' : reply.status === 'error' ? 'failed' : reply.work_ids.length ? 'doing' : 'verified',
          'shopping', reply.speech_text || reply.message)])
        setBackendStatus('connected')
        const pendingWork = reply.status === 'paused' || reply.work_ids.length > 0
        recordEvent(pendingWork ? 'agent_paused' : 'agent_completed', pendingWork ? 'Browser ka kaam pakka hone ka intezaar hai' : 'Jawab taiyaar hai')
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
      recordLedger([ledgerEntry(result.status === 'needs_input' ? 'needs_input' : 'verified', 'shopping',
        result.status === 'needs_input' ? (result.follow_up || result.answer) : 'Product page ke saboot par jawab taiyaar hai.')])
      appendTurn('assistant', [result.answer, result.follow_up].filter(Boolean).join(' '))
      if (result.status !== 'needs_input') { confirmedSpecs.current = requirements; confirmedBudget.current = candidateBudget }
      recordEvent('agent_completed', 'Product ke saboot par jawab taiyaar hai')
      setParsedIntent('Product ke saboot ki jaanch')
      setBackendStatus('connected')
      setAgentRunState('completed')
    } catch (error) {
      if (generation !== analysisGeneration.current) return
      if (error instanceof NetworkError && localCapture) setAnalysis(rawCaptureFallback(localCapture))
      const message = error instanceof Error ? error.message : 'Shopping ki jaanch abhi nahi ho payi. Dobara try karo.'
      recordLedger([ledgerEntry('failed', 'shopping', message)])
      setAnalysisError(message)
      appendTurn('assistant', message)
      recordEvent('action_failed', 'Kaam poora nahi ho paya')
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
        if (!state.tabs.some((tab) => tab.id === state.activeTabId)) throw new Error('Browser ka koi tab khula nahi hai')
        setTabs(state.tabs)
        setActiveTabId(state.activeTabId)
      }).catch(() => { if (!disposed) setAnalysisError('Browser ke tab wapas nahi khul paye. Vaani ko browser chalane ko kehne se pehle app dobara kholo.') })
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
      const newTab: BrowserTab = { id: tabId, title: 'Naya tab', url, isActive: true }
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
      } catch { if (!disposed) setAnalysisError('Browser ke tab taaza nahi ho paye. Kaam ruka hua hai; saamne wala tab dekh lo.') }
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
    const newTab: BrowserTab = { id: tabId, title: 'Naya tab', url: 'https://www.google.com', isActive: true }
    setTabs((previous) => [...previous.map((tab) => ({ ...tab, isActive: false })), newTab])
    setActiveTabId(tabId)
    setSearchQuery('')
    window.electronAPI?.createTab(tabId, newTab.url)
  }

  const handleNavigate = (url: string, viaVaani = false) => {
    // Vaani ke kholne par band list lagu hai; aap khud address
    // likhein to wo aapka apna navigation hai, Vaani nahi rokegi.
    if (viaVaani) {
      const block = siteBlock(url)
      if (block) {
        recordLedger([ledgerEntry('failed', 'navigation', block.reason)])
        appendTurn('assistant', block.reason)
        return
      }
    }
    handleStopShopping()
    setAnalysis(null)
    if (window.electronAPI) {
      window.electronAPI.navigate(url, activeTabId)
      return
    }
    // Web preview me asal page khulta hi nahi — nakli title/loading
    // nahi dikhega, sach likha rahega.
    setTabs((previous) => previous.map((tab) => tab.id === activeTabId
      ? { ...tab, url, title: 'Web preview — page nahi khula', isLoading: false } : tab))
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

  const orbRunState = gatedAvatarState(agentRunState, ledger, navigationRun?.status === 'completed')
  useEffect(() => {
    window.electronAPI?.updateOrbOverlayState(orbRunState, isSaarthiPanelOpen)
  }, [orbRunState, isSaarthiPanelOpen])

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
    setUniqueSection(null); setUniqueCapturedReviews([])
    setReminderBillSection(null); pendingReminderBill.current = null
    pendingTravel.current = null; pendingParity.current = null
    setBuyerGuideSeed(null)
    pendingPoller.current?.stop()
    brainSeq.current += 1; brainRouteRef.current = null; setBrainRoute(null)
    lastRouteRef.current = 'general'
    workflowRef.current = null; setWorkflow(null); setWorkflowError('')
    setLedger([]); setEmailSkill(null); emailSkillRef.current = null
    emailFlow.reset(); bookingFlow.reset(); setIntegrationBusyBoth(false)
    setReviewCard(null); setEmailCard(null); setHealthCard(null)
    setHealthSkill(null); healthSkillRef.current = null
    refinementRef.current = emptyRefinement(); setRefinement(emptyRefinement())
    activeSkill.current = null; skillNeedsInput.current = false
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
    // Izaazat ON karne par baat-cheet/hisaab chupke saaf nahi hoga.
    // Band karne par yahan ki baat-cheet/hisaab saaf hota hai aur
    // ye baat screen par saaf likhi jati hai.
    if (!allowed) handleClearExecution()
    setAnalysisConsent(allowed)
    setPrivacyStatus(allowed
      ? 'Is baar ke liye jaanch ki izaazat mil gayi. Yahan ki baat-cheet aur hisaab waisa hi rakha hai, kuch saaf nahi kiya. Yahi se band bhi kar sakte hain.'
      : 'Jaanch band kar di, aur yahan ki baat-cheet/hisaab saaf kar diya. Server par pehle se rakha data sirf “Rakhi hui saari jaankari mitao” se mit-ta hai.')
  }
  const handleCheckUsage = async () => {
    if (!analysisConsent) { setPrivacyStatus('Server se judne se pehle jaanch ki izaazat do.'); return }
    const generation = analysisGeneration.current
    try {
      const usage = await apiClient.getOwnUsage()
      if (generation !== analysisGeneration.current) return
      setPrivacyStatus(`Aaj AI se ${usage.ai_requests}/${usage.ai_limit} baar baat hui; ${usage.ai_remaining} baaki hai. Gin-ti ${new Date(usage.resets_at).toLocaleString()} par nayi hogi. Jawab dene wala: ${usage.processing_provider}${usage.cloud_fallback_enabled ? ' (cloud wala dusra raasta bhi set hai)' : ''}. Ye gin-ti sirf maani gayi baaton ki hai, asal kharch ki nahi.`)
    } catch (error) { if (generation === analysisGeneration.current) setPrivacyStatus(error instanceof Error ? error.message : 'AI kitna use hua, ye abhi nahi mil paya.') }
  }
  const handleEraseStoredData = async () => {
    handleClearExecution()
    setAnalysisConsent(false)
    setPrivacyStatus('Rakhi hui saari jaankari mita rahi hoon…')
    try {
      await apiClient.eraseShoppingData()
      setPrivacyStatus('Ho gaya — shopping baat-cheet, capture, daam ki jaankari, alert, review summary, yaadein, feedback, reminder, bill, yatra plan, email draft, doctor request, form/study aur izaazat ka record abhi wale database se mit gaya. Pehchan/sign-in aur roz ka use-count bacha hai. Backup aur bahar ke model ka record alag samay tak reh sakta hai.')
    } catch (error) { setPrivacyStatus(error instanceof Error ? error.message : 'Mitana nahi ho paya. Rakha data abhi bhi ho sakta hai — dobara try karo.') }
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
        message: 'Test ke liye nakli dikkat dikhayi gayi hai (asal kaam nahi ruka)',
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
      onCloudFallbackConsent={(allowed) => { handleStopShopping(runtimeBusy.current); apiClient.setCloudFallbackConsent(allowed); setCloudFallbackConsent(allowed); setPrivacyStatus(allowed ? 'Cloud AI dusre raaste ki izaazat mil gayi — server par set ho tabhi use hoga. Inworld awaaz isse alag hai.' : 'Cloud AI dusra raasta band kar diya. Pehle jo bhej diya gaya, wo wapas nahi aa sakta.') }}
      onAnalysisConsent={handleAnalysisConsent}
      onEraseStoredData={handleEraseStoredData}
      onCheckUsage={handleCheckUsage}
      privacyStatus={privacyStatus}
      privacySettings={(
        <Suspense fallback={<p className="text-xs text-neutral-400">Privacy wala hissa khul raha hai…</p>}>
        <PrivacyMemorySettings
          consentEvents={consentEvents}
          consentHasMore={consentHasMore}
          consentTotal={consentTotal}
          memories={memories}
          memoryConsent={memoryConsent}
          healthBrainInfo={healthInfo ? {
            provider: healthInfo.brain?.provider ?? healthInfo.ai_provider,
            model: healthInfo.brain?.model ?? null,
            demo_mode: healthInfo.brain?.demo_mode ?? false,
            mock_mode: isMockBrain(healthInfo),
            memory_enabled: memoryConsent?.memory_enabled ?? null,
            workflow_status: workflow?.status ?? null,
            status: healthInfo.status,
          } : null}
          integrationsStatus={healthInfo?.integrations ?? null}
          brainRoute={brainRoute}
          workflow={workflow}
          demoMode={healthInfo ? isMockBrain(healthInfo) : undefined}
          accountDeletionResult={accountDeletionResult}
          error={privacyError}
          exportBusy={privacyBusy.export}
          consentBusy={privacyBusy.consent}
          memoryBusy={privacyBusy.memory}
          deleteBusy={privacyBusy.delete}
          onExport={handleExportOwnData}
          onLoadMoreConsent={handleLoadMoreConsent}
          onMemoryConsentChange={handleMemoryConsentChange}
          onUpdateMemory={handleUpdateMemory}
          onDeleteMemory={handleDeleteMemory}
          onDeleteAllMemories={handleDeleteAllMemories}
          onDeleteAccount={handleDeleteAccount}
        />
        </Suspense>
      )}
      uniquePanel={(
        <Suspense fallback={<p className="text-xs text-neutral-400">Khaas madad wala hissa khul raha hai…</p>}>
        <UniqueSaarthiPanel
          openSection={uniqueSection}
          openNonce={uniqueNonce}
          capturedReviews={uniqueCapturedReviews}
          analysisConsent={analysisConsent}
          pageFormHost={pageFormHost}
          onLedger={(phase, message) => recordLedger([ledgerEntry(phase, 'unique', message)])}
        />
        </Suspense>
      )}
      travelPanel={(
        <Suspense fallback={<p className="text-xs text-neutral-400">Yatra wala hissa khul raha hai…</p>}>
        <TravelPanel
          openNonce={travelNonce}
          seed={travelSeed}
          refreshNonce={travelRefresh}
          analysisConsent={analysisConsent}
          captureHost={travelCaptureHost}
          onOpenOption={(url) => handleNavigate(url, true)}
          onPlanCreated={() => { pendingTravel.current = null }}
          onLedger={(phase, message) => recordLedger([
            ledgerEntry(phase, 'travel', message),
          ])}
        />
        </Suspense>
      )}
      reminderBillPanel={(
        <Suspense fallback={<p className="text-xs text-neutral-400">Reminder/bill wala hissa khul raha hai…</p>}>
        <ReminderBillPanel
          openSection={reminderBillSection}
          openNonce={reminderBillNonce}
          refreshNonce={reminderBillRefresh}
          analysisConsent={analysisConsent}
          onLedger={(phase, skill, message) => recordLedger([ledgerEntry(phase, skill, message)])}
        />
        </Suspense>
      )}
      diagnosticReport={buildReadDiagnostic(currentUrl, analysisError ? 'read_failed' : 'check_page')}
      conversation={conversation}
      ledger={ledger}
      onShortcutLedger={(phase, message) => recordLedger([ledgerEntry(phase, 'shortcut', message)])}
      onLedger={(phase, skill, message) => recordLedger([ledgerEntry(phase, skill, message)])}
      onShortcutsChanged={(rows) => { shortcutsRef.current = rows }}
      shortcutScheduleRefresh={shortcutScheduleRefresh}
      buyerGuideSeed={buyerGuideSeed}
      onSiteRulesChanged={(rules) => { siteRulesRef.current = rules }}
      refinementChips={refinementChips(refinement)}
      emailDraft={(() => { const draft = emailCard?.draft || emailSkill?.draft || null; return draft && `${draft.recipient}|${draft.subject}|${draft.body}` !== dismissedEmailKey ? draft : null })()}
      emailStage={emailSkill?.stage || emailCard?.stage}
      emailStatus={emailCard?.status || null}
      healthStatus={healthCard?.status || null}
      integrationBusy={integrationBusy}
      healthChips={healthSkill ? healthChips(healthSkill) : []}
      healthSummary={(() => { const summary = healthCard?.summary || (healthSkill && (healthSkill.stage === 'summary' || healthSkill.stage === 'awaiting_booking_confirmation') ? buildHealthSummary(healthSkill) : null); return summary && summary !== dismissedHealthKey ? summary : null })()}
      healthStage={healthSkill?.stage || healthCard?.stage}
      reviewCard={reviewCard}
      brainRoute={brainRoute}
      workflow={workflow}
      workflowBusy={workflowBusy}
      workflowError={workflowError}
      onStartWorkflow={() => void handleStartWorkflow()}
      onConfirmWorkflowStep={(stepId, approved) => void handleConfirmWorkflowStep(stepId, approved)}
      onCancelWorkflow={() => void handleCancelWorkflow()}
      onSubmitFeedback={handleSubmitFeedback}
      onSearchKnowledge={handleSearchKnowledge}
      onListFeedback={handleListFeedback}
      onDismissReviewCard={() => setReviewCard(null)}
      onDismissEmailDraft={() => { const draft = emailCard?.draft || emailSkill?.draft; if (draft) setDismissedEmailKey(`${draft.recipient}|${draft.subject}|${draft.body}`); setEmailCard(null) }}
      onDismissHealthSummary={() => { const summary = healthCard?.summary || (healthSkill ? buildHealthSummary(healthSkill) : ''); if (summary) setDismissedHealthKey(summary); setHealthCard(null) }}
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
          needsInput: skillNeedsInput.current || !!after && after.version !== before && after.status === 'needs_input',
          progressKey: JSON.stringify({ draft: after?.market_draft ?? null, email: emailSkillRef.current?.stage, health: healthSkillRef.current?.stage, reminderBill: pendingReminderBill.current?.stage, travel: pendingTravel.current ? 'confirm' : null, parity: pendingParity.current?.action ?? null, buyerGuide: buyerGuideSeed?.nonce ?? null, chips: refinementChips(refinementRef.current) }) }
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
      orbRunState={orbRunState}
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
