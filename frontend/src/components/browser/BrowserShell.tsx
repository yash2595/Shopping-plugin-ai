import React, { useState } from 'react'
import { BrowserToolbar } from './BrowserToolbar'
import { BrowserViewport } from './BrowserViewport'
import { SaarthiPanel } from '../saarthi/SaarthiPanel'
import { SaarthiAvatar } from '../saarthi/SaarthiAvatar'
import type { BrowserTab } from '../../types/browser'
import type { AgentEvent, AgentRunState } from '../../types/agentEvents'
import type { BackendConnectionStatus, ShoppingPanelIntegration } from '../../types/assistant'
import type { OrbOverlayBounds } from '../../types/electron'

interface BrowserShellProps extends ShoppingPanelIntegration {
  tabs: BrowserTab[]
  activeTabId: string
  onSelectTab: (tabId: string) => void
  onCloseTab: (tabId: string, e: React.MouseEvent) => void
  onNewTab: () => void
  currentUrl: string
  onNavigate: (newUrl: string) => void
  onRefresh: () => void
  onGoBack?: () => void
  onGoForward?: () => void
  canGoBack?: boolean
  canGoForward?: boolean
  isRefreshing: boolean
  agentEvents: AgentEvent[]
  agentRunState: AgentRunState
  /** Orb/avatar ke liye ledger-saboot se bandhi haalat. */
  orbRunState?: AgentRunState
  onActivateAssistant: () => void
  backendStatus?: BackendConnectionStatus
  onSimulateAgentFailure?: () => void
  onClearExecution: () => void
  isSaarthiPanelOpen: boolean
  onToggleSaarthiPanel: () => void
  onCloseSaarthiPanel?: () => void
  searchQuery?: string
  onSearch?: (query: string) => void
  userRequest?: string
  parsedIntent?: string
  onIdleOrbBoundsChange?: (bounds: OrbOverlayBounds | null) => void
}

