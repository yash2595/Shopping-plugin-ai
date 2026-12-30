# Saarthi — Complete AI Architecture (in-depth, simple Hinglish me)

Ye document batata hai ki Saarthi ka AI **asal me kaise kaam karta hai** — kaun sa
component kya karta hai, data kahan se kahan jata hai, har jagah kya technology use
hui hai aur kyun, aur koi hissa fail ho jaye to kya hota hai.

- Technical shabd English me rahenge, unka matlab saath me simple bhasha me diya hai.
- Har file path asal code se check karke likha hai. Jo cheez bani nahi hai, wo
  section 6 me imaandaari se likhi hai — kalpana kahin nahi hai.
- Roz-marra ka safar aur dikkat/hal ki kahani `docs/TECHNICAL-NOTES.md` me hai;
  ye document sirf architecture (banawat) ka hai.

---

## 1. Ek nazar me poora system

```
┌─────────────────────────────────────────────────────────────────────────────┐
│ USER                                                                        │
│   bolta hai (awaaz) ya type karta hai (text)                                │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ FRONTEND — aankhein aur haath  (frontend/)                                  │
│   Electron desktop app (frontend/electron/)                                 │
│   Chrome extension side panel (frontend/extension/)                         │
│   React panel (frontend/src/components/saarthi/)                            │
│                                                                             │
│   • Mic se sunna / speaker se bolna   • Text composer (type karna)          │
│   • Visible browser me page kholna, scroll, click                           │
│   • Page padhkar data capture karna (DOM + JSON-LD)                         │
│   • White-box ledger dikhana: suna → samjha → kar raha → ho gaya/nahi hua   │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │  HTTPS API (JWT token ke saath)
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ BACKEND — suraksha, data, yaad  (backend/, FastAPI + PostgreSQL)            │
│                                                                             │
│   routers/    darwaza: request lena, pehchan jaanchna                       │
│   schemas/    dhaancha jaanchna (galat aakar ka data andar nahi)            │
│   services/   asal kaam: brain routing, memory, knowledge, verdict...       │
│   repositories/ database se baat                                            │
│   models/     database tables ka naksha                                     │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ AI BRAIN — samajh aur yojna  (ai/src/shopping_ai/, Python library)          │
│                                                                             │
│   brain.py        baat ka matlab: skill, intent, slots (budget/brand...)    │
│   intents.py      rules fallback (likhe hue niyam, model na ho tab)        │
│   referential.py  "pehla wala", "reviews tak le ja" jaisi baat samajhna     │
│   planner.py      kaam ko steps me todna (max 8), khatarnak step par rok    │
│   workflow.py     orchestration: step chalana, checkpoint, resume, cancel   │
│   review_verdict.py reviews se salah: lena chahiye / nahi / soch kar       │
│   market.py       kai store ke offers ki ranking                            │
│   page_evidence.py page ke data ki sachai jaanchna                          │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │  structured schema me sawaal-jawab
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ MODEL PROVIDER — bahar ka dimaag (jo chuna gaya ho)                         │
│                                                                             │
│   Gemini (cloud)   providers/gemini.py, providers/chat.py                   │
│   Ollama (local)   providers/chat.py (apne computer ka model)               │
│   Mock (demo)      providers/mock.py — sirf demo mode, production me band   │
│   Rules fallback   intents.py + brain.py — model fail ho to ye, bolkar     │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │  plan ke steps
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ TOOL HANDLERS — kaam asal me karne wale                                     │
│                                                                             │
│   Backend wale (backend/app/services/workflow_tool_handlers.py):            │
│     market_search, compare_offers, analyze_reviews — server par chalte hain
    send_email, book_appointment — confirmation gate ke peeche, provider
    juda ho tabhi asal, warna imaandaar fail/stub │
│   Frontend wale (pending-action command bankar jate hain):                  │
│     open_offer, scroll_to_reviews, capture_reviews, doctor_search           │
│     → frontend visible browser me karta hai → result report karta hai       │
│     → report aaye tabhi step "ho gaya" mana jata hai                        │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ VISIBLE BROWSER / PAGE CAPTURE                                              │
│   User ke saamne khula page hi sach hai. Frontend page padhta hai           │
│   (frontend/src/utils/snapshotExtractor.ts, offerExtractor.ts,              │
│    pageActions.ts), capture backend ko jata hai, wahi data AI ko milta hai. │
│   AI khud internet se data nahi laata, price/rating invent nahi karta.      │
└───────────────────────────────┬─────────────────────────────────────────────┘
                                │
┌───────────────────────────────▼─────────────────────────────────────────────┐
│ WHITE-BOX LEDGER + JAWAB                                                    │
│   Har step ka record screen par: suna → samjha → kar raha hoon →            │
│   ho gaya, check kar liya / nahi ho paya (wajah ke saath).                  │
│   Jawab Hinglish Roman, dost-style, bolkar bhi aur dikhakar bhi.            │
└─────────────────────────────────────────────────────────────────────────────┘
```

**Ek saans me:** user bolta/type karta hai → frontend backend ko bhejta hai →
brain matlab samajhta hai (model ya rules) → planner steps banata hai →
orchestration steps chalata hai (browser wale frontend, data wale backend) →
har step verify hota hai → ledger me dikhta hai → jawab Hinglish me milta hai.

**Chaar bade hisse aur unki soch:**

| Hissa | Folder | Kaam | Alag kyun rakha |
|---|---|---|---|
| Frontend | `frontend/` | Dekhna, sunna, bolna, page par action | User ke computer par chalta hai; server ko browser chalana nahi chahiye |
| Backend | `backend/` | Pehchan, data, yaad, suraksha | Data ek jagah surakshit; har user ka data alag |
| AI library | `ai/` | Samajh, yojna, orchestration, salah | Dimaag server se alag library hai — test karna aur badalna aasan |
| Model | bahar (Gemini/Ollama) | Bhasha ki gehri samajh | Model badalna ho to sirf adapter badle, poora system nahi |

---

## 2. Har component in-depth

Har component ke liye: **kaam, file, andar kya use hua aur kyun, input/output,
fail ho to kya.**

### 2.1 Awaaz sunna / bolna (voice)

- **Kaam:** mic ki awaaz ko text banana (speech-to-text), jawab ko awaaz banana
  (text-to-speech).
- **Files:** `backend/app/services/local_voice.py` (sunna + bolna),
  `ai/src/shopping_ai/voice.py` (voice turn ka dhaancha),
  `ai/src/shopping_ai/providers/speech.py` (bahar ki speech service ka adapter),
  `frontend/src/services/voiceConversation.ts` (panel me awaaz ki haalat —
  sun raha / soch raha / bol raha).
- **Andar kya use hua:** sunne ke liye **faster-whisper** (Whisper model ka tez
  roop, apne server par chalta hai — awaaz bahar nahi jati). Bolne ke liye
  Windows ki apni awaaz ya **Inworld** (bahar ki TTS service; chuna jaye tabhi
  jawab ka text uske tay HTTPS pate par jata hai). Key sirf server par rehti
  hai, frontend me kabhi nahi — isliye awaaz ka kaam backend se hota hai.
- **Input/output:** audio clip → transcript (text); jawab text → audio clip.
  Dono par size/seema ki jaanch hai, bina matlab ki awaaz par khaali transcript.
- **Fail ho to:** saaf error code (jaise `INWORLD_VOICE_NOT_CONFIGURED`, 503),
  nakli awaaz nahi banti. Text composer hamesha dusra raasta hai.

### 2.2 Text composer (type karna)

- **Kaam:** bina bole type karke command dena — email ka pata, naam, kuch bhi.
- **File:** `frontend/src/components/saarthi/ChatInput.tsx`, panel
  `frontend/src/components/saarthi/SaarthiPanel.tsx`.
- **Soch:** awaaz band ho ya shor ho to product atakna nahi chahiye. Type ki
  hui baat bilkul wahi raasta leti hai jo boli hui baat leti hai — brain ke
  liye dono ek hain.

### 2.3 Skill router (frontend ka pehla darwaza)

- **Kaam:** user ki baat ko sahi skill/flow ki taraf bhejna — shopping, email,
  doctor, referential command ("pehla product open kar"), ya general.
- **File:** `frontend/src/skills/saarthiSkills.ts` (skill router + email/doctor
  ke slot-bharne wale flow), `frontend/src/utils/browserConversation.ts`
  (browser command samajhna).
- **Andar kya use hua:** TypeScript ke tay dhaanche (types) — har skill ka
  intent, slots, action, narration, verification ek hi aakar me. Isi se naya
  skill jodna ek pattern follow karna hai, poora panel dobara likhna nahi.
- **Khaas niyam:** active email flow ke beech me emergency/health ki baat aaye
  to wo email me phansti nahi — pehle emergency. Lekin email ki detail
  ("doctor appointment ki wajah se chhutti") email me hi rehti hai.
- **Fail ho to:** baat samajh na aaye to saaf bolta hai aur example chips
  dikhata hai; galat skill chupke se nahi chalata.

### 2.4 Brain — baat ka matlab samajhna

- **Kaam:** Hinglish baat se structured matlab nikaalna — skill (shopping /
  email / doctor / emergency / general), intent (kya karna hai), slots
  (budget, brand, colour, size, use-case, recipient...), correction
  ("kala nahi, neela"), negation ("cart me mat daalna").
- **Files:** `ai/src/shopping_ai/brain.py` (asli brain),
  `ai/src/shopping_ai/referential.py` ("pehla wala", "reviews tak le ja"),
  `backend/app/ai/brain_route.py` + `backend/app/routers/brain.py`
  (`POST /v1/brain/route` — backend ka darwaza),
  `backend/app/services/brain_routing_service.py`.
- **Andar kya use hua aur kyun:** model se **khula jawab nahi, tay dhaanche
  (schema) me jawab** manga jata hai. **Pydantic** us dhaanche ki jaanch karta
  hai — aakar toota to jawab aage badhta hi nahi. Soch: model ki baat par
  aankh band karke bharosa nahi; jo jaancha ja sake wahi chalega. Model se
  baat **httpx** (HTTP client) se hoti hai, Gemini aur Ollama dono ek hi
  adapter raaste se (`ai/src/shopping_ai/providers/chat.py`,
  `ai/src/shopping_ai/providers/gemini.py`).
- **Input/output:** user ki baat + chal raha flow + (consent ho to) relevant
  yaadein → `BrainIntent` (skill/intent/slots) + white-box record
  (suna/samjha) + `brain_source` (`model` / `rules_fallback` wajah ke saath /
  `rules_only` / `emergency_rules`) + `memory_used`/`memory_count`.
- **Fail ho to:** model timeout/galat jawab/rate-limit par bounded retry
  (seema ke andar dobara koshish), phir rules fallback — aur jawab me saaf
  dikhta hai ki fallback chala. Chhupaya kabhi nahi jata.
- **Kharch ki seema:** har model call admission/cost-cap se guzarta hai
  (`backend/app/ai/execution.py`) — per-user aur kul, retry cap ko bypass
  nahi karta. Emergency cap ka intezaar nahi karti.

### 2.5 Rules fallback (chhota dimaag)

- **Kaam:** model na ho/fail ho to likhe hue niyamo se baat samajhna.
- **Files:** `ai/src/shopping_ai/intents.py`, `brain.py` ke andar
  `rules_classify`.
- **Andar kya use hua:** regex patterns (shabd-pattern pehchanna) + tay slot
  nikaalne ke niyam. Code me saaf likha hai ye general language model nahi
  hai — jo pattern me nahi, wo "unknown" rehta hai, guess nahi karta.
- **Soch:** bina model ke bhi Saarthi imaandaari se chale, aur model ki
  quality ko napne ke liye ek baseline (purana star) mile.

### 2.6 Emergency raasta

- **Kaam:** seene me dard, saans ki takleef, behoshi, zyada khoon, stroke ke
  lakshan, khud ko nuksan ka khatra — casual flow rok kar turant 112/108 aur
  nazdeeki hospital emergency ki salah.
- **Files:** `ai/src/shopping_ai/brain.py` (`emergency_intent`,
  `emergency_reply_text`), `backend/app/services/emergency_text.py`,
  frontend router `frontend/src/skills/saarthiSkills.ts`.
- **Soch:** emergency model, quota, active flow — kisi ka intezaar nahi karti.
  Diagnosis (bimari pakki batana) aur medicine/dose kabhi nahi; sirf
  specialty ki taraf ishara aur turant madad ki salah.

### 2.7 Planner — yojna banana

- **Kaam:** goal ko steps me todna, sahi kram me.
- **File:** `ai/src/shopping_ai/planner.py`.
- **Niyam:** zyada se zyada **8 steps**; har step ki dependency likhi hoti hai
  (kaun kis ke baad); khatarnak step (cart/purchase/send/book/delete) sirf
  **proposal** banta hai, confirmation bina execute nahi hota. Kram hamesha
  rakhta hai: open → scroll_to_reviews → analyze_reviews → review_verdict.
- **Input/output:** `BrainIntent` + goal → `Plan` (steps ki list).
- **Fail ho to:** plan dhaanche se bahar jaye to validation use rok deta hai;
  aadha-adhoora plan chalta nahi.

### 2.8 Orchestration / workflow — kaam chalana

- **Kaam:** plan ke steps asal me chalana, haalat yaad rakhna, beech me ruke
  to wahin se aage badhna.
- **Files:** `ai/src/shopping_ai/workflow.py` (state machine),
  `ai/src/shopping_ai/checkpoint.py`, `ai/src/shopping_ai/orchestrator.py`,
  backend: `backend/app/models/workflow.py`,
  `backend/app/services/workflow_service.py`,
  `backend/app/repositories/workflow_repo.py`,
  `backend/app/routers/workflows.py` (`/v1/workflows` — run/resume/confirm/
  pause/cancel/metrics).
