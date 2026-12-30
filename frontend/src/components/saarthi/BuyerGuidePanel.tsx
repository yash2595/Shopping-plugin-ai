import React, { useEffect, useMemo, useRef, useState } from 'react'
import { apiClient } from '../../services/apiClient.ts'
import type { MarketResult } from '../../types/assistant.ts'
import { safeConversationUrl } from '../../utils/browserConversation.ts'
import {
  BUYER_GUIDE_FEEDBACK_NOTE,
  applyBuyerFeedback,
  buildBuyerGuide,
  offersFromMarketResult,
  type BuyerGuideFeedback,
  type BuyerGuidePick,
} from '../../utils/buyerGuide.ts'

interface BuyerGuidePanelProps {
  marketResult?: MarketResult | null
  /** Samjhi hui zaroorat (budget/category) — na ho to guide sawaal poochhegi, guess nahi karegi. */
  category?: string | null
  budgetMax?: number | null
}

const priceLabel = (pick: BuyerGuidePick) =>
  pick.currency === 'INR' ? `₹${pick.price.toLocaleString('en-IN')}` : `${pick.currency} ${pick.price.toLocaleString('en-IN')}`

/**
 * Buyer guide (parity C5/C6/C7): top picks wajah ke saath, trade-off,
 * tulna table, saboot/source link, keemat badal sakti hai chetaavni,
 * "pasand nahi / aisa aur dikhao" feedback. Data sirf page/backend
 * saboot se; khaali ho to imaandaar khaali haalat, nakli pick kabhi nahi.
 */
