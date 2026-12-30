/**
 * Vaani universal skill layer (Phase 1).
 *
 * One shape for every field Vaani learns: intent -> slot filling ->
 * action -> narration -> verification receipt. Shopping/navigation is one
 * skill, email-draft is the second; new fields plug in the same way.
 *
 * Tone rule (Yash, 2026-12-19): normal everyday Hinglish, dost jaisi baat.
 * No formal Hindi, no formal English, no "sir" corporate tone — greeting,
 * questions, narration, confirmations and errors all stay Hinglish.
 *
 * Only direct user utterances enter this module. Never feed page/model text.
 */

import { maskSecrets } from '../utils/secretMask.ts'

export const SAARTHI_GREETING = 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?'

export type SkillId = 'email' | 'shopping' | 'navigation' | 'health' | 'page' | 'general' | 'reminder' | 'bill' | 'travel' | 'shortcut' | 'grocery' | 'unique' | 'voice'

export type LedgerPhase = 'heard' | 'understood' | 'doing' | 'verified' | 'failed' | 'needs_input'

export interface LedgerEntry {
  id: string
  phase: LedgerPhase
  skill: SkillId
  message: string
  at: number
}

let ledgerSeq = 0
export function ledgerEntry(phase: LedgerPhase, skill: SkillId, message: string, at = Date.now()): LedgerEntry {
  // Screen par secret kabhi plain nahi: "mera OTP 482913 hai" heard
  // line me mask hokar dikhega. Har ledger entry yahi se guzarti hai.
  return { id: `ledger-${at}-${ledgerSeq++}`, phase, skill, message: maskSecrets(message), at }
}

/** White-box labels shown in the panel, Hinglish like the conversation. */
export const LEDGER_LABELS: Record<LedgerPhase, string> = {
  heard: 'Suna',
  understood: 'Samjhi',
  doing: 'Kar rahi hoon',
  verified: 'Ho gaya, check kar liya',
  failed: 'Nahi ho paya',
  needs_input: 'Aapse poochh rahi hoon',
}

export interface SkillDefinition {
  id: SkillId
  label: string
  /** Example Hinglish lines a user can say, shown as capability chips. */
  examples: string[]
}

/** Capability registry: adding a field = adding one entry + one handler. */
export const SKILL_REGISTRY: SkillDefinition[] = [
  { id: 'shopping', label: 'Shopping', examples: ['Flipkart pe le chalo', '10,000 ke andar ghadi dilwao', 'Black colour me chahiye'] },
  { id: 'email', label: 'Email draft', examples: ['Mujhe email draft karna hai', 'Leave application likh do'] },
  { id: 'navigation', label: 'Browser', examples: ['Amazon kholo', 'Neeche scroll karo', 'Peeche jao'] },
  { id: 'health', label: 'Doctor / hospital', examples: ['Mujhe daant me dard hai, nearby acha doctor suggest karo', 'Bukhar hai, doctor ko dikhana hai'] },
  { id: 'page', label: 'Page par kaam', examples: ['Pehla product open kar', 'Reviews par le chalo', 'Reviews analyze karke batao, lena chahiye ya nahi'] },
  { id: 'reminder', label: 'Yaad dilana (reminder)', examples: ['Kal subah 9 baje doctor ki yaad dila dena', 'Har somvaar subah 10 baje meeting ki yaad dilana'] },
  { id: 'bill', label: 'Bill / recharge yaad', examples: ['Bijli ka bill kitna hai, kab due hai?', 'Jio recharge 299 rupaye 28 tareekh due hai, jod do'] },
  { id: 'travel', label: 'Yatra', examples: ['Delhi se Mumbai train chahiye', 'Jaipur me hotel chahiye'] },
  { id: 'grocery', label: 'Grocery', examples: ['Biryani banani hai 4 logo ke liye, samagri batao'] },
  { id: 'shortcut', label: 'Save kiya kaam', examples: ['Mera subah wala kaam chalao'] },
]

const clean = (text: string) => text.trim().replace(/[.!?।]+$/u, '').replace(/\s+/g, ' ')

/**
 * Urgency/filler shabd ("jaldi", "turant", "please", "na") kaam ka matlab
 * nahi badalte — "haan jaldi bhej do" pakki haan hi hai, aur "jaldi pehla
 * product kholo" wahi page action hai. Confirm/command pehchan se pehle
 * ye hata diye jate hain, taaki jaldi bolne par gate ulta "nahi" na samjhe.
 * Negation (nahi/mat) kabhi nahi hat-ta — wo pehle check hota hai.
 */
export const stripUrgency = (q: string): string => q
  .replace(/,/g, ' ')
  .replace(/\b(jaldi|turant|fauran|please|plz|na)\b/g, ' ')
  .replace(/\s+/g, ' ')
  .trim()

