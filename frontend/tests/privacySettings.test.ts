import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ACCOUNT_DELETE_CONFIRMATION,
  CONSENT_EMPTY_MESSAGE,
  DEMO_MODE_LABEL,
  EXPORT_TRUNCATION_NOTE,
  MEMORY_EMPTY_MESSAGE,
  MEMORY_USED_EXPLANATION,
  accountDeleteBlockReason,
  accountDeleteConfirmationHint,
  brainSourcePlainLabel,
  canDeleteAccount,
  consentActionLabel,
  consentEventLabel,
  consentSourceLabel,
  consentTypeLabel,
  deletionSummaryLines,
  demoModeLabel,
  formatSimpleDate,
  humanizeKey,
  isAccountDeleteConfirmation,
  memoryConsentLabel,
  memoryExpiryLabel,
  memoryKindLabel,
  memorySourceLabel,
  validateMemoryEdit,
  workflowStatusPlainLabel,
} from '../src/utils/privacySettings.ts'

// --- Account delete ki exact jaanch ---

test('delete confirmation: exact shabd hi chalega', () => {
  assert.equal(ACCOUNT_DELETE_CONFIRMATION, 'DELETE_MY_ACCOUNT')
  assert.equal(isAccountDeleteConfirmation('DELETE_MY_ACCOUNT'), true)
})

test('delete confirmation: chhote akshar, space, aadha shabd — sab galat', () => {
  assert.equal(isAccountDeleteConfirmation('delete_my_account'), false)
  assert.equal(isAccountDeleteConfirmation('Delete_My_Account'), false)
  assert.equal(isAccountDeleteConfirmation(' DELETE_MY_ACCOUNT'), false)
  assert.equal(isAccountDeleteConfirmation('DELETE_MY_ACCOUNT '), false)
  assert.equal(isAccountDeleteConfirmation('DELETE_MY_ACCOUN'), false)
  assert.equal(isAccountDeleteConfirmation('DELETE MY ACCOUNT'), false)
  assert.equal(isAccountDeleteConfirmation(''), false)
})

test('delete hint: sahi shabd par koi wajah nahi, galat par wajah saaf', () => {
  assert.equal(accountDeleteConfirmationHint('DELETE_MY_ACCOUNT'), null)
  assert.match(accountDeleteConfirmationHint('') || '', /exact shabd/)
  assert.match(
    accountDeleteConfirmationHint(' DELETE_MY_ACCOUNT ') || '',
    /space/,
  )
  assert.match(
    accountDeleteConfirmationHint('delete_my_account') || '',
    /chhote-bade/,
  )
  assert.match(accountDeleteConfirmationHint('DELETE') || '', /galat hai/)
})

test('canDeleteAccount: teeno kadam pure hon tabhi haan', () => {
  const taiyaar = {
    started: true,
    typedConfirmation: 'DELETE_MY_ACCOUNT',
    finalConfirmed: true,
  }
  assert.equal(canDeleteAccount(taiyaar), true)
  assert.equal(canDeleteAccount({ ...taiyaar, started: false }), false)
  assert.equal(canDeleteAccount({ ...taiyaar, finalConfirmed: false }), false)
  assert.equal(
    canDeleteAccount({ ...taiyaar, typedConfirmation: 'delete_my_account' }),
    false,
  )
  assert.equal(canDeleteAccount({ ...taiyaar, typedConfirmation: '' }), false)
})

test('accountDeleteBlockReason: pehli ruki wajah batata hai', () => {
  assert.match(
    accountDeleteBlockReason({
      started: false,
      typedConfirmation: '',
      finalConfirmed: false,
    }) || '',
    /Account mitana hai/,
  )
  assert.match(
    accountDeleteBlockReason({
      started: true,
      typedConfirmation: 'galat',
      finalConfirmed: false,
    }) || '',
    /galat hai/,
  )
  assert.match(
    accountDeleteBlockReason({
      started: true,
      typedConfirmation: 'DELETE_MY_ACCOUNT',
      finalConfirmed: false,
    }) || '',
    /antim confirm/,
  )
  assert.equal(
    accountDeleteBlockReason({
      started: true,
      typedConfirmation: 'DELETE_MY_ACCOUNT',
      finalConfirmed: true,
    }),
    null,
  )
})

// --- Consent labels ---

