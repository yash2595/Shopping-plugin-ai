import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import { planConversation, socialConversationReply, shoppingOptionUrl, safeConversationUrl, updateShoppingPreferences, planBrowserFeedback, rememberBrowserOutcome, isMarketShoppingRequest, describeBrowserCommand, requestedReviewRating } from '../src/utils/browserConversation.ts'
import { VoiceConversation, createBrowserVoiceIO, createLocalVoiceIO, speechSegments, type VoiceIO, type VoiceTurnResult, type LocalVoiceApi } from '../src/services/voiceConversation.ts'
import { retailerProfile, extractOfferCandidates, highlightObservedLink } from '../src/utils/offerExtractor.ts'
import { isSupportedProductAddress } from '../src/utils/snapshotExtractor.ts'
import { blockedDestination } from '../src/utils/sitePermissions.ts'

const tabs = [{ id: 'a', title: 'First', url: 'https://www.google.com/' }, { id: 'b', title: 'Second', url: 'https://www.amazon.in/' }]

test('personal follow-ups use the saved shopping request on a product page', async () => {
  const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const start = source.indexOf('  const handleAskShopping = ')
  const code = transformSync(source.slice(start, source.indexOf('  const isRefreshing = ', start)), { loader: 'tsx' }).code
  for (const question of ['selfies', 'video quality', 'offers kya hai', 'discounts dikhao', 'coupon available hai']) {
    const idle = () => {}, messages: string[] = []
    const product = { id: 'a', url: 'https://www.amazon.in/dp/B09V3KXJPB' }
    const saved = { conversation_id: 'owned', version: 2, status: 'complete', work_ids: [], speech_text: 'Saved reply', market_result: { discovery: { query: 'phone', preferences: { priority_camera: 'camera quality' } }, max_total: '20000' } }
    const bindings = {
      socialConversationReply, requestedReviewRating, planBrowserFeedback, planConversation, updateShoppingPreferences, isMarketShoppingRequest, isSupportedProductAddress,
      navigationPending: { current: false }, navigationController: { current: { snapshot: () => undefined } },
      analysisGeneration: { current: 0 }, activeContext: { current: product },
      window: { electronAPI: { getNavigationContext: async () => ({ url: product.url, target: {} }), extractPageSnapshot: async () => { assert.fail('Follow-up must use the saved shopping request') } } },
      setAgentRunState: idle, setUserRequest: idle, setAgentEvents: idle, setNavigationRun: idle, setAnalysisError: idle, setParsedIntent: idle,
      appendTurn: idle, setAnalysis: idle, confirmedBudget: { current: undefined }, confirmedSpecs: { current: {} },
      browserDialogue: { current: {} }, marketDialogue: { current: false }, runtimeConversation: { current: saved }, analysisConsent: true,
      localNavigationPlan: () => null, pendingSearch: { current: undefined }, tabs,
      runtimeCancellation: { current: Promise.resolve() }, runtimeBusy: { current: false },
      apiClient: { getAiCapabilities: async () => ({ browser_origins: ['https://www.amazon.in'] }), sendAiEvent: async (_id: string, event: { message: string }) => { messages.push(event.message); return saved } },
      setShoppingJourney: idle, setBackendStatus: idle, recordEvent: idle, NetworkError: class extends Error {},
      handleSkillTurn: async () => { assert.fail('Brain ke chune raaste par rules dobara faisla nahi karte') }, beginBrainTurn: async () => ({ handled: false, rulesFallback: false }), handlePendingReminderBill: async () => false, reminderBillIntentFromText: () => null, handleReminderBillTurn: async () => { assert.fail('Reminder/bill raasta yahan nahi chalna chahiye') }, shortcutsRef: { current: [] }, recordLedger: idle, ledgerEntry: (phase: string, skill: string, message: string) => ({ phase, skill, message }), skillNeedsInput: { current: false }, handlePendingParity: async () => false, handlePendingTravel: async () => false, travelIntentFromText: () => null, handleTravelTurn: async () => { assert.fail('Yatra raasta yahan nahi chalna chahiye') },
    }
    const ask = new Function(...Object.keys(bindings), code + ';return handleAskShopping')(...Object.values(bindings)) as (text: string) => Promise<void>
    await ask(question)
    assert.deepEqual(messages, [question])
    assert.equal(bindings.confirmedBudget.current, '20000')
    assert.deepEqual(bindings.confirmedSpecs.current, { priority_camera: 'camera quality' })
  }
})

test('pausing voice effects preserves confirmed shopping; explicit Stop cancels the owned checkpoint', async () => {
  const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const a = source.indexOf('  const handleStopShopping = '), b = source.indexOf('  const runNavigation = ', a)
  const code = transformSync(source.slice(a, b), { loader: 'tsx' }).code
  const owned = { conversation_id: 'owned', version: 4, status: 'complete', market_result: { search_id: 'confirmed' } }
  const conversation = { current: owned }, cancellation: { current: Promise<void> | null } = { current: null }
  let requests = 0
  const stop = new Function('navigationController', 'setAgentEvents', 'runtimeConversation', 'runtimeCancellation', 'apiClient',
    'setAnalysisError', 'marketDialogue', 'navigationPending', 'recordEvent', 'analysisGeneration', 'activeContext', 'window', 'setAgentRunState', code + ';return handleStopShopping')(
    { current: { cancel() {} } }, () => {}, conversation, cancellation,
    { getAiConversation: async () => { requests++; return owned }, sendAiEvent: async () => { requests++; return { ...owned, status: 'cancelled', version: 5 } } },
    () => {}, { current: true }, { current: false }, () => {}, { current: 0 }, { current: { id: 'a', url: tabs[0].url } }, {}, () => {},
  ) as (cancel?: boolean) => void
  stop(false)
  assert.equal(requests, 0)
  assert.equal(conversation.current, owned)
  stop(true)
  await cancellation.current
  assert.equal(requests, 2)
  assert.equal(conversation.current.status, 'cancelled')
})

test('review display skills require an exact direct request and never consume negated or compound tasks', () => {
  assert.equal(requestedReviewRating('filter 1 star reviews.'), 1)
  assert.equal(requestedReviewRating('sirf 2 star reviews dikhao'), 2)
  assert.equal(requestedReviewRating('clear review filter'), 0)
  for (const message of ['do not filter 1 star reviews', 'filter 1 star reviews then buy it', 'filter 6 star reviews', 'what are 1 star reviews?']) assert.equal(requestedReviewRating(message), null)
})

test('ASR store prepositions and omitted polite suffixes preserve the literal product query', () => {
  for (const message of ['Flipkart per headphone search', 'Flipkart par headphone search karo.']) {
    assert.deepEqual(planConversation(message, tabs).command, { kind: 'navigate', url: 'https://www.flipkart.com/search?q=headphone' })
  }
  assert.equal(planConversation('Flipkart per headphone search mat karo', tabs).command, undefined)
})

