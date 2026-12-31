import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  VOICE_CAPTURE_LIMITS, VoiceConversation, createLocalVoiceIO, describeVoiceStatus,
  playbackNotReadyMessage, transcriptionNotReadyMessage,
  type LocalVoiceApi, type VoiceIO, type VoiceState,
} from '../src/services/voiceConversation.ts'

const src = (rel: string) => readFileSync(new URL(`../${rel}`, import.meta.url), 'utf8')
const settle = () => new Promise((resolve) => setTimeout(resolve, 390))
const tick = () => new Promise((resolve) => setImmediate(resolve))

function harness(speakImpl?: VoiceIO['speak']) {
  const calls = { listened: 0, listenFinished: 0, speakCancelled: 0, interrupted: 0, turns: [] as string[], spoken: [] as string[] }
  let input!: Parameters<VoiceIO['listen']>[0]
  let finishSpeak!: () => void
  const io: VoiceIO = {
    listen: (callbacks) => {
      input = callbacks; calls.listened++
      const cancel = (() => {}) as ReturnType<VoiceIO['listen']>
      cancel.finish = () => { calls.listenFinished++; callbacks.processing?.(); callbacks.final('lambi baat bol li', 0.95) }
      return cancel
    },
    speak: speakImpl ?? ((text, done) => { calls.spoken.push(text); finishSpeak = done; return () => { calls.speakCancelled++ } }),
  }
  const states: VoiceState[] = []
  const loop = new VoiceConversation(io, {
    allowed: () => true,
    changed: (state) => states.push(state),
    interrupt: () => { calls.interrupted++ },
    turn: async (text) => { calls.turns.push(text); return `Jawab: ${text}` },
  })
  return { calls, loop, states, input: () => input, finish: () => finishSpeak?.() }
}

test('transcript dikhta hai, sudhara hua text hi jata hai', async () => {
  const h = harness()
  try {
    h.loop.start(); h.finish(); await settle()
    h.input().final('Flipkart par hedphone dikhao', 0.95)
    assert.deepEqual(h.calls.turns, [])
    assert.equal(h.loop.snapshot().phase, 'confirming')
    assert.equal(h.loop.snapshot().pendingTranscript, 'Flipkart par hedphone dikhao')
    assert.match(h.loop.snapshot().message, /Maine ye suna: “Flipkart par hedphone dikhao”/)
    assert.match(h.loop.snapshot().message, /3 second me apne aap aage bhej dungi/)
    // Khali sudhaar aage nahi jata, confirm card wahi rehta hai.
    h.loop.confirmTranscript('   ')
    assert.deepEqual(h.calls.turns, []); assert.equal(h.loop.snapshot().phase, 'confirming')
    h.loop.confirmTranscript('Flipkart par headphone dikhao')
    await tick()
    assert.deepEqual(h.calls.turns, ['Flipkart par headphone dikhao'])
    assert.equal(h.loop.snapshot().pendingTranscript, '')
  } finally { h.loop.stop(false) }
})

test('galat suna to Dobara bolo: kuch aage nahi gaya, phir sunta hai', async () => {
  const h = harness()
  try {
    h.loop.start(); h.finish(); await settle()
    const listenedBefore = h.calls.listened
    h.input().final('galat suna hua', 0.95)
    h.loop.rejectTranscript()
    assert.deepEqual(h.calls.turns, [])
    assert.equal(h.loop.snapshot().phase, 'listening')
    assert.equal(h.calls.listened, listenedBefore + 1)
    assert.match(h.loop.snapshot().message, /wo baat aage nahi bheji/)
    h.input().final('sahi baat', 0.95); h.loop.confirmTranscript(); await tick()
    assert.deepEqual(h.calls.turns, ['sahi baat'])
  } finally { h.loop.stop(false) }
})