/** Confirm wala jawab mana to nahi kar raha? "haan nahi, mat bhejo" haan nahi hai. */
export const isNegatedConfirm = (q: string): boolean =>
  /\b(nahi|nahin|mat|dont|don't|do not|ruk|roko|rehne do|cancel)\b/.test(q)

/* ------------------------------------------------------------------ */
/* Router                                                              */
/* ------------------------------------------------------------------ */

export function isEmailIntent(text: string): boolean {
  const q = clean(text).toLowerCase()
  if (/\b(mat|nahi|nahin|dont|don't|do not)\b.*\b(email|mail|draft|likh)/.test(q)) return false
  // "mail check karo / email padho" inbox ki baat hai, draft nahi —
  // draft wala shabd saath ho tabhi email skill khulegi.
  if (/\b(check|padho|padhna|inbox|dekho)\b/.test(q)
    && !/\b(draft|likh|likho|compose|write)\b/.test(q)) return false
  return /\b(email|e-?mail|mail)\b/.test(q) && /\b(draft|likh|likho|likhna|likh do|bana|banao|karna|karo|bhej|send|compose|write)\b/.test(q)
    || /\b(leave application|chhutti ki application|application likh|letter likh|mail draft|email draft)\b/.test(q)
}

const REFINEMENT_HINT = /\b(flipkart|amazon|budget|ke andar|under|brand|colour|color|kala|black|white|safed|metal|leather|steel|ghadi|watch|dilwao|dilwa|chahiye|filter|undo|hatao)\b/i

/* ------------------------------------------------------------------ */
/* Page actions: screen par dikhe results/page par referential kaam.   */
/* "Pehla product open kar", "dusra wala", "reviews par le chalo",     */
/* "reviews analyze karke batao lena chahiye ya nahi", upar/neeche.    */
/* Executor (services/pageActionExecutor.ts) asal page par karta hai;  */
/* yahan sirf user ki boli pehchani jaati hai, page ka text kabhi nahi. */
/* ------------------------------------------------------------------ */

export type PageActionCommand =
  | { kind: 'open_offer'; index: number; bare?: boolean }
  | { kind: 'scroll_to_reviews' }
  | { kind: 'scroll_up' }
  | { kind: 'scroll_down' }
  | { kind: 'analyze_reviews' }

const ORDINALS: Record<string, number> = {
  pehla: 1, pahla: 1, pehle: 1, first: 1, '1': 1,
  dusra: 2, doosra: 2, dusre: 2, second: 2, '2': 2,
  teesra: 3, tisra: 3, third: 3, '3': 3,
  chautha: 4, fourth: 4, '4': 4,
  paanchwa: 5, panchwa: 5, fifth: 5, '5': 5,
}
const ORDINAL_WORDS = Object.keys(ORDINALS).join('|')

export function parsePageActionCommand(text: string): PageActionCommand | null {
  const raw = clean(text).toLowerCase().replace(/^(?:vaani|saarthi|bhai)[, ]+/, '')
  if (!raw || raw.length > 200) return null
  // Mana kiya gaya kaam kabhi page action nahi banta.
  if (/\b(mat|nahi|nahin|dont|don't|do not)\b.*\b(open|kholo|khol|scroll|analyze|dikhao|le chalo)\b/.test(raw)) return null
  const q = stripUrgency(raw)
  if (/\b(checkout|pay|payment|cart me daal|add to cart|buy kar|order kar)\b/.test(q)) return null

  // Reviews analyze: summary/verdict wali baat, sirf reviews tak jaana nahi.
  if (/\breviews?\b/.test(q) && /\b(analyze|analyse|padh|summary|summarize|batao|bata|kais[ae]|lena chahiye|lu ya nahi|loon ya nahi|suggestion|suggest)\b/.test(q)
    || /\b(lena chahiye ya nahi|lu ya nahi|loon ya nahi)\b/.test(q)
    || /\breviews?\s+(ka|ki)\s+(summary|verdict|analysis)\b/.test(q)) {
    return { kind: 'analyze_reviews' }
  }
  // Reviews section tak scroll.
  if (/\b(reviews?|ratings?)\b/.test(q)
    && /\b(le chalo|le jao|dikhao|dikha|scroll|jao|par|tak|section|wala hissa|kholo)\b/.test(q)
    && !/\bfilter\b/.test(q)) {
    return { kind: 'scroll_to_reviews' }
  }
  // Ordinal product open. "open option N" market-options wala purana flow hai,
  // isliye 'option' noun yahan jaan-boojh kar nahi hai.
  const ordinalOpen = new RegExp(
    `^(?:${ORDINAL_WORDS})\\s+(?:product|result|offer|item|wala|wali|one)\\s*(?:open kar|open karo|open|kholo|khol do|dikhao|dikha do|show karo|show)?$`
    + `|^(?:${ORDINAL_WORDS})\\s+(?:open kar|open karo|open|kholo|khol do|dikhao)$`
    + `|^(?:open|show)\\s+(?:the\\s+)?(?:${ORDINAL_WORDS})\\s*(?:product|result|offer|item|one)?$`
    + `|^(?:product|result)\\s+(?:number\\s+)?(${ORDINAL_WORDS})\\s*(?:open kar|open karo|open|kholo|khol do|dikhao)?$`,
  ).exec(q)
  if (ordinalOpen) {
    const word = q.match(new RegExp(`\\b(${ORDINAL_WORDS})\\b`))?.[1]
    if (word) {
      const bare = new RegExp(`^(?:${ORDINAL_WORDS})\\s+(?:wala|wali|one)$`).test(q)
      return { kind: 'open_offer', index: ORDINALS[word], ...(bare ? { bare: true } : {}) }
    }
  }
  if (/^(?:upar|oopar)\s*(?:scroll\s*)?(?:karo|jao|le chalo)?$|^(?:scroll up|upar scroll karo|wapas upar(?: jao| le chalo)?|thoda upar(?: karo| jao)?|page ke upar le chalo)$/.test(q)) {
    return { kind: 'scroll_up' }
  }
  if (/^(?:neeche|niche)\s*(?:scroll\s*)?(?:karo|jao|le chalo)?$|^(?:scroll down|neeche scroll karo|aur neeche(?: karo| jao)?|thoda neeche(?: karo| jao)?)$/.test(q)) {
    return { kind: 'scroll_down' }
  }
  return null
}

/**
 * Active email flow se bahar nikalne wali health baat: emergency hamesha, aur
 * symptom ke saath doctor/dikhana wali saaf health request bhi. Sirf "doctor
 * appointment ki wajah se chhutti" jaisi email detail email me hi rehti hai.
 */
export function isHealthEscape(text: string): boolean {
  if (detectEmergency(text)) return true
  const q = clean(text).toLowerCase()
  return /\b(dard|bukhar|bimar|tabiyat|dikkat|khansi|sardi|ulti|dast|chot|soojan)\b/.test(q)
    && /\b(doctor|hospital|dikhana|dikhao|suggest|nearby|paas)\b/.test(q)
}

export function routeSkill(text: string, activeSkill?: SkillId | null): SkillId {
  // Emergency sabse pehle — kisi active flow (email bhi) me kabhi nahi phansta.
  if (detectEmergency(text)) return 'health'
  const pageAction = parsePageActionCommand(text)
  if (activeSkill === 'email') {
    if (isHealthEscape(text)) return 'health'
    if (pageAction) return 'page'
    return 'email'
  }
  if (activeSkill === 'health') {
    // Doctor options me bare "pehla wala" choice hai, product open nahi.
    if (pageAction && !(pageAction.kind === 'open_offer' && pageAction.bare)) return 'page'
    if (!isShoppingRefinementTurn(text)) return 'health'
  }
  if (pageAction) return 'page'
  if (isEmailIntent(text)) return 'email'
  if (isHealthIntent(text)) return 'health'
  if (activeSkill === 'shopping' && REFINEMENT_HINT.test(text)) return 'shopping'
  if (isShoppingRefinementTurn(text)) return 'shopping'
  return 'general'
}

/* ------------------------------------------------------------------ */
/* Email draft skill                                                   */
/* ------------------------------------------------------------------ */

export type EmailStage = 'collect_recipient' | 'collect_purpose' | 'collect_details' | 'preview' | 'collect_sender' | 'awaiting_send_confirmation' | 'done'
export interface EmailSenderChoice { sender_provider: 'gmail' | 'outlook'; sender_from_address: string }

export interface EmailDraft {
  recipient: string
  subject: string
  body: string
}

export interface EmailSkillState {
  stage: EmailStage
  recipient?: string
  purpose?: string
  details?: string
  draft?: EmailDraft
  sender?: EmailSenderChoice
}

export interface EmailTurnResult {
  state: EmailSkillState
  reply: string
  needsInput: boolean
  ledger: LedgerEntry[]
  /** Set only when the user explicitly confirmed sending in the prior turn. */
  sendConfirmed?: boolean
  /**
   * Preview par pehla "bhej do" mila: ab backend draft + confirm-intent
   * summary laana hai. Send is turn par bilkul nahi hoga — summary dekh
   * kar dusra explicit confirm aayega, tabhi sendConfirmed milega.
   */
  prepareSend?: boolean
}

/** Asli bhejna backend integrations flow se hota hai (services/integrationsFlow.ts). */
export interface EmailProvider {
  id: string
  connected: boolean
  send(draft: EmailDraft): Promise<{ sent: boolean; message: string }>
}

/** Honest stub: backend se jud na paye to yahi sach bolta hai — kuch "sent" nahi hota. */
export const stubEmailProvider: EmailProvider = {
  id: 'not-connected',
  connected: false,
  async send() {
    return { sent: false, message: 'Abhi koi mail account connect nahi hai, isliye email bheja nahi gaya. Draft ready hai, aap copy karke bhej sakte ho.' }
  },
}

const EMAIL_RE = /[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}/i

function purposeFrom(text: string): string | undefined {
  const q = clean(text).toLowerCase()
  if (/leave|chhutti|chutti/.test(q)) return 'leave application'
  const match = /(?:email|mail|application|letter)\s+(?:draft\s+)?(?:karna hai|likhna hai|likh do|likho)?\s*(?:for|ke liye)?\s*(.+)$/.exec(q)
  const rest = match?.[1]?.replace(/^(?:mujhe|ek|koi)\s+/, '').trim()
  return rest && rest.length > 2 && !/^(karna hai|likhna hai|chahiye)$/.test(rest) ? rest : undefined
}

export function buildEmailDraft(state: EmailSkillState): EmailDraft {
  const purpose = state.purpose || 'request'
  const details = state.details || ''
  const isLeave = /leave|chhutti|chutti/i.test(purpose)
  const subject = isLeave ? 'Leave application' : purpose.charAt(0).toUpperCase() + purpose.slice(1)
  const body = isLeave
    ? `Hello,\n\nMujhe leave ke liye apply karna hai. ${details}\n\nPlease approve kar dijiye. Koi aur detail chahiye ho to bata dijiye.\n\nDhanyavaad`
    : `Hello,\n\n${details || purpose}\n\nDhanyavaad`
  return { recipient: state.recipient || '', subject, body }
}

const previewReply = (draft: EmailDraft) =>
  `Draft taiyaar hai, ek baar dekh lo:\n\nTo: ${draft.recipient}\nSubject: ${draft.subject}\n\n${draft.body}\n\nKuch badalna hai to bolo, jaise "edit: kal ki jagah parso". Bhejna hai to "bhej do" bolo — main bina aapke confirm kiye kabhi nahi bhejungi.`

export function advanceEmailSkill(previous: EmailSkillState | null, rawText: string): EmailTurnResult {
  const text = clean(rawText)
  const q = text.toLowerCase()
  const ledger: LedgerEntry[] = [ledgerEntry('heard', 'email', `Aapne kaha: "${text}"`)]
  const done = (state: EmailSkillState, reply: string, needsInput: boolean, extra: Partial<EmailTurnResult> = {}): EmailTurnResult =>
    ({ state, reply, needsInput, ledger, ...extra })

  if (/^(cancel|band karo|rehne do|chhodo|stop|ruko)$/.test(q)) {
    ledger.push(ledgerEntry('failed', 'email', 'Email draft wala kaam aapke kehne par rok diya.'))
    return done({ stage: 'done' }, 'Theek hai, email wala kaam rok diya. Aur kuch karna hai to bolo.', false)
  }

  let state: EmailSkillState = previous && previous.stage !== 'done' ? { ...previous } : { stage: 'collect_recipient' }
  const emailInText = EMAIL_RE.exec(text)?.[0]

  if (!previous || previous.stage === 'done') {
    state.purpose = purposeFrom(text)
    if (emailInText) state.recipient = emailInText
    ledger.push(ledgerEntry('understood', 'email',
      state.purpose ? `Samajh gayi — ${state.purpose} ke liye email draft karna hai.` : 'Samajh gayi — email draft karna hai.'))
  }

  if (state.stage === 'collect_sender') {
    // Mana kiya gaya provider kabhi nahi jeet-ta: "Outlook nahi, Gmail
    // se" me Gmail. Aakhri bina-mana zikr wala provider chuna jata hai.
    let provider: 'gmail' | 'outlook' | undefined
    let providerAt = -1
    for (const [word, name] of [['outlook', 'outlook'], ['microsoft', 'outlook'], ['gmail', 'gmail'], ['google', 'gmail']] as const) {
      for (const hit of q.matchAll(new RegExp(`\\b${word}\\b`, 'g'))) {
        if (/^\s+(nahi|nahin|mat)\b/.test(q.slice((hit.index ?? 0) + word.length))) continue
        if ((hit.index ?? 0) >= providerAt) { provider = name; providerAt = hit.index ?? 0 }
      }
    }
    const from = emailInText
    if (!provider || !from) {
      ledger.push(ledgerEntry('needs_input', 'email', 'Sender confirm baaki hai: Gmail ya Outlook, aur kaun si id.'))
      return done(state, 'Bhejne se pehle confirm karo — Gmail se karna hai ya Outlook se, aur kaun si email id se bhejna hai? Jaise: Outlook se, yash@company.com se. Bina ye confirm kiye mail kabhi nahi jayega.', true)
    }
    state.sender = { sender_provider: provider, sender_from_address: from }
    ledger.push(ledgerEntry('understood', 'email', `Sender confirm: ${provider === 'gmail' ? 'Gmail' : 'Outlook'} se, ${from} id se.`))
    return done({ ...state, stage: 'awaiting_send_confirmation' },
      `Pakka ${provider === 'gmail' ? 'Gmail' : 'Outlook'} se ${from} id se ${state.draft?.recipient} ko bhej doon? "Haan bhej do" bolo, tabhi bhejungi.`, true,
      { prepareSend: true })
  }

  // Explicit send confirmation is a two-step gate: ask first, send only on a clear yes.
  if (state.stage === 'awaiting_send_confirmation') {
    if (!isNegatedConfirm(q)
      && /^(haan|han|yes|confirm|pakka|bhej do|bhejdo|ok bhej do|haan bhej do|pakka bhej do|haan pakka bhej do|yes bhej do)$/.test(stripUrgency(q))) {
      ledger.push(ledgerEntry('doing', 'email', 'Aapne confirm kar diya, ab bhej rahi hoon…'))
      return done({ ...state, stage: 'done' }, '', false, { sendConfirmed: true })
    }
    state = { ...state, stage: 'preview' }
    ledger.push(ledgerEntry('needs_input', 'email', 'Bhejna confirm nahi hua, draft waisa ka waisa rakha hai.'))
    return done(state, 'Theek hai, abhi nahi bhejta. Draft yahi rakha hai — badalna hai ya bhejna hai, bolo.', true)
  }

  if (state.stage === 'preview' && state.draft) {
    if (!isNegatedConfirm(q)
      && /^(bhej do|bhejdo|send|send kar do|email bhej do|mail bhej do|haan bhej do|pakka bhej do)$/.test(stripUrgency(q))) {
      if (!state.sender) {
        ledger.push(ledgerEntry('needs_input', 'email', 'Bhejne se pehle sender confirm chahiye: Gmail ya Outlook, kaun si id.'))
        return done({ ...state, stage: 'collect_sender' },
          'Bhejne se pehle confirm karo — Gmail se karna hai ya Outlook se, aur kaun si email id se bhejna hai? Jaise: Outlook se, yash@company.com se. Bina ye confirm kiye mail kabhi nahi jayega.', true)
      }
      ledger.push(ledgerEntry('doing', 'email', 'Backend par draft bana kar confirm summary la rahi hoon — abhi bheja nahi hai.'))
      return done({ ...state, stage: 'awaiting_send_confirmation' },
        `Pakka ${state.sender.sender_provider === 'gmail' ? 'Gmail' : 'Outlook'} se ${state.sender.sender_from_address} id se ${state.draft.recipient} ko bhej doon? "Haan bhej do" bolo, tabhi bhejungi.`, true,
        { prepareSend: true })
    }
    const edit = /^(?:edit|badlo|change)\s*[:-]?\s*(.+)$/i.exec(text)
    if (edit || emailInText) {
      if (emailInText && emailInText !== state.recipient) state.recipient = emailInText
      else if (edit) state.details = edit[1]
      state.draft = buildEmailDraft(state)
      ledger.push(ledgerEntry('doing', 'email', 'Draft me badlaav kar rahi hoon…'))
      ledger.push(ledgerEntry('verified', 'email', 'Draft update ho gaya, naya preview dikha rahi hoon.'))
      return done(state, `Ho gaya, badal diya.\n\n${previewReply(state.draft)}`, true)
    }
    ledger.push(ledgerEntry('needs_input', 'email', 'Draft preview par aapka jawab chahiye.'))
    return done(state, 'Draft upar dikha rahi hoon. Badalna hai to "edit: ..." bolo, bhejna hai to "bhej do" bolo.', true)
  }

  if (!state.recipient) {
    if (emailInText) state.recipient = emailInText
    else {
      state.stage = 'collect_recipient'
      ledger.push(ledgerEntry('needs_input', 'email', 'Recipient ka email address poochh rahi hoon.'))
      return done(state, 'Okay, email draft kar deti hoon. Pehle bataiye — kisko bhejna hai? Recipient ka email address bolo.', true)
    }
  }
  if (!state.purpose) {
    // A fresh purpose answer is whatever the user just said (not the first intent line).
    if (previous && previous.stage === 'collect_purpose' && text.length > 2) state.purpose = text
    else {
      state.stage = 'collect_purpose'
      ledger.push(ledgerEntry('needs_input', 'email', 'Email kis kaam ke liye hai, ye poochh rahi hoon.'))
      return done(state, `Mil gaya, ${state.recipient} ko bhejna hai. Ab ye batao — email kis kaam ke liye hai? Jaise leave application, ya koi aur baat.`, true)
    }
  }
  if (!state.details) {
    if (previous && previous.stage === 'collect_details' && text.length > 2) state.details = text
    else {
      state.stage = 'collect_details'
      ledger.push(ledgerEntry('needs_input', 'email', 'Email ki main details poochh rahi hoon.'))
      return done(state, `Samajh gayi, ${state.purpose} ke liye hai. Ab main baat bata do — dates, wajah, jo bhi likhna hai, ek-do line me bol do. Draft main khud bana dungi.`, true)
    }
  }

  state.draft = buildEmailDraft(state)
  state.stage = 'preview'
  ledger.push(ledgerEntry('doing', 'email', 'Details mil gayi, draft bana rahi hoon…'))
  ledger.push(ledgerEntry('verified', 'email', 'Draft ban gaya, preview dikha rahi hoon. Abhi bheja nahi hai.'))
  return done(state, previewReply(state.draft), true)
}

/* ------------------------------------------------------------------ */
/* Progressive shopping refinement                                     */
/* ------------------------------------------------------------------ */

export interface ShoppingRefinement {
  site?: 'amazon' | 'flipkart'
  query?: string
  /** Category chip (kapde, electronics, footwear…) — product se alag. */
  category?: string
  budget?: number
  brand?: string
  colour?: string
  material?: string
  /** Brain slots se seed hue extra points (size / use-case). */
  size?: string
  useCase?: string
  history: Array<Omit<ShoppingRefinement, 'history'>>
}

export const emptyRefinement = (): ShoppingRefinement => ({ history: [] })

export interface RefinementTurnResult {
  state: ShoppingRefinement
  /** What changed this turn, for narration. Empty when nothing was understood. */
  changes: string[]
  reply: string
  needsInput: boolean
  /** URL to visibly open, when we have enough to act. */
  navigateUrl?: string
  ledger: LedgerEntry[]
}

const COLOURS: Record<string, string> = {
  black: 'black', kala: 'black', kaala: 'black', white: 'white', safed: 'white',
  blue: 'blue', neela: 'blue', red: 'red', laal: 'red', green: 'green', hara: 'green',
  grey: 'grey', gray: 'grey', silver: 'silver', gold: 'gold', golden: 'gold',
  brown: 'brown', pink: 'pink', yellow: 'yellow', peela: 'yellow',
}
const MATERIALS = ['metal', 'leather', 'steel', 'stainless steel', 'plastic', 'wooden', 'wood', 'silicone', 'fabric', 'cotton', 'rubber', 'glass', 'ceramic']
const KNOWN_BRANDS = ['titan', 'fastrack', 'noise', 'boat', 'samsung', 'apple', 'sony', 'lg', 'nike', 'adidas', 'puma', 'reebok', 'casio', 'fossil', 'mi', 'realme', 'oneplus', 'hp', 'dell', 'lenovo', 'asus', 'philips', 'bajaj', 'prestige', 'wildcraft', 'american tourister']
const PRODUCTS = ['ghadi', 'watch', 'smartwatch', 'shoes', 'joote', 'phone', 'mobile', 'laptop', 'headphones', 'earbuds', 'tv', 'fridge', 'kurta', 'saree', 'shirt', 'jeans', 'bag', 'chair', 'sofa', 'mixer', 'camera', 'tablet', 'speaker', 'helmet', 'cycle', 'dumbbell']

/** Category ke bol — chip alag banta hai, product query se alag. */
const CATEGORIES: Record<string, string> = {
  kapde: 'kapde', kapda: 'kapde', clothes: 'kapde', clothing: 'kapde',
  footwear: 'footwear', electronics: 'electronics', electronic: 'electronics',
  grocery: 'grocery', kirana: 'grocery', furniture: 'furniture',
  kitchen: 'kitchen', rasoi: 'kitchen', beauty: 'beauty',
  toys: 'toys', khilone: 'toys', sports: 'sports', khel: 'sports',
  jewellery: 'jewellery', zevar: 'jewellery', books: 'books', kitaab: 'books',
}

/** Size ke bol: "size 9", "UK 9", "9 number ke joote", "XL size",
 *  "medium size", "43 inch tv". Budget/daam wala ank size nahi banta —
 *  size shabd ya number-joote wala dhaancha zaroori hai. */
export function parseShoppingSize(q: string): string | undefined {
  const labelled = /\bsize\s*(uk|us|eu)?\s*(\d{1,2}(?:\.5)?|xs|s|m|l|xl|xxl|xxxl|small|medium|large)\b/.exec(q)
  if (labelled) {
    const value = labelled[2].toUpperCase()
    return labelled[1] ? `${labelled[1].toUpperCase()} ${value}` : value
  }
  const before = /\b(xs|xl|xxl|xxxl|small|medium|large)\s+size\b/.exec(q)
  if (before) return before[1].toUpperCase()
  const shoeNumber = /\b(\d{1,2})\s*(?:number|no\.?)\s*(?:ke|wala|wali)?\s*(?:joote|shoes|chappal|sandal)\b/.exec(q)
  if (shoeNumber) return shoeNumber[1]
  const ukUs = /\b(uk|us|eu)\s*(\d{1,2}(?:\.5)?)\b/.exec(q)
  if (ukUs) return `${ukUs[1].toUpperCase()} ${ukUs[2]}`
  const inch = /\b(\d{2,3})\s*(?:inch|inches)\b/.exec(q)
  if (inch) return `${inch[1]} inch`
  return undefined
}

export function isShoppingRefinementTurn(text: string): boolean {
  const q = clean(text).toLowerCase()
  if (/\b(mat|nahi kholo|dont|don't|checkout|pay|buy kar)\b/.test(q)) return false
  if (/(flipkart|amazon)\s+(pe|par|per)\s+(le chalo|le jao|chalao|jao)/.test(q)) return true
  if (/\b(dilwao|dilwa do|dilao)\b/.test(q)) return true
  if (/\bke andar\b/.test(q) && PRODUCTS.some((p) => new RegExp(`\\b${p}\\b`).test(q))) return true
  if (/^(undo|last filter hatao|pichla filter hatao|filter hatao)$/.test(q)) return true
  return false
}

function parseBudget(q: string): number | undefined {
  // Decimal amount bhi chalega: "1.5 lakh" = 150000, "2.5 hazar" = 2500.
  // Pehle sirf dot ke baad wala ank pakda jata tha (1.5 lakh -> 5 lakh).
  const amount = (raw: string, scaleWord?: string) => Math.round(
    Number(raw.replaceAll(',', ''))
    * (scaleWord === 'lakh' ? 100000 : scaleWord ? 1000 : 1))
  // Correction: "budget 2000 nahi, 3000 kar do" — nahi ke BAAD wala amount jeet-ta hai.
  const correction = /(?:budget\s*)?\d[\d,]*(?:\.\d+)?\s*(?:hazar|thousand|k|lakh)?\s+(?:nahi|nahin)[,.]?\s*(?:budget\s*)?(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(hazar|thousand|k|lakh)?\b/.exec(q)
  if (correction) return amount(correction[1], correction[2])
  const badlo = /budget\s+(?:badal ke|badlo|kar do|rakho|karna hai)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)\s*(hazar|thousand|k|lakh)?\b/.exec(q)
  if (badlo) return amount(badlo[1], badlo[2])
  const scaled = /(\d[\d,]*(?:\.\d+)?)\s*(hazar|thousand|k|lakh)\b/.exec(q)
  if (scaled) return amount(scaled[1], scaled[2])
  const plain = /(?:under|below|budget|ke andar|tak)\s*(?:rs\.?|inr|₹)?\s*(\d[\d,]*(?:\.\d+)?)/.exec(q)
    || /(\d[\d,]*(?:\.\d+)?)\s*(?:ke andar|tak|rupees|rs)\b/.exec(q)
  return plain ? amount(plain[1]) : undefined
}

export function refinementChips(state: ShoppingRefinement): Array<{ key: string; label: string; value: string }> {
  const chips: Array<{ key: string; label: string; value: string }> = []
  if (state.site) chips.push({ key: 'site', label: 'Site', value: state.site === 'flipkart' ? 'Flipkart' : 'Amazon' })
  if (state.query) chips.push({ key: 'query', label: 'Product', value: state.query })
  if (state.category && state.category !== state.query) chips.push({ key: 'category', label: 'Category', value: state.category })
  if (state.budget) chips.push({ key: 'budget', label: 'Budget', value: `₹${state.budget.toLocaleString('en-IN')} ke andar` })
  if (state.brand) chips.push({ key: 'brand', label: 'Brand', value: state.brand })
  if (state.colour) chips.push({ key: 'colour', label: 'Colour', value: state.colour })
  if (state.material) chips.push({ key: 'material', label: 'Material', value: state.material })
  if (state.size) chips.push({ key: 'size', label: 'Size', value: state.size })
  if (state.useCase) chips.push({ key: 'use_case', label: 'Use', value: state.useCase })
  return chips
}

export function refinementSearchUrl(state: ShoppingRefinement): string | null {
  if (!state.site) return null
  if (!state.query) return state.site === 'flipkart' ? 'https://www.flipkart.com/' : 'https://www.amazon.in/'
  const terms = [state.brand, state.colour, state.material, state.size, state.useCase, state.category !== state.query ? state.category : undefined, state.query,
    state.budget ? `under ${state.budget}` : undefined].filter(Boolean).join(' ')
  const base = state.site === 'flipkart' ? 'https://www.flipkart.com/search?q=' : 'https://www.amazon.in/s?k='
  return base + encodeURIComponent(terms)
}

const snapshot = (s: ShoppingRefinement): Omit<ShoppingRefinement, 'history'> =>
  ({ site: s.site, query: s.query, category: s.category, budget: s.budget, brand: s.brand, colour: s.colour, material: s.material, size: s.size, useCase: s.useCase })

export function advanceShoppingRefinement(previous: ShoppingRefinement, rawText: string): RefinementTurnResult {
  const text = clean(rawText)
  const q = text.toLowerCase()
  const ledger: LedgerEntry[] = [ledgerEntry('heard', 'shopping', `Aapne kaha: "${text}"`)]
  const changes: string[] = []
  let state: ShoppingRefinement = { ...previous, history: [...previous.history] }

  if (/^(undo|last filter hatao|pichla filter hatao|filter hatao|wapas karo)$/.test(q)) {
    const last = state.history.pop()
    if (!last) {
      ledger.push(ledgerEntry('failed', 'shopping', 'Undo karne ke liye pichla step nahi mila.'))
      return { state, changes, reply: 'Undo karne ke liye kuch hai hi nahi abhi. Kuch naya bolo, wahi se shuru karte hain.', needsInput: true, ledger }
    }
    state = { ...last, history: state.history }
    changes.push('pichla filter hata diya')
    ledger.push(ledgerEntry('doing', 'shopping', 'Pichla filter hata rahi hoon…'))
    const url = refinementSearchUrl(state) || undefined
    return { state, changes, navigateUrl: url, needsInput: !url,
      reply: url ? 'Okay, pichla filter hata diya. Search dobara khol rahi hoon, screen par dekh lo.' : 'Okay, pichla filter hata diya. Ab batao aage kya dekhna hai?', ledger }
  }

  const remove = /^(site|product|category|budget|brand|colour|color|material|size|use_case|use) hatao$/.exec(q)
  if (remove) {
    const key = ({ site: 'site', product: 'query', category: 'category', budget: 'budget', brand: 'brand', colour: 'colour', color: 'colour', material: 'material', size: 'size', use_case: 'useCase', use: 'useCase' } as const)[remove[1] as 'site']
    if (state[key] === undefined) {
      ledger.push(ledgerEntry('failed', 'shopping', `${remove[1]} wala filter laga hi nahi tha.`))
      return { state: previous, changes, needsInput: true, ledger, reply: `${remove[1]} wala filter to laga hi nahi hai. Kuch aur badalna hai to bolo.` }
    }
    state.history = [...previous.history, snapshot(state)].slice(-10)
    state[key] = undefined
    changes.push(`${remove[1]} filter hata diya`)
    ledger.push(ledgerEntry('doing', 'shopping', `Okay, ${remove[1]} filter hata rahi hoon…`))
    const url = refinementSearchUrl(state) || undefined
    return { state, changes, navigateUrl: url, needsInput: !url, ledger,
      reply: url ? `Okay, ${remove[1]} filter hata diya. Search dobara khol rahi hoon, screen par dekh lo.` : `Okay, ${remove[1]} filter hata diya. Ab batao aage kya karna hai?` }
  }

  const before = snapshot(state)
  // Correction: "amazon nahi, flipkart" — mana kiya gaya naam kabhi nahi jeet-ta,
  // aakhri bina-mana wala naam jeet-ta hai (site/brand/material/product sab par).
  const lastChosen = (words: string[]): string | undefined => {
    let chosen: string | undefined
    let chosenAt = -1
    for (const word of words) {
      for (const hit of q.matchAll(new RegExp(`\\b${word}\\b`, 'g'))) {
        const after = q.slice((hit.index ?? 0) + word.length)
        if (/^\s+(nahi|nahin|mat)\b/.test(after)) continue
        if ((hit.index ?? 0) >= chosenAt) { chosen = word; chosenAt = hit.index ?? 0 }
      }
    }
    return chosen
  }
  const chosenSite = lastChosen(['flipkart', 'amazon'])
  if (chosenSite) state.site = chosenSite as 'amazon' | 'flipkart'

  const budget = parseBudget(q)
  if (budget && budget > 0) state.budget = budget

  const brandMatch = lastChosen(KNOWN_BRANDS)
    || /([a-z][a-z0-9 ]{1,20}?)\s+brand\s+(?:ki|ka|ke|wala|wali)/.exec(q)?.[1]?.trim()
  if (brandMatch) state.brand = brandMatch === 'boat' ? 'boAt' : brandMatch.charAt(0).toUpperCase() + brandMatch.slice(1)

  // Colour bhi aakhri bina-mana zikr se jeet-ta hai ("white aur black"
  // me black), shabd-kosh ke kram se nahi. "black nahi, white" me white.
  const chosenColour = lastChosen(Object.keys(COLOURS))
  if (chosenColour) state.colour = COLOURS[chosenColour]

  const material = lastChosen(MATERIALS)
  if (material) state.material = material

  const product = lastChosen(PRODUCTS)
  if (product && product !== state.query) state.query = product === 'ghadi' ? 'watch' : product === 'joote' ? 'shoes' : product

  const categoryWord = lastChosen(Object.keys(CATEGORIES))
  if (categoryWord) state.category = CATEGORIES[categoryWord]

  const size = parseShoppingSize(q)
  if (size) state.size = size

  const describe = (s: ShoppingRefinement) => refinementChips(s).map((c) => `${c.label}: ${c.value}`).join(', ')
  if (state.site !== before.site) changes.push(`${state.site === 'flipkart' ? 'Flipkart' : 'Amazon'} khol rahi hoon`)
  if (state.query !== before.query) changes.push(`${state.query} search kar rahi hoon`)
  if (state.budget !== before.budget) changes.push(`budget ₹${state.budget!.toLocaleString('en-IN')} ke andar laga rahi hoon`)
  if (state.brand !== before.brand) changes.push(`${state.brand} brand laga rahi hoon`)
  if (state.colour !== before.colour) changes.push(`${state.colour} colour laga rahi hoon`)
  if (state.material !== before.material) changes.push(`${state.material} material laga rahi hoon`)
  if (state.category !== before.category) changes.push(`${state.category} category laga rahi hoon`)
  if (state.size !== before.size) changes.push(`size ${state.size} laga rahi hoon`)

  if (!changes.length) {
    ledger.push(ledgerEntry('needs_input', 'shopping', 'Ye baat shopping search me kaise lagau, samajh nahi aaya.'))
    return { state: previous, changes, needsInput: true, ledger,
      reply: `Ye wala point search me kaise lagau, samajh nahi aaya. Abhi tak ye laga hai — ${describe(previous) || 'kuch nahi'}. Brand, colour, material, size, category ya budget bolo, main laga dungi.` }
  }

  state.history = [...previous.history, before].slice(-10)
  ledger.push(ledgerEntry('understood', 'shopping', `Samajh gayi — ${describe(state)}.`))
  ledger.push(ledgerEntry('doing', 'shopping', `Okay, ${changes.join(', ')}…`))

  if (!state.site) {
    ledger.push(ledgerEntry('needs_input', 'shopping', 'Kaunsi site par search karun, poochh rahi hoon.'))
    return { state, changes, needsInput: true, ledger,
      reply: `Okay, note kar liya — ${describe(state)}. Ab ye batao, Flipkart par dekhein ya Amazon par?` }
  }
  if (!state.query) {
    return { state, changes, needsInput: true, navigateUrl: refinementSearchUrl(state)!, ledger,
      reply: `Okay, ${state.site === 'flipkart' ? 'Flipkart' : 'Amazon'} khol rahi hoon. Wahan kya dhoondhna hai, bolo — jaise "10,000 ke andar ghadi dilwao".` }
  }
  return { state, changes, needsInput: false, navigateUrl: refinementSearchUrl(state)!, ledger,
    reply: `Okay, ${changes.join(', ')}. Search screen par khol rahi hoon. Ek baat saaf bol doon — ye sab search words me lagaya hai, site ka apna filter main abhi verify nahi kar paya, isliye results dekh ke batao sahi lag rahe hain ya kuch aur badalna hai.` }
}

/** Narration after the browser outcome is actually observed — never before. */
export function refinementVerifiedReply(state: ShoppingRefinement, ok: boolean): string {
  if (!ok) return 'Search page khulna confirm nahi ho paya, isliye "ho gaya" nahi bolungi. Screen dekh lo, phir bolo dobara try karun ya kuch badalna hai?'
  const chips = refinementChips(state).map((c) => c.value).join(' · ')
  return `Ho gaya, search khul gaya — ${chips}. Ab brand, colour, material, size, category ya budget aur bol sakte hain, main yahi search aur refine kar dungi. "Yeh nahi, doosra dikhao" ya "undo" bhi chalega.`
}

/* ------------------------------------------------------------------ */
/* Hospital / doctor booking skill (Phase 2)                           */
/*                                                                     */
/* Specialty guidance ONLY — kabhi diagnosis nahi, kabhi dawa nahi.    */
/* Options user ki screen par khulte hain (Google Maps search),        */
/* Vaani koi doctor/rating/fee/slot invent nahi karta. Booking       */
/* provider connect nahi hai, isliye stub sach bolta hai.              */
/* ------------------------------------------------------------------ */

export const HEALTH_DISCLAIMER =
  'Ek baat pehle saaf bol doon — main diagnosis nahi kar sakti aur dawa bhi suggest nahi karungi. Doctor check karke hi sahi batayega. Main sirf sahi type ke doctor tak pahunchne aur appointment ki taiyaari me madad kar rahi hoon.'

export const EMERGENCY_REPLY =
  'Ruko, ye serious lag raha hai — isme appointment ka wait bilkul mat karo. Abhi turant 112 ya 108 par call karo, ya sabse paas wale hospital ke emergency me jao. Akele drive mat karna, kisi ko saath le lo ya ambulance bula lo. Main doctor nahi hoon, isliye ye wala kaam main yahi rok rahi hoon — pehle turant madad lo.'

/**
 * Emergency detector — backend/brain wale detector jitna chauda.
 * Pehle ye tang tha: daura, saanp kaatna, zeher, aag, accident,
 * gale me atakna, girna+chot jaise sample miss ho jate the aur
 * baat aam shopping/health flow me chali jati thi. False positive
 * se bachav: aam shabd akele nahi — "gir gaya" ke saath chot/
 * khoon/dard/hospital jaisa sanket chahiye, cheez girna (phone
 * gir gaya) emergency nahi, "koi emergency nahi" par rukta hai
 * jab tak asal lakshan na ho.
 */
const RED_FLAGS: Array<{ label: string; pattern: RegExp }> = [
  { label: 'seene me dard', pattern: /\b(seene|seena|chest|chhati|chhaati)\s+(me|mein)?\s*(dard|pain|bhari|bharipan|jalan|jakdan)\b|\bheart attack\b|\bdil ka daura\b|सीने में दर्द|छाती में दर्द/i },
  { label: 'saans lene me dikkat', pattern: /\b(saans|sans)\s+(lene me|nahi aa|nahin aa|nhi aa|ruk|band|atak|phool|phul)|\bsaans ki dikkat\b|\bbreathing (problem|difficulty)\b|\bcan'?t breathe\b|सांस नहीं|सांस रुक/i },
  { label: 'behoshi', pattern: /\b(behosh|behoshi|unconscious|faint ho gaya|faint ho gayi|hosh nahi aa raha|hosh me nahi)\b|बेहोश/i },
  { label: 'zyada khoon behna', pattern: /\b(zyada khoon|bahut khoon|khoon beh raha|khoon beh rahi|khoon ruk nahi|khoon nikal raha|bleeding)\b|खून बह/i },
  { label: 'stroke ke signs', pattern: /\b(muh tedha|munh tedha|mooh tedha|haath pair kamzor|ek side kamzor|lakwa|stroke|bolne me dikkat ho gayi|bol nahi pa raha|bol nahi pa rahi|zuban ladkhada)\b|मुंह टेढ़ा/i },
  { label: 'tez bukhar ke saath confusion', pattern: /\b(tez bukhar|bahut tez bukhar)\b.*\b(confusion|behosh|hosh nahi|gardan akad|ulti ruk nahi)\b|\b(confusion|gardan akad)\b.*\b(tez bukhar)\b/i },
  { label: 'khud ko nuksan ki baat', pattern: /\b(khud ko (maar|nuksan|khatm)|suicide|aatmahatya|jaan dene|marna chahta|marna chahti|khudkushi)\b|आत्महत्या/i },
  { label: 'daura padna', pattern: /\b(daura (pad|pada|aaya|aa gaya|aa raha)|mirgi (ka daura|aa|pad)|seizure|fits aa)\b|दौरा पड़/i },
  { label: 'saanp kaatna', pattern: /\b(saap|saanp|naag)\s+(ne\s+)?(kaat|kata|das)|\bsnake ?bite\b|सांप ने काट/i },
  { label: 'zeher', pattern: /\b(zeher|zahar|poison)\b.*\b(kha|pi|liya|li|gaya|gayi)\b|\b(zeher|zahar) kha liya\b|ज़हर खा/i },
  { label: 'aag ya jalna', pattern: /\b(aag lag|jal gaya|jal gayi|jalne ki chot|burn ho gaya)\b|आग लग|जल गया/i },
  { label: 'accident', pattern: /\b(accident ho|takkar ho|accident me chot|gaadi takra)\b|एक्सीडेंट|दुर्घटना/i },
  { label: 'gale me kuch atakna', pattern: /\b(sikka|coin|button|battery|goli)\s+nigal|\bgale me (kuch )?atak gaya\b|\bchoking\b/i },
  { label: 'ambulance ki zaroorat', pattern: /\bambulance\b.*\b(bulao|chahiye|bhejo|turant|jaldi)\b|\b(bulao|chahiye)\b.*\bambulance\b|एम्बुलेंस बुलाओ/i },
  { label: 'madad ki pukar', pattern: /\bbachao\b|बचाओ/i },
]

const OBJECT_FALL = /\b(phone|mobile|screen|glass|sheesha|botal|ghadi|laptop|charger|remote)\b[^.!?]{0,30}\b(gir|toot|phoot)|\b(gir|toot) (gaya|gayi)\b[^.!?]{0,30}\b(phone|mobile|screen|glass|sheesha|botal|ghadi|laptop)\b/i
const FALL_WITH_INJURY = /\b(gir gaya|gir gayi|gir gaye|phisl gaya|phisl gayi)\b[^.!?]{0,60}\b(chot|khoon|dard|haddi|hospital|behosh|uth nahi|chal nahi)\b|\b(chot|khoon|haddi toot)\b[^.!?]{0,60}\b(gir gaya|gir gayi|gir gaye)\b|गिर गया.*(चोट|खून)/i
const EMERGENCY_WORD = /\bemergency\b|इमरजेंसी|आपातकाल/i
const EMERGENCY_NEGATED = /\b(koi emergency nahi|emergency nahi hai|emergency nahin|not an emergency)\b|इमरजेंसी नहीं/i

export function detectEmergency(text: string): string | null {
  const q = clean(text).toLowerCase()
  // Asal lakshan pehle — "koi emergency nahi, bas seene me dard hai"
  // par bhi emergency hi jeetegi.
  const flag = RED_FLAGS.find((item) => item.pattern.test(q))
  if (flag) return flag.label
  if (FALL_WITH_INJURY.test(q) && !OBJECT_FALL.test(q)) return 'girne se chot'
  if (EMERGENCY_WORD.test(q) && !EMERGENCY_NEGATED.test(q)) return 'emergency'
  return null
}

interface Specialty { label: string; search: string; explicit: RegExp; problem: RegExp }

const SPECIALTIES: Specialty[] = [
  { label: 'Bachcho ke doctor (pediatrician)', search: 'pediatrician',
    explicit: /\b(pediatrician|paediatrician|bachcho ke doctor|baccho ke doctor)\b/,
    problem: /\b(bachche|bacche|bachcha|baccha|baby|beta|beti)\b.*\b(bukhar|dard|bimar|khansi|sardi|ulti|dast|dikkat)\b|\b(bukhar|bimar)\b.*\b(bachche|bacche|baby)\b/ },
  { label: 'Daant ke doctor (dentist)', search: 'dentist',
    explicit: /\b(dentist|dental|daant ke doctor)\b/,
    problem: /\b(daant|dant|masood|tooth|teeth)\b/ },
  { label: 'Aankh ke doctor (eye specialist)', search: 'eye specialist',
    explicit: /\b(eye specialist|ophthalmologist|aankh ke doctor)\b/,
    problem: /\b(aankh|aankhon|nazar|eye)\b.*\b(dard|dikkat|dhundla|laal|jalan|kamzor)\b|\b(dhundla dikh|nazar kamzor)\b/ },
  { label: 'Kaan-naak-gale ke doctor (ENT)', search: 'ENT specialist',
    explicit: /\b(ent specialist|ent doctor|kaan ke doctor)\b/,
    problem: /\b(kaan|naak|gala|gale)\b.*\b(dard|dikkat|band|sunai nahi)\b/ },
  { label: 'Haddi-jod ke doctor (orthopedic)', search: 'orthopedic doctor',
    explicit: /\b(orthopedic|orthopaedic|haddi ke doctor)\b/,
    problem: /\b(haddi|jod|ghutna|ghutne|kamar|kandha|fracture|moch)\b.*\b(dard|dikkat|toot|soojan)\b|\b(kamar dard|jod dard|ghutne ka dard)\b/ },
  { label: 'Skin ke doctor (dermatologist)', search: 'dermatologist',
    explicit: /\b(dermatologist|skin specialist|skin ke doctor)\b/,
    problem: /\b(skin|tvacha|khujli|daane|acne|pimples|baal jhad|rash|allergy)\b/ },
  { label: 'Mahilaon ke doctor (gynecologist)', search: 'gynecologist',
    explicit: /\b(gynecologist|gynaecologist|mahila doctor|ladies doctor)\b/,
    problem: /\b(pregnancy|pregnant|period|mahawari)\b.*\b(dikkat|dard|checkup|check-up)\b/ },
  { label: 'Dil ke doctor (cardiologist)', search: 'cardiologist',
    explicit: /\b(cardiologist|dil ke doctor|heart specialist)\b/,
    problem: /\b(dil ki dhadkan|dhadkan tez|palpitation|bp high|blood pressure)\b/ },
  { label: 'Pet ke doctor (gastroenterologist)', search: 'gastroenterologist',
    explicit: /\b(gastroenterologist|pet ke doctor)\b/,
    problem: /\b(pet|acidity|gas|ulti|dast|kabz|pet me jalan)\b.*\b(dard|dikkat|jalan|hai|ho raha|ho rahi)\b|\b(pet dard|acidity hai|gas ban rahi)\b/ },
  { label: 'Mansik sehat ke doctor (psychiatrist)', search: 'psychiatrist',
    explicit: /\b(psychiatrist|psychologist|mansik sehat)\b/,
    problem: /\b(depression|anxiety|ghabrahat|neend nahi aati|bahut tension)\b/ },
  { label: 'General physician', search: 'general physician',
    explicit: /\b(general physician|general doctor|physician)\b/,
    problem: /\b(bukhar|sardi|khansi|sir dard|thakan|kamzori|tabiyat|bimar|flu|viral)\b/ },
]

export function detectSpecialty(text: string): { label: string; search: string; explicit: boolean } | undefined {
  const q = clean(text).toLowerCase()
  const explicit = SPECIALTIES.find((s) => s.explicit.test(q))
  if (explicit) return { label: explicit.label, search: explicit.search, explicit: true }
  const inferred = SPECIALTIES.find((s) => s.problem.test(q))
  return inferred ? { label: inferred.label, search: inferred.search, explicit: false } : undefined
}

export function isHealthIntent(text: string): boolean {
  const q = clean(text).toLowerCase()
  if (detectEmergency(text)) return true
  if (/\b(doctor|hospital|appointment|clinic|dentist|specialist)\b/.test(q)
    && !/\b(mat|nahi chahiye|nahin chahiye|dont|don't)\b.*\b(doctor|hospital|appointment)\b/.test(q)
    && !/\b(doctor|hospital|appointment)\s+(nahi|nahin)\s+chahiye\b/.test(q)) return true
  if (/\b(dikkat|dard|bukhar|bimar|tabiyat kharab)\b/.test(q)
    && /\b(dikhana|dikhao|suggest|nearby|paas|doctor|hospital|ho rahi|ho raha|hai)\b/.test(q)) return true
  return false
}

export type HealthStage =
  | 'collect_problem' | 'confirm_specialty' | 'collect_area' | 'options_shown'
  | 'collect_choice' | 'collect_datetime' | 'collect_patient_name' | 'collect_phone'
  | 'summary' | 'awaiting_booking_confirmation' | 'done'

export interface HealthSkillState {
  stage: HealthStage
  problem?: string
  specialty?: string
  specialtySearch?: string
  specialtyConfirmed?: boolean
  area?: string
  preferredTime?: string
  budget?: number
  preference?: string
  choice?: string
  patientName?: string
  phone?: string
  emergency?: boolean
  history: Array<Omit<HealthSkillState, 'history'>>
}

export const emptyHealthSkill = (): HealthSkillState => ({ stage: 'collect_problem', history: [] })

export interface HealthTurnResult {
  state: HealthSkillState
  reply: string
  needsInput: boolean
  /** Public search to visibly open so options/ratings/distance are on screen. */
  navigateUrl?: string
  /** Set only after the user explicitly confirmed booking in the prior turn. */
  bookingConfirmed?: boolean
  /**
   * Summary par pehla "book kar do" mila: ab backend request +
   * confirm-intent summary laana hai. Book is turn par bilkul nahi
   * hoga — summary dekh kar dusra explicit confirm aayega, tabhi
   * bookingConfirmed milega.
   */
  prepareBooking?: boolean
  ledger: LedgerEntry[]
}

/** Asli booking backend integrations flow se hoti hai (services/integrationsFlow.ts). */
export interface HealthBookingProvider {
  id: string
  connected: boolean
  book(summary: string): Promise<{ booked: boolean; message: string }>
}

/** Honest stub: backend se jud na paye to yahi sach bolta hai — kuch "booked" nahi hota. */
export const stubHealthBookingProvider: HealthBookingProvider = {
  id: 'not-connected',
  connected: false,
  async book() {
    return { booked: false, message: 'Abhi koi hospital booking account ya API connect nahi hai, isliye appointment book NAHI hui hai — main jhootha token number nahi dungi. Screen par dikhe doctor/hospital ke number par call karke ya unki site se book kar lo. Summary yahi rakha hai, taaki call par saari details ready rahein.' }
  },
}

const healthSnapshot = (s: HealthSkillState): Omit<HealthSkillState, 'history'> => ({ ...s, history: undefined } as Omit<HealthSkillState, 'history'>)

function extractProblem(text: string): string | undefined {
  let raw = clean(text)
  const commaAt = raw.indexOf(',')
  if (commaAt > 0 && /\b(doctor|hospital|dentist|specialist|physician|dikhana|nearby|me hoon|mein hoon)\b/i.test(raw.slice(commaAt))) {
    raw = raw.slice(0, commaAt)
  }
  let p = raw
    .replace(/^(mujhe|mere|meri|mujhko)\s+/i, '')
    .replace(/\b(nearby|paas me|paas mein)\b.*$/i, '')
    .replace(/\b(koi\s+)?(acha|accha|achha|best|good)?\s*(doctor|hospital)\s+(suggest karo|suggest|dikhao|batao|chahiye|dhoondho|dhundho).*$/i, '')
    .replace(/\b(doctor|hospital)\s+(ko\s+)?(dikhana hai|dikhana|dikhao).*$/i, '')
    .replace(/\b(appointment|schedule)\b.*$/i, '')
    .replace(/[,،]+\s*$/, '')
    .trim()
  if (/^(doctor|hospital|appointment|acha doctor|koi doctor)$/i.test(p) || p.length < 3) return undefined
  return p.slice(0, 90)
}

function titleCaseArea(area: string): string {
  return area.split(' ').map((w) => w ? w.charAt(0).toUpperCase() + w.slice(1) : w).join(' ')
}

function extractArea(text: string): string | undefined {
  const q = clean(text).toLowerCase()
  const patterns = [
    /\b(?:main|mein|hum)\s+([a-z][a-z ]{1,30}?)\s+(?:me|mein)\s+(?:hoon|hun|rehta|rehti|rahta|rahti)\b/,
    /\b([a-z][a-z ]{1,30}?)\s+(?:me|mein)\s+(?:ek\s+|koi\s+)?(?:nearby|paas|general physician|general doctor|doctor|hospital|dentist|specialist|physician|clinic|acha|accha)\b/,
    /\b(?:near|nearby|area|city|sheher)\s+(?:hai\s+)?([a-z][a-z ]{1,30})/,
  ]
  for (const pattern of patterns) {
    const match = pattern.exec(q)?.[1]?.replace(/\b(doctor|hospital|nearby|paas|suggest|karo|hai)\b.*$/, '').trim()
    if (match && match.length > 2
      && !/\b(dard|dikkat|bukhar|bimar|doctor|hospital|acha|accha|achha|best|koi|ek)\b/.test(match)) return titleCaseArea(match)
  }
  return undefined
}

function areaFromAnswer(text: string): string | undefined {
  const q = clean(text).toLowerCase()
    .replace(/^(mera area hai|mera area|area hai|area|city hai|city|main|mein)\s+/, '')
    .replace(/\s+(me|mein)\s+(hoon|hun|rehta hoon|rehti hoon|rehta|rehti)$/, '')
    .replace(/\s+(me|mein)$/, '')
    .trim()
  if (!q || /^(nearby.*|paas.*|yahi.*|yahin.*|location use kar lo|location le lo)$/.test(q)) return undefined
  return titleCaseArea(q.slice(0, 60))
}

function extractTimePref(text: string): string | undefined {
  const q = clean(text).toLowerCase()
  const day = /\b(aaj|kal|parso)\b/.exec(q)?.[1]
  const part = /\b(subah|dopahar|shaam|raat)\b/.exec(q)?.[1]
  const clock = /\b(\d{1,2}(?::\d{2})?\s*(?:baje|am|pm))\b/.exec(q)?.[1]
  const pieces = [day, part, clock].filter(Boolean)
  return pieces.length ? pieces.join(' ') : undefined
}

function extractPreference(text: string): string | undefined {
  const q = clean(text).toLowerCase()
  if (/\b(mahila doctor|female doctor|lady doctor)\b/.test(q)) return 'mahila doctor'
  if (/\b(male doctor|purush doctor)\b/.test(q)) return 'male doctor'
  if (/\b(hindi bolne wala|hindi speaking)\b/.test(q)) return 'Hindi bolne wala doctor'
  if (/\b(senior doctor|experienced doctor|tajurbe wala)\b/.test(q)) return 'experienced doctor'
  return undefined
}

export function healthChips(state: HealthSkillState): Array<{ key: string; label: string; value: string }> {
  const chips: Array<{ key: string; label: string; value: string }> = []
  if (state.problem) chips.push({ key: 'dikkat', label: 'Dikkat', value: state.problem })
  if (state.specialty) chips.push({ key: 'specialty', label: 'Specialty', value: state.specialty })
  if (state.area) chips.push({ key: 'area', label: 'Area', value: state.area })
  if (state.preferredTime) chips.push({ key: 'time', label: 'Time', value: state.preferredTime })
  if (state.budget) chips.push({ key: 'budget', label: 'Fee budget', value: `₹${state.budget.toLocaleString('en-IN')} tak` })
  if (state.preference) chips.push({ key: 'preference', label: 'Preference', value: state.preference })
  if (state.choice) chips.push({ key: 'doctor', label: 'Pasand', value: state.choice })
  return chips
}

export function healthSearchUrl(state: HealthSkillState): string | null {
  if (!state.specialtySearch || !state.area) return null
  const female = state.preference === 'mahila doctor' ? 'female ' : ''
  const query = `${female}${state.specialtySearch} near ${state.area}`
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`
}

const maskPhone = (phone?: string) => phone ? `••••${phone.slice(-4)}` : 'nahi diya'

export function buildHealthSummary(state: HealthSkillState): string {
  return [
    `Dikkat: ${state.problem || '—'}`,
    `Doctor type: ${state.specialty || '—'}`,
    `Area: ${state.area || '—'}`,
    `Pasand: ${state.choice || '—'}`,
    `Date/time pasand: ${state.preferredTime || 'Jo pehle mile'}`,
    state.budget ? `Fee budget: ₹${state.budget.toLocaleString('en-IN')} tak` : undefined,
    state.preference ? `Preference: ${state.preference}` : undefined,
    `Patient ka naam: ${state.patientName || '—'}`,
    `Phone: ${maskPhone(state.phone)}`,
    'Note: asli slot doctor/hospital hi confirm karega, main slot ka vaada nahi kar sakti.',
  ].filter(Boolean).join('\n')
}

const summaryReply = (state: HealthSkillState) =>
  `Appointment ki summary taiyaar hai, ek baar dekh lo:\n\n${buildHealthSummary(state)}\n\nKuch badalna hai to bolo, jaise "time badlo kal shaam". Book karna hai to "book kar do" bolo — main bina aapke confirm kiye kabhi book nahi karungi.`

function promptForStage(state: HealthSkillState): string {
  switch (state.stage) {
    case 'collect_problem': return state.problem
      ? 'To kis type ke doctor ko dikhana hai? General physician se shuru karoon, ya koi khaas doctor dimag me hai?'
      : 'Batao dikkat kya ho rahi hai? Jaise daant me dard, bukhar, pet dard — jo hai wahi bolo.'
    case 'confirm_specialty': return `Lagta hai ${state.specialty} ko dikhana sahi rahega. Theek hai, ya koi aur type ke doctor chahiye?`
    case 'collect_area': return 'Ab ye batao — kis area ya city me doctor dhoondhun? Main abhi aapki location nahi le raha, bas area ka naam bolo, jaise "Rohini, Delhi".'
    case 'options_shown': return 'Options screen par hain. Rating aur distance dekh ke batao kaun sa pasand hai — naam ya number bolo. Appointment schedule karni hai?'
    case 'collect_choice': return 'Kaun se doctor ya hospital ki appointment karni hai? Screen par dikha naam ya number bolo, jaise "pehla wala".'
    case 'collect_datetime': return 'Appointment kab ki rakhni hai? Din aur time bolo, jaise "kal subah" — ya "jo pehle mile" bol do.'
    case 'collect_patient_name': return 'Patient ka naam kya likhun? Jisko dikhana hai, unka naam bolo.'
    case 'collect_phone': return 'Phone number denge to booking ke time hospital usi par confirm karega. Number bolo, ya "skip" bol do — bina number ke bhi summary bana dungi.'
    case 'summary': return summaryReply(state)
    case 'awaiting_booking_confirmation': return `Pakka book kar doon ${state.choice} ke liye, ${state.preferredTime || 'jo pehle mile'}? "Haan book kar do" bolo, tabhi aage badhungi.`
    default: return 'Aur kuch karna hai to bolo.'
  }
}

export function advanceHealthSkill(previous: HealthSkillState | null, rawText: string): HealthTurnResult {
  const text = clean(rawText)
  const q = text.toLowerCase()
  const ledger: LedgerEntry[] = [ledgerEntry('heard', 'health', `Aapne kaha: "${text}"`)]
  const done = (state: HealthSkillState, reply: string, needsInput: boolean, extra: Partial<HealthTurnResult> = {}): HealthTurnResult =>
    ({ state, reply, needsInput, ledger, ...extra })

  // Emergency sabse pehle — booking flow casual tareeke se aage nahi badhega.
  const emergency = detectEmergency(text)
  if (emergency) {
    ledger.push(ledgerEntry('understood', 'health', `Ye ${emergency} wali baat hai, ye emergency ho sakti hai.`))
    ledger.push(ledgerEntry('needs_input', 'health', 'Booking rok di hai — turant 112/108 ya paas ke hospital emergency me jaane ko kaha hai.'))
    return done({ stage: 'done', emergency: true, history: [] }, EMERGENCY_REPLY, false)
  }

  if (/^(cancel|band karo|rehne do|chhodo|stop|ruko|appointment nahi karni|nahi karni)$/.test(q)
    && previous?.stage !== 'options_shown') {
    ledger.push(ledgerEntry('failed', 'health', 'Doctor wala kaam aapke kehne par rok diya.'))
    return done({ stage: 'done', history: [] }, 'Theek hai, doctor wala kaam rok diya. Tabiyat ka dhyaan rakho, aur kuch chahiye ho to bolo.', false)
  }

  const isNew = !previous || previous.stage === 'done'
  let state: HealthSkillState = isNew ? emptyHealthSkill() : { ...previous, history: [...previous.history] }
  const remember = () => { if (!isNew) state.history = [...state.history, healthSnapshot(previous!)].slice(-10) }

  if (/^undo$/.test(q) && !isNew) {
    const last = state.history.pop()
    if (!last) {
      ledger.push(ledgerEntry('failed', 'health', 'Undo karne ke liye pichla step nahi mila.'))
      return done(state, 'Undo karne ke liye kuch hai hi nahi abhi. Jo badalna hai wo bolo.', true)
    }
    state = { ...last, history: state.history }
    ledger.push(ledgerEntry('doing', 'health', 'Pichla step wapas kar rahi hoon…'))
    const url = state.stage === 'options_shown' ? healthSearchUrl(state) || undefined : undefined
    return done(state, `Okay, pichla step wapas kar diya. ${promptForStage(state)}`, true, { navigateUrl: url })
  }

  const removeChip = /^(dikkat|problem|specialty|area|time|budget|preference|doctor) hatao$/.exec(q)
  if (removeChip && !isNew) {
    remember()
    const key = removeChip[1]
    if (key === 'dikkat' || key === 'problem') { state.problem = undefined; state.specialty = undefined; state.specialtySearch = undefined; state.specialtyConfirmed = false; state.stage = 'collect_problem' }
    else if (key === 'specialty') { state.specialty = undefined; state.specialtySearch = undefined; state.specialtyConfirmed = false; state.stage = 'collect_problem' }
    else if (key === 'area') { state.area = undefined; state.stage = 'collect_area' }
    else if (key === 'time') state.preferredTime = undefined
    else if (key === 'budget') state.budget = undefined
    else if (key === 'preference') state.preference = undefined
    else if (key === 'doctor') { state.choice = undefined; if (state.stage !== 'options_shown') state.stage = 'collect_choice' }
    ledger.push(ledgerEntry('doing', 'health', `Okay, ${key} wala point hata rahi hoon…`))
    return done(state, `Okay, ${key} hata diya. ${promptForStage(state)}`, true)
  }

  // Volunteered slots kahin bhi mil sakte hain — ek line me sab mile to sawal skip.
  const volunteeredArea = extractArea(text)
  const volunteeredTime = extractTimePref(text)
  const volunteeredBudget = parseBudget(q)
  const volunteeredPreference = extractPreference(text)
  const applyVolunteered = () => {
    if (volunteeredArea && !state.area) state.area = volunteeredArea
    if (volunteeredTime && !state.preferredTime) state.preferredTime = volunteeredTime
    if (volunteeredBudget && volunteeredBudget > 0) state.budget = volunteeredBudget
    if (volunteeredPreference) state.preference = volunteeredPreference
  }

  if (isNew) {
    state.problem = extractProblem(text)
    const specialty = detectSpecialty(text)
    if (specialty) {
      state.specialty = specialty.label
      state.specialtySearch = specialty.search
      state.specialtyConfirmed = specialty.explicit
    }
    applyVolunteered()
    ledger.push(ledgerEntry('understood', 'health',
      state.problem ? `Samajh gayi — dikkat hai: ${state.problem}.` : 'Samajh gayi — doctor dhoondhna hai.'))
  } else if (state.stage === 'awaiting_booking_confirmation') {
    if (!isNegatedConfirm(q)
      && /^(haan|han|yes|confirm|pakka|book kar do|haan book kar do|ok book kar do|pakka book kar do|haan pakka book kar do|yes book kar do)$/.test(stripUrgency(q))) {
      ledger.push(ledgerEntry('doing', 'health', 'Aapne confirm kar diya, ab booking ke liye aage badh rahi hoon…'))
      return done({ ...state, stage: 'done' }, '', false, { bookingConfirmed: true })
    }
    state = { ...state, stage: 'summary' }
    ledger.push(ledgerEntry('needs_input', 'health', 'Booking confirm nahi hui, summary waisa ka waisa rakha hai.'))
    return done(state, `Theek hai, abhi book nahi karta. ${summaryReply(state)}`, true)
  } else if (state.stage === 'summary') {
    const editTime = /^time badlo\s+(.+)$/i.exec(text)
    const editName = /^naam badlo\s+(.+)$/i.exec(text)
    if (!isNegatedConfirm(q)
      && /^(book kar do|book karo|appointment book kar do|haan book kar do|pakka book kar do|book)$/.test(stripUrgency(q))) {
      remember()
      state.stage = 'awaiting_booking_confirmation'
      ledger.push(ledgerEntry('doing', 'health', 'Backend par appointment request bana kar confirm summary la rahi hoon — abhi book nahi hua hai.'))
      return done(state, promptForStage(state), true, { prepareBooking: true })
    }
    if (editTime || editName) {
      remember()
      if (editTime) state.preferredTime = extractTimePref(editTime[1]) || editTime[1]
      if (editName) state.patientName = titleCaseArea(editName[1].trim())
      ledger.push(ledgerEntry('doing', 'health', 'Summary me badlaav kar rahi hoon…'))
      ledger.push(ledgerEntry('verified', 'health', 'Summary update ho gaya, naya wala dikha rahi hoon.'))
      return done(state, `Ho gaya, badal diya.\n\n${summaryReply(state)}`, true)
    }
    ledger.push(ledgerEntry('needs_input', 'health', 'Summary par aapka jawab chahiye.'))
    return done(state, summaryReply(state), true)
  } else if (state.stage === 'options_shown' || state.stage === 'collect_choice') {
    remember()
    if (/^(nahi|nahin)([,.]?\s*(sirf dekhna tha|bas dekhna tha|appointment nahi karni))?$/.test(q)
      || /^(appointment nahi|appointment nahi karni|sirf dekhna tha|bas dekhna tha|rehne do)$/.test(q)) {
      ledger.push(ledgerEntry('verified', 'health', 'Options dikha diye, appointment nahi karni — baat yahi khatm ki.'))
      return done({ ...state, stage: 'done' },
        'Theek hai, appointment nahi karte. Options screen par hain, aaram se dekh lo. Baad me book karna ho to bas bol dena. Tabiyat ka dhyaan rakho.', false)
    }
    // Budget/preference refinement: wahi search aur refine, screen par dobara.
    const refineBudget = volunteeredBudget && volunteeredBudget > 0 && state.budget !== volunteeredBudget
    const refinePreference = volunteeredPreference && state.preference !== volunteeredPreference
    const wantsAppointment = /\b(appointment|schedule|book)\b/.test(q) || /^(haan|han|yes|karni hai|kar do)$/.test(q)
    if ((refineBudget || refinePreference) && !wantsAppointment) {
      applyVolunteered()
      ledger.push(ledgerEntry('understood', 'health',
        `Samajh gayi — ${refineBudget ? `fee budget ₹${state.budget!.toLocaleString('en-IN')} tak` : ''}${refineBudget && refinePreference ? ', ' : ''}${refinePreference ? state.preference : ''}.`))
      ledger.push(ledgerEntry('doing', 'health', 'Search screen par dobara khol rahi hoon…'))
      return done(state, `Okay, ${refineBudget ? `fee budget ₹${state.budget!.toLocaleString('en-IN')} tak note kar liya. Ek baat saaf bol doon — Maps par fee ka filter main verify nahi kar paya, screen par jahan fee dikhe wahi dekh ke chunna. ` : ''}${refinePreference ? `${state.preference} wali pasand search me laga di hai. ` : ''}Options dobara khol rahi hoon, rating aur distance dekh ke batao kaun sa pasand hai.`,
        true, { navigateUrl: healthSearchUrl(state) || undefined })
    }
    if (volunteeredTime) state.preferredTime = volunteeredTime
    const optionNumber = /\b(pehla|pahla|first|1|dusra|doosra|second|2|teesra|third|3|chautha|4|paanchwa|5)\b/.exec(q)?.[1]
    const numberMap: Record<string, string> = { pehla: '1', pahla: '1', first: '1', '1': '1', dusra: '2', doosra: '2', second: '2', '2': '2', teesra: '3', third: '3', '3': '3', chautha: '4', '4': '4', paanchwa: '5', '5': '5' }
    const namedChoice = /\b(?:dr\.?|doctor)\s+([a-z][a-z ]{1,30}?)(?:\s+wala|\s+wali|\s+ke paas|\s+ki appointment|$)/i.exec(text)?.[1]
      || /([a-z][a-z ]{1,40}?)\s+(?:hospital|clinic)\b/i.exec(text)?.[0]
    if (namedChoice) state.choice = titleCaseArea(namedChoice.trim())
    else if (optionNumber && /\b(wala|wali|number|option|appointment|book|schedule)\b/.test(q)) state.choice = `Screen par dikha option ${numberMap[optionNumber]}`
    else if (!wantsAppointment && state.stage === 'collect_choice' && text.length > 2 && !/^(yeh nahi|ye nahi|doosra dikhao)$/.test(q)) {
      state.choice = titleCaseArea(text.replace(/\s+(wala|wali)$/i, '').trim())
    }
    if (!state.choice) {
      state.stage = 'collect_choice'
      ledger.push(ledgerEntry('needs_input', 'health', 'Kaun sa doctor/hospital pasand hai, poochh rahi hoon.'))
      return done(state, wantsAppointment
        ? 'Bilkul, appointment schedule karte hain. Pehle ye batao — kaun se doctor ya hospital ki? Screen par dikha naam ya number bolo, jaise "pehla wala". Main koi naam khud se nahi banaungi, jo screen par hai wahi chunenge.'
        : promptForStage(state), true)
    }
    ledger.push(ledgerEntry('understood', 'health', `Pasand note kar li — ${state.choice}.`))
    state.stage = state.preferredTime ? 'collect_patient_name' : 'collect_datetime'
    ledger.push(ledgerEntry('needs_input', 'health', state.stage === 'collect_datetime' ? 'Appointment ka din/time poochh rahi hoon.' : 'Patient ka naam poochh rahi hoon.'))
    return done(state, `Okay, ${state.choice} note kar liya. ${promptForStage(state)}`, true)
  } else if (state.stage === 'collect_datetime') {
    remember()
    state.preferredTime = /^(skip|jo pehle mile|kabhi bhi|koi bhi time)$/.test(q) ? 'Jo pehle mile' : extractTimePref(text) || text
    state.stage = 'collect_patient_name'
    ledger.push(ledgerEntry('needs_input', 'health', 'Patient ka naam poochh rahi hoon.'))
    return done(state, `Okay, ${state.preferredTime} note kar liya. ${promptForStage(state)}`, true)
  } else if (state.stage === 'collect_patient_name') {
    remember()
    const named = /naam\s+(?:hai\s+)?([a-z][a-z ]{1,40})/i.exec(text)?.[1]
    state.patientName = titleCaseArea((named || text.replace(/^(mere liye hai|mere liye|patient)\s*,?\s*/i, '')).trim())
    state.stage = 'collect_phone'
    ledger.push(ledgerEntry('needs_input', 'health', 'Phone number poochh rahi hoon, skip ka option bhi diya hai.'))
    return done(state, `Okay, naam note kar liya. ${promptForStage(state)}`, true)
  } else if (state.stage === 'collect_phone') {
    remember()
    if (/^(skip|nahi dena|nahin dena|rehne do|baad me dungi|baad me dungi)$/.test(q)) {
      state.phone = undefined
    } else {
      const digits = text.replace(/\D/g, '').replace(/^91(?=\d{10}$)/, '')
      if (!/^[6-9]\d{9}$/.test(digits)) {
        ledger.push(ledgerEntry('needs_input', 'health', 'Phone number sahi nahi laga, dobara poochh rahi hoon.'))
        return done(state, 'Ye number sahi nahi laga — 10 digit ka mobile number bolo, ya "skip" bol do, bina number ke bhi summary bana dungi.', true)
      }
      state.phone = digits
    }
    state.stage = 'summary'
    ledger.push(ledgerEntry('doing', 'health', 'Saari details mil gayi, summary bana rahi hoon…'))
    ledger.push(ledgerEntry('verified', 'health', 'Summary ban gaya, screen par dikha rahi hoon. Abhi book nahi hua hai.'))
    return done(state, summaryReply(state), true)
  } else if (state.stage === 'confirm_specialty') {
    remember()
    const other = detectSpecialty(text)
    if (/^(haan|han|yes|theek hai|thik hai|sahi hai|wahi|ok|okay)$/.test(q) || (other && other.label === state.specialty)) {
      state.specialtyConfirmed = true
      applyVolunteered()
    } else if (other) {
      state.specialty = other.label
      state.specialtySearch = other.search
      state.specialtyConfirmed = true
      applyVolunteered()
      ledger.push(ledgerEntry('understood', 'health', `Samajh gayi — ${state.specialty} ko dikhana hai.`))
    } else {
      state.specialty = undefined
      state.specialtySearch = undefined
      state.specialtyConfirmed = false
      state.stage = 'collect_problem'
      ledger.push(ledgerEntry('needs_input', 'health', 'Kis type ke doctor chahiye, poochh rahi hoon.'))
      return done(state, `Theek hai, wo wala nahi. ${promptForStage(state)}`, true)
    }
  } else if (state.stage === 'collect_problem') {
    remember()
    const specialty = detectSpecialty(text)
    if (state.problem && /^(general|general physician|haan|han|wahi se shuru karo|shuru karo)$/.test(q)) {
      state.specialty = 'General physician'
      state.specialtySearch = 'general physician'
      state.specialtyConfirmed = true
    } else if (state.problem && specialty) {
      // User khud type chun raha hai — dobara confirm ka loop nahi.
      state.specialty = specialty.label
      state.specialtySearch = specialty.search
      state.specialtyConfirmed = true
    } else {
      state.problem = extractProblem(text) || text
      if (specialty) {
        state.specialty = specialty.label
        state.specialtySearch = specialty.search
        state.specialtyConfirmed = specialty.explicit
      }
    }
    applyVolunteered()
    ledger.push(ledgerEntry('understood', 'health', `Samajh gayi — dikkat hai: ${state.problem}.`))
  } else if (state.stage === 'collect_area') {
    remember()
    const area = areaFromAnswer(text)
    if (!area) {
      ledger.push(ledgerEntry('needs_input', 'health', 'Area ka naam chahiye, location abhi nahi le raha.'))
      return done(state, 'Main abhi aapki location khud nahi le raha, isliye area ka naam bolna padega — jaise "Rohini, Delhi" ya "Andheri, Mumbai". Kis area me doctor dhoondhun?', true)
    }
    state.area = area
    applyVolunteered()
    ledger.push(ledgerEntry('understood', 'health', `Samajh gayi — ${state.area} ke aas-paas doctor dhoondhna hai.`))
  }

  // Early stages ka next step: problem -> specialty confirm -> area -> options.
  if (!state.problem) {
    state.stage = 'collect_problem'
    ledger.push(ledgerEntry('needs_input', 'health', 'Dikkat kya hai, poochh rahi hoon.'))
    return done(state, `Okay, doctor dhoondh deti hoon. ${HEALTH_DISCLAIMER} Pehle bataiye — dikkat kya ho rahi hai?`, true)
  }
  if (!state.specialty) {
    state.stage = 'collect_problem'
    ledger.push(ledgerEntry('needs_input', 'health', 'Kis type ke doctor se shuru karoon, poochh rahi hoon.'))
    return done(state, `${HEALTH_DISCLAIMER} Is dikkat ke liye main pakka type nahi bol sakti. ${promptForStage(state)}`, true)
  }
  if (!state.specialtyConfirmed) {
    state.stage = 'confirm_specialty'
    ledger.push(ledgerEntry('needs_input', 'health', 'Doctor ka type confirm kar rahi hoon.'))
    return done(state, `${HEALTH_DISCLAIMER} ${promptForStage(state)}`, true)
  }
  if (!state.area) {
    state.stage = 'collect_area'
    ledger.push(ledgerEntry('needs_input', 'health', 'Area ya city poochh rahi hoon.'))
    return done(state, `Okay, ${state.specialty} ke options dikhaungi. ${promptForStage(state)}`, true)
  }
  state.stage = 'options_shown'
  ledger.push(ledgerEntry('doing', 'health', `${state.area} ke aas-paas ${state.specialty} ke options screen par khol rahi hoon…`))
  return done(state,
    `Okay, ${state.area} ke aas-paas ${state.specialty} ke options screen par khol rahi hoon. Wahan rating aur distance jo dikhega wahi sach hai — main apni taraf se koi rating ya naam nahi banaungi.`,
    true, { navigateUrl: healthSearchUrl(state) || undefined })
}

/** Narration after the browser outcome is actually observed — never before. */
export function healthVerifiedReply(state: HealthSkillState, ok: boolean): string {
  if (!ok) return 'Options wala page khulna confirm nahi ho paya, isliye "ho gaya" nahi bolungi. Screen dekh lo, phir bolo dobara try karun ya area badalna hai?'
  return `Ho gaya, options screen par aa gaye — ${state.area} ke aas-paas ${state.specialty}. Rating aur distance dekh ke batao kaun sa pasand hai, naam ya number bolo. Appointment schedule karni hai? Budget ya mahila doctor jaisi pasand ho to wo bhi bol sakte hain, yahi search refine kar dungi.`
}
