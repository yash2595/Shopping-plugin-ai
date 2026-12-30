# Saarthi — Technical Notes (Yash ke liye, simple Hinglish me)

Ye notebook living hai: har bade round ke baad update hoga. Maksad: Yash ko har cheez
in-depth samajh aaye — kya bana hai, kahan hai, data kahan se kahan jata hai, kaun si
technology kahan aur kyun use hui, kya dikkat mili, kaise solve ki, kya bacha hai.

Jargon ka matlab pehli baar aate hi usi line me diya hai.

---

## 1. Architecture ke chaar hisse

Saarthi chaar hisso me bana hai. Har hissa alag folder me hai, taaki ek hissa badle to
dusra na toote.

### Hissa 1 — `frontend/` (user ko dikhne wala hissa)
- **Kya hai:** React + TypeScript ka panel jo user dekhta/sunta hai. Do roop hain:
  Electron desktop app (`frontend/electron/`, apna browser window) aur Chrome extension
  side panel (`frontend/extension/`, user ke Chrome ke side me).
- **Kaam:** awaaz sunna/bolna, page kholna, scroll karna, page se product/review data
  nikaalna (capture), white-box ledger dikhana (suna → samjha → kar raha hoon → ho gaya).
- **Technology kyun:** React isliye ki panel ke hisse (chat, card, ledger) alag-alag
  components me saaf bante hain. TypeScript isliye ki galat data type build time par hi
  pakda jaye, user ke saamne crash na ho.

### Hissa 2 — `backend/` (server, data aur suraksha)
- **Kya hai:** FastAPI (Python ka web framework) + PostgreSQL database.
- **Kaam:** user ki pehchan (auth), sessions, product snapshots, price history/alerts,
  memory, workflow ki haalat, review verdict — sab database me surakshit rakhna.
  Har user ka data alag (owner-scoping: dusre ka data maango to 404, matlab "mila hi nahi").
- **Technology kyun:** FastAPI tez hai aur har API ka contract (OpenAPI — API ki likhi hui
  kitab) khud banata hai, jisse frontend/backend ka mel test ho sakta hai. PostgreSQL
  isliye ki data pakka aur ek saath kai user sambhal sakta hai. Alembic database ke
  badlaav (migration) ko kram se lagata hai taaki purana data na bigde.

### Hissa 3 — `ai/` (dimaag ki library)
- **Kya hai:** Python library `shopping_ai` — brain, planner, orchestration, review
  verdict, market ranking, safety rules.
- **Kaam:** user ki baat samajhna (intent), yojna banana (planner), kaam chalana
  (workflow/orchestration), reviews se salah banana. Ye backend ke andar chalta hai,
  alag server nahi hai.
- **Technology kyun:** Pydantic har data ko schema (tay shuda aakar) se jaanchta hai —
  model galat aakar ka jawab de to wo aage badhta hi nahi. Isi se jhootha data rukta hai.

### Hissa 4 — Asli AI model (bahar ka dimaag)
- **Kya hai:** Gemini (cloud, Google ka model) ya Ollama (apne computer par chalne wala
  local model). Dono ke adapter (jodne wale hisse) bane hain.
- **Sach:** abhi tak koi asli key/local model live chalakar verify nahi hua. Bina model
  ke rules fallback (likhe hue niyam) chalta hai aur jawab me saaf dikhta hai ki
  fallback chala. Mock (nakli demo model) sirf demo mode me hai; production me mock ho
  to app start hi nahi hoti.

### Data kahan se kahan jata hai (ek saans me)
User bolta hai → frontend sunta hai → backend brain ko bhejta hai → brain samajhta hai
(model ya rules) → planner steps banata hai → browser wale step frontend khud visible
browser me karta hai, data wale step backend karta hai → har step ka white-box record
ledger me dikhta hai → jawab Hinglish me sunaya/dikhaya jata hai.
Product/review ka data AI khud internet se nahi laata: frontend page padhkar capture
karta hai, wahi data backend/AI ko jata hai. Page par jo nahi dikha, Saarthi ko wo
pata nahi — aur wo invent bhi nahi karta.

---

## 2. Poora safar — peeche kya-kya bana

### Original repo (GitHub HEAD `ebdb068`, 2026-12-19 ko mila)
- **Kya tha:** shopping-only Saarthi. Amazon/Flipkart product specs, reviews, comparison,
  price evidence, browser navigation, Hinglish voice. Cart/purchase band (safety).
  ~257 files, ~46,874 lines.
- **Dikkat:** greeting formal Devanagari me thi, email/doctor skill nahi thi, default AI
  mock tha, samajh regex rules se aati thi.

### Phase 1 (2026-12-19, local, frontend)
- **Kya bana:** Hinglish dost-style greeting, skill router
  (`frontend/src/skills/saarthiSkills.ts` — intent → slot bharna → action → narration →
  verification), email-draft skill (recipient → purpose → details → preview → do-step
  confirmation; bhejna imaandaar stub, "bheja nahi" saaf bolta hai), progressive shopping
  (budget/brand/colour/material chips, undo, correction — filter search words se lagta
  hai, retailer ka apna filter verify nahi hota, ye saaf bola jata hai), white-box ledger.
- **Proof:** frontend 161/161 tests, build pass.

### Phase 2 (2026-12-19, local, frontend)
- **Kya bana:** doctor/hospital skill — symptom se specialty (daant → dentist), emergency
  red-flag par 112/108 ki salah, Google Maps par options visible, appointment summary,
  do-step confirmation, booking imaandaar stub (nakli token kabhi nahi). Diagnosis/medicine
  kabhi nahi.
- **Proof:** frontend 171/171 tests.

### Audit (2026-12-20)
- **Kya mila:** strong engineering prototype, launch-ready nahi. Bade break: text input
  hi nahi tha; email flow me emergency atak jati thi; Maps confirmation redirect se
  fail; summary card gayab; extension avatar 404; backend akela install crash; Docker me
  voice dead; `.env.example` galat; review pros/cons hamesha khaali; default provider mock.
- **Numbers tab:** ai 758 pass, backend 230 pass/8 skip, frontend 171 pass.

### Backend fix round (2026-12-20)
- **Kya fix hua:** backend dependency declare (fresh install se start, health 200),
  Docker me voice dependency, `.env.example` code se exact match (21 faltu vars hate),
  Alembic index drift band, review summary imaandaar (`summary_available=false` saaf),
  legacy chat deprecated, Devanagari force hata — jawab Hinglish Roman, mock chhupana
  band (health/log me dikhta hai).
- **Proof:** ai 763 pass/3 skip, backend 230 pass/8 skip. Docker build NOT VERIFIED
  (machine par Docker nahi).

### Portion 1 — Security (2026-12-20)
- **Kya mila:** dusre user ka data chori ka direct raasta nahi mila, secret leak nahi,
  dependencies clean. Asli khatra fail-open defaults tha: production setting bhool jao
  to jaani-pehchani default key se andar ka raasta khul sakta tha.
- **Kya fix hua:** fail-closed config (mazboot `JOB_SECRET` bina backend start nahi),
  dusre ke alert ki jaankari leak band, catalogue poisoning band (pehli baar likha title/
  URL badlega nahi, private URL store nahi), rate limits + quotas, galat value par 500
  ki jagah saaf 422, security headers, production me docs band, JWT jaanch sakht.
- **Proof:** backend 238 pass/8 skip (8 naye security tests), ai 766 pass.
- **Yash ke pending faisle:** production me mock par hard-fail (brain round me lag gaya),
  anonymous registration, token life 30 din, lockfile pin. (Poora account delete aur mock hard-fail baad me ban gaye — section 8/9.)

### Brain round 1 (2026-12-20)
- **Pehchan:** Yash ne pakda ki AI brain bana hi nahi tha — mock + regex rules the, data
  sirf page evidence se, yaad nahi, seekhna nahi. Portion 2 (production setup) rok kar
  pehle brain bana.
- **Kya bana:** asli model primary (`ai/src/shopping_ai/brain.py`, Gemini + Ollama,
  structured schema, retry, cost cap, labelled fallback), Hinglish concept samajh
  (shopping/email/doctor/emergency/general), emergency hamesha pehle, bounded planner
  (`ai/src/shopping_ai/planner.py`, max 8 steps, dangerous step confirmation bina nahi),
  lambi yaad backend me (consent bina store nahi, dekh/badal/mita sakte ho, PII mask),
  feedback record + eval export, review summary asal AI se evidence ke saath, knowledge
  khoj apne data par source ke saath.
- **Proof:** ai 792 pass, backend 277 pass/8 skip, eval 72 cases me brain 66/72
  (purana baseline 15/72). Live model NOT VERIFIED.

### Brain hardening round 2 + Orchestration (2026-12-20/21)
- **Kya bana:** brain route asal model se juda (cost cap, emergency quota ka intezaar
  nahi karti), eval ke 6 fail band aur 123 cases, knowledge semantic (embeddings ka
  raasta, bina key labelled lexical fallback, 200-doc seema), memory jawab me asal
  istemal (`memory_used` dikhta hai), planner routing se juda, provider ke bure raaste
  fake server se test, brain health block.
- **Orchestration** (`ai/src/shopping_ai/workflow.py` + backend workflow tables):
  har step ki haalat, checkpoint resume (band ho to wahin se aage, done step dobara
  nahi), bounded retry/timeout, parallel independent steps, dangerous gate, cancel/
  pause/resume, white-box record, metrics.
- **Proof:** ai 841 pass, backend 338 pass/8 skip, eval 123/123 (baseline 22/123).
- **Bacha tha:** tool handlers wire karna, live model, frontend par dikhana — wahi is
  round ka kaam hai.

### Voice-agent flow round (2026-12-21, ye round)
Neeche section 3 me poora detail hai.

---

## 3. Is round me kya bana — "pehla product open kar → reviews scroll → analyze → suggestion"

### 3.1 Samajh (ai/)
- `ai/src/shopping_ai/referential.py` (naya): "pehla product open kar", "dusra wala",
  "ye wala", "reviews tak le ja", "wapas upar", "reviews analyze karke bata", "lena
  chahiye ya nahi" — ghumavdaar Hinglish, compound command ("dusra kholo aur reviews
  batao"), negation ("pehla mat kholo" → action banta hi nahi; "pehla mat kholo, dusra
  kholo" me sirf dusra khulta hai).
- `ai/src/shopping_ai/brain.py`, `intents.py`, `planner.py`: naye intent/tool naam —
  `open_offer` (ordinal ke saath), `scroll_to_reviews`, `scroll_up`, `scroll_down`,
  `analyze_reviews`, `review_verdict`. Planner kram hamesha rakhta hai:
  open → scroll_to_reviews → analyze_reviews → review_verdict.
- `ai/src/shopping_ai/review_verdict.py` (naya): diye gaye reviews se rating
  distribution, tareef/shikayat themes evidence ke saath, suggestion
  `lena_chahiye`/`nahi`/`soch_kar` wajah ke saath, budget/use-case jodkar, sunane layak
  Hinglish `spoken_text`. Duplicate review ek hi baar gina jata hai, 3 se kam review par
  pakki salah nahi, 0 par average `null`.
- Eval: 32 naye referential cases, kul 155. **Brain 155/155, rules 155/155, baseline
  48/155.** Ye fake-provider pipeline score hai, live model quality ka saboot nahi.

### 3.2 Browser action executor (frontend/)
- `frontend/src/services/pageActionExecutor.ts` (naya): ordinal product open, reviews
  scroll, upar/neeche scroll, analyze — har step ledger narration ke saath, har action
  ke baad page state dobara padhkar verify. Nakli success nahi: na ho paye to wajah ke
  saath "nahi ho paya".
- `frontend/src/utils/pageActions.ts` (naya): page ke andar chalne wale function (page
  state, reviews section dhoondhkar scroll, review capture, exact-label load-more click)
  — Electron aur extension ek hi code chalate hain.
- Electron raasta: `frontend/electron/main.ts` IPC `browser:page-action` (sirf trusted
  UI, active tab, account/cart/checkout page par band), `preload.ts`, types.
  Extension raasta: `frontend/extension/worker.ts` `pageAction` action (capture par
  consent zaroori), `sidepanel.tsx` bridge. Plain web preview me bridge nahi, to
  imaandaari se fail bolta hai.
- Seema: verified results sirf pehle **3** open hote hain (purana capture bound);
  chautha ordinal wajah ke saath fail.
- Router `frontend/src/skills/saarthiSkills.ts`: referential command pehchan, aur purana
  trap fix — active email flow me emergency/health ab phansta nahi, lekin email ki
  detail ("doctor appointment ki wajah se chhutti") email me hi rehti hai.
- Review capture existing Amazon/Flipkart profiles se, load-more bounded: zyada se
  zyada **30 reviews, 2 click**, sirf exact-label button, duplicate hatakar count ledger
  me. "Saare reviews" ka daava kahin nahi.
- Analyze: capture kiye reviews backend `/v1/ai/analysis` ko (consent ho tab); backend
  na mile to ledger me bolkar local grounded summary — distribution, average, theme
  count, suggestion wajah numbers ke saath. 3 se kam par pakka suggestion nahi.

### 3.3 Tool handlers + verdict (backend/)
- `backend/app/services/workflow_tool_handlers.py` (naya): 7 handlers —
  `market_search`, `compare_offers`, `analyze_reviews` backend me asal chalte hain;
  `open_offer`, `scroll_to_reviews`, `capture_reviews`, `doctor_search` frontend ke
  liye pending-action command bante hain (30 min TTL), frontend asal result report kare
  tabhi `reported` hota hai. Nakli success kahin nahi.
- `backend/app/services/review_verdict_service.py` (naya) +
  `POST /v1/listings/{id}/review-verdict`: distribution, grounded pros/cons evidence
  (`review_refs` + quotes), suggestion wajah ke saath, exact numbers
  (received/analyzed/duplicates/truncated), seema 30 reviews, patla sample hamesha
  `soch_kar`. Asal provider ho to AI summary, warna imaandaar lexical themes +
  `summary_available=false`.
- Naye endpoints: workflow tool-context, pending-actions, pending-action report
  (dobara report 409, expired 409, galat 422, dusre ka 404). Migration
  `b7c8d9e0f1a2`, OpenAPI 63 paths drift zero.
- Flow ki khaasiyat: capture report se pehle analyze imaandaar fail; report ke baad
  resume sirf data-wale failed steps dobara chalata hai, done steps nahi.

### 3.4 Demo blockers fix (frontend/)
- Text input composer (`SaarthiPanel.tsx`): type karke bhi command/email recipient.
- Summary card persist: review/email/health card navigation ya flow khatm hone par
  gayab nahi, sirf band/Clear/consent-withdraw par hatta hai.
- Maps confirmation redirect-tolerant: sirf Google Maps search redirect accept, baaki
  exact-match (nakli Maps host test me fail hota hai).
- Extension avatar path fix (`../avatar/…`), build output me verify.

