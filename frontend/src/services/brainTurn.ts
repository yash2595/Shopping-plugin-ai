/**
 * Brain-driven turn decision — ek hi dimaag.
 *
 * Pehle brain route parallel display-only tha aur rules asal action chalate
 * the (do parallel dimaag). Ab har user turn par, consent ho to, pehle
 * brain ka jawab aata hai aur WAHI faisla karta hai ki kaunsa ek action
 * raasta chalega: page actions brain actions se, skill brain route/intent
 * se, shopping chips brain slots se seed. Rules sirf tab chalte hain jab
 * brain/backend na mile ya consent band ho — aur tab ledger/panel me saaf
 * 'rules fallback' label wajah ke saath dikhta hai.
 *
 * Ye module shuddh decision hai (koi network/DOM nahi), taaki tests me
 * brain-driven action, no-double-execute, negated par no-action aur
 * auto-workflow sirf mange par — sab proof ho sake. Asal execution App
 * karta hai, ek turn me ek hi raasta.
 */

import type { PageActionCommand, ShoppingRefinement, SkillId } from '../skills/saarthiSkills.ts'
import {
  EMPTY_BRAIN_SLOTS,
  type BrainAction,
  type BrainRouteResponse,
  type BrainSlots,
} from '../types/workflow.ts'
import { uniqueSectionFromBrain } from '../utils/uniqueSaarthi.ts'
import type { UniqueSection } from '../types/unique.ts'
import {
  reminderBillSectionFromBrain, type ReminderBillSection,
} from '../utils/reminderBill.ts'
import { travelSectionFromBrain } from '../utils/travel.ts'
import type { TravelMode } from '../types/travel.ts'
import { parityActionFromBrain, type ParityAction } from '../utils/parityBrain.ts'

export type { ParityAction }

const cleanText = (value: unknown, max = 200): string | null => {
  if (typeof value !== 'string') return null
  const text = value.replace(/\s+/g, ' ').trim()
  return text ? text.slice(0, max) : null
}

const SLOT_KEYS = [
  'category', 'budget', 'use_case', 'colour', 'size', 'brand',
  'recipient', 'subject', 'symptom',
  // Reminder/bill slots: backend de to saath aayenge, na de to null.
  'reminder_title', 'remind_at', 'recurrence', 'bill_name',
  'amount_inr', 'due_date', 'kind', 'note', 'title', 'name',
  // Yatra slots: backend travel_mode naam se deta hai (mode purana
  // naam bhi rakha hai); na mile to null, invent kabhi nahi.
  'travel_mode', 'mode', 'origin', 'destination', 'travel_date', 'return_date',
  'travellers', 'nights', 'budget_inr',
  // Parity slots: shortcut naam/bol/kaam/poora bol, scheduled
  // title/run_at (recurrence upar hai). Backend de to saath
  // aayenge, na de to null — normalize me gayab nahi honge.
  'shortcut_name', 'trigger_phrase', 'shortcut_goal', 'shortcut_phrase',
  'schedule_title', 'run_at',
] as const


/** Dangerous action kis route/intent se mel khata hai (backend gate
 *  ka frontend aaina). Mel na khaye to proposal nahi, sawaal. */
const DANGEROUS_ROUTE: Record<string, string> = {
  add_to_cart: 'shopping', purchase: 'shopping', send_email: 'email',
  book_appointment: 'doctor', create_reminder: 'reminder',
  create_bill: 'bill', mark_bill_paid: 'bill', create_travel_plan: 'travel',
  create_shortcut: 'shortcut', run_shortcut: 'shortcut',
  create_scheduled_task: 'scheduled',
}
const DANGEROUS_INTENTS: Record<string, string[]> = {
  add_to_cart: ['add_to_cart', 'requirements', 'select_variant'],
  purchase: ['add_to_cart', 'requirements', 'select_variant'],
  send_email: ['email_send'],
  book_appointment: ['doctor_appointment'],
  create_reminder: ['reminder_create'],
  create_bill: ['bill_create'],
  mark_bill_paid: ['bill_mark_paid'],
  create_travel_plan: ['travel_search'],
  create_shortcut: ['shortcut_create'],
  run_shortcut: ['shortcut_run'],
  create_scheduled_task: ['scheduled_create'],
}

