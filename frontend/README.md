# Copilot Browser

## Brain/orchestration white-box + pending-action wiring

Har user turn par (analysis consent on ho tab) frontend `POST /v1/brain/route`
parallel me bulata hai — jawab block nahi hota. Panel me dikhta hai Saarthi
ne kya samjha, kis source se samjha (`brain_source`: asli model ya rules
fallback — rules ko model kabhi nahi bola jaata), purani yaad lagi ya nahi
(`memory_used`), aur plan ke steps. Plan workflow me sirf user ke explicit
click ("Ye plan workflow me chalao") par banta/chalta hai; apne aap browser
action kabhi shuru nahi hota. Consent + panel open par pehle se chal raha
workflow bhi `GET /v1/workflows` se mil jaata hai.

Workflow ke browser-action steps backend pending command banata hai (30
minute TTL). `src/services/pendingActionRunner.ts` unhe seema wali polling
(active 2s, khaali cycles par 5s->30s backoff, error par 60s tak, tab
hidden/consent band/bridge na ho to band jaisa) se uthata hai, visible
browser me asal me karta hai (open_offer URL verify ke saath,
scroll_to_reviews, capture_reviews seema ke saath, doctor_search Maps page
kholta hai par results capture reader na hone par imaandaar fail report
karta hai — khaali list success kabhi nahi), aur asal result
`POST /v1/workflows/{id}/pending-actions/{action_id}/report` par report
karta hai. Ek command dobara nahi chalta (handled-id guard); report network
par atke to sirf report retry hota hai. Confirmation gate par panel me saaf
Haan/Nahi hai jo `POST /v1/workflows/{id}/confirm` se juda hai; na par
workflow band, action kabhi nahi hota.

## Universal Saarthi skills — Phase 1 + Phase 2 (doctor/hospital)

Saarthi sirf shopping nahi hai. Panel khulte hi greeting dikhta hai aur voice
session shuru hone par wahi bola jaata hai: "Hi, main Saarthi hoon. Main aapki
kis tarah sahayata kar sakta hoon?" Poori baat-cheet normal everyday Hinglish
me hoti hai, dost jaisi — formal Hindi/English ya "sir" wala tone nahi.

`src/skills/saarthiSkills.ts` me ek hi shape har field ke liye hai:
intent -> slot filling -> action -> narration -> verification receipt.
Abhi do skills hain: shopping/navigation (Flipkart pe le chalo -> budget ->
brand -> colour -> material, sab ek hi state me judta hai, chips me dikhta
hai, undo/chip-remove/correction chalta hai) aur email draft (recipient ->
purpose -> details -> preview -> edit -> do-step confirm; koi mail provider
connect nahi hai, isliye stub sach bolta hai ki email bheja nahi gaya).
Panel me white-box action ledger hai: suna / samjha / kar raha hoon /
ho gaya, check kar liya / nahi ho paya. Retailer ka apna filter verify na ho
to Saarthi saaf bolta hai ki sab search words me lagaya hai.

Phase 2 me teesri skill hai: doctor/hospital. "Mujhe daant me dard hai,
nearby acha doctor suggest karo" -> Saarthi dikkat se specialty samajhta hai
(daant -> dentist, bukhar -> general physician, bachcha -> pediatrician),
confirm karta hai, area poochhta hai (location khud nahi leta), phir Google
Maps search user ki screen par kholta hai taaki options, rating aur distance
sab aankhon ke saamne hon — Saarthi koi doctor/rating/fee/slot invent nahi
karta. Phir poochhta hai "appointment schedule karni hai?", pasand (naam ya
number, jo screen par hai), date/time, patient ka naam aur phone (skip
option ke saath, summary me masked) slot-fill karke summary card dikhata hai.
Booking do-step confirm ke bina kabhi nahi hoti, aur abhi koi hospital
booking account/API connect nahi hai, isliye stub sach bolta hai ki
appointment book NAHI hui aur call/site se book karne ko kehta hai — jhootha
token number kabhi nahi. Guardrails: diagnosis kabhi nahi, dawa kabhi
suggest nahi, aur red-flag symptoms (seene me dard, saans ki dikkat,
behoshi, zyada khoon, stroke signs) par booking flow ruk ke turant
112/108 ya paas ke hospital emergency ki salah milti hai.

