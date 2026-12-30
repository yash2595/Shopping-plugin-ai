import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  PendingActionPoller, POLL_IDLE_MAX_MS,
  type PendingActionApi, type PendingActionHost,
} from '../src/services/pendingActionRunner.ts'
import { ShoppingApiClient, ApiError } from '../src/services/apiClient.ts'
import {
  readPageStateInPage, scrollToReviewsInPage, captureReviewsInPage,
  clickLoadMoreReviewsInPage, captureDoctorsInPage, type PageActionKind,
} from '../src/utils/pageActions.ts'
import {
  brainSourceLabel, memoryUsedLabel, waitingConfirmationStep,
  WORKFLOW_STATUS_LABELS, WORKFLOW_STEP_STATUS_LABELS,
  type BrainRouteResponse, type PendingActionRead, type PendingActionReport,
  type WorkflowRead,
} from '../src/types/workflow.ts'
import type { LedgerEntry } from '../src/skills/saarthiSkills.ts'
import { parseFixture, withFixture, type MiniWindow } from './fixtures/miniDom.ts'

const fixture = (name: string) => readFileSync(new URL(`./fixtures/${name}`, import.meta.url), 'utf8')
const SEARCH_URL = 'https://www.amazon.in/s?k=headphones'
const PRODUCT_URL = 'https://www.amazon.in/Fixture-Headphones-One/dp/B0FIXTURE1'
const WORKFLOW_ID = '11111111-1111-4111-8111-111111111111'

/** Haath se chalne wali ghadi: polling delays exact gin sakte hain. */
function fakeClock(start = Date.parse('2026-12-21T10:00:00Z')) {
  let now = start
  let seq = 0
  const timers: Array<{ id: number; at: number; fn: () => void }> = []
  const flush = async () => {
    for (let i = 0; i < 40; i++) await Promise.resolve()
  }
  return {
    now: () => now,
    iso: (offsetMs = 0) => new Date(now + offsetMs).toISOString(),
    setTimer: (fn: () => void, ms: number) => {
      const timer = { id: ++seq, at: now + ms, fn }
      timers.push(timer)
      return timer
    },
    clearTimer: (handle: unknown) => {
      const index = timers.findIndex((timer) => timer === handle)
      if (index >= 0) timers.splice(index, 1)
    },
    advance: async (ms: number) => {
      const target = now + ms
      for (;;) {
        const due = timers.filter((timer) => timer.at <= target)
          .sort((a, b) => a.at - b.at || a.id - b.id)[0]
        if (!due) break
        timers.splice(timers.indexOf(due), 1)
        now = due.at
        due.fn()
        await flush()
      }
      now = target
      await flush()
    },
    flush,
  }
}

function workflowRead(overrides: Partial<WorkflowRead> = {}): WorkflowRead {
  return {
    id: WORKFLOW_ID,
    workflow_key: 'wf-fixture',
    skill: 'shopping',
    intent: 'open_offer',
    goal: 'Pehla product kholo, reviews padho',
    status: 'running',
    version: 3,
    heard: 'Pehla product kholo, reviews padho',
    understood: 'Samajh gaya — product kholke reviews padhne hain.',
    steps: [],
    records: [],
    pending_actions: [],
    created_at: '2026-12-21T10:00:00Z',
    updated_at: '2026-12-21T10:00:00Z',
    ...overrides,
  }
}

function pendingAction(
  clock: ReturnType<typeof fakeClock>,
  overrides: Partial<PendingActionRead>,
): PendingActionRead {
  return {
    id: '22222222-2222-4222-8222-222222222222',
    workflow_id: WORKFLOW_ID,
    step_id: 'open_offer',
    tool: 'open_offer',
    status: 'pending',
    command: { action: 'open_offer', offer_index: 0, title: 'Fixture Headphones One', url: PRODUCT_URL },
    expires_at: clock.iso(30 * 60_000),
    created_at: clock.iso(),
    ...overrides,
  }
}

