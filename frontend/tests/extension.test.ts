import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import { createExtensionController, trustedPanel } from '../extension/worker.ts'
import { captureProduct } from '../extension/capture.ts'
import { readProductPricing, filterRenderedReviews } from '../src/utils/offerExtractor.ts'

test('manual tab changes pause the existing panel instead of reloading and losing shopping memory', () => {
  const source = readFileSync(new URL('../extension/sidepanel.tsx', import.meta.url), 'utf8')
  const a = source.indexOf('  chrome.tabs.onActivated.addListener'), b = source.indexOf('  createRoot(', a)
  const code = transformSync(source.slice(a, b), { loader: 'tsx' }).code
  const listeners: Record<string, (...args: any[]) => void> = {}, events: string[] = []
  const makeEvent = (name: string) => ({ addListener: (callback: (...args: any[]) => void) => { listeners[name] = callback } })
  new Function('chrome', 'window', 'expectedSwitch', code)(
    { tabs: { onActivated: makeEvent('active'), onRemoved: makeEvent('removed'), onCreated: makeEvent('created') } },
    { dispatchEvent: (event: Event) => events.push(event.type) }, 9,
  )
  listeners.active({ tabId: 9 })
  assert.deepEqual(events, [])
  listeners.active({ tabId: 7 }); listeners.removed(); listeners.created()
  assert.deepEqual(events, ['saarthi:browser-context-changed', 'saarthi:browser-context-changed', 'saarthi:browser-tabs-changed'])
})

test('a tab switch rechecks the document after metadata waits before any browser effect', async () => {
  const f = fixture()
  let reads = 0
  f.api.tabs.get = async () => { if (++reads === 2) f.state.document = 'changed'; return { id: 7, windowId: 1, status: 'complete' } }
  const result = await f.worker.handle('navigation', { ...command, kind: 'switch', targetTabId: '8', executionId: 'switch-stale' }) as { success: boolean }
  assert.equal(result.success, false)
  assert.equal(f.state.updates, 0)
})

test('loaded review filtering is reversible, bounded and never clicks or invents a rating sample', () => {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'document')
  let scrolls = 0
  const rows = [1, 2, 5].map((rating) => {
    const attrs = new Map<string, string>()
    return { style: { display: rating === 2 ? 'block' : '' },
      hasAttribute: (key: string) => attrs.has(key), getAttribute: (key: string) => attrs.get(key),
      setAttribute: (key: string, value: string) => attrs.set(key, value), removeAttribute: (key: string) => attrs.delete(key),
      getClientRects() { return this.style.display === 'none' ? [] : [{}] },
      querySelector: () => ({ textContent: `${rating}.0 out of 5 stars` }), scrollIntoView: () => { scrolls++ },
      click: () => { throw new Error('Filtering must not click retailer controls') },
    }
  })
  Object.defineProperty(globalThis, 'document', { configurable: true, value: { querySelectorAll: () => rows } })
  try {
    assert.equal(filterRenderedReviews(6).success, false)
    assert.equal(filterRenderedReviews(1).success, true)
    assert.deepEqual(rows.map((row) => row.style.display), ['', 'none', 'none'])
    const absent = filterRenderedReviews(3)
    assert.equal(absent.success, false)
    assert.match(absent.message, /loaded sample/)
    assert.deepEqual(rows.map((row) => row.style.display), ['', 'none', 'none'])
    assert.equal(filterRenderedReviews(2).success, true)
    assert.deepEqual(rows.map((row) => row.style.display), ['none', 'block', 'none'])
    assert.equal(filterRenderedReviews(0).success, true)
    assert.deepEqual(rows.map((row) => row.style.display), ['', 'block', ''])
    assert.equal(scrolls, 3)
  } finally {
    if (original) Object.defineProperty(globalThis, 'document', original)
    else Reflect.deleteProperty(globalThis, 'document')
  }
})

test('worker filters require consent, a supported product, a fresh document and a bounded rating', async () => {
  const f = fixture()
  const input = { skill: 'filter_reviews', document_id: 'document-d0', source_url: 'https://www.amazon.in/dp/B09V3KXJPB', expected_text: '', rating: 1 }
  await assert.rejects(f.worker.handle('highlight', input), /Shopping analysis ki izaazat/)
  await f.worker.handle('consent', true)
  await assert.rejects(f.worker.handle('highlight', input), /Saboot wala page badal gaya/)
  f.state.url = input.source_url
  await assert.rejects(f.worker.handle('highlight', { ...input, rating: 8 }), /Saboot wala page badal gaya/)
  await assert.rejects(f.worker.handle('highlight', { ...input, document_id: 'document-old' }), /Saboot wala page badal gaya/)
  assert.equal(f.state.scripts, 0)
  await f.worker.handle('highlight', input)
  assert.equal(f.state.scripts, 1)
  assert.equal(f.state.updates, 0)
})