### 3.5 Example flow andar kaise chalta hai
1. User: "ye jo pehla product hai, open kar" → frontend router referential command
   pehchanta hai (`open_offer`, ordinal 1) → ledger: suna/sumjha → executor visible
   browser me pehle result par click/navigate karta hai → page state dobara padhkar
   verify → ledger: ho gaya, check kar liya. Na khule to wajah ke saath nahi ho paya.
2. User: "neeche reviews me scroll kar" → `scroll_to_reviews` → page ke andar reviews
   section dhoondha jata hai (heading/anchor/profile selector) → wahan scroll → reviews
   dikh rahe hain ya nahi, verify karke bataya jata hai.
3. User: "reviews analyze karke bata, lena chahiye ya nahi" → capture (bounded
   load-more, duplicate hate, count bola gaya) → analysis (backend ya local grounded)
   → distribution + tareef/shikayat evidence ke saath → suggestion card screen par tika
   rehta hai, wajah numbers ke saath, Hinglish me sunaya bhi jata hai.
4. Beech me user "ruko"/correction de to flow sambhalta hai; emergency bole to sab
   ruk kar emergency guidance pehle aati hai.

### 3.6 Is round ki dikkat aur hal
- **Dikkat:** frontend capture ke paas listing id nahi hoti, isliye listing-bound
  verdict endpoint seedha istemal nahi ho sakta tha. **Hal:** capture kiye reviews
  `/v1/ai/analysis` ko jate hain, backend verdict workflow/listing raaste ke liye taiyaar
  hai; dono imaandaar hain, nakli jod nahi banaya.
- **Dikkat:** backend browser ko khud nahi chala sakta. **Hal:** pending-action command
  + report contract — backend command banata hai, frontend asal kaam karke report karta
  hai, tabhi step poora mana jata hai. Frontend ka pending-action polling/report wiring
  abhi bacha hai (executor seedha user command par chalta hai).
- **Dikkat:** "saare reviews" asal me seema bina sambhav nahi (pagination, login wall).
  **Hal:** bounded capture (30/2 click) aur seema har baar boli/dikhai jati hai.
- **Dikkat:** ordinal seema pehle 3 results. **Hal:** wajah ke saath fail + search
  refine ka raasta; seema chhupai nahi gayi.

### 3.7 Proof numbers (is round ke ant me)
- ai/tests: **870 pass, 0 skip, 0 fail**; eval **155/155** brain + rules, baseline 48/155.
- backend/tests: **357 pass, 8 skip, 0 fail**; alembic head `b7c8d9e0f1a2`, check clean;
  OpenAPI 63 paths, drift zero.
- frontend/tests: **182 pass, 0 fail**; web + extension + electron builds pass; lint
  0 errors, 3 purani warnings.
- Fixture flow proof: pehla open → reviews scroll (6 cards) → capture+load-more
  (10 cards, 8 unique, 2 duplicate, 1 click) → analyze → card (5★3/4★2/3★1/2★1/1★1,
  average 3.6, verdict `soch_ke`). Backend flow test: capture report 9 aaye, 8 capture,
  1 duplicate → verdict `lena_chahiye`, average 4.25/5 exact.

---

## 4. Kya bacha hai aur kyun (seema, imaandaari se)
- **Live Amazon/Flipkart NOT VERIFIED:** asal site ke selectors, load-more, Maps
  redirect, extension avatar asal Chrome/Electron me chalakar nahi dekha. Fixtures +
  builds hi proof hain. Flipkart class names live par badle ho sakte hain.
- **Live model NOT VERIFIED:** Gemini key server `.env` me surakshit tareeke se ya
  Ollama local chalana hoga; tab yahi eval asli model se chalega. Key kabhi chat/commit
  me nahi.
- **Frontend pending-action wiring ho gaya** (neeche round 2026-12-21 dekho).
- **Email bhejna / appointment booking** ke provider raaste (SMTP/HTTP) ban gaye hain (section 10); asal account judna bacha hai, tab tak imaandaar stub.
- **Knowledge seema:** pgvector ban gaya hai (section 11); 200-doc seema sirf in-process fallback par hai.
- **Erasure gap band** (neeche round 2026-12-21 dekho).
- **Portion 2 production setup** abhi bacha hai (Docker build, deploy runbook, backup/
  restore proof) — brain ke baad ka portion tha, roka gaya tha.
- **GitHub push** nahi hua hai — saara kaam local uncommitted hai, Yash ke bolne par hoga.


---

## 5. Round 2026-12-21 — pending-action chakkar poora + erasure

Yash ne bola "tu build karna shuru kar aage, me padh lunga" — bache hue jod
poore kiye taaki flow asal me end-to-end chale.

### 5.1 Frontend polling/report — `frontend/src/services/pendingActionRunner.ts`
- **Kya bana:** backend ke pending command (`open_offer`, `scroll_to_reviews`,
  `capture_reviews`, `doctor_search`) frontend uthata hai, visible browser me
  pageActionExecutor se asal me karta hai, verify karke asal result report
  karta hai — tabhi workflow step poora mana jata hai.
- **Polling seema kyun:** har pal poochhne se CPU/battery aur server dono
  thakte hain. Isliye active workflow par 2s, khaali cycle par backoff
  5s→10s→20s→30s cap, backend error par 60s tak dheere, tab hidden / consent
  band / visible-browser bridge na ho to poll band jaisa. Terminal workflow
  par polling khud band.
- **Nakli success kabhi nahi:** fail/timeout (60s)/expired (30 min TTL) par
  `success:false` wajah ke saath. Ek command dobara nahi chalta (handled-id
  guard); report network par atke to sirf report 3 baar retry, action kabhi
  repeat nahi. Doctor results ka reader abhi nahi hai, isliye Maps khulne ke
  baad khaali list ko success bolne ke bajaye imaandaar fail report jata hai.
- **Dikkat:** workflow apne aap shuru kar dete to "ghadi dilwao" par bina bole
  product khul sakta tha aur purane shopping flow se double-execute hota.
  **Hal:** plan workflow me sirf user ke explicit click par banta/chalta hai;
  pehle se chal raha workflow panel khulne par khud mil jata hai.

### 5.2 Brain/orchestration screen par — `WorkflowPanel.tsx`, `types/workflow.ts`
- Panel me suna/samjha/raasta/kyun, `brain_source` imaandaari se (model hai
  to "Asli AI model", rules fallback hai to saaf likha ki model ka daava
  nahi), `memory_used` kitni yaad lagi, workflow step haalat Hinglish me
  (Baaki hai / Chal raha hai / Aapki haan-na ka intezaar / Ho gaya / Nahi ho
  paya), confirmation gate par **Haan, karo / Nahi, rehne do** buttons jo
  backend confirm API se jude hain. Brain route har turn par parallel jaata
  hai, jawab block nahi hota.

### 5.3 Backend contract pakka + erasure me workflow
- **Dikkat:** pending list naya-pehle aati thi, polling par capture pehle
  open baad me milta. **Hal:** purana-pehle order, ek run ke commands ka
  samay hamesha badhta hua. Expiry ab bulk update se, mara command wapas
  nahi milta, 409 ke imaandaar alag codes (EXPIRED/CANCELLED/ALREADY_REPORTED),
  list par bounded `limit` (1-50).
- **Erasure:** `auth_service.erase_shopping_data` ab workflow pending
  actions, tool context aur runs bhi mitata hai (FK sahi kram, sirf apna
  user_id). Negative test: do user, ek ka erasure, dusre ka pending command
  erasure ke baad asal me report bhi ho gaya.

### 5.4 Proof numbers
- backend/tests: **362 pass, 8 skip, 0 fail** (5 naye); alembic clean,
  OpenAPI 63 paths drift zero.
- frontend/tests: **192 pass, 0 fail** (10 naye); web+extension+electron
  builds pass; lint 0 errors, 3 purani warnings.
- Fixture chakkar: nakli backend se open/scroll/capture commands → fixture
  page par executor → reports (opened_url exact, reviews_visible true,
  6 cards se 1 duplicate hatkar exact 5 reviews) → ledger → resume → done
  par polling band.

### 5.5 Ab bhi bacha (imaandaari se)
- Live Amazon/Flipkart/Maps, live model, asal backend ke saath poora chakkar
  — NOT VERIFIED, sab fixture proof hai.
- Live model lagne par brain ki asal billing milana (metrics taiyaar hain).
- Email/booking asal provider, pgvector, Portion 2 production setup,
  GitHub push — agle rounds.


## 6. Capture wiring, doctor reader, brain metrics (2026-12-21)

### 6.1 Tool-context PUT wiring
- **Dikkat:** backend PUT contract taiyaar tha par frontend bhejta hi
  nahi tha, isliye brain-plan workflow ke market/compare steps khaali
  context par imaandaar fail hote the.
- **Hal:** `frontend/src/services/toolContextCapture.ts` (naya builder:
  runtime market capture + search listings + captured product/reviews +
  refinement/health state, 20 offers/30 reviews seema, duplicate hata,
  keemat sirf INR), `apiClient.putToolContext/getToolContext`,
  `App.tsx` workflow create ke baad consent ke saath PUT karke phir run.
  Backend `ToolContextPut.reviews` joda; naya capture purani
  comparison/verdict/displayed totals saaf karta hai.
- **Proof:** backend fixture chakkar PUT -> market -> compare ->
  verdict done, dusra user GET/PUT dono 404; frontend builder tests 3.

### 6.2 Doctor results capture reader
- **Dikkat:** Maps page khulta tha par list padhne wala reader nahi tha,
  isliye doctor_search imaandaar fail report karta tha.
- **Hal:** `captureDoctorsInPage()` in-page reader (Maps cards se naam/
  specialty/area/rating/rating-count/distance/source URL, jo dikha
  wahi), Electron + extension bridge me `capture_doctors` (sirf Maps
  page, consent ke saath), pending runner report me `doctors[]`,
  backend schema me `rating_count`/`distance_text`/`source_url` aur
  report par dedupe/sanitize.
- **Proof:** `frontend/tests/fixtures/doctor-maps.html` — 3 cards se
  duplicate hatkar 2 doctors, rating na dikhe to null; backend report
  test me distance/rating store, bahar ka source URL hata.

### 6.3 Brain cost/latency naap
- **Hal:** `ModelBrainRouter.route` har call ko `perf_counter` se
  naapta hai; jawab me `latency_ms`/`admission_units`/`cost_status`,
  `BrainStats` me per-provider aggregates, `/health` brain block me
  `metrics`. Kharch currency me claim nahi hota — admission units
  (model attempts) hi naap hai jab tak live pricing na lage.
- **Proof:** route ke baad health metrics call count ek badha, average/
  max/last latency maujood, `live_provider_verified` ab bhi false.

### 6.4 Numbers aur bacha
- ai 870 pass; backend **365 pass, 8 skip**; frontend **195 pass**;
  builds teeno pass; lint 0 errors 3 purani warnings; alembic clean;
  OpenAPI 63 paths drift zero.
- Bacha: live Amazon/Flipkart/Maps/model NOT VERIFIED, live billing
  milana, email/booking asal provider, pgvector, Portion 2 production
  setup, GitHub push Yash ke bolne par.

## 7. Portion 2 — Production setup (2026-12-21)

- **Kya bana:** multi-stage `Dockerfile` (builder me install, runtime me
  sirf venv + app/alembic, non-root 10001, healthcheck, SIGTERM,
  postgresql-client backup ke liye), `compose.prod.yaml` dev se alag
  (secret bina start nahi, DB port bahar band, api sirf 127.0.0.1,
  restart/log-rotation/healthcheck), `backend/app/server.py` (uvicorn
  workers/keep-alive/graceful-shutdown/concurrency config se, proxy
  headers uvicorn ko nahi), structured JSON logs + request-id
  (`backend/app/observability.py`, query/header/body log nahi),
  trusted-proxy IP pehchan (`TRUSTED_PROXY_IPS`, bina uske
  X-Forwarded-For ignore — spoof-proof), DB pool bounds + recycle,
  `backend/app/backup.py` (pg_dump/pg_restore, URL kabhi print nahi,
  restore par --yes lazmi), CI gate (alembic check, prod compose
  config, frontend lint, Docker build pehle se), `docs/DEPLOYMENT.md`
  runbook simple Hinglish me.
- **Dikkat/hal:** production me DATABASE_URL default aur brain runtime
  band reh sakta tha — ab dono fail-closed hain (explicit DATABASE_URL +
  AI_RUNTIME_ENABLED lazmi), purane 2 test naye niyam par update hue.
  Observability file thi par wired nahi thi — ab middleware sabse bahar
  hai, error par bhi request-id milta hai.
- **Proof:** ai **870 pass**, backend **376 pass, 8 skip**, frontend
  **195 pass**, eval 155/155, builds teeno pass, lint 0 error/3 warning,
  alembic check + downgrade/upgrade cycle clean, OpenAPI 63 paths drift
  zero, fresh venv install + `app.server` start par /health aur
  /health/ready 200 + SIGTERM graceful shutdown, backup→data badla→
  restore→rows match (embedded Postgres par asal pg_dump/pg_restore).
- **NOT VERIFIED:** Docker image build (is machine par Docker nahi —
  CI me build step hai, GitHub par proof milega), asli server deploy,
  TLS/reverse proxy, live model/retailer.
- **Bacha:** lockfile/image-digest pin aur anonymous-registration/token
  umar Yash ke faisle par; email/booking asal provider; pgvector.

## 8. Reliability + Privacy portion (2026-12-21)

### 8.1 Reliability
- **Kya bana:** `backend/scripts/load_check.py` bounded concurrent
  load proof (sirf `*_test` DB, fake/rules provider): 10 workers,
  **280/280 safal** — brain 60, workflow create 40, workflow list 60,
  pending poll 80, snapshot ingest 40; latency avg/p95/max report me
  aur AI-ARCHITECTURE section 9 me hai. Shared-CPU VM numbers hain,
  production capacity claim nahi.
- **Dikkat/hal:** concurrent snapshot par listing race 500 de sakta
  tha — `ON CONFLICT DO NOTHING` + maujooda row padhna. Duplicate
  pending command/tool-context race — advisory transaction lock +
  partial unique index. Poori price history Python me load hoti thi —
  SQL aggregate/daily DISTINCT ON. Session messages, workflow
  metrics, knowledge columns, alert batches aur repo limits bounded.
- **Failure:** DB down/pool timeout = 503 + Retry-After; model
  timeout = labelled fallback; pending report na aaye to TTL expiry;
  retention transaction fail par rollback, agla cycle poora.
- **Retention:** expired memory, pending/tool-context/terminal
  workflow aur purani observations batch cleanup me jude; active
  workflow aur bina-expiry preference safe. Index migration
  `d9e0f1a2b3c4` (20 index), purane duplicate pending pehle expired
  hote hain taaki unique index surakshit lage.

