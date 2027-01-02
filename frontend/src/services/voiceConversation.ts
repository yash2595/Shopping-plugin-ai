import { SAARTHI_GREETING } from '../skills/saarthiSkills.ts'

export type VoicePhase = 'idle' | 'listening' | 'confirming' | 'thinking' | 'speaking' | 'error'
/** Screen par saaf debug: asal wajah dikhe, andaza nahi. Mic naam,
 * meter/peak level, recording size/samay/format, server jawab aur
 * error ki exact wajah yahi se panel me dikhti hai. */
export interface VoiceDebugInfo {
  stage?: string; micName?: string; micState?: string
  levelPercent?: number; peakPercent?: number; speechDetected?: boolean
  recordingBytes?: number; recordingSeconds?: number; format?: string
  serverReply?: string; serverMs?: number; transcript?: string
  confidence?: number | null; error?: string; at?: string
}
export interface VoiceState { enabled: boolean; phase: VoicePhase; transcript: string; message: string; audible?: boolean; reply?: string; microphone?: string; inputLevel?: number; pendingTranscript?: string; listeningSeconds?: number; speechStarted?: boolean; debug?: VoiceDebugInfo }

/** Lambi baat ke liye ek hi jagah seema: bolna shuru hone ke baad
 * 90 second tak, beech me 4 second ki chuppi par apne aap bhejta hai.
 * Bolna shuru karne ke liye 20 second intezaar; kul capture 110 second. */
export const VOICE_CAPTURE_LIMITS = {
  maxSpeechMs: 90_000,
  silenceMs: 4_000,
  maxWaitMs: 20_000,
  maxTotalMs: 110_000,
  maxAudioBytes: 960_000,
} as const

/** Backend /v1/ai/voice/status ka jawab. Key kabhi frontend me nahi aati —
 * sirf provider ka naam aur taiyaar hai ya nahi, yahi dikhta hai. */
export interface VoiceStatusInfo {
  enabled: boolean; transcription_ready: boolean; playback_ready: boolean
  processing?: string; output_provider?: string; voice_name?: string
  stt_provider?: string; playback_rate_limited?: boolean
  gemini?: boolean | string | { configured?: boolean; ready?: boolean; enabled?: boolean }
}

function providerLabel(raw?: string): string {
  const key = (raw || '').trim().toLowerCase()
  if (!key || ['none', 'off', 'disabled', 'not_configured'].includes(key)) return 'koi provider set nahi hai'
  const known: Record<string, string> = {
    gemini: 'Gemini', inworld: 'Inworld', windows: 'Windows ki local awaaz',
    local: 'local model (isi computer par)', whisper: 'local Whisper model',
    'faster-whisper': 'local Whisper model', faster_whisper: 'local Whisper model',
    browser: 'browser ki awaaz seva',
  }
  if (known[key]) return known[key]
  const clean = key.replace(/[^a-z0-9 _-]/g, '').replace(/[_-]+/g, ' ').trim().slice(0, 30)
  return clean ? `server par set provider (${clean})` : 'koi provider set nahi hai'
}
function geminiSet(status: VoiceStatusInfo): boolean | null {
  if (status.gemini === undefined) return null
  if (typeof status.gemini === 'boolean') return status.gemini
  if (typeof status.gemini === 'string') return !['', 'false', 'off', 'none', 'not_configured', 'missing'].includes(status.gemini.trim().toLowerCase())
  return Boolean(status.gemini.configured ?? status.gemini.ready ?? status.gemini.enabled)
}
const keyWaliWajah = (naam: string) =>
  `Ho sakta hai ${naam} ki key server par set na ho; key yahan frontend me kabhi nahi dalti, server ki setting me dalni hogi.`

export function transcriptionNotReadyMessage(status: VoiceStatusInfo): string {
  if (!status.enabled) return 'Bolke baat server par band hai, isliye mic se sunna abhi nahi hoga. Type karke baat ho sakti hai.'
  const provider = (status.stt_provider || '').trim().toLowerCase()
  if (provider === 'inworld') {
    return `Sunne wala (STT) Inworld taiyaar nahi hai — awaaz Inworld se samjhi jani thi. ${keyWaliWajah('Inworld')} Tab tak type karke baat karo.`
  }
  if (provider === 'gemini' || (!provider && geminiSet(status) === false)) {
    return `Sunne wala (STT) Gemini taiyaar nahi hai. ${keyWaliWajah('Gemini')} Tab tak type karke baat karo.`
  }
  if (['local', 'whisper', 'faster-whisper', 'faster_whisper'].includes(provider)) {
    return 'Sunne wala local model taiyaar nahi hai. Server par sunne wala model chalu karke dobara check karo. Tab tak type karke baat karo.'
  }
  return `Sunne wala (STT) taiyaar nahi hai — ${providerLabel(status.stt_provider)}. Server par sunne ki setting poori karke dobara check karo. Tab tak type karke baat karo.`
}

export function playbackNotReadyMessage(status: VoiceStatusInfo): string {
  const screenPar = 'Jawab screen par likha hai, awaaz me nahi bola gaya.'
  if (!status.enabled) return `Bolke baat server par band hai, isliye jawab awaaz me nahi bola gaya. ${screenPar}`
  const provider = (status.output_provider || '').trim().toLowerCase()
  if (provider === 'inworld') return `Bolne wali Inworld awaaz taiyaar nahi hai. ${keyWaliWajah('Inworld')} ${screenPar}`
  if (provider === 'gemini') return `Bolne wali Gemini awaaz taiyaar nahi hai. ${keyWaliWajah('Gemini')} ${screenPar}`
  if (provider === 'windows' || provider === 'local') {
    return `Bolne wali local awaaz taiyaar nahi hai. Server par local awaaz chalu karke dobara check karo. ${screenPar}`
  }
  return `Bolne wali awaaz (TTS) taiyaar nahi hai — ${providerLabel(status.output_provider)}. Server par bolne ki setting poori karke dobara check karo. ${screenPar}`
}

/** Screen par dikhne wali imaandaar haalat: kaun sa provider, taiyaar hai ya
 * nahi, aur nahi hai to plain Hinglish me wajah. Raw/English status kabhi nahi. */
export function describeVoiceStatus(status: VoiceStatusInfo | null): string[] {
  if (!status) {
    return ['Awaaz ki haalat abhi pata nahi chali — backend chalu hai ya nahi check karke “Awaaz ki haalat phir check karo” dabao. Bina jaanche ready nahi bolungi.']
  }
  if (!status.enabled) {
    return ['Bolke baat server par band hai — sunna aur bolna dono abhi nahi honge. Type karke baat ho sakti hai.']
  }
  const stt = (status.stt_provider || '').trim().toLowerCase()
  const tts = (status.output_provider || '').trim().toLowerCase()
  const samjhega: Record<string, string> = {
    inworld: 'Awaaz Inworld se samjhi jayegi.', gemini: 'Awaaz Gemini se samjhi jayegi.',
    local: 'Awaaz isi computer ke local model se samjhi jayegi.',
    whisper: 'Awaaz isi computer ke local model se samjhi jayegi.',
    'faster-whisper': 'Awaaz isi computer ke local model se samjhi jayegi.',
    faster_whisper: 'Awaaz isi computer ke local model se samjhi jayegi.',
    browser: 'Awaaz browser ki seva se samjhi jayegi.',
  }
  const bolega: Record<string, string> = {
    inworld: 'Jawab Inworld ki awaaz me bola jayega.', gemini: 'Jawab Gemini ki awaaz me bola jayega.',
    windows: 'Jawab Windows ki local awaaz me bola jayega.',
    local: 'Jawab isi computer ki local awaaz me bola jayega.',
    browser: 'Jawab browser ki local awaaz me bola jayega.',
  }
  const lines: string[] = []
  lines.push(status.transcription_ready
    ? `Sunne wala (STT): ${providerLabel(status.stt_provider)} — taiyaar hai.${samjhega[stt] ? ` ${samjhega[stt]}` : ''}`
    : transcriptionNotReadyMessage(status))
  const voiceName = (status.voice_name || '').trim().slice(0, 40)
  lines.push(status.playback_rate_limited
    ? 'Bolne wali server awaaz abhi limit par hai — jawab browser ki local awaaz me bolega.'
    : status.playback_ready
      ? `Bolne wali awaaz (TTS): ${providerLabel(status.output_provider)}${voiceName ? `, awaaz ka naam ${voiceName}` : ''} — taiyaar hai.${bolega[tts] ? ` ${bolega[tts]}` : ''}`
      : playbackNotReadyMessage(status))
  const gemini = geminiSet(status)
  const providerGemini = (status.stt_provider || '').trim().toLowerCase() === 'gemini'
    || (status.output_provider || '').trim().toLowerCase() === 'gemini'
  if (gemini !== null && !providerGemini) {
    lines.push(gemini
      ? 'Gemini server par set hai.'
      : `Gemini server par set nahi hai. ${keyWaliWajah('Gemini')}`)
  }
  return lines
}
export type ListenHandle = (() => void) & { finish?: () => void }
export interface VoiceIO {
  listen(callbacks: { partial: (text: string) => void; final: (text: string, confidence?: number) => void;
    error: (message: string) => void; end: () => void; processing?: () => void;
    inputLevel?: (level: number) => void; microphone?: (name: string) => void;
    debug?: (patch: VoiceDebugInfo) => void;
    quiet?: () => void;
    listeningProgress?: (seconds: number, speechStarted: boolean) => void }): ListenHandle
  speak(text: string, done: () => void, error: (message: string) => void, started?: () => void): () => void
  dispose?: () => void
}
export interface VoiceTurnResult { text: string; needsInput?: boolean; progressKey?: string; failed?: boolean }
interface VoiceHandlers { allowed: () => boolean; turn: (text: string) => Promise<string | VoiceTurnResult>;
  interrupt: () => void; changed: (state: VoiceState) => void }
