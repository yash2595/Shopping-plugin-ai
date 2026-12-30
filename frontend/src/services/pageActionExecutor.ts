/**
 * Vaani page-action executor (Hissa B).
 *
 * User bole to Vaani khud visible browser me kare, har step narration ke
 * saath: suna -> samjha -> kar rahi hoon -> ho gaya, check kar liya /
 * nahi ho paya (wajah ke saath). Nakli success kabhi nahi: har action ke
 * baad page state dobara padhkar verify hota hai.
 *
 * Host abstraction: Electron webview aur Chrome extension dono App me ek hi
 * `window.electronAPI` shape dete hain, isliye executor dono raaston par ek
 * hai. Jo raasta asal me nahi chal sakta (plain web preview, consent nahi,
 * results page nahi, ordinal seema se bahar) wo imaandaari se fail hota hai.
 */

import { ledgerEntry, type LedgerEntry, type PageActionCommand } from '../skills/saarthiSkills.ts'
import { retailerProfile } from '../utils/offerExtractor.ts'
import type { CapturedReview, PageActionKind, PageActionResult, PageStateRead } from '../utils/pageActions.ts'

export type { CapturedReview, PageActionKind, PageActionResult, PageStateRead }

/** Seema saaf hai: itne se zyada reviews/load-more kabhi nahi, "saare" ka daava nahi. */
export const MAX_REVIEWS_CAPTURED = 30
export const MAX_LOAD_MORE_CLICKS = 2
/** Verified result candidates sirf pehle 3 hote hain (existing capture bound). */
export const MAX_OPENABLE_RESULT = 3

export interface PageActionContext {
  tabId: string
  url: string
  target: { document_id: string }
}

export interface PageActionHost {
  /** Desktop/extension bridge hai ya nahi; nahi hai to honest fail. */
  available: boolean
  observe: () => Promise<PageActionContext>
  openResult: (index: number) => Promise<{ success: boolean; message: string }>
  scroll: (direction: 'up' | 'down') => Promise<{ success: boolean; message: string }>
  pageAction: (kind: PageActionKind, context: PageActionContext) => Promise<PageActionResult>
  /** Product snapshot (title/price) backend analysis ke liye; na mile to null. */
  captureProductTitle?: (tabId: string) => Promise<string | null>
  /**
   * Backend review analysis (/v1/ai/analysis, captured reviews ke saath).
   * Listing-bound review-summary endpoint frontend capture se direct nahi
   * chalta (listing id chahiye), isliye ye raasta hai; fail ho to local.
   */
  analyzeBackend?: (reviews: CapturedReview[], context: PageActionContext) => Promise<string | null>
  wait?: (ms: number) => Promise<void>
}

export interface ReviewThemeEvidence {
  theme: string
  count: number
  example: string
}

export interface ReviewSuggestionCard {
  id: string
  productTitle: string
  sourceUrl: string
  capturedAt: string
  sampleSize: number
  totalCardsSeen: number
  duplicatesRemoved: number
  loadMoreClicks: number
  boundNote: string
  distribution: Record<1 | 2 | 3 | 4 | 5, number>
  average: number
  positive: number
  negative: number
  praise: ReviewThemeEvidence[]
  complaints: ReviewThemeEvidence[]
  suggestion: {
    verdict: 'lena_chahiye' | 'soch_ke' | 'mat_lo' | 'data_kam'
    headline: string
    reasons: string[]
  }
  backendNote?: string
  excerpts: Array<{ rating: number; text: string }>
}

export interface PageActionOutcome {
  ok: boolean
  reply: string
  ledger: LedgerEntry[]
  card?: ReviewSuggestionCard
  reviews?: CapturedReview[]
}

const THEMES: Array<{ theme: string; pattern: RegExp }> = [
  { theme: 'battery', pattern: /\b(battery|backup|charge|charging)\b/i },
  { theme: 'camera', pattern: /\b(camera|photo|picture|selfie|video)\b/i },
  { theme: 'display', pattern: /\b(display|screen|brightness)\b/i },
  { theme: 'sound', pattern: /\b(sound|audio|speaker|bass|volume)\b/i },
  { theme: 'comfort/fit', pattern: /\b(comfort|comfortable|fit|fitting|size|tight|loose)\b/i },
  { theme: 'quality/build', pattern: /\b(quality|build|material|sturdy|durable|premium|cheap|flimsy)\b/i },
  { theme: 'performance/speed', pattern: /\b(fast|slow|lag|speed|performance|smooth|hang)\b/i },
  { theme: 'price/value', pattern: /\b(price|value|worth|paisa|paise|expensive|mehnga|sasta|budget)\b/i },
  { theme: 'delivery/packaging', pattern: /\b(delivery|delivered|packaging|package|shipping)\b/i },
  { theme: 'service/support', pattern: /\b(service|support|warranty|replacement|return|refund)\b/i },
]

