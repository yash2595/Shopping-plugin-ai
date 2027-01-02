/**
 * Vaani ki khaas madad contract types + jawab normalization.
 *
 * Backend parallel ban raha hai, isliye jawab ke field naam thode idhar-udhar
 * ho sakte hain. Yahan har jawab ko ek pakke shape me badla jata hai:
 * jo field backend ne diya wahi dikhega, jo nahi diya wo null/khaali —
 * kuch invent nahi hota. Garbage jawab par null milta hai aur caller
 * imaandaar "jawab samajh nahi aaya" bolta hai, nakli result kabhi nahi.
 */

export type UniqueSection = 'review_trust' | 'price_guardian' | 'form_help' | 'coupon_saathi'

export interface ReviewTrustInput {
  rating: number
  text: string
  /** Backend CapturedReviewInput.verified_purchase — purana naam
   *  `verified` bhejne par extra=forbid se 422 aata tha. */
  verifiedPurchase?: boolean
  /** Backend CapturedReviewInput.reviewed_at (ISO tareekh/samay) —
   *  purana naam `date` bhi 422 deta tha. */
  reviewedAt?: string
}

/** Sanket ki pakkad: 'pakka' sirf jab backend khud high/strong bole,
 *  warna 'shak'. Shak ko pakka banana ilzaam hoga — kabhi nahi. */
export type SignalCertainty = 'pakka' | 'shak'

export interface TrustSignal {
  label: string
  evidence: string
  certainty: SignalCertainty
}

export interface ReviewTrustResult {
  trustScore: number | null
  trustLevel: string
  signals: TrustSignal[]
  limitations: string[]
  spokenText: string
  reviewCount: number | null
}

export type PriceAdvice = 'abhi_lo' | 'ruko' | 'soch_kar' | 'data_kam'

export interface PriceHistoryStats {
  currentPrice: number | null
  lowestPrice: number | null
  highestPrice: number | null
  averagePrice: number | null
  observationCount: number | null
  trackingSince: string | null
}

export interface PriceGuardianResult {
  advice: PriceAdvice
  reasons: string[]
  fakeDiscountSignals: TrustSignal[]
  history: PriceHistoryStats
  spokenText: string
}

export interface PriceAlertResult {
  created: boolean
  duplicate: boolean
  alertId: string | null
  targetPrice: number | null
  message: string
}

export type FormTemplate = 'college' | 'sarkari' | 'general'

export interface FormField {
  fieldId: string
  label: string
  help: string | null
  inputType: string
  required: boolean
  options: string[]
  sensitive: boolean
}

export interface FormSummaryRow {
  fieldId: string
  label: string
  /** Backend masked bhejta hai; frontend phir bhi suraksha jaanch karta hai. */
  maskedValue: string
}

/** Jawab ke baad backend awaiting_field_confirmation par rukta hai:
 *  pending_confirmation me masked jawab + "Sahi hai?" prompt aata hai.
 *  Haan/na confirm-field se jayegi, tabhi jawab final hoga. */
export interface FormPendingConfirmation {
  fieldId: string
  label: string
  /** Backend masked bhejta hai; skip par null. Plain value kabhi nahi. */
  maskedValue: string | null
  skipped: boolean
  prompt: string
}

export interface FormSession {
  id: string
  template: string
  status: string
  currentField: FormField | null
  pendingConfirmation: FormPendingConfirmation | null
  answeredCount: number | null
  totalCount: number | null
  summary: FormSummaryRow[]
  confirmationPhrase: string | null
  submitReady: boolean
  submitted: boolean
  message: string
}

/** Panel ko chahiye wala client shape — apiClient isse pura karta hai,
 *  tests me fixture/mock backend isi shape se jodta hai. */
export interface PageFormFieldPayload {
  field_id: string
  label: string
  input_type: string
  required: boolean
  options: string[]
  help: string | null
}

export type CouponDiscountType = 'percent' | 'flat' | 'cashback'

/** Page se capture hua coupon — jo nahi mila wo khaali, invent nahi. */
export interface CouponInput {
  code?: string
  title?: string
  discountType: CouponDiscountType
  value: number
  valueIsPercent: boolean
  minOrderAmount?: number
  maxDiscountCap?: number
  expiryDate?: string
  expiryText?: string
  termsText?: string
  bankCardCondition?: string
  source?: string
  claimedSaving?: number
}

