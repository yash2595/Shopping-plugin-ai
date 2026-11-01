export interface ProductPricing { price: string | null; currency: string | null; in_stock: boolean | null }

/** Highlight only an actually observed public product link before native navigation. */
export function highlightObservedLink(destination: string): boolean {
  const target = new URL(destination)
  if (target.origin !== location.origin || !/\/dp\/[a-z0-9]{10}|\/p\/itm[a-z0-9]+/i.test(target.pathname)) return false
  for (const anchor of Array.from(document.querySelectorAll<HTMLAnchorElement>('a[href*="/dp/"], a[href*="/gp/product/"], a[href*="/p/itm"]')).slice(0, 100)) {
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
export function extractStructuredOffers(doc: Pick<Document, 'querySelectorAll'> = document, address: string = location.href) {
  const source = new URL(address)
  const offers: Record<string, unknown>[] = []
  if (source.protocol !== 'https:' || source.username || source.password || source.port ||
      !['www.amazon.in', 'amazon.in', 'www.flipkart.com', 'flipkart.com'].includes(source.hostname)) return offers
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
        if (!offer.url && !product.url || url.origin !== source.origin || url.username || url.password ||
            !(/\/(?:dp|gp\/product)\/[a-z0-9]{10}(?:\/|$)/i.test(url.pathname) || /\/p\/itm[a-z0-9]+(?:\/|$)/i.test(url.pathname))) return
        url.search = ''; url.hash = ''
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
export function extractOfferCandidates(doc: Pick<Document, 'querySelectorAll'> = document, address: string = location.href): string[] {
  const source = new URL(address), links: string[] = []
  if (source.protocol !== 'https:' || source.username || source.password || source.port) return links
  const amazon = ['amazon.in', 'www.amazon.in'].includes(source.hostname) && source.pathname === '/s'
  const flipkart = ['flipkart.com', 'www.flipkart.com'].includes(source.hostname) && source.pathname === '/search'
  if (!amazon && !flipkart) return links
  const selector = amazon ? '[data-component-type="s-search-result"] h2 a[href], [data-component-type="s-search-result"] a[href] h2' : 'a[href*="/p/itm"]'
  for (const node of Array.from(doc.querySelectorAll(selector)).slice(0, 100)) {
    const anchor = node.closest?.('a') || node
    if (links.length === 3) break
    if (typeof anchor.getBoundingClientRect !== 'function' || !anchor.getBoundingClientRect().width || !anchor.getBoundingClientRect().height) continue
    const href = anchor.getAttribute('href')
    if (!href || href.length > 3000) continue
    try {
      const url = new URL(href, source)
      if (url.origin !== source.origin || url.username || url.password ||
          !(amazon ? /\/(?:dp|gp\/product)\/[a-z0-9]{10}(?:\/|$)/i : /\/p\/itm[a-z0-9]+(?:\/|$)/i).test(url.pathname)) continue
      url.search = ''; url.hash = ''
      if (!links.includes(url.href)) links.push(url.href)
    } catch { /* Malformed links are not navigation instructions. */ }
  }
  return links
}
