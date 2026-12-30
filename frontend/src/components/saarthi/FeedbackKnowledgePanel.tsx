import React, { useRef, useState } from 'react'
import type { ConversationTurn } from '../../types/assistant'
import {
  FEEDBACK_NO_CONSENT,
  KNOWLEDGE_NO_CONSENT,
  knowledgeAnswerLabel,
  knowledgeSourceLabel,
  retrievalModeLabel,
  type FeedbackRead,
  type FeedbackVerdict,
  type KnowledgeAnswer,
} from '../../services/feedbackKnowledge.ts'

export interface FeedbackKnowledgePanelProps {
  conversation?: ConversationTurn[]
  analysisConsent?: boolean
  /** Jawab par feedback bhejo; wapas imaandaar haalat ka message. */
  onSubmitFeedback?: (
    turn: ConversationTurn,
    userMessage: string,
    verdict: FeedbackVerdict,
    correction: string,
  ) => Promise<string>
  /** Apne data me khojo; consent band ho to handler kuch bheje bina sach bole. */
  onSearchKnowledge?: (query: string) => Promise<KnowledgeAnswer>
  onListFeedback?: () => Promise<FeedbackRead[]>
  /** Settings me sirf khoj + purana feedback, baat-cheet list nahi. */
  compact?: boolean
}

/**
 * Feedback + knowledge, plain Hinglish me, maujooda panel design bhasha me.
 * Har assistant jawab par 'Sahi tha' / 'Galat tha'; galat par correction
 * likhne ki jagah. Consent band ho to saaf likha hai kuch bheja nahi gaya.
 * Knowledge khoj jawab source ke saath deti hai, na mile to 'nahi mila'.
 */