test('Bolna roko: awaaz band, session chalu, phir sunta hai; late done kuch nahi karta', async () => {
  const h = harness()
  try {
    h.loop.start(); h.loop.submit('jawab sunao'); await tick()
    assert.equal(h.loop.snapshot().phase, 'speaking')
    h.loop.stopSpeaking()
    assert.equal(h.calls.speakCancelled, 1)
    assert.equal(h.loop.snapshot().enabled, true)
    assert.equal(h.loop.snapshot().phase, 'listening')
    assert.equal(h.loop.snapshot().audible, false)
    assert.match(h.loop.snapshot().message, /Bolna rok diya/)
    assert.equal(h.calls.interrupted, 1)
    const listened = h.calls.listened
    h.finish(); await settle()
    assert.equal(h.calls.listened, listened)
    assert.equal(h.loop.snapshot().phase, 'listening')
  } finally { h.loop.stop(false) }
})

test('naya jawab aaye to purani awaaz band ho jati hai', async () => {
  const h = harness()
  try {
    h.loop.start(); h.loop.submit('purana sawaal'); await tick()
    assert.equal(h.loop.snapshot().phase, 'speaking')
    h.loop.submit('naya sawaal')
    assert.equal(h.calls.speakCancelled, 1)
    await tick()
    assert.deepEqual(h.calls.turns, ['purana sawaal', 'naya sawaal'])
    assert.equal(h.calls.spoken.at(-1), 'Jawab: naya sawaal')
  } finally { h.loop.stop(false) }
})

test('local IO me dusra speak pehle wale ko khud band karta hai', async () => {
  const wav = btoa('RIFF' + String.fromCharCode(40, 0, 0, 0) + 'WAVE' + 'audio')
  let stopped = 0, played = 0
  class Engine {
    state = 'running'; destination = {}
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    decodeAudioData() { return Promise.resolve({}) }
    createBufferSource() {
      const source = { buffer: null, onended: null as (() => void) | null, connect() {}, disconnect() {},
        start() { played++ }, stop() { stopped++; source.onended?.() } }
      return source
    }
  }
  const api: LocalVoiceApi = {
    getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'gemini', output_provider: 'gemini' }),
    synthesizeLocalSpeech: async () => ({ audio_base64: wav, content_type: 'audio/wav' }),
    transcribeLocalAudio: async () => ({ text: 'x', confidence: 0.9 }),
  }
  const io = createLocalVoiceIO(api, { AudioContext: Engine } as unknown as Window)
  io.speak('pehla jawab', () => assert.fail('purana jawab pura nahi hona chahiye'), () => assert.fail('purana jawab error nahi dena chahiye'))
  await tick(); await tick()
  assert.equal(played, 1)
  const cancelSecond = io.speak('dusra jawab', () => {}, () => assert.fail('dusra jawab error nahi dena chahiye'))
  assert.equal(stopped, 1)
  await tick(); await tick()
  assert.equal(played, 2)
  cancelSecond(); io.dispose?.()
})

test('playback taiyaar na ho to nakli bol diya nahi: jawab screen par, wajah saaf, sunna jaari', async () => {
  const notReady = { enabled: true, transcription_ready: true, playback_ready: false, stt_provider: 'gemini', output_provider: 'inworld' }
  const h = harness((_text, _done, error) => { queueMicrotask(() => error(playbackNotReadyMessage(notReady))); return () => {} })
  try {
    h.loop.start()
    h.input().final('jawab sunao', 0.95); h.loop.confirmTranscript()
    await tick(); await settle()
    const state = h.loop.snapshot()
    assert.equal(state.enabled, true)
    assert.equal(state.audible, false)
    assert.equal(state.phase, 'listening')
    assert.ok(state.reply)
    assert.match(state.message, /Inworld awaaz taiyaar nahi hai/)
    assert.match(state.message, /key yahan frontend me kabhi nahi dalti/)
    assert.match(state.message, /Jawab screen par likha hai, awaaz me nahi bola gaya/)
    assert.doesNotMatch(state.message, /bol diya|bola gaya hai/)
  } finally { h.loop.stop(false) }
})

