/**
 * Final frontend audit ke proof tests (2026-12-25):
 * urgency par confirmation gate ulta "nahi" na samjhe, correction me
 * mana kiya gaya naam/amount kabhi na jeete, boli hui tareekh form me
 * samjhe, aap/tum ek jaisa rahe, English block wapas na aaye, aur
 * double-click se wahi kaam do baar na bane (ref guard wiring).
 */
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  advanceEmailSkill, advanceHealthSkill, advanceShoppingRefinement,
  emptyRefinement, parsePageActionCommand,
} from '../src/skills/saarthiSkills.ts'
import {
  planConversation, planBrowserFeedback, socialConversationReply,
  describeBrowserCommand,
} from '../src/utils/browserConversation.ts'
import {
  startChakkar, proposeChakkarAnswer, hinglishQuestion, normalizeChakkarDate,
} from '../src/utils/formChakkar.ts'
import type { PageFormField } from '../src/utils/pageActions.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

function emailPreview() {
  let turn = advanceEmailSkill(null, 'mujhe leave application email draft karna hai boss@company.com ko')
  turn = advanceEmailSkill(turn.state, 'kal se 2 din ki chhutti, ghar par kaam hai')
  assert.equal(turn.state.stage, 'preview')
  return turn
}

test('urgency email: "jaldi bhej do" pehla gate hi hai, send nahi; "haan jaldi" pakki haan', () => {
  for (const line of ['jaldi bhej do', 'bhej do jaldi', 'turant bhej do', 'please bhej do', 'bhej do na']) {
    const turn = advanceEmailSkill(emailPreview().state, line)
    assert.equal(turn.state.stage, 'collect_sender', line)
    assert.equal(turn.prepareSend, undefined, line)
    assert.equal(turn.sendConfirmed, undefined, line)
  }
  const awaiting = advanceEmailSkill(advanceEmailSkill(emailPreview().state, 'bhej do').state, 'Gmail se, yash@gmail.com se')
  for (const line of ['haan jaldi bhej do', 'haan, bhej do', 'pakka bhej do', 'yes please bhej do']) {
    const turn = advanceEmailSkill(awaiting.state, line)
    assert.equal(turn.sendConfirmed, true, line)
  }
})

test('negation email: "haan nahi mat bhejo" kabhi send nahi, gate wapas preview', () => {
  const awaiting = advanceEmailSkill(advanceEmailSkill(emailPreview().state, 'bhej do').state, 'Gmail se, yash@gmail.com se')
  for (const line of ['haan nahi mat bhejo', 'nahi bhej do', 'mat bhejo', 'nahi, rehne do']) {
    const turn = advanceEmailSkill(awaiting.state, line)
    assert.equal(turn.sendConfirmed, undefined, line)
    assert.equal(turn.state.stage, 'preview', line)
  }
  const preview = advanceEmailSkill(emailPreview().state, 'jaldi mat bhejo')
  assert.equal(preview.prepareSend, undefined)
  assert.equal(preview.state.stage, 'preview')
})

test('urgency hospital: "jaldi book kar do" pehla gate, "haan jaldi" pakki haan, mana kabhi nahi', () => {
  let turn = advanceHealthSkill(null, 'daant me dard hai, Rohini Delhi me dentist dikhana hai')
  turn = advanceHealthSkill(turn.state, 'haan appointment schedule karni hai')
  turn = advanceHealthSkill(turn.state, 'pehla wala')
  turn = advanceHealthSkill(turn.state, 'kal subah')
  turn = advanceHealthSkill(turn.state, 'naam hai Yash')
  turn = advanceHealthSkill(turn.state, '9876543210')
  assert.equal(turn.state.stage, 'summary')
  const summary = turn
  const first = advanceHealthSkill(summary.state, 'jaldi book kar do')
  assert.equal(first.state.stage, 'awaiting_booking_confirmation')
  assert.equal(first.prepareBooking, true)
  assert.equal(first.bookingConfirmed, undefined)
  const pakka = advanceHealthSkill(first.state, 'haan jaldi book kar do')
  assert.equal(pakka.bookingConfirmed, true)
  const mana = advanceHealthSkill(first.state, 'haan nahi, mat book karo')
  assert.equal(mana.bookingConfirmed, undefined)
  assert.equal(mana.state.stage, 'summary')
})

