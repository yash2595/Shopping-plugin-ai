import assert from 'node:assert/strict'
import { existsSync, readFileSync } from 'node:fs'
import test from 'node:test'
import { SAARTHI_GREETING, SKILL_REGISTRY, LEDGER_LABELS } from '../src/skills/saarthiSkills.ts'
import { statusLabel, actionLabel } from '../src/utils/statusLabels.ts'
import { travelIntentFromText } from '../src/utils/travel.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('demo chakkar pehla kadam: greeting Hinglish, har feature chip ek nazar me', () => {
  assert.equal(SAARTHI_GREETING, 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?')
  const ids = SKILL_REGISTRY.map((skill) => skill.id)
  for (const id of ['shopping', 'email', 'navigation', 'health', 'page', 'reminder', 'bill', 'travel'] as const) {
    assert.ok(ids.includes(id), `chip gayab: ${id}`)
  }
  // Yatra chip asal me yatra raaste par jaata hai, nakli chip nahi hai.
  const travel = SKILL_REGISTRY.find((skill) => skill.id === 'travel')!
  assert.equal(travelIntentFromText(travel.examples[0]), 'train')
  assert.equal(travelIntentFromText(travel.examples[1]), 'hotel')
})

test('suna/samjha/kiya/verify ke label plain Hinglish hain', () => {
  assert.deepEqual(LEDGER_LABELS, {
    heard: 'Suna',
    understood: 'Samjhi',
    doing: 'Kar rahi hoon',
    verified: 'Ho gaya, check kar liya',
    failed: 'Nahi ho paya',
    needs_input: 'Aapse poochh rahi hoon',
  })
})

test('raw English status screen par nahi aata, anjaan haalat imaandaar hai', () => {
  for (const status of ['idle', 'listening', 'processing', 'executing', 'completed', 'failed',
    'pending', 'running', 'planned', 'paused', 'cancelled', 'unknown', 'searching', 'partial',
    'needs_input', 'awaiting_browser']) {
    const label = statusLabel(status)
    assert.notEqual(label, status, status)
    assert.doesNotMatch(label, /_|ing\b/, `${status} -> ${label}`)
  }
  assert.equal(statusLabel('kuch_anjaan'), 'Haalat pakki nahi hai')
  assert.equal(statusLabel(null), 'Haalat pakki nahi hai')
  assert.equal(actionLabel('navigate'), 'Page khola')
  assert.equal(actionLabel('scroll_to_reviews'), 'Reviews tak gaya')
  assert.equal(actionLabel('anjaan_action'), 'Kaam')
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.doesNotMatch(panel, />\{step\.status\}<|· \{navigationRun\.status\}<|^\s*\{runState\}\s*$/m)
  assert.match(panel, /statusLabel\(step\.status\)/)
  assert.doesNotMatch(src('src/components/saarthi/SaarthiHeader.tsx'), /runState\.toUpperCase/)
  assert.doesNotMatch(src('src/components/saarthi/ExecutionTimeline.tsx'), />\s*\{step\.status\}/)
})

test('web preview me nakli Google/search nahi, imaandaar khaali haalat hai', () => {
  const viewport = src('src/components/browser/BrowserViewport.tsx')
  for (const fake of ['1,420,000', "I'm Feeling Lucky", 'Google Search', '34.8k stars',
    'Search Google or type a URL', 'Simulated Realistic']) {
    assert.ok(!viewport.includes(fake), `nakli cheez wapas aayi: ${fake}`)
  }
  assert.match(viewport, /nakli page ya\s*\n?\s*nakli search result nahi dikhaya jayega/)
  assert.match(viewport, /Vaani kya-kya kar sakti hai/)
  for (const feature of ['Shopping', 'Email draft', 'Doctor / hospital', 'Form bharna', 'Yaad aur bill', 'Yatra']) {
    assert.ok(viewport.includes(feature), feature)
  }
  assert.match(viewport, /Paise wala kaam/)
})

test('browser chrome: dead button nahi, surakshit wala daava asal haalat par', () => {
  assert.equal(existsSync(new URL('../src/components/browser/BrowserSidebar.tsx', import.meta.url)), false)
  assert.doesNotMatch(src('src/components/browser/BrowserShell.tsx'), /BrowserSidebar/)
  const toolbar = src('src/components/browser/BrowserToolbar.tsx')
  for (const english of ['COPILOT BROWSER', 'Agent Sandboxed', '>Copilot<', '>Secure<']) {
    assert.ok(!toolbar.includes(english), english)
  }
  assert.match(toolbar, /isDesktop && currentUrl\.startsWith\('https:\/\/'\)/)
  assert.match(toolbar, /Web preview — asal page nahi khula/)
  assert.match(toolbar, /disabled=\{!isDesktop\}/)
  assert.doesNotMatch(toolbar, /bookmark/)
})