test('activity labels expose the real destination and search without credentials or invented clicks', () => {
  assert.equal(describeBrowserCommand({ kind: 'navigate', url: 'https://www.flipkart.com/search?q=black%20headphones&token=secret' }), 'flipkart.com par “black headphones” search karo')
  assert.equal(describeBrowserCommand({ kind: 'navigate', url: 'https://www.amazon.in/dp/B09V3KXJPB?session=secret' }), 'amazon.in/dp/B09V3KXJPB kholo')
  assert.equal(describeBrowserCommand({ kind: 'navigate', url: 'https://user:secret@example.com/' }), 'Ye jagah suraksha ke liye roki gayi hai')
  assert.equal(describeBrowserCommand({ kind: 'open_result', index: 2 }), 'Dikha hua result 2 kholo')
  assert.equal(describeBrowserCommand({ kind: 'scroll_down' }), 'Neeche scroll karo')
})

test('detailed shoe needs start a cross-store dialogue without overriding explicit site or negation', () => {
  for (const request of ['mujhe ek Puma 10no. black shoes lena hai', 'I need Nike shoes size 10', 'compare prices across stores', 'I need shoes', 'I need a phone under 20000', 'mujhe ek wooden chair chahiye', 'I need art supplies']) assert.equal(isMarketShoppingRequest(request), true)
  for (const request of ['do not buy Puma black shoes', 'search shoes on Flipkart', 'open first result']) assert.equal(isMarketShoppingRequest(request), false)
  assert.match(planConversation('aap kaise ho', tabs).reply!, /aap bataiye, kaise hain/)
})

test('natural social replies do not consume mixed shopping requests or fabricate navigation', () => {
  for (const message of ['main theek hoon', 'I am fine', 'मैं ठीक हूँ', 'aap kaise ho?', 'thanks']) {
    assert.ok(socialConversationReply(message))
    assert.equal(planConversation(message, tabs).command, undefined)
  }
  for (const message of ['hello search shoes on Flipkart', 'I am fine, buy it', 'thanks then open cart', 'main theek hoon Puma size 10']) assert.equal(socialConversationReply(message), null)
})

test('general shopping categories route a new need away from the previously open product', async () => {
  const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const start = source.indexOf('  const handleAskShopping = ')
  const code = transformSync(source.slice(start, source.indexOf('  const isRefreshing = ', start)), { loader: 'tsx' }).code
  for (const question of ['find a washing machine under 20000', 'find a TV under 40000', 'buy sunscreen 50 ml', 'find a yoga mat']) {
    assert.equal(isMarketShoppingRequest(question), true, question)
    const idle = () => {}, messages: string[] = []
    const oldProduct = { id: 'a', url: 'https://www.amazon.in/dp/B09V3KXJPB' }
    const captures = new Map([['old-phone', {}]])
    const saved = { conversation_id: 'owned', version: 2, status: 'needs_input', work_ids: [], speech_text: 'Which preferences?', message: 'Which preferences?', market_draft: { mode: 'discovery', attributes: {}, budget: null } }
    const bindings = {
      socialConversationReply, requestedReviewRating, planBrowserFeedback, planConversation, updateShoppingPreferences, isMarketShoppingRequest, isSupportedProductAddress,
      navigationPending: { current: false }, navigationController: { current: { snapshot: () => undefined } },
      analysisGeneration: { current: 0 }, activeContext: { current: oldProduct },
      window: { electronAPI: {
        getNavigationContext: async () => ({ url: oldProduct.url, target: {} }),
        extractPageSnapshot: async () => { assert.fail('A new need must not read the old product') },
      } },
      setAgentRunState: idle, setUserRequest: idle, setAgentEvents: idle, setNavigationRun: idle, setAnalysisError: idle, setParsedIntent: idle,
      appendTurn: idle, setAnalysis: idle, confirmedBudget: { current: undefined }, confirmedSpecs: { current: {} },
      browserDialogue: { current: {} }, marketDialogue: { current: false }, runtimeConversation: { current: { ...saved, market_draft: null } }, analysisConsent: true,
      capturedProducts: { current: captures }, localNavigationPlan: () => { assert.fail('New shopping needs use confirmed market work') },
      pendingSearch: { current: undefined }, tabs, runtimeCancellation: { current: Promise.resolve() }, runtimeBusy: { current: false },
      apiClient: {
        getAiCapabilities: async () => ({ browser_origins: ['https://www.amazon.in'] }),
        sendAiEvent: async (_id: string, event: { message: string }) => { messages.push(event.message); return saved },
        analyzeShopping: async () => { assert.fail('A new need must not analyze the old product') },
      },
      setShoppingJourney: idle, setBackendStatus: idle, recordEvent: idle,
      handleSkillTurn: async () => { assert.fail('Brain ke chune raaste par rules dobara faisla nahi karte') }, beginBrainTurn: async () => ({ handled: false, rulesFallback: false }), handlePendingReminderBill: async () => false, reminderBillIntentFromText: () => null, handleReminderBillTurn: async () => { assert.fail('Reminder/bill raasta yahan nahi chalna chahiye') }, shortcutsRef: { current: [] }, recordLedger: idle, ledgerEntry: (phase: string, skill: string, message: string) => ({ phase, skill, message }), skillNeedsInput: { current: false }, handlePendingParity: async () => false, handlePendingTravel: async () => false, travelIntentFromText: () => null, handleTravelTurn: async () => { assert.fail('Yatra raasta yahan nahi chalna chahiye') },
      NetworkError: class extends Error {},
    }
    const ask = new Function(...Object.keys(bindings), code + ';return handleAskShopping')(...Object.values(bindings)) as (text: string) => Promise<void>
    await ask(question)
    assert.deepEqual(messages, [question]); assert.equal(captures.size, 0)
  }
  for (const question of ['do not find a TV', 'search sunscreen on Flipkart', 'I need help', 'open first result', 'yoga mat search mat karo', 'do not buy a yoga mat']) assert.equal(isMarketShoppingRequest(question), false)
})

test('shopping option commands resolve fresh displayed evidence without inventing destinations or checkout permission', () => {
  const now = Date.now()
  const result = { discovery: { query: 'office chair', category: 'home', brand: null, preferences: {} }, unverified_listings: [{ store_id: 'ikea', verification: 'identity_unverified', listing: { url: 'https://www.ikea.com/in/en/p/chair-black-12345678/', title: 'Observed chair', price: '2499', currency: 'INR', observed_at: new Date(now).toISOString() } }], observed_offers: [] } as any
  assert.equal(shoppingOptionUrl('open option 1', result, now), result.unverified_listings[0].listing.url)
  for (const request of ['open option 2', 'do not open option 1', 'buy option 1', 'open option 1 and checkout']) assert.equal(shoppingOptionUrl(request, result, now), null)
  assert.equal(shoppingOptionUrl('open option 1', result, now + 600001), null)
  assert.equal(shoppingOptionUrl('open option 1', result, now - 1000), null)
  assert.equal(shoppingOptionUrl('open option 1', { ...result, discovery: null }, now), null)
  result.unverified_listings[0].listing.url = 'https://www.ikea.com/in/en/checkout'
  assert.equal(shoppingOptionUrl('open option 1', result, now), null)
})