test('urgency page/browser: jaldi bolne par wahi kaam pehchana jata hai', () => {
  assert.deepEqual(parsePageActionCommand('jaldi pehla product kholo'), { kind: 'open_offer', index: 1 })
  assert.deepEqual(parsePageActionCommand('pehla product jaldi kholo'), { kind: 'open_offer', index: 1 })
  assert.deepEqual(parsePageActionCommand('reviews jaldi analyze karo'), { kind: 'analyze_reviews' })
  assert.equal(parsePageActionCommand('jaldi mat kholo pehla product'), null)
  const tabs = [{ id: '1', title: 'x', url: 'https://example.com/' }]
  assert.deepEqual(planConversation('jaldi amazon kholo', tabs).command,
    { kind: 'navigate', url: 'https://www.amazon.in/' })
  assert.deepEqual(planConversation('amazon jaldi kholo', tabs).command,
    { kind: 'navigate', url: 'https://www.amazon.in/' })
  const state = {
    tabId: '1', query: 'ghadi', site: 'amazon' as const,
    searchUrl: 'https://www.amazon.in/s?k=ghadi', resultIndex: 1,
    prompt: 'product_feedback' as const,
  }
  const current = { tabId: '1', url: state.searchUrl }
  assert.deepEqual(planBrowserFeedback('jaldi dusra dikhao', state, current)?.commands,
    [{ kind: 'open_result', index: 2 }])
  assert.equal(planBrowserFeedback('jaldi sasta dikhao', state, current)?.prompt, 'budget')
})

test('correction shopping: mana kiya amount/site/brand kabhi nahi jeet-ta', () => {
  let turn = advanceShoppingRefinement(emptyRefinement(), 'amazon par ghadi chahiye budget 2000')
  assert.equal(turn.state.budget, 2000)
  turn = advanceShoppingRefinement(turn.state, 'budget 2000 nahi, 3000 kar do')
  assert.equal(turn.state.budget, 3000)
  turn = advanceShoppingRefinement(turn.state, 'budget badal ke 5 hazar kar do')
  assert.equal(turn.state.budget, 5000)
  turn = advanceShoppingRefinement(turn.state, 'amazon nahi, flipkart par dikhao')
  assert.equal(turn.state.site, 'flipkart')
  turn = advanceShoppingRefinement(turn.state, 'titan nahi, fastrack brand chahiye')
  assert.equal(turn.state.brand, 'Fastrack')
  turn = advanceShoppingRefinement(turn.state, 'black nahi, white chahiye')
  assert.equal(turn.state.colour, 'white')
})

test('form: boli hui tareekh samjhi jati hai, galat tareekh nakli nahi banti', () => {
  assert.equal(normalizeChakkarDate('15 august 2005'), '2005-08-15')
  assert.equal(normalizeChakkarDate('august 15, 2005'), '2005-08-15')
  assert.equal(normalizeChakkarDate('15/08/2005'), '2005-08-15')
  assert.equal(normalizeChakkarDate('15-8-2005'), '2005-08-15')
  assert.equal(normalizeChakkarDate('2005-08-15'), '2005-08-15')
  assert.equal(normalizeChakkarDate('32/13/2005'), null)
  assert.equal(normalizeChakkarDate('31 february 2005'), null)
  assert.equal(normalizeChakkarDate('kal'), null)
  const dob: PageFormField = {
    field_key: 'dob', label: 'Date of Birth', input_type: 'date',
    required: true, options: [], help: null, sensitive: false, skip_reason: null,
  }
  const state = startChakkar([dob])
  const proposed = proposeChakkarAnswer(state, '15 august 2005')
  assert.equal(proposed.error, null)
  assert.equal(proposed.state.pendingValue, '2005-08-15')
  const galat = proposeChakkarAnswer(state, '32/13/2005')
  assert.match(galat.error || '', /Tareekh samajh nahi aayi/)
  assert.equal(galat.state.stage, 'asking')
  // Dost style sawaal: batao, formal bataiye nahi
  assert.equal(hinglishQuestion(dob), 'Aapki janm tareekh batao')
})