export type CouponStatus = 'lag_sakta_hai' | 'nahi_lagega' | 'jaankari_adhuri' | 'shak_wala'

export interface CouponResultRow {
  code: string | null
  title: string | null
  source: string | null
  status: CouponStatus
  confidence: string
  /** Turant bachat; cashback isse alag hai, bill abhi kam nahi karta. */
  instantSaving: number | null
  cashbackAmount: number | null
  payableAfter: number | null
  capApplied: boolean
  savingIsEstimate: boolean
  conditions: string[]
  unknowns: string[]
  reasons: string[]
  signals: TrustSignal[]
}

export interface CouponApplyProposal {
  code: string
  expectedSaving: number
  payableAfter: number | null
  confirmationText: string
  confirmationPhrase: string
  /** Hamesha false: confirm ke baad bhi apply user site par khud karega. */
  executed: false
}

export interface CouponAnalysisResult {
  cartAmount: number
  results: CouponResultRow[]
  bestCode: string | null
  bestReason: string
  applyProposal: CouponApplyProposal | null
  spokenText: string
  limitations: string[]
}

export interface UniqueClient {
  reviewTrust: (reviews: ReviewTrustInput[]) => Promise<ReviewTrustResult>
  couponAnalysis: (cartAmount: number, coupons: CouponInput[]) => Promise<CouponAnalysisResult>
  priceGuardian: (listingId: string) => Promise<PriceGuardianResult>
  createPriceGuardianAlert: (listingId: string, targetPrice: number) => Promise<PriceAlertResult>
  startFormSession: (template: FormTemplate) => Promise<FormSession>
  /** Page se padhe fields backend ko bhejkar generic session. */
  startPageFormSession: (fields: PageFormFieldPayload[], sourceUrl: string) => Promise<FormSession>
  getFormSession: (sessionId: string) => Promise<FormSession>
  answerFormField: (sessionId: string, fieldId: string, value: string) => Promise<FormSession>
  /** Optional sawaal khaali chhodna — ye bhi pending confirmation se guzrega. */
  skipFormField: (sessionId: string, fieldId: string) => Promise<FormSession>
  /** Pending jawab par haan (true) / na (false) — POST confirm-field. */
  confirmFormField: (sessionId: string, confirmed: boolean) => Promise<FormSession>
  confirmFormSubmit: (sessionId: string, confirmation: string) => Promise<FormSession>
}

/* ------------------------------------------------------------------ */
/* Normalization helpers                                               */
/* ------------------------------------------------------------------ */

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : null

const text = (value: unknown, max = 1000): string | null => {
  if (typeof value !== 'string') return null
  const cleaned = value.replace(/\s+/g, ' ').trim()
  return cleaned ? cleaned.slice(0, max) : null
}

const num = (value: unknown): number | null => {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() && Number.isFinite(Number(value))) {
    return Number(value)
  }
  return null
}

const firstText = (row: Record<string, unknown>, keys: string[], max = 1000): string | null => {
  for (const key of keys) {
    const found = text(row[key], max)
    if (found) return found
  }
  return null
}

const firstNum = (row: Record<string, unknown>, keys: string[]): number | null => {
  for (const key of keys) {
    const found = num(row[key])
    if (found !== null) return found
  }
  return null
}

const stringList = (value: unknown, maxItems = 20): string[] => {
  if (!Array.isArray(value)) return []
  const rows: string[] = []
  for (const item of value.slice(0, maxItems)) {
    const direct = text(item, 500)
    if (direct) { rows.push(direct); continue }
    const row = asRecord(item)
    const nested = row && firstText(row, ['message', 'label', 'text', 'reason', 'detail'], 500)
    if (nested) rows.push(nested)
  }
  return rows
}

/** Certainty sirf backend ke shabd se: high/strong/pakka/confirmed = pakka,
 *  baaki sab (low/medium/shak/anjaan) = shak. Upgrade kabhi nahi. */
export function normalizeCertainty(value: unknown): SignalCertainty {
  const raw = typeof value === 'string' ? value.trim().toLowerCase() : ''
  return ['pakka', 'high', 'strong', 'confirmed', 'certain', 'pakka_sanket'].includes(raw)
    ? 'pakka' : 'shak'
}

