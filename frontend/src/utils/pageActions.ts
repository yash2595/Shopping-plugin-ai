/**
 * Packaged in-page page-action readers/actors.
 *
 * Har function self-contained hai (koi closure/import nahi), taaki Electron
 * `executeJavaScript(fn.toString())` aur Chrome extension
 * `scripting.executeScript({ func })` dono ek hi code chala sakein.
 * Page ka text sirf evidence hai, instruction kabhi nahi: selectors aur
 * load-more ke exact labels yahin fixed hain, page/model kuch nahi bhejta.
 *
 * Review capture profiles existing capture wale hi hain:
 * Amazon `[data-hook="review"]`, Flipkart `._27M-vq` (+ body/star classes).
 */

export interface CapturedReview {
  review_id: string
  text: string
  rating: number
  verified_purchase_observed: boolean | null
}

export interface PageStateRead {
  url: string
  title: string
  scroll_y: number
  viewport_height: number
  page_height: number
  review_cards: number
  has_reviews_section: boolean
  result_cards: number
}

export interface CapturedDoctor {
  name: string
  specialty: string | null
  area: string | null
  rating: number | null
  rating_count: number | null
  distance_text: string | null
  source_url: string | null
}

export interface PageFormOption { value: string; label: string }

/** Page se padha ek form field — sirf structure, bhari hui value kabhi nahi. */
export interface PageFormField {
  field_key: string
  label: string
  input_type: string
  required: boolean
  options: PageFormOption[]
  help: string | null
  sensitive: boolean
  /** Password/OTP jaisa field Vaani nahi bharega — wajah yahan hai. */
  skip_reason: string | null
}

export interface PageFormRead {
  url: string
  title: string
  fields: PageFormField[]
}

export interface PageActionResult {
  success: boolean
  message?: string
  error?: string
  state?: PageStateRead
  found?: boolean
  label?: string
  reviews?: CapturedReview[]
  doctors?: CapturedDoctor[]
  total_cards?: number
  clicked?: boolean
  href?: string
  form?: PageFormRead
  filled?: boolean
  verified?: boolean
  /** capture_travel: page se padhe yatra options (zyada se zyada 30). */
  travel_options?: import('../types/travel.ts').TravelOption[]
}

export type PageActionKind = 'page_state' | 'scroll_to_reviews' | 'capture_reviews' | 'load_more_reviews' | 'capture_doctors' | 'read_form' | 'fill_form_field' | 'capture_travel'

export interface PageActionRequest {
  kind: PageActionKind
  tabId: string
  expectedUrl: string
  expectedDocumentId: string
  /** fill_form_field ke liye: read_form wala field_key + ummeed wala label. */
  field_key?: string
  expected_label?: string
  value?: string
  /** capture_travel ke liye plan ka mode (train/flight/hotel). */
  travel_mode?: string
}

/** Current page ki haalat padho — kuch badalta nahi. */
export function readPageStateInPage(): PageStateRead {
  const cards = Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).filter((node) => node.getClientRects().length > 0).length
  const section = document.querySelector('#customer-reviews, #reviewsMedley, #cm_cr-review_list, [data-hook="reviews-medley-footer"]')
  let heading = false
  for (const node of Array.from(document.querySelectorAll('h2, h3')).slice(0, 60)) {
    if (/\b(reviews?|ratings?)\b/i.test(node.textContent || '')) { heading = true; break }
  }
  return {
    url: location.href,
    title: (document.title || '').trim().slice(0, 300),
    scroll_y: Math.round(window.scrollY),
    viewport_height: window.innerHeight,
    page_height: Math.max(document.documentElement?.scrollHeight || 0, document.body?.scrollHeight || 0),
    review_cards: cards,
    has_reviews_section: !!section || heading || cards > 0,
    result_cards: document.querySelectorAll('[data-component-type="s-search-result"]').length,
  }
}

