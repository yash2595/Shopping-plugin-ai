import { retailerProfile } from './offerExtractor.ts'
import { SAARTHI_GREETING } from '../skills/saarthiSkills.ts'
import type { MarketResult } from '../types/assistant.ts'

/** Only direct user utterances enter this planner. Never feed page/model text here. */
export type BrowserCommand = { kind: 'navigate'; url: string } | { kind: 'back' | 'forward' | 'reload' | 'scroll_down' | 'scroll_up' } | { kind: 'switch'; tabId: string } | { kind: 'open_result'; index: number }

/** Describe the actual browser proposal; never imply synthetic typing or clicks. */
export function describeBrowserCommand(command: BrowserCommand): string {
  if (command.kind === 'navigate') {
    if (safeConversationUrl(command.url) !== command.url) return 'Ye jagah suraksha ke liye roki gayi hai'
    const url = new URL(command.url)
    const host = url.hostname.replace(/^www\./, '')
    const key = host === 'google.com' && url.pathname === '/search' ? 'q' : retailerProfile(url.href)?.search
      ? ['k', 'q', 'text', 'rawQuery', 'keywords', 'query'].find((name) => url.searchParams.has(name)) : null
    const query = key && url.searchParams.get(key)
    // Other query parameters may be tracking/credentials; they are not activity labels.
    return query ? `${host} par “${query}” search karo` : `${host}${url.pathname === '/' ? '' : url.pathname} kholo`
  }
  if (command.kind === 'open_result') return `Dikha hua result ${command.index} kholo`
  if (command.kind === 'switch') return `Tab ${command.tabId} par jao`
  return { back: 'Peeche jao', forward: 'Aage jao', reload: 'Page dobara load karo', scroll_down: 'Neeche scroll karo', scroll_up: 'Upar scroll karo' }[command.kind]
}
export interface ConversationPlan { reply?: string; command?: BrowserCommand; pendingSearch?: string; analyze?: boolean }