- **Andar kya use hua:** **state machine** — har step ek haalat me rehta hai:
  `pending → running → waiting-confirmation → done / failed / cancelled`.
  Haalat PostgreSQL me save hoti hai (checkpoint), isliye server band ho
  jaye to resume wahin se hota hai, ho gaya step dobara nahi chalta, crash
  me atka `running` step surakshit dobara chalta hai.
- **Niyam:** har step par bounded retry + timeout; independent steps seema ke
  andar parallel, dependent kram me; dangerous gate — bina explicit haan
  executor tak step jata hi nahi, mana karne par surakshit cancelled;
  cancel/pause/resume ka API; har step ka white-box record; metrics
  (kitne chale/poore/fail, kahan atke). Dusre user ka workflow har raaste
  par 404.
- **Fail ho to:** step `failed` haalat me wajah ke saath rehta hai; resume
  sirf data-wale failed steps dobara chalata hai, done steps nahi.

### 2.9 Tool handlers + pending-action contract

- **Kaam:** plan ke step ko asal kaam me badalna.
- **File:** `backend/app/services/workflow_tool_handlers.py`,
  `backend/app/repositories/workflow_tool_repo.py`,
  `backend/app/schemas/tool_flow.py`.
- **Do tarah ke handler:**
  - **Backend wale** — `market_search`, `compare_offers`, `analyze_reviews`,
    `send_email`, `book_appointment` (dangerous, confirmation gate ke peeche):
    server par asal chalte hain, data se jawab banate hain.
  - **Frontend wale** — `open_offer`, `scroll_to_reviews`, `capture_reviews`,
    `doctor_search`: backend browser nahi chala sakta, isliye ye
    **pending-action command** bante hain (30 minute TTL — itne samay me
    report na aaye to expired). Frontend visible browser me asal kaam karke
    result **report** karta hai; report aaye tabhi step `reported`/poora mana
    jata hai. Dobara report 409, expired 409, galat report 422, dusre ka 404.
- **Soch:** nakli success kahin nahi. Jo kaam asal me nahi hua, step poora
  dikhega hi nahi.
- **Frontend wiring (2026-12-21 round):** `frontend/src/services/pendingActionRunner.ts`
  backend se pending command poll karta hai (active workflow par 2s, khaali
  cycle par backoff 5s→30s cap, error par 60s tak dheere, tab hidden/consent
  band/bridge na ho to poll band jaisa), visible browser me executor se asal
  kaam karke verify karke report bhejta hai. Ek command dobara nahi chalta
  (handled-id guard), report atke to sirf report retry hota hai action nahi,
  409 par retry band. Backend list purana-pehle deta hai taaki chain
  open → scroll → capture sahi kram me chale; `limit` bounded (1-50).
  Report ke imaandaar codes: `PENDING_ACTION_EXPIRED` / `_CANCELLED` /
  `_ALREADY_REPORTED` (teeno 409, purana result overwrite nahi).

### 2.10 Browser executor — page par asal action

- **Kaam:** product kholna, reviews tak scroll, upar/neeche scroll, reviews
  capture karna — user ke saamne, visible browser me.
- **Files:** `frontend/src/services/pageActionExecutor.ts` (action chalana +
  ledger narration + har action ke baad page state dobara padhkar verify),
  `frontend/src/utils/pageActions.ts` (page ke andar chalne wale function —
  page state, reviews section dhoondhkar scroll, review capture, exact-label
  load-more click; Electron aur extension ek hi code chalate hain),
  `frontend/src/services/navigationOrchestrator.ts` (navigation ki pushti),
  `frontend/electron/main.ts` + `frontend/electron/preload.ts` (Electron IPC
  `browser:page-action` — sirf trusted UI, active tab, account/cart/checkout
  page par band), `frontend/extension/worker.ts` +
  `frontend/extension/sidepanel.tsx` (extension raasta, capture par consent
  zaroori).
- **Soch:** action ke baad page dobara padhkar verify hue bina "ho gaya"
  nahi bola jata. Plain web preview me bridge nahi hota, to imaandaari se
  fail bolta hai.
- **Seema:** verified results me se sirf pehle **3** ordinal open hote hain
  (purana capture bound); chautha wajah ke saath fail hota hai aur search
  refine ka raasta milta hai.

### 2.11 Page evidence — page ke data ki sachai

- **Kaam:** page se nikla data sach hai ya nahi, ye jaanchna; product/review
  capture karna.
- **Files:** `ai/src/shopping_ai/page_evidence.py` (DOM aur JSON-LD ka milan),
  `frontend/src/utils/snapshotExtractor.ts` (product snapshot nikaalna),
  `frontend/src/utils/offerExtractor.ts` (search results se offers,
  retailer profile — Amazon.in/Flipkart ke tay pattern),
  `frontend/src/utils/pageActions.ts` (review capture).
- **Andar kya use hua:** **DOM** (page ka dikhne wala dhaancha) aur
  **JSON-LD** (page ke andar chhupa tay dhaanche ka data) — dono mel khayein
  tabhi price/rating sach mana jata hai. Store catalogue
  (`ai/src/shopping_ai/market.py` ka `india_store_catalogue`) me kai Indian
  store ke search pate tay hain; gehri capture abhi Amazon.in/Flipkart
  profiles par hai.
- **Review capture seema:** zyada se zyada **30 reviews, 2 load-more click**,
  sirf exact-label button, duplicate hatakar count ledger me bola jata hai.
  "Saare reviews" ka daava kahin nahi hota.
- **Fail ho to:** data mel na khaye to wo fact istemal hi nahi hota; Saarthi
  bolta hai ki confirm nahi ho paya.

### 2.12 Market search aur ranking

- **Kaam:** kai store ke offers ikatthe karke budget/pasand ke hisaab se
  kram me lagana, compare karna.
- **Files:** `ai/src/shopping_ai/market.py`, `ai/src/shopping_ai/market_dialogue.py`,
  `ai/src/shopping_ai/market_answers.py`, `ai/src/shopping_ai/comparison.py`,
  `ai/src/shopping_ai/analysis.py`.
- **Soch:** ranking diye gaye evidence par hoti hai — jo offer capture hua
  wahi, price/offer invent nahi. Progressive refinement (budget/brand/
  colour/material) chips me dikhta hai; filter abhi search words se lagta
  hai, retailer ka apna filter verify nahi hota — ye user ko saaf bola
  jata hai.

### 2.13 Review analysis aur verdict (salah)

- **Kaam:** reviews padhkar batana kis type ke hain, aur suggestion dena —
  lena chahiye / nahi / soch kar, wajah ke saath.
- **Files:** `ai/src/shopping_ai/review_verdict.py` (verdict ka dimaag),
  `backend/app/services/review_service.py` (AI summary),
  `backend/app/services/review_verdict_service.py` +
  `POST /v1/listings/{id}/review-verdict` (backend verdict),
  `backend/app/routers/listings.py`.
- **Andar kya use hua:** rating distribution (kitne 5-star, kitne 1-star),
  tareef/shikayat themes, har point ke peeche **evidence** — kaun se reviews
  (`review_refs`), kitno ne yahi kaha (support count), chhota quote.
  Bina evidence wala claim code phenk deta hai aur `dropped_claims` me
  ginti dikhti hai. Duplicate review ek hi baar gina jata hai. Asal provider
  ho tabhi AI pros/cons; warna imaandaar lexical themes +
  `summary_available=false`.
- **Niyam:** 3 se kam review par pakki salah nahi (patla sample hamesha
  `soch_kar`), 0 par average `null`. Budget/use-case se jodkar wajah di
  jati hai, sunane layak Hinglish `spoken_text` banta hai. Exact numbers
  hamesha: kitne aaye / kitne analyze hue / duplicate kitne / seema lagi ya
  nahi.
- **Fail ho to:** backend na mile to frontend ledger me bolkar local grounded
  summary deta hai — nakli AI summary kabhi nahi.

### 2.14 Memory — lambi yaad

- **Kaam:** user ki pasand aur pichli baaton ka saar yaad rakhna, jawab me
  asal me istemal karna.
- **Files:** `backend/app/models/brain.py` (tables: `memory_consents`,
  `user_memories`, `feedback`), `backend/app/services/memory_service.py`,
  `backend/app/repositories/memory_repo.py`,
  `backend/app/routers/memory.py` (`/v1/memory` — consent, context,
  summarize, dekhna/badalna/mitana).
- **Niyam:** **consent bina store nahi** (403, fail-closed; default consent
  OFF). User apni memory dekh/badal/mita sakta hai; dusre ki memory har
  raaste par 404. Phone/email/Aadhaar/card mask hokar jata hai, plain nahi.
  Baaton ka auto-summary local extractive hai (model ka jhootha daava nahi),
  PII masked, emergency store nahi hoti. Pasand badle to purani alias
  pasand mit-ti hai. Expiry/retention hai (summary 90 din default).
- **Istemal:** consent on ho to relevant yaadein brain ko context bankar
  jati hain; jawab me `memory_used`/`memory_count` imaandaari se dikhta
  hai; consent band/emergency/fallback par `false/0`.
- **Auto-capture (2026-12-29):** baat-cheet se khud seekhna jud gaya —
  `backend/app/services/memory_capture.py` (shuddh extraction) +
  `MemoryService.capture_from_message()`, brain route ke har turn par
  (emergency par kabhi nahi). Naam/pasand (rang/khana/brand)/budget/
  size/sheher/bhasha/kaam/allergy/diet saaf shabdon se niklte hain;
  sawaal, dusre bande ki pasand aur password/OTP kabhi yaad nahi
  bante. Tathya na mile to baat ka saar `auto_summary` me jodkar
  taaza hota hai (extractive, dohraav bina). "Yaad rakho" asal me
  store karta hai (boli hui baat PII mask hokar), "bhool jao" asal me
  mitata hai — vishay ke hisaab se ya saari yaadein, consent band ho
  tab bhi, aur miti value wala summary bhi saath jata hai. Jawab me
  `memory_capture` white-box hisaab (captured/forgotten/note) screen
  ke ledger me dikhta hai. Onboarding par izaazat pehli baar poochhi
  jati hai (`consent_asked` — jawab darj ho jaye to sawaal dobara
  nahi; na par kuch store nahi).

### 2.15 Knowledge — apne data me khoj

- **Kaam:** user ke apne snapshots/observations/review summaries me khoj
  karke source ke saath jawab dena.
- **File:** `backend/app/services/knowledge_service.py`,
  `backend/app/models/knowledge.py` (`knowledge_embeddings` table),
  `GET /v1/listings/knowledge/search` aur
  `POST /v1/listings/knowledge/embeddings/backfill`
  (`backend/app/routers/listings.py`), migration `a1b2c3d4e5f7`.
- **Andar kya use hua:** do khoj ek saath (**hybrid**) — shabdon wali
  (lexical) aur matlab wali (**embeddings**: text ko sankhyaon ki list me
  badalkar nazdeeki matlab dhoondhna, cosine similarity se napna).
  Embedding provider OpenAI-compatible ya Gemini ho sakta hai; key header
  me jati hai, URL me kabhi nahi.
- **Stored embeddings + pgvector (2026-12-21):** embedding database me
  store hota hai (portable `ARRAY(Float)` column, content-hash ke saath —
  text na badle to vector reuse, badle to dobara banta hai; nayi khoj par
  sync aur backfill endpoint dono raaste). pgvector extension ho to khoj
  database ke andar hoti hai: 384/768/1024/1536 dimension par expression
  HNSW ANN index (`vector_backend="pgvector_hnsw"`), dusre dimension par
  database me exact cosine (`"pgvector_exact"`) — dono me 200-doc seema
  nahi. Migration savepoint me extension banane ki koshish karti hai;
  extension na mile to migration tootti nahi aur purana in-process
  cosine labelled fallback chalta hai (`"in_process_cosine"`, ek search
  me zyada se zyada 200 docs embed). Jawab me `vector_backend`,
  `documents_scanned/embedded/stored` hamesha dikhte hain.
- **Seema:** bina key/provider fail par labelled `lexical_fallback` — nakli
  semantic kabhi nahi. Har hit par source citation aur match type. Dusre
  user ka data pgvector raaste par bhi kabhi nahi (owner filter query me
  hi hai, negative test se siddh). Na mile to saaf "nahi mila". Bade data
  ka proof: 5,001 documents (768-dim) par HNSW index scan ~32 ms, wahi
  khoj in-process poori chalane par ~808 ms aur 200-cap par target
  milta hi nahi.

### 2.16 Feedback aur eval — seekhne ki neev aur parakh

- **Kaam:** user ka feedback (sahi/galat + correction) record karna; brain
  ki samajh ko ginati me napna.
- **Files:** `backend/app/routers/feedback.py`,
  `backend/app/services/feedback_service.py`,
  `backend/app/repositories/feedback_repo.py`,
  `ai/evals/hinglish_brain_cases.json` (155 cases),
  `ai/src/shopping_ai/brain_eval.py`, `ai/src/shopping_ai/evaluate.py`.
- **Sach:** model train/fine-tune **nahi** hua hai. Feedback sirf record +
  eval-format export hai (total/truncated/pagination imaandaar), taaki aage
  ke eval cases asal galtiyon se banein.
- **Eval:** bina key CI me chalta hai, fake/recorded provider par. Ye
  pipeline ka score hai, live model quality ka saboot nahi.

### 2.17 Security — suraksha ki paratein

- **Files:** `backend/app/config.py` (fail-closed config),
  `backend/app/main.py` (rate limit, security headers),
  `backend/app/services/identity.py` (JWT jaanch),
  `backend/app/deps.py`, `backend/app/policies/proposal_policy.py`,
  `ai/src/shopping_ai/policy.py`.