test('scrolling at the page edge is not reported as a successful movement', async () => {
  const f = fixture()
  f.api.scripting.executeScript = async () => [{ documentId: 'd0', frameId: 0, result: false }]
  const result = await f.worker.handle('navigation', { ...command, kind: 'scroll_down', executionId: 'edge' }) as { success: boolean; message: string }
  assert.equal(result.success, false)
  assert.match(result.message, /Page nahi ghuma/)
  assert.equal(f.state.updates, 0)
})

test('Chrome product reader preserves unknown stock and rejects ambiguous visible prices', () => {
  const globals = globalThis as unknown as { document: Document; location: Location }
  const priorDocument = globals.document, priorLocation = globals.location
  try {
    globals.location = { href: 'https://www.amazon.in/dp/B09V3KXJPB' } as Location
    let visible: string | null = null
    globals.document = { title: 'Fixture phone', querySelectorAll: (selector: string) => selector === 'script[type="application/ld+json"]' ? [{ textContent: JSON.stringify({ '@type': 'Product', offers: { price: '100.00', priceCurrency: 'INR' } }) }] : [], querySelector: () => visible ? { textContent: visible } : null } as unknown as Document
    const read = captureProduct(readProductPricing())
    assert.equal(read.snapshot?.availability, 'unknown')
    assert.equal(read.snapshot?.price, '100.00')
    visible = '₹200.00'
    const conflict = captureProduct(readProductPricing())
    assert.equal(conflict.snapshot?.price, '0.00')
    assert.equal(conflict.snapshot?.currency, '')
    globals.location = { href: 'https://evil.test/dp/B09V3KXJPB' } as Location
    assert.equal(captureProduct().success, false)
  } finally { globals.document = priorDocument; globals.location = priorLocation }
})

