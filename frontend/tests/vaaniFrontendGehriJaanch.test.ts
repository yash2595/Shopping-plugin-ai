import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { isSensitiveField } from '../src/utils/agentCursor.ts'
import { createTabWork, putTabData, startStep, switchWorkTab } from '../src/utils/multiTab.ts'
import {
  decideSiteAccess, normalizeSiteHost, siteBlockForUrl,
} from '../src/utils/sitePermissions.ts'
import { freshStepEvidence, headerDisplayState } from '../src/utils/whiteBox.ts'
import { isEmailIntent, ledgerEntry } from '../src/skills/saarthiSkills.ts'
import { speechSegments } from '../src/services/voiceConversation.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('band list: aakhri dot wala host aur lamba allow rule band site nahi kholte', () => {
  assert.equal(normalizeSiteHost('amazon.in.'), 'amazon.in')
  const rules = [{ host: 'amazon.in', mode: 'block' as const }]
  assert.equal(siteBlockForUrl(rules, 'https://amazon.in./dp/x').blocked, true)
  assert.equal(siteBlockForUrl(rules, 'https://www.amazon.in./dp/x').blocked, true)
  // Upar wali site band ho to neeche wala allow use nahi khol sakta.
  const mixed = [
    { host: 'amazon.in', mode: 'block' as const },
    { host: 'smile.amazon.in', mode: 'allow' as const },
  ]
  assert.equal(decideSiteAccess(mixed, 'smile.amazon.in').outcome, 'block')
  // Server se aaya rule www/bade akshar me ho tab bhi band rule lage.
  assert.equal(decideSiteAccess(
    [{ host: 'WWW.Amazon.IN.', mode: 'block' as const }], 'amazon.in').outcome, 'block')
})

test('header: purane turn ka completed step naye sawaal par ho gaya nahi bolta', () => {
  const asked = [ledgerEntry('heard', 'general', 'Aapne kaha: ghadi chahiye', 2000)]
  assert.equal(freshStepEvidence([{ status: 'completed', timestamp: 1000 }], asked), false)
  assert.equal(freshStepEvidence([{ status: 'completed', timestamp: 3000 }], asked), true)
  assert.equal(headerDisplayState('completed', asked,
    freshStepEvidence([{ status: 'completed', timestamp: 1000 }], asked)), 'idle')
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /freshStepEvidence\(steps, ledger\)/)
  // Ledger 200 ki seema par bhi nayi entry par neeche jaye.
  assert.match(src('src/components/saarthi/WhiteBoxLedger.tsx'), /lastEntryId/)
  // White-box hisaab panel me sabse upar, pehli nazar me.
  assert.ok(panel.indexOf('<WhiteBoxLedger') < panel.indexOf('Vaani se baat-cheet'))
})

test('grocery: galat servings par wajah dikhti hai, duplicate key nahi', () => {
  const panel = src('src/components/saarthi/GroceryListPanel.tsx')
  assert.match(panel, /servingsGalat/)
  assert.match(panel, /1 se 50 ke beech ki sankhya bolo/)
  assert.match(panel, /key=\{`\$\{item\.key\}-\$\{index\}`\}/)
  assert.match(panel, /JSON\.stringify\(\[dish, servings, haveAtHome, excluded, cartRequested\]\)/)
})

test('cursor: pincode/secret/token/Devanagari sensitive, shopping aam field nahi', () => {
  assert.equal(isSensitiveField({ name: 'pincode' }), true)
  assert.equal(isSensitiveField({ name: 'securityPin' }), true)
  assert.equal(isSensitiveField({ name: 'api_token' }), true)
  assert.equal(isSensitiveField({ label: 'आधार नंबर' }), true)
  assert.equal(isSensitiveField({ label: 'पासवर्ड' }), true)
  assert.equal(isSensitiveField({ name: 'shippingAddress' }), false)
  assert.equal(isSensitiveField({ name: 'shopping_note' }), false)
  const body = src('src/utils/agentCursor.ts')
  assert.equal((body.match(/'pincode', 'securitypin'/g) || []).length, 2,
    'in-page cursor me bhi wahi niyam hona chahiye')
})

test('tone: Vaani feminine hai, masculine roop jawab me nahi', () => {
  for (const rel of [
    'src/skills/saarthiSkills.ts',
    'src/services/voiceConversation.ts',
    'src/utils/multiTab.ts',
  ]) {
    assert.doesNotMatch(src(rel),
      /kar deta hoon|dhoondh deta hoon|nahi bol sakta|vaada nahi kar sakta|samajh nahi pa raha|tab par aa gaya|ko dikhayenge/,
      rel)
  }
})

test('skills routing: mail check karna email draft nahi hai', () => {
  assert.equal(isEmailIntent('mail check karo'), false)
  assert.equal(isEmailIntent('mera email padho'), false)
  assert.equal(isEmailIntent('email draft karo'), true)
  assert.equal(isEmailIntent('leave application likh do'), true)
})

test('voice: lamba jawab 1200 akshar par kat-ta nahi', () => {
  const text = 'Ye ek lambi baat hai jo poori bolni hai. '.repeat(45).trim()
  assert.ok(Array.from(text).length > 1200)
  const parts = speechSegments(text)
  assert.equal(parts.join(' ').replace(/\s+/g, ''), text.replace(/\s+/g, ''))
})

test('multi-tab: prototype naam wali pehchan aur bahut lamba document mana hai', () => {
  const state = createTabWork([
    { id: '1', title: 'Ek', url: 'https://example.com/', isActive: true },
    { id: '__proto__', title: 'Bura', url: 'https://example.com/', isActive: false },
  ])
  assert.equal(state.tabs.length, 1)
  assert.equal(putTabData(state, '1', '__proto__', { x: 1 }).ok, false)
  assert.equal(startStep(state, {
    stepId: 's1', label: 'Kaam', tabId: '1',
    documentId: 'd'.repeat(201), url: 'https://example.com/',
  }).ok, false)
  assert.match(switchWorkTab(state, '1').message, /aa gayi/)
})

test('wake word: busy par chup nahi, panel chhupe to sunna band', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /abhi ek kaam chal raha hai/)
  assert.match(panel, /Panel saamne nahi raha, isliye wake word band kar diya/)
  assert.match(panel, /document\.addEventListener\('visibilitychange', onHidden\)/)
})