/**
 * Clarification gate — frontend par bhi asal, sirf backend bharose nahi.
 * Confidence kam, alternatives, shart wala khatarnak kaam, intent se
 * mel na khata dangerous, ya adhura slot wala proposal ho to action
 * ki jagah ek saaf sawaal: "maine ye samjha, sahi hai?" Galat kaam
 * se sawaal behtar hai. Adhura non-dangerous flow (travel/reminder
 * panel) panel khud poochhta hai, wahan proposal nahi banta.
 */
export function clarificationGateQuestion(
  route: BrainRouteResponse,
  context: { activeSkill?: SkillId | null } = {},
): string | null {
  if (route.emergency || route.route === 'emergency' || route.negated) return null
  if (route.clarification_question) return route.clarification_question
  const intent = route.intent || ''
  if ((route.alternatives?.length ?? 0) > 0) {
    return 'Maine ye samjha hai, par ek aur matlab bhi ho sakta hai — sahi hai? Thoda saaf bata do.'
  }
  if (route.confidence < 0.55 && !['greeting', 'help', 'continuation'].includes(intent)) {
    return 'Maine ye samjha hai, par pakka nahi hai — sahi hai? Thoda saaf bata do, galat kaam nahi karungi.'
  }
  const dangerous = route.dangerous_action || null
  // Buyer guide bina category ke panel par girta tha — pehle sawaal.
  if ((intent === 'buyer_guide' || route.route === 'buyer_guide')
    && !(route.slots as Record<string, unknown> | undefined)?.category) {
    return 'Kis cheez ka buyer guide banau? Cheez ka naam bata do.'
  }
  if (dangerous && (route.conditions?.length ?? 0) > 0) {
    return 'Ye kaam shart par hai — shart pakki ho jaye to batao, phir haan lekar hi aage badhungi. Sahi hai?'
  }
  if (dangerous) {
    if (DANGEROUS_ROUTE[dangerous] && DANGEROUS_ROUTE[dangerous] !== route.route) {
      return 'Maine ye samjha hai, par pakka nahi hai — sahi hai? Galat kaam nahi karungi.'
    }
    if (DANGEROUS_INTENTS[dangerous] && !DANGEROUS_INTENTS[dangerous].includes(intent)) {
      return 'Maine ye samjha hai, par pakka nahi hai — sahi hai? Galat kaam nahi karungi.'
    }
    const slots = (route.slots || {}) as Record<string, unknown>
    const activeMatches = (
      (context.activeSkill === 'email' && route.route === 'email')
      || (context.activeSkill === 'health' && route.route === 'doctor')
      || (context.activeSkill === 'shopping' && route.route === 'shopping')
    )
    if (dangerous === 'create_reminder' && (!slots.reminder_title || !slots.remind_at)) {
      return 'Reminder ke liye kis cheez ki, aur kis samay yaad dilau?'
    }
    if (dangerous === 'create_bill' && (!slots.bill_name || !slots.due_date)) {
      return 'Kaunsa bill hai aur due tareekh kab hai? Thoda saaf bata do.'
    }
    if (dangerous === 'mark_bill_paid' && !slots.bill_name && !activeMatches) {
      return 'Kaunsa bill bhar diya hai? Naam bata do, galat wala paid nahi karungi.'
    }
    if (dangerous === 'create_travel_plan'
      && (!slots.destination || !slots.travel_date || !(slots.travel_mode || slots.mode))) {
      return 'Yatra ke liye kahan, kis tareekh ko aur train/flight/hotel — thoda saaf bata do.'
    }
    if (dangerous === 'create_shortcut'
      && (!slots.shortcut_goal || !(slots.trigger_phrase || slots.shortcut_name))) {
      return !slots.shortcut_goal
        ? 'Shortcut me kaunsa kaam rakhu? Kaam bata do.'
        : "Shortcut kis bol par chalau? Ek chhota bol bata do, jaise 'subah wala kaam'."
    }
    if (dangerous === 'run_shortcut' && !slots.shortcut_phrase && !route.heard) {
      return 'Kaunsa saved shortcut chalau? Uska bol bata do.'
    }
    if (dangerous === 'create_scheduled_task'
      && (!slots.schedule_title || !slots.run_at)) {
      return !slots.schedule_title
        ? 'Kaunsa kaam schedule karun? Kaam ka naam bata do.'
        : 'Schedule kis samay chalun? Din aur baje bata do, andaza nahi lagaungi.'
    }
    if (dangerous === 'send_email' && !slots.recipient && !activeMatches) {
      return 'Email kisko bhejun? Naam bata do, galat bande ko nahi bhejungi.'
    }
    // Book appointment proposal ke liye symptom zaroori nahi: doctor
    // flow confirmation se pehle dikkat poochhega (backend gate jaisa).
    if ((dangerous === 'add_to_cart' || dangerous === 'purchase')
      && !slots.category && !activeMatches
      && !/ye wala|wo wala|yeh wala|woh wala|isko|wahi wala/i.test(route.heard || '')) {
      return 'Kaunsi cheez cart/order karun? Naam bata do, galat cheez nahi lungi.'
    }
  }
  return null
}

