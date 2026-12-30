import { test } from 'node:test'
import assert from 'node:assert/strict'
import { NavigationOrchestrator, localNavigationPlan, drainRuntimeNavigation, type NavigationContext, type NavigationExecutor } from '../src/services/navigationOrchestrator.ts'
import type { BrowserCommand } from '../src/utils/browserConversation.ts'
import type { RuntimeReply, ClaimedRuntimeWork, RuntimeReceipt } from '../src/types/assistant.ts'
const tabs = [{ id: 'a', title: 'Search', url: 'https://www.google.com/' }]

test('continuing saved work never reclaims or replays an unconfirmed browser attempt', async () => {
  const initial = runtimeReply(['earlier-attempt'])
  const result = await drainRuntimeNavigation({
    getAiWork: async () => [{ dispatch_id: 'earlier-attempt', kind: 'market', status: 'claimed', version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => { throw new Error('Must not reclaim an earlier attempt') },
    submitAiReceipt: async () => { throw new Error('No new receipt without browser work') },
  }, initial, {
    alive: () => true, observe: async () => { throw new Error('No browser effect or observation required') },
    capture: async () => { throw new Error('No capture') }, navigate: async () => { throw new Error('No replay') },
  })
  assert.match(result.note!, /pakka nahi hua tha, use dobara nahi karungi/)
  assert.equal(result.reply, initial)
})

test('white-box progress precedes visits, retains each phase and settles unfinished rows on Stop', async () => {
  for (const stopDuringDetail of [false, true]) {
    const f = fixture(), initial = runtimeReply(['trace']), receipts: RuntimeReceipt[] = []
    initial.conversation_id += '-whitebox-' + stopDuringDetail
    const search = 'https://www.amazon.in/s?k=headphones', product = 'https://www.amazon.in/dp/B09V3KXJPB'
    let alive = true, reads = 0
    const activity: { message: string; id: string; status: string }[] = []
    const api = {
      getAiWork: async () => [{ dispatch_id: 'trace', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'trace', kind: 'market', claim_token: 'token', work: { url: search } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }
    await drainRuntimeNavigation(api, initial, {
      observe: f.executor.observe, alive: () => alive, capture: async () => ({ success: false }),
      progress: (message, id, status) => activity.push({ message, id, status }),
      navigate: async (url, before, id) => {
        const expected = url === search ? 'headphones' : '/dp/B09V3KXJPB'
        assert.ok(activity.some((row) => row.status === 'executing' && row.message.includes(expected)), 'Destination must be published before its browser effect')
        const result = await f.executor.execute({ kind: 'navigate', url }, before, id)
        if (stopDuringDetail && url === product) alive = false
        return result
      },
      searchOffers: async () => ({ success: true, document_id: f.context().target.document_id,
        ...(reads++ === 0 ? { candidates: [product], offers: [] } : { offers: [{ url: product }] }) }),
    })
    const latest = new Map(activity.map((row) => [row.id, row]))
    assert.equal(latest.get('trace:search')?.status, 'completed')
    assert.match(latest.get('trace:search')!.message, /headphones/)
    assert.equal(latest.get('trace:capture')?.status, 'completed')
    assert.equal(latest.get('trace:detail:1')?.status, stopDuringDetail ? 'failed' : 'completed')
    assert.ok([...latest.values()].every((row) => row.status !== 'executing'))
    assert.equal(receipts.length, stopDuringDetail ? 0 : 1)
    assert.equal(f.calls.length, 2)
  }
})
test('compound relative tab switches follow the preceding planned switch', () => {
  const openTabs = [...tabs, { id: 'b', title: 'Amazon', url: 'https://www.amazon.in/' }, { id: 'c', title: 'Flipkart', url: 'https://www.flipkart.com/' }]
  assert.deepEqual(localNavigationPlan('next tab then next tab', openTabs, 'a'), [{ kind: 'switch', tabId: 'b' }, { kind: 'switch', tabId: 'c' }])
  assert.deepEqual(localNavigationPlan('open tab 3 then previous tab', openTabs, 'a'), [{ kind: 'switch', tabId: 'c' }, { kind: 'switch', tabId: 'b' }])
  assert.equal(localNavigationPlan('open amazon then next tab then headphones search karo', openTabs, 'a'), null)
})
function fixture() {
  let context: NavigationContext = { tabId: 'a', url: 'https://www.google.com/', target: { tab_id: 7, document_id: 'd0', active: true, window_focused: true } }
  let serial = 0, stops = 0
  const calls: { command: BrowserCommand; id: string }[] = []
  const snapshots: string[] = []
  const executor: NavigationExecutor = {
    observe: async () => structuredClone(context),
    execute: async (command, _before, id) => {
      calls.push({ command, id })
      if (command.kind === 'navigate') context.url = command.url
      if (command.kind === 'open_result') context.url = 'https://www.amazon.in/dp/B09V3KXJPB'
      if (command.kind === 'switch') context.tabId = command.tabId
      if (command.kind !== 'scroll_down' && command.kind !== 'scroll_up') context.target.document_id = 'd' + ++serial
      return { success: true, message: 'native load receipt' }
    },
    stop: () => { stops++ }, changed: (run) => { snapshots.push(run.status) },
  }
  return { executor, calls, snapshots, stops: () => stops, context: () => context }
}
test('compound navigation becomes one ordered plan with inherited search site', async () => {
  assert.deepEqual(localNavigationPlan('Open Flipkart, and search headphones.', tabs, 'a'), [
    { kind: 'navigate', url: 'https://www.flipkart.com/' },
    { kind: 'navigate', url: 'https://www.flipkart.com/search?q=headphones' },
  ])
  assert.deepEqual(localNavigationPlan('फ्लिपकार्ट खोलो और हेडफोन सर्च करो', tabs, 'a'), [
    { kind: 'navigate', url: 'https://www.flipkart.com/' },
    { kind: 'navigate', url: 'https://www.flipkart.com/search?q=' + encodeURIComponent('हेडफोन') },
  ])
  const steps = localNavigationPlan('Amazon kholo aur headphones search karo phir pehla result kholo', tabs, 'a')!
  assert.equal(steps.length, 3)
  assert.deepEqual(steps[1], { kind: 'navigate', url: 'https://www.amazon.in/s?k=headphones' })
  const f = fixture(), runner = new NavigationOrchestrator()
  const run = await runner.start(steps, f.executor)
  assert.equal(run.status, 'completed')
  assert.ok(run.steps.every((step) => step.status === 'completed'))
  assert.equal(new Set(f.calls.map((call) => call.id)).size, 3)
  assert.equal(f.context().url, 'https://www.amazon.in/dp/B09V3KXJPB')
})
test('invalid or unsafe tail means no partial browser plan is executed', async () => {
  assert.equal(localNavigationPlan('open amazon then checkout', tabs, 'a'), null)
  assert.equal(localNavigationPlan('open amazon then run arbitrary javascript', tabs, 'a'), null)
  const f = fixture()
  await assert.rejects(new NavigationOrchestrator().start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'navigate', url: 'javascript:alert(1)' }], f.executor), /surakshit nahi laga/)
  assert.equal(f.calls.length, 0)
})
test('native failure stops the chain and is never retried', async () => {
  const f = fixture()
  f.executor.execute = async (command, _context, id) => { f.calls.push({ command, id }); return { success: false, message: 'DNS failed' } }
  const result = await new NavigationOrchestrator().start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'scroll_down' }], f.executor)
  assert.equal(result.status, 'failed')
  assert.equal(f.calls.length, 1)
  assert.equal(result.steps[1].status, 'pending')
})
test('pause finishes the current verified step and resume does not replay it', async () => {
  const f = fixture(), runner = new NavigationOrchestrator()
  const execute = f.executor.execute
  f.executor.execute = async (...args) => { const result = await execute(...args); if (f.calls.length === 1) runner.pause(); return result }
  const paused = await runner.start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'scroll_down' }], f.executor)
  assert.equal(paused.status, 'paused')
  assert.equal(paused.can_resume, true)
  assert.equal(f.calls.length, 1)
  const done = await runner.resume()
  assert.equal(done?.status, 'completed')
  assert.equal(f.calls.length, 2)
  assert.equal(f.calls[0].id, paused.steps[0].step_id)
})
test('focus is required before dispatch and explicit resume rechecks it', async () => {
  const f = fixture(), runner = new NavigationOrchestrator()
  f.context().target.window_focused = false
  const paused = await runner.start([{ kind: 'scroll_down' }], f.executor)
  assert.equal(paused.status, 'paused')
  assert.equal(f.calls.length, 0)
  f.context().target.window_focused = true
  assert.equal((await runner.resume())?.status, 'completed')
})
test('manual document change between steps prevents the remaining actions', async () => {
  const f = fixture(), runner = new NavigationOrchestrator()
  const observe = f.executor.observe
  let reads = 0
  f.executor.observe = async () => { if (++reads === 3) f.context().target.document_id = 'foreign-document'; return observe() }
  const run = await runner.start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'scroll_down' }], f.executor)
  assert.equal(run.status, 'paused')
  assert.equal(run.can_resume, false)
  assert.equal(f.calls.length, 1)
  await runner.resume()
  assert.equal(f.calls.length, 1)
})
test('an unverified redirect is unknown and cannot be resumed as a successful step', async () => {
  const f = fixture()
  f.executor.execute = async () => { f.context().url = 'https://attacker.test/'; f.context().target.document_id = 'redirect'; return { success: true, message: 'loaded' } }
  const runner = new NavigationOrchestrator()
  const result = await runner.start([{ kind: 'navigate', url: 'https://www.amazon.in/' }], f.executor)
  assert.equal(result.steps[0].status, 'unknown')
  assert.equal(result.can_resume, false)
})
test('Stop fences a late result and never dispatches the next step', async () => {
  const f = fixture(), runner = new NavigationOrchestrator()
  let release: () => void = () => {}, entered: () => void = () => {}
  const started = new Promise<void>((resolve) => { entered = resolve })
  f.executor.execute = async (command, _context, id) => { f.calls.push({ command, id }); entered(); await new Promise<void>((resolve) => { release = resolve }); return { success: true, message: 'late' } }
  const pending = runner.start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'scroll_down' }], f.executor)
  await started; runner.cancel(); release()
  const result = await pending
  assert.equal(result.status, 'cancelled')
  assert.equal(result.steps[0].status, 'unknown')
  assert.equal(f.calls.length, 1)
})
test('deadline expiry after a browser effect prevents completion and further dispatch', async () => {
  const f = fixture()
  let clock = 0
  const execute = f.executor.execute
  f.executor.execute = async (...args) => { const result = await execute(...args); clock = 120001; return result }
  const result = await new NavigationOrchestrator(() => clock).start([{ kind: 'navigate', url: 'https://www.amazon.in/' }, { kind: 'scroll_down' }], f.executor)
  assert.equal(result.status, 'failed')
  assert.equal(result.steps[0].status, 'unknown')
  assert.equal(f.calls.length, 1)
})
const runtimeReply = (ids: string[]): RuntimeReply => ({ conversation_id: crypto.randomUUID(), session_id: 'session', version: 3, work_ids: ids } as RuntimeReply)
test('market work enriches observed product links and fences interrupted or changed detail captures', async () => {
  for (const mode of ['ok', 'changed', 'stop', 'failed-load']) {
    const f = fixture(), initial = runtimeReply(['details']), receipts: RuntimeReceipt[] = []
    const candidate = 'https://www.amazon.in/dp/B09V3KXJPB'
    let alive = true, captures = 0
    const api = {
      getAiWork: async () => [{ dispatch_id: 'details', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'details', kind: 'market', claim_token: 'token', work: { url: 'https://www.amazon.in/s?k=phone' } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }
    await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => alive, capture: async () => ({ success: false }),
      navigate: async (url, before, id) => { const result = await f.executor.execute({ kind: 'navigate', url }, before, id); return url === candidate && mode === 'failed-load' ? { success: false, message: 'Failed' } : result },
      searchOffers: async () => {
        const document_id = f.context().target.document_id
        if (++captures === 1) return { success: true, document_id, offers: [], candidates: [candidate, 'https://evil.test/dp/B000000001'] }
        if (mode === 'changed') f.context().target.document_id = 'foreign'
        if (mode === 'stop') alive = false
        return { success: true, document_id, offers: [{ url: candidate, offer_id: 'observed-detail', shipping: null }] }
      },
    })
    assert.equal(f.calls.length, 2)
    assert.equal(new Set(f.calls.map((call) => call.id)).size, 2)
    if (mode === 'stop') assert.equal(receipts.length, 0)
    else {
      assert.equal(receipts[0].search?.status, mode === 'ok' ? 'complete' : 'blocked')
      assert.equal(receipts[0].search?.offers.length, mode === 'ok' ? 1 : 0)
    }
  }
})
test('market detail verification never opens more than three observed product pages', async () => {
  const f = fixture(), initial = runtimeReply(['bounded-details']), receipts: RuntimeReceipt[] = []
  const candidates = Array.from({ length: 5 }, (_, index) => `https://www.amazon.in/dp/B00000000${index}`)
  const api = {
    getAiWork: async () => [{ dispatch_id: 'bounded-details', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => ({ dispatch_id: 'bounded-details', kind: 'market', claim_token: 'token', work: { url: 'https://www.amazon.in/s?k=phone' } } as ClaimedRuntimeWork),
    submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
  }
  await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true, capture: async () => ({ success: false }),
    navigate: (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id),
    searchOffers: async () => ({ success: true, document_id: f.context().target.document_id, candidates, offers: [] }),
  })
  assert.equal(f.calls.length, 4)
  assert.deepEqual(f.calls.slice(1).map((call) => (call.command as { url: string }).url), candidates.slice(0, 3))
  assert.equal(receipts[0].search?.status, 'blocked')
})

