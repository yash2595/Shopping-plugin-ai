import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { detectWakeWord, wakeRestartDecision, WAKE_WORD_NOTE, WAKE_MAX_RESTARTS } from '../src/utils/wakeWord.ts'
import { siteBlockForUrl, decideSiteAccess } from '../src/utils/sitePermissions.ts'
import { LEDGER_LIMIT, LEDGER_LIMIT_NOTE, LEDGER_SKILL_LABELS, gatedAvatarState } from '../src/utils/whiteBox.ts'
import { isSensitiveField } from '../src/utils/agentCursor.ts'
import { ledgerEntry } from '../src/skills/saarthiSkills.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('naam Vaani: title/header/greeting/panel/toolbar/extension, Saarthi user ko nahi dikhta', () => {
  assert.match(src('index.html'), /<title>Vaani/)
  assert.match(src('orb-overlay.html'), /<title>Vaani<\/title>/)
  assert.match(src('extension/sidepanel.html'), /<title>Vaani/)
  assert.match(src('extension/package.mjs'), /name: 'Vaani/)
  assert.match(src('extension/package.mjs'), /default_title: 'Vaani kholo'/)
  assert.match(src('src/components/saarthi/SaarthiHeader.tsx'), />\s*VAANI\s*</)
  assert.match(src('src/components/browser/BrowserToolbar.tsx'), /aria-label="Vaani kholo ya band karo"/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /Vaani, aapki dost jaisi saathi/)
  assert.match(src('src/utils/memoryGreeting.ts'), /Namaste, main Vaani hoon\. Bataiye/)
  // User-visible standalone Saarthi in mukhya screen files me nahi.
  for (const rel of ['index.html', 'src/components/saarthi/SaarthiPanel.tsx',
    'src/components/saarthi/SaarthiHeader.tsx', 'src/components/browser/BrowserToolbar.tsx']) {
    assert.doesNotMatch(src(rel), /(?<![A-Za-z_])Saarthi(?![A-Za-z_])/, rel)
  }
})

test('tone: feminine Vaani, aap sambodhan, output me bhai/yaar nahi', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /kar rahi hoon/)
  assert.doesNotMatch(panel, /kar raha hoon|bhejunga|karunga/)
  const skills = src('src/skills/saarthiSkills.ts')
  assert.doesNotMatch(skills, /nahi bhejunga|nahi karunga|nahi dunga/)
})

test('wake word: confidence 0 ya kamzor bharosa pass nahi, sahi naam pass', () => {
  assert.equal(detectWakeWord('Vaani', { confidence: 0 }).wake, false)
  assert.equal(detectWakeWord('Vaani', { confidence: 0.3 }).wake, false)
  assert.equal(detectWakeWord('Vaani', { confidence: Number.NaN }).wake, false)
  assert.equal(detectWakeWord('Vaani', { confidence: 2 }).wake, false)
  assert.equal(detectWakeWord('Vaani', { confidence: 0.9 }).wake, true)
  assert.equal(detectWakeWord('Vaani ghadi dikhao', { confidence: null }).wake, true)
})