test('consent type ke plain naam', () => {
  assert.equal(consentTypeLabel('memory'), 'Yaadein istemal karne ki izaazat')
  assert.equal(
    consentTypeLabel('cloud_processing'),
    'Cloud par processing ki izaazat',
  )
  assert.equal(
    consentTypeLabel('page_capture'),
    'Page dekhne (capture) ki izaazat',
  )
  // Anjaan type chhupta nahi, saaf dikhta hai.
  assert.match(consentTypeLabel('location'), /Doosri izaazat/)
})

test('consent action: di ya hatayi', () => {
  assert.equal(consentActionLabel('granted'), 'Izaazat di')
  assert.equal(consentActionLabel('revoked'), 'Izaazat hatayi')
  assert.match(consentActionLabel('paused'), /badlav/)
})

test('consent event ki ek line: kab, kis cheez ki, di ya hatayi', () => {
  const line = consentEventLabel({
    consent_type: 'memory',
    action: 'revoked',
    delete_existing: true,
    deleted_count: 3,
    source: 'settings',
    policy_version: 'v2',
    created_at: '2026-12-21T05:37:00Z',
  })
  assert.match(line, /21 Dec 2026/)
  assert.match(line, /Yaadein istemal karne ki izaazat — Izaazat hatayi/)
  assert.match(line, /purani yaadein bhi mitayi gayi \(3\)/)
  assert.match(line, /settings se/)
  assert.match(line, /policy version v2/)
})

test('consent event: purani yaadein na miti hon to wo daava nahi', () => {
  const line = consentEventLabel({
    consent_type: 'cloud_processing',
    action: 'granted',
    created_at: '2026-12-21T05:37:00Z',
  })
  assert.match(line, /Izaazat di/)
  assert.doesNotMatch(line, /mitayi/)
})

test('consent source ke plain naam', () => {
  assert.equal(consentSourceLabel('settings'), 'settings se')
  assert.equal(consentSourceLabel('system'), 'system ne khud')
  assert.equal(consentSourceLabel('mobile_app'), 'Mobile app')
})

test('consent khaali ho to imaandaar khaali sandesh', () => {
  assert.match(CONSENT_EMPTY_MESSAGE, /koi record nahi hai/)
})

// --- Memory labels ---

test('memory kind ke plain naam: pasand aur baaton ka saar', () => {
  assert.equal(memoryKindLabel('preference'), 'Meri pasand')
  assert.equal(memoryKindLabel('conversation_summary'), 'Baaton ka saar')
  assert.match(memoryKindLabel('note'), /Doosri yaad/)
})

test('memory source ke plain naam', () => {
  assert.equal(memorySourceLabel('user'), 'Tumne bataya tha')
  assert.equal(
    memorySourceLabel('assistant'),
    'Vaani ne baat se samjha tha',
  )
  assert.equal(memorySourceLabel('system'), 'System ne banaya tha')
})

test('humanizeKey: key padhne layak banti hai', () => {
  assert.equal(humanizeKey('favourite_colour'), 'Favourite colour')
  assert.equal(humanizeKey('auto-summary'), 'Auto summary')
  assert.equal(humanizeKey('budget'), 'Budget')
})

test('memory khaali ho to imaandaar khaali sandesh', () => {
  assert.match(MEMORY_EMPTY_MESSAGE, /koi yaad save nahi hai/)
  assert.match(MEMORY_EMPTY_MESSAGE, /badal ya mita sakenge/)
})

test('memory_used ka matlab simple line me, exact shabd', () => {
  assert.equal(
    MEMORY_USED_EXPLANATION,
    'Jawab me yaad lagi thi matlab Vaani ne aapki save ki hui pasand dekhi thi; band ho to yaad istemal nahi hoti.',
  )
})

test('memory consent ki haalat ek line me', () => {
  assert.match(memoryConsentLabel(true), /chalu hain/)
  assert.match(memoryConsentLabel(false), /band hain/)
  assert.match(memoryConsentLabel(false), /istemal nahi hogi/)
  assert.match(memoryConsentLabel(null), /nahi mili/)
  assert.match(memoryConsentLabel(undefined), /nahi mili/)
})

// --- Tareekh aur expiry ---

test('formatSimpleDate: Bharat ke samay me simple tareekh', () => {
  // 05:37 UTC = 11:07 IST
  assert.equal(formatSimpleDate('2026-12-21T05:37:00Z'), '21 Dec 2026, 11:07 am')
  assert.equal(formatSimpleDate('2026-12-31T18:30:00Z'), '1 Jan 2027, 12:00 am')
})

