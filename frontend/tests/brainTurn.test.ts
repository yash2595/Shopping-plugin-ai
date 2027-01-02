import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  autoWorkflowReason, brainPageCommands, decideBrainTurn, normalizeBrainRoute,
  openAnswerReply,
  rulesFallbackLabel, seedRefinementFromSlots, slotsLabel,
  RULES_FALLBACK_BRAIN_FAILED, RULES_FALLBACK_NO_CONSENT,
} from '../src/services/brainTurn.ts'
import {
  buildFeedbackPayload, knowledgeAnswerLabel, knowledgeSourceLabel,
  retrievalModeLabel, FEEDBACK_NO_CONSENT, KNOWLEDGE_NO_CONSENT,
  type KnowledgeAnswer,
} from '../src/services/feedbackKnowledge.ts'
import { ShoppingApiClient, type TokenProvider } from '../src/services/apiClient.ts'
import { emptyRefinement, refinementChips } from '../src/skills/saarthiSkills.ts'
import {
  WORKFLOW_STATUS_LABELS, WORKFLOW_STEP_STATUS_LABELS, pauseCodeLabel,
  isTerminalWorkflow, type BrainRouteResponse,
} from '../src/types/workflow.ts'

const route = (overrides: Partial<BrainRouteResponse> = {}): BrainRouteResponse =>
  normalizeBrainRoute({
    heard: 'test', understood: 'test samjha', route: 'general', intent: 'general_chat',
    reason: 'test', confidence: 0.9, brain_source: 'model', ...overrides,
  } as BrainRouteResponse)

const plan = (steps: Array<{ kind: string; tool?: string }>) => ({
  goal: 'test', skill: 'shopping', status: 'ready',
  steps: steps.map((step, index) => ({
    step_id: `s${index}`, title: step.kind, kind: step.kind,
    verification: 'check', tool: step.tool ?? null,
  })),
})

test('normalize: purane backend par naye fields imaandaar defaults, kuch invent nahi', () => {
  const normalized = route()
  assert.deepEqual(normalized.actions, [])
  assert.equal(normalized.negated, false)
  assert.equal(normalized.correction, false)
  assert.equal(normalized.clarification_question, null)
  assert.equal(normalized.slots?.category, null)
  assert.equal(normalized.slots?.budget, null)
})

test('normalize: slots/actions saaf hote hain, galat ordinal/tool chhod diya jata hai', () => {
  const normalized = route({
    slots: { category: ' watch ', budget: '10000' } as never,
    actions: [
      { tool: 'open_offer', ordinal: 2 },
      { tool: 'open_offer', ordinal: 99 },
      { tool: '', ordinal: 1 },
    ],
    negated: true,
  })
  assert.equal(normalized.slots?.category, 'watch')
  // Negated par gate actions jawab se hata deta hai: mana ki hui
  // cheez page par kabhi execute nahi hogi.
  assert.equal(normalized.actions?.length, 0)
  assert.equal(normalized.negated, true)
})

test('brain-driven page action: actions se commands, ordinal brain se aata hai', () => {
  const brain = route({
    route: 'shopping', intent: 'open_offer',
    actions: [{ tool: 'open_offer', reference: 'ordinal', ordinal: 3 }],
  })
  assert.deepEqual(brainPageCommands(brain), [{ kind: 'open_offer', index: 3 }])
  assert.deepEqual(decideBrainTurn(brain), {
    kind: 'page', commands: [{ kind: 'open_offer', index: 3 }],
  })
  const scroll = route({ route: 'shopping', intent: 'scroll', actions: [{ tool: 'scroll_up' }] })
  assert.deepEqual(decideBrainTurn(scroll), { kind: 'page', commands: [{ kind: 'scroll_up' }] })
  const verdict = route({ route: 'shopping', intent: 'review_verdict', actions: [{ tool: 'review_verdict' }] })
  assert.deepEqual(brainPageCommands(verdict), [{ kind: 'analyze_reviews' }])
})

test('brain-driven skill: route se email/health/shopping, continuation wahi flow', () => {
  assert.deepEqual(decideBrainTurn(route({ route: 'email', intent: 'draft_email' })),
    { kind: 'skill', skill: 'email', continuation: false })
  assert.deepEqual(decideBrainTurn(route({ route: 'doctor', intent: 'health_advice' })),
    { kind: 'skill', skill: 'health', continuation: false })
  assert.deepEqual(decideBrainTurn(route({ route: 'shopping', intent: 'refine_filter' })),
    { kind: 'skill', skill: 'shopping', continuation: false })
  // Active email flow me chhota jawab ("haan") brain general bole tab bhi
  // wahi flow aage badhta hai.
  assert.deepEqual(
    decideBrainTurn(route({ route: 'general', intent: 'general_chat' }), { activeSkill: 'email' }),
    { kind: 'skill', skill: 'email', continuation: true })
  assert.deepEqual(decideBrainTurn(route()), { kind: 'general' })
})

