import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  SITE_PERMISSIONS_LOCAL_NOTE, decideSiteAccess, isFinancialHost,
  normalizeSiteHost, removeSiteRule, upsertSiteRule,
} from '../src/utils/sitePermissions.ts'
import {
  BUYER_GUIDE_FEEDBACK_NOTE, BUYER_GUIDE_PRICE_WARNING, applyBuyerFeedback,
  buildBuyerGuide, clarifyingQuestions, offersFromMarketResult,
  type BuyerGuideOffer,
} from '../src/utils/buyerGuide.ts'
import {
  GENERIC_GREETING, greetingBasedOnLabel, normalizeMemoryGreeting,
} from '../src/utils/memoryGreeting.ts'
import { SAARTHI_GREETING } from '../src/skills/saarthiSkills.ts'
import { ShoppingApiClient, ApiError, AuthError, type TokenProvider } from '../src/services/apiClient.ts'
import {
  PARITY_DEFAULT_INTENT, SHORTCUT_SCHEDULE_OFFLINE_NOTE,
  formatIstTime, normalizeScheduledTaskList, normalizeShortcutList,
  normalizeSitePermissionList, scheduleRunAtIso,
} from '../src/types/parity.ts'
import type { MarketResult } from '../src/types/assistant.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

// ---- Per-site permission (A4) -------------------------------------------

test('site host saaf hota hai, galat/password/local pata reject', () => {
  assert.equal(normalizeSiteHost('https://www.Amazon.in/dp/B0123'), 'amazon.in')
  assert.equal(normalizeSiteHost('flipkart.com'), 'flipkart.com')
  assert.equal(normalizeSiteHost('https://user:pass@amazon.in/'), null)
  assert.equal(normalizeSiteHost('localhost'), null)
  assert.equal(normalizeSiteHost('192.168.1.1'), null)
  assert.equal(normalizeSiteHost('bina dot'), null)
  assert.equal(normalizeSiteHost(''), null)
})

test('site niyam: band list jeetti hai, paiso wali site allow par bhi confirm', () => {
  let rules = upsertSiteRule([], 'amazon.in', 'allow')
  rules = upsertSiteRule(rules, 'mybank.example', 'allow')
  rules = upsertSiteRule(rules, 'spam.example', 'block')
  assert.equal(decideSiteAccess(rules, 'amazon.in').outcome, 'allow')
  const bank = decideSiteAccess(rules, 'mybank.example')
  assert.equal(bank.outcome, 'confirm')
  assert.equal(bank.financial, true)
  assert.match(bank.reason, /paiso wali site/)
  assert.equal(decideSiteAccess(rules, 'spam.example').outcome, 'block')
  // Niyam na ho to pehle poochhega, chupke se nahi jayega.
  assert.equal(decideSiteAccess(rules, 'anjaan.example').outcome, 'confirm')
  assert.equal(decideSiteAccess(rules, 'galat pata').outcome, 'block')
  assert.equal(isFinancialHost('paytm.example'), true)
  assert.equal(isFinancialHost('amazon.in'), false)
})

test('site niyam badalna/hataana: ek site ek hi entry', () => {
  let rules = upsertSiteRule([], 'amazon.in', 'allow')
  rules = upsertSiteRule(rules, 'amazon.in', 'block')
  assert.equal(rules.length, 1)
  assert.equal(rules[0].mode, 'block')
  assert.deepEqual(removeSiteRule(rules, 'amazon.in'), [])
  // Local-only hone ki baat saaf likhi hai, nakli save nahi.
  assert.match(SITE_PERMISSIONS_LOCAL_NOTE, /server par save nahi hoti/)
})

// ---- Buyer guide (C5/C6/C7) ---------------------------------------------

const offer = (patch: Partial<BuyerGuideOffer>): BuyerGuideOffer => ({
  title: 'Ghadi A', price: 9000, currency: 'INR', rating: null,
  sourceUrl: 'https://www.amazon.in/dp/B012345678', storeLabel: 'amazon',
  evidence: [], observedAt: null, ...patch,
})