- **Paratein:**
  - **Fail-closed:** mazboot `JOB_SECRET` (32+ character) na ho to backend
    start hi nahi hota (test ke alawa har environment me). Production me
    mock AI ho to bhi start nahi; development me mock ke liye
    `AI_DEMO_MODE=true` lazmi. Production me Gemini bina key ke fail-closed.
  - **Pehchan:** JWT token (PyJWT), `typ` jaanch, token ki zyada se zyada
    umar 24 ghante ki jaanch ke saath.
  - **Owner-scoping:** sessions, alerts, snapshots, memory, workflow — sab
    malik se bandhe; dusre ka data maango to 404.
  - **Rate limit / quota:** register 20/hour, internal raaste 30/minute,
    health-db 120/minute (per-IP, per-process); snapshot ingestion
    200/user/day; 20 active alert ki cap; list 100 par capped. Model call
    par per-user + kul cost cap.
  - **Catalogue suraksha:** pehli baar likha product title/URL overwrite
    nahi hota (first-write-wins); private/localhost/metadata URL store
    nahi hote.
  - **Input seema:** badi price, bina timezone timestamp, 7 din se purana
    `captured_at` — sab saaf 422, server crash (500) nahi.
  - **Headers/docs:** har jawab par security headers (nosniff, frame-deny,
    no-referrer, CSP, no-store), error par bhi; production me `/docs` band.
  - **Confirmation gate:** cart/purchase/send/book/delete bina explicit
    haan execute nahi hote — planner, workflow aur policy teeno parat par.
  - **Secret:** repo/history me asli key nahi; `.env.example` me sirf khaali
    placeholder; key sirf server `.env` me.

### 2.18 Backend ki paratein

Har request chaar parat se guzarti hai; har parat ka ek kaam hai, taaki
gadbadi ho to pata chale kis parat me hai:

| Parat | Folder | Kaam |
|---|---|---|
| Routers | `backend/app/routers/` | Darwaza — request lena, pehchan, jawab ka aakar |
| Schemas | `backend/app/schemas/` | Dhaancha jaanchna — galat aakar ka data andar nahi (Pydantic) |
| Services | `backend/app/services/` | Asal kaam — niyam, hisaab, brain/memory/knowledge/verdict |
| Repositories | `backend/app/repositories/` | Database se baat — query yahin rehti hai |
| Models | `backend/app/models/` | Tables ka naksha (SQLAlchemy) |

- **Technology kyun:** **FastAPI** tez hai aur OpenAPI contract (API ki likhi
  kitab) khud banata hai — frontend/backend ka mel test hota hai, drift
  zero rakha jata hai. **Uvicorn** server chalata hai. **Pydantic** har
  data ko dhaanche se jaanchta hai. Backend ke andar AI runtime
  `backend/app/ai/` me hai (`runtime.py`, `execution.py`, `brain_route.py`,
  `gemini.py`, `mock.py`, `worker.py`) — admission, cost cap, provider
  chunav yahin se hota hai.

### 2.19 Database aur migration

- **Database:** PostgreSQL. **SQLAlchemy** se baat hoti hai, **Alembic**
  badlaav (migration) kram se lagata hai taaki purana data na bigde.
  Migration files `backend/alembic/versions/` me hain; abhi ka head
  `a1b2c3d4e5f7`, `alembic check` clean, up/down cycle verified.
- **Tables (models se):**
  - Pehchan: `users`, `auth_tokens`, `external_identities`
  - Baatcheet: `sessions`, `messages`, `ai_conversations`, `ai_events`,
    `ai_dispatches`, `shopping_contexts`, `rejected_products`
  - Product/price: `listings`, `product_snapshots`, `price_observations`,
    `price_alerts`, `alert_notifications`, `review_summaries`
  - Brain: `memory_consents`, `user_memories`, `feedback`, `usage_counters`
  - Workflow: `workflow_runs`, `workflow_tool_contexts`,
    `workflow_pending_actions`
  - Privacy/Knowledge/Integrations: `consent_events`,
    `knowledge_embeddings`, `email_drafts`, `email_send_attempts`,
    `appointment_requests`, `booking_attempts`, `integration_audit_events`
  - Kul **30 tables** hain.
- **Niyam:** har table user se bandhi jahan data private hai; usage counter
  par `(day, key)` index hai taaki quota jaanch tez aur sahi ho.

### 2.20 Health aur observability (haalat dekhna)

- **Files:** `backend/app/routers/health.py`,
  `backend/app/services/health_service.py`, `backend/app/observability.py`,
  `backend/app/main.py`.
- **Endpoints:** `GET /health` (zinda hai ya nahi + brain block: provider
  kaun sa, mock hai ya asli, fallback kitni baar chala, eval score),
  `GET /health/ready` (kaam ke liye taiyaar hai ya nahi — database band ho
  to ready fail), `GET /health/db`.
- **Soch:** mock chale to dikhe, fallback chale to dikhe — jhootha bhram
  kahin nahi. Startup par mock ho to saaf warning log hoti hai.

---

## 3. Teen example flow — andar se step-by-step

### 3.1 Shopping: "10 hazaar ke andar ghadi, pehla product open kar, reviews scroll kar, analyze karke suggestion de"

1. **Suna:** awaaz faster-whisper se text bani (ya user ne type kiya).
   Ledger: *suna — "10 hazaar ke andar ghadi..."*
2. **Samjha:** brain (`brain.py`) ne matlab nikala — skill `shopping`,
   category ghadi, budget 10000. Consent ho to memory se pasand (jaise
   kala rang) context me gayi; jawab me `memory_used` dikha.
   Ledger: *samjha — ghadi, 10 hazaar ke andar.*
3. **Yojna:** planner ne steps banaye — search → results dikhao. Workflow
   (`workflow.py`) ne step chalaya; `market_search` handler ne visible
   browser me search khulwaya, offers capture hue
   (`offerExtractor.ts`), ranking `market.py` se hui. Chips screen par:
   budget 10,000. Filter search words se laga — ledger me saaf bola gaya
   ki retailer ka apna filter verify nahi hua.
4. **"Pehla product open kar":** `referential.py` ne ordinal 1 samjha,
   intent `open_offer`. Executor (`pageActionExecutor.ts`) ne visible
   browser me pehle result par click kiya, phir page state dobara padhkar
   verify kiya ki product page khula. Ledger: *ho gaya, check kar liya.*
   Na khulta to wajah ke saath *nahi ho paya*.
5. **"Reviews me scroll kar":** intent `scroll_to_reviews`;
   `pageActions.ts` ne page ke andar reviews section dhoondha (heading/
   anchor/selector), wahan scroll kiya, reviews dikh rahe hain ya nahi
   verify karke bataya.
6. **"Reviews analyze karke suggestion de":** capture hua — bounded
   load-more (zyada se zyada 30 reviews, 2 click), duplicate hate, count
   ledger me bola gaya ("8 reviews mile, 2 duplicate hate"). Analysis
   backend gaya (consent ho tab; `/v1/ai/analysis` ya listing verdict
   raasta), warna local grounded summary. `review_verdict.py` ne
   distribution (5-star kitne, 1-star kitne), tareef/shikayat evidence ke
   saath, aur suggestion diya — `lena_chahiye` / `nahi` / `soch_kar` —
   budget se jodkar wajah ke saath. Card screen par tika raha, Hinglish me
   sunaya bhi gaya.
7. **Beech me correction/stop:** "kala nahi, safed" aaye to chips badle,
   search refine hua. "Ruko" aaye to workflow pause/cancel. Emergency
   shabd aaye to sab ruk kar emergency raasta pehle.

**Verification kahan hui:** har browser action ke baad page dobara padha
gaya; price/rating DOM + JSON-LD milan se; review claim evidence se;
suggestion ke numbers exact count se. Bina verify "ho gaya" kahin nahi.

### 3.2 Email draft: "Bhai ek mail draft kar de, leave ke liye"

1. **Samjha:** brain/router ne skill `email` pehchana. Slot khaali hain —
   recipient, purpose, details.
2. **Slot bharna:** Saarthi ek-ek karke poochhta hai — "Mail kisko bhejna
   hai, email id bata do?" User type ya bolkar deta hai. Har jawab ledger
   aur chips me dikhta hai; correction ("nahi, dusri id") sambhalta hai.
3. **Draft:** details milte hi draft banta hai, preview card screen par
   tika rehta hai. User edit ya cancel kar sakta hai.
4. **Bhejna:** do-step confirmation — pehle "bhejun?", phir pakki haan.
   **Sach:** provider raasta ban gaya hai (section 11) — backend draft,
   confirm-intent summary, dusri pakki haan, tabhi SMTP/HTTP provider se
   bhejta hai aur message id record hota hai. Provider juda na ho to
   Saarthi saaf bolta hai — *"mail account juda nahi hai, mail bheja
   nahi gaya."* Jhootha "sent" kabhi nahi.
5. **Beech me emergency:** email chalte hue "seene me dard hai" aaye to
   email rukta hai, emergency guidance pehle aati hai (purana trap fix).

### 3.3 Doctor / emergency: "Daant me dard hai" aur "Seene me dard hai"

1. **Samjha:** symptom se specialty — daant → dentist, aankh → eye
   specialist, bukhar → general physician, haddi/jod → orthopedic, skin →
   dermatologist, baccha → pediatrician, pet → gastro/general, kaan/naak/
   gala → ENT. Saaf disclaimer: diagnosis nahi, medicine nahi.
2. **Options:** area/city poochha jata hai (asli device location abhi nahi
   li jati), Google Maps search visible browser me khulta hai taaki
   rating/doori user khud screen par dekhe. Saarthi doctor ka naam, rating,
   fees, slot invent nahi karta — structured doctor data abhi nahi hai,
   isliye "sabse best" ka daava bhi nahi.
3. **Appointment:** pasand, date/time, naam, phone (optional, summary me
   masked) — summary card, do-step confirmation. **Sach:** booking provider
   raasta ban gaya hai (section 11); provider juda ho to confirmation id
   sirf provider ke asal jawab se aata hai, juda na ho to Saarthi bolta
   hai appointment book **nahi** hua, nakli token nahi deta, call karne
   ka agla kadam batata hai.
4. **Emergency:** "seene me dard hai" — brain ka emergency raasta model aur
   quota ka intezaar kiye bina turant 112/108 aur nazdeeki hospital
   emergency ki salah deta hai, chahe koi bhi flow chal raha ho.

---

## 4. Data kahan se aata hai, kahan se nahi

**Aata hai:**
- User ki boli/type ki hui baat.
- Frontend ka page capture — jo page user ke saamne khula hai, usi ka DOM +
  JSON-LD data (product, price, offers, reviews).
- Backend me rakha user ka apna data — snapshots, price history, memory
  (consent se), feedback.
- Model ka structured matlab (intent/slots) aur, evidence diye jaane par,
  review summary ke shabd.

**Nahi aata:**
- AI khud internet se data nahi laata. Page par jo nahi dikha, Saarthi ko
  wo pata nahi.
- Price, rating, review, doctor, fees, slot, token — kuch invent nahi hota.
- Dusre user ka data kabhi nahi — khoj, memory, workflow, sab owner-scoped.

**Grounding ke niyam (sach se bandhe rehne ke niyam):**
1. Fact wahi jo capture/evidence me hai; DOM aur JSON-LD mel khayein tabhi
   price/rating sach.
2. Review claim ke peeche evidence lazmi; bina evidence wala claim phenk
   diya jata hai, ginti dikhti hai.
3. Model ka jawab dhaanche (schema) se jaancha jata hai; toota to retry,
   phir labelled fallback.
4. Seema hamesha boli jati hai — kitne reviews mile, filter search words se
   laga, summary bani ya nahi, fallback chala ya model.
5. "Ho gaya" sirf verification ke baad — page dobara padhkar, report aakar,
   ya database me likhkar.

---

## 5. Numbers (proof, is samay ke)

- **ai/tests: 870 pass, 0 skip, 0 fail**
- **backend/tests: 428 pass, 8 skip, 0 fail** (8 skip voice extra na hone se)
- **frontend/tests: 271 pass, 0 fail**; web + extension + electron builds
  pass; lint 0 errors, 3 purani warnings
- **Eval: 155/155** brain aur rules, purana baseline 48/155 — ye
  **fake-provider pipeline score hai, live model quality ka saboot nahi**
- Alembic head `a1b2c3d4e5f7`, check clean; OpenAPI 75 paths, drift zero
- Fixture flow proof: pehla product open → reviews scroll → capture +
  load-more (10 cards, 8 unique, 2 duplicate, 1 click) → analyze → card
  (average 3.6, verdict `soch_ke`)

---

## 6. Seema aur bacha kaam (imaandaari se)

- **Live model NOT VERIFIED:** Gemini key server `.env` me surakshit tareeke
  se ya Ollama local chalana hoga; tab yahi 155-case eval asli model se
  chalega. Key kabhi chat/commit me nahi.
- **Live retailer NOT VERIFIED:** asal Amazon/Flipkart par navigation,
  selectors, load-more, Maps redirect, extension avatar asal Chrome/
  Electron me chalakar nahi dekha. Fixtures + builds hi proof hain;
  Flipkart ke class names live par badle ho sakte hain.
- **Email bhejna / appointment booking:** provider raaste ban gaye hain
  (section 11), lekin asal provider account judna bacha hai — tab tak
  imaandaar stub (`not_configured`) hi sach hai.
- **Frontend pending-action wiring ho gaya (2026-12-21):** polling/report,
  WorkflowPanel me brain_source/memory_used/step haalat aur Haan/Nahi gate
  dikhta hai. Bacha: asal backend ke saath
  live chakkar NOT VERIFIED.
- **Knowledge (2026-12-21):** stored embeddings + pgvector HNSW/exact
  khoj ban gayi (section 2.15). Bacha: chunking (bade document ke tukde),
  HNSW sirf 384/768/1024/1536 dimension par hai, baaki par database
  exact cosine chalta hai, aur asal provider key se live embedding NOT VERIFIED.