test('formatSimpleDate: tareekh na mile to saaf bolta hai', () => {
  assert.equal(formatSimpleDate(null), 'Tareekh nahi mili')
  assert.equal(formatSimpleDate(undefined), 'Tareekh nahi mili')
  assert.equal(formatSimpleDate(''), 'Tareekh nahi mili')
  assert.equal(formatSimpleDate('ye tareekh nahi hai'), 'Tareekh nahi mili')
})

test('memory expiry: na ho to kabhi expire nahi hogi', () => {
  assert.equal(memoryExpiryLabel(null), 'Kabhi expire nahi hogi')
  assert.equal(memoryExpiryLabel(undefined), 'Kabhi expire nahi hogi')
})

test('memory expiry: beet chuki ho to expire ho chuki hai', () => {
  const now = new Date('2026-12-21T00:00:00Z')
  const label = memoryExpiryLabel('2026-12-01T00:00:00Z', now)
  assert.match(label, /Expire ho chuki hai/)
  assert.match(label, /1 Dec 2026/)
})

test('memory expiry: aane wali ho to tareekh aur din baaki', () => {
  const now = new Date('2026-12-21T00:00:00Z')
  const label = memoryExpiryLabel('2027-01-20T00:00:00Z', now)
  assert.match(label, /20 Jan 2027/)
  assert.match(label, /30 din baaki/)
})

test('memory expiry: kal expire ho to kal tak bolta hai', () => {
  const now = new Date('2026-12-21T00:00:00Z')
  const label = memoryExpiryLabel('2026-12-21T12:00:00Z', now)
  assert.match(label, /kal tak/)
})

test('memory expiry: galat tareekh par andaza nahi', () => {
  assert.equal(
    memoryExpiryLabel('kabhi'),
    'Expire hone ki tareekh nahi mili',
  )
})

// --- Yaad badalne ki jaanch ---

test('validateMemoryEdit: sahi value saaf hokar milti hai', () => {
  const check = validateMemoryEdit('  Neela rang pasand hai  ')
  assert.equal(check.ok, true)
  assert.equal(check.trimmedValue, 'Neela rang pasand hai')
  assert.equal(check.message, null)
})

test('validateMemoryEdit: khaali value nahi chalegi', () => {
  assert.equal(validateMemoryEdit('').ok, false)
  assert.equal(validateMemoryEdit('   ').ok, false)
  assert.match(validateMemoryEdit('').message || '', /khaali nahi/)
})

test('validateMemoryEdit: 2000 akshar se lambi value nahi chalegi', () => {
  assert.equal(validateMemoryEdit('a'.repeat(2000)).ok, true)
  const check = validateMemoryEdit('a'.repeat(2001))
  assert.equal(check.ok, false)
  assert.match(check.message || '', /2000/)
})

// --- Stub / demo / brain imaandaari ---


test('demo mode label: mock/demo par saaf label, asli par koi label nahi', () => {
  assert.equal(DEMO_MODE_LABEL, 'Demo mode — asli AI model nahi chal raha')
  assert.equal(demoModeLabel(true), DEMO_MODE_LABEL)
  assert.equal(demoModeLabel('mock'), DEMO_MODE_LABEL)
  assert.equal(demoModeLabel('demo'), DEMO_MODE_LABEL)
  assert.equal(demoModeLabel(' Mock '), DEMO_MODE_LABEL)
  assert.equal(demoModeLabel(false), null)
  assert.equal(demoModeLabel('gemini'), null)
  assert.equal(demoModeLabel(null), null)
  assert.equal(demoModeLabel(undefined), null)
})

test('brain source: rules ko model kabhi nahi bola', () => {
  assert.equal(
    brainSourcePlainLabel('model', 'gemini'),
    'Asli AI model ne samjha (gemini)',
  )
  assert.match(brainSourcePlainLabel('rules_only'), /AI model istemal nahi hua/)
  assert.match(brainSourcePlainLabel('rules_fallback'), /model ka daava nahi/)
  assert.match(brainSourcePlainLabel('backend_rules'), /taiyaar rules/)
  assert.match(brainSourcePlainLabel('deterministic_route'), /taiyaar raaste/)
  assert.match(brainSourcePlainLabel('emergency_rules'), /Emergency/)
  assert.equal(brainSourcePlainLabel('mock'), DEMO_MODE_LABEL)
  assert.match(brainSourcePlainLabel(null), /nahi mili/)
  assert.match(brainSourcePlainLabel(undefined), /nahi mili/)
})

