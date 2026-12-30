import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { apiClient } from '../../services/apiClient'
import {
  TRAVEL_BOOKING_LIMIT_NOTE, TRAVEL_MODE_LABELS,
  formatTravelDuration, formatTravelPrice, isTravelPlanCancelled,
  travelPlanStatusLabel,
  type TravelBookingAttempt, type TravelClient, type TravelMode,
  type TravelOption, type TravelPlan, type TravelRecommendation,
} from '../../types/travel.ts'
import {
  compareTravelOptions, emptyTravelDraft, travelBookingIntentSummary,
  travelBookingReply, travelDraftSummary, travelErrorMessage,
  travelExpenseReply, travelPlanLine, travelReminderReply,
  validateTravelDraft, type TravelDraft,
} from '../../utils/travel.ts'
import {
  istParts, plainDateLabel, plainWhenLabel,
} from '../../utils/reminderBill.ts'

export interface TravelPanelProps {
  /** Brain/rules ne panel kholna hai; nonce badle to seed form me bharega. */
  openNonce?: number
  /** Brain slots / boli gayi baat se bhara draft (confirmation baaki). */
  seed?: TravelDraft | null
  /** Bolkar banaya gaya plan ke baad list taaza karne ke liye. */
  refreshNonce?: number
  analysisConsent?: boolean
  /** Test/fixture backend jodne ke liye; asal me apiClient chalta hai. */
  client?: TravelClient
  /** Khule page se options padhna (App pageAction raaste se deta hai).
   *  Na ho to panel imaandaari se kahega ki page padhna uplabdh nahi. */
  captureHost?: (mode: TravelMode) => Promise<TravelOption[]>
  /** Pasand option ka page kholna (source_url ho tabhi bulta hai). */
  onOpenOption?: (url: string) => void
  /** Panel se plan ban jaye to App ka pending confirmation hat jaye —
   *  ek hi plan do baar kabhi nahi banta. */
  onPlanCreated?: () => void
  /** White-box ledger: phase + Hinglish message. Note kabhi nahi jata. */
  onLedger?: (phase: 'heard' | 'understood' | 'doing' | 'verified' | 'failed' | 'needs_input', message: string) => void
}

const bigButton = 'min-h-11 rounded-lg bg-cyan-800 px-4 py-2 text-base font-semibold text-white disabled:opacity-40'
const plainButton = 'min-h-11 rounded-lg border border-neutral-600 px-3 py-2 text-sm text-neutral-100 disabled:opacity-40'
const inputClass = 'w-full rounded-lg border border-neutral-600 bg-neutral-900 px-3 py-2 text-base text-neutral-50'
const labelClass = 'block text-sm font-semibold text-neutral-200'

interface PendingConfirm {
  summary: string
  confirmLabel: string
  run: () => Promise<void>
}

const ADVICE_LABELS = {
  sasta: 'Sabse sasta',
  tez: 'Sabse tez',
  aaramdayak: 'Sabse aaramdayak',
} as const

/**
 * Yatra (train/flight/hotel) — plain naam, ek line maksad. Har
 * banana/jodna/chunna/booking-koshish/yaad/kharch/band karna pehle
 * summary + pakki haan se guzarta hai; bina haan kuch nahi hota.
 * Booking ki seema hisse par saaf likhi hai: asli booking/payment
 * yahan nahi hoga, paisa kahin nahi jata. Izaazat band ho to kuch
 * backend nahi jata.
 */