test('negated par koi action nahi, clarification par pehle sawaal', () => {
  const negated = route({
    route: 'shopping', intent: 'open_offer', negated: true,
    actions: [{ tool: 'open_offer', ordinal: 1 }],
    plan: plan([{ kind: 'tool', tool: 'open_offer' }]),
  })
  const decision = decideBrainTurn(negated)
  assert.equal(decision.kind, 'negated')
  assert.equal(autoWorkflowReason(negated), null)
  const clarify = route({
    route: 'shopping', intent: 'shopping_search',
    clarification_question: 'Budget kitna hai?',
    plan: plan([{ kind: 'search' }, { kind: 'compare' }]),
  })
  assert.deepEqual(decideBrainTurn(clarify),
    { kind: 'clarification', question: 'Budget kitna hai?' })
  assert.equal(autoWorkflowReason(clarify), null)
})

test('emergency brain route par bhi sabse pehle', () => {
  assert.deepEqual(decideBrainTurn(route({ route: 'emergency', intent: 'emergency', emergency: true })),
    { kind: 'emergency' })
})

test('auto workflow sirf mange par: open+reviews analyze, market, doctor', () => {
  const chain = route({
    route: 'shopping', intent: 'open_and_analyze',
    actions: [{ tool: 'open_offer', ordinal: 1 }, { tool: 'analyze_reviews' }],
    plan: plan([
      { kind: 'understand' }, { kind: 'tool', tool: 'open_offer' },
      { kind: 'tool', tool: 'scroll_to_reviews' }, { kind: 'tool', tool: 'analyze_reviews' },
    ]),
  })
  assert.equal(decideBrainTurn(chain).kind, 'workflow')
  const market = route({
    route: 'shopping', intent: 'market_compare',
    plan: plan([{ kind: 'understand' }, { kind: 'search' }, { kind: 'compare' }]),
  })
  assert.equal(decideBrainTurn(market).kind, 'workflow')
  const doctor = route({
    route: 'doctor', intent: 'doctor_search',
    plan: plan([{ kind: 'understand' }, { kind: 'search' }]),
  })
  assert.equal(decideBrainTurn(doctor).kind, 'workflow')
})

test('auto workflow nahi: greeting/general/sawaal/akela scroll/active flow continuation', () => {
  assert.equal(autoWorkflowReason(route({
    route: 'general', intent: 'greeting',
    plan: plan([{ kind: 'understand' }, { kind: 'propose' }]),
  })), null)
  assert.equal(autoWorkflowReason(route({
    route: 'general', intent: 'general_question',
    plan: plan([{ kind: 'search' }, { kind: 'compare' }]),
  })), null)
  // Akela scroll seedha page action hai, workflow nahi.
  const scroll = route({
    route: 'shopping', intent: 'scroll_down', actions: [{ tool: 'scroll_down' }],
    plan: plan([{ kind: 'tool', tool: 'scroll_down' }]),
  })
  assert.equal(autoWorkflowReason(scroll), null)
  assert.equal(decideBrainTurn(scroll).kind, 'page')
  // Doctor flow ke beech ka jawab workflow nahi banata.
  const doctorContinuation = route({
    route: 'doctor', intent: 'doctor_search',
    plan: plan([{ kind: 'search' }]),
  })
  assert.equal(autoWorkflowReason(doctorContinuation, { activeSkill: 'health' }), null)
  // Sirf propose/verify plan workflow nahi hai.
  assert.equal(autoWorkflowReason(route({
    route: 'email', intent: 'draft_email',
    plan: plan([{ kind: 'understand' }, { kind: 'propose' }, { kind: 'verify' }]),
  })), null)
})

test('workflow pehle se active ho to dusra nahi banta, imaandaar jawab', () => {
  const market = route({
    route: 'shopping', intent: 'market_compare',
    plan: plan([{ kind: 'search' }, { kind: 'compare' }]),
  })
  const decision = decideBrainTurn(market, { workflowActive: true })
  assert.equal(decision.kind, 'workflow_blocked_active')
  if (decision.kind === 'workflow_blocked_active') {
    assert.match(decision.reply, /dusra nahi banaya/)
    assert.match(decision.reply, /Kuch execute nahi hua/)
  }
})