export const FeedbackKnowledgePanel: React.FC<FeedbackKnowledgePanelProps> = ({
  conversation = [],
  analysisConsent = false,
  onSubmitFeedback,
  onSearchKnowledge,
  onListFeedback,
  compact = false,
}) => {
  const [corrections, setCorrections] = useState<Record<string, string>>({})
  const [feedbackStatus, setFeedbackStatus] = useState<Record<string, string>>({})
  const [feedbackBusy, setFeedbackBusy] = useState<string | null>(null)
  const [feedbackSent, setFeedbackSent] = useState<Record<string, boolean>>({})
  const [knowledgeQuery, setKnowledgeQuery] = useState('')
  const [knowledgeBusy, setKnowledgeBusy] = useState(false)
  const [knowledgeAnswer, setKnowledgeAnswer] = useState<KnowledgeAnswer | null>(null)
  const [knowledgeError, setKnowledgeError] = useState('')
  const [pastFeedback, setPastFeedback] = useState<FeedbackRead[] | null>(null)
  const [pastFeedbackError, setPastFeedbackError] = useState('')

  const assistantTurns = conversation
    .map((turn, index) => ({ turn, index }))
    .filter(({ turn }) => turn.role === 'assistant')
    .slice(-4)
  const userMessageBefore = (index: number): string => {
    for (let i = index - 1; i >= 0; i--) {
      if (conversation[i].role === 'user') return conversation[i].text
    }
    return ''
  }

  const submitRef = useRef(false)
  const submit = async (turn: ConversationTurn, index: number, verdict: FeedbackVerdict) => {
    // Ek jawab par raay ek hi baar jayegi — bhej diya to button band.
    if (!onSubmitFeedback || feedbackBusy || submitRef.current || feedbackSent[turn.id]) return
    submitRef.current = true
    setFeedbackBusy(turn.id)
    try {
      const message = await onSubmitFeedback(
        turn, userMessageBefore(index), verdict, corrections[turn.id] || '')
      setFeedbackStatus((rows) => ({ ...rows, [turn.id]: message }))
      // Izaazat band ho ya correction baaki ho to kuch gaya hi nahi —
      // tab dobara koshish khuli rehti hai; asal bhej par hi band hoga.
      if (/bhej diya/.test(message) && !/nahi/.test(message)) {
        setFeedbackSent((rows) => ({ ...rows, [turn.id]: true }))
      }
    } catch (error) {
      setFeedbackStatus((rows) => ({
        ...rows,
        [turn.id]: `Feedback nahi gaya — ${error instanceof Error ? error.message : 'backend jawab nahi aaya'}`,
      }))
    } finally {
      submitRef.current = false
      setFeedbackBusy(null)
    }
  }

  const search = async () => {
    const query = knowledgeQuery.trim()
    if (!query || knowledgeBusy || !onSearchKnowledge) return
    setKnowledgeBusy(true)
    setKnowledgeError('')
    try {
      setKnowledgeAnswer(await onSearchKnowledge(query))
    } catch (error) {
      setKnowledgeAnswer(null)
      setKnowledgeError(error instanceof Error ? error.message : 'Khoj nahi ho payi, dobara try karo.')
    } finally {
      setKnowledgeBusy(false)
    }
  }

  const loadPast = async () => {
    if (!onListFeedback) return
    setPastFeedbackError('')
    try {
      setPastFeedback(await onListFeedback())
    } catch (error) {
      setPastFeedbackError(error instanceof Error ? error.message : 'Purana feedback nahi mila.')
    }
  }

  return (
    <section
      aria-label="Feedback aur apne data me khoj"
      className="rounded-xl border border-teal-900 bg-teal-950/20 p-3 space-y-3 select-text"
    >
      {!compact && assistantTurns.length > 0 && (
        <div className="space-y-2">
          <p className="font-semibold text-teal-200">Mera jawab sahi tha?</p>
          {!analysisConsent && <p className="text-neutral-400">{FEEDBACK_NO_CONSENT}</p>}
          {assistantTurns.map(({ turn, index }) => (
            <div key={turn.id} className="rounded-lg border border-teal-900/60 p-2 space-y-1.5">
              <p className="text-neutral-300 whitespace-pre-wrap">{turn.text}</p>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={feedbackBusy === turn.id || !onSubmitFeedback || !!feedbackSent[turn.id]}
                  className="rounded-lg bg-teal-800 px-2.5 py-1 text-[11px] text-white disabled:opacity-40"
                  onClick={() => void submit(turn, index, 'correct')}
                >
                  Sahi tha
                </button>
                <button
                  type="button"
                  disabled={feedbackBusy === turn.id || !onSubmitFeedback || !!feedbackSent[turn.id]}
                  className="rounded-lg bg-neutral-800 px-2.5 py-1 text-[11px] text-white disabled:opacity-40"
                  onClick={() => void submit(turn, index, 'incorrect')}
                >
                  Galat tha
                </button>
              </div>
              <input
                type="text"
                aria-label="Galat tha to sahi jawab ya wajah likho"
                value={corrections[turn.id] || ''}
                placeholder="Galat tha to sahi jawab / wajah yahan likho (zaroori hai)"
                className="w-full rounded-lg border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[11px] text-white placeholder:text-neutral-500"
                onChange={(event) => setCorrections((rows) => ({ ...rows, [turn.id]: event.target.value }))}
              />
              {feedbackStatus[turn.id] && (
                <p role="status" className="text-teal-100">{feedbackStatus[turn.id]}</p>
              )}
            </div>
          ))}
        </div>
      )}

      <div className="space-y-2">
        <p className="font-semibold text-teal-200">Apne data me khojo</p>
        <p className="text-neutral-400">
          Aapke page se liye products, keematein aur reviews ke saar me khojti hoon —
          jawab source ke saath milega, na mile to saaf bolungi nahi mila.
        </p>
        {!analysisConsent && <p className="text-neutral-400">{KNOWLEDGE_NO_CONSENT}</p>}
        <div className="flex gap-2">
          <input
            type="text"
            aria-label="Apne data me khojo"
            value={knowledgeQuery}
            placeholder="Jaise: ghadi ki keemat kya thi?"
            className="min-w-0 flex-1 rounded-lg border border-neutral-700 bg-neutral-900 px-2 py-1.5 text-[11px] text-white placeholder:text-neutral-500"
            onChange={(event) => setKnowledgeQuery(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); void search() } }}
          />
          <button
            type="button"
            disabled={knowledgeBusy || !knowledgeQuery.trim() || !onSearchKnowledge}
            className="rounded-lg bg-teal-800 px-3 py-1.5 text-[11px] text-white disabled:opacity-40"
            onClick={() => void search()}
          >
            {knowledgeBusy ? 'Khoj rahi hoon…' : 'Khojo'}
          </button>
        </div>
        {knowledgeError && <p role="alert" className="text-amber-300">{knowledgeError}</p>}
        {knowledgeAnswer && (
          <div className="space-y-1.5">
            {knowledgeAnswer.emergency && (
              <p className="text-rose-200">
                Ye emergency lag rahi hai — pehle turant 112 ya 108 par call karo.
              </p>
            )}
            <p className="whitespace-pre-wrap text-neutral-200">
              {knowledgeAnswerLabel(knowledgeAnswer)}
            </p>
            {knowledgeAnswer.found && knowledgeAnswer.hits.map((hit, index) => (
              <p key={index} className="text-neutral-400">
                {hit.snippet}
                <span className="block text-teal-200">{knowledgeSourceLabel(hit)}</span>
              </p>
            ))}
            <p className="text-neutral-400">
              {retrievalModeLabel(knowledgeAnswer)}
              {typeof knowledgeAnswer.documents_scanned === 'number'
                ? ` · ${knowledgeAnswer.documents_scanned} records dekhe`
                : ''}
            </p>
          </div>
        )}
      </div>

      {onListFeedback && (
        <div className="space-y-1.5">
          <button
            type="button"
            className="underline text-teal-200"
            onClick={() => void loadPast()}
          >
            Mera diya purana feedback dekho
          </button>
          {pastFeedbackError && <p role="alert" className="text-amber-300">{pastFeedbackError}</p>}
          {pastFeedback && (pastFeedback.length === 0
            ? <p className="text-neutral-400">Abhi tak koi feedback diya hi nahi hai.</p>
            : (
              <ul className="space-y-1">
                {pastFeedback.slice(0, 5).map((row) => (
                  <li key={row.id} className="text-neutral-300">
                    {row.verdict === 'correct' ? 'Sahi tha' : 'Galat tha'} · {row.route} — {row.user_message}
                    {row.correction ? <span className="block text-neutral-400">Sahi jawab: {row.correction}</span> : null}
                    {row.reason ? <span className="block text-neutral-400">Wajah: {row.reason}</span> : null}
                  </li>
                ))}
              </ul>
            ))}
        </div>
      )}
    </section>
  )
}