test('wake word: restart loop seema par rukta hai, note sach bolta hai', () => {
  assert.equal(wakeRestartDecision(0).restart, true)
  assert.equal(wakeRestartDecision(WAKE_MAX_RESTARTS).restart, false)
  assert.match(wakeRestartDecision(WAKE_MAX_RESTARTS).reason || '', /rok diya hai/)
  assert.match(WAKE_WORD_NOTE, /izaazat apne aap on nahi hoti/)
  assert.match(WAKE_WORD_NOTE, /bilkul offline nahi/)
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /wakeRestartDecision\(restartTimes\.length\)/)
  assert.match(panel, /not-allowed/)
  // Jagte hi consent auto-on nahi: wake raasta fromWake ke saath,
  // aur consent band ho to ledger needs_input.
  assert.match(panel, /startVoiceRef\.current\(true\)/)
  assert.match(panel, /if \(!fromWake && !speechConsent\)/)
  assert.match(panel, /if \(!fromWake && !analysisConsent\)/)
  assert.match(panel, /onLedger\?\.\('needs_input', 'voice'/)
  assert.match(panel, /onLedger\?\.\('heard', 'voice'/)
})

test('site-block: band site aur uske sub-domain bhi rukte hain, wajah ke saath', () => {
  const rules = [{ host: 'amazon.in', mode: 'block' as const }]
  assert.equal(siteBlockForUrl(rules, 'https://www.amazon.in/dp/x').blocked, true)
  assert.equal(siteBlockForUrl(rules, 'https://smile.amazon.in/').blocked, true)
  assert.match(siteBlockForUrl(rules, 'https://www.amazon.in/')!.reason, /band list/)
  assert.match(siteBlockForUrl(rules, 'https://www.amazon.in/')!.reason, /khola nahi gaya/)
  assert.equal(siteBlockForUrl(rules, 'https://example.com/').blocked, false)
  assert.equal(siteBlockForUrl([{ host: 'example.com', mode: 'allow' }], 'https://example.com/').blocked, false)
  assert.equal(decideSiteAccess(rules, 'smile.amazon.in').outcome, 'block')
  // Asal navigation raasto par guard laga hai, sirf panel check nahi.
  const app = src('src/App.tsx')
  assert.match(app, /const block = targetUrl \? siteBlock\(targetUrl\) : null/)
  assert.match(app, /ledgerEntry\('failed', 'navigation', block\.reason\)/)
  assert.match(app, /onSiteRulesChanged=\{\(rules\) => \{ siteRulesRef\.current = rules \}\}/)
  assert.match(src('src/components/saarthi/SitePermissionsPanel.tsx'), /onRulesChanged/)
})

test('ledger: 200 seema likhi hai, feature naam sahi, shopping main flow entries', () => {
  assert.equal(LEDGER_LIMIT, 200)
  assert.match(LEDGER_LIMIT_NOTE, /Aakhri 200 kadam/)
  assert.equal(LEDGER_SKILL_LABELS.grocery, 'Grocery list')
  assert.equal(LEDGER_SKILL_LABELS.unique, 'Khaas madad')
  assert.equal(LEDGER_SKILL_LABELS.voice, 'Awaaz')
  const app = src('src/App.tsx')
  assert.match(app, /slice\(-LEDGER_LIMIT\)/)
  assert.match(app, /ledgerEntry\('heard', social \? 'general' : 'shopping'/)
  assert.match(app, /ledgerEntry\('doing', 'shopping', 'Chuna hua option khol rahi hoon\.'\)/)
  assert.match(app, /onLedger=\{\(phase, message\) => recordLedger\(\[ledgerEntry\(phase, 'unique', message\)\]\)\}/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /onLedger\?\.\(phase, 'grocery', message\)/)
  assert.match(src('src/components/saarthi/ReminderBillPanel.tsx'), /'reminder' \| 'bill'/)
})

test('clear confirm + label sach, consent on par chupke clear nahi', () => {
  const header = src('src/components/saarthi/SaarthiHeader.tsx')
  assert.match(header, /Baat-cheet aur hisaab saaf karo/)
  assert.match(header, /Haan, pakka saaf karo/)
  assert.match(header, /Server par rakha data isse nahi mitega/)
  const app = src('src/App.tsx')
  assert.match(app, /if \(!allowed\) handleClearExecution\(\)/)
  assert.match(app, /kuch saaf nahi kiya/)
})

test('ho gaya saboot se bada nahi: avatar/orb gated, completion label gated', () => {
  const asked = [ledgerEntry('needs_input', 'general', 'Budget batao')]
  assert.equal(gatedAvatarState('completed', asked, false), 'idle')
  assert.equal(gatedAvatarState('completed', [ledgerEntry('verified', 'shopping', 'Ho gaya')], false), 'completed')
  assert.equal(gatedAvatarState('completed', [], true), 'completed')
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /gatedAvatarState\(runState, ledger, verifiedEvidence\)/)
  assert.match(panel, /navigationRun\?\.status === 'completed' \? 'Browser ka kaam check kar liya'/)
  assert.match(src('src/App.tsx'), /orbRunState = gatedAvatarState/)
  assert.match(src('src/components/browser/BrowserShell.tsx'), /runState=\{orbRunState \|\| agentRunState\}/)
})

test('backend status taaza, web preview nakli tab title nahi, reminder seema screen par', () => {
  const app = src('src/App.tsx')
  assert.match(app, /apiClient\.getHealth\(\)/)
  assert.match(app, /setInterval\(check, 30_000\)/)
  assert.match(app, /Web preview — page nahi khula/)
  assert.doesNotMatch(app, /title: 'Google'/)
  assert.match(src('src/data/mockBrowserData.ts'), /title: 'Naya tab'/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /Server se judav:/)
  const reminder = src('src/components/saarthi/ReminderBillPanel.tsx')
  assert.match(reminder, /phone wala alarm nahi/)
  assert.match(reminder, /panel\/app band ho to samay par/)
})

test('shortcut trigger phrase boli se milti hai, ho gaya sirf workflow done par', () => {
  const app = src('src/App.tsx')
  assert.match(app, /normalizePhrase\(row\.trigger_phrase\) === normalizePhrase\(question\)/)
  assert.match(app, /apiClient\.runShortcutByPhrase\(phrase\)/)
  assert.match(app, /askParityConfirmation\(\s+\{ action: 'shortcut_run'/)
  assert.match(app, /handlePendingParity/)
  assert.match(app, /\['done', 'completed'\]\.includes\(workflowStatus\)/)
  const panel = src('src/components/saarthi/ShortcutSchedulePanel.tsx')
  assert.match(panel, /onShortcutsChanged/)
  assert.match(panel, /runDone \? 'verified' : 'doing'/)
})

test('form submit line sach: Vaani submit button nahi dabati', () => {
  const unique = src('src/components/saarthi/UniqueSaarthiPanel.tsx')
  assert.match(unique, /Submit wala button Vaani kabhi nahi dabati/)
  assert.match(unique, /asal submit aapko khud usi site par karna hoga/)
  assert.match(unique, /page par asal submit hua ya nahi iska saboot yahan nahi hai/)
  assert.doesNotMatch(unique, /Backend ne kaha form submit ho gaya/)
})

test('dead button nahi: extension panel band, card band, cursor checkbox asal haalat', () => {
  const shell = src('src/components/browser/BrowserShell.tsx')
  assert.match(shell, /extensionPanelClosed/)
  assert.match(shell, /vaani:close-side-panel/)
  assert.match(shell, /Vaani kholo/)
  assert.match(src('extension/sidepanel.tsx'), /sidePanel\.close/)
  const app = src('src/App.tsx')
  assert.match(app, /dismissedEmailKey/)
  assert.match(app, /dismissedHealthKey/)
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /checked=\{cursorOn === true\}/)
  assert.match(panel, /Web preview me page wala cursor uplabdh nahi hai/)
  assert.doesNotMatch(panel, /aria-label="Agent cursor dikhao" defaultChecked/)
  assert.match(src('electron/preload.ts'), /getAgentCursorEnabled/)
  assert.match(src('extension/sidepanel.tsx'), /getAgentCursorEnabled/)
})

test('grocery retry aur stale guard', () => {
  const grocery = src('src/components/saarthi/GroceryListPanel.tsx')
  assert.match(grocery, /Dobara koshish karo/)
  assert.match(grocery, /requestSeq/)
  assert.match(grocery, /Nakli list nahi dikha rahi hoon/)
})

test('evidence link suraksha check ke bina nahi khulta', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /safeConversationUrl\(item\.source_url\) === item\.source_url/)
  assert.match(panel, /suraksha jaanch me nahi aaya/)
})

