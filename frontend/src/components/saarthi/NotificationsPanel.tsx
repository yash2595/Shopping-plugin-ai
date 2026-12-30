import React, { useCallback, useEffect, useRef, useState } from 'react'
import { apiClient, type ShoppingApiClient } from '../../services/apiClient.ts'
import type { LedgerPhase } from '../../skills/saarthiSkills.ts'
import {
  NOTIFICATION_KIND_LABELS, bannerNotification, notificationLine,
  type NotificationRead, type PriceAlertRow,
} from '../../types/notifications.ts'

export interface NotificationsPanelProps {
  onLedger?: (phase: LedgerPhase, message: string) => void
  client?: Pick<ShoppingApiClient,
    'listNotifications' | 'ackNotification' | 'listPriceAlerts'>
}

/**
 * Khabar wala hissa: due reminder/bill aur daam girne ki khabar.
 *
 * Backend ye khabar banata tha par UI maangta hi nahi tha, isliye
 * price guardian/reminder ki baat screen tak pahunchti hi nahi
 * thi. Ab panel khulte hi aur har minute pending notifications
 * (GET /v1/notifications) aur daam alert (GET /v1/alerts) aate
 * hain; sabse zaroori khabar upar banner me dikhti hai. "Dekh
 * liya" dabane par ack backend ko jata hai — bina ack ke khabar
 * pending hi rehti hai, chupke se gayab nahi hoti. Server na mile
 * to imaandaar note, nakli khabar kabhi nahi.
 */
export const NotificationsPanel: React.FC<NotificationsPanelProps> = ({
  client = apiClient,
  onLedger,
}) => {
  const [source, setSource] = useState<'loading' | 'server' | 'offline'>('loading')
  const [notifications, setNotifications] = useState<NotificationRead[]>([])
  const [alerts, setAlerts] = useState<PriceAlertRow[]>([])
  const [busyId, setBusyId] = useState('')
  const [error, setError] = useState('')
  const mounted = useRef(true)
  const seenRef = useRef<Set<string>>(new Set())

  const load = useCallback(async () => {
    try {
      const [rows, alertRows] = await Promise.all([
        client.listNotifications('pending'),
        client.listPriceAlerts(),
      ])
      if (!mounted.current) return
      setNotifications(rows)
      setAlerts(alertRows)
      setSource('server')
      setError('')
      // Nayi khabar hisaab me ek hi baar — har minute wahi line nahi.
      for (const row of rows) {
        if (!seenRef.current.has(row.id)) {
          seenRef.current.add(row.id)
          onLedger?.('needs_input',
            `${NOTIFICATION_KIND_LABELS[row.kind]}: ${notificationLine(row)}`)
        }
      }
    } catch {
      if (!mounted.current) return
      setSource('offline')
    }
  }, [client, onLedger])

  useEffect(() => {
    mounted.current = true
    void load()
    const timer = setInterval(() => { void load() }, 60_000)
    return () => { mounted.current = false; clearInterval(timer) }
  }, [load])

  const ack = async (row: NotificationRead) => {
    setBusyId(row.id)
    setError('')
    try {
      await client.ackNotification(row.id)
      if (!mounted.current) return
      setNotifications((current) => current.filter((item) => item.id !== row.id))
      onLedger?.('verified',
        `Khabar dekh li aur band kar di: ${notificationLine(row)}`)
    } catch (err) {
      if (!mounted.current) return
      const message = err instanceof Error
        ? err.message : 'Khabar band nahi hui — pending hi hai.'
      setError(message)
      onLedger?.('failed', message)
    } finally {
      if (mounted.current) setBusyId('')
    }
  }

  const banner = bannerNotification(notifications)
  const triggered = alerts.filter((row) => row.status === 'triggered')
  const active = alerts.filter((row) => row.status === 'active')

  return (
    <section aria-label="Khabar — reminder, bill aur daam"
      className="rounded-xl border border-neutral-800 bg-neutral-900/70 p-3 space-y-3 text-xs text-neutral-200">
      <div className="flex items-baseline justify-between gap-2">
        <h3 className="font-semibold text-white">Khabar</h3>
        <button type="button" className="underline text-cyan-200"
          onClick={() => void load()}>
          Taaza khabar dekho
        </button>
      </div>

      {source === 'loading' && (
        <p className="text-neutral-400">Server se khabar la rahi hoon…</p>
      )}
      {source === 'offline' && (
        <p className="text-amber-200">
          Server se khabar nahi mili — reminder, bill ya daam ki khabar
          ho sakti hai jo abhi screen par nahi dikh rahi. Judav theek
          karke "Taaza khabar dekho" dabao.
        </p>
      )}
      {error && <p role="alert" className="text-rose-300">{error}</p>}

      {source === 'server' && banner && (
        <div role="alert"
          className="rounded-lg border border-amber-700 bg-amber-950/60 p-2 space-y-1">
          <p className="font-semibold text-amber-100">
            {NOTIFICATION_KIND_LABELS[banner.kind]}
          </p>
          <p className="text-amber-50">{notificationLine(banner)}</p>
          <button type="button" disabled={busyId === banner.id}
            className="underline text-cyan-200 disabled:opacity-40"
            onClick={() => void ack(banner)}>
            Dekh liya, band karo
          </button>
        </div>
      )}

      {source === 'server' && notifications.length === 0 && (
        <p className="text-neutral-400">
          Abhi koi nayi khabar nahi hai — reminder, bill ya daam ki
          khabar aayegi to yahin dikhegi.
        </p>
      )}

      {notifications.length > 1 && (
        <ul className="space-y-2" aria-label="Saari khabar">
          {notifications.filter((row) => row.id !== banner?.id).map((row) => (
            <li key={row.id} className="rounded-lg bg-neutral-950 p-2 space-y-1">
              <p className="font-semibold text-white">
                {NOTIFICATION_KIND_LABELS[row.kind]}
              </p>
              <p className="text-neutral-300">{notificationLine(row)}</p>
              <button type="button" disabled={busyId === row.id}
                className="underline text-cyan-200 disabled:opacity-40"
                onClick={() => void ack(row)}>
                Dekh liya, band karo
              </button>
            </li>
          ))}
        </ul>
      )}

      {triggered.length > 0 && (
        <div className="space-y-1">
          <h4 className="font-semibold text-emerald-200">Daam target tak aa gaya</h4>
          <ul className="space-y-1" aria-label="Daam wale alert jo baj gaye">
            {triggered.map((row) => (
              <li key={row.id} className="rounded-lg bg-neutral-950 p-2 text-neutral-300">
                Daam ₹{Number(row.triggeredPrice || row.targetPrice).toLocaleString('en-IN')}
                {' '}tak aa gaya — aapne ₹{Number(row.targetPrice).toLocaleString('en-IN')}
                {' '}ke neeche khabar mangi thi.
              </li>
            ))}
          </ul>
        </div>
      )}
      {active.length > 0 && (
        <p className="text-neutral-400">
          {active.length} daam alert abhi chal rahe hain — daam target
          tak aate hi khabar yahin dikhegi.
        </p>
      )}
    </section>
  )
}
