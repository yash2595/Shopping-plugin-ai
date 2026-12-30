import React, { useEffect, useId, useRef, useState } from 'react'
import {
  brainSourceLabel,
  memoryUsedLabel,
  WORKFLOW_STATUS_LABELS,
  type BrainRouteResponse,
  type WorkflowRead,
} from '../../types/workflow.ts'
import {
  ACCOUNT_DELETE_CONFIRMATION,
  CONSENT_EMPTY_MESSAGE,
  EXPORT_TRUNCATION_NOTE,
  MEMORY_EMPTY_MESSAGE,
  MEMORY_USED_EXPLANATION,
  accountDeleteBlockReason,
  accountDeleteConfirmationHint,
  brainSourcePlainLabel,
  canDeleteAccount,
  consentEventLabel,
  deletionSummaryLines,
  demoModeLabel,
  formatSimpleDate,
  humanizeKey,
  isAccountDeleteConfirmation,
  memoryConsentLabel,
  memoryExpiryLabel,
  memoryKindLabel,
  memorySourceLabel,
  validateMemoryEdit,
  workflowStatusPlainLabel,
} from '../../utils/privacySettings.ts'
import {
  integrationsStatusLines,
  type IntegrationsStatus,
} from '../../types/integrations.ts'

/**
 * Privacy / memory settings ke type — backend contract
 * (backend/app/schemas/privacy.py + memory.py) se milte-julte naam.
 * Parent ke types/privacy.ts se jodne ke liye ye yahan local rakhe hain;
 * shape wahi hai jo backend bhejta hai, extra field aaye to ignore hoga.
 */

export interface ConsentEvent {
  id: string
  consent_type: 'memory' | 'cloud_processing' | 'page_capture' | string
  action: 'granted' | 'revoked' | string
  previous_enabled?: boolean
  new_enabled?: boolean
  delete_existing?: boolean
  deleted_count?: number | null
  source?: string
  policy_version?: string | null
  created_at: string
}

export interface MemoryItem {
  id: string
  kind: 'preference' | 'conversation_summary' | string
  key: string
  value: string
  source?: 'user' | 'assistant' | 'system' | string
  created_at: string
  updated_at?: string
  expires_at?: string | null
  last_used_at?: string | null
  pii_masked?: string[]
}

export interface MemoryConsent {
  memory_enabled: boolean
  consented_at?: string | null
  updated_at?: string | null
  deleted_memories?: number
}

export interface AccountDeletionResult {
  deleted: boolean
  deleted_counts?: Record<string, number>
  external_identity_provider_account_deleted?: boolean
  notice?: string
}

/** Health/brain ki haalat — jo field mile wahi dikhega, baaki imaandaar "nahi mili". */
export interface HealthBrainInfo {
  provider?: string | null
  model?: string | null
  demo_mode?: boolean
  mock_mode?: boolean
  brain_source?: string | null
  memory_enabled?: boolean | null
  memory_used?: boolean | null
  workflow_status?: string | null
  status?: string | null
}

export interface PrivacyMemorySettingsProps {
  /** Izaazat ka record, naye se purana (parent page karke deta hai). */
  consentEvents?: ConsentEvent[]
  /** Consent record aur hai kya — hai to "Aur dikhao" dikhega. */
  consentHasMore?: boolean
  /** Consent record kul kitna hai, agar pata ho. */
  consentTotal?: number
  /** Save ki hui yaadein. */
  memories?: MemoryItem[]
  /** Yaadon ki izaazat ki haalat; null matlab haalat abhi nahi mili. */
  memoryConsent?: MemoryConsent | null
  /** Brain/health ki haalat (demo mode, provider, workflow status). */
  healthBrainInfo?: HealthBrainInfo | null
  /**
   * Email/booking provider haalat (GET /health integrations se, sanitize
   * ki hui). null matlab haalat mili nahi — juda hone ka andaza nahi.
   * Secret/host yahan kabhi nahi aata, key mangna/dalna bhi nahi hai.
   */
  integrationsStatus?: IntegrationsStatus | null
  /** Aakhri jawab kisne samjha / yaad lagi ya nahi — imaandaar label ke liye. */
  brainRoute?: BrainRouteResponse | null
  /** Chal raha ya aakhri workflow, uski haalat dikhane ke liye. */
  workflow?: WorkflowRead | null
  /** Demo/mock mode hai to saaf label dikhega. */
  demoMode?: boolean
  /** Account delete ho chuka ho to uska result/notice yahan dikhega. */
  accountDeletionResult?: AccountDeletionResult | null
  /** Parent ki status line (aria-live me sunai degi). */
  status?: string
  /** Parent ki error line. */
  error?: string
  /** Koi bhi kaam chal raha ho to saare control band. */
  busy?: boolean
  exportBusy?: boolean
  consentBusy?: boolean
  memoryBusy?: boolean
  deleteBusy?: boolean
  /**
   * Callbacks: Promise resolve hone ka matlab hai kaam asal me ho gaya
   * (file download ho gayi, yaad mit gayi...). Reject ho to wajah yahi
   * screen par dikhegi. Callback na diya ho to woh button band rahega.
   */
  onExport?: () => void | Promise<void>
  onLoadMoreConsent?: () => void | Promise<void>
  /** enabled=false par deleteExisting batata hai purani yaadein bhi mitani hain ya nahi. */
  onMemoryConsentChange?: (
    enabled: boolean,
    deleteExisting: boolean,
  ) => void | Promise<void>
  onUpdateMemory?: (memoryId: string, value: string) => void | Promise<void>
  onDeleteMemory?: (memoryId: string) => void | Promise<void>
  onDeleteAllMemories?: () => void | Promise<void>
  /** confirmation hamesha exact DELETE_MY_ACCOUNT hoga, warna ye chalega hi nahi. */
  onDeleteAccount?: (confirmation: string) => void | Promise<void>
}