/** Fixture pages par chalne wala visible-browser host (live site NOT VERIFIED). */
function fixtureHost() {
  const pages: Record<string, MiniWindow> = {
    [SEARCH_URL]: parseFixture(fixture('search-results.html'), SEARCH_URL),
    [PRODUCT_URL]: parseFixture(fixture('product-reviews.html'), PRODUCT_URL),
  }
  let currentUrl = SEARCH_URL
  const navigations: string[] = []
  const pageActionKinds: PageActionKind[] = []
  const host: PendingActionHost = {
    available: true,
    observe: async () => ({ tabId: 'tab-1', url: currentUrl, target: { document_id: 'doc-1' } }),
    openResult: async () => ({ success: false, message: 'pending flow navigate use karta hai' }),
    scroll: async () => ({ success: false, message: 'scroll nahi' }),
    navigate: async (url) => {
      navigations.push(url)
      if (pages[url] || url.startsWith('https://www.google.com/maps/')) {
        if (url.startsWith('https://www.google.com/maps/')) {
          pages[url] = parseFixture(fixture('doctor-maps.html'), url)
        }
        currentUrl = url
        return { success: true, message: 'Page khul gaya.' }
      }
      return { success: false, message: 'Page nahi khula.' }
    },
    pageAction: async (kind: PageActionKind) => {
      pageActionKinds.push(kind)
      const page = pages[currentUrl]
      if (!page) return { success: false, error: 'Is page par reader nahi hai.' }
      return withFixture(page, () => {
        if (kind === 'page_state') return { success: true, state: readPageStateInPage() }
        if (kind === 'scroll_to_reviews') {
          const result = scrollToReviewsInPage()
          return { success: true, found: result.found, label: result.label, state: readPageStateInPage() }
        }
        if (kind === 'capture_reviews') {
          const result = captureReviewsInPage(30)
          return { success: true, reviews: result.reviews, total_cards: result.total_cards }
        }
        if (kind === 'capture_doctors') {
          const result = captureDoctorsInPage(20)
          return { success: true, doctors: result.doctors, total_cards: result.total_cards }
        }
        const result = clickLoadMoreReviewsInPage()
        return { success: true, clicked: result.clicked, label: result.label, href: result.href }
      })
    },
    wait: async () => {},
  }
  return { host, navigations, pageActionKinds, url: () => currentUrl }
}

function makePoller(
  clock: ReturnType<typeof fakeClock>,
  api: PendingActionApi,
  host: PendingActionHost,
  extra: Partial<ConstructorParameters<typeof PendingActionPoller>[0]> = {},
) {
  const ledger: LedgerEntry[] = []
  const workflows: WorkflowRead[] = []
  const poller = new PendingActionPoller({
    api,
    host: () => host,
    emit: (entry) => ledger.push(entry),
    onWorkflow: (workflow) => workflows.push(workflow),
    enabled: () => true,
    analysisConsent: () => true,
    now: clock.now,
    setTimer: clock.setTimer,
    clearTimer: clock.clearTimer,
    wait: async () => {},
    ...extra,
  })
  return { poller, ledger, workflows }
}

