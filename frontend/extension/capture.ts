import type { ProductPricing } from '../src/utils/offerExtractor'

/** Packaged isolated-world reader. No credentials, remote code or page messages. */
export function captureProduct(pricing: ProductPricing = { price: null, currency: null, in_stock: null }) {
  const url = new URL(location.href)
  const amazon = ['amazon.in', 'www.amazon.in'].includes(url.hostname)
  const flipkart = ['flipkart.com', 'www.flipkart.com'].includes(url.hostname)
  const id = amazon ? url.pathname.match(/\/(?:dp|gp\/product)\/([a-z0-9]{10})(?:\/|$)/i)?.[1] : url.pathname.match(/\/p\/(itm[a-z0-9]+)(?:\/|$)/i)?.[1]
  if (url.protocol !== 'https:' || url.username || url.password || !(amazon || flipkart) || !id) return { success: false, error: 'Amazon ya Flipkart ka product page kholo, phir try karo.' }
  const clip = (value: string, limit: number) => Array.from(value.trim()).slice(0, limit).join('')
  const { price, currency, in_stock: stock } = pricing
  const availability = stock === true ? 'in_stock' : stock === false ? 'out_of_stock' : 'unknown'
  const specs: Record<string, string> = {}
  for (const row of Array.from(document.querySelectorAll('#productDetails_techSpec_section_1 tr, #productDetails_detailBullets_sections1 tr, #technicalSpecifications_section_1 tr, table.specification tr, ._14cfVK tr')).slice(0, 100).sort((a, b) => Number(/camera|sensor|stabili|battery|processor|chipset|ram|memory|display|screen|refresh|storage|material|weight|warranty|size|brand|model/i.test(b.querySelector('th, td')?.textContent || '')) - Number(/camera|sensor|stabili|battery|processor|chipset|ram|memory|display|screen|refresh|storage|material|weight|warranty|size|brand|model/i.test(a.querySelector('th, td')?.textContent || '')))) {
    const cells = row.querySelectorAll('th, td')
    if (cells.length < 2) continue
    const key = clip(cells[0].textContent || '', 80), value = clip(cells[1].textContent || '', 500)
    if (key && value && Object.keys(specs).length < 30 && !['__proto__', 'constructor', 'prototype'].includes(key)) specs[key] = value
  }
  const reviews = []
  let chars = 0
  for (const node of Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).slice(0, 30)) {
    const text = clip(node.querySelector('[data-hook="review-body"], .ZmyHeo')?.textContent || '', 1000)
    const rating = Number(node.querySelector('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"], .XQDdHH')?.textContent?.trim().match(/^[1-5](?:\.0)?(?![\d.])/)?.[0])
    if (!text || !Number.isInteger(rating) || rating < 1 || rating > 5 || chars + text.length > 15000) continue
    chars += text.length
    reviews.push({ review_id: `review-${reviews.length}`, text, rating, verified_purchase_observed: /verified purchase/i.test(node.querySelector('[data-hook="avp-badge"]')?.textContent || '') ? true : null })
  }
  return { success: true, snapshot: { retailer: amazon ? 'amazon_in' : 'flipkart', retailer_product_id: id,
    title: clip(document.title, 500), url: url.origin + url.pathname, price: price || '0.00', currency: currency || '',
    availability, specs, reviews, captured_at: new Date().toISOString() } }
}
