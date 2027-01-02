import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { ledgerEntry, SKILL_REGISTRY } from '../src/skills/saarthiSkills.ts'
import { headerDisplayState, LEDGER_SKILL_LABELS } from '../src/utils/whiteBox.ts'
import { statusLabel } from '../src/utils/statusLabels.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('header: sirf sawaal poochha ho to "ho gaya" kabhi nahi', () => {
  const asked = [
    ledgerEntry('heard', 'general', 'Aapne kaha: "ghadi chahiye"'),
    ledgerEntry('understood', 'general', 'Brain: ghadi, budget batao'),
    ledgerEntry('needs_input', 'general', 'Brain ko ek baat aur chahiye'),
  ]
  assert.equal(headerDisplayState('completed', asked), 'needs_input')
  assert.equal(statusLabel(headerDisplayState('completed', asked)), 'Aapse poochhna hai')
  // Sirf suna/samjha — kaam verify nahi, taiyaar wali haalat.
  assert.equal(headerDisplayState('completed', asked.slice(0, 2)), 'idle')
  // Khaali ledger, koi saboot nahi — ho gaya nahi.
  assert.equal(headerDisplayState('completed', []), 'idle')
  // Kaam chal raha hai to wahi dikhe.
  assert.equal(headerDisplayState('completed',
    [ledgerEntry('doing', 'shopping', 'Khoj raha hoon')]), 'executing')
  // Fail hua to fail hi dikhe, completed ke peeche na chhupe.
  assert.equal(headerDisplayState('completed',
    [ledgerEntry('failed', 'email', 'Mail nahi gaya')]), 'failed')
})

test('header: verify saboot ho tabhi "ho gaya, check kar liya"', () => {
  const done = [
    ledgerEntry('doing', 'email', 'Mail bhej rahi hoon'),
    ledgerEntry('verified', 'email', 'Mail gaya, message id mila'),
  ]
  assert.equal(headerDisplayState('completed', done), 'completed')
  assert.equal(statusLabel(headerDisplayState('completed', done)), 'Ho gaya, check kar liya')
  // Browser ka check kiya hua kaam bhi saboot hai.
  assert.equal(headerDisplayState('completed',
    [ledgerEntry('understood', 'navigation', 'Amazon kholna hai')], true), 'completed')
  // Chalti haalat ledger se nahi badalti.
  assert.equal(headerDisplayState('processing', done), 'processing')
  assert.equal(headerDisplayState('failed', done), 'failed')
})

test('ledger screen par saamne khula hai, aakhri 200 kadam ki seema saaf likhi hai', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  const ledger = src('src/components/saarthi/WhiteBoxLedger.tsx')
  // Aakhri 10 wala daba hua hisaab gaya.
  assert.doesNotMatch(panel, /ledger\.slice\(-10\)/)
  assert.match(panel, /<WhiteBoxLedger ledger=\{ledger\} \/>/)
  // Ledger understood wale scroll hisse se pehle, apna khula hissa.
  assert.ok(panel.indexOf('<WhiteBoxLedger') < panel.indexOf('Vaani jo samjhi'))
  // Poori list render hoti hai, kata hua hissa nahi.
  assert.match(ledger, /ledger\.map\(\(entry\)/)
  assert.doesNotMatch(ledger, /\.slice\(/)
  assert.match(ledger, /Jo suna, jo samjhi, jo kiya/)
  // Purana hisaab App me 200 kadam tak rehta hai, 40 par gayab nahi.
  assert.match(src('src/App.tsx'), /slice\(-LEDGER_LIMIT\)/)
  assert.match(ledger, /LEDGER_LIMIT_NOTE/)
  // Browser steps bhi poore, aakhri 8 nahi; detail band dabba nahi.
  assert.doesNotMatch(panel, /steps\.slice\(-8\)/)
  assert.match(panel, /<details open className="space-y-3 text-neutral-400">/)
})

test('har feature ledger me hai — shortcuts aur grocery samet', () => {
  const ids = SKILL_REGISTRY.map((skill) => skill.id)
  assert.ok(ids.includes('grocery'), 'grocery chip gayab')
  assert.ok(ids.includes('shortcut'), 'shortcut chip gayab')
  for (const skill of SKILL_REGISTRY) {
    assert.ok(LEDGER_SKILL_LABELS[skill.id], `ledger naam gayab: ${skill.id}`)
  }
  // Shortcut panel har kadam ledger ko deta hai.
  const shortcut = src('src/components/saarthi/ShortcutSchedulePanel.tsx')
  assert.match(shortcut, /onLedger\?: \(phase: LedgerPhase/)
  for (const phase of ['understood', 'doing', 'verified', 'failed', 'needs_input']) {
    assert.match(shortcut, new RegExp(`say\\('${phase}'|say\\([^)]*'${phase}'`), phase)
  }
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'),
    /<ShortcutSchedulePanel onLedger=\{onShortcutLedger\} onShortcutsChanged=\{onShortcutsChanged\} refreshNonce=\{shortcutScheduleRefresh\} \/>/)
  // Grocery brain intent alag skill se ledger me, cart par haan gate.
  const app = src('src/App.tsx')
  assert.match(app, /route\.intent === 'grocery_recipe'/)
  assert.match(app, /ledgerEntry\('understood', 'grocery'/)
  assert.match(app, /onShortcutLedger=\{\(phase, message\) => recordLedger\(\[ledgerEntry\(phase, 'shortcut', message\)\]\)\}/)
})

test('tone normal hai — ledger/header me bhai-yaar sambodhan nahi', () => {
  for (const rel of [
    'src/components/saarthi/WhiteBoxLedger.tsx',
    'src/components/saarthi/SaarthiHeader.tsx',
    'src/utils/whiteBox.ts',
  ]) {
    assert.doesNotMatch(src(rel), /\b(bhai|yaar)\b/i, rel)
  }
})
