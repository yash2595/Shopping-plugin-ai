export type VoicePhase = 'idle' | 'listening' | 'thinking' | 'speaking' | 'error'
export interface VoiceState { enabled: boolean; phase: VoicePhase; transcript: string; message: string; audible?: boolean; reply?: string; microphone?: string; inputLevel?: number }
export interface VoiceIO {
  listen(callbacks: { partial: (text: string) => void; final: (text: string, confidence?: number) => void;
    error: (message: string) => void; end: () => void; processing?: () => void;
    inputLevel?: (level: number) => void; microphone?: (name: string) => void }): () => void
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
  private cancelIO: (() => void) | null = null
  private timer: ReturnType<typeof setTimeout> | undefined
  private emptyTurns = 0
  private unclearTurns = 0
  private clarificationKey = ''
  private clarificationTurns = 0
  private failedTurns = 0
  private lastReply = ''
  private spokenHistory: string[] = []
  private state: VoiceState = { enabled: false, phase: 'idle', transcript: '', message: 'Voice conversation is off.' }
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
  start() {
    this.stop(false)
    if (!this.handlers.allowed()) { this.publish({ phase: 'error', message: 'Allow browser speech before starting a voice conversation.' }); return }
    this.emptyTurns = 0
    this.unclearTurns = 0; this.clarificationKey = ''; this.clarificationTurns = 0; this.failedTurns = 0
    this.lastReply = ''
    this.spokenHistory = []
    this.publish({ enabled: true, transcript: '', reply: '', microphone: '', inputLevel: 0 })
    this.say('नमस्ते! मैं सार्थी हूँ, आपका AI shopping साथी। आप कैसे हैं?', this.epoch)
  }
  stop(interrupt = true) {
    const alreadyIdle = !this.state.enabled && this.state.phase === 'idle'
    this.epoch++; this.cancel()
    this.io.dispose?.()
    this.lastReply = ''
    if (alreadyIdle) return
    if (interrupt && this.state.enabled) this.handlers.interrupt()
    this.publish({ enabled: false, phase: 'idle', transcript: '', audible: false, message: 'Voice conversation ended. Microphone is off.' })
  }
  interrupt() {
    if (!this.state.enabled) return
    this.epoch++; this.cancel(); this.handlers.interrupt(); this.emptyTurns = 0
    this.listen(this.epoch)
  }
  submit(text: string) {
    if (!this.state.enabled) return
    this.epoch++; this.cancel(); this.handlers.interrupt()
    void this.accept(text, this.epoch)
  }
  private fail(message: string) {
    this.epoch++; this.cancel(); this.io.dispose?.(); this.handlers.interrupt()
    this.publish({ enabled: false, phase: 'error', audible: false, message })
  }
  private listen(epoch: number) {
    if (!this.valid(epoch)) { this.stop(); return }
    this.cancel()
    this.publish({ phase: 'listening', audible: false, transcript: '', message: 'Sun raha hoon… boliye. Reply ke waqt mic band rahega.' })
    let settled = false
    const ended = () => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      if (++this.emptyTurns >= 3) { this.fail('Kuch sunai nahi diya. Voice conversation dobara start kar sakte hain.'); return }
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 400)
    }
    try {
      this.cancelIO = this.io.listen({
        inputLevel: (level) => { if (!settled && this.valid(epoch)) this.publish({ inputLevel: level }) },
        microphone: (name) => { if (!settled && this.valid(epoch)) this.publish({ microphone: name }) },
        processing: () => {
          if (settled || !this.valid(epoch)) return
          clearTimeout(this.timer)
          this.publish({ phase: 'thinking', message: 'Aapki awaaz local model par samajh raha hoon…' })
          this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Speech recognition timed out. Please try a shorter request.') }, 65000)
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
            this.publish({ transcript: Array.from(text).slice(0, 2000).join('') })
            this.unclear(epoch); return
          }
          this.emptyTurns = 0
          void this.accept(text, epoch)
        },
        error: (message) => { if (!settled && this.valid(epoch)) { settled = true; this.fail(message) } }, end: ended,
      })
      if (settled || !this.valid(epoch)) { const stop = this.cancelIO; this.cancelIO = null; stop?.() }
      else this.timer = setTimeout(ended, 25000)
    } catch (error) { this.fail(error instanceof Error ? error.message : 'Speech recognition could not start.') }
  }
  private unclear(epoch: number) {
    if (++this.unclearTurns >= 2) {
      this.say('आवाज़ साफ़ नहीं समझ आ रही, इसलिए अभी रुक रहा हूँ। Microphone पास करके Start talking दबाइए।', epoch, false)
    } else this.say('माफ़ कीजिए, आपकी बात साफ़ नहीं सुनाई दी। एक बार फिर बोलेंगे?', epoch)
  }
  private async accept(raw: string, epoch: number) {
    if (!this.valid(epoch)) return
    const text = raw.trim()
    if (!text || Array.from(text).length > 2000) { this.unclear(epoch); return }
    if (stopRequest.test(text)) { this.stop(); return }
    if (/^(?:repeat(?: that| please)?|say that again|phir se bolo|dobara bolo|kya kaha|फिर से बोलो|दोबारा बोलो|क्या कहा)[.!?।]*$/i.test(text) && this.lastReply) { this.say(this.lastReply, epoch); return }
    const fingerprint = (value: string) => value.toLocaleLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()
    if (text.length >= 20 && this.spokenHistory.some((spoken) => fingerprint(text) === fingerprint(spoken))) { this.unclear(epoch); return }
    this.unclearTurns = 0
    this.publish({ phase: 'thinking', transcript: text, message: 'Samajh raha hoon aur browser ka result check kar raha hoon…' })
    this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Request timed out. Voice stopped; check the browser before trying again.') }, 650000)
    try {
      const reply = await this.handlers.turn(text)
      if (!this.valid(epoch)) return
      const result = typeof reply === 'string' ? { text: reply } : reply
      this.failedTurns = result.failed ? this.failedTurns + 1 : 0
      if (this.failedTurns >= 2) {
        this.say('काम दो बार पूरा नहीं हो पाया, इसलिए अभी रुक रहा हूँ। Screen पर error देखिए; ठीक होने पर Start talking से शुरू करें।', epoch, false)
        return
      }
      if (result.needsInput) {
        const key = result.progressKey ?? result.text
        this.clarificationTurns = key === this.clarificationKey ? this.clarificationTurns + 1 : 1
        this.clarificationKey = key
        if (this.clarificationTurns >= 3) {
          this.say('आपकी बात अभी साफ़ नहीं समझ पा रहा, इसलिए बार-बार वही सवाल नहीं दोहराऊँगा। Voice रोक रहा हूँ। Start talking से फिर शुरू कर सकते हैं।', epoch, false)
          return
        }
      } else { this.clarificationKey = ''; this.clarificationTurns = 0 }
      this.say(result.text || 'आगे क्या देखना चाहेंगे?', epoch)
    } catch {
      if (this.valid(epoch)) {
        if (++this.failedTurns >= 2) this.say('काम पूरा नहीं हो पा रहा, इसलिए Voice रोक रहा हूँ। Screen पर error देखकर फिर शुरू करें।', epoch, false)
        else this.say('इस बार बात पूरी नहीं हो पाई। एक बार फिर बताइए, मैं कोशिश करता हूँ।', epoch)
      }
    }
  }
  private say(text: string, epoch: number, listenAfter = true) {
    if (!this.valid(epoch)) { this.stop(); return }
    this.cancel()
    this.lastReply = text
    this.spokenHistory = [...this.spokenHistory, text].slice(-4)
    this.publish({ phase: 'speaking', audible: false, inputLevel: 0, reply: text, message: 'Reply ki awaaz taiyaar ho rahi hai…' })
    let settled = false
    const done = () => {
      if (settled || !this.valid(epoch)) return
      settled = true; this.cancel()
      if (!listenAfter) { this.stop(false); this.publish({ message: text }); return }
      // Let speaker playback drain before opening the microphone (no self-commands).
      this.timer = setTimeout(() => { this.timer = undefined; this.listen(epoch) }, 350)
    }
    try {
      this.cancelIO = this.io.speak(Array.from(text).slice(0, 2000).join(''), done,
        (message) => { if (!settled && this.valid(epoch)) { settled = true; this.fail(message) } },
        () => { if (!settled && this.valid(epoch)) this.publish({ audible: true, message: 'Saarthi bol raha hai. “Interrupt and speak” se beech mein bol sakte hain.' }) })
      if (settled || !this.valid(epoch)) { const stop = this.cancelIO; this.cancelIO = null; stop?.() }
      else this.timer = setTimeout(() => { if (this.valid(epoch)) this.fail('Voice playback timed out. Please test the speaker and retry.') }, 90000)
    } catch (error) { this.fail(error instanceof Error ? error.message : 'Voice playback is unavailable.') }
  }
}