function themeEvidence(reviews: CapturedReview[]): ReviewThemeEvidence[] {
  const rows: ReviewThemeEvidence[] = []
  for (const { theme, pattern } of THEMES) {
    const hits = reviews.filter((review) => pattern.test(review.text))
    if (hits.length) rows.push({ theme, count: hits.length, example: hits[0].text.slice(0, 160) })
  }
  return rows.sort((a, b) => b.count - a.count).slice(0, 4)
}

/**
 * Local grounded summary: sirf capture kiye reviews ke numbers aur unhi me
 * mile shabdon par. Koi theme/example invent nahi hota.
 */
export function analyzeReviewsLocally(
  reviews: CapturedReview[],
  meta: { productTitle: string; sourceUrl: string; totalCardsSeen: number; duplicatesRemoved: number; loadMoreClicks: number; capturedAt?: string },
): ReviewSuggestionCard {
  const distribution: Record<1 | 2 | 3 | 4 | 5, number> = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 }
  for (const review of reviews) distribution[review.rating as 1 | 2 | 3 | 4 | 5]++
  const sampleSize = reviews.length
  const average = sampleSize ? reviews.reduce((sum, review) => sum + review.rating, 0) / sampleSize : 0
  const positive = reviews.filter((review) => review.rating >= 4).length
  const negative = reviews.filter((review) => review.rating <= 2).length
  const negativeShare = sampleSize ? negative / sampleSize : 0
  const praise = themeEvidence(reviews.filter((review) => review.rating >= 4))
  const complaints = themeEvidence(reviews.filter((review) => review.rating <= 2))

  let verdict: ReviewSuggestionCard['suggestion']['verdict']
  let headline: string
  if (sampleSize < 3) {
    verdict = 'data_kam'
    headline = 'Abhi pakka suggestion nahi de sakti — reviews bahut kam mile.'
  } else if (average >= 4 && negativeShare <= 0.2) {
    verdict = 'lena_chahiye'
    headline = 'In reviews ke hisaab se lena theek lag raha hai.'
  } else if (average < 3 || negativeShare >= 0.4) {
    verdict = 'mat_lo'
    headline = 'In reviews ke hisaab se abhi mat lo — shikayatein zyada hain.'
  } else {
    verdict = 'soch_ke'
    headline = 'Mile-jule reviews hain — soch ke lo, tareef aur shikayat dono dekho.'
  }
  const reasons = [
    `${sampleSize} reviews padhe, average rating ${average ? average.toFixed(1) : '—'}/5 hai.`,
    `${positive} reviews 4-5 star ke hain, ${negative} reviews 1-2 star ke hain.`,
    ...(praise.length ? [`Tareef sabse zyada in par mili: ${praise.map((row) => `${row.theme} (${row.count} reviews)`).join(', ')}.`] : []),
    ...(complaints.length ? [`Shikayat sabse zyada in par mili: ${complaints.map((row) => `${row.theme} (${row.count} reviews)`).join(', ')}.`] : []),
    ...(sampleSize < 3 ? ['3 se kam reviews par suggestion pakka nahi hota, isliye data kam bola hai.'] : []),
  ]
  return {
    id: `review-card-${Date.now()}`,
    productTitle: meta.productTitle || 'Product',
    sourceUrl: meta.sourceUrl,
    capturedAt: meta.capturedAt || new Date().toISOString(),
    sampleSize,
    totalCardsSeen: meta.totalCardsSeen,
    duplicatesRemoved: meta.duplicatesRemoved,
    loadMoreClicks: meta.loadMoreClicks,
    boundNote: `Seema: zyada se zyada ${MAX_REVIEWS_CAPTURED} reviews aur ${MAX_LOAD_MORE_CLICKS} load-more click. Ye sample hai, site ke saare reviews nahi.`,
    distribution,
    average: Math.round(average * 10) / 10,
    positive,
    negative,
    praise,
    complaints,
    suggestion: { verdict, headline, reasons },
    excerpts: [...reviews].sort((a, b) => b.rating - a.rating).slice(0, 2)
      .concat([...reviews].sort((a, b) => a.rating - b.rating).slice(0, 1))
      .filter((review, index, all) => all.findIndex((row) => row.text === review.text) === index)
      .map((review) => ({ rating: review.rating, text: review.text.slice(0, 220) })),
  }
}