test('each relevant store gets its own bounded detail checks and unverified listings never become offers', async () => {
  const f = fixture(), ids = ['store-a', 'store-b'], initial = runtimeReply(ids), receipts: RuntimeReceipt[] = []
  const searches = ['https://www.myntra.com/puma-runner?rawQuery=Puma', 'https://in.puma.com/in/en/search?q=Runner']
  const products = ['https://www.myntra.com/shoes/puma/runner/16470850/buy', 'https://in.puma.com/in/en/pd/runner/123456']
  let index = 0
  const api = {
    getAiWork: async () => [{ dispatch_id: ids[index], kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => ({ dispatch_id: ids[index], kind: 'market', claim_token: 'token', work: { url: searches[index] } } as ClaimedRuntimeWork),
    submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); index++; return { ...initial, work_ids: ids.slice(index), version: initial.version + index } },
  }
  await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true, capture: async () => ({ success: false }), navigate: async (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id),
    searchOffers: async () => ({ success: true, document_id: f.context().target.document_id, offers: [], candidates: f.context().url === searches[index] ? [products[index]] : [], listings: [{ url: products[index], title: 'Observed shoe listing', price: '2499.00', currency: 'INR', observed_at: new Date().toISOString() }] }),
  })
  assert.equal(receipts.length, 2); assert.equal(f.calls.length, 4)
  assert.ok(receipts.every((receipt) => receipt.search?.status === 'blocked' && receipt.search.offers.length === 0 && receipt.search.listings?.length === 1))
})