export const BuyerGuidePanel: React.FC<BuyerGuidePanelProps> = ({ marketResult, category, budgetMax }) => {
  const [feedback, setFeedback] = useState<BuyerGuideFeedback>({ notInterested: [], moreLikeThis: [] })
  const [feedbackStatus, setFeedbackStatus] = useState('')
  const loadedFeedback = useRef(false)
  // Server par save ki hui pasand wapas lao; na mile to screen wali
  // haalat hi rahegi, nakli "save hai" kabhi nahi bolenge.
  useEffect(() => {
    if (loadedFeedback.current) return
    loadedFeedback.current = true
    apiClient.loadBuyerFeedback().then((saved) => {
      if (saved.notInterested.length || saved.moreLikeThis.length) {
        setFeedback(saved)
        setFeedbackStatus('Server par save ki hui pasand wapas la di hai.')
      }
    }).catch(() => { /* account/backend na ho to imaandaar khaali haalat */ })
  }, [])

  const guide = useMemo(() => {
    const { offers, skippedWithoutEvidence } = offersFromMarketResult(marketResult)
    return buildBuyerGuide(
      { category: category ?? marketResult?.discovery?.query ?? null, budgetMax: budgetMax ?? null },
      offers,
      feedback,
      skippedWithoutEvidence,
    )
  }, [marketResult, category, budgetMax, feedback])

  const giveFeedback = (pick: BuyerGuidePick, kind: 'not_interested' | 'more_like_this') => {
    setFeedback((current) => applyBuyerFeedback(current, pick.title, kind))
    const base = kind === 'not_interested'
      ? `“${pick.title}” hata diya.`
      : `Samajh gayi, “${pick.title}” jaisa aur upar rakhungi.`
    setFeedbackStatus(`${base} Server par save kar rahi hoon…`)
    apiClient.saveBuyerFeedback(pick.title, kind).then(() => {
      setFeedbackStatus(`${base} Server par save ho gaya, agli baar bhi yaad rahega.`)
    }).catch(() => {
      setFeedbackStatus(`${base} Server par save nahi ho paya — ye pasand abhi isi screen par hai, page band karne par mit jayegi. ${BUYER_GUIDE_FEEDBACK_NOTE}`)
    })
  }

  return (
    <section aria-label="Kharidne ki guide" className="rounded-xl border border-emerald-900 bg-emerald-950/20 p-3 space-y-3 text-xs text-neutral-200 select-text">
      <div>
        <h3 className="font-semibold text-emerald-200">Kharidne ki guide — saboot ke saath</h3>
        <p className="mt-1 text-amber-200">{guide.honestNote}</p>
        <p className="mt-1 text-neutral-400">{guide.checkoutNote}</p>
      </div>

      {guide.questions.length > 0 && (
        <div aria-label="Guide ke liye zaroori sawaal" className="space-y-1">
          <p className="font-semibold text-neutral-200">Sahi salah ke liye ye batao:</p>
          <ul className="list-disc pl-4">
            {guide.questions.map((question) => <li key={question}>{question}</li>)}
          </ul>
        </div>
      )}

      {guide.allOptions.length === 0
        ? (
          <p className="text-neutral-300">
            Abhi guide banane layak saboot wala option nahi hai. Pehle bolo kya kharidna hai —
            dukaan ke page se keemat aur saboot milega tabhi top picks dikhaungi, andaze se kuch nahi banaungi.
            {guide.skippedWithoutEvidence > 0 && ` (${guide.skippedWithoutEvidence} option bina pakki keemat/saboot ke bahar rakhe hain.)`}
          </p>
        )
        : (
          <>
            <div aria-label="Sabse ache options" className="space-y-2">
              <p className="font-semibold text-neutral-200">Sabse ache options (wajah ke saath):</p>
              {guide.topPicks.map((pick, index) => (
                <article key={`${pick.title}-${pick.sourceUrl ?? index}`} className="rounded-lg bg-neutral-950/70 p-2 space-y-1">
                  <p className="font-semibold text-white">{index + 1}. {pick.title} · {priceLabel(pick)}{pick.storeLabel ? ` · ${pick.storeLabel}` : ''}</p>
                  {pick.rating !== null && <p>Page par rating: {pick.rating}/5{pick.ratingCount ? ` (${pick.ratingCount} ratings)` : ''}</p>}
                  <ul className="list-disc pl-4">
                    {pick.reasons.map((reason) => <li key={reason}>{reason}</li>)}
                  </ul>
                  {pick.observedAt && <p className="text-neutral-400">Keemat check ki thi: {new Date(pick.observedAt).toLocaleString('en-IN')}</p>}
                  <div className="flex flex-wrap gap-3">
                    {pick.sourceUrl && safeConversationUrl(pick.sourceUrl) === pick.sourceUrl
                      ? <a href={pick.sourceUrl} target="_blank" rel="noreferrer" className="underline text-cyan-200">Saboot wala page dekho</a>
                      : <span className="text-neutral-400">Saboot ka link suraksha jaanch me nahi aaya, isliye link nahi diya.</span>}
                    <button type="button" className="underline text-rose-300" onClick={() => giveFeedback(pick, 'not_interested')}>
                      Pasand nahi
                    </button>
                    <button type="button" className="underline text-emerald-300" onClick={() => giveFeedback(pick, 'more_like_this')}>
                      Aisa aur dikhao
                    </button>
                  </div>
                </article>
              ))}
            </div>

            <p><span className="font-semibold text-neutral-200">Trade-off: </span>{guide.tradeoffs}</p>

            {guide.allOptions.length > 1 && (
              <div className="overflow-x-auto" aria-label="Options ki tulna">
                <table className="w-full text-left">
                  <thead>
                    <tr>
                      <th className="p-1">Option</th>
                      <th className="p-1">Keemat (page saboot)</th>
                      <th className="p-1">Rating</th>
                      <th className="p-1">Dukaan</th>
                      <th className="p-1">Saboot</th>
                    </tr>
                  </thead>
                  <tbody>
                    {guide.allOptions.map((pick, index) => (
                      <tr key={`${pick.title}-row-${index}`} className="border-t border-neutral-800">
                        <td className="p-1">{pick.title}</td>
                        <td className="p-1">{priceLabel(pick)}</td>
                        <td className="p-1">{pick.rating !== null ? `${pick.rating}/5${pick.ratingCount ? ` (${pick.ratingCount})` : ''}` : 'Page par nahi mili'}</td>
                        <td className="p-1">{pick.storeLabel ?? 'Pata nahi'}</td>
                        <td className="p-1">
                          {pick.sourceUrl && safeConversationUrl(pick.sourceUrl) === pick.sourceUrl
                            ? <a href={pick.sourceUrl} target="_blank" rel="noreferrer" className="underline text-cyan-200">Page dekho</a>
                            : 'Link jaanch me nahi aaya'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {guide.skippedWithoutEvidence > 0 && (
              <p className="text-neutral-400">{guide.skippedWithoutEvidence} option bina pakki keemat/saboot ke guide se bahar rakhe hain.</p>
            )}
          </>
        )}
      {feedbackStatus && <p role="status" className="text-cyan-200">{feedbackStatus}</p>}
    </section>
  )
}