test('cursor sensitive field: aadhaar/account/card/code, chip clamp', () => {
  assert.equal(isSensitiveField({ name: 'aadhaar_number' }), true)
  assert.equal(isSensitiveField({ label: 'Bank account number' }), true)
  assert.equal(isSensitiveField({ placeholder: 'Card number likho' }), true)
  assert.equal(isSensitiveField({ name: 'verification_code' }), true)
  assert.equal(isSensitiveField({ autocomplete: 'cc-exp' }), true)
  assert.equal(isSensitiveField({ name: 'city' }), false)
  const cursor = src('src/utils/agentCursor.ts')
  assert.match(cursor, /innerWidth - rootWidth - 8/)
  assert.match(cursor, /prefers-reduced-motion/)
})

test('panel max-w, composer na kate, feedback ek baar, tab keyboard/aria, reduced-motion, select-text', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /w-\[min\(370px,100vw\)\]/)
  assert.match(panel, /max-w-\[100vw\]/)
  assert.match(panel, /select-text/)
  assert.match(panel, /flex-1 min-h-0 overflow-y-auto/)
  assert.equal(panel.split('<FeedbackKnowledgePanel').length - 1, 1)
  const toolbar = src('src/components/browser/BrowserToolbar.tsx')
  assert.match(toolbar, /role="tablist"/)
  assert.match(toolbar, /aria-selected=\{isActive\}/)
  assert.match(toolbar, /ArrowRight/)
  assert.match(toolbar, /aria-pressed=\{isSaarthiPanelOpen\}/)
  assert.match(src('src/index.css'), /prefers-reduced-motion: reduce/)
  assert.match(src('src/components/saarthi/SaarthiAvatar.css'), /prefers-reduced-motion/)
  assert.doesNotMatch(src('src/components/browser/BrowserShell.tsx'), /bg-neutral-950 select-none/)
})

test('feedback ek jawab par do baar nahi jata', () => {
  const feedback = src('src/components/saarthi/FeedbackKnowledgePanel.tsx')
  assert.match(feedback, /feedbackSent/)
  assert.match(feedback, /feedbackSent\[turn\.id\]/)
})