/** Whole social remarks only: never swallow a shopping request after "hello". */
export function socialConversationReply(message: string): string | null {
  const q = message.toLowerCase().trim().replace(/[,.!?।]+$/u, '').replace(/^(?:vaani|वाणी|saarthi|सारथी|सार्थी|bhai)[, ]+/u, '').replace(/\s+/g, ' ')
  if (/^(?:hi+|hello|hey|namaste|namaskar|नमस्ते|हेलो|हाय)(?:[, ]+(?:vaani|saarthi|bhai))?$/u.test(q)) return SAARTHI_GREETING
  if (/^(?:(?:hi|hello|hey|namaste)[, ]+)?(?:(?:aap|tum|tu) (?:kaise|kese) (?:ho|hain|hai)|how are you(?: doing)?|(?:आप|तुम) कैसे (?:हो|हैं))$/u.test(q)) return 'Main badhiya hoon, aap bataiye, kaise hain? Kuch kaam hai to bolo — shopping ho ya email draft, main kar dungi.'
  if (/^(?:(?:main|mai|mein|i am|i'm|i’m) )?(?:theek|thik|badhiya|badiya|accha|achha|fine|good|great)(?: (?:hoon|hun|hu))?(?:[, ]+(?:aap|tum|aur aap|aur tum|you|what about you|aap batao|tum batao))?$|^(?:मैं )?(?:ठीक|बढ़िया|अच्छा)(?: हूँ)?(?:[, ]+(?:आप बताओ|तुम बताओ|और आप))?$/u.test(q)) return 'Accha laga sunke. Bataiye, aaj kya karna hai?'
  if (/^(?:who are you|are you (?:a human|human|real)|tum kaun ho|aap kaun ho|kya tum insaan ho|तुम कौन हो|आप कौन हैं|क्या तुम इंसान हो)$/u.test(q)) return 'Main Vaani hoon, aapki dost jaisi AI saathi. Bolke shopping, email draft aur browser ke kaam kar sakti hoon.'
  if (/^(?:help|madad|what can you do|how can you help|tum kya kar sakte ho|aap kya kar sakte ho|aap kya kar sakti hain|aap kya kar sakte hain|तुम क्या कर सकते हो|आप क्या कर सकते हैं|मदद)$/u.test(q)) return 'Main bolne par shopping search aur compare, email draft, aur browser navigation kar sakti hoon. Bolo, kya karna hai?'
  if (/^(?:thanks|thank you|thank you so much|shukriya|dhanyavad|शुक्रिया|धन्यवाद)(?:[, ]+(?:vaani|saarthi|bhai))?$/u.test(q)) return 'Arre koi baat nahi. Aur kuch karna hai to bolo.'
  return null
}

export function requestedReviewRating(message: string): number | null {
  const text = message.trim().replace(/[.!?।]+$/u, '').toLowerCase()
  if (/^(?:clear|reset|remove) (?:the )?review filter$/.test(text)) return 0
  const match = /^(?:(?:filter|show)(?: only)?|sirf) ([1-5])[- ]star reviews?(?: dikhao)?$/.exec(text)
  return match ? Number(match[1]) : null
}
export interface ShoppingPreferences { budget?: string; specs: Record<string, string> }
export interface BrowserDialogue {
  tabId?: string; query?: string; site?: 'amazon' | 'flipkart'; searchUrl?: string; productUrl?: string; resultIndex?: number
  prompt?: 'first_result' | 'budget' | 'product_feedback'
}

export function isMarketShoppingRequest(message: string): boolean {
  const negationText = message.replace(/\b(?:yoga|door|bath|floor|prayer|exercise|fitness|mouse|table|place) mats?\b/gi, 'matproduct')
  if (/\b(not|dont|don't|nahi|mat|checkout|pay)\b|नहीं|मत/i.test(negationText)) return false
  if (/\b(?:need|want|chahiye)\s+(?:help|madad)|(?:मदद|help)\s+चाहि(?:ए|ये)/i.test(message)) return false
  if (socialConversationReply(message) || /\b(open|navigate|scroll|switch|login|delete)\b/i.test(message)) return false
  if (/\b(?:on|par|pe|only)\s+(?:amazon|flipkart|myntra|ajio|croma)\b/i.test(message)) return false
  // Match the backend's product profiles before reading an already-open product.
  // Otherwise a new TV/appliance/grocery request can analyze the previous item.
  const productNoun = /\b(shoes?|sneakers?|footwear|joote|jute|phones?|mobiles?|smartphones?|iphone|laptops?|notebook computer|macbook|headphones?|earphones?|earbuds?|speakers?|cameras?|smartwatch|tablets?|monitors?|routers?|printers?|consoles?|t[ -]?shirts?|shirts?|jeans|trousers?|dresses|dress|kurta|saree|jackets?|clothes|clothing|fridge|refrigerators?|washing machine|air conditioner|microwave|mixers?|vacuum|dishwasher|appliances?|tv|televisions?|chairs?|tables?|sofas?|beds?|mattress|furniture|wardrobe|shelves|curtains?|lamps?|lipstick|makeup|cosmetics?|shampoo|sunscreen|serum|perfume|skincare|moisturizer|atta|rice|dal|milk|sugar|groceries|grocery|flour|coffee|tea|biscuits?|oil|vegetables?|fruits?|apples?|books?|novel|isbn|textbooks?|stationery|notebooks?|toys?|lego|puzzles?|dolls?|board games?|rackets?|bats?|footballs?|dumbbells?|treadmill|yoga mat|sports|fitness|helmet|tyres?|tires?|car accessories|bike accessories|engine oil)\b|जूते|शूज|फोन|मोबाइल|लैपटॉप|हेडफोन|कैमरा|कपड़े|शर्ट|साड़ी|जींस|फ्रिज|वॉशिंग मशीन|मिक्सर|टेलीविजन|टीवी|कुर्सी|मेज|सोफा|बिस्तर|फर्नीचर|लिपस्टिक|शैम्पू|क्रीम|आटा|चावल|दाल|दूध|तेल|सब्जी|फल|किताब|पुस्तक|खिलौने|खिलौना|बैट|रैकेट|डम्बल|हेलमेट|टायर/i
  return /\bacross\s+(?:websites|stores)|\bcompare\s+prices\b|\bsab\s+(?:websites|sites)|सभी\s*(?:वेबसाइट|साइट)/i.test(message) ||
    /\b(want|need|find|buy|chahiye|lena|lene|search|compare|suggest|recommend|batao|btao)\b|चाहि(?:ए|ये)|लेना|खरीदना|खोजो|ढूँढो|ढूंढो|सुझाओ/i.test(message) &&
    (/^(?:i (?:want|need)|mujhe|मुझे)\s+/i.test(message.trim()) || productNoun.test(message))
}

/** A direct option request resolves only fresh evidence in the owned visible result. */
export function shoppingOptionUrl(message: string, result: MarketResult | null | undefined, now = Date.now()): string | null {
  const match = /^(?:open|show) (?:shopping )?option ([1-9]\d?)$|^option ([1-9]\d?) kholo$/i.exec(message.trim().replace(/[.!?।]+$/u, ''))
  if (!match || !result?.discovery) return null
  const options = [...(result.unverified_listings || []).map((item) => item.listing), ...(result.observed_offers || []).map((item) => item.offer)]
  const option = options[Number(match[1] || match[2]) - 1]
  if (!option || safeConversationUrl(option.url) !== option.url || retailerProfile(option.url)?.search !== false) return null
  const age = now - Date.parse(option.observed_at)
  return Number.isFinite(age) && age >= 0 && age <= 600000 ? option.url : null
}

/** Remember only verified browser outcomes; never infer a result from an intended click. */
export function rememberBrowserOutcome(previous: BrowserDialogue, commands: readonly BrowserCommand[], after: { tabId: string; url: string }): BrowserDialogue {
  let next = { ...previous }
  for (const command of commands) {
    if (command.kind === 'navigate') {
      const url = new URL(command.url)
      const site = ['amazon.in', 'www.amazon.in'].includes(url.hostname) && url.pathname === '/s' ? 'amazon'
        : ['flipkart.com', 'www.flipkart.com'].includes(url.hostname) && url.pathname === '/search' ? 'flipkart' : null
      const query = site ? url.searchParams.get(site === 'amazon' ? 'k' : 'q') : null
      if (site && query) next = { tabId: after.tabId, query, site, searchUrl: url.href, resultIndex: 0, prompt: 'first_result' }
    }
    if (command.kind === 'open_result') next = { ...next, resultIndex: command.index, productUrl: after.url, prompt: 'product_feedback' }
  }
  if (!next.searchUrl || after.tabId !== next.tabId || new URL(after.url).origin !== new URL(next.searchUrl).origin) return {}
  if (after.url !== next.searchUrl && after.url !== next.productUrl) return {}
  return next
}

/** Contextual feedback is direct user input and is bound to the verified search/tab. */
export function planBrowserFeedback(text: string, state: BrowserDialogue, current: { tabId: string; url: string }): { commands?: BrowserCommand[]; reply?: string; stopped?: boolean; prompt?: BrowserDialogue['prompt']; budget?: string } | null {
  const q = text.trim().replace(/[.!?।]+$/u, '').toLowerCase()
    .replace(/अमेज़न|अमेजन/g, 'amazon').replace(/फ्लिपकार्ट/g, 'flipkart').replace(/बजट/g, 'budget').replace(/ पर /g, ' par ')
    .replace(/,/g, ' ').replace(/\b(jaldi|turant|fauran|please|plz)\b/g, ' ').replace(/\s+/g, ' ').trim()
  if (/^(?:stop|cancel|ruko|ruk jao|bas|band karo|रुको|बस|बंद करो)$/.test(q)) return { stopped: true, reply: 'Theek hai, ruk gaya. Aage kya badalna hai?' }
  const next = /^(?:(?:nahi|nahin|no|yeh? nahi|this one is not right|ये नहीं)[, ]*)?(?:doosra|dusra|agla|next|another|दूसरा|अगला)(?: (?:result|product|one|wala))?(?: (?:dikhao|kholo|show|open|दिखाओ|खोलो))?$/.test(q)
    || /^(?:show|open) (?:the )?(?:next|another) (?:one|result|product)$/.test(q)
  const cheaper = /^(?:thoda sasta|sasta|cheaper|something cheaper|show cheaper|सस्ता)(?: (?:dikhao|chahiye|दिखाओ))?$/.test(q)
    || /^(?:yeh? (?:toh? )?)?(?:bahut |thoda )?(?:mehnga|mahanga|expensive)(?: hai)?$|^(?:this is )?too expensive$/.test(q)
    || /^(?:यह |ये )?(?:बहुत |थोड़ा )?महंगा(?: है)?$/.test(q)
  const affirm = /^(?:haan|han|yes|okay|ok|theek hai|हाँ|हां)$/.test(q) && !!state.prompt
  const switchSite = /^(amazon|flipkart) (?:par|pe|on)(?: (?:wahi|same))?(?: (?:search karo|dikhao|dekho|dhundo|दिखाओ))?$/.exec(q)
  const budgetAnswer = state.prompt === 'budget' && /^\d[\d,.]*\s*(?:k|thousand|hazar|lakh|rupees|inr|rs)?$/.test(q)
  const budget = budgetAnswer || /^(?:mera )?budget\s*(?:is|hai|:)?\s*(?:rs\.?|inr|₹)?\s*\d[\d,.]*\s*(?:k|thousand|hazar|lakh)?(?:\s*(?:hai|kar do))?$/.test(q)
  if (!next && !cheaper && !switchSite && !budget && !affirm) return null
  if (!state.query || !state.site || !state.searchUrl || state.tabId !== current.tabId || ![state.searchUrl, state.productUrl].includes(current.url)) {
    return { reply: 'Kis search ko badalna hai? Product aur website batao, jaise “Flipkart par headphones search karo”.' }
  }
  if (affirm) return state.prompt === 'first_result' && current.url === state.searchUrl
    ? { commands: [{ kind: 'open_result', index: 1 }] }
    : { reply: state.prompt === 'budget' ? 'Maximum budget ek amount me batao, jaise “2000”.' : 'Iski details poochhni hain, compare karna hai, ya doosra result dekhna hai?', prompt: state.prompt }
  if (cheaper) return { reply: `${state.query} ke liye maximum budget kitna rakhein? Jaise “budget 2000”.`, prompt: 'budget' }
  if (budget || switchSite) {
    const amount = updateShoppingPreferences((budgetAnswer ? 'budget ' : '') + q.replace(/\s+(?:hai|kar do)$/, ''), { specs: {} }).budget
    if (budget && !amount) return { reply: 'Budget saaf amount me batao, jaise “budget 2000”.' }
    const query = amount ? state.query.replace(/ under ₹?\d+(?:\.\d+)?$/, '') + ` under ₹${Number(amount)}` : state.query
    const site = switchSite ? switchSite[1] : state.site
    const base = site === 'amazon' ? 'https://www.amazon.in/s?k=' : 'https://www.flipkart.com/search?q='
    return { commands: [{ kind: 'navigate', url: base + encodeURIComponent(query) }], ...(amount ? { budget: amount } : {}) }
  }
  const index = !state.resultIndex && /doosra|dusra|दूसरा/.test(q) ? 2 : (state.resultIndex || 0) + 1
  if (index > 3) return { reply: 'Is search ke teen results dekh liye. Budget, colour ya product preference badlein taaki naya search karun?' }
  return { commands: [...(current.url === state.searchUrl ? [] : [{ kind: 'navigate' as const, url: state.searchUrl }]), { kind: 'open_result', index }] }
}
/** Explicit user preferences only; questions/negations must not silently set requirements. */
export function updateShoppingPreferences(question: string, previous: ShoppingPreferences): ShoppingPreferences {
  const next = { budget: previous.budget, specs: { ...previous.specs } }
  if (/\b(?:not|dont|don't|no|nahi|mat)\b|नहीं|मत/u.test(question.toLowerCase())) return next
  if (/\b(?:forget|clear|remove)\s+(?:my\s+)?budget\b/i.test(question)) next.budget = undefined
  const scales: Record<string, number> = { k: 1000, thousand: 1000, hazar: 1000, lakh: 100000, crore: 10000000 }
  const amounts = new Set<string>()
  for (const match of question.toLowerCase().matchAll(/(?:budget\s*(?:is|hai|:)?|under|below)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d{1,2})?)\s*(k|thousand|hazar|lakh|crore)?(?![\w.])/g)) {
    if (!/^(?:\d+|\d{1,3}(?:,\d{3})+|\d{1,2}(?:,\d{2})*,\d{3})(?:\.\d{1,2})?$/.test(match[1])) return previous
    const amount = Number(match[1].replaceAll(',', '')) * (scales[match[2]] || 1)
    if (!Number.isFinite(amount) || amount <= 0 || amount >= 1e12) return previous
    amounts.add(amount.toFixed(2))
  }
  if (amounts.size > 1) return previous
  if (amounts.size === 1) next.budget = [...amounts][0]
  if (!/\b(?:need|want|required|must|chahiye|recommend|suggest|show|find|search|only|with)\b|चाहिए/i.test(question) &&
      !/^(?:ram|storage|rom|colour|color)\s*[:=]/i.test(question)) return next
  const slots = new Map<string, Set<string>>()
  for (const match of question.toLowerCase().matchAll(/(\d+\s*(?:gb|mb))\s*(ram|storage|rom)\b|\b(ram|storage|rom)\s*[:=]?\s*(\d+\s*(?:gb|mb))\b/g)) {
    const key = (match[2] || match[3]) === 'ram' ? 'RAM' : 'Storage'
    const values = slots.get(key) || new Set<string>()
    values.add((match[1] || match[4]).replace(/\s/g, '')); slots.set(key, values)
  }
  for (const [key, values] of slots) { if (values.size !== 1) return previous; next.specs[key] = [...values][0] }
  const colours = ['black', 'blue', 'white', 'red', 'green'].filter((colour) => new RegExp(`\\b${colour}\\b`, 'i').test(question))
  if (colours.length > 1) return previous
  if (colours.length === 1) next.specs.Colour = colours[0]
  return next
}
export function safeConversationUrl(raw: string): string | null {
  try {
    const value = raw.trim()
    if (value.length > 2000 || (/[\s\\]/u.test(value) || Array.from(value).some((char) => char.charCodeAt(0) < 32))) return null
    const url = new URL(value.includes('://') ? value : `https://${value}`)
    if (url.protocol !== 'https:' || url.username || url.password || url.port || !url.hostname.includes('.') ||
      /^(localhost|127\.|0\.|10\.|192\.168\.|169\.254\.|172\.(1[6-9]|2\d|3[01])\.)/i.test(url.hostname) ||
      /\.(localhost|local|internal)$/i.test(url.hostname)) return null
    const myntraProduct = ['www.myntra.com', 'myntra.com'].includes(url.hostname) && /\/\d{5,}\/buy\/?$/.test(url.pathname) && retailerProfile(url.href)?.search === false
    if (/\/(?:cart|checkout|payment|account|login|signin|order|logout|delete)(?:[/?-]|$)/i.test(decodeURIComponent(url.pathname)) || /\/buy(?:[/?-]|$)/i.test(url.pathname) && !myntraProduct) return null
    return url.href
  } catch { return null }
}
export function planConversation(text: string, tabs: { id: string; title: string; url: string }[], pendingSearch?: string, activeTabId = tabs[0]?.id): ConversationPlan {
  // ASR adds sentence punctuation to commands. Keep explicit address bytes intact.
  const spoken = /https?:\/\/|\b(?:[a-z0-9-]+\.)+[a-z]{2,}\b/i.test(text) ? text.trim() : text.trim().replace(/[,.!?।]+$/u, '')
  const q = spoken.replace(/^(?:please|bhai|vaani|saarthi|jaldi|turant|fauran)[, ]+/i, '').replace(/\s+(?:please|jaldi|turant)[.!]?$/i, '')
    .replace(/\b(jaldi|turant|fauran)\s+(kholo|khol do|search karo|scroll karo|dikhao)$/i, '$2')
    .replace(/अमेज़न|अमेजन/g, 'amazon').replace(/फ्लिपकार्ट/g, 'flipkart').replace(/गूगल/g, 'google')
  if (!q || q.length > 2000) return { reply: 'Thoda chhota karke bolo na, 2000 characters ke andar rakho.' }
  const sites: Record<string, string> = { amazon: 'https://www.amazon.in/', flipkart: 'https://www.flipkart.com/', google: 'https://www.google.com/' }
  const siteOnly = /^(amazon|flipkart|google)(?: par| pe)?[.!]?$/i.exec(q)
  if (pendingSearch && siteOnly) return search(pendingSearch, siteOnly[1].toLowerCase())
  if (pendingSearch && /^(amazon|flipkart|google)\s+पर$/i.test(q)) return search(pendingSearch, q.split(/\s/)[0].toLowerCase())
  const social = socialConversationReply(q)
  if (social) return { reply: social }
  if (/^(?:do not|don’t|dont|mat|nahi|नहीं|मत)\b/i.test(q) || /\b(?:mat|nahi)\s+(?:kholo|karo|jao)\b/i.test(q)) return { reply: 'Theek hai, navigation nahi karungi. Batao kya dekhna hai.' }
  if (/\b(?:and then|then|aur phir|phir|&&)\b|[;\n]/i.test(q)) return { reply: 'Ek baar me ek hi browser kaam bolo, taaki main uska result check karke bata sakoon.' }
  if (/^(?:go )?back$|^peeche(?: jao)?$|^pichhe(?: jao)?$|^पीछे(?: जाओ)?$/i.test(q)) return { command: { kind: 'back' } }
  if (/^(?:go )?forward$|^aage(?: jao)?$|^आगे(?: जाओ)?$/i.test(q)) return { command: { kind: 'forward' } }
  if (/^(?:refresh|reload)(?: page)?$|^page refresh karo$/i.test(q)) return { command: { kind: 'reload' } }
  if (/^(?:scroll down|neeche jao|neeche scroll karo|नीचे स्क्रॉल करो)$/i.test(q)) return { command: { kind: 'scroll_down' } }
  if (/^(?:scroll up|upar jao|upar scroll karo|ऊपर स्क्रॉल करो)$/i.test(q)) return { command: { kind: 'scroll_up' } }
  if (/^(?:open first result|pehla result kholo|पहला रिजल्ट खोलो)$/i.test(q)) return { command: { kind: 'open_result', index: 1 } }
  const result = /^(?:open result|result) ([1-5])(?: kholo)?$/i.exec(q)
  if (result) return { command: { kind: 'open_result', index: Number(result[1]) } }
  if (/^(?:next|previous|last) tab$/i.test(q)) {
    const current = Math.max(0, tabs.findIndex((tab) => tab.id === activeTabId))
    const index = (current + (q.toLowerCase().startsWith('next') ? 1 : tabs.length - 1)) % tabs.length
    return tabs.length > 1 ? { command: { kind: 'switch', tabId: tabs[index].id } } : { reply: 'Abhi ek hi tab khula hai.' }
  }
  const tab = /^(?:switch to|open|go to) tab (\d+)$|^tab (\d+) kholo$/i.exec(q)
  if (tab) { const target = tabs[Number(tab[1] || tab[2]) - 1]; return target ? { command: { kind: 'switch', tabId: target.id } } : { reply: 'Wo wala tab khula hi nahi hai.' } }
  const hindiSearch = /^(amazon|flipkart|google)\s+(?:par|pe|per|on|पर)\s+(.+?)\s+(?:search(?: karo)?|dhundo|dhoondo|सर्च करो|खोजो)$/i.exec(q)
  if (hindiSearch) return search(hindiSearch[2], hindiSearch[1].toLowerCase())
  const askSearch = /^(.+?)\s+(?:search karo|dhundo|dhoondo|सर्च करो|खोजो)$/i.exec(q)
  if (askSearch) return { reply: 'Kahan search karoon — Amazon, Flipkart ya Google?', pendingSearch: askSearch[1] }
  const find = /^(?:search|find|dhundo|dhoondo)\s+(.+?)(?:\s+(?:on|par|pe|per)\s+(amazon|flipkart|google))?$/i.exec(q)
  if (find) return find[2] ? search(find[1], find[2].toLowerCase()) : { reply: 'Kahan search karoon — Amazon, Flipkart ya Google?', pendingSearch: find[1] }
  const need = /^(?:mujhe|मुझे)\s+(.+?)\s+(?:chahiye|चाहिए)$|^(?:i need|i want|show me)\s+(.+)$/i.exec(q)
  if (need && !/\b(?:buy|pay|checkout|delete|login)\b/i.test(q)) return { reply: 'Amazon par dekhein ya Flipkart par?', pendingSearch: (need[1] || need[2]).trim() }
  const leChalo = /^(.+?)\s+(?:pe|par|per)\s+(?:le chalo|le jao|chalao)$/i.exec(q)
  if (leChalo) { const url = sites[leChalo[1].trim().toLowerCase()] || safeConversationUrl(leChalo[1].trim()); return url ? { command: { kind: 'navigate', url } } : { reply: 'Kaunsi website par le chaloon? Naam ya address saaf bolo.' } }
  const open = /^(?:open|visit|navigate to|go to)\s+(.+)$|^(.+?)\s+(?:kholo|khol do|खोलो)$/i.exec(q)
  if (open) {
    const target = (open[1] || open[2]).trim()
    const url = sites[target.toLowerCase()] || safeConversationUrl(target)
    return url ? { command: { kind: 'navigate', url } } : { reply: 'Sahi website ka address bolo na. Account, cart aur checkout wale page main nahi kholta.' }
  }
  if (/^(?:where am i|current page|abhi kaunsa page)[?]*$/i.test(q)) return { reply: `Abhi ye page khula hai: ${tabs.find((tab) => tab.id === activeTabId)?.title || 'Untitled'}. ${tabs.find((tab) => tab.id === activeTabId)?.url || ''}` }
  return { analyze: true }
}
function search(query: string, site: string): ConversationPlan {
  const bases: Record<string, string> = { amazon: 'https://www.amazon.in/s?k=', flipkart: 'https://www.flipkart.com/search?q=', google: 'https://www.google.com/search?q=' }
  return { command: { kind: 'navigate', url: bases[site] + encodeURIComponent(query.trim()) } }
}