test('workflow status ke plain naam', () => {
  assert.equal(workflowStatusPlainLabel('running'), 'Chal raha hai')
  assert.equal(
    workflowStatusPlainLabel('waiting_confirmation'),
    'Aapki haan/na par ruka hai',
  )
  assert.equal(workflowStatusPlainLabel('done'), 'Poora ho gaya')
  assert.match(workflowStatusPlainLabel(null), /nahi mili/)
})

test('export note: JSON file aur truncated saaf dikhega', () => {
  assert.match(EXPORT_TRUNCATION_NOTE, /JSON file/)
  assert.match(EXPORT_TRUNCATION_NOTE, /truncated/)
  assert.match(EXPORT_TRUNCATION_NOTE, /chupke se kuch gayab nahi/)
})

// --- Delete result ki ginati ---

test('deletionSummaryLines: kya-kya mita, ginati ke saath', () => {
  const lines = deletionSummaryLines({
    memories: 4,
    consent_events: 2,
    shopping_sessions: 7,
  })
  assert.deepEqual(lines, [
    'Yaadein: 4 mita',
    'Izaazat ka record: 2 mita',
    'Shopping ka record: 7 mita',
  ])
})

test('deletionSummaryLines: anjaan section chhupta nahi, khaali saaf bolta hai', () => {
  assert.deepEqual(deletionSummaryLines({ price_alerts: 1 }), [
    'Price alerts: 1 mita',
  ])
  assert.deepEqual(deletionSummaryLines({}), [
    'Mitane ke liye koi record nahi mila tha.',
  ])
  assert.deepEqual(deletionSummaryLines(null), [])
  assert.deepEqual(deletionSummaryLines(undefined), [])
})

// --- Component ke imaandaari wale hisse (source jaanch) ---
// React render test framework nahi hai, isliye component ki woh shartein
// jo galti se toot sakti hain, source par jaanchi jati hain.

const componentSource = readFileSync(
  new URL(
    '../src/components/saarthi/PrivacyMemorySettings.tsx',
    import.meta.url,
  ),
  'utf8',
)

test('component apiClient import nahi karta — props-driven hai', () => {
  assert.doesNotMatch(componentSource, /apiClient/)
  assert.doesNotMatch(componentSource, /fetch\(/)
})

test('component ke saare button type=button hain', () => {
  const buttons = componentSource.match(/<button/g) || []
  const typed = componentSource.match(/<button\s+type="button"/g) || []
  assert.ok(buttons.length > 0)
  assert.equal(typed.length, buttons.length)
})

test('component me accessibility ke nishan hain', () => {
  assert.match(componentSource, /aria-live="polite"/)
  assert.match(componentSource, /role="alert"/)
  assert.match(componentSource, /htmlFor=/)
  assert.match(componentSource, /role="switch"/)
  assert.match(componentSource, /focus-visible:outline/)
})

test('component me khatarnak kaam confirm ke bina nahi chalta', () => {
  // Yaad band karne ke do raaste, saari yaadein aur account — sab confirm wale.
  assert.match(componentSource, /Sirf istemal band karo, yaadein rehne do/)
  assert.match(
    componentSource,
    /Istemal band karo aur purani yaadein bhi mitao/,
  )
  assert.match(componentSource, /Pakka saari/)
  assert.match(componentSource, /Antim confirm: pakka account mita dein\?/)
  assert.match(componentSource, /canDeleteAccount\(deleteFlowState\)/)
})

test('component me provider haalat aur demo label imaandaari se dikhte hain', () => {
  // Email/booking juda hai ya nahi — health integrations se dynamic,
  // purana hamesha-stub wala label ab nahi hai.
  assert.match(componentSource, /integrationsStatusLines\(integrationsStatus\)/)
  assert.match(componentSource, /Email aur booking account/)
  assert.match(componentSource, /koi key yahan nahi dalti/)
  assert.match(componentSource, /demoModeLabel/)
})

test('component me raw JSON panel nahi hai', () => {
  assert.doesNotMatch(componentSource, /JSON\.stringify/)
  assert.doesNotMatch(componentSource, /<pre/)
})
