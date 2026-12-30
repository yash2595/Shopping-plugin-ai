/** Grocery list screen ka shuddh hissa: backend jawab normalize.
 * Keemat yahan kabhi nahi banti; cart sirf confirmation gate tak. */
export interface GroceryItem {
  key: string; name: string; qty: number; unit: string; qtyLabel: string
  optional: boolean; note: string | null; reason: string | null
}
export interface GroceryPlan {
  ok: boolean; dish: string | null; dishName: string | null; servings: number | null
  shoppingList: GroceryItem[]; optionalList: GroceryItem[]
  removedHaveAtHome: GroceryItem[]; removedExcluded: GroceryItem[]
  whiteBox: string[]; questions: string[]
  cartProposal: { requested: boolean; items: string[]; requiresConfirmation: true; executed: false; note: string } | null
  honestNote: string; reason: string | null; knownDishes: string[]
}
const text = (v: unknown, max = 300) => typeof v === 'string' ? v.trim().slice(0, max) : ''
const texts = (v: unknown, max = 12) => Array.isArray(v)
  ? v.map((x) => text(x, 500)).filter(Boolean).slice(0, max) : []
function items(v: unknown): GroceryItem[] {
  if (!Array.isArray(v)) return []
  return v.slice(0, 60).flatMap((raw) => {
    if (!raw || typeof raw !== 'object') return []
    const row = raw as Record<string, unknown>
    const key = text(row.key, 80), name = text(row.name, 160)
    const qty = typeof row.qty === 'number' && Number.isFinite(row.qty) && row.qty >= 0 ? row.qty : null
    if (!key || !name || qty === null) return []
    return [{
      key, name, qty, unit: text(row.unit, 30),
      qtyLabel: text(row.qty_label, 80) || `${qty} ${text(row.unit, 30)}`.trim(),
      optional: row.optional === true,
      note: text(row.note) || null, reason: text(row.reason) || null,
    }]
  })
}
export function normalizeGroceryPlan(value: unknown): GroceryPlan | null {
  if (!value || typeof value !== 'object') return null
  const row = value as Record<string, unknown>
  if (typeof row.ok !== 'boolean' || row.cart_added !== false || row.payment_done !== false) return null
  const proposal = row.cart_proposal && typeof row.cart_proposal === 'object'
    ? row.cart_proposal as Record<string, unknown> : null
  return {
    ok: row.ok,
    dish: text(row.dish, 60) || null,
    dishName: text(row.dish_name, 160) || null,
    servings: Number.isInteger(row.servings) ? row.servings as number : null,
    shoppingList: items(row.shopping_list),
    optionalList: items(row.optional_list),
    removedHaveAtHome: items(row.removed_have_at_home),
    removedExcluded: items(row.removed_excluded),
    whiteBox: texts(row.white_box), questions: texts(row.questions, 6),
    cartProposal: proposal ? {
      requested: proposal.requested === true,
      items: texts(proposal.items, 60),
      requiresConfirmation: true, executed: false,
      note: text(proposal.note, 600),
    } : null,
    honestNote: text(row.honest_note, 600),
    reason: text(row.reason, 600) || null,
    knownDishes: texts(row.known_dishes, 40),
  }
}
export const GROCERY_PANEL_NOTE =
  'Samagri aur matra backend recipe hisaab se hai. Keemat dukaan ke page par mile tabhi dikhegi; cart me dalna pakki haan ke baad hi hoga, kharidna aap khud karenge.'