interface RecognitionResult { isFinal: boolean; 0: { transcript: string; confidence?: number } }
interface Recognition {
  lang: string; continuous: boolean; interimResults: boolean; start: () => void; abort: () => void
  onresult: ((event: { results: ArrayLike<RecognitionResult> }) => void) | null
  onerror: ((event: { error?: string }) => void) | null
  onend: (() => void) | null
}

export interface LocalVoiceApi {
  getLocalVoiceStatus: () => Promise<{ enabled: boolean; transcription_ready: boolean; playback_ready: boolean; output_provider?: 'windows' | 'inworld'; voice_name?: string }>
  transcribeLocalAudio: (audio: Blob) => Promise<{ text: string; confidence: number }>
  synthesizeLocalSpeech: (text: string) => Promise<{ audio_base64: string; content_type: 'audio/wav' }>
}

export function speechSegments(text: string): string[] {
  const characters = Array.from(text.trim()).slice(0, 1200)
  const segments: string[] = []
  while (characters.length) {
    let count = Math.min(200, characters.length)
    if (characters.length > count) {
      let boundary = -1
      for (let i = 0; i < count; i++) if ('.!?।'.includes(characters[i])) boundary = i
      if (boundary >= 60) count = boundary + 1
      else { const space = characters.slice(0, count).lastIndexOf(' '); if (space > 60) count = space }
    }
    const segment = characters.splice(0, count).join('').trim()
    if (segment) segments.push(segment)
  }
  return segments
}

