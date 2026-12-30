import React, { useState } from 'react'
import { apiClient } from '../../services/apiClient.ts'
import type { LedgerPhase } from '../../skills/saarthiSkills.ts'
import {
  LIVE_BACKEND_URL, clearBackendUrl, normalizeBackendUrl,
  resolveBackendUrl, saveBackendUrl, storedBackendUrl,
} from '../../utils/backendConfig.ts'

/**
 * Backend ka pata badalne ki jagah.
 *
 * Extension pehle sirf localhost:8000 se bandha tha. Ab default
 * live backend hai aur user yahan se pata badal sakta hai —
 * apni machine wala (http://localhost:8000) ya koi aur https
 * server. Galat pata yahin rukta hai, purana chupke se nahi
 * chal jata. Extension me worker ko bhi naya pata bheja jata hai
 * aur us site ki izaazat Chrome se mangi jati hai; izaazat na
 * mile to saaf bolti hai ki wahan baat nahi ho payegi.
 */
export const BackendUrlSettings: React.FC<{
  onLedger?: (phase: LedgerPhase, message: string) => void
}> = ({ onLedger }) => {
  const [value, setValue] = useState(apiClient.baseUrl)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const applyToWorker = async (url: string): Promise<string> => {
    const chromeApi = (globalThis as {
      chrome?: {
        runtime?: { sendMessage: (msg: unknown) => Promise<{ ok?: boolean; error?: string }> }
        permissions?: { request: (opts: { origins: string[] }) => Promise<boolean> }
      }
    }).chrome
    if (typeof window !== 'undefined' && window.electronAPI?.setBackendUrl) {
      const reply = await window.electronAPI.setBackendUrl(url).catch(() => null)
      return reply?.ok ? '' : ' Desktop app ko naya pata nahi mila — app dobara kholo.'
    }
    if (!chromeApi?.runtime?.sendMessage
      || typeof location === 'undefined'
      || location.protocol !== 'chrome-extension:') return ''
    // Nayi site se baat karne ki izaazat pehle Chrome se.
    if (chromeApi.permissions?.request) {
      const granted = await chromeApi.permissions.request({
        origins: [`${url}/*`],
      }).catch(() => false)
      if (!granted) {
        return ' Chrome ne is site se baat karne ki izaazat nahi di, isliye extension wahan baat nahi kar payega — izaazat dekar dobara save karo.'
      }
    }
    const reply = await chromeApi.runtime.sendMessage({
      action: 'setBackendUrl', payload: url,
    }).catch(() => null)
    if (!reply?.ok) {
      return ` Extension worker ko naya pata nahi mila (${reply?.error || 'jawab nahi aaya'}) — panel dobara kholo.`
    }
    return ''
  }

  const save = async () => {
    const clean = normalizeBackendUrl(value)
    if (!clean) {
      setError('Pata sahi nahi laga. Poora pata likho, jaise '
        + `${LIVE_BACKEND_URL} — http sirf localhost par chalega. Kuch badla nahi hai.`)
      setStatus('')
      return
    }
    setBusy(true)
    setError('')
    try {
      saveBackendUrl(clean)
      apiClient.setBaseUrl(clean)
      const note = await applyToWorker(clean)
      setValue(clean)
      setStatus(`Backend ka pata ab ${clean} hai.${note}`)
      onLedger?.(note ? 'failed' : 'verified',
        `Backend ka pata ${clean} set kiya.${note}`)
    } finally {
      setBusy(false)
    }
  }

  const reset = async () => {
    clearBackendUrl()
    const fallback = resolveBackendUrl(null,
      typeof location !== 'undefined' ? location : null)
    setBusy(true)
    try {
      apiClient.setBaseUrl(fallback)
      const note = await applyToWorker(fallback)
      setValue(fallback)
      setError('')
      setStatus(`Backend ka pata wapas default ${fallback} ho gaya.${note}`)
      onLedger?.('verified', `Backend ka pata default ${fallback} par wapas rakha.`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <section aria-label="Backend ka pata"
      className="rounded-xl border border-neutral-800 bg-neutral-900/70 p-3 space-y-2 text-xs text-neutral-200">
      <h3 className="font-semibold text-white">Backend ka pata</h3>
      <p className="text-neutral-400">
        Vaani jis server se baat karti hai. Default live server hai
        ({LIVE_BACKEND_URL}). Apni machine par backend chal raha ho
        to http://localhost:8000 likh sakte ho.
        {storedBackendUrl() ? ' Abhi aapka set kiya pata chal raha hai.' : ''}
      </p>
      <label className="block">
        Server ka pata
        <input aria-label="Backend server ka pata" value={value}
          onChange={(event) => setValue(event.target.value)}
          placeholder={LIVE_BACKEND_URL}
          className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-2 text-xs text-white select-text" />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy} onClick={() => void save()}
          className="min-h-11 rounded-lg bg-emerald-800 px-3 py-2 text-xs text-white disabled:opacity-40">
          Pata save karo
        </button>
        <button type="button" disabled={busy} onClick={() => void reset()}
          className="min-h-11 rounded-lg bg-neutral-800 px-3 py-2 text-xs text-white disabled:opacity-40">
          Default par wapas
        </button>
      </div>
      {status && <p role="status" className="text-cyan-200">{status}</p>}
      {error && <p role="alert" className="text-rose-300">{error}</p>}
    </section>
  )
}
