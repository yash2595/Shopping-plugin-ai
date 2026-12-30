import { SAARTHI_GREETING } from '../skills/saarthiSkills.ts'

export type VoicePhase = 'idle' | 'listening' | 'confirming' | 'thinking' | 'speaking' | 'error'
export interface VoiceState { enabled: boolean; phase: VoicePhase; transcript: string; message: string; audible?: boolean; reply?: string; microphone?: string; inputLevel?: number; pendingTranscript?: string; listeningSeconds?: number; speechStarted?: boolean }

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
  stt_provider?: string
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
  lines.push(status.playback_ready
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
  private lastLevelAt = 0
  private lastReply = ''
  private spokenHistory: string[] = []
  private state: VoiceState = { enabled: false, phase: 'idle', transcript: '', pendingTranscript: '', message: 'Bolke baat abhi band hai.' }
  private io: VoiceIO
  private handlers: VoiceHandlers
  constructor(io: VoiceIO, handlers: VoiceHandlers) { this.io = io; this.handlers = handlers }
  snapshot() { return { ...this.state } }
  private publish(patch: Partial<VoiceState>) { this.state = { ...this.state, ...patch }; this.handlers.changed(this.snapshot()) }
  private cancel() { clearTimeout(this.timer); this.timer = undefined; const stop = this.cancelIO; this.cancelIO = null; stop?.() }
  private valid(epoch: number) {
    if (epoch !== this.epoch || !this.state.enabled) return false
    if (!this.handlers.allowed()) { this.stop(); return false }
    return true
  }
  start(greeting?: string) {
    this.stop(false)
    if (!this.handlers.allowed()) { this.publish({ phase: 'error', message: 'Bolke baat shuru karne se pehle bolne ki izaazat do.' }); return }
    this.emptyTurns = 0; this.listenErrorTurns = 0
    this.unclearTurns = 0; this.clarificationKey = ''; this.clarificationTurns = 0; this.failedTurns = 0
    this.lastReply = ''
    this.spokenHistory = []
    this.publish({ enabled: true, transcript: '', pendingTranscript: '', reply: '', microphone: '', inputLevel: 0 })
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
    this.publish({ enabled: false, phase: 'error', audible: false, pendingTranscript: '', message })
  }
  private listen(epoch: number, message = 'Sun rahi hoon… aaram se bolo. 90 second tak bol sakte ho; 4 second chup rahoge to baat bhej dungi, ya “Bol liya — ab bhejo” dabao.') {
    if (!this.valid(epoch)) { this.stop(); return }
    this.cancel()
    this.publish({ phase: 'listening', audible: false, transcript: '', pendingTranscript: '', listeningSeconds: 0, speechStarted: false, message })
    let settled = false
    const ended = () => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      if (++this.emptyTurns >= 3) { this.fail('Kuch sunai nahi diya. Dobara “Baat shuru karo” dabake bolo.'); return }
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 400)
    }
    try {
      this.cancelIO = this.io.listen({
        inputLevel: (level) => {
          if (settled || !this.valid(epoch)) return
          const now = Date.now()
          if (now - this.lastLevelAt < 120 && Math.abs(level - (this.state.inputLevel || 0)) < 0.05) return
          this.lastLevelAt = now; this.publish({ inputLevel: level })
        },
        listeningProgress: (seconds, speechStarted) => {
          if (settled || !this.valid(epoch)) return
          if (this.state.listeningSeconds !== seconds || this.state.speechStarted !== speechStarted) this.publish({ listeningSeconds: seconds, speechStarted })
        },
        microphone: (name) => { if (!settled && this.valid(epoch)) this.publish({ microphone: name }) },
        processing: () => {
          if (settled || !this.valid(epoch)) return
          clearTimeout(this.timer)
          this.publish({ phase: 'thinking', message: 'Aapki awaaz samajh rahi hoon…' })
          this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Awaaz samajhne me bahut der ho gayi. Dobara bolo ya type karke bhej do.') }, 120000)
        },
        partial: (text) => { if (!settled && this.valid(epoch)) this.publish({ transcript: Array.from(text).slice(0, 2000).join('') }) },
        final: (text, confidence) => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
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
          this.emptyTurns = 0; this.listenErrorTurns = 0
          this.awaitConfirm(text, epoch)
        },
        quiet: () => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
          if (++this.emptyTurns >= 3) { this.fail('Awaaz bahut kam aa rahi hai, isliye sun nahi pa rahi. Mic muh ke paas karke ya headset lagakar “Baat shuru karo” dabao.'); return }
          this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch, 'Awaaz bahut kam aa rahi hai — mic thoda paas karke phir bolo, sun rahi hoon.') }, 400)
        },
        error: (message) => {
          if (settled || !this.valid(epoch)) return
          settled = true; this.cancel()
          // Pakke error (izaazat, mic nahi, seva band/taiyaar nahi) par
          // dobara sunne ka loop mat chalao — wajah dikhakar roko.
          if (/izaazat|mic.*nahi mila|busy|taiyaar nahi|band hai|record karne ka raasta nahi|Backend tak baat nahi/i.test(message)) { this.fail(message); return }
          if (++this.listenErrorTurns >= 3) { this.fail(`${message} Baar-baar wahi dikkat aa rahi hai, isliye bolke baat rok di. Screen par wajah dekh ke theek karo, phir “Baat shuru karo” dabao.`); return }
          // Limit/busy par error ko TTS me bolna wahi quota/capacity
          // aur khaata hai — screen par dikhao, thoda ruk ke suno.
          if (/limit|busy/i.test(message)) {
            this.publish({ phase: 'listening', message })
            this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 5000)
            return
          }
          this.say(`${message} Dobara bolo, sun rahi hoon.`, epoch)
        }, end: ended,
      })
      if (settled || !this.valid(epoch)) { const stop = this.cancelIO; this.cancelIO = null; stop?.() }
      else this.timer = setTimeout(ended, VOICE_CAPTURE_LIMITS.maxTotalMs + 5000)
    } catch (error) { this.fail(error instanceof Error ? error.message : 'Sunna shuru nahi ho paya.') }
  }
  private isEcho(text: string) {
    const fingerprint = (value: string) => value.toLocaleLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()
    return text.length >= 20 && this.spokenHistory.some((spoken) => fingerprint(text) === fingerprint(spoken))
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
      else this.timer = setTimeout(() => playbackFailed('Awaaz chalate-chalate samay khatm ho gaya, isliye bolna rok diya.'), 90000)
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

/** Shared desktop/MV3 speech: audio-only capture, local ASR and actual WAV playback.
 * Input/output use the explicitly configured server provider (Inworld primary).
 * No hidden recorder, implicit cloud fallback, persistent audio or camera.
 */
export function createLocalVoiceIO(api: LocalVoiceApi, host: Window = window): VoiceIO {
  let context: AudioContext | null = null
  let cancelActiveSpeak: (() => void) | null = null
  const getContext = () => {
    const AudioEngine = (host as unknown as { AudioContext: typeof AudioContext }).AudioContext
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
    if (code === 'VOICE_BUSY') return 'Awaaz wali seva abhi busy hai. Kuch second ruk ke dobara bolo.'
    if (code.includes('RATE_LIMITED') || code === 'rate_limited') return 'Awaaz wali seva ki limit lag gayi hai. Ek minute ruk ke dobara bolo — kuch bheja nahi gaya.'
    if (code.includes('STT_FAILED') || code.includes('TRANSCRIPTION_FAILED')) return 'Awaaz saaf samajh nahi aayi. Mic paas karke saaf bolo — ya type karke bhej do.'
    if (code.includes('TTS_FAILED') || code.includes('VOICE_FAILED') || code.includes('PLAYBACK')) return 'Jawab ki awaaz nahi ban payi. Jawab screen par likha hai.'
    if (code === 'INVALID_AUDIO' || code === 'INVALID_LOCAL_AUDIO') return 'Recording saaf nahi bani. Mic check karke dobara bolo.'
    const name = (error as { name?: string } | null)?.name || ''
    if (name === 'NotAllowedError' || name === 'SecurityError') return 'Mic ki izaazat nahi mili. Browser ke address bar me mic/lock icon dabakar is site ko mic Allow karo, phir “Baat shuru karo” dabao.'
    if (name === 'NotFoundError' || name === 'OverconstrainedError') return 'Mic nahi mila. Headset/mic jodo ya Windows sound setting me sahi mic chuno, phir dobara try karo.'
    if (name === 'NotReadableError' || name === 'AbortError') return 'Mic kisi aur app me busy hai ya khul nahi raha. Doosri call/recording band karke dobara try karo.'
    return error instanceof Error ? error.message : 'Awaaz wali seva abhi nahi mil rahi. Backend dobara chalu karke try karo.'
  }
  return {
    dispose: () => { cancelActiveSpeak?.(); cancelActiveSpeak = null; const current = context; context = null; if (current && current.state !== 'closed') void current.close().catch(() => {}) },
    speak(text, done, error, started) {
      // Naya jawab = purani awaaz pehle band, chahe purana cancel bulaya gaya ho ya nahi.
      cancelActiveSpeak?.(); cancelActiveSpeak = null
      const ctx = getContext()
      let cancelled = false, source: AudioBufferSourceNode | null = null
      const cancel = () => { cancelled = true; const active = source; source = null; if (active) { active.stop(); active.disconnect() }; host.speechSynthesis?.cancel(); host.electronAPI?.setOrbSpeaking(false); if (cancelActiveSpeak === cancel) cancelActiveSpeak = null }
      cancelActiveSpeak = cancel
      void (async () => {
        const status = await voiceStatus()
        if (cancelled) return
        if (!status.enabled || !status.playback_ready) throw new Error(playbackNotReadyMessage(status))
        const prepare = async (part: string) => {
          const clip = await api.synthesizeLocalSpeech(part)
          if (cancelled) return null
          if (clip.content_type !== 'audio/wav' || clip.audio_base64.length > 2200000) throw new Error('Awaaz wali seva se sahi awaaz nahi aayi.')
          const raw = atob(clip.audio_base64)
          const bytes = Uint8Array.from(raw, (character) => character.charCodeAt(0))
          if (raw.slice(0, 4) !== 'RIFF' || raw.slice(8, 12) !== 'WAVE') throw new Error('Jawab ki awaaz sahi recording nahi hai.')
          return ctx.decodeAudioData(bytes.buffer)
        }
        const parts = speechSegments(text)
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
          if (ctx.state !== 'running') throw new Error('Speaker par awaaz ruki hui hai. Ek baar “Awaaz check karo” dabao.')
          pending = index + 1 < parts.length ? next(parts[index + 1]) : null
          await new Promise<void>((resolve) => {
            const clipSource = ctx.createBufferSource(); source = clipSource
            clipSource.buffer = buffer; clipSource.connect(ctx.destination)
            clipSource.onended = () => { clipSource.disconnect(); if (source === clipSource) source = null; host.electronAPI?.setOrbSpeaking(false); resolve() }
            clipSource.start(); host.electronAPI?.setOrbSpeaking(true); started?.()
          })
          if (cancelled) return
        }
        if (cancelActiveSpeak === cancel) cancelActiveSpeak = null
        done()
      })().catch((reason) => {
        if (cancelled) return
        // Server TTS rate-limit/fail ho jaye (live 429 pakda gaya tha)
        // to jawab awaaz ke bina na rahe: browser ki local awaaz se
        // wahi text bolo. Ye fallback hai, server awaaz ka daava nahi.
        const synth = host.speechSynthesis
        const Utterance = (host as unknown as { SpeechSynthesisUtterance?: typeof SpeechSynthesisUtterance }).SpeechSynthesisUtterance
        if (synth && Utterance) {
          try {
            const utterance = new Utterance(text)
            const voices = synth.getVoices()
            const voice = voices.find((item) => item.lang.startsWith('hi')) || voices.find((item) => item.lang.startsWith('en')) || voices[0]
            if (voice) { utterance.voice = voice; utterance.lang = voice.lang } else utterance.lang = 'hi-IN'
            utterance.onstart = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(true); started?.() } }
            utterance.onend = () => { if (cancelActiveSpeak === cancel) cancelActiveSpeak = null; host.electronAPI?.setOrbSpeaking(false); if (!cancelled) done() }
            utterance.onerror = () => { if (cancelActiveSpeak === cancel) cancelActiveSpeak = null; host.electronAPI?.setOrbSpeaking(false); if (!cancelled) error(failure(reason)) }
            const cancelSynth = () => { cancelled = true; synth.cancel(); host.electronAPI?.setOrbSpeaking(false); if (cancelActiveSpeak === cancelSynth) cancelActiveSpeak = null }
            cancelActiveSpeak = cancelSynth
            synth.cancel(); synth.speak(utterance)
            return
          } catch { /* neeche imaandaar error jayega */ }
        }
        if (cancelActiveSpeak === cancel) cancelActiveSpeak = null
        host.electronAPI?.setOrbSpeaking(false); error(failure(reason))
      })
      return cancel
    },
    listen(callbacks) {
      let cancelled = false, finishRequested = false, stream: MediaStream | null = null, recorder: MediaRecorder | null = null
      let input: MediaStreamAudioSourceNode | null = null, analyser: AnalyserNode | null = null
      let timer: ReturnType<typeof setInterval> | undefined
      const chunks: Blob[] = []
      let bytes = 0, speechAt = 0, lastSpeech = 0, totalAt = 0, voicedFrames = 0, peakRms = 0
      let micContext: AudioContext | null = null
      const cleanup = () => { clearInterval(timer); timer = undefined; input?.disconnect(); input = null; analyser?.disconnect(); analyser = null; stream?.getTracks().forEach((track) => track.stop()); stream = null }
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
        // Kuch mic sampleRate/channel ki shart nahi maante — shart
        // fail ho to saada audio maango, mic band mat karo.
        const micStream = await getMic({ audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: true, channelCount: 1, sampleRate: 48000 }, video: false })
          .catch((reason: unknown) => {
            const name = (reason as { name?: string } | null)?.name || ''
            if (name === 'OverconstrainedError' || name === 'NotFoundError') return getMic({ audio: true, video: false })
            throw reason
          })
        stream = micStream
        if (cancelled) { cleanup(); return }
        callbacks.microphone?.((micStream.getAudioTracks?.()[0]?.label || 'Mic (naam nahi mila)').slice(0, 120))
        const micTrack = micStream.getAudioTracks?.()[0]
        if (micTrack) {
          micTrack.onended = () => { if (!cancelled) { cancelled = true; cleanup(); callbacks.error('Mic band ho gaya hai. Headset/mic jodkar “Baat shuru karo” dabao.') } }
          micTrack.onmute = () => { if (!cancelled) callbacks.error('Mic mute ho gaya hai. Mic unmute karke dobara bolo.') }
        }
        const ctx = getContext(); micContext = ctx; await ctx.resume().catch(() => {})
        input = ctx.createMediaStreamSource(micStream); analyser = ctx.createAnalyser(); analyser.fftSize = 1024; input.connect(analyser)
        const Recorder = (host as unknown as { MediaRecorder: typeof MediaRecorder }).MediaRecorder
        const mimeType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'].find((mime) => Recorder?.isTypeSupported(mime))
        if (!mimeType) throw new Error('Is browser me mic ki awaaz record karne ka raasta nahi hai.')
        recorder = new Recorder(micStream, { mimeType, audioBitsPerSecond: 64000 })
        recorder.ondataavailable = ({ data }) => { if (!cancelled && data.size) { bytes += data.size; if (bytes > VOICE_CAPTURE_LIMITS.maxAudioBytes) { cancelled = true; stop(); cleanup(); callbacks.error('Boli hui baat 90 second ki seema se lambi ho gayi. Dobara bolo, ya baat do hisso me bolo.'); return }; chunks.push(data) } }
        recorder.onerror = () => { if (!cancelled) { cancelled = true; cleanup(); callbacks.error('Mic ki recording nahi ho payi. Bolke baat dobara shuru karo.') } }
        recorder.onstop = () => {
          cleanup()
          if (cancelled) return
          // VAD ne awaaz na bhi pakdi ho, par clip me kuch awaaz hai
          // (peak gate) to faisla STT karega — recording phenkna band.
          // Pehle dheere bolne wale ki poori baat yahin discard ho
          // jaati thi aur user ko wajah bhi nahi milti thi.
          // peakRms bilkul 0 = analyser mara hua tha (suspended context),
          // khamoshi ka saboot nahi — clip STT ko jayega, faisla wahi
          // karega. Asli khamoshi me mic ka noise floor 0 se upar hota hai.
          if (!speechAt && !finishRequested && peakRms <= 0.0012 && !(peakRms === 0 && micContext?.state !== 'running')) { if (callbacks.quiet) callbacks.quiet(); else callbacks.end(); return }
          callbacks.processing?.()
          const clip = new Blob(chunks, { type: mimeType })
          // Status call pehle fail ho gayi ho (server jag raha tha)
          // to boli hui baat phenko mat: seedha transcribe try karo,
          // backend taiyaar na ho to wahi saaf wajah dega.
          void statusPromise.catch(() => null).then(() => api.transcribeLocalAudio(clip)).then((result) => {
            if (cancelled) return
            if (result.text.trim()) callbacks.final(result.text, result.confidence ?? undefined)
            else callbacks.end()
          }).catch((reason) => { if (!cancelled) callbacks.error(failure(reason)) })
        }
        totalAt = Date.now(); recorder.start(200)
        if (finishRequested) stop()
        const samples = new Float32Array(analyser.fftSize)
        timer = setInterval(() => {
          if (cancelled || !analyser) return
          analyser.getFloatTimeDomainData(samples)
          const rms = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length)
          if (rms > peakRms) peakRms = rms
          callbacks.inputLevel?.(Math.min(1, rms / 0.05))
          const now = Date.now()
          // Hysteresis: bolna shuru 0.0028 par, jaari rakhna 0.0014 par —
          // dheere continuation beech vaakya me na kate. Counter reset
          // ki jagah decay, taaki ek neeche frame poori ginati na mare.
          // Backend Whisper 0.003 par awaaz maanta hai; purana 0.006
          // gate usse 2 guna uncha tha aur quiet speech phenk deta tha.
          const gate = speechAt ? 0.0014 : 0.0028
          voicedFrames = rms > gate ? voicedFrames + 1 : Math.max(0, voicedFrames - 1)
          if (rms > gate && voicedFrames >= 2) { speechAt ||= now; lastSpeech = now }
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
        const status = await statusPromise.catch(() => null)
        if (cancelled) return
        callbacks.error(status && (!status.enabled || !status.transcription_ready)
          ? transcriptionNotReadyMessage(status) : failure(reason))
      })
      const cancel = (() => {
        cancelled = true
        if (recorder) { recorder.ondataavailable = null; recorder.onstop = null; recorder.onerror = null; stop() }
        cleanup()
      }) as ListenHandle
      cancel.finish = () => { if (!cancelled) { finishRequested = true; stop() } }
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
        if (final.length) callbacks.final(final.map((item) => item[0].transcript).join(' '), Math.min(...final.map((item) => item[0].confidence ?? 1)))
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
      const synth = host.speechSynthesis
      if (!synth) throw new Error('Local awaaz uplabdh nahi hai. Jawab screen par likha hai, awaaz me nahi bola gaya.')
      cancelActiveSpeak?.(); cancelActiveSpeak = null
      let cancelled = false, utterance: SpeechSynthesisUtterance | undefined, timer: ReturnType<typeof setTimeout> | undefined
      const play = () => {
        if (cancelled || utterance) return
        const voices = synth.getVoices().filter((voice) => voice.localService)
        const voice = voices.find((item) => item.lang.startsWith('hi')) || voices.find((item) => item.lang.startsWith('en')) || voices[0]
        if (!voice) return
        clearTimeout(timer); synth.removeEventListener('voiceschanged', play)
        utterance = new SpeechSynthesisUtterance(text); utterance.voice = voice; utterance.lang = voice.lang
        utterance.onstart = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(true); started?.() } }
        utterance.onend = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(false); done() } }
        utterance.onerror = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(false); error('Local awaaz nahi chali. Jawab screen par likha hai, awaaz me nahi bola gaya.') } }
        synth.speak(utterance)
      }
      synth.cancel(); synth.addEventListener('voiceschanged', play)
      timer = setTimeout(() => { if (!cancelled && !utterance) error('Local awaaz uplabdh nahi hai. Jawab screen par likha hai, awaaz me nahi bola gaya.') }, 1800)
      play()
      const cancel = () => {
        cancelled = true; clearTimeout(timer); synth.removeEventListener('voiceschanged', play)
        if (utterance) { utterance.onstart = null; utterance.onend = null; utterance.onerror = null }
        synth.cancel(); host.electronAPI?.setOrbSpeaking(false)
        if (cancelActiveSpeak === cancel) cancelActiveSpeak = null
      }
      cancelActiveSpeak = cancel
      return cancel
    },
  }
}
