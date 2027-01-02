import React, { useCallback, useEffect, useRef, useState } from 'react'
import {
  PARITY_DEFAULT_INTENT,
  PARITY_SKILL_LABELS,
  PARITY_UI_SKILLS,
  SCHEDULE_RECURRENCE_LABELS,
  SCHEDULE_STATUS_LABELS,
  SHORTCUT_SCHEDULE_OFFLINE_NOTE,
  formatIstTime,
  scheduleRunAtIso,
  type ParitySkill,
  type ScheduleRecurrence,
  type ScheduledTaskRead,
  type ShortcutRead,
} from '../../types/parity.ts'
import { apiClient, type ShoppingApiClient } from '../../services/apiClient.ts'
import type { LedgerPhase } from '../../skills/saarthiSkills.ts'

export interface ShortcutSchedulePanelProps {
  /** White-box ledger: save/chalana/hatana har kadam hisaab me. */
  onLedger?: (phase: LedgerPhase, message: string) => void
  /** Bolne wali line asal me mile, isliye save kiye kaam App ko bhi
   *  diye jate hain — boli hui line wahi kaam chalati hai. */
  onShortcutsChanged?: (rows: ShortcutRead[]) => void
  /** Bolkar shortcut/schedule bane/chale to App ye badha deta hai,
   *  list server se taaza ho jati hai — purani list nahi tikti. */
  refreshNonce?: number
  client?: Pick<ShoppingApiClient,
    'listShortcuts' | 'createShortcut' | 'runShortcut' | 'runShortcutByPhrase' | 'deleteShortcut'
    | 'listScheduledTasks' | 'createScheduledTask'
    | 'setScheduledTaskStatus' | 'cancelScheduledTask'>
}

const inputClass =
  'mt-1 w-full rounded-lg border border-neutral-700 bg-neutral-950 px-2 py-2 text-xs text-white select-text'

/**
 * Save kiya kaam (parity A7 shortcut) + samay wala kaam (A6
 * schedule) ki chhoti screen. Dono server par hi save hote hain
 * (maujooda token hi, naya anonymous account kabhi nahi); backend
 * na mile to imaandaar note, is screen par nakli list kabhi nahi.
 * Khatarnak kadam dobara chalane par bhi pakki haan maangegi —
 * purani haan kabhi dobara istemal nahi hoti. Hatana/band karna
 * bhi pehle pakki haan se hi hota hai.
 */
