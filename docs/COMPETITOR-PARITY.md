# Competitor Parity Checklist — Vaani vs Anthropic Claude in Chrome vs ChatGPT Atlas / Shopping Research

> Yash khud tick karke check kar sake, isliye har item ke saamne haal likha hai.
> **Hai** = code + test proof hai. **Aadha** = dhaancha hai, live proof baaki.
> **Nahi** = abhi nahi hai, wajah saath me. Jhootha tick kahin nahi.
> Sources (2026-12-28 ko padhe): Anthropic plugin par
> https://agentscamp.com/tools/claude-for-chrome ,
> https://aivibesofficial.com/claude-in-chrome/ ,
> https://explainx.ai/blog/claude-in-chrome-browser-extension-guide-safety-2026 ;
> ChatGPT Atlas/shopping par
> https://www.geeky-gadgets.com/ai-powered-browser-chatgpt-atlas/ ,
> https://yourstory.com/ai-story/openai-chatgpt-shopping-research .
> Ye teesre-paksh ke varnan hain, live competitor test nahi kiya gaya.

## Anthropic Claude in Chrome jo karta hai

| # | Feature | Vaani ka haal |
|---|---|---|
| A1 | Side panel me page padhna, click, type, navigate, form bharna | **Hai** — Chrome MV3 side panel + Electron, page action executor, generic form saathi ek-ek confirm ke saath. Live site par NOT VERIFIED |
| A2 | Signed-in browser me user ke login se kaam | **Aadha** — extension user ke browser me chalta hai; login/OTP Vaani kabhi nahi bharta (suraksha niyam) |
| A3 | Multi-tab tab-group me kaam | **Aadha** — `frontend/src/utils/multiTab.ts`: tab list, har kaam pakke tab+document se bandha, white-box me kaun sa tab/kaun sa kaam, tab badalkar bacha kaam wahi resume, tab band ho to imaandaar fail, dusre tab ka data galat jagah kabhi nahi. Extension worker (`tabs`/`tabWork`) + Electron (`browser:tab-work`) dono me wiring. Proof: frontend `multiTab.test.ts` 9/9 (extension worker fixture samet), poora frontend suite pass (neeche proof). 2026-12-29 Chrome tab-group jud gaya: `planTabGroup` jaanch + extension worker `groupTabs` (izaazat ke saath, sirf khule tab, naam/rang, group ke baad ginti verify) + manifest me `tabGroups` permission. Live browser/Electron NOT VERIFIED — isliye Aadha, Hai nahi |
| A4 | Per-site permission, allow/block list, financial site par extra permission | **Hai (dhaancha)** — policy `ai/src/shopping_ai/browser_agent_policy.py` (allow/block, financial confirm, prompt-injection screening) + backend API `PUT/GET /v1/site-permissions`, `POST /v1/site-permissions/check`, delete pakki haan par; screen `SitePermissionsPanel` backend se juda hai (maujooda token hi, naya anonymous account kabhi nahi; backend na mile to imaandaar local label, nakli save nahi; server mode me save fail ho to purani list waisi rehti hai). Proof: backend parity test 23/23 ka hissa + frontend parity test 15/15. Live server par NOT VERIFIED |
| A5 | Purchase/publish/share/download/sensitive par confirmation | **Hai** — confirmation gate har dangerous kaam par, policy module me bhi |
| A6 | Scheduled/recurring background task | **Hai (dhaancha)** — backend `/v1/scheduled-tasks`: ek baar/roz/hafte, Asia/Kolkata ghadi, pause/resume, cancel/delete pakki haan par, due claim idempotent (dohra run nahi), khatarnak kadam samay par bhi confirmation gate par rukta hai. Screen `ShortcutSchedulePanel` me samay wala kaam banana/rokna/band karna hai (chuna samay Bharat ka samay mana jata hai, device ki ghadi jo bhi ho). Proof: backend parity 23/23 + frontend parity 15/15. Asli server par worker samay par chalana live NOT VERIFIED (worker/scheduler deploy baaki) |
| A7 | Saved shortcut / recorded workflow dobara chalana | **Hai (dhaancha)** — backend `/v1/shortcuts`: naam + bolne wali line + kaam save, `run-by-phrase` ek bol par, workflow se copy (`from_workflow_id`, purani haan kabhi copy nahi), delete pakki haan par, emergency bol pehle. Screen `ShortcutSchedulePanel` me save karna, "Abhi chalao", hatana hai. Proof: backend parity 23/23 + frontend parity 15/15. Live browser me recorded click-by-click replay NOT VERIFIED — save hua kaam workflow bankar chalta hai, purane click dohrana nahi hai |
| A8 | Prompt-injection screening (page ka chhupa nirdesh) | **Hai (dhaancha)** — `screen_page_text` page text ko data manta hai, instruction nahi; test proof |
| A9 | Session history sync, skills/plugins | **Aadha** — memory/feedback/knowledge hai; device sync aur plugin bazaar nahi hai |
| A10 | Admin allow/block controls | **Nahi** — ek user ka product hai abhi; team admin baad ka kaam |
| A11 | Screenshot dekhkar samajhna | **Nahi (jaan-boojh kar)** — Vaani DOM/page saboot padhta hai, screenshot tracker nahi rakhta (privacy) |

