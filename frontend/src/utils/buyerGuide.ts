/**
 * Buyer guide frontend (parity C5/C6/C7 ka screen hissa).
 *
 * Asli guide backend se aati hai: POST /v1/buyer-guide (auth Bearer,
 * apiClient.fetchBuyerGuide). Server na mile, jawab samajh na aaye ya
 * pehchan na ho to yahin ka local hisaab (buildBuyerGuide) chalta hai
 * aur screen par saaf label lagta hai ki ye local fallback hai —
 * server wali guide bolkar local hisaab kabhi nahi dikhaya jata.
 * Dono raaston me guide sirf page/backend saboot wale options se
 * banti hai — keemat, rating, source invent kabhi nahi. Bina title
 * ya bina keemat wala option guide me aata hi nahi.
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

export interface BuyerGuideNeed {
  category?: string | null
  budgetMax?: number | null
  useCase?: string | null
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
  /** Guide kahan bani: server (POST /v1/buyer-guide) ya isi screen par. */
  source: 'server' | 'local'
  /** Server ne chhupe nirdesh ke shak me kitne offer bahar rakhe. */
  screenedOut: number
}

/** Server guide ka imaandaar label — screen par hamesha dikhta hai. */
export const BUYER_GUIDE_SERVER_LABEL =
  'Ye guide server (Vaani backend) ne banayi hai, page saboot wale options se.'
/** Server na mile to local hisaab ka label — chhupaya kabhi nahi. */
export const BUYER_GUIDE_LOCAL_FALLBACK_LABEL =
  'Server se guide nahi mil payi, isliye ye isi screen ka local hisaab hai — server wali guide nahi hai.'
/** Server jawab ka intezaar: tab tak dikh raha hisaab local hai. */
export const BUYER_GUIDE_LOADING_LABEL =
  'Server se guide la rahi hoon; tab tak ye isi screen ka local hisaab hai.'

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
  need: BuyerGuideNeed,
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
    source: 'local',
    screenedOut: 0,
  }
}

// ---- Server guide: POST /v1/buyer-guide ka contract ---------------------
//
// Request:  {need:{category,budget_max,use_case},
//            offers:[{title,price,rating,source_url,trust_note,price_note}],
//            feedback:{not_interested:[],more_like_this:[]}}
// Response: {questions:[],top_picks:[{title,price,rating,source_url,
//            reasons:[]}],all_options:[],tradeoffs,honest_note,checkout,
//            screened_out:0}
// Hadd backend schema wali hi hai (category 120, use_case 200, title
// 300, note 500, offers/feedback 50) — yahin kaat kar bhejte hain taaki
// lamba page-text poori request 422 na kar de.

export interface BuyerGuideRequestPayload {
  need: { category: string | null; budget_max: number | null; use_case: string | null }
  offers: Array<{
    title: string
    price: number
    rating: number | null
    source_url: string | null
    trust_note: string | null
    price_note: string | null
  }>
  feedback: { not_interested: string[]; more_like_this: string[] }
}

const cleanText = (value: string | null | undefined, max: number): string | null => {
  const text = (value ?? '').trim().slice(0, max)
  return text || null
}

const httpUrlOrNull = (value: string | null | undefined): string | null => {
  const url = (value ?? '').trim()
  return /^https?:\/\//i.test(url) ? url.slice(0, 2000) : null
}

export function buyerGuideRequestPayload(
  need: BuyerGuideNeed,
  offers: BuyerGuideOffer[],
  feedback: BuyerGuideFeedback = { notInterested: [], moreLikeThis: [] },
): BuyerGuideRequestPayload {
  const budget = need.budgetMax
  return {
    need: {
      category: cleanText(need.category, 120),
      // Budget pakka number na ho to null — server sawaal poochhega,
      // guess wala budget kabhi nahi jayega.
      budget_max: typeof budget === 'number' && Number.isFinite(budget) && budget > 0
        ? Math.min(budget, 1e12) : null,
      use_case: cleanText(need.useCase, 200),
    },
    offers: offers
      .filter((offer) => offer.title.trim() && Number.isFinite(offer.price) && offer.price > 0)
      .slice(0, 50)
      .map((offer) => {
        // price_note server par wajah bankar dikhta hai, isliye sirf
        // saboot wali baat: dukaan, keemat ki currency, check ka samay.
        const priceNote = [
          offer.storeLabel ? `dukaan: ${offer.storeLabel}` : null,
          offer.currency && offer.currency !== 'INR' ? `keemat ${offer.currency} me hai` : null,
          offer.observedAt ? `keemat check ki thi: ${offer.observedAt}` : null,
        ].filter(Boolean).join('; ')
        return {
          title: offer.title.trim().slice(0, 300),
          price: offer.price,
          rating: offer.rating !== null && Number.isFinite(offer.rating)
            && offer.rating >= 0 && offer.rating <= 5 ? offer.rating : null,
          source_url: httpUrlOrNull(offer.sourceUrl),
          trust_note: cleanText(offer.evidence.join(' '), 500),
          price_note: cleanText(priceNote, 500),
        }
      }),
    feedback: {
      not_interested: feedback.notInterested.map((t) => t.trim().slice(0, 300)).filter(Boolean).slice(0, 50),
      more_like_this: feedback.moreLikeThis.map((t) => t.trim().slice(0, 300)).filter(Boolean).slice(0, 50),
    },
  }
}

