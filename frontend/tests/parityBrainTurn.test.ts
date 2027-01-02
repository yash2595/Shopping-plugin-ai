import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  autoWorkflowReason, decideBrainTurn, normalizeBrainRoute, slotsLabel,
} from '../src/services/brainTurn.ts'
import {
  buyerGuideSeedFromBrain, parityActionFromBrain, parityErrorMessage,
  scheduledCreateDraft, scheduledListReply, shortcutCreateDraft,
  shortcutListReply, shortcutRunDraft,
} from '../src/utils/parityBrain.ts'
import { ShoppingApiClient, type TokenProvider } from '../src/services/apiClient.ts'
import type { BrainRouteResponse } from '../src/types/workflow.ts'

const route = (overrides: Partial<BrainRouteResponse> = {}): BrainRouteResponse =>
  normalizeBrainRoute({
    heard: 'test', understood: 'test samjha', route: 'general',
    intent: 'general_chat', reason: 'test', confidence: 0.92,
    brain_source: 'deterministic_route', ...overrides,
  } as BrainRouteResponse)

const shortcutCreate = () => route({
  route: 'shortcut', intent: 'shortcut_create',
  heard: "'subah wala' bol par news dikhane ka shortcut banao",
  dangerous_action: 'create_shortcut', requires_confirmation: true,
  slots: {
    shortcut_name: 'subah wala', trigger_phrase: 'subah wala',
    shortcut_goal: 'news dikhana',
  } as never,
})
const shortcutRun = () => route({
  route: 'shortcut', intent: 'shortcut_run',
  heard: 'mera subah wala kaam chalao',
  dangerous_action: 'run_shortcut', requires_confirmation: true,
  slots: { shortcut_phrase: 'mera subah wala kaam chalao' } as never,
})
const scheduledCreate = () => route({
  route: 'scheduled', intent: 'scheduled_create',
  heard: 'news roz subah 8 baje schedule karo',
  dangerous_action: 'create_scheduled_task', requires_confirmation: true,
  slots: {
    schedule_title: 'news', run_at: '2099-01-03T08:00:00+05:30',
    recurrence: 'daily',
  } as never,
})

test('parity decision: chhah intent apne raaste, jawab par girna band', () => {
  assert.deepEqual(decideBrainTurn(shortcutCreate()),
    { kind: 'parity', action: 'shortcut_create' })
  assert.deepEqual(decideBrainTurn(shortcutRun()),
    { kind: 'parity', action: 'shortcut_run' })
  assert.deepEqual(decideBrainTurn(route({
    route: 'shortcut', intent: 'shortcut_list',
  })), { kind: 'parity', action: 'shortcut_list' })
  assert.deepEqual(decideBrainTurn(scheduledCreate()),
    { kind: 'parity', action: 'scheduled_create' })
  assert.deepEqual(decideBrainTurn(route({
    route: 'scheduled', intent: 'scheduled_list',
  })), { kind: 'parity', action: 'scheduled_list' })
  assert.deepEqual(decideBrainTurn(route({
    route: 'buyer_guide', intent: 'buyer_guide',
    slots: { category: 'watch', budget: 50000 } as never,
  })), { kind: 'parity', action: 'buyer_guide' })
  assert.equal(parityActionFromBrain('general_chat', 'general'), null)
})

test('normalize: parity slots bache rehte hain, ledger label me dikhte hain', () => {
  const created = shortcutCreate()
  assert.equal(created.slots?.shortcut_name, 'subah wala')
  assert.equal(created.slots?.trigger_phrase, 'subah wala')
  assert.equal(created.slots?.shortcut_goal, 'news dikhana')
  assert.match(slotsLabel(created.slots)!, /shortcut kaam: news dikhana/)
  const scheduled = scheduledCreate()
  assert.equal(scheduled.slots?.schedule_title, 'news')
  assert.equal(scheduled.slots?.run_at, '2099-01-03T08:00:00+05:30')
  assert.equal(scheduled.slots?.recurrence, 'daily')
  assert.match(slotsLabel(scheduled.slots)!, /schedule kaam: news/)
  assert.equal(shortcutRun().slots?.shortcut_phrase, 'mera subah wala kaam chalao')
})