export function normalizeSignals(value: unknown): TrustSignal[] {
  if (!Array.isArray(value)) return []
  const signals: TrustSignal[] = []
  for (const item of value.slice(0, 30)) {
    const direct = text(item, 500)
    if (direct) {
      signals.push({ label: direct, evidence: '', certainty: 'shak' })
      continue
    }
    const row = asRecord(item)
    if (!row) continue
    const label = firstText(row, ['label', 'title', 'message', 'signal', 'name', 'code'], 300)
    if (!label) continue
    signals.push({
      label,
      evidence: firstText(row, ['evidence', 'proof', 'detail', 'saboot', 'example'], 800) || '',
      certainty: normalizeCertainty(row.certainty ?? row.confidence_level ?? row.strength),
    })
  }
  return signals
}

export function normalizeReviewTrust(value: unknown): ReviewTrustResult | null {
  const row = asRecord(value)
  if (!row) return null
  const spoken = firstText(row, ['spoken_text', 'speech_text', 'message', 'summary'], 1000)
  const level = firstText(row, ['trust_level', 'level', 'verdict'], 80)
  const score = firstNum(row, ['trust_score', 'score'])
  if (!spoken && !level && score === null) return null
  return {
    trustScore: score === null ? null : Math.max(0, Math.min(100, Math.round(score))),
    trustLevel: level || 'data_kam',
    signals: normalizeSignals(row.signals ?? row.sanket),
    limitations: stringList(row.limitations ?? row.seema ?? row.warnings),
    spokenText: spoken || '',
    reviewCount: firstNum(row, ['review_count', 'reviews_count', 'sample_size']),
  }
}

const ADVICE_VALUES: PriceAdvice[] = ['abhi_lo', 'ruko', 'soch_kar', 'data_kam']

export function normalizePriceGuardian(value: unknown): PriceGuardianResult | null {
  const row = asRecord(value)
  if (!row) return null
  const rawAdvice = firstText(row, ['advice', 'salah', 'verdict', 'recommendation'], 40)
    ?.toLowerCase().replace(/[\s-]+/g, '_')
  // Anjaan salah ko "abhi lo" kabhi nahi banayenge — data_kam imaandaar hai.
  const advice: PriceAdvice = ADVICE_VALUES.includes(rawAdvice as PriceAdvice)
    ? rawAdvice as PriceAdvice : 'data_kam'
  const spoken = firstText(row, ['spoken_text', 'speech_text', 'message', 'summary'], 1000)
  const reasons = stringList(row.reasons ?? row.wajah)
  if (!spoken && !reasons.length && !rawAdvice) return null
  const historyRow = asRecord(row.history ?? row.history_stats ?? row.stats) || row
  return {
    advice,
    reasons,
    fakeDiscountSignals: normalizeSignals(
      row.fake_discount_signals ?? row.nakli_discount_sanket ?? row.discount_signals),
    history: {
      currentPrice: firstNum(historyRow, ['current_price', 'current', 'price']),
      lowestPrice: firstNum(historyRow, ['lowest_price', 'lowest', 'min_price']),
      highestPrice: firstNum(historyRow, ['highest_price', 'highest', 'max_price']),
      averagePrice: firstNum(historyRow, ['average_price', 'average', 'avg_price']),
      observationCount: firstNum(historyRow, ['observation_count', 'observations', 'count']),
      trackingSince: firstText(historyRow, ['tracking_since', 'since', 'first_seen_at'], 60),
    },
    spokenText: spoken || '',
  }
}

export function normalizePriceAlert(value: unknown): PriceAlertResult | null {
  const row = asRecord(value)
  if (!row) return null
  const status = (firstText(row, ['status'], 60) || '').toLowerCase()
  const duplicate = row.duplicate === true || status === 'duplicate' || status === 'already_exists'
  const created = !duplicate && (row.created === true || status === 'created'
    || typeof row.id === 'string' || typeof row.alert_id === 'string')
  const message = firstText(row, ['message', 'spoken_text', 'speech_text'], 500)
  if (!created && !duplicate && !message) return null
  return {
    created,
    duplicate,
    alertId: firstText(row, ['alert_id', 'id'], 100),
    targetPrice: firstNum(row, ['target_price', 'target']),
    message: message || '',
  }
}