test('buyer guide: clarifying sawaal, khaali haalat imaandaar, keemat chetaavni', () => {
  assert.equal(clarifyingQuestions({}).length, 3)
  assert.deepEqual(clarifyingQuestions({ category: 'ghadi', budgetMax: 10000, useCase: 'roz' }), [])
  const empty = buildBuyerGuide({}, [])
  assert.deepEqual(empty.topPicks, [])
  assert.match(empty.tradeoffs, /kam se kam do/)
  assert.equal(empty.honestNote, BUYER_GUIDE_PRICE_WARNING)
  assert.match(empty.checkoutNote, /pakki haan bina kharid kabhi nahi/)
})

test('buyer guide: top picks wajah ke saath, budget se upar chhupaya nahi', () => {
  const guide = buildBuyerGuide({ category: 'ghadi', budgetMax: 10000, useCase: 'roz' }, [
    offer({ title: 'Mehngi Ghadi', price: 15000, rating: 4.8 }),
    offer({ title: 'Sasti Ghadi', price: 8000, rating: 4.2 }),
    offer({ title: 'Bina Keemat', price: 0 }),
  ])
  assert.equal(guide.allOptions.length, 2)
  assert.equal(guide.skippedWithoutEvidence, 1)
  const mehngi = guide.allOptions.find((pick) => pick.title === 'Mehngi Ghadi')!
  assert.ok(mehngi.reasons.some((reason) => reason.includes('budget se upar hai')))
  const sasti = guide.allOptions.find((pick) => pick.title === 'Sasti Ghadi')!
  assert.ok(sasti.reasons.some((reason) => reason.includes('budget ke andar hai')))
  assert.ok(sasti.reasons.some((reason) => reason.includes('rating 4.2')))
  assert.match(guide.tradeoffs, /faisla aapka/)
})

test('buyer guide feedback: pasand nahi hatata hai, aisa aur upar lata hai', () => {
  const offers = [offer({ title: 'Ghadi A', price: 9000 }), offer({ title: 'Ghadi B', price: 9500 })]
  let feedback = applyBuyerFeedback({ notInterested: [], moreLikeThis: [] }, 'Ghadi B', 'more_like_this')
  let guide = buildBuyerGuide({ category: 'ghadi', budgetMax: 10000, useCase: 'roz' }, offers, feedback)
  assert.equal(guide.topPicks[0].title, 'Ghadi B')
  feedback = applyBuyerFeedback(feedback, 'Ghadi B', 'not_interested')
  assert.deepEqual(feedback.moreLikeThis, [])
  guide = buildBuyerGuide({ category: 'ghadi', budgetMax: 10000, useCase: 'roz' }, offers, feedback)
  assert.deepEqual(guide.allOptions.map((pick) => pick.title), ['Ghadi A'])
  assert.match(BUYER_GUIDE_FEEDBACK_NOTE, /server par save karne ki koshish/)
  assert.match(BUYER_GUIDE_FEEDBACK_NOTE, /nakli save nahi/)
})

test('market result se offers: saboot wala hi, duplicate nahi, galat keemat bahar', () => {
  const result = {
    search_id: 's1', status: 'complete', message: '', speech_text: '',
    cheapest_offer_ids: [], unresolved_store_ids: [],
    recommendations: [{
      option_number: 1,
      source: { store_id: 'amazon_in', listing: { url: 'https://www.amazon.in/dp/B012345678', title: 'Ghadi A', price: '8,999', currency: 'INR', observed_at: '2026-12-28T10:00:00Z' } },
      priority_evidence: ['battery acchi hai'], tradeoffs: ['strap chhota hai'],
      advertised_saving: null, assessment: '',
    }],
    unverified_listings: [
      { store_id: 'flipkart', verification: 'identity_unverified', listing: { url: 'https://www.amazon.in/dp/B012345678', title: 'Ghadi A duplicate', price: '8999', currency: 'INR', observed_at: '2026-12-28T10:00:00Z' } },
      { store_id: 'flipkart', verification: 'identity_unverified', listing: { url: 'https://www.flipkart.com/p/itm1', title: 'Bina keemat wali', price: 'pata nahi', currency: 'INR', observed_at: '2026-12-28T10:00:00Z' } },
    ],
    observed_offers: [],
  } as unknown as MarketResult
  const { offers, skippedWithoutEvidence } = offersFromMarketResult(result)
  assert.equal(offers.length, 1)
  assert.equal(offers[0].price, 8999)
  assert.deepEqual(offers[0].evidence, ['battery acchi hai', 'strap chhota hai'])
  assert.equal(skippedWithoutEvidence, 1)
  assert.deepEqual(offersFromMarketResult(null), { offers: [], skippedWithoutEvidence: 0 })
})

