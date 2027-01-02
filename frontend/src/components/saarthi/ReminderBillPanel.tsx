import React, { useCallback, useEffect, useRef, useState } from 'react'
import { apiClient } from '../../services/apiClient'
import {
  BILL_KIND_LABELS, BILL_NO_PAYMENT_NOTE, BILL_RECURRENCE_LABELS,
  REMINDER_RECURRENCE_LABELS, billStatusLabel, isBillPaid,
  isReminderActive, reminderStatusLabel,
  type BillKind, type BillRead, type BillRecurrence,
  type ReminderBillClient, type ReminderRead, type ReminderRecurrence,
} from '../../types/reminderBill.ts'
import {
  addIstDays, billDueInfo, dueDateOf, dueNotifications, formatAmount,
  istParts, istToUtcMs, plainDateLabel, plainWhenLabel,
  reminderBillErrorMessage, reminderEffectiveAt, sortBills, sortReminders,
  type ReminderBillSection,
} from '../../utils/reminderBill.ts'

export interface ReminderBillPanelProps {
  /** Brain/rules ne kaunsa hissa kholna hai; nonce badle to focus wahi jayega. */
  openSection?: ReminderBillSection | null
  openNonce?: number
  /** Bolkar banaya gaya reminder/bill ke baad list taaza karne ke liye. */
  refreshNonce?: number
  analysisConsent?: boolean
  /** Test/fixture backend jodne ke liye; asal me apiClient chalta hai. */
  client?: ReminderBillClient
  /** White-box ledger: phase + Hinglish message. Note kabhi nahi jata. */
  onLedger?: (phase: 'heard' | 'understood' | 'doing' | 'verified' | 'failed' | 'needs_input', skill: 'reminder' | 'bill' | 'general', message: string) => void
}

const bigButton = 'min-h-11 rounded-lg bg-cyan-800 px-4 py-2 text-base font-semibold text-white disabled:opacity-40'
const plainButton = 'min-h-11 rounded-lg border border-neutral-600 px-3 py-2 text-sm text-neutral-100 disabled:opacity-40'
const inputClass = 'w-full rounded-lg border border-neutral-600 bg-neutral-900 px-3 py-2 text-base text-neutral-50'
const labelClass = 'block text-sm font-semibold text-neutral-200'

interface PendingConfirm {
  skill: 'reminder' | 'bill'
  summary: string
  confirmLabel: string
  run: () => Promise<void>
}

const tomorrowIst = () => dueDateOf(addIstDays(istParts(Date.now()), 1))
const todayIst = () => dueDateOf(istParts(Date.now()))

/**
 * Yaad dilana (reminder) + Bill/recharge yaad — plain naam, ek line
 * maksad. Har banana/mitana/"bhar diya" pehle summary + pakki haan se
 * guzarta hai; bina haan kuch nahi hota. Bill ka paisa yahan se nahi
 * jata — ye baat hisse par saaf likhi hai, payment ka button hai hi
 * nahi. Izaazat band ho to kuch backend nahi jata. Samay aa jaye to
 * yahi saaf banner dikhta hai (aur browser izaazat ho to notification
 * bhi), ek cheez ek hi baar.
 */
