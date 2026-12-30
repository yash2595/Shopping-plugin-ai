/**
 * Frontend capture -> backend workflow tool-context payload.
 *
 * Data sirf asal capture se aata hai: runtime market result (jo khud
 * frontend ke page capture se bana tha), current search page ke listings,
 * capture kiya product aur uske reviews, shopping refinement aur doctor
 * search state. Jo capture me nahi hai wo payload me nahi jata — keemat
 * sirf INR ho tabhi price_inr banti hai, rating sirf page/runtime ne di
 * ho tabhi. Seema: 20 offers, 30 reviews; duplicate yahin hat jata hai.
 */

import type { AnalysisProduct, RuntimeReply } from '../types/assistant.ts'
import type { HealthSkillState, ShoppingRefinement } from '../skills/saarthiSkills.ts'
import type { ToolContextPut, ToolOfferInput } from '../types/workflow.ts'
import type { ShoppingListing } from '../utils/offerExtractor.ts'

export const MAX_TOOL_CONTEXT_OFFERS = 20
export const MAX_TOOL_CONTEXT_REVIEWS = 30

export interface ToolContextCaptureInput {
  goal?: string
  route?: string
  currentUrl?: string
  runtime?: RuntimeReply | null
  listings?: ShoppingListing[]
  capturedProducts?: AnalysisProduct[]
  refinement?: ShoppingRefinement | null
  health?: HealthSkillState | null
}

export interface ToolContextCapture {
  payload: ToolContextPut
  offersCount: number
  reviewsCount: number
  sources: string[]
}

const clean = (value: unknown, max: number): string | null => {
  const text = typeof value === 'string' ? value.replace(/\s+/g, ' ').trim() : ''
  return text ? text.slice(0, max) : null
}

const inrPrice = (price: unknown, currency: unknown): string | null => {
  if (currency !== 'INR') return null
  const text = String(price ?? '').trim()
  return /^\d{1,12}(?:\.\d{1,2})?$/.test(text) && Number(text) > 0 ? text : null
}

const httpsUrl = (value: unknown): string | null => {
  if (typeof value !== 'string' || !value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' && !url.username && !url.password ? url.href : null
  } catch {
    return null
  }
}

const samePage = (a: string | null | undefined, b: string | null | undefined): boolean => {
  if (!a || !b) return false
  try {
    const left = new URL(a)
    const right = new URL(b)
    return left.origin === right.origin
      && left.pathname.replace(/\/+$/, '') === right.pathname.replace(/\/+$/, '')
  } catch {
    return false
  }
}