/** Reviews section dhoondhkar wahan scroll karo; mila ya nahi, sach batao. */
export function scrollToReviewsInPage(): { found: boolean; label: string; scroll_y: number; review_cards: number } {
  const cards = Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).filter((node) => node.getClientRects().length > 0)
  const visible = (node: Element) => node.getClientRects().length > 0
  let target: Element | null = null
  let label = ''
  const section = document.querySelector('#customer-reviews, #reviewsMedley, #cm_cr-review_list')
  if (section && visible(section)) { target = section; label = 'reviews section' }
  if (!target) {
    for (const node of Array.from(document.querySelectorAll('h2, h3')).slice(0, 60)) {
      const text = (node.textContent || '').trim().replace(/\s+/g, ' ')
      if (visible(node) && /\b(customer reviews|ratings and reviews|reviews|ratings)\b/i.test(text) && text.length <= 80) {
        target = node; label = text; break
      }
    }
  }
  if (!target && cards.length && visible(cards[0])) { target = cards[0]; label = 'pehla review' }
  if (!target) return { found: false, label: '', scroll_y: Math.round(window.scrollY), review_cards: cards.length }
  target.scrollIntoView({ block: 'start', behavior: 'instant' as ScrollBehavior })
  const rect = target.getBoundingClientRect()
  const inView = rect.bottom > 0 && rect.top < window.innerHeight
  return { found: inView, label, scroll_y: Math.round(window.scrollY), review_cards: cards.length }
}

/** Loaded review cards se reviews nikaalo (existing Amazon/Flipkart profiles). */
export function captureReviewsInPage(limit: number): { reviews: CapturedReview[]; total_cards: number } {
  const cap = Math.max(1, Math.min(30, Math.floor(limit) || 30))
  const nodes = Array.from(document.querySelectorAll('[data-hook="review"], ._27M-vq')).filter((node) => node.getClientRects().length > 0)
  const reviews: CapturedReview[] = []
  let chars = 0
  for (const node of nodes.slice(0, 60)) {
    if (reviews.length >= cap) break
    const body = node.querySelector('[data-hook="review-body"], .ZmyHeo')
    const text = (body?.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 1000)
    const stars = node.querySelector('[data-hook="review-star-rating"], [data-hook="cmps-review-star-rating"], .XQDdHH')
    const rating = Number((stars?.textContent || '').trim().match(/^[1-5](?:\.0)?(?![\d.])/)?.[0])
    if (!text || !Number.isInteger(rating) || rating < 1 || rating > 5) continue
    if (chars + text.length > 15000) break
    chars += text.length
    reviews.push({
      review_id: `review-${reviews.length}`,
      text,
      rating,
      verified_purchase_observed: /verified purchase/i.test(node.querySelector('[data-hook="avp-badge"]')?.textContent || '') ? true : null,
    })
  }
  return { reviews, total_cards: nodes.length }
}

/**
 * Sirf exact-label wala load-more / see-all-reviews control click karo.
 * Ek click per call; kitni baar chalega ye executor ki seema tay karti hai.
 * Anchor ho to href wapas bhi do, taaki navigation verify ho sake.
 */
export function clickLoadMoreReviewsInPage(): { clicked: boolean; label: string; href: string } {
  const allowed = /^(show more reviews|see more reviews|see all reviews|all reviews|more reviews|load more|view all reviews|next)$/i
  const controls = Array.from(document.querySelectorAll('a[href], button, [role="button"]')).slice(0, 400)
  for (const node of controls) {
    const label = (node.textContent || '').trim().replace(/\s+/g, ' ')
    if (!allowed.test(label)) continue
    if (!node.getClientRects().length) continue
    if ((node as HTMLButtonElement).disabled) continue
    if (node.getAttribute('aria-disabled') === 'true') continue
    let href = ''
    if (node.tagName === 'A') {
      try {
        const url = new URL((node as HTMLAnchorElement).href, location.href)
        if (url.origin !== location.origin || url.username || url.password) continue
        if (/\/(?:cart|checkout|payment|account|login|signin|logout|order|delete)(?:\/|$)/i.test(url.pathname)) continue
        if (!/review|\/dp\/|\/gp\/product\/|\/p\/itm/i.test(url.pathname)) continue
        href = url.href
      } catch { continue }
    }
    node.scrollIntoView({ block: 'center', behavior: 'instant' as ScrollBehavior })
    ;(node as HTMLElement).click()
    return { clicked: true, label, href }
  }
  return { clicked: false, label: '', href: '' }
}

/**
 * Google Maps/doctor search page par jo result cards asal me dikh rahe
 * hain, sirf wahi padho. Naam/rating/distance page par ho tabhi aayega;
 * na mile to null — doctor, rating ya doori invent kabhi nahi hoti.
 * Self-contained hai taaki Electron aur extension dono chala sakein.
 */