test('local IO: playback_ready bina synthesize bulata hi nahi, imaandaar error deta hai', async () => {
  let synthesized = 0
  class Engine { state = 'running'; resume() { return Promise.resolve() } close() { this.state = 'closed'; return Promise.resolve() } }
  const io = createLocalVoiceIO({
    getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: false, playback_ready: false, stt_provider: 'gemini', output_provider: 'gemini', gemini: false }),
    synthesizeLocalSpeech: async () => { synthesized++; throw new Error('nahi bulana tha') },
    transcribeLocalAudio: async () => { throw new Error('nahi bulana tha') },
  }, { AudioContext: Engine, navigator: {} } as unknown as Window)
  const speakError = await new Promise<string>((resolve) => io.speak('Jawab', () => resolve('done'), resolve))
  assert.match(speakError, /Gemini awaaz taiyaar nahi hai/)
  assert.match(speakError, /screen par likha hai, awaaz me nahi bola gaya/)
  assert.equal(synthesized, 0)
  const listenError = await new Promise<string>((resolve) => io.listen({
    partial() {}, final: () => resolve('final'), error: resolve, end: () => resolve('end'),
  }))
  assert.match(listenError, /Sunne wala \(STT\) Gemini taiyaar nahi hai/)
  assert.match(listenError, /server ki setting me dalni hogi/)
  io.dispose?.()
})

test('voice status imaandaar Hinglish: provider kaun sa, ready ya wajah', () => {
  const ready = describeVoiceStatus({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'inworld', output_provider: 'inworld', voice_name: 'Aarav' })
  assert.match(ready[0], /Sunne wala \(STT\): Inworld — taiyaar hai\. Awaaz Inworld se samjhi jayegi\./)
  assert.match(ready[1], /Bolne wali awaaz \(TTS\): Inworld, awaaz ka naam Aarav — taiyaar hai\. Jawab Inworld ki awaaz me bola jayega\./)
  const inworldBinaKey = describeVoiceStatus({ enabled: true, transcription_ready: false, playback_ready: false, stt_provider: 'inworld', output_provider: 'inworld' })
  assert.match(inworldBinaKey[0], /Sunne wala \(STT\) Inworld taiyaar nahi hai.*Inworld ki key server par set na ho.*frontend me kabhi nahi dalti/)
  assert.match(inworldBinaKey[1], /Inworld awaaz taiyaar nahi hai.*screen par likha hai, awaaz me nahi bola gaya/)
  assert.match(transcriptionNotReadyMessage({ enabled: true, transcription_ready: false, playback_ready: true, stt_provider: 'inworld' }), /awaaz Inworld se samjhi jani thi/)
  const local = describeVoiceStatus({ enabled: true, transcription_ready: true, playback_ready: true, output_provider: 'windows' })
  assert.match(local[0], /koi provider set nahi hai/)
  assert.match(local[1], /Windows ki local awaaz — taiyaar hai/)
  const binaKey = describeVoiceStatus({ enabled: true, transcription_ready: false, playback_ready: false, stt_provider: 'gemini', output_provider: 'gemini' })
  assert.match(binaKey[0], /Gemini taiyaar nahi hai.*key yahan frontend me kabhi nahi dalti/)
  assert.match(binaKey[1], /Gemini awaaz taiyaar nahi hai.*screen par likha hai/)
  const geminiField = describeVoiceStatus({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'local', output_provider: 'windows', gemini: false })
  assert.match(geminiField.at(-1)!, /Gemini server par set nahi hai/)
  assert.match(describeVoiceStatus(null)[0], /pata nahi chali.*Bina jaanche ready nahi bolungi/)
  assert.match(describeVoiceStatus({ enabled: false, transcription_ready: false, playback_ready: false })[0], /server par band hai/)
  assert.match(transcriptionNotReadyMessage({ enabled: true, transcription_ready: false, playback_ready: true, stt_provider: 'local' }), /local model taiyaar nahi hai/)
  for (const line of [...ready, ...binaKey]) assert.doesNotMatch(line, /transcription_ready|playback_ready|not configured|unavailable/i)
})

