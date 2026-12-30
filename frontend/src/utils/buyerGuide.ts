/**
 * Buyer guide frontend (parity C5/C6/C7 ka screen hissa).
 *
 * Backend par buyer-guide API abhi NAHI hai (ai/src/shopping_ai/
 * buyer_guide.py me dhaancha hai). Isliye guide sirf page/backend se
 * aaye saboot wale options se banti hai — keemat, rating, source
 * invent kabhi nahi. Bina title ya bina keemat wala option guide me
 * aata hi nahi. "Pasand nahi / aisa aur dikhao" feedback isi screen
 * par turant lagta hai; server par save hone ka daava nahi hai.
 */

import type { MarketResult } from '../types/assistant.ts'

export interface BuyerGuideOffer {
  title: string
  /** Page par dikhi keemat, jaisi aayi waisi (number ban sake tabhi). */
  price: number
  currency: string
  rating: number | null
  ratingCount?: number | null
  sourceUrl: string | null
  storeLabel: string | null
  /** Page/backend se aayi wajahen (priority evidence, trade-off, offer shart). */
  evidence: string[]
  observedAt: string | null
}

export interface BuyerGuideFeedback {
  notInterested: string[]
  moreLikeThis: string[]
}

export interface BuyerGuidePick extends BuyerGuideOffer {
  reasons: string[]
}

export interface BuyerGuide {
  questions: string[]
  topPicks: BuyerGuidePick[]
  allOptions: BuyerGuidePick[]
  tradeoffs: string
  honestNote: string
  checkoutNote: string
  /** Saboot na hone se kitne option guide se bahar rahe — chhupaya nahi. */
  skippedWithoutEvidence: number
}

export const BUYER_GUIDE_PRICE_WARNING =
  'Keemat aur rating page saboot se hai; kharidne se pehle dukaan par phir check kar lena, keemat badal sakti hai.'

export function clarifyingQuestions(need: {
  category?: string | null
  budgetMax?: number | null
  useCase?: string | null
}): string[] {
  const questions: string[] = []
  if (!need.category) questions.push('Kya kharidna hai, ye batao?')
  if (!need.budgetMax) questions.push('Budget kitna rakhein?')
  if (!need.useCase) questions.push('Kis kaam ke liye chahiye — roz ka istemal, gift, ya kuch aur?')
  return questions
}

function priceNumber(raw: unknown): number | null {
  if (typeof raw === 'number') return Number.isFinite(raw) && raw > 0 ? raw : null
  if (typeof raw !== 'string') return null
  const cleaned = raw.replace(/[₹,\s]/g, '')
  if (!/^\d+(\.\d+)?$/.test(cleaned)) return null
  const value = Number(cleaned)
  return Number.isFinite(value) && value > 0 ? value : null
}

/**
 * Market result (backend/page saboot) se guide ke options nikalo.
 * Recommendations pehle, phir bache hue listing/offer — ek hi source
 * link do baar nahi aayega. Keemat number na bane to option bahar,
 * ginti skipped me dikhegi.
 */
export function offersFromMarketResult(result: MarketResult | null | undefined): {
  offers: BuyerGuideOffer[]
  skippedWithoutEvidence: number
} {
  const offers: BuyerGuideOffer[] = []
  const seen = new Set<string>()
  let skipped = 0
  const push = (offer: BuyerGuideOffer | null) => {
    if (!offer) { skipped++; return }
    const key = offer.sourceUrl || offer.title.toLowerCase()
    if (seen.has(key)) return
    seen.add(key)
    offers.push(offer)
  }
  if (!result) return { offers, skippedWithoutEvidence: 0 }
  for (const pick of result.recommendations ?? []) {
    const listing = pick.source?.listing
    const price = priceNumber(listing?.price)
    push(listing?.title?.trim() && price !== null ? {
      title: listing.title.trim(),
      price,
      currency: listing.currency || 'INR',
      rating: typeof listing.rating === 'number' && listing.rating > 0 && listing.rating <= 5 ? listing.rating : null,
      ratingCount: typeof listing.rating_count === 'number' && listing.rating_count >= 0 ? listing.rating_count : null,
      sourceUrl: listing.url || null,
      storeLabel: pick.source.store_id?.replaceAll('_', ' ') || null,
      evidence: [...(pick.priority_evidence ?? []), ...(pick.tradeoffs ?? [])],
      observedAt: listing.observed_at || null,
    } : null)
  }
  for (const item of result.unverified_listings ?? []) {
    const listing = item.listing
    const price = priceNumber(listing?.price)
    push(listing?.title?.trim() && price !== null ? {
      title: listing.title.trim(),
      price,
      currency: listing.currency || 'INR',
      rating: typeof listing.rating === 'number' && listing.rating > 0 && listing.rating <= 5 ? listing.rating : null,
      ratingCount: typeof listing.rating_count === 'number' && listing.rating_count >= 0 ? listing.rating_count : null,
      sourceUrl: listing.url || null,
      storeLabel: item.store_id?.replaceAll('_', ' ') || null,
      evidence: ['Sirf listing wala daam hai; pakka variant aur stock check nahi hua hai.'],
      observedAt: listing.observed_at || null,
    } : null)
  }
  for (const item of result.observed_offers ?? []) {
    const offer = item.offer
    const price = priceNumber(offer?.price)
    const title = [offer?.identity?.brand, offer?.identity?.model].filter(Boolean).join(' ').trim()
    push(title && price !== null ? {
      title,
      price,
      currency: offer.currency || 'INR',
      rating: null,
      sourceUrl: offer.url || null,
      storeLabel: item.store_id?.replaceAll('_', ' ') || null,
      evidence: [
        item.identity_match ? 'Manga hua model aur variant mil gaya.' : 'Alag model ya variant ho sakta hai, pakka nahi hai.',
        ...(item.reasons ?? []).map((reason) => reason.replaceAll('_', ' ')),
      ],
      observedAt: offer.observed_at || null,
    } : null)
  }
  return { offers, skippedWithoutEvidence: skipped }
}