/** Backend jawab ko contract shape me pakka karo: naye fields absent hon
 *  (purana backend) to imaandaar defaults — slots null, actions khaali,
 *  negated/correction false, clarification null. Kuch invent nahi hota. */
export function normalizeBrainRoute(
  value: BrainRouteResponse,
  context: { activeSkill?: SkillId | null } = {},
): BrainRouteResponse {
  const rawSlots = (value.slots || {}) as Record<string, unknown>
  const slots = { ...EMPTY_BRAIN_SLOTS } as Record<string, string | number | null>
  for (const key of SLOT_KEYS) {
    const slot = rawSlots[key]
    if (typeof slot === 'number' && Number.isFinite(slot) && slot > 0) slots[key] = slot
    else slots[key] = cleanText(slot, 200)
  }
  const actions: BrainAction[] = (Array.isArray(value.actions) ? value.actions : [])
    .filter((action) => action && typeof action.tool === 'string' && action.tool.trim())
    .slice(0, 8)
    .map((action) => ({
      tool: action.tool.trim(),
      reference: cleanText(action.reference, 40),
      ordinal: Number.isInteger(action.ordinal) && (action.ordinal as number) >= 1
        && (action.ordinal as number) <= 10 ? action.ordinal : null,
    }))
  const normalized: BrainRouteResponse = {
    ...value,
    // Khula jawab: line-break bache rahein (hisaab/code step), lambai
    // bandhi hui. Purana backend na de to imaandaar null.
    answer: typeof value.answer === 'string' && value.answer.trim()
      ? value.answer.trim().slice(0, 4000) : null,
    answer_kind: cleanText(value.answer_kind, 60),
    answer_source: value.answer_source === 'model'
      || value.answer_source === 'rules'
      || value.answer_source === 'rules_fallback'
      ? value.answer_source : null,
    answer_disclaimer: cleanText(value.answer_disclaimer, 500),
    needs_fresh_info: value.needs_fresh_info === true,
    memory_capture: normalizeMemoryCapture(value.memory_capture),
    slots: slots as unknown as BrainSlots,
    actions,
    negated: value.negated === true,
    correction: value.correction === true,
    clarification_question: cleanText(value.clarification_question, 500),
    goal: cleanText(value.goal, 500),
    constraints: Array.isArray(value.constraints)
      ? value.constraints.map((item) => cleanText(item, 200)).filter(Boolean) as string[] : [],
    excluded_constraints: Array.isArray(value.excluded_constraints)
      ? value.excluded_constraints.map((item) => cleanText(item, 200)).filter(Boolean) as string[] : [],
    conditions: Array.isArray(value.conditions)
      ? value.conditions.map((item) => cleanText(item, 200)).filter(Boolean) as string[] : [],
    pending_tasks: Array.isArray(value.pending_tasks)
      ? value.pending_tasks.slice(0, 4).filter((task) => task && typeof task.text === 'string')
          .map((task) => ({ skill: String(task.skill || ''), intent: String(task.intent || ''),
            text: String(task.text).slice(0, 500) })) : [],
    alternatives: Array.isArray(value.alternatives)
      ? value.alternatives.map((item) => cleanText(item, 200)).filter(Boolean) as string[] : [],
  }
  // Gate band ho to proposal/action jawab me rahega hi nahi, chahe
  // backend purana ho ya galti se bhej de. Sawaal saaf dikhega.
  const gateQuestion = clarificationGateQuestion(normalized, context)
  if (gateQuestion || normalized.negated) {
    normalized.actions = []
    normalized.dangerous_action = null
    normalized.requires_confirmation = false
    if (gateQuestion && !normalized.clarification_question) {
      normalized.clarification_question = gateQuestion
    }
  }
  return normalized
}