// ---- Memory greeting (C3) ------------------------------------------------

test('greeting: pehchan sirf backend yaad se, consent band to aam greeting', () => {
  assert.equal(GENERIC_GREETING, SAARTHI_GREETING)
  const recognized = normalizeMemoryGreeting({
    recognized: true, memory_enabled: true,
    greeting: 'Wapas aa gaye Yash, accha laga. Batao, aaj kya karna hai?',
    based_on: ['naam'],
  })
  assert.equal(recognized?.recognized, true)
  assert.match(recognized!.greeting, /Yash/)
  assert.match(greetingBasedOnLabel(['naam'])!, /rakha hua naam/)
  // Consent band + recognized ka jhootha daava: pehchan screen par nahi jayegi.
  const off = normalizeMemoryGreeting({
    recognized: true, memory_enabled: false,
    greeting: 'Wapas aa gaye Yash', based_on: ['naam'],
  })
  assert.deepEqual(off, { recognized: false, memoryEnabled: false, consentAsked: true, greeting: GENERIC_GREETING, basedOn: [] })
  assert.equal(normalizeMemoryGreeting(null), null)
  assert.equal(normalizeMemoryGreeting({ recognized: 'haan' }), null)
  assert.equal(normalizeMemoryGreeting({ recognized: true, memory_enabled: true, greeting: '' }), null)
})

test('greeting API: maujooda token hi, token na ho to request hi nahi', async () => {
  const calls: string[] = []
  const provider = (token: string | null): TokenProvider => ({
    get: async () => token,
    set: async () => { throw new Error('greeting ke liye naya account kabhi nahi') },
    clear: async () => {},
  })
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider('existing-token'),
    customFetch: async (input) => {
      calls.push(String(input))
      return new Response(JSON.stringify({
        recognized: false, memory_enabled: false,
        greeting: 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?', based_on: [],
      }), { status: 200, headers: { 'Content-Type': 'application/json' } })
    },
  })
  const greeting = await client.getMemoryGreeting()
  assert.equal(greeting.memory_enabled, false)
  assert.deepEqual(calls, ['http://backend.test/v1/memory/greeting'])

  const noToken = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: provider(null),
    customFetch: async () => { throw new Error('request bhejni hi nahi thi') },
  })
  await assert.rejects(() => noToken.getMemoryGreeting(), AuthError)
})

// ---- Screen wiring --------------------------------------------------------

test('panel wiring: teeno hisse screen par, voice me wahi greeting line', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /<BuyerGuidePanel/)
  assert.match(panel, /<SitePermissionsPanel onRulesChanged=\{onSiteRulesChanged\} \/>/)
  assert.match(panel, /getMemoryGreeting/)
  assert.match(panel, /voice\.current\?\.start\(greetingLine\)/)
  assert.match(panel, /\{greetingLine\}/)
  const buyer = src('src/components/saarthi/BuyerGuidePanel.tsx')
  assert.match(buyer, /Pasand nahi/)
  assert.match(buyer, /Aisa aur dikhao/)
  assert.match(buyer, /Saboot wala page dekho/)
  assert.match(buyer, /tulna|Tulna/)
  const site = src('src/components/saarthi/SitePermissionsPanel.tsx')
  assert.match(site, /paiso wali site/)
  assert.match(site, /SITE_PERMISSIONS_LOCAL_NOTE/)
  const voice = src('src/services/voiceConversation.ts')
  assert.match(voice, /start\(greeting\?: string\)/)
})

