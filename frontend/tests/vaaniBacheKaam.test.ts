import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { normalizeGroceryPlan, GROCERY_PANEL_NOTE } from '../src/utils/groceryList.ts'
import { detectWakeWord, WAKE_WORD_NOTE } from '../src/utils/wakeWord.ts'
import {
  BUYER_FEEDBACK_ROUTE, buyerFeedbackFromRecords, buyerFeedbackCorrection,
  offersFromMarketResult,
} from '../src/utils/buyerGuide.ts'
import { createTabWork, planTabGroup } from '../src/utils/multiTab.ts'
import { extractShoppingListings, retailerProfile } from '../src/utils/offerExtractor.ts'
import type { MarketResult } from '../src/types/assistant.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')

test('grocery plan normalize: list, gate, nakli jawab reject', () => {
  const plan = normalizeGroceryPlan({
    ok: true, dish: 'veg_biryani', dish_name: 'Veg Biryani', servings: 4,
    shopping_list: [{ key: 'basmati_chawal', name: 'Basmati chawal', qty: 500, unit: 'g', qty_label: '500 gram', optional: false }],
    optional_list: [], removed_have_at_home: [], removed_excluded: [],
    white_box: ['matra andaza hai'], questions: [],
    cart_proposal: { requested: true, items: ['basmati_chawal'], requires_confirmation: true, executed: false, note: 'pakki haan ke baad' },
    honest_note: 'keemat page saboot bina nahi', cart_added: false, payment_done: false,
  })
  assert.equal(plan?.shoppingList[0].qtyLabel, '500 gram')
  assert.equal(plan?.cartProposal?.executed, false)
  assert.equal(normalizeGroceryPlan({ ok: true, cart_added: true, payment_done: false }), null)
  assert.equal(normalizeGroceryPlan(null), null)
  assert.match(GROCERY_PANEL_NOTE, /pakki haan/)
  assert.match(src('src/components/saarthi/GroceryListPanel.tsx'), /Grocery list/)
  assert.match(src('src/components/saarthi/SaarthiPanel.tsx'), /GroceryListPanel/)
})

test('wake word: shuruaat me naam tabhi jage, galat jagna roke', () => {
  assert.equal(detectWakeWord('Vaani, ghadi dikhao').wake, true)
  assert.equal(detectWakeWord('Vaani, ghadi dikhao').command, 'ghadi dikhao')
  assert.equal(detectWakeWord('वाणी, घड़ी दिखाओ').wake, true)
  assert.equal(detectWakeWord('usne Vaani ko bulaya').wake, false)
  assert.equal(detectWakeWord('vaani').wake, true)
  assert.equal(detectWakeWord('Vaani suno', { confidence: 0.3 }).wake, false)
  assert.equal(detectWakeWord('Vaani suno', { now: 2000, lastWakeAt: 1000 }).wake, false)
  assert.equal(detectWakeWord('kuch aur bolo').wake, false)
  assert.match(WAKE_WORD_NOTE, /band rehta hai/)
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /Wake word Vaani on karo/)
  assert.match(panel, /detectWakeWord/)
})

test('buyer rating page saboot se, feedback server record se wapas', () => {
  const result = {
    unverified_listings: [{
      store_id: 'amazon', verification: 'identity_unverified',
      listing: {
        url: 'https://www.amazon.in/dp/B012345678', title: 'Ghadi A', price: '9000',
        currency: 'INR', observed_at: '2026-12-29T00:00:00Z', rating: 4.3, rating_count: 1200,
      },
    }],
  } as unknown as MarketResult
  const { offers } = offersFromMarketResult(result)
  assert.equal(offers[0].rating, 4.3)
  assert.equal(offers[0].ratingCount, 1200)
  // Backend BrainRoute enum me 'buyer_guide' nahi hai — route
  // 'general' jata hai, pehchan correction ke prefix se hoti hai.
  assert.equal(BUYER_FEEDBACK_ROUTE, 'general')
  assert.equal(buyerFeedbackCorrection('Ghadi A', 'more_like_this'),
    'buyer_guide:more_like_this:Ghadi A')
  const feedback = buyerFeedbackFromRecords([
    { route: 'general', correction: buyerFeedbackCorrection('Ghadi A', 'more_like_this') },
    { route: 'general', correction: 'not_interested:Ghadi A' },
    { route: 'shopping', correction: buyerFeedbackCorrection('Ghadi C', 'not_interested') },
    { route: 'general', correction: buyerFeedbackCorrection('Ghadi B', 'not_interested') },
  ])
  assert.deepEqual(feedback.moreLikeThis, ['Ghadi A'])
  assert.deepEqual(feedback.notInterested, ['Ghadi B'])
  assert.match(src('src/components/saarthi/BuyerGuidePanel.tsx'), /saveBuyerFeedback/)
  assert.match(src('src/components/saarthi/BuyerGuidePanel.tsx'), /Server par save nahi ho paya/)
})

test('listing rating sirf JSON-LD aggregateRating se', () => {
  const profile = retailerProfile('https://www.bigbasket.com/ps/?q=rice')
  const doc = {
    querySelectorAll: (selector: string) => selector.includes('ld+json') ? [{
      textContent: JSON.stringify({
        '@type': 'Product', name: 'Basmati Rice 1kg',
        url: 'https://www.bigbasket.com/pd/123/basmati-rice/',
        offers: { '@type': 'Offer', price: '145', priceCurrency: 'INR', url: 'https://www.bigbasket.com/pd/123/basmati-rice/' },
        aggregateRating: { '@type': 'AggregateRating', ratingValue: '4.4', reviewCount: '321' },
      }),
    }] : [],
  }
  const items = extractShoppingListings(doc as never, 'https://www.bigbasket.com/ps/?q=rice', profile)
  assert.equal(items.length, 1)
  assert.equal(items[0].rating, 4.4)
  assert.equal(items[0].rating_count, 321)
})

test('tab group plan: band tab aur ek tab par mana', () => {
  const state = createTabWork([
    { id: '1', title: 'Amazon', url: 'https://www.amazon.in/', isActive: true },
    { id: '2', title: 'Flipkart', url: 'https://www.flipkart.com/', isActive: false },
  ])
  const planned = planTabGroup(state, ['1', '2', '2'])
  assert.equal(planned.ok, true)
  if (planned.ok) assert.deepEqual(planned.plan.tabIds, ['1', '2'])
  assert.equal(planTabGroup(state, ['1']).ok, false)
  assert.equal(planTabGroup(state, ['1', '99']).ok, false)
  assert.match(src('extension/package.mjs'), /tabGroups/)
  assert.match(src('extension/worker.ts'), /groupTabs/)
  assert.match(src('extension/worker.ts'), /tabs\.group/)
})