const buttonClass =
  'rounded-lg bg-cyan-700 px-3 py-1.5 text-xs text-white disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300'
const quietButtonClass =
  'rounded-lg bg-neutral-800 px-3 py-1.5 text-xs text-neutral-100 disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300'
const dangerButtonClass =
  'rounded-lg bg-rose-800 px-3 py-1.5 text-xs text-white disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-rose-300'
const inputClass =
  'w-full rounded-lg border border-neutral-700 bg-neutral-900 px-3 py-2 text-xs text-white placeholder:text-neutral-500 disabled:opacity-40 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300'

function Section({
  title,
  purpose,
  danger = false,
  children,
}: {
  title: string
  purpose: string
  danger?: boolean
  children: React.ReactNode
}) {
  return (
    <section
      aria-label={title}
      className={`rounded-xl border p-3 space-y-2 ${
        danger
          ? 'border-rose-900 bg-rose-950/20'
          : 'border-neutral-800 bg-neutral-900/70'
      }`}
    >
      <div>
        <h3
          className={`font-semibold ${danger ? 'text-rose-200' : 'text-neutral-100'}`}
        >
          {title}
        </h3>
        <p className="mt-0.5 text-neutral-400">{purpose}</p>
      </div>
      {children}
    </section>
  )
}

/**
 * Privacy aur meri yaadein — ek saaf Settings hissa.
 *
 * Ye component khud koi API nahi bulata: parent data props se deta hai aur
 * har action callback se hota hai. Khatarnak kaam (yaad mitana, saari
 * yaadein mitana, account mitana) bina saaf confirm ke kabhi nahi chalta,
 * aur account delete ke liye exact shabd type karna padta hai.
 */
