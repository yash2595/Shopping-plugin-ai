import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  SITE_PERMISSIONS_LOCAL_NOTE,
  SITE_PERMISSION_MODE_LABELS,
  decideSiteAccess,
  isFinancialHost,
  normalizeSiteHost,
  removeSiteRule,
  upsertSiteRule,
  type SitePermissionMode,
} from '../../utils/sitePermissions.ts'
import { SITE_PERMISSIONS_SERVER_NOTE } from '../../types/parity.ts'
import { apiClient, type ShoppingApiClient } from '../../services/apiClient.ts'

const MODES: SitePermissionMode[] = ['allow', 'confirm', 'block']

interface PanelRule {
  host: string
  mode: SitePermissionMode
  /** Server wali entry ki pehchan; local niyam me nahi hoti. */
  id?: string
  financial?: boolean
}

type Source = 'loading' | 'server' | 'local'

export interface SitePermissionsPanelProps {
  /** Niyam badle to App ko bhi milein — band site asal navigation
   *  par bhi ruke, sirf is panel ke check me nahi. */
  onRulesChanged?: (rules: { host: string; mode: SitePermissionMode }[]) => void
  client?: Pick<ShoppingApiClient,
    'listSitePermissions' | 'setSitePermission'
    | 'deleteSitePermission' | 'checkSitePermission'>
}

/**
 * Per-site permission setting (parity A4): kaun si site par Vaani
 * ja sakta hai, kahan har baar poochhegi, kahan bilkul nahi jayegi.
 * Backend API se judta hai (maujooda token hi, naya anonymous
 * account kabhi nahi). Backend na mile/account na juda ho to
 * imaandaar local label ke saath isi screen ki yaad par rehta hai —
 * nakli save kabhi nahi, aur server mode me save fail ho to niyam
 * chupke se local bhi nahi banta.
 */
