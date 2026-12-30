// Agent cursor: Vaani page par jo kare (click/scroll/type/select),
// wo cursor bankar page par dikhe — white-box ledger ka page wala hissa.
// Niyam: user ka kaam kabhi na roke (pointer-events none), password/OTP
// field par kabhi na jaye, band karne ka option hamesha user ke paas.

export type AgentCursorAction = 'click' | 'scroll' | 'type' | 'select' | 'read'

export interface AgentCursorPlan {
  action: AgentCursorAction
  label: string
  selector: string | null
}

const LABELS: Record<string, AgentCursorPlan> = {
  scroll_to_reviews: { action: 'scroll', label: 'Reviews tak le ja rahi hoon', selector: null },
  load_more_reviews: { action: 'click', label: 'Aur reviews khol rahi hoon', selector: null },
  capture_reviews: { action: 'read', label: 'Reviews padh rahi hoon', selector: null },
  capture_doctors: { action: 'read', label: 'Doctor ki list padh rahi hoon', selector: null },
  read_form: { action: 'read', label: 'Form padh rahi hoon', selector: null },
  capture_travel: { action: 'read', label: 'Options padh rahi hoon', selector: null },
  scroll_down: { action: 'scroll', label: 'Page neeche le ja rahi hoon', selector: null },
  scroll_up: { action: 'scroll', label: 'Page upar le ja rahi hoon', selector: null },
  open_result: { action: 'click', label: 'Ye product khol rahi hoon', selector: null },
}

/** Page action se cursor plan; fill me pakke field par jata hai. */
export function cursorPlanFor(kind: string, fieldKey?: string): AgentCursorPlan | null {
  if (kind === 'fill_form_field') {
    if (!fieldKey || !/^f\d{1,3}$/.test(fieldKey)) return null
    return { action: 'type', label: 'Ye khana bhar rahi hoon', selector: `[data-saarthi-form-key="${fieldKey}"]` }
  }
  return LABELS[kind] || null
}

/** Password/OTP jaisi jagah par cursor kabhi nahi jayega. */
export function isSensitiveField(attrs: {
  type?: string | null; autocomplete?: string | null
  name?: string | null; id?: string | null; ariaLabel?: string | null
  placeholder?: string | null; label?: string | null; title?: string | null
}): boolean {
  const type = (attrs.type || '').toLowerCase()
  const autocomplete = (attrs.autocomplete || '').toLowerCase()
  if (type === 'password') return true
  if (['one-time-code', 'current-password', 'new-password', 'cc-number', 'cc-csc', 'cc-exp', 'cc-exp-month', 'cc-exp-year'].includes(autocomplete)) return true
  // CamelCase/jude naam bhi pakdo: passwordField, userPassword,
  // otpInput, oneTimeCode, aadhaarNumber, bankAccountNo, cardNumber,
  // verificationCode — naam, label ya placeholder, kahin bhi mile.
  const raw = `${attrs.name || ''} ${attrs.id || ''} ${attrs.ariaLabel || ''} ${attrs.placeholder || ''} ${attrs.label || ''} ${attrs.title || ''}`
  const compact = raw.toLowerCase().replace(/[^a-z0-9]/g, '')
  if (/password|passwd|passcode|passphrase|onetimecode|otp|cvv|cvc|mpin|aadhaar|aadhar|uidai|bankaccount|accountnumber|accountno|acctno|ifsc|cardnumber|cardno|creditcard|debitcard|verificationcode|securitycode|secretcode|authcode|confirmationcode|pan(number|card)|passport|upi(id|pin)|walletpin/.test(compact)) return true
  if (/आधार|पासवर्ड|ओटीपी|पिन\s*कोड/.test(raw)) return true
  const tokens = raw.replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z0-9]+/)
  // Akele shabd bhi sensitive hain. 'shopping' jaisi aam baat me pin
  // ghusa hota hai, isliye pin sirf alag shabd/token par pakda jata hai.
  return tokens.some((token) => ['pin', 'pincode', 'securitypin', 'code', 'card', 'account', 'aadhaar', 'aadhar', 'cvv', 'otp', 'secret', 'token'].includes(token))
}

/**
 * Page ke andar chalne wala hissa. executeScript ke liye self-contained
 * hai — bahar ki koi cheez istemal nahi karta. Label textContent se
 * jata hai, page ki baat kabhi HTML nahi banti.
 */