export const TravelPanel: React.FC<TravelPanelProps> = ({
  openNonce = 0,
  seed = null,
  refreshNonce = 0,
  analysisConsent = false,
  client = apiClient,
  captureHost,
  onOpenOption,
  onPlanCreated,
  onLedger,
}) => {
  const headingRef = useRef<HTMLHeadingElement | null>(null)
  const [draft, setDraft] = useState<TravelDraft>(() => emptyTravelDraft())
  const [plans, setPlans] = useState<TravelPlan[]>([])
  const [activePlan, setActivePlan] = useState<TravelPlan | null>(null)
  const [captured, setCaptured] = useState<TravelOption[]>([])
  const [backendPicks, setBackendPicks] = useState<{
    cheapest: TravelRecommendation | null
    fastest: TravelRecommendation | null
    most_comfortable: TravelRecommendation | null
  }>({ cheapest: null, fastest: null, most_comfortable: null })
  const [compareNotes, setCompareNotes] = useState<string[]>([])
  const [bookingResult, setBookingResult] = useState<TravelBookingAttempt | null>(null)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState('')
  const [error, setError] = useState('')
  const [pending, setPending] = useState<PendingConfirm | null>(null)

  const noConsent = 'Pehle upar analysis ki izaazat on karo — tabhi yatra plan backend jayega. Abhi kuch bheja nahi gaya hai.'

  const load = useCallback(async (quiet = false) => {
    if (!analysisConsent) {
      if (!quiet) setError(noConsent)
      return
    }
    setBusy(true)
    if (!quiet) { setError(''); setStatus('Yatra plan ki list la rahi hoon…') }
    try {
      const rows = await client.listTravelPlans()
      setPlans(rows)
      setLoaded(true)
      if (!quiet) {
        setStatus(rows.length
          ? `List aa gayi — ${rows.length} yatra plan hain.`
          : 'Abhi koi yatra plan nahi hai. Neeche naya plan bana sakte ho.')
      }
    } catch (loadError) {
      const message = travelErrorMessage(loadError, 'Yatra list laana')
      setError(message)
      setStatus('')
      if (!quiet) onLedger?.('failed', message)
    } finally { setBusy(false) }
    // noConsent sthir string hai; client/onLedger App se sthir aate hain.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [analysisConsent, client])

  useEffect(() => { if (analysisConsent) void load(true) }, [analysisConsent, load])
  useEffect(() => { if (refreshNonce > 0) void load(true) }, [refreshNonce, load])
  useEffect(() => {
    if (openNonce > 0) {
      if (seed) setDraft(seed)
      headingRef.current?.focus()
      headingRef.current?.scrollIntoView({ block: 'start' })
      void load(true)
    }
    // seed sirf nonce badalne par bharta hai; user ke badlaav nahi mit-te.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [openNonce])

  const askConfirm = (summary: string, confirmLabel: string, run: () => Promise<void>) => {
    setError('')
    setPending({ summary, confirmLabel, run })
    onLedger?.('needs_input', `Pakki haan ka intezaar hai — ${summary}`)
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

  const fail = (kaam: string, actionError: unknown) => {
    const message = travelErrorMessage(actionError, kaam)
    setError(message)
    setStatus('')
    onLedger?.('failed', message)
  }

  const applyPlan = (plan: TravelPlan) => {
    if (activePlan?.id !== plan.id) {
      setBackendPicks({ cheapest: null, fastest: null, most_comfortable: null })
      setCompareNotes([])
    }
    setActivePlan(plan)
    setPlans((rows) => {
      const rest = rows.filter((row) => row.id !== plan.id)
      return [plan, ...rest]
    })
    setLoaded(true)
  }

  /* ---------------- Naya plan ---------------- */
  const submitDraft = () => {
    if (!analysisConsent) { setError(noConsent); return }
    const checked = validateTravelDraft(draft)
    if (!checked.ok) { setError(checked.problem); return }
    askConfirm(travelDraftSummary(draft), 'Haan, plan banao', async () => {
      try {
        onLedger?.('doing', 'Aapne haan kaha — yatra plan bana rahi hoon…')
        const created = await client.createTravelPlan(
          checked.payload, { confirmed: true })
        applyPlan(created)
        onPlanCreated?.()
        setCaptured([])
        setBookingResult(null)
        const message = `Plan ban gaya — ${travelPlanLine(created)}. `
          + 'Ab train/hotel wale results page par jaakar "Is page se options padho" dabao, '
          + 'ya pehle se jode options neeche dikhenge.'
        setStatus(message)
        onLedger?.('verified', message)
      } catch (actionError) { fail('Yatra plan banana', actionError) }
    })
  }

  const openPlan = async (plan: TravelPlan) => {
    if (!analysisConsent) { setError(noConsent); return }
    if (busy) return
    setBusy(true); setError('')
    try {
      const fresh = await client.getTravelPlan(plan.id)
      applyPlan(fresh)
      setCaptured([])
      setBookingResult(null)
      setStatus(`Plan khul gaya — ${travelPlanLine(fresh)} (${travelPlanStatusLabel(fresh.status)}). `
        + `${fresh.options.length} option jode hue hain.`)
    } catch (actionError) { fail('Yatra plan kholna', actionError) }
    finally { setBusy(false) }
  }

  /* ---------------- Page se options ---------------- */
  const captureFromPage = async () => {
    if (!analysisConsent) { setError(noConsent); return }
    if (!activePlan) {
      setError('Pehle upar plan banao ya list se plan kholo — options usi plan me judenge. Kuch padha nahi gaya.')
      return
    }
    if (!captureHost) {
      setError('Is jagah page padhna uplabdh nahi hai — browser wale hisse me train/hotel page khol kar try karo. Kuch padha nahi gaya.')
      return
    }
    if (busy) return
    setBusy(true); setError('')
    try {
      onLedger?.('doing',
        `Khule page se ${TRAVEL_MODE_LABELS[activePlan.mode].toLowerCase()} options padh rahi hoon — jo page par likha hai wahi, keemat/samay invent nahi hoga…`)
      const options = await captureHost(activePlan.mode)
      setCaptured(options)
      const message = options.length
        ? `Page se ${options.length} option padhe. Ye abhi sirf yahan dikh rahe hain, backend nahi gaye hain — dekh kar "Haan, ye options jodo" dabao tabhi judenge.`
        : 'Page par koi sahi option nahi mila — keemat/samay wala results page khula hai ya nahi, dekh lo. Kuch joda nahi gaya.'
      setStatus(message)
      onLedger?.(options.length ? 'verified' : 'failed', message)
    } catch (actionError) { fail('Page se options padhna', actionError) }
    finally { setBusy(false) }
  }

  const askAddCaptured = () => {
    if (!activePlan || !captured.length) return
    const plan = activePlan
    const options = captured
    askConfirm(
      `Page se padhe ${options.length} option is plan me jod doon? `
      + 'Jo keemat/samay page par nahi tha wo khaali rahega, invent nahi hoga.',
      'Haan, ye options jodo',
      async () => {
        try {
          const updated = await client.addTravelOptions(
            plan.id, options, { confirmed: true })
          applyPlan(updated)
          setBackendPicks({
            cheapest: null, fastest: null, most_comfortable: null,
          })
          setCompareNotes([])
          setCaptured([])
          const message = `Options jud gaye — plan me ab ${updated.options.length} option hain. Neeche tulna salah bhi hai.`
          setStatus(message)
          onLedger?.('verified', message)
        } catch (actionError) { fail('Options jodna', actionError) }
      },
    )
  }

  /* ---------------- Tulna + pasand ---------------- */
  const options = useMemo(() => activePlan?.options || [], [activePlan])
  const comparison = useMemo(
    () => compareTravelOptions(options, activePlan?.budget_inr ?? null, backendPicks),
    [options, activePlan?.budget_inr, backendPicks],
  )

  const runCompare = async () => {
    if (!analysisConsent) { setError(noConsent); return }
    if (!activePlan || busy) return
    setBusy(true); setError('')
    try {
      onLedger?.('doing', 'Backend se tulna la rahi hoon — salah asal keemat/samay/rating se hi banegi…')
      const result = await client.compareTravelPlan(activePlan.id)
      setBackendPicks({
        cheapest: result.cheapest,
        fastest: result.fastest,
        most_comfortable: result.most_comfortable,
      })
      setCompareNotes(result.notes)
      // Compare ke options index ke kram me plan par lagao, taaki
      // pasand wala index wahi rahe jo backend ne diya hai. Jo
      // kataar compare me nahi aayi wo plan wali hi rahegi.
      if (result.options.length) {
        const merged = [...activePlan.options]
        for (const row of result.options) merged[row.index] = row.option
        applyPlan({ ...activePlan, options: merged })
      }
      const message = `Tulna taiyaar hai — ${result.options.length || options.length} option par sasta/tez/aaramdayak salah neeche hai, wajah ke saath.`
      setStatus(message)
      onLedger?.('verified', message)
    } catch (actionError) { fail('Tulna laana', actionError) }
    finally { setBusy(false) }
  }

  const askSelect = (option: TravelOption, optionIndex: number) => {
    if (!activePlan) return
    const plan = activePlan
    askConfirm(
      `"${option.name}" (${formatTravelPrice(option.price_inr)}) ko pasand note kar doon? `
      + 'Ye booking nahi hai, paisa kahin nahi jayega.',
      'Haan, ye pasand hai',
      async () => {
        try {
          const updated = await client.selectTravelOption(
            plan.id, optionIndex, { confirmed: true })
          applyPlan(updated)
          const message = `Pasand note ho gayi — ${option.name}. Ye booking nahi hai; `
            + 'book karna usi site/app par khud hoga.'
          setStatus(message)
          onLedger?.('verified', message)
        } catch (actionError) { fail('Pasand chunna', actionError) }
      },
    )
  }

  const openOption = (option: TravelOption) => {
    if (!option.source_url) {
      setError(`"${option.name}" ka page link nahi mila — kholne ke liye link chahiye. Kuch khola nahi gaya.`)
      return
    }
    onLedger?.('doing', `"${option.name}" wala page khol rahi hoon — wahan keemat/samay khud jaanch lena.`)
    if (onOpenOption) onOpenOption(option.source_url)
    else window.open(option.source_url, '_blank', 'noopener,noreferrer')
  }

  /* ---------------- Booking seema ---------------- */
  // Pehle backend se summary + ek-baar token (intent), phir summary
  // dikha kar pakki haan, tabhi token ke saath attempt. Token screen
  // par kabhi nahi dikhta aur haan ke bina attempt jaata hi nahi.
  const askBooking = async () => {
    if (!activePlan || busy) return
    if (!activePlan.selected_option) {
      setError('Pehle koi option pasand chuno — bina pasand ke booking summary nahi banegi. Kuch hua nahi hai.')
      return
    }
    const plan = activePlan
    setBusy(true); setError('')
    try {
      onLedger?.('doing', 'Booking summary la rahi hoon — abhi kuch book nahi hoga, paisa kahin nahi jayega…')
      const intent = await client.travelBookingIntent(plan.id)
      askConfirm(
        travelBookingIntentSummary(intent),
        'Haan, koshish karo',
        async () => {
          try {
            onLedger?.('doing', 'Aapne haan kaha — booking ki koshish kar rahi hoon…')
            const result = await client.travelBookingAttempt(
              plan.id, intent.confirm_token, { confirmed: true })
            setBookingResult(result)
            const message = travelBookingReply(result)
            setStatus(message)
            onLedger?.(result.booked ? 'verified' : 'failed', message)
          } catch (actionError) { fail('Booking ki koshish', actionError) }
        },
      )
    } catch (actionError) { fail('Booking summary laana', actionError) }
    finally { setBusy(false) }
  }

  /* ---------------- Reminder + kharch + band ---------------- */
  // Samay/title/rakam/note backend khud tay karta hai — yahan se
  // sirf pakki haan jati hai, isliye bharne ko kuch hai hi nahi.
  const askReminder = () => {
    if (!activePlan) return
    const plan = activePlan
    askConfirm(
      `Yatra ki yaad jod doon? (${travelPlanLine(plan)}) `
      + 'Yaad ka sahi samay backend yatra se pehle ka tay karega.',
      'Haan, yaad jodo',
      async () => {
        try {
          const result = await client.linkTravelReminder(
            plan.id, { confirmed: true })
          applyPlan({ ...plan, reminder_id: result.reminder_id })
          const message = travelReminderReply(
            result,
            result.remind_at ? plainWhenLabel(result.remind_at) : null)
          setStatus(message)
          onLedger?.('verified', message)
        } catch (actionError) { fail('Yatra ki yaad jodna', actionError) }
      },
    )
  }

  const askExpense = () => {
    if (!activePlan) return
    if (!activePlan.selected_option) {
      setError('Pehle koi option pasand chuno — kharch note pasand option ki keemat se banta hai. Kuch note nahi hua.')
      return
    }
    const plan = activePlan
    const selected = activePlan.selected_option
    askConfirm(
      `Kharch note kar doon — "${selected.name}"`
      + `${selected.price_inr !== null
        ? `, rakam ${formatTravelPrice(selected.price_inr)}`
        : ', keemat page par nahi mili thi isliye rakam khaali rahegi'}? `
      + 'Paisa yahan se kahin nahi jayega, sirf note hoga.',
      'Haan, note karo',
      async () => {
        try {
          const result = await client.addTravelExpenseNote(
            plan.id, { confirmed: true })
          applyPlan({ ...plan, bill_id: result.bill_id })
          const message = travelExpenseReply(result)
          setStatus(message)
          onLedger?.('verified', message)
        } catch (actionError) { fail('Kharch note karna', actionError) }
      },
    )
  }

  const askCancel = () => {
    if (!activePlan) return
    const plan = activePlan
    askConfirm(
      `Ye yatra plan band kar doon? (${travelPlanLine(plan)}) `
      + 'Agar kahin asal booking ki hai to wo yahan se band nahi hogi — wo usi site/app par band hogi.',
      'Haan, plan band karo',
      async () => {
        try {
          const updated = await client.cancelTravelPlan(
            plan.id, { confirmed: true })
          applyPlan(updated)
          const message = 'Plan band kar diya hai. Kahin asal booking ki thi to wo yahan se band nahi hui hai.'
          setStatus(message)
          onLedger?.('verified', message)
        } catch (actionError) { fail('Plan band karna', actionError) }
      },
    )
  }

  /* ---------------- Dikhana ---------------- */
  const optionRow = (
    option: TravelOption, key: string,
    optionIndex: number | null = null, capturedRow = false,
  ) => {
    const isSelected = optionIndex !== null
      && optionIndex === activePlan?.selected_option_index
    return (
      <li key={key} className={`rounded-lg border p-3 space-y-2 ${isSelected ? 'border-emerald-600' : 'border-neutral-700'}`}>
        <p className="text-base text-neutral-50">
          <span className="font-semibold">{option.name}</span>
          {' '}({TRAVEL_MODE_LABELS[option.mode].toLowerCase()})
          {isSelected ? ' — aapki pasand' : ''}
        </p>
        <p className="text-sm text-neutral-300">
          {option.mode === 'hotel'
            ? [
                option.departure_text ? `Check-in ${option.departure_text}` : null,
                option.arrival_text ? `Check-out ${option.arrival_text}` : null,
              ].filter(Boolean).join(' · ') || 'Check-in samay page par nahi mila'
            : option.departure_text || option.arrival_text
              ? `${option.departure_text || 'samay nahi mila'} se ${option.arrival_text || 'samay nahi mila'}`
              : 'Samay page par nahi mila'}
          {' · '}{formatTravelDuration(option.duration_minutes)}
          {' · '}{formatTravelPrice(option.price_inr)}
          {option.rating !== null ? ` · Rating ${option.rating}` : ' · Rating page par nahi mili'}
        </p>
        {option.source_text && (
          <p className="text-xs text-neutral-400">Page par likha tha: {option.source_text}</p>
        )}
        {!capturedRow && (
          <div className="flex flex-wrap gap-2">
            {!isSelected && (
              <button type="button" className={plainButton} disabled={busy}
                onClick={() => askSelect(option, optionIndex ?? -1)}>Ye pasand hai</button>
            )}
            {option.source_url && (
              <button type="button" className={plainButton} disabled={busy}
                onClick={() => openOption(option)}>Option kholo</button>
            )}
          </div>
        )}
      </li>
    )
  }

  const todayParts = istParts(Date.now())
  const today = `${todayParts.year}-${String(todayParts.month).padStart(2, '0')}-${String(todayParts.day).padStart(2, '0')}`

  return (
    <section aria-label="Yatra" className="space-y-4">
      <div className="space-y-1">
        <h3 ref={headingRef} tabIndex={-1}
          className="text-lg font-semibold text-neutral-50">Yatra (train / flight / hotel)</h3>
        <p className="text-sm text-neutral-300">
          Kahan jana hai batao ya neeche bharo — main options dikhaungi, tulna
          karke salah dungi aur pasand note karungi. Har kaam pehle summary
          aur aapki pakki haan se hoga.
        </p>
        <p role="note" className="rounded-lg border border-amber-700 bg-neutral-900 p-3 text-sm text-amber-100">
          {TRAVEL_BOOKING_LIMIT_NOTE}
        </p>
      </div>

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
                onLedger?.('failed', 'Aapne haan nahi kaha — kaam nahi kiya, kuch nahi badla.')
              }}>Nahi, rehne do</button>
          </div>
        </div>
      )}

      {status && <p role="status" className="text-sm text-emerald-200">{status}</p>}
      {error && <p role="alert" className="text-sm text-rose-200">{error}</p>}
      {bookingResult && (
        <p role="alert" className="rounded-lg border border-amber-700 bg-neutral-900 p-3 text-sm text-amber-100">
          {travelBookingReply(bookingResult)}
        </p>
      )}

      {/* ---------- Khoj form ---------- */}
      <div className="space-y-2 rounded-lg border border-neutral-700 p-3">
        <p className="font-semibold text-neutral-100">Yatra khojo</p>
        <div>
          <label className={labelClass} htmlFor="travel-mode">Kya chahiye?</label>
          <select id="travel-mode" className={inputClass} value={draft.mode}
            onChange={(event) => setDraft({ ...draft, mode: event.target.value as TravelMode })}>
            {(Object.keys(TRAVEL_MODE_LABELS) as TravelMode[]).map((key) => (
              <option key={key} value={key}>{TRAVEL_MODE_LABELS[key]}</option>
            ))}
          </select>
        </div>
        <div className="grid grid-cols-2 gap-2">
          {draft.mode !== 'hotel' && (
            <div>
              <label className={labelClass} htmlFor="travel-origin">Kahan se?</label>
              <input id="travel-origin" className={inputClass} value={draft.origin}
                onChange={(event) => setDraft({ ...draft, origin: event.target.value })}
                placeholder="Jaise: Delhi" />
            </div>
          )}
          <div>
            <label className={labelClass} htmlFor="travel-destination">
              {draft.mode === 'hotel' ? 'Kahan rukna hai?' : 'Kahan jana hai?'}
            </label>
            <input id="travel-destination" className={inputClass} value={draft.destination}
              onChange={(event) => setDraft({ ...draft, destination: event.target.value })}
              placeholder="Jaise: Mumbai" />
          </div>
        </div>
        <div className="grid grid-cols-2 gap-2">
          <div>
            <label className={labelClass} htmlFor="travel-date">Kab jana hai?</label>
            <input id="travel-date" type="date" min={today} className={inputClass}
              value={draft.travelDate}
              onChange={(event) => setDraft({ ...draft, travelDate: event.target.value })} />
          </div>
          <div>
            <label className={labelClass} htmlFor="travel-return">Wapsi kab? (chahein to)</label>
            <input id="travel-return" type="date" min={draft.travelDate || today}
              className={inputClass} value={draft.returnDate}
              onChange={(event) => setDraft({ ...draft, returnDate: event.target.value })} />
          </div>
        </div>
        <div className="grid grid-cols-3 gap-2">
          <div>
            <label className={labelClass} htmlFor="travel-people">Kitne log?</label>
            <input id="travel-people" type="number" min={1} max={20}
              className={inputClass} value={draft.travellers}
              onChange={(event) => setDraft({
                ...draft, travellers: Number(event.target.value) || 0,
              })} />
          </div>
          <div>
            <label className={labelClass} htmlFor="travel-nights">Kitni raat? (chahein to)</label>
            <input id="travel-nights" type="number" min={1} max={60}
              className={inputClass} value={draft.nights}
              onChange={(event) => setDraft({ ...draft, nights: event.target.value })} />
          </div>
          <div>
            <label className={labelClass} htmlFor="travel-budget">Budget ₹ (chahein to)</label>
            <input id="travel-budget" inputMode="numeric" className={inputClass}
              value={draft.budgetInr}
              onChange={(event) => setDraft({ ...draft, budgetInr: event.target.value })}
              placeholder="Jaise: 5000" />
          </div>
        </div>
        <button type="button" className={bigButton} disabled={busy}
          onClick={submitDraft}>Plan banao</button>
        <p className="text-xs text-neutral-400">
          Dabane par pehle "Maine suna ye, sahi hai?" summary aayegi — haan ke
          baad hi plan banega.
        </p>
      </div>

      {/* ---------- Plan list ---------- */}
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <p className="font-semibold text-neutral-100">Mere yatra plan</p>
          <button type="button" className={plainButton} disabled={busy}
            onClick={() => void load()}>List taaza karo</button>
        </div>
        {loaded && !plans.length && (
          <p className="text-sm text-neutral-300">Abhi koi yatra plan nahi hai.</p>
        )}
        {plans.length > 0 && (
          <ul className="space-y-2">
            {plans.map((plan) => (
              <li key={plan.id}
                className={`rounded-lg border p-3 space-y-2 ${activePlan?.id === plan.id ? 'border-cyan-700' : 'border-neutral-700'}`}>
                <p className="text-base text-neutral-50">{travelPlanLine(plan)}</p>
                <p className="text-sm text-neutral-300">
                  {travelPlanStatusLabel(plan.status)}
                  {plan.travel_date ? ` · Jaana ${plainDateLabel(plan.travel_date)}` : ''}
                  {` · ${plan.options.length} option`}
                </p>
                <button type="button" className={plainButton} disabled={busy}
                  onClick={() => void openPlan(plan)}>
                  {activePlan?.id === plan.id ? 'Ye plan khula hai' : 'Ye plan kholo'}
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* ---------- Khula plan: options, tulna, booking seema ---------- */}
      {activePlan && (
        <div className="space-y-3 rounded-lg border border-neutral-700 p-3">
          <p className="font-semibold text-neutral-100">
            Khula plan: {travelPlanLine(activePlan)}
          </p>
          <p className="text-sm text-neutral-300">
            {travelPlanStatusLabel(activePlan.status)}. Train/hotel wale results
            page par jaakar neeche wala button dabao — page par jo likha hai
            wahi padhungi, keemat/samay invent nahi hoga.
          </p>
          <div className="flex flex-wrap gap-2">
            <button type="button" className={bigButton} disabled={busy}
              onClick={() => void captureFromPage()}>Is page se options padho</button>
            <button type="button" className={plainButton} disabled={busy || !options.length}
              onClick={() => void runCompare()}>Tulna karo</button>
          </div>

          {captured.length > 0 && (
            <div className="space-y-2">
              <p className="font-semibold text-neutral-100">
                Page se padhe option (abhi plan me jude nahi hain)
              </p>
              <ul className="space-y-2">
                {captured.map((option, index) =>
                  optionRow(option, `captured-${index}`, null, true))}
              </ul>
              <button type="button" className={bigButton} disabled={busy}
                onClick={askAddCaptured}>Ye options plan me jodo</button>
            </div>
          )}

          {options.length > 0 && (
            <>
              <div className="space-y-2">
                <p className="font-semibold text-neutral-100">Tulna salah (wajah ke saath)</p>
                <ul className="space-y-1">
                  {comparison.advice.map((advice) => (
                    <li key={advice.kind} className="text-sm text-neutral-200">
                      <span className="font-semibold">{ADVICE_LABELS[advice.kind]}:</span>{' '}
                      {advice.wajah}
                    </li>
                  ))}
                </ul>
                {comparison.budgetNote && (
                  <p className="text-sm text-neutral-300">{comparison.budgetNote}</p>
                )}
                {compareNotes.map((note, index) => (
                  <p key={`compare-note-${index}`}
                    className="text-sm text-neutral-400">{note}</p>
                ))}
              </div>
              <ul className="space-y-2">
                {options.map((option, index) =>
                  optionRow(option, `option-${index}`, index))}
              </ul>
            </>
          )}
          {!options.length && !captured.length && (
            <p className="text-sm text-neutral-300">
              Is plan me abhi koi option nahi hai. Results page khol kar
              "Is page se options padho" dabao.
            </p>
          )}

          {!isTravelPlanCancelled(activePlan) && (
            <>
              <div className="space-y-2 border-t border-neutral-700 pt-3">
                <p className="font-semibold text-neutral-100">Booking</p>
                <p className="text-sm text-neutral-300">{TRAVEL_BOOKING_LIMIT_NOTE}</p>
                {activePlan.selected_option ? (
                  <p className="text-sm text-neutral-200">
                    Aapki pasand: <span className="font-semibold">
                      {activePlan.selected_option.name}</span>
                    {' '}({formatTravelPrice(activePlan.selected_option.price_inr)})
                  </p>
                ) : (
                  <p className="text-sm text-neutral-300">
                    Pehle upar koi option pasand chuno — bina pasand ke
                    booking summary nahi banegi.
                  </p>
                )}
                <button type="button" className={plainButton} disabled={busy}
                  onClick={() => void askBooking()}>Booking summary dekho</button>
                <p className="text-xs text-neutral-400">
                  Pehle backend ki summary dikhegi, phir aapki pakki haan
                  ke baad hi koshish hogi. Paisa kahin nahi jayega.
                </p>
              </div>

              <div className="space-y-2 border-t border-neutral-700 pt-3">
                <p className="font-semibold text-neutral-100">Yatra ki yaad jodo</p>
                <p className="text-sm text-neutral-300">
                  {activePlan.reminder_id
                    ? 'Yaad pehle se judi hai — yatra se pehle dila dungi. Dobara dabane par wahi yaad rahegi, nayi nahi banegi.'
                    : 'Yatra se pehle ke sahi samay par yaad dila dungi. Samay backend khud tay karega, aapko kuch bharna nahi hai.'}
                </p>
                <button type="button" className={plainButton} disabled={busy}
                  onClick={askReminder}>Yaad jodo</button>
              </div>

              <div className="space-y-2 border-t border-neutral-700 pt-3">
                <p className="font-semibold text-neutral-100">Kharch note karo</p>
                <p className="text-sm text-neutral-300">
                  {activePlan.bill_id
                    ? 'Kharch note pehle se hai — dobara dabane par wahi note rahega, naya nahi banega.'
                    : activePlan.selected_option
                      ? `Pasand option "${activePlan.selected_option.name}" ka kharch note banega`
                        + `${activePlan.selected_option.price_inr !== null
                          ? `, rakam ${formatTravelPrice(activePlan.selected_option.price_inr)}`
                          : ', keemat page par nahi mili thi isliye rakam khaali rahegi'}.`
                      : 'Pehle koi option pasand chuno — kharch note usi ki keemat se banta hai.'}
                </p>
                <button type="button" className={plainButton} disabled={busy}
                  onClick={askExpense}>Kharch note karo</button>
                <p className="text-xs text-neutral-400">
                  Sirf note hoga, paisa yahan se kahin nahi jayega.
                </p>
              </div>

              <div className="border-t border-neutral-700 pt-3">
                <button type="button" className={plainButton} disabled={busy}
                  onClick={askCancel}>Ye plan band karo</button>
              </div>
            </>
          )}
        </div>
      )}
    </section>
  )
}