export function buildBuyerGuide(
  need: { category?: string | null; budgetMax?: number | null; useCase?: string | null },
  offers: BuyerGuideOffer[],
  feedback: BuyerGuideFeedback = { notInterested: [], moreLikeThis: [] },
  skippedWithoutEvidence = 0,
): BuyerGuide {
  const notInterested = new Set(feedback.notInterested.map((title) => title.toLowerCase()))
  const moreLike = new Set(feedback.moreLikeThis.map((title) => title.toLowerCase()))
  const budget = need.budgetMax ?? null
  const scored: { pick: BuyerGuidePick; score: number }[] = []
  let skipped = skippedWithoutEvidence
  for (const offer of offers) {
    if (!offer.title.trim() || !Number.isFinite(offer.price) || offer.price <= 0) { skipped++; continue }
    if (notInterested.has(offer.title.toLowerCase())) continue
    let score = 0
    const reasons: string[] = []
    if (budget !== null && offer.price <= budget) {
      score += 2
      reasons.push(`budget ke andar hai (₹${offer.price.toLocaleString('en-IN')})`)
    } else if (budget !== null) {
      reasons.push(`budget se upar hai (₹${offer.price.toLocaleString('en-IN')}), chhupaya nahi`)
    }
    if (offer.rating !== null && Number.isFinite(offer.rating)) {
      score += offer.rating
      reasons.push(`page par rating ${offer.rating} dikhi${offer.ratingCount ? ` (${offer.ratingCount} ratings)` : ''}`)
    }
    if (moreLike.has(offer.title.toLowerCase())) {
      score += 3
      reasons.push('aapne is jaise aur dikhane ko kaha tha')
    }
    reasons.push(...offer.evidence)
    scored.push({ pick: { ...offer, reasons }, score })
  }
  scored.sort((a, b) => b.score - a.score || a.pick.price - b.pick.price)
  const allOptions = scored.map((item) => item.pick)
  return {
    questions: clarifyingQuestions(need),
    topPicks: allOptions.slice(0, 3),
    allOptions,
    tradeoffs: allOptions.length > 1
      ? 'Sasta wala budget bachata hai, zyada saboot/rating wala bharosa deta hai — dono wajah upar likhi hai, faisla aapka.'
      : 'Tulna ke liye kam se kam do saboot wale option chahiye.',
    honestNote: BUYER_GUIDE_PRICE_WARNING,
    checkoutNote: 'Checkout par rukungi, aapki pakki haan bina kharid kabhi nahi.',
    skippedWithoutEvidence: skipped,
  }
}

/** Feedback dabane par nayi haalat — ek title dono list me kabhi nahi. */
export function applyBuyerFeedback(
  feedback: BuyerGuideFeedback,
  title: string,
  kind: 'not_interested' | 'more_like_this',
): BuyerGuideFeedback {
  const clean = title.trim()
  if (!clean) return feedback
  const without = (list: string[]) => list.filter((item) => item.toLowerCase() !== clean.toLowerCase())
  return kind === 'not_interested'
    ? { notInterested: [...without(feedback.notInterested), clean], moreLikeThis: without(feedback.moreLikeThis) }
    : { notInterested: without(feedback.notInterested), moreLikeThis: [...without(feedback.moreLikeThis), clean] }
}

export const BUYER_GUIDE_FEEDBACK_NOTE =
  '“Pasand nahi / aisa aur dikhao” server par save karne ki koshish hoti hai; save na ho to screen par saaf likha aayega, nakli save nahi bolungi.'

/** Buyer pasand server feedback record me bandhi hai (route alag). */
export const BUYER_FEEDBACK_ROUTE = 'buyer_guide'
export function buyerFeedbackCorrection(title: string, kind: 'not_interested' | 'more_like_this'): string {
  return `${kind}:${title.trim().slice(0, 180)}`
}
/** Server se aaye feedback records se pasand wapas banao; aakhri
 *  faisla jeet-ta hai, dusre route ka record yahan nahi ghusta. */
export function buyerFeedbackFromRecords(
  records: Array<{ route?: string; correction?: string | null }>,
): BuyerGuideFeedback {
  let feedback: BuyerGuideFeedback = { notInterested: [], moreLikeThis: [] }
  // Backend naya-pehle deta hai; purana-pehle chalao taaki aakhri jeete.
  for (const record of [...records].reverse()) {
    if (record.route !== BUYER_FEEDBACK_ROUTE || !record.correction) continue
    const match = /^(not_interested|more_like_this):(.+)$/.exec(record.correction.trim())
    if (match) feedback = applyBuyerFeedback(feedback, match[2], match[1] as 'not_interested' | 'more_like_this')
  }
  return feedback
}