export const ReminderBillPanel: React.FC<ReminderBillPanelProps> = ({
  openSection = null,
  openNonce = 0,
  refreshNonce = 0,
  analysisConsent = false,
  client = apiClient,
  onLedger,
}) => {
  const headingRefs = useRef<Partial<Record<ReminderBillSection, HTMLHeadingElement | null>>>({})
  const [reminders, setReminders] = useState<ReminderRead[]>([])
  const [bills, setBills] = useState<BillRead[]>([])
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState<PendingConfirm | null>(null)
  const [banners, setBanners] = useState<Array<{ key: string; title: string; body: string }>>([])
  const shownKeys = useRef(new Set<string>())
  const listsRef = useRef({ reminders, bills })
  listsRef.current = { reminders, bills }

  const noConsent = 'Pehle upar analysis ki izaazat on karo — tabhi reminder/bill backend jayega. Abhi kuch bheja nahi gaya hai.'

  const load = useCallback(async (quiet = false) => {
    if (!analysisConsent) {
      if (!quiet) setError(noConsent)
      return
    }
    setBusy(true)
    if (!quiet) { setError(''); setStatus('Reminder aur bill ki list la rahi hoon…') }
    try {
      const [reminderRows, billRows] = await Promise.all([
        client.listReminders(), client.listBills(),
      ])
      setReminders(sortReminders(reminderRows))
      setBills(sortBills(billRows))
      setLoaded(true)
      if (!quiet) {
        setStatus(`List aa gayi — ${reminderRows.filter(isReminderActive).length} aane wale reminder, ${billRows.filter((bill) => !isBillPaid(bill)).length} bill/recharge bharna baaki.`)
      }
    } catch (loadError) {
      const message = reminderBillErrorMessage(loadError, 'List laana')
      setError(message)
      setStatus('')
      // Auto-load ki galti panel me dikhegi; ledger me sirf tab jab
      // user ne khud list mangi ho — warna har panel-khulne par shor hoga.
      if (!quiet) onLedger?.('failed', 'general', message)
    } finally { setBusy(false) }
    // noConsent sthir string hai; client/onLedger App se sthir aate hain.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysisConsent, client])

  useEffect(() => { if (analysisConsent) void load(true) }, [analysisConsent, load])
  useEffect(() => {
    if (openSection && openNonce > 0) {
      headingRefs.current[openSection]?.focus()
      headingRefs.current[openSection]?.scrollIntoView({ block: 'start' })
      void load(true)
    }
  }, [openSection, openNonce, load])
  useEffect(() => { if (refreshNonce > 0) void load(true) }, [refreshNonce, load])

  // Samay par notification: har 30 second me jaanch, banner yahi dikhta
  // hai; browser notification sirf tab jab aapne izaazat di ho.
  useEffect(() => {
    const check = () => {
      const { reminders: currentReminders, bills: currentBills } = listsRef.current
      if (!currentReminders.length && !currentBills.length) return
      const due = dueNotifications(currentReminders, currentBills, Date.now(), shownKeys.current)
      if (!due.length) return
      for (const item of due) {
        shownKeys.current.add(item.key)
        onLedger?.('needs_input', item.key.startsWith('bill:') ? 'bill' : 'reminder', `Samay ho gaya — ${item.body}`)
        if (typeof Notification !== 'undefined' && Notification.permission === 'granted') {
          try { new Notification(item.title, { body: item.body }) } catch { /* banner hi kaafi hai */ }
        }
      }
      setBanners((rows) => [...due, ...rows].slice(0, 5))
    }
    check()
    const timer = window.setInterval(check, 30_000)
    return () => window.clearInterval(timer)
  }, [onLedger, reminders, bills])

  const askConfirm = (skill: 'reminder' | 'bill', summary: string, confirmLabel: string, run: () => Promise<void>) => {
    setError('')
    setPending({ skill, summary, confirmLabel, run })
    onLedger?.('needs_input', skill, `Pakki haan ka intezaar hai — ${summary}`)
  }

  // Double-execute rok: pending/busy state render ke baad badalte hain,
  // tez double-click se wahi kaam do baar ban sakta tha — ref turant rokta hai.
  const pendingRunRef = useRef(false)
  const confirmBoxRef = useRef<HTMLDivElement | null>(null)
  useEffect(() => { if (pending) confirmBoxRef.current?.focus() }, [pending])
  const runPending = async () => {
    if (!pending || busy || pendingRunRef.current) return
    pendingRunRef.current = true
    const action = pending
    setPending(null)
    setBusy(true)
    try { await action.run() } finally { pendingRunRef.current = false; setBusy(false) }
  }

  const fail = (skill: 'reminder' | 'bill', kaam: string, actionError: unknown) => {
    const message = reminderBillErrorMessage(actionError, kaam)
    setError(message)
    setStatus('')
    onLedger?.('failed', skill, message)
  }

  /* ---------------- Reminder form ---------------- */
  const [reminderTitle, setReminderTitle] = useState('')
  const [reminderDate, setReminderDate] = useState(tomorrowIst)
  const [reminderTime, setReminderTime] = useState('09:00')
  const [reminderRecurrence, setReminderRecurrence] = useState<ReminderRecurrence>('none')
  const [reminderNote, setReminderNote] = useState('')
  const [editingReminderId, setEditingReminderId] = useState<string | null>(null)

  const reminderFormIso = (): string | null => {
    const [year, month, day] = reminderDate.split('-').map(Number)
    const [hour, minute] = reminderTime.split(':').map(Number)
    if (![year, month, day, hour, minute].every(Number.isFinite)) return null
    return new Date(istToUtcMs(year, month, day, hour, minute)).toISOString()
  }

  const submitReminderForm = () => {
    if (!analysisConsent) { setError(noConsent); return }
    const title = reminderTitle.trim()
    const iso = reminderFormIso()
    if (!title) { setError('Reminder ka naam likho, jaise "Doctor". Kuch bana nahi hai.'); return }
    if (title.length > 200) { setError('Reminder ka naam 200 akshar tak rakho. Kuch bana nahi hai.'); return }
    if (!iso) { setError('Tareekh aur samay chuno. Kuch bana nahi hai.'); return }
    if (Date.parse(iso) <= Date.now() && reminderRecurrence === 'none') {
      setError(`Ye samay beet chuka hai (${plainWhenLabel(iso)}). Aane wala samay chuno — kuch bana nahi hai.`)
      return
    }
    const summary = editingReminderId
      ? `"${title}" wala reminder badal kar ${plainWhenLabel(iso)} (${REMINDER_RECURRENCE_LABELS[reminderRecurrence].toLowerCase()}) kar doon?`
      : `"${title}" ki yaad ${plainWhenLabel(iso)} dilau (${REMINDER_RECURRENCE_LABELS[reminderRecurrence].toLowerCase()})?`
    askConfirm('reminder', summary, editingReminderId ? 'Haan, badal do' : 'Haan, reminder banao', async () => {
      try {
        if (editingReminderId) {
          const updated = await client.updateReminder(editingReminderId, {
            title, remind_at: iso, recurrence: reminderRecurrence,
            note: reminderNote.trim(),
          })
          setReminders((rows) => sortReminders(rows.map((row) => row.id === updated.id ? updated : row)))
          setStatus(`Ho gaya — "${updated.title}" ab ${plainWhenLabel(reminderEffectiveAt(updated))} yaad dilayega.`)
          onLedger?.('verified', 'reminder', `Reminder badal gaya — "${updated.title}", ${plainWhenLabel(reminderEffectiveAt(updated))}.`)
          setEditingReminderId(null)
        } else {
          const created = await client.createReminder({
            title, remind_at: iso, recurrence: reminderRecurrence,
            ...(reminderNote.trim() ? { note: reminderNote.trim() } : {}),
          }, { confirmed: true })
          setReminders((rows) => sortReminders([created, ...rows]))
          setLoaded(true)
          setStatus(`Ho gaya — "${created.title}" ki yaad ${plainWhenLabel(reminderEffectiveAt(created))} dila dungi.`)
          onLedger?.('verified', 'reminder', `Reminder ban gaya — "${created.title}", ${plainWhenLabel(reminderEffectiveAt(created))} (${REMINDER_RECURRENCE_LABELS[created.recurrence].toLowerCase()}).`)
        }
        setReminderTitle('')
        setReminderNote('')
      } catch (actionError) { fail('reminder', 'Reminder banana', actionError) }
    })
  }

  const startEditReminder = (reminder: ReminderRead) => {
    const parts = istParts(Date.parse(reminder.remind_at))
    setEditingReminderId(reminder.id)
    setReminderTitle(reminder.title)
    setReminderDate(dueDateOf(parts))
    setReminderTime(`${String(parts.hour).padStart(2, '0')}:${String(parts.minute).padStart(2, '0')}`)
    setReminderRecurrence(reminder.recurrence)
    setReminderNote(reminder.note || '')
    setStatus(`"${reminder.title}" badal rahe hain — neeche form me badlaav karke "Badlaav pakka karo" dabao.`)
  }

  const changeReminderStatus = async (reminder: ReminderRead, nextStatus: 'active' | 'done' | 'cancelled') => {
    if (busy) return
    setBusy(true); setError('')
    try {
      const updated = await client.updateReminder(reminder.id, { status: nextStatus })
      setReminders((rows) => sortReminders(rows.map((row) => row.id === updated.id ? updated : row)))
      const message = nextStatus === 'done'
        ? `"${updated.title}" ho gaya note kar liya.`
        : nextStatus === 'cancelled'
          ? `"${updated.title}" wala reminder band kar diya — ab yaad nahi dilayega.`
          : `"${updated.title}" phir chalu kar diya — ${plainWhenLabel(reminderEffectiveAt(updated))} yaad dilayega.`
      setStatus(message)
      onLedger?.('verified', 'reminder', message)
    } catch (actionError) { fail('reminder', 'Reminder ki haalat badalna', actionError) }
    finally { setBusy(false) }
  }

  const askDeleteReminder = (reminder: ReminderRead) => {
    askConfirm('reminder',
      `"${reminder.title}" wala reminder hamesha ke liye mita doon? Ye wapas nahi aayega.`,
      'Haan, mita do',
      async () => {
        try {
          await client.deleteReminder(reminder.id, { confirmed: true })
          setReminders((rows) => rows.filter((row) => row.id !== reminder.id))
          setStatus(`"${reminder.title}" wala reminder mita diya.`)
          onLedger?.('verified', 'reminder', `"${reminder.title}" wala reminder aapki haan ke baad mita diya.`)
        } catch (actionError) { fail('reminder', 'Reminder mitana', actionError) }
      },
    )
  }

  /* ---------------- Bill form ---------------- */
  const [billName, setBillName] = useState('')
  const [billKind, setBillKind] = useState<BillKind>('bill')
  const [billAmount, setBillAmount] = useState('')
  const [billDueDate, setBillDueDate] = useState(todayIst)
  const [billRecurrence, setBillRecurrence] = useState<BillRecurrence>('none')
  const [billNote, setBillNote] = useState('')
  const [editingBillId, setEditingBillId] = useState<string | null>(null)

  const submitBillForm = () => {
    if (!analysisConsent) { setError(noConsent); return }
    const name = billName.trim()
    if (!name) { setError('Bill/recharge ka naam likho, jaise "Bijli ka bill". Kuch note nahi hua hai.'); return }
    if (name.length > 200) { setError('Bill/recharge ka naam 200 akshar tak rakho. Kuch note nahi hua hai.'); return }
    if (!billDueDate) { setError('Due tareekh chuno. Kuch note nahi hua hai.'); return }
    const amountText = billAmount.trim().replace(/[₹,]/g, '')
    const amount = amountText ? Number(amountText) : null
    if (amountText && (!Number.isFinite(amount) || (amount as number) <= 0)) {
      setError('Rakam 0 se badi likho, ya khaali chhod do — main invent nahi karungi. Kuch note nahi hua hai.')
      return
    }
    const summary = `${editingBillId ? 'Badlaav' : 'Note'} kar doon — ${name} (${BILL_KIND_LABELS[billKind].toLowerCase()}), ${formatAmount(amount)}, due ${plainDateLabel(billDueDate)} (${BILL_RECURRENCE_LABELS[billRecurrence].toLowerCase()})? Paisa yahan se nahi jayega.`
    askConfirm('bill', summary, editingBillId ? 'Haan, badal do' : 'Haan, note karo', async () => {
      try {
        if (editingBillId) {
          // kind edit me bhejte hi nahi — backend BillUpdate me
          // kind hai hi nahi, bhejne par 422 aata tha.
          const updated = await client.updateBill(editingBillId, {
            name, amount_inr: amount,
            due_date: billDueDate, recurrence: billRecurrence,
            note: billNote.trim(),
          })
          setBills((rows) => sortBills(rows.map((row) => row.id === updated.id ? updated : row)))
          setStatus(`Ho gaya — ${updated.name}, ${formatAmount(updated.amount_inr)}, due ${plainDateLabel(updated.due_date)}.`)
          onLedger?.('verified', 'bill', `Bill badal gaya — ${updated.name}, due ${plainDateLabel(updated.due_date)}.`)
          setEditingBillId(null)
        } else {
          const created = await client.createBill({
            name, kind: billKind,
            ...(amount !== null ? { amount_inr: amount } : {}),
            due_date: billDueDate, recurrence: billRecurrence,
            ...(billNote.trim() ? { note: billNote.trim() } : {}),
          }, { confirmed: true })
          setBills((rows) => sortBills([created, ...rows]))
          setLoaded(true)
          setStatus(`Note kar liya — ${created.name}, ${formatAmount(created.amount_inr)}, due ${plainDateLabel(created.due_date)}. Samay par yaad dila dungi.`)
          onLedger?.('verified', 'bill', `Bill note ho gaya — ${created.name}, ${formatAmount(created.amount_inr)}, due ${plainDateLabel(created.due_date)}. Paisa yahan se nahi gaya.`)
        }
        setBillName('')
        setBillAmount('')
        setBillNote('')
      } catch (actionError) { fail('bill', 'Bill note karna', actionError) }
    })
  }

  const startEditBill = (bill: BillRead) => {
    setEditingBillId(bill.id)
    setBillName(bill.name)
    setBillKind(bill.kind)
    setBillAmount(bill.amount_inr !== null ? String(bill.amount_inr) : '')
    setBillDueDate(bill.due_date)
    setBillRecurrence(bill.recurrence)
    setBillNote(bill.note || '')
    setStatus(`${bill.name} badal rahe hain — neeche form me badlaav karke "Badlaav pakka karo" dabao.`)
  }

  const askMarkPaid = (bill: BillRead) => {
    askConfirm('bill',
      `${bill.name} (${formatAmount(bill.amount_inr)}) bhar diya hai, ye note kar doon? Paisa yahan se nahi jayega — sirf "bhar diya" likha jayega.`,
      'Haan, bhar diya note karo',
      async () => {
        try {
          const updated = await client.markBillPaid(bill.id, { confirmed: true })
          setBills((rows) => sortBills(rows.map((row) => row.id === updated.id ? updated : row)))
          setStatus(`Note kar liya — ${updated.name} bhar diya hai.`)
          onLedger?.('verified', 'bill', `${updated.name} par "bhar diya" note ho gaya, aapki haan ke baad. Paisa yahan se nahi gaya.`)
        } catch (actionError) { fail('bill', '"Bhar diya" note karna', actionError) }
      },
    )
  }

  const askDeleteBill = (bill: BillRead) => {
    askConfirm('bill',
      `${bill.name} wala ${BILL_KIND_LABELS[bill.kind].toLowerCase()} hamesha ke liye mita doon? Ye wapas nahi aayega.`,
      'Haan, mita do',
      async () => {
        try {
          await client.deleteBill(bill.id, { confirmed: true })
          setBills((rows) => rows.filter((row) => row.id !== bill.id))
          setStatus(`${bill.name} mita diya.`)
          onLedger?.('verified', 'bill', `${bill.name} aapki haan ke baad mita diya.`)
        } catch (actionError) { fail('bill', 'Bill mitana', actionError) }
      },
    )
  }

  const activeReminders = reminders.filter(isReminderActive)
  const otherReminders = reminders.filter((reminder) => !isReminderActive(reminder))
  const unpaidBills = bills.filter((bill) => !isBillPaid(bill))
  const paidBills = bills.filter(isBillPaid)
  const canAskNotification = typeof Notification !== 'undefined'
    && Notification.permission === 'default'

  const reminderRow = (reminder: ReminderRead) => (
    <li key={reminder.id} className="rounded-lg border border-neutral-700 p-3 space-y-2">
      <p className="text-base text-neutral-50">
        <span className="font-semibold">{reminder.title}</span>
        {' — '}{plainWhenLabel(reminderEffectiveAt(reminder))}
        {reminder.recurrence !== 'none' && ` (${REMINDER_RECURRENCE_LABELS[reminder.recurrence].toLowerCase()})`}
      </p>
      <p className="text-sm text-neutral-300">{reminderStatusLabel(reminder.status)}
        {reminder.note ? ` · Note: ${reminder.note}` : ''}</p>
      <div className="flex flex-wrap gap-2">
        {isReminderActive(reminder) && (
          <>
            <button type="button" className={plainButton} disabled={busy}
              onClick={() => void changeReminderStatus(reminder, 'done')}>Ho gaya</button>
            <button type="button" className={plainButton} disabled={busy}
              onClick={() => void changeReminderStatus(reminder, 'cancelled')}>Band karo</button>
          </>
        )}
        {!isReminderActive(reminder) && (
          <button type="button" className={plainButton} disabled={busy}
            onClick={() => void changeReminderStatus(reminder, 'active')}>Phir chalu karo</button>
        )}
        <button type="button" className={plainButton} disabled={busy}
          onClick={() => startEditReminder(reminder)}>Badlo</button>
        <button type="button" className={plainButton} disabled={busy}
          onClick={() => askDeleteReminder(reminder)}>Mitao</button>
      </div>
    </li>
  )

  const billRow = (bill: BillRead) => {
    const info = billDueInfo(bill)
    return (
      <li key={bill.id} className={`rounded-lg border p-3 space-y-2 ${info.warning && !isBillPaid(bill) ? 'border-amber-500' : 'border-neutral-700'}`}>
        <p className="text-base text-neutral-50">
          <span className="font-semibold">{bill.name}</span>
          {' '}({BILL_KIND_LABELS[bill.kind].toLowerCase()}) — {formatAmount(bill.amount_inr)}
        </p>
        <p className="text-sm text-neutral-300">
          Due: {plainDateLabel(bill.due_date)} · {billStatusLabel(bill.status)}
          {bill.recurrence !== 'none' && ` · ${BILL_RECURRENCE_LABELS[bill.recurrence]}`}
          {bill.note ? ` · Note: ${bill.note}` : ''}
        </p>
        {info.warning && !isBillPaid(bill) && (
          <p role="alert" className="text-sm font-semibold text-amber-200">{info.warning}</p>
        )}
        <div className="flex flex-wrap gap-2">
          {!isBillPaid(bill) && (
            <button type="button" className={plainButton} disabled={busy}
              onClick={() => askMarkPaid(bill)}>Bhar diya</button>
          )}
          <button type="button" className={plainButton} disabled={busy}
            onClick={() => startEditBill(bill)}>Badlo</button>
          <button type="button" className={plainButton} disabled={busy}
            onClick={() => askDeleteBill(bill)}>Mitao</button>
        </div>
      </li>
    )
  }

  return (
    <section aria-label="Yaad dilana aur bill" className="space-y-4">
      {banners.length > 0 && (
        <div className="space-y-2">
          {banners.map((banner) => (
            <div key={banner.key} role="alert"
              className="rounded-lg border border-amber-500 bg-neutral-900 p-3 space-y-1">
              <p className="font-semibold text-amber-200">{banner.title}</p>
              <p className="text-sm text-neutral-100">{banner.body}</p>
              <button type="button" className="text-sm underline text-neutral-300"
                onClick={() => setBanners((rows) => rows.filter((row) => row.key !== banner.key))}>
                Samajh gayi, band karo
              </button>
            </div>
          ))}
        </div>
      )}

      {pending && (
        <div role="alertdialog" aria-label="Pakki haan chahiye" tabIndex={-1} ref={confirmBoxRef}
          className="rounded-lg border border-cyan-700 bg-neutral-900 p-3 space-y-2">
          <p className="text-base text-neutral-50">{pending.summary}</p>
          <p className="text-sm text-neutral-300">Bina aapki pakki haan ke ye kaam nahi hoga.</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={bigButton} disabled={busy}
              onClick={() => void runPending()}>{pending.confirmLabel}</button>
            <button type="button" className={plainButton} disabled={busy}
              onClick={() => {
                setPending(null)
                setStatus('Theek hai, nahi kiya. Kuch nahi badla hai.')
                onLedger?.('failed', pending.skill, 'Aapne haan nahi kaha — kaam nahi kiya, kuch nahi badla.')
              }}>Nahi, rehne do</button>
          </div>
        </div>
      )}

      {status && <p role="status" className="text-sm text-emerald-200">{status}</p>}
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}

      <div className="flex flex-wrap gap-2">
        <button type="button" className={plainButton} disabled={busy}
          onClick={() => void load()}>List taaza karo</button>
        {canAskNotification && (
          <button type="button" className={plainButton}
            onClick={() => { void Notification.requestPermission() }}>
            Samay par notification ki izaazat do
          </button>
        )}
      </div>

      {/* ---------- Reminder ---------- */}
      <div className="space-y-3">
        <h3 ref={(node) => { headingRefs.current.reminder = node }} tabIndex={-1}
          className="text-lg font-semibold text-neutral-50">Yaad dilana (reminder)</h3>
        <p className="text-sm text-neutral-300">
          Jo kaam bhoolna nahi hai, yahan likh do ya bol do — "kal subah 9 baje doctor ki
          yaad dila dena". Samay aane par yahi saaf dikhega. Samay Bharat ke samay
          (Asia/Calcutta) ke hisaab se hai.
          Seema saaf hai: ye phone wala alarm nahi hai — panel/app band ho to samay par
          yaad nahi dilayegi. Panel khula rehne par hi banner dikhega, aur browser ki
          izaazat ho to notification bhi aayega.
        </p>
        {loaded && !activeReminders.length && (
          <p className="text-sm text-neutral-300">Abhi koi aane wala reminder nahi hai.</p>
        )}
        {activeReminders.length > 0 && (
          <ul className="space-y-2">{activeReminders.map(reminderRow)}</ul>
        )}
        {otherReminders.length > 0 && (
          <>
            <p className="text-sm font-semibold text-neutral-300">Ho gaye / band kiye hue</p>
            <ul className="space-y-2">{otherReminders.map(reminderRow)}</ul>
          </>
        )}
        <div className="space-y-2 rounded-lg border border-neutral-700 p-3">
          <p className="font-semibold text-neutral-100">
            {editingReminderId ? 'Reminder badlo' : 'Naya reminder banao'}
          </p>
          <div>
            <label className={labelClass} htmlFor="reminder-title">Kis cheez ki yaad dilau?</label>
            <input id="reminder-title" className={inputClass} value={reminderTitle} maxLength={200}
              onChange={(event) => setReminderTitle(event.target.value)}
              placeholder="Jaise: Doctor, Dawai, Meeting" />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className={labelClass} htmlFor="reminder-date">Tareekh</label>
              <input id="reminder-date" type="date" className={inputClass}
                value={reminderDate} onChange={(event) => setReminderDate(event.target.value)} />
            </div>
            <div>
              <label className={labelClass} htmlFor="reminder-time">Samay</label>
              <input id="reminder-time" type="time" className={inputClass}
                value={reminderTime} onChange={(event) => setReminderTime(event.target.value)} />
            </div>
          </div>
          <div>
            <label className={labelClass} htmlFor="reminder-recurrence">Kitni baar yaad dilau?</label>
            <select id="reminder-recurrence" className={inputClass} value={reminderRecurrence}
              onChange={(event) => setReminderRecurrence(event.target.value as ReminderRecurrence)}>
              {(Object.keys(REMINDER_RECURRENCE_LABELS) as ReminderRecurrence[]).map((key) => (
                <option key={key} value={key}>{REMINDER_RECURRENCE_LABELS[key]}</option>
              ))}
            </select>
          </div>
          <div>
            <label className={labelClass} htmlFor="reminder-note">Note (chahein to)</label>
            <input id="reminder-note" className={inputClass} value={reminderNote}
              onChange={(event) => setReminderNote(event.target.value)}
              placeholder="Khaali bhi chhod sakte hain" />
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={bigButton} disabled={busy}
              onClick={submitReminderForm}>
              {editingReminderId ? 'Badlaav pakka karo' : 'Reminder banao'}
            </button>
            {editingReminderId && (
              <button type="button" className={plainButton} disabled={busy}
                onClick={() => { setEditingReminderId(null); setReminderTitle(''); setReminderNote('') }}>
                Badlaav chhodo
              </button>
            )}
          </div>
          <p className="text-sm text-neutral-400">
            Button dabane par pehle summary dikhegi — "haan" bolenge tabhi banega.
          </p>
        </div>
      </div>

      {/* ---------- Bill ---------- */}
      <div className="space-y-3">
        <h3 ref={(node) => { headingRefs.current.bill = node }} tabIndex={-1}
          className="text-lg font-semibold text-neutral-50">Bill / recharge yaad</h3>
        <p className="text-sm text-neutral-300">
          Kaunsa bill kitna hai aur kab due hai, yahan note rakho — due nazdeek aaye to
          saaf chetaavni dikhegi. Bolkar bhi poochh sakte hain: "bijli ka bill kab due hai?"
        </p>
        <p className="rounded-lg border border-neutral-700 p-3 text-sm font-semibold text-amber-100">
          {BILL_NO_PAYMENT_NOTE}
        </p>
        {loaded && !bills.length && (
          <p className="text-sm text-neutral-300">Abhi koi bill ya recharge note nahi hai.</p>
        )}
        {unpaidBills.length > 0 && (
          <>
            <p className="text-sm font-semibold text-neutral-300">Bharna baaki hai</p>
            <ul className="space-y-2">{unpaidBills.map(billRow)}</ul>
          </>
        )}
        {paidBills.length > 0 && (
          <>
            <p className="text-sm font-semibold text-neutral-300">Bhar diya hai</p>
            <ul className="space-y-2">{paidBills.map(billRow)}</ul>
          </>
        )}
        <div className="space-y-2 rounded-lg border border-neutral-700 p-3">
          <p className="font-semibold text-neutral-100">
            {editingBillId ? 'Bill/recharge badlo' : 'Naya bill/recharge jodo'}
          </p>
          <div>
            <label className={labelClass} htmlFor="bill-name">Naam</label>
            <input id="bill-name" className={inputClass} value={billName} maxLength={200}
              onChange={(event) => setBillName(event.target.value)}
              placeholder="Jaise: Bijli ka bill, Jio recharge" />
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className={labelClass} htmlFor="bill-kind">Kism</label>
              <select id="bill-kind" className={inputClass} value={billKind}
                disabled={!!editingBillId}
                onChange={(event) => setBillKind(event.target.value as BillKind)}>
                {(Object.keys(BILL_KIND_LABELS) as BillKind[]).map((key) => (
                  <option key={key} value={key}>{BILL_KIND_LABELS[key]}</option>
                ))}
              </select>
            </div>
            <div>
              <label className={labelClass} htmlFor="bill-amount">Rakam ₹ (pata ho to)</label>
              <input id="bill-amount" inputMode="decimal" className={inputClass}
                value={billAmount} onChange={(event) => setBillAmount(event.target.value)}
                placeholder="Khaali = rakam note nahi" />
            </div>
          </div>
          {editingBillId && (
            <p className="text-sm text-neutral-400">
              Kism (bill/recharge) badalna abhi nahi hota — galat kism ho to
              ye mita kar sahi kism ke saath naya jodo.
            </p>
          )}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className={labelClass} htmlFor="bill-due">Due tareekh</label>
              <input id="bill-due" type="date" className={inputClass}
                value={billDueDate} onChange={(event) => setBillDueDate(event.target.value)} />
            </div>
            <div>
              <label className={labelClass} htmlFor="bill-recurrence">Kitni baar aata hai?</label>
              <select id="bill-recurrence" className={inputClass} value={billRecurrence}
                onChange={(event) => setBillRecurrence(event.target.value as BillRecurrence)}>
                {(Object.keys(BILL_RECURRENCE_LABELS) as BillRecurrence[]).map((key) => (
                  <option key={key} value={key}>{BILL_RECURRENCE_LABELS[key]}</option>
                ))}
              </select>
            </div>
          </div>
          <div>
            <label className={labelClass} htmlFor="bill-note">Note (chahein to)</label>
            <input id="bill-note" className={inputClass} value={billNote}
              onChange={(event) => setBillNote(event.target.value)}
              placeholder="Khaali bhi chhod sakte hain" />
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={bigButton} disabled={busy}
              onClick={submitBillForm}>
              {editingBillId ? 'Badlaav pakka karo' : 'Bill/recharge jodo'}
            </button>
            {editingBillId && (
              <button type="button" className={plainButton} disabled={busy}
                onClick={() => { setEditingBillId(null); setBillName(''); setBillAmount(''); setBillNote('') }}>
                Badlaav chhodo
              </button>
            )}
          </div>
          <p className="text-sm text-neutral-400">
            Button dabane par pehle summary dikhegi — "haan" bolenge tabhi note hoga.
            Rakam khaali chhodo to rakam note nahi hogi, main invent nahi karungi.
          </p>
        </div>
      </div>
    </section>
  )
}