test('a casual reply preserves pending search and feedback, and never drains saved browser work', async () => {
  const source = readFileSync(new URL('../src/App.tsx', import.meta.url), 'utf8')
  const start = source.indexOf('  const handleAskShopping = ')
  const code = transformSync(source.slice(start, source.indexOf('  const isRefreshing = ', start)), { loader: 'tsx' }).code
  const pendingSearch = { current: 'headphones' }
  const browserDialogue = { current: { prompt: 'budget', query: 'headphones' } }
  const saved = { conversation_id: 'owned', version: 2, status: 'chat', work_ids: ['unclaimed-work'], speech_text: 'ज़रूर। किस model के shoes चाहिए?', message: 'Saved question' }
  const replies: string[] = []
  let analysisCleared = false, drained = false
  const idle = () => {}
  const bindings = {
    socialConversationReply, requestedReviewRating, planBrowserFeedback, planConversation, updateShoppingPreferences, isMarketShoppingRequest,
    navigationPending: { current: false }, navigationController: { current: { snapshot: () => undefined } },
    analysisGeneration: { current: 0 }, activeContext: { current: { id: 'a', url: tabs[0].url } },
    window: { electronAPI: { getNavigationContext: async () => ({ url: tabs[0].url }) } },
    setAgentRunState: idle, setUserRequest: idle, setAgentEvents: idle, setNavigationRun: idle, setAnalysisError: idle, setParsedIntent: idle,
    appendTurn: (role: string, text: string) => { if (role === 'assistant') replies.push(text) },
    setAnalysis: () => { analysisCleared = true }, confirmedBudget: { current: undefined }, confirmedSpecs: { current: {} },
    browserDialogue, marketDialogue: { current: false }, runtimeConversation: { current: saved }, analysisConsent: true,
    localNavigationPlan: () => null, pendingSearch, tabs, runtimeCancellation: { current: Promise.resolve() }, runtimeBusy: { current: false },
    apiClient: { getAiCapabilities: async () => ({ browser_origins: [] }), sendAiEvent: async () => saved },
    setShoppingJourney: idle, setBackendStatus: idle, recordEvent: idle,
    handleSkillTurn: async () => { assert.fail('Brain ke chune raaste par rules dobara faisla nahi karte') }, beginBrainTurn: async () => ({ handled: false, rulesFallback: false }), handlePendingReminderBill: async () => false, reminderBillIntentFromText: () => null, handleReminderBillTurn: async () => { assert.fail('Reminder/bill raasta yahan nahi chalna chahiye') }, shortcutsRef: { current: [] }, recordLedger: idle, ledgerEntry: (phase: string, skill: string, message: string) => ({ phase, skill, message }), skillNeedsInput: { current: false }, handlePendingParity: async () => false, handlePendingTravel: async () => false, travelIntentFromText: () => null, handleTravelTurn: async () => { assert.fail('Yatra raasta yahan nahi chalna chahiye') },
    drainShopping: async () => { drained = true; throw new Error('Social turn must never dispatch browser work') },
  }
  const ask = new Function(...Object.keys(bindings), code + ';return handleAskShopping')(...Object.values(bindings)) as (text: string) => Promise<void>
  await ask('thanks')
  assert.deepEqual(replies, [saved.speech_text])
  assert.equal(pendingSearch.current, 'headphones'); assert.equal(browserDialogue.current.prompt, 'budget')
  assert.equal(drained, false); assert.equal(analysisCleared, false)
})

test('local reply reaches decoded audio playback; cancellation fences late speech and microphone permission', async () => {
  const wav = btoa('RIFF' + String.fromCharCode(40, 0, 0, 0) + 'WAVE' + 'audio')
  let played = 0, closed = 0, started = 0, transcribed = 0, tracksStopped = 0, releaseMic!: (stream: unknown) => void
  class AudioEngine {
    state = 'running'; destination = {}
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; closed++; return Promise.resolve() }
    decodeAudioData() { return Promise.resolve({}) }
    createBufferSource() {
      const source = { buffer: null, onended: null as (() => void) | null, connect: () => {}, disconnect: () => {}, stop: () => { source.onended?.() },
        start: () => { played++; queueMicrotask(() => source.onended?.()) } }
      return source
    }
  }
  const api: LocalVoiceApi = { getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true }),
    synthesizeLocalSpeech: async () => ({ audio_base64: wav, content_type: 'audio/wav' }),
    transcribeLocalAudio: async () => { transcribed++; return { text: 'open flipkart', confidence: 0.9 } } }
  const host = { AudioContext: AudioEngine, navigator: { mediaDevices: { getUserMedia: (constraints: unknown) => {
    assert.deepEqual(constraints, { audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: true, channelCount: 1, sampleRate: 48000 }, video: false })
    return new Promise((resolve) => { releaseMic = resolve })
  } } } } as unknown as Window
  const io = createLocalVoiceIO(api, host)
  await new Promise<void>((resolve, reject) => io.speak('Reply', resolve, reject, () => { started++ }))
  assert.equal(played, 1); assert.equal(started, 1)
  const stop = io.listen({ partial: () => {}, final: () => assert.fail('cancelled mic delivered text'), error: () => assert.fail('unexpected'), end: () => {} })
  await new Promise((resolve) => setImmediate(resolve)); stop()
  releaseMic({ getTracks: () => [{ stop: () => { tracksStopped++ } }] })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(tracksStopped, 1); assert.equal(transcribed, 0)
  io.dispose?.(); assert.equal(closed, 1)
  const cancelled = createLocalVoiceIO(api, host)
  const cancel = cancelled.speak('Late reply', () => assert.fail('cancelled speech completed'), () => assert.fail('cancelled speech failed'))
  cancel(); await new Promise((resolve) => setImmediate(resolve)); assert.equal(played, 1); cancelled.dispose?.()
})
test('speech segments preserve Unicode and words within the authenticated audio response bounds', () => {
  const original = 'नमस्ते '.repeat(80) + '😀'.repeat(45) + ' This is the next sentence. ' + 'x'.repeat(240)
  const parts = speechSegments(original)
  assert.ok(parts.length > 1); assert.ok(parts.every((part) => Array.from(part).length <= 300))
  assert.equal(parts.join(' ').replace(/\s+/g, ''), original.trim().replace(/\s+/g, ''))
})