export const ShortcutSchedulePanel: React.FC<ShortcutSchedulePanelProps> = ({
  client = apiClient,
  onLedger,
  onShortcutsChanged,
  refreshNonce = 0,
}) => {
  const say = (phase: LedgerPhase, message: string) => onLedger?.(phase, message)
  const [source, setSource] = useState<'loading' | 'server' | 'offline'>('loading')
  const [shortcuts, setShortcuts] = useState<ShortcutRead[]>([])
  const [tasks, setTasks] = useState<ScheduledTaskRead[]>([])
  const [status, setStatus] = useState('')
  const [busy, setBusy] = useState(true)
  const [confirmId, setConfirmId] = useState('')

  const [shortcutName, setShortcutName] = useState('')
  const [shortcutPhrase, setShortcutPhrase] = useState('')
  const [shortcutGoal, setShortcutGoal] = useState('')
  const [shortcutSkill, setShortcutSkill] = useState<ParitySkill>('general')
  const [runPhrase, setRunPhrase] = useState('')

  const [taskTitle, setTaskTitle] = useState('')
  const [taskGoal, setTaskGoal] = useState('')
  const [taskSkill, setTaskSkill] = useState<ParitySkill>('general')
  const [taskWhen, setTaskWhen] = useState('')
  const [taskRecurrence, setTaskRecurrence] = useState<ScheduleRecurrence>('none')

  const mounted = useRef(true)
  const shortcutsChangedRef = useRef(onShortcutsChanged)
  useEffect(() => { shortcutsChangedRef.current = onShortcutsChanged }, [onShortcutsChanged])
  // List badle (load/create/delete) to App wali boli-match list bhi taaza.
  useEffect(() => { shortcutsChangedRef.current?.(shortcuts) }, [shortcuts])
  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])

  const load = useCallback(async (manual = false) => {
    if (manual) setBusy(true)
    try {
      const [shortcutRows, taskRows] = await Promise.all([
        client.listShortcuts(), client.listScheduledTasks(),
      ])
      if (!mounted.current) return
      setShortcuts(shortcutRows)
      shortcutsChangedRef.current?.(shortcutRows)
      setTasks(taskRows)
      setSource('server')
    } catch {
      if (!mounted.current) return
      setSource('offline')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }, [client])

  useEffect(() => {
    let cancelled = false
    Promise.all([client.listShortcuts(), client.listScheduledTasks()])
      .then(([shortcutRows, taskRows]) => {
        if (cancelled) return
        setShortcuts(shortcutRows)
        shortcutsChangedRef.current?.(shortcutRows)
        setTasks(taskRows)
        setSource('server')
      })
      .catch(() => { if (!cancelled) setSource('offline') })
      .finally(() => { if (!cancelled) setBusy(false) })
    return () => { cancelled = true }
  }, [client])

  // Bolkar bana/chala kaam panel list me bhi dikhe: App refresh
  // nonce badhaye to server se dobara list aati hai.
  const seenRefresh = useRef(refreshNonce)
  useEffect(() => {
    if (refreshNonce === seenRefresh.current) return
    seenRefresh.current = refreshNonce
    void load(true)
  }, [refreshNonce, load])

  const fail = (error: unknown, fallback: string) => {
    if (!mounted.current) return
    const message = error instanceof Error ? error.message : fallback
    setStatus(message)
    say('failed', message)
  }

  const createShortcut = async () => {
    say('understood', `"${shortcutName || 'Naya kaam'}" save karna hai — "${shortcutPhrase}" bolne par "${shortcutGoal}" chalega.`)
    say('doing', 'Kaam server par save kar rahi hoon…')
    setBusy(true)
    try {
      const row = await client.createShortcut({
        name: shortcutName, trigger_phrase: shortcutPhrase,
        goal: shortcutGoal, skill: shortcutSkill,
        intent: PARITY_DEFAULT_INTENT[shortcutSkill],
      })
      if (!mounted.current) return
      setShortcuts((current) => [row, ...current.filter((item) => item.id !== row.id)])
      setShortcutName(''); setShortcutPhrase(''); setShortcutGoal('')
      say('verified', `"${row.name}" server par save ho gaya — check kar liya, list me dikh raha hai.`)
      setStatus(`"${row.name}" server par save ho gaya. Ab "${row.trigger_phrase}" bolo ya yahan "Abhi chalao" dabao, wahi kaam dobara chalega.`)
    } catch (error) {
      fail(error, 'Kaam save nahi hua.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const runShortcut = async (row: ShortcutRead) => {
    say('doing', `Save kiya kaam "${row.name}" chala rahi hoon…`)
    setBusy(true)
    try {
      const run = await client.runShortcut(row.id)
      if (!mounted.current) return
      setShortcuts((current) => current.map((item) => item.id === row.id
        ? { ...item, run_count: item.run_count + 1 } : item))
      const runDone = ['done', 'completed'].includes(run.workflow_status)
      say(run.needs_confirmation ? 'needs_input' : runDone ? 'verified' : 'doing',
        run.needs_confirmation
          ? `"${row.name}" khatarnak kadam par ruka hai — pakki haan chahiye, bina haan aage nahi badhega.`
          : runDone
            ? `"${row.name}" chal gaya — ${run.message}`
            : `"${row.name}" shuru ho gaya hai, poora hona baaki hai — ${run.message}`)
      setStatus(run.needs_confirmation
        ? `${run.message} Khatarnak kadam par aapki pakki haan chahiye — bina haan ke aage nahi badhega.`
        : run.message)
    } catch (error) {
      fail(error, 'Kaam chala nahi.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  // Bol kar chalao: phrase backend resolve karta hai
  // (POST /v1/shortcuts/run-by-phrase). Na mile to backend ki
  // imaandaar galti yahin dikhti hai — nakli chalana kabhi nahi.
  const runByPhrase = async () => {
    const phrase = runPhrase.trim()
    if (!phrase) {
      setStatus('Pehle wo line likho jo bolne par kaam chalta hai.')
      return
    }
    say('doing', `"${phrase}" bol kar save kiya kaam chala rahi hoon…`)
    setBusy(true)
    try {
      const run = await client.runShortcutByPhrase(phrase)
      if (!mounted.current) return
      setShortcuts((current) => current.map((item) => item.id === run.shortcut_id
        ? { ...item, run_count: item.run_count + 1 } : item))
      const runDone = ['done', 'completed'].includes(run.workflow_status)
      say(run.needs_confirmation ? 'needs_input' : runDone ? 'verified' : 'doing',
        run.needs_confirmation
          ? `"${run.shortcut_name}" khatarnak kadam par ruka hai — pakki haan chahiye.`
          : runDone
            ? `"${run.shortcut_name}" chal gaya — ${run.message}`
            : `"${run.shortcut_name}" shuru ho gaya hai, poora hona baaki hai — ${run.message}`)
      setStatus(run.message)
      setRunPhrase('')
    } catch (error) {
      fail(error, 'Ye bol kisi save kiye kaam se nahi mili — kuch chala nahi hai.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const deleteShortcut = async (row: ShortcutRead) => {
    setConfirmId('')
    say('doing', `"${row.name}" server se hata rahi hoon…`)
    setBusy(true)
    try {
      await client.deleteShortcut(row.id, true)
      if (!mounted.current) return
      setShortcuts((current) => current.filter((item) => item.id !== row.id))
      say('verified', `"${row.name}" server se hat gaya — check kar liya, list me nahi hai.`)
      setStatus(`"${row.name}" server se hat gaya.`)
    } catch (error) {
      fail(error, 'Save kiya kaam hata nahi hai.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const createTask = async () => {
    const runAt = scheduleRunAtIso(taskWhen)
    if (!runAt) {
      say('needs_input', 'Samay pakka nahi hai — aane wali tareekh aur ghadi chuno. Kuch save nahi hua.')
      setStatus('Samay pakka nahi hai — aane wali tareekh aur ghadi chuno. Kuch save nahi hua.')
      return
    }
    setBusy(true)
    try {
      const row = await client.createScheduledTask({
        title: taskTitle, run_at: runAt, recurrence: taskRecurrence,
        timezone_name: 'Asia/Kolkata', goal: taskGoal, skill: taskSkill,
        intent: PARITY_DEFAULT_INTENT[taskSkill],
      })
      if (!mounted.current) return
      setTasks((current) => [row, ...current.filter((item) => item.id !== row.id)])
      setTaskTitle(''); setTaskGoal(''); setTaskWhen('')
      say('verified', `"${row.title}" samay par save ho gaya — agli baar ${formatIstTime(row.next_run_at ?? row.run_at)} chalega.`)
      setStatus(`"${row.title}" server par save ho gaya. Agli baar ${formatIstTime(row.next_run_at ?? row.run_at)} chalega (${SCHEDULE_RECURRENCE_LABELS[row.recurrence]}). Khatarnak kadam aaya to us samay bhi pakki haan maangegi, chupke se nahi karegi.`)
    } catch (error) {
      fail(error, 'Samay wala kaam save nahi hua.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const toggleTask = async (row: ScheduledTaskRead) => {
    setBusy(true)
    try {
      const updated = await client.setScheduledTaskStatus(
        row.id, row.status === 'paused' ? 'active' : 'paused')
      if (!mounted.current) return
      setTasks((current) => current.map((item) => item.id === row.id ? updated : item))
      say('verified', updated.status === 'paused'
        ? `"${updated.title}" rok diya hai — samay aane par nahi chalega.`
        : `"${updated.title}" phir chalu hai — agli baar ${formatIstTime(updated.next_run_at ?? updated.run_at)} chalega.`)
      setStatus(updated.status === 'paused'
        ? `"${updated.title}" rok diya hai — samay aane par nahi chalega, jab tak phir chalu na karo.`
        : `"${updated.title}" phir chalu hai. Agli baar ${formatIstTime(updated.next_run_at ?? updated.run_at)} chalega.`)
    } catch (error) {
      fail(error, 'Haalat badli nahi hai.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const cancelTask = async (row: ScheduledTaskRead) => {
    setConfirmId('')
    setBusy(true)
    try {
      const updated = await client.cancelScheduledTask(row.id, true)
      if (!mounted.current) return
      setTasks((current) => current.map((item) => item.id === row.id ? updated : item))
      say('verified', `"${updated.title}" band kar diya hai — ab samay par nahi chalega.`)
      setStatus(`"${updated.title}" band kar diya hai — ab samay par nahi chalega.`)
    } catch (error) {
      fail(error, 'Samay wala kaam band nahi hua hai.')
    } finally {
      if (mounted.current) setBusy(false)
    }
  }

  const skillOptions = PARITY_UI_SKILLS.map((skill) => (
    <option key={skill} value={skill}>{PARITY_SKILL_LABELS[skill]}</option>
  ))

  return (
    <section aria-label="Save kiya kaam aur samay wala kaam"
      className="rounded-xl border border-neutral-800 bg-neutral-900/70 p-3 space-y-4 text-xs text-neutral-200">
      <div>
        <h3 className="font-semibold text-white">Save kiya kaam aur samay wala kaam</h3>
        <p className="mt-1 text-neutral-400">
          Roz wala kaam ek bol par save karo, ya kaam ko samay par rakho —
          roz subah, hafte me ek baar, jaise chaho. Dono server par save
          hote hain. Kharid, email bhejna jaise khatarnak kadam dobara
          chalane par bhi pehle aapki pakki haan maangegi.
        </p>
        {source === 'loading' && (
          <p className="mt-1 text-neutral-400">Server se aapke save kiye kaam la rahi hoon…</p>
        )}
        {source === 'offline' && (
          <>
            <p className="mt-1 text-amber-200">{SHORTCUT_SCHEDULE_OFFLINE_NOTE}</p>
            <button type="button" disabled={busy} onClick={() => void load(true)}
              className="mt-1 underline text-cyan-200 disabled:opacity-40">
              Dobara dekho
            </button>
          </>
        )}
        {status && <p role="status" className="mt-2 text-cyan-200">{status}</p>}
      </div>

      {source === 'server' && (
        <>
          <div className="space-y-2">
            <h4 className="font-semibold text-white">Ek bol par chalne wala kaam save karo</h4>
            <label className="block">
              Kaam ka naam
              <input aria-label="Save kiye kaam ka naam" value={shortcutName}
                onChange={(event) => setShortcutName(event.target.value)}
                placeholder="jaise Subah wala kaam" className={inputClass} />
            </label>
            <label className="block">
              Bolne wali line
              <input aria-label="Bolne wali line" value={shortcutPhrase}
                onChange={(event) => setShortcutPhrase(event.target.value)}
                placeholder="jaise mera subah wala kaam chalao" className={inputClass} />
            </label>
            <label className="block">
              Kaam kya hai
              <input aria-label="Save kiya kaam kya hai" value={shortcutGoal}
                onChange={(event) => setShortcutGoal(event.target.value)}
                placeholder="jaise subah ki khabar aur mausam batao" className={inputClass} />
            </label>
            <label className="block">
              Kaam ki kism
              <select aria-label="Save kiye kaam ki kism" value={shortcutSkill}
                onChange={(event) => setShortcutSkill(event.target.value as ParitySkill)}
                className={inputClass}>
                {skillOptions}
              </select>
            </label>
            <button type="button" disabled={busy} onClick={() => void createShortcut()}
              className="min-h-11 rounded-lg bg-emerald-800 px-3 py-2 text-xs text-white disabled:opacity-40">
              Kaam save karo
            </button>
            <div className="space-y-1 rounded-lg bg-neutral-950 p-2">
              <label className="block">
                Bol kar chalao
                <input aria-label="Bol kar chalane wali line" value={runPhrase}
                  onChange={(event) => setRunPhrase(event.target.value)}
                  placeholder="jaise mera subah wala kaam chalao" className={inputClass} />
              </label>
              <button type="button" disabled={busy} onClick={() => void runByPhrase()}
                className="min-h-11 rounded-lg bg-cyan-800 px-3 py-2 text-xs text-white disabled:opacity-40">
                Bol kar chalao
              </button>
              <p className="text-neutral-400">
                Line server par milti hai; na mile to saaf galti dikhegi,
                kuch chalega nahi.
              </p>
            </div>
            {shortcuts.length === 0
              ? <p className="text-neutral-400">Abhi koi kaam save nahi hai.</p>
              : (
                <ul className="space-y-2" aria-label="Save kiye hue kaam">
                  {shortcuts.map((row) => (
                    <li key={row.id} className="rounded-lg bg-neutral-950 p-2 space-y-1">
                      <p className="font-semibold text-white">{row.name}</p>
                      <p className="text-neutral-400">
                        "{row.trigger_phrase}" bolo to: {row.goal}
                        {' · '}{PARITY_SKILL_LABELS[row.skill]}
                        {' · '}ab tak {row.run_count} baar chala
                      </p>
                      {row.has_dangerous_step && (
                        <p className="text-amber-200">
                          Isme khatarnak kadam hai — chalane par pehle aapki pakki haan maangegi, purani haan nahi chalegi.
                        </p>
                      )}
                      {confirmId === `shortcut:${row.id}`
                        ? (
                          <div className="flex flex-wrap gap-2 items-center">
                            <span>Pakka hata doon? Ye bol phir kaam nahi karega.</span>
                            <button type="button" disabled={busy}
                              className="underline text-rose-300 disabled:opacity-40"
                              onClick={() => void deleteShortcut(row)}>
                              Haan, pakka hatao
                            </button>
                            <button type="button" className="underline text-cyan-200"
                              onClick={() => setConfirmId('')}>
                              Rehne do
                            </button>
                          </div>
                        )
                        : (
                          <div className="flex flex-wrap gap-2">
                            <button type="button" disabled={busy}
                              className="underline text-emerald-300 disabled:opacity-40"
                              onClick={() => void runShortcut(row)}>
                              Abhi chalao
                            </button>
                            <button type="button" disabled={busy}
                              className="underline text-rose-300 disabled:opacity-40"
                              onClick={() => { say('needs_input', `"${row.name}" hatane se pehle pakki haan chahiye — abhi kuch hataya nahi hai.`); setConfirmId(`shortcut:${row.id}`) }}>
                              Hatao
                            </button>
                          </div>
                        )}
                    </li>
                  ))}
                </ul>
              )}
          </div>

          <div className="space-y-2">
            <h4 className="font-semibold text-white">Kaam samay par rakho</h4>
            <label className="block">
              Kaam ka naam
              <input aria-label="Samay wale kaam ka naam" value={taskTitle}
                onChange={(event) => setTaskTitle(event.target.value)}
                placeholder="jaise Roz subah ka haal" className={inputClass} />
            </label>
            <label className="block">
              Kaam kya hai
              <input aria-label="Samay wala kaam kya hai" value={taskGoal}
                onChange={(event) => setTaskGoal(event.target.value)}
                placeholder="jaise mausam aur din ka haal batao" className={inputClass} />
            </label>
            <label className="block">
              Kaam ki kism
              <select aria-label="Samay wale kaam ki kism" value={taskSkill}
                onChange={(event) => setTaskSkill(event.target.value as ParitySkill)}
                className={inputClass}>
                {skillOptions}
              </select>
            </label>
            <label className="block">
              Kab chalega (Bharat ka samay)
              <input aria-label="Kab chalega" type="datetime-local" value={taskWhen}
                onChange={(event) => setTaskWhen(event.target.value)}
                className={inputClass} />
            </label>
            <label className="block">
              Kitni baar chalega
              <select aria-label="Kitni baar chalega" value={taskRecurrence}
                onChange={(event) => setTaskRecurrence(event.target.value as ScheduleRecurrence)}
                className={inputClass}>
                {(Object.keys(SCHEDULE_RECURRENCE_LABELS) as ScheduleRecurrence[]).map((item) => (
                  <option key={item} value={item}>{SCHEDULE_RECURRENCE_LABELS[item]}</option>
                ))}
              </select>
            </label>
            <button type="button" disabled={busy} onClick={() => void createTask()}
              className="min-h-11 rounded-lg bg-emerald-800 px-3 py-2 text-xs text-white disabled:opacity-40">
              Samay par rakho
            </button>
            {tasks.length === 0
              ? <p className="text-neutral-400">Abhi koi kaam samay par rakha nahi hai.</p>
              : (
                <ul className="space-y-2" aria-label="Samay par rakhe kaam">
                  {tasks.map((row) => (
                    <li key={row.id} className="rounded-lg bg-neutral-950 p-2 space-y-1">
                      <p className="font-semibold text-white">
                        {row.title} · {SCHEDULE_STATUS_LABELS[row.status]}
                      </p>
                      <p className="text-neutral-400">
                        {row.goal} · {SCHEDULE_RECURRENCE_LABELS[row.recurrence]}
                        {' · '}agli baar {formatIstTime(row.next_run_at ?? row.run_at)}
                        {' · '}ab tak {row.run_count} baar chala
                      </p>
                      {row.last_result && (
                        <p className="text-neutral-400">Pichhli baar: {row.last_result}</p>
                      )}
                      {row.has_dangerous_step && (
                        <p className="text-amber-200">
                          Isme khatarnak kadam hai — samay aane par bhi pehle aapki pakki haan maangegi.
                        </p>
                      )}
                      {confirmId === `task:${row.id}`
                        ? (
                          <div className="flex flex-wrap gap-2 items-center">
                            <span>Pakka band kar doon? Phir samay par nahi chalega.</span>
                            <button type="button" disabled={busy}
                              className="underline text-rose-300 disabled:opacity-40"
                              onClick={() => void cancelTask(row)}>
                              Haan, pakka band karo
                            </button>
                            <button type="button" className="underline text-cyan-200"
                              onClick={() => setConfirmId('')}>
                              Rehne do
                            </button>
                          </div>
                        )
                        : (row.status === 'active' || row.status === 'paused') && (
                          <div className="flex flex-wrap gap-2">
                            <button type="button" disabled={busy}
                              className="underline text-cyan-200 disabled:opacity-40"
                              onClick={() => void toggleTask(row)}>
                              {row.status === 'paused' ? 'Phir chalu karo' : 'Abhi roko'}
                            </button>
                            <button type="button" disabled={busy}
                              className="underline text-rose-300 disabled:opacity-40"
                              onClick={() => { say('needs_input', `"${row.title}" band karne se pehle pakki haan chahiye — abhi kuch band nahi kiya hai.`); setConfirmId(`task:${row.id}`) }}>
                              Band karo
                            </button>
                          </div>
                        )}
                    </li>
                  ))}
                </ul>
              )}
          </div>
        </>
      )}
    </section>
  )
}
