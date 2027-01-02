import React, { useEffect, useRef, useState } from 'react'
import { apiClient } from '../../services/apiClient'
import type {
  CouponAnalysisResult, CouponDiscountType, CouponInput,
  FormSession, FormTemplate, PriceAlertResult, PriceGuardianResult,
  ReviewTrustInput, ReviewTrustResult, TrustSignal, UniqueClient, UniqueSection,
} from '../../types/unique.ts'
import {
  COUPON_CONFIRM_PHRASE, FALLBACK_CONFIRM_PHRASE, UNIQUE_SECTION_LABELS,
  adviceLabel, certaintyLabel, confirmationMatches, couponGateMessage,
  couponGateNext, couponStatusLabel, formatRupee, maskSensitiveValue,
  parsePastedReviews, trustLevelLabel, uniqueErrorMessage,
  validateCouponRequest, validateReviews,
  type CouponGateStage, type FormConfirmStage,
} from '../../utils/uniqueSaarthi.ts'
import type { PageFormField, PageFormRead } from '../../utils/pageActions.ts'
import {
  chakkarDisplayValue, confirmChakkarAnswer, currentChakkarField,
  hinglishQuestion, isStopPhrase, markChakkarFilled, proposeChakkarAnswer,
  rejectChakkarAnswer, skipChakkarField, startChakkar, stopChakkar,
  type ChakkarState,
} from '../../utils/formChakkar.ts'

/** Page wala form padhne/bharne ka raasta (App electron/extension se deta hai). */
export interface PageFormHost {
  readForm: () => Promise<PageFormRead>
  fillField: (field: PageFormField, value: string) =>
    Promise<{ filled: boolean; verified: boolean; message: string }>
}

export interface UniqueSaarthiPanelProps {
  /** Brain/rules ne kaunsa hissa kholna hai; nonce badle to focus wahi jayega. */
  openSection?: UniqueSection | null
  openNonce?: number
  /** Page se capture kiye reviews (consent ke saath hi aate hain). */
  capturedReviews?: ReviewTrustInput[]
  /** Page se capture hue coupon (consent ke saath hi aate hain). */
  capturedCoupons?: CouponInput[]
  initialCartAmount?: string
  initialListingId?: string
  analysisConsent?: boolean
  /** Test/fixture backend jodne ke liye; asal me apiClient chalta hai. */
  client?: UniqueClient
  /** Page par khula form padhna/bharna; na ho to imaandaar seema dikhegi. */
  pageFormHost?: PageFormHost | null
  /** White-box ledger: phase + Hinglish message. PII kabhi nahi jata. */
  onLedger?: (phase: 'heard' | 'understood' | 'doing' | 'verified' | 'failed' | 'needs_input', message: string) => void
}

const bigButton = 'min-h-11 rounded-lg bg-cyan-800 px-4 py-2 text-base font-semibold text-white disabled:opacity-40'
const plainButton = 'min-h-11 rounded-lg border border-neutral-600 px-4 py-2 text-base text-neutral-100 disabled:opacity-40'
const inputClass = 'w-full rounded-lg border border-neutral-600 bg-neutral-900 px-3 py-2 text-base text-neutral-50'

const SignalList: React.FC<{ signals: TrustSignal[] }> = ({ signals }) => {
  const pakka = signals.filter((signal) => signal.certainty === 'pakka')
  const shak = signals.filter((signal) => signal.certainty === 'shak')
  const group = (title: string, rows: TrustSignal[], className: string) => rows.length > 0 && (
    <div className="space-y-1.5">
      <p className={`font-semibold ${className}`}>{title}</p>
      <ul className="space-y-1.5">
        {rows.map((signal, index) => (
          <li key={`${signal.label}-${index}`} className="rounded-lg border border-neutral-700 p-2">
            <span className={className}>{certaintyLabel(signal.certainty)}: </span>
            <span>{signal.label}</span>
            {signal.evidence && <span className="block text-neutral-300">Saboot: {signal.evidence}</span>}
          </li>
        ))}
      </ul>
    </div>
  )
  return (
    <div className="space-y-3">
      {group('Pakke sanket', pakka, 'text-rose-200')}
      {group('Shak wale sanket', shak, 'text-amber-200')}
      {!signals.length && <p className="text-neutral-300">Koi khaas sanket nahi mila.</p>}
    </div>
  )
}

/**
 * Vaani ki khaas madad ke teen hisse plain naam se. Har hisse ke neeche ek line
 * maksad. Izaazat band ho to kuch backend nahi jata aur wajah saaf dikhti
 * hai. Backend na jude to imaandaar "abhi juda nahi" — nakli result kabhi
 * nahi. Form ki PII summary me masked hi dikhti hai, ledger me kabhi nahi.
 */