test('panel wiring: confirm card, Bolna roko, awaaz ki haalat; auto-send wala text gaya', () => {
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /Maine ye suna:/)
  assert.match(panel, /Haan, sahi hai — bhejo/)
  assert.match(panel, /Dobara bolo/)
  assert.match(panel, /confirmTranscript\(correctionText\)/)
  assert.match(panel, /rejectTranscript\(\)/)
  assert.match(panel, />Bolna roko</)
  assert.match(panel, /stopSpeaking\(\)/)
  assert.match(panel, /Awaaz ki haalat/)
  assert.match(panel, /describeVoiceStatus\(voiceInfo\)/)
  assert.match(panel, /getLocalVoiceStatus\(\)/)
  const voice = src('src/services/voiceConversation.ts')
  for (const gone of ['apne aap bhej di jati', 'Interrupt and speak', 'Request timed out', 'Spoken request is too long']) {
    assert.ok(!panel.includes(gone), gone)
    assert.ok(!voice.includes(gone), gone)
  }
})


test('lambi baat seema: 90 second bolna, 4 second chuppi, Bol liya se khud bhejna', async () => {
  assert.deepEqual(VOICE_CAPTURE_LIMITS, {
    maxSpeechMs: 90_000, silenceMs: 4_000, maxWaitMs: 20_000,
    maxTotalMs: 110_000, maxAudioBytes: 960_000,
  })
  const h = harness()
  try {
    h.loop.start(); h.finish(); await settle()
    assert.equal(h.loop.snapshot().phase, 'listening')
    assert.match(h.loop.snapshot().message, /90 second tak bol sakte ho; 4 second chup/)
    h.loop.finishListening()
    assert.equal(h.calls.listenFinished, 1)
    assert.equal(h.loop.snapshot().phase, 'confirming')
    assert.equal(h.loop.snapshot().pendingTranscript, 'lambi baat bol li')
    const panel = src('src/components/saarthi/SaarthiPanel.tsx')
    assert.match(panel, /Bol liya — ab bhejo/)
    assert.match(panel, /finishListening\(\)/)
    assert.match(panel, /\/90 second/)
  } finally { h.loop.stop(false) }
})

test('transcript 3 second baad apne aap jata hai, sudhaar par rukta hai', async () => {
  const h = harness()
  try {
    h.loop.start(); h.finish(); await settle()
    h.input().final('do hazaar ke joote', 0.95)
    assert.deepEqual(h.calls.turns, [])
    await new Promise((resolve) => setTimeout(resolve, 3200))
    assert.deepEqual(h.calls.turns, ['do hazaar ke joote'])
  } finally { h.loop.stop(false) }
})

test('analyser zero (suspended context) par recording phenki nahi jati, STT ko jati hai', async () => {
  let transcribed = 0
  class Engine {
    state = 'suspended'; destination = {}
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
    createAnalyser() {
      return { fftSize: 1024, connect() {}, disconnect() {},
        getFloatTimeDomainData(samples: Float32Array) { samples.fill(0) } }
    }
  }
  class Recorder {
    static isTypeSupported() { return true }
    state = 'inactive'; ondataavailable: ((e: { data: Blob }) => void) | null = null
    onstop: (() => void) | null = null; onerror: (() => void) | null = null
    start() { this.state = 'recording'; this.ondataavailable?.({ data: new Blob(['awaaz'], { type: 'audio/webm' }) }) }
    stop() { this.state = 'inactive'; this.onstop?.() }
  }
  const track = { label: 'Test Mic', stop() {} }
  const host = {
    AudioContext: Engine, MediaRecorder: Recorder,
    navigator: { mediaDevices: { getUserMedia: async () => ({ getAudioTracks: () => [track], getTracks: () => [track] }) } },
  } as unknown as Window
  const io = createLocalVoiceIO({
    getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'gemini', output_provider: 'gemini' }),
    synthesizeLocalSpeech: async () => { throw new Error('nahi bulana tha') },
    transcribeLocalAudio: async () => { transcribed++; return { text: 'do hazaar ke joote', confidence: 0.9 } },
  }, host)
  const result = await new Promise<string>((resolve) => {
    const handle = io.listen({
      partial() {}, final: (text) => resolve(`final:${text}`),
      error: (message) => resolve(`error:${message}`), end: () => resolve('end'),
      quiet: () => resolve('quiet'),
    })
    setTimeout(() => handle.finish?.(), 120)
  })
  assert.equal(result, 'final:do hazaar ke joote')
  assert.equal(transcribed, 1)
  io.dispose?.()
})