test('gate: negated/adhura/shart/mismatch/kam confidence par action nahi, sawaal', () => {
  const negated = route({
    route: 'shortcut', intent: 'shortcut_run', negated: true,
    dangerous_action: 'run_shortcut',
    slots: { shortcut_phrase: 'mera subah wala kaam chalao' } as never,
  })
  assert.equal(decideBrainTurn(negated).kind, 'negated')
  assert.equal(negated.dangerous_action, null)

  const adhuraShortcut = route({
    route: 'shortcut', intent: 'shortcut_create',
    dangerous_action: 'create_shortcut', slots: {} as never,
  })
  assert.equal(decideBrainTurn(adhuraShortcut).kind, 'clarification')
  assert.equal(adhuraShortcut.dangerous_action, null)

  const adhuraSchedule = route({
    route: 'scheduled', intent: 'scheduled_create',
    dangerous_action: 'create_scheduled_task',
    slots: { schedule_title: 'news' } as never,
  })
  const scheduleDecision = decideBrainTurn(adhuraSchedule)
  assert.equal(scheduleDecision.kind, 'clarification')
  if (scheduleDecision.kind === 'clarification') {
    assert.match(scheduleDecision.question, /kis samay/)
  }

  const shart = route({
    route: 'shortcut', intent: 'shortcut_run',
    dangerous_action: 'run_shortcut', conditions: ['baarish ho to'],
    slots: { shortcut_phrase: 'mera subah wala kaam chalao' } as never,
  })
  assert.equal(decideBrainTurn(shart).kind, 'clarification')

  const mismatch = route({
    route: 'shortcut', intent: 'shortcut_list',
    dangerous_action: 'run_shortcut',
  })
  assert.equal(decideBrainTurn(mismatch).kind, 'clarification')

  const kamPakka = route({
    route: 'scheduled', intent: 'scheduled_create', confidence: 0.4,
    dangerous_action: 'create_scheduled_task',
    slots: {
      schedule_title: 'news', run_at: '2099-01-03T08:00:00+05:30',
    } as never,
  })
  assert.equal(decideBrainTurn(kamPakka).kind, 'clarification')

  const binaCategory = route({ route: 'buyer_guide', intent: 'buyer_guide' })
  const buyerDecision = decideBrainTurn(binaCategory)
  assert.equal(buyerDecision.kind, 'clarification')
  if (buyerDecision.kind === 'clarification') {
    assert.match(buyerDecision.question, /Kis cheez ka buyer guide/)
  }
})

test('parity workflow kabhi nahi banta, plan me tool step ho tab bhi', () => {
  const plan = {
    goal: 'test', skill: 'shortcut', status: 'ready',
    steps: [
      { step_id: 'a', title: 'tool', kind: 'tool', verification: 'check', tool: 'open_offer' },
      { step_id: 'b', title: 'tool', kind: 'tool', verification: 'check', tool: 'analyze_reviews' },
    ],
  }
  assert.equal(autoWorkflowReason(route({
    route: 'shortcut', intent: 'shortcut_create',
    dangerous_action: 'create_shortcut', plan,
    slots: {
      shortcut_name: 'x', trigger_phrase: 'x', shortcut_goal: 'news',
    } as never,
  })), null)
  assert.equal(autoWorkflowReason(route({
    route: 'buyer_guide', intent: 'buyer_guide', plan,
    slots: { category: 'watch' } as never,
  })), null)
})

test('shortcut draft: backend ShortcutCreate exact shape, summary me haan gate', () => {
  const draft = shortcutCreateDraft(shortcutCreate())
  assert.ok(draft.ok)
  if (draft.ok) {
    assert.deepEqual(draft.payload, {
      name: 'subah wala', trigger_phrase: 'subah wala',
      goal: 'news dikhana', skill: 'general', intent: 'general_question',
    })
    assert.match(draft.summary, /"Haan" bolo tabhi shortcut banaungi/)
    assert.match(draft.summary, /kuch nahi banega/)
  }
  // Sirf naam mile to bol wahi, sirf bol mile to naam wahi —
  // summary me dono dikhte hain, haan usi par milti hai.
  const naamOnly = shortcutCreateDraft(route({
    route: 'shortcut', intent: 'shortcut_create',
    slots: { shortcut_name: 'subah wala', shortcut_goal: 'news' } as never,
  }))
  assert.ok(naamOnly.ok && naamOnly.payload.trigger_phrase === 'subah wala')
  const bolOnly = shortcutCreateDraft(route({
    route: 'shortcut', intent: 'shortcut_create',
    slots: { trigger_phrase: 'subah wala', shortcut_goal: 'news' } as never,
  }))
  assert.ok(bolOnly.ok && bolOnly.payload.name === 'subah wala')
  const adhura = shortcutCreateDraft(route({
    route: 'shortcut', intent: 'shortcut_create', slots: {} as never,
  }))
  assert.ok(!adhura.ok && /kuch bana nahi/.test(adhura.question))
})

