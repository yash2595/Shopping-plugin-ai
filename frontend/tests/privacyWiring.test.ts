import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

// Privacy screen ka jod (wiring) bandha rahe: settings asal me panel me
// dikhe, export download bane, delete bina exact shabd ke aage na badhe,
// aur stub/demo imaandaari screen par rahe. Render framework nahi hai,
// isliye ye source-assertion tests hain — asal render live NOT VERIFIED.
const app = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
const panel = readFileSync(new URL('../src/components/saarthi/SaarthiPanel.tsx', import.meta.url), 'utf8')
const shell = readFileSync(new URL('../src/components/browser/BrowserShell.tsx', import.meta.url), 'utf8')
const settings = readFileSync(new URL('../src/components/saarthi/PrivacyMemorySettings.tsx', import.meta.url), 'utf8')

test('settings screen App se Shell hote hue Panel tak jaati hai', () => {
  assert.match(app, /<PrivacyMemorySettings/)
  assert.match(app, /privacySettings=\{/)
  assert.match(shell, /privacySettings=\{privacySettings\}/)
  assert.match(panel, /\{privacySettings\}/)
  assert.match(panel, /Data, privacy aur meri yaadein/)
})

test('export asal download banata hai aur truncated imaandaari se batata hai', () => {
  assert.match(app, /apiClient\.exportOwnData\(\)/)
  assert.match(app, /URL\.createObjectURL\(exported\.blob\)/)
  assert.match(app, /link\.download = exported\.filename/)
  assert.match(app, /hasTruncatedSections/)
  assert.match(app, /truncated saaf likha hai/)
})

test('memory consent, badalna, mitana — sab asal API se jude hain', () => {
  for (const call of [
    'apiClient.getMemoryConsent()',
    'apiClient.listMemories()',
    'apiClient.listConsentEvents(',
    'apiClient.setMemoryConsent(',
    'apiClient.updateMemory(',
    'apiClient.deleteMemory(',
    'apiClient.deleteAllMemories()',
  ]) assert.ok(app.includes(call), call)
})

test('account delete exact shabd aur safai ke saath juda hai', () => {
  assert.match(app, /apiClient\.deleteAccount\(confirmation\)/)
  assert.match(settings, /DELETE_MY_ACCOUNT/)
  assert.match(app, /setAccountDeletionResult\(result\)/)
  assert.match(app, /setAnalysisConsent\(false\)/)
  assert.match(app, /Bahari identity wala account isse nahi mita/)
})

test('stub aur demo imaandaari screen par hai, nakli chalu button nahi', () => {
  assert.match(settings, /integrationsStatusLines\(integrationsStatus\)/)
  assert.match(app, /integrationsStatus=\{healthInfo\?\.integrations \?\? null\}/)
  assert.match(app, /demoMode=\{healthInfo \? isMockBrain\(healthInfo\) : undefined\}/)
  assert.match(app, /apiClient\.getHealth\(\)/)
})

test('privacy load fail ho to wajah dikhti hai, andaza nahi', () => {
  assert.match(app, /Privacy settings ki haalat nahi mil payi/)
  assert.match(app, /error=\{privacyError\}/)
})