test('server TTS rate-limit par browser local awaaz fallback bolti hai', async () => {
  let spoken = ''
  class Engine { state = 'running'; resume() { return Promise.resolve() } close() { this.state = 'closed'; return Promise.resolve() } }
  class Utterance { voice: unknown = null; lang = ''; text: string; onstart: (() => void) | null = null; onend: (() => void) | null = null; onerror: (() => void) | null = null; constructor(text: string) { this.text = text } }
  const host = {
    AudioContext: Engine, SpeechSynthesisUtterance: Utterance,
    speechSynthesis: {
      getVoices: () => [{ lang: 'hi-IN', localService: true }],
      cancel() {}, speak(u: Utterance) { spoken = u.text; u.onstart?.(); u.onend?.() },
    },
  } as unknown as Window
  const io = createLocalVoiceIO({
    getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'gemini', output_provider: 'gemini' }),
    synthesizeLocalSpeech: async () => { throw Object.assign(new Error('rate'), { code: 'GEMINI_TTS_RATE_LIMITED' }) },
    transcribeLocalAudio: async () => ({ text: 'x', confidence: 0.9 }),
  }, host)
  const result = await new Promise<string>((resolve) => io.speak('Jawab suno', () => resolve('done'), resolve))
  assert.equal(result, 'done')
  assert.equal(spoken, 'Jawab suno')
  io.dispose?.()
})

// ---- 2026-12-31 jad-audit: neeche wale test un raaston ke hain jo
// live par baar-baar fail ho rahe the. ----
import {
  createVadGate, encodeMulawWav, mixdownResample, pickRecorderMime, speechTimeoutMs,
} from '../src/services/voiceConversation.ts'
import { detectWakeWord } from '../src/utils/wakeWord.ts'

test('seva busy/limit par session band nahi hota, ruk ke khud phir sunta hai', async () => {
  const h = harness()
  try {
    h.loop.start(); h.finish(); await settle()
    const listenedBefore = h.calls.listened
    h.input().error('Awaaz wali seva abhi busy hai. Kuch second ruk ke dobara bolo.')
    assert.equal(h.loop.snapshot().enabled, true)
    assert.match(h.loop.snapshot().message, /6 second ruk ke khud phir sunungi/)
    assert.equal(h.calls.listened, listenedBefore)
    await new Promise((resolve) => setTimeout(resolve, 6300))
    assert.equal(h.calls.listened, listenedBefore + 1)
    assert.equal(h.loop.snapshot().phase, 'listening')
    h.input().error('Awaaz wali seva ki limit lag gayi hai. Ek minute ruk ke dobara bolo — kuch bheja nahi gaya.')
    assert.equal(h.loop.snapshot().enabled, true)
    assert.match(h.loop.snapshot().message, /20 second ruk ke khud phir sunungi/)
  } finally { h.loop.stop(false) }
})

test('VAD: pankhe ka shor bolna nahi banta, shor se upar ki awaaz banti hai', () => {
  const fan = createVadGate(0.01)
  for (let i = 0; i < 20; i++) assert.equal(fan.update(0.01, false), false)
  assert.equal(fan.update(0.06, false), true)
  const seekha = createVadGate()
  let last = true
  for (let i = 0; i < 30; i++) last = seekha.update(0.01, true)
  assert.ok(seekha.floor > 0.004)
  assert.equal(seekha.update(0.01, true), false)
  assert.equal(last, false)
  const shant = createVadGate()
  assert.equal(shant.update(0.004, false), true)
  assert.equal(shant.update(0.001, false), false)
})

