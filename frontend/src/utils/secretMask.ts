/**
 * Screen par secret kabhi plain nahi.
 *
 * User bol/type kar de "mera OTP 482913 hai" ya "password hunter2"
 * to heard/ledger/conversation me wo plain dikh jata tha. Ye mask
 * har screen-bound text par lagta hai (ledgerEntry, conversation
 * turn, heard line). Asal value backend ko bhejna iska kaam nahi —
 * ye sirf dikhane wali copy saaf karta hai.
 *
 * Niyam: label ke saath aayi value (password/OTP/CVV/PIN/token…)
 * hamesha mask; card jaisa lamba ank-samooh mask (aakhri 4 bhi
 * nahi — screen par zaroorat hi nahi). Aam baat (budget, size,
 * daam, phone ka zikr bina label) waise ki waisi rehti hai.
 */

export const SECRET_MASK = '••••••'

const LABEL =
  '(?:password|passwd|passcode|pwd|otp|one[\\s-]?time\\s+(?:password|code)|'
  + 'cvv|cvc|pin|mpin|upi\\s*pin|atm\\s*pin|secret(?:\\s*key)?|'
  + 'api[\\s-]?key|access\\s*token|token|'
  + 'पासवर्ड|ओटीपी|पिन)'

// "password: hunter2" / "otp=482913" / "mera password hunter2 hai"
// "password hai hunter2" — label ke baad wala pehla token value hai,
// jab tak wo aam shabd (hai/is/kya/mat…) na ho.
const LABELLED = new RegExp(
  `\\b(${LABEL}(?:\\s+(?:code|number|no\\.?))?)(\\s*(?:hai|is|:|=|-)?\\s*)(\\S+)`,
  'gi',
)

const NOT_A_VALUE = new Set([
  'hai', 'is', 'kya', 'mat', 'nahi', 'nahin', 'batao', 'bata', 'do',
  'dena', 'chahiye', 'bhool', 'gaya', 'gayi', 'galat', 'sahi',
  'kabhi', 'kisi', 'ko', 'me', 'mein', 'par', 'wala', 'wali',
  'aaya', 'aayi', 'aata', 'lagao', 'daalo', 'dalo', 'type',
  'karo', 'karna', 'rakho', 'badlo', 'change', 'reset',
])

// Card jaisa samooh: 13-19 ank, beech me space/dash chalega.
const CARD_LIKE = /\b(?:\d[ -]?){12,18}\d\b/g

export function maskSecrets(text: string): string {
  if (!text) return text
  let out = text.replace(LABELLED, (whole, label: string, sep: string, value: string) => {
    const clean = value.replace(/[.,!?।"']+$/u, '')
    if (!clean || NOT_A_VALUE.has(clean.toLowerCase())) return whole
    const tail = value.slice(clean.length)
    return `${label}${sep}${SECRET_MASK}${tail}`
  })
  out = out.replace(CARD_LIKE, (match) => {
    const digits = match.replace(/\D/g, '')
    return digits.length >= 13 && digits.length <= 19 ? SECRET_MASK : match
  })
  return out
}

/** Text me secret label + value hai kya (test/ledger note ke liye). */
export function hasSecret(text: string): boolean {
  return maskSecrets(text) !== text
}
