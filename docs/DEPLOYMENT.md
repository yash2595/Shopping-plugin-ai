# Saarthi — Production Deploy Runbook (simple Hinglish)

Ye guide server par Saarthi backend lagane ke liye hai. Ek-ek step karo,
har step ke baad check karo. **Koi bhi key/password kabhi chat, Git ya
WhatsApp par mat bhejo — sirf server ki `.env.production` file me.**

## Pehle samajh lo: server par kya-kya chalega

| Hissa | Kaam |
|---|---|
| `database` | PostgreSQL — saara data yahin hai |
| `migrate` | Ek baar chalta hai, database ko naye roop me lata hai (Alembic), phir band |
| `api` | FastAPI backend — brain, memory, sab API yahin |
| `worker` | Background kaam — deadline settlement, purana data saaf karna. Band ho to healthcheck laal ho jayega |
| Reverse proxy (tumhara) | Bahar ki duniya se TLS (https) ke saath api tak. Api sirf `127.0.0.1:8000` par bandhi hai, seedha bahar khuli nahi hai |

## Step 1 — Server par code lao

```bash
git clone <repo-url> saarthi && cd saarthi
```

Docker aur Docker Compose server par hona chahiye.

## Step 2 — `.env.production` banao (server par hi)

Repo ke root me `.env.production` file banao. Ye Git me nahi jati
(`.gitignore` me hai). Isme ye lazmi hai:

```bash
ENV=production
# Database (compose wale database se milna chahiye)
POSTGRES_USER=saarthi
POSTGRES_DB=saarthi
POSTGRES_PASSWORD=<server par khud banao, lamba>
DATABASE_URL=postgresql+psycopg://saarthi:<wahi password>@database:5432/saarthi
DIRECT_DATABASE_URL=postgresql+psycopg://saarthi:<wahi password>@database:5432/saarthi
# Internal maintenance ki chaabi — kam se kam 32 character, khud banao
JOB_SECRET=<32+ character ka apna secret>
# Brain — asli model lazmi hai, mock production me chalega hi nahi
AI_RUNTIME_ENABLED=true
AI_PROVIDER=gemini
GEMINI_API_KEY=<sirf yahan, server par>
AI_RUNTIME_PROVIDER=chat
AI_CHAT_ENDPOINT=<Gemini chat endpoint>
AI_CHAT_MODEL=<model ka naam>
AI_CHAT_API_KEY=<sirf yahan>
# Apni website/extension ke origins, comma nahi JSON list
CORS_ALLOWED_ORIGINS=["https://tumhari-site.example"]
# Reverse proxy ka IP (rate limit asal client pehchane isliye)
TRUSTED_PROXY_IPS=["127.0.0.1"]
RETENTION_CLEANUP_INTERVAL_SECONDS=86400
```

**Local model (Ollama) wala raasta** chahiye to Gemini ki jagah:
`AI_RUNTIME_PROVIDER=local`, `AI_LOCAL_ENDPOINT=http://host.docker.internal:11434/v1/chat/completions`,
`AI_LOCAL_MODEL=<pull kiya hua model>`. Dhyaan do: container ke andar
`127.0.0.1` ka matlab container khud hai, server nahi.

Galat setting par backend **start hi nahi hoga** (fail-closed) — ye
suraksha hai, dikkat nahi. Log me wajah dikhegi, secret kabhi nahi dikhega.

## Step 3 — Chalao

```bash
docker compose -f compose.prod.yaml --env-file .env.production up -d --build
docker compose -f compose.prod.yaml ps
```

`migrate` pehle database ko taiyaar karega, phir `api` aur `worker`
chalenge. Migration fail ho to api start nahi hogi — pehle wajah theek
karo, zabardasti mat chalao.

## Step 4 — Verify karo (proof, andaza nahi)

```bash
curl -s http://127.0.0.1:8000/health        # process zinda hai + brain kaun sa hai
curl -s http://127.0.0.1:8000/health/ready  # database + schema taiyaar hai
docker compose -f compose.prod.yaml logs -f api worker
```

`/health` me `ai_provider_is_mock: false` aur brain block me asli
provider dikhna chahiye. `/health/ready` 200 na de to deploy poora nahi
mana jayega. Logs JSON me aayenge, har request ki ek id hogi — dikkat
ho to wahi id pakad kar log khojo.

## Step 5 — Reverse proxy (TLS)

