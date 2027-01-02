import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import {
  Activity,
  CheckCircle2,
  Compass,
  Loader2,
  Mic,
  XCircle,
  AlertTriangle,
} from 'lucide-react'
import { ExecutionTimeline } from './ExecutionTimeline'
import { SaarthiHeader } from './SaarthiHeader'
import { SaarthiAvatar } from './SaarthiAvatar'
import { VoiceConversation, createLocalVoiceIO, describeVoiceStatus, type VoiceState, type VoiceStatusInfo } from '../../services/voiceConversation'
import { apiClient } from '../../services/apiClient'
import { safeConversationUrl, describeBrowserCommand } from '../../utils/browserConversation'
import type { AgentEvent, AgentRunState } from '../../types/agentEvents'
import type { BackendConnectionStatus, ShoppingPanelIntegration } from '../../types/assistant'
import { getCurrentAction, getExecutionSteps } from '../../utils/agentExecution'
import { SKILL_REGISTRY, HEALTH_DISCLAIMER } from '../../skills/saarthiSkills.ts'
import { WorkflowPanel } from './WorkflowPanel'
import { statusLabel } from '../../utils/statusLabels'
const FeedbackKnowledgePanel = lazy(() => import('./FeedbackKnowledgePanel')
  .then((m) => ({ default: m.FeedbackKnowledgePanel })))
const BuyerGuidePanel = lazy(() => import('./BuyerGuidePanel')
  .then((m) => ({ default: m.BuyerGuidePanel })))
const GroceryListPanel = lazy(() => import('./GroceryListPanel')
  .then((m) => ({ default: m.GroceryListPanel })))
import { WAKE_WORD_NOTE, detectWakeWord, wakeRestartDecision } from '../../utils/wakeWord.ts'
const SitePermissionsPanel = lazy(() => import('./SitePermissionsPanel')
  .then((m) => ({ default: m.SitePermissionsPanel })))
const ShortcutSchedulePanel = lazy(() => import('./ShortcutSchedulePanel')
  .then((m) => ({ default: m.ShortcutSchedulePanel })))
import { WhiteBoxLedger } from './WhiteBoxLedger'
import { NotificationsPanel } from './NotificationsPanel'
import { BackendUrlSettings } from './BackendUrlSettings'
import { maskSecrets } from '../../utils/secretMask.ts'
import { freshStepEvidence, gatedAvatarState, headerDisplayState } from '../../utils/whiteBox.ts'
import {
  GENERIC_GREETING, MEMORY_CONSENT_QUESTION, MEMORY_GREETING_OFF_NOTE,
  greetingBasedOnLabel,
  normalizeMemoryGreeting, type MemoryGreeting,
} from '../../utils/memoryGreeting.ts'

interface SaarthiPanelProps extends ShoppingPanelIntegration {
  events: AgentEvent[]
  runState: AgentRunState
  backendStatus?: BackendConnectionStatus
  onSimulateFailure?: () => void
  onClearExecution: () => void
  onTogglePanel: () => void
  onClosePanel?: () => void
  activeTabTitle: string
  userRequest?: string
  parsedIntent?: string
}