## Voice and personal suggestions — 1 November 2026

The exact reported request, a camera-priority phone under INR 20,000, now retains
both budget and qualitative priorities. Suggestions quote captured product specs
and short review samples, show cautions, and exclude observed out-of-stock,
over-budget and wrong-currency items. Camera megapixels are not a quality score.
“Selfies”, “video quality” and offer/discount/coupon follow-ups reach the saved
shopping request even while a product page is open. Refinements require confirmation.

The visible dispatcher opens at most three observed products per relevant store
and reads their specs and public promotion wording. Current Flipkart grid specs,
the selected heading and SKU-bound review samples are supported alongside the
older readers. Every read rechecks document, foreground and Stop state. A stated
list/current price difference is shown only with matching explicit list-price
evidence; conditional bank/card/coupon savings are never deducted. Missing full
retailer conditions, eligibility and delivery charges remain unknown.

Voice now displays the microphone name, input meter and actual captions. Quiet
speech after silence is retained. Unclear recordings, unchanged clarifications,
assistant echo and repeated failures cannot retry forever. A bounded set of short
read-only controls has a lower recognition threshold; amounts and confirmations
retain the strict threshold. Observed Hindi ASR spellings फॉन/कैम्रा are understood
without changing numeric values. Aarav uses clearer stable delivery.

Latest automated checks: 758 core + 238 backend + 149 client tests (1,145), plus
desktop/MV3/native builds and type checks. Recorded Inworld-to-local-ASR testing
is distinct from physical-microphone acceptance. Live manual browsing loaded a
Flipkart product; Amazon returned HTTP 503. Universal site/offer compatibility,
human-microphone-to-browser acceptance and real photo/video quality remain
unverified. Earlier dated validation sections below are historical results.

## Shopping assistant flow

Saarthi accepts general shopping needs, including phones, laptops, clothing,
appliances, furniture, groceries, beauty, books, toys, sports and arbitrary items.
A model is optional in discovery mode: describe the need/budget/preferences, or
say "no preference", then confirm the search. Exact mode asks category-specific
variants instead of shoe size everywhere. Voice results describe up to three
fresh listing options and their uncertainty; say "open option 1" to inspect one.
"Refine search red" or "something cheaper" changes preferences with a new
confirmation. These commands also work after opening an option. Starting a new
shopping need clears previous product captures to avoid comparing different
shopping categories accidentally.

The catalogue adds BigBasket, Crossword, Pepperfry, Urban Ladder, Hamleys and
Decathlon. Category/brand choose relevant stores; arbitrary unknown items use the
general marketplaces. Matching public JSON-LD supplies generic product facts;
unknown stock, selected variant, reviews and delivered costs are never invented.
Source variant selections must be explicitly bound by public product/offer URLs;
unrecognized selections, truncated arrays and malformed scalar evidence fail closed.
New category requests on an open product page start the new shopping need instead
of analyzing the old product. Later preferred brands are shown in the intake card.
Discovery options are not exact-match cheapest offers. Catalogue coverage is
curated, not automatic discovery of every seller on the internet.


The side panel is a voice conversation with the Saarthi avatar: Start talking,
speak a request, wait for verified navigation and hear the automatic reply. It
listens again after playback. There is no chat composer or chat history; optional
read-only captions show the latest turn. Source-backed answer cards, comparison
tables and observed-price shortlists remain available. Ask on supported product pages to retain up to four captures,
then compare them. Explicit budget/RAM/storage/colour requirements stay in memory;
Clear removes them and the captures. Stale/unknown values do not become invented
facts or recommendations. This is a captured-evidence assistant, not global web
search or an automatic purchasing agent.

