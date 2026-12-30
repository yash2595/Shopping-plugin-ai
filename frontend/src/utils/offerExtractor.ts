export interface ProductPricing { price: string | null; currency: string | null; in_stock: boolean | null }

export interface RetailerProfile { origin: string; productPattern: string; search: boolean }
export interface ShoppingListingDetails {
  document_id: string; specs: Record<string, string>; review_snippets: string[]; offer_terms: string[];
  list_price: string | null; in_stock: boolean | null;
}
export interface ShoppingListing { url: string; title: string; price: string; currency: string; observed_at: string; rating?: number | null; rating_count?: number | null; details?: ShoppingListingDetails | null }

/** Trusted public shopping routes, shared by native/MV3 navigation and extraction. */
export function retailerProfile(address: string): RetailerProfile | null {
  try {
    const url = new URL(address), host = url.hostname.replace(/^www\./, '')
    if (url.protocol !== 'https:' || url.port || url.username || url.password || /\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(url.pathname)) return null
    const routes: Record<string, [string, boolean]> = {
      'amazon.in': ['\\/(?:dp|gp\\/product)\\/[a-z0-9]{10}(?:\\/|$)', url.pathname === '/s'],
      'flipkart.com': ['\\/p\\/itm[a-z0-9]+(?:\\/|$)', url.pathname === '/search'],
      'myntra.com': ['^\\/[^?#]+\\/\\d{5,}\\/buy\\/?$', !/\/buy\/?$/.test(url.pathname) && /^\/[\w%+-]+\/?$/.test(url.pathname)],
      'ajio.com': ['^\\/[^?#]+\\/p\\/\\d{6,}\\/?$', /^\/search\/?$/.test(url.pathname)],
      'nykaafashion.com': ['^\\/[^?#]+\\/p\\/\\d+\\/?$', /^\/catalogsearch\/result\/?$/.test(url.pathname)],
      'tatacliq.com': ['^\\/[^?#]+\\/p-mp[\\w-]+\\/?$', /^\/search\/?$/.test(url.pathname)],
      'in.puma.com': ['^\\/in\\/en\\/pd\\/[^/]+\\/\\d+\\/?$', /^\/in\/en\/search\/?$/.test(url.pathname)],
      'nike.com': ['^\\/in\\/t\\/[^/]+\\/[^/]+\\/?$', /^\/in\/w\/?$/.test(url.pathname)],
      'adidas.co.in': ['^\\/[^/]+\\/[a-z0-9]{5,12}\\.html$', /^\/search\/?$/.test(url.pathname)],
      'croma.com': ['^\\/[^?#]+\\/p\\/\\d+\\/?$', /^\/searchB\/?$/.test(url.pathname)],
      'reliancedigital.in': ['^\\/product\\/[^/?#]+\\/?$|^\\/[^?#]+\\/p\\/\\d+\\/?$', /^\/search\/?$/.test(url.pathname)],
      'nykaa.com': ['^\\/[^?#]+\\/p\\/\\d+\\/?$', /^\/search\/result\/?$/.test(url.pathname)],
      'ikea.com': ['^\\/in\\/en\\/p\\/[^/]+-\\d{8}\\/?$', /^\/in\/en\/search\/?$/.test(url.pathname)],
      'bigbasket.com': ['^\\/pd\\/\\d+\\/[^/]+\\/?$', /^\/ps\/?$/.test(url.pathname)],
      'crossword.in': ['^\\/products\\/[^/]+\\/?$', /^\/search\/?$/.test(url.pathname)],
      'pepperfry.com': ['^\\/product\\/[^/]+-\\d+\\.html$', /^\/site_product\/search\/?$/.test(url.pathname)],
      'urbanladder.com': ['^\\/product\\/[^/]+\\/?$|^\\/products\\/(?!search(?:/|$))[^/]+\\/?$', /^\/products(?:\/search)?\/?$/.test(url.pathname)],
      'hamleys.in': ['^\\/product\\/[^/]+\\/?$|^\\/products\\/[^/]+\\/?$', /^\/products\/?$/.test(url.pathname)],
      'decathlon.in': ['^\\/p\\/\\d+\\/[^?#]+$', /^\/search\/?$/.test(url.pathname)],
    }
    const entry = routes[host]
    if (!entry || !entry[1] && !new RegExp(entry[0], 'i').test(url.pathname)) return null
    return { origin: url.origin, productPattern: entry[0], search: entry[1] }
  } catch { return null }
}