test('opening a new-store offer rechecks structured identity without relying on a legacy page adapter', async () => {
  for (const mode of ['match', 'wrong-size', 'changed']) {
    const f = fixture(), initial = runtimeReply(['generic-offer']), receipts: RuntimeReceipt[] = []
    const url = 'https://in.puma.com/in/en/pd/runner/123456?size=0300'
    const identity = { brand: 'Puma', model: 'Runner', condition: 'new', attributes: { size: '10', 'size system': 'UK', colour: 'black' } }
    await drainRuntimeNavigation({
      getAiWork: async () => [{ dispatch_id: 'generic-offer', kind: 'navigation' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'generic-offer', kind: 'navigation', claim_token: 'token', work: { offer: { url, identity } } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id, _dispatch, receipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }, initial, { observe: f.executor.observe, alive: () => true, capture: async () => ({ success: false }), navigate: async (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id),
      searchOffers: async () => {
        const document_id = f.context().target.document_id
        if (mode === 'changed') f.context().target.document_id = 'changed-page'
        return { success: true, document_id, offers: [{ url, identity: { ...identity, attributes: { ...identity.attributes, size: mode === 'wrong-size' ? '9' : '10' } }, snapshot_id: 'observed-snapshot', offer_id: 'observed-offer', price: '2499.00', currency: 'INR', observed_at: new Date().toISOString(), in_stock: true }] }
      },
    })
    assert.equal(receipts[0].navigation?.status, mode === 'match' ? 'opened' : 'failed')
    assert.equal(f.calls.length, 1)
  }
})
test('durable browser work is claimed, captured and acknowledged rather than ignored', async () => {
  const f = fixture(), initial = runtimeReply(['read1']), receipts: RuntimeReceipt[] = []
  const api = {
    getAiWork: async () => [{ dispatch_id: 'read1', kind: 'browser' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => ({ dispatch_id: 'read1', kind: 'browser', claim_token: 'token', work: { tool: { name: 'read_product' } } } as ClaimedRuntimeWork),
    submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, version: 4, work_ids: [] } },
  }
  const complete = await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true, navigate: async () => ({ success: true, message: '' }),
    capture: async () => ({ success: true, snapshot: { url: f.context().url, document_id: 'd0', captured_at: new Date().toISOString(), retailer: 'amazon', retailer_product_id: 'B09V3KXJPB', title: 'Observed', price: '100.00', currency: 'INR', availability: 'unknown', specs: { Battery: '5000 mAh' } } }) })
  assert.equal(complete.reply.version, 4)
  assert.equal(receipts[0].browser?.outcome, 'observed')
  assert.equal(receipts[0].browser?.product?.in_stock, null)
  assert.equal(receipts[0].browser?.product?.specs.Battery, '5000 mAh')
})
test('mutation work is failed without invoking any browser control', async () => {
  const f = fixture(), initial = runtimeReply(['mutation']), receipts: RuntimeReceipt[] = []
  const api = {
    getAiWork: async () => [{ dispatch_id: 'mutation', kind: 'browser' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => ({ dispatch_id: 'mutation', kind: 'browser', claim_token: 'token', work: { tool: { name: 'add_to_cart' } } } as ClaimedRuntimeWork),
    submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
  }
  await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true,
    navigate: async () => { throw new Error('Must not navigate') }, capture: async () => { throw new Error('Must not capture cart') } })
  assert.equal(receipts[0].browser?.error_code, 'READ_ONLY_EXECUTOR')
})