test('shopping chips brain slots se seed, correction badalta hai, khaali slot nahi mitata', () => {
  const seeded = seedRefinementFromSlots(emptyRefinement(), {
    category: 'watch', budget: '10 hazar', use_case: 'running', colour: 'Black',
    size: '42mm', brand: 'Titan', recipient: null, subject: null, symptom: null,
  })
  assert.deepEqual(refinementChips(seeded).map((chip) => chip.key),
    ['query', 'budget', 'brand', 'colour', 'size', 'use_case'])
  assert.equal(seeded.budget, 10000)
  const corrected = seedRefinementFromSlots(seeded, {
    category: null, budget: null, use_case: null, colour: 'white',
    size: null, brand: null, recipient: null, subject: null, symptom: null,
  })
  assert.equal(corrected.colour, 'white')
  assert.equal(corrected.query, 'watch')
  assert.equal(corrected.budget, 10000)
  assert.match(slotsLabel(seeded && {
    category: 'watch', budget: 10000, use_case: null, colour: 'black',
    size: null, brand: null, recipient: null, subject: null, symptom: null,
  })!, /budget: ₹10,000/)
})

test('rules fallback label wajah ke saath saaf hai', () => {
  assert.match(rulesFallbackLabel(RULES_FALLBACK_NO_CONSENT),
    /^Rules fallback: .*izaazat band hai.*backend ko kuch bheja hi nahi/)
  assert.match(rulesFallbackLabel(RULES_FALLBACK_BRAIN_FAILED),
    /^Rules fallback: brain\/backend ka jawab nahi aaya/)
  assert.match(rulesFallbackLabel('x'), /model ka daava nahi/)
})

test('waiting_external label sach bolta hai: command gaya, report baaki, done nahi', () => {
  assert.equal(WORKFLOW_STATUS_LABELS.waiting_external,
    'Command gaya hai, report baaki hai — ho gaya nahi hai')
  assert.equal(WORKFLOW_STEP_STATUS_LABELS.waiting_external,
    'Command gaya hai, report baaki hai — ho gaya nahi hai')
  assert.equal(isTerminalWorkflow('waiting_external'), false)
  assert.match(pauseCodeLabel('FRONTEND_REPORT_WAIT')!, /report baaki hai — ho gaya nahi hai/)
  assert.equal(pauseCodeLabel(null), null)
})

test('feedback payload: galat par correction/reason zaroor, sahi par saaf payload', () => {
  const bad = buildFeedbackPayload({
    verdict: 'incorrect', route: 'shopping',
    userMessage: 'ghadi dikhao', assistantResponse: 'ye lo',
  })
  assert.ok('error' in bad && /zaroori hai/.test(bad.error))
  const fixed = buildFeedbackPayload({
    verdict: 'incorrect', route: 'shopping',
    userMessage: 'ghadi dikhao', assistantResponse: 'ye lo',
    correction: 'budget 5000 tha, 10000 nahi',
  })
  assert.ok('payload' in fixed)
  if ('payload' in fixed) {
    assert.equal(fixed.payload.correction, 'budget 5000 tha, 10000 nahi')
    assert.equal(fixed.payload.route, 'shopping')
  }
  const good = buildFeedbackPayload({
    verdict: 'correct', route: 'general',
    userMessage: 'hi', assistantResponse: 'hello',
  })
  assert.ok('payload' in good && !('correction' in good.payload))
  // Parity route (shortcut/scheduled/buyer_guide) ab backend enum
  // me asal route hain — feedback wahi route lekar jata hai.
  // Enum se bahar ka route (review_trust) 'general' ban jata hai.
  const parityRoute = buildFeedbackPayload({
    verdict: 'correct', route: 'buyer_guide',
    userMessage: 'ghadi', assistantResponse: 'ye lo',
  })
  assert.ok('payload' in parityRoute)
  if ('payload' in parityRoute) assert.equal(parityRoute.payload.route, 'buyer_guide')
  const unknownRoute = buildFeedbackPayload({
    verdict: 'correct', route: 'review_trust',
    userMessage: 'ghadi', assistantResponse: 'ye lo',
  })
  assert.ok('payload' in unknownRoute)
  if ('payload' in unknownRoute) assert.equal(unknownRoute.payload.route, 'general')
  assert.match(FEEDBACK_NO_CONSENT, /bheja nahi gaya/)
  assert.match(KNOWLEDGE_NO_CONSENT, /bheji nahi gayi/)
})