function normalizeFormField(value: unknown): FormField | null {
  const row = asRecord(value)
  if (!row) return null
  const fieldId = firstText(row, ['field_id', 'id', 'key', 'name'], 100)
  const label = firstText(row, ['label', 'question', 'prompt', 'title'], 300)
  if (!fieldId || !label) return null
  const options = stringList(row.options ?? row.choices, 30)
  const sensitive = row.sensitive === true || row.is_sensitive === true
    || /aadhaar|aadhar|otp|password|pin\b|account/i.test(`${fieldId} ${label}`)
  return {
    fieldId,
    label,
    help: firstText(row, ['help', 'hint', 'help_text', 'example'], 400),
    inputType: (firstText(row, ['field_type', 'input_type', 'type'], 30) || 'text').toLowerCase(),
    required: row.required !== false,
    options,
    sensitive,
  }
}

export function normalizeFormSession(value: unknown): FormSession | null {
  const row = asRecord(value)
  if (!row) return null
  const id = firstText(row, ['id', 'session_id'], 100)
  if (!id) return null
  const status = (firstText(row, ['status', 'stage'], 60) || 'in_progress').toLowerCase()
  const summaryRaw = row.summary ?? row.masked_summary ?? row.answers_summary
  const summary: FormSummaryRow[] = []
  if (Array.isArray(summaryRaw)) {
    for (const item of summaryRaw.slice(0, 50)) {
      const entry = asRecord(item)
      if (!entry) continue
      const label = firstText(entry, ['label', 'question', 'field_id', 'field'], 200)
      const masked = firstText(entry, ['masked_value', 'value_masked', 'value', 'answer'], 300)
      // Skip kiye field ka masked_value backend null bhejta hai —
      // row phir bhi summary me rahegi, warna summary khaali dikh
      // kar confirm wala raasta band ho jata tha.
      if (label && (masked || entry.skipped === true)) {
        summary.push({
          fieldId: firstText(entry, ['field_id', 'id', 'field'], 100) || label,
          label,
          maskedValue: masked || 'Khaali chhoda hai',
        })
      }
    }
  } else {
    const summaryRecord = asRecord(summaryRaw)
    if (summaryRecord) {
      for (const [key, entryValue] of Object.entries(summaryRecord).slice(0, 50)) {
        const masked = text(entryValue, 300)
        if (masked) summary.push({ fieldId: key, label: key, maskedValue: masked })
      }
    }
  }
  const progress = asRecord(row.progress) || {}
  const pendingRow = asRecord(row.pending_confirmation)
  const pendingLabel = pendingRow
    && firstText(pendingRow, ['label', 'question', 'field_id', 'field'], 200)
  const pendingConfirmation: FormPendingConfirmation | null = pendingRow && pendingLabel
    ? {
        fieldId: firstText(pendingRow, ['field_id', 'id', 'field'], 100) || pendingLabel,
        label: pendingLabel,
        maskedValue: firstText(pendingRow, ['masked_value', 'value_masked'], 300),
        skipped: pendingRow.skipped === true,
        prompt: firstText(pendingRow, ['prompt_hi', 'prompt', 'question_hi'], 400) || '',
      }
    : null
  return {
    id,
    template: firstText(row, ['template_id', 'template'], 40) || 'general',
    status,
    currentField: normalizeFormField(
      row.current_field ?? row.next_field ?? row.current_question ?? row.field),
    pendingConfirmation,
    answeredCount: firstNum(row, ['answered_count', 'answered'])
      ?? firstNum(progress, ['answered', 'answered_count', 'done']),
    totalCount: firstNum(row, ['total_count', 'total_fields', 'total'])
      ?? firstNum(progress, ['total', 'total_count']),
    summary,
    confirmationPhrase: firstText(row, [
      'confirmation_phrase', 'required_confirmation', 'confirm_phrase', 'confirmation_text',
    ], 120),
    submitReady: row.ready_to_submit === true || row.submit_ready === true
      || status === 'submit_ready' || status === 'ready_to_submit',
    submitted: row.submitted === true || status === 'submitted',
    message: firstText(row, ['note_hi', 'message', 'spoken_text', 'speech_text'], 800) || '',
  }
}

const COUPON_STATUSES: CouponStatus[] = [
  'lag_sakta_hai', 'nahi_lagega', 'jaankari_adhuri', 'shak_wala',
]