test('poora chakkar: pending command aaya, executor chala, report gaya, ledger bana, resume hua', async () => {
  const clock = fakeClock()
  const { host, navigations, url } = fixtureHost()
  const commands = [
    pendingAction(clock, { id: 'a-open', step_id: 'open_offer', tool: 'open_offer' }),
    pendingAction(clock, {
      id: 'a-scroll', step_id: 'scroll_to_reviews', tool: 'scroll_to_reviews',
      command: { action: 'scroll_to_reviews', target: 'reviews_section', url: PRODUCT_URL },
    }),
    pendingAction(clock, {
      id: 'a-capture', step_id: 'capture_reviews', tool: 'capture_reviews',
      command: { action: 'capture_reviews', url: PRODUCT_URL, max_reviews: 30, fields: ['rating', 'title', 'text'] },
    }),
  ]
  const reports: Array<{ actionId: string; report: PendingActionReport }> = []
  let listCalls = 0
  let resumeCalls = 0
  const api: PendingActionApi = {
    listPendingActions: async () => { listCalls++; return commands },
    reportPendingAction: async (_workflowId, actionId, report) => {
      reports.push({ actionId, report })
      const action = commands.find((row) => row.id === actionId)!
      return { ...action, status: report.success ? 'reported' : 'failed' }
    },
    getWorkflow: async () => workflowRead({
      status: 'paused',
      steps: [{
        step_id: 'analyze_reviews', title: 'Reviews analyze karna', kind: 'tool',
        tool: 'analyze_reviews', verification: 'Verdict captured reviews par ho',
        depends_on: ['capture_reviews'], requires_confirmation: false, confirmed: false,
        status: 'pending', attempts: 0, max_retries: 2, timeout_seconds: 30,
      }],
    }),
    resumeWorkflow: async () => { resumeCalls++; return workflowRead({ status: 'done' }) },
  }
  const { poller, ledger, workflows } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)

  assert.equal(url(), PRODUCT_URL)
  assert.deepEqual(navigations, [PRODUCT_URL])
  assert.equal(reports.length, 3)
  assert.deepEqual(reports.map((row) => row.actionId), ['a-open', 'a-scroll', 'a-capture'])
  assert.equal(reports[0].report.success, true)
  assert.equal(reports[0].report.opened_url, PRODUCT_URL)
  assert.equal(reports[1].report.success, true)
  assert.equal(reports[1].report.reviews_visible, true)
  assert.equal(reports[2].report.success, true)
  // Fixture: 6 cards loaded, 1 duplicate -> 5 unique reviews exact.
  assert.equal(reports[2].report.reviews?.length, 5)
  assert.deepEqual(reports[2].report.reviews?.map((review) => review.rating), [5, 5, 4, 2, 1])
  assert.match(reports[2].report.detail || '', /seema 30/)
  assert.match(reports[2].report.detail || '', /saare reviews nahi/)
  // Displayed total ka jhootha daava nahi: loaded cards ko total nahi bola.
  assert.equal(reports[2].report.displayed_total_reviews, undefined)

  assert.equal(resumeCalls, 1)
  assert.equal(workflows.at(-1)?.status, 'done')
  const phases = ledger.map((entry) => entry.phase)
  assert.deepEqual(phases, ['doing', 'verified', 'doing', 'verified', 'doing', 'verified'])
  assert.match(ledger[0].message, /Backend se command mila/)
  assert.match(ledger[1].message, /report kar diya/)

  // Workflow done -> polling band, aage koi list call nahi.
  const callsAfterDone = listCalls
  await clock.advance(5 * 60_000)
  assert.equal(listCalls, callsAfterDone)
  assert.equal(poller.activeWorkflowId, null)
})

test('idempotent guard: wahi command dobara dikhe to execute/report dobara nahi', async () => {
  const clock = fakeClock()
  const { host, navigations } = fixtureHost()
  const command = pendingAction(clock, { id: 'a-open' })
  let reportCalls = 0
  const api: PendingActionApi = {
    // Backend report ke baad bhi (race) wahi pending dikha raha hai.
    listPendingActions: async () => [command],
    reportPendingAction: async (_w, _a, report) => {
      reportCalls++
      return { ...command, status: report.success ? 'reported' : 'failed' }
    },
    getWorkflow: async () => workflowRead({ status: 'paused', pending_actions: [command] }),
    resumeWorkflow: async () => { throw new Error('resume nahi hona chahiye') },
  }
  const { poller } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  await clock.advance(120_000)
  assert.deepEqual(navigations, [PRODUCT_URL])
  assert.equal(reportCalls, 1)
  poller.stop()
})