export const PrivacyMemorySettings: React.FC<PrivacyMemorySettingsProps> = ({
  consentEvents = [],
  consentHasMore = false,
  consentTotal,
  memories = [],
  memoryConsent = null,
  healthBrainInfo = null,
  integrationsStatus = null,
  brainRoute = null,
  workflow = null,
  demoMode = false,
  accountDeletionResult = null,
  status,
  error,
  busy = false,
  exportBusy = false,
  consentBusy = false,
  memoryBusy = false,
  deleteBusy = false,
  onExport,
  onLoadMoreConsent,
  onMemoryConsentChange,
  onUpdateMemory,
  onDeleteMemory,
  onDeleteAllMemories,
  onDeleteAccount,
}) => {
  const idPrefix = useId().replace(/:/g, '')
  const [pendingAction, setPendingAction] = useState<string | null>(null)
  const [localNotice, setLocalNotice] = useState('')
  const [localError, setLocalError] = useState('')

  // Yaad band karne ke do raaste: sirf istemal band, ya purani bhi mitao.
  const [consentOffStep, setConsentOffStep] = useState<
    'closed' | 'choose' | 'confirm-delete-existing'
  >('closed')

  const [editingMemoryId, setEditingMemoryId] = useState<string | null>(null)
  const [editDraft, setEditDraft] = useState('')
  const [confirmDeleteMemoryId, setConfirmDeleteMemoryId] =
    useState<string | null>(null)
  const [confirmDeleteAll, setConfirmDeleteAll] = useState(false)

  // Account delete: 0 = band, 1 = shabd type karo, 2 = antim confirm.
  const [deleteStep, setDeleteStep] = useState<0 | 1 | 2>(0)
  const [typedConfirmation, setTypedConfirmation] = useState('')
  const deleteInputRef = useRef<HTMLInputElement | null>(null)
  const finalConfirmRef = useRef<HTMLButtonElement | null>(null)

  useEffect(() => {
    if (deleteStep === 1) deleteInputRef.current?.focus()
    if (deleteStep === 2) finalConfirmRef.current?.focus()
  }, [deleteStep])

  const anyBusy = busy || pendingAction !== null
  const isExportBusy = exportBusy || pendingAction === 'export'
  const isConsentBusy = consentBusy || pendingAction === 'consent-more'
  const isMemoryBusy =
    memoryBusy ||
    (pendingAction !== null && pendingAction.startsWith('memory'))
  const isDeleteBusy = deleteBusy || pendingAction === 'account-delete'

  /** Callback chalao; resolve = ho gaya, reject = wajah yahi dikhao. */
  const runAction = async (
    action: string,
    callback: (() => void | Promise<void>) | undefined,
    successNotice: string,
    afterSuccess?: () => void,
  ) => {
    if (!callback || anyBusy) return
    setPendingAction(action)
    setLocalError('')
    setLocalNotice('')
    try {
      await callback()
      setLocalNotice(successNotice)
      afterSuccess?.()
    } catch (actionError) {
      setLocalError(
        actionError instanceof Error
          ? actionError.message
          : 'Ye kaam nahi ho paya. Dobara koshish karo.',
      )
    } finally {
      setPendingAction(null)
    }
  }

  const memoryEnabled = memoryConsent?.memory_enabled
  const demoLabel =
    demoModeLabel(demoMode) ||
    demoModeLabel(healthBrainInfo?.demo_mode) ||
    demoModeLabel(healthBrainInfo?.mock_mode) ||
    demoModeLabel(healthBrainInfo?.provider) ||
    demoModeLabel(healthBrainInfo?.brain_source)

  const brainLine = brainRoute
    ? brainSourceLabel(brainRoute)
    : brainSourcePlainLabel(
        healthBrainInfo?.brain_source,
        healthBrainInfo?.provider,
      )
  const memoryLine = brainRoute
    ? memoryUsedLabel(brainRoute)
    : typeof healthBrainInfo?.memory_used === 'boolean'
      ? healthBrainInfo.memory_used
        ? 'Aakhri jawab me purani yaad istemal hui thi'
        : 'Aakhri jawab me purani yaad istemal nahi hui thi'
      : memoryConsentLabel(memoryEnabled ?? healthBrainInfo?.memory_enabled)
  const workflowLine = workflow
    ? `${workflow.goal} — ${WORKFLOW_STATUS_LABELS[workflow.status]}`
    : workflowStatusPlainLabel(healthBrainInfo?.workflow_status)

  const deleteFlowState = {
    started: deleteStep >= 1,
    typedConfirmation,
    finalConfirmed: deleteStep === 2,
  }
  const deleteHint = accountDeleteConfirmationHint(typedConfirmation)
  const accountDeleted = accountDeletionResult?.deleted === true

  const resetDeleteFlow = () => {
    setDeleteStep(0)
    setTypedConfirmation('')
  }

  const editCheck = validateMemoryEdit(editDraft)

  return (
    <section
      aria-label="Privacy aur meri yaadein"
      className="space-y-3 text-xs select-text"
    >
      <div>
        <h2 className="text-sm font-semibold text-white">
          Privacy aur meri yaadein
        </h2>
        <p className="mt-0.5 text-neutral-400">
          Aapka data, aapki izaazat aur Vaani ki yaadein — sab yahan
          dekh sakte hain, badal sakte ho aur mita sakte ho.
        </p>
      </div>

      <div aria-live="polite" className="min-h-4">
        {(status || localNotice) && (
          <p role="status" className="text-cyan-200">
            {status || localNotice}
          </p>
        )}
      </div>
      {(error || localError) && (
        <p role="alert" className="text-amber-300">
          {error || localError}
        </p>
      )}

      {/* 1. Mera data — export */}
      <Section
        title="Mera data"
        purpose="Vaani ke paas aapka jo data hai, uski ek copy apne paas rakho."
      >
        <p className="text-neutral-300">{EXPORT_TRUNCATION_NOTE}</p>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={buttonClass}
            disabled={anyBusy || isExportBusy || !onExport}
            onClick={() =>
              void runAction(
                'export',
                onExport,
                'Aapke data ki JSON file download kar di gayi hai.',
              )
            }
          >
            {isExportBusy
              ? 'File bana rahi hoon…'
              : 'Mera data download karo'}
          </button>
          {!onExport && (
            <span className="text-neutral-400">
              Download abhi is screen se juda nahi hai.
            </span>
          )}
        </div>
      </Section>

      {/* 2. Izaazat ka record */}
      <Section
        title="Izaazat ka record"
        purpose="Kab, kis cheez ki izaazat di ya hatayi — iska poora record yahan hai."
      >
        {consentEvents.length === 0 ? (
          <p className="text-neutral-300">{CONSENT_EMPTY_MESSAGE}</p>
        ) : (
          <>
            <p className="text-neutral-400">
              {consentEvents.length} record dikh rahe hain
              {typeof consentTotal === 'number'
                ? ` (kul ${consentTotal})`
                : ''}
              .
            </p>
            <ol className="space-y-1">
              {consentEvents.map((event) => (
                <li
                  key={event.id}
                  className="rounded-lg bg-neutral-950/60 px-2 py-1.5 text-neutral-200"
                >
                  {consentEventLabel(event)}
                </li>
              ))}
            </ol>
          </>
        )}
        {consentHasMore && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              className={quietButtonClass}
              disabled={anyBusy || isConsentBusy || !onLoadMoreConsent}
              onClick={() =>
                void runAction(
                  'consent-more',
                  onLoadMoreConsent,
                  'Izaazat ke aur record dikha diye gaye hain.',
                )
              }
            >
              {isConsentBusy ? 'La rahi hoon…' : 'Aur dikhao'}
            </button>
            {!onLoadMoreConsent && (
              <span className="text-neutral-400">
                Aur record hain, par laana abhi is screen se juda nahi hai.
              </span>
            )}
          </div>
        )}
      </Section>

      {/* 3. Meri yaadein */}
      <Section
        title="Meri yaadein"
        purpose="Vaani aapki jo pasand aur baaton ka saar yaad rakhti hai, wo yahan hai."
      >
        <p className="text-neutral-300">{MEMORY_USED_EXPLANATION}</p>
        <p className="text-neutral-300">{memoryConsentLabel(memoryEnabled)}</p>
        {memoryConsent?.consented_at && memoryEnabled && (
          <p className="text-neutral-400">
            Izaazat di thi: {formatSimpleDate(memoryConsent.consented_at)}
          </p>
        )}

        <div className="flex flex-wrap items-center gap-2">
          <input
            id={`${idPrefix}-memory-consent`}
            type="checkbox"
            role="switch"
            aria-checked={memoryEnabled === true}
            className="h-4 w-4 shrink-0 accent-cyan-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-cyan-300"
            checked={memoryEnabled === true}
            disabled={
              anyBusy || isMemoryBusy || !memoryConsent || !onMemoryConsentChange
            }
            onChange={(event) => {
              if (event.target.checked) {
                setConsentOffStep('closed')
                void runAction(
                  'memory-consent-on',
                  () => onMemoryConsentChange?.(true, false),
                  'Yaadein chalu kar di gayi hain.',
                )
              } else {
                // Band karne se pehle do raaste saaf dikhao, turant band mat karo.
                setConsentOffStep('choose')
              }
            }}
          />
          <label
            htmlFor={`${idPrefix}-memory-consent`}
            className="font-medium text-neutral-100"
          >
            Yaadein istemal karne ki izaazat{' '}
            {memoryEnabled === true
              ? '(chalu hai)'
              : memoryEnabled === false
                ? '(band hai)'
                : '(haalat nahi mili)'}
          </label>
        </div>
        {!memoryConsent && (
          <p className="text-neutral-400">
            Haalat milte hi ye switch chalega — andaze se chalu ya band nahi
            dikha rahi hoon.
          </p>
        )}
        {memoryConsent && !onMemoryConsentChange && (
          <p className="text-neutral-400">
            Izaazat badalna abhi is screen se juda nahi hai.
          </p>
        )}

        {consentOffStep === 'choose' && (
          <div
            role="group"
            aria-label="Yaadein band karne ke do raaste"
            className="space-y-2 rounded-lg border border-amber-800 bg-amber-950/30 p-2"
          >
            <p className="font-semibold text-amber-200">
              Yaadein band karne ke do raaste hain — kaunsa chahiye?
            </p>
            <p className="text-neutral-200">
              Pehla raasta: sirf istemal band hoga, purani yaadein save
              rahengi aur baad me chalu karne par phir kaam aayengi. Dusra
              raasta: istemal band hone ke saath purani yaadein bhi mit
              jayengi aur wapas nahi aayengi.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className={buttonClass}
                disabled={anyBusy || isMemoryBusy}
                onClick={() =>
                  void runAction(
                    'memory-consent-off-keep',
                    () => onMemoryConsentChange?.(false, false),
                    'Yaadon ka istemal band kar diya hai. Purani yaadein save hain, istemal nahi hongi.',
                    () => setConsentOffStep('closed'),
                  )
                }
              >
                Sirf istemal band karo, yaadein rehne do
              </button>
              <button
                type="button"
                className={dangerButtonClass}
                disabled={anyBusy || isMemoryBusy}
                onClick={() => setConsentOffStep('confirm-delete-existing')}
              >
                Istemal band karo aur purani yaadein bhi mitao
              </button>
              <button
                type="button"
                className={quietButtonClass}
                disabled={anyBusy || isMemoryBusy}
                onClick={() => setConsentOffStep('closed')}
              >
                Rehne do, chalu rakho
              </button>
            </div>
          </div>
        )}

        {consentOffStep === 'confirm-delete-existing' && (
          <div
            role="group"
            aria-label="Purani yaadein mitane ka confirm"
            className="space-y-2 rounded-lg border border-rose-800 bg-rose-950/30 p-2"
          >
            <p className="font-semibold text-rose-200">
              Pakka? Istemal band hoga aur saari purani yaadein mit jayengi.
            </p>
            <p className="text-neutral-200">
              Miti hui yaadein wapas nahi aayengi. Sirf istemal band karna hai
              to wapas jaakar pehla raasta chuno.
            </p>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                className={dangerButtonClass}
                disabled={anyBusy || isMemoryBusy}
                onClick={() =>
                  void runAction(
                    'memory-consent-off-delete',
                    () => onMemoryConsentChange?.(false, true),
                    'Yaadon ka istemal band kar diya hai aur purani yaadein mita di gayi hain.',
                    () => setConsentOffStep('closed'),
                  )
                }
              >
                Haan, band karo aur purani yaadein mita do
              </button>
              <button
                type="button"
                className={quietButtonClass}
                disabled={anyBusy || isMemoryBusy}
                onClick={() => setConsentOffStep('choose')}
              >
                Wapas
              </button>
            </div>
          </div>
        )}

        {memories.length === 0 ? (
          <p className="text-neutral-300">{MEMORY_EMPTY_MESSAGE}</p>
        ) : (
          <>
            <p className="text-neutral-400">
              Kul {memories.length} yaad{memories.length === 1 ? '' : 'ein'}{' '}
              save hain.
              {memoryEnabled === false
                ? ' Izaazat band hai, isliye ye jawab me istemal nahi hoti.'
                : ''}
            </p>
            <ul className="space-y-2">
              {memories.map((memory) => {
                const isEditing = editingMemoryId === memory.id
                const isConfirmingDelete =
                  confirmDeleteMemoryId === memory.id
                const editUnchanged =
                  editCheck.trimmedValue === memory.value.trim()
                return (
                  <li
                    key={memory.id}
                    className="space-y-1.5 rounded-lg bg-neutral-950/60 p-2"
                  >
                    <p className="font-medium text-neutral-100">
                      {memoryKindLabel(memory.kind)} · {humanizeKey(memory.key)}
                    </p>
                    {isEditing ? (
                      <div className="space-y-1.5">
                        <label
                          htmlFor={`${idPrefix}-edit-${memory.id}`}
                          className="text-neutral-300"
                        >
                          Yaad badlo
                        </label>
                        <textarea
                          id={`${idPrefix}-edit-${memory.id}`}
                          className={inputClass}
                          rows={3}
                          autoFocus
                          value={editDraft}
                          disabled={anyBusy || isMemoryBusy}
                          aria-invalid={!editCheck.ok}
                          onChange={(event) => setEditDraft(event.target.value)}
                          onKeyDown={(event) => {
                            if (event.key === 'Escape') {
                              setEditingMemoryId(null)
                              setEditDraft('')
                            }
                          }}
                        />
                        {!editCheck.ok && (
                          <p role="alert" className="text-amber-300">
                            {editCheck.message}
                          </p>
                        )}
                        {editCheck.ok && editUnchanged && (
                          <p className="text-neutral-400">
                            Abhi koi badlav nahi hai.
                          </p>
                        )}
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            className={buttonClass}
                            disabled={
                              anyBusy ||
                              isMemoryBusy ||
                              !editCheck.ok ||
                              editUnchanged ||
                              !onUpdateMemory
                            }
                            onClick={() =>
                              void runAction(
                                `memory-update-${memory.id}`,
                                () =>
                                  onUpdateMemory?.(
                                    memory.id,
                                    editCheck.trimmedValue,
                                  ),
                                'Yaad badal di gayi hai.',
                                () => {
                                  setEditingMemoryId(null)
                                  setEditDraft('')
                                },
                              )
                            }
                          >
                            {pendingAction === `memory-update-${memory.id}`
                              ? 'Save kar rahi hoon…'
                              : 'Save karo'}
                          </button>
                          <button
                            type="button"
                            className={quietButtonClass}
                            disabled={anyBusy || isMemoryBusy}
                            onClick={() => {
                              setEditingMemoryId(null)
                              setEditDraft('')
                            }}
                          >
                            Rehne do
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p className="whitespace-pre-wrap text-neutral-200">
                        {memory.value}
                      </p>
                    )}
                    <p className="text-neutral-400">
                      Bani: {formatSimpleDate(memory.created_at)} ·{' '}
                      {memoryExpiryLabel(memory.expires_at)}
                      {memory.source
                        ? ` · ${memorySourceLabel(memory.source)}`
                        : ''}
                      {memory.last_used_at
                        ? ` · Aakhri baar istemal: ${formatSimpleDate(memory.last_used_at)}`
                        : ''}
                    </p>
                    {memory.pii_masked && memory.pii_masked.length > 0 && (
                      <p className="text-neutral-400">
                        Is yaad me kuch private jaankari chhupayi gayi thi:{' '}
                        {memory.pii_masked.map(humanizeKey).join(', ')}.
                      </p>
                    )}
                    {!isEditing && !isConfirmingDelete && (
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          className={quietButtonClass}
                          disabled={anyBusy || isMemoryBusy || !onUpdateMemory}
                          aria-label={`${humanizeKey(memory.key)} wali yaad badlo`}
                          onClick={() => {
                            setEditingMemoryId(memory.id)
                            setEditDraft(memory.value)
                            setConfirmDeleteMemoryId(null)
                          }}
                        >
                          Badlo
                        </button>
                        <button
                          type="button"
                          className={quietButtonClass}
                          disabled={anyBusy || isMemoryBusy || !onDeleteMemory}
                          aria-label={`${humanizeKey(memory.key)} wali yaad mitao`}
                          onClick={() => setConfirmDeleteMemoryId(memory.id)}
                        >
                          Mitao
                        </button>
                      </div>
                    )}
                    {isConfirmingDelete && (
                      <div
                        role="group"
                        aria-label="Yaad mitane ka confirm"
                        className="space-y-1.5 rounded-lg border border-rose-800 bg-rose-950/30 p-2"
                      >
                        <p className="text-rose-200">
                          Pakka ye yaad mita dein? Miti hui yaad wapas nahi
                          aayegi.
                        </p>
                        <div className="flex flex-wrap items-center gap-2">
                          <button
                            type="button"
                            className={dangerButtonClass}
                            disabled={anyBusy || isMemoryBusy}
                            onClick={() =>
                              void runAction(
                                `memory-delete-${memory.id}`,
                                () => onDeleteMemory?.(memory.id),
                                'Yaad mita di gayi hai.',
                                () => setConfirmDeleteMemoryId(null),
                              )
                            }
                          >
                            {pendingAction === `memory-delete-${memory.id}`
                              ? 'Mita rahi hoon…'
                              : 'Haan, mita do'}
                          </button>
                          <button
                            type="button"
                            className={quietButtonClass}
                            disabled={anyBusy || isMemoryBusy}
                            onClick={() => setConfirmDeleteMemoryId(null)}
                          >
                            Nahi, rehne do
                          </button>
                        </div>
                      </div>
                    )}
                  </li>
                )
              })}
            </ul>
            {!confirmDeleteAll ? (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={dangerButtonClass}
                  disabled={anyBusy || isMemoryBusy || !onDeleteAllMemories}
                  onClick={() => setConfirmDeleteAll(true)}
                >
                  Saari yaadein mitao
                </button>
                {!onDeleteAllMemories && (
                  <span className="text-neutral-400">
                    Saari yaadein mitana abhi is screen se juda nahi hai.
                  </span>
                )}
              </div>
            ) : (
              <div
                role="group"
                aria-label="Saari yaadein mitane ka confirm"
                className="space-y-1.5 rounded-lg border border-rose-800 bg-rose-950/30 p-2"
              >
                <p className="font-semibold text-rose-200">
                  Pakka saari {memories.length} yaadein mita dein?
                </p>
                <p className="text-neutral-200">
                  Saari pasand aur baaton ke saar mit jayenge aur wapas nahi
                  aayenge. Izaazat ki haalat isse nahi badlegi.
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className={dangerButtonClass}
                    disabled={anyBusy || isMemoryBusy}
                    onClick={() =>
                      void runAction(
                        'memory-delete-all',
                        onDeleteAllMemories,
                        'Saari yaadein mita di gayi hain.',
                        () => setConfirmDeleteAll(false),
                      )
                    }
                  >
                    {pendingAction === 'memory-delete-all'
                      ? 'Mita rahi hoon…'
                      : 'Haan, saari mita do'}
                  </button>
                  <button
                    type="button"
                    className={quietButtonClass}
                    disabled={anyBusy || isMemoryBusy}
                    onClick={() => setConfirmDeleteAll(false)}
                  >
                    Nahi, rehne do
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </Section>

      {/* 4. Email/booking account ki haalat — imaandaar, bina secret ke */}
      <Section
        title="Email aur booking account"
        purpose="Kaunsa account asal me juda hai aur kaunsa abhi juda nahi hai, wo yahan saaf likha hai — koi jhootha daava nahi, aur koi key yahan nahi dalti."
      >
        <ul className="list-disc space-y-1 pl-4 text-neutral-200">
          {integrationsStatusLines(integrationsStatus).map((line) => (
            <li key={line.key} className={line.connected ? 'text-emerald-200' : undefined}>
              <span className="font-medium">{line.label}:</span> {line.message}
            </li>
          ))}
          {demoLabel && <li className="text-amber-200">{demoLabel}</li>}
        </ul>
        <div className="space-y-1 border-t border-neutral-800 pt-2 text-neutral-300">
          <p>
            <span className="text-neutral-400">Samajhne wala (brain):</span>{' '}
            {brainLine}
            {healthBrainInfo?.model && !demoLabel
              ? ` · Model: ${healthBrainInfo.model}`
              : ''}
          </p>
          <p>
            <span className="text-neutral-400">Yaad:</span> {memoryLine}
          </p>
          <p>
            <span className="text-neutral-400">Workflow:</span> {workflowLine}
          </p>
          {healthBrainInfo?.status && (
            <p>
              <span className="text-neutral-400">Sehat (health):</span>{' '}
              {humanizeKey(healthBrainInfo.status)}
            </p>
          )}
        </div>
      </Section>

      {/* 5. Account delete — sabse neeche, alag khatra hissa */}
      <Section
        title="Account mitana (khatra)"
        purpose="Ye sabse bada kadam hai — account mitne ke baad data wapas nahi aayega."
        danger
      >
        {accountDeleted ? (
          <div className="space-y-1.5" aria-live="polite">
            <p className="font-semibold text-rose-200">
              Account mita diya gaya hai.
            </p>
            {accountDeletionResult?.notice && (
              <p className="text-neutral-200">
                {accountDeletionResult.notice}
              </p>
            )}
            <ul className="list-disc space-y-0.5 pl-4 text-neutral-200">
              {deletionSummaryLines(
                accountDeletionResult?.deleted_counts,
              ).map((line) => (
                <li key={line}>{line}</li>
              ))}
              <li>
                Bahari identity account (jaise login wali service ka account)
                nahi mita hai — wo wahan alag se mitana hoga.
              </li>
            </ul>
          </div>
        ) : (
          <>
            <p className="text-neutral-200">Account mitane par ye mitega:</p>
            <ul className="list-disc space-y-0.5 pl-4 text-neutral-200">
              <li>Saari yaadein — pasand aur baaton ke saar</li>
              <li>Baaton aur shopping ka record</li>
              <li>Workflow record aur pasand/settings</li>
              <li>Izaazat ka record aur Vaani ke andar ki pehchan</li>
            </ul>
            <p className="text-neutral-200">
              Ye <strong>nahi</strong> mitega: bahari identity account (jaise
              login wali service ka account) — use wahan alag se mitana hoga.
              Backup me padi purani copy bhi turant nahi mit ti, wo apni
              retention ke hisaab se jaati hai.
            </p>
            {accountDeletionResult?.notice && (
              <p role="status" className="text-amber-200">
                {accountDeletionResult.notice}
              </p>
            )}

            {deleteStep === 0 && (
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className={dangerButtonClass}
                  disabled={anyBusy || isDeleteBusy || !onDeleteAccount}
                  onClick={() => setDeleteStep(1)}
                >
                  Account mitana hai
                </button>
                {!onDeleteAccount && (
                  <span className="text-neutral-400">
                    Account mitana abhi is screen se juda nahi hai.
                  </span>
                )}
              </div>
            )}

            {deleteStep === 1 && (
              <div className="space-y-1.5">
                <label
                  htmlFor={`${idPrefix}-delete-confirmation`}
                  className="text-neutral-100"
                >
                  Pakka karne ke liye exact shabd{' '}
                  <strong>{ACCOUNT_DELETE_CONFIRMATION}</strong> type karo
                </label>
                <input
                  id={`${idPrefix}-delete-confirmation`}
                  ref={deleteInputRef}
                  type="text"
                  className={inputClass}
                  value={typedConfirmation}
                  disabled={anyBusy || isDeleteBusy}
                  autoComplete="off"
                  autoCapitalize="characters"
                  spellCheck={false}
                  aria-invalid={
                    typedConfirmation.length > 0 &&
                    !isAccountDeleteConfirmation(typedConfirmation)
                  }
                  aria-describedby={`${idPrefix}-delete-hint`}
                  placeholder={ACCOUNT_DELETE_CONFIRMATION}
                  onChange={(event) =>
                    setTypedConfirmation(event.target.value)
                  }
                  onKeyDown={(event) => {
                    if (
                      event.key === 'Enter' &&
                      isAccountDeleteConfirmation(typedConfirmation)
                    ) {
                      event.preventDefault()
                      setDeleteStep(2)
                    }
                    if (event.key === 'Escape') resetDeleteFlow()
                  }}
                />
                <p
                  id={`${idPrefix}-delete-hint`}
                  aria-live="polite"
                  className={
                    deleteHint ? 'text-amber-300' : 'text-emerald-300'
                  }
                >
                  {deleteHint ||
                    'Shabd sahi hai. Aage badho dabao, phir antim confirm aayega.'}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className={dangerButtonClass}
                    disabled={
                      anyBusy ||
                      isDeleteBusy ||
                      !isAccountDeleteConfirmation(typedConfirmation)
                    }
                    onClick={() => setDeleteStep(2)}
                  >
                    Aage badho
                  </button>
                  <button
                    type="button"
                    className={quietButtonClass}
                    disabled={anyBusy || isDeleteBusy}
                    onClick={resetDeleteFlow}
                  >
                    Rehne do
                  </button>
                </div>
              </div>
            )}

            {deleteStep === 2 && (
              <div
                role="group"
                aria-label="Account mitane ka antim confirm"
                className="space-y-1.5 rounded-lg border border-rose-800 bg-rose-950/40 p-2"
              >
                <p className="font-semibold text-rose-200">
                  Antim confirm: pakka account mita dein?
                </p>
                <p className="text-neutral-200">
                  {accountDeleteBlockReason(deleteFlowState) ||
                    'Haan dabate hi account aur upar likha saara data mit jayega. Ye wapas nahi aayega.'}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    ref={finalConfirmRef}
                    className={dangerButtonClass}
                    disabled={
                      anyBusy || isDeleteBusy || !canDeleteAccount(deleteFlowState)
                    }
                    onClick={() =>
                      void runAction(
                        'account-delete',
                        () => onDeleteAccount?.(typedConfirmation),
                        'Account mita diya gaya hai.',
                        resetDeleteFlow,
                      )
                    }
                  >
                    {isDeleteBusy
                      ? 'Account mita rahi hoon…'
                      : 'Haan, account mita do'}
                  </button>
                  <button
                    type="button"
                    className={quietButtonClass}
                    disabled={anyBusy || isDeleteBusy}
                    onClick={resetDeleteFlow}
                  >
                    Nahi, rehne do
                  </button>
                </div>
              </div>
            )}
          </>
        )}
      </Section>
    </section>
  )
}