test('quiet microphone speech is transcribed after silence and capture is released once', async () => {
  const originalInterval = globalThis.setInterval, originalNow = Date.now
  let tick!: () => void, now = 1000, level = 0.012, stopped = 0, transcribed = 0
  class Engine {
    state = 'running'
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
    createAnalyser() { return { fftSize: 2048, disconnect() {}, getFloatTimeDomainData: (values: Float32Array) => values.fill(level) } }
  }
  class Recorder {
    static isTypeSupported() { return true }
    state = 'inactive'; ondataavailable?: (event: { data: Blob }) => void
    onstop?: () => void; onerror?: () => void
    start() { this.state = 'recording' }
    stop() { this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['recorded quiet speech']) }); this.onstop?.() }
  }
  const io = createLocalVoiceIO({ getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true }),
    synthesizeLocalSpeech: async () => { throw new Error('No playback during capture') },
    transcribeLocalAudio: async () => { transcribed++; return { text: 'search mobile phones', confidence: 0.9 } },
  }, { AudioContext: Engine, MediaRecorder: Recorder, navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop: () => { stopped++ } }] }) } } } as unknown as Window)
  let result = '', inputLevel = 0, microphone = ''
  try {
    globalThis.setInterval = ((callback: () => void) => { tick = callback; return 0 }) as unknown as typeof setInterval
    Date.now = () => now
    io.listen({ partial() {}, final: (text) => { result = text }, inputLevel: (value) => { inputLevel = Math.max(inputLevel, value) }, microphone: (name) => { microphone = name }, error: (message) => assert.fail(message), end: () => assert.fail('Quiet speech was discarded') })
    await new Promise((resolve) => setImmediate(resolve))
    tick(); now += 60; tick(); now += 500; tick()
    // 2 second ka sochne wala pause baat nahi kaat-ta.
    level = 0; now += 2000; tick()
    await new Promise((resolve) => setImmediate(resolve))
    assert.equal(transcribed, 0); assert.equal(stopped, 0)
    // Kul 4.1 second chuppi par apne aap bhejta hai.
    now += 2100; tick()
    await new Promise((resolve) => setImmediate(resolve))
    assert.equal(transcribed, 1); assert.equal(stopped, 1); assert.equal(result, 'search mobile phones')
    assert.ok(inputLevel > 0.16); assert.equal(microphone, 'Mic (naam nahi mila)')
  } finally { globalThis.setInterval = originalInterval; Date.now = originalNow; io.dispose?.() }
})

test('very quiet speech below the old VAD gate still reaches transcription; true silence asks to move mic closer', async () => {
  const originalInterval = globalThis.setInterval, originalNow = Date.now
  let tick!: () => void, now = 1000, level = 0.004, transcribed = 0, quietCalls = 0, ended = 0
  class Engine {
    state = 'running'
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
    createAnalyser() { return { fftSize: 1024, disconnect() {}, getFloatTimeDomainData: (values: Float32Array) => values.fill(level) } }
  }
  class Recorder {
    static isTypeSupported() { return true }
    state = 'inactive'; ondataavailable?: (event: { data: Blob }) => void
    onstop?: () => void; onerror?: () => void
    start() { this.state = 'recording' }
    stop() { this.state = 'inactive'; this.ondataavailable?.({ data: new Blob(['very quiet speech']) }); this.onstop?.() }
  }
  const makeIo = () => createLocalVoiceIO({ getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true }),
    synthesizeLocalSpeech: async () => { throw new Error('No playback during capture') },
    transcribeLocalAudio: async () => { transcribed++; return { text: 'do hazaar ke andar joote', confidence: 0.9 } },
  }, { AudioContext: Engine, MediaRecorder: Recorder, navigator: { mediaDevices: { getUserMedia: async () => ({ getTracks: () => [{ stop() {} }] }) } } } as unknown as Window)
  try {
    globalThis.setInterval = ((callback: () => void) => { tick = callback; return 0 }) as unknown as typeof setInterval
    Date.now = () => now
    // RMS 0.004 purane 0.006 gate se neeche hai: pehle ye recording
    // phenk di jaati thi, ab bolna pakda jata hai aur STT ko jaata hai.
    let result = ''
    const io = makeIo()
    io.listen({ partial() {}, final: (text) => { result = text }, quiet: () => { quietCalls++ }, error: (message) => assert.fail(message), end: () => { ended++ } })
    for (let i = 0; i < 5; i++) await new Promise((resolve) => setImmediate(resolve))
    tick(); now += 30; tick(); now += 600; tick()
    level = 0; now += 4100; tick()
    for (let i = 0; i < 5; i++) await new Promise((resolve) => setImmediate(resolve))
    assert.equal(transcribed, 1); assert.equal(result, 'do hazaar ke andar joote'); assert.equal(quietCalls, 0)
    io.dispose?.()
    // Asli khamoshi: clip STT ko nahi jaata, user ko mic paas karne ko
    // kaha jaata hai — chup-chaap discard nahi hota.
    level = 0; now = 1000
    const io2 = makeIo()
    io2.listen({ partial() {}, final: () => assert.fail('silence delivered text'), quiet: () => { quietCalls++ }, error: (message) => assert.fail(message), end: () => { ended++ } })
    for (let i = 0; i < 5; i++) await new Promise((resolve) => setImmediate(resolve))
    tick(); now += 20100; tick()
    await new Promise((resolve) => setImmediate(resolve))
    assert.equal(transcribed, 1); assert.equal(quietCalls, 1); assert.equal(ended, 0)
    io2.dispose?.()
  } finally { globalThis.setInterval = originalInterval; Date.now = originalNow }
})

test('speech prepares only one clip ahead and Stop fences a late prefetch failure', async () => {
  let requested = 0, played = 0, ended: (() => void) | null = null, rejectNext!: (reason: Error) => void
  const wav = btoa('RIFF' + String.fromCharCode(40, 0, 0, 0) + 'WAVE' + 'audio')
  class Engine {
    state = 'running'; destination = {}
    resume() { return Promise.resolve() }
    decodeAudioData() { return Promise.resolve({}) }
    createBufferSource() {
      const source = { buffer: null, onended: null as (() => void) | null, connect() {}, disconnect() {},
        start() { played++; ended = () => source.onended?.() }, stop() { source.onended?.() } }
      return source
    }
  }
  const io = createLocalVoiceIO({
    getLocalVoiceStatus: async () => ({ enabled: true, playback_ready: true, transcription_ready: true }),
    transcribeLocalAudio: async () => assert.fail('No microphone during reply'),
    synthesizeLocalSpeech: async () => {
      requested++
      if (requested === 1) return { audio_base64: wav, content_type: 'audio/wav' }
      return new Promise((_resolve, reject) => { rejectNext = reject })
    },
  }, { AudioContext: Engine } as unknown as Window)
  const cancel = io.speak('A longer natural reply. '.repeat(25), () => assert.fail('Stopped reply completed'), () => assert.fail('Late prefetched error surfaced'))
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(played, 1); assert.equal(requested, 2); assert.ok(ended)
  cancel(); rejectNext(new Error('late provider failure'))
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(played, 1); assert.equal(requested, 2)
})

test('native renderer reload restores actual tabs, active product and history, and rejects foreign callers', () => {
  const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
  const start = source.indexOf("ipcMain.handle('browser:restore-tabs'")
  const end = source.indexOf('const conversationNavigationCancels', start)
  const code = transformSync(source.slice(start, end), { loader: 'ts' }).code
  let handler!: (caller: string) => { activeTabId: string; tabs: { id: string; url: string; title: string; isActive: boolean; canGoBack: boolean }[] }
  const view = (title: string, url: string, destroyed = false) => ({ webContents: {
    isDestroyed: () => destroyed, getTitle: () => title, getURL: () => url, isLoadingMainFrame: () => false,
    navigationHistory: { canGoBack: () => true, canGoForward: () => false },
  } })
  new Function('ipcMain', 'assertTrustedUi', 'views', 'activeTabId', code)(
    { handle: (_name: string, callback: typeof handler) => { handler = callback } },
    (caller: string) => { if (caller !== 'trusted') throw new Error('Untrusted frame') },
    new Map([['a', view('Search', 'https://www.flipkart.com/search?q=headphones')], ['b', view('Actual product', 'https://www.flipkart.com/headphone/p/itm123abc')], ['closed', view('', '', true)]]), 'b')
  const restored = handler('trusted')
  assert.equal(restored.activeTabId, 'b'); assert.equal(restored.tabs.length, 2)
  assert.equal(restored.tabs[1].url, 'https://www.flipkart.com/headphone/p/itm123abc')
  assert.equal(restored.tabs[1].title, 'Actual product'); assert.equal(restored.tabs[1].isActive, true)
  assert.equal(restored.tabs[0].isActive, false); assert.equal(restored.tabs[1].canGoBack, true)
  assert.throws(() => handler('retailer'), /Untrusted/)
})