test('expired command execute nahi hota; backend 409 par retry nahi, ledger imaandaar', async () => {
  const clock = fakeClock()
  const { host, navigations } = fixtureHost()
  const command = pendingAction(clock, { id: 'a-expired', expires_at: clock.iso(-1_000) })
  let reportCalls = 0
  const api: PendingActionApi = {
    listPendingActions: async () => [command],
    reportPendingAction: async () => {
      reportCalls++
      throw new ApiError('Command expired hai', 409, null, 'PENDING_ACTION_EXPIRED')
    },
    getWorkflow: async () => workflowRead({ status: 'paused' }),
    resumeWorkflow: async () => workflowRead({ status: 'paused' }),
  }
  const { poller, ledger } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  assert.deepEqual(navigations, [])
  assert.equal(reportCalls, 1)
  assert.ok(ledger.some((entry) => entry.phase === 'failed' && /samay-seema khatm/.test(entry.message)))
  assert.ok(ledger.some((entry) => /409/.test(entry.message) && /dobara execute nahi/.test(entry.message)))
  poller.stop()
})

test('fail imaandaar: reviews na mile to success=false; consent band to capture nahi', async () => {
  const clock = fakeClock()
  const { host, pageActionKinds } = fixtureHost()
  const scroll = pendingAction(clock, {
    id: 'a-scroll', step_id: 'scroll_to_reviews', tool: 'scroll_to_reviews',
    command: { action: 'scroll_to_reviews', target: 'reviews_section', url: null },
  })
  const capture = pendingAction(clock, {
    id: 'a-capture', step_id: 'capture_reviews', tool: 'capture_reviews',
    command: { action: 'capture_reviews', url: PRODUCT_URL, max_reviews: 30 },
  })
  const reports: Array<{ actionId: string; report: PendingActionReport }> = []
  const api: PendingActionApi = {
    listPendingActions: async () => [scroll, capture],
    reportPendingAction: async (_w, actionId, report) => {
      reports.push({ actionId, report })
      return { ...(actionId === 'a-scroll' ? scroll : capture), status: 'failed' }
    },
    getWorkflow: async () => workflowRead({ status: 'failed' }),
    resumeWorkflow: async () => workflowRead({ status: 'failed' }),
  }
  const { poller } = makePoller(clock, api, host, { analysisConsent: () => false })
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  assert.equal(reports.length, 2)
  assert.equal(reports[0].report.success, false)
  assert.equal(reports[0].report.reviews_visible, false)
  assert.equal(reports[1].report.success, false)
  assert.match(reports[1].report.detail || '', /izaazat/)
  assert.equal(reports[1].report.reviews, undefined)
  assert.ok(!pageActionKinds.includes('capture_reviews'))
})

test('doctor_search: Maps page khulta hai, dikhe results capture hokar report hote hain', async () => {
  const clock = fakeClock()
  const { host, navigations, url } = fixtureHost()
  const command = pendingAction(clock, {
    id: 'a-doctor', step_id: 'find_doctor', tool: 'doctor_search',
    command: { action: 'doctor_search', query: 'dentist', area: 'Muzaffarnagar', max_results: 20 },
  })
  const reports: PendingActionReport[] = []
  const api: PendingActionApi = {
    listPendingActions: async () => [command],
    reportPendingAction: async (_w, _a, report) => {
      reports.push(report)
      return { ...command, status: report.success ? 'reported' : 'failed' }
    },
    getWorkflow: async () => workflowRead({ status: 'done', skill: 'doctor' }),
    resumeWorkflow: async () => workflowRead({ status: 'failed', skill: 'doctor' }),
  }
  const { poller, ledger } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  assert.equal(navigations.length, 1)
  assert.match(navigations[0], /^https:\/\/www\.google\.com\/maps\/search\/\?api=1&query=/)
  assert.match(decodeURIComponent(navigations[0]), /dentist near Muzaffarnagar/)
  assert.match(url(), /google\.com\/maps/)
  assert.equal(reports.length, 1)
  assert.equal(reports[0].success, true)
  // Fixture: 3 cards, 1 duplicate -> 2 doctors. Dusre ki rating page par
  // nahi thi, isliye null — invent nahi hui.
  assert.equal(reports[0].doctors?.length, 2)
  assert.deepEqual(reports[0].doctors?.[0], {
    name: 'Fixture Dental Clinic',
    specialty: 'Dentist',
    area: 'MG Road, Muzaffarnagar',
    rating: 4.6,
    rating_count: 128,
    distance_text: '1.2 km',
    source_url: 'https://www.google.com/maps/place/Fixture+Dental+Clinic/@29.47,77.70,17z',
  })
  assert.equal(reports[0].doctors?.[1].rating, null)
  assert.equal(reports[0].doctors?.[1].distance_text, '850 m')
  assert.match(reports[0].detail || '', /invent nahi kiya/)
  assert.ok(ledger.every((entry) => entry.skill === 'health'))
})