const stopRequest = /^(?:stop|cancel|ruko|ruk jao|bas|band karo|रुको|रुक जाओ|बस|बस करो|बंद करो)[.!।]*$/i
const shortReadOnlyCommand = /^(?:(?:open|visit|go to) (?:amazon|flipkart|google)|(?:amazon|flipkart|google|अमेज़न|अमेजन|फ्लिपकार्ट|गूगल) (?:kholo|khol do|खोलो|खोल दो)|(?:go )?(?:back|forward)|scroll (?:up|down))[.!?।]*$/i

/** Lamba jawab bolne me samay bhi zyada lagega: 2000 akshar ki
 * awaaz 90 second se zyada chalti hai, isliye seema lambai se banti
 * hai — warna lamba jawab beech me kat jaata tha. */
export function speechTimeoutMs(text: string): number {
  return Math.min(300_000, Math.max(90_000, Array.from(text).length * 110 + 30_000))
}

/** One opt-in, half-duplex conversation. Epochs fence late audio and task replies. */
export class VoiceConversation {
  private epoch = 0
  private cancelIO: ListenHandle | (() => void) | null = null
  private timer: ReturnType<typeof setTimeout> | undefined
  private emptyTurns = 0
  private unclearTurns = 0
  private clarificationKey = ''
  private clarificationTurns = 0
  private failedTurns = 0
  private listenErrorTurns = 0
  private limitTurns = 0
  private lastLevelAt = 0
  private lastReply = ''
  private spokenHistory: string[] = []
  private state: VoiceState = { enabled: false, phase: 'idle', transcript: '', pendingTranscript: '', message: 'Bolke baat abhi band hai.' }
  private io: VoiceIO
  private handlers: VoiceHandlers
  constructor(io: VoiceIO, handlers: VoiceHandlers) { this.io = io; this.handlers = handlers }
  snapshot() { return { ...this.state } }
  private publish(patch: Partial<VoiceState>) { this.state = { ...this.state, ...patch }; this.handlers.changed(this.snapshot()) }
  private publishDebug(patch: VoiceDebugInfo) {
    this.publish({ debug: { ...this.state.debug, ...patch, at: new Date().toLocaleTimeString('en-IN', { hour12: false }) } })
  }
  private cancel() { clearTimeout(this.timer); this.timer = undefined; const stop = this.cancelIO; this.cancelIO = null; stop?.() }
  private valid(epoch: number) {
    if (epoch !== this.epoch || !this.state.enabled) return false
    if (!this.handlers.allowed()) { this.stop(); return false }
    return true
  }
  start(greeting?: string) {
    this.stop(false)
    if (!this.handlers.allowed()) { this.publish({ phase: 'error', message: 'Bolke baat shuru karne se pehle bolne ki izaazat do.' }); return }
    this.emptyTurns = 0; this.listenErrorTurns = 0; this.limitTurns = 0
    this.unclearTurns = 0; this.clarificationKey = ''; this.clarificationTurns = 0; this.failedTurns = 0
    this.lastReply = ''
    this.spokenHistory = []
    this.publish({ enabled: true, transcript: '', pendingTranscript: '', reply: '', microphone: '', inputLevel: 0,
      debug: { stage: 'Baat shuru — mic khul raha hai', micName: '', micState: 'jud raha hai', levelPercent: 0, peakPercent: 0, speechDetected: false, recordingBytes: 0, recordingSeconds: 0, format: '', serverReply: 'abhi server ko kuch nahi gaya', transcript: '', error: '' } })
    // Screen par jo greeting dikhi, awaaz me wahi line — pehchan wali
    // greeting backend yaad se aayi ho to wahi, warna aam greeting.
    const line = (greeting || '').trim()
    const greetingText = line && line.length <= 600 ? line : SAARTHI_GREETING
    // Greeting TTS mic ko na roke: screen par greeting, mic turant khula.
    this.lastReply = greetingText
    this.spokenHistory = [greetingText]
    this.publish({ reply: greetingText })
    this.listen(this.epoch, `${greetingText} Sun rahi hoon… 90 second tak bol sakte ho; 4 second chup rahoge to baat bhej dungi.`)
  }
  stop(interrupt = true) {
    const alreadyIdle = !this.state.enabled && this.state.phase === 'idle'
    this.epoch++; this.cancel()
    this.io.dispose?.()
    this.lastReply = ''
    if (alreadyIdle) return
    if (interrupt && this.state.enabled) this.handlers.interrupt()
    this.publish({ enabled: false, phase: 'idle', transcript: '', pendingTranscript: '', audible: false, message: 'Bolke baat band ho gayi. Mic band hai.' })
  }
  interrupt() {
    if (!this.state.enabled) return
    this.epoch++; this.cancel(); this.handlers.interrupt(); this.emptyTurns = 0
    this.listen(this.epoch)
  }
  /** User khud bole ki baat ho gayi — recording wahin band karke
   * transcription ko bhejta hai, session band nahi hota. */
  finishListening() {
    if (!this.state.enabled || this.state.phase !== 'listening') return
    const finish = (this.cancelIO as ListenHandle | null)?.finish
    if (!finish) { this.publish({ message: 'Sun rahi hoon… 4 second chup rahoge to baat apne aap bhej dungi.' }); return }
    this.publish({ message: 'Bol liya — aapki awaaz samajhne bhej rahi hoon…' })
    finish()
  }
  submit(text: string) {
    if (!this.state.enabled) return
    // Type ki hui baat user khud likh ke bhej raha hai — wahi uska confirm hai.
    this.epoch++; this.cancel(); this.handlers.interrupt()
    this.publish({ pendingTranscript: '' })
    void this.accept(text, this.epoch)
  }
  /** Suni hui baat tabhi brain ko jati hai jab user yahan confirm kare.
   * Galat suna ho to corrected text bhej sakta hai. */
  confirmTranscript(corrected?: string) {
    if (!this.state.enabled || this.state.phase !== 'confirming') return
    const text = (corrected ?? this.state.pendingTranscript ?? '').trim()
    if (!text || Array.from(text).length > 2000) {
      this.publish({ message: 'Sahi baat likho, phir “Haan, sahi hai” dabao. Khali ya bahut lambi baat aage nahi bhejungi.' })
      return
    }
    this.publish({ pendingTranscript: '' })
    void this.accept(text, this.epoch)
  }
  /** Galat suna — kuch aage nahi bheja, dobara sunta hoon. */
  /** Sudhaar shuru ho to auto-confirm ruko — user ke haath ki baat kabhi na kate. */
  holdTranscript() {
    if (!this.state.enabled || this.state.phase !== 'confirming') return
    clearTimeout(this.timer); this.timer = undefined
    this.publish({ message: 'Theek hai, sudhar lo. “Haan, sahi hai — bhejo” dabane par hi aage bhejungi.' })
  }
  rejectTranscript() {
    if (!this.state.enabled || this.state.phase !== 'confirming') return
    this.epoch++; this.cancel()
    this.publish({ pendingTranscript: '', transcript: '' })
    this.listen(this.epoch, 'Theek hai, wo baat aage nahi bheji. Dobara bolo, sun rahi hoon.')
  }
  /** Sirf bolna roko — session aur chal raha kaam band nahi hota, phir sunta hoon. */
  stopSpeaking() {
    if (!this.state.enabled || this.state.phase !== 'speaking') return
    this.epoch++; this.cancel()
    this.publish({ audible: false })
    this.listen(this.epoch, 'Bolna rok diya. Ab aap bolo, sun rahi hoon.')
  }
  private fail(message: string) {
    this.epoch++; this.cancel(); this.io.dispose?.(); this.handlers.interrupt()
    this.publish({ enabled: false, phase: 'error', audible: false, pendingTranscript: '', message,
      debug: { ...this.state.debug, stage: 'Ruk gayi — error', error: message, at: new Date().toLocaleTimeString('en-IN', { hour12: false }) } })
  }
  private listen(epoch: number, message = 'Sun rahi hoon… aaram se bolo. 90 second tak bol sakte ho; 4 second chup rahoge to baat bhej dungi, ya “Bol liya — ab bhejo” dabao.') {
    if (!this.valid(epoch)) { this.stop(); return }
    this.cancel()
    this.publish({ phase: 'listening', audible: false, transcript: '', pendingTranscript: '', listeningSeconds: 0, speechStarted: false, inputLevel: 0, message })
    let settled = false
    const ended = () => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      this.publishDebug({ stage: 'Kuch suna nahi gaya', error: 'Recording gayi par server se khaali transcript aaya, ya bolna pakda hi nahi gaya. Peak level aur recording size upar dekho.' })
      if (++this.emptyTurns >= 3) { this.fail('Kuch sunai nahi diya. Dobara “Baat shuru karo” dabake bolo.'); return }
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 400)
    }
    try {
      this.cancelIO = this.io.listen({
        inputLevel: (level) => {
          if (settled || !this.valid(epoch)) return
          const now = Date.now()
          // Meter ke liye poora panel 30fps par dobara banana mehnga hai;
          // 100ms par ek update aankh ke liye kaafi hai.
          if (now - this.lastLevelAt < 100) return
          this.lastLevelAt = now; this.publish({ inputLevel: level,
            debug: { ...this.state.debug, levelPercent: Math.round(level * 100),
              peakPercent: Math.max(this.state.debug?.peakPercent || 0, Math.round(level * 100)) } })
        },
        debug: (patch) => { if (!settled && this.valid(epoch)) this.publishDebug(patch) },
        listeningProgress: (seconds, speechStarted) => {
          if (settled || !this.valid(epoch)) return
          if (this.state.listeningSeconds !== seconds || this.state.speechStarted !== speechStarted) this.publish({ listeningSeconds: seconds, speechStarted })
        },
        microphone: (name) => { if (!settled && this.valid(epoch)) { this.publish({ microphone: name }); this.publishDebug({ micName: name, micState: 'khula hai', stage: 'Mic khula — sun rahi hoon' }) } },
        processing: () => {
          if (settled || !this.valid(epoch)) return
          clearTimeout(this.timer)
          this.publishDebug({ stage: 'Recording server ko bheji — jawab ka intezaar', serverReply: 'intezaar…' })
          this.publish({ phase: 'thinking', message: 'Aapki awaaz samajh rahi hoon…' })
          // Cold start par jawab 40+ second le sakta hai. Lambi
          // khamoshi me user ko lagta hai awaaz kaam hi nahi kar
          // rahi — der ki wajah screen par saaf batao, boli baat
          // surakshit hai ye bhi.
          this.timer = setTimeout(() => {
            if (!this.valid(epoch) || this.state.phase !== 'thinking') return
            this.publish({ message: 'Server jag raha hai, isliye der lag rahi hai — aapki boli baat surakshit hai, intezaar karo, dobara bolne ki zaroorat nahi.' })
            this.publishDebug({ stage: 'Server jag raha hai — jawab ka intezaar jaari' })
            this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Awaaz samajhne me bahut der ho gayi. Dobara bolo ya type karke bhej do.') }, 112000)
          }, 8000)
        },
        partial: (text) => { if (!settled && this.valid(epoch)) this.publish({ transcript: Array.from(text).slice(0, 2000).join('') }) },
        final: (text, confidence) => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
          this.publishDebug({ stage: 'Server ne transcript diya', transcript: text.slice(0, 300),
            confidence: confidence ?? null, error: '' })
          if (stopRequest.test(text.trim())) { this.stop(); return }
          // Sequence log probability is lower for very short utterances. Only
          // exact, bounded read-only controls get the lower floor; shopping
          // amounts, arbitrary destinations and confirmations keep 0.55.
          const floor = shortReadOnlyCommand.test(text.trim()) ? 0.4 : 0.55
          if (confidence !== undefined && (!Number.isFinite(confidence) || confidence < floor || confidence > 1)) {
            // Kam bharosa ho tabhi sudhaar ka mauka sabse zyada chahiye:
            // confirm card par bhejo, auto-bhejna band (hold).
            this.awaitConfirm(text, epoch); this.holdTranscript(); return
          }
          this.emptyTurns = 0; this.listenErrorTurns = 0; this.limitTurns = 0
          this.awaitConfirm(text, epoch)
        },
        quiet: () => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
          this.publishDebug({ stage: 'Recording server ko gayi hi nahi — awaaz kam', serverReply: 'bheja hi nahi',
            error: 'Mic se awaaz itni kam aayi ki recording bheji hi nahi gayi. Upar peak level dekho — 5% se neeche hai to mic door/mute hai.' })
          if (++this.emptyTurns >= 3) { this.fail('Awaaz bahut kam aa rahi hai, isliye sun nahi pa rahi. Mic muh ke paas karke ya headset lagakar “Baat shuru karo” dabao.'); return }
          this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch, 'Awaaz bahut kam aa rahi hai — mic thoda paas karke phir bolo, sun rahi hoon.') }, 400)
        },
        error: (message) => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
          this.publishDebug({ stage: 'Error aaya', error: message })
          // Limit/busy asthaayi hai — session band karna galat hai.
          // Pehle fatal wali jaanch me 'busy' tha, isliye seva busy
          // hote hi poori baat band ho jaati thi aur neeche wala
          // ruk-ke-phir-suno raasta kabhi chalta hi nahi tha.
          // Error ko TTS me bolna wahi quota/capacity aur khaata
          // hai — screen par dikhao, ruk ke khud phir suno. Mic
          // band rahega is beech, isliye samay saaf batao.
          if (/limit|busy/i.test(message)) {
            if (++this.limitTurns >= 4) { this.fail(`${message} Baar-baar wahi dikkat aa rahi hai, isliye bolke baat rok di. Thodi der baad “Baat shuru karo” dabao.`); return }
            const waitMs = /limit/i.test(message) ? 20_000 : 6_000
            this.publish({ phase: 'listening', inputLevel: 0, message: `${message} ${waitMs / 1000} second ruk ke khud phir sunungi — tab bolna, abhi mic band hai.` })
            this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, waitMs)
            return
          }
          // Pakke error (izaazat, mic nahi, seva band/taiyaar nahi) par
          // dobara sunne ka loop mat chalao — wajah dikhakar roko.
          if (/izaazat|mic.*nahi mila|taiyaar nahi|band hai|record karne ka raasta nahi|Backend tak baat nahi/i.test(message)) { this.fail(message); return }
          if (++this.listenErrorTurns >= 3) { this.fail(`${message} Baar-baar wahi dikkat aa rahi hai, isliye bolke baat rok di. Screen par wajah dekh ke theek karo, phir “Baat shuru karo” dabao.`); return }
          this.say(`${message} Dobara bolo, sun rahi hoon.`, epoch)
        }, end: ended,
      })
      if (settled || !this.valid(epoch)) { const stop = this.cancelIO; this.cancelIO = null; stop?.() }
      else this.timer = setTimeout(ended, VOICE_CAPTURE_LIMITS.maxTotalMs + 5000)
    } catch (error) { this.fail(error instanceof Error ? error.message : 'Sunna shuru nahi ho paya.') }
  }
  private isEcho(text: string) {
    // Speaker ki awaaz mic me wapas aaye to STT aksar poori line
    // nahi, uska tukda ya thoda badla roop deta hai — sirf exact
    // milan pakadna kaafi nahi tha, Vaani apni hi baat ka jawab
    // dene lagti thi. Tukda-milan ya shabdon ka zyada overlap echo hai.
    const fingerprint = (value: string) => value.toLocaleLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()
    const heard = fingerprint(text)
    if (heard.length < 20) return false
    const heardWords = new Set(heard.split(' '))
    return this.spokenHistory.some((spoken) => {
      const said = fingerprint(spoken)
      if (!said) return false
      if (heard === said || said.includes(heard) || heard.includes(said)) return true
      const saidWords = new Set(said.split(' '))
      if (heardWords.size < 4 || saidWords.size < 4) return false
      const common = [...heardWords].filter((word) => saidWords.has(word)).length
      return common / Math.min(heardWords.size, saidWords.size) >= 0.85
    })
  }
  /** Transcript pehle screen par: “Maine ye suna: …” — confirm bina brain ko kuch nahi.
   * Ruko/dobara-bolo/echo brain tak jate hi nahi, isliye unpar confirm nahi mangta. */
  private awaitConfirm(raw: string, epoch: number) {
    if (!this.valid(epoch)) return
    const text = raw.trim()
    if (!text || Array.from(text).length > 2000) { this.unclear(epoch); return }
    if (stopRequest.test(text)) { this.stop(); return }
    if (/^(?:repeat(?: that| please)?|say that again|phir se bolo|dobara bolo|kya kaha|फिर से बोलो|दोबारा बोलो|क्या कहा)[.!?।]*$/i.test(text) && this.lastReply) { this.say(this.lastReply, epoch); return }
    if (this.isEcho(text)) { this.unclear(epoch); return }
    this.unclearTurns = 0
    this.publish({ phase: 'confirming', audible: false, inputLevel: 0, transcript: text, pendingTranscript: text,
      message: `Maine ye suna: “${text}” — 3 second me apne aap aage bhej dungi. Galat hai to yahi sudharo ya “Dobara bolo” dabao; kharid/payment jaisa kaam phir bhi alag se poochh kar hoga.` })
    // Har turn par click ka tax khatm: transcript dikhta hai, sudhaar ka
    // mauka milta hai, phir apne aap aage. Khatarnaak kaam ki asal
    // confirmation brain/action gate par waise hi rehti hai.
    this.timer = setTimeout(() => {
      this.timer = undefined
      if (this.valid(epoch) && this.state.phase === 'confirming') this.confirmTranscript()
    }, 3000)
  }
  private unclear(epoch: number) {
    if (++this.unclearTurns >= 2) {
      this.say('Awaaz saaf samajh nahi aa rahi, isliye abhi ruk rahi hoon. Mic paas karke “Baat shuru karo” dabao.', epoch, false)
    } else this.say('Sorry, baat saaf sunai nahi di. Ek baar phir bolenge?', epoch)
  }
  private async accept(raw: string, epoch: number) {
    if (!this.valid(epoch)) return
    const text = raw.trim()
    if (!text || Array.from(text).length > 2000) { this.unclear(epoch); return }
    if (stopRequest.test(text)) { this.stop(); return }
    if (/^(?:repeat(?: that| please)?|say that again|phir se bolo|dobara bolo|kya kaha|फिर से बोलो|दोबारा बोलो|क्या कहा)[.!?।]*$/i.test(text) && this.lastReply) { this.say(this.lastReply, epoch); return }
    if (this.isEcho(text)) { this.unclear(epoch); return }
    this.unclearTurns = 0
    this.publish({ phase: 'thinking', transcript: text, pendingTranscript: '', message: 'Samajh rahi hoon aur browser ka result check kar rahi hoon…' })
    this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Bahut der ho gayi, isliye bolke baat rok di. Browser par haalat dekh ke “Baat shuru karo” se phir try karo.') }, 650000)
    try {
      const reply = await this.handlers.turn(text)
      if (!this.valid(epoch)) return
      const result = typeof reply === 'string' ? { text: reply } : reply
      this.failedTurns = result.failed ? this.failedTurns + 1 : 0
      if (this.failedTurns >= 2) {
        this.say('Kaam do baar pura nahi ho paya, isliye abhi ruk rahi hoon. Screen par dikkat dekh lo, theek ho to “Baat shuru karo” se phir shuru karo.', epoch, false)
        return
      }
      if (result.needsInput) {
        const key = result.progressKey ?? result.text
        this.clarificationTurns = key === this.clarificationKey ? this.clarificationTurns + 1 : 1
        this.clarificationKey = key
        if (this.clarificationTurns >= 3) {
          this.say('Baat abhi saaf samajh nahi pa rahi, isliye baar-baar wahi sawaal nahi poochhungi. Awaaz rok rahi hoon, “Baat shuru karo” se phir shuru kar sakte hain.', epoch, false)
          return
        }
      } else { this.clarificationKey = ''; this.clarificationTurns = 0 }
      this.say(result.text || 'Batao, aage kya karna hai?', epoch)
    } catch {
      if (this.valid(epoch)) {
        if (++this.failedTurns >= 2) this.say('Kaam pura nahi ho pa raha, isliye awaaz rok rahi hoon. Screen par dikkat dekh ke phir shuru karo.', epoch, false)
        else this.say('Is baar baat puri nahi ho payi. Ek baar phir batao, main koshish karti hoon.', epoch)
      }
    }
  }
  private say(text: string, epoch: number, listenAfter = true) {
    if (!this.valid(epoch)) { this.stop(); return }
    // Naya jawab aate hi purani awaaz band — do awaazein kabhi saath nahi bajti.
    this.cancel()
    this.lastReply = text
    this.spokenHistory = [...this.spokenHistory, text].slice(-4)
    this.publish({ phase: 'speaking', audible: false, inputLevel: 0, reply: text, message: 'Jawab taiyaar hai, awaaz me bolne ki koshish kar rahi hoon…' })
    let settled = false
    const done = () => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      if (!listenAfter) { this.stop(false); this.publish({ message: text }); return }
      // Let speaker playback drain before opening the microphone (no self-commands).
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 350)
    }
    // Playback taiyaar na ho ya beech me ruk jaye to nakli “bol diya” kabhi nahi:
    // jawab screen par rehta hai, wajah saaf dikhti hai, aur sunna jaari rehta hai.
    const playbackFailed = (message: string) => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      const honest = message.includes('screen par likha') ? message : `${message} Jawab screen par likha hai, awaaz me nahi bola gaya.`
      if (!listenAfter) { this.stop(false); this.publish({ audible: false, reply: text, message: honest }); return }
      this.publish({ audible: false, reply: text, message: honest })
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch, `${honest} Ab aap bolo, sun rahi hoon.`) }, 350)
    }
    try {
      this.cancelIO = this.io.speak(Array.from(text).slice(0, 2000).join(''), done,
        (message) => playbackFailed(message),
        () => { if (!settled && this.valid(epoch)) this.publish({ audible: true, message: 'Vaani bol rahi hai. “Bolna roko” se awaaz band hogi, “Rok ke bolo” se beech me bol sakte hain.' }) })
      if (settled || !this.valid(epoch)) { const stop = this.cancelIO; this.cancelIO = null; stop?.() }
      else this.timer = setTimeout(() => playbackFailed('Awaaz chalate-chalate samay khatm ho gaya, isliye bolna rok diya.'), speechTimeoutMs(text))
    } catch (error) { playbackFailed(error instanceof Error ? error.message : 'Awaaz chalana abhi uplabdh nahi hai.') }
  }
}