test('shopping need clarifies the store and feedback follows only a verified search on the same tab', () => {
  const need = planConversation('mujhe headphones chahiye', tabs)
  assert.equal(need.pendingSearch, 'headphones')
  const search = planConversation('Flipkart', tabs, need.pendingSearch).command!
  assert.equal(search.kind, 'navigate')
  const searchUrl = 'https://www.flipkart.com/search?q=headphones'
  const state = rememberBrowserOutcome({}, [search], { tabId: 'a', url: searchUrl })
  assert.deepEqual(planBrowserFeedback('haan', state, { tabId: 'a', url: searchUrl })?.commands, [{ kind: 'open_result', index: 1 }])
  const first = planBrowserFeedback('agla dikhao', state, { tabId: 'a', url: searchUrl })!
  assert.deepEqual(first.commands, [{ kind: 'open_result', index: 1 }])
  const productUrl = 'https://www.flipkart.com/headphones/p/itm123abc'
  const opened = rememberBrowserOutcome(state, first.commands!, { tabId: 'a', url: productUrl })
  assert.deepEqual(planBrowserFeedback('yeh nahi, doosra dikhao', opened, { tabId: 'a', url: productUrl })?.commands,
    [{ kind: 'navigate', url: searchUrl }, { kind: 'open_result', index: 2 }])
  for (const current of [{ tabId: 'b', url: productUrl }, { tabId: 'a', url: 'https://www.flipkart.com/account' }, { tabId: 'a', url: 'https://evil.test/' }]) {
    assert.equal(planBrowserFeedback('doosra dikhao', opened, current)?.commands, undefined)
  }
  assert.match(planBrowserFeedback('sasta dikhao', opened, { tabId: 'a', url: productUrl })!.reply!, /budget/)
  const priceQuestion = planBrowserFeedback('yeh mehnga hai', opened, { tabId: 'a', url: productUrl })!
  assert.equal(priceQuestion.prompt, 'budget')
  assert.equal(planBrowserFeedback('यह बहुत महंगा है', opened, { tabId: 'a', url: productUrl })?.prompt, 'budget')
  assert.equal(planBrowserFeedback('ये नहीं, दूसरा दिखाओ', opened, { tabId: 'a', url: productUrl })?.commands?.at(-1)?.kind, 'open_result')
  const budgetState = { ...opened, prompt: priceQuestion.prompt }
  assert.equal(planBrowserFeedback('haan', budgetState, { tabId: 'a', url: productUrl })?.commands, undefined)
  const priceReply = planBrowserFeedback('1500', budgetState, { tabId: 'a', url: productUrl })?.commands?.[0]
  assert.equal(planBrowserFeedback('1500', budgetState, { tabId: 'a', url: productUrl })?.budget, '1500.00')
  assert.ok(priceReply?.kind === 'navigate'); assert.equal(new URL(priceReply.url).searchParams.get('q'), 'headphones under ₹1500')
  const budget = planBrowserFeedback('budget 2000', opened, { tabId: 'a', url: productUrl })!.commands![0]
  assert.ok(budget.kind === 'navigate'); assert.equal(new URL(budget.url).searchParams.get('q'), 'headphones under ₹2000')
  const store = planBrowserFeedback('amazon par dikhao', opened, { tabId: 'a', url: productUrl })!.commands![0]
  assert.ok(store.kind === 'navigate'); assert.equal(store.url, 'https://www.amazon.in/s?k=headphones')
  assert.equal(planBrowserFeedback('battery kitni hai?', opened, { tabId: 'a', url: productUrl }), null)
  assert.equal(planBrowserFeedback('do not open another result', opened, { tabId: 'a', url: productUrl }), null)
  assert.equal(planBrowserFeedback('ruko', opened, { tabId: 'a', url: productUrl })?.stopped, true)
  assert.equal(planBrowserFeedback('doosra dikhao', { ...opened, resultIndex: 3 }, { tabId: 'a', url: productUrl })?.commands, undefined)
})