Api sirf localhost par hai. Apne proxy (nginx/Caddy) se https par bahar
do, aur proxy ka IP `TRUSTED_PROXY_IPS` me rakho taaki rate limit asal
user ko pehchane, proxy ko nahi. Proxy ke bina `X-Forwarded-For` par
bharosa nahi hota — jaan-bujh kar, warna koi bhi apna IP chhupa sakta tha.

## Backup (roz ka kaam)

```bash
docker compose -f compose.prod.yaml exec api \
  python -m app.backup backup /tmp/saarthi-$(date +%F).dump
docker compose -f compose.prod.yaml cp api:/tmp/saarthi-$(date +%F).dump ./backups/
```

Backup ko server se bahar bhi rakho. Backup liya hai ye tabhi mano jab
kabhi restore karke dekha ho.

## Restore (sirf zaroorat par — data ke upar likhta hai)

```bash
docker compose -f compose.prod.yaml cp ./backups/saarthi-YYYY-MM-DD.dump api:/tmp/restore.dump
docker compose -f compose.prod.yaml exec api \
  python -m app.backup restore /tmp/restore.dump --yes
curl -s http://127.0.0.1:8000/health/ready
```

## Naya version lagana aur rollback

1. Pehle backup lo (upar wala step).
2. Naya code lao, `up -d --build` karo. Migration apne aap chalegi.
3. `/health/ready` aur logs verify karo.
4. Kuch bigde to purana code wapas lao aur `up -d --build` karo. Agar
   migration ne database ka roop badal diya tha to backup se restore
   karo — isliye backup pehle, hamesha.

## Worker band ho jaye to

`docker compose ps` me worker `unhealthy` dikhega (heartbeat 30 second
se purana). `docker compose logs worker` dekho. Worker `restart:
unless-stopped` par hai, khud uthne ki koshish karega; na uthe to wajah
log me hogi. Worker band rehne par deadline wale kaam rukte hain, api
chalti rehti hai — isliye health par nazar rakho.

## Kya abhi bhi Yash ke faisle par hai

- Lockfile + image digest pin (har build bilkul same rahe) — abhi nahi
  kiya, faisla baki hai.
- Anonymous registration production me khula ya band, token ki umar —
  Portion 1 ke pending faisle.
## Final audit notes (2026-12-21) — deploy se pehle ye zaroor padho

- Code abhi GitHub par push nahi hua hai; `git clone` karne par purana
  shopping-only code milega. Pehle push (Yash ke bolne par) ya code transfer.
- Production me anonymous registration default band hai: ya
  `ALLOW_ANONYMOUS_REGISTRATION=true` set karo (abuse/cost cap ke saath),
  ya `AUTH_MODE`/OIDC vars set karo — warna register 403 dega aur app
  ka bootstrap account ban hi nahi payega.
- Pure-Ollama production abhi band hai: `AI_PROVIDER` default mock hai aur
  production me mock hard-fail hai, chahe runtime local ho. Ya Gemini key
  bhi do, ya pehle code badlav karo. Linux server par
  `host.docker.internal` bina `extra_hosts` ke nahi chalega.
- Email/booking/voice vars set na karo to wo imaandaar stub/band rahenge:
  email/booking provider vars, `INWORLD_API_KEY`, whisper model path,
  `PRIVACY_OPERATOR_NAME`, `PRIVACY_CONTACT_EMAIL` server env me do.
- Database image ab `pgvector/pgvector:pg17` hai (knowledge semantic
  search ke liye). Backup se pehle `backups/` folder banao; runtime
  image ke pg_dump version aur PostgreSQL 17 server ka asal
  backup→restore chakkar server par chalakar verify karna bacha hai
  (NOT VERIFIED).


## Awaaz + dimaag provider setup (2026-12-28)

Provider lock-in nahi hai. Teenon sirf server `.env` se chune jate hain;
provider badalna ho to sirf naam + us provider ki key badlo, code nahi.

```env
LLM_PROVIDER=gemini
STT_PROVIDER=gemini
TTS_PROVIDER=gemini
GEMINI_API_KEY=            # sirf server .env me, secure entry se
GEMINI_MODEL=gemini-3.5-flash-lite
AI_LOCAL_VOICE_ENABLED=true
```

- LLM options: `gemini` (cloud), `chat` (OpenAI-compatible endpoint,
  `AI_CHAT_*`), `local` (Ollama), `mock` (sirf demo, production band).
- STT options: `gemini`, `elevenlabs` (`ELEVENLABS_API_KEY`),
  `inworld` (`INWORLD_API_KEY`), `local` (Whisper model path).