// ---- Parity API wiring (A4 server + A7 shortcut + A6 schedule) ----------

const parityProvider = (token: string | null): TokenProvider => ({
  get: async () => token,
  set: async () => { throw new Error('parity ke liye naya account kabhi nahi') },
  clear: async () => {},
})

const siteRow = {
  id: '11111111-1111-1111-1111-111111111111', host: 'amazon.in',
  permission: 'allow', note: null, financial: false,
  created_at: '2026-12-28T10:00:00Z', updated_at: '2026-12-28T10:00:00Z',
}
const shortcutRow = {
  id: '22222222-2222-2222-2222-222222222222', name: 'Subah wala kaam',
  trigger_phrase: 'mera subah wala kaam chalao',
  goal: 'subah ki khabar aur mausam batao', skill: 'general',
  intent: 'general_question', dangerous_action: null, steps: null,
  has_dangerous_step: false, source_workflow_run_id: null,
  run_count: 0, last_run_at: null,
  created_at: '2026-12-28T10:00:00Z', updated_at: '2026-12-28T10:00:00Z',
}
const taskRow = {
  id: '33333333-3333-3333-3333-333333333333', title: 'Roz subah ka haal',
  goal: 'mausam batao', skill: 'general', intent: 'general_question',
  dangerous_action: null, steps: null, has_dangerous_step: false,
  shortcut_id: null, recurrence: 'daily',
  run_at: '2027-01-15T03:30:00Z', next_run_at: '2027-01-15T03:30:00Z',
  timezone_name: 'Asia/Kolkata', status: 'active', last_run_at: null,
  last_workflow_run_id: null, last_result: null, run_count: 0,
  created_at: '2026-12-28T10:00:00Z', updated_at: '2026-12-28T10:00:00Z',
}

function parityClient(handler: (url: string, init?: RequestInit) => unknown) {
  const calls: Array<{ url: string; method: string; body: unknown }> = []
  const client = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: parityProvider('existing-token'),
    customFetch: async (input, init) => {
      const url = String(input)
      calls.push({
        url, method: init?.method || 'GET',
        body: init?.body ? JSON.parse(String(init.body)) : undefined,
      })
      return new Response(JSON.stringify(handler(url, init)), {
        status: 200, headers: { 'Content-Type': 'application/json' },
      })
    },
  })
  return { client, calls }
}

test('site permission API: GET list, PUT set, POST check, pakki haan par delete', async () => {
  const { client, calls } = parityClient((url) => {
    if (url.endsWith('/v1/site-permissions/check')) {
      return {
        host: 'amazon.in', allowed: true, needs_confirmation: false,
        financial: false, permission: 'allow',
        reason: 'amazon.in par jaane ki izaazat tumne di hai.',
      }
    }
    if (url.includes('/delete')) return { deleted: true, id: siteRow.id }
    if (url.endsWith('/v1/site-permissions') && calls.length > 1) return siteRow
    return { site_permissions: [siteRow] }
  })
  assert.deepEqual((await client.listSitePermissions()).map((row) => row.host), ['amazon.in'])
  const saved = await client.setSitePermission('https://www.Amazon.in/dp/B0123', 'allow')
  assert.equal(saved.host, 'amazon.in')
  const check = await client.checkSitePermission('amazon.in')
  assert.equal(check.allowed, true)
  await client.deleteSitePermission(siteRow.id, true)
  assert.deepEqual(calls.map((call) => `${call.method} ${call.url}`), [
    'GET http://backend.test/v1/site-permissions',
    'PUT http://backend.test/v1/site-permissions',
    'POST http://backend.test/v1/site-permissions/check',
    `POST http://backend.test/v1/site-permissions/${siteRow.id}/delete`,
  ])
  assert.deepEqual(calls[1].body, { host: 'amazon.in', permission: 'allow', note: null })
  assert.deepEqual(calls[2].body, { url: 'https://amazon.in/', action: 'read' })
  assert.deepEqual(calls[3].body, { confirmed: true })
})

