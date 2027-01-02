/**
 * Vaani ki khaas madad panel ki shuddh (pure) logic — koi network/DOM nahi,
 * taaki har hissa test ho sake. Panel sirf dikhata hai, faisle yahan hote
 * hain: paste kiye reviews padhna, Hinglish phrase pehchanna, plain
 * labels, PII ki extra suraksha masking, galti ka Hinglish matlab.
 */

import type {
  CouponInput, CouponStatus, PriceAdvice, ReviewTrustInput,
  SignalCertainty, UniqueSection,
} from '../types/unique.ts'

export const MAX_REVIEWS = 50
export const MAX_REVIEW_TEXT = 2000

export const UNIQUE_SECTION_LABELS: Record<UniqueSection, { title: string; purpose: string }> = {
  review_trust: {
    title: 'Review par bharosa',
    purpose: 'Reviews asli lagte hain ya shak hai — saboot ke saath jaancho, bina kisi par ilzaam lagaye.',
  },
  price_guardian: {
    title: 'Daam ka rakshak',
    purpose: 'Abhi lo, ruko ya soch kar lo — purane daam dekh kar salah, aur daam girne par alert.',
  },
  form_help: {
    title: 'Form bharne me madad',
    purpose: 'College, sarkari ya aam form — ek-ek sawaal bade saaf aksharon me, submit se pehle pakki jaanch.',
  },
  coupon_saathi: {
    title: 'Coupon ka hisaab',
    purpose: 'Kaunsa coupon asal me kitna bachayega — cap, min order, expiry aur chhupi shart saboot ke saath. Coupon lagana aapke haath me hai, Vaani kharidta/payment nahi karta.',
  },
}

/* ------------------------------------------------------------------ */
/* Paste kiye reviews padhna                                           */
/* ------------------------------------------------------------------ */

export interface ParsedReviews {
  reviews: ReviewTrustInput[]
  /** Rating bina wali lines jo chhodi gayi — ginti imaandaari se dikhegi. */
  skipped: number
}

/**
 * Har line ek review. Rating in roopon me chalega:
 * "5 - bahut acha", "5 star: acha", "4★ theek hai", "3/5 average",
 * "5 stars, verified, battery achi" (verified shabd ho to verifiedPurchase=true).
 * Rating bina wali line guess nahi hogi — skipped me ginti hogi.
 */
export function parsePastedReviews(raw: string): ParsedReviews {
  const reviews: ReviewTrustInput[] = []
  let skipped = 0
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim()
    if (!trimmed) continue
    const match = /^([1-5])\s*(?:\/\s*5|stars?|★|\*)\s*[-–—:.,)]?\s*(.+)$/i.exec(trimmed)
      || /^([1-5])\s*[-–—:.)]\s*(.+)$/i.exec(trimmed)
    if (!match) { skipped++; continue }
    const body = match[2].trim()
    if (!body) { skipped++; continue }
    const verified = /\bverified\b/i.test(body)
    const cleaned = body.replace(/\bverified\b[, ]*/i, '').trim() || body
    reviews.push({
      rating: Number(match[1]),
      text: cleaned.slice(0, MAX_REVIEW_TEXT),
      ...(verified ? { verifiedPurchase: true } : {}),
    })
    if (reviews.length >= MAX_REVIEWS) break
  }
  return { reviews, skipped }
}

export function validateReviews(reviews: ReviewTrustInput[]): string | null {
  if (!reviews.length) {
    return 'Pehle reviews daalo — har line me rating aur review likho, jaise "5 - battery bahut achi hai". Kuch bheja nahi gaya.'
  }
  if (reviews.length > MAX_REVIEWS) {
    return `Ek baar me zyada se zyada ${MAX_REVIEWS} reviews jaanch sakte hain. Kuch bheja nahi gaya.`
  }
  for (const review of reviews) {
    if (!Number.isInteger(review.rating) || review.rating < 1 || review.rating > 5) {
      return 'Har review ki rating 1 se 5 ke beech honi chahiye. Kuch bheja nahi gaya.'
    }
    if (!review.text.trim() || review.text.length > MAX_REVIEW_TEXT) {
      return 'Ek review khaali ya bahut lamba hai. Use theek karke dobara try karo — kuch bheja nahi gaya.'
    }
    if (review.reviewedAt !== undefined
      && !Number.isFinite(Date.parse(review.reviewedAt))) {
      return 'Ek review ki tareekh samajh nahi aayi. Tareekh theek karke dobara try karo — kuch bheja nahi gaya.'
    }
  }
  return null
}

