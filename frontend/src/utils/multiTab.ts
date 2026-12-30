// Multi-tab kaam ka dhaancha (parity A3): ek se zyada tab par kaam,
// white-box ke saath.
//
// Niyam (code me bandhe hain, prompt ki ummeed nahi):
// - Har kaam (step) ek pakke tab + document + URL se bandha hai.
//   Dusre tab/document se uska result aaye to mana kar diya jata
//   hai — ek tab ka data dusre tab ke kaam me kabhi nahi ghusta.
// - Tab badalkar wahi kaam aage badh sakta hai: bacha hua step apne
//   tab par wapas aane par hi resume hota hai, aur document badal
//   gaya ho to imaandaar fail, purana data istemal nahi.
// - Tab band ho jaye to us par chal raha/bacha kaam failed bolta
//   hai, "ho gaya" kabhi nahi; us tab ka rakha data bhi saaf ho
//   jata hai.
// - White-box lines hamesha batati hain: kitne tab khule hain, kaun
//   sa saamne hai, kis tab par kaun sa kaam chal raha/bacha hai.
// Live browser par ye NOT VERIFIED hai; yahan sirf dhaancha + fixture
// test proof hai. Asal tab badalna extension/Electron ke maujooda
// guarded raaste (worker navigation switch / switchActiveTab) se
// hota hai — ye module sirf kaam ki haalat rakhta hai, page par
// khud kuch nahi karta.

export interface TabInfo {
  id: string
  title: string
  url: string
  isActive: boolean
}

export type TabWorkStatus = 'pending' | 'active' | 'done' | 'failed'

export interface TabWorkStep {
  stepId: string
  label: string
  tabId: string
  documentId: string
  url: string
  status: TabWorkStatus
  note: string
}

export interface TabWorkState {
  tabs: TabInfo[]
  activeTabId: string | null
  steps: TabWorkStep[]
  // Har tab ka data usi tab ke khane me; dusra tab use padh nahi sakta.
  dataByTab: Record<string, Record<string, unknown>>
  closedTabIds: string[]
}

export interface TabWorkResult {
  ok: boolean
  message: string
  state: TabWorkState
}

const MAX_TABS = 50
const MAX_STEPS = 100
const ID_RE = /^[a-zA-Z0-9_.:-]{1,100}$/
// Ye pehchan data wale khane ki chaabi banti hai — prototype wale
// naam kabhi nahi, warna khana hi badal jayega.
const RESERVED_IDS = new Set(['__proto__', 'constructor', 'prototype'])
const validId = (value: string) => ID_RE.test(value) && !RESERVED_IDS.has(value)

function cleanTabs(tabs: TabInfo[]): TabInfo[] {
  const seen = new Set<string>()
  const out: TabInfo[] = []
  for (const tab of tabs || []) {
    if (!tab || !validId(String(tab.id)) || seen.has(String(tab.id))) continue
    seen.add(String(tab.id))
    out.push({
      id: String(tab.id),
      title: String(tab.title || 'Browser tab').slice(0, 200),
      url: String(tab.url || '').slice(0, 2000),
      isActive: !!tab.isActive,
    })
    if (out.length >= MAX_TABS) break
  }
  return out
}

export function createTabWork(tabs: TabInfo[], activeTabId?: string | null): TabWorkState {
  const clean = cleanTabs(tabs)
  const active =
    clean.find((tab) => tab.id === activeTabId) || clean.find((tab) => tab.isActive) || clean[0]
  return {
    tabs: clean.map((tab) => ({ ...tab, isActive: tab.id === active?.id })),
    activeTabId: active?.id ?? null,
    steps: [],
    dataByTab: {},
    closedTabIds: [],
  }
}

function clone(state: TabWorkState): TabWorkState {
  return {
    tabs: state.tabs.map((tab) => ({ ...tab })),
    activeTabId: state.activeTabId,
    steps: state.steps.map((step) => ({ ...step })),
    dataByTab: Object.fromEntries(
      Object.entries(state.dataByTab).map(([tabId, data]) => [tabId, { ...data }]),
    ),
    closedTabIds: [...state.closedTabIds],
  }
}

