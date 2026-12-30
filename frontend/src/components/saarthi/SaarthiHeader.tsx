import React, { useState } from 'react'
import {
  Compass,
  RotateCcw,
  Minimize2,
  Activity,
  CheckCircle2,
  XCircle,
  Loader2,
} from 'lucide-react'
import { statusLabel } from '../../utils/statusLabels'
import type { HeaderDisplayState } from '../../utils/whiteBox.ts'

interface SaarthiHeaderProps {
  /** Ledger ke saboot se bandhi haalat — bina verify "ho gaya" nahi. */
  runState: HeaderDisplayState
  onClearChat: () => void
  onTogglePanel: () => void
  activeTabTitle: string
}

export const SaarthiHeader: React.FC<SaarthiHeaderProps> = ({
  runState,
  onClearChat,
  onTogglePanel,
  activeTabTitle,
}) => {
  const isExecuting = runState === 'executing'
  const isCompleted = runState === 'completed'
  const isFailed = runState === 'failed'
  const isNeedsInput = runState === 'needs_input'
  const [confirmClear, setConfirmClear] = useState(false)

  return (
    <header className="p-3 bg-neutral-950/95 border-b border-neutral-800 shrink-0 select-none">
      <div className="flex items-center justify-between">
      {/* Brand & Status Indicator */}
      <div className="flex items-center gap-2.5">
        <div
          className="relative flex items-center justify-center w-7 h-7 rounded-lg text-white shadow-md transition-all"
          style={{
            background: 'radial-gradient(circle at 35% 30%, #38bdf8 0%, #1e40af 50%, #0b193d 90%)',
            boxShadow: '0 0 15px rgba(56, 189, 248, 0.4)',
          }}
        >
          <Compass className="w-3.5 h-3.5 text-cyan-200" />
          <span className="absolute -top-0.5 -right-0.5 flex h-2 w-2">
            {isExecuting && (
              <span className="animate-ping motion-reduce:animate-none absolute inline-flex h-full w-full rounded-full bg-cyan-400 opacity-75" />
            )}
            <span
              className={`relative inline-flex rounded-full h-2 w-2 ${
                isCompleted
                  ? 'bg-emerald-400'
                  : isFailed
                    ? 'bg-rose-500'
                    : isNeedsInput
                      ? 'bg-amber-300'
                    : isExecuting
                      ? 'bg-cyan-400'
                      : 'bg-emerald-500'
              }`}
            />
          </span>
        </div>

        <div>
          <div className="flex items-center gap-1.5">
            <span className="font-bold tracking-tight text-white text-xs">
              VAANI
            </span>
            <span
              className={`text-[9px] font-mono font-medium px-1.5 py-0.2 rounded border ${
                isCompleted
                  ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300'
                  : isFailed
                    ? 'border-rose-500/30 bg-rose-500/10 text-rose-300'
                    : isNeedsInput
                      ? 'border-amber-500/30 bg-amber-500/10 text-amber-300'
                    : isExecuting
                      ? 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300'
                      : 'border-neutral-700 bg-neutral-800 text-neutral-400'
              }`}
            >
              {statusLabel(runState)}
            </span>
          </div>
          <div className="flex items-center gap-1 text-[10px] text-neutral-400 mt-0.5">
            {isExecuting ? (
              <Loader2 className="w-2.5 h-2.5 animate-spin motion-reduce:animate-none text-cyan-400" />
            ) : isCompleted ? (
              <CheckCircle2 className="w-2.5 h-2.5 text-emerald-400" />
            ) : isFailed ? (
              <XCircle className="w-2.5 h-2.5 text-rose-400" />
            ) : (
              <Activity className="w-2.5 h-2.5 text-emerald-400" />
            )}
            <span className="truncate max-w-[170px] text-neutral-300 font-sans">{activeTabTitle}</span>
          </div>
        </div>
      </div>

      {/* Action Controls */}
      <div className="flex items-center gap-1 text-neutral-400">
        <button
          type="button"
          onClick={() => setConfirmClear((value) => !value)}
          aria-expanded={confirmClear}
          aria-label="Baat-cheet aur hisaab saaf karo"
          className="flex min-h-11 min-w-11 items-center justify-center rounded-lg hover:text-white hover:bg-neutral-800/80 transition-colors"
          title="Baat-cheet aur hisaab saaf karo"
        >
          <RotateCcw className="w-3.5 h-3.5" />
        </button>
        <button
          type="button"
          onClick={onTogglePanel}
          aria-label="Vaani panel band karo"
          className="flex min-h-11 min-w-11 items-center justify-center rounded-lg hover:text-white hover:bg-neutral-800/80 transition-colors"
          title="Vaani panel band karo"
        >
          <Minimize2 className="w-3.5 h-3.5" />
        </button>
      </div>
      </div>
      {confirmClear && (
        <div role="group" aria-label="Saaf karna pakka karo" className="mt-2 rounded-lg border border-amber-800 bg-amber-950/30 p-2 text-[11px] leading-relaxed text-neutral-200">
          <p>Pakka saaf karein? Is screen ki baat-cheet, hisaab, cards aur chalta kaam mit jayega aur cloud wali izaazat band ho jayegi. Server par rakha data isse nahi mitega.</p>
          <div className="mt-2 flex flex-wrap gap-3">
            <button type="button" className="underline text-amber-200"
              onClick={() => { setConfirmClear(false); onClearChat() }}>
              Haan, pakka saaf karo
            </button>
            <button type="button" className="underline text-neutral-300"
              onClick={() => setConfirmClear(false)}>
              Rehne do
            </button>
          </div>
        </div>
      )}
    </header>
  )
}