/** Shared desktop/MV3 speech: audio-only capture, local ASR and actual WAV playback.
 * Local input; output uses the explicitly configured Windows/Inworld provider.
 * No hidden recorder, implicit cloud fallback, persistent audio or camera.
 */
export function createLocalVoiceIO(api: LocalVoiceApi, host: Window = window): VoiceIO {
  let context: AudioContext | null = null
  const getContext = () => {
    const AudioEngine = (host as unknown as { AudioContext: typeof AudioContext }).AudioContext
    if (!AudioEngine) throw new Error('This browser cannot play audio. Restart Saarthi and test the speaker.')
    if (!context || context.state === 'closed') context = new AudioEngine()
    // Called synchronously from Start/Test speaker to unlock playback under the user gesture.
    void context.resume().catch(() => {})
    return context
  }
  const failure = (error: unknown) => error instanceof Error ? error.message : 'Local voice service is unavailable. Please restart the local backend.'
  return {
    dispose: () => { const current = context; context = null; if (current && current.state !== 'closed') void current.close().catch(() => {}) },
    speak(text, done, error, started) {
      const ctx = getContext()
      let cancelled = false, source: AudioBufferSourceNode | null = null
      void (async () => {
        const status = await api.getLocalVoiceStatus()
        if (cancelled) return
        if (!status.enabled || !status.playback_ready) throw new Error(status.output_provider === 'inworld' ? 'Inworld Aarav is not configured. Set the backend Inworld key and voice configuration, then restart it.' : 'Local reply voice is not ready. Start the backend with local voice enabled.')
        const prepare = async (part: string) => {
          const clip = await api.synthesizeLocalSpeech(part)
          if (cancelled) return null
          if (clip.content_type !== 'audio/wav' || clip.audio_base64.length > 1400000) throw new Error('The voice service returned invalid audio.')
          const raw = atob(clip.audio_base64)
          const bytes = Uint8Array.from(raw, (character) => character.charCodeAt(0))
          if (raw.slice(0, 4) !== 'RIFF' || raw.slice(8, 12) !== 'WAVE') throw new Error('The reply is not a valid WAV recording.')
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
          if (ctx.state !== 'running') throw new Error('Speaker playback is blocked. Press Test speaker once to enable audio.')
          pending = index + 1 < parts.length ? next(parts[index + 1]) : null
          await new Promise<void>((resolve) => {
            const clipSource = ctx.createBufferSource(); source = clipSource
            clipSource.buffer = buffer; clipSource.connect(ctx.destination)
            clipSource.onended = () => { clipSource.disconnect(); if (source === clipSource) source = null; host.electronAPI?.setOrbSpeaking(false); resolve() }
            clipSource.start(); host.electronAPI?.setOrbSpeaking(true); started?.()
          })
          if (cancelled) return
        }
        done()
      })().catch((reason) => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(false); error(failure(reason)) } })
      return () => { cancelled = true; const active = source; source = null; if (active) { active.stop(); active.disconnect() }; host.electronAPI?.setOrbSpeaking(false) }
    },
    listen(callbacks) {
      let cancelled = false, stream: MediaStream | null = null, recorder: MediaRecorder | null = null
      let input: MediaStreamAudioSourceNode | null = null, analyser: AnalyserNode | null = null
      let timer: ReturnType<typeof setInterval> | undefined
      const chunks: Blob[] = []
      let bytes = 0, speechAt = 0, lastSpeech = 0, totalAt = 0, voicedFrames = 0
      const cleanup = () => { clearInterval(timer); timer = undefined; input?.disconnect(); input = null; analyser?.disconnect(); analyser = null; stream?.getTracks().forEach((track) => track.stop()); stream = null }
      const stop = () => { if (recorder?.state === 'recording') recorder.stop() }
      void (async () => {
        const status = await api.getLocalVoiceStatus()
        if (cancelled) return
        if (!status.enabled || !status.transcription_ready) throw new Error('The local speech model is not ready. Complete local voice setup before starting.')
        if (!host.navigator.mediaDevices?.getUserMedia) throw new Error('Microphone capture is unavailable in this browser.')
        stream = await host.navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true }, video: false })
        if (cancelled) { cleanup(); return }
        callbacks.microphone?.((stream.getAudioTracks?.()[0]?.label || 'Default microphone').slice(0, 120))
        const ctx = getContext()
        input = ctx.createMediaStreamSource(stream); analyser = ctx.createAnalyser(); analyser.fftSize = 2048; input.connect(analyser)
        const Recorder = (host as unknown as { MediaRecorder: typeof MediaRecorder }).MediaRecorder
        const mimeType = ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus'].find((mime) => Recorder?.isTypeSupported(mime))
        if (!mimeType) throw new Error('This browser has no supported microphone encoder.')
        recorder = new Recorder(stream, { mimeType, audioBitsPerSecond: 24000 })
        recorder.ondataavailable = ({ data }) => { if (!cancelled && data.size) { bytes += data.size; if (bytes > 180000) { cancelled = true; stop(); cleanup(); callbacks.error('Spoken request is too long. Please keep it under 15 seconds.'); return }; chunks.push(data) } }
        recorder.onerror = () => { if (!cancelled) { cancelled = true; cleanup(); callbacks.error('Microphone recording failed. Please restart the voice session.') } }
        recorder.onstop = () => {
          cleanup()
          if (cancelled) return
          if (!speechAt) { callbacks.end(); return }
          callbacks.processing?.()
          const clip = new Blob(chunks, { type: mimeType })
          void api.transcribeLocalAudio(clip).then((result) => {
            if (cancelled) return
            if (result.text.trim()) callbacks.final(result.text, result.confidence)
            else callbacks.end()
          }).catch((reason) => { if (!cancelled) callbacks.error(failure(reason)) })
        }
        totalAt = Date.now(); recorder.start(200)
        const samples = new Float32Array(analyser.fftSize)
        timer = setInterval(() => {
          if (cancelled || !analyser) return
          analyser.getFloatTimeDomainData(samples)
          const rms = Math.sqrt(samples.reduce((sum, value) => sum + value * value, 0) / samples.length)
          callbacks.inputLevel?.(Math.min(1, rms / 0.05))
          const now = Date.now()
          // Preserve quiet speech while ignoring isolated clicks. The recorder
          // already buffers from listen-start, so the first syllable is retained.
          voicedFrames = rms > 0.008 ? voicedFrames + 1 : 0
          if (voicedFrames >= 2) { speechAt ||= now; lastSpeech = now }
          if (speechAt && (now - lastSpeech > 1000 && now - speechAt > 500 || now - speechAt > 12000) || now - totalAt > 18000) stop()
        }, 60)
      })().catch((reason) => { cleanup(); if (!cancelled) callbacks.error(failure(reason)) })
      return () => {
        cancelled = true
        if (recorder) { recorder.ondataavailable = null; recorder.onstop = null; recorder.onerror = null; stop() }
        cleanup()
      }
    },
  }
}