/** Tab list ki nayi haalat lagao; band hue tab ka kaam imaandaar fail. */
export function syncTabs(state: TabWorkState, tabs: TabInfo[]): TabWorkResult {
  const next = clone(state)
  const clean = cleanTabs(tabs)
  const openIds = new Set(clean.map((tab) => tab.id))
  const closedNow = next.tabs.filter((tab) => !openIds.has(tab.id)).map((tab) => tab.id)
  for (const tabId of closedNow) {
    if (!next.closedTabIds.includes(tabId)) next.closedTabIds.push(tabId)
    delete next.dataByTab[tabId]
    for (const step of next.steps) {
      if (step.tabId === tabId && (step.status === 'active' || step.status === 'pending')) {
        step.status = 'failed'
        step.note =
          'Wo tab band ho gaya, isliye ye kaam pura nahi ho paya. ' +
          'Ho gaya nahi bolungi; tab dobara kholo to naye sire se karenge.'
      }
    }
  }
  next.tabs = clean
  // Taaza list me jo tab asal me saamne hai wahi jeet-ta hai: user
  // ne haath se tab badla ho to purani haalat use jhootha nahi karegi.
  const active =
    clean.find((tab) => tab.isActive) ||
    clean.find((tab) => tab.id === next.activeTabId) ||
    clean[0]
  next.activeTabId = active?.id ?? null
  next.tabs = next.tabs.map((tab) => ({ ...tab, isActive: tab.id === next.activeTabId }))
  return {
    ok: true,
    message: closedNow.length
      ? `${closedNow.length} tab band mila; us par ka bacha kaam fail bol diya hai, chhupaya nahi.`
      : 'Tab list taaza kar li hai.',
    state: next,
  }
}

/** Naya kaam sirf saamne wale tab par, pakke document ke saath shuru hoga. */
export function startStep(
  state: TabWorkState,
  step: { stepId: string; label: string; tabId: string; documentId: string; url: string },
): TabWorkResult {
  const fail = (message: string): TabWorkResult => ({ ok: false, message, state })
  if (!step || !validId(step.stepId || '') || !validId(step.tabId || '')) {
    return fail('Kaam ki pehchan sahi nahi hai, kuch shuru nahi kiya.')
  }
  if (!step.documentId || String(step.documentId).length > 200 || !/^https?:\/\//i.test(step.url || '')) {
    return fail('Page ki pakki pehchan nahi hai, kaam shuru nahi kiya.')
  }
  if (!state.tabs.some((tab) => tab.id === step.tabId)) {
    return fail('Wo tab ab khula nahi hai, isliye kaam shuru nahi kiya.')
  }
  if (state.activeTabId !== step.tabId) {
    return fail(
      'Kaam usi tab par shuru hoga jo saamne hai. Pehle us tab par ' +
        'aao, phir bolo — peeche wale tab par chup-chaap kaam nahi karungi.',
    )
  }
  if (state.steps.some((item) => item.stepId === step.stepId)) {
    return fail('Wahi kaam ki pehchan pehle se hai, dobara shuru nahi kiya.')
  }
  if (state.steps.length >= MAX_STEPS) {
    return fail('Kaam ka record bhar gaya hai; purana kaam khatm karke naya shuru karo.')
  }
  const next = clone(state)
  next.steps.push({
    stepId: step.stepId,
    label: String(step.label || 'Browser kaam').slice(0, 200),
    tabId: step.tabId,
    documentId: String(step.documentId).slice(0, 200),
    url: String(step.url).slice(0, 2000),
    status: 'active',
    note: 'Chal raha hai.',
  })
  return { ok: true, message: 'Kaam is tab par shuru kar diya hai, screen par dikh raha hai.', state: next }
}

/** Tab badlo; bacha kaam apne tab par hi rahega, saath nahi ghumega. */
export function switchWorkTab(state: TabWorkState, tabId: string): TabWorkResult {
  if (!state.tabs.some((tab) => tab.id === tabId)) {
    return {
      ok: false,
      message: 'Wo tab ab khula nahi hai, isliye wahan nahi ja sakti.',
      state,
    }
  }
  const next = clone(state)
  next.activeTabId = tabId
  next.tabs = next.tabs.map((tab) => ({ ...tab, isActive: tab.id === tabId }))
  const waiting = next.steps.filter(
    (step) => step.tabId === tabId && (step.status === 'pending' || step.status === 'active'),
  )
  return {
    ok: true,
    message: waiting.length
      ? `Is tab par aa gayi. Yahan ${waiting.length} kaam bacha/chal raha hai, wahi aage badhega.`
      : 'Is tab par aa gayi. Yahan koi bacha kaam nahi hai.',
    state: next,
  }
}