test('Safari mime: mp4 chuna jaata hai, mu-law WAV backend ki seema me hai', () => {
  assert.equal(pickRecorderMime((mime) => mime === 'audio/mp4'), 'audio/mp4')
  assert.equal(pickRecorderMime((mime) => mime.includes('webm')), 'audio/webm;codecs=opus')
  assert.equal(pickRecorderMime(() => false), undefined)
  const wav = encodeMulawWav(new Float32Array(8000 * 110))
  assert.equal(String.fromCharCode(...wav.slice(0, 4)), 'RIFF')
  assert.equal(String.fromCharCode(...wav.slice(8, 12)), 'WAVE')
  assert.ok(wav.length <= 960_000)
  assert.equal(wav[44], 0xff)
  const loud = encodeMulawWav(new Float32Array([0.9, -0.9]))
  assert.notEqual(loud[44], loud[45])
  const mono = mixdownResample([new Float32Array(48000).fill(0.5)], 48000)
  assert.equal(mono.length, 8000)
  assert.ok(Math.abs(mono[0] - 0.5) < 0.001)
})

function fakeListenHost(options: {
  mime?: string; supported?: (mime: string) => boolean; level?: number
  getUserMedia?: () => Promise<unknown>; track?: Record<string, unknown>; chunkSize?: number
  decode?: () => Promise<unknown>
}) {
  class Engine {
    state = 'running'; destination = {}
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    createMediaStreamSource() { return { connect() {}, disconnect() {} } }
    createAnalyser() {
      return { fftSize: 1024, connect() {}, disconnect() {},
        getFloatTimeDomainData(samples: Float32Array) { samples.fill(options.level ?? 0.02) } }
    }
    decodeAudioData() {
      return options.decode ? options.decode() : Promise.resolve({
        numberOfChannels: 1, sampleRate: 48000,
        getChannelData: () => new Float32Array(48000).fill(0.2),
      })
    }
  }
  class Recorder {
    static isTypeSupported(mime: string) { return options.supported ? options.supported(mime) : true }
    state = 'inactive'; mimeType = options.mime ?? 'audio/webm;codecs=opus'
    ondataavailable: ((e: { data: Blob }) => void) | null = null
    onstop: (() => void) | null = null; onerror: (() => void) | null = null
    start() { this.state = 'recording'; this.ondataavailable?.({ data: new Blob(['x'.repeat(options.chunkSize ?? 4000)], { type: this.mimeType }) }) }
    stop() { if (this.state !== 'recording') return; this.state = 'inactive'; this.onstop?.() }
  }
  const track = options.track ?? { label: 'Test Mic', stop() {} }
  return {
    AudioContext: Engine, MediaRecorder: Recorder,
    navigator: { mediaDevices: { getUserMedia: options.getUserMedia ?? (async () => ({ getAudioTracks: () => [track], getTracks: () => [track] })) } },
  } as unknown as Window
}
const readyApi = (over: Partial<LocalVoiceApi> = {}): LocalVoiceApi => ({
  getLocalVoiceStatus: async () => ({ enabled: true, transcription_ready: true, playback_ready: true, stt_provider: 'gemini', output_provider: 'gemini' }),
  synthesizeLocalSpeech: async () => { throw new Error('nahi bulana tha') },
  transcribeLocalAudio: async () => ({ text: 'joote dikhao', confidence: 0.9 }),
  ...over,
})

