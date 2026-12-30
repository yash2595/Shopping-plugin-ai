import React, { useEffect, useRef, useState } from 'react'
import { apiClient } from '../../services/apiClient.ts'
import { GROCERY_PANEL_NOTE, type GroceryItem, type GroceryPlan } from '../../utils/groceryList.ts'
import type { BrainRouteResponse } from '../../types/workflow.ts'

const rows = (items: GroceryItem[]) => (
  <ul className="list-disc pl-4 space-y-1">
    {items.map((item, index) => (
      <li key={`${item.key}-${index}`}>{item.name} — {item.qtyLabel}
        {item.note ? <span className="text-neutral-400"> ({item.note})</span> : null}
        {item.reason ? <span className="text-neutral-400"> ({item.reason})</span> : null}
      </li>
    ))}
  </ul>
)

/** Grocery list screen: Vaani ne dish/servings samjhe hon tabhi
 *  server se asal list aati hai. Ledger ke saath-saath yahan poori
 *  list dikhti hai; keemat/cart ka jhootha daava kabhi nahi.
 *  Nayi dish aaye to purani list turant hat-ti hai aur der se aaya
 *  purana jawab nayi list ko nahi badalta (stale guard). List na
 *  aaye to "Dobara koshish karo" se wahi maang phir jaati hai. */
export const GroceryListPanel: React.FC<{
  brainRoute?: BrainRouteResponse | null
  onLedger?: (phase: 'doing' | 'verified' | 'failed' | 'needs_input', message: string) => void
}> = ({ brainRoute, onLedger }) => {
  const [plan, setPlan] = useState<GroceryPlan | null>(null)
  const [status, setStatus] = useState('')
  const [failed, setFailed] = useState(false)
  const [retryNonce, setRetryNonce] = useState(0)
  const requested = useRef('')
  const requestSeq = useRef(0)
  const ledgerRef = useRef(onLedger)
  ledgerRef.current = onLedger
  const dish = brainRoute?.intent === 'grocery_recipe' ? brainRoute.slots?.dish : null
  const servingsRaw = brainRoute?.slots?.servings
  const servings = typeof servingsRaw === 'number' ? servingsRaw
    : typeof servingsRaw === 'string' ? Number(servingsRaw) : NaN
  const haveAtHome = brainRoute?.slots?.have_at_home || []
  const excluded = brainRoute?.slots?.excluded || []
  const cartRequested = brainRoute?.dangerous_action === 'add_to_cart'
  const requestKey = dish && Number.isInteger(servings)
    ? JSON.stringify([dish, servings, haveAtHome, excluded, cartRequested])
    : ''

  useEffect(() => {
    if (!dish || !Number.isInteger(servings) || servings < 1 || servings > 50) return
    const key = `${requestKey}#${retryNonce}`
    if (requested.current === key) return
    requested.current = key
    const seq = ++requestSeq.current
    // Nayi maang par purani list nahi dikhegi — wo purani dish ki thi.
    setPlan(null)
    setFailed(false)
    setStatus('Samagri ki list server se la rahi hoon…')
    ledgerRef.current?.('doing', 'Grocery list server ke recipe hisaab se ban rahi hai.')
    apiClient.groceryPlan({
      dish, servings,
      haveAtHome,
      excluded,
      cartRequested,
    }).then((result) => {
      if (seq !== requestSeq.current) return
      setPlan(result)
      setStatus(result.ok
        ? `${result.dishName || 'Recipe'} ki list taiyaar hai — ${result.shoppingList.length} cheezein leni hain.`
        : result.reason || 'Ye dish list me nahi hai, galat list nahi banaungi.')
      ledgerRef.current?.(result.ok ? 'verified' : 'needs_input',
        result.ok ? `Grocery list screen par hai: ${result.shoppingList.length} cheezein, keemat page saboot bina nahi.` : (result.reason || 'Grocery list nahi bani.'))
    }).catch((error) => {
      if (seq !== requestSeq.current) return
      setPlan(null)
      setFailed(true)
      setStatus(`List nahi aa payi — ${error instanceof Error ? error.message : 'server ka jawab nahi aaya'}. Nakli list nahi dikha rahi hoon.`)
      ledgerRef.current?.('failed', 'Grocery list server se nahi aayi, nakli list nahi dikhayi.')
    })
    // haveAtHome/excluded har render naye array ban sakte hain; asal
    // pehchan requestKey hai, isliye effect usi par bandha hai.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey, retryNonce])

  if (!dish && !plan && !failed) return null
  // Dish samjhi gayi par logo ki sankhya pakki nahi (0, 51, adhoori):
  // khaali panel ke badle wajah saaf dikhe, user atka na rahe.
  const servingsGalat = !!dish && (!Number.isInteger(servings) || servings < 1 || servings > 50)
  return (
    <section aria-label="Grocery samagri list" className="rounded-xl border border-lime-900 bg-lime-950/20 p-3 space-y-2 text-xs text-neutral-200 select-text">
      <h3 className="font-semibold text-lime-200">Grocery list{plan?.dishName ? ` — ${plan.dishName}` : ''}{plan?.servings ? ` (${plan.servings} logo ke liye)` : ''}</h3>
      {status && <p role="status" className="text-lime-100">{status}</p>}
      {servingsGalat && !plan && (
        <p role="status" className="text-amber-200">
          Kitne logo ke liye banana hai, ye pakka nahi hua — 1 se 50 ke beech ki sankhya bolo, phir samagri ki list banaungi. Galat andaze par list nahi banaungi.
        </p>
      )}
      {failed && (
        <button type="button" className="min-h-11 rounded-lg bg-lime-800 px-3 py-2 text-xs text-white"
          onClick={() => setRetryNonce((nonce) => nonce + 1)}>
          Dobara koshish karo
        </button>
      )}
      {plan?.ok && <>
        <p className="font-semibold">Lena hai:</p>
        {plan.shoppingList.length ? rows(plan.shoppingList) : <p>Sab kuch ghar me hai, kuch lena nahi hai.</p>}
        {plan.optionalList.length > 0 && <><p className="font-semibold">Chahein to (bina inke bhi banega):</p>{rows(plan.optionalList)}</>}
        {plan.removedHaveAtHome.length > 0 && <><p className="font-semibold">Ghar me hai, isliye hataya:</p>{rows(plan.removedHaveAtHome)}</>}
        {plan.removedExcluded.length > 0 && <><p className="font-semibold">Mana/allergy ki wajah se hataya:</p>{rows(plan.removedExcluded)}</>}
        {plan.whiteBox.map((line, index) => <p key={`${line}-${index}`} className="text-neutral-400">{line}</p>)}
        {plan.questions.map((line, index) => <p key={`${line}-${index}`} className="text-amber-200">{line}</p>)}
        {plan.cartProposal && <p className="text-amber-200">{plan.cartProposal.note}</p>}
      </>}
      {plan && !plan.ok && plan.knownDishes.length > 0 && (
        <p>Jo dish bana sakti hoon: {plan.knownDishes.join(', ')}.</p>
      )}
      <p className="text-neutral-400">{plan?.honestNote || GROCERY_PANEL_NOTE}</p>
    </section>
  )
}