export function dedupeReviews(reviews: CapturedReview[]): { unique: CapturedReview[]; duplicates: number } {
  const seen = new Set<string>()
  const unique: CapturedReview[] = []
  let duplicates = 0
  for (const review of reviews) {
    const key = `${review.rating}:${review.text.trim().toLowerCase().replace(/\s+/g, ' ')}`
    if (seen.has(key)) { duplicates++; continue }
    seen.add(key)
    unique.push({ ...review, review_id: `review-${unique.length}` })
  }
  return { unique, duplicates }
}

const ordinalLabel = (index: number) => ['pehla', 'dusra', 'teesra', 'chautha', 'paanchwa'][index - 1] || `${index} number wala`
const isProductOrReviewsPage = (url: string) => {
  try {
    const parsed = new URL(url)
    if (!['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(parsed.hostname)) return false
    return /\/(?:dp|gp\/product|ASIN)\/[a-z0-9]{10}(?:\/|$)|\/product-reviews\/[a-z0-9]{10}|\/p\/itm[a-z0-9]+/i.test(parsed.pathname)
      || /review/i.test(parsed.pathname)
  } catch { return false }
}

export async function executePageAction(
  command: PageActionCommand,
  rawText: string,
  host: PageActionHost,
  emit: (entry: LedgerEntry) => void,
  options: { analysisConsent: boolean },
): Promise<PageActionOutcome> {
  const ledger: LedgerEntry[] = []
  const say = (phase: LedgerEntry['phase'], message: string) => {
    const entry = ledgerEntry(phase, 'page', message)
    ledger.push(entry)
    emit(entry)
  }
  const fail = (reply: string): PageActionOutcome => {
    say('failed', reply)
    return { ok: false, reply, ledger }
  }
  say('heard', `Aapne kaha: "${rawText.trim()}"`)
  if (!host.available) {
    return fail('Ye kaam visible browser me hota hai — desktop app ya Chrome extension me kholo, plain web preview se page par action nahi ho payega. Kuch execute nahi hua.')
  }
  const wait = host.wait || ((ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms)))

  try {
    if (command.kind === 'open_offer') {
      say('understood', `Samajh gayi — ${ordinalLabel(command.index)} product open karna hai.`)
      if (command.index > MAX_OPENABLE_RESULT) {
        return fail(`Main sirf pehle ${MAX_OPENABLE_RESULT} verified results open kar sakti hoon, ${ordinalLabel(command.index)} wala meri seema se bahar hai. Pehla, dusra ya teesra bolo, ya search refine karke use upar lao.`)
      }
      const before = await host.observe()
      const profile = retailerProfile(before.url)
      if (!profile?.search) {
        return fail('Abhi search results wale page par nahi ho, isliye ordinal product open nahi ho payega. Pehle search karo — jaise "Flipkart pe ghadi search karo" — phir "pehla product open kar" bolo.')
      }
      say('doing', `${ordinalLabel(command.index)} result screen par highlight karke open kar rahi hoon…`)
      const result = await host.openResult(command.index)
      if (!result.success) return fail(`${ordinalLabel(command.index)} product open nahi ho paya — ${result.message}`)
      const after = await host.observe()
      if (after.url === before.url || retailerProfile(after.url)?.search !== false) {
        return fail('Product page khulna verify nahi ho paya, isliye "ho gaya" nahi bolungi. Screen dekh lo, phir bolo dobara try karun?')
      }
      const state = await host.pageAction('page_state', after).catch(() => null)
      const title = state?.state?.title
      const reply = `Ho gaya, ${ordinalLabel(command.index)} product khul gaya${title ? ` — ${title}` : ''}. Ab "reviews par le chalo" ya "reviews analyze karke batao" bol sakte hain.`
      say('verified', reply)
      return { ok: true, reply, ledger }
    }

    if (command.kind === 'scroll_up' || command.kind === 'scroll_down') {
      const direction = command.kind === 'scroll_up' ? 'up' : 'down'
      say('understood', `Samajh gayi — page ${direction === 'up' ? 'upar' : 'neeche'} scroll karna hai.`)
      say('doing', `Page ${direction === 'up' ? 'upar' : 'neeche'} scroll kar rahi hoon…`)
      const result = await host.scroll(direction)
      if (!result.success) {
        return fail(direction === 'up'
          ? 'Page upar scroll nahi hua — lagta hai pehle se hi sabse upar ho.'
          : 'Page neeche scroll nahi hua — lagta hai page ke end par ho, ya page scroll hota hi nahi.')
      }
      const context = await host.observe()
      const state = await host.pageAction('page_state', context).catch(() => null)
      const reply = `Ho gaya, page ${direction === 'up' ? 'upar' : 'neeche'} scroll ho gaya${state?.state ? ` (ab scroll position ${state.state.scroll_y}px hai)` : ''}.`
      say('verified', reply)
      return { ok: true, reply, ledger }
    }

    if (command.kind === 'scroll_to_reviews') {
      say('understood', 'Samajh gayi — reviews section par le chalna hai.')
      const context = await host.observe()
      say('doing', 'Page par reviews section dhoondh rahi hoon…')
      const result = await host.pageAction('scroll_to_reviews', context)
      if (!result.success || !result.found) {
        return fail(result.error || 'Is page par reviews section nahi mila. Product page khula hai ya nahi, screen dekh lo — reviews load hone me time lag sakta hai, thoda ruk ke dobara bolo.')
      }
      const reply = `Ho gaya, reviews par aa gaye${result.label ? ` (${result.label})` : ''}. Screen par ${result.state?.review_cards ?? 'kuch'} review cards loaded dikh rahe hain. "Reviews analyze karke batao" bolo to padh ke suggestion dungi.`
      say('verified', reply)
      return { ok: true, reply, ledger }
    }

    // analyze_reviews
    say('understood', 'Samajh gayi — reviews padh ke batana hai ki lena chahiye ya nahi.')
    if (!options.analysisConsent) {
      say('needs_input', 'Reviews padhne se pehle analysis permission chahiye.')
      return {
        ok: false, ledger,
        reply: 'Reviews padhne ke liye pehle neeche Settings me "Shopping analysis ki izaazat" on karo, phir "reviews analyze karo" bolo. Bina izaazat ke main page ke reviews nahi padhungi.',
      }
    }
    let context = await host.observe()
    if (!isProductOrReviewsPage(context.url)) {
      return fail('Abhi Amazon/Flipkart product page par nahi ho, isliye reviews analyze nahi ho payenge. Pehle product open karo — jaise "pehla product open kar" — phir reviews analyze bolo.')
    }
    say('doing', 'Reviews section par ja rahi hoon…')
    const scrolled = await host.pageAction('scroll_to_reviews', context).catch(() => null)
    if (scrolled?.success && scrolled.found) say('doing', 'Reviews section mil gaya, ab reviews padh rahi hoon…')
    else say('doing', 'Reviews section alag se nahi mila, jo review cards loaded hain wahi padh rahi hoon…')

    const collected: CapturedReview[] = []
    let totalCardsSeen = 0
    let loadMoreClicks = 0
    let lastCaptureDuplicates = 0
    for (let round = 0; round <= MAX_LOAD_MORE_CLICKS; round++) {
      context = await host.observe()
      const capture = await host.pageAction('capture_reviews', context)
      if (!capture.success) return fail(capture.error || 'Reviews padhna nahi ho paya. Page refresh karke dobara bolo.')
      totalCardsSeen = Math.max(totalCardsSeen, capture.total_cards || 0)
      const beforeCount = dedupeReviews(collected).unique.length
      collected.push(...(capture.reviews || []))
      const { unique } = dedupeReviews(collected)
      // Duplicate sirf is capture ke andar ginno; pichle round ke wahi cards
      // dobara dikhna duplicate nahi, re-read hai.
      const duplicates = dedupeReviews(capture.reviews || []).duplicates
      lastCaptureDuplicates = duplicates
      say('doing', `Round ${round + 1}: page par ${capture.total_cards ?? 0} review cards dikhe, ab tak duplicate hata ke ${unique.length} reviews mile${duplicates ? ` (${duplicates} duplicate hate)` : ''}. Seema ${MAX_REVIEWS_CAPTURED} reviews tak hai, saare reviews ka daava nahi karungi.`)
      if (unique.length >= MAX_REVIEWS_CAPTURED || round === MAX_LOAD_MORE_CLICKS) break
      if (round > 0 && unique.length === beforeCount) break
      const more = await host.pageAction('load_more_reviews', context).catch(() => null)
      if (!more?.success || !more.clicked) {
        // Click se navigation shuru ho to page-action jawab kho sakta hai;
        // tab URL badla hai ya nahi dekhkar hi aage badho, andaza nahi.
        await wait(900)
        const afterError = await host.observe().catch(() => null)
        if (afterError && afterError.url !== context.url && isProductOrReviewsPage(afterError.url)) {
          loadMoreClicks++
          say('doing', `Load-more ke baad reviews page khul gaya (${loadMoreClicks}/${MAX_LOAD_MORE_CLICKS}), wahan ke reviews padh rahi hoon…`)
          continue
        }
        say('doing', 'Aur reviews load karne wala button nahi mila, jo mile wahi sample hai.')
        break
      }
      loadMoreClicks++
      say('doing', `"${more.label || 'Load more'}" par click kiya (${loadMoreClicks}/${MAX_LOAD_MORE_CLICKS}), naye reviews load hone ka wait kar rahi hoon…`)
      await wait(900)
      const afterClick = await host.observe()
      if (afterClick.url !== context.url && !isProductOrReviewsPage(afterClick.url)) {
        return fail('Load-more click ke baad page kahin aur chala gaya, isliye analysis rok diya. Screen dekh lo, product page par wapas aakar dobara bolo.')
      }
    }

    const { unique } = dedupeReviews(collected)
    const duplicates = lastCaptureDuplicates
    const reviews = unique.slice(0, MAX_REVIEWS_CAPTURED)
    if (!reviews.length) {
      return fail('Is page par ek bhi padhne layak review card nahi mila. Reviews load hue hain ya nahi screen dekh lo — "reviews par le chalo" bolkar pehle section kholo, phir analyze bolo.')
    }
    const state = await host.pageAction('page_state', await host.observe()).catch(() => null)
    const productTitle = (host.captureProductTitle ? await host.captureProductTitle(context.tabId).catch(() => null) : null)
      || state?.state?.title || 'Product'
    say('doing', `${reviews.length} reviews ka grounded summary bana rahi hoon — rating distribution, tareef, shikayat…`)
    const card = analyzeReviewsLocally(reviews, {
      productTitle,
      sourceUrl: context.url,
      totalCardsSeen,
      duplicatesRemoved: duplicates,
      loadMoreClicks,
    })
    if (host.analyzeBackend) {
      say('doing', 'Backend analysis ko bhi yehi capture kiye reviews bhej rahi hoon…')
      try {
        const note = await host.analyzeBackend(reviews, context)
        if (note) {
          card.backendNote = note
          say('verified', 'Backend analysis bhi aa gaya, card me laga diya hai.')
        } else {
          say('failed', 'Backend analysis nahi ho paya (product snapshot ya jawab nahi mila), local grounded summary hi de rahi hoon — numbers wahi hain jo reviews me mile.')
        }
      } catch {
        say('failed', 'Backend analysis nahi ho paya, local grounded summary hi de rahi hoon — numbers wahi hain jo reviews me mile.')
      }
    }
    const reply = `Ho gaya, ${reviews.length} reviews padh liye. ${card.suggestion.headline} ${card.suggestion.reasons.join(' ')} Suggestion card screen par tika rahega, gayab nahi hoga.`
    say('verified', `Suggestion taiyaar hai — ${card.suggestion.headline} Card screen par dikha rahi hoon.`)
    return { ok: true, reply, ledger, card, reviews }
  } catch (error) {
    return fail(`Ye kaam nahi ho paya — ${error instanceof Error ? error.message : 'page se jawab nahi aaya'}. Kuch aadha execute hua ho to screen par dikhega, main jhootha "ho gaya" nahi bolungi.`)
  }
}