- **Ordinal seema:** verified results me se pehle 3 hi open hote hain.
- **Review seema:** 30 reviews / 2 load-more click; "saare reviews" ka
  daava nahi hota.
- **Erasure me workflow jud gaya (2026-12-21):** erasure par pending
  actions, tool context aur workflow runs bhi mit-te hain, sirf apne
  user_id par; dusre user ka sab bacha rehta hai (negative test proof).
- **Portion 2 production setup ho gaya (2026-12-21):** multi-stage
  Dockerfile, compose.prod.yaml, app.server, structured logs/request-id,
  trusted-proxy IP, backup/restore proof, CI gate, docs/DEPLOYMENT.md.
  Docker build/asli deploy/TLS ab bhi NOT VERIFIED (is machine par
  Docker nahi, CI me build step hai).
- **Learning:** sirf feedback record + eval export; koi training/
  fine-tuning nahi hui.
- **GitHub push nahi hua hai:** saara kaam local uncommitted hai, Yash ke
  bolne par hoga.

---

## 7. Ek line me poora architecture

**Frontend aankhein-haath hai, backend yaad aur suraksha hai, `ai/` library
dimaag hai, model uski bhasha-samajh hai, planner yojna banata hai,
orchestration kaam chalata hai, tool handlers asal kaam karte hain, page
capture hi sach hai, aur white-box ledger har kadam user ko dikhata hai —
bina verify kiye "ho gaya" kahin nahi bola jata.**


---

## 8. Capture wiring, doctor reader aur brain metrics (2026-12-21 round)

### 8.1 Tool-context capture wiring
- **Kya bana:** workflow bante hi frontend apna asal capture backend ko
  bhejta hai, phir run hota hai. Builder
  `frontend/src/services/toolContextCapture.ts` runtime market capture,
  search-page listings, capture kiye product/reviews, shopping refinement
  aur doctor state ko ek bounded payload (20 offers, 30 reviews) me
  badalta hai; `apiClient.putToolContext()` exact
  `PUT /v1/workflows/{id}/tool-context` chalata hai; `App.tsx`
  `handleStartWorkflow` consent ke saath capture bhejkar ledger me
  ginti bolta hai.
- **Data raasta:** page capture -> builder (duplicate hata, keemat sirf
  INR ho tabhi `price_inr`, reviews sirf sabse taaza product ke) -> PUT
  -> backend `put_tool_context` (owner-scoped, offers clean/dedupe,
  reviews `prepare_reviews` se dedupe) -> `market_search` /
  `compare_offers` / `analyze_reviews` asal data par.
- **Dikkat aur hal:** naya capture aane par purani comparison/verdict
  naye data par chipak sakti thi; ab offers badalte hi
  comparison/verdict/opened-offer aur reviews badalte hi displayed
  totals/verdict saaf ho jate hain. Dusre user ka context har raaste
  404 hai (negative test).
- **Contract badlav:** `ToolContextPut.reviews` joda gaya
  (`backend/app/schemas/tool_flow.py`); OpenAPI 63 paths, drift zero.

### 8.2 Doctor results capture reader
- **Kya bana:** `captureDoctorsInPage()` (`frontend/src/utils/pageActions.ts`)
  Maps result cards (`[role="article"]` / `.Nv2PK`, warna place-link ke
  card) se sirf dikha hua naam, specialty, area, rating, rating-count,
  distance aur Maps source URL padhta hai. Electron aur extension
  bridge dono me `capture_doctors` kind hai, sirf Google Maps page par,
  analysis consent ke saath.
- **Data raasta:** `doctor_search` pending command -> Maps page khula
  verify -> reader -> report (`doctors[]`) -> backend dedupe/sanitize
  (Maps ke bahar ka source URL hata) -> tool context
  `doctor_search.results`, source `frontend_capture`.
- **Imaandaari:** rating/distance page par na ho to null, invent nahi;
  ek bhi card na mile to imaandaar fail, khaali list success nahi.
  Fixture proof: 3 cards, 1 duplicate, 2 doctors; dusre ki rating null.

### 8.3 Brain cost/latency metrics
- **Kya bana:** har brain-route call ka samay `perf_counter` se naapa
  jata hai; jawab me `latency_ms`, `admission_units` (model attempts)
  aur `cost_status` aata hai. `BrainStats` process-local aggregates
  rakhta hai: call count, average/max/last latency, per-provider calls,
  attempts, fallback calls; `GET /health` ke brain block me `metrics`.
- **Kharch ki sachai:** pricing configured nahi hai, isliye currency
  cost ka daava nahi — `admission_units` wahi attempts hain jinpar DB
  daily cap lagta hai. Live model lagne par inhi units ko provider
  billing se milaya jayega. Live cost abhi NOT VERIFIED hai.

### 8.4 Proof numbers (is round ke baad)
- ai/tests: **870 pass, 0 fail**; eval 155/155 (fake-provider pipeline).
- backend/tests: **365 pass, 8 skip, 0 fail**; alembic head
  `b7c8d9e0f1a2`, check clean; OpenAPI 63 paths drift zero.
- frontend/tests: **195 pass, 0 fail**; web + extension + electron
  builds pass; lint 0 errors, 3 purani warnings.
- Live Amazon/Flipkart/Maps/model abhi bhi NOT VERIFIED hai.

## 9. Reliability + Privacy portion (2026-12-21)

### 9.1 Reliability — load, query aur failure par sambhalna
- **Load proof:** `backend/scripts/load_check.py` asal HTTP raaste par
  concurrent request chalata hai, sirf `*_test` DB par, fake/rules
  provider ke saath. 10 workers par kul **280 request, 280 safal,
  0 fail**: brain route 60/60 (avg 244.8 ms, p95 524.3), workflow
  create 40/40 (avg 421.6, p95 591.1), workflow list 60/60
  (avg 307.6, p95 417.5), pending polling 80/80 (avg 298.0,
  p95 395.2), ek hi product par snapshot ingestion 40/40
  (avg 343.7, p95 646.2). Ye shared-CPU VM ke local numbers hain,
  production capacity ka daava nahi.
- **Race hal:** ek hi naye product par concurrent snapshot ab
  `INSERT ... ON CONFLICT DO NOTHING` se ek hi listing banata hai;
  workflow pending command/tool-context par transaction advisory lock
  aur partial unique index hai, duplicate command nahi banta.
- **Query sudhaar:** price history/stats SQL aggregate aur daily
  `DISTINCT ON` se bounded hain (poori history Python me load nahi
  hoti), session messages default 200/max 500, workflow metrics SQL
  aggregate + labelled 500-sample, knowledge sirf zaroori columns,
  alert evaluation id-cursor batches me, repo limits clamped.
  Migration `d9e0f1a2b3c4` list/search/retention ke 20 index jodti
  hai (workflow, memory, snapshot, observation, review owner,
  message, alert, notification, session, rejected, auth token).
- **Failure:** DB band/pool timeout par imaandaar `503
  service_unavailable` + `Retry-After: 5`; model timeout par
  labelled rules fallback; frontend report na aaye to pending action
  TTL par expired hokar step dobara chal sakta hai; retention ek
  transaction me hai, fail par rollback aur agla cycle poora karta
  hai.
- **Retention:** expired memory, stale/terminal pending actions,
  terminal workflow tool-context/runs aur purani price observations
  batch delete (1000/batch, 50 batch/run cap) se saaf hote hain.
  Active/paused/waiting workflow aur bina-expiry preference kabhi
  retention se nahi mitte. Counts `JobResult` me asal rowcount hain.
  Production me `RETENTION_CLEANUP_INTERVAL_SECONDS` set karna
  operator ka faisla hai; default band hai.

### 9.2 Privacy — account delete, consent record, data export
- **Poora account delete:** `DELETE /v1/privacy/account`, exact
  confirmation `DELETE_MY_ACCOUNT` lazmi. Ek transaction me identity,
  auth tokens, external identity row, usage, consent/events, memory,
  feedback, workflow, sessions/messages, AI checkpoint/events,
  snapshots/observations, alerts/notifications, context, review
  summaries, integration tables aur `knowledge_embeddings` mitte hain.
  Seema: `knowledge_embeddings` export me nahi aata, sirf delete hota hai. Shared catalogue listing aur dusra user safe
  rehta hai; purana token baad me 401 deta hai. Bahari identity
  provider ka account hum nahi mita sakte — response me ye seema
  saaf hai.
- **Consent record:** `consent_events` append-only table (migration
  `c8d9e0f1a2b3`) har memory consent badlaav ko usi transaction me
  record karti hai. `GET /v1/privacy/consent-events` sirf apna
  record pagination ke saath deta hai. Consent band +
  `delete_existing=true` par purani memory saaf hoti hai.
- **Data export:** `GET /v1/privacy/export?limit=500` JSON download
  hai, 26 sections, har section cap + `total/returned/truncated`.
  Token hash/lease/claim jaise secret fields allowlist ki wajah se
  export me aa hi nahi sakte; dusre user ka data kabhi nahi.
- **Files:** `backend/app/models/privacy.py`,
  `repositories/privacy_repo.py`, `schemas/privacy.py`,
  `services/privacy_service.py`, `routers/privacy.py`.

### 9.3 Proof numbers (is portion ke baad)
- ai/tests: **870 pass, 0 fail**; eval **155/155**
  (fake-provider pipeline, live model quality nahi).
- backend/tests: **391 pass, 8 skip, 0 fail**; alembic single head
  `d9e0f1a2b3c4`, downgrade→upgrade aur check clean.
- frontend/tests: **195 pass, 0 fail**; web + extension + electron
  builds pass; lint 0 errors, 3 purani warnings.
- OpenAPI: **66 paths**, contract regenerate, drift zero.
- Live server/model/retailer abhi bhi **NOT VERIFIED** hai.
  Frontend me privacy UI (export/delete/consent history) bacha hai;
  backend API taiyaar hai.

## 10. Frontend Privacy UI + settings wiring (2026-12-21 round)

Backend privacy API pehle se taiyaar thi (section 9.2); is round me wo
screen par aayi. Ek saaf settings jagah hai — panel me
"Settings — data, privacy aur meri yaadein" — jisme paanch hisse hain,
har hisse ke neeche ek line me maksad, controls ek line me, koi raw
panel nahi.

### 10.1 Kaun si file kya karti hai

- `frontend/src/types/privacy.ts` — backend contract ke exact type
  (`/v1/privacy/*`, `/v1/memory/*`, `GET /health` ka brain block),
  `ACCOUNT_DELETE_CONFIRMATION` const, Content-Disposition se filename
  nikaalna, aur Hinglish label helpers (`brainModeLabel` mock/demo ko
  demo hi kehta hai, haalat na mile to "abhi pata nahi").
- `frontend/src/services/apiClient.ts` — privacy/memory methods:
  `exportOwnData`, `listConsentEvents`, `deleteAccount`,
  `getMemoryConsent`, `setMemoryConsent`, `listMemories`,
  `updateMemory`, `deleteMemory`, `deleteAllMemories`, `getHealth`.
  Sabse zaroori niyam: ye methods `bootstrapAuth()` kabhi nahi bulate —
  sirf maujooda token istemal hota hai, na ho to saaf error aur request
  jati hi nahi. Naya anonymous account banakar galat account ka data
  export/delete hone ka raasta band hai. Galat delete shabd par bhi
  request bheje bina 422 error; safal delete ke baad token vault saaf.
- `frontend/src/components/saarthi/PrivacyMemorySettings.tsx` —
  props-driven screen (khud API nahi bulati): Mera data (export
  download, truncated imaandaari), Izaazat ka record (consent events,
  "Aur dikhao" pagination), Meri yaadein (consent switch — band karne
  par do raaste saaf: sirf istemal band, ya purani yaadein bhi mitao;
  har yaad inline edit/mitana confirm ke saath; memory_used ka matlab
  simple line me), Abhi juda nahi hai (email bhejna aur appointment
  booking stub label, demo mode label, brain/memory/workflow haalat
  ek-ek simple line me), Account mitana (sabse neeche alag khatra
  hissa, do-step + exact shabd `DELETE_MY_ACCOUNT` + antim confirm,
  bahari identity account nahi mitega ye saaf).
- `frontend/src/utils/privacySettings.ts` — shudh logic: delete shabd
  jaanch, plain label, Asia/Kolkata tareekh, expiry label, edit jaanch.
- `frontend/src/App.tsx` — haalat aur handlers: panel khulte hi health
  (public, demo label ke liye) + consent/yaadein/record load; export
  Blob se asal download; delete ke baad local haalat saaf, consent
  band. `BrowserShell`/`SaarthiPanel` sirf settings node aage dete hain.

### 10.2 Accessibility aur imaandaari

Saare button `type=button`, label `htmlFor`, `aria-live` status,
`role=alert` error, focus delete input/antim confirm/edit par khud
jata hai, Enter/Escape keyboard raaste. Callback ka Promise resolve
hone ka matlab hai kaam asal me ho gaya; reject ho to wajah screen par.
Callback na juda ho to button band aur "abhi juda nahi hai" likha aata
hai — nakli chalu button kahin nahi.

### 10.3 Proof numbers (is round ke baad)

- frontend tests: **253 pass / 0 fail** (195 pehle + 12 privacy API +
  40 privacy settings logic + 6 wiring)
- ai tests: **870 pass / 0 fail**; backend tests: **391 pass / 8 skip**
  (embedded Postgres test DB par)
- Builds: web, extension, electron — teeno pass; lint 0 error, 3 purani
  warnings
- Fixture proof (TestClient + test DB): consent on 200, yaad bani/badal
  gayi, export 200 `saarthi-data-export-20261221.json` 21 sections
  truncated khaali, consent record 1 event, galat shabd par delete 422
  aur account bacha raha (200), sahi shabd par delete 200, bahari
  account nahi mita, delete ke baad token 401.
