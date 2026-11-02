import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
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
import { VoiceConversation, createLocalVoiceIO, type VoiceState } from '../../services/voiceConversation'
import { apiClient } from '../../services/apiClient'
import { safeConversationUrl, describeBrowserCommand } from '../../utils/browserConversation'
import type { AgentEvent, AgentRunState } from '../../types/agentEvents'
import type { BackendConnectionStatus, ShoppingPanelIntegration } from '../../types/assistant'
import { getCurrentAction, getExecutionSteps } from '../../utils/agentExecution'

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
  analysisConsent = false, cloudFallbackConsent = false, onCloudFallbackConsent, onAnalysisConsent, onEraseStoredData, onCheckUsage, privacyStatus, diagnosticReport,
  conversation = [], runtimeReply, onVoiceListening, analysis, analysisError, onAskShopping, onRestoreShopping, onContinueShopping, onVoiceTurn, onStopShopping, onInterruptShopping,
}) => {
  const [heard, setHeard] = useState('')
  const [voiceStatus, setVoiceStatus] = useState('')
  const [speechConsent, setSpeechConsent] = useState(false)
  const [confirmErase, setConfirmErase] = useState(false)
  const [erasing, setErasing] = useState(false)
  const [showDiagnostic, setShowDiagnostic] = useState(false)
  const [processingNotice, setProcessingNotice] = useState('')
  const [speakerTesting, setSpeakerTesting] = useState(false)
  const [speakerAudible, setSpeakerAudible] = useState(false)
  const speakerProbe = useRef<{ cancel: () => void; dispose: () => void } | null>(null)
  const [voiceSession, setVoiceSession] = useState<VoiceState>({ enabled: false, phase: 'idle', transcript: '', message: 'Voice conversation is off.' })
  const voiceHandlers = useRef({ speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening })
  useEffect(() => { voiceHandlers.current = { speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening } }, [speechConsent, onVoiceTurn, onStopShopping, onInterruptShopping, onVoiceListening])
  const mounted = useRef(true)
  const listening = useRef(false)
  const voice = useRef<VoiceConversation | null>(null)
  const stopRecognition = useCallback(() => { voice.current?.stop(false) }, [])
  const steps = useMemo(() => getExecutionSteps(events), [events])
  const currentAction = useMemo(() => getCurrentAction(events), [events])

  const isExecuting = runState === 'executing'
  const isCompleted = runState === 'completed'
  const isFailed = runState === 'failed'
  const busy = runState === 'processing' || isExecuting

  useEffect(() => {
    mounted.current = true
    voice.current = new VoiceConversation(createLocalVoiceIO(apiClient), {
      allowed: () => voiceHandlers.current.speechConsent,
      turn: async (text) => { if (!voiceHandlers.current.onVoiceTurn) throw new Error('Conversation is unavailable.'); return voiceHandlers.current.onVoiceTurn(text) },
      interrupt: () => (voiceHandlers.current.onInterruptShopping || voiceHandlers.current.onStopShopping)?.(),
      changed: (state) => {
        const active = state.phase === 'listening'
        if (listening.current !== active) { listening.current = active; voiceHandlers.current.onVoiceListening?.(active) }
        if (!mounted.current) return
        setVoiceSession(state); setVoiceStatus(state.message)
        if (state.transcript) setHeard(state.transcript)
      },
    })
    const hidden = () => { if (document.hidden && voice.current?.snapshot().enabled) voice.current.stop() }
    const contextChanged = () => {
      voice.current?.stop(false)
      speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
      setSpeakerTesting(false); setSpeakerAudible(false)
      setVoiceStatus('Browser tab changed. Voice and browser work paused; shopping details remain available. Start talking when ready.')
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

  const startVoice = () => {
    // The explicit Start action grants the disclosed voice + shopping-analysis session.
    speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
    setSpeakerTesting(false); setSpeakerAudible(false)
    setHeard('')
    if (!speechConsent) { voiceHandlers.current.speechConsent = true; setSpeechConsent(true) }
    if (!analysisConsent) onAnalysisConsent?.(true)
    voice.current?.start()
  }

  const testSpeaker = () => {
    voice.current?.stop()
    speakerProbe.current?.cancel(); speakerProbe.current?.dispose()
    const io = createLocalVoiceIO(apiClient)
    const finish = (message: string) => {
      speakerProbe.current?.dispose(); speakerProbe.current = null
      if (mounted.current) { setSpeakerTesting(false); setSpeakerAudible(false); setVoiceStatus(message) }
    }
    setSpeakerTesting(true); setVoiceStatus('Speaker ke liye local awaaz bana raha hoon…')
    try {
      const cancel = io.speak('नमस्ते! मैं सार्थी हूँ। आप आराम से बोलिए, मैं आपकी shopping में मदद करूँगा।',
        () => finish('Speaker playback completed. Start talking se mujhe apni request boliye.'),
        (message) => finish(message),
        () => { if (mounted.current) { setSpeakerAudible(true); setVoiceStatus('Saarthi ki awaaz speaker par chal rahi hai…') } })
      speakerProbe.current = { cancel, dispose: () => io.dispose?.() }
    } catch (error) { io.dispose?.(); finish(error instanceof Error ? error.message : 'Speaker test failed.') }
  }

  const handleClose = onClosePanel || onTogglePanel

  return (
    <aside className={`${location.protocol === 'chrome-extension:' ? 'w-full min-w-0' : 'w-[370px] lg:w-[400px]'} h-full bg-neutral-950 border-l border-neutral-800 flex flex-col shrink-0 select-none z-10 font-sans shadow-2xl transition-all duration-300`}>
      {/* 1. Header with dynamic status & close controls */}
      <SaarthiHeader
        runState={voiceSession.enabled && voiceSession.phase === 'thinking' ? 'processing' : runState}
        onClearChat={() => { setHeard(''); setVoiceStatus(''); stopRecognition(); onClearExecution() }}
        onTogglePanel={handleClose}
        activeTabTitle={activeTabTitle}
      />

      <section aria-label="Saarthi voice conversation" className="shrink-0 border-b border-cyan-950 bg-gradient-to-br from-slate-950 to-cyan-950/40 px-4 py-3">
        <div className="flex items-center gap-3">
          <SaarthiAvatar presentation="conversation" isPanelOpen runState={voiceSession.phase === 'listening' ? 'listening' : voiceSession.phase === 'thinking' || voiceSession.phase === 'speaking' && !voiceSession.audible ? 'processing' : runState}
            speaking={!!voiceSession.audible || speakerAudible} onActivate={() => voiceSession.enabled ? voice.current?.interrupt() : speechConsent ? startVoice() : setVoiceStatus('Start talking se Saarthi ke saath voice session shuru karein.')} />
          <div><h1 className="font-semibold text-white">Saarthi, aapka shopping saathi</h1>
            <p className="text-xs text-cyan-200 mt-1">{voiceSession.phase === 'listening' ? 'Sun raha hoon…' : voiceSession.phase === 'speaking' ? voiceSession.audible ? 'Aapse baat kar raha hoon…' : 'Reply ki awaaz taiyaar kar raha hoon…' : voiceSession.phase === 'thinking' || busy ? 'Aapki baat par kaam kar raha hoon…' : 'Boliye, kya dhoondhna hai?'}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2 mt-2">
          {!voiceSession.enabled ? <button type="button" onClick={startVoice} disabled={erasing || busy || speakerTesting} className="rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white disabled:opacity-40">Start talking</button>
            : <><button type="button" onClick={() => voice.current?.interrupt()} className="rounded-lg bg-cyan-700 px-3 py-2 text-xs text-white">Interrupt and speak</button>
              <button type="button" onClick={() => voice.current?.stop()} className="rounded-lg bg-neutral-800 px-3 py-2 text-xs">End voice conversation</button></>}
          <button type="button" onClick={testSpeaker} disabled={speakerTesting || erasing} className="rounded-lg bg-neutral-800 px-3 py-2 text-xs disabled:opacity-40">{speakerTesting ? 'Testing speaker…' : 'Test speaker'}</button>
          <button type="button" onClick={() => {
            voice.current?.stop(false); speakerProbe.current?.cancel(); speakerProbe.current?.dispose(); speakerProbe.current = null
            setSpeakerTesting(false); setSpeakerAudible(false); onStopShopping?.(); setVoiceStatus('Ruk gaya. Mic aur awaaz band hain.')
          }} className="rounded-lg bg-neutral-800 px-3 py-2 text-xs">Stop</button>
        </div>
        <p role="status" className="mt-2 text-[11px] text-neutral-300">{voiceStatus || 'Baat karke search karein; “yeh nahi, doosra dikhao” bolkar badal sakte hain.'}</p>
        {!speechConsent && <p className="mt-1 text-[10px] text-neutral-400">Start allows voice conversation and shopping analysis. Microphone audio goes to the backend's local speech model. With Inworld selected, reply text goes to Inworld for the Aarav voice. Product facts may go to the configured analysis model. Final spoken requests navigate automatically. End stops the mic.</p>}
        {voiceSession.enabled && <p className="mt-1 text-[10px] text-neutral-400">Final spoken requests send automatically. Reply ke baad phir sununga. Stop/End se mic aur kaam rukta hai.</p>}
        {voiceSession.enabled && voiceSession.phase === 'listening' && <div className="mt-2 text-[10px] text-neutral-300">
          <p>Microphone: {voiceSession.microphone || 'Connecting…'}</p>
          <meter className="mt-1 h-2 w-full" aria-label="Microphone input level" min={0} max={1} value={voiceSession.inputLevel || 0} />
          <p>{(voiceSession.inputLevel || 0) > 0.16 ? 'Awaaz mil rahi hai.' : 'Boliye—awaaz aane par meter hilega.'}</p>
        </div>}
        <details open className="mt-3 max-h-28 overflow-y-auto text-xs text-neutral-300"><summary className="cursor-pointer">Live captions</summary>
          <p className="mt-2 whitespace-pre-wrap">Aapne kaha: {heard || 'Abhi sunna shuru nahi hua.'}</p>
          <p className="mt-2 whitespace-pre-wrap">Saarthi: {voiceSession.reply || [...conversation].reverse().find((turn) => turn.role === 'assistant')?.text || 'Main aapki shopping mein madad karunga.'}</p>
        </details>
      </section>

      <section aria-label="Live browser activity" className="shrink-0 max-h-48 overflow-y-auto border-y border-cyan-900 bg-neutral-950 p-3 space-y-2 text-xs">
          <h2 className="font-semibold text-cyan-200">What Saarthi is doing</h2>
          {userRequest && <p className="break-words select-text text-neutral-300">Your request: {userRequest}</p>}
          <p role="status">{currentAction?.message || events.at(-1)?.message || 'Tell me what you need. Store visits and checks will appear here.'}</p>
          <ol className="space-y-1">{steps.slice(-8).map((step) => <li key={step.id} className="text-neutral-300">{step.message} · {step.status}</li>)}</ol>
          {busy && <button type="button" onClick={() => { voice.current?.stop(false); onStopShopping?.() }} className="underline text-amber-200">Stop browser work</button>}
          {onRestoreShopping && <button type="button" disabled={busy || !analysisConsent} className="underline text-cyan-200 disabled:opacity-40" onClick={() => { if (voice.current?.snapshot().enabled) voice.current.submit('restore previous shopping'); else void onRestoreShopping() }}>Restore previous shopping</button>}
          {!!runtimeReply?.work_ids.length && onContinueShopping && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline text-cyan-200 disabled:opacity-40" onClick={() => { if (voice.current?.snapshot().enabled) voice.current.submit('continue saved search'); else void onContinueShopping() }}>Continue saved browser checks</button>}
          {navigationRun && <section aria-label="Navigation plan" data-status={navigationRun.status} className="space-y-2 text-neutral-300">
            <p className="font-semibold">Browser plan · {navigationRun.status}</p>
            <ol className="list-decimal pl-4 space-y-1">{navigationRun.steps.map((step) => <li key={step.step_id} className="break-words select-text">{describeBrowserCommand(step.command)} · {step.status}</li>)}</ol>
            <p role="status">{navigationRun.message}</p>
            {navigationRun.status === 'executing' && <button type="button" className="underline" onClick={onPauseNavigation}>Pause after this step</button>}
            {navigationRun.can_resume && <button type="button" className="underline" onClick={() => void onResumeNavigation?.()}>Resume browser plan</button>}
          </section>}
      </section>

      {/* 2. Scrollable product evidence; activity stays outside this scroller. */}
      <div className="flex-1 min-h-0 overflow-y-auto p-4 space-y-4">
        {runtimeReply?.market_draft && <section aria-label="Your shopping request" className="rounded-xl border border-neutral-700 p-3 space-y-2 text-xs select-text">
          <h2 className="font-semibold">Your shopping request</h2>
          <p>{runtimeReply.market_draft.mode === 'discovery' ? runtimeReply.market_draft.product_name || 'Tell me what you need' : `${runtimeReply.market_draft.brand || 'Brand needed'} · ${runtimeReply.market_draft.model || 'Exact model needed'}`}</p>
          {runtimeReply.market_draft.mode === 'discovery' && runtimeReply.market_draft.brand && <p>Preferred brand: {runtimeReply.market_draft.brand}</p>}
          <p>{Object.entries(runtimeReply.market_draft.attributes).map(([key, value]) => `${key.replace('priority_', 'Priority: ')}: ${value}`).join(' · ') || (runtimeReply.market_draft.mode === 'discovery' ? 'Preferences are optional; unknown details stay unknown.' : 'Variant details needed')}</p>
          {runtimeReply.market_draft.budget && <p>Budget: INR {runtimeReply.market_draft.budget}</p>}
          {runtimeReply.market_draft.mode !== 'discovery' && <p>Condition: {runtimeReply.market_draft.condition || 'needed'} · Delivery pincode: {runtimeReply.market_draft.postcode || 'needed'}</p>}
          <p className="text-cyan-200">{runtimeReply.message}</p>
        </section>}
        {runtimeReply?.market_result && <section aria-label="Store price comparison" className="space-y-3 text-xs select-text">
          <h2 className="font-semibold text-white">Prices and offers · {runtimeReply.market_result.status}</h2>
          {runtimeReply.market_result.preference_summary && <p className="text-cyan-200">{runtimeReply.market_result.preference_summary}</p>}
          {!!runtimeReply.market_result.recommendations?.length && <section aria-label="Suggestions for your priorities" className="space-y-3">
            <h3 className="font-semibold text-emerald-200">Suggestions for your priorities</h3>
            <p>Based on captured specifications and a few review excerpts. These do not establish overall or camera quality.</p>
            {runtimeReply.market_result.recommendations.map((pick) => <article key={pick.source.listing.url} className="rounded-xl border border-emerald-800 bg-emerald-950/30 p-3 space-y-2">
              <p className="font-semibold">Option {pick.option_number} · {pick.source.listing.title}</p>
              <p>{pick.source.store_id.replaceAll('_', ' ')} · {pick.source.listing.currency} {pick.source.listing.price}</p>
              <p className="font-semibold">Why it is worth considering</p>
              <ul className="list-disc pl-4">{pick.priority_evidence.map((fact) => <li key={fact}>{fact}</li>)}</ul>
              <ul className="list-disc pl-4 text-amber-200">{pick.tradeoffs.map((fact) => <li key={fact}>{fact}</li>)}</ul>
              {pick.advertised_saving && <p>Observed list price: {pick.source.listing.details?.list_price}. Difference from current item price: {pick.source.listing.currency} {pick.advertised_saving}. This does not verify historical selling price.</p>}
              <p className="font-semibold">Public offer conditions</p>
              {pick.source.listing.details?.offer_terms.length ? pick.source.listing.details.offer_terms.map((term) => <p key={term}>{term}</p>) : <p>No public promotion wording was captured.</p>}
              <p>Bank, card, coupon and membership eligibility is unverified. Conditional savings are not deducted from the item price.</p>
              <p className="text-neutral-400">Checked {new Date(pick.source.listing.observed_at).toLocaleTimeString()}</p>
              {safeConversationUrl(pick.source.listing.url) === pick.source.listing.url && <a href={pick.source.listing.url} target="_blank" rel="noreferrer" className="underline text-cyan-200">View evidence source</a>}
              <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${pick.option_number}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Open option {pick.option_number}</button>
            </article>)}
          </section>}
          {runtimeReply.market_result.discovery && <p>Options for {runtimeReply.market_result.discovery.query}. Choose an option with “open option 1”. No exact product or variant is selected yet.{runtimeReply.market_result.max_total ? ` Budget: INR ${runtimeReply.market_result.max_total}.` : ''}</p>}
          {runtimeReply.market_result.requested_identity && <p>{runtimeReply.market_result.requested_identity.brand} {runtimeReply.market_result.requested_identity.model} · {Object.values(runtimeReply.market_result.requested_identity.attributes).join(' · ')}</p>}
          <ul className="space-y-1">{runtimeReply.market_result.store_coverage?.map((store) => <li key={store.store_id} className="rounded bg-neutral-900 p-2">{store.store_id.replaceAll('_', ' ')}: {store.status} · {store.observed_offer_count} offer observations{store.unverified_listing_count ? ` · ${store.unverified_listing_count} listing prices, variant unverified` : ''}</li>)}</ul>
          {runtimeReply.market_result.unverified_listings?.map(({ store_id, listing }, index) => <article key={`${store_id}:${listing.url}`} className="rounded-xl border border-amber-900 bg-neutral-900 p-3 space-y-2">
            {runtimeReply.market_result!.discovery && <p>Option {index + 1}</p>}
            <p className="font-semibold">{store_id.replaceAll('_', ' ')} · {listing.currency} {listing.price}</p>
            <p>{listing.title}</p>
            {listing.details?.offer_terms.map((term) => <p key={term}>Retailer-stated offer: {term} · Eligibility unverified; not deducted.</p>)}
            {runtimeReply.market_result!.max_total && listing.currency === 'INR' && Number(listing.price) > Number(runtimeReply.market_result!.max_total) && <p className="text-amber-200">Item price exceeds your budget.</p>}
            <p className="text-amber-200">{listing.details ? `Product-page item price. Observed stock: ${listing.details.in_stock === true ? 'in stock' : listing.details.in_stock === false ? 'out of stock' : 'unknown'}. Delivery costs and the exact requested variant remain unverified.` : 'Listing price only. Requested model/size, seller, stock and final delivered cost are unverified.'} Excluded from best-price ranking.</p>
            {safeConversationUrl(listing.url) === listing.url && <a href={listing.url} target="_blank" rel="noreferrer" className="text-cyan-300 underline">View listing source</a>}
            {runtimeReply.market_result!.discovery && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${index + 1}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Open option {index + 1}</button>}
          </article>)}
          {runtimeReply.market_result.observed_offers?.map(({ store_id, offer, identity_match, reasons }, index) => <article key={offer.offer_id} className="rounded-xl border border-neutral-700 bg-neutral-900 p-3 space-y-2">
            {runtimeReply.market_result!.discovery && <p>Option {(runtimeReply.market_result!.unverified_listings?.length || 0) + index + 1}</p>}
            <p className="font-semibold text-white">{store_id.replaceAll('_', ' ')} · {offer.currency} {offer.price}</p>
            <p>{offer.identity.brand} {offer.identity.model} · {Object.entries(offer.identity.attributes).map(([key, value]) => `${key}: ${value}`).join(' · ')}</p>
            <p className={identity_match ? 'text-emerald-300' : 'text-amber-300'}>{identity_match ? 'Requested model and variant match' : runtimeReply.market_result!.discovery ? 'Product option; no exact target selected. Excluded from best-price ranking.' : 'Different model or variant — excluded'}</p>
            <p>Seller: {offer.seller} · Stock: {offer.in_stock === null ? 'unknown' : offer.in_stock ? 'in stock' : 'out of stock'}</p>
            <p>Delivery: {offer.shipping === null ? 'unknown' : `${offer.currency} ${offer.shipping}`} · Extra fees: {offer.extra_tax_and_fees === null ? 'unknown' : `${offer.currency} ${offer.extra_tax_and_fees}`}</p>
            <p>Retailer-stated offers: {offer.conditional_discount_note || 'No offer terms captured'}. Eligibility is not checked; conditional bank/card/coupon discounts are not deducted.</p>
            {reasons.length > 0 && <p className="text-amber-200">{reasons.map((reason) => reason.replaceAll('_', ' ')).join(' · ')}</p>}
            <p className="text-neutral-400">Checked {new Date(offer.observed_at).toLocaleTimeString()}</p>
            {safeConversationUrl(offer.url) === offer.url && <a href={offer.url} target="_blank" rel="noreferrer" className="text-cyan-300 underline">View source</a>}
            {runtimeReply.market_result!.discovery && <button type="button" disabled={busy || !analysisConsent} className="ml-3 underline disabled:opacity-40" onClick={() => { const text = `open option ${(runtimeReply.market_result!.unverified_listings?.length || 0) + index + 1}`; if (voice.current?.snapshot().enabled) voice.current.submit(text); else void onAskShopping?.(text) }}>Open option</button>}
            {identity_match && <button type="button" disabled={busy || !analysisConsent} onClick={() => {
              const command = `open offer ${offer.offer_id}`
              if (voice.current?.snapshot().enabled) voice.current.submit(command)
              else void onAskShopping?.(command)
            }} className="ml-3 underline disabled:opacity-40">Open verified offer</button>}
          </article>)}
          <p className="text-neutral-300">{runtimeReply.market_result.message}</p>
          <p className="text-neutral-500">Only configured, checked stores are covered. Missing delivery costs or offer eligibility prevent a final cheapest-price claim.</p>
        </section>}
        <details className="text-xs text-neutral-300 space-y-3">
          <summary className="cursor-pointer font-semibold">Data and privacy · {location.protocol === 'chrome-extension:' ? 'Chrome extension preview' : 'Desktop preview'}</summary>
          <button type="button" className="underline mt-2" onClick={async () => {
            try {
              const notice = await apiClient.getPrivacyNotice()
              setProcessingNotice(`${notice.operator_setup_complete ? `${notice.operator_name} · ${notice.contact_email}` : 'Operator name and public contact are not configured yet. This is a free preview.'} Voice: ${notice.voice_output_provider}. Analysis: ${notice.analysis_provider}; legacy analysis: ${notice.legacy_analysis_provider}${notice.cloud_fallback_enabled ? '; optional cloud fallback configured; separate opt-in required' : ''}. Active-record retention: ${Object.entries(notice.retention_days).map(([key, days]) => `${key.replaceAll('_', ' ')}: ${days} days`).join(', ')}. ${notice.retention_cleanup === 'configured_worker_schedule' ? 'Cleanup requires the configured worker to stay running.' : 'Automatic cleanup scheduler is not configured.'} ${notice.deletion}`)
            } catch (error) { setProcessingNotice(error instanceof Error ? error.message : 'Notice unavailable') }
          }}>Read processing and retention notice</button>
          {processingNotice && <p role="status" className="mt-2 whitespace-pre-wrap select-text">{processingNotice}</p>}
          <p className="mt-2">When you ask, your words and up to four selected product captures—URLs, specs and review excerpts—may go to the configured backend and its local or cloud model. The backend creates an anonymous identity or uses configured sign-in. Shopping conversations and preferences can be stored. Retailer cookies, password fields and payment fields are not read.</p>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Allow shopping analysis" checked={analysisConsent} disabled={erasing}
            onChange={(event) => { stopRecognition(); setConfirmErase(false); onAnalysisConsent?.(event.target.checked) }} />Allow backend and configured model processing for shopping analysis</label>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Allow optional cloud AI fallback" checked={cloudFallbackConsent} disabled={erasing || !analysisConsent}
            onChange={(event) => { voice.current?.stop(); onCloudFallbackConsent?.(event.target.checked) }} />Allow optional cloud AI fallback if local AI fails and the server has a configured provider. Off by default; Inworld voice is a separate provider.</label>
          <label className="flex gap-2 mt-2"><input type="checkbox" aria-label="Allow browser speech" checked={speechConsent} disabled={erasing}
            onChange={(event) => { if (!event.target.checked) { voice.current?.stop(); window.speechSynthesis?.cancel() }; setSpeechConsent(event.target.checked) }} />Allow voice conversation. Local speech recognition receives microphone audio; configured Inworld synthesis receives reply text. After Start, final requests navigate automatically; Saarthi replies aloud and listens again.</label>
          <p className="mt-2">You can withdraw either permission here. Clear removes local conversation and captures; it does not erase stored server records. {location.protocol === 'chrome-extension:' ? 'Reopening the panel resets analysis permission. Execution records remain in extension session memory across worker restarts until the browser session ends.' : 'Closing the app resets these permissions. Navigation step IDs and results stay in memory until app exit to prevent duplicate actions.'}</p>
          <div className="flex gap-2 flex-wrap mt-2">
            <button type="button" className="underline" disabled={erasing || busy} onClick={() => void onCheckUsage?.()}>Check AI usage</button>
            <button type="button" className="underline" disabled={erasing || busy || !onEraseStoredData} onClick={() => setConfirmErase((value) => !value)}>Delete stored shopping data</button>
          </div>
          {confirmErase && <div className="space-y-2 mt-2">
            <p>This removes your shopping sessions, checkpoints, captures, price observations, alerts and owned review summaries from the active database. Identity/authentication and daily usage counters remain. Backups and external model records have separate retention. Other active devices can create new records.</p>
            <button type="button" className="text-red-300 underline" disabled={erasing || busy} onClick={async () => {
              stopRecognition(); setSpeechConsent(false); setErasing(true)
              try { await onEraseStoredData?.() } finally { setErasing(false); setConfirmErase(false) }
            }}>{erasing ? 'Deleting…' : 'Confirm deletion'}</button>
            <button type="button" className="ml-3 underline" disabled={erasing} onClick={() => setConfirmErase(false)}>Cancel</button>
          </div>}
          {privacyStatus && <p role="status" className="mt-2 whitespace-pre-wrap select-text">{privacyStatus}</p>}
          <p className="mt-2 text-neutral-500">Free preview. No paid subscriptions or checkout are enabled.</p>
        </details>
        <div className="text-xs text-neutral-400">
          <button type="button" className="underline" onClick={() => setShowDiagnostic((value) => !value)}>Report a page-reading problem</button>
          {showDiagnostic && <div className="space-y-2 mt-2"><p>Copy this local report to a project issue yourself. It excludes addresses, page text, product/account IDs and secrets. Nothing is uploaded automatically.</p><textarea aria-label="Local page diagnostic" readOnly rows={8} value={diagnosticReport || 'No report available.'} className="w-full rounded bg-neutral-900 p-2 select-text" /></div>}
        </div>
        {analysisError && <p role="alert" className="text-xs text-amber-300">{analysisError}</p>}
        {analysis && <section aria-label="Shopping answer" className="space-y-3 select-text">
          <p className="text-sm text-neutral-100">{analysis.answer}</p>
          <div aria-label="Loaded review filters" className="flex flex-wrap gap-2 text-xs">
            {[1, 2, 3, 4, 5, 0].map((rating) => <button type="button" key={rating} disabled={busy || !analysisConsent} className="underline text-cyan-200 disabled:opacity-40" onClick={() => {
              const command = rating ? `filter ${rating} star reviews` : 'clear review filter'
              if (voice.current?.snapshot().enabled) voice.current.submit(command)
              else void onAskShopping?.(command)
            }}>{rating ? `${rating}-star loaded reviews` : 'Clear review filter'}</button>)}
            <p className="text-neutral-400">Only review cards already loaded on the current page can be filtered. You can also say “filter 1 star reviews”.</p>
          </div>
          {analysis.inference_fallback && <p className="text-xs text-amber-300">{analysis.inference_fallback === 'cloud' ? 'The configured cloud fallback was used for this question.' : 'Local inference was unavailable; captured-fact rules were used.'}</p>}
          {analysis.follow_up && <p className="text-xs text-cyan-300">{analysis.follow_up}</p>}
          {analysis.evidence.map((item) => <article key={item.evidence_id} className="rounded border border-neutral-800 bg-neutral-900 p-3">
            <p className="text-[10px] text-cyan-300">{item.product_title} · {item.kind === 'review' ? `${item.rating} stars · captured excerpt` : item.label}</p>
            <p className="mt-1 text-sm whitespace-pre-wrap">{item.kind === 'review' ? `“${item.value}”` : item.value}</p>
            {item.verified_purchase_observed === true && <p className="text-[10px] text-neutral-400">Page showed a verified-purchase badge</p>}
            <a href={item.source_url} target="_blank" rel="noreferrer" className="text-[10px] text-neutral-500 underline">Source · {new Date(item.observed_at).toLocaleTimeString()}</a>
            {(item.kind === 'spec' || item.kind === 'review') && <button type="button" className="ml-2 text-[10px] text-cyan-300 underline" onClick={async () => {
              const result = await window.electronAPI?.showAnalysisEvidence({
                skill: item.kind === 'spec' ? 'highlight_spec' : 'scroll_to_reviews',
                document_id: item.document_id, source_url: item.source_url,
                spec_key: item.kind === 'spec' ? item.label : null, review_id: item.review_id, expected_text: item.value,
              })
              setVoiceStatus(result?.success ? 'Evidence highlighted on the page.' : result?.error || 'Page highlighting is unavailable.')
            }}>Show on page</button>}
          </article>)}
          {analysis.comparison.length > 0 && <div className="overflow-x-auto"><table className="text-xs w-full"><thead><tr><th className="text-left p-1">Detail</th>{Object.keys(analysis.comparison[0].values).map((id, index) => <th key={id} className="p-1">{analysis.evidence.find((item) => item.product_id === id)?.product_title || `Product ${index + 1}`}</th>)}</tr></thead><tbody>{analysis.comparison.map((row) => <tr key={row.label}><td className="p-1">{row.label}</td>{Object.entries(row.values).map(([id, value]) => <td key={id} className="p-1">{value ?? 'Unknown'}</td>)}</tr>)}</tbody></table></div>}
          {analysis.shortlist.length > 0 && <p className="text-xs text-emerald-300">Observed-price shortlist: {analysis.shortlist.map((id, index) => analysis.evidence.find((item) => item.product_id === id)?.product_title || `Product ${index + 1}`).join(' → ')}</p>}
          {analysis.warnings.map((warning) => <p key={warning} className="text-xs text-amber-300">{warning === 'LOCAL_CAPTURE_FALLBACK' ? 'Captured details only. Reconnect for question-specific analysis.' : warning.startsWith('STALE_') ? 'A saved capture is old. Ask again on that product page to refresh it.' : warning === 'ITEM_PRICE_ONLY_FINAL_TOTAL_UNKNOWN' ? 'The shortlist uses item prices. Delivery charges and the final checkout total may differ.' : warning === 'MIXED_CURRENCIES_NO_CONVERSION' ? 'Prices have different currencies. No currency conversion was applied.' : 'Some price, stock or currency details are missing. Check the source page.'}</p>)}
          <p className="text-[10px] text-neutral-500">{analysis.coverage}</p>
        </section>}
        <details className="space-y-3 text-neutral-400"><summary className="cursor-pointer text-xs">Activity details</summary>
        {/* Request & Understood Intent Section */}
        <section className="rounded-xl border border-neutral-800/90 bg-neutral-900/70 p-3.5 space-y-3">
          <div>
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              <Mic className="h-3 w-3 text-cyan-400" />
              Shopping Question
            </div>
            <p className={`mt-1 text-xs leading-relaxed ${userRequest ? 'font-semibold text-white' : 'font-normal text-neutral-400 italic'}`}>
              {userRequest ? `"${userRequest}"` : 'Start talking and tell Saarthi what you need.'}
            </p>
          </div>

          <div className="pt-2.5 border-t border-neutral-800/80">
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-cyan-400">
              <Compass className="h-3 w-3 text-cyan-400" />
              Understood Intent
            </div>
            <p className="mt-1 text-[11px] text-neutral-400 leading-relaxed font-mono">
              {parsedIntent || (userRequest ? 'Analyzing request...' : 'Awaiting live AI engine connection')}
            </p>
          </div>
        </section>

        {/* Current Observable Action Card */}
        <section className="rounded-xl border border-neutral-800/90 bg-neutral-900/70 p-3.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-1.5 text-[9px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              <Activity className="h-3 w-3 text-cyan-400" />
              Current Action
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
              {runState}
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
                <Loader2 className="h-3.5 w-3.5 animate-spin text-cyan-400 shrink-0" />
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
                    ? navigationRun ? 'Browser action verified' : 'Reply ready'
                    : isFailed
                      ? 'Action could not be completed'
                      : isExecuting
                        ? 'Executing browser action'
                        : 'Awaiting agent task'}
              </span>
            </div>
          </div>
        </section>

        {/* Observable Timeline */}
        <section>
          <div className="mb-2 flex items-center justify-between">
            <h2 className="text-[10px] font-mono uppercase tracking-[0.14em] text-neutral-400">
              Observable Execution Timeline
            </h2>
            {steps.length > 0 && (
              <span className="text-[10px] font-mono text-neutral-500">
                {steps.length} {steps.length === 1 ? 'action' : 'actions'}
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
              {navigationRun ? 'Browser action verified. Tell Saarthi what to change next.' : 'Reply ready. Aap aur kya jaanana chahte hain?'}
            </div>
          </section>
        )}

        {/* Lightweight failure acknowledgement. */}
        {isFailed && (
          <section className="rounded-lg border border-rose-500/30 bg-rose-950/20 px-3 py-2.5 animate-in fade-in duration-300">
            <div className="flex items-center gap-2 text-xs font-medium text-rose-200">
              <AlertTriangle className="h-4 w-4 text-rose-400 shrink-0" />
              Execution stopped; inspect the browser state for details.
            </div>
          </section>
        )}
        </details>
      </div>

      {/* 3. Concise Status & Integration Controls Footer */}
      <footer className="border-t border-neutral-800 bg-neutral-950 p-3 shrink-0 select-none">
        <div className="flex items-center justify-between text-[10px] text-neutral-400 font-mono">
          <div className="flex items-center gap-1.5">
            <span
              className={`h-2 w-2 rounded-full ${
                isExecuting
                  ? 'bg-cyan-400 animate-ping'
                  : isCompleted
                    ? 'bg-emerald-400'
                    : isFailed
                      ? 'bg-rose-400'
                      : 'bg-neutral-500'
              }`}
            />
            <span className="text-neutral-400 uppercase tracking-wider">
              {isExecuting ? 'Observing Browser' : isCompleted ? 'Completed' : isFailed ? 'Failed' : 'Ready'}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <span className="text-[10px] text-neutral-500 font-mono">
              Backend: {backendStatus === 'connected' ? 'Connected' : backendStatus === 'disconnected' ? 'Unavailable' : 'Pending'}
            </span>
            {onSimulateFailure && !isExecuting && (
              <>
                <span className="text-neutral-700">•</span>
                <button
                  type="button"
                  onClick={onSimulateFailure}
                  className="text-neutral-500 hover:text-rose-400 transition-colors"
                  title="Simulate failure state for testing"
                >
                  Test Failure
                </button>
              </>
            )}
          </div>
        </div>
      </footer>
    </aside>
  )
}