/** Reversible display filter over loaded review cards; never clicks retailer controls. */
export function filterRenderedReviews(rating: number): { success: boolean; message: string } {
  if (!Number.isInteger(rating) || rating < 0 || rating > 5) return { success: false, message: '1 se 5 ke beech ka star chuno, ya chhantna hata do.' }
  const marker = 'data-saarthi-review-display'
  const rows = Array.from(document.querySelectorAll<HTMLElement>('[data-hook="review"], ._27M-vq')).slice(0, 30)
    .filter((node) => node.hasAttribute(marker) || node.getClientRects().length > 0)
  if (!rows.length) return { success: false, message: 'Load hue reviews nahi mile. Pehle reviews wala hissa kholo, phir chhantungi.' }
  if (rating === 0) {
    for (const row of rows) if (row.hasAttribute(marker)) { row.style.display = row.getAttribute(marker) || ''; row.removeAttribute(marker) }
    return { success: true, message: 'Reviews chhantna hata diya. Load hue saare reviews dikh rahe hain.' }
  }
  const observed = rows.map((row) => {
    const stars = row.querySelector('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"], .XQDdHH')
    const text = (stars?.textContent || '').trim()
    const value = Number(text.match(/^([1-5])(?:\.0)?(?:\s|$)/)?.[1])
    return { row, value }
  })
  const matches = observed.filter((item) => item.value === rating)
  if (!matches.length) {
    rows[0].scrollIntoView({ block: 'center', behavior: 'instant' })
    return { success: false, message: `No ${rating}-star review was found in the loaded sample. No filter was changed; this does not describe all retailer reviews.` }
  }
  for (const { row, value } of observed) {
    if (!row.hasAttribute(marker)) row.setAttribute(marker, row.style.display)
    row.style.display = value === rating ? row.getAttribute(marker) || '' : 'none'
  }
  matches[0].row.scrollIntoView({ block: 'center', behavior: 'instant' })
  return { success: true, message: `Showing ${matches.length} matching ${rating}-star review(s) in a sample of up to 30 loaded cards. Only that sample is filtered; later or unread cards may remain visible.` }
}

/** Highlight only an actually observed public product link before native navigation. */
export function highlightObservedLink(destination: string, profile?: RetailerProfile | null): boolean {
  const target = new URL(destination)
  const pattern = profile && profile.origin === target.origin ? new RegExp(profile.productPattern, 'i') : /\/dp\/[a-z0-9]{10}|\/p\/itm[a-z0-9]+/i
  if (target.origin !== location.origin || !pattern.test(target.pathname)) return false
  for (const anchor of Array.from(document.querySelectorAll<HTMLAnchorElement>('a[href]')).slice(0, 300)) {
    try {
      const url = new URL(anchor.href, location.href)
      if (url.origin !== target.origin || url.pathname !== target.pathname || !anchor.getClientRects().length) continue
      const previous = anchor.style.outline
      anchor.scrollIntoView({ block: 'center', behavior: 'instant' })
      anchor.style.outline = '4px solid #22d3ee'
      anchor.setAttribute('data-saarthi-target', 'opening')
      setTimeout(() => { anchor.style.outline = previous; anchor.removeAttribute('data-saarthi-target') }, 1600)
      return true
    } catch { /* An invalid page link is not a navigation target. */ }
  }
  return false
}