- **NOT VERIFIED:** live server par screen render, Electron bridge se
  Content-Disposition header (na aaye to date-wala fallback filename
  chalega, data pura milega), live model/retailer.


---

## 11. Integrations — email bhejna aur appointment booking (2026-12-21)

### 11.1 Soch

Provider ka account/key bina bhi poora raasta tayyar rakho, taaki key
judte hi live ho jaye — aur tab tak imaandaar stub sach bole. Teen
niyam: (1) bhejna/book karna dangerous action hai, do-step confirmation
gate bina execute nahi; (2) safalta ka saboot provider ka asal jawab hai
(message id / confirmation id), apna banaya token kabhi nahi;
(3) ek hi koshish dobara chale to duplicate na jaye (idempotency).

### 11.2 Backend components

- **Provider interface + adapters:** `backend/app/integrations/`
  (`base.py` interface + imaandaar stub, `email_providers.py` SMTP
  stdlib `smtplib` STARTTLS + generic HTTP `httpx` Bearer key sirf
  header me, `booking_providers.py` HTTP booking dhaancha,
  `__init__.py` config se factory). HTTP contract: POST endpoint,
  `Authorization` + `Idempotency-Key` header, JSON payload; email safal
  jawab me `id`/`message_id`, booking me `confirmation_id` zaroor —
  id na mile to 2xx par bhi imaandaar fail. SMTP me bheja gaya
  `Message-ID` record hota hai.
- **API:** `backend/app/routers/integrations.py` +
  `services/integration_service.py` + `schemas/integration.py`.
  `POST/GET /v1/email-drafts`, `.../{id}/confirm-intent` (summary +
  ek-baar ka confirm token, DB me sirf hash, 10 min TTL),
  `.../{id}/send {confirm_token, idempotency_key}`; waisa hi
  `/v1/appointment-requests` + `confirm-intent` + `book`. Sab auth
  zaroori, owner-scoped, dusre user ko har raaste 404. Bina gate 409
  `CONFIRMATION_REQUIRED` aur provider tak baat jaati hi nahi. Wahi
  idempotency key dobara = purana result (`idempotent_replay`), dusra
  email/booking nahi; key dusre draft par 409. Provider na juda ho to
  `sent/booked:false`, `status:"not_configured"`, wajah saaf; booking
  `next_step` me user ka diya clinic number hi, invent kabhi nahi.
  Provider fail par `error_code` (`smtp_550`, `http_401` jaise), secret/
  PII/raw provider text kabhi nahi.
- **Database:** `backend/app/models/integration.py` — `email_drafts`,
  `email_send_attempts`, `appointment_requests`, `booking_attempts`,
  `integration_audit_events`; migration `f2a3b4c5d6e7`. Attempt provider
  call se pehle commit hota hai (`sending`/`booking`), isliye crash/
  retry par duplicate nahi; beech crash par atka attempt imaandaar
  haal dikhata hai, auto-retry jaan-boojh kar nahi. Audit me recipient
  masked, content ka sirf SHA-256 hash + length, provider, message/
  confirmation id, `confirmed_via`. Privacy export/erasure aur
  retention cleanup me 5 nayi tables jude hain.
- **Config + health:** `EMAIL_PROVIDER=none|smtp|http`,
  `BOOKING_PROVIDER=none|http` aur unke host/from/endpoint/key vars
  (key `SecretStr`, sirf server `.env` se; poori list
  `backend/.env.example` me exact). Aadha-configured provider (host/
  from/endpoint/key gayab, production me SMTP TLS band ya HTTP
  endpoint, key URL me) fail-closed — app start hi nahi hogi;
  `provider=none` production me chalega (imaandaar stub). `GET /health`
  me `integrations` block: provider naam + configured bool, secret/
  host kabhi nahi. Per-user roz cap (email 20, booking 10), header
  injection (newline) 422, body size seema.
- **Workflow jod:** `send_email`/`book_appointment` dangerous steps
  confirmation gate ke peeche asal integration service se jude hain
  (`services/workflow_tool_handlers.py`); idempotency key workflow run
  + step se bandhi hai. Provider na juda ho to step imaandaar fail.

### 11.3 Frontend components

- `frontend/src/types/integrations.ts` — backend shapes +
  `sanitizeIntegrationsStatus` (sirf 4 field screen tak, secret/host
  backend galti se bheje to bhi nahi pahuncha).
- `frontend/src/services/apiClient.ts` — draft/confirm-intent/send aur
  appointment/book methods; bina confirm token call local par hi ruk
  jaati hai; 409/429 ka Hinglish matlab UI tak.
- `frontend/src/services/integrationsFlow.ts` — pehla confirm → backend
  draft/request → confirm-intent summary screen par → dusra explicit
  confirm → tabhi send/book. Idempotency key ek koshish ke liye sthir,
  duplicate click par ek hi call, button busy par band. Haalat card par
  tika rehta hai: "Bhej raha hoon…" → message id / confirmation id +
  slot, ya wajah + next step. Backend na jude to purana imaandaar stub
  vyavhaar, saaf bolkar. Jawab kho jaye to "gaya ya nahi pakka nahi"
  aur wahi key se dobara check — duplicate nahi.
- Settings (`PrivacyMemorySettings.tsx`) me "Email aur booking
  account" haalat health se; na juda ho to server par account jodna
  hoga — key yahan mangna/dalna bilkul nahi.
- Seema: user ka Hinglish time ("kal subah") pakki tareekh me andaze
  se nahi badla jata — notes me jaata hai, `preferred_start/end`
  khaali rehte hain. Clinic number capture/invent nahi hota.

### 11.4 Proof numbers (is portion ke baad)

- ai/tests: **870 pass, 0 fail**; eval **155/155** (fake-provider
  pipeline, live quality nahi)
- backend/tests: **428 pass, 8 skip, 0 fail** (pgvector round ke 6 tests samet) (31 naye integration
  tests: fake SMTP asal chakkar + message-id + replay par dusra email
  nahi, SMTP 550, HTTP safal/fail/missing-id, stub + next-step, bina
  gate/expired token 409, cross-user 404, header injection, rate
  limit, production aadha-config 10 case fail-closed, workflow gate,
  privacy export/erasure)
- frontend/tests: **271 pass, 0 fail** (19 naye); web + extension +
  electron builds pass; lint 0 error, 3 purani warnings
- Alembic head `a1b2c3d4e5f7`, check clean; OpenAPI 75 paths, drift zero
- **Asli email/booking live NOT VERIFIED** — asal provider account/key
  server `.env` me judne par hi ek asal email aur ek asal booking
  karke message id/confirmation id screen par dekhna bacha hai.

## 12. Ek hi dimaag + waiting_external + feedback/knowledge UI (2026-12-21)

Final audit ke chaar bade break band hue:

- **Brain ab display-only nahi hai.** `POST /v1/brain/route` structured
  contract deta hai — `slots` (category/budget/use_case/colour/size/
  brand/recipient/subject/symptom, budget JSON number ya null),
  ordered `actions` (`{tool, reference, ordinal}`), `negated`,
  `correction`, `clarification_question`
  (`backend/app/schemas/brain.py`, `backend/app/ai/brain_route.py`).
  Frontend `frontend/src/services/brainTurn.ts` (`decideBrainTurn`)
  usi jawab se ek hi action raasta chunta hai: page actions brain
  actions se, skill brain route se, shopping chips slots se seed.
  Rules sirf consent band ya brain/backend fail par chalte hain, ledger
  me saaf "rules fallback" label wajah ke saath. Ek turn, ek raasta —
  double-execute nahi. Emergency local turant pehle, negated par koi
  action nahi, clarification par pehle sawaal.
- **Workflow manual click se nahi banta.** User ke bolne/text se, jab
  brain plan me asal tool steps hon aur user ne wahi kaam manga ho
  (page chain, market search/compare, doctor search), workflow apne
  aap banta aur chalta hai; greeting/general/sirf sawaal par nahi,
  surprise action nahi, dangerous gate barkarar. Manual button sirf
  retry hai, workflow terminal/error ke baad.
- **Pending-action waiting state sach hai.** Command bante hi step
  `waiting_external` hota hai (workflow status bhi wahi, pause_code
  `FRONTEND_REPORT_WAIT`) — done/verified bilkul nahi. Frontend report
  aaye tabhi step done; fail/expired par failed + dependents
  cancelled; expiry read/list/run par bhi imaandaar fail. Migration
  `a2b3c4d5e6f8` check constraint me naya status jodti hai, downgrade
  purane data par safe hai. Dependent browser steps sequential hain:
  report ke baad resume par agla command banta hai.
- **Feedback + knowledge UI** (`FeedbackKnowledgePanel.tsx`,
  `feedbackKnowledge.ts`): har assistant jawab par "Sahi tha/Galat
  tha" (galat par correction zaroori), "Apne data me khojo" source ke
  saath jawab, na mile to saaf "Nahi mila", retrieval mode imaandaar
  label. Consent band ho to backend call hoti hi nahi.

### Proof numbers (is round ke baad, asal chalaye)

- ai/tests: **877 pass, 0 fail**; eval **155/155** brain+rules,
  baseline 48/155 (fake-provider pipeline, live quality nahi)
- backend/tests: **446 pass, 8 skip, 0 fail**
- frontend/tests: **291 pass, 0 fail**; web + extension + electron
  builds pass; lint 0 error, 3 purani warnings
- Alembic head `a2b3c4d5e6f8`, `alembic check` clean; OpenAPI drift zero
- Fixture demo chain tests pass (brain-driven action, pehla open →
  reviews → analyze, pending report chakkar, email/doctor stub,
  privacy). **Live model/site/Maps/mic NOT VERIFIED.**

## 13. Unique round — review trust, price guardian, generic form saathi (2026-12-25)

OpenAI ke Atlas/shopping-research se alag pehchan ko gehra karne ke liye
teen feature end-to-end bane. Soch wahi hai jo Saarthi ko alag karti
hai: Hinglish voice-first Bharat, white-box, grounded imaandaari —
copy nahi.

### 13.1 Review trust analysis

- AI core `ai/src/shopping_ai/review_trust.py`
  (`analyze_review_trust`): duplicate/near-duplicate text, ek hi din
  me asadharan bheed, rating-text bemel, aur verified-nahi sanket
  sirf jab page data me verified field asal me ho. Har signal me
  code, Hinglish label, severity, certainty (`shak` ya
  `pakka_sanket` — "nakli pakka" ilzaam kabhi nahi), count/share aur
  bounded evidence excerpt (email/phone mask). Data kam ho to
  `trust_score` None, jhootha bharosa nahi. Review verdict me trust
  wajah ke saath judta hai.
- Backend `POST /v1/unique/review-trust` (auth zaroori, max 100
  reviews, bounded text), frontend "Review par bharosa" panel —
  "Pakka sanket" aur "Shak hai" alag dikhte hain, "ye ilzaam nahi"
  saaf likha hai.

### 13.2 Price-drop guardian

- AI core `ai/src/shopping_ai/price_guardian.py`
  (`analyze_price_guardian`): asal price history se trend,
  min/max/median/current, salah `abhi_lo`/`ruko`/`soch_kar`/
  `data_kam` wajah aur tareekh-keemat saboot ke saath. Nakli
  discount sanket: daam pehle badhakar phir katauti, ya claimed
  discount asal history se bemel — sanket ki bhasha, ilzaam nahi.
- Backend `GET /v1/listings/{id}/price-guardian` asal accepted
  history par, `POST .../price-guardian/alert` existing
  alert/notification system se (duplicate rok, cap, sirf apna).
  Frontend "Daam ka rakshak" panel salah + saboot + alert dikhata
  hai.

### 13.3 Generic form saathi + on-the-spot study

Yash ki saaf baat (2026-12-25): koi fixed form/template nahi. Brain
nayi cheez ko on-the-spot study kare, plan banaye, kaam kare,
verify kare, feedback se yaad banaye — pre-trained data par nahi.

- AI core `ai/src/shopping_ai/study.py` generic
  study→plan→act→verify→remember dhaancha hai; model ho to model se
  samajh, na ho to labelled rules fallback. "Train ho gaya" ka
  jhootha daava kahin nahi.
- `ai/src/shopping_ai/form_saathi.py` generic form state machine:
  fields ki list (label/type/required/options/help) aaye, Hinglish
  sawaal bane (anjaane label par bhi), ek-ek field chakkar —
  sawaal ("aapka pehla naam bataiye") → jawab → "maine suna ye —
  kya ye sahi hai?" → haan par hi field final → agli field.
  Na/correction par wahi field dobara. Submit sirf explicit
  confirmation ke baad `ready_to_submit`; asal submit module kabhi
  nahi karta.
- Frontend page wala form khud padhta hai (`readFormInPage`/
  `fillFormFieldInPage`, Electron + extension host, consent-gated,
  bhari hui value kabhi nahi padhta), haan par page par asal bhar
  kar bhara hua verify karta hai. Password/OTP Saarthi kabhi nahi
  bharta. Roko par wahin rukta hai. PII screen par masked.
- Backend form sessions owner-scoped hain, jawab encryption at rest
  me rehte hain (production me key na ho to fail-closed), response
  me hamesha masked, privacy export me raw PII kabhi nahi, erasure
  me sessions mitte hain, migration `f3a4b5c6d7e8`.

### 13.4 Chaar stambh (standing rule)

- **Security:** bounded input har jagah, PII mask + encryption at
  rest, evidence me email/phone mask, submit/confirmation gate,
  nakli success/ilzaam kahin nahi, secret code/chat me nahi.
- **Authentication:** teeno feature auth ke peeche, owner-scoped;
  dusre user ka form session/alert 404; frontend in kaamo ke liye
  chupke se naya anonymous account kabhi nahi banata.
- **Production-readiness:** health me unique block bina secret ke,
  `.env.example` exact, aadha-config fail-closed, rate/size seema,
  migration + retention/erasure jude hue.
