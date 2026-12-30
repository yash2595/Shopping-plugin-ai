import React from 'react'
import { slotsLabel } from '../../services/brainTurn.ts'
import { maskSecrets } from '../../utils/secretMask.ts'
import {
  brainSourceLabel,
  fallbackReasonLabel,
  memoryUsedLabel,
  pauseCodeLabel,
  isWaitingExternal,
  waitingConfirmationStep,
  DANGEROUS_ACTION_LABELS,
  PENDING_TOOL_LABELS,
  WORKFLOW_STATUS_LABELS,
  WORKFLOW_STEP_STATUS_LABELS,
  isTerminalWorkflow,
  type BrainRouteResponse,
  type WorkflowRead,
} from '../../types/workflow.ts'

export interface WorkflowPanelProps {
  brainRoute?: BrainRouteResponse | null
  workflow?: WorkflowRead | null
  workflowBusy?: boolean
  workflowError?: string
  /** Sirf retry: auto workflow fail ho jaye to wahi plan dobara chalana. */
  onStartWorkflow?: () => void
  /** Confirmation gate par haan/na — backend confirm API se juda hai. */
  onConfirmStep?: (stepId: string, approved: boolean) => void
  /** Chal raha workflow band karna — backend cancel API se juda hai. */
  onCancelWorkflow?: () => void
}

const stepStatusClass = (status: string): string =>
  status === 'done'
    ? 'text-emerald-300'
    : status === 'failed' || status === 'cancelled'
      ? 'text-rose-300'
      : status === 'waiting_confirmation' || status === 'waiting_external'
        ? 'text-amber-300'
        : status === 'running'
          ? 'text-cyan-300'
          : 'text-neutral-400'

/**
 * Brain/orchestration white-box: Vaani ne kya samjha, kis source se
 * samjha (model ya rules — imaandaari se), yaad lagi ya nahi, workflow ke
 * steps kis haalat me hain, aur kahan ruka hai. Confirmation gate par saaf
 * Haan/Nahi ka raasta hai; bina haan khatarnak action kabhi nahi hota.
 */