The live activity card is outside the scrolling product evidence area. It shows
the latest request, actual destination/search terms, planned steps, execution
status and Pause/Resume/Stop controls. Store searches, page captures and each
bounded product-detail visit have distinct progress rows; incomplete work is
labelled unconfirmed when stopped or failed. Only an observed/accepted result
becomes completed. The full execution history remains in Activity details.
Navigation opens verified URLs in the visible browser; it does not animate form
typing or a human cursor. Observed product links are outlined when available,
and captured specs/reviews can be highlighted with Show on page. General page
clicking, guaranteed highlighting of every action and universal retailer layouts
are not implemented. The latest 137 client checks and desktop/MV3 builds passed;
the component render check is not physical screen or live retailer acceptance.

Relevant-store mode uses a 19-store India catalogue, selected by product category
and brand. Puma shoes include Amazon, Flipkart, Myntra, Ajio, Nykaa Fashion,
Tata CLiQ and official Puma; electronics and beauty select different stores.
Shared native/MV3 readers consume bounded public structured data on these sites.
Up to three observed detail links are checked per store, up to 32 store tasks and
ten minutes overall. Progress names the actual store/query. New-store selected
offers can be rechecked against destination JSON-LD. Matching public JSON-LD product facts can be captured on all catalogue retailers;
detailed review DOM capture still uses the Amazon/Flipkart adapters.

Listing-only prices appear separately with exact identity/size, seller, stock and
delivered-cost warnings. They never enter best-price ranking. Blocked and missing
stores remain visible; 403/challenges are not bypassed. Version 0.3.0 declares
explicit retailer host permissions, so an older loaded Chrome package must be
updated before using the new sites. This is a curated expandable catalogue, not
automatic internet-wide store discovery or a universal layout reader.

Say “restore previous shopping” to read the existing identity's saved conversation
without starting browser work. “Continue saved search” continues pending read-only
checks with fresh target verification; an already claimed/unconfirmed attempt is
never repeated. Saved prices may be old. Clear and Stop remain distinct from
closing the panel: close pauses local effects, Stop cancels the saved task.
Interrupting voice or submitting an offer button preserves completed shopping
context. Browser/app exit can clear the anonymous token; no cross-identity or
automatic persistent-account recovery is claimed.

“Filter 1 star reviews” (or ratings 2–5) filters only a sample of up to 30 review
cards already loaded on the current supported product page. “Clear review filter”
restores their prior display. The action never clicks a retailer control; unread or
later cards can remain visible. Source/document/focus changes reject the result.
The Data and privacy cloud-fallback checkbox is off by default and must accompany
configured server credentials before a failed local request may use cloud AI.
Inworld reply synthesis has its own disclosed provider configuration.

Manual Chrome tab changes pause voice/work and refresh tab metadata without a
panel reload, preserving in-session conversation and captures. Start talking again
on the intended tab. Assistant-controlled switches retain the ongoing plan. Source,
document and cancellation are rechecked immediately before the tab-switch effect;
an unrelated manual change cannot redirect a waiting command to a new target.

Start the backend on port 8000 with `AI_RUNTIME_ENABLED=true` and the Amazon.in /
Flipkart origins in `AI_BROWSER_ORIGINS` (see the backend `.env.example`). From
this folder, install normal desktop dependencies and run `npm run start:electron`.
The Electron binary must be installed; `npm ci --ignore-scripts` is sufficient for
CI tests/bundling but does not install that binary. HTTPS public product pages are
supported; cart, account, sign-in and checkout pages are not capture sources.

The packaged app's JSON calls use a trusted main-frame HTTP bridge, so backend CORS
does not need to permit `null` origins. `SHOPPING_BACKEND_URL` chooses a trusted
backend origin in the main-process environment, defaulting to localhost:8000.
Remote origins must use HTTPS. The bridge forwards its in-memory bearer token,
never retailer cookies, refuses redirects and bounds request/response sizes.

Show on page highlights a spec row or scrolls to an exact captured review excerpt
only after native active-document/source/text checks. No model selectors, generated
scripts, cart click or purchase instruction is accepted. Missing selectors/text
produce a visible failure rather than a success claim. Product/review extraction
uses packaged bounded selectors; live retailer layouts still require acceptance.