export function buildToolContextCapture(
  input: ToolContextCaptureInput,
): ToolContextCapture | null {
  const offers: ToolOfferInput[] = []
  const seenOffers = new Set<string>()
  const sources: string[] = []
  const addOffer = (offer: ToolOfferInput, source: string) => {
    const title = clean(offer.title, 500)
    if (!title || offers.length >= MAX_TOOL_CONTEXT_OFFERS) return
    const url = httpsUrl(offer.url)
    const key = `${(offer.retailer || '').toLowerCase()}|${title.toLowerCase()}|${url || ''}`
    if (seenOffers.has(key)) return
    seenOffers.add(key)
    offers.push({ ...offer, title, url, source: 'frontend_search' })
    if (!sources.includes(source)) sources.push(source)
  }

  const market = input.runtime?.market_result
  for (const row of market?.observed_offers || []) {
    const identity = row.offer.identity
    const title = [identity?.brand, identity?.model,
      ...Object.values(identity?.attributes || {})].filter(Boolean).join(' ')
    addOffer({
      title,
      retailer: clean(row.store_id, 100),
      url: row.offer.url,
      price_inr: inrPrice(row.offer.price, row.offer.currency),
      in_stock: row.offer.in_stock ?? null,
    }, 'runtime market capture')
  }
  for (const row of market?.unverified_listings || []) {
    addOffer({
      title: row.listing.title,
      retailer: clean(row.store_id, 100),
      url: row.listing.url,
      price_inr: inrPrice(row.listing.price, row.listing.currency),
      in_stock: row.listing.details?.in_stock ?? null,
    }, 'runtime market capture')
  }
  for (const row of input.listings || []) {
    let retailer: string | null = null
    try { retailer = new URL(row.url).hostname.replace(/^www\./, '') } catch { retailer = null }
    addOffer({
      title: row.title,
      retailer,
      url: row.url,
      price_inr: inrPrice(row.price, row.currency),
      in_stock: row.details?.in_stock ?? null,
    }, 'search page capture')
  }

  const captured = input.capturedProducts || []
  for (const row of captured) {
    let retailer: string | null = null
    try { retailer = new URL(row.source_url).hostname.replace(/^www\./, '') } catch { retailer = null }
    addOffer({
      title: row.product.title,
      retailer,
      url: row.source_url,
      price_inr: inrPrice(row.product.price, row.product.currency),
      in_stock: row.product.in_stock ?? null,
    }, 'product page capture')
  }

  // Reviews sabse taaza capture kiye product ke hi: purane product ke
  // reviews naye product ke verdict me milna jhooth hoga.
  const latest = captured[captured.length - 1]
  const reviews: NonNullable<ToolContextPut['reviews']> = []
  const seenReviews = new Set<string>()
  for (const review of latest?.reviews || []) {
    const text = clean(review.text, 1000)
    if (!text || !Number.isInteger(review.rating) || review.rating < 1 || review.rating > 5) continue
    const key = `${review.rating}:${text.toLowerCase()}`
    if (seenReviews.has(key)) continue
    seenReviews.add(key)
    reviews.push({ rating: review.rating, text })
    if (reviews.length >= MAX_TOOL_CONTEXT_REVIEWS) break
  }
  if (reviews.length && !sources.includes('product page capture')) {
    sources.push('product page capture')
  }

  const refinement = input.refinement
  const preferences = market?.discovery?.preferences || {}
  const useCaseParts = [
    ...Object.entries(preferences).map(([key, value]) => `${key}: ${value}`),
    refinement?.brand ? `brand: ${refinement.brand}` : '',
    refinement?.colour ? `colour: ${refinement.colour}` : '',
    refinement?.material ? `material: ${refinement.material}` : '',
  ].filter(Boolean)
  const query = clean(market?.discovery?.query, 500)
    || clean(refinement?.query, 500)
    || (input.route === 'shopping' ? clean(input.goal, 500) : null)
  const budget = inrPrice(market?.max_total, 'INR')
    || (refinement?.budget && refinement.budget > 0 ? String(refinement.budget) : null)
    || inrPrice(input.runtime?.market_draft?.budget, 'INR')

  let selected = offers.findIndex((offer) => samePage(offer.url, input.currentUrl))
  if (selected < 0 && latest) {
    selected = offers.findIndex((offer) => samePage(offer.url, latest.source_url))
  }

  const health = input.health
  const doctorQuery = clean(health?.specialtySearch, 500)
    || clean(health?.specialty, 500)
    || (input.route === 'doctor' ? clean(input.goal, 500) : null)
  const doctorArea = clean(health?.area, 200)

  const payload: ToolContextPut = {}
  if (query) payload.query = query
  if (budget) payload.budget_inr = budget
  if (useCaseParts.length) payload.use_case = useCaseParts.join(', ').slice(0, 500)
  if (offers.length) {
    payload.offers = offers
    payload.selected_offer_index = selected >= 0 ? selected : 0
  }
  if (reviews.length) payload.reviews = reviews
  if (doctorQuery) payload.doctor_query = doctorQuery
  if (doctorArea) payload.doctor_area = doctorArea

  if (!Object.keys(payload).length) return null
  return { payload, offersCount: offers.length, reviewsCount: reviews.length, sources }
}
