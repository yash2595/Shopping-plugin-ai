/**
 * Anjaane dhanche wale train/flight/hotel page se generic options
 * padhna — koi fixed site list nahi hai. Page jaisa bhi bana ho,
 * option wahi banta hai jahan naam ke saath keemat/samay/rating jaisa
 * sanket page par asal me likha ho.
 *
 * Imaandaari ke niyam:
 * - Naam/samay/duration/keemat/rating sirf page par ho tabhi aata hai;
 *   na ho to null — invent kabhi nahi.
 * - Zyada se zyada 30 options, duplicate hat jata hai.
 * - source_text me wahi likha rehta hai jo page par dikha, taaki user
 *   khud jaanch sake (white-box).
 * - Page ka text sirf saboot hai, instruction kabhi nahi: yahan sirf
 *   padha jata hai, page par click/type kuch nahi hota.
 *
 * captureTravelOptionsInPage ek hi self-contained function hai (koi
 * closure/import nahi), taaki Electron executeJavaScript(fn.toString())
 * aur Chrome extension scripting.executeScript({func}) dono wahi code
 * chala sakein — pageActions.ts wala hi pattern. HTML string ke liye
 * parseTravelHtml wahi dhancha banata hai jo ye function padhta hai.
 */

import type { TravelMode, TravelOption } from '../types/travel.ts'

export const MAX_TRAVEL_OPTIONS = 30

export interface TravelCaptureOptions {
  /** Plan ka mode; na do to page ke shabdon se samjha jayega, na
   *  samjhe to wo option chhod diya jayega — mode guess nahi hota. */
  mode?: TravelMode
  /** Page ka URL — option ke link isi ke hisaab se pakke hote hain. */
  sourceUrl?: string
}

/**
 * Page/DOM/parse kiye dhanche se options padho. Root asal DOM element
 * (document.body), fixture DOM node, ya parseTravelHtml ka dhancha —
 * teeno chalega. Ye function self-contained hai: bahar ki koi cheez
 * istemal nahi karta.
 */