export const SaarthiPanel: React.FC<SaarthiPanelProps> = ({
  events,
  runState,
  backendStatus = 'pending',
  onSimulateFailure,
  onClearExecution,
  onTogglePanel,
  onClosePanel,
  activeTabTitle,
  userRequest,
  parsedIntent,
  navigationRun, onPauseNavigation, onResumeNavigation,
  analysisConsent = false, cloudFallbackConsent = false, onCloudFallbackConsent, onAnalysisConsent, onEraseStoredData, onCheckUsage, privacyStatus, privacySettings, uniquePanel, reminderBillPanel, travelPanel, diagnosticReport,
  conversation = [], ledger = [], onShortcutLedger, refinementChips = [], emailDraft, emailStage, emailStatus, healthStatus, integrationBusy = false, healthChips = [], healthSummary, healthStage, reviewCard, onDismissReviewCard, onDismissEmailDraft, onDismissHealthSummary, runtimeReply, onVoiceListening, analysis, analysisError, onAskShopping, onRestoreShopping, onContinueShopping, onVoiceTurn, onStopShopping, onInterruptShopping,
  brainRoute, workflow, workflowBusy, workflowError, onStartWorkflow, onConfirmWorkflowStep, onCancelWorkflow,
  onSubmitFeedback, onSearchKnowledge, onListFeedback, onLedger, onShortcutsChanged, onSiteRulesChanged,
  shortcutScheduleRefresh = 0, buyerGuideSeed = null,
}) => {
  const [heard, setHeard] = useState('')
  const [typedText, setTypedText] = useState('')
  const [voiceStatus, setVoiceStatus] = useState('')
  const [speechConsent, setSpeechConsent] = useState(false)
  const [wakeWordOn, setWakeWordOn] = useState(false)
  const [wakeStatus, setWakeStatus] = useState('')
  // Cursor checkbox asal haalat dikhaye: pehle native se poochho,
  // web preview me uplabdh hi nahi to band + wajah saaf.
  const cursorAvailable = typeof window !== 'undefined' && !!window.electronAPI?.setAgentCursorEnabled
  const [cursorOn, setCursorOn] = useState<boolean | null>(null)
  const [cursorNote, setCursorNote] = useState('')
  useEffect(() => {
    if (!cursorAvailable) return
    let live = true
    window.electronAPI?.getAgentCursorEnabled?.().then(
      (enabled) => { if (live) setCursorOn(enabled) },
      () => { if (live) { setCursorOn(null); setCursorNote('Cursor ki asal haalat nahi mili.') } },
    )
    return () => { live = false }
  }, [cursorAvailable])
  const [confirmErase, setConfirmErase] = useState(false)
  const [erasing, setErasing] = useState(false)
  const [showDiagnostic, setShowDiagnostic] = useState(false)
  const [processingNotice, setProcessingNotice] = useState('')
  const [memoryGreeting, setMemoryGreeting] = useState<MemoryGreeting | null>(null)
  const [memoryConsentBusy, setMemoryConsentBusy] = useState(false)
  const [memoryConsentError, setMemoryConsentError] = useState('')
  const [voiceInfo, setVoiceInfo] = useState<VoiceStatusInfo | null>(null)
  const [voiceInfoLoading, setVoiceInfoLoading] = useState(true)
  const [correction, setCorrection] = useState({ pending: '', text: '' })
  const [speakerTesting, setSpeakerTesting] = useState(false)
  const [speakerAudible, setSpeakerAudible] = useState(false)
  const speakerProbe = useRef<{ cancel: () => void; dispose: () => void } | null>(null)
  const [voiceSession, setVoiceSession] = useState<VoiceState>({ enabled: false, phase: 'idle', transcript: '', message: 'Bolke baat abhi band hai.' })
  const voiceHandlers = useRef({ speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening })
  useEffect(() => { voiceHandlers.current = { speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening } }, [speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening])
  const mounted = useRef(true)
  const buyerGuideRef = useRef<HTMLDivElement | null>(null)
  // Brain se buyer guide khule to panel sirf bhara na rahe, saamne
  // bhi aaye — nonce badla matlab naya seed aaya hai.
  useEffect(() => {
    if (!buyerGuideSeed?.nonce) return
    buyerGuideRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
  }, [buyerGuideSeed?.nonce])
  const listening = useRef(false)
  const voice = useRef<VoiceConversation | null>(null)
  const stopRecognition = useCallback(() => { voice.current?.stop(false) }, [])
  const steps = useMemo(() => getExecutionSteps(events), [events])
  const currentAction = useMemo(() => getCurrentAction(events), [events])

  // Header/footer ka "ho gaya" ledger ke saboot se bandha hai: sirf
  // sawaal poochha gaya ho to wahi dikhega, bina verify ho gaya nahi.
  const verifiedEvidence = navigationRun?.status === 'completed'
    || freshStepEvidence(steps, ledger)
  const displayState = headerDisplayState(runState, ledger, verifiedEvidence)
  const isExecuting = displayState === 'executing'
  const isCompleted = displayState === 'completed'
  const isFailed = displayState === 'failed'
  // Busy asal runState se hai, ledger ke purane 'doing' se nahi: grocery
  // jaisi entry ke baad 'doing' aakhri reh jaye to composer hamesha ke
  // liye band ho jata tha, kaam khatm hone ke baad bhi.
  const busy = runState === 'processing' || runState === 'executing'

  useEffect(() => {
    mounted.current = true
    voice.current = new VoiceConversation(createLocalVoiceIO(apiClient), {
      allowed: () => voiceHandlers.current.speechConsent,
      turn: async (text) => { if (!voiceHandlers.current.onVoiceTurn) throw new Error('Baat-cheet abhi uplabdh nahi hai.'); return voiceHandlers.current.onVoiceTurn(text) },
      interrupt: () => (voiceHandlers.current.onInterruptShopping || voiceHandlers.current.onStopShopping)?.(),
      changed: (state) => {
        if (state.phase === 'listening' && document.hidden && voice.current?.snapshot().enabled) {
          voice.current.stop(false)
          setVoiceStatus('Tab saamne nahi raha, isliye mic band kar diya. Wapas aakar “Baat shuru karo” dabao.')
          return
        }
        const active = state.phase === 'listening'
        if (listening.current !== active) { listening.current = active; voiceHandlers.current.onVoiceListening?.(active) }
        if (!mounted.current) return
        setVoiceSession(state); setVoiceStatus(state.message)
        if (state.transcript) setHeard(state.transcript)
      },
    })
    const hidden = () => {
      if (!document.hidden) return
      const snapshot = voice.current?.snapshot()
      if (!snapshot?.enabled) return
      // Mic khula ho to peeche sunna band (privacy), confirm card
      // bina dekhe auto-send na ho. Soch/bol rahi ho to session
      // chalta rahe — jawab screen par milega, aur mic dobara
      // khulne wala pal neeche changed me pakda jaata hai. Pehle
      // har tab-badal par poori baat aur chal raha kaam mar jaata tha.
      if (snapshot.phase === 'listening' || snapshot.phase === 'confirming') {
        voice.current?.stop(false)
        setVoiceStatus('Tab saamne nahi raha, isliye mic band kar diya. Wapas aakar “Baat shuru karo” dabao.')
      }
    }
    const contextChanged = () => {
      voice.current?.stop(false)
      speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
      setSpeakerTesting(false); setSpeakerAudible(false)
      setVoiceStatus('Tab badal gaya, isliye awaaz aur browser ka kaam ruk gaya. Shopping ki detail wahi hai. Taiyaar ho to “Baat shuru karo” dabao.')
    }
    document.addEventListener('visibilitychange', hidden)
    window.addEventListener('saarthi:browser-context-changed', contextChanged)
    return () => {
      mounted.current = false; document.removeEventListener('visibilitychange', hidden)
      window.removeEventListener('saarthi:browser-context-changed', contextChanged)
      speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
      voice.current?.stop(); window.speechSynthesis?.cancel(); window.electronAPI?.setOrbSpeaking(false)
    }
  }, [])

  // Wake word "Vaani": sirf user ke on karne par, panel khula rehne
  // par. Naam shuruaat me saaf suna tabhi voice shuru hoti hai;
  // baaki baat kahin bheji/store nahi hoti. Band karte hi rukta hai.
  const wakeLastAt = useRef(0)
  const wakeHandlers = useRef({ wakeWordOn, busy, erasing, speechConsent, onLedger })
  useEffect(() => { wakeHandlers.current = { wakeWordOn, busy, erasing, speechConsent, onLedger } }, [wakeWordOn, busy, erasing, speechConsent, onLedger])
  useEffect(() => {
    if (!wakeWordOn) { setWakeStatus(''); return }
    // Bolke-baat chalu ho to wake sunna band — do mic ek saath nahi
    // ladenge. Baat band hote hi ye effect phir chalega.
    if (voiceSession.enabled) return
    const host = window as unknown as {
      SpeechRecognition?: new () => {
        lang: string; continuous: boolean; interimResults: boolean
        onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string; confidence?: number }>> }) => void) | null
        onerror: ((event: { error?: string }) => void) | null; onend: (() => void) | null
        start: () => void; stop: () => void
      }
      webkitSpeechRecognition?: new () => never
    }
    const Engine = host.SpeechRecognition || host.webkitSpeechRecognition
    if (!Engine) {
      setWakeStatus('Is browser me wake word sunna uplabdh nahi hai. "Baat shuru karo" dabakar bolo.')
      return
    }
    let stopped = false
    let restartTimer: ReturnType<typeof setTimeout> | null = null
    const restartTimes: number[] = []
    let recognitionStartedAt = 0
    const recognition = new Engine() as InstanceType<NonNullable<typeof host.SpeechRecognition>>
    recognition.lang = 'hi-IN'
    recognition.continuous = true
    recognition.interimResults = false
    recognition.onresult = (event) => {
      // Ek event me kai result aa sakte hain; sirf aakhri dekhne se
      // beech wala "Vaani" chhoot jaata tha.
      const from = (event as { resultIndex?: number }).resultIndex ?? Math.max(0, event.results.length - 1)
      for (let i = from; i < event.results.length; i++) {
        const last = event.results[i]?.[0]
        if (last) handleWakeResult(last)
      }
    }
    const handleWakeResult = (last: { transcript: string; confidence?: number }) => {
      const decision = detectWakeWord(last.transcript, {
        confidence: last.confidence ?? null, lastWakeAt: wakeLastAt.current,
      })
      if (!decision.wake) return
      if (voice.current?.snapshot().enabled) return
      if (wakeHandlers.current.busy || wakeHandlers.current.erasing) {
        // Naam suna par kaam chal raha hai — chupchaap ignore nahi,
        // wajah screen aur hisaab dono me.
        wakeLastAt.current = Date.now()
        setWakeStatus('Vaani naam suna, par abhi ek kaam chal raha hai — wo khatm ho jaye to phir "Vaani" bolo.')
        wakeHandlers.current.onLedger?.('needs_input', 'voice',
          'Wake word: naam suna, par chal rahe kaam ki wajah se nayi baat shuru nahi ki.')
        return
      }
      wakeLastAt.current = Date.now()
      wakeHandlers.current.onLedger?.('heard', 'voice',
        decision.command ? `Wake word: "Vaani" naam suna, saath me "${decision.command}" bhi suna.` : 'Wake word: "Vaani" naam suna.')
      if (!wakeHandlers.current.speechConsent) {
        // Jagte hi izaazat apne aap on nahi hoti — naam sunna haan
        // nahi hai. Button dabana hi izaazat hai.
        setWakeStatus('Vaani naam suna, jag gayi. Par bolke-baat ki izaazat abhi band hai, isliye mic aage nahi khula. "Baat shuru karo" dabao to baat shuru hogi.')
        wakeHandlers.current.onLedger?.('needs_input', 'voice',
          'Wake word: naam suna, par bolke-baat ki izaazat band hai — izaazat apne aap on nahi ki. "Baat shuru karo" dabane par hi baat shuru hogi.')
        return
      }
      setWakeStatus(decision.command
        ? `Vaani naam suna. Baat shuru kar rahi hoon — "${decision.command}" phir se bolna, confirm ke bina kuch aage nahi jayega.`
        : 'Vaani naam suna, jag gayi. Bolo, kya karna hai?')
      startVoiceRef.current(true)
    }
    recognition.onerror = (event) => {
      if (stopped) return
      const fatal = ['not-allowed', 'service-not-allowed', 'audio-capture'].includes(event?.error || '')
      if (fatal) {
        // Mic ki izaazat hi nahi hai to dobara-dobara koshish loop
        // banegi — wake word band karke sach batao.
        stopped = true
        setWakeWordOn(false)
        setWakeStatus('Mic ki izaazat nahi mili, isliye wake word band kar diya. Izaazat dekar phir on karo, ya "Baat shuru karo" dabao.')
        wakeHandlers.current.onLedger?.('failed', 'voice',
          'Wake word: mic ki izaazat nahi mili, isliye wake word band kar diya — dobara-dobara koshish nahi ki.')
        return
      }
      setWakeStatus('Wake word sunna ruk gaya. Mic ki izaazat dekh lo, ya "Baat shuru karo" dabao.')
    }
    recognition.onend = () => {
      if (stopped || !wakeHandlers.current.wakeWordOn || voice.current?.snapshot().enabled) return
      // Chrome continuous sunna kuch der baad khud band karke
      // dobara shuru karna padta hai — ye normal hai, loop nahi.
      // Sirf tez-tez band hona ginati me aaye, warna wake word
      // kuch minute me bina wajah band ho jaata tha.
      if (Date.now() - recognitionStartedAt >= 10_000) restartTimes.length = 0
      const now = Date.now()
      while (restartTimes.length && now - restartTimes[0] > 60_000) restartTimes.shift()
      const decision = wakeRestartDecision(restartTimes.length)
      if (!decision.restart) {
        stopped = true
        setWakeWordOn(false)
        setWakeStatus(decision.reason || 'Wake word band kar diya.')
        wakeHandlers.current.onLedger?.('failed', 'voice', `Wake word: ${decision.reason || 'band kar diya.'}`)
        return
      }
      restartTimes.push(now)
      restartTimer = setTimeout(() => {
        if (!stopped && wakeHandlers.current.wakeWordOn) {
          try {
            recognitionStartedAt = Date.now()
            recognition.start()
            setWakeStatus('"Vaani" bolne par jagungi. Naam ke bina koi baat aage nahi jayegi.')
          } catch { setWakeStatus('Wake word sunna ruk gaya. Mic ki izaazat dekh lo, ya "Baat shuru karo" dabao.') }
        }
      }, decision.delayMs)
    }
    const onHidden = () => {
      if (!document.hidden || stopped) return
      stopped = true
      setWakeWordOn(false)
      setWakeStatus('Panel saamne nahi raha, isliye wake word band kar diya. Wapas aakar phir on karo.')
      wakeHandlers.current.onLedger?.('needs_input', 'voice',
        'Wake word: panel saamne nahi raha, isliye sunna band kar diya — peeche mic chalu nahi rakha.')
      try { recognition.stop() } catch { /* band hi hai */ }
    }
    document.addEventListener('visibilitychange', onHidden)
    try {
      recognitionStartedAt = Date.now()
      recognition.start()
      setWakeStatus('"Vaani" bolne par jagungi. Naam ke bina koi baat aage nahi jayegi.')
    } catch {
      setWakeStatus('Wake word shuru nahi ho paya. Mic ki izaazat dekh lo.')
    }
    return () => { stopped = true; document.removeEventListener('visibilitychange', onHidden); if (restartTimer) clearTimeout(restartTimer); try { recognition.stop() } catch { /* band hi hai */ } }
    // startVoice har render naya banta hai; ref se taaza wala chalega.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wakeWordOn, voiceSession.enabled])
  const startVoiceRef = useRef((_fromWake?: boolean) => {})

  // Awaaz ki asal haalat server se: kaun sa STT/TTS provider, taiyaar hai ya
  // nahi. Key frontend me kabhi nahi aati, sirf ye haalat dikhti hai.
  const refreshVoiceStatus = useCallback(async () => {
    try { const info = await apiClient.getLocalVoiceStatus(); if (mounted.current) setVoiceInfo(info) }
    catch { if (mounted.current) setVoiceInfo(null) }
    finally { if (mounted.current) setVoiceInfoLoading(false) }
  }, [])
  useEffect(() => {
    let live = true
    apiClient.getLocalVoiceStatus().then(
      (info) => { if (live && mounted.current) { setVoiceInfo(info); setVoiceInfoLoading(false) } },
      () => { if (live && mounted.current) { setVoiceInfo(null); setVoiceInfoLoading(false) } },
    )
    return () => { live = false }
  }, [])
  // Dusri baar pehchan wali greeting backend yaad se (consent band ho
  // to aam greeting). Account juda na ho ya jawab na mile to pehchan
  // invent nahi hoti — aam greeting hi screen/voice par chalti hai.
  const refreshMemoryGreeting = useCallback(async () => {
    try {
      const greeting = normalizeMemoryGreeting(await apiClient.getMemoryGreeting())
      if (mounted.current) setMemoryGreeting(greeting)
    } catch { if (mounted.current) setMemoryGreeting(null) }
  }, [])
  useEffect(() => {
    let live = true
    apiClient.getMemoryGreeting().then(
      (value) => { if (live && mounted.current) setMemoryGreeting(normalizeMemoryGreeting(value)) },
      () => { if (live && mounted.current) setMemoryGreeting(null) },
    )
    return () => { live = false }
  }, [analysisConsent])
  // Onboarding: izaazat kabhi poochhi hi nahi gayi ho to pehli baar
  // saaf poochho. Haan/na dono backend me darj hote hain, isliye
  // sawaal dobara nahi aata; na par kuch store nahi hota.
  const answerMemoryConsent = async (enabled: boolean) => {
    setMemoryConsentBusy(true)
    setMemoryConsentError('')
    try {
      await apiClient.setMemoryConsent({ memory_enabled: enabled, delete_existing: false })
      await refreshMemoryGreeting()
    } catch {
      // Jawab darj nahi hua to sawaal wahi rahega, jhoothi haan nahi —
      // aur wajah screen par saaf dikhegi, chupchaap fail nahi hoga.
      if (mounted.current) {
        setMemoryConsentError('Jawab server par darj nahi ho paya, isliye kuch save nahi hua. Server jud jaye to phir se Haan/Nahi dabao.')
      }
    } finally {
      if (mounted.current) setMemoryConsentBusy(false)
    }
  }
  const greetingLine = memoryGreeting?.greeting || GENERIC_GREETING
  const greetingNote = memoryGreeting
    ? memoryGreeting.recognized
      ? greetingBasedOnLabel(memoryGreeting.basedOn)
      : memoryGreeting.memoryEnabled ? null : MEMORY_GREETING_OFF_NOTE
    : null
  // Naya transcript aate hi sudhaar wala khana usi se bhar jata hai.
  if (voiceSession.phase === 'confirming' && correction.pending !== (voiceSession.pendingTranscript || '')) {
    setCorrection({ pending: voiceSession.pendingTranscript || '', text: voiceSession.pendingTranscript || '' })
  }
  const correctionText = correction.text
  const setCorrectionText = (text: string) => setCorrection((current) => ({ ...current, text }))

  const startVoice = (fromWake = false) => {
    if (busy || erasing) {
      setVoiceStatus('Abhi ek kaam chal raha hai — wo khatm ho jaye to “Baat shuru karo” dabao.')
      return
    }
    // Sirf "Baat shuru karo" dabana hi izaazat hai. Wake word se
    // jagna izaazat nahi — wahan kuch apne aap on nahi hota.
    speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
    setSpeakerTesting(false); setSpeakerAudible(false)
    setHeard('')
    if (!fromWake && !speechConsent) { voiceHandlers.current.speechConsent = true; setSpeechConsent(true) }
    if (!fromWake && !analysisConsent) onAnalysisConsent?.(true)
    setVoiceInfoLoading(true); void refreshVoiceStatus()
    voice.current?.start(greetingLine)
  }

  useEffect(() => { startVoiceRef.current = startVoice })

  const testSpeaker = () => {
    // Awaaz check sirf bolke-baat band kare, chal raha browser
    // kaam nahi — wo "Sab roko" ka kaam hai.
    voice.current?.stop(false)
    speakerProbe.current?.cancel(); speakerProbe.current?.dispose()
    const io = createLocalVoiceIO(apiClient)
    const finish = (message: string) => {
      speakerProbe.current?.dispose(); speakerProbe.current = null
      if (mounted.current) { setSpeakerTesting(false); setSpeakerAudible(false); setVoiceStatus(message) }
    }
    setSpeakerTesting(true); setVoiceStatus('Speaker ke liye local awaaz bana rahi hoon…')
    try {
      const cancel = io.speak(greetingLine,
        () => finish('Awaaz check ho gaya. "Baat shuru karo" dabao aur apni baat bolo.'),
        (message) => finish(message),
        () => { if (mounted.current) { setSpeakerAudible(true); setVoiceStatus('Vaani ki awaaz speaker par chal rahi hai…') } })
      speakerProbe.current = { cancel, dispose: () => io.dispose?.() }
    } catch (error) { io.dispose?.(); finish(error instanceof Error ? error.message : 'Awaaz check nahi ho paya.') }
  }

  const handleClose = onClosePanel || onTogglePanel

  // Type karke bhi wahi command jaata hai jo bolke jaata: voice chalu ho to
  // voice turn (jawab sunai dega), warna seedha conversation handler.
  // Email recipient jaisi cheez type karna isiliye kaam karta hai.
  const submitText = (text: string) => {
    const value = text.trim()
    if (!value) return
    if (voice.current?.snapshot().enabled) voice.current.submit(value)
    else void onAskShopping?.(value)
  }
  const submitTyped = () => {
    if (!typedText.trim() || busy || erasing) return
    submitText(typedText)
    setTypedText('')
  }

  return (
    <aside className={`${location.protocol === 'chrome-extension:' ? 'w-full min-w-0 max-w-full' : 'w-[min(370px,100vw)] lg:w-[min(400px,100vw)] max-w-[100vw]'} h-full min-h-0 bg-neutral-950 border-l border-neutral-800 flex flex-col shrink-0 select-text z-10 font-sans shadow-2xl transition-all duration-300 motion-reduce:transition-none`}>
      {/* 1. Header with dynamic status & close controls */}
      <SaarthiHeader
        runState={voiceSession.enabled && voiceSession.phase === 'thinking' ? 'processing' : displayState}
        onClearChat={() => { setHeard(''); setVoiceStatus(''); stopRecognition(); onClearExecution() }}
        onTogglePanel={handleClose}
        activeTabTitle={activeTabTitle}
      />
      {/* Beech wala hissa scroll hota hai, taaki chhoti height par
          neeche wala likhne ka khana aur footer kabhi na katein. */}
      <div className="flex-1 min-h-0 overflow-y-auto">

      <WhiteBoxLedger ledger={ledger} />

      <section aria-label="Vaani se baat-cheet" className="shrink-0 border-b border-cyan-950 bg-gradient-to-br from-slate-950 to-cyan-950/40 px-4 py-3">
        <div className="flex items-center gap-3">
          <SaarthiAvatar presentation="conversation" isPanelOpen runState={voiceSession.phase === 'listening' ? 'listening' : voiceSession.phase === 'thinking' || voiceSession.phase === 'confirming' || voiceSession.phase === 'speaking' && !voiceSession.audible ? 'processing' : gatedAvatarState(runState, ledger, verifiedEvidence)}
            speaking={!!voiceSession.audible || speakerAudible} onActivate={() => voiceSession.phase === 'confirming' ? setVoiceStatus('Pehle suni hui baat confirm karo ya “Dobara bolo” dabao.') : voiceSession.phase === 'listening' ? voice.current?.finishListening() : voiceSession.enabled ? voice.current?.interrupt() : startVoice()} />
          <div><h1 className="font-semibold text-white">Vaani, aapki dost jaisi saathi</h1>
            <p className="text-xs text-cyan-200 mt-1">{voiceSession.phase === 'listening' ? 'Sun rahi hoon…' : voiceSession.phase === 'confirming' ? 'Suni hui baat confirm karo…' : voiceSession.phase === 'speaking' ? voiceSession.audible ? 'Aapse baat kar rahi hoon…' : 'Jawab ki awaaz taiyaar kar rahi hoon…' : voiceSession.phase === 'thinking' || busy ? 'Aapki baat par kaam kar rahi hoon…' : 'Bolo, kya karna hai?'}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 mt-2">
          {!voiceSession.enabled ? <button type="button" onClick={() => startVoice()} disabled={erasing || busy || speakerTesting} className="min-h-11 rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white disabled:opacity-40">Baat shuru karo</button>
            : <>{voiceSession.phase === 'listening' && <button type="button" onClick={() => voice.current?.finishListening()} className="min-h-11 rounded-lg bg-emerald-700 px-3 py-2 text-xs text-white">Bol liya — ab bhejo</button>}
              <button type="button" onClick={() => voice.current?.interrupt()} className="min-h-11 rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white">Rok ke bolo</button>
              <button type="button" onClick={() => voice.current?.stop()} className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs">Baat band karo</button></>}
          {(voiceSession.phase === 'speaking' || speakerTesting) && <button type="button" onClick={() => {
            if (speakerTesting) { speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null; setSpeakerTesting(false); setSpeakerAudible(false); setVoiceStatus('Bolna rok diya. Mic band hai.') }
            else voice.current?.stopSpeaking()
          }} className="min-h-11 rounded-lg bg-amber-800 px-3 py-2 text-xs text-white">Bolna roko</button>}
          <button type="button" onClick={testSpeaker} disabled={speakerTesting || erasing} className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs disabled:opacity-40">{speakerTesting ? 'Awaaz check kar rahi hoon…' : 'Awaaz check karo'}</button>
          <button type="button" onClick={() => {
            voice.current?.stop(false); speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
            setSpeakerTesting(false); setSpeakerAudible(false); onStopShopping?.(); setVoiceStatus('Ruk gayi. Mic aur awaaz band hain.')
          }} className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs">Sab roko</button>
        </div>
        <label className="flex gap-2 mt-2 text-[11px] text-neutral-300"><input type="checkbox" aria-label="Wake word Vaani on karo" checked={wakeWordOn}
            onChange={(event) => setWakeWordOn(event.target.checked)} />
            "Vaani" bolne par jage (wake word). {WAKE_WORD_NOTE}</label>
          {wakeWordOn && wakeStatus && <p role="status" className="mt-1 text-[11px] text-cyan-200">{wakeStatus}</p>}
          <p role="status" className="mt-2 text-[11px] text-neutral-300">{voiceStatus || 'Bolke search karein; “yeh nahi, doosra dikhao” bolkar badal bhi sakte hain.'}</p>
        {!speechConsent && <p className="mt-1 text-[10px] text-neutral-400">"Baat shuru karo" dabane se bolke baat aur shopping analysis ki izaazat milti hai. Mic ki awaaz server par set sunne wali seva ko jati hai aur jawab ka text server par set bolne wali seva ko — kaun si seva hai, ye neeche “Awaaz ki haalat” me saaf dikha hai. Product ki jaankari analysis model ko ja sakti hai. Jo suna, wo pehle screen par dikhega; 3 second sudhaar ka mauka milega, phir baat aage jayegi. Kharid/payment alag se poochh kar hoga. "Baat band karo" se mic band ho jata hai.</p>}
        {voiceSession.enabled && voiceSession.phase !== 'confirming' && <p className="mt-1 text-[10px] text-neutral-400">Jo sunungi, pehle “Maine ye suna” karke screen par dikhaungi — 3 second sudhaar ka mauka dekar apne aap aage bhejungi. Jawab ke baad phir sunungi. “Bolna roko” se sirf awaaz band hogi; Sab roko/Baat band karo se mic aur kaam bhi rukta hai.</p>}
        {voiceSession.phase === 'confirming' && <div role="group" aria-label="Suni hui baat confirm karo" className="mt-2 rounded-xl border border-amber-800 bg-amber-950/30 p-3 text-xs text-neutral-200">
          <p className="select-text">Maine ye suna: “{voiceSession.pendingTranscript}”</p>
          <p className="mt-1 text-neutral-400">Galat suna ho to yahi sudhar do — sudhaar shuru karte hi auto-bhejna ruk jayega. Kharid/payment phir bhi alag se poochh kar hoga.</p>
          <input aria-label="Suni hui baat sudharo" value={correctionText} onFocus={() => voice.current?.holdTranscript()} onChange={(event) => { voice.current?.holdTranscript(); setCorrectionText(event.target.value) }}
            onKeyDown={(event) => { if (event.key === 'Enter') voice.current?.confirmTranscript(correctionText) }}
            className="mt-2 w-full rounded-lg border border-neutral-700 bg-neutral-900 px-2 py-2 text-xs text-white select-text" />
          <div className="mt-2 flex flex-wrap gap-2">
            <button type="button" onClick={() => voice.current?.confirmTranscript(correctionText)} className="min-h-11 rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white">Haan, sahi hai — bhejo</button>
            <button type="button" onClick={() => voice.current?.rejectTranscript()} className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs">Dobara bolo</button>
          </div>
        </div>}
        <div aria-label="Awaaz ki haalat" className="mt-2 text-[10px] text-neutral-400">
          <p className="font-semibold text-neutral-300">Awaaz ki haalat</p>
          {voiceInfoLoading && !voiceInfo
            ? <p>Awaaz ki haalat check kar rahi hoon…</p>
            : describeVoiceStatus(voiceInfo).map((line) => <p key={line}>{line}</p>)}
          <button type="button" onClick={() => { setVoiceInfoLoading(true); void refreshVoiceStatus() }} disabled={voiceInfoLoading} className="mt-1 underline text-cyan-200 disabled:opacity-40">Awaaz ki haalat phir check karo</button>
        </div>
        {voiceSession.enabled && voiceSession.phase === 'listening' && <div className="mt-2 text-[10px] text-neutral-300">
          <p>Mic: {voiceSession.microphone || 'Jud raha hai…'}</p>
          <meter className="mt-1 h-2 w-full" aria-label="Mic ki awaaz ka level" min={0} max={1} value={voiceSession.inputLevel || 0} />
          <p role="status">{voiceSession.speechStarted
            ? `Sun rahi hoon — ${voiceSession.listeningSeconds || 0}/90 second. Sochne ke liye ruko to bhi sunti rahungi; 4 second chup rahoge to baat apne aap bhej dungi.`
            : (voiceSession.listeningSeconds || 0) >= 20
              ? 'Sun rahi hoon — awaaz meter par nahi dikh rahi. Bol liya ho to “Bol liya — ab bhejo” dabao, main wahi bhej dungi.'
              : `Sun rahi hoon — bolo, bolna shuru karne ke liye ${Math.max(0, 20 - (voiceSession.listeningSeconds || 0))} second intezaar karungi.`}</p>
          <p>{(voiceSession.inputLevel || 0) > 0.05 ? 'Awaaz mil rahi hai.' : 'Bolo — awaaz aane par meter hilega.'} Baat ho jaye to “Bol liya — ab bhejo” dabao.</p>
        </div>}
        {voiceSession.debug && <div aria-label="Voice debug asal haalat" className="mt-2 rounded-xl border border-fuchsia-900 bg-fuchsia-950/30 p-3 text-[11px] text-neutral-200 select-text">
          <p className="font-semibold text-fuchsia-200">Voice debug — asal haalat {voiceSession.debug.at ? `(${voiceSession.debug.at})` : ''}</p>
          <p>Stage: {voiceSession.debug.stage || '—'}</p>
          <p>Mic ka naam: {voiceSession.debug.micName || voiceSession.microphone || 'abhi khula nahi'} · haalat: {voiceSession.debug.micState || '—'}</p>
          <p>Awaaz meter level: {voiceSession.debug.levelPercent ?? Math.round((voiceSession.inputLevel || 0) * 100)}% · sabse uncha (peak): {voiceSession.debug.peakPercent ?? 0}% · bolna pakda: {voiceSession.debug.speechDetected ? 'haan' : 'nahi'}</p>
          <meter className="mt-1 h-2 w-full" aria-label="Debug mic level" min={0} max={100} value={voiceSession.debug.levelPercent ?? Math.round((voiceSession.inputLevel || 0) * 100)} />
          <p>Recording size: {voiceSession.debug.recordingBytes ? `${Math.round(voiceSession.debug.recordingBytes / 102.4) / 10} KB (${voiceSession.debug.recordingBytes} bytes)` : '0 KB'} · samay: {voiceSession.debug.recordingSeconds ?? 0} second · format: {voiceSession.debug.format || '—'}</p>
          <p>Server jawab: {voiceSession.debug.serverReply || '—'}{voiceSession.debug.serverMs !== undefined ? ` · ${Math.round(voiceSession.debug.serverMs / 100) / 10} second me` : ''}</p>
          {voiceSession.debug.transcript ? <p>Server ne suna: “{voiceSession.debug.transcript}”{voiceSession.debug.confidence !== null && voiceSession.debug.confidence !== undefined ? ` · bharosa ${Math.round(voiceSession.debug.confidence * 100)}%` : ''}</p> : null}
          {voiceSession.debug.error ? <p role="alert" className="text-amber-200">Error exact wajah: {voiceSession.debug.error}</p> : <p>Error: koi nahi</p>}
          <button type="button" className="mt-1 underline text-cyan-200" onClick={() => {
            const d = voiceSession.debug
            const text = d ? `Vaani voice debug ${d.at || ''}\nStage: ${d.stage || '-'}\nMic: ${d.micName || '-'} (${d.micState || '-'})\nMeter: ${d.levelPercent ?? 0}% peak ${d.peakPercent ?? 0}% bolna pakda: ${d.speechDetected ? 'haan' : 'nahi'}\nRecording: ${d.recordingBytes || 0} bytes, ${d.recordingSeconds || 0}s, ${d.format || '-'}\nServer: ${d.serverReply || '-'} ${d.serverMs !== undefined ? `${d.serverMs}ms` : ''}\nSuna: ${d.transcript || '-'}\nError: ${d.error || 'koi nahi'}` : ''
            void navigator.clipboard?.writeText(text).then(() => setVoiceStatus('Debug copy ho gaya — yahi bhej do, exact wajah isme hai.'), () => setVoiceStatus('Debug copy nahi hua — upar wala debug screenshot bhej do.'))
          }}>Debug copy karo</button>
        </div>}
        <details open className="mt-3 max-h-28 overflow-y-auto text-xs text-neutral-300"><summary className="cursor-pointer">Jo bola, jo suna</summary>
          <p className="mt-2 whitespace-pre-wrap">Maine ye suna: {heard || 'Abhi sunna shuru nahi hua.'}</p>
          <p className="mt-2 whitespace-pre-wrap">Vaani: {voiceSession.reply || [...conversation].reverse().find((turn) => turn.role === 'assistant')?.text || greetingLine}</p>
        </details>
      </section>


      <section aria-label="Vaani jo samjhi, jo kar rahi hai" className="shrink-0 max-h-72 overflow-y-auto border-b border-neutral-800 bg-neutral-950 p-3 space-y-2 text-xs">
        <p className="text-neutral-200">{greetingLine}</p>
        {greetingNote && <p className="text-[10px] text-neutral-400">{greetingNote}</p>}
        {memoryGreeting && !memoryGreeting.consentAsked && (
          <div role="group" aria-label="Yaad rakhne ki izaazat" className="rounded-xl border border-cyan-900 bg-cyan-950/30 p-3 space-y-2">
            <p className="text-neutral-200">{MEMORY_CONSENT_QUESTION}</p>
            <div className="flex flex-wrap gap-2">
              <button type="button" disabled={memoryConsentBusy} className="min-h-11 rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white disabled:opacity-40"
                onClick={() => void answerMemoryConsent(true)}>
                Haan, yaad rakho
              </button>
              <button type="button" disabled={memoryConsentBusy} className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs disabled:opacity-40"
                onClick={() => void answerMemoryConsent(false)}>
                Nahi, kuch store mat karo
              </button>
            </div>
            {memoryConsentError && <p role="alert" className="text-amber-200">{memoryConsentError}</p>}
          </div>
        )}
        <button type="button" className="underline text-[10px] text-cyan-200" onClick={() => void refreshMemoryGreeting()}>Pehchan wali greeting phir check karo</button>
        <div className="flex flex-wrap gap-1.5" aria-label="Vaani kya-kya kar sakti hai">
          {SKILL_REGISTRY.flatMap((skill) => skill.examples.map((example) => (
            <button key={example} type="button" disabled={busy}
              className="rounded-full border border-cyan-900 px-2 py-1 text-[10px] text-cyan-200 disabled:opacity-40"
              onClick={() => submitText(example)}>
              {example}
            </button>
          )))}
        </div>
        {refinementChips.length > 0 && <div aria-label="Abhi tak samjhi hui shopping" className="space-y-1">
          <p className="font-semibold text-neutral-300">Abhi tak ye samjhi hoon:</p>
          <div className="flex flex-wrap gap-1.5">
            {refinementChips.map((chip) => (
              <span key={chip.key} className="inline-flex items-center gap-1 rounded-full bg-cyan-950 px-2 py-1 text-[10px] text-cyan-100">
                {chip.label}: {chip.value}
                <button type="button" aria-label={`${chip.label} filter hatao`} disabled={busy} className="text-cyan-300 disabled:opacity-40"
                  onClick={() => submitText(`${chip.key === 'query' ? 'product' : chip.key} hatao`)}>×</button>
              </span>
            ))}
            <button type="button" disabled={busy} className="underline text-amber-200 disabled:opacity-40"
              onClick={() => submitText('undo')}>Pehle jaisa karo</button>
          </div>
        </div>}
        {emailDraft && <section aria-label="Email ka draft" className="rounded-xl border border-emerald-900 bg-emerald-950/20 p-3 space-y-2 select-text">
          <p className="font-semibold text-emerald-200">Email draft taiyaar hai{emailStage === 'awaiting_send_confirmation' ? ' — bhejna confirm karo' : ''}</p>
          <p>Kisko: {emailDraft.recipient}</p>
          <p>Vishay: {emailDraft.subject}</p>
          <p className="whitespace-pre-wrap">{emailDraft.body}</p>
          {emailStatus
            ? <p role="status" className="text-emerald-100">{emailStatus}</p>
            : <p className="text-neutral-400">Abhi bheja nahi hai. Badalna hai to bolo “edit: …”.</p>}
          <p className="text-neutral-400">Ye card aur antim haalat yahi tika rahega, band karna ho to Card band karo dabao.</p>
          <div className="flex gap-3">
            {(emailStage === 'preview' || emailStage === 'awaiting_send_confirmation') && <>
              <button type="button" disabled={busy || integrationBusy} className="underline text-emerald-200 disabled:opacity-40"
                onClick={() => submitText(emailStage === 'awaiting_send_confirmation' ? 'haan bhej do' : 'bhej do')}>
                {integrationBusy ? 'Bhej rahi hoon…' : emailStage === 'awaiting_send_confirmation' ? 'Haan, pakka bhej do' : 'Bhej do'}
              </button>
              <button type="button" disabled={busy || integrationBusy} className="underline text-neutral-300 disabled:opacity-40"
                onClick={() => submitText('cancel')}>Rehne do</button>
            </>}
            <button type="button" className="underline text-neutral-400" onClick={onDismissEmailDraft}>Card band karo</button>
          </div>
        </section>}
        {healthChips.length > 0 && <div aria-label="Abhi tak samjhi hui doctor wali baat" className="space-y-1">
          <p className="font-semibold text-neutral-300">Doctor ke liye ye samjhi hoon:</p>
          <div className="flex flex-wrap gap-1.5">
            {healthChips.map((chip) => (
              <span key={chip.key} className="inline-flex items-center gap-1 rounded-full bg-rose-950 px-2 py-1 text-[10px] text-rose-100">
                {chip.label}: {chip.value}
                <button type="button" aria-label={`${chip.label} hatao`} disabled={busy} className="text-rose-300 disabled:opacity-40"
                  onClick={() => submitText(`${chip.key} hatao`)}>×</button>
              </span>
            ))}
            <button type="button" disabled={busy} className="underline text-amber-200 disabled:opacity-40"
              onClick={() => submitText('undo')}>Pehle jaisa karo</button>
          </div>
          <p className="text-[10px] text-neutral-400">{HEALTH_DISCLAIMER}</p>
        </div>}
        {healthSummary && <section aria-label="Appointment ki summary" className="rounded-xl border border-rose-900 bg-rose-950/20 p-3 space-y-2 select-text">
          <p className="font-semibold text-rose-200">Appointment ki summary{healthStage === 'awaiting_booking_confirmation' ? ' — book karna confirm karo' : ''}</p>
          <p className="whitespace-pre-wrap">{healthSummary}</p>
          {healthStatus
            ? <p role="status" className="text-rose-100">{healthStatus}</p>
            : <p className="text-neutral-400">Abhi book nahi hua hai. Badalna hai to bolo “time badlo kal shaam”.</p>}
          <p className="text-neutral-400">Ye summary aur antim haalat yahi tika rahega, band karna ho to Card band karo dabao.</p>
          <div className="flex gap-3">
            {(healthStage === 'summary' || healthStage === 'awaiting_booking_confirmation') && <>
              <button type="button" disabled={busy || integrationBusy} className="underline text-rose-200 disabled:opacity-40"
                onClick={() => submitText(healthStage === 'awaiting_booking_confirmation' ? 'haan book kar do' : 'book kar do')}>
                {integrationBusy ? 'Book kar rahi hoon…' : healthStage === 'awaiting_booking_confirmation' ? 'Haan, pakka book kar do' : 'Book kar do'}
              </button>
              <button type="button" disabled={busy || integrationBusy} className="underline text-neutral-300 disabled:opacity-40"
                onClick={() => submitText('cancel')}>Rehne do</button>
            </>}
            <button type="button" className="underline text-neutral-400" onClick={onDismissHealthSummary}>Card band karo</button>
          </div>
        </section>}
        {reviewCard && <section aria-label="Reviews ki salah" className="rounded-xl border border-amber-900 bg-amber-950/20 p-3 space-y-2 select-text">
          <p className="font-semibold text-amber-200">Reviews ki salah — {reviewCard.suggestion.headline}</p>
          <p className="text-neutral-300">{reviewCard.productTitle}</p>
          <p>{reviewCard.sampleSize} reviews padhe (page par {reviewCard.totalCardsSeen} cards dikhe, {reviewCard.duplicatesRemoved} duplicate hate, {reviewCard.loadMoreClicks} load-more click). Aausat {reviewCard.average}/5 · 4-5 star: {reviewCard.positive} · 1-2 star: {reviewCard.negative}</p>
          <p>Rating ka hisaab: {[5, 4, 3, 2, 1].map((star) => `${star}★ ${reviewCard.distribution[star as 1 | 2 | 3 | 4 | 5]}`).join(' · ')}</p>
          {reviewCard.praise.length > 0 && <p>Tareef: {reviewCard.praise.map((row) => `${row.theme} (${row.count})`).join(', ')}</p>}
          {reviewCard.complaints.length > 0 && <p>Shikayat: {reviewCard.complaints.map((row) => `${row.theme} (${row.count})`).join(', ')}</p>}
          <ul className="list-disc pl-4 space-y-1">
            {reviewCard.suggestion.reasons.map((reason) => <li key={reason}>{reason}</li>)}
          </ul>
          {reviewCard.excerpts.map((excerpt) => (
            <p key={`${excerpt.rating}-${excerpt.text}`} className="text-neutral-300">{excerpt.rating}★ “{excerpt.text}”</p>
          ))}
          {reviewCard.backendNote && <p className="text-cyan-200">Server ki jaanch: {reviewCard.backendNote}</p>}
          <p className="text-neutral-400">{reviewCard.boundNote} Ye card yahi tika rahega, gayab nahi hoga.</p>
          <button type="button" className="underline text-neutral-400" onClick={onDismissReviewCard}>Card band karo</button>
        </section>}
        <WorkflowPanel brainRoute={brainRoute} workflow={workflow} workflowBusy={workflowBusy}
          workflowError={workflowError} onStartWorkflow={onStartWorkflow}
          onConfirmStep={onConfirmWorkflowStep} onCancelWorkflow={onCancelWorkflow} />
        <NotificationsPanel onLedger={(phase, message) => onLedger?.(phase, 'general', message)} />
        {uniquePanel}
        {reminderBillPanel}
        {travelPanel}
        <Suspense fallback={<p className="text-xs text-neutral-400">Grocery wala hissa khul raha hai…</p>}><GroceryListPanel brainRoute={brainRoute} onLedger={(phase, message) => onLedger?.(phase, 'grocery', message)} /></Suspense>
        <Suspense fallback={<p className="text-xs text-neutral-400">Save kiya kaam wala hissa khul raha hai…</p>}><ShortcutSchedulePanel onLedger={onShortcutLedger} onShortcutsChanged={onShortcutsChanged} refreshNonce={shortcutScheduleRefresh} /></Suspense>
        <Suspense fallback={<p className="text-xs text-neutral-400">Feedback wala hissa khul raha hai…</p>}>
        <FeedbackKnowledgePanel conversation={conversation} analysisConsent={analysisConsent}
          onSubmitFeedback={onSubmitFeedback} onSearchKnowledge={onSearchKnowledge}
          onListFeedback={onListFeedback} />
        </Suspense>
      </section>

      <section aria-label="Browser me abhi kya ho raha hai" className="shrink-0 max-h-48 overflow-y-auto border-y border-cyan-900 bg-neutral-950 p-3 space-y-2 text-xs">
          <h2 className="font-semibold text-cyan-200">Vaani kya kar rahi hai</h2>
          {userRequest && <p className="break-words select-text text-neutral-300">Aapne kaha: {maskSecrets(userRequest)}</p>}
          <p role="status">{currentAction?.message || events.at(-1)?.message || 'Bolo kya karna hai. Jo bhi karungi, yahan step-by-step dikhega.'}</p>
          <ol className="space-y-1">{steps.map((step) => <li key={step.id} className="text-neutral-300">{step.message} · {statusLabel(step.status)}</li>)}</ol>
          {busy && <button type="button" onClick={() => { voice.current?.stop(false); onStopShopping?.() }} className="underline text-amber-200">Browser ka kaam roko</button>}
          {onRestoreShopping && <button type="button" disabled={busy || !analysisConsent} className="underline text-cyan-200 disabled:opacity-40" onClick={() => { if (voice.current?.snapshot().enabled) voice.current.submit('restore previous shopping'); else void onRestoreShopping() }}>Pichli shopping wapas kholo</button>}
          {!!runtimeReply?.work_ids.length && onContinueShopping && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline text-cyan-200 disabled:opacity-40" onClick={() => { if (voice.current?.snapshot().enabled) voice.current.submit('continue saved search'); else void onContinueShopping() }}>Bache hue browser check aage badhao</button>}
          {navigationRun && <section aria-label="Browser ka plan" data-status={navigationRun.status} className="space-y-2 text-neutral-300">
            <p className="font-semibold">Browser ka plan · {statusLabel(navigationRun.status)}</p>
            <ol className="list-decimal pl-4 space-y-1">{navigationRun.steps.map((step) => <li key={step.step_id} className="break-words select-text">{describeBrowserCommand(step.command)} · {statusLabel(step.status)}</li>)}</ol>
            <p role="status">{navigationRun.message}</p>
            {navigationRun.status === 'executing' && <button type="button" className="underline" onClick={onPauseNavigation}>Is step ke baad roko</button>}
            {navigationRun.can_resume && <button type="button" className="underline" onClick={() => void onResumeNavigation?.()}>Browser plan aage badhao</button>}
          </section>}
      </section>

      {/* 2. Scrollable product evidence; activity stays outside this scroller. */}
      <div className="p-4 space-y-4">
        {runtimeReply?.market_draft && <section aria-label="Aapki shopping wali baat" className="rounded-xl border border-neutral-700 p-3 space-y-2 text-xs select-text">
          <h2 className="font-semibold">Aapki shopping wali baat</h2>
          <p>{runtimeReply.market_draft.mode === 'discovery' ? runtimeReply.market_draft.product_name || 'Batao kya chahiye' : `${runtimeReply.market_draft.brand || 'Brand batao'} · ${runtimeReply.market_draft.model || 'Pakka model batao'}`}</p>
          {runtimeReply.market_draft.mode === 'discovery' && runtimeReply.market_draft.brand && <p>Pasandeeda brand: {runtimeReply.market_draft.brand}</p>}
          <p>{Object.entries(runtimeReply.market_draft.attributes).map(([key, value]) => `${key.startsWith('priority_') ? `Sabse zaroori (${key.slice(9)})` : key}: ${value}`).join(' · ') || (runtimeReply.market_draft.mode === 'discovery' ? 'Pasand batana zaroori nahi hai; jo nahi pata wo anjaan hi rahega, main guess nahi karungi.' : 'Variant ki detail batao')}</p>
          {runtimeReply.market_draft.budget && <p>Budget: ₹{runtimeReply.market_draft.budget}</p>}
          {runtimeReply.market_draft.mode !== 'discovery' && <p>Haalat: {runtimeReply.market_draft.condition || 'batao'} · Delivery pincode: {runtimeReply.market_draft.postcode || 'batao'}</p>}
          <p className="text-cyan-200">{runtimeReply.message}</p>
        </section>}
        {runtimeReply?.market_result && <section aria-label="Dukaano ke daam ki tulna" className="space-y-3 text-xs select-text">
          <h2 className="font-semibold text-white">Daam aur offers · {statusLabel(runtimeReply.market_result.status)}</h2>
          {runtimeReply.market_result.preference_summary && <p className="text-cyan-200">{runtimeReply.market_result.preference_summary}</p>}
          {!!runtimeReply.market_result.recommendations?.length && <section aria-label="Aapki pasand ke hisaab se salah" className="space-y-3">
            <h3 className="font-semibold text-emerald-200">Aapki pasand ke hisaab se salah</h3>
            <p>Ye salah page se mili details aur kuch reviews par hai. Isse poori quality ya camera quality pakki nahi hoti.</p>
            {runtimeReply.market_result.recommendations.map((pick) => <article key={pick.source.listing.url} className="rounded-xl border border-emerald-800 bg-emerald-950/30 p-3 space-y-2">
              <p className="font-semibold">Option {pick.option_number} · {pick.source.listing.title}</p>
              <p>{pick.source.store_id.replaceAll('_', ' ')} · {pick.source.listing.currency} {pick.source.listing.price}</p>
              <p className="font-semibold">Kyun soch sakte ho</p>
              <ul className="list-disc pl-4">{pick.priority_evidence.map((fact) => <li key={fact}>{fact}</li>)}</ul>
              <ul className="list-disc pl-4 text-amber-200">{pick.tradeoffs.map((fact) => <li key={fact}>{fact}</li>)}</ul>
              {pick.advertised_saving && <p>Page par dikha purana daam: {pick.source.listing.details?.list_price}. Abhi ke daam se fark: {pick.source.listing.currency} {pick.advertised_saving}. Isse ye pakka nahi hota ki pehle sach me itne me bika tha.</p>}
              <p className="font-semibold">Offer ki shartein jo page par dikhi</p>
              {pick.source.listing.details?.offer_terms.length ? pick.source.listing.details.offer_terms.map((term) => <p key={term}>{term}</p>) : <p>Offer ki koi shart page se nahi mili.</p>}
              <p>Bank/card/coupon/membership offer aapko milega ya nahi, ye check nahi hua hai. Shart wali bachat daam se ghatai nahi gayi hai.</p>
              <p className="text-neutral-400">Check kiya {new Date(pick.source.listing.observed_at).toLocaleTimeString()} par</p>
              {safeConversationUrl(pick.source.listing.url) === pick.source.listing.url && <a href={pick.source.listing.url} target="_blank" rel="noreferrer" className="underline text-cyan-200">Saboot wala page dekho</a>}
              <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${pick.option_number}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Option {pick.option_number} kholo</button>
            </article>)}
          </section>}
          {runtimeReply.market_result.discovery && <p>{runtimeReply.market_result.discovery.query} ke options. “pehla product kholo” bolkar chuno. Abhi koi pakka product ya variant chuna nahi gaya hai.{runtimeReply.market_result.max_total ? ` Budget: ₹${runtimeReply.market_result.max_total}.` : ''}</p>}
          {runtimeReply.market_result.requested_identity && <p>{runtimeReply.market_result.requested_identity.brand} {runtimeReply.market_result.requested_identity.model} · {Object.values(runtimeReply.market_result.requested_identity.attributes).join(' · ')}</p>}
          <ul className="space-y-1">{runtimeReply.market_result.store_coverage?.map((store) => <li key={store.store_id} className="rounded bg-neutral-900 p-2">{store.store_id.replaceAll('_', ' ')}: {statusLabel(store.status)} · {store.observed_offer_count} offer dekhe{store.unverified_listing_count ? ` · ${store.unverified_listing_count} listing daam, variant pakka nahi` : ''}</li>)}</ul>
          {runtimeReply.market_result.unverified_listings?.map(({ store_id, listing }, index) => <article key={`${store_id}:${listing.url}`} className="rounded-xl border border-amber-900 bg-neutral-900 p-3 space-y-2">
            {runtimeReply.market_result!.discovery && <p>Option {index + 1}</p>}
            <p className="font-semibold">{store_id.replaceAll('_', ' ')} · {listing.currency} {listing.price}</p>
            <p>{listing.title}</p>
            {listing.details?.offer_terms.map((term) => <p key={term}>Dukaan ka kaha offer: {term} · Milega ya nahi pakka nahi; daam se ghataya nahi hai.</p>)}
            {runtimeReply.market_result!.max_total && listing.currency === 'INR' && Number(listing.price) > Number(runtimeReply.market_result!.max_total) && <p className="text-amber-200">Ye daam aapke budget se zyada hai.</p>}
            <p className="text-amber-200">{listing.details ? `Product page wala daam hai. Stock jo dikha: ${listing.details.in_stock === true ? 'hai' : listing.details.in_stock === false ? 'nahi hai' : 'pata nahi'}. Delivery kharch aur pakka variant abhi check nahi hua hai.` : 'Sirf listing wala daam hai. Manga hua model/size, bechne wala, stock aur antim kharch check nahi hua hai.'} Isliye sabse saste wali list me nahi rakha hai.</p>
            {safeConversationUrl(listing.url) === listing.url && <a href={listing.url} target="_blank" rel="noreferrer" className="text-cyan-300 underline">Listing wala page dekho</a>}
            {runtimeReply.market_result!.discovery && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${index + 1}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Option {index + 1} kholo</button>}
          </article>)}
          {runtimeReply.market_result.observed_offers?.map(({ store_id, offer, identity_match, reasons }, index) => <article key={offer.offer_id} className="rounded-xl border border-neutral-700 bg-neutral-900 p-3 space-y-2">
            {runtimeReply.market_result!.discovery && <p>Option {(runtimeReply.market_result!.unverified_listings?.length || 0) + index + 1}</p>}
            <p className="font-semibold text-white">{store_id.replaceAll('_', ' ')} · {offer.currency} {offer.price}</p>
            <p>{offer.identity.brand} {offer.identity.model} · {Object.entries(offer.identity.attributes).map(([key, value]) => `${key}: ${value}`).join(' · ')}</p>
            <p className={identity_match ? 'text-emerald-300' : 'text-amber-300'}>{identity_match ? 'Manga hua model aur variant mil gaya' : runtimeReply.market_result!.discovery ? 'Product ka option hai; pakka target chuna nahi gaya. Sabse saste wali list me nahi rakha hai.' : 'Alag model ya variant hai — list me nahi rakha'}</p>
            <p>Bechne wala: {offer.seller} · Stock: {offer.in_stock === null ? 'pata nahi' : offer.in_stock ? 'hai' : 'nahi hai'}</p>
            <p>Delivery: {offer.shipping === null ? 'pata nahi' : `${offer.currency} ${offer.shipping}`} · Upar ka kharch: {offer.extra_tax_and_fees === null ? 'pata nahi' : `${offer.currency} ${offer.extra_tax_and_fees}`}</p>
            <p>Dukaan ke kahe offers: {offer.conditional_discount_note || 'offer ki shart page se nahi mili'}. Milega ya nahi check nahi hua; shart wala bank/card/coupon discount daam se ghataya nahi hai.</p>
            {reasons.length > 0 && <p className="text-amber-200">{reasons.map((reason) => reason.replaceAll('_', ' ')).join(' · ')}</p>}
            <p className="text-neutral-400">Check kiya {new Date(offer.observed_at).toLocaleTimeString()} par</p>
            {safeConversationUrl(offer.url) === offer.url && <a href={offer.url} target="_blank" rel="noreferrer" className="text-cyan-300 underline">Saboot wala page dekho</a>}
            {runtimeReply.market_result!.discovery && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${(runtimeReply.market_result!.unverified_listings?.length || 0) + index + 1}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Ye option kholo</button>}
            {identity_match && <button type="button" disabled={busy || !analysisConsent} onClick={() => {
              const command = `open offer ${offer.offer_id}`
              if (voice.current?.snapshot().enabled) voice.current.submit(command)
              else void onAskShopping?.(command)
            }} className="ml-3 underline disabled:opacity-40">Check kiya hua offer kholo</button>}
          </article>)}
          <p className="text-neutral-300">{runtimeReply.market_result.message}</p>
          <p className="text-neutral-500">Sirf wahi dukaanen dekhi hain jo set aur check ki gayi hain. Delivery kharch ya offer milega ya nahi — ye pata na ho to "sabse sasta" pakka nahi bol sakti.</p>
        </section>}
        <div ref={buyerGuideRef}>
        <Suspense fallback={<p className="text-xs text-neutral-400">Buyer guide wala hissa khul raha hai…</p>}>
        <BuyerGuidePanel
          key={buyerGuideSeed?.nonce ?? 0}
          marketResult={runtimeReply?.market_result ?? null}
          category={buyerGuideSeed?.category
            ?? runtimeReply?.market_draft?.product_name
            ?? runtimeReply?.market_result?.discovery?.query ?? null}
          budgetMax={buyerGuideSeed ? buyerGuideSeed.budgetMax
            : runtimeReply?.market_draft?.budget ? Number(runtimeReply.market_draft.budget) || null
              : runtimeReply?.market_result?.max_total ? Number(runtimeReply.market_result.max_total) || null : null}
        />
        </Suspense>
        </div>
        <details className="text-xs text-neutral-300 space-y-3">
          <summary className="cursor-pointer font-semibold">Data, privacy aur meri yaadein · {location.protocol === 'chrome-extension:' ? 'Chrome extension me chal raha hai' : window.electronAPI ? 'Desktop app me chal raha hai' : 'Web preview me chal raha hai'}</summary>
          <button type="button" className="underline mt-2" onClick={async () => {
            try {
              const notice = await apiClient.getPrivacyNotice()
              setProcessingNotice(`${notice.operator_setup_complete ? `${notice.operator_name} · ${notice.contact_email}` : 'Chalane wale ka naam aur sampark abhi set nahi hai. Ye muft preview hai.'} Awaaz: ${notice.voice_output_provider}. Analysis: ${notice.analysis_provider}; purana analysis: ${notice.legacy_analysis_provider}${notice.cloud_fallback_enabled ? '; cloud wala dusra raasta set hai; uske liye alag izaazat chahiye' : ''}. Data kab tak rakha jata hai: ${Object.entries(notice.retention_days).map(([key, days]) => `${key.replaceAll('_', ' ')}: ${days} din`).join(', ')}. ${notice.retention_cleanup === 'configured_worker_schedule' ? 'Safai ke liye set kiya worker chalta rehna chahiye.' : 'Apne aap safai wala schedule set nahi hai.'} ${notice.deletion}`)
            } catch (error) { setProcessingNotice(error instanceof Error ? error.message : 'Jaankari nahi mili') }
          }}>Data kab tak rehta hai, ye padho</button>
          {processingNotice && <p role="status" className="mt-2 whitespace-pre-wrap select-text">{processingNotice}</p>}
          <p className="mt-2">Jab aap poochhte ho, aapki baat aur chune hue chaar tak product ki jaankari — link, details aur reviews ke hisse — server aur uske local ya cloud model ko ja sakti hai. Server bina naam wali pehchan banata hai ya set kiya sign-in use karta hai. Shopping ki baat-cheet aur pasand rakhi ja sakti hai. Dukaan ki cookies, password aur payment wale hisse kabhi nahi padhe jate.</p>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Shopping analysis ki izaazat" checked={analysisConsent} disabled={erasing}
            onChange={(event) => { stopRecognition(); setConfirmErase(false); onAnalysisConsent?.(event.target.checked) }} />Shopping jaanch ke liye server aur set kiye model ko jaankari bhejne ki izaazat do</label>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Agent cursor dikhao"
            checked={cursorOn === true} disabled={!cursorAvailable || cursorOn === null}
            onChange={(event) => {
              const wanted = event.target.checked
              void window.electronAPI?.setAgentCursorEnabled?.(wanted).then(
                (actual) => { setCursorOn(actual); setCursorNote(actual === wanted ? '' : 'Cursor ki haalat badli nahi — jo dikh raha hai wahi asal hai.') },
                () => setCursorNote('Cursor ki haalat badli nahi — jo dikh raha hai wahi asal hai.'),
              )
            }}
            />Page par Vaani ka cursor dikhao — jo click/scroll/type kare, wo wahi dikhega. Band karne par cursor nahi aayega.{!cursorAvailable ? ' Web preview me page wala cursor uplabdh nahi hai, isliye ye band hai.' : cursorOn === null ? ' Asal haalat check kar rahi hoon…' : ''}{cursorNote ? ` ${cursorNote}` : ''}</label>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Cloud AI dusre raaste ki izaazat" checked={cloudFallbackConsent} disabled={erasing || !analysisConsent}
            onChange={(event) => { voice.current?.stop(); onCloudFallbackConsent?.(event.target.checked) }} />Local AI na chale aur server par cloud set ho, to cloud AI use karne ki izaazat do. Ye pehle se band rehta hai; Inworld awaaz alag hai.</label>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Bolke baat karne ki izaazat" checked={speechConsent} disabled={erasing}
            onChange={(event) => { if (!event.target.checked) { voice.current?.stop(); window.speechSynthesis?.cancel() }; setSpeechConsent(event.target.checked) }} />Bolke baat karne ki izaazat do. Mic ki awaaz server par set sunne wali seva ko jati hai; jawab ka text server par set bolne wali seva ko jata hai — seva ka naam upar “Awaaz ki haalat” me dikha hai. Jo suna wo pehle screen par dikhega, confirm ke baad hi aage jayega; phir Vaani bolkar jawab degi aur phir sunegi.</label>
          <p className="mt-2">Dono izaazat yahin se band kar sakte hain. Saaf karne se yahan ki baat-cheet aur page se li jaankari mit-ti hai; server par rakha data nahi mit-ta. {location.protocol === 'chrome-extension:' ? 'Panel dobara kholne par analysis ki izaazat band ho jati hai. Kaam ka record browser band hone tak extension ki yaad me rehta hai.' : window.electronAPI ? 'App band karne par ye izaazat band ho jati hai. Wahi kaam do baar na ho, isliye step ka record app band hone tak yaad me rehta hai.' : 'Page dobara kholne par ye izaazat band ho jati hai. Wahi kaam do baar na ho, isliye step ka record page band hone tak yaad me rehta hai.'}</p>
          <div className="flex gap-2 flex-wrap mt-2">
            <button type="button" className="underline" disabled={erasing || busy} onClick={() => void onCheckUsage?.()}>AI kitna use hua, dekho</button>
            <button type="button" className="underline" disabled={erasing || busy || !onEraseStoredData} onClick={() => setConfirmErase((value) => !value)}>Rakhi hui saari jaankari mitao</button>
          </div>
          {confirmErase && <div className="space-y-2 mt-2">
            <p>Isse aapki shopping baat-cheet, page se li jaankari, daam ki jaankari, alert, review summary, yaadein, feedback, reminder, bill, yatra plan, email draft, doctor request, form/study aur izaazat ka record — sab abhi wale database se mit jayega, wapas nahi aayega. Pehchan/sign-in aur roz ka use-count rahega. Backup aur bahar ke model ka record alag samay tak rehta hai. Dusre chalte device nayi jaankari bana sakte hain.</p>
            <button type="button" className="text-red-300 underline" disabled={erasing || busy} onClick={async () => {
              stopRecognition(); setSpeechConsent(false); setErasing(true)
              try { await onEraseStoredData?.() } finally { setErasing(false); setConfirmErase(false) }
            }}>{erasing ? 'Mita rahi hoon…' : 'Haan, pakka mita do'}</button>
            <button type="button" className="ml-3 underline" disabled={erasing} onClick={() => setConfirmErase(false)}>Rehne do</button>
          </div>}
          {privacyStatus && <p role="status" className="mt-2 whitespace-pre-wrap select-text">{privacyStatus}</p>}
          {privacySettings}
          <Suspense fallback={<p className="text-xs text-neutral-400">Site niyam wala hissa khul raha hai…</p>}>
          <SitePermissionsPanel onRulesChanged={onSiteRulesChanged} />
          </Suspense>
          <BackendUrlSettings onLedger={(phase, message) => onLedger?.(phase, 'general', message)} />
          <p className="mt-2 text-neutral-500">Muft preview hai. Paise wala plan ya checkout chalu nahi hai.</p>
        </details>
        <div className="text-xs text-neutral-400">
          <button type="button" className="underline" onClick={() => setShowDiagnostic((value) => !value)}>Page padhne me dikkat hai to batao</button>
          {showDiagnostic && <div className="space-y-2 mt-2"><p>Ye report yahin banti hai; chaho to khud copy karke bhej sakte ho. Isme address, page ka text, product/account id ya koi raaz nahi hota. Kuch apne aap upload nahi hota.</p><textarea aria-label="Page padhne ki report" readOnly rows={8} value={diagnosticReport || 'Abhi koi report nahi hai.'} className="w-full rounded bg-neutral-900 p-2 select-text" /></div>}
        </div>
        {analysisError && <p role="alert" className="text-xs text-amber-300">{analysisError}</p>}
        {analysis && <section aria-label="Shopping ka jawab" className="space-y-3 select-text">
          <p className="text-sm text-neutral-100">{analysis.answer}</p>
          <div aria-label="Page par aaye reviews chhantna" className="flex flex-wrap gap-2 text-xs">
            {[1, 2, 3, 4, 5, 0].map((rating) => <button type="button" key={rating} disabled={busy || !analysisConsent} className="underline text-cyan-200 disabled:opacity-40" onClick={() => {
              const command = rating ? `filter ${rating} star reviews` : 'clear review filter'
              if (voice.current?.snapshot().enabled) voice.current.submit(command)
              else void onAskShopping?.(command)
            }}>{rating ? `${rating} star wale reviews` : 'Review chhantna hatao'}</button>)}
            <p className="text-neutral-400">Sirf jo reviews is page par aa chuke hain, wahi chhante ja sakte hain. Bol bhi sakte ho — “1 star wale reviews dikhao”.</p>
          </div>
          {analysis.inference_fallback && <p className="text-xs text-amber-300">{analysis.inference_fallback === 'cloud' ? 'Is sawaal ke liye cloud wala dusra raasta use hua hai.' : 'Local AI nahi mila; page se mili jaankari par taiyaar rules use hue hain.'}</p>}
          {analysis.follow_up && <p className="text-xs text-cyan-300">{analysis.follow_up}</p>}
          {analysis.evidence.map((item) => <article key={item.evidence_id} className="rounded border border-neutral-800 bg-neutral-900 p-3">
            <p className="text-[10px] text-cyan-300">{item.product_title} · {item.kind === 'review' ? `${item.rating} star · review ka hissa` : item.label}</p>
            <p className="mt-1 text-sm whitespace-pre-wrap">{item.kind === 'review' ? `“${item.value}”` : item.value}</p>
            {item.verified_purchase_observed === true && <p className="text-[10px] text-neutral-400">Page par kharid pakki wala nishan dikha tha</p>}
            {safeConversationUrl(item.source_url) === item.source_url
              ? <a href={item.source_url} target="_blank" rel="noopener noreferrer" className="text-[10px] text-neutral-500 underline">Saboot · {new Date(item.observed_at).toLocaleTimeString()}</a>
              : <span className="text-[10px] text-neutral-500">Saboot ka link suraksha jaanch me nahi aaya, isliye kholne layak nahi dikhaya · {new Date(item.observed_at).toLocaleTimeString()}</span>}
            {(item.kind === 'spec' || item.kind === 'review') && <button type="button" className="ml-2 text-[10px] text-cyan-300 underline" onClick={async () => {
              const result = await window.electronAPI?.showAnalysisEvidence({
                skill: item.kind === 'spec' ? 'highlight_spec' : 'scroll_to_reviews',
                document_id: item.document_id, source_url: item.source_url,
                spec_key: item.kind === 'spec' ? item.label : null, review_id: item.review_id, expected_text: item.value,
              })
              setVoiceStatus(result?.success ? 'Page par saboot dikha diya hai.' : result?.error || 'Page par dikhana abhi uplabdh nahi hai.')
            }}>Page par dikhao</button>}
          </article>)}
          {analysis.comparison.length > 0 && <div className="overflow-x-auto"><table className="text-xs w-full"><thead><tr><th className="text-left p-1">Baatein</th>{Object.keys(analysis.comparison[0].values).map((id, index) => <th key={id} className="p-1">{analysis.evidence.find((item) => item.product_id === id)?.product_title || `Product ${index + 1}`}</th>)}</tr></thead><tbody>{analysis.comparison.map((row) => <tr key={row.label}><td className="p-1">{row.label}</td>{Object.entries(row.values).map(([id, value]) => <td key={id} className="p-1">{value ?? 'Pata nahi'}</td>)}</tr>)}</tbody></table></div>}
          {analysis.shortlist.length > 0 && <p className="text-xs text-emerald-300">Dekhe hue daam se chhoti list: {analysis.shortlist.map((id, index) => analysis.evidence.find((item) => item.product_id === id)?.product_title || `Product ${index + 1}`).join(' → ')}</p>}
          {analysis.warnings.map((warning) => <p key={warning} className="text-xs text-amber-300">{warning === 'LOCAL_CAPTURE_FALLBACK' ? 'Sirf page se mili jaankari hai. Sawaal ke hisaab se jaanch ke liye dobara judo.' : warning.startsWith('STALE_') ? 'Rakhi hui jaankari purani hai. Us product page par dobara poochho, taaza ho jayegi.' : warning === 'ITEM_PRICE_ONLY_FINAL_TOTAL_UNKNOWN' ? 'Chhoti list sirf cheez ke daam par hai. Delivery kharch aur antim total alag ho sakta hai.' : warning === 'MIXED_CURRENCIES_NO_CONVERSION' ? 'Daam alag-alag currency me hain. Badlaav ka hisaab nahi lagaya gaya.' : 'Kuch daam, stock ya currency ki jaankari nahi mili. Asal page dekh lo.'}</p>)}
          <p className="text-[10px] text-neutral-500">{analysis.coverage}</p>
        </section>}
        <details open className="space-y-3 text-neutral-400"><summary className="cursor-pointer text-xs">Kaam ki detail</summary>
        {/* Request & Understood Intent Section */}
        <section className="rounded-xl border border-neutral-800/90 bg-neutral-900/70 p-3.5 space-y-3">
          <div>
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              <Mic className="h-3 w-3 text-cyan-400" />
              Shopping wala sawaal
            </div>
            <p className={`mt-1 text-xs leading-relaxed ${userRequest ? 'font-semibold text-white' : 'font-normal text-neutral-400 italic'}`}>
              {userRequest ? `"${userRequest}"` : 'Baat shuru karo aur batao kya chahiye.'}
            </p>
          </div>

          <div className="pt-2.5 border-t border-neutral-800/80">
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-cyan-400">
              <Compass className="h-3 w-3 text-cyan-400" />
              Jo samjhi
            </div>
            <p className="mt-1 text-[11px] text-neutral-400 leading-relaxed font-mono">
              {parsedIntent || (userRequest ? 'Baat samajh rahi hoon…' : 'AI se judne ka intezaar hai')}
            </p>
          </div>
        </section>

        {/* Current Observable Action Card */}
        <section className="rounded-xl border border-neutral-800/90 bg-neutral-900/70 p-3.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              <Activity className="h-3 w-3 text-cyan-400" />
              Abhi kya kar rahi hoon
            </div>
            <span
              className={`rounded-full border px-2 py-0.5 text-[9px] font-mono uppercase tracking-wider ${
                isCompleted
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : isFailed
                    ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                    : isExecuting
                      ? 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300'
                      : 'border-neutral-700 bg-neutral-800 text-neutral-400'
              }`}
            >
              {statusLabel(displayState)}
            </span>
          </div>

          <div
            className={`mt-2.5 rounded-lg border p-3 transition-colors ${
              currentAction
                ? 'border-cyan-500/40 bg-cyan-950/25 text-white'
                : isCompleted
                  ? 'border-emerald-500/40 bg-emerald-950/20 text-emerald-200'
                  : isFailed
                    ? 'border-rose-500/40 bg-rose-950/20 text-rose-200'
                    : 'border-neutral-800 bg-neutral-950/50 text-neutral-400'
            }`}
          >
            <div className="flex items-center gap-2">
              {currentAction ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none text-cyan-400 shrink-0" />
              ) : isCompleted ? (
                <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
              ) : isFailed ? (
                <XCircle className="h-3.5 w-3.5 text-rose-400 shrink-0" />
              ) : (
                <Activity className="h-3.5 w-3.5 text-neutral-500 shrink-0" />
              )}
              <span className="text-xs font-medium">
                {currentAction
                  ? currentAction.message
                  : isCompleted
                    ? navigationRun?.status === 'completed' ? 'Browser ka kaam check kar liya' : 'Jawab taiyaar hai'
                    : isFailed
                      ? 'Kaam poora nahi ho paya'
                      : isExecuting
                        ? 'Browser me kaam kar rahi hoon'
                        : 'Aapke bolne ka intezaar hai'}
              </span>
            </div>
          </div>
        </section>

        {/* Observable Timeline */}
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-[10px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              Jo hua, step-by-step
            </h2>
            {steps.length > 0 && (
              <span className="text-[10px] font-mono text-neutral-500">
                {steps.length} {steps.length === 1 ? 'step' : 'steps'}
              </span>
            )}
          </div>
          <ExecutionTimeline steps={steps} />
        </section>

        {/* Lightweight completion acknowledgement; the browser remains the result surface. */}
        {isCompleted && (
          <section className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 px-3 py-2.5 animate-in fade-in duration-300">
            <div className="flex items-center gap-2 text-xs font-medium text-emerald-200">
              <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" />
              {navigationRun?.status === 'completed' ? 'Ho gaya, browser ka kaam check bhi kar liya. Ab batao kya badalna hai.' : 'Jawab taiyaar hai. Aur kya jaanna hai, bolo.'}
            </div>
          </section>
        )}

        {/* Lightweight failure acknowledgement. */}
        {isFailed && (
          <section className="rounded-lg border border-rose-500/30 bg-rose-950/20 px-3 py-2.5 animate-in fade-in duration-300">
            <div className="flex items-center gap-2 text-xs font-medium text-rose-200">
              <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" />
              Kaam ruk gaya hai; screen dekh lo, wahi asal haalat hai.
            </div>
          </section>
        )}
        </details>
      </div>

      </div>

      {/* Text composer: bolne ke saath-saath type karke bhi command/recipient */}
      <div className="border-t border-neutral-800 bg-neutral-950 p-3 shrink-0">
        <div className="flex gap-2">
          <input
            type="text"
            aria-label="Vaani ko type karke bolo"
            value={typedText}
            disabled={busy || erasing}
            placeholder="Type karke bolo — jaise pehla product open kar"
            className="min-h-11 min-w-0 flex-1 rounded-lg border border-neutral-700 bg-neutral-900 px-3 py-2 text-sm text-white placeholder:text-neutral-500 disabled:opacity-40"
            onChange={(event) => setTypedText(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); submitTyped() } }}
          />
          <button type="button" disabled={busy || erasing || !typedText.trim()}
            className="min-h-11 rounded-lg bg-cyan-700 px-4 py-2 text-xs text-white disabled:opacity-40"
            onClick={submitTyped}>Bhejo</button>
        </div>
        <p className="mt-1 text-[10px] text-neutral-500">Bolna mushkil ho to type kar do — email recipient, “dusra wala”, “reviews analyze karo”, sab chalega.</p>
      </div>

      {/* 3. Concise Status & Integration Controls Footer */}
      <footer className="border-t border-neutral-800 bg-neutral-950 p-3 shrink-0 select-none">
        <div className="flex items-center justify-between text-[10px] text-neutral-400 font-mono">
          <div className="flex items-center gap-1.5">
            <span
              className={`h-2 w-2 rounded-full ${
                isExecuting
                  ? 'bg-cyan-400 animate-ping motion-reduce:animate-none'
                  : isCompleted
                    ? 'bg-emerald-400'
                    : isFailed
                      ? 'bg-rose-400'
                      : 'bg-neutral-500'
              }`}
            />
            <span className="text-neutral-400 uppercase tracking-wider">
              {isExecuting ? 'Browser dekh rahi hoon' : isCompleted ? 'Ho gaya' : isFailed ? 'Nahi ho paya' : 'Taiyaar hoon'}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-[10px] text-neutral-500 font-mono">
              Server se judav: {backendStatus === 'connected' ? 'juda hai' : backendStatus === 'disconnected' ? 'nahi juda' : 'abhi check kar rahi hoon'}
            </span>
            {onSimulateFailure && !isExecuting && (
              <>
                <span className="text-neutral-700">•</span>
                <button
                  type="button"
                  onClick={onSimulateFailure}
                  className="text-neutral-500 hover:text-rose-400 transition-colors"
                  title="Test ke liye fail wali haalat dikhao"
                >
                  Fail test karo
                </button>
              </>
            )}
          </div>
        </div>
      </footer>
    </aside>
  )
}