interface RecognitionResult { isFinal: boolean; 0: { transcript: string; confidence?: number } }
interface Recognition {
  lang: string; continuous: boolean; interimResults: boolean; start: () => void; abort: () => void; stop: () => void
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
}

export interface LocalVoiceApi {
  getLocalVoiceStatus: () => Promise<VoiceStatusInfo>
  transcribeLocalAudio: (audio: Blob) => Promise<{ text: string; confidence: number | null }>
  synthesizeLocalSpeech: (text: string) => Promise<{ audio_base64: string; content_type: 'audio/wav' }>
}

export function speechSegments(text: string): string[] {
  const characters = Array.from(text.trim()).slice(0, 2000)
  const segments: string[] = []
  while (characters.length) {
    // Pehla tukda chhota: pehli awaaz jaldi baje, baaki bajte-bajte banein.
    const limit = segments.length === 0 ? 90 : 300
    let count = Math.min(limit, characters.length)
    if (characters.length > count) {
      let boundary = -1
      for (let i = 0; i < count; i++) if ('.!?।'.includes(characters[i])) boundary = i
      const floor = segments.length === 0 ? 25 : 120
      if (boundary >= floor) count = boundary + 1
      else { const space = characters.slice(0, count).lastIndexOf(' '); if (space > floor) count = space }
    }
    const segment = characters.splice(0, count).join('').trim()
    if (segment) segments.push(segment)
  }
  return segments
}

