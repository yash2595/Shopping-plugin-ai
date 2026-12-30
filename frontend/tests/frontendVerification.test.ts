import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  advanceEmailSkill, advanceShoppingRefinement, emptyRefinement,
  type EmailSkillState,
} from '../src/skills/saarthiSkills.ts'
import { isSensitiveField } from '../src/utils/agentCursor.ts'
import { fillFormFieldInPage, readFormInPage } from '../src/utils/pageActions.ts'
import { parseFixture, withFixture, type MiniElement } from './fixtures/miniDom.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('shopping budget decimal: 1.5 lakh matlab 150000, 5 lakh nahi', () => {
  const laptop = advanceShoppingRefinement(
    emptyRefinement(), 'flipkart par 1.5 lakh ke andar laptop dilwao')
  assert.equal(laptop.state.budget, 150000)
  assert.match(laptop.navigateUrl || '', /under%20150000/)
  const ghadi = advanceShoppingRefinement(
    emptyRefinement(), 'amazon par 2.5 hazar ke andar ghadi dilwao')
  assert.equal(ghadi.state.budget, 2500)
  const correction = advanceShoppingRefinement(
    emptyRefinement(), 'amazon par ghadi dilwao, budget 2000 nahi 2.5 hazar kar do')
  assert.equal(correction.state.budget, 2500)
})

test('shopping colour: aakhri bina-mana zikr jeet-ta hai', () => {
  assert.equal(advanceShoppingRefinement(
    emptyRefinement(), 'amazon par white aur black ghadi dilwao').state.colour, 'black')
  assert.equal(advanceShoppingRefinement(
    emptyRefinement(), 'amazon par black aur white ghadi dilwao').state.colour, 'white')
  assert.equal(advanceShoppingRefinement(
    emptyRefinement(), 'amazon par black nahi white ghadi dilwao').state.colour, 'white')
})

test('email sender: mana kiya provider nahi jeet-ta', () => {
  const base: EmailSkillState = {
    stage: 'collect_sender', recipient: 'boss@example.com',
    draft: { recipient: 'boss@example.com', subject: 'Leave', body: 'x' },
  }
  assert.deepEqual(
    advanceEmailSkill(base, 'Outlook nahi, Gmail se yash@gmail.com se').state.sender,
    { sender_provider: 'gmail', sender_from_address: 'yash@gmail.com' })
  assert.deepEqual(
    advanceEmailSkill(base, 'Gmail nahi, Outlook se yash@company.com se').state.sender,
    { sender_provider: 'outlook', sender_from_address: 'yash@company.com' })
})

test('agent cursor sensitive: jude/camel naam bhi password/OTP hain', () => {
  for (const attrs of [
    { name: 'passwordField' }, { name: 'userPassword' }, { name: 'otpInput' },
    { name: 'otp_code' }, { name: 'oneTimeCode' }, { name: 'cvvNumber' },
    { name: 'passcode' }, { ariaLabel: 'Enter OTP' },
  ]) assert.equal(isSensitiveField(attrs), true, JSON.stringify(attrs))
  // Aam naam galti se sensitive nahi: shipping me pin hai par token nahi.
  assert.equal(isSensitiveField({ type: 'text', name: 'shipping_address' }), false)
  assert.equal(isSensitiveField({ type: 'text', name: 'full_name' }), false)
})

test('form: otp_code/userPassword khud bharna hai, chakkar bhar nahi sakta', () => {
  const page = parseFixture(`<!doctype html><html><body><form>
    <label for="n">Full Name</label><input id="n" name="full_name" type="text">
    <label for="o">Verification code</label><input id="o" name="otp_code" type="text">
    <label for="p">Create account</label><input id="p" name="userPassword" type="text">
    <label for="c">Code</label><input id="c" name="code" type="text" autocomplete="one-time-code">
  </form></body></html>`, 'https://example.test/form')
  withFixture(page, () => {
    const form = readFormInPage(40)
    assert.equal(form.fields.length, 4)
    assert.match(form.fields[1].skip_reason || '', /OTP/)
    assert.match(form.fields[2].skip_reason || '', /Password/)
    assert.match(form.fields[3].skip_reason || '', /OTP/)
    // Dusri deewar: seedha fill bulaya jaye tab bhi OTP/password nahi bharega.
    for (const field of form.fields.slice(1)) {
      assert.equal(fillFormFieldInPage(field.field_key, field.label, '123456').filled, false)
    }
    assert.equal((page.document.getElementById('o') as MiniElement).value, '')
    assert.equal((page.document.getElementById('p') as MiniElement).value, '')
    // Aam field ab bhi bharta hai.
    assert.equal(fillFormFieldInPage(form.fields[0].field_key, 'Full Name', 'Ramesh').verified, true)
  })
})

test('wiring: busy runState se, electron cursor band option ke saath', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /const busy = runState === 'processing' \|\| runState === 'executing'/)
  assert.match(panel, /setAgentCursorEnabled/)
  assert.match(panel, /memoryConsentError/)
  const main = src('electron/main.ts')
  assert.match(main, /browser:agent-cursor/)
  assert.match(main, /showAgentCursor\(wc, data\.kind, data\.field_key\)/)
  assert.match(main, /showAgentCursor\(wc, 'open_result'\)/)
  assert.match(src('electron/preload.ts'), /setAgentCursorEnabled/)
  assert.match(src('extension/sidepanel.tsx'), /getAgentCursorEnabled/)
})