/** Kaam ko beech me roko (pending): tab badalkar wapas aane par resume hoga. */
export function pauseStep(state: TabWorkState, stepId: string): TabWorkResult {
  const step = state.steps.find((item) => item.stepId === stepId)
  if (!step || step.status !== 'active') {
    return { ok: false, message: 'Wo kaam ab chal nahi raha, rokne ko kuch nahi hai.', state }
  }
  const next = clone(state)
  const target = next.steps.find((item) => item.stepId === stepId)!
  target.status = 'pending'
  target.note = 'Roka hua hai; usi tab par wapas aane par wahi se aage badhega.'
  return { ok: true, message: 'Kaam rok diya hai, usi tab par bacha rahega.', state: next }
}

/**
 * Bacha kaam aage badhao — sirf usi tab par, aur document wahi ho tabhi.
 * Document badal gaya ho to imaandaar fail; purane page ka data naye
 * page par istemal nahi hoga.
 */
export function resumeStep(
  state: TabWorkState,
  stepId: string,
  current: { tabId: string; documentId: string },
): TabWorkResult {
  const step = state.steps.find((item) => item.stepId === stepId)
  if (!step || (step.status !== 'pending' && step.status !== 'active')) {
    return { ok: false, message: 'Wo kaam aage badhane layak haalat me nahi hai.', state }
  }
  if (current.tabId !== step.tabId || state.activeTabId !== step.tabId) {
    return {
      ok: false,
      message: 'Ye kaam dusre tab ka hai. Pehle usi tab par aao, galat tab par nahi chalega.',
      state,
    }
  }
  const next = clone(state)
  const target = next.steps.find((item) => item.stepId === stepId)!
  if (current.documentId !== step.documentId) {
    target.status = 'failed'
    target.note =
      'Us tab ka page badal gaya hai, isliye bacha kaam wahi se aage ' +
      'nahi badh sakta. Naye page par naye sire se bolo.'
    return { ok: false, message: target.note, state: next }
  }
  target.status = 'active'
  target.note = 'Wahi kaam wahi se aage badh raha hai.'
  return { ok: true, message: 'Wahi kaam usi tab par aage badha diya hai.', state: next }
}

/** Kaam khatm/fail — result sirf usi tab+document se manega. */
export function finishStep(
  state: TabWorkState,
  stepId: string,
  result: { tabId: string; documentId: string; success: boolean; note?: string },
): TabWorkResult {
  const step = state.steps.find((item) => item.stepId === stepId)
  if (!step || (step.status !== 'active' && step.status !== 'pending')) {
    return { ok: false, message: 'Wo kaam pehle hi khatm/fail hai, dobara nahi likhungi.', state }
  }
  if (result.tabId !== step.tabId || result.documentId !== step.documentId) {
    return {
      ok: false,
      message:
        'Ye result dusre tab/page se aaya hai, is kaam me nahi joda. ' +
        'Ek tab ka data dusre tab ke kaam me kabhi nahi jayega.',
      state,
    }
  }
  const next = clone(state)
  const target = next.steps.find((item) => item.stepId === stepId)!
  target.status = result.success ? 'done' : 'failed'
  target.note = String(
    result.note || (result.success ? 'Ho gaya, check kar liya.' : 'Nahi ho paya.'),
  ).slice(0, 300)
  return {
    ok: true,
    message: result.success ? 'Kaam ho gaya, usi tab par check karke likha hai.' : 'Kaam fail likh diya hai, chhupaya nahi.',
    state: next,
  }
}

/** Tab ka data usi tab ke khane me rakho/padho. */
export function putTabData(
  state: TabWorkState,
  tabId: string,
  key: string,
  value: unknown,
): TabWorkResult {
  if (!state.tabs.some((tab) => tab.id === tabId) || !validId(key || '')) {
    return { ok: false, message: 'Wo tab khula nahi hai ya data ki pehchan sahi nahi hai.', state }
  }
  const next = clone(state)
  next.dataByTab[tabId] = { ...(next.dataByTab[tabId] || {}), [key]: value }
  return { ok: true, message: 'Data usi tab ke khane me rakha hai.', state: next }
}

export function getTabData(state: TabWorkState, tabId: string, key: string): unknown {
  // Dusre tab ka khana yahan se kabhi nahi khulta.
  return state.dataByTab[tabId]?.[key]
}

function hostOf(url: string): string {
  try {
    return new URL(url).hostname
  } catch {
    return 'page'
  }
}