/** Recorder ke liye mime chunna: Chrome webm/opus, Firefox ogg/opus,
 * Safari sirf mp4 (AAC) deta hai. Pehle list me mp4 tha hi nahi,
 * isliye Safari par mic khulte hi "record karne ka raasta nahi hai"
 * par session band ho jaata tha. Kuch na mile to undefined — tab
 * browser ke default recorder ko ek mauka milta hai. */
export function pickRecorderMime(supported: (mime: string) => boolean): string | undefined {
  return ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus', 'audio/ogg',
    'audio/mp4;codecs=mp4a.40.2', 'audio/mp4', 'audio/mpeg'].find((mime) => {
    try { return supported(mime) } catch { return false }
  })
}

/** Bolna pakadne wala gate, kamre ke shor ke hisaab se.
 * Pehle gate pakka tha (0.0028): pankha/AC ka shor usse upar rehta
 * hai, isliye "bolna shuru" shor se hi ho jaata, chuppi kabhi
 * pakdi nahi jaati, aur poori 90 second ki shor-bhari recording
 * STT ko jaati thi. Ab shor ki satah (floor) seekhi jaati hai:
 * shuruaat ke frame se, phir dheere-dheere; gate floor se upar
 * rehta hai. Floor agle listen me bhi yaad rehta hai, taaki har
 * baar shor dobara na seekhna pade. Shant kamre me gate purani
 * dheemi-awaaz wali satah par hi rehta hai. */