/** Auto-capture hisaab ki jaanch: gadbad ho to null — nakli
 *  "yaad rakh liya" screen par kabhi nahi aayega. */
export function normalizeMemoryCapture(raw: unknown): BrainRouteResponse['memory_capture'] {
  if (!raw || typeof raw !== 'object') return null
  const value = raw as Record<string, unknown>
  const captured = Array.isArray(value.captured)
    ? value.captured.slice(0, 12).filter((item) => item && typeof item === 'object'
        && typeof (item as Record<string, unknown>).key === 'string'
        && typeof (item as Record<string, unknown>).value === 'string')
        .map((item) => {
          const row = item as Record<string, unknown>
          return {
            kind: String(row.kind || 'preference'),
            key: String(row.key).slice(0, 120),
            value: String(row.value).slice(0, 500),
            created: row.created === true,
          }
        })
    : []
  return {
    memory_enabled: value.memory_enabled === true,
    consent_asked: value.consent_asked === true,
    command: value.command === 'remember' || value.command === 'forget'
      ? value.command : null,
    captured,
    forgotten: Array.isArray(value.forgotten)
      ? value.forgotten.filter((item): item is string => typeof item === 'string').slice(0, 24)
      : [],
    forgotten_all: value.forgotten_all === true,
    summary_updated: value.summary_updated === true,
    note: cleanText(value.note, 1000),
  }
}

/** Brain actions -> page commands, usi kram me jo brain ne diya.
 *  review_verdict bhi analyze_reviews se hi banta hai (verdict reviews
 *  padhe bina nahi). Anjaan tool chhod diya jata hai, guess nahi hota. */
export function brainPageCommands(route: BrainRouteResponse): PageActionCommand[] {
  const commands: PageActionCommand[] = []
  for (const action of route.actions || []) {
    let command: PageActionCommand | null = null
    switch (action.tool) {
      case 'open_offer':
        command = { kind: 'open_offer', index: action.ordinal ?? 1 }
        break
      case 'scroll_to_reviews':
        command = { kind: 'scroll_to_reviews' }
        break
      case 'scroll_up':
        command = { kind: 'scroll_up' }
        break
      case 'scroll_down':
        command = { kind: 'scroll_down' }
        break
      case 'analyze_reviews':
      case 'review_verdict':
        command = { kind: 'analyze_reviews' }
        break
      default:
        command = null
    }
    if (!command) continue
    const previous = commands[commands.length - 1]
    if (previous && JSON.stringify(previous) === JSON.stringify(command)) continue
    commands.push(command)
  }
  return commands
}

/** Plan me asal tool steps hain ya nahi (sirf understand/ask/propose/verify
 *  wala plan workflow nahi banta — wo sirf baat-cheet hai). */
export function planToolSteps(route: BrainRouteResponse): string[] {
  return (route.plan?.steps || [])
    .filter((step) => ['tool', 'search', 'compare'].includes(step.kind))
    .map((step) => step.tool || step.kind)
}

const INTENT = {
  continuation: /continu|follow[_ ]?up|answer|slot|reply|detail/i,
  market: /market|compare|comparison|search|discover|find|shopping|buy|dilwa/i,
  doctorSearch: /doctor|hospital|clinic|appointment|search|find|suggest/i,
  greetingOrQuestion: /greet|hello|social|question|general|chat|unknown|clarif/i,
}

/**
 * Workflow apne aap kab bane: brain plan me asal tool steps hon AUR user
 * ne wahi kaam manga ho. Greeting/general/sirf sawaal par kabhi nahi,
 * negated par kabhi nahi, clarification baaki ho to pehle sawaal.
 * Page chain (open + reviews analyze jaisi) workflow hai; akela scroll/
 * open seedha page action hai, workflow ka bojh nahi.
 */