export const UniqueSaarthiPanel: React.FC<UniqueSaarthiPanelProps> = ({
  openSection = null,
  openNonce = 0,
  capturedReviews = [],
  capturedCoupons = [],
  initialCartAmount = '',
  initialListingId = '',
  analysisConsent = false,
  client = apiClient,
  pageFormHost = null,
  onLedger,
}) => {
  const headingRefs = useRef<Partial<Record<UniqueSection, HTMLHeadingElement | null>>>({})
  useEffect(() => {
    if (openSection && openNonce > 0) {
      headingRefs.current[openSection]?.focus()
      headingRefs.current[openSection]?.scrollIntoView({ block: 'start' })
    }
  }, [openSection, openNonce])

  const noConsent = 'Pehle upar analysis ki izaazat on karo — tabhi ye jaankari backend jayegi. Abhi kuch bheja nahi gaya hai.'

  /* ---- Review par bharosa ---- */
  const [pasteText, setPasteText] = useState('')
  const [reviewBusy, setReviewBusy] = useState(false)
  const [reviewResult, setReviewResult] = useState<ReviewTrustResult | null>(null)
  const [reviewStatus, setReviewStatus] = useState('')
  const [reviewError, setReviewError] = useState('')

  const runReviewTrust = async (reviews: ReviewTrustInput[], sourceLabel: string) => {
    if (reviewBusy) return
    if (!analysisConsent) { setReviewError(noConsent); return }
    const problem = validateReviews(reviews)
    if (problem) { setReviewError(problem); return }
    setReviewBusy(true); setReviewError(''); setReviewResult(null)
    setReviewStatus(`${sourceLabel} ke ${reviews.length} reviews ki bharosa-jaanch kar rahi hoon…`)
    onLedger?.('doing', `Review par bharosa: ${sourceLabel} ke ${reviews.length} reviews backend ko jaanch ke liye bheje.`)
    try {
      const result = await client.reviewTrust(reviews)
      setReviewResult(result)
      setReviewStatus(result.spokenText || 'Jaanch ho gayi, result neeche hai.')
      onLedger?.('verified', `Review jaanch ho gayi — ${trustLevelLabel(result.trustLevel)}${result.trustScore !== null ? `, score ${result.trustScore}/100` : ''}. Sanket saboot ke saath panel me dikh rahe hain.`)
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Review jaanch')
      setReviewError(message); setReviewStatus('')
      onLedger?.('failed', message)
    } finally { setReviewBusy(false) }
  }

  const runPasted = () => {
    const parsed = parsePastedReviews(pasteText)
    if (parsed.skipped > 0 && parsed.reviews.length > 0) {
      setReviewStatus(`${parsed.skipped} line bina rating ke chhod di — rating guess nahi ki. Baaki ${parsed.reviews.length} reviews jaanch rahi hoon…`)
    }
    void runReviewTrust(parsed.reviews, 'Paste kiye')
  }

  /* ---- Daam ka rakshak ---- */
  const [listingId, setListingId] = useState(initialListingId)
  const [targetPrice, setTargetPrice] = useState('')
  const [priceBusy, setPriceBusy] = useState(false)
  const [alertBusy, setAlertBusy] = useState(false)
  const [guardian, setGuardian] = useState<PriceGuardianResult | null>(null)
  const [alertResult, setAlertResult] = useState<PriceAlertResult | null>(null)
  const [priceStatus, setPriceStatus] = useState('')
  const [priceError, setPriceError] = useState('')

  const runGuardian = async () => {
    if (priceBusy) return
    if (!analysisConsent) { setPriceError(noConsent); return }
    if (!listingId.trim()) { setPriceError('Pehle listing ki id likho. Kuch bheja nahi gaya.'); return }
    setPriceBusy(true); setPriceError(''); setGuardian(null); setAlertResult(null)
    setPriceStatus('Purana daam dekh kar salah la rahi hoon…')
    onLedger?.('doing', 'Daam ka rakshak: listing ka purana daam aur salah backend se maangi.')
    try {
      const result = await client.priceGuardian(listingId.trim())
      setGuardian(result)
      setPriceStatus(result.spokenText || adviceLabel(result.advice))
      onLedger?.('verified', `Daam ki salah mil gayi — ${adviceLabel(result.advice)}. Wajah aur purana daam panel me hai.`)
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Daam ki salah')
      setPriceError(message); setPriceStatus('')
      onLedger?.('failed', message)
    } finally { setPriceBusy(false) }
  }

  const inFlightRef = useRef(new Set<string>())
  const runAlert = async () => {
    if (alertBusy || inFlightRef.current.has('alert')) return
    if (!analysisConsent) { setPriceError(noConsent); return }
    const target = Number(targetPrice.replace(/[₹,\s]/g, ''))
    if (!listingId.trim() || !Number.isFinite(target) || target <= 0) {
      setPriceError('Listing ki id aur 0 se bada alert-daam likho. Alert nahi laga hai.')
      return
    }
    inFlightRef.current.add('alert')
    setAlertBusy(true); setPriceError(''); setAlertResult(null)
    setPriceStatus('Daam ka alert laga rahi hoon…')
    onLedger?.('doing', `Daam ka rakshak: ${formatRupee(target)} par alert lagane ko kaha.`)
    try {
      const result = await client.createPriceGuardianAlert(listingId.trim(), target)
      setAlertResult(result)
      const message = result.message || (result.duplicate
        ? 'Ye alert pehle se laga hai, dusra nahi banaya.'
        : result.created ? 'Alert lag gaya.' : 'Alert ki haalat pakki nahi hai.')
      setPriceStatus(message)
      onLedger?.(result.created || result.duplicate ? 'verified' : 'failed', `Daam alert: ${message}`)
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Daam ka alert')
      setPriceError(message); setPriceStatus('')
      onLedger?.('failed', message)
    } finally { inFlightRef.current.delete('alert'); setAlertBusy(false) }
  }

  /* ---- Coupon ka hisaab ---- */
  const [cartAmount, setCartAmount] = useState(initialCartAmount)
  const [couponList, setCouponList] = useState<CouponInput[]>(capturedCoupons)
  const [couponCode, setCouponCode] = useState('')
  const [couponType, setCouponType] = useState<CouponDiscountType>('percent')
  const [couponValue, setCouponValue] = useState('')
  const [couponValuePercent, setCouponValuePercent] = useState(true)
  const [couponMin, setCouponMin] = useState('')
  const [couponCap, setCouponCap] = useState('')
  const [couponExpiry, setCouponExpiry] = useState('')
  const [couponBank, setCouponBank] = useState('')
  const [couponTerms, setCouponTerms] = useState('')
  const [couponBusy, setCouponBusy] = useState(false)
  const [couponResult, setCouponResult] = useState<CouponAnalysisResult | null>(null)
  const [couponStatus, setCouponStatus] = useState('')
  const [couponError, setCouponError] = useState('')
  const [gateStage, setGateStage] = useState<CouponGateStage>('summary')
  const [gatePhrase, setGatePhrase] = useState('')

  const parseAmount = (raw: string): number | undefined => {
    const value = Number(raw.replace(/[₹,\s]/g, ''))
    return raw.trim() && Number.isFinite(value) && value >= 0 ? value : undefined
  }

  const addCoupon = () => {
    const value = parseAmount(couponValue)
    const candidate: CouponInput = {
      ...(couponCode.trim() ? { code: couponCode.trim() } : {}),
      discountType: couponType,
      value: value ?? 0,
      valueIsPercent: couponType === 'percent' ? true
        : couponType === 'flat' ? false : couponValuePercent,
      ...(parseAmount(couponMin) !== undefined
        ? { minOrderAmount: parseAmount(couponMin) } : {}),
      ...(parseAmount(couponCap) !== undefined
        ? { maxDiscountCap: parseAmount(couponCap) } : {}),
      ...(couponExpiry.trim() ? { expiryText: couponExpiry.trim() } : {}),
      ...(couponBank.trim() ? { bankCardCondition: couponBank.trim() } : {}),
      ...(couponTerms.trim() ? { termsText: couponTerms.trim() } : {}),
      source: 'aapne panel me likha',
    }
    const problem = validateCouponRequest(1, [candidate])
    if (problem) { setCouponError(problem); return }
    setCouponError('')
    setCouponList((list) => [...list, candidate])
    setCouponCode(''); setCouponValue(''); setCouponMin(''); setCouponCap('')
    setCouponExpiry(''); setCouponBank(''); setCouponTerms('')
    setCouponResult(null); setGateStage('summary'); setGatePhrase('')
    setCouponStatus('Coupon list me jud gaya. Cart ka amount likh kar hisaab karo — coupon abhi laga nahi hai.')
  }

  const runCouponAnalysis = async () => {
    if (couponBusy) return
    if (!analysisConsent) { setCouponError(noConsent); return }
    const cart = parseAmount(cartAmount) ?? 0
    const problem = validateCouponRequest(cart, couponList)
    if (problem) { setCouponError(problem); return }
    setCouponBusy(true); setCouponError(''); setCouponResult(null)
    setGateStage('summary'); setGatePhrase('')
    setCouponStatus(`${couponList.length} coupon ka hisaab ${formatRupee(cart)} ke cart par kar rahi hoon…`)
    onLedger?.('doing', `Coupon ka hisaab: ${couponList.length} coupon, cart ${formatRupee(cart)} — backend ko hisaab ke liye bheja. Coupon lagaya nahi hai.`)
    try {
      const result = await client.couponAnalysis(cart, couponList)
      setCouponResult(result)
      setCouponStatus(result.spokenText || result.bestReason
        || 'Hisaab ho gaya, har coupon ki baat neeche hai.')
      onLedger?.('verified', result.bestCode
        ? `Coupon hisaab ho gaya — sabse accha ${result.bestCode}. Lagana confirmation gate ke baad hi, wo bhi aap khud site par.`
        : 'Coupon hisaab ho gaya — koi coupon is cart par lagane layak nahi mila, wajah panel me hai.')
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Coupon hisaab')
      setCouponError(message); setCouponStatus('')
      onLedger?.('failed', message)
    } finally { setCouponBusy(false) }
  }

  const couponPhrase = couponResult?.applyProposal?.confirmationPhrase
    || COUPON_CONFIRM_PHRASE
  const advanceGate = () => {
    const proposal = couponResult?.applyProposal
    if (!proposal) return
    const next = couponGateNext(gateStage, gatePhrase, couponPhrase)
    if (gateStage === 'phrase' && next !== 'ready') {
      setCouponError('Bilkul wahi line bilkul waisa hi likho. Bina uske aage nahi badhungi — coupon laga nahi hai.')
      return
    }
    setCouponError('')
    setGateStage(next)
    onLedger?.(next === 'ready' ? 'verified' : 'needs_input',
      `Coupon gate: ${couponGateMessage(next, proposal.code)}`)
  }

  /* ---- Form bharne me madad: page wala form (asal raasta) ---- */
  const [chakkar, setChakkar] = useState<ChakkarState | null>(null)
  const [chakkarAnswer, setChakkarAnswer] = useState('')
  const [chakkarBusy, setChakkarBusy] = useState(false)
  const [chakkarStatus, setChakkarStatus] = useState('')
  const [chakkarError, setChakkarError] = useState('')
  const [backendSessionId, setBackendSessionId] = useState<string | null>(null)
  const chakkarField = chakkar ? currentChakkarField(chakkar) : null

  const readPageForm = async () => {
    if (chakkarBusy) return
    if (!analysisConsent) { setChakkarError(noConsent); return }
    if (!pageFormHost) {
      setChakkarError('Is jagah page padhna uplabdh nahi hai — desktop/extension me form wala page khol kar try karo. Kuch bhara nahi gaya.')
      return
    }
    setChakkarBusy(true); setChakkarError(''); setBackendSessionId(null)
    setChakkarStatus('Page par jo form hai, uske sawaal padh rahi hoon…')
    onLedger?.('doing', 'Form bharne me madad: page wala form padh rahi hoon — sirf sawaal, bhari hui jaankari nahi.')
    try {
      const form = await pageFormHost.readForm()
      if (!form.fields.length) {
        setChakkar(null)
        setChakkarStatus('')
        setChakkarError('Is page par bharne wala form nahi mila. Form wala page khol kar dobara try karo.')
        onLedger?.('failed', 'Page par form ke fields nahi mile — kuch bhara nahi gaya.')
        return
      }
      setChakkar(startChakkar(form.fields))
      setChakkarAnswer('')
      onLedger?.('verified', `Page se ${form.fields.length} form sawaal padh liye. Ek-ek karke poochhungi, haan bina page par kuch nahi bharungi.`)
      // Backend ko fields bhejkar generic session — na bane to imaandaar
      // sach, page-chakkar local chalega, nakli session ka daava nahi.
      try {
        const backendSession = await client.startPageFormSession(
          form.fields.map((field) => ({
            field_id: field.field_key, label: field.label,
            input_type: field.input_type, required: field.required,
            options: field.options.map((option) => option.label), help: field.help,
          })), form.url)
        setBackendSessionId(backendSession.id)
        setChakkarStatus(`Page se ${form.fields.length} sawaal mile aur backend session bhi ban gaya. Pehla sawaal neeche hai.`)
      } catch (error) {
        setChakkarStatus(`Page se ${form.fields.length} sawaal mile. Server par form ka record nahi bana (${uniqueErrorMessage(error, 'Server par form record')}) — bharna yahin page par hoga, record server par nahi jayega.`)
        onLedger?.('failed', 'Backend form session nahi bana — page par bharna local chalega, ye baat saaf bata di hai.')
      }
    } catch (error) {
      const message = error instanceof Error ? error.message : 'Page padhna nahi ho paya.'
      setChakkarError(`Form padhna nahi ho paya — ${message} Kuch bhara nahi gaya.`)
      setChakkarStatus('')
      onLedger?.('failed', `Page form padhna nahi ho paya — ${message}`)
    } finally { setChakkarBusy(false) }
  }

  const proposeAnswer = (raw: string) => {
    if (!chakkar || chakkarBusy) return
    if (isStopPhrase(raw)) { stopChakkarNow(); return }
    const proposed = proposeChakkarAnswer(chakkar, raw)
    if (proposed.error) { setChakkarError(proposed.error); return }
    setChakkarError('')
    setChakkar(proposed.state)
    onLedger?.('needs_input', `Form: "${chakkarField?.label}" ka jawab suna, sahi hai ya nahi poochh rahi hoon. Page par abhi kuch nahi bhara.`)
  }

  const rejectAnswer = () => {
    if (!chakkar) return
    setChakkar(rejectChakkarAnswer(chakkar))
    setChakkarAnswer('')
    setChakkarStatus('Theek hai, wahi sawaal dobara. Page par kuch nahi bhara tha.')
    onLedger?.('needs_input', 'Form: jawab sahi nahi tha, wahi sawaal dobara poochh rahi hoon.')
  }

  const confirmAndFill = async () => {
    if (!chakkar || !chakkarField || !chakkar.pendingValue || chakkarBusy
      || inFlightRef.current.has('chakkar-fill')) return
    if (!pageFormHost) { setChakkarError('Page par bharne ka raasta uplabdh nahi hai. Kuch bhara nahi gaya.'); return }
    const field = chakkarField
    const value = chakkar.pendingValue
    const filling = confirmChakkarAnswer(chakkar)
    inFlightRef.current.add('chakkar-fill')
    setChakkar(filling)
    setChakkarBusy(true); setChakkarError('')
    setChakkarStatus('Haan mil gayi — page par bhar rahi hoon aur bhara hua padhkar check karungi…')
    onLedger?.('doing', `Form: "${field.label}" haan ke baad page par bhar rahi hoon.`)
    try {
      const result = await pageFormHost.fillField(field, value)
      const next = markChakkarFilled(filling, result.filled && result.verified)
      setChakkar(next)
      setChakkarAnswer('')
      if (result.filled && result.verified) {
        setChakkarStatus(next.stage === 'done'
          ? 'Aakhri sawaal bhi page par bhar kar check kar liya. Submit abhi nahi hua hai.'
          : 'Page par bhar diya aur check kar liya. Agla sawaal neeche hai.')
        onLedger?.('verified', `Form: "${field.label}" page par bhar kar padhkar verify kar liya.`)
        if (backendSessionId) {
          // Backend record mirror — fail ho to sach batao, page wala
          // verified bharna waisa ka waisa sach rehta hai.
          try {
            await client.answerFormField(backendSessionId, field.field_key, value)
            await client.confirmFormField(backendSessionId, true)
          } catch {
            setChakkarStatus('Page par bhar kar check kar liya, par server par record nahi gaya. Page wala bharna sach hai, server par ye jawab nahi pahuncha.')
            onLedger?.('failed', 'Form: server par record nahi gaya, page par bharna check ho chuka hai.')
          }
        }
      } else {
        setChakkarStatus('')
        setChakkarError(result.message || 'Page par bharna verify nahi hua — wahi sawaal dobara hai, khud bhi check kar lo.')
        onLedger?.('failed', `Form: "${field.label}" bharna verify nahi hua, wahi sawaal dobara.`)
      }
    } catch (error) {
      setChakkar(markChakkarFilled(filling, false))
      const message = error instanceof Error ? error.message : 'Bharna nahi ho paya.'
      setChakkarError(`Page par bharna nahi ho paya — ${message} Wahi sawaal dobara hai.`)
      setChakkarStatus('')
      onLedger?.('failed', `Form: page par bharna nahi ho paya — ${message}`)
    } finally { inFlightRef.current.delete('chakkar-fill'); setChakkarBusy(false) }
  }

  const stopChakkarNow = () => {
    if (!chakkar) return
    setChakkar(stopChakkar(chakkar))
    setChakkarAnswer('')
    setChakkarStatus('Ruk gayi. Aage kuch nahi bharungi. Jo bhar chuka hai wo page par hai, submit nahi hua hai.')
    onLedger?.('needs_input', 'Form: roko kaha gaya, wahin ruk gayi. Aage kuch nahi bhara jayega.')
  }

  const skipField = (khudBhara: boolean) => {
    if (!chakkar) return
    setChakkar(skipChakkarField(chakkar, khudBhara))
    setChakkarAnswer('')
    setChakkarStatus(khudBhara ? 'Theek hai, ye aapne khud bhara. Agla sawaal.' : 'Ye sawaal chhod diya. Agla sawaal.')
    onLedger?.('needs_input', khudBhara
      ? 'Form: ye field aapne khud bhara, aage badh rahi hoon.'
      : 'Form: ye sawaal chhod diya gaya.')
  }

  const speakAnswer = () => {
    const Recognition = (window as unknown as {
      SpeechRecognition?: new () => {
        lang: string; interimResults: boolean;
        onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
        onerror: (() => void) | null; start: () => void;
      }
      webkitSpeechRecognition?: new () => never
    }).SpeechRecognition
    if (!Recognition) {
      setChakkarError('Is jagah bolkar jawab uplabdh nahi hai — jawab likh kar do.')
      return
    }
    const recognition = new Recognition()
    recognition.lang = 'hi-IN'
    recognition.interimResults = false
    recognition.onresult = (event) => {
      const transcript = event.results[0]?.[0]?.transcript || ''
      if (transcript) { setChakkarAnswer(transcript); proposeAnswer(transcript) }
    }
    recognition.onerror = () => setChakkarError('Bolna samajh nahi aaya — jawab likh kar do, kuch bhara nahi gaya.')
    setChakkarStatus('Boliye, sun rahi hoon…')
    recognition.start()
  }

  /* ---- Form template example (purana raasta, sirf example) ---- */
  const [template, setTemplate] = useState<FormTemplate>('general')
  const [formBusy, setFormBusy] = useState(false)
  const [session, setSession] = useState<FormSession | null>(null)
  const [answer, setAnswer] = useState('')
  const [confirmStage, setConfirmStage] = useState<FormConfirmStage>('summary')
  const [typedPhrase, setTypedPhrase] = useState('')
  const [formStatus, setFormStatus] = useState('')
  const [formError, setFormError] = useState('')
  const answerRef = useRef<HTMLInputElement | HTMLSelectElement | null>(null)

  const applySession = (next: FormSession) => {
    setSession(next)
    setAnswer('')
    if (next.submitReady || next.submitted) setConfirmStage('done')
    else if (next.pendingConfirmation || next.status === 'awaiting_field_confirmation') {
      setConfirmStage('summary')
    } else if (!next.currentField) setConfirmStage((stage) => stage === 'done' ? 'summary' : stage)
    else setConfirmStage('summary')
  }

  const pendingConfirmation = session?.pendingConfirmation || null
  const awaitingFieldConfirm = !!pendingConfirmation
    || session?.status === 'awaiting_field_confirmation'

  const sessionFieldId = session?.currentField?.fieldId
  useEffect(() => {
    if (sessionFieldId) answerRef.current?.focus()
  }, [sessionFieldId])

  const startForm = async () => {
    if (formBusy) return
    if (!analysisConsent) { setFormError(noConsent); return }
    setFormBusy(true); setFormError(''); setSession(null); setTypedPhrase('')
    setConfirmStage('summary')
    setFormStatus('Form shuru kar rahi hoon…')
    onLedger?.('doing', `Form bharne me madad: ${template} form shuru karne ko kaha.`)
    try {
      const started = await client.startFormSession(template)
      applySession(started)
      setFormStatus(started.message || 'Form shuru ho gaya. Ek-ek sawaal aayega.')
      onLedger?.('verified', 'Form shuru ho gaya — pehla sawaal panel me bade aksharon me hai.')
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Form shuru karna')
      setFormError(message); setFormStatus('')
      onLedger?.('failed', message)
    } finally { setFormBusy(false) }
  }

  const submitAnswer = async () => {
    if (formBusy || !session?.currentField) return
    if (!answer.trim()) { setFormError('Pehle jawab likho. Kuch bheja nahi gaya.'); return }
    const field = session.currentField
    setFormBusy(true); setFormError('')
    setFormStatus('Jawab bhej rahi hoon…')
    // Ledger me sirf sawaal ka naam, jawab (PII) kabhi nahi.
    onLedger?.('doing', `Form: "${field.label}" ka jawab backend ko bheja.`)
    try {
      const next = await client.answerFormField(session.id, field.fieldId, answer.trim())
      applySession(next)
      // Jawab abhi final nahi hai — backend haan/na ka intezaar kar
      // raha hai. "Note ho gaya" bolna jhooth hota; haan/nahi neeche hai.
      if (next.pendingConfirmation || next.status === 'awaiting_field_confirmation') {
        setFormStatus(next.pendingConfirmation?.prompt
          || next.message
          || 'Jawab suna hai — sahi hai to haan bolo, galat hai to nahi. Haan bina jawab final nahi hoga.')
        onLedger?.('needs_input', `Form: "${field.label}" ka jawab suna, sahi hai ya nahi poochh rahi hoon. Jawab abhi final nahi hai.`)
      } else {
        setFormStatus(next.message || (next.currentField
          ? 'Jawab note ho gaya. Agla sawaal neeche hai.'
          : 'Saare sawaal ho gaye. Neeche summary dhyaan se padho.'))
        onLedger?.('verified', next.currentField
          ? 'Form ka jawab note ho gaya, agla sawaal dikh raha hai.'
          : 'Form ke sawaal poore ho gaye — masked summary jaanch ke liye dikh rahi hai.')
      }
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Form ka jawab')
      setFormError(message); setFormStatus('')
      onLedger?.('failed', message)
    } finally { setFormBusy(false) }
  }

  const skipAnswer = async () => {
    if (formBusy || !session?.currentField || session.currentField.required) return
    const field = session.currentField
    setFormBusy(true); setFormError('')
    setFormStatus('Sawaal chhodne ko bol rahi hoon…')
    onLedger?.('doing', `Form: "${field.label}" khaali chhodne ko kaha.`)
    try {
      const next = await client.skipFormField(session.id, field.fieldId)
      applySession(next)
      setFormStatus(next.pendingConfirmation?.prompt
        || next.message
        || 'Ye sawaal khaali chhod dun? Sahi hai to haan bolo.')
      onLedger?.('needs_input', `Form: "${field.label}" khaali chhodna hai ya nahi, haan/na poochh rahi hoon.`)
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Sawaal chhodna')
      setFormError(message); setFormStatus('')
      onLedger?.('failed', message)
    } finally { setFormBusy(false) }
  }

  /** Pending jawab par haan/na — yahi confirm-field call pehle gayab
   *  thi, isliye pehle jawab ke baad form atak jata tha. */
  const confirmField = async (confirmed: boolean) => {
    if (formBusy || !session || inFlightRef.current.has('form-confirm-field')) return
    const label = pendingConfirmation?.label || 'pichhla sawaal'
    inFlightRef.current.add('form-confirm-field')
    setFormBusy(true); setFormError('')
    setFormStatus(confirmed ? 'Haan bhej rahi hoon…' : 'Nahi bhej rahi hoon — wahi sawaal dobara aayega…')
    onLedger?.('doing', `Form: "${label}" par ${confirmed ? 'haan' : 'nahi'} bheja.`)
    try {
      const next = await client.confirmFormField(session.id, confirmed)
      applySession(next)
      if (!confirmed) {
        setFormStatus(next.message || 'Theek hai, wahi sawaal dobara. Jawab phir se batao.')
        onLedger?.('needs_input', `Form: "${label}" ka jawab sahi nahi tha, wahi sawaal dobara poochh rahi hoon.`)
      } else if (next.currentField) {
        setFormStatus(next.message || 'Jawab pakka ho gaya. Agla sawaal neeche hai.')
        onLedger?.('verified', `Form: "${label}" ka jawab haan ke baad pakka ho gaya, agla sawaal dikh raha hai.`)
      } else {
        setFormStatus(next.message || 'Saare sawaal ho gaye. Neeche summary dhyaan se padho.')
        onLedger?.('verified', 'Form ke saare jawab haan ke baad pakke ho gaye — masked summary jaanch ke liye dikh rahi hai.')
      }
    } catch (error) {
      // Session pending hi rahega, haan/na dobara dab sakta hai.
      const message = uniqueErrorMessage(error, 'Haan/na bhejna')
      setFormError(message); setFormStatus('')
      onLedger?.('failed', message)
    } finally { inFlightRef.current.delete('form-confirm-field'); setFormBusy(false) }
  }

  const phrase = session?.confirmationPhrase || FALLBACK_CONFIRM_PHRASE
  const confirmSubmit = async () => {
    if (formBusy || !session || inFlightRef.current.has('form-submit')) return
    if (confirmStage !== 'phrase' || !confirmationMatches(typedPhrase, phrase)) {
      setFormError('Pehle summary padho, phir bilkul wahi line bilkul waisa hi likho. Bina uske form submit ke liye taiyaar nahi hoga — kuch bheja nahi gaya.')
      return
    }
    inFlightRef.current.add('form-submit')
    setFormBusy(true); setFormError('')
    setFormStatus('Pakki haan server ko bhej rahi hoon…')
    onLedger?.('doing', 'Form: summary padh kar bilkul wahi line ke saath pakki haan bheji.')
    try {
      const next = await client.confirmFormSubmit(session.id, typedPhrase.trim())
      applySession(next)
      const message = next.submitted
        ? 'Server ke record me "submit ho gaya" likha aaya hai, par page par asal submit hua ya nahi iska saboot yahan nahi hai — Vaani ne page ka submit button nahi dabaya. Site par khud check karein.'
        : next.submitReady
          ? 'Form submit ke liye taiyaar hai. Asal submit aapko khud usi site par karna hai — Vaani ne submit nahi kiya hai.'
          : 'Server ne abhi form ko submit ke liye taiyaar nahi kaha. Summary dobara check karo.'
      setFormStatus(next.submitted || next.submitReady ? message : next.message || message)
      onLedger?.(next.submitted ? 'needs_input' : next.submitReady ? 'verified' : 'needs_input', `Form confirm: ${message}`)
    } catch (error) {
      const message = uniqueErrorMessage(error, 'Form confirm karna')
      setFormError(message); setFormStatus('')
      onLedger?.('failed', message)
    } finally { inFlightRef.current.delete('form-submit'); setFormBusy(false) }
  }

  const sectionShell = (section: UniqueSection, children: React.ReactNode) => (
    <section
      aria-label={UNIQUE_SECTION_LABELS[section].title}
      className={`rounded-xl border p-3 space-y-3 select-text text-sm ${
        openSection === section ? 'border-cyan-500 bg-cyan-950/30' : 'border-neutral-700 bg-neutral-900/40'}`}
    >
      <div>
        <h3
          ref={(node) => { headingRefs.current[section] = node }}
          tabIndex={-1}
          className="text-lg font-semibold text-neutral-50 outline-none"
        >
          {UNIQUE_SECTION_LABELS[section].title}
        </h3>
        <p className="text-neutral-300">{UNIQUE_SECTION_LABELS[section].purpose}</p>
      </div>
      {!analysisConsent && <p className="text-amber-200">{noConsent}</p>}
      {children}
    </section>
  )

  const statusBlock = (status: string, error: string) => (
    <>
      {status && <p role="status" aria-live="polite" className="text-cyan-100">{status}</p>}
      {error && <p role="alert" className="text-rose-200">{error}</p>}
    </>
  )

  return (
    <div aria-label="Vaani ki khaas madad" className="space-y-3">
      {sectionShell('review_trust', (
        <>
          {capturedReviews.length > 0 && (
            <button
              type="button" className={bigButton} disabled={reviewBusy}
              onClick={() => void runReviewTrust(capturedReviews, 'Page wale')}
            >
              {reviewBusy ? 'Jaanch rahi hoon…' : `Page wale ${capturedReviews.length} reviews jaancho`}
            </button>
          )}
          <div className="space-y-1.5">
            <label htmlFor="unique-review-paste" className="font-semibold text-neutral-100">
              Ya reviews yahan paste karo
            </label>
            <p id="unique-review-help" className="text-neutral-300">
              Har line me pehle rating, phir review. Jaise: 5 - battery bahut achi hai
            </p>
            <textarea
              id="unique-review-paste" aria-describedby="unique-review-help" rows={5}
              className={inputClass} value={pasteText}
              onChange={(event) => setPasteText(event.target.value)}
              placeholder={'5 - battery bahut achi hai\n1 - do din me kharab ho gaya'}
            />
          </div>
          <button type="button" className={bigButton} disabled={reviewBusy} onClick={runPasted}>
            {reviewBusy ? 'Jaanch rahi hoon…' : 'Paste kiye reviews jaancho'}
          </button>
          {statusBlock(reviewStatus, reviewError)}
          {reviewResult && (
            <div className="space-y-3">
              <p className="text-lg font-semibold text-neutral-50">
                {trustLevelLabel(reviewResult.trustLevel)}
                {reviewResult.trustScore !== null && ` · Score ${reviewResult.trustScore}/100`}
              </p>
              <p className="text-neutral-300">
                Ye sanket hain, kisi par ilzaam nahi. Shak aur pakka sanket alag-alag dikhaye hain.
              </p>
              <SignalList signals={reviewResult.signals} />
              {reviewResult.limitations.length > 0 && (
                <div>
                  <p className="font-semibold text-neutral-100">Seema — ye jaanch kya nahi bata sakti</p>
                  <ul className="list-disc pl-5 text-neutral-300">
                    {reviewResult.limitations.map((row) => <li key={row}>{row}</li>)}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      ))}

      {sectionShell('price_guardian', (
        <>
          <div className="space-y-1.5">
            <label htmlFor="unique-listing-id" className="font-semibold text-neutral-100">
              Listing ki id
            </label>
            <input
              id="unique-listing-id" className={inputClass} value={listingId}
              onChange={(event) => setListingId(event.target.value)}
              autoComplete="off" placeholder="Jaise listing-123"
            />
          </div>
          <button type="button" className={bigButton} disabled={priceBusy} onClick={() => void runGuardian()}>
            {priceBusy ? 'Salah la rahi hoon…' : 'Salah lo — abhi lu ya ruku?'}
          </button>
          {statusBlock(priceStatus, priceError)}
          {guardian && (
            <div className="space-y-3">
              <p className="text-lg font-semibold text-neutral-50">{adviceLabel(guardian.advice)}</p>
              {guardian.reasons.length > 0 && (
                <ul className="list-disc pl-5 text-neutral-200">
                  {guardian.reasons.map((row) => <li key={row}>{row}</li>)}
                </ul>
              )}
              {guardian.fakeDiscountSignals.length > 0 && (
                <div className="space-y-1.5">
                  <p className="font-semibold text-neutral-100">Nakli discount ke sanket</p>
                  <SignalList signals={guardian.fakeDiscountSignals} />
                </div>
              )}
              <dl className="grid grid-cols-2 gap-2 text-neutral-200">
                <div><dt className="text-neutral-400">Abhi ka daam</dt><dd>{formatRupee(guardian.history.currentPrice)}</dd></div>
                <div><dt className="text-neutral-400">Sabse kam dekha</dt><dd>{formatRupee(guardian.history.lowestPrice)}</dd></div>
                <div><dt className="text-neutral-400">Sabse zyada dekha</dt><dd>{formatRupee(guardian.history.highestPrice)}</dd></div>
                <div><dt className="text-neutral-400">Aam daam</dt><dd>{formatRupee(guardian.history.averagePrice)}</dd></div>
                <div>
                  <dt className="text-neutral-400">Kitni baar daam dekha</dt>
                  <dd>{guardian.history.observationCount ?? 'pata nahi'}</dd>
                </div>
                {guardian.history.trackingSince && (
                  <div><dt className="text-neutral-400">Kab se dekh rahe hain</dt><dd>{guardian.history.trackingSince}</dd></div>
                )}
              </dl>
            </div>
          )}
          <div className="space-y-1.5">
            <label htmlFor="unique-target-price" className="font-semibold text-neutral-100">
              Daam itna ho jaye to batao (₹)
            </label>
            <input
              id="unique-target-price" className={inputClass} value={targetPrice}
              onChange={(event) => setTargetPrice(event.target.value)}
              inputMode="numeric" autoComplete="off" placeholder="Jaise 9999"
            />
          </div>
          <button type="button" className={plainButton} disabled={alertBusy} onClick={() => void runAlert()}>
            {alertBusy ? 'Alert laga rahi hoon…' : 'Daam ka alert lagao'}
          </button>
          {alertResult && (
            <p role="status" aria-live="polite" className="text-emerald-200">
              {alertResult.message || (alertResult.duplicate
                ? 'Ye alert pehle se laga hai, dusra nahi banaya.'
                : alertResult.created ? 'Alert lag gaya.' : 'Alert ki haalat pakki nahi hai.')}
            </p>
          )}
        </>
      ))}

      {sectionShell('coupon_saathi', (
        <>
          <p className="text-neutral-200">
            Seema saaf hai: main sirf hisaab karungi. Coupon khud nahi
            lagaungi, kuch kharidungi nahi, payment bilkul nahi karungi.
            Jo coupon page par nahi dikha, wo invent bhi nahi karungi.
          </p>
          <div className="space-y-1.5">
            <label htmlFor="unique-cart-amount" className="font-semibold text-neutral-100">
              Cart ka kul amount (₹)
            </label>
            <input
              id="unique-cart-amount" className={inputClass} value={cartAmount}
              onChange={(event) => setCartAmount(event.target.value)}
              inputMode="numeric" autoComplete="off" placeholder="Jaise 2000"
            />
          </div>
          {couponList.length > 0 && (
            <ul className="space-y-1.5" aria-label="Jode gaye coupon">
              {couponList.map((coupon, index) => (
                <li key={`${coupon.code || coupon.title}-${index}`}
                  className="flex items-center justify-between gap-2 rounded-lg border border-neutral-700 p-2">
                  <span className="text-neutral-100">
                    {coupon.code || coupon.title || 'Bina code wala offer'}
                    {' — '}
                    {coupon.valueIsPercent ? `${coupon.value}%` : formatRupee(coupon.value)}
                    {coupon.discountType === 'cashback' ? ' cashback' : ' chhoot'}
                    {coupon.maxDiscountCap !== undefined
                      ? `, zyada se zyada ${formatRupee(coupon.maxDiscountCap)}` : ''}
                    {coupon.minOrderAmount !== undefined
                      ? `, kam se kam ${formatRupee(coupon.minOrderAmount)} ka order` : ''}
                  </span>
                  <button type="button" className={plainButton} disabled={couponBusy}
                    onClick={() => {
                      setCouponList((list) => list.filter((_, i) => i !== index))
                      setCouponResult(null); setGateStage('summary')
                    }}>
                    Hatao
                  </button>
                </li>
              ))}
            </ul>
          )}
          <details className="space-y-3" open={couponList.length === 0}>
            <summary className="cursor-pointer font-semibold text-neutral-200">
              Coupon jodo (page par jo dikha, wahi likho)
            </summary>
            <div className="space-y-2">
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-code" className="font-semibold text-neutral-100">
                  Coupon code
                </label>
                <input id="unique-coupon-code" className={inputClass} value={couponCode}
                  onChange={(event) => setCouponCode(event.target.value)}
                  autoComplete="off" placeholder="Jaise SAVE10" />
              </div>
              <fieldset className="space-y-2">
                <legend className="font-semibold text-neutral-100">Chhoot ki kism</legend>
                <div className="flex flex-wrap gap-2">
                  {([
                    ['percent', 'Percent chhoot'],
                    ['flat', 'Seedhi rakam chhoot'],
                    ['cashback', 'Cashback (baad me milega)'],
                  ] as Array<[CouponDiscountType, string]>).map(([value, label]) => (
                    <button key={value} type="button" aria-pressed={couponType === value}
                      className={couponType === value ? bigButton : plainButton}
                      onClick={() => setCouponType(value)}>
                      {label}
                    </button>
                  ))}
                </div>
              </fieldset>
              {couponType === 'cashback' && (
                <fieldset className="space-y-2">
                  <legend className="font-semibold text-neutral-100">Cashback kitna hai?</legend>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" aria-pressed={couponValuePercent}
                      className={couponValuePercent ? bigButton : plainButton}
                      onClick={() => setCouponValuePercent(true)}>
                      Percent me
                    </button>
                    <button type="button" aria-pressed={!couponValuePercent}
                      className={!couponValuePercent ? bigButton : plainButton}
                      onClick={() => setCouponValuePercent(false)}>
                      Rupaye me
                    </button>
                  </div>
                </fieldset>
              )}
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-value" className="font-semibold text-neutral-100">
                  {couponType === 'percent' || (couponType === 'cashback' && couponValuePercent)
                    ? 'Kitne percent?' : 'Kitne rupaye?'}
                </label>
                <input id="unique-coupon-value" className={inputClass} value={couponValue}
                  onChange={(event) => setCouponValue(event.target.value)}
                  inputMode="numeric" autoComplete="off" placeholder="Jaise 10" />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-min" className="font-semibold text-neutral-100">
                  Kam se kam kitne ka order? (page par likha ho to)
                </label>
                <input id="unique-coupon-min" className={inputClass} value={couponMin}
                  onChange={(event) => setCouponMin(event.target.value)}
                  inputMode="numeric" autoComplete="off" placeholder="Jaise 499 — na likha ho to khaali chhodo" />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-cap" className="font-semibold text-neutral-100">
                  Zyada se zyada kitni bachat (cap)? (page par likha ho to)
                </label>
                <input id="unique-coupon-cap" className={inputClass} value={couponCap}
                  onChange={(event) => setCouponCap(event.target.value)}
                  inputMode="numeric" autoComplete="off" placeholder="Jaise 300 — na likha ho to khaali chhodo" />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-expiry" className="font-semibold text-neutral-100">
                  Aakhri tareekh (page par jaisi likhi hai)
                </label>
                <input id="unique-coupon-expiry" className={inputClass} value={couponExpiry}
                  onChange={(event) => setCouponExpiry(event.target.value)}
                  autoComplete="off" placeholder="Jaise 31 Jan 2027 — na likhi ho to khaali chhodo" />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-bank" className="font-semibold text-neutral-100">
                  Bank/card ki shart (ho to)
                </label>
                <input id="unique-coupon-bank" className={inputClass} value={couponBank}
                  onChange={(event) => setCouponBank(event.target.value)}
                  autoComplete="off" placeholder="Jaise sirf HDFC credit card se" />
              </div>
              <div className="space-y-1.5">
                <label htmlFor="unique-coupon-terms" className="font-semibold text-neutral-100">
                  Chhoti likhai wali shartein (terms, page se)
                </label>
                <textarea id="unique-coupon-terms" rows={3} className={inputClass}
                  value={couponTerms}
                  onChange={(event) => setCouponTerms(event.target.value)}
                  placeholder="Page par jo shartein likhi hain, wahi yahan daalo" />
              </div>
              <button type="button" className={plainButton} disabled={couponBusy}
                onClick={addCoupon}>
                Ye coupon list me jodo
              </button>
            </div>
          </details>
          <button type="button" className={bigButton} disabled={couponBusy}
            onClick={() => void runCouponAnalysis()}>
            {couponBusy ? 'Hisaab kar rahi hoon…' : 'Coupon ka hisaab karo'}
          </button>
          {statusBlock(couponStatus, couponError)}
          {couponResult && (
            <div className="space-y-3">
              {couponResult.bestReason && (
                <p className="text-lg font-semibold text-neutral-50">
                  {couponResult.bestReason}
                </p>
              )}
              <ul className="space-y-2" aria-label="Har coupon ka hisaab">
                {couponResult.results.map((row, index) => (
                  <li key={`${row.code || row.title}-${index}`}
                    className="space-y-1.5 rounded-lg border border-neutral-700 p-2">
                    <p className="font-semibold text-neutral-50">
                      {row.code || row.title || 'Bina code wala offer'}
                      {' · '}{couponStatusLabel(row.status)}
                      {couponResult.bestCode && row.code === couponResult.bestCode
                        ? ' · sabse accha' : ''}
                    </p>
                    <p className="text-neutral-200">
                      Turant bachat: {formatRupee(row.instantSaving)}
                      {row.payableAfter !== null
                        ? ` · dene honge ${formatRupee(row.payableAfter)}` : ''}
                      {row.capApplied ? ' (cap lag gaya, isliye bachat yahin ruk gayi)' : ''}
                      {row.savingIsEstimate ? ' · ye andaza hai, shartein adhuri mili' : ''}
                    </p>
                    {row.cashbackAmount !== null && row.cashbackAmount > 0 && (
                      <p className="text-neutral-200">
                        Cashback alag se: {formatRupee(row.cashbackAmount)} baad me
                        milega — abhi ka bill isse kam nahi hoga.
                      </p>
                    )}
                    {row.reasons.map((reason) => (
                      <p key={reason} className="text-neutral-300">{reason}</p>
                    ))}
                    {row.conditions.length > 0 && (
                      <div>
                        <p className="font-semibold text-neutral-100">Shartein</p>
                        <ul className="list-disc pl-5 text-neutral-300">
                          {row.conditions.map((condition) => (
                            <li key={condition}>{condition}</li>
                          ))}
                        </ul>
                      </div>
                    )}
                    {row.unknowns.length > 0 && (
                      <div>
                        <p className="font-semibold text-neutral-100">
                          Jo page par nahi mila (invent nahi kiya)
                        </p>
                        <ul className="list-disc pl-5 text-neutral-300">
                          {row.unknowns.map((unknown) => <li key={unknown}>{unknown}</li>)}
                        </ul>
                      </div>
                    )}
                    {row.signals.length > 0 && (
                      <div className="space-y-1.5">
                        <p className="font-semibold text-neutral-100">
                          Shak/sanket — saboot ke saath, ilzaam nahi
                        </p>
                        <SignalList signals={row.signals} />
                      </div>
                    )}
                  </li>
                ))}
              </ul>
              {couponResult.limitations.length > 0 && (
                <div>
                  <p className="font-semibold text-neutral-100">
                    Seema — ye hisaab kya nahi bata sakta
                  </p>
                  <ul className="list-disc pl-5 text-neutral-300">
                    {couponResult.limitations.map((row) => <li key={row}>{row}</li>)}
                  </ul>
                </div>
              )}
              {couponResult.applyProposal ? (
                <div className="space-y-2">
                  <p className="text-neutral-200">
                    {couponResult.applyProposal.confirmationText}
                  </p>
                  <p role="status" aria-live="polite" className="text-cyan-100">
                    {couponGateMessage(gateStage, couponResult.applyProposal.code)}
                  </p>
                  {gateStage === 'summary' && (
                    <button type="button" className={bigButton} onClick={advanceGate}>
                      Maine hisaab padh liya, coupon lagana hai
                    </button>
                  )}
                  {gateStage === 'phrase' && (
                    <div className="space-y-2">
                      <p className="text-neutral-200">
                        Pakki haan ke liye ye bilkul wahi line bilkul aise hi likho:
                      </p>
                      <p className="rounded-lg bg-neutral-800 p-2 text-lg font-semibold text-neutral-50">
                        {couponPhrase}
                      </p>
                      <label htmlFor="unique-coupon-phrase" className="font-semibold text-neutral-100">
                        Bilkul wahi line yahan likho
                      </label>
                      <input id="unique-coupon-phrase" className={inputClass}
                        value={gatePhrase}
                        onChange={(event) => setGatePhrase(event.target.value)}
                        autoComplete="off" />
                      <button type="button" className={bigButton}
                        disabled={!confirmationMatches(gatePhrase, couponPhrase)}
                        onClick={advanceGate}>
                        Pakki haan — code do, site par main khud lagaungi
                      </button>
                      <button type="button" className={plainButton}
                        onClick={() => { setGateStage('summary'); setGatePhrase('') }}>
                        Ruko, hisaab phir dekhna hai
                      </button>
                    </div>
                  )}
                  {gateStage === 'ready' && (
                    <p className="rounded-lg border border-emerald-700 p-2 text-lg font-semibold text-emerald-100">
                      Code: {couponResult.applyProposal.code}
                      {' · '}bachat ka hisaab {formatRupee(couponResult.applyProposal.expectedSaving)}
                      {couponResult.applyProposal.payableAfter !== null
                        ? ` · bill ${formatRupee(couponResult.applyProposal.payableAfter)} hona chahiye` : ''}
                      . Site par khud lagao aur bill me bachat dikhe tabhi pakka samjho.
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-neutral-300">
                  Lagane layak coupon nahi mila, isliye lagane ka prastaav bhi
                  nahi banaya. Naya coupon invent nahi karungi.
                </p>
              )}
            </div>
          )}
        </>
      ))}

      {sectionShell('form_help', (
        <>
          <p className="text-neutral-200">
            Jo form page par khula hai, Vaani uske sawaal khud padhegi.
            Ek-ek sawaal bade aksharon me aayega, aapke haan ke bina page
            par kuch nahi bharegi. Submit wala button Vaani kabhi nahi dabati — form taiyaar karke degi, asal submit aapko khud usi site par karna hoga.
          </p>
          <button type="button" className={bigButton} disabled={chakkarBusy}
            onClick={() => void readPageForm()}>
            {chakkarBusy ? 'Ek minute…' : chakkar ? 'Page wala form dobara padho' : 'Page wala form padho'}
          </button>
          {statusBlock(chakkarStatus, chakkarError)}
          {chakkar && chakkar.stage !== 'done' && chakkar.stage !== 'stopped' && chakkarField && (
            <div className="space-y-3">
              <p className="text-neutral-300">
                Sawaal {chakkar.index + 1} / {chakkar.fields.length}
                {chakkarField.required ? ' · zaroori hai' : ' · chahein to chhod sakte hain'}
              </p>
              {chakkarField.skip_reason ? (
                <div className="space-y-2">
                  <p className="text-lg font-semibold text-neutral-50">{chakkarField.label}</p>
                  <p role="status" className="text-amber-200">{chakkarField.skip_reason}</p>
                  <button type="button" className={bigButton} disabled={chakkarBusy}
                    onClick={() => skipField(true)}>
                    Maine khud bhar diya, aage badho
                  </button>
                </div>
              ) : chakkar.stage === 'asking' ? (
                <div className="space-y-2">
                  <label htmlFor="unique-chakkar-answer" className="block text-xl font-semibold text-neutral-50">
                    {hinglishQuestion(chakkarField)}
                  </label>
                  {chakkarField.help && <p id="unique-chakkar-help" className="text-neutral-300">{chakkarField.help}</p>}
                  {chakkarField.options.length > 0 ? (
                    <div className="flex flex-wrap gap-2" role="group" aria-label={chakkarField.label}>
                      {chakkarField.options.map((option) => (
                        <button key={option.value} type="button" className={plainButton}
                          disabled={chakkarBusy} onClick={() => proposeAnswer(option.label)}>
                          {option.label}
                        </button>
                      ))}
                    </div>
                  ) : (
                    <>
                      <input
                        id="unique-chakkar-answer" aria-describedby="unique-chakkar-help"
                        className={inputClass} value={chakkarAnswer}
                        onChange={(event) => setChakkarAnswer(event.target.value)}
                        onKeyDown={(event) => { if (event.key === 'Enter') proposeAnswer(chakkarAnswer) }}
                        type={chakkarField.sensitive ? 'password'
                          : ['date', 'tel', 'email', 'number'].includes(chakkarField.input_type)
                            ? chakkarField.input_type : 'text'}
                        autoComplete="off"
                      />
                      <div className="flex flex-wrap gap-2">
                        <button type="button" className={bigButton} disabled={chakkarBusy}
                          onClick={() => proposeAnswer(chakkarAnswer)}>
                          Jawab do
                        </button>
                        <button type="button" className={plainButton} disabled={chakkarBusy}
                          onClick={speakAnswer}>
                          Bolkar jawab do
                        </button>
                      </div>
                    </>
                  )}
                  {!chakkarField.required && (
                    <button type="button" className={plainButton} disabled={chakkarBusy}
                      onClick={() => skipField(false)}>
                      Ye chhod do
                    </button>
                  )}
                </div>
              ) : (
                <div className="space-y-2" aria-live="polite">
                  <p className="text-xl font-semibold text-neutral-50">
                    Maine suna ye: {chakkar.pendingValue
                      ? chakkarDisplayValue(chakkarField, chakkar.pendingValue) : ''}
                  </p>
                  <p className="text-lg text-neutral-100">Kya ye sahi hai?</p>
                  <p className="text-neutral-300">Page par abhi kuch nahi bhara hai. Haan kahenge tabhi bharungi.</p>
                  <div className="flex flex-wrap gap-2">
                    <button type="button" className={bigButton} disabled={chakkarBusy}
                      onClick={() => void confirmAndFill()}>
                      {chakkarBusy ? 'Bhar rahi hoon…' : 'Haan, sahi hai — page par bhar do'}
                    </button>
                    <button type="button" className={plainButton} disabled={chakkarBusy}
                      onClick={rejectAnswer}>
                      Nahi, galat hai — dobara bataungi
                    </button>
                  </div>
                </div>
              )}
              <button type="button" className={plainButton} disabled={chakkarBusy}
                onClick={stopChakkarNow}>
                Roko — yahin ruk jao
              </button>
            </div>
          )}
          {chakkar && (chakkar.stage === 'done' || chakkar.stage === 'stopped') && (
            <div className="space-y-2">
              <p role="status" aria-live="polite" className="text-lg font-semibold text-neutral-50">
                {chakkar.stage === 'done'
                  ? 'Saare sawaal ho gaye. Submit abhi nahi hua hai — page par khud dekh kar, pakka ho tabhi submit dabana.'
                  : 'Ruk gayi hoon. Aage kuch nahi bhara jayega. Submit nahi hua hai.'}
              </p>
              {chakkar.filled.length > 0 && (
                <dl className="space-y-1.5">
                  {chakkar.filled.map((row) => (
                    <div key={row.fieldKey} className="rounded-lg border border-neutral-700 p-2">
                      <dt className="text-neutral-400">{row.label}</dt>
                      <dd className="text-neutral-50">
                        {row.maskedValue}
                        {row.verified ? ' · page par bhar kar check kiya' : ''}
                      </dd>
                    </div>
                  ))}
                </dl>
              )}
            </div>
          )}
          <details className="space-y-3">
            <summary className="cursor-pointer font-semibold text-neutral-200">
              Example form se abhyaas (college / sarkari / aam)
            </summary>
          <fieldset className="space-y-2">
            <legend className="font-semibold text-neutral-100">Form ki kism chuno</legend>
            <div className="flex flex-wrap gap-2">
              {([
                ['college', 'College ka form'],
                ['sarkari', 'Sarkari form'],
                ['general', 'Aam form'],
              ] as Array<[FormTemplate, string]>).map(([value, label]) => (
                <button
                  key={value} type="button" aria-pressed={template === value}
                  className={template === value ? bigButton : plainButton}
                  disabled={formBusy}
                  onClick={() => setTemplate(value)}
                >
                  {label}
                </button>
              ))}
            </div>
          </fieldset>
          <button type="button" className={bigButton} disabled={formBusy} onClick={() => void startForm()}>
            {formBusy ? 'Ek minute…' : session ? 'Naya form shuru karo' : 'Form shuru karo'}
          </button>
          {statusBlock(formStatus, formError)}
          {session?.currentField && !awaitingFieldConfirm && (
            <div className="space-y-2">
              {session.answeredCount !== null && session.totalCount !== null && (
                <p className="text-neutral-300">
                  Sawaal {Math.min(session.answeredCount + 1, session.totalCount)} / {session.totalCount}
                </p>
              )}
              <label htmlFor="unique-form-answer" className="block text-lg font-semibold text-neutral-50">
                {session.currentField.label}
                {session.currentField.required ? '' : ' (chahein to khaali chhod sakte hain)'}
              </label>
              {session.currentField.help && (
                <p id="unique-form-help" className="text-neutral-300">{session.currentField.help}</p>
              )}
              {session.currentField.options.length > 0 ? (
                <select
                  id="unique-form-answer" aria-describedby="unique-form-help"
                  ref={(node) => { answerRef.current = node }}
                  className={inputClass} value={answer}
                  onChange={(event) => setAnswer(event.target.value)}
                >
                  <option value="">Chuno…</option>
                  {session.currentField.options.map((option) => (
                    <option key={option} value={option}>{option}</option>
                  ))}
                </select>
              ) : (
                <input
                  id="unique-form-answer" aria-describedby="unique-form-help"
                  ref={(node) => { answerRef.current = node }}
                  className={inputClass} value={answer}
                  onChange={(event) => setAnswer(event.target.value)}
                  onKeyDown={(event) => { if (event.key === 'Enter') void submitAnswer() }}
                  type={session.currentField.sensitive ? 'password'
                    : ['date', 'tel', 'email', 'number'].includes(session.currentField.inputType)
                      ? session.currentField.inputType : 'text'}
                  autoComplete="off"
                />
              )}
              {session.currentField.sensitive && (
                <p className="text-neutral-300">Ye jaankari chhupa kar likhi jayegi aur summary me aadhi hi dikhegi.</p>
              )}
              <div className="flex flex-wrap gap-2">
                <button type="button" className={bigButton} disabled={formBusy} onClick={() => void submitAnswer()}>
                  {formBusy ? 'Bhej rahi hoon…' : 'Jawab bhejo'}
                </button>
                {!session.currentField.required && (
                  <button type="button" className={plainButton} disabled={formBusy}
                    onClick={() => void skipAnswer()}>
                    Ye sawaal chhod do
                  </button>
                )}
              </div>
              <p className="text-neutral-300">
                Jawab bhejne ke baad main suna hua jawab dikha kar
                poochhungi — haan bologe tabhi jawab pakka hoga.
              </p>
            </div>
          )}
          {session && awaitingFieldConfirm && (
            <div className="space-y-2" aria-live="polite">
              <p className="text-lg font-semibold text-neutral-50">
                {pendingConfirmation?.prompt
                  || 'Jawab suna hai — sahi hai? Haan ya na bolo.'}
              </p>
              {pendingConfirmation && (
                <p className="text-neutral-200">
                  {pendingConfirmation.label}:{' '}
                  {pendingConfirmation.skipped
                    ? 'khaali chhoda jayega'
                    : pendingConfirmation.maskedValue
                      ? maskSensitiveValue(pendingConfirmation.maskedValue)
                      : 'jawab chhupa kar rakha hai'}
                </p>
              )}
              <p className="text-neutral-300">
                Jawab abhi pakka nahi hai. Haan bologe tabhi aage
                badhungi, nahi bologe to wahi sawaal dobara aayega.
              </p>
              <div className="flex flex-wrap gap-2">
                <button type="button" className={bigButton} disabled={formBusy}
                  onClick={() => void confirmField(true)}>
                  {formBusy ? 'Ek minute…' : 'Haan, sahi hai'}
                </button>
                <button type="button" className={plainButton} disabled={formBusy}
                  onClick={() => void confirmField(false)}>
                  Nahi, galat hai — dobara bataungi
                </button>
              </div>
            </div>
          )}
          {session && !session.currentField && !awaitingFieldConfirm && (
            <div className="space-y-3">
              <p className="text-lg font-semibold text-neutral-50">Summary — dhyaan se padho</p>
              {session.summary.length > 0 ? (
                <dl className="space-y-1.5">
                  {session.summary.map((row) => (
                    <div key={row.fieldId} className="rounded-lg border border-neutral-700 p-2">
                      <dt className="text-neutral-400">{row.label}</dt>
                      <dd className="text-neutral-50">{maskSensitiveValue(row.maskedValue)}</dd>
                    </div>
                  ))}
                </dl>
              ) : (
                <p className="text-neutral-300">Summary backend se nahi aayi — bina summary padhe aage mat badho.</p>
              )}
              {confirmStage === 'summary' && !session.submitReady && !session.submitted && (
                <button
                  type="button" className={bigButton} disabled={formBusy || !session.summary.length}
                  onClick={() => {
                    setConfirmStage('phrase'); setFormError('')
                    onLedger?.('needs_input', 'Form: summary padh liya gaya, ab bilkul wahi line likhna baaki hai. Submit abhi nahi hua.')
                  }}
                >
                  Maine summary padh liya, aage badho
                </button>
              )}
              {confirmStage === 'phrase' && (
                <div className="space-y-2">
                  <p className="text-neutral-200">
                    Pakki haan ke liye ye bilkul wahi line bilkul aise hi likho:
                  </p>
                  <p className="rounded-lg bg-neutral-800 p-2 text-lg font-semibold text-neutral-50">{phrase}</p>
                  <label htmlFor="unique-form-phrase" className="font-semibold text-neutral-100">
                    Bilkul wahi line yahan likho
                  </label>
                  <input
                    id="unique-form-phrase" className={inputClass} value={typedPhrase}
                    onChange={(event) => setTypedPhrase(event.target.value)}
                    autoComplete="off"
                  />
                  <button
                    type="button" className={bigButton}
                    disabled={formBusy || !confirmationMatches(typedPhrase, phrase)}
                    onClick={() => void confirmSubmit()}
                  >
                    {formBusy ? 'Confirm kar rahi hoon…' : 'Pakki haan, submit ke liye taiyaar karo'}
                  </button>
                  <button
                    type="button" className={plainButton} disabled={formBusy}
                    onClick={() => { setConfirmStage('summary'); setTypedPhrase('') }}
                  >
                    Ruko, summary phir dekhna hai
                  </button>
                </div>
              )}
              {(session.submitReady || session.submitted) && (
                <p role="status" aria-live="polite" className="text-emerald-200">
                  {session.submitted
                    ? 'Server ke record me "submit ho gaya" likha aaya hai, par page par asal submit hua ya nahi iska saboot yahan nahi hai — Vaani ne page ka submit button nahi dabaya. Site par khud check karein.'
                    : 'Form submit ke liye taiyaar hai. Asal submit aapko khud usi site par karna hai — Vaani ne submit nahi kiya hai.'}
                </p>
              )}
            </div>
          )}
          </details>
        </>
      ))}
    </div>
  )
}