test('Safari mp4 recording WAV ban kar STT ko jaati hai', async () => {
  let clipType = '', clipSize = 0
  const io = createLocalVoiceIO(readyApi({
    transcribeLocalAudio: async (clip) => { clipType = clip.type; clipSize = clip.size; return { text: 'joote dikhao', confidence: 0.9 } },
  }), fakeListenHost({ mime: 'audio/mp4', supported: (mime) => mime === 'audio/mp4' }))
  const result = await new Promise<string>((resolve) => {
    const handle = io.listen({
      partial() {}, final: (text) => resolve(`final:${text}`),
      error: (message) => resolve(`error:${message}`), end: () => resolve('end'), quiet: () => resolve('quiet'),
    })
    setTimeout(() => handle.finish?.(), 80)
  })
  assert.equal(result, 'final:joote dikhao')
  assert.equal(clipType, 'audio/wav')
  assert.equal(clipSize, 44 + 8000)
  io.dispose?.()
})

test('bytes seema paar ho to boli baat phenki nahi jaati, utni bhej di jaati hai', async () => {
  let transcribed = 0
  const host = fakeListenHost({ chunkSize: 950_000 })
  const io = createLocalVoiceIO(readyApi({
    transcribeLocalAudio: async () => { transcribed++; return { text: 'lambi baat', confidence: 0.9 } },
  }), host)
  const result = await new Promise<string>((resolve) => {
    io.listen({
      partial() {}, final: (text) => resolve(`final:${text}`),
      error: (message) => resolve(`error:${message}`), end: () => resolve('end'),
    })
  })
  assert.equal(result, 'final:lambi baat')
  assert.equal(transcribed, 1)
  io.dispose?.()
})

test('mic asthaayi busy ho to ek baar ruk ke phir maanga jaata hai', async () => {
  let calls = 0
  const track = { label: 'Test Mic', stop() {} }
  const io = createLocalVoiceIO(readyApi(), fakeListenHost({
    getUserMedia: async () => {
      calls++
      if (calls === 1) throw Object.assign(new Error('busy'), { name: 'NotReadableError' })
      return { getAudioTracks: () => [track], getTracks: () => [track] }
    },
  }))
  const result = await new Promise<string>((resolve) => {
    const handle = io.listen({
      partial() {}, final: (text) => resolve(`final:${text}`),
      error: (message) => resolve(`error:${message}`), end: () => resolve('end'),
    })
    setTimeout(() => handle.finish?.(), 900)
  })
  assert.equal(result, 'final:joote dikhao')
  assert.equal(calls, 2)
  io.dispose?.()
})

test('mic pal-bhar mute ho to turn nahi marta, lamba mute wajah deta hai', async () => {
  const track: Record<string, unknown> = { label: 'Test Mic', stop() {} }
  const io = createLocalVoiceIO(readyApi(), fakeListenHost({ track }))
  const errors: string[] = []
  const handle = io.listen({
    partial() {}, final() {}, error: (message) => errors.push(message), end() {},
  })
  await new Promise((resolve) => setTimeout(resolve, 80))
  ;(track.onmute as () => void)()
  await new Promise((resolve) => setTimeout(resolve, 200))
  ;(track.onunmute as () => void)()
  await new Promise((resolve) => setTimeout(resolve, 1700))
  assert.deepEqual(errors, [])
  ;(track.onmute as () => void)()
  await new Promise((resolve) => setTimeout(resolve, 1700))
  assert.equal(errors.length, 1)
  assert.match(errors[0], /mute ho gaya/)
  handle(); io.dispose?.()
})