function voiceHarness() {
  const calls = { listened: 0, stopped: 0, interrupted: 0, turns: [] as string[], spoken: [] as string[], allowed: true }
  let input!: Parameters<VoiceIO['listen']>[0], finished!: () => void
  let deferred: ((reply: string | VoiceTurnResult) => void) | undefined
  const io: VoiceIO = {
    listen: (callbacks) => { input = callbacks; calls.listened++; return () => { calls.stopped++ } },
    speak: (text, done) => { calls.spoken.push(text); finished = done; return () => { calls.stopped++ } },
  }
  const loop = new VoiceConversation(io, { allowed: () => calls.allowed, changed: () => {},
    interrupt: () => { calls.interrupted++ }, turn: async (text) => { calls.turns.push(text); return new Promise<string | VoiceTurnResult>((resolve) => { deferred = resolve }) } })
  return { calls, loop, input: () => input, finish: () => finished?.(), resolve: (text: string | VoiceTurnResult) => deferred!(text) }
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 390))
test('asking Vaani to repeat speaks its last reply without executing the shopping request again', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); h.finish(); await settle()
    h.input().final('open Flipkart', 0.95)
    assert.deepEqual(h.calls.turns, []); h.loop.confirmTranscript()
    h.resolve('Flipkart खुल गया। क्या देखना चाहेंगे?')
    await new Promise((resolve) => setImmediate(resolve))
    h.finish(); await settle()
    h.input().final('dobara bolo', 0.95)
    assert.equal(h.calls.turns.length, 1)
    assert.equal(h.calls.spoken.at(-1), 'Flipkart खुल गया। क्या देखना चाहेंगे?')
    assert.equal(h.loop.snapshot().phase, 'speaking')
  } finally { h.loop.stop(false) }
})
test('browser recognition adapter submits only final speech and releases recognition callbacks on cancellation', () => {
  let instance: any
  class Recognizer {
    starts = 0; aborted = false; lang = ''; continuous = true; interimResults = false
    onresult: any; onerror: any; onend: any
    constructor() { instance = this }
    start() { this.starts++ }
    abort() { this.aborted = true }
  }
  const io = createBrowserVoiceIO({ webkitSpeechRecognition: Recognizer } as unknown as Window)
  const finals: string[] = [], partials: string[] = [], errors: string[] = []
  const cancel = io.listen({ partial: (text) => partials.push(text), final: (text) => finals.push(text), error: (text) => errors.push(text), end: () => {} })
  instance.onresult({ results: [{ isFinal: false, 0: { transcript: 'open' } }] })
  assert.deepEqual(finals, [])
  instance.onresult({ results: [{ isFinal: true, 0: { transcript: 'open amazon', confidence: 0.9 } }] })
  assert.deepEqual(finals, ['open amazon']); assert.equal(partials.length, 2)
  instance.onerror({ error: 'network' }); assert.match(errors[0], /awaaz ruk gayi/)
  cancel(); assert.equal(instance.aborted, true); assert.equal(instance.onresult, null); assert.equal(instance.onend, null)
})
test('local speech adapter ignores remote voices and cleans speaking state and voice listeners', () => {
  const root = globalThis as any, previous = root.SpeechSynthesisUtterance
  let utterance: any, cancelled = 0
  const listeners = new Set<() => void>(), speaking: boolean[] = []
  root.SpeechSynthesisUtterance = class { text: string; constructor(text: string) { this.text = text } }
  const remote = { localService: false, lang: 'hi-IN' }, local = { localService: true, lang: 'en-IN' }
  const synth = { getVoices: () => [remote, local], addEventListener: (_name: string, fn: () => void) => listeners.add(fn),
    removeEventListener: (_name: string, fn: () => void) => listeners.delete(fn), cancel: () => { cancelled++ }, speak: (value: unknown) => { utterance = value } }
  try {
    const io = createBrowserVoiceIO({ speechSynthesis: synth, electronAPI: { setOrbSpeaking: (value: boolean) => speaking.push(value) } } as unknown as Window)
    let done = false
    const cancel = io.speak('Reply', () => { done = true }, () => assert.fail('unexpected playback error'))
    assert.equal(utterance.voice, local); utterance.onstart(); assert.equal(speaking.at(-1), true)
    utterance.onend(); assert.equal(done, true); assert.equal(speaking.at(-1), false)
    cancel(); assert.equal(utterance.onend, null); assert.equal(listeners.size, 0); assert.ok(cancelled >= 2)
  } finally { if (previous === undefined) delete root.SpeechSynthesisUtterance; else root.SpeechSynthesisUtterance = previous }
})
test('voice session speaks, listens, transcript confirm ke baad hi bhejta hai, speaks the reply, then listens again without echo', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); assert.equal(h.loop.snapshot().phase, 'listening'); assert.equal(h.calls.listened, 1)
    assert.ok(h.loop.snapshot().reply)
    const oldInput = h.input()
    oldInput.partial('headphones'); assert.deepEqual(h.calls.turns, [])
    oldInput.final('Flipkart par headphones search karo', 0.95)
    oldInput.final('duplicate', 0.95)
    // Confirm bina brain ko kuch nahi gaya; screen par “Maine ye suna” hai.
    assert.deepEqual(h.calls.turns, []); assert.equal(h.loop.snapshot().phase, 'confirming')
    assert.equal(h.loop.snapshot().pendingTranscript, 'Flipkart par headphones search karo')
    assert.match(h.loop.snapshot().message, /Maine ye suna/)
    h.loop.confirmTranscript()
    assert.deepEqual(h.calls.turns, ['Flipkart par headphones search karo'])
    assert.equal(h.loop.snapshot().phase, 'thinking'); assert.ok(h.calls.stopped >= 1)
    h.resolve('Results aa gaye. Pehla kholun?'); await new Promise((resolve) => setImmediate(resolve))
    assert.equal(h.loop.snapshot().phase, 'speaking'); assert.equal(h.calls.listened, 1)
    oldInput.final('echo from speaker', 1); assert.equal(h.calls.turns.length, 1)
    h.finish(); await settle(); assert.equal(h.calls.listened, 2)
    h.input().final('ruko', 0.95); assert.equal(h.loop.snapshot().enabled, false)
    assert.equal(h.calls.turns.length, 1)
  } finally { h.loop.stop(false) }
})
test('interrupt fences late task replies, old recognition callbacks and speech completion', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); h.finish(); await settle()
    const old = h.input(); old.final('open first result', 0.9); h.loop.confirmTranscript()
    h.loop.interrupt(); assert.equal(h.loop.snapshot().phase, 'listening')
    h.resolve('obsolete answer'); await new Promise((resolve) => setImmediate(resolve))
    assert.equal(h.calls.spoken.length, 0)
    old.final('open another', 1); assert.equal(h.calls.turns.length, 1)
    h.loop.stop(); h.input().final('late transcript', 1); assert.equal(h.calls.turns.length, 1)
  } finally { h.loop.stop(false) }
})
test('no consent, unclear speech, provider errors and withdrawn permission never execute a voice command', async () => {
  const h = voiceHarness()
  try {
    h.calls.allowed = false; h.loop.start(); assert.equal(h.calls.spoken.length, 0); assert.equal(h.calls.listened, 0)
    h.calls.allowed = true; h.loop.start(); h.finish(); await settle()
    h.input().final('open first result', 0.2); assert.deepEqual(h.calls.turns, []); assert.equal(h.loop.snapshot().phase, 'confirming')
    h.loop.rejectTranscript(); h.input().error('provider unavailable'); await settle(); assert.equal(h.loop.snapshot().enabled, true)
    h.loop.start(); h.finish(); await settle(); h.calls.allowed = false; h.input().final('open amazon', 0.99)
    assert.deepEqual(h.calls.turns, [])
    assert.equal(h.loop.snapshot().enabled, false)
  } finally { h.loop.stop(false) }
})
test('two unclear recordings pause once without an endless repeat or a browser command', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); h.finish(); await settle()
    h.input().final('unreliable command', 0.2)
    assert.equal(h.loop.snapshot().phase, 'confirming'); h.loop.rejectTranscript()
    h.input().final('another unreliable command', 0.1)
    assert.equal(h.loop.snapshot().phase, 'confirming'); h.loop.rejectTranscript()
    assert.equal(h.loop.snapshot().enabled, true)
    assert.deepEqual(h.calls.turns, [])
    h.loop.start(); h.finish(); await settle()
    h.input().final('open Flipkart', 0.95); h.loop.confirmTranscript()
    assert.deepEqual(h.calls.turns, ['open Flipkart'])
  } finally { h.loop.stop(false) }
})
test('short read-only controls accept a bounded score while prices and destinations keep the strict gate; stop always stops', async () => {
  for (const [text, accepted] of [['Open Amazon', true], ['scroll down', true], ['open https://example.com', false], ['budget 2000', false], ['confirm', false], ['open cart', false]] as const) {
    const h = voiceHarness()
    try {
      h.loop.start(); h.finish(); await settle()
      h.input().final(text, 0.48)
      if (accepted) { assert.deepEqual(h.calls.turns, [], text); h.loop.confirmTranscript() }
      assert.equal(h.calls.turns.length, accepted ? 1 : 0, text)
      h.loop.interrupt(); h.input().final('stop', 0.1)
      assert.equal(h.loop.snapshot().enabled, false)
    } finally { h.loop.stop(false) }
  }
})
test('an echoed assistant greeting never becomes a user command or a repeated conversation loop', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); const greeting = h.loop.snapshot().reply || ''; await settle()
    h.input().final(greeting, 0.95); h.finish(); await settle()
    h.input().final(greeting, 0.95); h.finish(); await settle()
    assert.deepEqual(h.calls.turns, [])
    assert.equal(h.loop.snapshot().enabled, false)
  } finally { h.loop.stop(false) }
})
test('unchanged clarification is bounded but genuine shopping detail progress keeps listening', async () => {
  for (const progressing of [false, true]) {
    const h = voiceHarness()
    try {
      h.loop.start(); h.finish(); await settle()
      for (let i = 0; i < 3; i++) {
        h.input().final(`detail ${i}`, 0.95); h.loop.confirmTranscript()
        h.resolve({ text: 'Please clarify the missing detail.', needsInput: true, progressKey: progressing ? `draft-${i}` : 'same-draft' })
        await new Promise((resolve) => setImmediate(resolve)); h.finish(); await settle()
      }
      assert.equal(h.loop.snapshot().enabled, progressing)
      assert.equal(h.calls.turns.length, 3)
    } finally { h.loop.stop(false) }
  }
})
test('repeated action failures pause rather than retrying the same failing conversation forever', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); h.finish(); await settle()
    for (let i = 0; i < 2; i++) {
      h.input().final('search phones', 0.95); h.loop.confirmTranscript()
      h.resolve({ text: 'Service unavailable', failed: true })
      await new Promise((resolve) => setImmediate(resolve)); h.finish(); await settle()
    }
    assert.equal(h.loop.snapshot().enabled, false)
    assert.equal(h.calls.turns.length, 2)
  } finally { h.loop.stop(false) }
})
test('explicit shopping preferences survive navigation and update across turns', () => {
  const first = updateShoppingPreferences('budget 20k, need 8 GB RAM black', { specs: {} })
  assert.deepEqual(first, { budget: '20000.00', specs: { RAM: '8gb', Colour: 'black' } })
  const afterNavigation = updateShoppingPreferences('Amazon kholo', first)
  assert.deepEqual(afterNavigation, first)
  const updated = updateShoppingPreferences('budget 15000', afterNavigation)
  assert.equal(updated.budget, '15000.00')
  assert.equal(updated.specs.RAM, '8gb')
  assert.equal(updateShoppingPreferences('clear budget', updated).budget, undefined)
})
test('questions, negation and contradictory requirements do not overwrite memory', () => {
  const original = { budget: '20000.00', specs: { RAM: '8gb' } }
  for (const question of ['does it have 4GB RAM?', 'not under 1000', 'under 20,00', 'budget 1000 or budget 2000', 'need 4GB RAM and 8GB RAM']) assert.deepEqual(updateShoppingPreferences(question, original), original)
})