test('knowledge label: nahi mila saaf, retrieval mode imaandaar, source ke saath', () => {
  const missing: KnowledgeAnswer = {
    found: false, answer: 'backend jawab', hits: [],
    retrieval_mode: 'lexical_fallback', fallback_reason: 'no_embedding_provider',
  }
  assert.match(knowledgeAnswerLabel(missing), /^Nahi mila/)
  assert.match(retrievalModeLabel(missing), /Sirf shabd-milan \(lexical\).*semantic nahi/)
  const found: KnowledgeAnswer = {
    found: true, answer: 'mila jawab',
    hits: [{
      snippet: 'Titan watch price ₹9999', score: 1.2, match: 'hybrid',
      source: { type: 'snapshot', title: 'Titan Watch', retailer: 'amazon', captured_at: '2026-12-21T10:00:00Z' },
    }],
    retrieval_mode: 'semantic_hybrid', embedding_provider: 'gemini',
    embedding_model: 'gemini-embedding-001', documents_scanned: 12,
  }
  assert.match(retrievalModeLabel(found), /Semantic \+ shabd-milan.*gemini/)
  assert.match(knowledgeSourceLabel(found.hits[0]), /Source: capture kiya product — Titan Watch \(amazon\)/)
})

const tokenProvider = (): TokenProvider => ({
  get: async () => 'existing-token',
  set: async () => {},
  clear: async () => {},
})

test('apiClient feedback: exact POST /v1/feedback, galat bina correction bheja hi nahi', async () => {
  const calls: Array<{ url: string; method?: string; body?: unknown }> = []
  const client = new ShoppingApiClient({
    tokenProvider: tokenProvider(),
    customFetch: async (url, init) => {
      calls.push({ url: String(url), method: init?.method, body: JSON.parse(String(init?.body)) })
      return Response.json({
        id: 'fb-1', verdict: 'incorrect', route: 'shopping',
        user_message: 'ghadi', assistant_response: 'ye lo', correction: 'sahi ye hai',
      })
    },
  })
  await assert.rejects(client.submitFeedback({
    verdict: 'incorrect', route: 'shopping',
    user_message: 'ghadi', assistant_response: 'ye lo',
  }), /zaroori hai/)
  assert.equal(calls.length, 0)
  const saved = await client.submitFeedback({
    verdict: 'incorrect', route: 'shopping',
    user_message: 'ghadi', assistant_response: 'ye lo', correction: 'sahi ye hai',
  })
  assert.equal(saved.id, 'fb-1')
  assert.equal(calls.length, 1)
  assert.ok(calls[0].url.endsWith('/v1/feedback'))
  assert.equal(calls[0].method, 'POST')
})

test('apiClient knowledge: exact GET path, jawab shape validate hota hai', async () => {
  const urls: string[] = []
  const client = new ShoppingApiClient({
    tokenProvider: tokenProvider(),
    customFetch: async (url) => {
      urls.push(String(url))
      return Response.json({
        found: false, answer: 'Nahi mila', hits: [],
        retrieval_mode: 'lexical_fallback', fallback_reason: 'no_documents',
        documents_scanned: 0,
      })
    },
  })
  const answer = await client.searchKnowledge('ghadi ki keemat?', 5)
  assert.equal(answer.found, false)
  assert.ok(urls[0].includes('/v1/listings/knowledge/search?q='))
  assert.ok(urls[0].includes('limit=5'))
  const broken = new ShoppingApiClient({
    tokenProvider: tokenProvider(),
    customFetch: async () => Response.json({ found: 'haan' }),
  })
  await assert.rejects(broken.searchKnowledge('ghadi'), /samajh nahi aaya/)
})

test('apiClient brain route naye fields bharke deta hai', async () => {
  const client = new ShoppingApiClient({
    tokenProvider: tokenProvider(),
    customFetch: async () => Response.json({
      heard: 'pehla kholo', understood: 'pehla product', route: 'shopping',
      intent: 'open_offer', reason: 'test', confidence: 0.9,
      brain_source: 'model',
      slots: { category: 'watch', budget: null },
      actions: [{ tool: 'open_offer', reference: 'ordinal', ordinal: 1 }],
      negated: false, correction: false, clarification_question: null,
    }),
  })
  const brain = await client.routeBrain('pehla kholo')
  assert.equal(brain.slots?.category, 'watch')
  assert.equal(brain.slots?.colour, null)
  assert.deepEqual(brain.actions, [{ tool: 'open_offer', reference: 'ordinal', ordinal: 1 }])
})