## ChatGPT Atlas / Shopping Research jo karta hai

| # | Feature | Vaani ka haal |
|---|---|---|
| C1 | Agent mode: multi-step browser task, cursor dikhta hai, pause/stop | **Hai** — workflow/orchestration, white-box ledger, agent cursor page par label ke saath (band option, password/OTP par kabhi nahi), pending action screen par; live site NOT VERIFIED |
| C2 | Cart me dalna, checkout par rukna | **Hai** — kharid/coupon lagana confirmation gate tak, checkout par rukna niyam hai |
| C3 | Browser memory: pasand, aadat, purane kaam | **Hai** — 2026-12-29 auto-capture jud gaya: baat-cheet se naam/pasand/kaam/sheher/bhasha khud seekhti hai aur baat ka saar jodkar rakhti hai (consent ke saath, onboarding par izaazat pehli baar poochhi jati hai); "yaad rakho/bhool jao" asal me store/mitata hai, white-box note ledger me; `GET /v1/memory/greeting` dusri baar naam/purani baat se pehchan sirf rakhi yaad se, consent band/khaali yaad par aam greeting, jhoothi pehchan kabhi nahi; screen par wahi greeting line + "kis yaad se pehchana" label, awaaz me wahi line. Proof: backend `test_memory_auto_capture.py` (poora chakkar: naam seekha -> greeting pehchan; consent band = kuch store nahi; dusra user alag; emergency/password kabhi store nahi) + frontend `memoryAutoCapture.test.ts`. Live user/screen render NOT VERIFIED |
| C4 | Page context sidebar: summarize, compare, email madad | **Hai** — side panel, review analysis, tulna, email draft |
| C5 | Shopping research: clarifying sawaal, buyer guide, top picks, trade-off, tulna | **Hai (dhaancha)** — `ai/src/shopping_ai/buyer_guide.py` + screen `BuyerGuidePanel`: clarifying sawaal, top picks wajah ke saath, budget se upar chhupaya nahi, trade-off saaf, keemat badal sakti hai chetaavni, saboot wala page link; sirf saboot wale offer (asal keemat + source URL), bina saboot wala gin kar bataya jata hai. Proof: frontend parity buyer-guide test. Live retailer khoj NOT VERIFIED |
| C6 | "Not interested / more like this" feedback | **Hai (dhaancha)** — 2026-12-29: "Pasand nahi / Aisa aur dikhao" server feedback record (route `buyer_guide`, owner-scoped) me save hota hai aur panel khulte hi wapas aata hai; save fail ho to screen par saaf likha aata hai ki pasand sirf isi screen par hai, nakli save nahi. Rating page JSON-LD `aggregateRating` se aati hai (na mile to null). Live retailer page par NOT VERIFIED |
| C7 | Citations ke saath saboot, keemat/stock badal sakta hai chetaavni | **Hai** — page saboot, source URL, imaandaar note; invent kabhi nahi |
| C8 | Instant checkout chat ke andar | **Nahi (jaan-boojh kar)** — paisa Vaani se nahi jata; dukaan par user khud kharidta hai |
| C9 | Recipe se grocery cart | **Hai (dhaancha)** — `ai/src/shopping_ai/grocery_saathi.py`: Hinglish recipe (biryani/dal/paneer/chole/rajma/paratha/khichdi/poha), logo ke hisaab se matra, ghar-me-hai hatao (aadhi matra bhi), allergy hatao, page saboot par hi asal item/keemat (invent kabhi nahi), cart sirf confirmation gate tak, kharidna kabhi nahi. Brain intent `grocery_recipe` + backend `POST /v1/unique/grocery-plan` + screen `GroceryListPanel` (ledger se juda, ghar-me-hai/allergy hataya dikhta hai, cart gate saaf). Proof: ai grocery test + backend grocery endpoint test + frontend panel test. Live dukaan page par asal item match/cart dalna NOT VERIFIED |
| C10 | Incognito / memory band karna | **Hai** — memory consent band, data export/erasure |
| C11 | Bookmarks/autofill/new-tab search (poora browser) | **Nahi** — Vaani browser nahi hai, user ke browser me saathi hai |
| C12 | General sawaal ka samjhaya hua jawab (hisaab, code, jaankari) | **Hai (dhaancha + live proof)** — 2026-12-29: `open_answer.py` + provider `answer_open()`, brain route se screen tak jawab imaandaar source label ke saath; taaza khabar/keemat invent kabhi nahi, medical/legal seema + disclaimer, tone normal ("bhai/yaar" validator rokta hai). Live Gemini par 3/3 asal sawaal (hisaab/code/samjhaya jawab) validate hue. Server key ke saath asal product raasta NOT VERIFIED |