### 8.2 Privacy
- **Kya bana:** `DELETE /v1/privacy/account` exact confirmation ke
  saath poora account identity samet ek transaction me mitata hai;
  shared listing/dusra user safe, purana token 401, bahari IdP
  account na mitne ki seema response me saaf.
- **Consent:** `consent_events` append-only record (migration
  `c8d9e0f1a2b3`), har memory consent badlaav usi transaction me;
  `GET /v1/privacy/consent-events` owner-scoped pagination.
  Consent band + delete_existing par purani memory saaf.
- **Export:** `GET /v1/privacy/export` JSON download, 26 sections,
  caps/truncated flags, secret hash fields allowlist se bahar,
  dusre user ka data kabhi nahi.
- **Files:** privacy model/repository/schema/service/router +
  `tests/integration/test_privacy.py`; reliability tests
  `tests/integration/test_reliability.py`.

### 8.3 Numbers aur bacha
- ai **870 pass**, eval **155/155**; backend **391 pass, 8 skip**;
  frontend **195 pass**; builds teeno pass; lint 0 error/3 warning;
  alembic head `d9e0f1a2b3c4` check + downgrade/upgrade clean;
  OpenAPI **66 paths** drift zero.
- Bacha: frontend privacy UI, retention interval production me set
  karna operator ka faisla, pgvector, email/booking asal provider,
  live server/model/retailer **NOT VERIFIED**, GitHub push Yash ke
  bolne par.

## 9. Frontend Privacy UI round (2026-12-21)

### 9.1 Kya bana

Backend privacy API (export, consent record, account delete) aur memory
API screen par aayi — panel me ek saaf settings jagah:
"Settings — data, privacy aur meri yaadein". Paanch hisse: Mera data
(export download), Izaazat ka record, Meri yaadein (consent on/off,
edit, mitana), Abhi juda nahi hai (email/booking stub + demo label +
brain/memory/workflow haalat), Account mitana (do-step, exact shabd
`DELETE_MY_ACCOUNT`, antim confirm).

Files: `frontend/src/types/privacy.ts` (contract + label helpers),
`frontend/src/services/apiClient.ts` (privacy/memory/health methods),
`frontend/src/components/saarthi/PrivacyMemorySettings.tsx`
(props-driven screen), `frontend/src/utils/privacySettings.ts` (shudh
logic), `frontend/src/App.tsx` (haalat + handlers + asal download),
`BrowserShell.tsx`/`SaarthiPanel.tsx` (settings node aage dena).

### 9.2 Dikkat aur hal

- **Galat account ka khatra:** aam apiClient methods `bootstrapAuth()`
  se naya anonymous account bana lete hain. Privacy/delete par ye
  khatarnak hota — hal: sirf maujooda token, na ho to error aur
  request hi nahi. Test se bandha hai (token na ho to 9 methods par
  fetch 0).
- **Galti se account mitna:** hal teen parat — pehle iraada, phir exact
  shabd type (galat par button band + wajah), phir antim confirm;
  backend bhi galat shabd par 422 deta hai. Dono taraf jaanch hai.
- **Export filename:** backend Content-Disposition bhejta hai; Electron
  bridge se header aaye ya na aaye, fallback date-wala naam hai, data
  kabhi nahi rukta. Truncated sections screen par bhi bataye jate hain.
- **Demo imaandaari:** health ka brain block screen par label banta hai;
  mock ho to "Demo mode — asli AI model nahi chal raha", haalat na mile
  to "nahi mili hai", andaza kabhi nahi.

### 9.3 Proof numbers

Frontend **253 pass / 0 fail** (12 privacy API + 40 settings logic +
6 wiring naye), ai **870 pass**, backend **391 pass / 8 skip**
(embedded Postgres test DB), web/extension/electron builds pass, lint
0 error 3 purani warnings. Fixture flow TestClient se chala: export
200 (26 sections), consent record 1 event, galat shabd delete 422
account bacha, sahi shabd delete 200, delete ke baad token 401.
Live server render, Electron header, live model/retailer
**NOT VERIFIED**.


---

## 10. Integrations portion — email aur booking provider raaste (2026-12-21)

### 10.1 Kya bana, kahan hai

Backend `backend/app/integrations/` (interface + stub `base.py`, SMTP/
HTTP email adapters `email_providers.py`, HTTP booking adapter
`booking_providers.py`, config factory `__init__.py`), API
`routers/integrations.py` + `services/integration_service.py` +
`schemas/integration.py`, tables `models/integration.py` (email_drafts,
email_send_attempts, appointment_requests, booking_attempts,
integration_audit_events), migration `f2a3b4c5d6e7`. Frontend
`types/integrations.ts`, `services/integrationsFlow.ts`, apiClient
methods, skills/App/panel wiring, settings me provider haalat.

### 10.2 Kya use kiya, kyun

SMTP ke liye stdlib `smtplib` (nayi dependency nahi, STARTTLS + login,
bheja `Message-ID` record). HTTP provider ke liye `httpx` (pehle se
tha), Bearer key sirf header me, URL me key ghus hi nahi sakti
(config validator rokta hai). Idempotency DB unique key + attempt
provider call se pehle commit — crash/retry par duplicate nahi.
Confirmation gate ek-baar ka token, DB me sirf hash, 10 min TTL.
Audit me masked recipient + content hash/length, poora content kabhi
nahi. Config fail-closed: aadha-configured provider par app start
nahi; `provider=none` imaandaar stub.

### 10.3 Dikkat aur hal

- SMTP refusal par `SMTPRecipientsRefused` bina code ke aata hai —
  adapter `exc.recipients` se asal code (`smtp_550`) nikaalta hai.
- Jawab kho jane par frontend "gaya ya nahi pakka nahi" bolta hai aur
  wahi idempotency key se dobara check karta hai — duplicate nahi.
- Hinglish time ("kal subah") andaze se tareekh me nahi badla — notes
  me jaata hai. Clinic number invent nahi hota.
- Atke `sending`/`booking` attempts ka auto-recovery worker nahi
  banaya — imaandaar status dikhta hai, auto-retry duplicate ka khatra
  deta isliye jaan-boojh kar nahi.

### 10.4 Proof numbers

ai **870 pass**, backend **422 pass / 8 skip** (31 naye integration
tests, fake SMTP asal chakkar samet), frontend **271 pass** (19 naye),
teeno builds pass, lint 0 error, alembic head `f2a3b4c5d6e7` check
clean, OpenAPI 74 paths drift zero. Asli email/booking live
**NOT VERIFIED** — provider account/key server `.env` me judne par hi
live proof hoga.


## 11. Knowledge pgvector portion (2026-12-21)

### 11.1 Kya bana

Embeddings ab database me store hote hain aur khoj bhi database ke andar
hoti hai. Nayi table `knowledge_embeddings`
(`backend/app/models/knowledge.py`, migration `a1b2c3d4e5f7`): har row
ek user ke ek source document (snapshot/observation/review summary) ka
ek model ke liye vector hai, content-hash ke saath. Khoj par pehle sync
hota hai — naya/badla document embed hota hai, na badla reuse hota hai —
phir pgvector se candidate aate hain aur lexical score se hybrid rank
banta hai. Purane documents ke liye
`POST /v1/listings/knowledge/embeddings/backfill` hai. Jawab me
`vector_backend` (`pgvector_hnsw` / `pgvector_exact` /
`in_process_cosine` / `none`) aur `documents_stored` dikhta hai.
Account delete par ye rows bhi mit ti hain (privacy service + FK
CASCADE dono).

### 11.2 Kya use kiya, kyun

Embedding portable `ARRAY(Float)` column me hai, `vector` type me nahi —
isliye schema har Postgres par banti hai. pgvector ho to migration usi
array par expression HNSW index banati hai
(`(embedding::vector(768)) vector_cosine_ops`, dimension-wise partial
index 384/768/1024/1536 ke liye), aur khoj wahi expression use karti
hai. Extension banane ki koshish migration ke andar savepoint me hoti
hai: extension na mile to migration fail nahi hoti, HNSW index nahi
bante, aur app labelled in-process fallback par chalti hai. Model me
HNSW index ghoshit hain taaki `alembic check` drift na dikhaye; bina
pgvector wale database me check unhe missing batayega (app phir bhi
chalegi) — ye seema saaf likhi hai.

### 11.3 Dikkat aur hal

- Har provider ka dimension alag hai (768, 1536, 3072...) aur HNSW ko
  tay dimension chahiye — isliye dimension-wise partial expression
  index, aur HNSW-seema se bahar ke dimension par database me exact
  cosine, dono labelled.
- SQLAlchemy `text()` expression par `.label()` nahi chalta — khoj raw
  SQL se id+distance laati hai, phir rows owner-filter ke saath load
  hoti hain.
- Health readiness ka required revision nayi migration par update
  kiya (`a1b2c3d4e5f7`), warna ready check purane schema par atakta.

### 11.4 Proof numbers

Embedded Postgres (pgvector 0.6.2) par asal chalakar: HNSW khoj, exact
khoj (3-dim), dusre user ka negative (dono raaste), backfill
created/reused, bina provider imaandaar status — 6 naye tests.
Bade data ka benchmark: 5,001 documents (768-dim) par HNSW index scan
~32 ms (EXPLAIN me Index Scan dikha), wahi khoj in-process poori
5,001 par ~808 ms, aur purani 200-cap par target milta hi nahi tha.
Backend **428 pass / 8 skip**, ai **870 pass**, frontend **271 pass**,
teeno builds pass, lint 0 error, alembic downgrade→upgrade + check
clean, OpenAPI 75 paths drift zero. Asli provider key se live
embedding aur bina-extension wale asal database par migration
**NOT VERIFIED** hai (embedded Postgres me extension uplabdh hai,
migration use khud bana deti hai; fallback raasta in-process tests se
verify hai).
## 12. Final audit + demo-readiness (2026-12-21)

- **Numbers (asal chalaye):** ai 870 pass, backend 428 pass/8 skip,
  frontend 271 pass — kul 1569 pass, 0 fail. Eval 155/155 brain+rules,
  baseline 48/155 (fake-provider pipeline, live quality nahi). Web,
  extension, electron builds pass; lint 0 error, 3 warnings.
- **Demo script fixture par chala:** greeting, shopping refinement
  (chips 6/6, retailer filter verify nahi — search words), pehla
  product open, reviews scroll (6 cards), analyze (8 unique reviews,
  average 3.6, verdict soch_ke), email draft (send stub, sent=false),
  doctor flow (booking stub, booked=false), privacy export asal DB par
  (401 bina auth, 200 export, 26 sections). Live site/model/Maps/mic
  NOT VERIFIED.