test('parity API: token na ho to request hi nahi, galat host/pakki haan bina bhi nahi', async () => {
  const noToken = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: parityProvider(null),
    customFetch: async () => { throw new Error('request bhejni hi nahi thi') },
  })
  await assert.rejects(() => noToken.listSitePermissions(), AuthError)
  // Shortcut/schedule list panel khulte hi aati hai, token se pehle:
  // ye aam anonymous pehchan banakar list laati hai. Pehle ye
  // AuthError par girti thi aur panel hamesha "Backend se baat
  // nahi hui" dikhata tha, server theek hone par bhi.
  const listPaths: string[] = []
  let listToken: string | null = null
  const listClient = new ShoppingApiClient({
    baseUrl: 'http://backend.test',
    tokenProvider: {
      get: async () => listToken,
      set: async (token: string) => { listToken = token },
      clear: async () => { listToken = null },
    },
    wakeRetryDelaysMs: [1],
    customFetch: async (url) => {
      listPaths.push(String(url))
      if (String(url).endsWith('/v1/auth/register')) {
        return Response.json({ access_token: 'tok', token_type: 'bearer' })
      }
      return Response.json(String(url).endsWith('/v1/shortcuts')
        ? { shortcuts: [] } : { scheduled_tasks: [] })
    },
  })
  assert.deepEqual(await listClient.listShortcuts(), [])
  assert.deepEqual(await listClient.listScheduledTasks(), [])
  assert.ok(listPaths.some((path) => path.endsWith('/v1/auth/register')))

  const { client, calls } = parityClient(() => ({}))
  await assert.rejects(() => client.setSitePermission('https://user:pass@amazon.in/', 'allow'), ApiError)
  await assert.rejects(() => client.setSitePermission('localhost', 'allow'), ApiError)
  await assert.rejects(() => client.deleteSitePermission(siteRow.id, false), ApiError)
  await assert.rejects(() => client.deleteShortcut(shortcutRow.id, false), ApiError)
  await assert.rejects(() => client.cancelScheduledTask(taskRow.id, false), ApiError)
  await assert.rejects(() => client.createScheduledTask({
    title: 'Purana', run_at: '2020-01-01T09:00:00+05:30', recurrence: 'none',
    timezone_name: 'Asia/Kolkata', goal: 'mausam batao', skill: 'general',
    intent: 'general_question',
  }), ApiError)
  assert.deepEqual(calls, [])
})

test('shortcut + schedule API: save, chalao, roko, band karo — sahi raaste', async () => {
  const { client, calls } = parityClient((url, init) => {
    if (url.endsWith('/run')) {
      return {
        shortcut_id: shortcutRow.id, shortcut_name: shortcutRow.name,
        workflow_id: '44444444-4444-4444-4444-444444444444',
        workflow_status: 'waiting_confirmation', needs_confirmation: true,
        message: 'Kaam shuru ho gaya hai.',
      }
    }
    if (url.includes('/shortcuts')) {
      return init?.method === 'GET' ? { shortcuts: [shortcutRow] } : shortcutRow
    }
    if (url.includes('/scheduled-tasks')) {
      return init?.method === 'GET' ? { scheduled_tasks: [taskRow] } : taskRow
    }
    return {}
  })
  assert.equal((await client.listShortcuts()).length, 1)
  const created = await client.createShortcut({
    name: shortcutRow.name, trigger_phrase: shortcutRow.trigger_phrase,
    goal: shortcutRow.goal, skill: 'general',
    intent: PARITY_DEFAULT_INTENT.general,
  })
  assert.equal(created.id, shortcutRow.id)
  const run = await client.runShortcut(shortcutRow.id)
  assert.equal(run.needs_confirmation, true)
  assert.equal((await client.listScheduledTasks()).length, 1)
  const future = new Date(Date.now() + 24 * 3600 * 1000).toISOString()
  await client.createScheduledTask({
    title: taskRow.title, run_at: future, recurrence: 'daily',
    timezone_name: 'Asia/Kolkata', goal: taskRow.goal, skill: 'general',
    intent: PARITY_DEFAULT_INTENT.general,
  })
  await client.setScheduledTaskStatus(taskRow.id, 'paused')
  await client.cancelScheduledTask(taskRow.id, true)
  assert.deepEqual(calls.map((call) => `${call.method} ${call.url.replace('http://backend.test', '')}`), [
    'GET /v1/shortcuts',
    'POST /v1/shortcuts',
    `POST /v1/shortcuts/${shortcutRow.id}/run`,
    'GET /v1/scheduled-tasks',
    'POST /v1/scheduled-tasks',
    `PATCH /v1/scheduled-tasks/${taskRow.id}`,
    `POST /v1/scheduled-tasks/${taskRow.id}/cancel`,
  ])
  assert.deepEqual(calls[1].body, {
    name: shortcutRow.name, trigger_phrase: shortcutRow.trigger_phrase,
    goal: shortcutRow.goal, skill: 'general', intent: 'general_question',
  })
  assert.equal((calls[4].body as { timezone_name: string }).timezone_name, 'Asia/Kolkata')
  assert.deepEqual(calls[5].body, { status: 'paused' })
  assert.deepEqual(calls[6].body, { confirmed: true })
})