test('aap/tum consistency: jawab me aap hi hai, tum nahi', () => {
  assert.match(socialConversationReply('aap kaise ho') || '', /aap bataiye, kaise hain/)
  assert.match(socialConversationReply('tum kaun ho') || '', /aapki dost jaisi/)
  // browserConversation me tum sirf user ke bolne ki pehchan (input pattern)
  // me hai, jawab me nahi — upar social reply se proof hai.
  for (const rel of [
    'src/utils/formChakkar.ts',
    'src/components/saarthi/SaarthiPanel.tsx',
    'src/components/saarthi/PrivacyMemorySettings.tsx',
  ]) {
    const text = src(rel)
    assert.doesNotMatch(text, /tum batao|tumhara|bataiye|boliye/, rel)
  }
})

test('jawab quality: panel ka English block wapas nahi, plan steps Hinglish', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  for (const english of [
    'Start talking</button>', 'Interrupt and speak', 'End voice conversation',
    'Prices and offers', 'Your shopping request', 'Allow shopping analysis',
    'Delete stored shopping data', 'Browser action verified', 'Reply ready',
    'Execution stopped', 'Retailer-stated offers', 'View evidence source',
    'Observable Execution Timeline', 'Awaiting agent task',
  ]) assert.doesNotMatch(panel, new RegExp(english.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')), english)
  assert.match(panel, /Baat shuru karo/)
  assert.match(panel, /Shopping analysis ki izaazat/)
  // Extension sidepanel wahi aria-label dhoondhta hai jo panel me hai
  assert.match(src('extension/sidepanel.tsx'), /Shopping analysis ki izaazat/)
  assert.equal(describeBrowserCommand({ kind: 'scroll_up' }), 'Upar scroll karo')
  assert.equal(describeBrowserCommand({ kind: 'back' }), 'Peeche jao')
})

test('double-execute rok: confirm raasto par ref guard wiring', () => {
  assert.match(src('src/App.tsx'), /workflowBusyRef\.current = true/)
  assert.match(src('src/App.tsx'), /workflowBusyRef\.current = false/)
  for (const rel of [
    'src/components/saarthi/ReminderBillPanel.tsx',
    'src/components/saarthi/TravelPanel.tsx',
  ]) {
    assert.match(src(rel), /pendingRunRef\.current/, rel)
    assert.match(src(rel), /confirmBoxRef\.current\?\.focus\(\)/, rel)
  }
  const unique = src('src/components/saarthi/UniqueSaarthiPanel.tsx')
  assert.match(unique, /inFlightRef\.current\.has\('alert'\)/)
  assert.match(unique, /inFlightRef\.current\.has\('chakkar-fill'\)/)
  assert.match(unique, /inFlightRef\.current\.has\('form-submit'\)/)
  assert.match(src('src/components/saarthi/FeedbackKnowledgePanel.tsx'), /submitRef\.current/)
})

test('accessibility: keyboard focus dikhta hai, confirm box focus leta hai', () => {
  assert.match(src('src/index.css'), /:focus-visible/)
  assert.match(src('src/components/saarthi/WorkflowPanel.tsx'), /aria-label="Pakki haan wala gate"/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /aria-label="Mic ki awaaz ka level"/)
})