export function autoWorkflowReason(
  route: BrainRouteResponse,
  context: { activeSkill?: SkillId | null } = {},
): string | null {
  if (route.negated || route.emergency || route.route === 'emergency') return null
  if (clarificationGateQuestion(route, context)) return null
  // Unique panel wala kaam workflow nahi banta — panel hi uska raasta hai.
  if (uniqueSectionFromBrain(route.intent || '', route.route)) return null
  // Reminder/bill bhi workflow nahi banta — confirmation wala apna
  // raasta hai, warna double-create ka khatra hoga.
  if (reminderBillSectionFromBrain(route.intent || '', route.route)) return null
  // Yatra bhi workflow nahi banti — confirmation wala apna raasta hai,
  // warna double-plan aur booking ka khatra hoga.
  if (travelSectionFromBrain(route.intent || '', route.route)) return null
  // Shortcut/scheduled/buyer-guide bhi workflow nahi bante — inka
  // confirmation/panel wala apna raasta hai, warna dangerous kaam
  // bina haan workflow me ghus sakta tha.
  if (parityActionFromBrain(route.intent || '', route.route, route.dangerous_action)) {
    return null
  }
  const tools = planToolSteps(route)
  if (!tools.length) return null
  const intent = route.intent || ''
  if (INTENT.greetingOrQuestion.test(intent) && route.route === 'general') return null

  const commands = brainPageCommands(route)
  const pageChain = commands.length >= 2
    || (commands.some((c) => c.kind === 'analyze_reviews')
      && commands.some((c) => c.kind === 'open_offer'))
  if (pageChain && tools.includes('tool') === false && !tools.some((t) =>
    ['open_offer', 'scroll_to_reviews', 'analyze_reviews', 'review_verdict'].includes(t))) {
    return null
  }
  if (pageChain) return 'page chain (jaise product kholna + reviews analyze)'

  if (route.route === 'shopping'
    && tools.includes('search') && tools.includes('compare')
    && INTENT.market.test(intent)
    && !INTENT.continuation.test(intent)) {
    return 'market search/compare'
  }
  if (route.route === 'doctor'
    && tools.includes('search')
    && INTENT.doctorSearch.test(intent)
    && context.activeSkill !== 'health'
    && !INTENT.continuation.test(intent)) {
    return 'doctor search'
  }
  return null
}

export type BrainTurnDecision =
  | { kind: 'emergency' }
  | { kind: 'negated'; reply: string }
  | { kind: 'clarification'; question: string }
  | { kind: 'workflow'; reason: string }
  | { kind: 'workflow_blocked_active'; reply: string }
  | { kind: 'page'; commands: PageActionCommand[] }
  | { kind: 'skill'; skill: 'email' | 'health' | 'shopping'; continuation: boolean }
  | { kind: 'unique'; section: UniqueSection }
  | { kind: 'reminder_bill'; section: ReminderBillSection }
  | { kind: 'travel'; section: TravelMode | 'travel' }
  | { kind: 'parity'; action: ParityAction }
  | { kind: 'general' }

/**
 * Ek turn, ek hi action raasta. Ye decision hi App ko batata hai ki kya
 * chalega — rules wala raasta iske saath parallel kabhi nahi chalta.
 */