export const WorkflowPanel: React.FC<WorkflowPanelProps> = ({
  brainRoute,
  workflow,
  workflowBusy = false,
  workflowError,
  onStartWorkflow,
  onConfirmStep,
  onCancelWorkflow,
}) => {
  if (!brainRoute && !workflow && !workflowError) return null
  const gateStep = waitingConfirmationStep(workflow)
  const workflowActive = !!workflow && !isTerminalWorkflow(workflow.status)
  const pendingCommands = (workflow?.pending_actions || []).filter(
    (action) => action.status === 'pending',
  )

  return (
    <section
      aria-label="Vaani brain aur workflow"
      className="rounded-xl border border-violet-900 bg-violet-950/20 p-3 space-y-2 select-text"
    >
      <p className="font-semibold text-violet-200">Vaani kya samjhi, kya kar rahi hai</p>

      {brainRoute && (
        <div className="space-y-1">
          <p>
            <span className="text-neutral-400">Aapne kaha:</span> {maskSecrets(brainRoute.heard)}
          </p>
          <p>
            <span className="text-neutral-400">Samjha:</span> {maskSecrets(brainRoute.understood)}
          </p>
          <p>
            <span className="text-neutral-400">Raasta:</span> {brainRoute.route} ·{' '}
            {brainRoute.intent}
            {brainRoute.emergency ? ' · EMERGENCY — ye sabse pehle hai' : ''}
            {brainRoute.active_flow_overridden
              ? ' · chal raha kaam rok kar ye pehle liya gaya'
              : ''}
          </p>
          <p>
            <span className="text-neutral-400">Kisne samjha:</span>{' '}
            {brainSourceLabel(brainRoute)}
            {fallbackReasonLabel(brainRoute)
              ? ` (${fallbackReasonLabel(brainRoute)})`
              : ''}
          </p>
          <p>
            <span className="text-neutral-400">Yaad:</span>{' '}
            {memoryUsedLabel(brainRoute)}
          </p>
          {brainRoute.reason && (
            <p>
              <span className="text-neutral-400">Kyun:</span> {brainRoute.reason}
            </p>
          )}
          {slotsLabel(brainRoute.slots) && (
            <p>
              <span className="text-neutral-400">Samjhe hue points:</span>{' '}
              {slotsLabel(brainRoute.slots)}
            </p>
          )}
          {!!brainRoute.actions?.length && (
            <p>
              <span className="text-neutral-400">Page par kaam:</span>{' '}
              {brainRoute.actions
                .map((action) => action.ordinal ? `${action.tool} (number ${action.ordinal})` : action.tool)
                .join(', ')}
            </p>
          )}
          {brainRoute.negated && (
            <p className="text-amber-200">
              Aapne mana kiya hai — isliye koi action nahi chalaya gaya.
            </p>
          )}
          {brainRoute.correction && (
            <p className="text-neutral-300">Ye pichli baat ki correction samjhi gayi hai.</p>
          )}
          {brainRoute.clarification_question && (
            <p className="text-cyan-200">
              Pehle ye poochh rahi hoon: {brainRoute.clarification_question}
            </p>
          )}
          {brainRoute.plan && brainRoute.plan.steps.length > 0
            && !brainRoute.clarification_question && (
            <div>
              <p className="text-neutral-300">
                Plan ({brainRoute.plan.steps.length} steps) — jo kaam aapne manga
                hai, wo apne aap chalega; khatarnak step par pehle haan/na poochhungi:
              </p>
              <ol className="list-decimal pl-4 space-y-0.5">
                {brainRoute.plan.steps.map((step) => (
                  <li key={step.step_id}>
                    {step.title}
                    {step.requires_confirmation || step.dangerous_action
                      ? ' — is par pehle aapse haan/na poochhungi'
                      : ''}
                  </li>
                ))}
              </ol>
            </div>
          )}
          {onStartWorkflow && !workflowActive
            && (workflowError || (workflow && isTerminalWorkflow(workflow.status))) && (
            <button
              type="button"
              disabled={workflowBusy}
              className="rounded-lg bg-violet-800 px-3 py-1.5 text-xs text-white disabled:opacity-40"
              onClick={onStartWorkflow}
            >
              {workflowBusy ? 'Workflow bana rahi hoon…' : 'Retry: ye plan workflow me dobara chalao'}
            </button>
          )}
          {workflowActive && (
            <p className="text-neutral-400">
              Ek workflow pehle se chal raha hai — naya chalane se pehle use poora
              hone do ya band karo.
            </p>
          )}
        </div>
      )}

      {workflow && (
        <div className="space-y-1 border-t border-violet-900/60 pt-2">
          <p>
            <span className="text-neutral-400">Workflow:</span> {workflow.goal}
          </p>
          <p>
            <span className="text-neutral-400">Haalat:</span>{' '}
            {WORKFLOW_STATUS_LABELS[workflow.status]}
            {pauseCodeLabel(workflow.pause_code)
              ? ` — ${pauseCodeLabel(workflow.pause_code)}`
              : ''}
          </p>
          <ol className="space-y-1">
            {workflow.steps.map((step) => (
              <li key={step.step_id}>
                <span className={stepStatusClass(step.status)}>
                  {WORKFLOW_STEP_STATUS_LABELS[step.status]}:
                </span>{' '}
                {step.title}
                {step.dangerous_action
                  ? ` (${DANGEROUS_ACTION_LABELS[step.dangerous_action] || step.dangerous_action})`
                  : ''}
                {step.attempts > 0 ? ` · koshish ${step.attempts}` : ''}
                {step.detail && (
                  <span className="block pl-3 text-neutral-400">{step.detail}</span>
                )}
                {step.error_code && (
                  <span className="block pl-3 text-rose-300">
                    Dikkat ka code: {step.error_code}
                  </span>
                )}
              </li>
            ))}
          </ol>
          {(isWaitingExternal(workflow.status)
            || workflow.steps.some((step) => isWaitingExternal(step.status))) && (
            <p className="text-amber-200">
              Command gaya hai, report baaki hai — ho gaya nahi hai. Browser wala
              kaam karke asal result report hoga, tabhi step aage badhega.
            </p>
          )}
          {pendingCommands.length > 0 && (
            <p className="text-cyan-200">
              Browser me karne wale {pendingCommands.length} command baaki hain:{' '}
              {pendingCommands
                .map((action) => PENDING_TOOL_LABELS[action.tool] || action.tool)
                .join(', ')}
              . Vaani inhe screen par karke server ko asal result report karegi.
            </p>
          )}
          {gateStep && (
            <div
              aria-label="Pakki haan wala gate"
              className="rounded-lg border border-amber-800 bg-amber-950/30 p-2 space-y-2"
            >
              <p className="font-semibold text-amber-200">
                Ruko — is par aapki haan/na chahiye
              </p>
              <p>
                {gateStep.title}
                {gateStep.dangerous_action
                  ? ` (${DANGEROUS_ACTION_LABELS[gateStep.dangerous_action] || gateStep.dangerous_action})`
                  : ''}
                . Bina aapki saaf haan ke ye kabhi nahi hoga. Nahi kaho to
                workflow surakshit band ho jayega aur action nahi hoga.
              </p>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={workflowBusy || !onConfirmStep}
                  className="rounded-lg bg-amber-700 px-3 py-1.5 text-xs text-white disabled:opacity-40"
                  onClick={() => onConfirmStep?.(gateStep.step_id, true)}
                >
                  Haan, karo
                </button>
                <button
                  type="button"
                  disabled={workflowBusy || !onConfirmStep}
                  className="rounded-lg bg-neutral-800 px-3 py-1.5 text-xs text-white disabled:opacity-40"
                  onClick={() => onConfirmStep?.(gateStep.step_id, false)}
                >
                  Nahi, rehne do
                </button>
              </div>
            </div>
          )}
          {workflowActive && onCancelWorkflow && (
            <button
              type="button"
              disabled={workflowBusy}
              className="underline text-rose-200 disabled:opacity-40"
              onClick={onCancelWorkflow}
            >
              Workflow band karo
            </button>
          )}
        </div>
      )}

      {workflowError && (
        <p role="alert" className="text-amber-300">
          {workflowError}
        </p>
      )}
    </section>
  )
}