## Vaani kahan aage hai (clone nahi, ye point hai)

- **Hinglish awaaz pehle, Bharat ke aam aadmi ke liye** — layman bhasha, ghumavdaar baat, "maine ye suna, sahi hai?" confirm. Bade player English/paid/Mac pehle hain.
- **White-box saboot har kadam** — suna/samjha/kar raha/ho gaya check kiya, nakli success kabhi nahi, NOT VERIFIED saaf bolta hai. 2026-12-29 se ledger screen par saamne khula hai (poora hisaab, purana bhi, shortcuts/grocery samet) aur header ka "ho gaya" ledger ke verified saboot se bandha hai — sirf sawaal poochha ho to header wahi dikhata hai. Proof: frontend `whiteBox.test.ts` 5/5, poora frontend 421 pass. Live screen render NOT VERIFIED.
- **Review trust + price guardian + coupon hisaab** — nakli review ka shak saboot ke saath, daam ka itihaas, coupon ki asal bachat.
- **Form ek-ek karke** — anjaana form on-the-spot padhkar, har field confirm karke bharna, password/OTP kabhi nahi.
- **Email Gmail + Outlook dono, sender confirm compulsory** — official mail Outlook se, bhejne se pehle provider + id confirm, bina confirm mail kabhi nahi.
- **Hospital/emergency, reminder, bill, yatra ek hi awaaz se** — shopping se aage ka saathi.
- **Provider lock-in nahi** — LLM/STT/TTS/email sab config se badalte hain, key badlo kaam badal gaya.

## Bacha hai, wajah ke saath (chhupaya nahi)

1. Live proof sab par baaki: asli website shopping/form/grocery, asli mic/TTS,
   live browser/Electron multi-tab, server deploy + worker/scheduler samay par
   chalana — key/server lagte hi. Upar "Hai (dhaancha)" ka matlab code + test
   proof hai, live chalakar dekha hua nahi.
2. Device sync/plugin bazaar (A9), team admin controls (A10).
   Chrome tab-group (A3), buyer-guide pasand server save + rating
   page se (C6), grocery list screen (C9), wake word "Vaani" aur
   Devanagari paired parakh 2026-12-29 ko jud gaye — live proof
   phir bhi baaki hai (upar wala point 1).
3. Recorded click-by-click replay nahi hai (A7): save kaam workflow bankar
   dobara chalta hai, purane click kadam-ba-kadam nahi dohrata.

## Integration proof (2026-12-28 raat, parity round jodkar)

- Backend parity (shortcut/schedule/site-permission): 23/23 embedded
  PostgreSQL par (`backend/tests/integration/test_parity_backend.py`).
- Frontend parity (site API wiring, shortcut/schedule screen, buyer guide,
  memory greeting): 15/15; multi-tab 9/9.
- Ai grocery: 15/15. Poore suite ke exact number TECHNICAL-NOTES ke
  integration hisse me hain — yahan dohra daava nahi.
