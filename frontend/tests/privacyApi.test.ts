import { test, describe } from 'node:test'
import assert from 'node:assert'
import {
  ShoppingApiClient,
  ApiError,
  AuthError,
  type TokenProvider,
} from '../src/services/apiClient.ts'
import {
  ACCOUNT_DELETE_CONFIRMATION,
  brainModeLabel,
  consentActionLabel,
  consentTypeLabel,
  exportFilenameFromContentDisposition,
  isMockBrain,
  memoryKindLabel,
  type HealthRead,
} from '../src/types/privacy.ts'

const TOKEN = 'existing-token'

interface RecordedCall {
  url: string
  method: string
  auth: string | null
  contentType: string | null
  body: string | undefined
}

function harness(
  handler: (call: RecordedCall) => Response | Promise<Response>,
  token: string | null = TOKEN,
) {
  const calls: RecordedCall[] = []
  let clears = 0
  const tokenProvider: TokenProvider = {
    get: async () => token,
    set: async () => { throw new Error('privacy methods must never register/set a token') },
    clear: async () => { clears++ },
  }
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider,
    customFetch: async (input, init) => {
      const headers = new Headers(init?.headers)
      const call: RecordedCall = {
        url: String(input),
        method: init?.method || 'GET',
        auth: headers.get('Authorization'),
        contentType: headers.get('Content-Type'),
        body: typeof init?.body === 'string' ? init.body : undefined,
      }
      calls.push(call)
      return handler(call)
    },
  })
  return { client, calls, clears: () => clears }
}

const exportPayload = {
  export_format_version: 1,
  exported_at: '2026-12-21T05:00:00+00:00',
  profile: { id: 'u-1', is_anonymous: false, created_at: '2026-12-01T00:00:00+00:00' },
  memory_consent: { memory_enabled: true, consented_at: null, updated_at: null },
  limits: { max_rows_per_section: 25, max_text_chars_per_field: 20000 },
  truncated_sections: ['messages'],
  sections: {
    messages: { items: [{ id: 'm-1' }], total: 900, returned: 1, truncated: true },
    memories: { items: [], total: 0, returned: 0, truncated: false },
  },
  notes: ['Only your own account data is included.'],
}