test('run draft: phrase slot pehle, summary me haan gate', () => {
  const draft = shortcutRunDraft(shortcutRun(), 'mera subah wala kaam chalao')
  assert.ok(draft.ok)
  if (draft.ok) {
    assert.deepEqual(draft.payload, { phrase: 'mera subah wala kaam chalao' })
    assert.match(draft.summary, /"Haan" bolo tabhi chalaungi/)
  }
})

test('scheduled draft: backend ScheduledTaskCreate exact shape', () => {
  const draft = scheduledCreateDraft(scheduledCreate(), Date.parse('2099-01-01T00:00:00Z'))
  assert.ok(draft.ok)
  if (draft.ok) {
    assert.deepEqual(draft.payload, {
      title: 'news', run_at: '2099-01-03T02:30:00.000Z',
      recurrence: 'daily', timezone_name: 'Asia/Kolkata',
      goal: 'news', skill: 'general', intent: 'general_question',
    })
    assert.match(draft.summary, /"Haan" bolo tabhi schedule banaungi/)
    assert.match(draft.summary, /roz/)
  }
})

test('scheduled draft jaanch: beeta samay, bina timezone, monthly — sawaal, API nahi', () => {
  const now = Date.parse('2099-01-02T00:00:00Z')
  const beeta = scheduledCreateDraft(route({
    route: 'scheduled', intent: 'scheduled_create',
    slots: {
      schedule_title: 'news', run_at: '2099-01-01T08:00:00+05:30',
      recurrence: 'none',
    } as never,
  }), now)
  assert.ok(!beeta.ok && /beet chuka/.test(beeta.question))
  const binaTz = scheduledCreateDraft(route({
    route: 'scheduled', intent: 'scheduled_create',
    slots: { schedule_title: 'news', run_at: '2099-01-03T08:00:00' } as never,
  }), now)
  assert.ok(!binaTz.ok && /pakka samajh nahi/.test(binaTz.question))
  const monthly = scheduledCreateDraft(route({
    route: 'scheduled', intent: 'scheduled_create',
    slots: {
      schedule_title: 'news', run_at: '2099-01-03T08:00:00+05:30',
      recurrence: 'monthly',
    } as never,
  }), now)
  assert.ok(!monthly.ok && /nahi chalega/.test(monthly.question))
})

test('buyer guide seed: category + budget, bina category sawaal', () => {
  const seed = buyerGuideSeedFromBrain(route({
    route: 'buyer_guide', intent: 'buyer_guide',
    slots: { category: 'watch', budget: 50000 } as never,
  }), 50000)
  assert.ok(seed.ok)
  if (seed.ok) {
    assert.equal(seed.category, 'watch')
    assert.equal(seed.budgetMax, 50000)
    assert.match(seed.summary, /₹50,000/)
    assert.match(seed.summary, /invent nahi/)
  }
  const adhura = buyerGuideSeedFromBrain(
    route({ route: 'buyer_guide', intent: 'buyer_guide' }), undefined)
  assert.ok(!adhura.ok && /Kis cheez/.test(adhura.question))
})

test('list jawab: khaali imaandaar, bhari list naam/bol/samay ke saath', () => {
  assert.match(shortcutListReply([]), /koi shortcut save nahi/)
  assert.match(scheduledListReply([]), /koi kaam samay par rakha nahi/)
  const shortcutReply = shortcutListReply([{
    id: 's1', name: 'Subah wala', trigger_phrase: 'mera subah wala kaam',
    goal: 'news dikhao', skill: 'general', intent: 'general_question',
    dangerous_action: null, has_dangerous_step: false, run_count: 2,
    last_run_at: null, created_at: '2099-01-01T00:00:00Z',
    updated_at: '2099-01-01T00:00:00Z',
  }])
  assert.match(shortcutReply, /1 saved shortcut/)
  assert.match(shortcutReply, /mera subah wala kaam/)
  const scheduledReply = scheduledListReply([{
    id: 't1', title: 'news', goal: 'news', skill: 'general',
    intent: 'general_question', dangerous_action: null,
    has_dangerous_step: false, shortcut_id: null, recurrence: 'daily',
    run_at: '2099-01-03T02:30:00Z', next_run_at: '2099-01-03T02:30:00Z',
    timezone_name: 'Asia/Kolkata', status: 'active', last_run_at: null,
    last_result: null, run_count: 0,
    created_at: '2099-01-01T00:00:00Z', updated_at: '2099-01-01T00:00:00Z',
  }])
  assert.match(scheduledReply, /roz/)
  assert.match(scheduledReply, /chalu hai/)
})