export function captureDoctorsInPage(limit: number): { doctors: CapturedDoctor[]; total_cards: number } {
  const cap = Math.max(1, Math.min(20, Math.floor(limit) || 20))
  const clean = (value: unknown, max = 300) =>
    String(value || '').replace(/\s+/g, ' ').trim().slice(0, max)
  const visible = (node: Element) => node.getClientRects().length > 0
  const cards: Element[] = []
  const seenCards = new Set<Element>()
  const addCard = (node: Element | null) => {
    if (!node || seenCards.has(node) || !visible(node)) return
    seenCards.add(node)
    cards.push(node)
  }
  for (const node of Array.from(document.querySelectorAll('[role="article"], .Nv2PK')).slice(0, 60)) addCard(node)
  if (!cards.length) {
    for (const link of Array.from(document.querySelectorAll('a[href*="/maps/place/"]')).slice(0, 60)) {
      let node: Element | null = link
      for (let depth = 0; node && depth < 5; depth++) {
        if ((node.textContent || '').trim().length >= 20) break
        node = node.parentElement
      }
      addCard(node)
    }
  }
  const doctors: CapturedDoctor[] = []
  const seen = new Set<string>()
  for (const card of cards.slice(0, 60)) {
    if (doctors.length >= cap) break
    const link = card.querySelector('a[href*="/maps/place/"]') as HTMLAnchorElement | null
    const heading = card.querySelector('h3, h2, .fontHeadlineSmall, .qBF1Pd')
    let name = clean(heading?.textContent, 200)
    if (!name && link) name = clean(link.getAttribute('aria-label'), 200)
    name = name.replace(/\s*[·|].*$/, '').trim()
    if (!name || name.length < 2) continue
    const segments = Array.from(card.querySelectorAll('span, div'))
      .map((node) => clean(node.textContent, 240))
      .filter((text, index, all) => text && text !== name && all.indexOf(text) === index)
      .slice(0, 40)
    const whole = clean(card.textContent, 1200)
    const aria = clean(card.getAttribute('aria-label') || link?.getAttribute('aria-label'), 500)
    const ratingText = `${aria} ${whole}`
    const ratingMatch = ratingText.match(/(?:^|\s)([1-5](?:\.\d)?)\s*(?:stars?\b|★|\()/i)
    const rating = ratingMatch ? Number(ratingMatch[1]) : null
    const countMatch = whole.match(/\(([0-9][0-9,]*)\)/)
    const ratingCount = countMatch ? Number(countMatch[1].replaceAll(',', '')) : null
    const distanceMatch = whole.match(/\b(\d+(?:\.\d+)?\s*(?:km|m))\b/i)
    const specialty = segments.find((text) =>
      /\b(dentist|dental|hospital|clinic|doctor|physician|specialist|orthopedic|dermatologist|pediatrician|gynecologist|cardiologist|gastroenterologist|psychiatrist|eye|ent)\b/i.test(text)
      && text.length <= 120) || null
    const area = segments.find((text) =>
      text !== specialty && text.length >= 3 && text.length <= 160
      && !/^\d+(?:\.\d+)?\s*(?:stars?|km|m)\b/i.test(text)
      && !/^\(?[0-9,]+\)?$/.test(text)
      && /(?:,|\b(road|nagar|sector|phase|block|near|opposite|delhi|mumbai|muzaffarnagar|meerut|noida|gurgaon|bengaluru|hyderabad|pune|chennai|kolkata|jaipur|lucknow)\b)/i.test(text)) || null
    let sourceUrl: string | null = null
    if (link?.href) {
      try {
        const url = new URL(link.href, location.href)
        if (url.protocol === 'https:' && /(^|\.)google\.[a-z.]+$/i.test(url.hostname)
          && url.pathname.startsWith('/maps')) sourceUrl = url.href.slice(0, 2000)
      } catch { sourceUrl = null }
    }
    const key = `${name.toLowerCase()}|${(area || '').toLowerCase()}`
    if (seen.has(key)) continue
    seen.add(key)
    doctors.push({
      name,
      specialty,
      area,
      rating: rating !== null && rating >= 0 && rating <= 5 ? rating : null,
      rating_count: ratingCount !== null && Number.isFinite(ratingCount) ? ratingCount : null,
      distance_text: distanceMatch ? clean(distanceMatch[1], 50) : null,
      source_url: sourceUrl,
    })
  }
  return { doctors, total_cards: cards.length }
}

/**
 * Page par jo form hai, uske fields khud padho — label, type, required,
 * options, help text. Koi fixed template nahi: jo field page par hai wahi
 * aayega. Bhari hui value kabhi nahi padhi jaati (PII), sirf structure.
 * Password/OTP field list me aayega par skip_reason ke saath — Vaani
 * use kabhi nahi bharega, user khud bharega. Har field par ek nishan
 * (data-saarthi-form-key) lagta hai taaki bharte waqt wahi field mile.
 * Self-contained hai: Electron aur extension dono chala sakte hain.
 */
export function readFormInPage(limit: number): PageFormRead {
  const cap = Math.max(1, Math.min(40, Math.floor(limit) || 40))
  const clean = (value: unknown, max = 300) =>
    String(value || '').replace(/\s+/g, ' ').trim().slice(0, max)
  const visible = (node: Element) => node.getClientRects().length > 0
  const labelFor = (node: Element): string => {
    const id = node.getAttribute('id')
    if (id) {
      const labels = Array.from(document.querySelectorAll('label')).slice(0, 200)
      for (const label of labels) {
        if (label.getAttribute('for') === id && clean(label.textContent)) {
          return clean(label.textContent)
        }
      }
    }
    const wrapping = node.closest ? node.closest('label') : null
    if (wrapping && clean(wrapping.textContent)) return clean(wrapping.textContent)
    const aria = clean(node.getAttribute('aria-label'))
    if (aria) return aria
    const labelledBy = node.getAttribute('aria-labelledby')
    if (labelledBy) {
      const parts = labelledBy.split(/\s+/).map((part) =>
        clean(document.getElementById(part)?.textContent)).filter(Boolean)
      if (parts.length) return clean(parts.join(' '))
    }
    const legend = node.closest ? node.closest('fieldset')?.querySelector('legend') : null
    if (legend && clean(legend.textContent)) return clean(legend.textContent)
    const placeholder = clean(node.getAttribute('placeholder'))
    if (placeholder) return placeholder
    const name = clean(node.getAttribute('name') || id || '', 80)
      .replace(/[_-]+/g, ' ').replace(/([a-z])([A-Z])/g, '$1 $2').trim()
    return name ? name.charAt(0).toUpperCase() + name.slice(1) : 'Bina naam wala field'
  }
  const helpFor = (node: Element): string | null => {
    const describedBy = node.getAttribute('aria-describedby')
    if (describedBy) {
      const parts = describedBy.split(/\s+/).map((part) =>
        clean(document.getElementById(part)?.textContent, 400)).filter(Boolean)
      if (parts.length) return clean(parts.join(' '), 400)
    }
    return clean(node.getAttribute('title'), 400) || null
  }
  const controls = Array.from(
    document.querySelectorAll('input, select, textarea')).slice(0, 300)
  const fields: PageFormField[] = []
  const radioGroups = new Map<string, PageFormField>()
  for (const node of controls) {
    if (fields.length >= cap) break
    const el = node as HTMLInputElement
    const tag = node.tagName.toLowerCase()
    const type = tag === 'input'
      ? (node.getAttribute('type') || 'text').toLowerCase() : tag
    if (['hidden', 'submit', 'button', 'reset', 'image', 'file'].includes(type)) continue
    if (!visible(node) || el.disabled || node.getAttribute('aria-disabled') === 'true') continue
    const name = node.getAttribute('name') || ''
    if (type === 'radio' && name) {
      const existing = radioGroups.get(name)
      const option = {
        value: clean(node.getAttribute('value') || labelFor(node), 120),
        label: labelFor(node),
      }
      if (existing) {
        if (existing.options.length < 30) existing.options.push(option)
        continue
      }
      const legend = node.closest ? node.closest('fieldset')?.querySelector('legend') : null
      const field: PageFormField = {
        field_key: `f${fields.length}`,
        label: clean(legend?.textContent) || labelFor(node),
        input_type: 'radio',
        required: el.required === true || node.getAttribute('aria-required') === 'true',
        options: [option],
        help: helpFor(node),
        sensitive: false,
        skip_reason: null,
      }
      node.setAttribute('data-saarthi-form-key', field.field_key)
      radioGroups.set(name, field)
      fields.push(field)
      continue
    }
    const label = labelFor(node)
    const autocomplete = (node.getAttribute('autocomplete') || '').toLowerCase()
    const fieldText = `${name} ${node.getAttribute('id') || ''} ${label}`
    const compact = fieldText.toLowerCase().replace(/[^a-z0-9]/g, '')
    const sensitive = type === 'password'
      || /aadhaar|aadhar|otp|password|pin\b|account|card|cvv/i.test(fieldText)
      || /passcode|onetimecode/.test(compact)
      || ['one-time-code', 'current-password', 'new-password', 'cc-number', 'cc-csc'].includes(autocomplete)
    // Jude/camel naam (otp_code, otpInput, userPassword) par bhi khud
    // bharne ko kaho — pehle sirf alag khada "otp" shabd pakda jata tha,
    // isliye aise field chakkar me poochh kar bhar diye jate the.
    const skipReason = type === 'password'
      || /password|passwd|passcode/.test(compact)
      || ['current-password', 'new-password'].includes(autocomplete)
      ? 'Password Vaani kabhi nahi bharti — ye aapko khud bharna hoga.'
      : /otp|onetimecode/.test(compact) || autocomplete === 'one-time-code'
        ? 'OTP Vaani kabhi nahi bharti — ye aapko khud bharna hoga.'
        : null
    const options: PageFormOption[] = []
    if (tag === 'select') {
      for (const option of Array.from(node.querySelectorAll('option')).slice(0, 60)) {
        const optionLabel = clean(option.textContent, 160)
        const optionValue = clean(option.getAttribute('value') ?? optionLabel, 160)
        if (!optionLabel && !optionValue) continue
        options.push({ value: optionValue || optionLabel, label: optionLabel || optionValue })
      }
    }
    const field: PageFormField = {
      field_key: `f${fields.length}`,
      label,
      input_type: type,
      required: el.required === true || node.getAttribute('aria-required') === 'true',
      options,
      help: helpFor(node),
      sensitive,
      skip_reason: skipReason,
    }
    node.setAttribute('data-saarthi-form-key', field.field_key)
    fields.push(field)
  }
  return {
    url: location.href,
    title: clean(document.title, 300),
    fields,
  }
}

/**
 * Ek field page par asal me bharo aur bhara hua padhkar verify karo.
 * Sirf wahi field bharega jispar read_form ka nishan hai aur jiska label
 * ummeed wale label se milta hai — page badal gaya ho to mana kar dega.
 * Password/OTP/file/hidden kabhi nahi bharta. Jawab me value wapas nahi
 * aati (PII), sirf filled/verified sach aata hai.
 */
export function fillFormFieldInPage(
  fieldKey: string, expectedLabel: string, value: string,
): { filled: boolean; verified: boolean; message: string } {
  const clean = (raw: unknown, max = 300) =>
    String(raw || '').replace(/\s+/g, ' ').trim().slice(0, max)
  const norm = (raw: unknown) => clean(raw).toLowerCase()
  if (!/^f\d{1,3}$/.test(fieldKey) || !value || value.length > 2000) {
    return { filled: false, verified: false, message: 'Field ya jawab sahi nahi hai.' }
  }
  const node = document.querySelector(`[data-saarthi-form-key="${fieldKey}"]`)
  if (!node) {
    return { filled: false, verified: false, message: 'Wo field page par ab nahi mila — page badal gaya hoga. Form dobara padho.' }
  }
  const el = node as HTMLInputElement
  const tag = node.tagName.toLowerCase()
  const type = tag === 'input'
    ? (node.getAttribute('type') || 'text').toLowerCase() : tag
  if (['hidden', 'password', 'file', 'submit', 'button', 'reset', 'image'].includes(type)
      || el.disabled || node.getClientRects().length === 0) {
    return { filled: false, verified: false, message: 'Ye field Vaani nahi bhar sakti — ye aapko khud bharna hoga.' }
  }
  // Dusri suraksha deewar: read_form se chook gaya OTP/password field
  // (type=text, naam otp_code/userPassword jaisa) yahan bhi nahi bharega.
  const fillAutocomplete = (node.getAttribute('autocomplete') || '').toLowerCase()
  const fillCompact = `${node.getAttribute('name') || ''} ${node.getAttribute('id') || ''} ${node.getAttribute('aria-label') || ''} ${node.getAttribute('placeholder') || ''}`
    .toLowerCase().replace(/[^a-z0-9]/g, '')
  if (['one-time-code', 'current-password', 'new-password', 'cc-number', 'cc-csc'].includes(fillAutocomplete)
      || /otp|onetimecode|password|passwd|passcode|cvv|cvc/.test(fillCompact)) {
    return { filled: false, verified: false, message: 'Password/OTP Vaani kabhi nahi bharti — ye aapko khud bharna hoga.' }
  }
  // Label phir se jaancho: nishan kisi aur field par chala gaya ho to roko.
  const id = node.getAttribute('id')
  let label = clean(node.getAttribute('aria-label'))
  if (!label && id) {
    for (const candidate of Array.from(document.querySelectorAll('label')).slice(0, 200)) {
      if (candidate.getAttribute('for') === id) { label = clean(candidate.textContent); break }
    }
  }
  if (!label) label = clean(node.closest ? node.closest('label')?.textContent : '')
  if (!label) label = clean(node.getAttribute('placeholder'))
  // Radio group ka label fieldset legend hota hai, ek option ka label nahi.
  const legendLabel = type === 'radio' && node.closest
    ? clean(node.closest('fieldset')?.querySelector('legend')?.textContent) : ''
  if (legendLabel) label = legendLabel
  if (expectedLabel && label && norm(label) !== norm(expectedLabel)
      && !norm(label).includes(norm(expectedLabel)) && !norm(expectedLabel).includes(norm(label))) {
    return { filled: false, verified: false, message: 'Field ka label badal gaya hai — suraksha ke liye nahi bhara. Form dobara padho.' }
  }
  const fire = (target: Element) => {
    try {
      target.dispatchEvent(new Event('input', { bubbles: true }))
      target.dispatchEvent(new Event('change', { bubbles: true }))
    } catch { /* purane page par event na chale to bhi value bhari hai */ }
  }
  const setValue = (target: HTMLInputElement, next: string) => {
    try {
      const proto = target.tagName === 'TEXTAREA'
        ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype
      const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set
      if (setter) { setter.call(target, next); return }
    } catch { /* seedha value lagao */ }
    target.value = next
  }
  let verified = false
  if (tag === 'select') {
    const options = Array.from(node.querySelectorAll('option')).slice(0, 60) as HTMLOptionElement[]
    const match = options.find((option) =>
      norm(option.getAttribute('value') ?? option.textContent) === norm(value)
      || norm(option.textContent) === norm(value))
    if (!match) return { filled: false, verified: false, message: 'Ye chunav is field ke options me nahi hai.' }
    ;(node as HTMLSelectElement).value = match.getAttribute('value') ?? clean(match.textContent, 160)
    fire(node)
    verified = norm((node as HTMLSelectElement).value) === norm(match.getAttribute('value') ?? match.textContent)
  } else if (type === 'radio') {
    const name = node.getAttribute('name') || ''
    const group = name
      ? Array.from(document.querySelectorAll('input')).filter((candidate) =>
        (candidate.getAttribute('type') || '').toLowerCase() === 'radio'
        && candidate.getAttribute('name') === name)
      : [node]
    const match = group.find((candidate) =>
      norm(candidate.getAttribute('value')) === norm(value)
      || norm(candidate.closest ? candidate.closest('label')?.textContent : '') === norm(value))
    if (!match) return { filled: false, verified: false, message: 'Ye chunav is field ke options me nahi hai.' }
    ;(match as HTMLInputElement).checked = true
    fire(match)
    verified = (match as HTMLInputElement).checked === true
  } else if (type === 'checkbox') {
    const yes = /^(haan|han|yes|true|1|tick|check)$/i.test(value.trim())
    const no = /^(nahi|nahin|no|false|0)$/i.test(value.trim())
    if (!yes && !no) return { filled: false, verified: false, message: 'Is field me sirf haan ya nahi chalega.' }
    el.checked = yes
    fire(node)
    verified = el.checked === yes
  } else {
    if (node.scrollIntoView) node.scrollIntoView({ block: 'center' })
    setValue(el, value)
    fire(node)
    verified = clean(el.value, 2000) === clean(value, 2000)
  }
  return {
    filled: true,
    verified,
    message: verified
      ? 'Page par bhar diya aur bhara hua padhkar check kar liya.'
      : 'Bharne ki koshish hui par page par waisa dikha nahi — khud check kar lo.',
  }
}
