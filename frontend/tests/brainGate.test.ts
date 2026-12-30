import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  autoWorkflowReason, clarificationGateQuestion, decideBrainTurn,
  normalizeBrainRoute,
} from '../src/services/brainTurn.ts'
import {
  brainSourceLabel, fallbackReasonLabel, type BrainRouteResponse,
} from '../src/types/workflow.ts'

const route = (overrides: Partial<BrainRouteResponse> = {}): BrainRouteResponse =>
  normalizeBrainRoute({
    heard: 'test', understood: 'test samjha', route: 'general',
    intent: 'general_question', reason: 'test', confidence: 0.9,
    brain_source: 'model', ...overrides,
  } as BrainRouteResponse)

test('gate: kam confidence par sawaal, workflow/action nahi', () => {
  const brain = route({
    route: 'shopping', intent: 'market_search', confidence: 0.4,
    plan: {
      goal: 'x', skill: 'shopping', status: 'ready',
      steps: [
        { step_id: '1', title: 'search', kind: 'search', verification: 'v' },
        { step_id: '2', title: 'compare', kind: 'compare', verification: 'v' },
      ],
    },
  })
  assert.equal(decideBrainTurn(brain).kind, 'clarification')
  assert.equal(autoWorkflowReason(brain), null)
  assert.match(clarificationGateQuestion(brain) || '', /sahi hai/)
})

test('gate: alternatives aur shart wala dangerous sawaal banta hai', () => {
  const alternatives = route({
    route: 'shopping', intent: 'add_to_cart',
    alternatives: ['shoes', 'sandals'],
    dangerous_action: 'add_to_cart', requires_confirmation: true,
    slots: { category: 'shoes' } as never,
  })
  assert.equal(decideBrainTurn(alternatives).kind, 'clarification')
  assert.equal(alternatives.dangerous_action, null)
  assert.equal(alternatives.requires_confirmation, false)

  const conditional = route({
    route: 'shopping', intent: 'add_to_cart',
    conditions: ['sasta mile'],
    dangerous_action: 'add_to_cart', requires_confirmation: true,
    slots: { category: 'shoes' } as never,
  })
  assert.equal(decideBrainTurn(conditional).kind, 'clarification')
  assert.equal(conditional.dangerous_action, null)
})

test('gate: adhura slot wala proposal sawaal, poora proposal confirmation', () => {
  const incomplete = route({
    route: 'travel', intent: 'travel_search',
    dangerous_action: 'create_travel_plan', requires_confirmation: true,
    slots: { travel_mode: 'flight', budget_inr: 5000 } as never,
  })
  assert.equal(decideBrainTurn(incomplete).kind, 'clarification')
  assert.equal(incomplete.dangerous_action, null)

  const noRecipient = route({
    heard: 'mail bhej do', route: 'email', intent: 'email_send',
    dangerous_action: 'send_email', requires_confirmation: true,
  })
  assert.equal(decideBrainTurn(noRecipient).kind, 'clarification')
  // Chal raha email flow ho to recipient flow ke paas hai, dobara nahi.
  const inFlow = normalizeBrainRoute({
    heard: 'bhej do', understood: 'bhej do', route: 'email',
    intent: 'email_send', reason: 'test', confidence: 0.9,
    brain_source: 'model', dangerous_action: 'send_email',
    requires_confirmation: true,
  } as BrainRouteResponse, { activeSkill: 'email' })
  assert.equal(
    decideBrainTurn(inFlow, { activeSkill: 'email' }).kind, 'skill')
})

test('gate: intent se mel na khata dangerous sawaal banta hai', () => {
  const mismatch = route({
    route: 'email', intent: 'email_draft',
    dangerous_action: 'send_email', requires_confirmation: true,
    slots: { recipient: 'boss' } as never,
  })
  assert.equal(decideBrainTurn(mismatch).kind, 'clarification')
  assert.equal(mismatch.dangerous_action, null)

  const wrongRoute = route({
    route: 'shopping', intent: 'requirements',
    dangerous_action: 'send_email', requires_confirmation: true,
    slots: { category: 'shoes' } as never,
  })
  assert.equal(decideBrainTurn(wrongRoute).kind, 'clarification')
})

test('gate: clarification ke saath actions normalize me ruk jate hain', () => {
  const brain = route({
    route: 'shopping', intent: 'open_offer',
    clarification_question: 'Kaunsa wala?',
    actions: [{ tool: 'open_offer', ordinal: 1 }],
  })
  assert.deepEqual(brain.actions, [])
  assert.equal(decideBrainTurn(brain).kind, 'clarification')
})

test('bina model label imaandaar: source + wajah plain Hinglish me', () => {
  const demo = route({
    brain_source: 'deterministic_route',
    fallback_reason: 'MODEL_NOT_CONFIGURED',
  })
  assert.match(brainSourceLabel(demo), /AI model istemal nahi hua/)
  assert.match(fallbackReasonLabel(demo) || '', /model laga hi nahi/)
  const unconfigured = route({
    brain_source: 'rules_fallback',
    fallback_reason: 'PROVIDER_NOT_CONFIGURED', fallback_used: true,
  })
  assert.match(brainSourceLabel(unconfigured), /model ka daava nahi/)
  assert.match(fallbackReasonLabel(unconfigured) || '', /key\/config lagi nahi/)
  const model = route({ brain_source: 'model', provider: 'gemini_chat' })
  assert.match(brainSourceLabel(model), /Asli AI model/)
  assert.equal(fallbackReasonLabel(model), null)
})