export function decideBrainTurn(
  route: BrainRouteResponse,
  context: { activeSkill?: SkillId | null; workflowActive?: boolean } = {},
): BrainTurnDecision {
  if (route.emergency || route.route === 'emergency') return { kind: 'emergency' }
  if (route.negated) {
    return {
      kind: 'negated',
      reply: 'Theek hai, wo kaam nahi karta. Kuch aur karna hai to bolo.',
    }
  }
  const gateQuestion = clarificationGateQuestion(route, context)
  if (gateQuestion) {
    return { kind: 'clarification', question: gateQuestion }
  }

  const intent = route.intent || ''
  const continuation = INTENT.continuation.test(intent)

  // Shortcut/scheduled/buyer-guide: brain ka naya route yahi rukta
  // hai — jawab par girna band. Dangerous create/run/schedule App
  // me confirmation gate ke baad hi asal API bulata hai; list aur
  // buyer-guide panel seedha khulta hai. Sabse pehle isliye ki
  // ek turn me ek hi raasta chale.
  const parityAction = parityActionFromBrain(intent, route.route, route.dangerous_action)
  if (parityAction) return { kind: 'parity', action: parityAction }

  // Vaani ki khaas madad: review_trust/price_guardian/form_help intent par sahi
  // panel khulega. Emergency/negated/clarification upar pehle hi ruk chuke
  // hain; workflow/page/skill se pehle isliye taaki ek turn me ek hi
  // raasta chale — panel khulna aur page action dono kabhi nahi.
  const uniqueSection = uniqueSectionFromBrain(intent, route.route)
  if (uniqueSection) return { kind: 'unique', section: uniqueSection }

  // Reminder/bill: brain slots prathmikta se, phir confirmation gate.
  // Emergency/negated/clarification upar pehle hi ruk chuke hain;
  // workflow/page/skill se pehle isliye taaki ek turn me ek hi raasta
  // chale — reminder banna aur workflow dono kabhi nahi.
  const reminderBillSection = reminderBillSectionFromBrain(intent, route.route)
  if (reminderBillSection) return { kind: 'reminder_bill', section: reminderBillSection }

  // Yatra: brain slots bhare hue panel/confirmation raasta khulega.
  // Reminder ke baad isliye ki "train ki yaad dila dena" reminder hi
  // rahe; workflow/page/skill se pehle isliye taaki ek turn me ek hi
  // raasta chale — plan banna aur workflow dono kabhi nahi, aur
  // booking bina pakki haan ke kabhi nahi.
  const travelSection = travelSectionFromBrain(intent, route.route)
  if (travelSection) return { kind: 'travel', section: travelSection }

  const workflowReason = autoWorkflowReason(route, context)
  if (workflowReason) {
    if (context.workflowActive) {
      return {
        kind: 'workflow_blocked_active',
        reply: 'Ek workflow pehle se chal raha hai, isliye dusra nahi banaya — dono takra sakte the. '
          + 'Pehle wala poora ho jaye ya panel se band kar do, phir ye kaam dobara bolo. Kuch execute nahi hua hai.',
      }
    }
    return { kind: 'workflow', reason: workflowReason }
  }

  const commands = brainPageCommands(route)
  if (commands.length) return { kind: 'page', commands }

  if (route.route === 'email') return { kind: 'skill', skill: 'email', continuation }
  if (route.route === 'doctor') return { kind: 'skill', skill: 'health', continuation }
  if (route.route === 'shopping') return { kind: 'skill', skill: 'shopping', continuation }
  // Active flow ka continuation brain general bol de tab bhi wahi flow
  // aage badhta hai, flow beech me tootta nahi ("haan" jaisa chhota jawab
  // bhi wahi flow ka hai, naya topic nahi).
  if (context.activeSkill === 'email' || context.activeSkill === 'health') {
    return { kind: 'skill', skill: context.activeSkill, continuation: true }
  }
  return { kind: 'general' }
}

/** Slots se budget number: "10000", "₹10,000", "10 hazar" sab samjhe,
 *  na samjhe to undefined — galat budget chip kabhi nahi lagta. */
export function budgetFromSlot(budget: string | number | null | undefined): number | undefined {
  if (typeof budget === 'number') return budget > 0 ? Math.round(budget) : undefined
  if (!budget) return undefined
  const text = budget.toLowerCase().replace(/[₹,]/g, ' ')
  const scaled = /(\d+(?:\.\d+)?)\s*(hazar|thousand|k|lakh|lac)\b/.exec(text)
  if (scaled) {
    const value = Number(scaled[1]) * (scaled[2].startsWith('la') ? 100000 : 1000)
    return value > 0 ? Math.round(value) : undefined
  }
  const plain = /(\d{3,})/.exec(text.replace(/\s/g, ''))
  return plain ? Number(plain[1]) : undefined
}

/**
 * Shopping chips brain slots se seed: category->product, budget, brand,
 * colour, size, use-case. Correction turn par purani chip nayi se badalti
 * hai; aam turn par slot mile tabhi chip badalti hai, khaali slot purani
 * chip nahi mitata. Site slot me nahi hai, isliye site yahan nahi banta.
 */
export function seedRefinementFromSlots(
  current: ShoppingRefinement,
  slots: BrainSlots | null | undefined,
): ShoppingRefinement {
  if (!slots) return current
  const next: ShoppingRefinement = { ...current, history: [...current.history] }
  const category = cleanText(slots.category, 80)
  if (category) {
    next.query = category.toLowerCase()
    // Category chip alag dikhe jab product se alag ho; barabar ho
    // to refinementChips duplicate chip nahi banata.
    next.category = category.toLowerCase()
  }
  const budget = budgetFromSlot(slots.budget)
  if (budget) next.budget = budget
  const brand = cleanText(slots.brand, 60)
  if (brand) next.brand = brand
  const colour = cleanText(slots.colour, 40)
  if (colour) next.colour = colour.toLowerCase()
  const size = cleanText(slots.size, 40)
  if (size) next.size = size
  const useCase = cleanText(slots.use_case, 80)
  if (useCase) next.useCase = useCase
  const material = cleanText(slots.material, 40)
  if (material) next.material = material.toLowerCase()
  return next
}