export const SitePermissionsPanel: React.FC<SitePermissionsPanelProps> = ({
  client = apiClient,
  onRulesChanged,
}) => {
  const [source, setSource] = useState<Source>('loading')
  const [rules, setRules] = useState<PanelRule[]>([])
  const [siteInput, setSiteInput] = useState('')
  const [mode, setMode] = useState<SitePermissionMode>('confirm')
  const [status, setStatus] = useState('')
  const [checkInput, setCheckInput] = useState('')
  const [serverCheck, setServerCheck] = useState('')
  const [busy, setBusy] = useState(true)
  const [confirmRemove, setConfirmRemove] = useState('')
  const mounted = useRef(true)
  const rulesChangedRef = useRef(onRulesChanged)
  useEffect(() => { rulesChangedRef.current = onRulesChanged }, [onRulesChanged])
  useEffect(() => {
    rulesChangedRef.current?.(rules.map((rule) => ({ host: rule.host, mode: rule.mode })))
  }, [rules])

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const load = useCallback(async (manual = false) => {
    if (manual) setBusy(true)
    try {
      const rows = await client.listSitePermissions()
      if (!mounted.current) return
      setRules(rows.map((row) => ({
        host: row.host, mode: row.permission,
        id: row.id, financial: row.financial,
      })))
      if (source === 'local' && rules.length > 0) {
        // Screen par bane niyam server par the hi nahi; list badalte
        // hi ye baat saaf bolo, chupke se gayab kabhi nahi.
        setStatus('Server se jud gaya. Is screen par bane niyam server par save nahi the, isliye list ab server wali hai — jo niyam chahiye, wo phir se lagao, tab server par save hoga.')
      }
      setSource('server')
    } catch {
      if (!mounted.current) return
      // Backend/account nahi mila: local haalat, label saaf rahega.
      setSource('local')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }, [client, source, rules.length])

  useEffect(() => {
    let cancelled = false
    client.listSitePermissions()
      .then((rows) => {
        if (cancelled) return
        setRules(rows.map((row) => ({
          host: row.host, mode: row.permission,
          id: row.id, financial: row.financial,
        })))
        setSource('server')
      })
      .catch(() => { if (!cancelled) setSource('local') })
      .finally(() => { if (!cancelled) setBusy(false) })
    return () => { cancelled = true }
  }, [client])

  const savedNote = source === 'server'
    ? 'Server par save ho gaya.'
    : 'Sirf is screen par hai, server par save nahi hua.'

  const applyRule = async (host: string, nextMode: SitePermissionMode) => {
    if (source === 'server') {
      setBusy(true)
      try {
        const row = await client.setSitePermission(host, nextMode)
        if (!mounted.current) return
        setRules((current) => upsertSiteRule(current, row.host, row.permission)
          .map((rule) => rule.host === row.host
            ? { ...rule, id: row.id, financial: row.financial } : rule))
        setStatus(isFinancialHost(host) || row.financial
          ? `${host} paiso wali site lagti hai. Niyam server par save ho gaya (${SITE_PERMISSION_MODE_LABELS[nextMode]}), par paiso wali site par aage badhne se pehle hamesha pakki haan maangungi.`
          : `${host} ka niyam server par save ho gaya: ${SITE_PERMISSION_MODE_LABELS[nextMode]}.`)
      } catch (error) {
        if (!mounted.current) return
        setStatus(error instanceof Error
          ? `${error.message} Niyam server par save nahi hua, purani list waisi ki waisi hai.`
          : 'Niyam server par save nahi hua, purani list waisi ki waisi hai.')
      } finally {
        if (mounted.current) setBusy(false)
      }
      return
    }
    setRules((current) => upsertSiteRule(current, host, nextMode))
    setStatus(isFinancialHost(host)
      ? `${host} paiso wali site lagti hai. Niyam lag gaya (${SITE_PERMISSION_MODE_LABELS[nextMode]}), par paiso wali site par aage badhne se pehle hamesha pakki haan maangungi. ${savedNote}`
      : `${host} ka niyam lag gaya: ${SITE_PERMISSION_MODE_LABELS[nextMode]}. ${savedNote}`)
  }

  const addRule = () => {
    const host = normalizeSiteHost(siteInput)
    if (!host) {
      setStatus('Site ka pata sahi nahi laga. Sirf site ka naam likho, jaise amazon.in — password wala link kabhi mat dalo.')
      return
    }
    setSiteInput('')
    void applyRule(host, mode)
  }

  const removeRule = async (rule: PanelRule) => {
    setConfirmRemove('')
    if (source === 'server' && rule.id) {
      setBusy(true)
      try {
        await client.deleteSitePermission(rule.id, true)
        if (!mounted.current) return
        setRules((current) => removeSiteRule(current, rule.host))
        setStatus(`${rule.host} ka niyam server se hat gaya. Ab wahan jaane se pehle poochhungi.`)
      } catch (error) {
        if (!mounted.current) return
        setStatus(error instanceof Error
          ? `${error.message} Niyam hata nahi hai.`
          : 'Niyam hata nahi hai.')
      } finally {
        if (mounted.current) setBusy(false)
      }
      return
    }
    setRules((current) => removeSiteRule(current, rule.host))
    setStatus(`${rule.host} ka niyam hat gaya. Ab wahan jaane se pehle poochhungi. ${savedNote}`)
  }

  const checkHost = normalizeSiteHost(checkInput)
  const localDecision = checkInput.trim() ? decideSiteAccess(rules, checkInput) : null

  const runServerCheck = async () => {
    if (!checkHost) {
      setServerCheck('Site ka pata sahi nahi hai, wahan nahi jaungi.')
      return
    }
    setBusy(true)
    try {
      const check = await client.checkSitePermission(checkHost)
      if (!mounted.current) return
      setServerCheck(`${check.host}: ${check.reason}`)
    } catch {
      if (!mounted.current) return
      const fallback = decideSiteAccess(rules, checkHost)
      setServerCheck(`Server se check nahi ho paya. Is screen ke niyamo se andaza hai: ${checkHost}: ${fallback.reason}`)
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  return (
    <section aria-label="Site par jaane ki izaazat" className="rounded-xl border border-neutral-800 bg-neutral-900/70 p-3 space-y-3 text-xs text-neutral-200">
      <div>
        <h3 className="font-semibold text-white">Kaun si site par ja sakti hoon?</h3>
        <p className="mt-1 text-neutral-400">
          Har site ke liye tay karo: Vaani ja sakti hai, har baar pehle poochhegi, ya bilkul nahi jayegi. Band list wali site aapke bolne par bhi nahi khulegi.
          Kharid, download, share jaise kaam par niyam jo bhi ho, pehle aapki pakki haan hamesha chahiye.
        </p>
        {source === 'loading' && (
          <p className="mt-1 text-neutral-400">Server se aapke site niyam la rahi hoon…</p>
        )}
        {source === 'server' && (
          <p className="mt-1 text-emerald-300">{SITE_PERMISSIONS_SERVER_NOTE}</p>
        )}
        {source === 'local' && (
          <>
            <p className="mt-1 text-amber-200">{SITE_PERMISSIONS_LOCAL_NOTE}</p>
            <button type="button" disabled={busy} onClick={() => void load(true)}
              className="mt-1 underline text-cyan-200 disabled:opacity-40">
              Server se phir judne ki koshish karo
            </button>
          </>
        )}
      </div>

      <div className="space-y-2">
        <label className="block">
          Site ka naam
          <input
            aria-label="Site ka naam, jaise amazon.in"
            value={siteInput}
            onChange={(event) => setSiteInput(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter') addRule() }}
            placeholder="jaise amazon.in"
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-2 text-xs text-white select-text"
          />
        </label>
        <div role="group" aria-label="Is site ka niyam chuno" className="flex flex-wrap gap-2">
          {MODES.map((item) => (
            <button
              key={item}
              type="button"
              aria-pressed={mode === item}
              onClick={() => setMode(item)}
              className={`min-h-11 rounded-lg px-3 py-2 text-xs ${mode === item ? 'bg-cyan-700 text-white' : 'bg-neutral-800 text-neutral-200'}`}
            >
              {SITE_PERMISSION_MODE_LABELS[item]}
            </button>
          ))}
          <button type="button" disabled={busy || source === 'loading'} onClick={addRule}
            className="min-h-11 rounded-lg bg-emerald-800 px-3 py-2 text-xs text-white disabled:opacity-40">
            Niyam lagao
          </button>
        </div>
        {status && <p role="status" className="text-cyan-200">{status}</p>}
      </div>

      {rules.length === 0
        ? <p className="text-neutral-400">Abhi koi site ka niyam set nahi hai. Niyam na ho to nayi site par jaane se pehle poochhungi.</p>
        : (
          <ul className="space-y-2" aria-label="Set kiye hue site niyam">
            {rules.map((rule) => (
              <li key={rule.host} className="rounded-lg bg-neutral-950 p-2 space-y-1">
                <p className="font-semibold text-white">{rule.host} · {SITE_PERMISSION_MODE_LABELS[rule.mode]}</p>
                {(rule.financial || isFinancialHost(rule.host)) && (
                  <p className="text-amber-200">⚠ Ye paiso wali site lagti hai — yahan aage badhne se pehle hamesha pakki haan maangungi, password/OTP kabhi nahi bharungi.</p>
                )}
                {confirmRemove === rule.host
                  ? (
                    <div className="flex flex-wrap gap-2 items-center">
                      <span>Pakka hata doon? Phir wahan jaane se pehle poochhungi.</span>
                      <button type="button" disabled={busy}
                        className="underline text-rose-300 disabled:opacity-40"
                        onClick={() => void removeRule(rule)}>
                        Haan, pakka hatao
                      </button>
                      <button type="button" className="underline text-cyan-200"
                        onClick={() => setConfirmRemove('')}>
                        Rehne do
                      </button>
                    </div>
                  )
                  : (
                    <div className="flex flex-wrap gap-2">
                      {MODES.filter((item) => item !== rule.mode).map((item) => (
                        <button
                          key={item}
                          type="button"
                          disabled={busy}
                          className="underline text-cyan-200 disabled:opacity-40"
                          onClick={() => void applyRule(rule.host, item)}
                        >
                          {SITE_PERMISSION_MODE_LABELS[item]} kar do
                        </button>
                      ))}
                      <button
                        type="button"
                        disabled={busy}
                        className="underline text-rose-300 disabled:opacity-40"
                        onClick={() => setConfirmRemove(rule.host)}
                      >
                        Niyam hatao
                      </button>
                    </div>
                  )}
              </li>
            ))}
          </ul>
        )}

      <div className="space-y-1">
        <label className="block">
          Kisi site par jaungi ya nahi, pehle check kar lo
          <input
            aria-label="Check karne ke liye site ka naam"
            value={checkInput}
            onChange={(event) => { setCheckInput(event.target.value); setServerCheck('') }}
            placeholder="jaise koi-bank-site.example"
            className="mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-2 text-xs text-white select-text"
          />
        </label>
        {source === 'server'
          ? (
            <>
              <button type="button" disabled={busy || !checkInput.trim()}
                onClick={() => void runServerCheck()}
                className="underline text-cyan-200 disabled:opacity-40">
                Server se check karo
              </button>
              {serverCheck && <p role="status" className="text-amber-200">{serverCheck}</p>}
            </>
          )
          : localDecision && (
            <p role="status" className={localDecision.outcome === 'block' ? 'text-rose-300' : localDecision.outcome === 'confirm' ? 'text-amber-200' : 'text-emerald-300'}>
              {checkHost ? `${checkHost}: ` : ''}{localDecision.reason}
            </p>
          )}
      </div>
    </section>
  )
}