test('offer navigation acknowledges only an identity read from the actual destination specs', async () => {
  for (const hasCondition of [true, false]) {
    const f = fixture(), initial = runtimeReply(['offer']), receipts: RuntimeReceipt[] = []
    const url = 'https://www.amazon.in/dp/B09V3KXJPB'
    const api = {
      getAiWork: async () => [{ dispatch_id: 'offer', kind: 'navigation' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'offer', kind: 'navigation', claim_token: 'token', work: { offer: { url, identity: { brand: 'Example', model: 'Phone', condition: 'new', attributes: { colour: 'black' } } } } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }
    await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true,
      navigate: (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id),
      capture: async () => ({ success: true, snapshot: { url, document_id: f.context().target.document_id, captured_at: new Date().toISOString(), retailer: 'amazon', retailer_product_id: 'B09V3KXJPB', title: 'Phone', price: '100.00', currency: 'INR', availability: 'unknown', specs: { Brand: 'Example', 'Model Name': 'Phone', Colour: 'black', ...(hasCondition ? { Condition: 'new' } : {}) } } }),
    })
    assert.equal(receipts[0].navigation?.status, hasCondition ? 'opened' : 'failed')
    assert.equal(receipts[0].origin, 'https://www.amazon.in')
    if (!hasCondition) assert.equal(receipts[0].navigation?.product, undefined)
  }
})
test('search work opens its page but does not invent verified offers or a delivered total', async () => {
  const f = fixture(), initial = runtimeReply(['market']), receipts: RuntimeReceipt[] = []
  const api = {
    getAiWork: async () => [{ dispatch_id: 'market', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
    claimAiWork: async () => ({ dispatch_id: 'market', kind: 'market', claim_token: 'token', work: { url: 'https://www.flipkart.com/search?q=headphones' } } as ClaimedRuntimeWork),
    submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
  }
  const result = await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true,
    navigate: (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id), capture: async () => ({ success: false }),
  })
  assert.equal(f.calls.length, 1)
  assert.equal(receipts[0].search?.status, 'blocked')
  assert.deepEqual(receipts[0].search?.offers, [])
  assert.ok(result.note?.includes('sabse saste ka daava nahi'))
})