/** Browser STT is explicitly disclosed as potentially online; TTS uses local voices only. */
export function createBrowserVoiceIO(host: Window = window): VoiceIO {
  return {
    listen(callbacks) {
      const speech = host as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition }
      const Engine = speech.SpeechRecognition || speech.webkitSpeechRecognition
      if (!Engine) throw new Error('This browser has no speech recognizer. Open the Chrome extension in a speech-capable browser; typed conversation still works.')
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
          ? 'Microphone/speech permission is unavailable. Voice stopped; typed conversation still works.'
          : 'The browser speech service is unavailable. Voice stopped; no transcript was submitted.')
      }
      recorder.onend = callbacks.end
      try { recorder.start() } catch (error) { recorder.onresult = null; recorder.onerror = null; recorder.onend = null; recorder.abort(); throw error }
      return () => { recorder.onresult = null; recorder.onerror = null; recorder.onend = null; recorder.abort() }
    },
    speak(text, done, error) {
      const synth = host.speechSynthesis
      if (!synth) throw new Error('Local speech playback is unavailable. The text reply remains here.')
      let cancelled = false, utterance: SpeechSynthesisUtterance | undefined, timer: ReturnType<typeof setTimeout> | undefined
      const play = () => {
        if (cancelled || utterance) return
        const voices = synth.getVoices().filter((voice) => voice.localService)
        const voice = voices.find((item) => item.lang.startsWith('hi')) || voices.find((item) => item.lang.startsWith('en')) || voices[0]
        if (!voice) return
        clearTimeout(timer); synth.removeEventListener('voiceschanged', play)
        utterance = new SpeechSynthesisUtterance(text); utterance.voice = voice; utterance.lang = voice.lang
        utterance.onstart = () => { if (!cancelled) host.electronAPI?.setOrbSpeaking(true) }
        utterance.onend = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(false); done() } }
        utterance.onerror = () => { if (!cancelled) { host.electronAPI?.setOrbSpeaking(false); error('Local voice playback failed. The text reply remains here.') } }
        synth.speak(utterance)
      }
      synth.cancel(); synth.addEventListener('voiceschanged', play)
      timer = setTimeout(() => { if (!cancelled && !utterance) error('A local voice is unavailable. The text reply remains here.') }, 1800)
      play()
      return () => {
        cancelled = true; clearTimeout(timer); synth.removeEventListener('voiceschanged', play)
        if (utterance) { utterance.onstart = null; utterance.onend = null; utterance.onerror = null }
        synth.cancel(); host.electronAPI?.setOrbSpeaking(false)
      }
    },
  }
}