test('greeting and help work without a product capture', () => {
  assert.match(planConversation('namaste', tabs).reply!, /main Vaani hoon/)
  assert.match(planConversation('help', tabs).reply!, /email draft/)
})

test('ASR sentence punctuation preserves browser commands, search words and explicit URLs', () => {
  assert.deepEqual(planConversation('Open Flipkart.', tabs).command, { kind: 'navigate', url: 'https://www.flipkart.com/' })
  assert.deepEqual(planConversation('Search headphones on Flipkart.', tabs).command, { kind: 'navigate', url: 'https://www.flipkart.com/search?q=headphones' })
  assert.deepEqual(planConversation('पीछे जाओ।', tabs).command, { kind: 'back' })
  assert.deepEqual(planConversation('Open first result.', tabs).command, { kind: 'open_result', index: 1 })
  assert.deepEqual(planConversation('open https://example.com/search?q=headphones.', tabs).command, { kind: 'navigate', url: 'https://example.com/search?q=headphones.' })
})
test('search clarification remembers the explicit query and chosen site', () => {
  const first = planConversation('search headphones', tabs)
  assert.equal(first.pendingSearch, 'headphones')
  assert.equal(first.command, undefined)
  assert.deepEqual(planConversation('Amazon par', tabs, first.pendingSearch).command, { kind: 'navigate', url: 'https://www.amazon.in/s?k=headphones' })
  assert.equal(planConversation('search headphones on flipkart', tabs).command?.kind, 'navigate')
})
test('common Hindi voice transcripts and Hinglish use the same command flow', () => {
  assert.deepEqual(planConversation('अमेज़न खोलो', tabs).command, { kind: 'navigate', url: 'https://www.amazon.in/' })
  assert.deepEqual(planConversation('अमेज़न पर हेडफोन खोजो', tabs).command, { kind: 'navigate', url: 'https://www.amazon.in/s?k=' + encodeURIComponent('हेडफोन') })
  assert.equal(planConversation('headphones search karo', tabs).pendingSearch, 'headphones')
  assert.equal(planConversation('please go back', tabs).command?.kind, 'back')
})
test('unsafe destinations are rejected; search input remains encoded data', () => {
  for (const url of ['javascript:alert(1)', 'http://example.com', 'https://user:pass@example.com', 'https://localhost/', 'https://127.1/', 'https://0x7f000001/', 'https://192.168.1.1/', 'https://shop.local/', 'https://example.com/checkout']) assert.equal(safeConversationUrl(url), null, url)
  assert.equal(planConversation('open javascript:alert(1)', tabs).command, undefined)
  const command = planConversation('search a&admin=true on amazon', tabs).command
  assert.ok(command?.kind === 'navigate')
  assert.equal(new URL(command.url).searchParams.get('k'), 'a&admin=true')
  assert.equal(new URL(command.url).searchParams.get('admin'), null)
})
test('negation, compound requests and questions never dispatch navigation', () => {
  for (const question of ['do not open amazon', 'amazon mat kholo', 'open amazon then checkout', 'can you explain how to open amazon?']) assert.equal(planConversation(question, tabs).command, undefined)
  assert.equal(planConversation('battery kitni hai?', tabs).analyze, true)
})
test('tab numbers use visible order and relative navigation uses current tab', () => {
  assert.deepEqual(planConversation('next tab', tabs, undefined, 'b').command, { kind: 'switch', tabId: 'a' })
  assert.deepEqual(planConversation('open tab 2', tabs, undefined, 'b').command, { kind: 'switch', tabId: 'b' })
  assert.equal(planConversation('open tab 99', tabs).command, undefined)
  assert.match(planConversation('where am i', tabs, undefined, 'b').reply!, /Second/)
})
test('scroll commands are explicit, bounded read-only operations', () => {
  assert.deepEqual(planConversation('scroll down', tabs).command, { kind: 'scroll_down' })
  assert.deepEqual(planConversation('upar jao', tabs).command, { kind: 'scroll_up' })
  assert.equal(planConversation('do not scroll down', tabs).command, undefined)
})