function serverPick(value: unknown, offers: BuyerGuideOffer[]): BuyerGuidePick | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  const title = typeof row.title === 'string' ? row.title.trim() : ''
  const price = typeof row.price === 'number' && Number.isFinite(row.price) && row.price > 0
    ? row.price : null
  if (!title || price === null) return null
  const rating = typeof row.rating === 'number' && Number.isFinite(row.rating)
    && row.rating >= 0 && row.rating <= 5 ? row.rating : null
  const sourceUrl = httpUrlOrNull(typeof row.source_url === 'string' ? row.source_url : null)
  const reasons = Array.isArray(row.reasons)
    ? row.reasons.filter((r): r is string => typeof r === 'string' && !!r.trim())
      .map((r) => r.trim().slice(0, 600)).slice(0, 20)
    : []
  // Dukaan/rating-count/check-samay server jawab me nahi hota; bheje
  // hue offer se wapas jodo (title+link, warna title+keemat) taaki
  // tulna table ka saboot ghate nahi. Na mile to imaandaar khaali.
  const local = offers.find((offer) => offer.title === title
    && (sourceUrl ? offer.sourceUrl === sourceUrl : offer.price === price))
    ?? offers.find((offer) => offer.title === title && offer.price === price)
  return {
    title,
    price,
    currency: local?.currency || 'INR',
    rating,
    ratingCount: local?.ratingCount ?? null,
    sourceUrl,
    storeLabel: local?.storeLabel ?? null,
    evidence: local?.evidence ?? [],
    observedAt: local?.observedAt ?? null,
    reasons,
  }
}

/**
 * Server jawab ki jaanch: shape galat ho to null (caller imaandaar
 * local fallback label ke saath local hisaab dikhayega) — aadha-adhura
 * jawab server guide bolkar kabhi nahi chalega.
 */
export function normalizeServerBuyerGuide(
  value: unknown,
  offers: BuyerGuideOffer[] = [],
  skippedWithoutEvidence = 0,
): BuyerGuide | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  if (!Array.isArray(row.questions) || !Array.isArray(row.top_picks)
    || !Array.isArray(row.all_options)
    || typeof row.tradeoffs !== 'string' || typeof row.honest_note !== 'string'
    || typeof row.checkout !== 'string') return null
  const topPicks = row.top_picks.map((pick) => serverPick(pick, offers))
  const allOptions = row.all_options.map((pick) => serverPick(pick, offers))
  if (topPicks.some((pick) => pick === null) || allOptions.some((pick) => pick === null)) return null
  const screenedOut = Number.isInteger(row.screened_out) && (row.screened_out as number) >= 0
    ? row.screened_out as number : 0
  return {
    questions: row.questions
      .filter((q): q is string => typeof q === 'string' && !!q.trim())
      .map((q) => q.trim().slice(0, 300)).slice(0, 10),
    topPicks: topPicks as BuyerGuidePick[],
    allOptions: allOptions as BuyerGuidePick[],
    tradeoffs: row.tradeoffs.slice(0, 1000),
    honestNote: row.honest_note.slice(0, 1000),
    checkoutNote: row.checkout.slice(0, 1000),
    skippedWithoutEvidence,
    source: 'server',
    screenedOut,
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

/**
 * Buyer pasand server feedback record me bandhi hai. Backend ke
 * BrainRoute enum me 'buyer_guide' hai hi nahi (shopping/email/doctor/
 * form/reminder/bill/travel/emergency/general) — wo bhejne par har
 * baar 422 aata tha aur pasand save hi nahi hoti thi. Isliye route
 * 'general' jata hai aur pehchan correction ke 'buyer_guide:' prefix
 * se hoti hai, taaki dusra general feedback yahan na ghuse.
 */
export const BUYER_FEEDBACK_ROUTE = 'general'
export function buyerFeedbackCorrection(title: string, kind: 'not_interested' | 'more_like_this'): string {
  return `buyer_guide:${kind}:${title.trim().slice(0, 180)}`
}
/** Server se aaye feedback records se pasand wapas banao; aakhri
 *  faisla jeet-ta hai, dusre kaam ka record yahan nahi ghusta.
 *  Purana 'buyer_guide' route wala record (backend enum me aaye to)
 *  bhi padha jayega. */
export function buyerFeedbackFromRecords(
  records: Array<{ route?: string; correction?: string | null }>,
): BuyerGuideFeedback {
  let feedback: BuyerGuideFeedback = { notInterested: [], moreLikeThis: [] }
  // Backend naya-pehle deta hai; purana-pehle chalao taaki aakhri jeete.
  for (const record of [...records].reverse()) {
    if (!record.correction) continue
    const correction = record.correction.trim()
    const match = record.route === BUYER_FEEDBACK_ROUTE
      ? /^buyer_guide:(not_interested|more_like_this):(.+)$/.exec(correction)
      : record.route === 'buyer_guide'
        ? /^(?:buyer_guide:)?(not_interested|more_like_this):(.+)$/.exec(correction)
        : null
    if (match) feedback = applyBuyerFeedback(feedback, match[2], match[1] as 'not_interested' | 'more_like_this')
  }
  return feedback
}
