import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { cursorPlanFor, isSensitiveField, showAgentCursorInPage } from '../src/utils/agentCursor.ts'

const src = (path: string) => readFileSync(new URL(`../${path}`, import.meta.url), 'utf8')

test('har page action ka cursor plan hai, label normal tone me', () => {
  for (const kind of ['scroll_to_reviews', 'load_more_reviews', 'capture_reviews', 'capture_doctors', 'read_form', 'capture_travel', 'scroll_down', 'scroll_up', 'open_result']) {
    const plan = cursorPlanFor(kind)
    assert.ok(plan, kind)
    assert.doesNotMatch(plan!.label, /\b(bhai|yaar)\b/i)
  }
  assert.equal(cursorPlanFor('load_more_reviews')?.action, 'click')
  assert.equal(cursorPlanFor('scroll_down')?.action, 'scroll')
  assert.equal(cursorPlanFor('page_state'), null)
})

test('fill cursor pakke field par jata hai, gadbad key par nahi', () => {
  assert.equal(cursorPlanFor('fill_form_field', 'f3')?.selector, '[data-saarthi-form-key="f3"]')
  assert.equal(cursorPlanFor('fill_form_field', 'x;drop'), null)
  assert.equal(cursorPlanFor('fill_form_field'), null)
})

test('password/OTP field sensitive hai, aam field nahi', () => {
  assert.equal(isSensitiveField({ type: 'password' }), true)
  assert.equal(isSensitiveField({ autocomplete: 'one-time-code' }), true)
  assert.equal(isSensitiveField({ name: 'otp_code' }), true)
  assert.equal(isSensitiveField({ ariaLabel: 'CVV' }), true)
  assert.equal(isSensitiveField({ type: 'text', name: 'full_name' }), false)
})

test('in-page cursor user ka kaam nahi rokta aur label text se jata hai', () => {
  const body = showAgentCursorInPage.toString()
  assert.match(body, /pointer-events:none/)
  assert.match(body, /textContent = label/)
  assert.doesNotMatch(body, /innerHTML/)
  assert.match(body, /sensitive/)
})

test('worker cursor dikhata hai, band option aur ledger hisaab ke saath', () => {
  const worker = src('extension/worker.ts')
  assert.match(worker, /showAgentCursorInPage/)
  assert.match(worker, /agentCursorEnabled/)
  assert.match(worker, /cursor_shown/)
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /Agent cursor dikhao/)
  const sidepanel = src('extension/sidepanel.tsx')
  assert.match(sidepanel, /rpc<\{ enabled: boolean \}>\('agentCursor'/)
})
