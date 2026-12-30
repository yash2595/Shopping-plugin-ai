import React, { useEffect, useRef } from 'react'
import { LEDGER_LABELS, type LedgerEntry, type LedgerPhase } from '../../skills/saarthiSkills.ts'
import { LEDGER_LIMIT_NOTE, LEDGER_SKILL_LABELS } from '../../utils/whiteBox.ts'

/**
 * White-box hisaab — screen par saamne, khula.
 *
 * Pehle ye ledger scroll wale hisse ke sabse neeche daba tha, sirf
 * aakhri 10 entries dikhti thi aur purana hisaab gayab ho jata tha.
 * Ab ye apna alag hissa hai jo hamesha dikhta hai: jo suna, jo
 * samjhi, jo kar rahi hoon, jo check hua — aakhri 200 kadam ka
 * hisaab, apne scroll ke saath. Nayi entry aane par neeche le jata hai,
 * lekin user purana padh raha ho to uski jagah nahi cheenta.
 */

const PHASE_DOT: Record<LedgerPhase, string> = {
  heard: 'bg-neutral-400',
  understood: 'bg-sky-400',
  doing: 'bg-cyan-300 animate-pulse motion-reduce:animate-none',
  verified: 'bg-emerald-400',
  failed: 'bg-rose-400',
  needs_input: 'bg-amber-300',
}

const PHASE_TEXT: Record<LedgerPhase, string> = {
  heard: 'text-neutral-300',
  understood: 'text-sky-300',
  doing: 'text-cyan-300',
  verified: 'text-emerald-300',
  failed: 'text-rose-300',
  needs_input: 'text-amber-300',
}

const LEGEND: LedgerPhase[] = ['heard', 'understood', 'doing', 'verified', 'needs_input', 'failed']

function timeLabel(at: number): string {
  return new Date(at).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' })
}

export const WhiteBoxLedger: React.FC<{ ledger: LedgerEntry[] }> = ({ ledger }) => {
  const listRef = useRef<HTMLOListElement | null>(null)
  const nearBottom = useRef(true)

  const lastEntryId = ledger.at(-1)?.id
  useEffect(() => {
    const list = listRef.current
    if (list && nearBottom.current) list.scrollTop = list.scrollHeight
  }, [ledger.length, lastEntryId])

  return (
    <section
      aria-label="Jo suna, jo samjhi, jo kiya — aakhri 200 kadam ka hisaab"
      className="shrink-0 border-b border-cyan-900/70 bg-gradient-to-b from-neutral-950 to-cyan-950/25 px-4 py-3 select-text"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-xs font-semibold tracking-tight text-white">
          Jo suna, jo samjhi, jo kiya
        </h2>
        <span className="text-[10px] text-neutral-400">
          {ledger.length === 0 ? 'abhi kuch nahi hua' : `${ledger.length} kadam ka hisaab`}
        </span>
      </div>
      <p className="mt-1 text-[10px] leading-relaxed text-neutral-500">{LEDGER_LIMIT_NOTE}</p>
      <div className="mt-1.5 flex flex-wrap gap-x-3 gap-y-1" aria-hidden="true">
        {LEGEND.map((phase) => (
          <span key={phase} className="inline-flex items-center gap-1 text-[10px] text-neutral-400">
            <span className={`h-1.5 w-1.5 rounded-full ${PHASE_DOT[phase]}`} />
            {LEDGER_LABELS[phase]}
          </span>
        ))}
      </div>
      {ledger.length === 0 ? (
        <p className="mt-2 text-[11px] leading-relaxed text-neutral-400">
          Kuch bolo ya type karo — jo sunungi, jo samjhungi aur jo karungi,
          sab yahan khula dikhega. Kuch bhi chhupa nahi rahega.
        </p>
      ) : (
        <ol
          ref={listRef}
          aria-label="Jo hua uska hisaab, aakhri 200 kadam tak"
          className="mt-2 max-h-44 space-y-1 overflow-y-auto pr-1"
          onScroll={(event) => {
            const list = event.currentTarget
            nearBottom.current = list.scrollHeight - list.scrollTop - list.clientHeight < 48
          }}
        >
          {ledger.map((entry) => (
            <li
              key={entry.id}
              className="flex items-start gap-2 rounded-lg bg-neutral-900/70 px-2.5 py-1.5 text-[11px] leading-relaxed"
            >
              <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full ${PHASE_DOT[entry.phase]}`} />
              <span className="min-w-0 flex-1 text-neutral-200">
                <span className={`font-semibold ${PHASE_TEXT[entry.phase]}`}>
                  {LEDGER_LABELS[entry.phase]}:
                </span>{' '}
                <span className="select-text">{entry.message}</span>
              </span>
              <span className="shrink-0 text-right text-[9px] leading-tight text-neutral-500">
                {LEDGER_SKILL_LABELS[entry.skill]}
                <br />
                {timeLabel(entry.at)}
              </span>
            </li>
          ))}
        </ol>
      )}
    </section>
  )
}
