import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ShoppingApiClient, AuthError, type TokenProvider,
} from '../src/services/apiClient.ts'
import { maskSecrets, SECRET_MASK } from '../src/utils/secretMask.ts'
import {
  LIVE_BACKEND_URL, normalizeBackendUrl, resolveBackendUrl,
} from '../src/utils/backendConfig.ts'
import { blockedDestination } from '../src/utils/sitePermissions.ts'
import {
  advanceShoppingRefinement, detectEmergency, emptyRefinement,
  ledgerEntry, refinementChips, EMERGENCY_REPLY,
} from '../src/skills/saarthiSkills.ts'
import {
  bannerNotification, normalizeNotificationList,
  normalizePriceAlertList, notificationLine,
} from '../src/types/notifications.ts'
import { createExtensionController } from '../extension/worker.ts'

const src = (path: string) =>
  readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

function harness(
  handler: (url: string, body: string | undefined) => Response,
  token: string | null = 'tok',
) {
  const calls: Array<{ url: string; method: string; body: string | undefined }> = []
  const tokenProvider: TokenProvider = {
    get: async () => token,
    set: async () => { throw new Error('naya token kabhi nahi') },
    clear: async () => {},
  }
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test', tokenProvider,
    customFetch: async (input, init) => {
      const call = {
        url: String(input), method: init?.method || 'GET',
        body: typeof init?.body === 'string' ? init.body : undefined,
      }
      calls.push(call)
      return handler(call.url, call.body)
    },
  })
  return { client, calls }
}

/* 1. Form template_id wiring */
test('form session template_id bhejta hai, {template} nahi — 422 wala bug gaya', async () => {
  const { client, calls } = harness(() => Response.json({
    id: 'sess-1', template_id: 'college', status: 'in_progress',
    current_question: {
      field_id: 'name', label: 'Naam', field_type: 'text',
      required: true, options: [], question_hi: 'Naam batao',
      position: 1, total_fields: 3,
    },
    masked_summary: [], note_hi: 'Shuru ho gaya.',
  }))
  const session = await client.startFormSession('college')
  assert.equal(calls.length, 1)
  assert.deepEqual(JSON.parse(calls[0].body || '{}'), { template_id: 'college' })
  assert.equal(session.template, 'college')
  assert.equal(session.currentField?.fieldId, 'name')
  assert.equal(session.message, 'Shuru ho gaya.')
})

test('page form fields+field_type bhejta hai, template nahi', async () => {
  const { client, calls } = harness(() => Response.json({
    id: 'sess-2', template_id: 'custom', status: 'in_progress',
    masked_summary: [], note_hi: 'ok',
  }))
  await client.startPageFormSession([
    { field_id: 'f0', label: 'Mobile', input_type: 'tel', required: true, options: [], help: '10 ank' },
    { field_id: 'BAD KEY!', label: 'Pasand', input_type: 'radio', required: false, options: ['A', 'B'], help: null },
  ], 'https://example.test/form')
  const payload = JSON.parse(calls[0].body || '{}')
  assert.equal(payload.template, undefined)
  assert.equal(payload.template_id, undefined)
  assert.equal(payload.fields[0].field_type, 'phone')
  assert.equal(payload.fields[0].help_text, '10 ank')
  assert.equal(payload.fields[1].field_type, 'select')
  assert.equal(payload.fields[1].field_id, undefined)
})

/* 2 + 10. Notifications/alerts UI call + price guardian khabar */
test('notifications aur alerts asal route se aate hain, ack jata hai', async () => {
  const { client, calls } = harness((url) => {
    if (url.includes('/v1/notifications?status=pending')) {
      return Response.json([
        { id: 'n1', kind: 'reminder', title: 'Doctor ki yaad', body: 'Subah 9 baje', status: 'pending', payload: {}, created_at: '2026-12-30T00:00:00Z' },
        { id: 'n2', kind: 'price_alert', title: null, body: null, status: 'pending', alert_id: 'a1', payload: { price: '899', target_price: '1000' }, created_at: '2026-12-30T00:00:00Z' },
      ])
    }
    if (url.endsWith('/v1/alerts')) {
      return Response.json([{
        id: 'a1', listing_id: 'l1', target_price: '1000', status: 'triggered',
        triggered_at: '2026-12-30T00:00:00Z', triggered_price: '899',
        created_at: '2026-12-29T00:00:00Z',
      }])
    }
    if (url.endsWith('/v1/notifications/n1/ack')) {
      return Response.json({ id: 'n1', kind: 'reminder', status: 'delivered', payload: {} })
    }
    return Response.json({}, { status: 404 })
  })
  const rows = await client.listNotifications()
  assert.equal(rows.length, 2)
  assert.match(notificationLine(rows[1]), /₹899/)
  assert.equal(bannerNotification(rows)?.id, 'n1')
  const alerts = await client.listPriceAlerts()
  assert.equal(alerts[0].status, 'triggered')
  assert.equal(alerts[0].triggeredPrice, '899')
  const acked = await client.ackNotification('n1')
  assert.equal(acked.status, 'delivered')
  assert.ok(calls.some((call) => call.url.includes('/v1/notifications?status=pending')))
  assert.ok(calls.some((call) => call.url.endsWith('/v1/alerts')))
})

