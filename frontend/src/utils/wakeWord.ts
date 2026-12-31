/** Wake word "Vaani": galat jagna kam rakhne ke niyam.
 * - Sirf baat ki shuruaat me Vaani/Vani/वाणी ho tabhi jagegi;
 *   beech me naam aaye to nahi (kisi aur se baat ho sakti hai).
 * - Confidence mile aur kam ho — 0 bhi — to nahi jagegi. Kuch
 *   browser confidence dete hi nahi (null); tab naam hi saboot hai.
 * - Ek baar jagke cooldown: wahi awaaz dobara nahi jagayegi.
 * Transcript yahan se aage nahi jata; jagna hi iska kaam hai. */
export interface WakeDecision { wake: boolean; command: string; reason: string }
const WAKE = /^(?:hey\s+|hi\s+|hello\s+|namaste\s+)?(?:vaani|vani|wani|वाणी|वानी)(?:\s*[,!.:;-]\s*|\s+|$)/i
export function detectWakeWord(
  transcript: string,
  options: { confidence?: number | null; now?: number; lastWakeAt?: number; cooldownMs?: number } = {},
): WakeDecision {
  const clean = String(transcript || '').trim().slice(0, 500)
  if (!clean) return { wake: false, command: '', reason: 'Kuch suna hi nahi.' }
  const match = WAKE.exec(clean)
  if (!match) return { wake: false, command: '', reason: 'Vaani naam shuruaat me nahi suna, isliye nahi jagi.' }
  if (typeof options.confidence === 'number'
    && (!Number.isFinite(options.confidence) || options.confidence < 0.6 || options.confidence > 1)) {
    return { wake: false, command: '', reason: 'Awaaz saaf nahi lagi, galat jagna rokne ke liye nahi jagi.' }
  }
  const now = options.now ?? Date.now()
  const cooldown = options.cooldownMs ?? 3000
  if (options.lastWakeAt && now - options.lastWakeAt < cooldown) {
    return { wake: false, command: '', reason: 'Abhi-abhi jagi thi, dobara nahi jagi.' }
  }
  return { wake: true, command: clean.slice(match[0].length).trim(), reason: 'Vaani naam suna, jag gayi.' }
}

/** Sunna baar-baar ruk jaye to restart loop nahi chalega: ek minute
 *  me zyada se zyada 5 dobara-koshish, har baar thoda ruk kar. Seema
 *  paar ho to ruk jao aur wajah screen par bolo. */
export const WAKE_MAX_RESTARTS = 5
export const WAKE_RESTART_WINDOW_MS = 60_000
export function wakeRestartDecision(
  restartsInWindow: number,
): { restart: boolean; delayMs: number; reason: string } {
  if (!Number.isInteger(restartsInWindow) || restartsInWindow < 0
    || restartsInWindow >= WAKE_MAX_RESTARTS) {
    return {
      restart: false, delayMs: 0,
      reason: 'Wake word sunna baar-baar ruk raha hai, isliye rok diya hai. Mic ki izaazat dekh kar phir on karein, ya "Baat shuru karo" dabayein.',
    }
  }
  return { restart: true, delayMs: Math.min(500 * 2 ** restartsInWindow, 8000), reason: '' }
}

export const WAKE_WORD_NOTE =
  'Wake word band rehta hai jab tak aap khud on na karein. On ho to panel khula rehne par mic browser ki sunne wali seva se sirf "Vaani" naam ki jaanch karta hai — awaaz us seva tak ja sakti hai, isliye ye bilkul offline nahi hai. Naam ke bina koi baat Vaani ke kaam me aage nahi jati aur kuch save nahi hota. Naam sunne par bhi bolke baat aur jaanch ki izaazat apne aap on nahi hoti; wo izaazat pehle se on ho tabhi baat shuru hogi. Band karte hi sunna ruk jata hai.'
