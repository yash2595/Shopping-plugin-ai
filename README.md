<div align="center">

# Saarthi — Hinglish Voice-First AI Companion

### Boliye, Saarthi karega. Speak in Hinglish, get real work done.

[![Python](https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white)]()
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)]()
[![React](https://img.shields.io/badge/React-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)]()
[![Electron](https://img.shields.io/badge/Electron-47848F?style=for-the-badge&logo=electron&logoColor=white)]()
[![Chrome Extension](https://img.shields.io/badge/Chrome-MV3-4285F4?style=for-the-badge&logo=googlechrome&logoColor=white)]()

</div>

> **Saarthi** is a voice-first AI companion for people who think in Hinglish. You speak naturally — *"yeh mehnga hai, 1500 ke andar dusra dikhao"* — and Saarthi understands, shows every step it takes on screen, and acts **only after your confirmation**. Shopping is where it started; forms, email drafting and everyday tasks are where it is going. *(Repository rename coming soon — it does far more than shopping.)*

## ✨ What Saarthi Does

- 🎙️ **Hinglish voice conversation** — local Whisper speech-to-text, natural spoken replies, interrupt anytime
- 🛍️ **Evidence-backed shopping help** — product specs, review analysis, comparisons and price/offer evidence from the actual page, never invented
- 🧭 **Guarded browser navigation** — opens, scrolls and highlights on real websites, rechecking the page before every action
- 🪟 **White-box by design** — everything Saarthi understood, is doing and verified stays visible on screen
- ✅ **Confirmation-gated actions** — cart, purchase, send and book steps never run without explicit user approval
- 🧠 **Honest AI core** — Gemini/Ollama with structured validation and a visible rules fallback; no fake "done" claims
- 🖥️ **Desktop panel + Chrome extension** — one shared conversation across surfaces

## 🏗️ Architecture

```
Voice (Whisper STT) → AI Brain (Gemini / Ollama + rules fallback)
        → Bounded Planner → Guarded Browser Executor → Evidence on Screen
        → Spoken Reply (TTS) → User Confirmation for sensitive steps
```

## 📚 Engineering Notes

The detailed implementation record follows below.

---

The latest visual architecture report sets a local-first analytical assistant as
the target: evidence-backed product/review answers and safe browsing skills,
with cart/purchase actions blocked. The existing desktop side panel now captures
supported product specs/reviews and calls a stateless analysis API: exact-source
answers, budget/RAM/storage/colour shortlists, multi-product comparisons and review
excerpts. Highlight/scroll actions recheck native document identity and exact DOM
text. An opt-in voice-only avatar session submits final speech through a local
Whisper model, plays automatically synthesized WAV replies and listens again.
The panel has no chat composer. Inworld Aarav output is explicitly configurable on
the backend; reply text then goes to Inworld while input stays on local Whisper.
Detailed shoe requests collect model/size system and confirm the exact identity
before visible store visits. Observed prices, match checks, offer terms and coverage
appear in the panel. Interrupt/End stop the current session. See
[local voice setup](backend/README.md#local-voice-conversation).
An optional loopback Ollama route and explicit cloud fallback remain available for
the durable runtime. The shared panel now also builds as a Chrome MV3 extension;
real-device/retailer acceptance remains pending. See [Chrome setup](frontend/README.md#chrome-mv3-build)
and the [phase checklist](backend/README.md#latest-visual-architecture-phases).

Saarthi now opens a shared conversation from the avatar: shopping dialogue, explicit
website/search commands, existing-tab navigation and bounded scrolling. Search
clarifications and explicit preferences survive page changes. Verified search
context connects replies such as “haan”, “yeh nahi, doosra dikhao” and “yeh mehnga
hai” -> “1500” to the next guarded step. Supported retailer
results can be opened from observed product links, followed by source-based answers.
See the [conversation/navigation implementation](frontend/README.md#saarthi-conversation-and-browser-navigation).

The additional-considerations phase adds opt-in analysis/browser speech, confirmed
stored-shopping-data erasure, daily usage visibility and private local diagnostics.
Daily CI fixtures do not scrape retailer sites. Mobile, store publication and payment
launch remain separate tracks; see the [risk implementation record](backend/README.md#additional-considerations-implementation-on-29-october-2026).

Navigation now runs through a separate bounded planner/controller/native-executor
pipeline, with per-step evidence, Pause/Resume/Stop and replay protection. A separate
model can be configured for the navigation role. Existing durable AI work is claimed
and acknowledged instead of being ignored. Supported search pages can supply
bounded structured offer evidence; unknown delivery costs and unsupported layouts
remain explicitly incomplete. See [navigation orchestration](frontend/README.md#separate-navigation-orchestration).

Shopping assistant monorepo. The original AI package and the newer API/browser demo
are separate integration layers:

- Python 3.11+ package with a transport-independent `AIRequest → AIResponse` interface.
- Offline mock demo and an optional real Gemini structured-output adapter.
- Grounded product facts, clarification, and validated next-tool proposals.
- [`ai/`](ai/README.md): provider-neutral core, conversation/runtime orchestration,
  checkpoint codec, browser/market/voice contracts and offline scenarios.
- [`backend/`](backend/README.md): FastAPI, anonymous demo or verified JWT authentication,
  snapshots, price history, chat, context, alerts and reviews. PostgreSQL migrations
  and the authenticated core runtime, event ledger, committed browser outbox,
  confirmation/receipt APIs, deadline worker and speech transport live here.
- Local container stack: API, migration job, deadline worker and private PostgreSQL;
  see [local container setup](backend/README.md#local-container-stack).
- [`frontend/`](frontend/README.md): shared Electron/Chrome MV3 panel and API client.

The core is connected to public APIs and durable PostgreSQL state. The local HTTP
demo uses deterministic providers and synthetic browser receipts; it does not launch
a retailer browser or establish live Neon, speech quality or production-account readiness.

## Try it

From the repository root, inside an activated Python virtual environment:

```sh
python -m pip install -e './ai[dev]'
python -m shopping_ai.cli ai/examples/product_question.json --fresh-demo
python -m shopping_ai.cli ai/examples/cart_proposal.json --fresh-demo
python -m pytest ai/tests -q
```

The mock is deterministic test/demo logic, not a language model. The cart example
returns a proposal; it does not click a page or claim a purchase/cart update.
For the integrated local API and synthetic cart/recovery demo, see
[backend setup and runtime integration](backend/README.md#local-ai-runtime).
For the user-facing analysis path, start the backend with `AI_RUNTIME_ENABLED=true`,
configure the supported origins, then run the existing frontend desktop app. Open
an Amazon.in/Flipkart product page, ask about a specification, capture another page
and ask to compare. No model credential is needed for exact evidence analysis.
