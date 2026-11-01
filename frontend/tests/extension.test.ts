import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createExtensionController, trustedPanel } from '../extension/worker.ts'
import { captureProduct } from '../extension/capture.ts'
import { readProductPricing } from '../src/utils/offerExtractor.ts'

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
  await assert.rejects(f.worker.handle('capture', '7'), /Allow shopping analysis/)
  await f.worker.handle('consent', true)
  await assert.rejects(f.worker.handle('capture', '8'), /active tab changed/)
  assert.equal(f.state.scripts, 0)
})
test('Stop during the visible product highlight prevents the pending navigation', async () => {
  const f = fixture()
  const pending = f.worker.handle('navigation', { ...command, executionId: 'highlight-stop', url: 'https://www.amazon.in/dp/B09V3KXJPB' })
  await new Promise((resolve) => setTimeout(resolve, 30))
  await f.worker.handle('navigation', { ...command, kind: 'stop' })
  const result = await pending as { success: boolean; message: string }
  assert.equal(result.success, false); assert.match(result.message, /stopped/)
  assert.equal(f.state.updates, 0)
})
test('worker never reads offer evidence from account or cart pages', async () => {
  const f = fixture()
  await f.worker.handle('consent', true)
  for (const path of ['/ap/signin', '/cart', '/checkout']) {
    f.state.url = 'https://www.amazon.in' + path
    await assert.rejects(f.worker.handle('offers', '7'), /search or identified product/)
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
  assert.match(outcome.message, /unconfirmed/)
  assert.equal(f.state.updates, 0)
})
test('backend bridge rejects foreign origins and never forwards caller cookies or caller bearer tokens', async () => {
  const f = fixture(), original = globalThis.fetch, calls: RequestInit[] = []
  globalThis.fetch = async (_url, init) => { calls.push(init!); return Response.json({ status: 'ok' }) }
  try {
    await f.worker.handle('setToken', 'a'.repeat(43))
    const payload = { url: 'https://evil.test/v1/auth/usage', method: 'GET', headers: { Cookie: 'private', Authorization: 'Bearer attacker' } }
    await assert.rejects(f.worker.handle('backend', payload), /Invalid backend request/)
    await f.worker.handle('backend', { ...payload, url: 'http://localhost:8000/v1/auth/usage' })
    assert.deepEqual(calls[0].headers, { Accept: 'application/json', Authorization: 'Bearer ' + 'a'.repeat(43) })
    assert.equal(calls[0].credentials, 'omit')
    assert.equal(calls[0].redirect, 'error')
  } finally { globalThis.fetch = original }
})