test('galti wajah ke saath: 404/409/network sach bolte hain', () => {
  const notFound = Object.assign(
    new Error('Is bol par koi shortcut nahi mila.'), { statusCode: 404 })
  assert.match(parityErrorMessage(notFound, 'Shortcut chalana'),
    /koi shortcut nahi mila.*Kuch chala\/bana nahi/)
  const clash = Object.assign(
    new Error('Isi bol par pehle se ek shortcut hai.'), { statusCode: 409 })
  assert.match(parityErrorMessage(clash, 'Shortcut banana'), /pehle se/)
  const offline = Object.assign(new Error('down'), { name: 'NetworkError' })
  assert.match(parityErrorMessage(offline, 'Schedule banana'),
    /backend abhi juda nahi.*Kuch hua nahi/)
})

const tokenProvider = (): TokenProvider => ({
  get: async () => 'existing-token',
  set: async () => {},
  clear: async () => {},
})

test('apiClient: draft payload exact body se asal raasto par jata hai', async () => {
  const calls: Array<{ url: string; method?: string; body?: unknown }> = []
  const shortcutRow = {
    id: '11111111-1111-1111-1111-111111111111', name: 'subah wala',
    trigger_phrase: 'subah wala', goal: 'news dikhana', skill: 'general',
    intent: 'general_question', dangerous_action: null,
    has_dangerous_step: false, run_count: 0, last_run_at: null,
    created_at: '2099-01-01T00:00:00Z', updated_at: '2099-01-01T00:00:00Z',
  }
  const taskRow = {
    id: '22222222-2222-2222-2222-222222222222', title: 'news', goal: 'news',
    skill: 'general', intent: 'general_question', dangerous_action: null,
    has_dangerous_step: false, shortcut_id: null, recurrence: 'daily',
    run_at: '2099-01-03T02:30:00Z', next_run_at: '2099-01-03T02:30:00Z',
    timezone_name: 'Asia/Kolkata', status: 'active', last_run_at: null,
    last_result: null, run_count: 0,
    created_at: '2099-01-01T00:00:00Z', updated_at: '2099-01-01T00:00:00Z',
  }
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: tokenProvider(),
    customFetch: async (url, init) => {
      calls.push({
        url: String(url), method: init?.method,
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      })
      if (String(url).endsWith('/v1/shortcuts/run-by-phrase')) {
        return Response.json({
          shortcut_id: shortcutRow.id, shortcut_name: shortcutRow.name,
          workflow_id: '33333333-3333-3333-3333-333333333333',
          workflow_status: 'waiting_confirmation',
          needs_confirmation: true, message: 'Khatarnak kadam par ruka hai.',
        })
      }
      if (String(url).endsWith('/v1/scheduled-tasks')) return Response.json(taskRow)
      return Response.json(shortcutRow)
    },
  })
  const createDraft = shortcutCreateDraft(shortcutCreate())
  assert.ok(createDraft.ok)
  if (createDraft.ok) await client.createShortcut(createDraft.payload)
  const runDraft = shortcutRunDraft(shortcutRun(), 'mera subah wala kaam chalao')
  assert.ok(runDraft.ok)
  if (runDraft.ok) {
    const run = await client.runShortcutByPhrase(runDraft.payload.phrase)
    assert.equal(run.needs_confirmation, true)
  }
  const scheduleDraft = scheduledCreateDraft(
    scheduledCreate(), Date.parse('2099-01-01T00:00:00Z'))
  assert.ok(scheduleDraft.ok)
  if (scheduleDraft.ok) await client.createScheduledTask(scheduleDraft.payload)

  assert.deepEqual(calls.map((call) => `${call.method} ${call.url}`), [
    'POST http://backend.test/v1/shortcuts',
    'POST http://backend.test/v1/shortcuts/run-by-phrase',
    'POST http://backend.test/v1/scheduled-tasks',
  ])
  assert.deepEqual(calls[0].body, {
    name: 'subah wala', trigger_phrase: 'subah wala',
    goal: 'news dikhana', skill: 'general', intent: 'general_question',
  })
  assert.deepEqual(calls[1].body, { phrase: 'mera subah wala kaam chalao' })
  assert.deepEqual(calls[2].body, {
    title: 'news', run_at: '2099-01-03T02:30:00.000Z',
    recurrence: 'daily', timezone_name: 'Asia/Kolkata',
    goal: 'news', skill: 'general', intent: 'general_question',
  })
})

