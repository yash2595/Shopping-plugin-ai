import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  applyTabWorkOp, createTabWork, finishStep, getTabData, pauseStep,
  putTabData, resumeStep, startStep, switchWorkTab, syncTabs, whiteBoxLines,
  type TabInfo,
} from '../src/utils/multiTab.ts'
import { createExtensionController } from '../extension/worker.ts'

const tabs: TabInfo[] = [
  { id: '7', title: 'Amazon search', url: 'https://www.amazon.in/s?k=phone', isActive: true },
  { id: '8', title: 'Flipkart search', url: 'https://www.flipkart.com/search?q=phone', isActive: false },
  { id: '9', title: 'Recipe page', url: 'https://example.com/recipe', isActive: false },
]

function started() {
  const state = createTabWork(tabs, '7')
  const result = startStep(state, {
    stepId: 'step-1', label: 'Phone ke daam dekho', tabId: '7',
    documentId: 'document-a', url: tabs[0].url,
  })
  assert.equal(result.ok, true)
  return result.state
}

test('tab list aur white-box: kaun sa tab saamne hai, kis par kaun sa kaam', () => {
  const state = started()
  const lines = whiteBoxLines(state).join('\n')
  assert.match(lines, /3 tab khule hain/)
  assert.match(lines, /Tab 1: Amazon search \(www\.amazon\.in\) — ye saamne hai/)
  assert.match(lines, /chal raha: Phone ke daam dekho/)
  assert.match(lines, /Tab 2: Flipkart search/)
})

test('kaam sirf saamne wale tab par shuru hota hai, peeche wale par nahi', () => {
  const state = createTabWork(tabs, '7')
  const behind = startStep(state, {
    stepId: 's1', label: 'Daam dekho', tabId: '8',
    documentId: 'document-b', url: tabs[1].url,
  })
  assert.equal(behind.ok, false)
  assert.match(behind.message, /saamne hai/)
  assert.equal(behind.state.steps.length, 0)
  const missing = startStep(state, {
    stepId: 's2', label: 'Daam dekho', tabId: '404',
    documentId: 'document-x', url: 'https://example.com/',
  })
  assert.equal(missing.ok, false)
  assert.match(missing.message, /khula nahi/)
})

test('tab badalkar wahi kaam aage: bacha kaam apne tab par resume hota hai', () => {
  let state = started()
  state = pauseStep(state, 'step-1').state
  const switched = switchWorkTab(state, '8')
  assert.equal(switched.ok, true)
  state = switched.state
  // Dusre tab par wahi kaam resume nahi hoga.
  const wrong = resumeStep(state, 'step-1', { tabId: '8', documentId: 'document-a' })
  assert.equal(wrong.ok, false)
  assert.match(wrong.message, /dusre tab ka hai/)
  // Wapas usi tab par aao to wahi kaam wahi se aage.
  state = switchWorkTab(state, '7').state
  const resumed = resumeStep(state, 'step-1', { tabId: '7', documentId: 'document-a' })
  assert.equal(resumed.ok, true)
  assert.equal(resumed.state.steps[0].status, 'active')
})

test('document badal gaya to bacha kaam imaandaar fail, purana data nahi', () => {
  let state = started()
  state = pauseStep(state, 'step-1').state
  const resumed = resumeStep(state, 'step-1', { tabId: '7', documentId: 'document-naya' })
  assert.equal(resumed.ok, false)
  assert.equal(resumed.state.steps[0].status, 'failed')
  assert.match(resumed.message, /page badal gaya/)
})

test('ek tab band ho to uska kaam fail bolta hai, ho gaya kabhi nahi', () => {
  let state = started()
  state = putTabData(state, '7', 'daam', 14999).state
  const synced = syncTabs(state, tabs.slice(1))
  assert.equal(synced.ok, true)
  assert.match(synced.message, /band mila/)
  const step = synced.state.steps[0]
  assert.equal(step.status, 'failed')
  assert.match(step.note, /tab band ho gaya/)
  // Band tab ka data bhi saaf; dusre tab par nahi gaya.
  assert.equal(getTabData(synced.state, '7', 'daam'), undefined)
  assert.equal(getTabData(synced.state, '8', 'daam'), undefined)
  assert.match(whiteBoxLines(synced.state).join('\n'), /Band tab ka kaam/)
})