test('timeout: page jawab na de to samay-seema par imaandaar fail report', async () => {
  const clock = fakeClock()
  const { host } = fixtureHost()
  host.pageAction = () => new Promise(() => {})
  const command = pendingAction(clock, {
    id: 'a-scroll', step_id: 'scroll_to_reviews', tool: 'scroll_to_reviews',
    command: { action: 'scroll_to_reviews', target: 'reviews_section', url: null },
  })
  const reports: PendingActionReport[] = []
  const api: PendingActionApi = {
    listPendingActions: async () => [command],
    reportPendingAction: async (_w, _a, report) => {
      reports.push(report)
      return { ...command, status: 'failed' }
    },
    getWorkflow: async () => workflowRead({ status: 'failed' }),
    resumeWorkflow: async () => workflowRead({ status: 'failed' }),
  }
  const { poller } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  assert.equal(reports.length, 0)
  await clock.advance(61_000)
  assert.equal(reports.length, 1)
  assert.equal(reports[0].success, false)
  assert.match(reports[0].detail || '', /samay par poora nahi hua/)
})

test('report network par atke to sirf report retry, action ek hi baar', async () => {
  const clock = fakeClock()
  const { host, navigations } = fixtureHost()
  const command = pendingAction(clock, { id: 'a-open' })
  const payloads: PendingActionReport[] = []
  const api: PendingActionApi = {
    listPendingActions: async () => [command],
    reportPendingAction: async (_w, _a, report) => {
      payloads.push(report)
      if (payloads.length < 3) throw new Error('network gaya')
      return { ...command, status: 'reported' }
    },
    getWorkflow: async () => workflowRead({ status: 'done' }),
    resumeWorkflow: async () => workflowRead({ status: 'done' }),
  }
  const { poller, ledger } = makePoller(clock, api, host)
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  assert.deepEqual(navigations, [PRODUCT_URL])
  assert.equal(payloads.length, 3)
  assert.ok(payloads.every((report) => report.success && report.opened_url === PRODUCT_URL))
  assert.ok(ledger.some((entry) => entry.phase === 'verified' && /report kar diya/.test(entry.message)))
})

test('polling seema: khaali cycles par backoff 5s/10s/20s/30s cap, hidden/consent-band par band jaisa', async () => {
  const clock = fakeClock()
  const { host } = fixtureHost()
  const callTimes: number[] = []
  const api: PendingActionApi = {
    listPendingActions: async () => { callTimes.push(clock.now()); return [] },
    reportPendingAction: async () => { throw new Error('report nahi hona chahiye') },
    getWorkflow: async () => workflowRead({ status: 'running' }),
    resumeWorkflow: async () => workflowRead({ status: 'running' }),
  }
  const { poller } = makePoller(clock, api, host)
  const t0 = clock.now()
  poller.start(WORKFLOW_ID)
  await clock.advance(0)
  await clock.advance(5_000)
  await clock.advance(10_000)
  await clock.advance(20_000)
  await clock.advance(30_000)
  await clock.advance(30_000)
  assert.deepEqual(callTimes.map((at) => at - t0), [0, 5_000, 15_000, 35_000, 65_000, 95_000])
  poller.stop()

  // Consent band: backend ko koi call nahi, command pending hi rehta hai.
  const clock2 = fakeClock()
  let calls2 = 0
  const api2: PendingActionApi = {
    ...api,
    listPendingActions: async () => { calls2++; return [] },
  }
  const off = makePoller(clock2, api2, host, { enabled: () => false })
  off.poller.start(WORKFLOW_ID)
  await clock2.advance(3 * POLL_IDLE_MAX_MS)
  assert.equal(calls2, 0)
  off.poller.stop()

  // Tab hidden: list call nahi.
  const clock3 = fakeClock()
  let calls3 = 0
  const api3: PendingActionApi = {
    ...api,
    listPendingActions: async () => { calls3++; return [] },
  }
  const hidden = makePoller(clock3, api3, host, { visible: () => false })
  hidden.poller.start(WORKFLOW_ID)
  await clock3.advance(3 * POLL_IDLE_MAX_MS)
  assert.equal(calls3, 0)
  hidden.poller.stop()

  // Visible browser bridge nahi (plain web): command fail-report nahi hota.
  const clock4 = fakeClock()
  let calls4 = 0
  const api4: PendingActionApi = {
    ...api,
    listPendingActions: async () => { calls4++; return [] },
  }
  const noBridge = makePoller(clock4, api4, { ...host, available: false })
  noBridge.poller.start(WORKFLOW_ID)
  await clock4.advance(3 * POLL_IDLE_MAX_MS)
  assert.equal(calls4, 0)
  noBridge.poller.stop()
})