/** Screen par dikhne wali white-box lines: kaun sa tab, kaun sa kaam. */
export function whiteBoxLines(state: TabWorkState): string[] {
  const lines: string[] = []
  lines.push(
    state.tabs.length
      ? `${state.tabs.length} tab khule hain.`
      : 'Abhi koi tab khula nahi hai.',
  )
  for (const [index, tab] of state.tabs.entries()) {
    const mine = state.steps.filter((step) => step.tabId === tab.id)
    const active = mine.filter((step) => step.status === 'active')
    const pending = mine.filter((step) => step.status === 'pending')
    const failed = mine.filter((step) => step.status === 'failed')
    const parts = [
      `Tab ${index + 1}: ${tab.title} (${hostOf(tab.url)})${tab.id === state.activeTabId ? ' — ye saamne hai, kaam yahi hoga' : ''}`,
    ]
    if (active.length) parts.push(`chal raha: ${active.map((s) => s.label).join(', ')}`)
    if (pending.length) parts.push(`bacha hua: ${pending.map((s) => s.label).join(', ')}`)
    if (failed.length) parts.push(`fail: ${failed.map((s) => s.label).join(', ')}`)
    lines.push(parts.join(' | '))
  }
  for (const step of state.steps) {
    if (state.closedTabIds.includes(step.tabId) && step.status === 'failed') {
      lines.push(`Band tab ka kaam "${step.label}" fail hai: ${step.note}`)
    }
  }
  return lines
}

export interface TabWorkOp {
  op: 'list' | 'start' | 'pause' | 'resume' | 'finish' | 'switch' | 'put'
  stepId?: string
  label?: string
  tabId?: string
  documentId?: string
  url?: string
  success?: boolean
  note?: string
  key?: string
  value?: unknown
}

/**
 * Extension worker aur Electron main dono yahi ek dispatch chalate
 * hain, taaki niyam dono jagah ek jaise rahein. Anjaana op mana hai.
 */
export function applyTabWorkOp(
  state: TabWorkState,
  input: TabWorkOp,
): TabWorkResult & { white_box: string[] } {
  const done = (result: TabWorkResult) => ({ ...result, white_box: whiteBoxLines(result.state) })
  if (!input || typeof input.op !== 'string') {
    return done({ ok: false, message: 'Tab kaam samajh nahi aaya, kuch nahi kiya.', state })
  }
  switch (input.op) {
    case 'list':
      return done({ ok: true, message: 'Tab aur kaam ki haalat ye hai.', state })
    case 'start':
      return done(startStep(state, {
        stepId: input.stepId || '', label: input.label || '',
        tabId: input.tabId || '', documentId: input.documentId || '', url: input.url || '',
      }))
    case 'pause':
      return done(pauseStep(state, input.stepId || ''))
    case 'resume':
      return done(resumeStep(state, input.stepId || '', {
        tabId: input.tabId || '', documentId: input.documentId || '',
      }))
    case 'finish':
      return done(finishStep(state, input.stepId || '', {
        tabId: input.tabId || '', documentId: input.documentId || '',
        success: input.success === true, note: input.note,
      }))
    case 'switch':
      return done(switchWorkTab(state, input.tabId || ''))
    case 'put':
      return done(putTabData(state, input.tabId || '', input.key || '', input.value))
    default:
      return done({ ok: false, message: 'Tab ka ye kaam main nahi kar sakti.', state })
  }
}

/** Chrome tab-group ka plan: sirf khule, pakke tab; naam saaf aur
 *  chhota. Group banana asal me extension worker karta hai, ye
 *  shuddh jaanch hai taaki galat/band tab group me na jaye. */
export interface TabGroupPlan { tabIds: string[]; title: string; color: string }
const GROUP_COLORS = ['blue', 'cyan', 'green', 'orange', 'pink', 'purple', 'red', 'yellow', 'grey']
export function planTabGroup(
  state: TabWorkState,
  tabIds: string[],
  title = 'Vaani ka kaam',
  color = 'cyan',
): { ok: true; plan: TabGroupPlan; message: string } | { ok: false; message: string } {
  const open = new Set(state.tabs.map((tab) => tab.id))
  const unique = [...new Set((tabIds || []).map(String))]
  if (unique.length < 2) return { ok: false, message: 'Group ke liye kam se kam do khule tab chahiye.' }
  if (unique.length > 20) return { ok: false, message: 'Ek group me 20 se zyada tab nahi rakhungi.' }
  if (unique.some((id) => !open.has(id))) {
    return { ok: false, message: 'Koi tab ab khula nahi hai, isliye group nahi banaya.' }
  }
  const cleanTitle = String(title || '').trim().slice(0, 40) || 'Vaani ka kaam'
  return {
    ok: true,
    plan: { tabIds: unique, title: cleanTitle, color: GROUP_COLORS.includes(color) ? color : 'cyan' },
    message: `${unique.length} tab "${cleanTitle}" group me rakhe jayenge, screen par dikhega.`,
  }
}