/* ------------------------------------------------------------------ */
/* Plain Hinglish labels                                               */
/* ------------------------------------------------------------------ */

export function certaintyLabel(certainty: SignalCertainty): string {
  return certainty === 'pakka' ? 'Pakka sanket' : 'Shak hai'
}

export function trustLevelLabel(level: string): string {
  const key = level.trim().toLowerCase().replace(/[\s-]+/g, '_')
  const labels: Record<string, string> = {
    high: 'Bharosa zyada hai',
    zyada: 'Bharosa zyada hai',
    medium: 'Bharosa beech ka hai',
    beech: 'Bharosa beech ka hai',
    low: 'Bharosa kam hai, dhyaan do',
    kam: 'Bharosa kam hai, dhyaan do',
    data_kam: 'Data kam hai, pakka kehna mushkil hai',
    insufficient_data: 'Data kam hai, pakka kehna mushkil hai',
  }
  return labels[key] || level
}

export function adviceLabel(advice: PriceAdvice): string {
  const labels: Record<PriceAdvice, string> = {
    abhi_lo: 'Abhi le sakte ho',
    ruko: 'Abhi ruko, daam gir sakta hai',
    soch_kar: 'Soch kar lo',
    data_kam: 'Data kam hai, pakki salah nahi de sakti',
  }
  return labels[advice]
}

export function formatRupee(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return 'pata nahi'
  return `₹${Math.round(value).toLocaleString('en-IN')}`
}

/* ------------------------------------------------------------------ */
/* PII extra suraksha: backend masked bhejta hai, phir bhi agar koi    */
/* lamba number/email saaf dikhe to screen par mask karke hi dikhao.   */
/* ------------------------------------------------------------------ */

export function maskSensitiveValue(value: string): string {
  const trimmed = value.trim()
  if (trimmed.includes('*') || trimmed.includes('•')) return trimmed
  const digits = trimmed.replace(/\D/g, '')
  if (/^\S+@\S+\.\S+$/.test(trimmed)) {
    const [name, domain] = trimmed.split('@')
    return `${name.slice(0, 1)}***@${domain}`
  }
  if (digits.length >= 9 && /^[\d\s+-]+$/.test(trimmed)) {
    return `******${digits.slice(-4)}`
  }
  return trimmed
}

/* ------------------------------------------------------------------ */
/* Form confirmation: do-step, exact phrase bina aage nahi             */
/* ------------------------------------------------------------------ */

/** Backend phrase na de tab ka fallback — backend reject kare to imaandaar
 *  galti dikhegi, submit-ready ka jhootha daava kabhi nahi. */
export const FALLBACK_CONFIRM_PHRASE = 'HAAN, FORM SUBMIT KARO'

export type FormConfirmStage = 'summary' | 'phrase' | 'done'

export function confirmationMatches(typed: string, phrase: string): boolean {
  return typed.trim() === phrase.trim() && phrase.trim().length > 0
}

/* ------------------------------------------------------------------ */
/* Hinglish phrase pehchan (rules fallback)                            */
/* ------------------------------------------------------------------ */