export function showAgentCursorInPage(action: string, label: string, selector: string | null) {
  const ID = 'vaani-agent-cursor'
  const existing = document.getElementById(ID)
  let target: Element | null = null
  if (selector) {
    try { target = document.querySelector(selector) } catch { target = null }
  }
  if (target) {
    const el = target as HTMLElement
    const type = (el.getAttribute('type') || '').toLowerCase()
    const autocomplete = (el.getAttribute('autocomplete') || '').toLowerCase()
    const labelText = el.id
      ? document.querySelector(`label[for="${typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(el.id) : el.id.replace(/[^a-zA-Z0-9_-]/g, '')}"]`)?.textContent || ''
      : el.closest('label')?.textContent || ''
    const raw = `${el.getAttribute('name') || ''} ${el.id || ''} ${el.getAttribute('aria-label') || ''} ${el.getAttribute('placeholder') || ''} ${el.getAttribute('title') || ''} ${labelText}`
    const compact = raw.toLowerCase().replace(/[^a-z0-9]/g, '')
    const tokens = raw.replace(/([a-z0-9])([A-Z])/g, '$1 $2').toLowerCase().split(/[^a-z0-9]+/)
    const sensitive = type === 'password'
      || ['one-time-code', 'current-password', 'new-password', 'cc-number', 'cc-csc', 'cc-exp', 'cc-exp-month', 'cc-exp-year'].includes(autocomplete)
      || /password|passwd|passcode|passphrase|onetimecode|otp|cvv|cvc|mpin|aadhaar|aadhar|uidai|bankaccount|accountnumber|accountno|acctno|ifsc|cardnumber|cardno|creditcard|debitcard|verificationcode|securitycode|secretcode|authcode|confirmationcode|pan(number|card)|passport|upi(id|pin)|walletpin/.test(compact)
      || /आधार|पासवर्ड|ओटीपी|पिन\s*कोड/.test(raw)
      || tokens.some((token) => ['pin', 'pincode', 'securitypin', 'code', 'card', 'account', 'aadhaar', 'aadhar', 'cvv', 'otp', 'secret', 'token'].includes(token))
    if (sensitive) {
      existing?.remove()
      return { shown: false, reason: 'sensitive' }
    }
  }
  const rect = target?.getBoundingClientRect()
  const x = rect && rect.width > 0 ? rect.left + rect.width / 2 : window.innerWidth / 2
  const y = rect && rect.height > 0 ? rect.top + Math.min(rect.height / 2, 40)
    : action === 'scroll' ? window.innerHeight * 0.7 : window.innerHeight / 2

  const root = existing || document.createElement('div')
  root.id = ID
  root.setAttribute('aria-hidden', 'true')
  const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  root.style.cssText = [
    'position:fixed', 'left:0', 'top:0', 'z-index:2147483647',
    'pointer-events:none',
    reducedMotion ? 'transition:none' : 'transition:transform .45s cubic-bezier(.22,.9,.3,1),opacity .3s ease',
    'opacity:1', 'will-change:transform',
  ].join(';')
  if (!existing) {
    const cursor = document.createElement('div')
    cursor.textContent = '➤'
    cursor.style.cssText = [
      'font-size:22px', 'line-height:1', 'color:#6d28d9',
      'text-shadow:0 1px 4px rgba(0,0,0,.45)', 'transform:rotate(90deg)',
      'display:inline-block',
    ].join(';')
    const chip = document.createElement('span')
    chip.dataset.role = 'label'
    chip.style.cssText = [
      'margin-left:14px', 'padding:4px 10px', 'border-radius:999px',
      'background:#1f2937', 'color:#f9fafb', 'font:500 12px/1.4 system-ui,sans-serif',
      'box-shadow:0 4px 14px rgba(0,0,0,.35)', 'white-space:nowrap', 'max-width:calc(100vw - 48px)', 'overflow:hidden', 'text-overflow:ellipsis', 'display:inline-block',
      'vertical-align:middle',
    ].join(';')
    const ring = document.createElement('div')
    ring.dataset.role = 'ring'
    ring.style.cssText = [
      'position:absolute', 'left:-9px', 'top:-9px', 'width:26px', 'height:26px',
      'border-radius:50%', 'border:2px solid #6d28d9', 'opacity:0',
      'transition:transform .5s ease,opacity .5s ease',
    ].join(';')
    root.append(ring, cursor, chip)
    document.documentElement.appendChild(root)
  }
  const chip = root.querySelector('[data-role="label"]')
  if (chip) chip.textContent = label.slice(0, 80)
  // Chip screen se bahar na kate: poori chaudaai naap kar jagah
  // screen ke andar bandho (daayein kinare par chip andar aayega).
  const rootWidth = root.offsetWidth || 180
  const clampedX = Math.max(8, Math.min(x, window.innerWidth - rootWidth - 8))
  const clampedY = Math.max(8, Math.min(y, window.innerHeight - 48))
  root.style.transform = `translate(${Math.round(clampedX)}px,${Math.round(clampedY)}px)`
  const ring = root.querySelector<HTMLElement>('[data-role="ring"]')
  if (ring && (action === 'click' || action === 'type' || action === 'select')) {
    ring.style.transition = 'none'
    ring.style.transform = 'scale(.4)'
    ring.style.opacity = '.9'
    requestAnimationFrame(() => {
      ring.style.transition = 'transform .5s ease,opacity .5s ease'
      ring.style.transform = 'scale(1.6)'
      ring.style.opacity = '0'
    })
  }
  const w = window as unknown as { __vaaniCursorTimer?: number }
  if (w.__vaaniCursorTimer) window.clearTimeout(w.__vaaniCursorTimer)
  w.__vaaniCursorTimer = window.setTimeout(() => {
    root.style.opacity = '0'
    window.setTimeout(() => root.remove(), 350)
  }, 1800)
  return { shown: true, reason: '' }
}

export function hideAgentCursorInPage() {
  document.getElementById('vaani-agent-cursor')?.remove()
  return true
}