function normalizeCouponSignals(value: unknown): TrustSignal[] {
  if (!Array.isArray(value)) return []
  const signals: TrustSignal[] = []
  for (const item of value.slice(0, 10)) {
    const row = asRecord(item)
    if (!row) continue
    const label = firstText(row, ['label_hi', 'label', 'title', 'code'], 300)
    if (!label) continue
    const evidenceRaw = row.evidence
    const evidence = Array.isArray(evidenceRaw)
      ? evidenceRaw.map((entry) => text(entry, 300)).filter(Boolean).join('; ')
      : firstText(row, ['evidence', 'detail_hi', 'detail'], 800) || ''
    const detail = firstText(row, ['detail_hi', 'detail'], 800) || ''
    signals.push({
      label,
      evidence: [detail, evidence ? `Saboot: ${evidence}` : ''].filter(Boolean).join(' '),
      // Shak kabhi pakka nahi banta — sirf backend ka pakka_sanket hi pakka.
      certainty: normalizeCertainty(row.certainty),
    })
  }
  return signals
}

/** Coupon hisaab ka jawab. Garbage par null; bachat invent nahi hoti,
 *  executed hamesha false — backend kuch bhi kahe, apply yahan nahi hua. */
export function normalizeCouponAnalysis(value: unknown): CouponAnalysisResult | null {
  const row = asRecord(value)
  if (!row) return null
  const cartAmount = firstNum(row, ['cart_amount', 'cartAmount'])
  const resultsRaw = row.results
  if (cartAmount === null || cartAmount <= 0 || !Array.isArray(resultsRaw)) return null
  const results: CouponResultRow[] = []
  for (const item of resultsRaw.slice(0, 20)) {
    const entry = asRecord(item)
    if (!entry) return null
    const statusRaw = firstText(entry, ['status'], 40)
    const status: CouponStatus = COUPON_STATUSES.includes(statusRaw as CouponStatus)
      ? statusRaw as CouponStatus : 'jaankari_adhuri'
    const bounded = (amount: number | null) =>
      amount === null || amount < 0 || amount > cartAmount ? null : amount
    results.push({
      code: firstText(entry, ['code'], 100),
      title: firstText(entry, ['title', 'text'], 300),
      source: firstText(entry, ['source'], 200),
      status,
      confidence: firstText(entry, ['confidence'], 40) || 'adhura',
      instantSaving: bounded(firstNum(entry, ['instant_saving', 'actual_saving'])),
      cashbackAmount: bounded(firstNum(entry, ['cashback_amount'])),
      payableAfter: bounded(firstNum(entry, ['payable_after'])),
      capApplied: entry.cap_applied === true,
      savingIsEstimate: entry.saving_is_estimate === true,
      conditions: stringList(entry.conditions_hi ?? entry.conditions, 15),
      unknowns: stringList(entry.unknowns_hi ?? entry.unknowns, 15),
      reasons: stringList(entry.reasons_hi ?? entry.reasons, 10),
      signals: normalizeCouponSignals(entry.signals),
    })
  }
  const proposalRow = asRecord(row.apply_proposal)
  const proposalCode = proposalRow && firstText(proposalRow, ['code'], 100)
  const proposalSaving = proposalRow
    ? firstNum(proposalRow, ['expected_saving']) : null
  // Prastaav sirf tab jab wo code results me lag_sakta_hai ho.
  const applyProposal: CouponApplyProposal | null =
    proposalCode && proposalSaving !== null && proposalSaving >= 0
    && results.some((entry) => entry.code === proposalCode && entry.status === 'lag_sakta_hai')
      ? {
          code: proposalCode,
          expectedSaving: proposalSaving,
          payableAfter: firstNum(proposalRow, ['payable_after']),
          confirmationText: firstText(proposalRow, ['confirmation_text_hi', 'confirmation_text'], 600) || '',
          confirmationPhrase: firstText(proposalRow, ['confirmation_phrase'], 60) || 'HAAN COUPON LAGAO',
          executed: false,
        }
      : null
  const bestCode = firstText(row, ['best_code'], 100)
  return {
    cartAmount,
    results,
    bestCode: bestCode && results.some((entry) => entry.code === bestCode) ? bestCode : null,
    bestReason: firstText(row, ['best_reason_hi', 'best_reason'], 600) || '',
    applyProposal,
    spokenText: firstText(row, ['verdict_hi', 'spoken_text', 'message'], 1500) || '',
    limitations: stringList(row.limitations_hi ?? row.limitations, 10),
  }
}