- TTS options: `gemini`, `elevenlabs` (key + `ELEVENLABS_VOICE_ID`),
  `inworld`, `windows` (sirf Windows machine).
- Purane `AI_PROVIDER`/`AI_STT_PROVIDER`/`AI_VOICE_OUTPUT_PROVIDER`
  naam bhi chalte hain; dono diye hon to saaf naam jeet-ta hai.
- Cloud provider chuna aur key na ho to app crash nahi hoti: voice
  status not-ready, endpoint 503 imaandaar code ke saath. Nakli
  transcript/awaaz kabhi nahi banti.
- Gemini free tier 15 request/minute hai: speech pacing default
  `GEMINI_SPEECH_MIN_INTERVAL_SECONDS=4`, live eval default pacing
  4.5s. Paid tier par 0 karke band kar sakte ho.
- `gemini-2.5-flash` naye users ke liye band hai, isliye default model
  `gemini-3.5-flash-lite` hai. TTS model naam
  `gemini-2.5-flash-preview-tts` abhi pakka nahi — live TTS NOT
  VERIFIED, pehli asal call par hi pakka hoga.
- Live Gemini eval sach (2026-12-28): full 17/48, rules 18/48 — model
  abhi rules se aage nahi hai. `live_provider_verified` health me
  imaandaari se false hai.

## Email provider setup: Outlook / Microsoft 365 + Gmail (2026-12-28)

Email provider sirf server `.env` se chuna jata hai; sick-leave jaisa
flow (bolna → draft → preview → pakki haan → bhejna) har provider par
ek jaisa chalta hai. Provider badalna ho to sirf `EMAIL_PROVIDER` +
us provider ki setting badlo, code nahi. Aadha config diya to app
start hi nahi hogi (fail-closed). `/health` me sirf provider ka naam
aur `email_configured` true/false dikhta hai, secret kabhi nahi.
**Koi bhi secret/password chat, Git ya WhatsApp par mat bhejo — sirf
server ki `.env` me secure entry se.**

Options: `none` (imaandaar stub, kuch bhejta nahi), `microsoft_graph`
(Outlook/Microsoft 365, official mail ka asal raasta), `outlook`
(SMTP preset), `gmail` (SMTP preset), `smtp` (apna SMTP server),
`http` (generic HTTP email API).

### Raasta 1 (asal): Microsoft Graph — `EMAIL_PROVIDER=microsoft_graph`

Yash ka official mail Outlook/Microsoft 365 se jata hai, isliye yahi
raasta hai. Kadam:

1. Azure portal (portal.azure.com) → **Microsoft Entra ID** → **App
   registrations** → **New registration**. Naam kuch bhi rakho (jaise
   `Vaani AI Mail`), account type **single tenant** rakho.
2. Registration ke baad **Overview** se **Directory (tenant) ID** aur
   **Application (client) ID** note karo.
3. **API permissions** → **Add a permission** → **Microsoft Graph** →
   **Application permissions** → **`Mail.Send`** chuno → **Add**.
   Phir **Grant admin consent** dabao (yeh company ke Microsoft 365
   admin ka kaam hai; consent bina token milega par mail 403 dega).
   Dhyaan do: application `Mail.Send` poore tenant ke kisi bhi
   mailbox se bhej sakta hai — admin chahe to Exchange **application
   access policy** se app ko sirf ek mailbox tak bandh sakta hai,
   ye karna achha rahega.
4. **Certificates & secrets** → **New client secret** banao, expiry
   chuno (calendar me renewal ki tareekh likh lo — secret expire hua
   to mail band ho jayega, app imaandaar fail degi). Secret ki value
   sirf ek baar dikhti hai.
5. Server ki `.env` me secure entry se ye bharo (asli value kabhi
   chat/commit me nahi):

   ```env
   EMAIL_PROVIDER=microsoft_graph
   EMAIL_FROM_ADDRESS=<official mailbox ka pata>
   EMAIL_GRAPH_TENANT_ID=<tenant id>
   EMAIL_GRAPH_CLIENT_ID=<client id>
   EMAIL_GRAPH_CLIENT_SECRET=<client secret>
   EMAIL_GRAPH_USER_ID=<official mailbox ka user id ya UPN>
   ```

   `EMAIL_GRAPH_USER_ID` wahi mailbox hai jisse mail jayega;
   `EMAIL_FROM_ADDRESS` bhi wahi rakho.