test('parity jawab jaanch: gadbad list screen par nahi, samay imaandaar', () => {
  assert.equal(normalizeSitePermissionList({ site_permissions: [{ host: 'amazon.in' }] }), null)
  assert.equal(normalizeShortcutList({ shortcuts: 'nahi' }), null)
  assert.equal(normalizeScheduledTaskList(null), null)
  assert.equal(normalizeSitePermissionList({ site_permissions: [siteRow] })?.length, 1)
  const now = new Date('2026-12-28T10:00:00+05:30')
  assert.equal(scheduleRunAtIso('2026-12-28T09:00', now), null)
  assert.equal(scheduleRunAtIso('galat', now), null)
  // Chuna samay Bharat ka hai: 15 Jan 9:00 IST = 03:30 UTC, device
  // ki ghadi jo bhi ho.
  assert.equal(scheduleRunAtIso('2027-01-15T09:00', now), '2027-01-15T03:30:00.000Z')
  assert.equal(scheduleRunAtIso('2027-02-31T09:00', now), null)
  assert.match(formatIstTime('2027-01-15T03:30:00Z'), /9:00.*Bharat ka samay/)
  assert.equal(formatIstTime(null), 'Samay tay nahi hai')
  assert.match(SHORTCUT_SCHEDULE_OFFLINE_NOTE, /nakli list nahi bana raha/)
})

test('parity panel wiring: server/local dono label, shortcut screen par', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /<ShortcutSchedulePanel onLedger=\{onShortcutLedger\} onShortcutsChanged=\{onShortcutsChanged\} refreshNonce=\{shortcutScheduleRefresh\} \/>/)
  const site = src('src/components/saarthi/SitePermissionsPanel.tsx')
  assert.match(site, /listSitePermissions/)
  assert.match(site, /setSitePermission/)
  assert.match(site, /deleteSitePermission\(rule\.id, true\)/)
  assert.match(site, /checkSitePermission/)
  assert.match(site, /SITE_PERMISSIONS_SERVER_NOTE/)
  assert.match(site, /SITE_PERMISSIONS_LOCAL_NOTE/)
  assert.match(site, /server par save nahi hua/)
  const shortcut = src('src/components/saarthi/ShortcutSchedulePanel.tsx')
  assert.match(shortcut, /SHORTCUT_SCHEDULE_OFFLINE_NOTE/)
  assert.match(shortcut, /Abhi chalao/)
  assert.match(shortcut, /Samay par rakho/)
  assert.match(shortcut, /Haan, pakka hatao/)
  assert.match(shortcut, /Haan, pakka band karo/)
  assert.match(shortcut, /pakki haan maangegi/)
})