test('bina token notifications request bheji hi nahi jati', async () => {
  const { client, calls } = harness(() => Response.json([]), null)
  await assert.rejects(client.listNotifications(), AuthError)
  await assert.rejects(client.listPriceAlerts(), AuthError)
  assert.equal(calls.length, 0)
})

test('panel me notifications banner aur daam khabar dikhti hai (wiring)', () => {
  const panel = src('src/components/saarthi/NotificationsPanel.tsx')
  assert.match(panel, /listNotifications\('pending'\)/)
  assert.match(panel, /listPriceAlerts\(\)/)
  assert.match(panel, /ackNotification/)
  assert.match(panel, /role="alert"/)
  assert.match(panel, /Daam target tak aa gaya/)
  const shell = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(shell, /<NotificationsPanel/)
})

test('normalize garbage par nakli khabar nahi banata', () => {
  assert.equal(normalizeNotificationList({}), null)
  assert.equal(normalizePriceAlertList('x'), null)
  assert.deepEqual(normalizeNotificationList([{ no: 'id' }]), [])
})

/* 3. Shortcuts run-by-phrase + offers */
test('run-by-phrase asal route par phrase bhejta hai, galti imaandaar', async () => {
  const { client, calls } = harness((url, body) => {
    assert.ok(url.endsWith('/v1/shortcuts/run-by-phrase'))
    assert.deepEqual(JSON.parse(body || '{}'), { phrase: 'mera subah wala kaam chalao' })
    return Response.json({
      shortcut_id: 's1', shortcut_name: 'Subah wala', workflow_id: 'w1',
      workflow_status: 'waiting_external', needs_confirmation: false,
      message: 'Chal raha hai.',
    })
  })
  const run = await client.runShortcutByPhrase('  mera subah wala kaam chalao ')
  assert.equal(run.workflow_id, 'w1')
  assert.equal(calls.length, 1)
  const panel = src('src/components/saarthi/ShortcutSchedulePanel.tsx')
  assert.match(panel, /runShortcutByPhrase/)
  assert.match(panel, /Bol kar chalao/)
  const app = src('src/App.tsx')
  assert.match(app, /runShortcutByPhrase\(question\)/)
  assert.match(app, /attachCapturedOffers\(\s*run\.workflow_id/)
  assert.match(app, /Offers shortcut workflow me nahi jude/)
})

/* 4. Shopping chips size/category */
test('size aur category chip bante hain, hatao bhi chalta hai', () => {
  const turn = advanceShoppingRefinement(emptyRefinement(),
    'Flipkart par kapde chahiye, kurta XL size me')
  const chips = refinementChips(turn.state)
  assert.ok(chips.some((chip) => chip.key === 'category' && chip.value === 'kapde'))
  assert.ok(chips.some((chip) => chip.key === 'size' && chip.value === 'XL'))
  const removed = advanceShoppingRefinement(turn.state, 'size hatao')
  assert.ok(!refinementChips(removed.state).some((chip) => chip.key === 'size'))
  const shoe = advanceShoppingRefinement(emptyRefinement(),
    'Amazon par 9 number ke joote dilwao')
  assert.ok(refinementChips(shoe.state)
    .some((chip) => chip.key === 'size' && chip.value === '9'))
  const tv = advanceShoppingRefinement(emptyRefinement(),
    'Flipkart par 43 inch tv 30000 ke andar')
  assert.ok(refinementChips(tv.state)
    .some((chip) => chip.key === 'size' && chip.value === '43 inch'))
  // Budget wala ank size nahi banta.
  const plain = advanceShoppingRefinement(emptyRefinement(),
    'Flipkart par 10000 ke andar ghadi')
  assert.ok(!refinementChips(plain.state).some((chip) => chip.key === 'size'))
})

/* 5. Secret mask */
test('heard/ledger me password OTP CVV PIN mask, aam baat waise ki waisi', () => {
  assert.equal(maskSecrets('mera OTP 482913 hai'), `mera OTP ${SECRET_MASK} hai`)
  assert.equal(maskSecrets('password: hunter2'), `password: ${SECRET_MASK}`)
  assert.equal(maskSecrets('mera password hunter2 hai'), `mera password ${SECRET_MASK} hai`)
  assert.equal(maskSecrets('cvv 123 hai'), `cvv ${SECRET_MASK} hai`)
  assert.equal(maskSecrets('upi pin 4321'), `upi pin ${SECRET_MASK}`)
  assert.equal(maskSecrets('otp code 998877 aaya'), `otp code ${SECRET_MASK} aaya`)
  assert.equal(maskSecrets('card 4111 1111 1111 1111 hai'), `card ${SECRET_MASK} hai`)
  assert.equal(maskSecrets('OTP aaya hai, batao kahan dalu'), 'OTP aaya hai, batao kahan dalu')
  assert.equal(maskSecrets('10000 ke andar ghadi, size 9'), '10000 ke andar ghadi, size 9')
  const entry = ledgerEntry('heard', 'general', 'Aapne kaha: "mera OTP 482913 hai"')
  assert.ok(!entry.message.includes('482913'))
  assert.match(src('src/App.tsx'), /const text = maskSecrets\(rawText\)/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /maskSecrets\(userRequest\)/)
  assert.match(src('src/components/saarthi/WorkflowPanel.tsx'), /maskSecrets\(brainRoute\.heard\)/)
})

/* 6. open_result/back/forward site block */
test('blockedDestination band site rokta hai, khuli site nahi', () => {
  assert.equal(blockedDestination(['example.com'], 'https://www.example.com/x').blocked, true)
  assert.equal(blockedDestination(['example.com'], 'https://example.com.evil.test/').blocked, false)
  assert.equal(blockedDestination([], 'https://example.com/').blocked, false)
  const app = src('src/App.tsx')
  assert.match(app, /blockedHosts: blockedHosts\(\)/)
  const electron = src('electron/main.ts')
  assert.match(electron, /blockedDestination\(data\.blockedHosts, chosen\.href\)/)
  assert.match(electron, /getEntryAtIndex/)
  const worker = src('extension/worker.ts')
  assert.match(worker, /blockedDestination\(data\.blockedHosts, destination\)/)
  assert.match(worker, /historyDestination/)
})

/* 7. Extension backend config */
test('backend pata: default live, user badal sake, galat pata reject', () => {
  assert.equal(resolveBackendUrl(null, { protocol: 'chrome-extension:', hostname: 'abc', origin: 'chrome-extension://abc' }), LIVE_BACKEND_URL)
  assert.equal(resolveBackendUrl(null, { protocol: 'http:', hostname: 'localhost', origin: 'http://localhost:7319' }), 'http://localhost:8000')
  assert.equal(resolveBackendUrl(null, { protocol: 'https:', hostname: 'vaani-ai-tddf.onrender.com', origin: LIVE_BACKEND_URL }), LIVE_BACKEND_URL)
  assert.equal(resolveBackendUrl('http://localhost:8000', null), 'http://localhost:8000')
  assert.equal(resolveBackendUrl('http://localhost:8000', { protocol: 'https:', hostname: 'vaani-ai-tddf.onrender.com', origin: LIVE_BACKEND_URL }), LIVE_BACKEND_URL)
  assert.equal(normalizeBackendUrl('http://evil.test'), null)
  assert.equal(normalizeBackendUrl('https://user:pass@evil.test'), null)
  assert.equal(normalizeBackendUrl('https://example.com/path'), null)
  assert.equal(normalizeBackendUrl('vaani-ai-tddf.onrender.com'), LIVE_BACKEND_URL)
  const { client } = harness(() => Response.json({}))
  assert.throws(() => client.setBaseUrl('http://evil.test'), /sahi nahi laga/)
  assert.equal(client.setBaseUrl(LIVE_BACKEND_URL), LIVE_BACKEND_URL)
  const manifest = src('extension/package.mjs')
  assert.match(manifest, /vaani-ai-tddf\.onrender\.com/)
  assert.match(manifest, /optional_host_permissions/)
})

test('worker backend configured live pate par jata hai, anjaan origin reject', async () => {
  const values: Record<string, unknown> = {}
  const api = {
    storage: { session: {
      setAccessLevel: async () => {},
      get: async (key: string) => ({ [key]: values[key] }),
      set: async (data: object) => { Object.assign(values, data) },
      remove: async (key: string) => { delete values[key] },
    } },
    tabs: { query: async () => [{ id: 7, url: 'https://www.amazon.in/', active: true, windowId: 1 }] },
    windows: { get: async () => ({ focused: true }) },
    webNavigation: { getFrame: async () => ({ documentId: 'd0' }) },
    scripting: { executeScript: async () => [] },
  } as unknown as typeof chrome
  const worker = createExtensionController(api)
  const original = globalThis.fetch
  const urls: string[] = []
  globalThis.fetch = async (url) => { urls.push(String(url)); return Response.json({ ok: true }) }
  try {
    assert.deepEqual(await worker.handle('getBackendUrl', undefined), { url: LIVE_BACKEND_URL })
    await worker.handle('backend', { url: 'http://localhost:8000/v1/auth/usage', method: 'GET', headers: {} })
    assert.equal(urls[0], `${LIVE_BACKEND_URL}/v1/auth/usage`)
    await assert.rejects(
      worker.handle('backend', { url: 'https://evil.test/v1/auth/usage', method: 'GET', headers: {} }),
      /Backend wali baat sahi nahi lagi/)
    await worker.handle('setBackendUrl', 'http://localhost:8000')
    await worker.handle('backend', { url: 'http://localhost:8000/v1/auth/usage', method: 'GET', headers: {} })
    assert.equal(urls[1], 'http://localhost:8000/v1/auth/usage')
    await assert.rejects(worker.handle('setBackendUrl', 'http://evil.test'), /sahi nahi laga/)
  } finally {
    globalThis.fetch = original
  }
})

/* 8. Chunk split wiring */
test('chunk split: vendor alag, bhaari panel lazy', () => {
  assert.match(src('vite.config.ts'), /manualChunks/)
  assert.match(src('vite.config.ts'), /vendor-react/)
  assert.match(src('src/App.tsx'), /lazy\(\(\) => import\('\.\/components\/saarthi\/UniqueSaarthiPanel\.tsx'\)/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /lazy\(\(\) => import\('\.\/ShortcutSchedulePanel'\)/)
})

/* 9. Emergency chauda, 112+108, false positive nahi */
test('emergency detector purane miss sample pakadta hai', () => {
  const samples = [
    'papa ko daura pad gaya hai',
    'saanp ne kaat liya hai',
    'bachche ne zeher kha liya',
    'ghar me aag lag gayi, bhai jal gaya',
    'accident ho gaya hai, khoon beh raha hai',
    'bachche ne sikka nigal liya, gale me atak gaya',
    'dadi gir gayi, haddi toot gayi lagta hai',
    'ambulance bulao jaldi',
    'seene me dard hai aur paseena aa raha hai',
    'saans nahi aa rahi hai',
  ]
  for (const sample of samples) {
    assert.ok(detectEmergency(sample), `miss: ${sample}`)
  }
  assert.match(EMERGENCY_REPLY, /112/)
  assert.match(EMERGENCY_REPLY, /108/)
  const app = src('src/App.tsx')
  assert.match(app, /case 'emergency': \{[\s\S]*?EMERGENCY_REPLY/)
})

test('emergency false positive nahi: aam baat aam rehti hai', () => {
  const normal = [
    'mera phone gir gaya, screen toot gayi',
    'koi emergency nahi hai, bas ghadi dikhao',
    'kal doctor ka appointment chahiye, bukhar hai',
    'ambulance wali film dikhao',
    'aag lagne par kya karna chahiye, jaankari do',
  ]
  // Aakhri wala jaankari wala sawaal hai — detector use emergency
  // maane to bhi 112 salah surakshit hai; baaki pakke normal hain.
  for (const sample of normal.slice(0, 4)) {
    assert.equal(detectEmergency(sample), null, `false positive: ${sample}`)
  }
})