test('apiClient contract: brain/workflow/pending exact paths, sort purana-pehle, 409 status', async () => {
  const calls: Array<{ url: string; method: string; body: unknown; cloud: string | null }> = []
  const workflow = workflowRead()
  const client = new ShoppingApiClient({
    tokenProvider: {
      get: async () => 'test-token',
      set: async () => {},
      clear: async () => {},
    },
    customFetch: async (input, init) => {
      const url = String(input)
      calls.push({
        url,
        method: init?.method || 'GET',
        body: init?.body ? JSON.parse(init.body as string) : undefined,
        cloud: new Headers(init?.headers).get('X-Shopping-Cloud-Opt-In'),
      })
      if (url.endsWith('/v1/brain/route')) {
        return Response.json({
          heard: 'ghadi dilwao', understood: 'Ghadi chahiye', route: 'shopping',
          intent: 'search', reason: 'shopping hai', confidence: 0.9,
          brain_source: 'rules_fallback', provider: 'gemini', fallback_used: true,
          fallback_reason: 'model timeout', memory_used: false, memory_count: 0,
        })
      }
      if (url.includes('/pending-actions?')) {
        // Backend naya-pehle deta hai; client purana-pehle karke dega.
        return Response.json([
          { id: 'b', workflow_id: WORKFLOW_ID, step_id: 'capture', tool: 'capture_reviews', status: 'pending', command: {}, expires_at: '2026-12-21T10:30:00Z', created_at: '2026-12-21T10:00:02Z' },
          { id: 'a', workflow_id: WORKFLOW_ID, step_id: 'open', tool: 'open_offer', status: 'pending', command: {}, expires_at: '2026-12-21T10:30:00Z', created_at: '2026-12-21T10:00:01Z' },
        ])
      }
      if (url.includes('/report')) {
        return Response.json({ id: 'a', workflow_id: WORKFLOW_ID, step_id: 'open', tool: 'open_offer', status: 'reported', command: {}, expires_at: '2026-12-21T10:30:00Z', created_at: '2026-12-21T10:00:01Z' })
      }
      if (url.endsWith('/v1/workflows') && init?.method === 'POST') return Response.json(workflow, { status: 201 })
      if (url.includes('/v1/workflows?')) return Response.json([workflow])
      return Response.json(workflow)
    },
  })

  const route = await client.routeBrain('ghadi dilwao', 'shopping')
  assert.equal(route.brain_source, 'rules_fallback')
  assert.deepEqual(calls[0].body, { message: 'ghadi dilwao', active_flow: 'shopping' })
  assert.equal(calls[0].cloud, null)
  client.setCloudFallbackConsent(true)
  await client.routeBrain('ghadi dilwao')
  assert.equal(calls[1].cloud, 'true')
  assert.deepEqual(calls[1].body, { message: 'ghadi dilwao' })
  client.setCloudFallbackConsent(false)

  await client.createWorkflow({ goal: 'ghadi dilwao', skill: 'shopping', intent: 'search', understood: 'Ghadi chahiye' })
  assert.ok(calls.at(-1)!.url.endsWith('/v1/workflows'))
  assert.equal(calls.at(-1)!.method, 'POST')
  await client.listWorkflows(10)
  assert.ok(calls.at(-1)!.url.endsWith('/v1/workflows?limit=10'))
  await client.getWorkflow(WORKFLOW_ID)
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}`))
  await client.runWorkflow(WORKFLOW_ID)
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}/run`))
  await client.confirmWorkflowStep(WORKFLOW_ID, 'dangerous', false)
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}/confirm`))
  assert.deepEqual(calls.at(-1)!.body, { step_id: 'dangerous', approved: false })
  await client.cancelWorkflow(WORKFLOW_ID)
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}/cancel`))

  const pending = await client.listPendingActions(WORKFLOW_ID)
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}/pending-actions?only_pending=true`))
  assert.deepEqual(pending.map((row) => row.id), ['a', 'b'])

  const saved = await client.reportPendingAction(WORKFLOW_ID, 'a', { success: true, opened_url: PRODUCT_URL })
  assert.ok(calls.at(-1)!.url.endsWith(`/v1/workflows/${WORKFLOW_ID}/pending-actions/a/report`))
  assert.deepEqual(calls.at(-1)!.body, { success: true, opened_url: PRODUCT_URL })
  assert.equal(saved.status, 'reported')

  const conflict = new ShoppingApiClient({
    tokenProvider: { get: async () => 'test-token', set: async () => {}, clear: async () => {} },
    customFetch: async () => Response.json(
      { error: { code: 'PENDING_ACTION_EXPIRED', message: 'Command expired hai' } },
      { status: 409 },
    ),
  })
  await assert.rejects(
    conflict.reportPendingAction(WORKFLOW_ID, 'a', { success: false }),
    (error: unknown) => error instanceof ApiError && error.statusCode === 409,
  )
})

test('labels imaandaar: rules ko model nahi, memory false to saaf false, gate step milta hai', () => {
  const base: BrainRouteResponse = {
    heard: 'ghadi dilwao', understood: 'Ghadi chahiye', route: 'shopping',
    intent: 'search', reason: '', confidence: 0.8,
    brain_source: 'rules_fallback', memory_used: false, memory_count: 0,
  }
  assert.match(brainSourceLabel(base), /rules se samjha/)
  assert.match(brainSourceLabel(base), /model ka daava nahi/)
  assert.match(brainSourceLabel({ ...base, brain_source: 'model', provider: 'gemini' }), /Asli AI model/)
  assert.match(brainSourceLabel({ ...base, brain_source: 'emergency_rules' }), /Emergency/)
  assert.match(memoryUsedLabel(base), /istemal nahi hui/)
  assert.match(memoryUsedLabel({ ...base, memory_used: true, memory_count: 2 }), /2 purani baatein/)
  assert.equal(WORKFLOW_STATUS_LABELS.waiting_confirmation, 'Aapki haan/na par ruka hai')
  assert.equal(WORKFLOW_STEP_STATUS_LABELS.pending, 'Baaki hai')

  const gated = workflowRead({
    status: 'waiting_confirmation',
    steps: [{
      step_id: 'dangerous', title: 'Cart me daalna (proposal)', kind: 'dangerous_proposal',
      tool: 'add_to_cart', verification: 'Haan mile', depends_on: [],
      dangerous_action: 'add_to_cart', requires_confirmation: true, confirmed: false,
      status: 'waiting_confirmation', attempts: 0, max_retries: 2, timeout_seconds: 30,
    }],
  })
  assert.equal(waitingConfirmationStep(gated)?.step_id, 'dangerous')
  assert.equal(waitingConfirmationStep(workflowRead()), null)
})