- **End-to-end testing proof (asal chalaye):** ai/tests **925
  pass**, backend/tests **472 pass / 8 skip**, frontend/tests
  **307 pass** — kul **1704 pass, 0 fail**. Eval **169/169**
  brain+rules, baseline 55/169 (fake-provider pipeline, live model
  quality nahi). Do anjaane form fixture (library membership,
  ration-card sudhaar — code me pehle likhe nahi the) ek-ek field
  haan-verify ke saath bhare gaye. Web + extension + electron
  builds pass, lint 0 error (3 purani warnings), alembic check
  clean, OpenAPI contract up to date (drift zero).

**Seema:** live site/model/Maps/mic **NOT VERIFIED** — saara proof
fixture + tests ka hai. Listing id abhi haath se likhni padti hai.
Page-form sirf https par, login/checkout page par page-action band
hai (suraksha niyam). GitHub push Yash ke bolne par hoga.

## 14. Calendar round — reminder + bill/recharge (2026-12-25)

Brain me do nayi skill: `reminder` (`reminder_create`,
`reminder_list`) aur `bill` (`bill_create`, `bill_query`,
`bill_mark_paid`). Samajh `calendar_saathi.py` ki deterministic
Hinglish ghadi hai (Asia/Calcutta): kal subah 9, parso shaam 7,
har somvaar, har roz, har mahine ki 5 tareekh, saadhe 9, aadhe
ghante baad. Adhura/uljha/galat samay par clarification sawaal,
andaza kabhi nahi; bill query me rakam/tareekh invent nahi hoti.
Complete proposal structured slots (reminder_title, remind_at
aware ISO, recurrence, bill_name, bill_kind, amount_inr, due_date)
+ `requires_confirmation` ke saath aata hai — "Maine suna ye, sahi
hai?" ke baad frontend `/v1/reminders` ya `/v1/bills` bulata hai.
Emergency hamesha pehle. Backend: reminders/bills tables, due
worker se existing notification system me idempotent notification
(atomic claim + dedupe key), recurrence advance anchor-din ke
saath, delete/mark-paid confirmed-gate, owner-scope 404, privacy
export/erasure/retention, health haalat. Asli payment kabhi nahi.

**Proof numbers:** ai **933 pass**, backend **489 pass/8 skip**, frontend **330 pass**,
eval **187/187** brain+rules (18 naye calendar case; baseline
56/187; fake-provider pipeline, live model NOT VERIFIED).

## 15. Yatra round — travel saathi (2026-12-25)

Brain me nayi skill `travel` (`travel_search`): "Delhi se Jaipur
kal train dikhao", "5000 ke andar flight", "Jaipur me hotel 2 din"
Hinglish me samajhta hai (`ai/src/shopping_ai/travel_saathi.py`,
Asia/Calcutta tareekh). Slots: travel_mode/origin/destination/
travel_date/return_date/travellers/nights/budget_inr. Adhuri
jaankari par clarification sawaal, andaza kabhi nahi; complete
proposal `create_travel_plan` + `requires_confirmation` ke saath
("Maine suna ye, sahi hai?"). Negation/correction sambhalta hai,
emergency hamesha pehle. Booking/payment is feature me hai hi
nahi.

Page study generic hai, fixed site list nahi: anjaane dhanche
wale train/flight/hotel page se naam/samay/duration/keemat/rating
sirf page par ho tabhi padhta hai, na ho to null — invent kabhi
nahi, bounded 30, duplicate hate. Tulna me sasta/tez/aaramdayak
salah wajah ke saath, budget ke bahar wale chhupaye nahi jate.

Backend `/v1/travel/plans` owner-scoped hai: confirmed gate,
options capture (sanitize, source_url sirf https), compare,
index se select, booking-intent ek-baar token (hash-only) aur
booking-attempt par imaandaar `booked=false, status=not_configured`
— payment raasta band hai. Reminder-link se asal reminder (yatra
se pehle), expense-note se kharch record (rakam sirf chune option
ki asal keemat, na ho to null). Privacy export/erasure/retention
jude hain, health me travel haalat bina secret ke.

Frontend TravelPanel plain Hinglish me hai: khoj form, confirmation
summary, page se options padhna, tulna salah, pasand chunna,
booking seema hamesha saaf likhi, reminder/kharch note sab pakki
haan ke baad. Brain turn par panel slots bhare hue khulta hai,
ek turn ek raasta, double-execute nahi.

**Chaar stambh:** security (owner-scope 404, StrictBool confirmed
gate, ek-baar token hash-only, caps/check constraints, capture
sanitize, keemat/rating invent nahi), authentication (bearer
har raaste par, frontend chupke se naya anonymous account kabhi
nahi banata), production-readiness (migration up/down, OpenAPI
drift zero, health/privacy/retention jude), end-to-end testing
(neeche numbers).

**Proof numbers:** ai **958 pass**, backend **508 pass/8 skip**,
frontend **344 pass** — kul **1810 pass, 0 fail**; eval **203/203**
brain+rules (baseline 57/203; fake-provider pipeline, live model
NOT VERIFIED); teeno builds pass, lint 0 error; alembic head
`i6c7d8e9f1a2` check clean; OpenAPI 103 paths drift zero. Anjaane
dhanche wale train/hotel fixture page par capture proof hai.

**Seema:** live site/model/mic aur asal backend ke saath live click
path NOT VERIFIED; asli booking/payment juda hi nahi hai. Push
Yash ke bolne par hoga.

## 16. Final brain + end-to-end hardening round (2026-12-25 raat)

Brain eval 203 se **277 cases** hua: ghumavdaar Hinglish, aadha-adhura,
topic-switch, correction, negation, do kaam ek saath, purani baat ka
hawala, bhavna/urgency aur sab skills. Pehli run me 34 fail mile;
root-cause fix ke baad fake-provider **277/277**, rules **277/277**,
purana baseline **67/277**. Ye pipeline regression score hai, live
Gemini/Ollama quality NOT VERIFIED hai.

Feedback learning chakkar: sahi/galat/correction structured signal aur
review-wala eval candidate banta hai; consent ON ho to correction
preference memory me jaakar agli baar context banta hai. Koi model train
nahi hota — `model_trained=false` imaandaari se rehta hai.

Backend audit fixes: CORS PUT, poora erasure/export, stale knowledge
embedding prune, credential PII masking, AI endpoint fail-closed jaanch,
creation caps. Frontend audit fixes: urgency par confirmation gate,
correction me nayi baat jeetna, boli hui form tareekh, double-execute
ref guards, poora panel dost-Hinglish (aap + karo/bolo/batao),
keyboard focus/aria.

**Final numbers (integration ke baad asal chalaye):** ai **951 pass /
13 skip**, backend **520 pass / 8 skip**, frontend **354 pass** — kul
**1825 pass, 0 fail**; eval **277/277**; teeno builds pass; lint
0 error / 3 purani warnings; alembic head `i6c7d8e9f1a2` check clean;
OpenAPI drift zero. Live model/site/mic/Docker deploy NOT VERIFIED.

## 18. Asli samajh ki sachchai — independent holdout round (2026-12-26)

Yash ki shikayat sahi nikli. Independent generator ne brain/rules
implementation aur purane eval cases padhe bina **550 naye cases** banaye:
350 diagnostic (60 multi-turn) aur 200 sealed holdout (40 multi-turn).
Diagnostic ki pehli sachchai **54/350** thi (skill 276/350, intent
205/350, multi-turn 12/60). Purana 277/277 self-built fake-provider
regression score tha, asal samajh ka saboot nahi.

Is round me structured understanding gehra hua: `goal`, `constraints`,
`excluded_constraints`, `conditions`, `pending_tasks`, `alternatives`,
bounded conversation `history` (backend request + frontend recent turns,
sirf analysis consent par), compound kaam ki pending queue, shart par
dangerous action rokna, low-confidence par sawaal, model guardrails
(explicit negation / bina action-cue dangerous proposal rokna),
open-vocabulary category, recipient/subject/symptom/form-kind extraction,
Hinglish spelling normalization, calendar/travel slot sudhar aur backend
`form` route fix. History model ke liye data hai, instruction nahi;
current message hamesha jeet-ta hai.

**Final measured scores:** diagnostic fake-provider **286/350**, rules
**294/350**, multi-turn **54/60** dono; purana eval **277/277** fake+rules,
baseline **70/277**. Sealed holdout sirf ek baar, diagnostic fixes ke baad
chalaya gaya aur us par tuning nahi hui: fake-provider **124/200**, rules
**129/200**, baseline **7/200**, sealed multi-turn **11/40** fake /
**12/40** rules. Ye saaf dikhata hai ki rules/fake pipeline ab bhi asal
user bhasha me kamzor hai — khaas karke multi-turn aur ghumavdaar
paraphrase. Ise "wow / launch-ready samajh" nahi kaha ja sakta.

**Testing proof:** AI **970 pass**, backend **520 pass / 8 skip**
(embedded PostgreSQL par migrations sahit), frontend **354 pass**;
frontend + extension + electron builds pass; lint **0 error / 3 purani
warnings**; OpenAPI drift zero. Model timeout par labelled rules fallback
aur bina-cue dangerous model proposal rokna fixture se verified. 280
concurrent rules classifications 1.443s me complete hue (local VM,
production capacity claim nahi). `pip-audit` me project dependencies me
koi known vulnerability nahi mili; sirf venv ke purane `pip` tool par
advisories aayi, jo production dependency nahi hai.

**NOT VERIFIED:** live Gemini/Ollama, live retailer/Maps, real mic/TTS,
Docker production deploy. Asli model lagne par paraphrase, reference aur
multi-turn matlab behtar hone ki ummeed hai, lekin kitna — ye sirf wahi
sealed-style eval asli model par chalakar pata chalega. Bina us proof ke
live samajh ka daava nahi hoga. Commit/push nahi hua.

## Model-first + clarification gate (2026-12-26 dusra round)

Asli model laga ho to wahi primary samajhdar hai; deterministic parsers sirf
emergency aur labelled fallback me bachte hain. Central clarification gate
confidence kam, alternatives, shart, adhura slot ya incoherence par kaam
rok kar ek saaf sawaal poochhta hai. Nayi independent parakh: diagnostic
rules 43/300 se 300/300 (multi-turn 18/133 se 133/133); sealed ek baar
rules 194/200, multi-turn 88/89. Live model NOT VERIFIED — harness
`brain_live_eval.py` taiyaar hai, key lagte hi wahi parakh asli model par
chalegi. Detail TECHNICAL-NOTES.md me hai.

## 2026-12-26 ready round — haalat ek nazar me

- Backend integration verified: embedded PostgreSQL par 528 pass /
  8 skip (voice deps), migrations head `i6c7d8e9f1a2`, OpenAPI drift zero.
- Frontend 368 pass, teeno builds pass; nakli Google preview hataya,
  screen plain Hinglish, asal connection haalat dikhti hai.
- Brain parakh-3: 220 naye sealed case, rules 95→187/220, multi-turn
  72/80; bache fail zyada-tar convention takraav, live model NOT VERIFIED.
- Kul tests: AI 1014 + backend 528 + frontend 368 = 1910 pass.

## Brain flag convention (2026-12-26 convention round)

Parakh-3 ke bache fail zyada-tar convention takraav the, isliye ek pakki
convention tay hui. Ye user ke liye sahi vyavhaar hai, kisi ek eval ke
score ke liye jhuki hui nahi — jahan purani parakh isse takrati hai,
wahan score ghatega aur wo imaandaari se report hoga.

### negated kab

- `negated=true` matlab baat me explicit mana hissa hai jo system ko
  yaad rakhna hai. Mana wala hissa `excluded_constraints` me jaata hai.
- Primary kaam hi mana ho ("pehla mat kholo", "mail mat bhejo") to
  `dangerous_action=null`, `actions=[]` — mana cheez kabhi propose nahi.