/** Slots ka chhota Hinglish varnan ledger/panel ke liye. */
export function slotsLabel(slots: BrainSlots | null | undefined): string | null {
  if (!slots) return null
  const parts: string[] = []
  if (slots.category) parts.push(`product: ${slots.category}`)
  const budget = budgetFromSlot(slots.budget)
  if (budget) parts.push(`budget: ₹${budget.toLocaleString('en-IN')} ke andar`)
  if (slots.brand) parts.push(`brand: ${slots.brand}`)
  if (slots.colour) parts.push(`colour: ${slots.colour}`)
  if (slots.size) parts.push(`size: ${slots.size}`)
  if (slots.use_case) parts.push(`use: ${slots.use_case}`)
  if (slots.material) parts.push(`material: ${slots.material}`)
  if (slots.recipient) parts.push(`kisko: ${slots.recipient}`)
  if (slots.subject) parts.push(`subject: ${slots.subject}`)
  if (slots.symptom) parts.push(`dikkat: ${slots.symptom}`)
  if (slots.reminder_title || slots.title) parts.push(`reminder: ${slots.reminder_title || slots.title}`)
  if (slots.remind_at) parts.push(`samay: ${slots.remind_at}`)
  if (slots.bill_name || slots.name) parts.push(`bill: ${slots.bill_name || slots.name}`)
  if (slots.amount_inr) parts.push(`rakam: ₹${slots.amount_inr}`)
  if (slots.due_date) parts.push(`due: ${slots.due_date}`)
  if (slots.recurrence) parts.push(`dohraav: ${slots.recurrence}`)
  if (slots.travel_mode || slots.mode) parts.push(`yatra: ${slots.travel_mode || slots.mode}`)
  if (slots.origin) parts.push(`kahan se: ${slots.origin}`)
  if (slots.destination) parts.push(`kahan: ${slots.destination}`)
  if (slots.travel_date) parts.push(`kab: ${slots.travel_date}`)
  if (slots.return_date) parts.push(`wapsi: ${slots.return_date}`)
  if (slots.travellers) parts.push(`log: ${slots.travellers}`)
  if (slots.nights) parts.push(`raat: ${slots.nights}`)
  if (slots.budget_inr) parts.push(`yatra budget: ₹${slots.budget_inr}`)
  if (slots.shortcut_name) parts.push(`shortcut naam: ${slots.shortcut_name}`)
  if (slots.trigger_phrase) parts.push(`bol: "${slots.trigger_phrase}"`)
  if (slots.shortcut_goal) parts.push(`shortcut kaam: ${slots.shortcut_goal}`)
  if (slots.shortcut_phrase) parts.push(`chalane wala bol: "${slots.shortcut_phrase}"`)
  if (slots.schedule_title) parts.push(`schedule kaam: ${slots.schedule_title}`)
  if (slots.run_at) parts.push(`schedule samay: ${slots.run_at}`)
  return parts.length ? parts.join(', ') : null
}

/**
 * Khula jawab screen par: jawab + disclaimer, aur kisne jawab diya
 * uska imaandaar label. Jawab na ho to null — purana general body
 * chalega, nakli jawab yahan kabhi nahi banta.
 */
export function openAnswerReply(route: BrainRouteResponse): {
  reply: string
  sourceLabel: string
} | null {
  const answer = typeof route.answer === 'string' ? route.answer.trim() : ''
  if (!answer) return null
  const sourceLabel = route.answer_source === 'model'
    ? 'Jawab asli AI model ne diya hai.'
    : route.answer_source === 'rules_fallback'
      ? 'Model jawab nahi de paya, isliye ye imaandaar rules wala jawab hai — model ka daava nahi hai.'
      : 'Ye jawab taiyaar rules se aaya hai, asli AI model ka daava nahi hai.'
  const disclaimer = route.answer_disclaimer?.trim()
  return {
    reply: disclaimer ? `${answer}\n\n${disclaimer}` : answer,
    sourceLabel,
  }
}

/** Rules fallback ka saaf label — wajah ke saath, hamesha. */
export function rulesFallbackLabel(reason: string): string {
  return `Rules fallback: ${reason} — isliye taiyaar rules se samjha, brain/model ka daava nahi hai.`
}

export const RULES_FALLBACK_NO_CONSENT =
  'analysis ki izaazat band hai, backend ko kuch bheja hi nahi'
export const RULES_FALLBACK_BRAIN_FAILED =
  'brain/backend ka jawab nahi aaya'