export interface VadGate { readonly floor: number; update: (rms: number, speechStarted: boolean) => boolean }
export function createVadGate(savedFloor = 0): VadGate {
  let floor = Number.isFinite(savedFloor) ? Math.min(0.05, Math.max(0, savedFloor)) : 0
  // Pehle se shor yaad ho tabhi shuruaat se uncha gate; warna
  // warmup me purana gate, taaki turant boli awaaz khud floor
  // ban kar apne hi gate se neeche na reh jaye.
  const knownNoisyAtStart = floor > 0.004
  let frames = 0
  return {
    get floor() { return floor },
    update(rms, speechStarted) {
      frames++
      if (frames <= 10 && floor <= 0.004) {
        // Shuruaat ke frame: sabse neeche wala hi shor ki satah hai.
        // User turant bolne lage to bhi saans/pause wala frame neeche hoga.
        floor = frames === 1 ? Math.min(rms, 0.05) : Math.min(floor, rms)
      } else if (rms < floor) {
        floor += (rms - floor) * 0.08
      } else {
        // Bolte samay floor bahut dheere badhe, warna lambi baat me
        // gate awaaz se upar chala jayega aur baat beech me kategi.
        floor += (rms - floor) * (speechStarted ? 0.0003 : 0.004)
      }
      const learned = knownNoisyAtStart || frames > 10
      const gate = speechStarted
        ? Math.max(0.0014, learned ? Math.min(0.02, floor * 1.8) : 0.0014)
        : Math.max(0.0028, learned ? Math.min(0.035, floor * 3) : 0.0028)
      return rms > gate
    },
  }
}

/** Safari ki mp4 recording backend nahi leta (webm/ogg/wav hi
 * chalta hai), isliye use yahin 8kHz mu-law WAV me badla jaata hai:
 * 110 second bhi 880KB ke andar, seema 960KB hai. Mu-law phone
 * wali awaaz ki satah hai — STT ke liye kaafi saaf. */
export function mixdownResample(channels: Float32Array[], inputRate: number, outputRate = 8000): Float32Array {
  const length = channels[0]?.length || 0
  if (!length || !inputRate) return new Float32Array(0)
  const outLength = Math.floor(length * outputRate / inputRate)
  const out = new Float32Array(outLength)
  const ratio = inputRate / outputRate
  for (let i = 0; i < outLength; i++) {
    const start = Math.floor(i * ratio)
    const end = Math.max(start + 1, Math.floor((i + 1) * ratio))
    let sum = 0, count = 0
    for (const channel of channels) {
      for (let j = start; j < end && j < length; j++) { sum += channel[j]; count++ }
    }
    out[i] = count ? sum / count : 0
  }
  return out
}

export function encodeMulawWav(samples: Float32Array, sampleRate = 8000): Uint8Array {
  const bytes = new Uint8Array(44 + samples.length)
  const view = new DataView(bytes.buffer)
  const writeText = (offset: number, text: string) => { for (let i = 0; i < text.length; i++) bytes[offset + i] = text.charCodeAt(i) }
  writeText(0, 'RIFF'); view.setUint32(4, 36 + samples.length, true); writeText(8, 'WAVE')
  writeText(12, 'fmt '); view.setUint32(16, 16, true); view.setUint16(20, 7, true)
  view.setUint16(22, 1, true); view.setUint32(24, sampleRate, true)
  view.setUint32(28, sampleRate, true); view.setUint16(32, 1, true); view.setUint16(34, 8, true)
  writeText(36, 'data'); view.setUint32(40, samples.length, true)
  for (let i = 0; i < samples.length; i++) {
    let sample = Math.max(-1, Math.min(1, samples[i])) * 32767
    const sign = sample < 0 ? 0x80 : 0
    if (sample < 0) sample = -sample
    sample = Math.min(sample + 132, 32767)
    let exponent = 7
    for (let mask = 0x4000; exponent > 0 && !(sample & mask); exponent--, mask >>= 1) { /* jagah dhoondho */ }
    const mantissa = Math.floor(sample / 2 ** (exponent + 3)) & 0x0f
    bytes[44 + i] = ~(sign | (exponent << 4) | mantissa) & 0xff
  }
  return bytes
}

const delay = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms))
function withTimeout<T>(promise: Promise<T>, ms: number, message: string): Promise<T> {
  let timer: ReturnType<typeof setTimeout> | undefined
  const timeout = new Promise<never>((_resolve, reject) => {
    timer = setTimeout(() => reject(new Error(message)), ms)
  })
  return Promise.race([promise, timeout]).finally(() => clearTimeout(timer))
}

/** Browser ki local awaaz se bolna, chhote tukdo me: ek lamba
 * utterance Chrome me beech me atak jaata hai (onend kabhi aata
 * hi nahi), isliye tukde ek-ek karke bajte hain. */
function speakWithLocalVoice(
  host: Window, text: string, localOnly: boolean,
  done: () => void, error: (message: string) => void, started?: () => void,
): () => void {
  const synth = host.speechSynthesis
  const Utterance = (host as unknown as { SpeechSynthesisUtterance?: typeof SpeechSynthesisUtterance }).SpeechSynthesisUtterance
    || (globalThis as { SpeechSynthesisUtterance?: typeof SpeechSynthesisUtterance }).SpeechSynthesisUtterance
  if (!synth || !Utterance) throw new Error('Local awaaz uplabdh nahi hai. Jawab screen par likha hai, awaaz me nahi bola gaya.')
  let cancelled = false, utterance: SpeechSynthesisUtterance | undefined
  let timer: ReturnType<typeof setTimeout> | undefined, startedOnce = false, playing = false
  const chunks: string[] = []
  for (const part of speechSegments(text)) {
    let rest = part
    while (rest.length > 160) {
      const cut = rest.lastIndexOf(' ', 160)
      chunks.push(rest.slice(0, cut > 60 ? cut : 160).trim())
      rest = rest.slice(cut > 60 ? cut + 1 : 160).trim()
    }
    if (rest) chunks.push(rest)
  }
  if (!chunks.length) chunks.push(text)
  const pickVoice = () => {
    const voices = synth.getVoices().filter((voice) => !localOnly || voice.localService)
    return voices.find((item) => item.lang.startsWith('hi')) || voices.find((item) => item.lang.startsWith('en')) || voices[0]
  }
  const playNext = (index: number) => {
    if (cancelled) return
    if (index >= chunks.length) { host.electronAPI?.setOrbSpeaking(false); done(); return }
    const voice = pickVoice()
    utterance = new Utterance(chunks[index])
    if (voice) { utterance.voice = voice; utterance.lang = voice.lang } else utterance.lang = 'hi-IN'
    utterance.onstart = () => {
      if (cancelled) return
      host.electronAPI?.setOrbSpeaking(true)
      if (!startedOnce) { startedOnce = true; started?.() }
    }
    utterance.onend = () => { if (!cancelled) playNext(index + 1) }
    utterance.onerror = () => {
      if (cancelled) return
      host.electronAPI?.setOrbSpeaking(false)
      error('Local awaaz nahi chali. Jawab screen par likha hai, awaaz me nahi bola gaya.')
    }
    synth.speak(utterance)
  }
  const begin = () => {
    if (cancelled || playing) return
    // Local-only raaste par awaaz list khali ho to thoda intezaar:
    // browser awaazein aksar der se deta hai. Fallback raaste par
    // default awaaz se turant bolo, jawab awaaz ke bina na rahe.
    if (localOnly && !pickVoice()) return
    playing = true
    clearTimeout(timer); synth.removeEventListener?.('voiceschanged', begin)
    playNext(0)
  }
  synth.cancel(); synth.addEventListener?.('voiceschanged', begin)
  timer = setTimeout(() => {
    if (cancelled || playing) return
    if (localOnly) error('Local awaaz uplabdh nahi hai. Jawab screen par likha hai, awaaz me nahi bola gaya.')
    else begin()
  }, 1800)
  begin()
  return () => {
    cancelled = true; clearTimeout(timer); synth.removeEventListener?.('voiceschanged', begin)
    if (utterance) { utterance.onstart = null; utterance.onend = null; utterance.onerror = null }
    synth.cancel(); host.electronAPI?.setOrbSpeaking(false)
  }
}