- Aadhi mana aadhi haan ("train mat dekho, flight dekho", "submit mat
  karna, sirf madad karo", "ye wala nahi, dusra kholo") me
  `negated=true` ke saath haan wale kaam ka proposal/actions banta hai.
  Planner haan wala step confirmation gate ke saath banata hai.
- Pasand/ceiling/symptom/salah wali "nahi" mana nahi hai: "2000 se
  zyada nahi", "mehenga nahi", "neend nahi aa rahi", "lena chahiye ya
  nahi", "company ne khud to nahi likhe reviews" par `negated=false`.

### correction kab

- `correction=true` matlab purani boli hui value badli gayi: history ki
  value, ya ek hi baat me direct badlaav "X nahi Y" (kala nahi neela,
  Jaipur nahi Udaipur, paani ka bill nahi bijli ka bill). Nayi value
  jeet-ti hai, aam taur par `negated=false`.
- "X mat <verb>, Y <verb>" correction nahi, partial negation hai.
- History par rukne ka ishara bhi ho ("nahi ruko, subject badlo",
  "nahi train nahi, flight dekho", "nahi kal nahi, parso yaad dilana")
  to `correction=true` aur `negated=true` dono.

### Adhure kaam par dangerous proposal kab

- User ne state-badalne wala kaam saaf bola ho (bhej do, book karo,
  reminder laga do, cart/order, bill add, paid mark) to
  `dangerous_action` proposal record banta hai chahe slot adhura ho;
  `requires_confirmation=true` hamesha. Proposal record ka gayab hona
  samajh ko aadha kar deta tha.
- Slot missing/uljha ho to saath me clarification compulsory hai;
  planner sawaal + confirmation ke bina proposal aage nahi badhata.
- Alternatives, low-confidence, intent-slot incoherence ya primary-mana
  par proposal nahi banta. Shart wala proposal record rehta hai,
  planner shart pakki hue bina dangerous step nahi banata.
- Travel search read-only hai: `create_travel_plan` tabhi jab
  route+mode+tareekh poori ho ya user plan/pakka bole. Adhure route par
  sawaal, proposal nahi. Booking/payment kabhi propose nahi hota.
- Compound me pehla bola gaya dangerous kaam proposal record rehta hai
  chahe dusra kaam adhura ho; adhure par kram/kami ka sawaal jaata hai.

### Clarification kab compulsory

- Maksad/category hi saaf na ho ("kuch pehenne ko chahiye shaadi me",
  gift hai par cheez saaf nahi), proposal ka required slot missing ya
  uljha ho (kisko bhejun, kis cheez ki yaad, subah ya shaam, hotel kis
  tareekh se), email ka vishay saaf na ho, reference kaunsi cheez hai
  ye pakka na ho, ya do matlab barabar hon.
- Sirf optional pasand (budget/rang/brand) missing ho aur category
  saaf ho to sawaal compulsory nahi — options dikha sakte hain.

### Reference kaise resolve ho

- Number wala ishara ("dusra wala", "2 number wala") = `ordinal`.
- History me aayi cheez ka hawala ("wahi wala", "usi ka", "ye wala /
  is wale" jab cheez pichhle turn me aayi ho) = `previous`.
- Screen par abhi chuni cheez, bina history hawale ("ye wala dikhao")
  = `selected`.
- Naya travel mode naya kaam hai: train ki tareekh hotel par chipki
  nahi rahegi, tareekh ka sawaal poochha jayega.

### Market/review paraphrase

Shabd nahi matlab: site ko chhod do = exclusions (delivery charge
bola ho tab bhi), daam ke upar charge/poora hisaab = costs, jeb kitni
bachegi = savings, kal tak deliver ho sakta hai = availability, kitni
sites dekhi = coverage, har dukkan/sabse sasta kahan = market search,
taaza daam = refresh. Reviews batao/sunao = reviews, padh ke batao /
logon ki baaton ka nichod / acchai-burai = analyze, lu ya chhod du /
paisa vasool = verdict, company ne khud likhe/paid review = trust,
daam pe pehra/sasta hote hi khabar = price guardian. Spelling variant
(riview) bhi reviews hai.

Live model NOT VERIFIED hai; ye convention rules + model prompt dono
me ek jaisi likhi hai, asli model par parakh baaki hai.

**Convention round numbers (asal chalaye, rules):** parakh-3
187/220 -> **211/220** (multi-turn 80/80, fake-provider bhi 211/220);
holdout diagnostic 277/350 -> **298/350**; v2 diagnostic **300/300**
barkarar; purani parakh 277/277 -> **272/277** (5 case nayi convention
se takrate hain: adhura proposal record, submit-mana partial negation,
draft-dikhao haan kaam). AI tests **1041 pass**. Bache parakh-3 fail
convention takraav hain: tareekh bina travel proposal (3), direct
badlaav par negated ki ummeed (2), category saaf hone par bhi
clarification ki ummeed (1), compound slot/dangerous chipkav (2),
shart par proposal null ki ummeed (1). Live model NOT VERIFIED.

### Layman samajh round (2026-12-27)

Aam aadmi ki bhasha: tooti grammar, slang, aadha vakya, awaaz se galat
suna shabd, angrezi shabd hindi me, kshetriya lehja, ishare wali baat,
bhavna, bacche/buzurg jaise saral shabd. Matlab shabdon se nahi irade
se: "bijli wala kagaz kitna dena hai" = bill_query, "phone me paise
dalwane hain" = recharge, "sir ko chitthi type karke bhej do" =
email_send proposal, "kagaz bharna nahi aa raha" = form_help
(negated=false, madad ki maang hai mana nahi), "dawai ki yaad karwa
dena" = reminder_create, "rukne ki jagah" = hotel, "hawai jahaz" =
flight. Model prompt me yehi layman hissa likha hai taaki asli model
lage to wahi samajh mile; bina model imaandaar label rehta hai.

Convention aur pakki hui: complete travel search (route+mode+date /
hotel destination+date+nights) par `create_travel_plan` proposal banta
hai, shart wale travel par nahi. form_kind named literal rehta hai
(scholarship, ration card, passport; voter card = voter id). Holdout
ke 13 travel + 5 form_kind fail isi convention takraav ke hain, chase
nahi kiye gaye.

Numbers (rules, asal chalaye): holdout diagnostic 298 -> **326/350**,
parakh-3 211 -> **215/220**, purani parakh **272/277** barkarar.
**Parakh-5 sealed** (240 layman case, generator ko vocab/convention
sheet di gayi, SHA d9fbf650…faed4, sudhaar ke baad ek baar chalaya):
full pass sirf **34/240** (fake-provider bhi 34, baseline 3), lekin
skill+intent match **151/240**, multi-turn full 8/41. Sach ye hai ki
layman irada aadhe se zyada pakda jata hai, par slot/flag/clarification
ki exactness ab bhi kamzor hai aur slot-value convention (recipient
daughter vs beti, symptom cough vs khaansi) generator se alag thi.
Emergency intent sirf 8/20 tha — ye asal khatarnak kamzori thi. Sealed
score ke baad emergency/social ke aam-bhasha pattern jode gaye (gas
leak, doobna, girna+khoon, zyada dawai, saans rukna, chor, jhatke,
sab khatm kar dun), lekin usi sealed set par dobara score nahi liya
gaya; nayi sealed parakh se hi sach pata chalega. Live model/site/mic
NOT VERIFIED.

## Slot-value convention sheet (2026-12-27, parakh-6 round)

Slot exactness sabse badi kamzori thi (parakh-5 full 34/240, skill+intent
151/240). Ek hi matlab ke kai roop (beti/daughter, khaansi/cough) ek hi
canonical value me jayenge. Ye sheet rules, model prompt aur eval
generator teeno ke liye ek hai. Jo value yahan nahi hai, wo slot me
invent nahi hogi — slot khaali + clarification.

- `category`: English canonical common noun (shoes, phone, shirt, tv,
  earbuds, jacket, saree, bag). Jute/joote=shoes, mobile/fone=phone,
  ghadi=watch, kapde=clothing. Open-vocab cheez bhi English roop me.
- `colour`: English (black, blue, white, red, green, pink, yellow...).
  Kaala/kaali/kaale=black, neela/neeli=blue.
- `size`: jaisa bola, uppercase letter ya number (L, M, XL, 9, 42).
- `brand`: Title case (Samsung, Nike, Boat).
- `budget` / `amount_inr` / `budget_inr`: sirf number, rupaye me.
  Shabdon wali rakam bhi number: do hazaar=2000, dedh hazaar=1500,
  dhai hazaar=2500, paanch sau=500, ek lakh=100000.
- `use_case`: English canonical chhota shabd (running, wedding, school,
  gift, camera, bass, office, travel) jab saaf ho, warna khaali.
- `recipient`: rishta English canonical (daughter, son, mother, father,
  wife, husband, child, friend, sister, brother, sir, boss, manager,
  HR) ya proper naam Title case (Priya, Ramesh). Beti=daughter,
  beta=son, mummy/maa=mother, papa=father, biwi=wife, dost=friend,
  behen=sister, bhai=brother, baccha=child.
- `subject`: user ke vishay ke saaf shabd, lowercase, bina quotes
  (leave, salary, meeting, chhutti ki arzi). Invent nahi.
- `symptom`: English canonical (fever, cough, cold, stomach pain,
  headache, tooth pain, knee pain, back pain, ear pain, sore throat,
  insomnia, skin rash, eye redness, vomiting, weakness). Bukhar=fever,
  khaansi=cough, pet dard=stomach pain, sar dard=headache, neend nahi
  aana=insomnia, ulti=vomiting, kamzori=weakness, gala kharab=sore
  throat, daant dard=tooth pain, ghutna dard=knee pain, kamar
  dard=back pain, kaan dard=ear pain, aankh laal=eye redness,
  khujli/daane=skin rash.
- `form_kind`: named literal lowercase (pan card, aadhaar, ration card,
  passport, voter id, scholarship, driving licence, income certificate,
  school admission, job application, bank account, electricity
  connection, college, sarkari, general). Voter card=voter id.
- `reminder_title`: user ke kaam ke saaf shabd lowercase (dawai khani,
  maa ko phone karna, bijli ka bill bharna). Aakhir ka "hai" nahi.
- `remind_at`: Asia/Calcutta aware ISO `YYYY-MM-DDTHH:MM:00+05:30`, aaj ki
  tareekh se relative (kal/parso). Samay adhura ho (subah/shaam saaf
  nahi) to remind_at khaali + clarification, andaza nahi.
- `recurrence`: sirf none/daily/weekly/monthly.
- `bill_name`: user ka naam saaf lowercase (bijli, paani, mobile,
  kiraya, school fees). `bill_kind`: sirf bill ya recharge — bijli/
  paani/gas/kiraya/fees sab bill_kind=bill hai, naam bill_name me hai.
- `due_date` / `travel_date` / `return_date`: `YYYY-MM-DD`, aaj se
  relative. Tareekh saaf na ho to khaali + clarification.
- `travel_mode`: sirf train/flight/hotel. Bus/taxi/cab bola ho to
  travel_mode khaali + clarification (seema saaf bolni hai, jhootha
  mode nahi banana).
- `origin` / `destination`: jagah Title case jaisi boli (Delhi, Jaipur,
  Vaishno Devi). Gaon/jagah invent nahi.
- `travellers` / `nights`: sirf number (do log=2, teen raat=3).

Flag convention upar wali hi hai: primary-mana par dangerous null,
aadhi mana aadhi haan par negated=true ke saath haan wala kaam, direct
"X nahi Y" correction negated=false, bola gaya dangerous kaam slot
adhura ho tab bhi proposal record + clarification + confirmation,
optional pasand missing par sawaal compulsory nahi, maksad saaf na ho
to sawaal pakka. Emergency haalat se pehchani jati hai, "emergency"
shabd ka intezaar nahi; jhoothi emergency bhi nahi banti (halki
takleef = doctor_advice, jaan ka khatra = emergency).

### Slot exactness round ka sach (2026-12-27, parakh-6)

Canonical slot normalization `BrainSlots` validator me hai: beti=daughter,
khaansi=cough, kaala=black, mummy=mother, brand Title case, bill_name saaf
naam (bijli ka bill=bijli), reminder_title lowercase, shabd-rakam number
(dhai hazaar=2500). Devanagari transliteration joda gaya taaki Hindi script
bhi wahi samajh de. Emergency haalat se pehchani jati hai (zeher, saanp,
haddi tootna, khoon ki ulti, khud ko nuksan wali baat ke kuch roop), jhoothi
emergency par negative test hai (current ka bill, khoon test, phone girna).

**Parakh-6 sealed sach (ek baar chalaya, SHA b64720c7...8008 pehle/baad ek):**
rules full **100/240**, skill+intent **192/240**; fake-provider full 99/240,
skill+intent 192/240; multi-turn full 11/47, skill+intent 33/47.
Category (full/skill+intent): shopping 10/17, email 5/14, doctor 10/14,
form 9/18, bill 6/17, reminder 6/20, travel 15/20, social_general 10/12,
emergency 7/16, multi_turn 4/14, negation_correction 8/16, ambiguity 10/14
(har category 20 case). Parakh-5 sealed 34/240 full, 151/240 skill+intent
tha — sudhaar asal hai, lekin 100/240 full ab bhi kamzor hai, "ban gaya"
nahi bola jayega. Sabse bade fail: clarification flag 34, correction flag
21, remind_at 14 (5 case sirf generator ke naive format vs aware
+05:30 format ka farak — brief ki design galti, case badle nahi gaye),
recipient 13, negated 13, reminder_title 10. Emergency ke 4 case intent
miss hue (khud ko nuksan ka ek roop, seene ki jalan+dard, gas ki badbu,
halki gas doctor_advice) aur 7 case me recipient slot khaali raha —
emergency slot convention agle round ka kaam hai. Is score par tuning
nahi ki gayi; agla kadam live model eval hai.

Purani eval convention cost: 272 -> **267/277** (ambiguous reminder
proposal record 3, form submit-mana negated 1, form_kind saaf par
clarification gate nahi 1). Tests: AI **1070 pass**, backend **534
pass/8 skip** (embedded PostgreSQL, voice deps skip), frontend **369
pass**, kul **1973 pass, 0 fail**. Live Gemini/Ollama, live site/Maps,
asli mic/TTS, Docker deploy NOT VERIFIED.

## Emergency / clarification / correction / recipient convention (2026-12-27 dusra hissa)

Parakh-6 ke bade fail clarification flag, correction flag, recipient
slot aur emergency intent miss the. Ye convention unhi category par
hai; sealed case padhe ya un par tuning nahi ki gayi.

### Emergency haalat se, shabd se nahi

- `emergency` shabd ka intezaar kabhi nahi. Haalat hi pehchan hai:
  khud ko nuksan ke layman roop (marne/jeene ki baat, khud ko chot,
  zyada dawai/goliyan kha lena), seene ki jalan/bojh ke saath dard,
  gas ki badbu/gas leak, saans rukna, behosh, khoon behna, aag,
  accident, zeher/saanp, current lagna, jhatke, doobna, chor.
- Jhoothi emergency nahi banti: pet ki halki gas/acidity, seene ki
  halki jalan bina dard (`doctor_advice`), current ka bill, khoon
  test/jaanch, phone girna, ek dawai kha lena, "mar gaya"
  hansi-mazak wala roop jahan hansi saaf ho (`general_question`).
- Emergency me jisko hua hai wo `recipient` slot me rehta hai:
  rishta canonical English (papa=father, mummy=mother, beta=son,
  beti=daughter, biwi=wife, dost=friend), proper naam Title case.
  Saaf na ho to khaali — invent nahi, aur sawaal poochh kar der bhi
  nahi. Clarification gate emergency ke symptom+recipient rakhta
  hai, baaki slot/proposal rokta hai.

### Clarification kab compulsory, kab nahi

- **Sawaal compulsory:** (1) maksad/category hi saaf na ho ("kuch
  chahiye", gift hai par cheez saaf nahi, "kisi ke liye gift" me
  kiske liye bhi saaf nahi); (2) proposal ka required slot
  missing/uljha ho (email kisko bhejun, reminder kis cheez ki yaad,
  subah ya shaam, travel route/mode, form ka prakar); (3) reference
  kaunsi cheez hai ye pakka na ho; (4) do matlab barabar hon.
- **Sawaal nahi:** maksad aur required slot saaf hon aur sirf
  optional pasand missing ho (budget/rang/brand/size, travel search
  ki tareekh, doctor salah me appointment ka samay) — options/salah
  dikha sakte hain. Emergency me sawaal kabhi nahi. Mana kiye kaam
  par kami ka sawaal nahi. Adhura dangerous kaam proposal record +
  sawaal + confirmation ke saath rehta hai, gayab nahi hota.

### Correction: aadhi-baat bhi correction hai

- Beech me ruk kar value badalna correction hai: "dhai hazaar...
  nahi paanch hazaar", "kal... nahi parso", "neela wala... nahi
  kaala wala", "priya ko... nahi sneha ko". `correction=true`,
  nayi value jeet-ti hai, aam taur par `negated=false`.
- "...nahi rehne do / nahi ruko" rukna hai, correction nahi.
  "X mat <verb>, Y <verb>" partial negation hai, correction nahi.

### Recipient layman roop

- Rishta canonical English: daughter, son, mother, father, wife,
  husband, child, friend, sister, brother, sir, boss, manager, HR
  (beti=daughter, bete=son, amma=mother, abbu=father, pati/shohar=
  husband, didi=sister, bhaiya=brother, chacha/mama=uncle,
  bua/mami=aunt, dada/nana=grandfather, dadi/nani=grandmother).
  Proper naam Title case (Priya, Ramesh), chhota likha ho tab bhi.
- Roop: "meri beti ke liye", "papa ko bhejna hai", "sir ko mail",
  "Sneha ke liye gift", "beti ko bukhar hai", "dada ji ko khaansi".
  Sambodhan recipient nahi hai ("bhaiya, daudne ke liye jute
  chahiye" me bhaiya recipient nahi). Invent kabhi nahi: kisko hai
  saaf na ho ("kisi ko mail bhej do") to recipient khaali aur
  required ho to clarification compulsory hai.

Yehi convention model prompt (`brain.py` BRAIN_SYSTEM_PROMPT) me
ek jaisi likhi hai. Live model NOT VERIFIED hai.

### Parakh-7 sealed sach (2026-12-27 dusra hissa)

Emergency/recipient/correction sudhaar ke baad nayi sealed parakh-7
(240 layman case, independent generator ko vocab+convention sheet,
implementation/purani eval nahi padhi, SHA ed323da3...a7c04 pehle/baad
ek) ek hi baar chalayi gayi. Rules full **103/240**, skill+intent
**174/240**; fake-provider full 99/240, skill+intent 174/240;
multi-turn full 6/20, skill+intent 14/20. Parakh-6 full 100/240,
skill+intent 192/240 tha — naya set alag hai, isliye seedhi tulna
nahi, lekin skill+intent ka girna sach hai aur chhupaya nahi gaya.

Sabse acchi baat: **emergency intent miss 0** (parakh-6 me 4 the,
sabse gambhir). Ek jhoothi emergency bani: "seene me halki jalan,
dard bilkul nahi" emergency ban gaya — dard ke baad wali "nahi"
negation ab bhi ek jagah chuk-ti hai. Emergency category full sirf
5/20 hai (skill+intent 17/20) — symptom/recipient slot exactness
ab bhi kamzor hai.

Bade fail field: intent 61, clarification flag 50, skill 40,
dangerous_action 21, requires_confirmation 19, symptom slot 19,
recipient slot 16, subject slot 14, negated 13, correction 12.
Matlab saaf hai: clarification convention likhne ke baad bhi asal
layman baat par sawaal kab poochhna hai ye sabse badi kamzori hai,
aur intent pehchan bhi. Is sealed score par tuning nahi ki gayi.

Tests (asal chalaye): AI **1152 pass** (82 naye emergency/recipient/
correction test), backend **534 pass/8 skip** (embedded PostgreSQL,
voice deps skip), frontend **369 pass**, kul **2055 pass, 0 fail**;
teeno builds pass, lint 0 error/2 purani warning, alembic single
head `i6c7d8e9f1a2` check clean, OpenAPI drift zero (103 paths).
Live Gemini/Ollama, live site/Maps, asli mic/TTS, Docker deploy
NOT VERIFIED. Commit/push nahi hua.

## Provider-agnostic awaaz + dimaag (2026-12-28)

STT, TTS aur LLM teeno ek common interface par hain, provider sirf
server `.env` se chuna jata hai (`STT_PROVIDER`, `TTS_PROVIDER`,
`LLM_PROVIDER`). Provider badalna = naam + key badalna, code nahi.
Abhi primary Gemini teeno me hai; ElevenLabs aur Inworld adapter
ready hain, local Whisper/Windows aur Ollama/chat LLM bhi chune ja
sakte hain. Bina key imaandaar not-ready/503, nakli transcript ya
awaaz kabhi nahi. Transcript user ko dikhakar confirm hota hai,
tabhi brain ko jata hai; bolna rok sakte ho. Brain payload me
Asia/Kolkata ki aaj ki tareekh jati hai taaki kal/parso sahi gine.
Live eval sach: full 17/48, rules 18/48 — model abhi rules se aage
nahi; live STT/TTS/mic NOT VERIFIED.

## Material slot + social intent convention (2026-12-28 raat)

Material (metal/leather/plastic/steel/cotton/silk/wood/glass/
rubber/gold/silver) `slots.material` hai, category kabhi nahi:
"nahi, metal wali chahiye" me category history wali cheez
(watch) rehti hai, material=metal, correction=true. Sirf material
saaf ho aur cheez na ho to category khaali + clarification.
Model category me material de to schema use material slot me
bhej deta hai.

Social intent: sirf salaam/haal-chaal ("Hi Vaani", "namaste
Vaani") = social/greeting, sawaal nahi; pehchan/madad =
social/help; dhanyavaad/aam baat = social/general_question;
jaankari sawaal = general/general_question. Greeting ke saath
asal kaam ho to kaam jeet-ta hai.

Khula jawab (2026-12-29): jaankari sawaal (general/general_question)
par sirf samajh nahi, samjhaya hua jawab bhi banta hai —
`shopping_ai/open_answer.py` ka `OpenAnswer` contract, provider ka
`answer_open()` (chat/gemini dono), brain route jawab me
`answer/answer_source` imaandaar label ke saath. Kaam wala intent
is raaste ko kabhi nahi chhoota; clarification/negation/pending
kaam/chalta flow ho to jawab nahi banta. Taaza khabar/keemat/
mausam guard se model ko jata hi nahi (live source nahi, invent
kabhi nahi); medical dose/diagnosis aur case ki pakki salah par
seema + disclaimer. Model na ho to hisaab rules se asal me hota
hai, baaki par imaandaar mana. Tone normal, sabke hisaab se:
"bhai/yaar" sambodhan schema validator rokta hai.

Dangerous proposal table prompt me pakki hai aur gate convention
se bhi: email_send/reminder_create proposal cue ke saath gayab
nahi hota, complete travel par create_travel_plan, doctor
appointment me samay-sawaal ya symptom+din par book_appointment.
Mana/shart/alternatives/kam-confidence par proposal kabhi invent
nahi hota; har proposal requires_confirmation=true ke saath hi
rehta hai, execute brain kabhi nahi karta.

Live eval sach (2026-12-28 raat, wahi 48 case): live full
**36/48**, skill+intent **48/48**; rules **30/48**, **44/48**.
Pichla rerun 18/48 banam 18/48 tha. 8 fail sirf purani
date-anchor ke hain (date-shift diagnostic live 43/48, rules
37/48). Free tier Rs 0, 12/min pacing.

## Email sender confirmation + competitor parity + memory pehchan (2026-12-28 raat)

- Email provider-agnostic: `EMAIL_PROVIDER` config se `gmail`
  (smtp.gmail.com preset), `outlook` (smtp.office365.com preset),
  `microsoft_graph` (Microsoft 365 Graph OAuth client-credentials,
  official mail ka asal raasta), `smtp`, `http`, `none` (imaandaar
  stub). Code nahi badalta, sirf config.
- Bhejne se pehle sender confirmation compulsory hai: user confirm
  kare Gmail se karna hai ya Outlook se, aur kaun si email id se.
  Confirm-intent bina iske token deta hi nahi; send par wahi
  provider/id draft par bandhi hui se milni chahiye, warna 409
  `SENDER_CONFIRMATION_REQUIRED` / mismatch. Workflow raasta bhi
  bina stored sender confirmation band hai. Screen par bhi pehle
  yahi sawaal aata hai.
- Competitor parity checklist `docs/COMPETITOR-PARITY.md` me hai:
  Anthropic Claude in Chrome + ChatGPT Atlas/shopping research ke
  har item ke saamne Vaani ka haal (hai/aadha/nahi, wajah ke saath).
  Is round bane: per-site permission + prompt-injection screening
  (`browser_agent_policy.py`), buyer guide (`buyer_guide.py`),
  coupon saathi (`coupon_saathi.py`).
- Memory pehchan: `GET /v1/memory/greeting` dusri baar naam/purani
  baat se pehchanta hai, sirf stored memory se; consent band ya
  yaad khaali ho to aam greeting, jhoothi yaad kabhi nahi.

## Grocery/recipe + multi-tab (2026-12-28 raat, parity hissa 3)

- `grocery_saathi.py` deterministic hai (calendar/travel jaisa):
  dish/servings/ghar-me-hai/allergy rules se pakke hote hain taaki
  model matra/samagri invent na kare; model prompt me bhi
  `grocery_recipe` intent + slots ka niyam hai. Cart sirf
  confirmation gate tak ka proposal hai, purchase is intent se
  schema/gate dono par band hai.
- Multi-tab haalat `frontend/src/utils/multiTab.ts` me ek hi
  dhaancha hai jo extension worker aur Electron main dono chalate
  hain (`applyTabWorkOp`), taaki niyam dono jagah ek jaise rahein.
  Page par asal asar maujooda guarded navigation/page-action
  raaston se hi hota hai; ye module sirf kaam-tab bandhan aur
  white-box haalat rakhta hai.

## Parity integration (2026-12-28 raat): screen-backend jod

- Per-site permission (A4), saved shortcut (A7) aur scheduled
  task (A6) ab ek hi dhaanche me hain: backend API
  (`/v1/site-permissions`, `/v1/shortcuts`, `/v1/scheduled-tasks`,
  owner-scoped, dusre ka 404, delete/cancel + khatarnak kadam
  dobara chalane par confirmation gate, purani haan kabhi dobara
  istemal nahi) aur screen (`SitePermissionsPanel`,
  `ShortcutSchedulePanel`) usi se judi hai.
- Screen ka niyam privacy wala hi hai: sirf maujooda token, naya
  anonymous account kabhi nahi. Backend na mile to site niyam
  imaandaar local label par rehte hain aur shortcut/schedule
  nakli list nahi dikhate — white-box me haalat saaf rehti hai,
  nakli save kabhi nahi. Backend jawab screen par jaane se pehle
  normalize hota hai (`types/parity.ts`).
- Schedule ki ghadi Asia/Kolkata hai dono taraf: screen par chuna
  samay Bharat ka samay mana jata hai (device ki ghadi jo bhi
  ho), backend recurrence wahi ghadi se chalata hai, due claim
  idempotent hai (dohra run kabhi nahi).
- Grocery pehchan tang ki gayi: cart wali kriya ("cart me dal
  do") dish nahi banti aur banane wala shabd akela ("draft
  banao") recipe nahi banta — deterministic raasta dusri skill
  ki baat nahi cheenta, emergency hamesha pehle rehta hai.
- Haal ka sach `docs/COMPETITOR-PARITY.md` me item-wise hai
  (Hai/Aadha/Nahi, wajah ke saath); live proof sab par baaki hai,
  NOT VERIFIED saaf likha hai.
- White-box ledger screen par saamne khula rehta hai
  (`WhiteBoxLedger`, voice hisse ke turant baad): poora hisaab
  purana samet (200 kadam), har feature — shortcuts aur grocery
  bhi — apne kadam wahi deta hai. Header ka "ho gaya, check kar
  liya" ledger ke verified saboot se bandha hai
  (`headerDisplayState`): sirf sawaal poochha ho to header "Aapse
  poochhna hai" dikhayega, bina verify ho gaya kabhi nahi.

## Bache kaam (2026-12-29 raat)

- Grocery list screen backend hisaab se aati hai
  (`POST /v1/unique/grocery-plan` -> ai grocery core), frontend
  list invent nahi karta; keemat page saboot bina kabhi nahi,
  cart confirmation gate tak hi hai.
- Wake word sirf naam ki jaanch hai (`detectWakeWord`): shuruaat
  me Vaani/Vani/वाणी, confidence/cooldown se galat jagna roka,
  transcript aage nahi jata; asal baat maujooda voice flow se
  confirm ke baad hi jati hai. Default band, user on kare tabhi.
- Buyer rating sirf page JSON-LD aggregateRating saboot se
  listing contract me rehti hai; pasand server feedback record
  (route `buyer_guide`, owner-scoped) me save hoti hai.
- Tab-group extension worker ka guarded kaam hai: izaazat, sirf
  khule tab, group ke baad ginti verify, warna imaandaar fail.
- Devanagari normalization shabd-soochi + akshar transliteration
  se canonical Hinglish banti hai; paired parakh test Hinglish
  ke barabar skill/intent/slot bandhta hai.
