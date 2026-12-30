/**
 * Notifications + price alerts ka screen shape.
 *
 * Backend: GET /v1/notifications (pending default), POST
 * /v1/notifications/{id}/ack, GET /v1/alerts. Price guardian ki
 * khabar bhi yahi aati hai — kind 'price_alert' wali notification
 * aur triggered alert dono panel me dikhte hain, taaki daam girne
 * ki baat screen tak pahunche, sirf server par na reh jaye.
 */

export type NotificationKind = 'price_alert' | 'reminder' | 'bill_due'

export interface NotificationRead {
  id: string
  kind: NotificationKind
  title: string | null
  body: string | null
  status: string
  alertId: string | null
  sourceId: string | null
  createdAt: string | null
  /** Price alert par payload se nikla daam, ho to. */
  price: string | null
  targetPrice: string | null
}

export interface PriceAlertRow {
  id: string
  listingId: string
  targetPrice: string
  status: 'active' | 'triggered' | 'cancelled' | string
  triggeredAt: string | null
  triggeredPrice: string | null
  createdAt: string | null
}

export const NOTIFICATION_KIND_LABELS: Record<NotificationKind, string> = {
  price_alert: 'Daam ki khabar',
  reminder: 'Yaad dilana',
  bill_due: 'Bill ki tareekh',
}

const asRecord = (value: unknown): Record<string, unknown> | null =>
  value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown> : null

const text = (value: unknown, max = 500): string | null => {
  if (typeof value !== 'string') return null
  const clean = value.replace(/\s+/g, ' ').trim()
  return clean ? clean.slice(0, max) : null
}

const money = (value: unknown): string | null => {
  if (typeof value === 'number' && Number.isFinite(value) && value > 0) {
    return String(value)
  }
  if (typeof value === 'string' && /^\d+(?:\.\d{1,2})?$/.test(value.trim())
    && Number(value) > 0) return value.trim()
  return null
}

export function normalizeNotification(value: unknown): NotificationRead | null {
  const row = asRecord(value)
  if (!row) return null
  const id = text(row.id, 100)
  if (!id) return null
  const kindRaw = text(row.kind, 40)
  const kind: NotificationKind = kindRaw === 'reminder' || kindRaw === 'bill_due'
    ? kindRaw : 'price_alert'
  const payload = asRecord(row.payload) || {}
  return {
    id,
    kind,
    title: text(row.title, 200) ?? text(payload.title, 200),
    body: text(row.body, 500) ?? text(payload.body, 500)
      ?? text(payload.message, 500),
    status: text(row.status, 40) || 'pending',
    alertId: text(row.alert_id, 100),
    sourceId: text(row.source_id, 100),
    createdAt: text(row.created_at, 60),
    price: money(payload.price) ?? money(payload.triggered_price)
      ?? money(payload.current_price),
    targetPrice: money(payload.target_price),
  }
}

export function normalizeNotificationList(value: unknown): NotificationRead[] | null {
  if (!Array.isArray(value)) return null
  return value
    .map(normalizeNotification)
    .filter((row): row is NotificationRead => row !== null)
    .slice(0, 50)
}

export function normalizePriceAlertRow(value: unknown): PriceAlertRow | null {
  const row = asRecord(value)
  if (!row) return null
  const id = text(row.id, 100)
  const listingId = text(row.listing_id, 100)
  const targetPrice = money(row.target_price)
  if (!id || !listingId || !targetPrice) return null
  return {
    id,
    listingId,
    targetPrice,
    status: text(row.status, 40) || 'active',
    triggeredAt: text(row.triggered_at, 60),
    triggeredPrice: money(row.triggered_price),
    createdAt: text(row.created_at, 60),
  }
}

export function normalizePriceAlertList(value: unknown): PriceAlertRow[] | null {
  if (!Array.isArray(value)) return null
  return value
    .map(normalizePriceAlertRow)
    .filter((row): row is PriceAlertRow => row !== null)
    .slice(0, 50)
}

/** Ek notification ki plain Hinglish line — title/body ho to wahi,
 *  na ho to kind + daam se imaandaar line, kuch invent nahi. */
export function notificationLine(row: NotificationRead): string {
  if (row.title && row.body) return `${row.title} — ${row.body}`
  if (row.title) return row.title
  if (row.body) return row.body
  if (row.kind === 'price_alert') {
    const daam = row.price ? ` Daam ab ₹${Number(row.price).toLocaleString('en-IN')} hai.` : ''
    const target = row.targetPrice
      ? ` Aapne ₹${Number(row.targetPrice).toLocaleString('en-IN')} ke neeche khabar mangi thi.` : ''
    return `Daam aapke target tak aa gaya hai.${daam}${target}`
  }
  if (row.kind === 'reminder') return 'Ek reminder ka samay ho gaya hai.'
  return 'Ek bill ki tareekh paas aa gayi hai.'
}

/** Banner ke liye sabse zaroori pending khabar: bill/reminder pehle
 *  (samay bandha hai), phir daam wali. Kuch na ho to null. */
export function bannerNotification(
  rows: NotificationRead[],
): NotificationRead | null {
  const pending = rows.filter((row) => row.status === 'pending')
  return pending.find((row) => row.kind === 'bill_due')
    || pending.find((row) => row.kind === 'reminder')
    || pending[0]
    || null
}