Start talking explicitly enables the disclosed voice/analysis session. Audio-only
MediaRecorder capture goes to the authenticated backend's local Whisper model;
final confident speech submits automatically. Replies are WAVs from the explicitly
selected Windows or Inworld provider, played through Web Audio. The panel does not depend on browser speech recognition
or its voice list. There is no automatic cloud speech fallback. See
[local voice setup](../backend/README.md#local-voice-conversation) and
[Inworld Aarav configuration](../backend/README.md#inworld-aarav-output).
Stop, Interrupt, End, hidden documents and panel close discard stale work/audio
and release microphone tracks. Recognition is off during playback. Test speaker
plays a real reply without opening the microphone. Physical microphone permissions
and accent/device quality still need acceptance on the intended device.

Release renderers retain sandboxing and privileged IPC checks the main frame.
Remote debugging is off unless a development port is explicitly configured.
`SHOPPING_UNSAFE_DEV_SANDBOX=1` is an opt-in managed-host development workaround;
it is ignored by packaged builds and is not a release configuration. The overlay's
incorrect `BrowserWindow.getURL()` call was removed and native TypeScript now checks.
Offscreen/background listening, rating-filter clicking and real-device/retailer
acceptance remain separate work; they are not claimed as completed here.

A modern, high-performance desktop browser with an adaptive AI assistant overlay and White-Box Execution timeline, built with Electron, React, and TypeScript.

---

## 🌟 Overview

**Copilot Browser** is a desktop application that combines standard multi-tab web browsing with an observable AI assistant:

- **Chromium WebContentsView Architecture**: Native web browsing powered by Electron's modern `WebContentsView` API, delivering full web compatibility and performance.
- **Dynamic Viewport Bounds Synchronization**: Real-time layout tracking via `ResizeObserver` ensures active native web views dynamically adapt when side panels expand or contract.
- **Floating AI Assistant Overlay**: A transparent, frameless BrowserWindow overlay that displays an adaptive, multi-state assistant orb (supporting idle, listening, processing, executing, completed, and failed states) with silent video animation.
- **White-Box Execution Timeline**: An observable execution panel displaying real-time browser actions, navigation events, step progress, and intent verification.
- **Microservice Integration Ready**: Clean typed integration interfaces (`src/types/assistant.ts`) designed to connect with external AI decision engines and backend services without tight coupling.

---

## 🤝 Ecosystem & Team Architecture

This project is the **Desktop Browser Host** for an AI-assisted shopping system:

- **Browser Host (This Repository)**: `copilot-browser` — Electron + React + TypeScript desktop interface.
- **AI Decision Engine**: [`Shopping-plugin-ai`](https://github.com/yash2595/Shopping-plugin-ai.git) — Python package providing grounded product decisions, facts validation, and next-step proposals.

Integration between the browser host and the AI engine occurs over structured HTTP / WebSocket contracts (`AIRequest → AIResponse`), avoiding code duplication across language stacks.

---

## 🛠️ Tech Stack

- **Desktop Shell**: Electron 44 (Chromium `WebContentsView`, context isolation, sandboxed renderers)
- **Frontend**: React 19, TypeScript, Tailwind CSS v4
- **Build System**: Vite 8, esbuild, oxlint
- **Remote Debugging**: Off by default; an explicit development-only port is optional

---

## 🚀 Getting Started

### Prerequisites

- [Node.js](https://nodejs.org/) (v20+ recommended)
- `npm`

### Installation

```bash
git clone https://github.com/<your-username>/copilot-browser.git
cd copilot-browser
npm install
```

### Available Scripts

| Command | Description |
| :--- | :--- |
| `npm run dev` | Starts the Vite development server on `http://localhost:7319` with Hot Module Reloading (HMR). |
| `npm run build` | Runs type checks (`tsc -b`) and bundles the React frontend using Vite. |
| `npm run build:electron` | Bundles Electron main and preload scripts into `dist-electron/` using esbuild. |
| `npm run electron:dev` | Launches Electron connected to the local development bundle or production fallback. |
| `npm run start:electron` | Performs a full build (`npm run build` + `npm run build:electron`) and launches Electron. |
| `npm run lint` | Runs `oxlint` for high-performance static analysis. |
| `npm run preview` | Previews the Vite production build in a local static server. |

---

## 📂 Project Structure

```text
├── electron/
│   ├── main.ts            # Electron main process (WebContentsView management, bounds sync, overlay window)
│   └── preload.ts         # ContextBridge security barrier exposing safe electronAPI
├── src/
│   ├── components/
│   │   ├── browser/       # Browser UI chrome (BrowserToolbar, BrowserSidebar, BrowserViewport, BrowserShell)
│   │   └── saarthi/       # Assistant overlay & panel (SaarthiAvatar, SaarthiHeader, SaarthiPanel, ExecutionTimeline)
│   ├── types/
│   │   ├── agentEvents.ts # Observable execution event and step types
│   │   ├── assistant.ts   # Clean integration contracts for STT, TTS, AI Engine, and backend status
│   │   ├── browser.ts     # Multi-tab and browser state interfaces
│   │   └── electron.d.ts  # Typed electronAPI window augmentation
│   ├── App.tsx            # Main application coordinator
│   └── main.tsx           # React renderer entrypoint
├── public/
│   └── avatar/            # Assistant visual assets and speaking video loops
├── index.html             # Main browser window document
├── orb-overlay.html       # Transparent assistant overlay window document
├── vite.config.ts         # Vite multi-page configuration (main + orbOverlay)
└── package.json
```

---

## 🔒 Security & Renderer Isolation

- `nodeIntegration: false` and `contextIsolation: true` enforced on all renderer windows.
- Native web browsing operates in sandboxed `WebContentsView` instances with isolated storage and navigation handlers.
- Inter-Process Communication (IPC) is strictly gated through typed contextBridge handlers in [`electron/preload.ts`](electron/preload.ts).
# AI runtime transport integration

The existing `ShoppingApiClient` now exposes the versioned `/v1/ai` conversation,
event, confirmation, work claim/receipt, audio, speech and deletion methods. See
`../backend/README.md#local-ai-runtime` and `../backend/contracts/openapi.json` for
the full local setup and public request/response contract. The SDK uses the existing
token vault; logout revokes the server token, and policy/site 403 responses preserve
valid identity. It never automatically retries or renumbers a browser mutation.

The analytical panel, packaged product adapters, native foreground/document checks
and browser voice controls are connected. A durable local mutation journal remains
required before enabling any future cart executor. Renderer tab labels/URLs are not authentication
or document-lifetime IDs. Persist stable event IDs, claim IDs and outcomes before
executing work; on reconnect load the saved conversation/work, and reuse the existing
journal entry rather than clicking a claimed mutation again. Only the explicitly
reviewed confirmation DTO can create server-side mutation permission.

`sendAiAudio` uploads bounded raw media with event/version headers.
`synthesizeAiSpeech` returns a Blob and validated conversation version; the caller
must recheck its active turn/version and stop stale playback on new input/cancel/logout.
The interactive panel uses the separate authenticated local voice endpoints. The
versioned speech methods above remain SDK contracts for other clients. No production
provider or real retailer cart acceptance is implied by local SDK tests/build.
# Verified identity integration

For an account-backed deployment, supply the selected login integration's secure
`tokenProvider` and `allowAnonymousRegistration: false` to `ShoppingApiClient`.
Without a token, requests fail with a sign-in error rather than creating an
anonymous account. The backend verifies API access tokens against its configured
issuer, audience and public signing keys. Login, refresh and provider sign-out
belong to that selected identity integration. Never store private keys or backend
secrets in the renderer. `getAiCapabilities()` reads authenticated runtime settings
and limits; its flags are configuration information, not live provider health.

The latest analysis/local-first backend profile adds `analysis_only`,
`local_fallback` and `provider: 'local'` to capabilities. Each reply includes
`inference_fallback: 'deterministic' | 'cloud' | null`; show a degradation badge
from that committed reply rather than guessing provider health. These are typed
integration fields for the durable runtime. The separate stateless analysis UI is
now connected as described above. Analysis
mode does not permit variant/cart dispatch, even when the historical mutation
flag is enabled.

## Saarthi conversation and browser navigation

The avatar opens a voice-only conversation surface and stays visible there while
listening, thinking and speaking. The explicitly labelled Start talking action starts
an opt-in session: greeting -> listening -> final transcript -> shared conversation
and guarded navigation -> spoken reply -> listening again. Up to 40 turns and explicit budget/RAM/storage/colour preferences stay
in app memory across page/tab changes. Clear resets that local memory. Non-product
shopping dialogue uses the existing authenticated, versioned backend conversation;
page content and model replies never enter the browser-command planner. Backend
conversation records follow backend retention, independently of local Clear.

Direct user commands support public HTTPS websites, Amazon/Flipkart/Google search,
back/forward, refresh, bounded scrolling and existing-tab switching. Examples:
`Amazon kholo`, `search headphones` → `Amazon par`, `अमेज़न पर हेडफोन खोजो`,
`open first result`, `scroll down`, `next tab`, then `battery kitni hai?`. Result
opening supports the first five parsed Amazon/Flipkart product links on search
pages; it canonicalizes product URLs and drops tracking rather than clicking a
page control. Other websites can be opened, but arbitrary page understanding,
forms, login, booking and universal website automation are not implemented.

The trusted native executor checks the foreground tab/source and validates commands
again. Page-load events acknowledge navigation; failures/timeouts/Stop do not claim
completion. Stop/tab/manual navigation cancels pending load listeners; pending
result reads recheck document identity. No generated scripts/selectors, checkout,
cart action or silent page-triggered navigation are accepted by this executor.
The session controller in `src/services/voiceConversation.ts` stops recognition while
speaking, ignores interim/duplicate/low-confidence transcripts, fences obsolete task
and audio callbacks, and bounds silence and provider timeouts. Interrupt and speak
cancels current work/playback before listening again; End, Stop, panel close,
permission withdrawal and hidden documents stop the session. The local backend
processes input with Whisper; output uses the explicitly selected Windows or Inworld voice. Starting
the app never starts recording. The system is half duplex: interruption during an
answer uses the explicit button, not simultaneous always-listening barge-in.

Verified search context supports `mujhe headphones chahiye` -> `Flipkart`, `haan`
after a first-result question, `yeh nahi, doosra dikhao`, `yeh mehnga hai` -> `1500`,
and `amazon par dikhao`. Context is bound to the verified tab/page, updated after
successful receipts, cleared for unrelated/manual navigation, and reset with Clear.
Ambiguous feedback asks a follow-up instead of guessing an action. Price feedback
refines a search and the explicit budget; it does not prove a cheapest-price result.

The current client suite has 368 passing checks (2026-12-26), including local audio playback,
late microphone-permission cancellation, speech segmentation, ASR punctuation,
voice lifecycle, native tab restoration and feedback. An isolated Electron fixture
also passes real generated audio -> MediaRecorder -> local Whisper -> two-step
search -> spoken reply -> first result -> another result -> spoken Stop. All four
output clips complete and every input track is stopped. Fixture pages and foreground
focus are controlled; this does not certify physical microphone or retailer quality.
The visible laptop app's Test speaker separately produced measurable Windows audio
output. Missing local speech setup or device permission produces an explicit error.

The desktop renderer restores the native tab list, current title/address and
history flags after a renderer reload. It does not substitute the initial Google
tab for an already-open retailer page. Conversation and voice consent still reset.

Historical baseline verification: 43 client tests, TypeScript/Vite build, native TypeScript check and
Electron bundle passed. A real Electron hidden-window smoke used intercepted HTTPS
fixture pages and local PostgreSQL/API: avatar activation, greeting, search follow-up,
foreground rejection, exact battery answer, Clear, two-turn backend conversation and
conversation-budget-to-product-shortlist all passed. Native executable fixture tests
cover successful navigation, result extraction, failure, stale targets and Stop.
Focused visible-window navigation, live retailer selectors, microphone/local voice
and installed local-model quality still need device acceptance. No live retailer
or paid model request was used.

## Data controls and maintenance

Data and privacy explains backend/model routing before any analysis capture or
backend shopping request. Allow shopping analysis is unchecked by default and
lasts only for this app process; browser speech has its own unchecked permission
(which resets when its panel unmounts). Local greeting/navigation remains usable
without either permission. Withdrawal stops local tasks and clears local memory.
Clear alone does not erase server records.

Desktop media permissions accept audio only from the focused assistant's main
document. Camera, mixed/unspecified media, retailer frames and background requests
are denied. Browser speech still requires its separate opt-in before recording;
the build does not establish working device recognition or OS permission state.

Delete stored shopping data has a second confirmation and preserves account/auth
and quota metadata. It removes owned active-database shopping records and pending
AI work, not backups, external-provider records or the identity-provider account.
Check AI usage is an explicit authenticated read, not a background telemetry loop.
Its counts represent admitted turns; real provider call/token costs may differ.
Report a page-reading problem creates a local, manually shareable diagnostic
without addresses, account/product identifiers, page text or secrets.

Daily scheduled CI exercises existing offline DOM/navigation fixtures. It provides
regression coverage and does not check live retailer layouts. The app neither
adds bulk server scraping nor bypasses blocking/challenges. This remains a free
desktop preview with paid plans/mobile/MV3 packaging outside this implementation.

## Separate navigation orchestration

### Chrome MV3 build

Run `npm ci`, then `npm run build:extension`. In Chrome's extension manager enable
Developer mode, choose Load unpacked, and select `frontend/dist-extension`. Pin the
Saarthi action and click it to open the shared conversation side panel. No Web Store
publication is performed by this build. The generated folder is ignored by Git.

Start the existing backend on `127.0.0.1:8000` with `AI_RUNTIME_ENABLED=true`;
configure `AI_SEARCH_STORES` using the example environment for cross-store work.
The packaged preview deliberately supports this loopback backend, not arbitrary
user-entered remote endpoints. Real OIDC/model/speech deployment still needs its
provider configuration and acceptance testing.

The worker accepts RPC only from the exact packaged extension UI URL and extension
identity. Retailer pages have no exposed bridge. Page reading uses isolated-world,
document-bound packaged functions, only after analysis consent and on supported
retailers. Microphone permission is separate. Host permissions are limited to the
four supported retailer origins and the local backend; there is no all-URLs host
permission, remote executable code, external messaging or cookie permission.

Tokens and the bounded execution journal use trusted-context extension session
storage. They survive worker suspension but are cleared with the browser session
or extension reload. A pending result after a worker restart is refused rather than
replayed. Automatic conversation continuation after panel/browser restart remains
unimplemented; begin a fresh request and check outstanding work before continuing.

Browser-level tests loaded the real MV3 worker and packaged UI in headless Chromium
with intercepted retailer fixtures, a mock provider and real local API/PostgreSQL.
They exercised product facts/highlighting, navigation, both store searches, usage
and deletion. The UI was opened as an extension tab for automation. Actual toolbar
side-panel layout, visible-window UX, microphone and live retailer/model acceptance
remain separate checks. See Chrome's [side panel API](https://developer.chrome.com/docs/extensions/reference/api/sidePanel),
[isolated scripting](https://developer.chrome.com/docs/extensions/reference/api/scripting),
and [session storage](https://developer.chrome.com/docs/extensions/reference/api/storage).

### Shared planner and executor

PDP pricing is shared between Chrome and Electron. Explicit JSON-LD product/offer
URLs must identify the open product on the same origin; related products and
conflicting observations cannot supply its price or stock. Multiple anonymous
products are ambiguous. Missing facts remain unknown, while explicit page metadata
and the packaged main-price selectors can provide fallback observations.

Navigation now has a separate planner/controller/executor path instead of the old
single-command-only wiring. `NavigationOrchestrator` accepts a complete validated
plan, observes the native foreground tab/document before each step, dispatches one
step with a stable execution ID, checks the resulting native URL/document, and only
then runs the next step. The panel displays each step and its status. Example:
`Amazon kholo aur headphones search karo phir pehla result kholo`. Rules handle
known commands locally; ambiguous natural navigation can use the authenticated
backend navigation-planning role after analysis permission. Product facts/review
answers still use their existing analytical/conversation roles.

Limits are eight steps, a two-minute run deadline and a bounded native step wait.
Pause completes the current step and stops before the next; Resume re-observes the
same target and skips completed steps. Stop cancels remaining steps, stops native
loading and fences late replies. Unknown outcomes, changed documents/targets,
unverified redirects and failed steps do not automatically retry. A fresh user
request is needed after an uncertain result. Native execution IDs are replay-safe
within this app process; they are not a persistent restart journal. Plan state and
native replay records are held in memory, bounded, and reset when the app exits.

The existing durable `/v1/ai` work channel is also consumed rather than replaced
with the old message asking the user to issue an explicit command. It claims owned
work, reads products or navigates to offers/search pages, and submits typed receipts.
All mutation tools are refused. Offer navigation requires matching brand/model,
condition and requested attributes from observed specs; missing fields produce a
failed receipt, not an assumed match. A search adapter without verified offer
extraction reports blocked coverage with no offers and makes no cheapest-price
claim. Cross-store goals retain the existing identity-clarification dialogue.

Supported Amazon.in `/s` and Flipkart `/search` pages now have a bounded structured
offer adapter. It reads up to twenty single-seller JSON-LD Product/Offer records
through ItemList/graph wrappers, requiring observed brand, model, condition,
variant attributes, seller, price and currency. No identity is copied from the
search request. Same-origin product links are canonicalized without query/fragment;
aggregate prices and incomplete identities are excluded. The trusted native bridge
checks foreground tab and unchanged document before returning capture IDs/timestamps.
The claimed-work consumer verifies the search load and rechecks the source after
capture before submitting offers to the existing server ranking flow.

The adapter also returns up to three visible, same-store product result links.
The consumer may open at most three details across the entire work drain, with
separate step IDs, an overall deadline and a source-document/focus check before
each navigation. It recaptures identity and price from the destination rather than
copying requested search details. Changed documents, Stop or failed loads prevent
unverified receipts. Product detail evidence can replace the corresponding listing
observation; missing fields remain unknown. No cart/login/purchase control is used.

Market work requires explicit `AI_SEARCH_STORES` setup; a two-store opt-in example
is in `backend/.env.example`. Startup rejects one-store, duplicate or untrusted
origin configurations. Search task IDs are scoped to the unique search so separate
users/conversations do not collide in the durable outbox.

Search captures deliberately leave shipping and extra fees unknown, so they cannot
establish a cheapest delivered total. This is a sample of structured page evidence,
not exhaustive store coverage. Layouts without sufficient structured data remain
blocked. Actual retailer compatibility and live model/speech acceptance remain
unverified; fixture tests are not retailer acceptance tests.

Native context exposes WebContents/document identity to the trusted app UI only.
Every orchestrated step carries its expected document ID as well as source URL;
reloads of the same URL are therefore detected. The main-process replay journal
returns a previous result for an identical execution ID/body and refuses ID reuse
with a different action. It does not execute model-generated code or selectors.

The backend planner receives direct user text, an optional known current-site name
and permitted tab IDs—not page HTML, cookies, page text or browser history. Model
output is schema-checked and policy-checked again before entering the controller.
`AI_LOCAL_NAVIGATION_MODEL` and `AI_CHAT_NAVIGATION_MODEL` can select a separate
planner model; blank values reuse the current provider's configured model. Setting
a name does not install or download it. Cloud fallback remains explicitly opt-in.

Latest checks (2026-12-27): 1070 AI tests, 534 backend tests (embedded PostgreSQL) and 369 client tests passed (1973 total).
TypeScript/Vite, native TypeScript and Electron bundles passed. The hidden Electron
fixture smoke exercises real HTTPS-intercepted DOM/native loads and the local API: a
three-step website/search/product journey, a separately planned backend goal, Stop
during a delayed load, plus prior privacy/conversation/data-erasure flows. Focus is
explicitly simulated for successful execution; the real unfocused guard is checked
separately. Live visible-window/retailer/device/model quality acceptance is pending.
