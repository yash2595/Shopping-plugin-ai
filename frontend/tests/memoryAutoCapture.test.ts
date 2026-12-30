import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  MEMORY_CONSENT_QUESTION, normalizeMemoryGreeting,
} from '../src/utils/memoryGreeting.ts'
import { normalizeBrainRoute, normalizeMemoryCapture } from '../src/services/brainTurn.ts'
import {
  memoryCaptureDone, memoryCaptureNote, type BrainRouteResponse,
} from '../src/types/workflow.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

const route = (capture: unknown): BrainRouteResponse => normalizeBrainRoute({
  heard: 'mera naam Yash hai',
  understood: 'Naam bataya hai.',
  route: 'general',
  intent: 'greeting',
  reason: 'test',
  confidence: 0.9,
  brain_source: 'rules_only',
  memory_capture: capture,
} as BrainRouteResponse)

test('auto-capture note white-box me asal hisaab dikhata hai', () => {
  const learned = route({
    memory_enabled: true, consent_asked: true, command: null,
    captured: [{ kind: 'preference', key: 'naam', value: 'Yash', created: true }],
    forgotten: [], forgotten_all: false, summary_updated: false,
    note: 'Yaad rakh liya: aapka naam Yash. Settings me ye yaad dekh, badal ya mita sakte hain.',
  })
  assert.match(memoryCaptureNote(learned)!, /Yaad rakh liya: aapka naam Yash/)
  assert.equal(memoryCaptureDone(learned), true)
  assert.equal(learned.memory_capture?.captured[0].value, 'Yash')

  // Izaazat na ho to note wajah bolta hai, "ho gaya" nahi banta.
  const blocked = route({
    memory_enabled: false, consent_asked: false, command: 'remember',
    captured: [], forgotten: [], forgotten_all: false, summary_updated: false,
    note: 'Ye yaad rakhne ke liye pehle memory ki izaazat chahiye.',
  })
  assert.match(memoryCaptureNote(blocked)!, /izaazat chahiye/)
  assert.equal(memoryCaptureDone(blocked), false)
})

test('gadbad capture hisaab nakli yaad nahi banata', () => {
  assert.equal(normalizeMemoryCapture(null), null)
  assert.equal(normalizeMemoryCapture('yaad rakh liya'), null)
  const cleaned = normalizeMemoryCapture({
    memory_enabled: 'haan', command: 'delete_everything',
    captured: [{ key: 42, value: null }, 'junk'],
    forgotten: ['naam', 7], note: '  ',
  })
  assert.equal(cleaned?.memory_enabled, false)
  assert.equal(cleaned?.command, null)
  assert.deepEqual(cleaned?.captured, [])
  assert.deepEqual(cleaned?.forgotten, ['naam'])
  assert.equal(cleaned?.note, null)
  // Purana backend capture na de to imaandaar null, note nahi.
  assert.equal(memoryCaptureNote(route(undefined)), null)
})

test('onboarding: izaazat na poochhi gayi ho tabhi sawaal', () => {
  const fresh = normalizeMemoryGreeting({
    recognized: false, memory_enabled: false, consent_asked: false,
    greeting: 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?', based_on: [],
  })
  assert.equal(fresh?.consentAsked, false)
  // Jawab darj ho chuka ho (haan ya na) to sawaal dobara nahi.
  const answered = normalizeMemoryGreeting({
    recognized: false, memory_enabled: false, consent_asked: true,
    greeting: 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?', based_on: [],
  })
  assert.equal(answered?.consentAsked, true)
  // Purana backend consent_asked na de to poochha hua maano.
  const legacy = normalizeMemoryGreeting({
    recognized: false, memory_enabled: false,
    greeting: 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?', based_on: [],
  })
  assert.equal(legacy?.consentAsked, true)
  assert.match(MEMORY_CONSENT_QUESTION, /yaad rakhun/)
  assert.match(MEMORY_CONSENT_QUESTION, /kuch store nahi hoga/)
  assert.doesNotMatch(MEMORY_CONSENT_QUESTION, /\bbhai\b/i)
})

test('screen wiring: onboarding sawaal aur ledger note asal code me', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /MEMORY_CONSENT_QUESTION/)
  assert.match(panel, /!memoryGreeting\.consentAsked/)
  assert.match(panel, /setMemoryConsent/)
  assert.match(panel, /Haan, yaad rakho/)
  assert.match(panel, /Nahi, kuch store mat karo/)
  const app = src('src/App.tsx')
  assert.match(app, /memoryCaptureNote\(route\)/)
  assert.match(app, /Yaad: \$\{captureNote\}/)
})