test('demo chakkar gate screen par saaf hain: email, hospital, form', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /Abhi bheja nahi hai/)
  assert.match(panel, /Haan, pakka bhej do/)
  assert.match(panel, /Abhi book nahi hua hai/)
  assert.match(panel, /Haan, pakka book kar do/)
  const unique = src('src/components/saarthi/UniqueSaarthiPanel.tsx')
  assert.match(unique, /Page par abhi kuch nahi bhara hai\. Haan kahenge tabhi bharungi\./)
  assert.match(unique, /Submit abhi nahi hua/)
})

test('reminder/bill/yatra/privacy/feedback ki khaali haalat aur seema saaf hai', () => {
  const reminderBill = src('src/components/saarthi/ReminderBillPanel.tsx')
  assert.match(reminderBill, /Abhi koi aane wala reminder nahi hai/)
  assert.match(reminderBill, /Abhi koi bill ya recharge note nahi hai/)
  const travel = src('src/components/saarthi/TravelPanel.tsx')
  assert.match(travel, /Abhi koi yatra plan nahi hai/)
  assert.match(travel, /Ye booking nahi hai, paisa kahin nahi jayega/)
  const feedback = src('src/components/saarthi/FeedbackKnowledgePanel.tsx')
  assert.match(feedback, /Mera jawab sahi tha\?/)
  assert.match(feedback, /Apne data me khojo/)
  assert.match(src('src/components/saarthi/PrivacyMemorySettings.tsx'), /koi jhootha daava nahi/)
})

test('App/awaaz/browser-plan ke English jawab wapas nahi aaye', () => {
  const app = src('src/App.tsx')
  for (const english of ['Understanding your request', 'Saved shopping could not',
    'Review filtering is unavailable', 'Please specify the website',
    'Shopping analysis is unavailable', 'Analysis allowed for this app session',
    'Optional cloud AI fallback allowed', 'Navigation orchestration']) {
    assert.ok(!app.includes(english), english)
  }
  const voice = src('src/services/voiceConversation.ts')
  for (const english of ['Voice conversation is off', 'Start talking', 'Test speaker',
    'Default microphone', 'Please try a shorter request']) {
    assert.ok(!voice.includes(english), english)
  }
  const nav = src('src/services/navigationOrchestrator.ts')
  for (const english of ['Browser plan completed', 'Unsafe navigation', 'no cheapest-price claim',
    'Navigation plan ready']) {
    assert.ok(!nav.includes(english), english)
  }
  assert.match(src('index.html'), /<title>Vaani/)
  assert.doesNotMatch(src('index.html'), /Copilot Browser/)
  assert.doesNotMatch(src('extension/package.mjs'), /Shopping Copilot/)
})

test('audit round: erase ka poora scope screen par sach hai, English raw nahi', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /Rakhi hui saari jaankari mitao/)
  assert.doesNotMatch(panel, /Rakhi hui shopping jaankari mitao/)
  for (const scope of ['yaadein', 'feedback', 'reminder', 'bill', 'yatra plan',
    'email draft', 'doctor request', 'form/study']) {
    assert.ok(panel.includes(scope), `erase scope gayab: ${scope}`)
  }
  assert.match(panel, /Web preview me chal raha hai/)
  const app = src('src/App.tsx')
  for (const english of ['Local browser work stopped', 'Saved shopping restored',
    'Browser tabs could not be refreshed', 'Deleting stored shopping data',
    'Stored shopping sessions', 'Today:']) {
    assert.ok(!app.includes(english), english)
  }
  for (const [rel, english] of [
    ['src/services/navigationOrchestrator.ts', 'This work was already attempted'],
    ['src/services/voiceConversation.ts', 'no speech recognizer'],
    ['src/services/voiceConversation.ts', 'speech service is unavailable'],
    ['src/utils/offerExtractor.ts', 'No loaded review cards'],
    ['src/utils/snapshotExtractor.ts', 'shopping service is unavailable'],
    ['extension/sidepanel.tsx', 'Vaani could not open'],
    ['extension/worker.ts', 'Browser loading stopped'],
    ['electron/main.ts', 'Bring the product tab to the foreground'],
    ['electron/main.ts', 'Unsupported page action'],
    ['electron/main.ts', 'No active web view'],
  ] as const) {
    assert.ok(!src(rel).includes(english), `${rel}: ${english}`)
  }
})