function fixture() {
  const state = { focused: true, document: 'd0', url: 'https://www.amazon.in/s?k=phone', scripts: 0, updates: 0 }
  const values: Record<string, unknown> = {}
  const api = {
    storage: { session: { setAccessLevel: async () => {}, get: async (key: string) => ({ [key]: structuredClone(values[key]) }), set: async (data: object) => { Object.assign(values, structuredClone(data)) }, remove: async (key: string) => { delete values[key] } } },
    tabs: { query: async () => [{ id: 7, url: state.url, active: true, windowId: 1 }], get: async () => ({ id: 7, windowId: 1, status: 'complete' }), update: async (_id: number, data: { url?: string }) => { state.updates++; if (data.url) state.url = data.url; state.document = 'd1' } },
    windows: { get: async () => ({ focused: state.focused }) }, webNavigation: { getFrame: async () => ({ documentId: state.document }) },
    scripting: { executeScript: async (data: { target: { documentIds: string[] } }) => { state.scripts++; return [{ frameId: 0, documentId: data.target.documentIds[0], result: true }] } },
  } as unknown as typeof chrome
  return { state, values, api, worker: createExtensionController(api) }
}
const command = { kind: 'navigate', url: 'https://www.amazon.in/', tabId: '7', expectedUrl: 'https://www.amazon.in/s?k=phone', expectedDocumentId: 'document-d0', executionId: 'step-1' }
test('extension RPC only trusts the packaged panel, not retailer tabs or other extensions', () => {
  const sender = { id: 'ours', url: 'chrome-extension://ours/extension/sidepanel.html' }
  assert.equal(trustedPanel(sender, 'ours'), true)
  for (const bad of [{ ...sender, id: 'other' }, { ...sender, url: 'https://www.amazon.in/' }, { ...sender, tab: { id: 7 } }, { ...sender, url: sender.url + '?x=1' }]) assert.equal(trustedPanel(bad as chrome.runtime.MessageSender, 'ours'), false)
})
test('worker consent and tab guards prevent page capture before consent or on another tab', async () => {
  const f = fixture()
  await assert.rejects(f.worker.handle('capture', '7'), /Shopping analysis ki izaazat/)
  await f.worker.handle('consent', true)
  await assert.rejects(f.worker.handle('capture', '8'), /Saamne wala tab badal gaya/)
  assert.equal(f.state.scripts, 0)
})
test('Stop during the visible product highlight prevents the pending navigation', async () => {
  const f = fixture()
  const pending = f.worker.handle('navigation', { ...command, executionId: 'highlight-stop', url: 'https://www.amazon.in/dp/B09V3KXJPB' })
  await new Promise((resolve) => setTimeout(resolve, 30))
  await f.worker.handle('navigation', { ...command, kind: 'stop' })
  const result = await pending as { success: boolean; message: string }
  assert.equal(result.success, false); assert.match(result.message, /ruk gaya/)
  assert.equal(f.state.updates, 0)
})
test('worker never reads offer evidence from account or cart pages', async () => {
  const f = fixture()
  await f.worker.handle('consent', true)
  for (const path of ['/ap/signin', '/cart', '/checkout']) {
    f.state.url = 'https://www.amazon.in' + path
    await assert.rejects(f.worker.handle('offers', '7'), /Khoj wala ya pakka product page kholo/)
  }
  assert.equal(f.state.scripts, 0)
})
test('duplicate navigation shares one effect; changed body and a restarted worker cannot replay', async () => {
  const f = fixture()
  const outcomes = await Promise.all([f.worker.handle('navigation', command), f.worker.handle('navigation', command)])
  assert.ok(outcomes.every((outcome) => (outcome as { success: boolean }).success))
  assert.equal(f.state.updates, 1)
  const restarted = createExtensionController(f.api)
  assert.equal((await restarted.handle('navigation', command) as { success: boolean }).success, true)
  assert.equal(f.state.updates, 1)
  assert.equal((await restarted.handle('navigation', { ...command, url: 'https://www.flipkart.com/' }) as { success: boolean }).success, false)
  assert.equal(f.state.updates, 1)
})
test('unfocused, changed-document, private-URL and missing-execution requests never navigate', async () => {
  for (const mode of ['focus', 'document', 'url', 'identity']) {
    const f = fixture(), data = { ...command }
    if (mode === 'focus') f.state.focused = false
    if (mode === 'document') f.state.document = 'foreign'
    if (mode === 'url') data.url = 'http://127.0.0.1/admin'
    if (mode === 'identity') data.executionId = ''
    assert.equal((await f.worker.handle('navigation', data) as { success: boolean }).success, false)
    assert.equal(f.state.updates, 0)
  }
})
test('uncertain persisted work after worker restart is refused, not replayed', async () => {
  const f = fixture()
  f.values.navigationJournal = { [command.executionId]: { fingerprint: JSON.stringify(command) } }
  const outcome = await f.worker.handle('navigation', command) as { success: boolean; message: string }
  assert.equal(outcome.success, false)
  assert.match(outcome.message, /pakka nahi raha/)
  assert.equal(f.state.updates, 0)
})
test('backend bridge rejects foreign origins and never forwards caller cookies or caller bearer tokens', async () => {
  const f = fixture(), original = globalThis.fetch, calls: RequestInit[] = []
  globalThis.fetch = async (_url, init) => { calls.push(init!); return Response.json({ status: 'ok' }) }
  try {
    await f.worker.handle('setToken', 'a'.repeat(43))
    const payload = { url: 'https://evil.test/v1/auth/usage', method: 'GET', headers: { Cookie: 'private', Authorization: 'Bearer attacker' } }
    await assert.rejects(f.worker.handle('backend', payload), /Backend wali baat sahi nahi lagi/)
    await f.worker.handle('backend', { ...payload, headers: { ...payload.headers, 'X-Shopping-Cloud-Opt-In': 'true', 'X-Other-Secret': 'ignored' }, url: 'http://localhost:8000/v1/auth/usage' })
    assert.deepEqual(calls[0].headers, { Accept: 'application/json', Authorization: 'Bearer ' + 'a'.repeat(43), 'x-shopping-cloud-opt-in': 'true' })
    assert.equal(calls[0].credentials, 'omit')
    assert.equal(calls[0].redirect, 'error')
  } finally { globalThis.fetch = original }
})

test('only bounded speech POST responses receive the larger audio envelope', async () => {
  const f = fixture(), original = globalThis.fetch
  let size = 1100000
  globalThis.fetch = async () => new Response('x'.repeat(size))
  const input = { url: 'http://localhost:8000/v1/ai/voice/synthesize', method: 'POST', headers: {} }
  try {
    const result = await f.worker.handle('backend', input) as { status: number; body: string }
    assert.equal(result.status, 200); assert.equal(result.body.length, size)
    await assert.rejects(f.worker.handle('backend', { ...input, method: 'GET' }), /bahut bada hai/)
    await assert.rejects(f.worker.handle('backend', { ...input, url: 'http://localhost:8000/v1/ai/analysis' }), /bahut bada hai/)
    size = 1400001
    await assert.rejects(f.worker.handle('backend', input), /bahut bada hai/)
  } finally { globalThis.fetch = original }
})