const NEGATED = /\b(mat|nahi|nahin|dont|don't|do not|rehne do)\b[^.?!]*\b(bhar|bharo|jaanch|check|karo|lagao|dikhao)\b/i

/**
 * Rules fallback pehchan. Emergency caller pehle sambhalta hai — ye
 * function emergency par kabhi nahi bulta. Mana kiya gaya kaam (mat/nahi)
 * panel nahi kholega. Aam shopping baat ("ghadi dilwao") yahan nahi aati.
 */
export function uniqueIntentFromText(text: string): UniqueSection | null {
  const q = text.trim().toLowerCase().replace(/\s+/g, ' ')
  if (!q || q.length > 300) return null
  if (NEGATED.test(q)) return null

  // Form: "form bharne me madad karo", "college form bharna hai",
  // "sarkari form me madad", "form bhar do".
  if (/\bform\b/.test(q)
    && /\b(bhar|bharna|bharne|bhar do|madad|help|college|sarkari|government|application)\b/.test(q)) {
    return 'form_help'
  }
  // Review bharosa: "reviews nakli hain kya", "review par bharosa karun",
  // "ye reviews asli hain kya", "fake reviews check karo".
  if (/\breviews?\b/.test(q)
    && /\b(nakli|fake|asli|bharosa|trust|sach|sachche|jhooth|jhoothe|dhokha)\b/.test(q)) {
    return 'review_trust'
  }
  // Daam rakshak: "abhi lu ya ruku", "daam girega kya", "nakli discount",
  // "price alert lagao", "abhi lena chahiye ya rukun".
  // Coupon hisaab: "coupon ka hisaab karo", "kaunsa coupon best hai",
  // "ye coupon nakli hai kya", "cashback kitna milega", "coupon lagao"
  // (lagana panel ke confirmation gate tak hi jayega).
  if (/\b(coupon|coupons|promo\s*code|cashback)\b/.test(q)
    && /\b(hisaab|hisab|best|accha|achha|nakli|fake|asli|chalega|lagega|lagao|laga|kitna|kitni|bachat|bachega|check|jaancho|jaanch|shart|expiry|expire)\b/.test(q)) {
    return 'coupon_saathi'
  }
  if (/\b(abhi\s+(lu|loon|lena|le\s+lu)|lu\s+ya\s+ruku|loon\s+ya\s+rukun|lena\s+chahiye\s+ya\s+ruk|rukun\s+ya\s+lu)\b/.test(q)
    || /\b(nakli|fake|jhootha|jhoothi)\s+(discount|offer|sale|chhoot)\b/.test(q)
    || /\b(price|daam|daam\s+ka)\s+alert\b/.test(q)
    || /\b(daam|price)\s+(girega|ghat|kam\s+hoga|badhega)\b/.test(q)) {
    return 'price_guardian'
  }
  return null
}

/** Brain intent/route se section. Brain ke naam: review_trust,
 *  price_guardian, form_help (form_saathi bhi chalega). */
export function uniqueSectionFromBrain(intent: string, route?: string): UniqueSection | null {
  const key = `${intent || ''} ${route || ''}`.toLowerCase().replace(/[\s-]+/g, '_')
  if (/(^|_)review_trust(_|$)|(^|_)review_bharosa(_|$)/.test(key)) return 'review_trust'
  if (/(^|_)price_guardian(_|$)|(^|_)daam_rakshak(_|$)/.test(key)) return 'price_guardian'
  if (/(^|_)form_help(_|$)|(^|_)form_saathi(_|$)/.test(key)) return 'form_help'
  if (/(^|_)coupon_saathi(_|$)|(^|_)coupon_hisaab(_|$)|(^|_)coupon_analysis(_|$)/.test(key)) return 'coupon_saathi'
  return null
}

export function uniqueOpenReply(section: UniqueSection): string {
  const replies: Record<UniqueSection, string> = {
    review_trust: 'Review par bharosa wala hissa khol diya hai. Page wale reviews ya apne paste kiye reviews wahan jaanch sakte ho — sanket saboot ke saath dikhenge, kisi par ilzaam nahi lagega.',
    price_guardian: 'Daam ka rakshak wala hissa khol diya hai. Wahan listing ki id daal kar salah lo — abhi lo, ruko ya soch kar — aur chaho to daam ka alert bhi laga sakte ho.',
    form_help: 'Form bharne me madad wala hissa khol diya hai. Pehle form ki kism chuno — college, sarkari ya aam — phir ek-ek sawaal bade aksharon me aayega. Submit se pehle summary aur pakki haan zaroori hogi.',
    coupon_saathi: 'Coupon ka hisaab wala hissa khol diya hai. Cart ka amount aur coupon ki jaankari wahan daalo — asal bachat, shartein aur shak saboot ke saath dikhenge. Coupon main khud nahi lagaungi aur payment to bilkul nahi; lagana ho to pakki haan ke baad code dungi, site par aap khud lagayenge.',
  }
  return replies[section]
}

/* ------------------------------------------------------------------ */
/* Galti ka Hinglish matlab — nakli success kabhi nahi                 */
/* ------------------------------------------------------------------ */

export function uniqueErrorMessage(error: unknown, kaam: string): string {
  const status = (error as { statusCode?: unknown } | null)?.statusCode
  const name = (error as { name?: unknown } | null)?.name
  if (name === 'NetworkError' || status === 502 || status === 503) {
    return `${kaam} abhi nahi ho paya — backend abhi juda nahi hai. Nakli result nahi dikhaya hai. Backend jud jaye to dobara try karo.`
  }
  if (status === 401 || name === 'AuthError') {
    return `${kaam} abhi nahi ho paya — pehle Vaani se judna hoga. Naya account chupke se nahi banaya hai. Upar izaazat on karke pehle ek baat-cheet karo, phir dobara try karo.`
  }
  if (status === 404) {
    return `${kaam} nahi ho paya — jo cheez dhoondh rahe ho wo backend par mili nahi. Id dobara check karke try karo.`
  }
  if (status === 429) {
    return `${kaam} abhi nahi ho paya — limit lag gayi hai, bahut zyada koshish ho gayi. Thodi der ruk ke dobara try karo.`
  }
  if (status === 409) {
    return `${kaam} abhi nahi hua — pehle wali haalat se takra raha hai. Summary dobara dekh kar confirm karo.`
  }
  if (status === 422 || status === 400) {
    const detail = error instanceof Error ? error.message : ''
    return detail || `${kaam} ke liye di gayi jaankari theek nahi lagi. Check karke dobara try karo — kuch bheja nahi gaya.`
  }
  return error instanceof Error && error.message
    ? `${kaam} nahi ho paya — ${error.message}`
    : `${kaam} nahi ho paya. Dobara try karo.`
}

/* ------------------------------------------------------------------ */
/* Coupon Saathi: jaanch + confirmation gate                           */
/* ------------------------------------------------------------------ */

export const MAX_COUPONS = 20
export const COUPON_CONFIRM_PHRASE = 'HAAN COUPON LAGAO'

export function couponStatusLabel(status: CouponStatus): string {
  const labels: Record<CouponStatus, string> = {
    lag_sakta_hai: 'Lag sakta hai',
    nahi_lagega: 'Nahi lagega',
    jaankari_adhuri: 'Jaankari adhuri hai',
    shak_wala: 'Shak wala hai — pehle jaancho',
  }
  return labels[status]
}

export function validateCouponRequest(
  cartAmount: number, coupons: CouponInput[],
): string | null {
  if (!Number.isFinite(cartAmount) || cartAmount <= 0 || cartAmount > 10_000_000) {
    return 'Cart ka amount 0 se bada likho — jaise 2000. Kuch bheja nahi gaya.'
  }
  if (!coupons.length) {
    return 'Pehle kam se kam ek coupon jodo — code ya offer ki jaankari ke saath. Coupon main invent nahi karungi.'
  }
  if (coupons.length > MAX_COUPONS) {
    return `Ek baar me zyada se zyada ${MAX_COUPONS} coupon ka hisaab hoga. Kuch bheja nahi gaya.`
  }
  for (const coupon of coupons) {
    if (!coupon.code?.trim() && !coupon.title?.trim()) {
      return 'Har coupon ka code ya naam zaroori hai. Kuch bheja nahi gaya.'
    }
    if (coupon.code && !/^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/.test(coupon.code.trim())) {
      return `Coupon code "${coupon.code}" sahi nahi laga — code me sirf akshar, number, - aur _ hote hain.`
    }
    if (!Number.isFinite(coupon.value) || coupon.value <= 0) {
      return 'Har coupon ki chhoot 0 se badi likho — percent ya rupaye. Kuch bheja nahi gaya.'
    }
    if (coupon.valueIsPercent && coupon.value > 100) {
      return 'Percent 100 se zyada nahi ho sakta. Kuch bheja nahi gaya.'
    }
    if (coupon.discountType === 'percent' && !coupon.valueIsPercent) {
      return 'Percent wale coupon me value percent me likho.'
    }
    if (coupon.discountType === 'flat' && coupon.valueIsPercent) {
      return 'Flat (rupaye) wale coupon me value rupaye me likho.'
    }
  }
  return null
}

/**
 * Coupon lagane ka confirmation gate. Stage: 'summary' (hisaab dekho)
 * -> 'phrase' (exact vaakya likho) -> 'ready' (code haath me, site par
 * khud lagao). Bina exact phrase 'ready' kabhi nahi; aur 'ready' ka
 * matlab bhi sirf code dikhana hai — apply/payment yahan hota hi nahi.
 */
export type CouponGateStage = 'summary' | 'phrase' | 'ready'

export function couponGateNext(
  stage: CouponGateStage, typedPhrase: string, phrase: string,
): CouponGateStage {
  if (stage === 'summary') return 'phrase'
  if (stage === 'phrase') {
    return confirmationMatches(typedPhrase, phrase) ? 'ready' : 'phrase'
  }
  return 'ready'
}

export function couponGateMessage(stage: CouponGateStage, code: string): string {
  if (stage === 'summary') {
    return 'Hisaab upar hai. Coupon abhi laga nahi hai — lagana ho to pehle hisaab padho, phir pakki haan do.'
  }
  if (stage === 'phrase') {
    return 'Pakki haan ke liye exact vaakya likho. Bina uske aage nahi badhungi — coupon abhi bhi laga nahi hai.'
  }
  return `Pakki haan mil gayi. Code hai: ${code}. Ye code site par aapko khud lagana hai — Vaani ne coupon apply nahi kiya, kuch kharida nahi aur payment bilkul nahi kiya. Lagane ke baad bill me bachat dikhe tabhi pakka samjho.`
}