/** Shared desktop/MV3 speech: audio-only capture, local ASR and actual WAV playback.
 * Input/output use the explicitly configured server provider (Inworld primary).
 * No hidden recorder, implicit cloud fallback, persistent audio or camera.
 */
export function createLocalVoiceIO(api: LocalVoiceApi, host: Window = window): VoiceIO {
  let context: AudioContext | null = null
  let cancelActiveSpeak: (() => void) | null = null
  let cancelActiveListen: (() => void) | null = null
  let savedNoiseFloor = 0
  let noSpeechSttEmpty = false
  const getContext = () => {
    const hostAny = host as unknown as { AudioContext?: typeof AudioContext; webkitAudioContext?: typeof AudioContext }
    const AudioEngine = hostAny.AudioContext || hostAny.webkitAudioContext
    if (!AudioEngine) throw new Error('Is browser me awaaz nahi chal sakti. Vaani dobara kholo aur “Awaaz check karo” dabao.')
    if (!context || context.state === 'closed') context = new AudioEngine()
    // “Baat shuru karo” / “Awaaz check karo” se seedha bulaya jata hai to unlock playback under the user gesture.
    void context.resume().catch(() => {})
    return context
  }
  let statusCache: { at: number; value: VoiceStatusInfo } | null = null
  const voiceStatus = async () => {
    if (statusCache) {
      if (Date.now() - statusCache.at >= 60000) {
        void api.getLocalVoiceStatus().then((value) => { statusCache = { at: Date.now(), value } }).catch(() => {})
      }
      return statusCache.value
    }
    const value = await api.getLocalVoiceStatus(); statusCache = { at: Date.now(), value }; return value
  }
  const failure = (error: unknown) => {
    const code = (error as { code?: string } | null)?.code || ''
    const status = (error as { statusCode?: number } | null)?.statusCode
    // Exact wajah screen par: code/HTTP chhupane se har error ek
    // jaisa lagta tha aur asal dikkat pakdi hi nahi jaati thi.
    const exact = code || status ? ` [exact: ${code || 'code nahi'}${status ? `, HTTP ${status}` : ''}]` : ''
    const withExact = (message: string) => `${message}${exact}`
    if (code === 'VOICE_BUSY') return withExact('Awaaz wali seva abhi busy hai. Kuch second ruk ke dobara bolo.')
    if (code.includes('RATE_LIMITED') || code === 'rate_limited') return withExact('Awaaz wali seva ki limit lag gayi hai. Ek minute ruk ke dobara bolo — kuch bheja nahi gaya.')
    if (code.includes('STT_FAILED') || code.includes('TRANSCRIPTION_FAILED')) return withExact('Awaaz saaf samajh nahi aayi. Mic paas karke saaf bolo — ya type karke bhej do.')
    if (code.includes('TTS_FAILED') || code.includes('VOICE_FAILED') || code.includes('PLAYBACK')) return withExact('Jawab ki awaaz nahi ban payi. Jawab screen par likha hai.')
    if (code === 'INVALID_AUDIO' || code === 'INVALID_LOCAL_AUDIO') return withExact('Recording saaf nahi bani. Mic check karke dobara bolo.')
    const name = (error as { name?: string } | null)?.name || ''
    if (name === 'NotAllowedError' || name === 'SecurityError') return withExact('Mic ki izaazat nahi mili. Browser ke address bar me mic/lock icon dabakar is site ko mic Allow karo, phir “Baat shuru karo” dabao.')
    if (name === 'NotFoundError' || name === 'OverconstrainedError') return withExact('Mic nahi mila. Headset/mic jodo ya Windows sound setting me sahi mic chuno, phir dobara try karo.')
    if (name === 'NotReadableError' || name === 'AbortError') return withExact('Mic kisi aur app me busy hai ya khul nahi raha. Doosri call/recording band karke dobara try karo.')
    return withExact(error instanceof Error ? error.message : 'Awaaz wali seva abhi nahi mil rahi. Backend dobara chalu karke try karo.')
  }
  return {
    dispose: () => {
      cancelActiveSpeak?.(); cancelActiveSpeak = null
      cancelActiveListen?.(); cancelActiveListen = null
      const current = context; context = null
      if (current && current.state !== 'closed') void current.close().catch(() => {})
    },
    speak(text, done, error, started) {
      // Naya jawab = purani awaaz pehle band, chahe purana cancel bulaya gaya ho ya nahi.
      cancelActiveSpeak?.(); cancelActiveSpeak = null
      const ctx = getContext()
      let cancelled = false, source: AudioBufferSourceNode | null = null, startedOnce = false
      const parts = speechSegments(text)
      let spokenParts = 0
      const cancel = () => { cancelled = true; const active = source; source = null; if (active) { try { active.stop() } catch { /* band hi hai */ } active.disconnect() }; host.speechSynthesis?.cancel(); host.electronAPI?.setOrbSpeaking(false); if (cancelActiveSpeak === cancel) cancelActiveSpeak = null }
      cancelActiveSpeak = cancel
      void (async () => {
        // Server jag raha ho to status call lambi atak sakti hai —
        // jawab awaaz ke bina latka na rahe, 8 second me local
        // awaaz wala raasta le lo.
        const status = await withTimeout(voiceStatus(), 8000, 'Awaaz ki haalat jaanchne me der ho gayi.')
        if (cancelled) return
        if (!status.enabled || !status.playback_ready) throw new Error(playbackNotReadyMessage(status))
        // Server awaaz limit par hai: har turn wahi fail call na
        // karo, seedha browser ki local awaaz (neeche fallback).
        if (status.playback_rate_limited) throw new Error('Server awaaz abhi limit par hai.')
        const prepare = async (part: string) => {
          const clip = await withTimeout(api.synthesizeLocalSpeech(part), 25000, 'Jawab ki awaaz banne me bahut der ho gayi.')
          if (cancelled) return null
          if (clip.content_type !== 'audio/wav' || clip.audio_base64.length > 2200000) throw new Error('Awaaz wali seva se sahi awaaz nahi aayi.')
          const raw = atob(clip.audio_base64)
          const bytes = Uint8Array.from(raw, (character) => character.charCodeAt(0))
          if (raw.slice(0, 4) !== 'RIFF' || raw.slice(8, 12) !== 'WAVE') throw new Error('Jawab ki awaaz sahi recording nahi hai.')
          return ctx.decodeAudioData(bytes.buffer)
        }
        // One bounded clip ahead overlaps synthesis with playback. No unhandled
        // rejection or further requests may escape Stop/Interrupt.
        type Prepared = { buffer: AudioBuffer | null; error?: unknown }
        const next = (part: string): Promise<Prepared> => prepare(part).then((buffer) => ({ buffer }), (error: unknown) => ({ buffer: null, error }))
        let pending = parts.length ? next(parts[0]) : null
        for (let index = 0; pending; index++) {
          const prepared: Prepared = await pending
          if (cancelled) return
          if (prepared.error) throw prepared.error
          const buffer = prepared.buffer
          if (!buffer) return
          await ctx.resume().catch(() => {})
          // Resume ke intezaar me cancel aaya ho to awaaz shuru hi na ho.
          if (cancelled) return
          if (ctx.state !== 'running') throw new Error('Speaker par awaaz ruki hui hai. Ek baar “Awaaz check karo” dabao.')
          pending = index + 1 < parts.length ? next(parts[index + 1]) : null
          await new Promise<void>((resolve) => {
            const clipSource = ctx.createBufferSource(); source = clipSource
            clipSource.buffer = buffer; clipSource.connect(ctx.destination)
            clipSource.onended = () => { clipSource.disconnect(); if (source === clipSource) source = null; resolve() }
            clipSource.start(); host.electronAPI?.setOrbSpeaking(true)
            if (!startedOnce) { startedOnce = true; started?.() }
          })
          spokenParts = index + 1
          if (cancelled) return
        }
        host.electronAPI?.setOrbSpeaking(false)
        if (cancelActiveSpeak === cancel) cancelActiveSpeak = null
        done()
      })().catch((reason) => {
        if (cancelled) return
        host.electronAPI?.setOrbSpeaking(false)
        // Server TTS rate-limit/fail ho jaye (live 429 pakda gaya tha)
        // to jawab awaaz ke bina na rahe: browser ki local awaaz se
        // bolo. Jo tukde baj chuke hain wo dobara nahi bajenge —
        // sirf bacha hua hissa. Ye fallback hai, server awaaz ka
        // daava nahi.
        const remaining = parts.slice(spokenParts).join(' ') || text
        try {
          // Local awaaz turant (sync) khatm bhi ho sakti hai, isliye
          // cancel pehle ghoshit karo, baad me bharo.
          let cancelLocal: (() => void) | undefined
          cancelLocal = speakWithLocalVoice(host, remaining, false,
            () => { if (cancelActiveSpeak === cancelLocal) cancelActiveSpeak = null; if (!cancelled) done() },
            () => { if (cancelActiveSpeak === cancelLocal) cancelActiveSpeak = null; if (!cancelled) error(failure(reason)) },
            () => { if (!cancelled && !startedOnce) { startedOnce = true; started?.() } })
          cancelActiveSpeak = cancelLocal
          return
        } catch { /* neeche imaandaar error jayega */ }
        if (cancelActiveSpeak === cancel) cancelActiveSpeak = null
        error(failure(reason))
      })
      return cancel
    },
    listen(callbacks) {
      let cancelled = false, finishRequested = false, stream: MediaStream | null = null, recorder: MediaRecorder | null = null
      let input: MediaStreamAudioSourceNode | null = null, analyser: AnalyserNode | null = null
      let timer: ReturnType<typeof setInterval> | undefined
      let muteTimer: ReturnType<typeof setTimeout> | undefined
      const chunks: Blob[] = []
      let bytes = 0, speechAt = 0, lastSpeech = 0, totalAt = 0, voicedFrames = 0, peakRms = 0
      let micContext: AudioContext | null = null
      const vad = createVadGate(savedNoiseFloor)
      const cleanup = () => {
        clearInterval(timer); timer = undefined; clearTimeout(muteTimer); muteTimer = undefined
        savedNoiseFloor = vad.floor
        input?.disconnect(); input = null; analyser?.disconnect(); analyser = null
        stream?.getTracks().forEach((track) => track.stop()); stream = null
      }
      const stop = () => { if (recorder?.state === 'recording') recorder.stop() }
      // Status saath-saath jaancho, par recording uska intezaar na kare:
      // server jag raha ho to us beech boli baat kho jaati thi. Status
      // taiyaar na nikle to clip bhejne se pehle saaf error milega.
      const statusPromise = voiceStatus()
      // AudioContext click wale pal me hi banao/resume karo. Pehle ye
      // getUserMedia ke baad banta tha — permission prompt ke baad
      // user-gesture khatm, context suspended, analyser hamesha zero,
      // aur boli hui baat "khamoshi" samajh kar phenk di jaati thi.
      try { getContext() } catch { /* asal wajah neeche mic flow me milegi */ }
      void (async () => {
        // noiseSuppression band: Chrome ka NS dheere/door ki awaaz ko
        // shor samajh ke dabaa deta tha, phir VAD aur STT dono ko dabii
        // awaaz milti thi. Echo cancellation aur auto gain chalu hain —
        // AGC dheemi awaaz uthata hai. STT khud -60dB tak sahi sunta hai
        // (live proof), isliye saaf raw awaaz hi behtar hai.
        const getMic = host.navigator.mediaDevices?.getUserMedia?.bind(host.navigator.mediaDevices)
        if (!getMic) throw new Error('Is browser me mic se sunna uplabdh nahi hai.')
        const wanted = { audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: true, channelCount: 1, sampleRate: 48000 }, video: false }
        // Kuch mic sampleRate/channel ki shart nahi maante — shart
        // fail ho to saada audio maango, mic band mat karo. Mic
        // pichli recording se chhut raha ho (ya wake word ne abhi
        // chhoda ho) to ek baar ruk ke phir maango — ye asthaayi
        // busy pehle poora turn kha jaata tha.
        const micStream = await getMic(wanted).catch(async (reason: unknown) => {
          const name = (reason as { name?: string } | null)?.name || ''
          if (name === 'OverconstrainedError' || name === 'NotFoundError' || name === 'TypeError') return getMic({ audio: true, video: false })
          if (name === 'NotReadableError' || name === 'AbortError') {
            await delay(500)
            if (cancelled) throw reason
            return getMic(wanted).catch(() => getMic({ audio: true, video: false }))
          }
          throw reason
        })
        stream = micStream
        if (cancelled) { cleanup(); return }
        callbacks.microphone?.((micStream.getAudioTracks?.()[0]?.label || 'Mic (naam nahi mila)').slice(0, 120))
        const micTrack = micStream.getAudioTracks?.()[0]
        callbacks.debug?.({ micName: (micTrack?.label || 'Mic (naam nahi mila)').slice(0, 120),
          micState: micTrack ? `${micTrack.readyState}${micTrack.muted ? ', mute hai' : ''}${micTrack.enabled ? '' : ', band hai'}` : 'track nahi mila',
          stage: 'Mic khula — recording shuru' })
        if (micTrack) {
          micTrack.onended = () => {
            if (cancelled) return
            // Mic beech me band ho jaye par boli baat record ho chuki
            // ho to wahi bhej do — poori baat phenkna galat hai.
            if (chunks.length || speechAt) { stop(); return }
            cancelled = true; cleanup(); callbacks.error('Mic band ho gaya hai. Headset/mic jodkar “Baat shuru karo” dabao.')
          }
          micTrack.onmute = () => {
            if (cancelled) return
            // Mute aksar pal bhar ka hota hai (device badalna, OS ka
            // dabav) — turant error poora turn kha jaata tha. Dedh
            // second me unmute na ho tabhi wajah batao.
            clearTimeout(muteTimer)
            muteTimer = setTimeout(() => {
              if (!cancelled) { cancelled = true; cleanup(); callbacks.error('Mic mute ho gaya hai. Mic unmute karke dobara bolo.') }
            }, 1500)
          }
          micTrack.onunmute = () => { clearTimeout(muteTimer); muteTimer = undefined }
        }
        const ctx = getContext(); micContext = ctx; await ctx.resume().catch(() => {})
        if (cancelled) { cleanup(); return }
        input = ctx.createMediaStreamSource(micStream); analyser = ctx.createAnalyser(); analyser.fftSize = 1024; input.connect(analyser)
        const Recorder = (host as unknown as { MediaRecorder?: typeof MediaRecorder }).MediaRecorder
        if (!Recorder) throw new Error('Is browser me mic ki awaaz record karne ka raasta nahi hai.')
        const picked = Recorder.isTypeSupported ? pickRecorderMime((mime) => Recorder.isTypeSupported(mime)) : undefined
        recorder = picked
          ? new Recorder(micStream, { mimeType: picked, audioBitsPerSecond: 64000 })
          : new Recorder(micStream)
        const mimeType = (recorder.mimeType || picked || '').split(';')[0].trim().toLowerCase()
        callbacks.debug?.({ format: mimeType || 'browser default', stage: 'Recording chal rahi hai' })
        const convertible = !['audio/webm', 'audio/ogg', 'audio/wav'].includes(mimeType)
        // Seema paar ho to recording wahin band karke utni baat bhej
        // do — pehle poori boli baat phenk kar error milta tha.
        // Badli jaane wali (mp4) recording WAV ban kar chhoti ho
        // jaati hai, isliye uski seema badi hai.
        const byteCap = convertible ? 6_000_000 : 940_000
        recorder.ondataavailable = ({ data }) => {
          if (cancelled || !data.size) return
          bytes += data.size; chunks.push(data)
          callbacks.debug?.({ recordingBytes: bytes,
            recordingSeconds: totalAt ? Math.round((Date.now() - totalAt) / 100) / 10 : 0,
            peakPercent: Math.min(100, Math.round(peakRms / 0.05 * 100)),
            speechDetected: Boolean(speechAt) })
          if (bytes > byteCap) stop()
        }
        recorder.onerror = () => {
          if (cancelled) return
          if (chunks.length && recorder?.state === 'recording') { stop(); return }
          cancelled = true; cleanup(); callbacks.error('Mic ki recording nahi ho payi. Bolke baat dobara shuru karo.')
        }
        let recorderStopped = false
        recorder.onstop = () => {
          recorderStopped = true
          const hadSpeech = Boolean(speechAt)
          cleanup()
          if (cancelled) return
          // VAD ne awaaz na bhi pakdi ho, par clip me kuch awaaz hai
          // (peak gate) to faisla STT karega — recording phenkna band.
          // Peak shor ki satah se mila kar dekho: pankhe ka shor
          // baar-baar STT ko bhej kar limit khaata tha. Ek baar
          // bina-bolna clip STT se khali aaya ho to dobara wahi
          // shor nahi bhejte.
          // peakRms bilkul 0 = analyser mara hua tha (suspended context),
          // khamoshi ka saboot nahi — clip STT ko jayega, faisla wahi
          // karega. Asli khamoshi me mic ka noise floor 0 se upar hota hai.
          const analyserDead = peakRms === 0 && micContext?.state !== 'running'
          callbacks.debug?.({ recordingBytes: bytes,
            recordingSeconds: totalAt ? Math.round((Date.now() - totalAt) / 100) / 10 : 0,
            format: mimeType || 'browser default',
            peakPercent: Math.min(100, Math.round(peakRms / 0.05 * 100)),
            speechDetected: hadSpeech,
            stage: analyserDead ? 'Awaaz naapne wala hissa soya tha — recording phir bhi server ko jayegi' : 'Recording band — server ko bhejne ki taiyaari' })
          if (!bytes || (!hadSpeech && !finishRequested && !analyserDead && bytes <= byteCap
            && (noSpeechSttEmpty || peakRms <= Math.max(0.0012, vad.floor * 2.5)))) {
            if (callbacks.quiet) callbacks.quiet(); else callbacks.end(); return
          }
          callbacks.processing?.()
          void (async () => {
            let clip = new Blob(chunks, { type: mimeType || 'audio/webm' })
            if (convertible) {
              // Safari mp4: yahin WAV banao, warna backend mana kar dega.
              const ctx2 = getContext(); await ctx2.resume().catch(() => {})
              const decoded = await ctx2.decodeAudioData(await clip.arrayBuffer())
              const channels = Array.from({ length: decoded.numberOfChannels }, (_, i) => decoded.getChannelData(i))
              const wav = encodeMulawWav(mixdownResample(channels, decoded.sampleRate))
              clip = new Blob([wav.buffer as ArrayBuffer], { type: 'audio/wav' })
            }
            // Status call atki ho (server jag raha tha) to boli hui
            // baat uske peeche latki na rahe: 2 second me seedha
            // transcribe try karo, backend taiyaar na ho to wahi
            // saaf wajah dega.
            await withTimeout(statusPromise.catch(() => null), 2000, 'status der').catch(() => null)
            callbacks.debug?.({ stage: 'Recording server ko bheji', recordingBytes: clip.size,
              format: clip.type || mimeType, serverReply: 'intezaar…' })
            const sentAt = Date.now()
            const result = await api.transcribeLocalAudio(clip)
            callbacks.debug?.({ serverMs: Date.now() - sentAt,
              serverReply: result.text.trim() ? 'transcript aaya' : 'khaali transcript aaya',
              transcript: result.text.slice(0, 300), confidence: result.confidence ?? null })
            return result
          })().then((result) => {
            if (cancelled) return
            if (result.text.trim()) { noSpeechSttEmpty = false; callbacks.final(result.text, result.confidence ?? undefined) }
            else { if (!hadSpeech) noSpeechSttEmpty = true; callbacks.end() }
          }).catch((reason) => {
            if (cancelled) return
            const exact = failure(reason)
            callbacks.debug?.({ stage: 'Server se error', serverReply: 'error', error: exact })
            callbacks.error(convertible && reason instanceof Error && /decode|encoding/i.test(reason.message)
              ? 'Is browser ki recording samajh nahi aayi. Dobara bolo, ya type karke bhej do.'
              : exact)
          })
        }
        totalAt = Date.now()
        // mp4 me tukdo wali recording decode nahi hoti, isliye use
        // ek hi clip me rakho; webm/ogg tukdo me theek hai.
        if (convertible) recorder.start(); else recorder.start(200)
        if (recorderStopped) return
        if (finishRequested) stop()
        const samples = new Float32Array(analyser.fftSize)
        timer = setInterval(() => {
          if (cancelled || !analyser) return
          analyser.getFloatTimeDomainData(samples)
          const rms = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length)
          if (rms > peakRms) peakRms = rms
          callbacks.inputLevel?.(Math.min(1, rms / 0.05))
          const now = Date.now()
          // Hysteresis: bolna shuru unche gate par, jaari rakhna
          // neeche gate par — dheere continuation beech vaakya me
          // na kate. Gate kamre ke shor se upar rehta hai (VadGate).
          // Counter reset ki jagah decay, taaki ek neeche frame
          // poori ginati na mare.
          const aboveGate = vad.update(rms, Boolean(speechAt))
          voicedFrames = aboveGate ? voicedFrames + 1 : Math.max(0, voicedFrames - 1)
          if (aboveGate && voicedFrames >= 2) { speechAt ||= now; lastSpeech = now }
          callbacks.listeningProgress?.(Math.floor(((speechAt || totalAt) ? now - (speechAt || totalAt) : 0) / 1000), Boolean(speechAt))
          const silenceDone = speechAt && now - lastSpeech > VOICE_CAPTURE_LIMITS.silenceMs && now - speechAt > 500
          const speechDone = speechAt && now - speechAt > VOICE_CAPTURE_LIMITS.maxSpeechMs
          // Analyser mara ho (peak bilkul 0) to 20s wait par mat kaato —
          // user bol raha ho sakta hai, VAD use dekh hi nahi pa raha.
          // "Bol liya" ya kul seema par clip STT ko jayega.
          const waitDone = !speechAt && !(peakRms === 0 && micContext?.state !== 'running') && now - totalAt > VOICE_CAPTURE_LIMITS.maxWaitMs
          if (silenceDone || speechDone || waitDone || now - totalAt > VOICE_CAPTURE_LIMITS.maxTotalMs) stop()
        }, 30)
      })().catch(async (reason) => {
        cleanup()
        if (cancelled) return
        // Seva hi taiyaar na ho to wahi asal wajah hai, mic ki dikkat
        // uske peeche chhupni nahi chahiye.
        const status = await withTimeout(statusPromise.catch(() => null), 2000, 'status der').catch(() => null)
        if (cancelled) return
        const exact = status && (!status.enabled || !status.transcription_ready)
          ? transcriptionNotReadyMessage(status) : failure(reason)
        callbacks.debug?.({ stage: 'Mic/recording shuru nahi hua', micState: 'khula nahi', error: exact })
        callbacks.error(exact)
      })
      const cancel = (() => {
        cancelled = true
        if (recorder) { recorder.ondataavailable = null; recorder.onstop = null; recorder.onerror = null; stop() }
        cleanup()
        if (cancelActiveListen === cancel) cancelActiveListen = null
      }) as ListenHandle
      cancel.finish = () => { if (!cancelled) { finishRequested = true; stop() } }
      cancelActiveListen = cancel
      return cancel
    },
  }
}

