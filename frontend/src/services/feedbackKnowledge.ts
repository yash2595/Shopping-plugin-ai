/**
 * Feedback + knowledge UI ke shuddh helpers.
 *
 * Feedback: har assistant jawab par 'Sahi tha' / 'Galat tha'. Galat par
 * correction/reason zaroor hai (backend contract bhi yahi hai) — bina
 * correction ke bhejna yahin ruk jata hai, aadha feedback backend nahi
 * jaata. Consent band ho to kuch bheja hi nahi jaata aur UI saaf bolta hai.
 *
 * Knowledge: 'Apne data me khojo' — jawab source ke saath, na mile to
 * saaf 'nahi mila', retrieval mode imaandaar label ke saath (lexical ko
 * semantic kabhi nahi bola jata).
 */

export type FeedbackVerdict = 'correct' | 'incorrect'

export interface FeedbackCreate {
  verdict: FeedbackVerdict
  route: string
  user_message: string
  assistant_response: string
  correction?: string
  reason?: string
}

export interface FeedbackRead {
  id: string
  verdict: FeedbackVerdict
  route: string
  user_message: string
  assistant_response: string
  correction?: string | null
  reason?: string | null
  created_at?: string
}

export interface KnowledgeHit {
  snippet: string
  score: number
  source: Record<string, unknown>
  match?: 'lexical' | 'semantic' | 'hybrid'
  semantic_score?: number | null
}

/** backend KnowledgeAnswer shape (knowledge_service.py se exact). */
export interface KnowledgeAnswer {
  found: boolean
  answer: string
  hits: KnowledgeHit[]
  retrieval_mode: 'semantic_hybrid' | 'lexical_fallback'
  embedding_provider?: string | null
  embedding_model?: string | null
  fallback_reason?: string | null
  vector_backend?: string
  documents_scanned?: number
  documents_embedded?: number
  documents_stored?: number
  emergency?: boolean
}

const bounded = (value: string, max: number) => value.trim().slice(0, max)

/** Backend BrainRoute enum (schemas/feedback.py) — isse bahar ka
 *  route bhejne par 422 aata hai, isliye anjaan route 'general'
 *  ban jata hai; feedback phir bhi save hota hai, jhootha route
 *  daava nahi banta. */
export const BACKEND_FEEDBACK_ROUTES = [
  'shopping', 'email', 'doctor', 'form', 'reminder', 'bill',
  'travel', 'emergency', 'general', 'shortcut', 'scheduled', 'buyer_guide',
] as const

export function normalizeFeedbackRoute(route: string | null | undefined): string {
  const clean = (route || '').trim().toLowerCase()
  return (BACKEND_FEEDBACK_ROUTES as readonly string[]).includes(clean)
    ? clean : 'general'
}

/**
 * Feedback payload banao ya imaandaar wajah ke saath roko.
 * incorrect par correction ya reason me se kam se kam ek zaroor hai.
 */
export function buildFeedbackPayload(input: {
  verdict: FeedbackVerdict
  route: string
  userMessage: string
  assistantResponse: string
  correction?: string
  reason?: string
}): { payload: FeedbackCreate } | { error: string } {
  const userMessage = bounded(input.userMessage, 2000)
  const assistantResponse = bounded(input.assistantResponse, 4000)
  if (!userMessage || !assistantResponse) {
    return { error: 'Feedback ke liye sawaal aur jawab dono chahiye — ye wala khaali hai, kuch bheja nahi gaya.' }
  }
  const correction = bounded(input.correction || '', 2000)
  const reason = bounded(input.reason || '', 1000)
  if (input.verdict === 'incorrect' && !correction && !reason) {
    return {
      error: 'Galat tha bola hai to sahi jawab ya wajah likhna zaroori hai — bina uske feedback bheja nahi gaya.',
    }
  }
  return {
    payload: {
      verdict: input.verdict,
      route: normalizeFeedbackRoute(input.route),
      user_message: userMessage,
      assistant_response: assistantResponse,
      ...(correction ? { correction } : {}),
      ...(reason ? { reason } : {}),
    },
  }
}

export const FEEDBACK_NO_CONSENT =
  'Analysis ki izaazat band hai, isliye feedback backend ko bheja nahi gaya. Izaazat on karo to bhej sakte ho.'

export const KNOWLEDGE_NO_CONSENT =
  'Analysis ki izaazat band hai, isliye apne data me khoj backend ko bheji nahi gayi. Izaazat on karo to khoj sakte ho.'

/** Retrieval mode ka imaandaar Hinglish label. */
export function retrievalModeLabel(answer: KnowledgeAnswer): string {
  if (answer.retrieval_mode === 'semantic_hybrid') {
    const provider = answer.embedding_provider
      ? ` (${answer.embedding_provider}${answer.embedding_model ? ` · ${answer.embedding_model}` : ''})`
      : ''
    return `Semantic + shabd-milan khoj chali${provider}`
  }
  const reason = answer.fallback_reason === 'no_embedding_provider'
    ? 'embedding provider set nahi hai'
    : answer.fallback_reason === 'provider_error'
      ? 'embedding provider ne jawab nahi diya'
      : answer.fallback_reason === 'no_documents'
        ? 'khojne ke liye data hi nahi hai'
        : answer.fallback_reason || 'wajah backend ne nahi di'
  return `Sirf shabd-milan (lexical) khoj chali, semantic nahi — wajah: ${reason}`
}

/** Ek hit ka source varnan: type + title/retailer + kab capture hua. */
export function knowledgeSourceLabel(hit: KnowledgeHit): string {
  const source = hit.source || {}
  const type = typeof source.type === 'string' ? source.type : 'source'
  const typeLabel = type === 'snapshot'
    ? 'capture kiya product'
    : type === 'price_observation'
      ? 'dekhi hui keemat'
      : type === 'review_summary'
        ? 'reviews ka summary'
        : type
  const title = typeof source.title === 'string' && source.title ? ` — ${source.title}` : ''
  const retailer = typeof source.retailer === 'string' && source.retailer ? ` (${source.retailer})` : ''
  const when = typeof source.captured_at === 'string' && source.captured_at
    ? `, ${new Date(source.captured_at).toLocaleString('en-IN')}`
    : ''
  const match = hit.match === 'semantic'
    ? ' · matlab-milan se mila'
    : hit.match === 'hybrid'
      ? ' · matlab + shabd dono se mila'
      : ' · shabd-milan se mila'
  return `Source: ${typeLabel}${title}${retailer}${when}${match}`
}

/** Knowledge jawab ka panel varnan — na mile to saaf 'nahi mila'. */
export function knowledgeAnswerLabel(answer: KnowledgeAnswer): string {
  if (!answer.found || !answer.hits.length) {
    return 'Nahi mila — aapke capture kiye data me iska grounded jawab nahi hai. Bahar ka gyaan invent nahi karungi.'
  }
  return answer.answer
}