/* Wiring: asal render live NOT VERIFIED hai, isliye source-assertion se
 * bandha hai ki brain pehle chalta hai, rules sirf fallback me, workflow
 * auto banta hai, manual button sirf retry hai, aur feedback/knowledge
 * panel+settings se jude hain. */
const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
const panel = readFileSync(new URL('../src/components/saarthi/SaarthiPanel.tsx', import.meta.url), 'utf8')
const workflowPanel = readFileSync(new URL('../src/components/saarthi/WorkflowPanel.tsx', import.meta.url), 'utf8')
const feedbackPanel = readFileSync(new URL('../src/components/saarthi/FeedbackKnowledgePanel.tsx', import.meta.url), 'utf8')

test('wiring: ek dimaag — brain pehle, rules sirf labelled fallback, double-execute nahi', () => {
  assert.ok(!app.includes('fireBrainRoute'), 'parallel display-only brain gaya')
  assert.match(app, /const brainTurn = await beginBrainTurn\(question\)/)
  assert.match(app, /if \(brainTurn\.handled\) return/)
  assert.match(app, /if \(brainTurn\.rulesFallback && await handleSkillTurn\(question\)\) return/)
  assert.match(app, /rulesFallbackLabel\(RULES_FALLBACK_NO_CONSENT\)/)
  assert.match(app, /rulesFallbackLabel\(RULES_FALLBACK_BRAIN_FAILED\)/)
  // Emergency backend intezaar se pehle, local.
  const emergencyAt = app.indexOf('if (detectEmergency(question))')
  const brainCallAt = app.indexOf('apiClient.routeBrain(question, activeFlow,')
  assert.ok(emergencyAt >= 0 && brainCallAt > emergencyAt)
  // Generation guard barkarar.
  assert.match(app, /generationAtStart !== analysisGeneration\.current/)
})

test('wiring: workflow auto, manual sirf retry, poller auto start', () => {
  assert.match(app, /await startWorkflowFromRoute\(route, decision\.reason\)/)
  assert.match(app, /pendingPoller\.current\?\.start\(ran\.id\)/)
  assert.match(workflowPanel, /Retry: ye plan workflow me dobara chalao/)
  assert.ok(!workflowPanel.includes('Ye plan workflow me chalao'))
  assert.match(app, /Ek kadam wala kaam pehle se chal raha hai, isliye dusra nahi banaya/)
})

test('wiring: feedback + knowledge panel ek hi baar, consent gate ke saath', () => {
  assert.match(feedbackPanel, /Sahi tha/)
  assert.match(feedbackPanel, /Galat tha/)
  assert.match(feedbackPanel, /Apne data me khojo/)
  assert.equal(panel.split('<FeedbackKnowledgePanel').length - 1, 1)
  assert.match(app, /if \(!analysisConsent\) \{\s+recordLedger\(\[ledgerEntry\('needs_input', 'general', FEEDBACK_NO_CONSENT\)\]\)/)
  assert.match(app, /apiClient\.submitFeedback\(built\.payload\)/)
  assert.match(app, /apiClient\.searchKnowledge\(query\)/)
  assert.match(workflowPanel, /Command gaya hai, report baaki hai — ho gaya nahi hai/)
})

test('khula jawab: model jawab label ke saath, line-break bache rehte hain', () => {
  const brain = route({
    intent: 'general_question',
    answer: 'Hisaab:\n1. 250 x 18 / 100\n2. Jawab 45',
    answer_kind: 'calculation',
    answer_source: 'model',
  })
  const open = openAnswerReply(brain)
  assert.ok(open)
  assert.match(open.reply, /250 x 18/)
  assert.match(open.reply, /\n/)
  assert.match(open.sourceLabel, /model/)
  assert.doesNotMatch(open.reply, /\b(?:bhai|yaar)\b/i)
})

test('khula jawab: rules jawab imaandaar label, disclaimer judta hai', () => {
  const brain = route({
    intent: 'general_question',
    answer: 'Bukhar shareer ka sanket hota hai.',
    answer_source: 'rules',
    answer_disclaimer: 'Ye aam jaankari hai, doctor ko dikhana sahi rahega.',
  })
  const open = openAnswerReply(brain)
  assert.ok(open)
  assert.match(open.reply, /doctor/)
  assert.match(open.sourceLabel, /rules/)
  assert.match(open.sourceLabel, /daava nahi/)
})

test('khula jawab: jawab na ho to null, nakli jawab kabhi nahi', () => {
  assert.equal(openAnswerReply(route()), null)
  assert.equal(route().answer, null)
  assert.equal(route().answer_source, null)
})