function nativeHarness() {
  const source = readFileSync(new URL('../electron/main.ts', import.meta.url), 'utf8')
  const start = source.indexOf('const conversationNavigationCancels =')
  const end = source.indexOf("ipcMain.on('browser:navigate'", start)
  const code = transformSync(source.slice(start, end), { loader: 'ts' }).code
  let handler: (event: string, data: Record<string, unknown>) => Promise<{ success: boolean; message: string }>
  const wc = Object.assign(new EventEmitter(), {
    id: 7, current: 'https://www.google.com/', calls: 0, stopped: false,
    getURL() { return this.current },
    async loadURL(url: string) { this.calls++; this.current = url },
    stop() { this.stopped = true }, reload() { this.calls++ },
    async executeJavaScript(code: string): Promise<unknown> { return code.includes('function highlightObservedLink') ? false : true },
    navigationHistory: { canGoBack: () => false, canGoForward: () => false, getActiveIndex: () => 0, getEntryAtIndex: () => null },
  })
  new Function('ipcMain', 'assertTrustedUi', 'views', 'activeTabId', 'mainWindow', 'documentVersions', 'retailerProfile', 'extractOfferCandidates', 'highlightObservedLink', 'showAgentCursor', 'blockedDestination', `const switchActiveTab = (id) => { activeTabId = id };\n${code}`)(
    { handle: (_name: string, fn: typeof handler) => { handler = fn } },
    (event: string) => { if (event !== 'trusted') throw new Error('Untrusted frame') },
    new Map([['a', { webContents: wc }], ['b', { webContents: wc }]]), 'a', { isFocused: () => true }, new Map(), retailerProfile, extractOfferCandidates, highlightObservedLink, async () => {}, blockedDestination,
  )
  return { call: (data: Record<string, unknown>, event = 'trusted') => handler!(event, { tabId: 'a', expectedUrl: 'https://www.google.com/', ...data }), wc }
}
test('native executor rejects foreign frames, stale tabs and unsafe URLs', async () => {
  const { call, wc } = nativeHarness()
  await assert.rejects(call({ kind: 'navigate', url: 'https://example.com/' }, 'foreign'), /Untrusted/)
  for (const data of [{ kind: 'navigate', url: 'javascript:alert(1)' }, { kind: 'navigate', url: 'https://127.0.0.1/' }, { kind: 'navigate', url: 'https://example.com/checkout' }, { kind: 'navigate', url: 'https://example.com/', tabId: 'other' }, { kind: 'navigate', url: 'https://example.com/', expectedUrl: 'https://old.test/' }]) assert.equal((await call(data)).success, false)
  assert.equal(wc.calls, 0)
})
test('actual page-load receipt resolves navigation and cleans listeners', async () => {
  const { call, wc } = nativeHarness()
  const promise = call({ kind: 'navigate', url: 'https://example.com/' })
  wc.emit('did-finish-load')
  assert.equal((await promise).success, true)
  assert.equal(wc.listenerCount('did-finish-load'), 0)
  assert.equal(wc.listenerCount('did-fail-load'), 0)
})
test('failed loads and unavailable history do not claim success', async () => {
  const { call, wc } = nativeHarness()
  assert.equal((await call({ kind: 'back' })).success, false)
  const promise = call({ kind: 'navigate', url: 'https://example.com/' })
  wc.emit('did-fail-load', {}, -105, 'private diagnostic', 'https://example.com/', true)
  const result = await promise
  assert.equal(result.success, false)
  assert.ok(!result.message.includes('private diagnostic'))
})
test('stop settles pending navigation after its URL changes', async () => {
  const { call, wc } = nativeHarness()
  const promise = call({ kind: 'navigate', url: 'https://example.com/' })
  assert.equal((await call({ kind: 'stop' })).success, true)
  assert.equal((await promise).success, false)
  assert.equal(wc.stopped, true)
  assert.equal(wc.listenerCount('did-finish-load'), 0)
})
test('native scroll reports movement and tab switching requires an existing tab', async () => {
  const { call } = nativeHarness()
  assert.equal((await call({ kind: 'scroll_down' })).success, true)
  assert.equal((await call({ kind: 'switch', targetTabId: 'missing' })).success, false)
  assert.equal((await call({ kind: 'switch', targetTabId: 'b' })).success, true)
})
test('opening a shopping result uses canonical observed links and a load receipt', async () => {
  const { call, wc } = nativeHarness()
  wc.current = 'https://www.amazon.in/s?k=headphones'
  wc.executeJavaScript = async () => ['https://www.amazon.in/dp/B09V3KXJPB']
  const promise = call({ kind: 'open_result', index: 1, expectedUrl: wc.current })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(wc.current, 'https://www.amazon.in/dp/B09V3KXJPB')
  wc.emit('did-finish-load')
  assert.equal((await promise).success, true)
})
test('result links cannot escape retailer origin and stop invalidates a pending read', async () => {
  const { call, wc } = nativeHarness()
  wc.current = 'https://www.amazon.in/s?k=headphones'
  wc.executeJavaScript = async () => ['https://attacker.test/dp/B09V3KXJPB']
  assert.equal((await call({ kind: 'open_result', index: 1, expectedUrl: wc.current })).success, false)
  let complete: (value: unknown) => void = () => {}
  wc.executeJavaScript = () => new Promise((resolve) => { complete = resolve })
  const pending = call({ kind: 'open_result', index: 1, expectedUrl: wc.current })
  await call({ kind: 'stop', expectedUrl: wc.current })
  complete(['https://www.amazon.in/dp/B09V3KXJPB'])
  assert.equal((await pending).success, false)
  assert.equal(wc.calls, 0)
})
test('packaged result extraction handles product links as data and drops tracking', async () => {
  const { call, wc } = nativeHarness()
  wc.current = 'https://www.amazon.in/s?k=headphones'
  wc.executeJavaScript = async (script) => {
    const urls = ['https://www.amazon.in/dp/B09V3KXJPB?tracking=private', 'https://www.amazon.in/checkout', 'https://attacker.test/dp/B09V3KXJPB']
    const nodes = urls.map((href) => ({ closest: () => ({ href, getAttribute: () => href, getBoundingClientRect: () => ({ width: 100, height: 40 }) }) }))
    return new Function('document', 'window', `return ${script}`)(
      { querySelectorAll: () => nodes }, { location: new URL(wc.current) },
    )
  }
  const pending = call({ kind: 'open_result', index: 1, expectedUrl: wc.current })
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(wc.current, 'https://www.amazon.in/dp/B09V3KXJPB')
  wc.emit('did-finish-load')
  assert.equal((await pending).success, true)
})

test('native step journal deduplicates execution and refuses identity reuse', async () => {
  const { call, wc } = nativeHarness()
  const data = { kind: 'navigate', url: 'https://example.com/', executionId: 'stable-step', expectedDocumentId: 'document-7-0' }
  const first = call(data), duplicate = call(data)
  assert.equal(wc.calls, 1)
  assert.equal((await call({ ...data, url: 'https://other.test/' })).success, false)
  wc.emit('did-finish-load')
  assert.equal((await first).success, true)
  assert.deepEqual(await duplicate, await first)
  assert.equal((await call(data)).success, true)
  assert.equal(wc.calls, 1)
})
test('an orchestrated step cannot execute against a reloaded same-URL document', async () => {
  const { call, wc } = nativeHarness()
  assert.equal((await call({ kind: 'navigate', url: 'https://example.com/', executionId: 'stale-step', expectedDocumentId: 'document-7-old' })).success, false)
  assert.equal(wc.calls, 0)
})