describe('privacy/memory apiClient', () => {
  test('exportOwnData: auth, limit, filename parse, truncated flags, blob/text', async () => {
    const { client, calls } = harness(() => new Response(JSON.stringify(exportPayload), {
      status: 200,
      headers: {
        'Content-Type': 'application/json',
        'Content-Disposition': 'attachment; filename="vaani-data-export-20261221.json"',
        'Cache-Control': 'no-store',
      },
    }))
    const result = await client.exportOwnData(25)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, 'http://backend.test/v1/privacy/export?limit=25')
    assert.equal(calls[0].method, 'GET')
    assert.equal(calls[0].auth, `Bearer ${TOKEN}`)
    assert.equal(calls[0].body, undefined)
    assert.equal(result.filename, 'vaani-data-export-20261221.json')
    assert.equal(result.hasTruncatedSections, true)
    assert.deepEqual(result.truncatedSections, ['messages'])
    assert.equal(result.data.sections.messages.truncated, true)
    assert.equal(result.data.sections.messages.total, 900)
    assert.equal(result.data.limits.max_rows_per_section, 25)
    assert.deepEqual(JSON.parse(result.text), exportPayload)
    assert.deepEqual(JSON.parse(await result.blob.text()), exportPayload)
    assert.match(result.blob.type, /application\/json/)
  })

  test('exportOwnData: limit cap 1..1000 aur filename fallback', async () => {
    const { client, calls } = harness(() => Response.json(exportPayload))
    const result = await client.exportOwnData(99999)
    assert.equal(calls[0].url, 'http://backend.test/v1/privacy/export?limit=1000')
    assert.match(result.filename, /^vaani-data-export-\d{8}\.json$/)
    // filename* roop + path traversal wala naam saaf hota hai
    assert.equal(
      exportFilenameFromContentDisposition("attachment; filename*=UTF-8''mera%20data.json"),
      'mera data.json')
    assert.equal(
      exportFilenameFromContentDisposition('attachment; filename="../../etc/passwd"'),
      'passwd')
    assert.equal(
      exportFilenameFromContentDisposition(null, new Date('2026-01-02T00:00:00Z')),
      'vaani-data-export-20260102.json')
  })

  test('listConsentEvents: query params, auth, page shape', async () => {
    const page = {
      items: [{
        id: 'e-1', consent_type: 'memory', action: 'revoked',
        previous_enabled: true, new_enabled: false, delete_existing: true,
        deleted_count: 3, source: 'settings', policy_version: 'v1',
        created_at: '2026-12-21T05:00:00+00:00',
      }],
      total: 7, limit: 10, offset: 20, has_more: false,
    }
    const { client, calls } = harness(() => Response.json(page))
    const result = await client.listConsentEvents(
      { limit: 10, offset: 20, consentType: 'memory' })
    assert.equal(
      calls[0].url,
      'http://backend.test/v1/privacy/consent-events?limit=10&offset=20&consent_type=memory')
    assert.equal(calls[0].method, 'GET')
    assert.equal(calls[0].auth, `Bearer ${TOKEN}`)
    assert.deepEqual(result, page)
    await client.listConsentEvents()
    assert.equal(
      calls[1].url,
      'http://backend.test/v1/privacy/consent-events?limit=50&offset=0')
  })

  test('deleteAccount: galat confirmation par fetch hi nahi hoti', async () => {
    const { client, calls } = harness(() => { throw new Error('fetch nahi honi chahiye') })
    for (const wrong of ['', 'delete_my_account', 'DELETE', ' DELETE_MY_ACCOUNT ']) {
      await assert.rejects(client.deleteAccount(wrong), (err: unknown) => {
        assert.ok(err instanceof ApiError)
        assert.equal((err as ApiError).statusCode, 422)
        return true
      })
    }
    assert.equal(calls.length, 0)
  })

  test('deleteAccount: DELETE with exact body, result, token clear', async () => {
    const body = {
      deleted: true,
      deleted_counts: { users: 1, messages: 12 },
      external_identity_provider_account_deleted: false,
      notice: 'External provider account not deleted.',
    }
    const { client, calls, clears } = harness(() => Response.json(body))
    const result = await client.deleteAccount(ACCOUNT_DELETE_CONFIRMATION)
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, 'http://backend.test/v1/privacy/account')
    assert.equal(calls[0].method, 'DELETE')
    assert.equal(calls[0].auth, `Bearer ${TOKEN}`)
    assert.equal(calls[0].contentType, 'application/json')
    assert.deepEqual(JSON.parse(calls[0].body as string),
      { confirmation: 'DELETE_MY_ACCOUNT' })
    assert.deepEqual(result, body)
    assert.equal(result.external_identity_provider_account_deleted, false)
    assert.equal(clears(), 1)
  })

  test('memory consent get/set: url, method, body, auth', async () => {
    const consent = {
      memory_enabled: false, consented_at: null,
      updated_at: '2026-12-21T05:00:00+00:00', deleted_memories: 4,
    }
    const { client, calls } = harness(() => Response.json(consent))
    assert.deepEqual(await client.getMemoryConsent(), consent)
    assert.equal(calls[0].url, 'http://backend.test/v1/memory/consent')
    assert.equal(calls[0].method, 'GET')
    assert.equal(calls[0].auth, `Bearer ${TOKEN}`)

    assert.deepEqual(
      await client.setMemoryConsent({ memory_enabled: false, delete_existing: true }),
      consent)
    assert.equal(calls[1].url, 'http://backend.test/v1/memory/consent')
    assert.equal(calls[1].method, 'POST')
    assert.deepEqual(JSON.parse(calls[1].body as string),
      { memory_enabled: false, delete_existing: true })

    await client.setMemoryConsent({ memory_enabled: true })
    assert.deepEqual(JSON.parse(calls[2].body as string),
      { memory_enabled: true, delete_existing: false })
  })

  test('memories list/update/delete/delete-all: url, method, body, 204', async () => {
    const memory = {
      id: 'mem-1', kind: 'preference', key: 'budget', value: '5000',
      source: 'user', created_at: '2026-12-01T00:00:00+00:00',
      updated_at: '2026-12-02T00:00:00+00:00', expires_at: null,
      last_used_at: null, pii_masked: [], replaced_keys: ['old_budget'],
    }
    const { client, calls } = harness((call) => {
      if (call.method === 'DELETE') return new Response(null, { status: 204 })
      if (call.method === 'PATCH') return Response.json(memory)
      return Response.json([memory])
    })
    assert.deepEqual(await client.listMemories(), [memory])
    assert.equal(calls[0].url, 'http://backend.test/v1/memory')
    assert.equal(calls[0].method, 'GET')

    await client.listMemories('conversation_summary')
    assert.equal(calls[1].url, 'http://backend.test/v1/memory?kind=conversation_summary')

    assert.deepEqual(
      await client.updateMemory('mem-1', { value: '6000', ttl_days: 30 }), memory)
    assert.equal(calls[2].url, 'http://backend.test/v1/memory/mem-1')
    assert.equal(calls[2].method, 'PATCH')
    assert.equal(calls[2].auth, `Bearer ${TOKEN}`)
    assert.deepEqual(JSON.parse(calls[2].body as string),
      { value: '6000', ttl_days: 30 })

    await client.deleteMemory('mem-1')
    assert.equal(calls[3].url, 'http://backend.test/v1/memory/mem-1')
    assert.equal(calls[3].method, 'DELETE')
    assert.equal(calls[3].body, undefined)

    await client.deleteAllMemories()
    assert.equal(calls[4].url, 'http://backend.test/v1/memory')
    assert.equal(calls[4].method, 'DELETE')
    assert.equal(calls.length, 5)
    assert.ok(calls.every((c) => c.auth === `Bearer ${TOKEN}`))
  })

  test('token na ho to koi privacy/memory request nahi jati (bootstrap nahi)', async () => {
    const { client, calls } = harness(
      () => { throw new Error('fetch nahi honi chahiye') }, null)
    const attempts: Array<() => Promise<unknown>> = [
      () => client.exportOwnData(),
      () => client.listConsentEvents(),
      () => client.deleteAccount(ACCOUNT_DELETE_CONFIRMATION),
      () => client.getMemoryConsent(),
      () => client.setMemoryConsent({ memory_enabled: true }),
      () => client.listMemories(),
      () => client.updateMemory('mem-1', { value: 'x' }),
      () => client.deleteMemory('mem-1'),
      () => client.deleteAllMemories(),
    ]
    for (const attempt of attempts) {
      await assert.rejects(attempt(), (err: unknown) => {
        assert.ok(err instanceof AuthError)
        assert.equal((err as ApiError).statusCode, 401)
        return true
      })
    }
    assert.equal(calls.length, 0)
  })

  test('401 -> AuthError + token clear; 422 -> ApiError status/detail ke saath', async () => {
    const unauthorized = harness(() => Response.json(
      { detail: 'bad token' }, { status: 401 }))
    await assert.rejects(unauthorized.client.getMemoryConsent(), (err: unknown) => {
      assert.ok(err instanceof AuthError)
      assert.equal((err as ApiError).statusCode, 401)
      return true
    })
    assert.equal(unauthorized.clears(), 1)

    const validation = harness(() => Response.json(
      { detail: [{ loc: ['body', 'confirmation'], msg: 'Input should be DELETE_MY_ACCOUNT' }] },
      { status: 422 }))
    await assert.rejects(
      validation.client.deleteAccount(ACCOUNT_DELETE_CONFIRMATION),
      (err: unknown) => {
        assert.ok(err instanceof ApiError)
        assert.ok(!(err instanceof AuthError))
        assert.equal((err as ApiError).statusCode, 422)
        assert.match(JSON.stringify((err as ApiError).detail), /confirmation/)
        return true
      })
    // Server ne mana kiya — account mita nahi, token clear nahi hua.
    assert.equal(validation.clears(), 0)
  })

  test('getHealth: public, bina token, brain mock label sach bolta hai', async () => {
    const health: HealthRead = {
      status: 'ok',
      ai_provider: 'mock', ai_provider_is_mock: true,
      ai_runtime_enabled: false, ai_runtime_provider: 'mock',
      ai_runtime_is_mock: false,
      brain: {
        provider: 'rules_only_demo', model: null, is_mock: true,
        is_real_model: false, configured: false,
        detail: 'Mock/demo mode', demo_mode: true, environment: 'dev',
        max_attempts: 2, timeout_seconds: 30, fallback_count: 0,
        last_fallback_reason: null, model_route_count: 0,
        rules_route_count: 5, emergency_route_count: 0,
        eval: null, live_provider_verified: false,
      },
    }
    const { client, calls } = harness(() => Response.json(health))
    const result = await client.getHealth()
    assert.equal(calls.length, 1)
    assert.equal(calls[0].url, 'http://backend.test/health')
    assert.equal(calls[0].method, 'GET')
    assert.equal(calls[0].auth, null)
    // Purana backend integrations block na de to null — juda hone ka andaza nahi.
    assert.deepEqual(result, { ...health, integrations: null })
    assert.equal(isMockBrain(result), true)
    assert.match(brainModeLabel(result), /Demo\/mock mode/)
    assert.match(brainModeLabel(result), /asli AI model band hai/)
  })

  test('brainModeLabel: asli model, adhoora setup, fallback, anjaan — sab imaandaar', () => {
    const base: HealthRead = {
      status: 'ok', ai_provider: 'gemini', ai_provider_is_mock: false,
      ai_runtime_enabled: true, ai_runtime_provider: 'chat',
      ai_runtime_is_mock: false,
      brain: {
        provider: 'gemini_chat', model: 'gemini-x', is_mock: false,
        is_real_model: true, configured: true, detail: 'ok',
        demo_mode: false, environment: 'prod', max_attempts: 2,
        timeout_seconds: 30, fallback_count: 3,
        last_fallback_reason: 'timeout', model_route_count: 10,
        rules_route_count: 3, emergency_route_count: 0,
        eval: {
          total: 155, brain_passed: 155, rules_passed: 140,
          baseline_passed: 100, scope: 'fake_provider',
          live_provider_verified: false,
        },
        live_provider_verified: false,
      },
    }
    assert.equal(isMockBrain(base), false)
    const label = brainModeLabel(base)
    assert.match(label, /Asli AI model chal raha hai \(gemini_chat · gemini-x\)/)
    assert.match(label, /Live provider abhi verified nahi hai/)
    assert.match(label, /3 baar rules fallback/)

    const unconfigured = structuredClone(base)
    unconfigured.brain!.configured = false
    unconfigured.brain!.fallback_count = 0
    assert.match(brainModeLabel(unconfigured), /setup pura nahi hai/)

    const noBrain: HealthRead = { ...base, brain: undefined }
    assert.match(brainModeLabel(noBrain), /abhi pata nahi/)
    assert.match(brainModeLabel(null), /abhi pata nahi/)
    assert.match(
      brainModeLabel({ ...noBrain, ai_provider_is_mock: true }), /Demo\/mock mode/)
  })

  test('Hinglish labels: consent type/action, memory kind', () => {
    assert.equal(consentTypeLabel('memory'), 'Yaad (memory)')
    assert.equal(consentTypeLabel('cloud_processing'), 'Cloud par processing')
    assert.equal(consentTypeLabel('page_capture'), 'Page capture')
    assert.equal(consentActionLabel('granted'), 'Izaazat di')
    assert.equal(consentActionLabel('revoked'), 'Izaazat wapas li')
    assert.equal(memoryKindLabel('preference'), 'Pasand')
    assert.equal(memoryKindLabel('conversation_summary'), 'Baaton ka summary')
  })
})
