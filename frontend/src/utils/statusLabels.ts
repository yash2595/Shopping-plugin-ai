/**
 * Screen par dikhne wali haalat ke plain Hinglish naam.
 * Andar ka code English enum rakhta hai, par pehli baar dekhne wale ko
 * "executing / needs_input / partial" jaisa raw shabd kabhi nahi dikhna
 * chahiye. Anjaan haalat par andaza nahi — saaf bol do ki haalat pakki nahi.
 */

const LABELS: Record<string, string> = {
  // Vaani ki apni haalat
  idle: 'Taiyaar hoon',
  listening: 'Sun rahi hoon',
  processing: 'Samajh rahi hoon',
  executing: 'Kaam kar rahi hoon',
  completed: 'Ho gaya, check kar liya',
  complete: 'Ho gaya, check kar liya',
  failed: 'Nahi ho paya',
  error: 'Nahi ho paya',
  // Step / plan ki haalat
  pending: 'Baaki hai',
  running: 'Chal raha hai',
  planned: 'Plan taiyaar hai',
  paused: 'Ruka hua hai',
  cancelled: 'Band kar diya',
  unknown: 'Pakka nahi hai',
  // Shopping khoj ki haalat
  searching: 'Dhoondh rahi hoon',
  partial: 'Kuch mila, kuch baaki hai',
  blocked: 'Ruk gaya hai',
  timed_out: 'Samay khatm ho gaya',
  needs_input: 'Aapse poochhna hai',
  ready_for_search: 'Khojne ke liye taiyaar',
  ready_to_navigate: 'Page kholne ke liye taiyaar',
  awaiting_browser: 'Browser ka intezaar hai',
  working: 'Kaam chal raha hai',
  chat: 'Baat-cheet',
  no_evidence: 'Saboot nahi mila',
  answered: 'Jawab mil gaya',
  // Dukaan ki haalat (backend se aati hai)
  searched: 'Dekh liya',
  checked: 'Dekh liya',
  unavailable: 'Abhi uplabdh nahi',
  not_checked: 'Abhi dekha nahi',
  skipped: 'Chhod diya',
  opened: 'Khul gaya',
}

export function statusLabel(status: string | null | undefined): string {
  if (!status) return 'Haalat pakki nahi hai'
  return LABELS[status.trim().toLowerCase()] ?? 'Haalat pakki nahi hai'
}

/** Step ke kaam ka plain naam (navigate/click jaisa raw shabd nahi). */
const ACTION_LABELS: Record<string, string> = {
  navigate: 'Page khola',
  open_result: 'Result khola',
  open_offer: 'Offer khola',
  scroll: 'Page ghumaya',
  scroll_to_reviews: 'Reviews tak gaya',
  highlight_spec: 'Detail dikhayi',
  switch: 'Tab badla',
  back: 'Peeche gaya',
  forward: 'Aage gaya',
  reload: 'Page dobara load kiya',
  search: 'Khoja',
  prepare: 'Taiyaari ki',
  review: 'Jaanch ki',
  capture: 'Page padha',
  extract: 'Jaankari nikali',
  click: 'Click kiya',
  type: 'Likha',
}

export function actionLabel(action: string | null | undefined): string {
  if (!action) return 'Kaam'
  return ACTION_LABELS[action.trim().toLowerCase()] ?? 'Kaam'
}
