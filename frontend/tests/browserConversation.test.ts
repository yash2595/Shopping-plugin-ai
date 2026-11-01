import { test } from 'node:test'
import assert from 'node:assert/strict'
import { EventEmitter } from 'node:events'
import { readFileSync } from 'node:fs'
import { transformSync } from 'esbuild'
import { planConversation, safeConversationUrl, updateShoppingPreferences, planBrowserFeedback, rememberBrowserOutcome, isMarketShoppingRequest } from '../src/utils/browserConversation.ts'
import { VoiceConversation, createBrowserVoiceIO, createLocalVoiceIO, speechSegments, type VoiceIO, type LocalVoiceApi } from '../src/services/voiceConversation.ts'

const tabs = [{ id: 'a', title: 'First', url: 'https://www.google.com/' }, { id: 'b', title: 'Second', url: 'https://www.amazon.in/' }]

test('detailed shoe needs start a cross-store dialogue without overriding explicit site or negation', () => {
  for (const request of ['mujhe ek Puma 10no. black shoes lena hai', 'I need Nike shoes size 10', 'compare prices across stores']) assert.equal(isMarketShoppingRequest(request), true)
  for (const request of ['do not buy Puma black shoes', 'search shoes on Flipkart', 'open first result', 'I need shoes']) assert.equal(isMarketShoppingRequest(request), false)
  assert.match(planConversation('aap kaise ho', tabs).reply!, /Main theek hoon/)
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
    assert.deepEqual(constraints, { audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false })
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
  assert.ok(parts.length > 1); assert.ok(parts.every((part) => Array.from(part).length <= 200))
  assert.equal(parts.join(' ').replace(/\s+/g, ''), original.trim().replace(/\s+/g, ''))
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
  let deferred: ((reply: string) => void) | undefined
  const io: VoiceIO = {
    listen: (callbacks) => { input = callbacks; calls.listened++; return () => { calls.stopped++ } },
    speak: (text, done) => { calls.spoken.push(text); finished = done; return () => { calls.stopped++ } },
  }
  const loop = new VoiceConversation(io, { allowed: () => calls.allowed, changed: () => {},
    interrupt: () => { calls.interrupted++ }, turn: async (text) => { calls.turns.push(text); return new Promise<string>((resolve) => { deferred = resolve }) } })
  return { calls, loop, input: () => input, finish: () => finished(), resolve: (text: string) => deferred!(text) }
}
const settle = () => new Promise((resolve) => setTimeout(resolve, 390))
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
  instance.onerror({ error: 'network' }); assert.match(errors[0], /unavailable/)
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
test('voice session speaks, listens, auto-submits a final utterance, speaks the reply, then listens again without echo', async () => {
  const h = voiceHarness()
  try {
    h.loop.start(); assert.equal(h.loop.snapshot().phase, 'speaking'); assert.equal(h.calls.listened, 0)
    h.finish(); await settle(); assert.equal(h.loop.snapshot().phase, 'listening')
    const oldInput = h.input()
    oldInput.partial('headphones'); assert.deepEqual(h.calls.turns, [])
    oldInput.final('Flipkart par headphones search karo', 0.95)
    oldInput.final('duplicate', 0.95)
    assert.deepEqual(h.calls.turns, ['Flipkart par headphones search karo'])
    assert.equal(h.loop.snapshot().phase, 'thinking'); assert.ok(h.calls.stopped >= 2)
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
    const old = h.input(); old.final('open first result', 0.9)
    h.loop.interrupt(); assert.equal(h.loop.snapshot().phase, 'listening')
    h.resolve('obsolete answer'); await new Promise((resolve) => setImmediate(resolve))
    assert.equal(h.calls.spoken.length, 1)
    old.final('open another', 1); assert.equal(h.calls.turns.length, 1)
    h.loop.stop(); h.input().final('late transcript', 1); assert.equal(h.calls.turns.length, 1)
  } finally { h.loop.stop(false) }
})
test('no consent, unclear speech, provider errors and withdrawn permission never execute a voice command', async () => {
  const h = voiceHarness()
  try {
    h.calls.allowed = false; h.loop.start(); assert.equal(h.calls.spoken.length, 0); assert.equal(h.calls.listened, 0)
    h.calls.allowed = true; h.loop.start(); h.finish(); await settle()
    h.input().final('open first result', 0.2); assert.deepEqual(h.calls.turns, []); assert.equal(h.loop.snapshot().phase, 'speaking')
    h.finish(); await settle(); h.input().final('open amazon', 0); assert.deepEqual(h.calls.turns, [])
    h.finish(); await settle(); h.input().error('provider unavailable'); assert.equal(h.loop.snapshot().enabled, false)
    assert.equal(h.loop.snapshot().phase, 'error')
    h.loop.start(); h.finish(); await settle(); h.calls.allowed = false; h.input().final('open amazon', 0.99)
    assert.deepEqual(h.calls.turns, [])
    assert.equal(h.loop.snapshot().enabled, false)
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
  assert.match(planConversation('namaste', tabs).reply!, /Saarthi/)
  assert.match(planConversation('help', tabs).reply!, /checkout/)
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
    async executeJavaScript(_code: string): Promise<unknown> { return true },
    navigationHistory: { canGoBack: () => false, canGoForward: () => false },
  })
  new Function('ipcMain', 'assertTrustedUi', 'views', 'activeTabId', 'mainWindow', 'documentVersions', `const switchActiveTab = (id) => { activeTabId = id };\n${code}`)(
    { handle: (_name: string, fn: typeof handler) => { handler = fn } },
    (event: string) => { if (event !== 'trusted') throw new Error('Untrusted frame') },
    new Map([['a', { webContents: wc }], ['b', { webContents: wc }]]), 'a', { isFocused: () => true }, new Map(),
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
    const nodes = urls.map((href) => ({ closest: () => ({ href, getBoundingClientRect: () => ({ width: 100, height: 40 }) }) }))
    return new Function('document', 'location', 'getComputedStyle', `return ${script}`)(
      { querySelectorAll: () => nodes }, new URL(wc.current), () => ({ display: 'block', visibility: 'visible' }),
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