test('TTS beech me fail ho to local awaaz sirf bacha hissa bolti hai', async () => {
  const wav = btoa('RIFF' + String.fromCharCode(40, 0, 0, 0) + 'WAVE' + 'audio')
  let synthesized = 0, localSpoken = ''
  class Engine {
    state = 'running'; destination = {}
    resume() { return Promise.resolve() }
    close() { this.state = 'closed'; return Promise.resolve() }
    decodeAudioData() { return Promise.resolve({}) }
    createBufferSource() {
      const source = { buffer: null, onended: null as (() => void) | null, connect() {}, disconnect() {},
        start() { queueMicrotask(() => source.onended?.()) }, stop() { source.onended?.() } }
      return source
    }
  }
  class Utterance { voice: unknown = null; lang = ''; text: string; onstart: (() => void) | null = null; onend: (() => void) | null = null; onerror: (() => void) | null = null; constructor(text: string) { this.text = text } }
  const host = {
    AudioContext: Engine, SpeechSynthesisUtterance: Utterance,
    speechSynthesis: {
      getVoices: () => [{ lang: 'hi-IN', localService: true }],
      cancel() {}, speak(u: Utterance) { localSpoken += u.text; u.onstart?.(); u.onend?.() },
      addEventListener() {}, removeEventListener() {},
    },
  } as unknown as Window
  const io = createLocalVoiceIO(readyApi({
    synthesizeLocalSpeech: async () => {
      synthesized++
      if (synthesized === 1) return { audio_base64: wav, content_type: 'audio/wav' as const }
      throw Object.assign(new Error('rate'), { code: 'GEMINI_TTS_RATE_LIMITED' })
    },
  }), host)
  const text = 'Pehla hissa baj gaya hai aur ye kaafi lamba hai taaki pehla tukda alag bane. Dusra hissa bacha hai jo local awaaz bolegi, pehla dobara nahi bajega.'
  const result = await new Promise<string>((resolve) => io.speak(text, () => resolve('done'), resolve))
  assert.equal(result, 'done')
  assert.match(localSpoken, /Dusra hissa bacha hai/)
  assert.doesNotMatch(localSpoken, /Pehla hissa/)
  io.dispose?.()
})

test('speaker ki awaaz ka tukda echo hai, brain ko nahi jaata; lambi awaaz seema lambai se', async () => {
  assert.ok(speechTimeoutMs('x'.repeat(2000)) > 200_000)
  assert.equal(speechTimeoutMs('chhota'), 90_000)
  const h = harness()
  try {
    h.loop.start(); h.loop.submit('jawab sunao'); await tick()
    assert.equal(h.loop.snapshot().phase, 'speaking')
    h.finish(); await settle()
    h.input().final('Jawab: jawab sunao', 0.95)
    await tick()
    assert.deepEqual(h.calls.turns, ['jawab sunao'])
  } finally { h.loop.stop(false) }
})

test('wake word wani roop bhi pakadta hai, panel ke voice raaste jude hain', () => {
  assert.equal(detectWakeWord('Wani, ghadi dikhao').wake, true)
  const panel = src('src/components/saarthi/SaarthiPanel.tsx')
  assert.match(panel, /snapshot\.phase === 'listening' \|\| snapshot\.phase === 'confirming'/)
  assert.match(panel, /voiceSession\.phase === 'listening' \? voice\.current\?\.finishListening\(\)/)
  assert.match(panel, /if \(busy \|\| erasing\)/)
  assert.match(panel, /recognitionStartedAt/)
  assert.match(panel, /resultIndex/)
})

test('voice debug screen par exact haalat: mic, level, size, server, error', async () => {
  const h = harness()
  try {
    h.loop.start(); await settle()
    h.input().microphone?.('Headset Mic (USB)')
    h.input().inputLevel?.(0.42)
    h.input().debug?.({ recordingBytes: 51200, recordingSeconds: 6.4, format: 'audio/webm', speechDetected: true, peakPercent: 42 })
    h.input().processing?.()
    h.input().debug?.({ serverReply: 'transcript aaya', serverMs: 4200 })
    h.input().final('do hazaar ke joote', 0.9)
    const d = h.loop.snapshot().debug
    assert.equal(d?.micName, 'Headset Mic (USB)')
    assert.equal(d?.levelPercent, 42)
    assert.equal(d?.recordingBytes, 51200)
    assert.equal(d?.format, 'audio/webm')
    assert.equal(d?.serverReply, 'transcript aaya')
    assert.equal(d?.transcript, 'do hazaar ke joote')
    assert.equal(d?.error, '')
    const panel = src('src/components/saarthi/SaarthiPanel.tsx')
    assert.match(panel, /Voice debug — asal haalat/)
    assert.match(panel, /Debug copy karo/)
    assert.match(panel, /Error exact wajah/)
  } finally { h.loop.stop(false) }
})