/** Shared, isolated-world PDP pricing reader. Related listings cannot supply the PDP's facts. */
export function readProductPricing(doc: Pick<Document, 'querySelectorAll' | 'querySelector'> = document, address: string = location.href): ProductPricing {
  const unknown: ProductPricing = { price: null, currency: null, in_stock: null }
  const source = new URL(address)
  if (source.protocol !== 'https:' || source.username || source.password || source.port || !['amazon.in', 'www.amazon.in', 'flipkart.com', 'www.flipkart.com'].includes(source.hostname)) return unknown
  const productId = (url: URL) => (url.pathname.match(/\/(?:dp|gp\/product|ASIN)\/([a-z0-9]{10})(?:\/|$)/i)?.[1] || url.pathname.match(/\/p\/(itm[a-z0-9]+)(?:\/|$)/i)?.[1] || '').toLowerCase()
  const id = productId(source)
  if (!id) return unknown
  const money = (value: unknown) => {
    if (String(value ?? '').length > 64) return null
    const match = String(value ?? '').trim().match(/^(?:₹|INR|Rs\.?)?\s*((?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?)$/i)
    const amount = match ? Number(match[1].replaceAll(',', '')) : 0
    return match && amount > 0 && amount < 1e12 ? match[1].replaceAll(',', '') : null
  }
  const products: Record<string, unknown>[] = []
  let nodes = 0, incomplete = false
  const walk = (value: unknown, depth: number) => {
    if (++nodes > 300 || depth > 5) { incomplete = true; return }
    if (!value || typeof value !== 'object') return
    if (Array.isArray(value)) { if (value.length > 100) incomplete = true; for (const item of value.slice(0, 100)) walk(item, depth + 1); return }
    const item = value as Record<string, unknown>
    if (['Product', 'https://schema.org/Product', 'http://schema.org/Product'].includes(String(item['@type']))) products.push(item)
    else if (item['@graph']) walk(item['@graph'], depth + 1)
  }
  const scripts = Array.from(doc.querySelectorAll('script[type="application/ld+json"]'))
  if (scripts.length > 20) incomplete = true
  for (const script of scripts.slice(0, 20)) {
    const body = script.textContent || ''
    if (body.length > 100000) { incomplete = true; continue }
    try { walk(JSON.parse(body), 0) } catch { incomplete = true }
  }
  const observations: ProductPricing[] = []
  for (const item of incomplete ? [] : products) {
    const raw = Array.isArray(item.offers) ? item.offers.length === 1 ? item.offers[0] : null : item.offers
    if (!raw || typeof raw !== 'object') continue
    const offer = raw as Record<string, unknown>
    if (offer['@type'] && !['Offer', 'https://schema.org/Offer', 'http://schema.org/Offer'].includes(String(offer['@type']))) continue
    const links = [item.url, offer.url].filter((value) => value !== undefined && value !== null)
    if (!links.length && (products.length !== 1 || incomplete)) continue
    if (!links.every((value) => { try { if (typeof value !== 'string') return false; const url = new URL(value, source); return url.origin === source.origin && !url.username && !url.password && productId(url) === id } catch { return false } })) continue
    const stock = String(offer.availability || '')
    const isStock = (kind: string) => [kind, `https://schema.org/${kind}`, `http://schema.org/${kind}`].includes(stock)
    observations.push({ price: money(offer.price), currency: /^[A-Z]{3}$/.test(String(offer.priceCurrency || '')) ? String(offer.priceCurrency) : null,
      in_stock: isStock('InStock') ? true : isStock('OutOfStock') ? false : null })
  }
  let read = observations[0] || { ...unknown }
  if (observations.some((item) => Number(item.price) !== Number(read.price) || item.currency !== read.currency || item.in_stock !== read.in_stock)) return unknown
  if (!read.price) {
    const price = doc.querySelector('meta[property="product:price:amount"], meta[property="og:price:amount"]')?.getAttribute('content')
    const currency = doc.querySelector('meta[property="product:price:currency"], meta[property="og:price:currency"]')?.getAttribute('content') || ''
    read = { ...read, price: money(price), currency: /^[A-Z]{3}$/.test(currency) ? currency : null }
  }
  const visible = doc.querySelector('#corePriceDisplay_desktop_feature_div .a-offscreen, #corePrice_feature_div .a-offscreen, #priceblock_ourprice, #priceblock_dealprice')?.textContent || ''
  const visiblePrice = money(visible), visibleCurrency = /₹|INR|Rs\.?/i.test(visible) ? 'INR' : null
  if (visiblePrice && read.price && (Number(visiblePrice) !== Number(read.price) || visibleCurrency && read.currency && visibleCurrency !== read.currency)) return unknown
  if (visiblePrice && !read.price) read.price = visiblePrice
  if (visiblePrice && visibleCurrency && !read.currency) read.currency = visibleCurrency
  return read
}

/** Runs without privileges in the retailer document. No requested identity is input. */
export function extractStructuredOffers(doc: Pick<Document, 'querySelectorAll'> | null = document, address: string | null = location.href, profile?: RetailerProfile | null) {
  doc ||= document; address ||= location.href
  const source = new URL(address)
  const offers: Record<string, unknown>[] = []
  if (source.protocol !== 'https:' || source.username || source.password || source.port ||
      !(profile?.origin === source.origin || ['www.amazon.in', 'amazon.in', 'www.flipkart.com', 'flipkart.com'].includes(source.hostname))) return offers
  const productPattern = profile ? new RegExp(profile.productPattern, 'i') : /\/(?:dp|gp\/product)\/[a-z0-9]{10}(?:\/|$)|\/p\/itm[a-z0-9]+(?:\/|$)/i
  const text = (value: unknown) => typeof value === 'string' && value.trim().length > 0 && value.trim().length <= 200 && !Array.from(value).some((c) => c.charCodeAt(0) < 32) ? value.trim() : null
  const money = (value: unknown) => (typeof value === 'string' || typeof value === 'number') && /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(String(value)) ? String(value) : null
  const name = (value: unknown): string | null => text(value) || (value && typeof value === 'object' ? text((value as Record<string, unknown>).name) : null)
  const schema = (value: unknown, label: string) => value === label || value === `https://schema.org/${label}` || value === `http://schema.org/${label}`
  const seen = new Set<string>()
  let nodes = 0
  const walk = (value: unknown, depth: number) => {
    if (++nodes > 400 || depth > 6 || offers.length >= 20 || !value || typeof value !== 'object') return
    if (Array.isArray(value)) { for (const item of value.slice(0, 100)) walk(item, depth + 1); return }
    const product = value as Record<string, unknown>
    if (schema(product['@type'], 'Product')) {
      const raw = Array.isArray(product.offers) ? product.offers.length === 1 ? product.offers[0] : null : product.offers
      if (!raw || typeof raw !== 'object') return
      const offer = raw as Record<string, unknown>
      if (!schema(offer['@type'], 'Offer')) return
      const brand = name(product.brand), model = text(product.model), seller = name(offer.seller)
      const condition = ['New', 'Used', 'Refurbished'].find((kind) => schema(offer.itemCondition, `${kind}Condition`))?.toLowerCase()
      const price = money(offer.price), currency = text(offer.priceCurrency)
      if (!brand || !model || !seller || !condition || !price || Number(price) <= 0 || !currency || !/^[A-Z]{3}$/.test(currency)) return
      const attributes: Record<string, string> = Object.create(null)
      for (const field of ['color', 'size']) { const v = text(product[field]); if (v) attributes[field === 'color' ? 'colour' : field] = v }
      if (Array.isArray(product.additionalProperty) && product.additionalProperty.length > 20) return
      for (const entry of (Array.isArray(product.additionalProperty) ? product.additionalProperty : [])) {
        if (!entry || typeof entry !== 'object') continue
        const key = text(entry.name), v = text(entry.value)
        if (!key || !v) continue
        const normalized = key.toLowerCase().replace(/\s+/g, ' ')
        if (Object.hasOwn(attributes, normalized) && attributes[normalized] !== v) return
        attributes[normalized] = v
      }
      if (!Object.keys(attributes).length || Object.keys(attributes).length > 20) return
      try {
        const url = new URL(String(offer.url || product.url || ''), source)
        if (!offer.url && !product.url || url.origin !== source.origin || url.username || url.password || !productPattern.test(url.pathname) || /\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(decodeURIComponent(url.pathname))) return
        const variant = [...url.searchParams].filter(([key, value]) => /^(?:size|swatch|color|colour|skuId|variant|pid)$/i.test(key) && /^[\w.-]{1,100}$/.test(value))
        url.search = ''; url.hash = ''
        for (const [key, value] of variant) url.searchParams.append(key, value)
        if (seen.has(url.href)) return
        seen.add(url.href)
        const description = text(offer.description)
        const discountNote = description && /\b(bank|card|coupon|cashback|discount|offer)\b/i.test(description) ? description : null
        offers.push({ identity: { brand, model, condition, attributes }, url: url.href, seller,
          price, currency, in_stock: schema(offer.availability, 'InStock') ? true : schema(offer.availability, 'OutOfStock') ? false : null,
          // Search snippets do not establish delivery-context charges or final taxes.
          shipping: null, extra_tax_and_fees: null, conditional_discount_note: discountNote })
      } catch { /* Ignore malformed retailer data. */ }
      return
    }
    for (const key of ['@graph', 'itemListElement', 'item']) if (product[key]) walk(product[key], depth + 1)
  }
  for (const script of Array.from(doc.querySelectorAll('script[type="application/ld+json"]')).slice(0, 20)) {
    const body = script.textContent || ''
    if (body.length > 100000) continue
    try { walk(JSON.parse(body), 0) } catch { /* Non-JSON content is never executed. */ }
  }
  return offers
}

/** Observed result links only; no hidden pages or model-selected destinations. */
export function extractOfferCandidates(doc: Pick<Document, 'querySelectorAll'> | null = document, address: string | null = location.href, profile?: RetailerProfile | null): string[] {
  doc ||= document; address ||= location.href
  const source = new URL(address), links: string[] = []
  if (source.protocol !== 'https:' || source.username || source.password || source.port) return links
  const amazon = ['amazon.in', 'www.amazon.in'].includes(source.hostname) && source.pathname === '/s'
  const flipkart = ['flipkart.com', 'www.flipkart.com'].includes(source.hostname) && source.pathname === '/search'
  if (!amazon && !flipkart && !(profile?.origin === source.origin && profile.search)) return links
  const pattern = profile ? new RegExp(profile.productPattern, 'i') : amazon ? /\/(?:dp|gp\/product)\/[a-z0-9]{10}(?:\/|$)/i : /\/p\/itm[a-z0-9]+(?:\/|$)/i
  const selector = amazon ? '[data-component-type="s-search-result"] h2 a[href], [data-component-type="s-search-result"] a[href] h2' : flipkart ? 'a[href*="/p/itm"]' : 'a[href]'
  for (const node of Array.from(doc.querySelectorAll(selector)).slice(0, 300)) {
    const anchor = node.closest?.('a') || node
    if (links.length === 3) break
    if (typeof anchor.getBoundingClientRect !== 'function' || !anchor.getBoundingClientRect().width || !anchor.getBoundingClientRect().height) continue
    const href = anchor.getAttribute('href')
    if (!href || href.length > 3000) continue
    try {
      const url = new URL(href, source)
      if (url.origin !== source.origin || url.username || url.password || /\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(decodeURIComponent(url.pathname)) ||
          !pattern.test(url.pathname)) continue
      const variant = [...url.searchParams].filter(([key, value]) => /^(?:size|swatch|color|colour|skuId|variant|pid)$/i.test(key) && /^[\w.-]{1,100}$/.test(value))
      url.search = ''; url.hash = ''
      for (const [key, value] of variant) url.searchParams.append(key, value)
      if (!links.includes(url.href)) links.push(url.href)
    } catch { /* Malformed links are not navigation instructions. */ }
  }
  return links
}

/** Partial public catalogue evidence is displayed separately and never ranked. */
export function extractShoppingListings(doc: Pick<Document, 'querySelectorAll'> | null = document, address: string | null = location.href, profile?: RetailerProfile | null) {
  doc ||= document; address ||= location.href
  const source = new URL(address), items: Omit<ShoppingListing, 'observed_at'>[] = []
  if (!profile || source.origin !== profile.origin || source.protocol !== 'https:' || source.username || source.password || source.port) return items
  const pattern = new RegExp(profile.productPattern, 'i'), seen = new Set<string>()
  let visited = 0
  const walk = (value: unknown, depth: number) => {
    if (++visited > 300 || depth > 6 || items.length === 3 || !value || typeof value !== 'object') return
    if (Array.isArray(value)) { for (const part of value.slice(0, 100)) walk(part, depth + 1); return }
    const product = value as Record<string, unknown>
    if (['Product', 'https://schema.org/Product', 'http://schema.org/Product'].includes(String(product['@type']))) {
      const raw = Array.isArray(product.offers) ? product.offers.length === 1 ? product.offers[0] : null : product.offers
      if (raw && typeof raw === 'object') {
        const offer = raw as Record<string, unknown>
        const title = typeof product.name === 'string' ? product.name.trim() : ''
        const price = String(offer.price ?? ''), currency = String(offer.priceCurrency ?? '')
        if (title && title.length <= 200 && /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(price) && Number(price) > 0 && /^[A-Z]{3}$/.test(currency)) {
          try {
            const url = new URL(String(offer.url || product.url || (!profile.search ? source.href : '')), source)
            if ((offer.url || product.url || !profile.search) && url.origin === source.origin && !url.username && !url.password && pattern.test(url.pathname) && !/\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(decodeURIComponent(url.pathname)) && (profile.search || url.pathname === source.pathname)) {
              const variant = [...url.searchParams].filter(([key, val]) => /^(?:size|swatch|color|colour|skuId|variant|pid)$/i.test(key) && /^[\w.-]{1,100}$/.test(val))
              url.search = ''; url.hash = ''
              for (const [key, val] of variant) url.searchParams.append(key, val)
              if (!seen.has(url.href)) {
                seen.add(url.href)
                // Rating sirf page ke JSON-LD aggregateRating se; na ho
                // ya seema se bahar ho to null — invent kabhi nahi.
                const agg = product.aggregateRating && typeof product.aggregateRating === 'object'
                  ? product.aggregateRating as Record<string, unknown> : null
                const rawRating = agg?.ratingValue
                const ratingValue = typeof rawRating === 'number' || typeof rawRating === 'string' && /^\d(?:\.\d)?$/.test(rawRating)
                  ? Number(rawRating) : NaN
                const rawCount = agg?.reviewCount ?? agg?.ratingCount
                const countValue = typeof rawCount === 'number' || typeof rawCount === 'string' && /^\d+$/.test(rawCount)
                  ? Number(rawCount) : NaN
                items.push({
                  url: url.href, title, price, currency,
                  rating: Number.isFinite(ratingValue) && ratingValue > 0 && ratingValue <= 5
                    ? Math.round(ratingValue * 10) / 10 : null,
                  rating_count: Number.isSafeInteger(countValue) && countValue >= 0 ? countValue : null,
                })
              }
            }
          } catch { /* A malformed listing is not evidence. */ }
        }
      }
    }
    for (const key of ['@graph', 'itemListElement', 'item', 'hasVariant']) if (product[key]) walk(product[key], depth + 1)
  }
  for (const script of Array.from(doc.querySelectorAll('script[type="application/ld+json"]')).slice(0, 20)) {
    const body = script.textContent || ''
    if (body.length <= 100000) try { walk(JSON.parse(body), 0) } catch { /* Data only, never evaluated. */ }
  }
  return items
}

/** Public product-page facts/promotions; eligibility is never inferred or applied. */
export function captureShoppingBenefits(doc: Pick<Document, 'querySelectorAll'> | null = document, address: string | null = location.href, profile?: RetailerProfile | null) {
  doc ||= document; address ||= location.href
  const result: { offer_terms: string[]; list_price: string | null; list_price_currency: string | null; specs?: Record<string, string>; title?: string;
    reviews?: { review_id: string; text: string; rating: number; verified_purchase_observed: null }[] } = { offer_terms: [], list_price: null, list_price_currency: null }
  const source = new URL(address)
  if (!profile || profile.search || source.protocol !== 'https:' || source.origin !== profile.origin || source.username || source.password || source.port || !new RegExp(profile.productPattern, 'i').test(source.pathname)) return result
  if (['flipkart.com', 'www.flipkart.com'].includes(source.hostname)) {
    // Current Flipkart product specifications are label/value grids, not tables.
    const observed: [string, string][] = []
    for (const row of Array.from(doc.querySelectorAll('.grid-formation-dynamic > div')).slice(0, 160)) {
      const cells = Array.from(row.querySelectorAll(':scope > div[font]'))
      if (cells.length !== 2 || !row.getBoundingClientRect?.().width || !row.getBoundingClientRect?.().height) continue
      const key = (cells[0].textContent || '').trim(), value = (cells[1].textContent || '').trim()
      if (key && key.length <= 80 && value && value.length <= 240 && !['__proto__', 'constructor', 'prototype'].includes(key.toLowerCase())) observed.push([key, value])
    }
    const labels = observed.map(([key]) => key.toLowerCase())
    if (observed.length && new Set(labels).size === labels.length) {
      const relevant = /camera|sensor|stabili|battery|processor|chipset|ram|memory|display|screen|refresh|storage|material|weight|warranty|size|brand|model/i
      observed.sort((a, b) => Number(relevant.test(b[0])) - Number(relevant.test(a[0])))
      result.specs = Object.fromEntries(observed.slice(0, 20))
    }
    const titles = Array.from(doc.querySelectorAll('h1')).filter((node) => node.getBoundingClientRect?.().width && node.getBoundingClientRect?.().height).map((node) => (node.textContent || '').trim()).filter(Boolean)
    if (titles.length === 1 && titles[0].length <= 500) result.title = titles[0]
  }
  const seen = new Set<string>()
  for (const node of Array.from(doc.querySelectorAll('li, [data-testid*="offer"], #sopp_feature_div .a-row, #container span, div[dir="auto"]')).slice(0, 900)) {
    if (!node.getBoundingClientRect?.().width || !node.getBoundingClientRect?.().height) continue
    if (node.closest?.('a[href*="/p/"], a[href*="/dp/"], a[href*="/gp/product/"]')) continue
    let text = ((node as HTMLElement).innerText || node.textContent || '').replace(/\s+/g, ' ').trim()
    if (['flipkart.com', 'www.flipkart.com'].includes(source.hostname) && /₹[\d,]+\s*off/i.test(text)) {
      let parent = node.parentElement
      for (let depth = 0; parent && depth < 4; depth++, parent = parent.parentElement) {
        const full = (parent.innerText || '').replace(/\s+/g, ' ').trim()
        if (full.length > 500) break
        if (/credit|debit|cashback|coupon|bank|exchange/i.test(full) && /₹[\d,]+\s*off/i.test(full)) { text = full; break }
      }
    }
    if (text.length < 12 || text.length > 500 || !/bank offer|cashback|coupon|special price|discount|exchange.*off|save\s+[₹\d]/i.test(text) || !/[₹%]|\b(?:INR|Rs\.?|\d+\s*off)\b/i.test(text)) continue
    if (!seen.has(text)) { seen.add(text); result.offer_terms.push(text) }
    if (result.offer_terms.length === 4) break
  }
  let nodes = 0, incomplete = false
  const products: Record<string, unknown>[] = []
  const walk = (value: unknown, depth: number) => {
    if (++nodes > 300 || depth > 6) { incomplete = true; return }
    if (!value || typeof value !== 'object') return
    if (Array.isArray(value)) { if (value.length > 100) incomplete = true; for (const item of value.slice(0, 100)) walk(item, depth + 1); return }
    const item = value as Record<string, unknown>
    if (['Product', 'https://schema.org/Product', 'http://schema.org/Product'].includes(String(item['@type']))) products.push(item)
    else if (item['@graph']) walk(item['@graph'], depth + 1)
  }
  const scripts = Array.from(doc.querySelectorAll('script[type="application/ld+json"]'))
  if (scripts.length > 20) return result
  for (const script of scripts) {
    const raw = script.textContent || ''
    if (raw.length > 100000) { incomplete = true; continue }
    try { walk(JSON.parse(raw), 0) } catch { incomplete = true }
  }
  if (incomplete) return result
  const prices = new Set<string>()
  const variantKeys = /^(?:size|swatch|color|colour|skuId|variant|pid)$/i
  const selected = [...source.searchParams].filter(([key]) => variantKeys.test(key))
  if (new Set(selected.map(([key]) => key.toLowerCase())).size !== selected.length) return result
  for (const product of products) {
    const raw = Array.isArray(product.offers) ? product.offers.length === 1 ? product.offers[0] : null : product.offers
    if (!raw || typeof raw !== 'object') continue
    const offer = raw as Record<string, unknown>
    if (!['Offer', 'https://schema.org/Offer', 'http://schema.org/Offer'].includes(String(offer['@type']))) continue
    const links = [product.url, offer.url].filter((value) => value != null)
    const skuBound = ['flipkart.com', 'www.flipkart.com'].includes(source.hostname) && selected.length === 1 && selected[0][0].toLowerCase() === 'pid' && typeof product.sku === 'string' && product.sku === selected[0][1]
    let bound = selected.length === 0 || skuBound
    if (!links.length && !skuBound || !links.every((value) => {
      try {
        if (typeof value !== 'string') return false
        const url = new URL(value, source)
        if (url.origin !== source.origin || url.pathname !== source.pathname || url.username || url.password) return false
        const observed = [...url.searchParams].filter(([key]) => variantKeys.test(key))
        if (new Set(observed.map(([key]) => key.toLowerCase())).size !== observed.length || observed.some(([key, val]) => source.searchParams.get(key) !== val)) return false
        if (selected.every(([key, val]) => url.searchParams.get(key) === val)) bound = true
        return true
      } catch { return false }
    }) || !bound) continue
    const currency = typeof offer.priceCurrency === 'string' ? offer.priceCurrency : ''
    if (!/^[A-Z]{3}$/.test(currency)) continue
    const validFrom = offer.validFrom, validUntil = offer.priceValidUntil || offer.validThrough
    if (validFrom && (!Number.isFinite(Date.parse(String(validFrom))) || Date.parse(String(validFrom)) > Date.now()) || validUntil && (!Number.isFinite(Date.parse(String(validUntil))) || Date.parse(String(validUntil)) < Date.now())) continue
    const reviews = Array.isArray(product.review) ? product.review : product.review ? [product.review] : []
    if (reviews.length <= 10) {
      const observed: { review_id: string; text: string; rating: number; verified_purchase_observed: null }[] = []
      for (const review of reviews) {
        if (!review || typeof review !== 'object' || !['Review', 'https://schema.org/Review', 'http://schema.org/Review'].includes(String(review['@type']))) continue
        const text = typeof review.reviewBody === 'string' ? review.reviewBody.trim() : ''
        const rawRating = review.reviewRating?.ratingValue
        const rating = typeof rawRating === 'number' || typeof rawRating === 'string' && /^[1-5](?:\.0)?$/.test(rawRating) ? Number(rawRating) : NaN
        if (!text || Array.from(text).length > 360 || !Number.isInteger(rating) || rating < 1 || rating > 5) continue
        if (!observed.some((value) => value.text === text)) observed.push({ review_id: `review-${observed.length}`, text, rating, verified_purchase_observed: null })
        if (observed.length === 3) break
      }
      if (observed.length && products.length === 1) result.reviews = observed
    }
    const specifications = Array.isArray(offer.priceSpecification) ? offer.priceSpecification : [offer.priceSpecification]
    if (specifications.length > 10) continue
    for (const spec of specifications) {
      if (!spec || typeof spec !== 'object' || spec.validForMemberTier || !['UnitPriceSpecification', 'https://schema.org/UnitPriceSpecification'].includes(spec['@type'])) continue
      if (!['StrikethroughPrice', 'ListPrice', 'https://schema.org/StrikethroughPrice', 'https://schema.org/ListPrice'].includes(spec.priceType) || spec.priceCurrency !== currency) continue
      if ((typeof spec.price === 'string' || typeof spec.price === 'number') && /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(String(spec.price)) && Number(spec.price) > 0) prices.add(currency + ':' + String(spec.price))
    }
  }
  if (prices.size === 1) { const [currency, price] = [...prices][0].split(':'); result.list_price = price; result.list_price_currency = currency }
  return result
}

/** Generic product facts from matching public JSON-LD; no inferred reviews or variants. */
export function captureStructuredProduct(doc: Pick<Document, 'querySelectorAll'> | null = document, address: string | null = location.href, profile?: RetailerProfile | null) {
  doc ||= document; address ||= location.href
  const source = new URL(address)
  const failed = { success: false as const, error: 'Product ki pakki jaankari page se nahi mili.' }
  if (!profile || profile.search || profile.origin !== source.origin || source.username || source.password || source.port || !new RegExp(profile.productPattern, 'i').test(source.pathname)) return failed
  const variantKey = /^(?:size|swatch|color|colour|skuId|variant|pid)$/i
  const trackingKey = /^(?:utm_[\w-]+|gad_[\w-]+|gclid|gclsrc|fbclid|msclkid|yclid|ttclid|ref(?:_[\w-]+)?|_pos|_sid|_ss|source|tag|token|email|session|tracking)$/i
  const variants = new Map<string, string>()
  if ([...source.searchParams].length > 20) return failed
  for (const [key, value] of source.searchParams) {
    if (!variantKey.test(key)) { if (!trackingKey.test(key)) return failed; continue }
    const normalized = key.toLowerCase()
    if (variants.has(normalized) || !/^[\w.-]{1,100}$/.test(value)) return failed
    variants.set(normalized, value)
  }
  const products: Record<string, unknown>[] = []
  let nodes = 0, incomplete = false
  const walk = (value: unknown, depth: number) => {
    if (++nodes > 300 || depth > 6) { incomplete = true; return }
    if (!value || typeof value !== 'object') return
    if (Array.isArray(value)) { if (value.length > 100) incomplete = true; for (const item of value.slice(0, 100)) walk(item, depth + 1); return }
    const item = value as Record<string, unknown>
    if (['Product', 'https://schema.org/Product', 'http://schema.org/Product'].includes(String(item['@type']))) products.push(item)
    else if (item['@graph']) walk(item['@graph'], depth + 1)
  }
  const scripts = Array.from(doc.querySelectorAll('script[type="application/ld+json"]'))
  if (scripts.length > 20) return failed
  for (const script of scripts) {
    const raw = script.textContent || ''
    if (raw.length > 100000) { incomplete = true; continue }
    try { walk(JSON.parse(raw), 0) } catch { incomplete = true }
  }
  if (incomplete) return failed
  const clip = (value: unknown, limit = 500) => typeof value === 'string' && value.trim() && value.trim().length <= limit ? value.trim() : null
  const results: { title: string; price: string; currency: string; specs: Record<string, string>; availability: string }[] = []
  for (const product of products) {
    const title = clip(product.name)
    if (!title) continue
    const raw = Array.isArray(product.offers) ? product.offers.length === 1 ? product.offers[0] : null : product.offers
    const candidate = raw && typeof raw === 'object' ? raw as Record<string, unknown> : {}
    const offer = !candidate['@type'] || ['Offer', 'https://schema.org/Offer', 'http://schema.org/Offer'].includes(String(candidate['@type'])) ? candidate : {}
    const links = [product.url, offer.url].filter((value) => value != null)
    if (!links.length && products.length !== 1) continue
    let boundVariant = variants.size === 0
    if (!links.every((value) => {
      try {
        if (typeof value !== 'string') return false
        const url = new URL(value, source), observed = new Map<string, string>()
        if (url.origin !== source.origin || url.username || url.password || url.pathname !== source.pathname) return false
        if ([...url.searchParams].length > 20) return false
        for (const [key, val] of url.searchParams) {
          if (!variantKey.test(key)) { if (!trackingKey.test(key)) return false; continue }
          const normalized = key.toLowerCase()
          if (observed.has(normalized) || variants.get(normalized) !== val) return false
          observed.set(normalized, val)
        }
        if (observed.size === variants.size) boundVariant = true
        return true
      } catch { return false }
    })) continue
    if (!boundVariant) continue
    const specs: Record<string, string> = Object.create(null)
    for (const field of ['brand', 'model', 'sku', 'gtin', 'gtin13', 'isbn', 'color', 'size', 'material', 'weight']) {
      const value = field === 'brand' && typeof product.brand === 'object' && product.brand ? (product.brand as Record<string, unknown>).name : product[field]
      const text = clip(value)
      if (text) specs[field === 'color' ? 'colour' : field] = text
    }
    if (Array.isArray(product.additionalProperty) && product.additionalProperty.length <= 20) for (const entry of product.additionalProperty) {
      const key = clip(entry?.name, 80), value = clip(entry?.value)
      if (key && value && !['__proto__', 'constructor', 'prototype'].includes(key.toLowerCase()) && Object.keys(specs).length < 30) {
        if (Object.hasOwn(specs, key) && specs[key] !== value) return failed
        specs[key] = value
      }
    }
    const price = (typeof offer.price === 'string' || typeof offer.price === 'number') && /^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$/.test(String(offer.price)) && Number(offer.price) > 0 ? String(offer.price) : '0.00'
    const currency = price !== '0.00' && typeof offer.priceCurrency === 'string' && /^[A-Z]{3}$/.test(offer.priceCurrency) ? offer.priceCurrency : ''
    const stock = typeof offer.availability === 'string' ? offer.availability : ''
    const is = (kind: string) => [kind, `https://schema.org/${kind}`, `http://schema.org/${kind}`].includes(stock)
    results.push({ title, price: currency ? price : '0.00', currency, specs, availability: is('InStock') ? 'in_stock' : is('OutOfStock') ? 'out_of_stock' : 'unknown' })
  }
  if (!results.length || results.some((item) => JSON.stringify(item) !== JSON.stringify(results[0]))) return failed
  const clean = new URL(source.origin + source.pathname)
  for (const [key, value] of source.searchParams) if (/^(?:size|swatch|color|colour|skuId|variant|pid)$/i.test(key) && /^[\w.-]{1,100}$/.test(value)) clean.searchParams.append(key, value)
  let hash = 2166136261
  for (const char of clean.href) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619) >>> 0
  return { success: true as const, snapshot: { ...results[0], retailer: source.hostname.replace(/^www\./, ''), retailer_product_id: 'structured-' + hash.toString(16), url: clean.href, captured_at: new Date().toISOString(), document_id: '', reviews: [] } }
}