6. App restart karo, `/health` me `email_provider: microsoft_graph`
   aur `email_configured: true` dekho. Phir ek asal test mail apne
   dusre pate par bhejo aur inbox + Outlook ke Sent Items dono me
   dekho — wahi asal proof hai (live Graph abhi NOT VERIFIED hai,
   sirf fake-transport tests pass hain).

Kaise chalta hai: backend pehle
`login.microsoftonline.com/{tenant}/oauth2/v2.0/token` se
client-credentials token leta hai (secret sirf request body me),
expiry tak cache karta hai, phir
`graph.microsoft.com/v1.0/users/{mailbox}/sendMail` par mail bhejta
hai (token sirf Authorization header me). Graph safal hone par
**202 Accepted** deta hai aur message id nahi deta — record me id
khaali rahega aur wajah saaf likhi hogi ki provider ne id nahi diya;
id invent kabhi nahi hota. 401 par naya token lekar ek baar dobara
koshish hoti hai; 403/429/5xx par imaandaar fail code milta hai,
nakli "bhej diya" kabhi nahi.

### Raasta 2: Outlook SMTP preset — `EMAIL_PROVIDER=outlook`

Preset `smtp.office365.com:587` STARTTLS hai:

```env
EMAIL_PROVIDER=outlook
EMAIL_FROM_ADDRESS=<official mailbox ka pata>
EMAIL_SMTP_USERNAME=<official mailbox ka pata>
EMAIL_SMTP_PASSWORD=<app password>
```

**Seema saaf samjho:** kai Microsoft 365 tenant me SMTP AUTH band
hota hai aur app password banta hi nahi — tab ye raasta chalega hi
nahi, chahe password sahi ho. Company ke admin se pehle confirm karo
ki mailbox par SMTP AUTH chalu hai. Shak ho to seedha Raasta 1
(Graph) lagao, wahi pakka raasta hai.

### Raasta 3: Gmail preset — `EMAIL_PROVIDER=gmail`

Preset `smtp.gmail.com:587` STARTTLS hai. Gmail account ka asal
password nahi chalega: Google account me 2-Step Verification chalu
karke **App password** banao, wahi `EMAIL_SMTP_PASSWORD` me jayega
(sirf server `.env` me). Google Workspace par admin app password
band kar sakta hai — tab bhi ye raasta nahi chalega.

```env
EMAIL_PROVIDER=gmail
EMAIL_FROM_ADDRESS=<gmail pata>
EMAIL_SMTP_USERNAME=<gmail pata>
EMAIL_SMTP_PASSWORD=<app password>
```


## Deploy taiyaari aur Yash ke kadam (2026-12-29)

Taiyaari poori hai, live deploy abhi nahi hua — jhootha live link
nahi hai. Is machine par Docker nahi hai, isliye `docker build/up`
yahan NOT VERIFIED hai; compose/Dockerfile/runbook code ke saath
taiyaar hain aur `.env.production.example` khaaka root me hai
(asal secret usme kabhi mat likho).

Yash ko server par ye karna hai, kram se:

1. GitHub par repo select karke push karwao (Shopping-plugin-ai
   Muse GitHub App me selected nahi hai, isliye push atka hai),
   ya code server par transfer karo. Bina iske server par purana
   shopping-only code milega.
2. Server chuno jahan Docker + Docker Compose ho, domain aur TLS
   (https) ka intezaam karo. Domain abhi tay nahi hai — ye faisla
   Yash ka hai.
3. Server par `.env.production.example` ki copy `.env.production`
   banao aur secure entry se bharo: database password, 32+
   character `JOB_SECRET`, Gemini key (`GEMINI_API_KEY`), apna
   domain `CORS_ALLOWED_ORIGINS` me. Key chat/Git/WhatsApp par
   kabhi nahi.
4. Registration ka faisla lo: `ALLOW_ANONYMOUS_REGISTRATION=true`
   (cap ke saath) ya OIDC set karo — warna account banega hi nahi.
5. Chalao: `docker compose -f compose.prod.yaml --env-file
   .env.production up -d --build`, phir `/health` aur
   `/health/ready` verify karo (upar Step 4). Ready 200 na de to
   deploy poora nahi mana jayega.
6. Reverse proxy se https par bahar do, frontend/extension me
   backend ka asal pata set karo, phir asal mic + live site +
   ek test mail se proof lo. Wahi "working state" ka saboot hoga.