test('market receipts accept only capture bound to the verified search document', async () => {
  for (const changed of [false, true]) {
    const f = fixture(), initial = runtimeReply(['structured']), receipts: RuntimeReceipt[] = []
    initial.conversation_id += changed ? '-changed' : '-stable'
    const api = {
      getAiWork: async () => [{ dispatch_id: 'structured', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'structured', kind: 'market', claim_token: 'token', work: { url: 'https://www.amazon.in/s?k=phone' } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }
    await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => true,
      navigate: (url, before, id) => f.executor.execute({ kind: 'navigate', url }, before, id), capture: async () => ({ success: false }),
      searchOffers: async () => { const document_id = f.context().target.document_id; if (changed) f.context().target.document_id = 'foreign'; return { success: true, document_id, offers: [{ offer_id: 'observed', shipping: null }] } },
    })
    assert.equal(receipts[0].search?.status, changed ? 'blocked' : 'complete')
    assert.equal(receipts[0].search?.offers.length, changed ? 0 : 1)
  }
})


test('personal discovery reads actual PDP facts and terms and keeps them when exact offer metadata also exists', async () => {
  for (const mode of ['valid', 'wrong_document', 'changed_document', 'stopped']) {
    const f = fixture(), initial = runtimeReply(['personal']), receipts: RuntimeReceipt[] = []
    initial.conversation_id += '-personal-' + mode
    initial.market_result = { discovery: { query: 'phone', category: 'electronics', brand: null, preferences: { priority_camera: 'camera quality' } } } as any
    const url = 'https://www.flipkart.com/phone/p/itm123?pid=MOB123'
    let alive = true, reads = 0, captures = 0
    const api = {
      getAiWork: async () => [{ dispatch_id: 'personal', kind: 'market' as const, status: 'pending' as const, version: 3, deadline_at: '2099-01-01T00:00:00Z' }],
      claimAiWork: async () => ({ dispatch_id: 'personal', kind: 'market', claim_token: 'token', work: { url: 'https://www.flipkart.com/search?q=phone' } } as ClaimedRuntimeWork),
      submitAiReceipt: async (_id: string, _dispatch: string, receipt: RuntimeReceipt) => { receipts.push(receipt); return { ...initial, work_ids: [] } },
    }
    await drainRuntimeNavigation(api, initial, { observe: f.executor.observe, alive: () => alive,
      navigate: (destination, before, id) => f.executor.execute({ kind: 'navigate', url: destination }, before, id),
      searchOffers: async () => ({ success: true, document_id: f.context().target.document_id, ...(reads++ === 0 ? { candidates: [url], listings: [{ url, title: 'Search title', price: '19999', currency: 'INR', observed_at: new Date().toISOString() }] } : { offers: [{ url }] }) }),
      capture: async () => {
        captures++
        const document_id = f.context().target.document_id
        if (mode === 'changed_document') f.context().target.document_id = 'new-document'
        if (mode === 'stopped') alive = false
        return { success: true, snapshot: { url: url.split('?')[0], document_id: mode === 'wrong_document' ? 'old-document' : document_id, retailer: 'flipkart', retailer_product_id: 'itm123', title: 'Observed phone 6 GB', price: '18999', currency: 'INR', captured_at: new Date().toISOString(), availability: 'in_stock', specs: { 'Primary Camera': '50MP with OIS' }, offer_terms: ['10% cashback on eligible ABC cards, maximum INR 1000.'], list_price: '21999', list_price_currency: 'INR' } }
      },
    })
    assert.equal(captures, 1)
    if (mode === 'stopped') { assert.equal(receipts.length, 0); continue }
    const personal = receipts[0].search?.listings?.find((item) => item.details)
    if (mode === 'valid') {
      assert.equal(personal?.title, 'Observed phone 6 GB'); assert.equal(personal?.price, '18999')
      assert.equal(personal?.details?.specs['Primary Camera'], '50MP with OIS')
      assert.equal(personal?.details?.list_price, '21999')
      assert.match(personal!.details!.offer_terms[0], /eligible ABC/)
    } else assert.equal(personal, undefined)
  }
})