test('apiClient brain route: parity route/slots normalize hokar aate hain', async () => {
  const client = new ShoppingApiClient({
    tokenProvider: tokenProvider(),
    customFetch: async () => Response.json({
      heard: 'news roz subah 8 baje schedule karo',
      understood: 'news roz schedule karna hai',
      route: 'scheduled', intent: 'scheduled_create', reason: 'test',
      confidence: 0.92, brain_source: 'deterministic_route',
      dangerous_action: 'create_scheduled_task',
      requires_confirmation: true,
      slots: {
        schedule_title: 'news', run_at: '2099-01-03T08:00:00+05:30',
        recurrence: 'daily',
      },
      actions: [], negated: false, correction: false,
      clarification_question: null,
    }),
  })
  const brain = await client.routeBrain('news roz subah 8 baje schedule karo')
  assert.equal(brain.route, 'scheduled')
  assert.equal(brain.slots?.schedule_title, 'news')
  assert.deepEqual(decideBrainTurn(brain),
    { kind: 'parity', action: 'scheduled_create' })
})

/* Wiring: asal render live NOT VERIFIED hai, isliye source-assertion
 * se bandha hai ki dangerous API sirf haan ke baad jaati hai, boli
 * hui trigger line bhi gate se guzarti hai, aur buyer-guide seed
 * App -> BrowserShell -> SaarthiPanel -> BuyerGuidePanel tak jata hai. */
const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
const shell = readFileSync(
  new URL('../src/components/browser/BrowserShell.tsx', import.meta.url), 'utf8')
const panel = readFileSync(
  new URL('../src/components/saarthi/SaarthiPanel.tsx', import.meta.url), 'utf8')
const shortcutPanel = readFileSync(
  new URL('../src/components/saarthi/ShortcutSchedulePanel.tsx', import.meta.url), 'utf8')
const buyerPanel = readFileSync(
  new URL('../src/components/saarthi/BuyerGuidePanel.tsx', import.meta.url), 'utf8')

test('wiring: parity decision App me handle hota hai, general par nahi girta', () => {
  assert.match(app, /case 'parity':\s+await handleParityTurn\(question, decision\.action, route\)/)
  assert.match(app, /if \(await handlePendingParity\(question\)\) return/)
  const pendingAt = app.indexOf('if (await handlePendingParity(question)) return')
  const brainAt = app.indexOf('const brainTurn = await beginBrainTurn(question)')
  assert.ok(pendingAt >= 0 && brainAt > pendingAt)
})

test('wiring: dangerous API sirf haan ke baad, ek hi jagah se', () => {
  assert.equal(app.split('apiClient.createShortcut(').length - 1, 1)
  assert.equal(app.split('apiClient.createScheduledTask(').length - 1, 1)
  assert.equal(app.split('apiClient.runShortcutByPhrase(').length - 1, 1)
  const pendingStart = app.indexOf('const handlePendingParity')
  const yesAt = app.indexOf('const isYes = isYesAnswer(question)', pendingStart)
  const createAt = app.indexOf('apiClient.createShortcut(', pendingStart)
  const scheduleAt = app.indexOf('apiClient.createScheduledTask(', pendingStart)
  const runAt = app.indexOf('await executeShortcutRun(pending.payload.phrase)', pendingStart)
  assert.ok(yesAt > pendingStart && createAt > yesAt)
  assert.ok(scheduleAt > yesAt && runAt > yesAt)
  // Boli hui exact trigger line bhi pehle summary/confirmation.
  assert.match(app, /askParityConfirmation\(\s+\{ action: 'shortcut_run'/)
  assert.ok(!app.includes('spokenShortcut.name}" chala rahi hoon'))
})

test('wiring: buyer-guide seed aur panel refresh poora raasta tay karta hai', () => {
  assert.match(app, /buyerGuideSeed=\{buyerGuideSeed\}/)
  assert.match(app, /shortcutScheduleRefresh=\{shortcutScheduleRefresh\}/)
  assert.match(shell, /buyerGuideSeed=\{buyerGuideSeed\}/)
  assert.match(shell, /shortcutScheduleRefresh=\{shortcutScheduleRefresh\}/)
  assert.match(panel, /category=\{buyerGuideSeed\?\.category/)
  assert.match(panel, /refreshNonce=\{shortcutScheduleRefresh\}/)
  assert.match(panel, /scrollIntoView/)
  assert.match(shortcutPanel, /refreshNonce/)
  assert.match(buyerPanel, /Cheez: \$\{category\}/)
  assert.match(buyerPanel, /Budget: ₹\$\{budgetMax/)
})
