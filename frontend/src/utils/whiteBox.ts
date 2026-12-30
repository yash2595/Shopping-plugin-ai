/**
 * White-box header ka imaandaar niyam.
 *
 * Audit me mila tha: header me "Ho gaya, check kar liya" tab bhi dikh
 * jata tha jab sirf sawaal poochha gaya tha — kyunki runState
 * 'completed' har turn ke ant me set ho jata hai, chahe kaam verify
 * hua ho ya nahi. Ab header wahi dikhayega jo ledger ka aakhri
 * saboot bolta hai: verified entry ya browser ka check kiya hua kaam
 * ho tabhi "ho gaya", warna asal haalat — sawaal baaki hai, kaam chal
 * raha hai, ya taiyaar hoon. Bina saboot "ho gaya" kabhi nahi.
 */
import type { AgentRunState } from '../types/agentEvents'
import type { LedgerEntry, SkillId } from '../skills/saarthiSkills.ts'

export type HeaderDisplayState = AgentRunState | 'needs_input'

/** Hisaab ki seema: aakhri itne kadam screen par rehte hain, usse
 *  purane apne aap hat jate hain — "poora hisaab" ka daava is seema
 *  ke saath hi sach hai, isliye screen par ye likha rehta hai. */
export const LEDGER_LIMIT = 200
export const LEDGER_LIMIT_NOTE =
  `Aakhri ${LEDGER_LIMIT} kadam ka hisaab yahan rehta hai; usse purane kadam apne aap hat jate hain.`

export function headerDisplayState(
  runState: AgentRunState,
  ledger: LedgerEntry[],
  verifiedEvidence = false,
): HeaderDisplayState {
  if (runState !== 'completed') return runState
  const latest = ledger.at(-1)
  if (!latest) return verifiedEvidence ? 'completed' : 'idle'
  if (latest.phase === 'verified') return 'completed'
  if (latest.phase === 'failed') return 'failed'
  if (latest.phase === 'needs_input') return 'needs_input'
  if (latest.phase === 'doing') return 'executing'
  // Sirf suna/samjha hai — kaam verify nahi hua. Browser ka check
  // kiya hua saboot ho tabhi completed, warna taiyaar wali haalat.
  return verifiedEvidence ? 'completed' : 'idle'
}

/** Ledger me har entry ke saath feature ka plain naam. */
export const LEDGER_SKILL_LABELS: Record<SkillId, string> = {
  shopping: 'Shopping',
  email: 'Email',
  navigation: 'Browser',
  health: 'Doctor',
  page: 'Page par kaam',
  general: 'Aam baat',
  reminder: 'Yaad dilana',
  bill: 'Bill',
  travel: 'Yatra',
  shortcut: 'Save kiya kaam',
  grocery: 'Grocery list',
  unique: 'Khaas madad',
  voice: 'Awaaz',
}

/** Browser step ka saboot tabhi taaza hai jab wo aakhri ledger kadam
 *  ke baad ka ho. Purane turn ka completed step naye sawaal par
 *  "ho gaya" nahi bol sakta. */
export function freshStepEvidence(
  steps: Array<{ status: string; timestamp: number }>,
  ledger: LedgerEntry[],
): boolean {
  const latestAt = ledger.at(-1)?.at ?? 0
  return steps.some((step) => step.status === 'completed' && step.timestamp >= latestAt)
}

/** Avatar/orb bhi wahi gated haalat dikhaye jo header dikhata hai:
 *  sirf sawaal poochha ho to "ho gaya" wala chehra kabhi nahi. */
export function gatedAvatarState(
  runState: AgentRunState,
  ledger: LedgerEntry[],
  verifiedEvidence = false,
): AgentRunState {
  const display = headerDisplayState(runState, ledger, verifiedEvidence)
  return display === 'needs_input' ? 'idle' : display
}