export const BrowserShell: React.FC<BrowserShellProps> = ({
  tabs,
  activeTabId,
  onSelectTab,
  onCloseTab,
  onNewTab,
  currentUrl,
  onNavigate,
  onRefresh,
  onGoBack,
  onGoForward,
  canGoBack,
  canGoForward,
  isRefreshing,
  agentEvents,
  agentRunState,
  orbRunState,
  onActivateAssistant,
  backendStatus = 'pending',
  onSimulateAgentFailure,
  onClearExecution,
  isSaarthiPanelOpen,
  onToggleSaarthiPanel,
  onCloseSaarthiPanel,
  searchQuery,
  onSearch,
  userRequest,
  parsedIntent,
  onIdleOrbBoundsChange,
  navigationRun, onPauseNavigation, onResumeNavigation,
  analysisConsent, cloudFallbackConsent, onCloudFallbackConsent, onAnalysisConsent, onEraseStoredData, onCheckUsage, privacyStatus, privacySettings, uniquePanel, reminderBillPanel, travelPanel, diagnosticReport,
  conversation, ledger, refinementChips, emailDraft, emailStage, emailStatus, healthStatus, integrationBusy, healthChips, healthSummary, healthStage, reviewCard, onDismissReviewCard, onDismissEmailDraft, onDismissHealthSummary, runtimeReply, onVoiceListening, analysis, analysisError, onAskShopping, onRestoreShopping, onContinueShopping, onVoiceTurn, onStopShopping, onInterruptShopping,
  brainRoute, workflow, workflowBusy, workflowError, onStartWorkflow, onConfirmWorkflowStep, onCancelWorkflow,
  onSubmitFeedback, onSearchKnowledge, onListFeedback, onLedger, onShortcutsChanged, onSiteRulesChanged, onShortcutLedger,
  shortcutScheduleRefresh, buyerGuideSeed,
}) => {
  const activeTab = tabs.find((t) => t.id === activeTabId) || tabs[0]
  const extensionMode = location.protocol === 'chrome-extension:'
  // Extension me panel band karna dead button tha: shell hamesha
  // panel dikhata tha. Ab band karne par asal side panel band karne
  // ki koshish hoti hai (host sunta hai), aur na band ho to yahi
  // chhota "Vaani kholo" wala hissa dikhta hai — jhootha band nahi.
  const [extensionPanelClosed, setExtensionPanelClosed] = useState(false)
  const closePanel = () => {
    if (extensionMode) {
      setExtensionPanelClosed(true)
      window.dispatchEvent(new Event('vaani:close-side-panel'))
    }
    ;(onCloseSaarthiPanel || onToggleSaarthiPanel)()
  }

  return (
    <div className="flex flex-col h-screen w-screen overflow-hidden bg-neutral-950 antialiased">
      {/* Browser Chrome Toolbar & Tabs */}
      {!extensionMode && <BrowserToolbar
        tabs={tabs}
        activeTabId={activeTabId}
        onSelectTab={onSelectTab}
        onCloseTab={onCloseTab}
        onNewTab={onNewTab}
        currentUrl={currentUrl}
        onNavigate={onNavigate}
        onRefresh={onRefresh}
        onGoBack={onGoBack}
        onGoForward={onGoForward}
        canGoBack={canGoBack}
        canGoForward={canGoForward}
        isRefreshing={isRefreshing}
        isSaarthiPanelOpen={isSaarthiPanelOpen}
        onToggleSaarthiPanel={onToggleSaarthiPanel}
      />}

      {/* Main Browser Window Body: Left Sidebar + Viewport + Right Vaani Panel */}
      <div className="flex flex-1 overflow-hidden relative">
        {/* Central Webpage Viewport */}
        {!extensionMode && <div className="flex-1 h-full overflow-hidden flex flex-col relative bg-white">
          <BrowserViewport
            currentUrl={currentUrl}
            activeTabTitle={activeTab ? activeTab.title : 'Naya tab'}
            layoutVersion={isSaarthiPanelOpen}
            searchQuery={searchQuery}
            onSearch={onSearch}
          />

          {/* VAANI Adaptive Voice Orb (Idle at bottom-right or Centered Listening/Processing overlay) */}
          <SaarthiAvatar
            runState={orbRunState || agentRunState}
            isPanelOpen={isSaarthiPanelOpen}
            onActivate={onActivateAssistant}
            onBoundsChange={onIdleOrbBoundsChange}
          />
        </div>}

        {/* Right VAANI Execution Panel (slides in dynamically when executing, shrinks WebContentsView) */}
        {extensionMode && extensionPanelClosed ? (
          <div className="flex w-full flex-col items-center gap-3 bg-neutral-950 p-6 text-center">
            <p className="text-sm text-neutral-300">Vaani panel band hai.</p>
            <button type="button" className="min-h-11 rounded-lg bg-cyan-700 px-4 py-2 text-sm text-white"
              onClick={() => setExtensionPanelClosed(false)}>
              Vaani kholo
            </button>
          </div>
        ) : (isSaarthiPanelOpen || extensionMode) && (
          <SaarthiPanel
            analysis={analysis}
            navigationRun={navigationRun}
            onPauseNavigation={onPauseNavigation}
            onResumeNavigation={onResumeNavigation}
            analysisConsent={analysisConsent}
            cloudFallbackConsent={cloudFallbackConsent}
            onCloudFallbackConsent={onCloudFallbackConsent}
            onAnalysisConsent={onAnalysisConsent}
            onEraseStoredData={onEraseStoredData}
            onCheckUsage={onCheckUsage}
            privacyStatus={privacyStatus}
            privacySettings={privacySettings}
            uniquePanel={uniquePanel}
            reminderBillPanel={reminderBillPanel}
            travelPanel={travelPanel}
            diagnosticReport={diagnosticReport}
            conversation={conversation}
            ledger={ledger}
            refinementChips={refinementChips}
            emailDraft={emailDraft}
            emailStage={emailStage}
            emailStatus={emailStatus}
            healthStatus={healthStatus}
            integrationBusy={integrationBusy}
            healthChips={healthChips}
            healthSummary={healthSummary}
            healthStage={healthStage}
            reviewCard={reviewCard}
            onDismissReviewCard={onDismissReviewCard}
            onDismissEmailDraft={onDismissEmailDraft}
            onDismissHealthSummary={onDismissHealthSummary}
            runtimeReply={runtimeReply}
            onVoiceListening={onVoiceListening}
            analysisError={analysisError}
            onAskShopping={onAskShopping}
            onRestoreShopping={onRestoreShopping}
            onContinueShopping={onContinueShopping}
            onVoiceTurn={onVoiceTurn}
            onStopShopping={onStopShopping}
            onInterruptShopping={onInterruptShopping}
            brainRoute={brainRoute}
            workflow={workflow}
            workflowBusy={workflowBusy}
            workflowError={workflowError}
            onStartWorkflow={onStartWorkflow}
            onConfirmWorkflowStep={onConfirmWorkflowStep}
            onCancelWorkflow={onCancelWorkflow}
            onSubmitFeedback={onSubmitFeedback}
            onSearchKnowledge={onSearchKnowledge}
            onListFeedback={onListFeedback}
            onLedger={onLedger}
            onShortcutLedger={onShortcutLedger}
            onShortcutsChanged={onShortcutsChanged}
            shortcutScheduleRefresh={shortcutScheduleRefresh}
            buyerGuideSeed={buyerGuideSeed}
            onSiteRulesChanged={onSiteRulesChanged}
            events={agentEvents}
            runState={agentRunState}
            backendStatus={backendStatus}
            onSimulateFailure={onSimulateAgentFailure}
            onClearExecution={onClearExecution}
            onTogglePanel={closePanel}
            onClosePanel={closePanel}
            activeTabTitle={activeTab ? activeTab.title : 'Khula tab'}
            userRequest={userRequest}
            parsedIntent={parsedIntent}
          />
        )}
      </div>
    </div>
  )
}