test('dusre tab ka result/data galat jagah kabhi nahi jata', () => {
  let state = started()
  state = putTabData(state, '7', 'daam', 14999).state
  assert.equal(getTabData(state, '7', 'daam'), 14999)
  assert.equal(getTabData(state, '8', 'daam'), undefined)
  const foreign = finishStep(state, 'step-1', {
    tabId: '8', documentId: 'document-a', success: true,
  })
  assert.equal(foreign.ok, false)
  assert.match(foreign.message, /dusre tab\/page se aaya/)
  assert.equal(foreign.state.steps[0].status, 'active')
  const own = finishStep(state, 'step-1', {
    tabId: '7', documentId: 'document-a', success: true,
  })
  assert.equal(own.ok, true)
  assert.equal(own.state.steps[0].status, 'done')
  // Khatm kaam dobara nahi likha jata.
  assert.equal(finishStep(own.state, 'step-1', {
    tabId: '7', documentId: 'document-a', success: false,
  }).ok, false)
})

test('haath se tab badla ho to taaza list hi sach hai', () => {
  const state = started()
  const manual = tabs.map((tab) => ({ ...tab, isActive: tab.id === '9' }))
  const synced = syncTabs(state, manual)
  assert.equal(synced.state.activeTabId, '9')
  // Chal raha kaam apne tab par hi rehta hai, saath nahi ghumta.
  assert.equal(synced.state.steps[0].tabId, '7')
  assert.equal(synced.state.steps[0].status, 'active')
})

test('anjaana op mana hai, kuch nahi hota', () => {
  const state = started()
  const result = applyTabWorkOp(state, { op: 'band_karo' as never })
  assert.equal(result.ok, false)
  assert.equal(result.state.steps[0].status, 'active')
  assert.ok(result.white_box.length > 0)
})

// Extension worker fixture: asal Chrome nahi hai, nakli api hai —
// live browser NOT VERIFIED, ye sirf dhaanche ka proof hai.
function workerFixture() {
  const state = {
    tabs: [
      { id: 7, title: 'Amazon', url: 'https://www.amazon.in/s?k=phone', active: true, windowId: 1, status: 'complete' },
      { id: 8, title: 'Flipkart', url: 'https://www.flipkart.com/search?q=phone', active: false, windowId: 1, status: 'complete' },
    ],
  }
  const values: Record<string, unknown> = {}
  const api = {
    runtime: { getURL: () => 'chrome-extension://ours/' },
    storage: { session: { setAccessLevel: async () => {}, get: async (key: string) => ({ [key]: structuredClone(values[key]) }), set: async (data: object) => { Object.assign(values, structuredClone(data)) }, remove: async (key: string) => { delete values[key] } } },
    tabs: {
      query: async () => state.tabs.map((tab) => ({ ...tab })),
      get: async (id: number) => state.tabs.find((tab) => tab.id === id),
      update: async () => {},
    },
    windows: { get: async () => ({ focused: true }) },
    webNavigation: { getFrame: async () => ({ documentId: 'd0' }) },
    scripting: { executeScript: async () => [{ frameId: 0, documentId: 'd0', result: true }] },
  } as unknown as typeof chrome
  return { state, worker: createExtensionController(api) }
}

test('extension worker: tab list, kaam bandhna, band tab par imaandaar fail', async () => {
  const f = workerFixture()
  const listed = await f.worker.handle('tabs', null) as {
    tabs: TabInfo[]; activeTabId: string; white_box: string[]
  }
  assert.equal(listed.tabs.length, 2)
  assert.equal(listed.activeTabId, '7')
  assert.match(listed.white_box.join('\n'), /2 tab khule hain/)

  const begun = await f.worker.handle('tabWork', {
    op: 'start', stepId: 'w1', label: 'Daam dekho', tabId: '7',
    documentId: 'document-d0', url: 'https://www.amazon.in/s?k=phone',
  }) as { ok: boolean; white_box: string[] }
  assert.equal(begun.ok, true)
  assert.match(begun.white_box.join('\n'), /chal raha: Daam dekho/)

  // Tab badalna yahan se jhootha nahi hoga; guarded raasta alag hai.
  const fakeSwitch = await f.worker.handle('tabWork', { op: 'switch', tabId: '8' }) as { ok: boolean }
  assert.equal(fakeSwitch.ok, false)

  // Tab band: agli list par kaam fail dikhega, ho gaya nahi.
  f.state.tabs = f.state.tabs.filter((tab) => tab.id !== 7)
  f.state.tabs[0].active = true
  const after = await f.worker.handle('tabs', null) as {
    steps: { status: string; note: string }[]; white_box: string[]
  }
  assert.equal(after.steps[0].status, 'failed')
  assert.match(after.steps[0].note, /tab band ho gaya/)
})