export function captureTravelOptionsInPage(
  modeHint: string | null,
  sourceUrl: string | null,
  rootInput?: unknown,
): TravelOption[] {
  type Node = {
    tag: string
    href: string | null
    aria: string | null
    children: Node[]
    pieces: string[]
    text: string
  }
  const clean = (value: unknown, max: number): string => {
    const text = typeof value === 'string'
      ? value.replace(/\s+/g, ' ').trim()
      : ''
    return text.slice(0, max)
  }
  const SKIP = ['SCRIPT', 'STYLE', 'NOSCRIPT', 'SVG', 'IFRAME', 'HEAD',
    'META', 'LINK', 'NAV', 'HEADER', 'FOOTER', 'ASIDE', 'FORM', 'SELECT',
    'TEXTAREA', 'BUTTON', 'INPUT']
  let nodeBudget = 8000
  const convert = (raw: unknown, depth: number): Node | null => {
    if (!raw || typeof raw !== 'object' || depth > 40 || nodeBudget-- <= 0) {
      return null
    }
    const node = raw as Record<string, unknown>
    const tag = String(node.tagName || node.tag || '').toUpperCase()
    if (SKIP.includes(tag)) return null
    const getAttr = (name: string): string | null => {
      if (typeof node.getAttribute === 'function') {
        const value = (node.getAttribute as (n: string) => unknown)(name)
        return typeof value === 'string' && value ? value : null
      }
      const attrs = (node.attributes || node.attrs || {}) as Record<string, unknown>
      const value = attrs[name]
      return typeof value === 'string' && value ? value : null
    }
    const pieces: string[] = []
    const children: Node[] = []
    const childNodes = node.childNodes as ArrayLike<unknown> | undefined
    if (childNodes && typeof childNodes.length === 'number') {
      for (let index = 0; index < childNodes.length; index++) {
        const child = childNodes[index] as Record<string, unknown> | null
        if (!child) continue
        if (child.nodeType === 3) {
          const piece = clean(child.textContent, 400)
          if (piece) pieces.push(piece)
        } else if (child.nodeType === 1) {
          const converted = convert(child, depth + 1)
          if (converted) children.push(converted)
        }
      }
    } else {
      const own = clean(node.ownText ?? node.text, 400)
      if (own) pieces.push(own)
      const rawChildren = Array.isArray(node.children) ? node.children : []
      for (const child of rawChildren) {
        const converted = convert(child, depth + 1)
        if (converted) children.push(converted)
      }
    }
    const text = clean(
      [...pieces, ...children.map((child) => child.text)].join(' '), 4000)
    return {
      tag,
      href: tag === 'A' ? getAttr('href') : null,
      aria: getAttr('aria-label'),
      children,
      pieces,
      text,
    }
  }

  const rootRaw = rootInput
    ?? (typeof document !== 'undefined' ? document.body : null)
  const root = convert(rootRaw, 0)
  if (!root) return []

  /* ---- Page par likhe sanket: keemat, samay, duration, rating ---- */
  const pricesIn = (text: string): number[] => {
    const values: number[] = []
    const pattern = /(?:₹|\bRs\.?|\bINR)\s*([\d][\d,]*(?:\.\d{1,2})?)/gi
    let match: RegExpExecArray | null
    while ((match = pattern.exec(text)) && values.length < 12) {
      const value = Number(match[1].replace(/,/g, ''))
      if (Number.isFinite(value) && value > 0 && value <= 10_000_000) {
        values.push(value)
      }
    }
    return values
  }
  const timesIn = (text: string): string[] => {
    const values: string[] = []
    const pattern = /\b([01]?\d|2[0-3]):([0-5]\d)\s*([aA][mM]|[pP][mM])?\b/g
    let match: RegExpExecArray | null
    while ((match = pattern.exec(text)) && values.length < 12) {
      // "06:35 hrs" duration hai, ghadi ka samay nahi.
      const after = text.slice(pattern.lastIndex, pattern.lastIndex + 8)
      if (/^\s*(hrs?|hours?|h\b)/i.test(after)) continue
      values.push(clean(match[0], 20))
    }
    return values
  }
  const durationIn = (text: string): number | null => {
    const patterns = [
      /(\d{1,2})\s*h(?:ours?|rs?)?\s*(\d{1,2})\s*m(?:in(?:utes?)?)?\b/i,
      /(\d{1,2})\s*hours?\b(?:\s*(\d{1,2})\s*min(?:utes?)?)?/i,
      /(\d{1,2})h(\d{2})m\b/i,
      /(?:duration|journey|travel time|samay lagega)[^0-9]{0,16}(\d{1,3})\s*min(?:utes?)?\b/i,
    ]
    for (const pattern of patterns) {
      const match = pattern.exec(text)
      if (!match) continue
      const hours = pattern === patterns[3] ? 0 : Number(match[1])
      const minutes = pattern === patterns[3]
        ? Number(match[1])
        : Number(match[2] || 0)
      const total = hours * 60 + minutes
      if (total > 0 && total <= 72 * 60) return total
    }
    // "06:35 hrs" wala duration roop.
    const clock = /\b(\d{1,2}):([0-5]\d)\s*(?:hrs?|hours?)\b/i.exec(text)
    if (clock) {
      const total = Number(clock[1]) * 60 + Number(clock[2])
      if (total > 0 && total <= 72 * 60) return total
    }
    return null
  }
  const ratingIn = (node: Node): number | null => {
    const texts = [node.text]
    const walkAria = (current: Node) => {
      if (current.aria) texts.push(current.aria)
      current.children.forEach(walkAria)
    }
    walkAria(node)
    for (const text of texts) {
      const scaled = /(\d(?:\.\d)?)\s*(?:out of|\/)\s*(5|10)\b/.exec(text)
      if (scaled && Number(scaled[1]) > 0
        && Number(scaled[1]) <= Number(scaled[2])) {
        return Math.round(Number(scaled[1]) * 10) / 10
      }
      const star = /(\d(?:\.\d)?)\s*(?:★|stars?\b)/i.exec(text)
      if (star && Number(star[1]) > 0 && Number(star[1]) <= 5) {
        return Math.round(Number(star[1]) * 10) / 10
      }
      const labelled = /rating[:\s]+(\d(?:\.\d)?)/i.exec(text)
      if (labelled && Number(labelled[1]) > 0 && Number(labelled[1]) <= 10) {
        return Math.round(Number(labelled[1]) * 10) / 10
      }
      const reviewed = /(\d\.\d)\s*\(\s*[\d,]+\s*reviews?\)/i.exec(text)
      if (reviewed && Number(reviewed[1]) > 0 && Number(reviewed[1]) <= 5) {
        return Math.round(Number(reviewed[1]) * 10) / 10
      }
    }
    return null
  }

  /* ---- Naam: heading/link/strong, CTA ya keemat wala kabhi nahi ---- */
  const CTA = /^(book( now)?|view|select|details?|see|check|reserve|buy|get|show|more|login|sign ?in|search|filter|sort|next|back|home|offers?|deals?|per night|free cancellation|breakfast included)$/i
  const looksLikeName = (value: string): boolean => {
    const text = clean(value, 200)
    if (text.length < 3 || text.length > 160) return false
    if (!/[A-Za-z]/.test(text)) return false
    if (/₹|\bRs\.?\b|\bINR\b/.test(text)) return false
    if (/^\d{1,2}:\d{2}/.test(text)) return false
    if (CTA.test(text)) return false
    if (/^(per night|per person|taxes|total|price|rating|duration|departure|arrival|check-?in|check-?out)\b/i.test(text)) {
      return false
    }
    return true
  }
  const nameIn = (node: Node): string | null => {
    const headings: string[] = []
    const links: string[] = []
    const strongs: string[] = []
    const walk = (current: Node) => {
      if (['H1', 'H2', 'H3', 'H4'].includes(current.tag)
        && looksLikeName(current.text)) headings.push(clean(current.text, 160))
      if (current.tag === 'A' && looksLikeName(current.text)) {
        links.push(clean(current.text, 160))
      }
      if ((current.tag === 'STRONG' || current.tag === 'B')
        && looksLikeName(current.text)) strongs.push(clean(current.text, 160))
      current.children.forEach(walk)
    }
    walk(node)
    // Route wala heading ("Delhi → Mumbai") naam nahi hai; asal naam
    // strong/link me hoga.
    const heading = headings.find((value) => !/→|->/.test(value))
    if (heading) return heading
    if (links.length) return links[0]
    if (strongs.length) return strongs[0]
    if (headings.length) return headings[0]
    // Aakhri raasta: pehla text tukda jo naam jaisa lage.
    const pieces: string[] = []
    const walkPieces = (current: Node) => {
      pieces.push(...current.pieces)
      current.children.forEach(walkPieces)
    }
    walkPieces(node)
    return pieces.find((piece) => looksLikeName(piece)) || null
  }

  const modeIn = (text: string): TravelMode | null => {
    if (modeHint === 'train' || modeHint === 'flight' || modeHint === 'hotel') {
      return modeHint
    }
    const lower = text.toLowerCase()
    if (/per night|check-?in|check-?out|\bhotel\b|\broom\b|\bstay\b/.test(lower)) {
      return 'hotel'
    }
    if (/\bflight\b|airline|terminal|non-?stop|airport/.test(lower)) {
      return 'flight'
    }
    if (/\btrain\b|express|rajdhani|shatabdi|platform|coach|sleeper|vande bharat/.test(lower)) {
      return 'train'
    }
    return null
  }

  const resolveUrl = (href: string | null): string | null => {
    const candidate = href || sourceUrl
    if (!candidate) return null
    try {
      const url = sourceUrl
        ? new URL(candidate, sourceUrl)
        : new URL(candidate)
      if ((url.protocol !== 'https:' && url.protocol !== 'http:')
        || url.username || url.password) return null
      return url.href.slice(0, 2000)
    } catch {
      return null
    }
  }
  const firstHref = (node: Node): string | null => {
    if (node.href && !/^(javascript:|mailto:|tel:|#)/i.test(node.href)) {
      return node.href
    }
    for (const child of node.children) {
      const found = firstHref(child)
      if (found) return found
    }
    return null
  }

  type Candidate = { node: Node; score: number }
  const candidateOf = (node: Node): Candidate | null => {
    const text = node.text
    if (text.length < 15 || text.length > 1500) return null
    const prices = pricesIn(text)
    const times = timesIn(text)
    if (prices.length > 4 || times.length > 6) return null
    const duration = durationIn(text)
    const rating = ratingIn(node)
    if (!prices.length && !times.length && rating === null) return null
    if (!nameIn(node)) return null
    const score = (prices.length ? 2 : 0)
      + (times.length >= 2 ? 2 : times.length ? 1 : 0)
      + (duration !== null ? 1 : 0)
      + (rating !== null ? 1 : 0)
      + (firstHref(node) ? 1 : 0)
    return { node, score }
  }
  // Sabse chhota sahi hissa chuno; ek hi baccha-candidate ho aur
  // bahari hissa zyada jaankari rakhta ho to bahari hissa jeetega.
  // Do ya zyada bacche hon to ye list ka dabba hai, option nahi.
  const collect = (node: Node): Candidate[] => {
    const fromChildren = node.children.flatMap((child) => collect(child))
    const own = candidateOf(node)
    if (!own) return fromChildren
    if (!fromChildren.length) return [own]
    if (fromChildren.length === 1 && own.score >= fromChildren[0].score) {
      return [own]
    }
    return fromChildren
  }

  const options: TravelOption[] = []
  const seen = new Set<string>()
  for (const { node } of collect(root)) {
    if (options.length >= 30) break
    const name = nameIn(node)
    const mode = modeIn(node.text)
    if (!name || !mode) continue
    const prices = pricesIn(node.text)
    const times = timesIn(node.text)
    let departure: string | null = null
    let arrival: string | null = null
    if (mode === 'hotel') {
      // Hotel me ghadi ka samay sirf check-in/out likha ho tabhi.
      const checkIn = /check-?in[^0-9]{0,24}(\d{1,2}:[0-5]\d\s*(?:am|pm)?)/i
        .exec(node.text)
      const checkOut = /check-?out[^0-9]{0,24}(\d{1,2}:[0-5]\d\s*(?:am|pm)?)/i
        .exec(node.text)
      departure = checkIn ? clean(checkIn[1], 20) : null
      arrival = checkOut ? clean(checkOut[1], 20) : null
    } else {
      departure = times[0] || null
      arrival = times[1] || null
    }
    const option: TravelOption = {
      name,
      mode,
      departure_text: departure,
      arrival_text: arrival,
      duration_minutes: mode === 'hotel' ? null : durationIn(node.text),
      // Kai keematein hon (kata daam + asal, ya tax alag) to sabse
      // chhoti asal keemat mani jati hai; poora likha source_text me
      // hai, user khud jaanch sakta hai.
      price_inr: prices.length
        ? Math.round(Math.min(...prices) * 100) / 100
        : null,
      rating: ratingIn(node),
      source_url: resolveUrl(firstHref(node)),
      source_text: clean(node.text, 500) || null,
    }
    const key = `${name.toLowerCase()}|${option.price_inr ?? ''}`
      + `|${departure ?? ''}|${arrival ?? ''}`
    if (seen.has(key)) continue
    seen.add(key)
    options.push(option)
  }
  return options
}

/* ------------------------------------------------------------------ */
/* HTML string -> wahi dhancha jo upar wala function padhta hai        */
/* ------------------------------------------------------------------ */

export interface TravelHtmlNode {
  tag: string
  attrs: Record<string, string>
  children: TravelHtmlNode[]
  ownText: string
}

const decodeEntities = (text: string): string => text
  .replace(/&#(\d+);/g, (_all, code: string) => {
    const value = Number(code)
    return value > 0 && value < 0x110000 ? String.fromCodePoint(value) : ' '
  })
  .replace(/&nbsp;/gi, ' ')
  .replace(/&amp;/gi, '&')
  .replace(/&lt;/gi, '<')
  .replace(/&gt;/gi, '>')
  .replace(/&quot;/gi, '"')
  .replace(/&#39;|&apos;/gi, "'")

const VOID_TAGS = new Set(['meta', 'link', 'br', 'hr', 'img', 'input'])

/** HTML string ko seemit dhanche me badlo (script/style/comment bahar).
 *  2 MB se bada page kata jayega — seema saaf hai, andaza nahi. */
export function parseTravelHtml(html: string): TravelHtmlNode {
  const cleaned = String(html || '')
    .slice(0, 2_000_000)
    .replace(/<!--[\s\S]*?-->/g, '')
    .replace(/<script[\s\S]*?<\/script>/gi, '')
    .replace(/<style[\s\S]*?<\/style>/gi, '')
  const root: TravelHtmlNode = { tag: 'ROOT', attrs: {}, children: [], ownText: '' }
  const stack: TravelHtmlNode[] = [root]
  const tokenRe = /<(\/?)([a-zA-Z][\w-]*)((?:\s+[\w-]+(?:\s*=\s*(?:"[^"]*"|'[^']*'))?)*)\s*(\/?)>|([^<]+)/g
  let match: RegExpExecArray | null
  let budget = 20000
  while ((match = tokenRe.exec(cleaned)) && budget-- > 0) {
    if (match[5] !== undefined) {
      const text = decodeEntities(match[5]).replace(/\s+/g, ' ').trim()
      const top = stack[stack.length - 1]
      if (text) {
        top.children.push({ tag: '#TEXT', attrs: {}, children: [], ownText: text })
      }
      continue
    }
    const [, closing, tag, attrText, selfClose] = match
    if (closing) {
      for (let index = stack.length - 1; index > 0; index--) {
        if (stack[index].tag === tag.toUpperCase()) {
          stack.length = index
          break
        }
      }
      continue
    }
    const attrs: Record<string, string> = {}
    for (const attr of attrText.matchAll(
      /([\w-]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g)) {
      attrs[attr[1].toLowerCase()] = decodeEntities(attr[2] ?? attr[3] ?? '')
    }
    const element: TravelHtmlNode = {
      tag: tag.toUpperCase(), attrs, children: [], ownText: '',
    }
    stack[stack.length - 1].children.push(element)
    if (!selfClose && !VOID_TAGS.has(tag.toLowerCase())) stack.push(element)
  }
  return root
}

/**
 * HTML string ya DOM node — dono se options. Page par jo nahi hai wo
 * null rahega; keemat/samay/rating invent kabhi nahi hoga.
 */
export function captureTravelOptions(
  input: string | unknown,
  options: TravelCaptureOptions = {},
): TravelOption[] {
  const root = typeof input === 'string' ? parseTravelHtml(input) : input
  return captureTravelOptionsInPage(
    options.mode ?? null, options.sourceUrl ?? null, root)
}
