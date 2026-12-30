/**
 * Memory greeting frontend (parity C3 ka screen/voice hissa).
 *
 * Asal greeting backend GET /v1/memory/greeting se aati hai — sirf
 * rakhi hui yaad se, consent band ho to aam greeting. Frontend apni
 * taraf se pehchan kabhi invent nahi karta: jawab samajh na aaye ya
 * consent band dikhe to pehchan wali line screen/voice par nahi
 * jayegi, aam greeting hi chalegi.
 */

export interface MemoryGreeting {
  recognized: boolean
  memoryEnabled: boolean
  /** Izaazat poochhi gayi hai ya nahi. Purana backend na de to
   *  poochha hua maano — onboarding ka sawaal baar-baar nahi. */
  consentAsked: boolean
  greeting: string
  basedOn: string[]
}

export const GENERIC_GREETING = 'Namaste, main Vaani hoon. Bataiye, aaj kya karna hai?'

/** Backend jawab ko jaancho; kuch bhi gadbad ho to null (aam greeting chalegi). */
export function normalizeMemoryGreeting(raw: unknown): MemoryGreeting | null {
  if (!raw || typeof raw !== 'object') return null
  const value = raw as Record<string, unknown>
  if (typeof value.recognized !== 'boolean' || typeof value.memory_enabled !== 'boolean') return null
  if (typeof value.greeting !== 'string' || !value.greeting.trim()) return null
  if (value.greeting.length > 600) return null
  const basedOn = Array.isArray(value.based_on)
    ? value.based_on.filter((item): item is string => typeof item === 'string' && item.length <= 80)
    : []
  // Consent band hai to pehchan ka daava screen par kabhi nahi,
  // backend se galti se recognized aa bhi jaye to yahin ruk jayega.
  const consentAsked = value.consent_asked !== false
  if (!value.memory_enabled) {
    return {
      recognized: false, memoryEnabled: false, consentAsked,
      greeting: GENERIC_GREETING, basedOn: [],
    }
  }
  return {
    recognized: value.recognized,
    memoryEnabled: true,
    consentAsked,
    greeting: value.greeting.trim(),
    basedOn: value.recognized ? basedOn : [],
  }
}

/** based_on ke raw key ko plain Hinglish me — white-box, par raw code nahi. */
export function greetingBasedOnLabel(basedOn: string[]): string | null {
  if (!basedOn.length) return null
  const labels = basedOn.map((item) => {
    if (item === 'naam') return 'aapka rakha hua naam'
    if (item.startsWith('conversation_summary')) return 'pichli baat-cheet ki rakhi yaad'
    if (item.startsWith('preference')) return 'aapki rakhi pasand'
    return 'rakhi hui yaad'
  })
  return `Ye pehchan ${[...new Set(labels)].join(' aur ')} se hai. Yaad band karte hi ye nahi dikhega.`
}

export const MEMORY_GREETING_OFF_NOTE =
  'Yaad (memory) band hai, isliye pehchan wali greeting nahi dikhai. Izaazat denge tabhi dusri baar pehchan kar salaam karungi.'

/** Onboarding par pehli baar izaazat ka sawaal — saaf, bina dabav.
 *  Na bolne par kuch store nahi hoga aur sawaal dobara nahi aayega. */
export const MEMORY_CONSENT_QUESTION =
  'Ek baat poochhni thi: kya main aapki pasand aur purani baatein yaad rakhun, '
  + 'taaki dusri baar pehchan sakun aur baat wahi se aage badhe? '
  + 'Yaad aap kabhi bhi settings me dekh, badal ya mita sakte hain. '
  + 'Na bolenge to kuch store nahi hoga.'