- **Is audit me fix hue chhote break:** formal greeting dost-style hua,
  compose images `pgvector/pgvector:pg17` hue (warna production me
  pgvector chalta hi nahi), `.gitignore` ke gap band (backups/*.dump,
  *.pem/*.key, node_modules, release), `ruff format ai` (CI gate laal
  tha, 11 files), docs ki purani numbers/tables/seema linein sahi.
- **Bade break jo bache hain (imaandaari se):** brain frontend me
  display-only hai, asal action rules router chalata hai; workflow
  manual click se banta hai; pending-action step command bante hi
  verified dikhta hai (text imaandaar, status nahi — sahi fix waiting
  state hai); feedback/knowledge ka frontend UI nahi; email/booking
  provider jude nahi; anonymous auth default hai.
- **Git haal:** 210 files local badli (96 modified + 114 nayi),
  +52,118/−5,112 lines push par jayengi; koi secret/.env status me
  nahi. Push Yash ke bolne par hoga.


## 13. Final audit ke bade break band (2026-12-21)

Upar section 12 me jo chaar bade break bache likhe the, wo band ho gaye:

- **Do parallel dimaag khatm:** brain route ab structured contract
  (slots/actions/negated/correction/clarification) deta hai
  (`backend/app/schemas/brain.py`); frontend
  `services/brainTurn.ts` usi se asal action chalata hai — page
  actions, skill, shopping chips sab brain se. Rules sirf consent
  band/backend fail par, saaf labelled fallback. Dikkat ye thi ki
  BrainIntent ki samajh RouteResponse tak pahunchti hi nahi thi;
  hal contract ko schema me laana tha, guess karna nahi.
- **Workflow auto:** mange hue kaam par workflow khud banta/chalta
  hai, greeting/sawaal par nahi, surprise action nahi, gate barkarar.
  Manual button sirf retry reh gaya.
- **Pending waiting state:** `_make_command` pehle verified=True deta
  tha, step command bante hi done dikhta tha. Ab `waiting_external`
  (ai planner/workflow, backend handlers/service, migration
  `a2b3c4d5e6f8`); report par hi done, fail/expired par failed +
  dependents cancelled, expiry read par bhi sach. Dependent browser
  steps sequential hue — report ke baad resume par agla command.
- **Feedback/knowledge UI:** "Sahi tha/Galat tha" + correction, aur
  "Apne data me khojo" source ke saath; consent band par call hi nahi.

**Numbers (asal chalaye):** ai **877 pass**, backend **446 pass/8
skip**, frontend **291 pass**, kul 1614 pass 0 fail; eval 155/155
(fake-provider pipeline); teeno builds pass, lint 0 error; alembic
head `a2b3c4d5e6f8` check clean; OpenAPI drift zero. Live
model/site/Maps/mic **NOT VERIFIED**. Bacha: email/booking provider
asli account se live, anonymous auth default par faisla, scroll_up/
down/review_verdict workflow handler (brain actions se seedha chalte
hain), push Yash ke bolne par.

## 14. Unique round (2026-12-25) — review trust, price guardian, generic form saathi

**Kyun:** OpenAI Atlas/shopping-research ke baad Saarthi ki alag
pehchan (Hinglish voice-first Bharat, white-box, all-in-one,
grounded imaandaari) ko gehra karna tha, copy nahi. Ye Yash ka main
personal/resume project hai — chhoti galti bhi bardasht nahi, isliye
har feature security + authentication + production-readiness +
end-to-end testing ke saath bana.

**Kya bana, kahan hai:**
- `ai/src/shopping_ai/review_trust.py` — duplicate/near-duplicate,
  ek-din bheed, rating-text bemel, verified-nahi sanket; certainty
  `shak`/`pakka_sanket`, ilzaam kabhi nahi, evidence masked, data
  kam par score None.
- `ai/src/shopping_ai/price_guardian.py` — history se trend/salah
  (`abhi_lo`/`ruko`/`soch_kar`/`data_kam`), nakli discount sanket
  tareekh-keemat saboot ke saath.
- `ai/src/shopping_ai/study.py` + `form_saathi.py` — generic
  on-the-spot study→plan→act→verify→remember; form fields jo bhi
  hon, Hinglish sawaal, suna-confirm-bhara chakkar, correction par
  wahi field, submit sirf explicit confirmation par ready.
- Backend `routers/unique.py`, `services/unique_service.py`,
  migration `f3a4b5c6d7e8` — auth + owner-scope, form jawab
  encryption at rest, masked response, privacy export/erasure/
  retention jude, health me unique block.
- Frontend `UniqueSaarthiPanel.tsx`, `utils/formChakkar.ts`,
  `pageActions.ts` read/fill form — page ke fields khud padhna,
  haan par bhar kar verify, password/OTP kabhi nahi, PII masked,
  brain intent (`review_trust`/`price_guardian`/`form_help`) se
  sahi panel, rules fallback phrase pehchan.

**Dikkat aur hal:** teen hisse parallel bane, isliye contract pehle
tay kiya aur frontend normalization tolerant rakha; backend adapter
ai core ke asal contract se juda. Form PII plain DB me rakhna
suraksha ke khilaf tha — encryption at rest + production fail-closed
key niyam laga. Trust me sabse bada khatra jhootha ilzaam tha —
certainty do hisso me rakhi aur chhote sample par score hi nahi
diya.

**Numbers (asal chalaye, integration ke baad dobara):** ai **925
pass**, backend **472 pass/8 skip**, frontend **307 pass** — kul
1704 pass 0 fail; eval 169/169 (14 naye case: trust 4, price 4,
form 6; fake-provider pipeline, live quality nahi); teeno builds
pass, lint 0 error; alembic check clean; OpenAPI drift zero. Do
anjaane form fixture ek-ek field bhare gaye, page par asal value
verify hui.

**Bacha:** live model/site/Maps/mic NOT VERIFIED; listing id
auto-fill; asal backend ke saath live click path; push Yash ke
bolne par.

## 15. Calendar round (2026-12-25) — reminder + bill/recharge (backend + AI)

**Kya bana:** `POST/GET/PATCH /v1/reminders`, `POST
/v1/reminders/{id}/delete`; `POST/GET/PATCH /v1/bills`, `POST
/v1/bills/{id}/mark-paid`, `POST /v1/bills/{id}/delete` — exact
contract (active/pending pehle samay/due kram me, delete/mark-paid
sirf `confirmed=true` par warna 409, dusre user ka 404, bina token
401, naive datetime 422). Tables `reminders`/`bills` (migration
`g4a5b6c7d8e9`, downgrade safe, health revision bump). Notification
existing `alert_notifications` me hi banti hai (kind
`reminder`/`bill_due`, title/body/source_id/dedupe_key; price-alert
shape check-constraint se pakka). Due worker `CalendarService.
process_due` maintenance job + AI worker dono se chalta hai: atomic
claim + dedupe unique index, ek due pal/bill cycle ki ek hi
notification; recurrence next pal aage (monthly anchor din: 31 Jan
-> 28 Feb -> 31 Mar), beete cycle ek notification me simat-te hain.
Bill due se 1 din pehle (aur overdue par ek baar) notification.
Recurring bill paid ho to wahi row agle cycle par (due_date aaj se
aage ki pehli cycle tareekh, status pending); one-time paid.
**Asli payment bilkul nahi** — mark-paid sirf record hai.

**AI:** `ai/src/shopping_ai/calendar_saathi.py` Hinglish samay
Asia/Calcutta me samajhta hai (kal/parso/har somvaar/har roz/har
mahine ki tareekh, subah/shaam/saadhe/aadhe ghante baad). Adhura/
uljha/galat samay ("kal 9 baje", "25 baje", beeta samay) par
clarification, andaza nahi. Brain skill `reminder`/`bill`, intent
`reminder_create/list`, `bill_create/query/mark_paid`, slots
(title/remind_at/recurrence/bill_name/kind/amount_inr/due_date),
complete proposal par `requires_confirmation` + "Maine suna ye,
sahi hai?" understood — frontend confirm karke API bulata hai.
Query me rakam/tareekh invent nahi (slot null, record se aayegi).
Emergency pehle barkarar; calendar deterministic route hai taaki
model samay/rakam na ghade. Backend brain contract/route/feedback/
workflow me naye route/slot jude.

**Chaar stambh:** security (owner-scope 404, StrictBool confirmed
gate, caps 100/100, check constraints), authentication (bearer
zaroori har raaste par), production-readiness (migration
up/down verified, OpenAPI regenerate + drift check, health me
calendar haalat bina secret, privacy export/erasure + terminal
retention me nayi tables), end-to-end testing (neeche numbers).

**Numbers (asal chalaye):** ai **933 pass** (925 + 8 naye),
backend **489 pass / 8 skip** (472 + 17 naye), frontend **330 pass** (307 + 23 naye), eval **187/187**
brain+rules (18 naye case: reminder 9, bill 8, emergency 1;
baseline 56/187; fake-provider pipeline, live model NOT VERIFIED).

**Bacha:** frontend panel ban gaya (ReminderBillPanel, bolkar confirmation flow); live model/
mic par calendar samajh NOT VERIFIED; push Yash ke bolne par.

## 16. Yatra round (2026-12-25) — train/flight/hotel plan, tulna, booking seema

**Kya bana:** `POST/GET /v1/travel/plans`, `GET
/v1/travel/plans/{id}`, `POST .../options`, `GET .../compare`,
`POST .../select`, `POST .../booking-intent`, `POST
.../booking-attempt`, `POST .../reminder-link`, `POST
.../expense-note`, `POST .../cancel` — exact contract (auth +
owner-scope, dusre ka 404, bina token 401; create/select/reminder/
expense/cancel sirf `confirmed=true` StrictBool par warna 409;
ateet ki travel_date 422; active plan cap). Table `travel_plans`
(migration `h5b6c7d8e9f1`, options JSONB adhiktam 30 check
constraint, reminder/bill SET NULL FK, confirm token ka sirf hash +
expiry). **Option ki backend id hoti hi nahi — options array ka
index hi pehchan hai**, pasand `selected_option` snapshot bankar
aati hai; select `{option_index, confirmed:true}` hai. Compare
index wale options + within/over-budget index + cheapest/fastest/
most_comfortable salah wajah ke saath + notes deta hai; jis mulya
(keemat/rating/samaya) ka capture data nahi, uski salah null hai —
invent kabhi nahi. Options frontend capture se aate hain (page par
jo likha wahi; source_url sirf https bina userinfo, text sanitize,
duplicate hatta hai, rating seema 0..5). **Asli booking/payment
bilkul nahi:** booking-intent `{}` summary + ek-baar ka confirm
token deta hai (`booking_execution:false, payment_execution:false`),
booking-attempt `{confirm_token}` sahi token par bhi imaandaar
`booked:false, status:not_configured` deta hai; bina/galat/expired/
dobara token 409. Reminder-link asal Reminder banata hai (yatra se
pehle ka pal backend tay karta hai, ek plan ka ek hi, dobara par
`created:false`), expense-note asal Bill record hai (rakam sirf
pasand option ki asal keemat ya null, jawab plan nahi bill record
hai). Health me travel block bina secret, privacy export/erasure +
retention me travel_plans jude.

**AI:** `ai/src/shopping_ai/travel_saathi.py` Hinglish yatra
Asia/Calcutta tareekh se samajhta hai (kal/parso/tareekh, wapsi,
log, raat, budget). Brain skill `travel`, intent `travel_search`,
slots (`travel_mode`/origin/destination/`travel_date`/`return_date`/
travellers/nights/`budget_inr`), complete proposal par
`dangerous_action=create_travel_plan` + `requires_confirmation` +
"Maine suna ye, sahi hai?" understood; adhura ho to clarification,
andaza nahi. Emergency pehle barkarar; travel deterministic route
hai taaki model tareekh/rakam na ghade.

**Frontend:** TravelPanel (plain naam, ek line maksad, har badlaav
summary + pakki haan se), page se options capture
(`captureTravelOptionsInPage`, keemat/samay page par na ho to null),
tulna salah wajah ke saath, pasand index se, booking summary pehle
dikhakar haan ke baad token se attempt, reminder/expense sirf
`confirmed:true` (samay/rakam backend tay karta hai, bharne ko kuch
nahi). Brain turn `route=travel`/`intent=travel_search` +
`travel_mode` slot se panel/confirmation raasta khulta hai; ek turn
ek hi raasta, workflow double-plan nahi banata.

**Integration jod (teen hisse milaye gaye):** frontend pehle
`option_id`/`remind_at`/`title`/`note`/`amount` bhejta tha — ab
backend exact contract par hai (select index se, booking token
flow, reminder/expense sirf confirmed, expense jawab bill record
normalize, compare index salah, pasand snapshot se index nikala
gaya; backend options ka kram/ginti normalize me kabhi nahi
badalta, ek row kharab ho to poora plan jawab kharab). Page ki
10-wali rating (8.4) aur http link backend seema se bahar hain —
null jate hain, scale badalkar nakli rating nahi banti, warna poora
options batch 422 par ruk jata. Backend brain me travel
route/slots/action calendar pattern par juda: `BrainSlotsRead` +
contract, `BrainRoute` literal, feedback route check constraint
(migration `i6c7d8e9f1a2`, health revision bump), workflow
skill/dangerous_action, synthetic intent + continuation flow +
route allowlist, backend-rules fallback me travel (reminder/bill ke
baad, shopping se pehle — "train ki yaad dila" reminder hi rahega).
`POST /v1/brain/route` "Delhi se Jaipur kal train dikhao" par
`route=travel, intent=travel_search`, slots bhare,
`requires_confirmation=true`; tareekh na ho to clarification aur
koi dangerous proposal nahi; emergency travel flow ke beech me bhi
pehle.

**Chaar stambh:** security (owner-scope 404, StrictBool confirmed
gate, ek-baar token hash-only, caps, check constraints, capture
sanitize), authentication (bearer zaroori har raaste par, frontend
chupke se naya account kabhi nahi banata), production-readiness
(migration up/down verified, OpenAPI regenerate + drift check,
health me travel haalat bina secret, privacy export/erasure +
terminal retention me nayi table), end-to-end testing (neeche
numbers).

**Numbers (asal chalaye, integration ke baad):** ai **958 pass**,
backend **508 pass / 8 skip**, frontend **344 pass** — kul **1810
pass 0 fail**; eval **203/203** brain+rules (baseline 57/203;
fake-provider pipeline, live model NOT VERIFIED); teeno builds
pass, lint 0 error (3 purani warnings, travel se nahi); alembic
head `i6c7d8e9f1a2` check clean + downgrade/upgrade cycle; OpenAPI
103 paths drift zero. Naye test: backend brain-route travel 6
(unit 5 + integration 1), frontend travel kul 14.

**Bacha:** live model/site/mic par yatra samajh aur asal backend ke
saath live click path NOT VERIFIED; asli booking/payment juda hi
nahi hai (`not_configured` hi sach hai); purana ruff error
(`calendar_saathi.py` unused `create_cue`) hata diya, ai tests
dobara 958 pass aur ruff saaf; push Yash ke bolne par.

## 17. Final brain + end-to-end hardening (2026-12-25 raat)

**Brain/eval:** 74 naye mushkil case (kul 277, version 5). Pehli run
fake 243/277, rules 244/277. Root causes: mana-wala clause positive
kaam hijack, do-kaam me dusra gayab, relative hawala galat ordinal,
negation idiom, recipient/category/budget correction, form/email/
calendar/travel ke ghumavdaar raaste. Sab fix ke baad **277/277**
fake+rules, baseline 67/277. Naya `ai/src/shopping_ai/learning.py`:
feedback signal + needs-review eval candidate + consent-gated memory
preference proposal, PII masked, `model_trained=false` hamesha.
`brain_reply_text()` suna/samjha/bacha dost-Hinglish me deta hai.

**Backend:** CORS PUT gayab tha (tool-context preflight rukta),
feedback learning loop khula tha (ab consent par correction preference
memory -> agli baar context; delete par learning memory bhi mit ti),
erasure reminders/bills/travel/email/appointment/audit/embeddings
chhod deta tha, stale knowledge embedding prune nahi hota tha,
password/OTP plain store ho sakta tha, AI endpoint par https/userinfo
jaanch nahi thi, creation caps gayab the — sab fix, 12 naye regression
tests. Backend **520 pass / 8 skip**.

**Frontend:** "haan jaldi bhej do" negation samjha jata tha, correction
me purana budget/site jeet-ta tha, form me boli tareekh fail hoti thi,
double-click race har confirm raaste par tha, panel ka bada hissa
English tha, aap/tum mix tha, keyboard focus dikhta nahi tha — sab fix,
10 naye audit tests. Frontend **354 pass**, builds teeno pass, lint
0 error / 3 purani warnings.

**AI numbers:** **951 pass / 13 skip** (964 collected me se; purana
"958" count isi hisaab se alag tha, asal observed yahi hai). Kul
**1825 pass, 0 fail**. Alembic head `i6c7d8e9f1a2`, OpenAPI drift zero.
Live Gemini/Ollama/site/mic/Docker NOT VERIFIED; do-kaam compound me
dusra kaam clarification se aage badhta hai, auto-queue nahi hota.

## 2026-12-26 — Brain samajh: sach pehle, daava baad me

**Dikkat:** User kuch aur kehta tha, system kuch aur samajhta tha. Root
causes mile: brain ke paas conversation history hi nahi thi; fake provider
rules + haath ke overrides tha, isliye 277/277 self-fulfilling tha;
compound ka dusra kaam gayab hota tha; goal/shart/mana structured nahi
the; band category list ke bahar ki cheez (water bottle, raincoat, wallet)
unknown ho jati thi; recipient/subject/symptom extraction kamzor thi;
backend `form` route missing tha; fuzzy spelling normalization kabhi
`sakta -> sasta` aur `banao -> batao` karke matlab badal deti thi.

**Kya banaya, kahan:** `ai/src/shopping_ai/brain.py` me structured
`goal/constraints/excluded_constraints/conditions/pending_tasks/
alternatives`, history resolution, compound pending queue, conditional
dangerous-action block, low-confidence clarification, open-vocabulary
category aur speech-act routes. `brain_eval.py` me history/multi-turn
scoring aur semantic slot equivalence (clothing~kurti, bill naam case,
symptom phrase). Backend `RouteRequest.history`, response me structured
fields, `form` route; frontend consent par recent 12 turns bhejta hai aur
structured fields normalize karta hai. Calendar/travel me ISO date, bill
naam/amount, reminder title, route/nights sudhar.

**Proof:** 550 naye independent cases. Diagnostic pehle **54/350**,
baad me fake **286/350**, rules **294/350**, multi-turn **54/60**.
Sealed holdout (ek baar, tuning nahi): fake **124/200**, rules **129/200**,
multi-turn **11/40** fake. Purana eval **277/277**. AI **970 pass**,
backend **520 pass / 8 skip**, frontend **354 pass**, teeno builds pass,
lint 0 error, OpenAPI drift zero.

**Bacha / imaandaari:** Sealed score kamzor hai. Rules ab bhi asal
ghumavdaar Hinglish aur multi-turn me galti karte hain. Asli model
(Gemini/Ollama) live NOT VERIFIED hai; wahi paraphrase/reference samajh
ka asal farak dega, lekin pehle usi holdout-style eval par proof chahiye.
Live site/mic/Docker bhi NOT VERIFIED. Commit/push nahi hua.

## 2026-12-26 (dusra round) — Model-first brain + clarification gate + nayi parakh

**Dikkat:** Pichla sach sealed rules 129/200, multi-turn 12/40 tha. Audit me
mila ki provider laga ho tab bhi calendar/travel/referential/review/form/
market deterministic rules model ko bypass karte the; clarification gate sirf
schema me tha (dangerous proposal bach jata tha); bina model ke ye baat
frontend tak saaf nahi jati thi; budget 0 par brain crash hota tha.

**Kya banaya:** Model-first dhaancha — asli model (Gemini/Ollama) primary
samajhdar, rules sirf labelled fallback, emergency deterministic pehle.
Ek central `apply_clarification_gate` har raaste par (ai, backend, frontend):
confidence kam/alternatives/shart/adhura slot/incoherence ho to kaam rukta
hai aur ek saaf sawaal jata hai — galat kaam se sawaal behtar. Guardrails:
negation ke khilaf ya bina-cue dangerous proposal reject/clarify, intent-slot
incoherence par sawaal, white-box me galat "samjha" nahi. Bina model ke har
jawab me `MODEL_NOT_CONFIGURED` label plain Hinglish me dikhta hai.
Live-model eval harness `ai/src/shopping_ai/brain_live_eval.py`: key lagte
hi wahi parakh asli model par chalegi; bina key imaandaari se rukta hai.

**Proof (nayi independent parakh, 500 cases, implementation padhe bina
banaye):** Diagnostic 300 pehle rules **43/300**, multi-turn **18/133**;
root-cause fix ke baad rules **300/300**, multi-turn **133/133**, fake
brain **278/300**. Sealed 200 sirf ek baar aakhir me chalaya, tuning nahi:
rules **194/200**, multi-turn **88/89**, fake brain **177/200**, baseline
**2/200**. Purani parakh **277/277**. AI **1006 pass / 13 skip**, frontend
**360 pass**, backend unit **89 pass / 8 skip** (11 errors sirf test-DB
fixture ke, DB is machine par nahi), teeno builds pass, lint 0 error,
ruff saaf, OpenAPI drift zero. Semantic slot barabari (case, bill suffix,
title ka "hai") diagnostic ke 56 cases me lagi — strict gin-ti 244/300
hoti, ye chhupaya nahi gaya.

**Bacha / imaandaari:** "Kabhi galat nahi karega" ka daava nahi hai.
Sealed cases ek hi generator ke template jaise pattern par bane hain, isliye
194/200 asal duniya ki samajh ka poora saboot nahi hai. Live Gemini/Ollama,
live site, asli mic/TTS, Docker deploy NOT VERIFIED. Asli kasauti key
lagakar live harness chalana hai. Commit/push nahi hua.

## 2026-12-26 shaam — Ready round: backend integration, screen sach, parakh-3

**Backend integration band hua:** Embedded PostgreSQL 16.2 par migrations
sahit poora backend suite **528 pass / 8 skip / 0 fail** (8 skip sirf
optional voice deps faster-whisper/numpy ke, DB ke nahi). 22 migrations,
single head `i6c7d8e9f1a2`, upgrade→downgrade→upgrade safal, alembic check
clean, pgvector 0.6.2 + 4 HNSW index, 36 tables, OpenAPI drift zero.
Auth/security negative tests 63 pass. Koi backend fix karna nahi pada.

**Screen ka jhooth hataya:** Web preview me nakli Google homepage/search
results ("About 1,420,000 results", invent stars) dikhte the — poora
hataya, imaandaar Hinglish welcome aaya (6 feature ek nazar me, seema
saaf). Dead English sidebar/buttons, nakli "Secure" badge (ab asal
https haalat), raw English status (ab Hinglish label), ~35 English
jawab/error Hinglish hue. Yatra chip gayab thi, jod di. Frontend
**368 pass**, lint 0 error / 2 purani warning, teeno builds pass.
Demo chakkar ke frontend kadam 8 naye test se bandhe (greeting, ledger,
form/hospital/email gate, reminder/bill/yatra seema, privacy/feedback).

**Brain parakh-3 (220 naye case, pehle seal, overlap 0):** Rules
**95/220 → 187/220**, multi-turn 39/80 → **72/80**, fake brain bhi
187/220. Asal galtiyan fix: rang ke inflected roop (kaale/kaali/neeli),
correction me purani value jeetna, negation-scope ulta ("mat kharido
sirf dikhao" → cart), emergency miss/false-positive, travel origin
kachra, multi-turn carry, shart pehchan. Bache 33 fail me ~28
convention ka takraav hai (negation/correction flag, dangerous-adhura,
clarification sakhti, reference) — ek pakki convention tay karna bacha.
AI suite **1014 pass / 13 skip**, purani parakh 277/277 barkarar,
diagnostic rules 300/300, holdout diagnostic rules 277/350 (market/
review paraphrase ab bhi kamzor).

**Docs sach se mile:** backend/frontend README ke purane numbers
(738/228/137, 645/199/105) hatakar 2026-12-26 ke asal numbers lage:
AI 1014 + backend 528 + frontend 368 = **1910 pass**.

**Bacha / imaandaari:** Live Gemini/Ollama, live site/Maps, asli
mic/TTS, Docker deploy, voice deps wale 8 test — NOT VERIFIED.
Fake score live model ka score nahi hai. Commit/push nahi hua.

## 2026-12-26 raat — Frontend/backend audit round (ai/ nahi chhua)

**Dikkat jo mili:** "Rakhi hui shopping jaankari mitao" ka label/confirm/
status asal erase scope se chhota tha — backend yaadein, feedback,
reminder, bill, yatra, email draft, doctor request, form/study aur
izaazat record bhi mitata hai, screen sirf shopping bolti thi. Web
preview khud ko "Desktop par chal raha hai" bolta tha, toolbar bina
page khule "Surakshit connection" dikhata tha aur refresh button web
me dead tha. ~40 English raw jawab bache the (App usage/erase status,
voice/browser-plan, electron/extension error, review filter, offline
fallback).

**Fix:** Erase ka naam "Rakhi hui saari jaankari mitao" aur confirm/
status me poora scope Hinglish me; web preview apni asal haalat bolta
hai, refresh web me band + wajah title me, secure daava sirf desktop
par; saare English raw jawab Hinglish hue. Backend me koi auth gap
nahi mila — naya negative matrix test bandha: bina token 28 niji
raaste 401, galat token 401, dusre user ka notification/session/
context 404 (data bacha), erase/account-delete bina pakki haan 422
(kuch nahi mita).

**Proof:** Backend embedded PostgreSQL 16.2 (pgvector 0.6.2) par
**534 pass / 8 skip / 0 fail** (528 + 6 naye; 8 skip sirf optional
voice deps), alembic single head `i6c7d8e9f1a2`, `alembic check`
clean, OpenAPI drift zero. Frontend **369 pass** (368 + 1 naya),
lint 0 error / 2 purani warning, web/extension/electron teeno builds
pass. Is round me AI suite nahi naapi gayi (dusra agent wahan hai),
isliye kul yog yahan nahi likha.

**Bacha / imaandaari:** Live Gemini/Ollama, live site/Maps, asli
mic/TTS, Docker deploy, voice deps wale 8 test — NOT VERIFIED.
Commit/push nahi hua.

### Brain convention + parakh-4 (2026-12-26 raat)
**Convention tay hui** (docs/AI-ARCHITECTURE.md me poori): aadhi mana aadhi
haan me negated=true ke saath haan wala kaam banta hai; direct "X nahi Y"
correction hai negated=false; bola gaya dangerous kaam slot adhura ho tab
bhi proposal record rehta hai lekin clarification+confirmation bina aage
nahi badhta; travel search read-only hai; optional pasand missing par
sawaal compulsory nahi. Is convention se parakh-3 187→211/220 (multi-turn
80/80), holdout diagnostic 277→298/350, lekin purani parakh 277→272/277
ghata — convention user ke liye hai, purane score ke liye jhuki nahi, ye
ghata jaan-boojh kar liya gaya. Market/review paraphrase parivaar mazboot
hua. AI tests 1041 pass.
**Parakh-4 sach:** independent generator ne system vocab nahi padha tha,
isliye expected naam intuitive the. Sealed file bina badle (SHA
e9b368bd…a8f7 pehle/baad ek) transparent normalization se ek baar chalaya:
sakht score rules/fake 16/220, baseline 7/220 — ye number brain ki asal
samajh nahi naapta, kyunki 110 slot expectation (91 case) system me hai hi
nahi aur dangerous/slot value ki convention generator se alag thi. Alag
naap: skill match 163/220, intent match 114/220, dono 110/220. Matlab
parakh-4 ka design kharab tha; agla sealed round generator ko vocab sheet
dekar banana hoga. Is score par tuning nahi ki gayi.

### Layman brain round (2026-12-27)
**Kya hua:** bill-vs-reminder priority fix ("yaad rakhna aur bill bana
do" ab bill_create), "paid mat dikhao" bill_mark_paid negated,
docter/apointment spelling par book_appointment gate, symptom phrase
jaisa bola waisa, kagaz/daftar form_help, "email mat bhejo sirf likh ke
dikhao" email_draft negated dangerous=None (pehle send proposal banta
tha), chitthi=email, multi-turn email recipient/subject carry aur
"draft badal do" par send nahi, dhanyavaad/alvida/shubh prabhat social,
joke/second/sikhao general_question, light->flight fuzzy bug band
(identity-protect + same pehle akshar), rukne ki jagah=hotel, hawai
jahaz=flight, gaon destination invent nahi. Model prompt me layman
hissa joda.
**Numbers:** holdout 298->326/350, parakh-3 211->215/220, purani
272/277. AI **1060 pass**, backend **534 pass/8 skip** (embedded
PostgreSQL, 8 skip voice deps), frontend **369 pass**, teeno builds
pass, lint 0 error/2 warning, ruff saaf, alembic single head
i6c7d8e9f1a2, OpenAPI drift zero.
**Parakh-5 sach:** sealed 240 layman case (vocab sheet ke saath bana,
SHA d9fbf650…faed4) ek baar chalaya: full **34/240**, skill+intent
**151/240**, emergency intent 8/20, social 5/20, multi-turn full 8/41.
Slot exactness aur slot-value convention sabse badi kamzori hai.
Sealed ke baad emergency/social aam-bhasha pattern jode, usi set par
dobara score nahi liya — nayi sealed parakh baaki hai. Live
Gemini/Ollama, live site/Maps, asli mic/TTS, Docker deploy NOT
VERIFIED. Commit/push nahi hua.

### Slot exactness + parakh-6 round (2026-12-27)
**Kya bana, kahan:** `BrainSlots` canonical validator (brain.py) — ek matlab
ke kai roop ek value: beti/daughter, khaansi/cough, kaali/black,
mummy/mother, brand Title, bill_name saaf, reminder_title lowercase,
shabd-rakam number. Slot-value convention sheet AI-ARCHITECTURE.md me
pakki likhi, model prompt me bhi wahi sheet. Devanagari transliterator
(brain.py) — Hindi script pehle Roman Hinglish banti hai, phir wahi brain.
Calendar/travel `_norm` ab normalize_hinglish use karta hai. Bus/taxi/cab
par travel_mode khaali + clarification, jhootha mode invent nahi. Form
clarification gate sirf tab jab form_kind saaf na ho ya user atka ho;
pehla field form_saathi flow poochhta hai (planner step barkarar).
Ambiguous reminder samay par proposal record + sawaal, remind_at khaali.
**Dikkat aur hal:** fuzzy spelling matlab badal raha tha (sakta->sasta,
khani->kahani) — identity-protect. Topic-switch "lag gaya" symptom wala
hissa kaat raha tha — hataya. Ruff duplicate dict key/set item mile —
saaf kiye, badle hue files par ruff clean.
**Proof:** parakh-5 diagnostic (sealed nahi, pehle dekha hua) full
45->126/240, skill+intent 171->231/240. Parakh-6 sealed ek baar: rules
full **100/240**, skill+intent **192/240**, fake 99/240, multi-turn
11/47 full. SHA pehle/baad ek (b64720c7...8008), case aasan/hataye nahi,
score par tuning nahi. 5 fail sirf remind_at naive-vs-aware format ke
hain (generator brief ki galti, imaandaari se likha). Purani eval
272->267/277 convention cost ke saath. AI **1070 pass**, backend **534
pass/8 skip** embedded PostgreSQL, frontend **369 pass**, kul 1973,
teeno builds pass, lint 0 error/2 purani warning, alembic single head
i6c7d8e9f1a2, OpenAPI drift zero.
**Baaki:** clarification/correction flag aur recipient slot sabse bade
fail hain; emergency recipient slot aur 3 emergency intent miss agla
kaam. Live Gemini/Ollama, live site/Maps, asli mic/TTS, Docker NOT
VERIFIED. Commit/push nahi hua.

### Emergency/recipient/correction convention round (2026-12-27 dusra hissa)
**Kya hua:** Parakh-6 ki category jaankari par kaam (sealed case padhe
nahi, un par tuning nahi, parakh-6 dobara nahi chalaya).
(1) Emergency haalat se: khud ko chot/nuksan, marne/jeene ki layman
baat, zyada dawai/goliyan/poori strip kha lena, seene ki jalan/bojh
ke saath dard, gas ki badbu/LPG/cylinder leak (`intents.py`
`detect_emergency`). Jhoothi emergency band: pet ki halki
gas/acidity aur seene ki halki jalan bina dard `doctor_advice`,
khoon test/jaanch `doctor_advice`, "mar gaya" hansi-mazak
`general_question`, current ka bill/phone girna/ek dawai emergency
nahi. Emergency me jisko hua hai wo `recipient` slot me (rishta
canonical English, proper naam Title case, saaf na ho to khaali);
clarification gate ab symptom+recipient rakhta hai, pehle recipient
kaat deta tha.
(2) Clarification/correction convention pakki likhi
(AI-ARCHITECTURE.md naya section + model prompt ek jaisi): sawaal
compulsory jab maksad/category saaf na ho, required slot
missing/uljha ho, reference pakka na ho, do matlab barabar hon;
optional pasand (budget/rang/brand, travel search tareekh) missing
par sawaal nahi; emergency/mana kaam par kami ka sawaal nahi. Gift
hai par cheez saaf nahi to sawaal compulsory (code pehle ye branch
kabhi pahunchta hi nahi tha). Aadhi-baat correction: "dhai
hazaar... nahi paanch hazaar", "kal... nahi parso", "neela wala...
nahi kaala wala", "priya ko... nahi sneha ko" — correction=true,
nayi value jeet-ti hai (shabd-rakam me bhi aakhiri rakam);
"...nahi rehne do/ruko" correction nahi.
(3) Recipient layman roop: pati/shohar=husband, amma=mother,
abbu=father, didi=sister, bhaiya=brother, bete=son, chacha/mama=
uncle, bua/mami=aunt; "meri beti ke liye", "papa ko bhejna hai"
(ab email_send proposal, pehle draft banta tha), "sir ko mail",
"Sneha ke liye gift" proper naam, "dada ji ko khaansi". Sambodhan
("bhaiya, daudne ke liye jute") recipient nahi. Invent kabhi nahi:
"kisi ko mail bhej do" recipient khaali + proposal + sawaal.
**Proof (asal chalaye):** naye unit test 82 pass
(`ai/tests/test_brain_emergency_recipient_correction.py`,
positive+negative teeno hisso ke). AI suite 1070 -> **1152 pass,
0 fail**. Purani eval pehle/baad ek jaise, koi regression nahi:
hinglish_brain_cases brain/rules **267/277** dono baar, parakh-3
**209/220** dono baar (multi-turn 79/80), holdout diagnostic brain
**293/350**, rules **305/350** dono baar. Ruff badli files par
saaf. Backend/frontend chhua nahi gaya, isliye unke test dobara
nahi chalaye. Parakh-6 dobara nahi chalaya; final score coordinator
parakh-7 se jodega, yahan daava nahi.
**Baaki imaandaari se:** purani eval par score nahi badha — sudhaar
un haalaton me hai jo purani eval me kam hain; asal parakh parakh-7
aur live model eval hai. Clarification/correction ke baaki roop
(multi-turn, compound) ab bhi kamzor ho sakte hain. Live
Gemini/Ollama, live site/Maps, asli mic/TTS, Docker NOT VERIFIED.
Commit/push nahi hua.

## 2026-12-27 dusra hissa — parakh-7 sealed sach

Sudhaar: emergency haalat-pehchan (khud ko nuksan, zyada dawai,
seene ki jalan/bojh+dard, gas ki badbu), emergency recipient slot
(clarification gate ab symptom+recipient rakhta hai), aadhi-baat
correction ("dhai hazaar... nahi paanch hazaar"), recipient layman
roop (amma/abbu/didi/bhaiya/uncle/aunt, proper naam, sambodhan
recipient nahi), clarification convention docs+model prompt me ek
jaisi. 82 naye test. Parakh-6 case padhe nahi, dobara chalaya nahi.

Parakh-7 sealed (240 case, SHA ed323da3...a7c04, ek baar): rules
full 103/240, skill+intent 174/240, fake full 99/240; emergency
miss 0, jhoothi emergency 1 ("dard bilkul nahi" wali negation).
Bade fail: intent 61, clarification 50, skill 40, dangerous 21,
symptom 19, recipient 16. Sach: clarification aur intent pehchan
ab bhi sabse kamzor; "ban gaya" nahi bola jayega. Agla asal kadam
live model eval hai, rules ko aur bada karna nahi.

Verification: AI 1152, backend 534 pass/8 skip, frontend 369 —
kul 2055 pass 0 fail; builds teeno pass; lint 0 error; alembic
check clean; OpenAPI drift zero. Live model/site/mic/Docker
NOT VERIFIED. Commit/push nahi.

## 2026-12-28 — Gemini/Inworld/ElevenLabs awaaz, provider-agnostic

- STT/TTS/LLM teeno provider-agnostic: `STT_PROVIDER`,
  `TTS_PROVIDER`, `LLM_PROVIDER` sirf `.env` se. Abhi primary Gemini
  teeno me (Inworld credits nahi, optional adapter ready; ElevenLabs
  adapter ready, key+voice id aate hi naam badal kar lag jayega).
- Gemini speech adapter `ai/src/shopping_ai/providers/gemini_speech.py`:
  STT inline audio + shabd-dar-shabd Hinglish Roman prompt, confidence
  nakli nahi (null); TTS AUDIO modality, PCM ko WAV me lapeta, galat
  rate/adhura jawab imaandaar error. Key sirf header me.
- Frontend: transcript confirm gate ("Maine ye suna", sudhar sakte
  ho, confirm bina brain ko nahi jata), "Bolna roko" button, awaaz
  ki haalat plain Hinglish me, confidence null = uplabdh nahi.
- Brain payload me Asia/Kolkata ki aaj ki tareekh + weekday jata hai
  (bina tareekh model kal/parso invent karta tha, reminder 0/4 ki
  jad). Prompt me intent naam convention (shopping=requirements,
  skill=social) aur slot canonical misaalein.
- Model default `gemini-3.5-flash-lite` (2.5-flash naye users ke liye
  band). Live eval sach: full 17/48, rules 18/48 — model abhi rules
  se aage nahi. Free tier 15/min pacing speech + live eval dono me.
- Speech-to-speech (STS) jaanch: direct STS (Gemini Live) tez hai
  (~0.8s vs pipeline ~1.4s) par beech ka transcript/samajh aur
  confirmation gate kamzor padta hai. Vaani white-box hai — suna,
  samjha, confirm, phir kaam — isliye pipeline (STT→brain→TTS)
  primary rahegi; STS baad me optional raasta ho sakta hai.
- Live Gemini/ElevenLabs/Inworld STT/TTS, asli mic NOT VERIFIED —
  sab fake provider/transport proof hai. Commit/push nahi.

## 2026-12-28 raat — live working state ki taraf asal chakkar

- Backend asal me uthaya: embedded PostgreSQL par alembic upgrade
  head safal, uvicorn 127.0.0.1:8000, /health 200 (mock imaandaari se
  labelled rules_only_demo), /health/ready ready. Frontend build
  safal, vite preview 127.0.0.1:5173 par 200, title "Saarthi —
  bolke kaam karne wala saathi". Browser screenshot is machine par
  uplabdh nahi, screen proof HTTP + build ka hai.
- Demo chakkar API par asal user jaise: register 201, phir brain
  route 8 turns — shopping requirements (watch/black/10000 sahi),
  reminder_create (2026-12-29T09:00+05:30 sahi), bill_query
  (rakam invent nahi), travel_search (Delhi→Jaipur train
  2026-12-29), form_help clarification, emergency pehle. Bina
  token brain/reminders 401.
- Ek bug mila: correction "nahi, metal wali chahiye" par category
  watch ki jagah metal ban gaya — material slot nahi hai, agla fix.
  Greeting "Hi Vaani" unknown + clarification aaya, dost-greeting
  intent kamzor hai.
- Awaaz live PASS: Gemini TTS gemini-2.5-flash-preview-tts (naam
  sahi confirm) se Hinglish greeting WAV bana (184,890 bytes,
  3.851s, voice-test/vaani-greeting.wav), usi ko Gemini STT
  gemini-3.5-flash-lite ne suna: "Hi, main Vani hoon. Batau, aaj
  kya karna hai?" — matlab sahi, spelling farq sirf.
- Tests asal chalaye: AI 1207 pass, backend 550 pass/8 skip
  (embedded PostgreSQL vaani_test, safety check _test naam maangta
  hai), frontend 378 pass, lint 0 error/2 warning.
- Docker is machine par nahi hai — compose files YAML parse safal
  (database/migrate/api/worker), lekin docker build/up NOT
  VERIFIED. Server .env me key Yash secure entry se dalega.
- Abhi bhi NOT VERIFIED: asli mic, live website shopping, server
  deploy/live link, Docker. "Working state aa gaya" abhi nahi.

## 2026-12-28 raat dusra hissa — material/greeting bug + live sudhaar

- Bug 1 root-cause: material slot tha hi nahi, `_open_category`
  "metal wali chahiye" se metal ko category bana deta tha. Ab
  `BrainSlots.material` (metal/leather/plastic/steel/cotton/silk/
  wood/glass/rubber/gold/silver aadi, chamda=leather) alag slot hai;
  rules material pehchante hain, mana wala material nahi jeet-ta
  ("leather nahi, plastic wala" -> plastic), category history se
  rehti hai (watch/shoes), correction=true. Sirf material bola ho
  aur cheez saaf na ho to category khaali + clarification, invent
  nahi. Schema guardrail: model category=metal de to material slot
  me chala jata hai, category khaali. Backend `BrainSlotsRead` +
  contract aur frontend type/chip/label me material pass-through.
- Bug 2 root-cause: `social_kind` sirf saarthi/bhai sambodhan
  jaanta tha, Vaani naam nahi. Ab Hi/hello/namaste/hey Vaani (vani
  bhi) social/greeting, clarification nahi. Greeting ke saath asal
  kaam ("Hi Vaani, jute chahiye") kaam jeet-ta hai. Social
  convention pakki: salaam/haal=greeting, pehchan/madad=help,
  dhanyavaad-kaam-ho-gaya/mausam aam baat=social/general_question
  (schema me ye jodi ab valid hai), jaankari sawaal=general/
  general_question.
- Live ladai prompt+convention dono se: prompt me DANGEROUS
  PROPOSAL TABLE, RECIPIENT SLOT, MATERIAL SLOT, social/multi-turn
  intent naam (select_variant, dusra wala dikhao=product_question
  ordinal, kholo=open_offer, tareekh correction). Code convention:
  email_send/reminder_create proposal model chhod de to cue hone
  par gate wapas banata hai (mana/shart/alternatives/kam
  confidence/bina-cue par kabhi nahi); complete travel
  (route+mode+tareekh ya hotel destination+tareekh+nights) par
  create_travel_plan; doctor appointment me samay-sawaal ya
  symptom+din saaf ho to book_appointment proposal (confirmation
  bina execute kabhi nahi); recipient gayab repair (sir/manager/
  papa=father, sambodhan recipient nahi, invent nahi); slot
  canonical (earphones=earbuds, frock=clothing, achha
  camera=camera, toothache=tooth pain, salary slip/janamdin
  badhai subject, papa ko phone title, gulaabi=pink, recurrence
  default none); emergency symptom behosh=unconscious, gas
  badbu=gas leak.
- Live parakh wahi 48-case set (parakh-7 12 category x pehle 4),
  model gemini-3.5-flash-lite, pacing 12/min (5s), surrogate key,
  value kahin nahi. Do full run hue: pehla fix-round ke baad
  **34/48 full, 48/48 skill+intent** (rules 29/48, 44/48), phir
  doctor/recurrence chhota fix karke dusra **36/48 full, 48/48
  skill+intent**; rules wahi 48 par **30/48 full, 44/48
  skill+intent**. Pichla rerun live 18/48, rules 18/48 tha.
  Sirf-model 42 case: 31/42 full, 42/42 skill+intent; emergency
  4/4 (deterministic rules), social 4/4, multi-turn 2/4 full
  4/4 skill+intent, fallback 2 (MODEL_INVALID_OUTPUT).
- Bache 12 fail: 8 sirf purani date-anchor se (expected
  2026-12-27 par bandhi, model/rules ki tareekh aaj ke hisaab se
  sahi); date +1 din shift diagnostic live **43/48**, rules
  **37/48** (official score upar wala hi hai). Baaki: reference
  "dusra wala" banam ordinal schema takraav 1, negated flag 2
  (train mat/flight, mail bhejna mat), correction par
  colour/budget slot + clarification 1.
- Kharcha/limit: dono run milakar 107 HTTP call (88x200, 18x503,
  1x429, wait-retry se sambhle), prompt token 5,48,908, output
  24,066, kul 5,72,974 token. Free tier, Rs 0. Limit 15/min;
  12/min pacing par bhi ek 429 aaya, retry se sambhla. Prompt
  bada hua hai (~6,240 prompt token/safal call, pehle ~5,070) —
  paid tier par ye kharcha badhega, ye sach hai.
- Commit/push nahi hua. Asli mic, live website shopping, server
  deploy, Docker NOT VERIFIED.
- Tests asal chalaye: naye regression test 41 pass
  (`ai/tests/test_brain_material_greeting_live_conventions.py`,
  positive+negative), AI suite **1248 pass, 0 fail**, frontend
  **378 pass**, frontend `tsc -b` saaf, ruff badli AI files par
  saaf. Purani hinglish eval brain/rules **266/277** dono
  (pehle 267 likha tha; ek case nayi convention se takrata hai,
  exact-score test imaandaari se update). Backend suite is round
  me dobara nahi chalayi (sirf schema pass-through chhua, import
  + contract check chalaya).

## 2026-12-28 raat — coupon/email Outlook/competitor/memory round

- Email: gmail/outlook SMTP preset + microsoft_graph OAuth adapter,
  config se provider badalta hai. Sender confirmation compulsory:
  Gmail ya Outlook + kaun si id, draft par bandha, mismatch par
  409, workflow bhi band. Sick leave flow dono provider par ek
  jaisa: suna/samjha -> draft preview -> sender confirm -> pakki
  haan -> send, message id/202 accept saboot, nakli sent kabhi nahi.
- Coupon saathi, browser policy (per-site permission, financial/
  purchase confirm, page injection screening), buyer guide
  (clarifying sawaal, top picks wajah, not-interested/more-like-this).
- Competitor checklist `docs/COMPETITOR-PARITY.md`: Anthropic +
  ChatGPT Atlas/shopping ke item, Vaani haal, bacha wajah ke saath.
- Memory greeting endpoint: pehchan sirf asal yaad se, consent
  band to aam greeting.
- Migration `j7d8e9f1a2b3` (email provider constraint + sender
  columns), OpenAPI contract regenerate + check up-to-date.
- Live Outlook/Gmail/website/mic/deploy NOT VERIFIED.

### Isi round ke exact proof (2026-12-28 raat, dusra hissa)

- Coupon: AI `test_coupon_saathi.py` 27/27, price-guardian +
  review-trust ke saath 50/50; backend route
  `POST /v1/unique/coupon-analysis` 6/6 (401, validation, cap+
  cashback hisaab, min-order fail, expired/shak, core-absent 503),
  unique regression 26/26; frontend coupon 7/7. Apply sirf
  `HAAN COUPON LAGAO` exact phrase ke baad code dikhta hai,
  payment kabhi nahi. Page-capture se coupon auto-bharna
  (`capturedCoupons` prop ready) abhi wiring baaki hai.
- Outlook/Graph: unit 26/26 fake transport par (token cache,
  401 retry, 403/429/5xx imaandaar fail, secret leak nahi,
  config fail-closed, wahi EmailMessage sab provider par).
  Graph 202 par message id invent nahi hota, note record me
  persist hota hai. Live Outlook/Gmail NOT VERIFIED.
- Demo chakkar backend 7/7 embedded PostgreSQL par: sick-leave
  email gate+idempotent send, bina provider imaandaar stub,
  hospital booking confirmation id, hotel imaandaar seema
  (payment kabhi nahi), reminder notification dohra nahi,
  auth 401/404. Poora backend suite us samay 590 pass /
  2 fail / 8 skip tha; 2 fail ki jad health
  `required_revision` purana tha, ab `j7d8e9f1a2b3` par bump
  karke band kiya. Frontend is hissa ke baad 395/395, tsc saaf.
- Ek sach: is round ke beech parallel kaam se poora tree ek
  commit (`e3771e9`) me chala gaya, push nahi hua.

## 2026-12-28 raat — parity hissa 3: grocery/recipe cart (C9) + multi-tab (A3)

- Grocery/recipe saathi `ai/src/shopping_ai/grocery_saathi.py`:
  Hinglish me dish bolo ("biryani banani hai 4 logo ke liye") ->
  samagri list, logo ke hisaab se matra ka hisaab (base recipe se
  guna, gram/piece/chammach ki samajhdar rounding; matra andaza hai
  ye white-box me saaf). 9 dish: veg/chicken biryani, dal tadka,
  paneer butter masala, chole, rajma, aloo paratha, khichdi, poha.
  Jo ghar me hai wo list se hatta hai — aadhi matra ("100 gram
  chawal ghar me hai") par bachi hui matra hi list me rehti hai;
  "chawal nahi hai" ghar-me-hai nahi banta; dish ke naam wala shabd
  ("chicken biryani" ka chicken) ghar-me-hai nahi gina jata.
  Allergy/"mat dalna" wali cheez wajah ke saath hatti hai, veg bola
  to chicken biryani veg ban jati hai. Dish/servings adhura ho to
  sawaal, guess kabhi nahi; servings hadd 1-50.
- Page saboot: `match_page_offers` sirf title + asal number keemat
  + source URL wale offer ginta hai, har cheez ka sabse sasta
  saboot wala option; jo page par nahi mila wo "nahi mila" rehta
  hai, keemat invent kabhi nahi, kul rakam adhuri ho to adhuri
  boli jati hai. Cart proposal hamesha `requires_confirmation`,
  `executed=False`; "order kar do" par bhi purchase propose nahi
  hota, checkout user khud karega.
- Brain routing: naya intent `grocery_recipe` (skill=shopping),
  slots dish/servings/have_at_home/excluded_ingredients — ai
  `BrainSlots`, backend `BrainSlotsRead` mirror, clarification
  gate me grocery slots + sirf `add_to_cart` dangerous mel
  (purchase is intent se kabhi nahi), model prompt me niyam,
  `BasicInterpreter` bhi pehchanta hai. Emergency hamesha pehle
  (test proof). Eval me 10 grocery case jude: kul 287, brain/rules
  276/287 (naye 10/10), baseline 71. Fake provider score hai,
  live model NOT VERIFIED.
- Multi-tab `frontend/src/utils/multiTab.ts`: tab list, har kaam
  pakke tab+document+URL se bandha, kaam sirf saamne wale tab par
  shuru, tab badalkar bacha kaam usi tab par resume (document
  badla ho to imaandaar fail), tab band ho to chal raha/bacha kaam
  failed + us tab ka data saaf, dusre tab ka result/data galat
  jagah kabhi nahi, white-box lines (kitne tab, kaun sa saamne,
  kis par kaun sa kaam). Wiring: extension worker `tabs`/`tabWork`
  action + sidepanel `tabWork`, Electron `browser:tab-work` IPC +
  preload; asal tab badalna maujooda guarded navigation se hi
  hota hai, haalat-likhne se "tab badal gaya" jhooth nahi bolta.
  Chrome tab-group wala hissa abhi nahi bana.
- Exact proof: ai grocery 14/14; grocery+browser-policy+unique-
  routing+contracts 64/64; brain 23/23; eval 276/287 brain+rules,
  baseline 71; frontend multiTab 9/9 (extension worker fixture
  samet), extension+multiTab+browserConversation+navigation 93/93;
  frontend tsc saaf, extension tsc saaf, Electron build saaf.
  Live dukaan page, live browser/Electron, live model — teeno
  NOT VERIFIED.

## 2026-12-28 raat teesra hissa — backend suite band + demo chakkar asal system par

- Backend full suite embedded PostgreSQL 16.2 (`vaani_test`, `_test`
  safety, migrations sahit) par band: pehle **546 pass / 4 fail /
  8 skip** — 4 fail ek hi jad: material slot schema me aaya par
  `backend/tests/unit/test_brain_route.py` ka `_SLOT_KEYS` contract
  purana tha. Backend test contract me material joda, OpenAPI
  contract regenerate (material + gmail/outlook/microsoft_graph
  enum drift bhi band), phir **550 pass / 8 skip / 0 fail**.
  Parallel round ke naye integration/parity/grocery kaam ke baad
  final ek saaf run **615 pass / 8 skip / 0 fail** (8 skip sirf
  optional voice deps). Raaste me do aur wahi-jad fix: readiness
  `required_revision` nayi migration `k8e9f0a1b2c3` par bump, aur
  recipe slots (dish/servings/have_at_home/excluded_ingredients)
  test contract me jode. OpenAPI drift final check up-to-date.
  Brain code nahi chhua gaya.
- Demo chakkar ki asal dikkat mili: venv me `shopping_ai` purana
  non-editable snapshot installed tha, isliye API par greeting
  unknown + clarification aur correction me category=metal aa raha
  tha — brain fix repo me tha, chalte system me nahi. `pip install
  -e ./ai` (editable) ke baad asal chakkar saaf: backend uvicorn
  127.0.0.1:8000 (alembic upgrade head, /health 200 imaandaari se
  `rules_only_demo` mock labelled, /health/ready 200), frontend
  vite preview 127.0.0.1:5173 200. Register 201, phir 8 turns:
  "Hi Vaani" greeting (clarification nahi), ghadi watch/black/
  10000, "nahi, metal wali chahiye" correction=true category=watch
  + material=metal, form_help clarification, reminder_create
  2026-12-29T09:00+05:30, bill_query rakam invent nahi,
  travel_search Delhi→Jaipur train 2026-12-29, emergency pehle
  112. Bina token brain/route aur notifications dono 401.
  Browser screenshot is machine par uplabdh nahi — screen proof
  HTTP + build ka hai, nakli screen proof nahi banaya.
- Frontend: **378 pass / 0 fail**, lint **0 error / 2 purani
  warning** (79 files), web + extension + electron teeno builds
  pass.
- Dhyaan: backend install (`pip install -e ./backend`) ai ko
  non-editable snapshot bana deta hai; dev/demo se pehle
  `pip install -e ./ai --no-deps` dobara lagana zaroori hai,
  warna purana brain chalta hai aur test/demo jhooth bolte hain.
- NOT VERIFIED: live Gemini/Ollama model (demo rules_only tha),
  asli mic/TTS, live website shopping, server deploy, Docker,
  browser screen. Commit/push nahi hua, key kahin nahi.

## 2026-12-28 raat — parity integration: teen hisse jode, poori jaanch

- **Site permission screen backend se judi (A4):**
  `SitePermissionsPanel` ab `GET/PUT /v1/site-permissions`,
  `POST /v1/site-permissions/check` aur pakki haan par
  `POST /{id}/delete` chalata hai. Sirf maujooda token
  (`apiClient` ka `privacyJson` raasta, `bootstrapAuth` bilkul
  nahi) — naya anonymous account banakar nakli save kabhi nahi.
  Backend/account na mile to imaandaar local label ke saath isi
  screen ki yaad par rehta hai; server mode me save fail ho to
  purani list waisi rehti hai, chupke se local nahi banta.
  Local se server judne par screen wale niyam gayab hone ki baat
  status me saaf boli jati hai. Paiso wali site par allow ke baad
  bhi pakki haan, password/OTP kabhi nahi.
- **Shortcut + schedule screen (A7/A6):** naya
  `ShortcutSchedulePanel` Saarthi screen par hai — save kiya kaam
  banana (naam + bolne wali line + kaam + kism, intent tay mel se),
  "Abhi chalao", hatana pakki haan par; samay wala kaam banana
  (ek baar/roz/hafte), rokna/phir chalu, band karna pakki haan
  par. Chuna samay Bharat ka samay (Asia/Kolkata) mana jata hai,
  device ki ghadi jo bhi ho; beet chuka/galat samay save nahi
  hota. Backend na mile to imaandaar offline note, nakli list
  kabhi nahi. Emergency/social skill screen se nahi bante
  (emergency turant wala hai, social ka pakka intent tay nahi) —
  API par hain, chhupaya nahi. Khatarnak kadam dobara chalane/
  samay aane par bhi confirmation gate par rukta hai.
- **Contract jaanch:** `frontend/src/types/parity.ts` backend
  jawab normalize karta hai; gadbad jawab screen par nahi jata,
  imaandaar fail bolta hai. Delete/cancel par pakki haan na ho to
  request bheji hi nahi jati (frontend aur backend dono gate).
- **Grocery pehchan ki do jad theek:** (1) "cart me dal do" ka
  dal kriya hai, dal tadka dish nahi — earbuds cart me dalna
  grocery ban raha tha, ab dish khojne se pehle cart kriya hat ti
  hai. (2) "draft banao"/"list banao" me banane wala shabd akela
  recipe nahi banta — bina dish ke recipe/samagri/khana
  banana/grocery/rashan/kirana ka pakka sanket chahiye. Regression
  test juda; asal dal/khana wali baat ab bhi pakdi jati hai.
- **Exact proof (khud chalakar, 2026-12-28 raat):** ai
  **1302 pass / 0 fail**; backend **615 pass / 8 skip / 0 fail**
  embedded PostgreSQL (`vaani_test`) par, parity backend 23/23
  samet; frontend **409 pass / 0 fail**, parity 15/15 + multiTab
  9/9 samet. Kul **2326 pass, 8 skip, 0 fail**. Web + extension +
  electron teeno builds pass, electron tsc saaf. Frontend lint
  0 error / 3 purani warning. `ruff check ai` saaf (3 purani
  galti theek ki); `ruff format --check ai` me 17 file ab bhi
  unformatted hain — ye drift HEAD (`e3771e9`) me pehle se hai,
  is round ki parity files format kar di hain, baaki 17 ki
  formatting churn jaan-boojh kar nahi ki. OpenAPI drift check
  saaf (`contracts/openapi.json` up to date, parity ke 12 raaste
  samet). Alembic: head `k8e9f0a1b2c3`, `alembic check` saaf,
  parity migration downgrade (`j7d8e9f1a2b3`) karke upgrade head
  wapas proof.
- **NOT VERIFIED:** live server deploy, asli browser/Electron
  multi-tab + tab-group, live dukaan page grocery/cart, asli
  mic/TTS, worker ka samay par asal chalana. Buyer-guide pasand
  ("Pasand nahi"/"Aisa aur") abhi sirf screen par hai, server par
  save nahi hoti. Commit/push nahi hua, key kahin nahi.

## 2026-12-29 — Brain ka khula jawab (general sawaal ka samjhaya jawab)

Audit me mila tha: general sawaal par sirf "samajh gaya, ye aam
sawaal hai" milta tha, jawab banta hi nahi tha. Yash ne pehle yehi
uthaya. Ab:

- **Raasta:** `ai/src/shopping_ai/open_answer.py` — `OpenAnswer`
  contract (answer/kind/needs_fresh_info/disclaimer/follow_up),
  `OPEN_ANSWER_PROMPT`, deterministic guard, rules hisaab.
  Provider par `answer_open()` dono jagah: ChatProvider (Gemini
  chat/Ollama) aur GeminiProvider (SDK) — provider lock-in nahi.
- **Kab chalta hai:** sirf skill=general + intent=general_question,
  clarification/negation/pending kaam na ho, kaam wala flow chal na
  raha ho. Shopping/email/form/reminder/emergency is raaste ko
  kabhi nahi chhoote (backend test proof). Jawab brain route ke
  jawab me `answer/answer_kind/answer_source/answer_disclaimer/
  needs_fresh_info` bankar aata hai; screen par suna/samjha ke baad
  jawab + "kisne jawab diya" label (model/rules/rules_fallback).
- **Imaandaari:** taaza khabar/keemat/mausam/score wala sawaal guard
  se model ko jata hi nahi — "live source juda nahi hai" imaandaar
  jawab, number invent kabhi nahi. Medical dose/diagnosis aur case
  ki pakki salah par seema wala jawab + doctor/vakil disclaimer;
  aam medical/legal jaankari par disclaimer apne aap judta hai.
  Model fail ho to rules jawab `rules_fallback` label ke saath;
  model hi na ho to hisaab rules se asal me hota hai (safe
  arithmetic, percent/guna/ghata/bhaag step ke saath), baaki par
  saaf "model juda nahi hai" — nakli jawab kabhi nahi.
- **Tone (Yash ka order):** normal, sabke hisaab se. "bhai/yaar"
  sambodhan jawab me kabhi nahi — OpenAnswer schema validator
  rokta hai, brain prompt aur social converse prompt me bhi niyam
  pakka hai, purana ek "bhai" wala understood theek kiya. Test
  proof teeno layer par hai.
- **Live proof (2026-12-29, gemini-3.5-flash-lite, paced):** 3/3
  asal sawaal — percent hisaab step ke saath (45 sahi), Python loop
  example ke saath, photosynthesis aasan shabdon me. Teeno jawab
  OpenAnswer schema se validate hue, tone saaf, kind sahi
  (calculation/explanation/explanation). Ek 503 high-demand aaya,
  retry par chala. Dhyaan: live proof connector helper se chhote
  prompt par hai; asal product raaste me poora prompt + bandha
  schema jata hai, server `.env` key ke saath woh raasta abhi
  NOT VERIFIED hai.
- **Exact proof (khud chalakar):** ai **1311 pass / 0 fail**
  (naye open-answer 9 samet; pehle run me 7 cli fail environment ke
  the — package editable install na hone se subprocess ko module
  nahi mila, install ke baad 16/16 pass); backend unit **135 pass /
  8 skip** (naye open-answer route 6 samet, embedded PostgreSQL
  `vaani_test` par); frontend **412 pass / 0 fail** (naye 3 samet),
  web build pass. OpenAPI contract regenerate + drift check saaf.
- **NOT VERIFIED:** server par key ke saath asal product raaste se
  khula jawab, live screen render, awaaz me lamba jawab sunana.
  Memory auto-capture aur white-box screen par saamne lana abhi
  bacha hai (audit ke baaki do hisse).

## 2026-12-29 — Memory auto-capture (baat-cheet se khud seekhna)

Audit ka sabse bada gap yahi tha: yaad rakhne-mitane ka system pakka
tha, par baat-cheet se khud seekhna juda nahi tha — dusri baar Vaani
user ko pehchanti hi nahi thi. Ab poora chakkar jud gaya hai:

- **Extraction:** `backend/app/services/memory_capture.py` — shuddh
  niyam, koi model nahi. Naam ("mera naam Yash hai", "main Yash
  hoon"), pasand (rang/khana/brand, mana wali baat nafrat_rang —
  pasand kabhi nahi banti), budget, joote ka size, sheher, bhasha,
  kaam/pesha, allergy, shakahari/mansahari. Sawaal ("mera naam kya
  hai?"), dusre bande ki pasand ("usko kala rang pasand hai") aur
  password/OTP wali baat kabhi tathya nahi banti.
- **Capture:** `MemoryService.capture_from_message()` brain route ke
  har turn par chalta hai (emergency par kabhi nahi — pehle madad).
  Consent band ho to kuch store nahi; izaazat kabhi poochhi na gayi
  ho aur tathya mile to note wajah bolta hai, saaf mana ke baad
  chup rehta hai. Tathya na mile to baat ka saar `auto_summary` me
  jodkar taaza hota hai (extractive, dohraav bina, sawaal/dusre
  bande ki baat summary bhi nahi banti).
- **Command:** "yaad rakho" asal me store karta hai — tathya nikle
  to wahi saaf roop me, warna boli hui baat PII mask hokar;
  password/OTP yaad rakhne se saaf mana. "Bhool jao" asal me
  mitata hai — vishay (naam/rang/khana/brand/budget/sheher/bhasha/
  kaam/size/allergy) ya saari yaadein, consent band ho tab bhi,
  model call se pehle taaki miti yaad usi turn ke context me bhi
  na jaye; miti value wala summary bhi saath mita hai. Saaf na ho
  kya bhoolna hai to sawaal, kuch mit-ta nahi.
- **White-box:** brain jawab me `memory_capture`
  (captured/forgotten/summary_updated/note) aata hai; screen ke
  ledger me "Yaad: ..." line asal hisaab dikhati hai. Note normal
  tone me hai, "bhai/yaar" sambodhan nahi.
- **Onboarding:** `consent_asked` consent/greeting dono jawab me.
  Izaazat kabhi poochhi na gayi ho to panel pehli baar saaf
  poochhta hai (Haan, yaad rakho / Nahi, kuch store mat karo);
  jawab backend me darj hote hi sawaal dobara nahi aata.
- **Privacy barkarar:** PII masking store se pehle, owner-scoping
  (dusre user ki yaad na dikhti hai na mitti hai — test proof),
  user settings me dekh/badal/mita sakta hai, jhoothi yaad kabhi
  nahi (greeting sirf rakhi yaad se).
- **Exact proof (khud chalakar):** backend poora suite **633 pass /
  8 skip** (skip sirf voice deps; naye auto-capture 12 samet,
  embedded PostgreSQL `vaani_test` par) — poora chakkar test me
  hai: naam seekha -> dusri baar greeting pehchan; consent band =
  kuch store nahi; bhool jao = asal me mita; emergency/password/
  sawaal/dusra banda kabhi store nahi. Frontend **416 pass / 0
  fail** (naye 4 samet), web build pass, lint 0 error / 3 purani
  warning. OpenAPI contract regenerate + drift check saaf.
- **NOT VERIFIED:** live screen par onboarding sawaal/ledger render,
  awaaz me pehchan wali greeting asal mic par, server deploy par
  asal user ka dusra din. Extraction niyam-based hai — ghumavdaar
  baat se tathya chhoot sakta hai (summary phir bhi banta hai);
  model se extraction abhi nahi hai, ye seema saaf hai.

## White-box screen par saamne (2026-12-29)

Audit ka aakhiri hissa: ledger imaandaar tha par screen par daba
tha — scroll wale hisse ke sabse neeche, sirf aakhri 10 entries,
purana hisaab gayab; shortcuts/grocery ledger se bahar the; header
me bina verify "Ho gaya, check kar liya" dikh jata tha jab sirf
sawaal poochha gaya ho.

- **Ledger saamne khula:** naya `WhiteBoxLedger` hissa voice wale
  hisse ke turant baad, hamesha dikhta hai — "Jo suna, jo samjha,
  jo kiya", phase ke rang/naam, har entry ke saath feature ka naam
  aur samay. Poora hisaab render hota hai (aakhri 10 wala kata
  hissa gaya), apna scroll hai, nayi entry par neeche le jata hai
  par purana padhne wale ki jagah nahi cheenta. App me hisaab 200
  kadam tak rehta hai (pehle 40). Browser steps bhi poore dikhte
  hain (aakhri 8 nahi) aur "Kaam ki detail" band dabba nahi, khula
  hai.
- **Header saboot se bandha:** `headerDisplayState` (utils/whiteBox)
  — runState completed ho tab bhi header wahi dikhayega jo ledger
  ka aakhri saboot bolta hai. Sawaal baaki ho to "Aapse poochhna
  hai", kaam chal raha ho to wahi, fail ho to fail, sirf suna/
  samjha ho to taiyaar wali haalat. "Ho gaya, check kar liya"
  sirf verified entry ya browser ke check kiye hue kaam par.
  Footer aur detail card bhi wahi gated haalat dikhate hain.
- **Har feature ledger me:** shortcuts/samay wala kaam ab har kadam
  (samjha/kar raha/verify/fail/pakki haan ka sawaal) ledger ko deta
  hai; grocery brain intent `grocery_recipe` alag skill se hisaab
  me aata hai, cart par pakki haan gate saaf likha, list verify hue
  bina "ho gaya" nahi. Dono ke chip bhi skill list me hain.
- **Tone:** normal, bhai/yaar sambodhan nahi — test proof.
- **Exact proof (khud chalakar):** frontend **421 pass / 0 fail**
  (naye whiteBox 5 samet), web + extension + electron teeno builds
  pass, lint 0 error / 3 purani warning.
- **NOT VERIFIED:** live screen par ledger ka asal render (code +
  test proof hai, browser screenshot is machine par nahi), asal
  mic par bolkar ledger bharna, live dukaan par grocery list/cart.

## Agent cursor (2026-12-29)
- `frontend/src/utils/agentCursor.ts`: har page action ka cursor plan
  (click/scroll/type/read, normal tone label), in-page overlay
  pointer-events none ke saath, label textContent se. Password/OTP/
  CVV field par cursor kabhi nahi jata.
- Extension worker pageAction/navigation se pehle cursor dikhata hai
  (best-effort, asal kaam cursor par nahi rukta), `agentCursor`
  toggle storage me, panel me "Agent cursor dikhao" checkbox.
- Proof: frontend 426 pass / 0 fail (naye agentCursor 5 samet),
  web + extension + electron builds pass, lint 0 error.
- **NOT VERIFIED:** live browser me cursor ka asal ghumna — code +
  test + build proof hai, live site par dekhna bacha hai.

## Saare features end-to-end verification (2026-12-29 raat)

Yash ka order: jo jo features soche the sab verify karo, saare
end-to-end working hone chahiye. Teen hisso me asal chakkar chalaya
(AI / backend API / frontend), sirf test count nahi. Gehri jaanch me
asal toote hisse mile aur fix hue — ye chhupaya nahi gaya.

- **Exact numbers (fix ke baad):** AI **1328 pass / 0 fail**,
  backend **633 pass / 8 skip** (skip sirf voice deps) + asal API
  chakkar **86/86** aur OIDC login **9/9** embedded PostgreSQL par,
  frontend **432 pass / 0 fail**, teeno builds (web/extension/
  electron) pass, lint 0 error / 3 purani warning. Kul **2393 pass**.
- **AI fix (17 naye regression test):** "5000 ke neeche" budget,
  "zara" brand galti, rang category banna, "koi tension nahi" idiom,
  do sawaal do kaam banna, apna naam Saarthi bolna (ab Vaani),
  mausam fresh-info, Hinglish rang shopping refinement me, kharab
  review/MRP int par crash, free-delivery coupon, form naam me
  "hai" chipakna, dal makhani ko rajma samajhna + grocery 3 aur,
  buyer guide negative keemat top pick, nakli WAV STT tak jana.
- **Frontend fix (6 naye regression test):** decimal budget
  ("1.5 lakh" = 5 lakh ho jata tha), rang ka kram, composer hamesha
  band rehna, Electron me agent cursor tha hi nahi (ab wired),
  jude naam wale password/OTP field par cursor ja sakta tha,
  cursor checkbox jhoothi haalat, consent fail chupchaap hona,
  "Outlook nahi Gmail" par Outlook chunna, aur sabse gambhir —
  `otp_code`/`userPassword` naam wale field par form chakkar
  OTP/password bhar deta tha (ab read + fill dono par rok).
- **Backend:** kuch toota nahi mila, koi badlaav nahi. Email sender
  gate 409, memory pehchan chakkar, reminder/bill/yatra/doctor
  gate, shortcuts/scheduled/per-site/coupon — sab asal API par pass.
- **Bacha, wajah ke saath:** live website shopping/form/grocery,
  asal mic/awaaz, asal mail/booking/payment, server deploy + worker
  live, live screen render — sab NOT VERIFIED (provider/server/
  screen is machine par nahi). Grocery ki alag frontend list screen
  nahi hai (ledger + jawab tak), buyer guide me rating page se
  nahi aati, feedback server par save nahi hota, Chrome tab-group
  nahi hai. Rules brain parakh 276/287; 11 purane fail rules ki
  seema hain, asal raasta model-primary hai.

## Bache kaam ek-ek karke (2026-12-29 raat)

Yash ka order: sab ek-ek karke karo. Kram se:

1. **Deploy taiyaari:** `.env.production.example` khaaka root me
   (asal secret kabhi nahi), DEPLOYMENT.md me Yash ke kadam saaf
   (repo select/push, server+domain/TLS faisla, secure entry se
   key, registration faisla, compose up, health verify, proxy).
   Is machine par Docker nahi hai — `docker build/up` NOT
   VERIFIED, jhootha live link nahi banaya.
2. **Grocery list screen:** backend `POST /v1/unique/grocery-plan`
   (authenticated, rate-limit, core adapter, keemat kabhi nahi,
   cart gate executed=false) + `GroceryListPanel` brain slots se
   asal list laata hai, ledger se juda, ghar-me-hai/allergy
   hataya wajah ke saath dikhta hai. OpenAPI contract regenerate.
3. **Wake word "Vaani":** panel toggle, default band. Sirf baat ki
   shuruaat me naam (Vaani/Vani/वाणी), kam confidence aur
   cooldown par galat jagna roka (`utils/wakeWord.ts`). Naam ke
   bina koi baat aage nahi jati; band karte hi sunna rukta hai.
   Asal mic par NOT VERIFIED.
4. **Chrome tab-group:** `planTabGroup` jaanch (sirf khule tab,
   2-20) + extension worker `groupTabs` (izaazat, naam/rang,
   group ke baad ginti verify) + manifest `tabGroups` permission.
   **Buyer guide:** rating page JSON-LD `aggregateRating` se
   (listing contract me rating/rating_count, na mile to null),
   pasand server feedback record (route `buyer_guide`) me save
   aur panel par wapas; save fail par imaandaar note.
5. **Devanagari parakh:** shabd-soochi badhi (reminder/biryani/
   mail/number/rang/dish shabd), paired test
   `ai/tests/test_devanagari_parakh.py` — 10 jode Hinglish vs
   Devanagari, skill/intent/mukhya slot/dangerous/clarification
   ek jaise. Live model parakh isse alag hai, daava nahi.

- **Exact proof (khud chalakar):** AI **1330 pass / 0 fail**,
  backend **634 pass / 8 skip** (skip sirf voice deps, embedded
  PostgreSQL par), frontend **437 pass / 0 fail**, web +
  extension + electron teeno builds pass, lint 0 error / 3 purani
  warning, OpenAPI contract up-to-date. Kul **2401 pass**.
- **NOT VERIFIED:** live deploy/link, asal mic wake word, live
  Chrome tab-group, live dukaan grocery/rating, asal mail —
  server/screen/mic is machine par nahi.

## Gehri jaanch — aaram se, asal user jaise (2026-12-29 raat)

Yash ka order: sab tareeke se karo, jaan kar bahut galti hai, itni
jaldi kyun, aaram se time lekar fix karo. Pichla round bina final
report khatm hua tha (124 files uncommitted) — pehle repo haalat
jaancho, phir teen hisso (AI/backend/frontend) me asal-user jaanch.
Galtiyaan vyavhaar me mili, build me nahi. Sab fix regression test
ke saath.

- **Exact numbers (ant me):** AI **1460 pass / 0 fail**, backend
  **713 pass / 8 skip** (fresh DB, asal repo ai/src ke saath;
  skip optional-runtime wale), frontend **463 pass / 0 fail**,
  teeno builds pass, lint 0 error / 3 purani warning.
  Kul **2636 pass, 0 fail**.
- **AI fix (63 naye regression case, pehle 61 me 57 fail):**
  self-harm "marne ka man" pehchan, "maa ko phone karo" shopping
  banna band, OTP/password suraksha chetaavni, Devanagari allergy
  (moongphali) aur Delhi origin, beeta kal guess band, coupon
  English page cap/min/flat hisaab (bachat 1000 ki jagah sahi 100),
  cashback asal bachat se alag, form CVV/PIN/secret-code collect
  band + PAN masked, open-answer Devanagari dose guard + taaza
  score/train/flight guard, browser policy anjaana action confirm
  bina band, page injection "user ko mat batao" flag, buyer guide
  rating/duplicate/barabar-score kram.
- **Backend fix (30 naye regression test, pehle 22 fail):**
  emergency veto asal lakshan rok raha tha ("phone gir gaya, daura
  pad raha hai" emergency nahi banta tha) — lakshan pehle jeet-ta
  hai; dusre ki purani pasand apni nafrat banna band; purani+nayi
  pasand dono; purana sheher aaj ka banna band; memory PATCH par
  ulta rang; email sender jhootha Graph label band + Graph mailbox
  GUID config rok; shortcut mana-bol sirf trigger clause par;
  privacy notice asal Vaani ke hisaab se. Asal-user chakkar 14/14.
  Migration l9f0a1b2c3d4 fresh DB upgrade/downgrade/upgrade proof,
  OpenAPI contract up-to-date (PYTHONPATH=../ai/src zaroori, warna
  purana ai code chalta hai — ye jaanch ki seekh hai).
- **Frontend fix (9 naye regression test):** site band-list bypass
  (trailing-dot host, neeche allow rule, server rule roop) band —
  band list hamesha jeetti hai; white-box header purane turn ke
  saboot par jhootha "ho gaya" band; ledger 200 par autoscroll;
  ledger panel me sabse upar; grocery panel wajah ke saath; agent
  cursor pincode/securityPin/api_token/secret/Devanagari label par
  band; wake word busy par wajah + panel chhupne par mic band;
  voice lamba jawab katna band; tone feminine + bhai/yaar kahin
  nahi; "mail check karo" draft skill nahi kholta; multi-tab
  __proto__/lamba documentId mana; touch target 44px.
- **Bacha, wajah ke saath — NOT VERIFIED:** live Gemini/mic/noise,
  live website shopping/coupon/form/cursor, asal mail/booking,
  OIDC asal provider, Docker/server deploy, live screen render.
  Frontend bacha suraksha kaam: open_result/back/forward se band
  site khulna (destination pehle pata nahi, worker/electron ke
  paas site niyam nahi) aur site niyam load race. Chunk 500kB se
  bada (code-split bacha). Test DB hamesha fresh _test rakho.