/** Browser STT is explicitly disclosed as potentially online; TTS uses local voices only. */
export function createBrowserVoiceIO(host: Window = window): VoiceIO {
  let cancelActiveSpeak: (() => void) | null = null
  return {
    listen(callbacks) {
      const speech = host as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition }
      const Engine = speech.SpeechRecognition || speech.webkitSpeechRecognition
      if (!Engine) throw new Error('Is browser me bolkar baat karne ki suvidha nahi hai. Type karke baat ho sakti hai, ya Chrome extension kholo.')
      const recorder = new Engine()
      recorder.lang = 'hi-IN'; recorder.continuous = false; recorder.interimResults = true
      recorder.onresult = ({ results }) => {
        const items = Array.from(results), final = items.filter((item) => item.isFinal)
        callbacks.partial(items.map((item) => item[0].transcript).join(' '))
        if (final.length) {
          // Confidence 0 ka matlab kuch browser me "pata nahi" hota
          // hai, pakka galat nahi — use kam-bharosa maan kar har
          // baat confirm card par atkana galat tha.
          const confidences = final.map((item) => item[0].confidence).filter((value): value is number => value !== undefined && value > 0)
          callbacks.final(final.map((item) => item[0].transcript).join(' '),
            confidences.length ? Math.min(...confidences) : undefined)
        }
      }
      recorder.onerror = (event) => {
        if (event.error === 'no-speech') callbacks.end()
        else callbacks.error(event.error === 'not-allowed' || event.error === 'service-not-allowed'
          ? 'Mic ki izaazat nahi mili, isliye awaaz ruk gayi. Type karke baat ho sakti hai.'
          : 'Browser ki awaaz wali seva abhi nahi mili, isliye awaaz ruk gayi. Kuch bheja nahi gaya hai.')
      }
      recorder.onend = callbacks.end
      try { recorder.start() } catch (error) { recorder.onresult = null; recorder.onerror = null; recorder.onend = null; recorder.abort(); throw error }
      const cancel = (() => { recorder.onresult = null; recorder.onerror = null; recorder.onend = null; recorder.abort() }) as ListenHandle
      cancel.finish = () => { callbacks.processing?.(); recorder.stop() }
      return cancel
    },
    speak(text, done, error, started) {
      cancelActiveSpeak?.(); cancelActiveSpeak = null
      const cancel = speakWithLocalVoice(host, text, true, done, error, started)
      cancelActiveSpeak = cancel
      return cancel
    },
  }
}
