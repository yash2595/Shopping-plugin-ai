from functools import lru_cache
from typing import Literal, Optional
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

import re as _re

_EMAIL_RE = _re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)


def is_valid_email_address(value: str) -> bool:
    """Saada, sakht email jaanch: newline/space/header-injection wali
    value yahin reject. RFC ka poora bojh nahi, par asal pate chalte
    hain aur khatarnak nahi."""
    return (
        isinstance(value, str)
        and len(value) <= 254
        and value == value.strip()
        and _EMAIL_RE.match(value) is not None
    )


def _provider_endpoint_ok(value: str, *, production: bool) -> bool:
    """Provider HTTP endpoint: https zaroori; http sirf localhost par
    aur production ke bahar (local fake/test server). Userinfo/query/
    fragment kabhi nahi — key URL me ghus hi nahi sakti."""
    parsed = urlsplit(value)
    if (
        not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
        or not value.isascii()
        or any(ch.isspace() for ch in value)
    ):
        return False
    if parsed.scheme == "https":
        return True
    return (
        parsed.scheme == "http"
        and not production
        and parsed.hostname in {"localhost", "127.0.0.1", "::1"}
    )


class Settings(BaseSettings):
    ENV: Literal["development", "test", "production"] = "development"
    DATABASE_URL: str = Field(
        default="postgresql+psycopg://postgres@127.0.0.1:5433/shopping", repr=False
    )
    DIRECT_DATABASE_URL: str = Field(
        default="postgresql+psycopg://postgres@127.0.0.1:5433/shopping", repr=False
    )
    TEST_DATABASE_URL: str = Field(
        default="postgresql+psycopg://postgres@127.0.0.1:5433/shopping_test", repr=False
    )

    # Database connection pool configuration
    DB_POOL_SIZE: int = Field(default=5, ge=1, le=100)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=100)
    DB_POOL_TIMEOUT: int = Field(default=30, ge=1, le=300)
    DB_POOL_RECYCLE_SECONDS: int = Field(default=1800, ge=60, le=86400)

    # Production server / observability (Portion 2). Server values are read
    # by app.server, never by request handlers.
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    LOG_FORMAT: Literal["json", "text"] = "json"
    SERVER_HOST: str = "0.0.0.0"
    SERVER_PORT: int = Field(default=8000, ge=1, le=65535)
    SERVER_WORKERS: int = Field(default=1, ge=1, le=32)
    SERVER_KEEP_ALIVE_SECONDS: int = Field(default=5, ge=1, le=120)
    SERVER_GRACEFUL_SHUTDOWN_SECONDS: int = Field(default=30, ge=1, le=300)
    SERVER_LIMIT_CONCURRENCY: int = Field(default=200, ge=10, le=10000)
    # Sirf in proxy IPs ke peeche se aaya X-Forwarded-For mana jayega.
    # Khali matlab kisi par bharosa nahi (spoof-proof default).
    TRUSTED_PROXY_IPS: tuple[str, ...] = ()
    # Render jaise platform par direct access band hota hai aur
    # proxy X-Forwarded-For lagata hai; wahan ye on karo taaki
    # register limit har user ki alag bucket me jaye, sabki ek me nahi.
    TRUST_PROXY_HEADERS: bool = False

    # Authentication
    AUTH_TOKEN_EXPIRE_DAYS: int = Field(default=30, ge=1, le=365)
    AUTH_MODE: Literal["anonymous", "oidc"] = "anonymous"
    AUTH_ISSUER: str = ""
    AUTH_AUDIENCE: str = ""
    AUTH_JWKS_JSON: str = Field(default="", repr=False)
    ALLOW_ANONYMOUS_REGISTRATION: bool = False  # Explicit opt-in required in production.

    # Business thresholds
    PRICE_OBSERVATION_DEDUP_HOURS: int = 6  # PLACEHOLDER: skip identical price within 6 hours
    PRICE_CHANGE_PENDING_THRESHOLD: float = 0.50  # PLACEHOLDER: flag price jump > 50% as pending
    MIN_HISTORY_SPAN_DAYS: int = 7  # PLACEHOLDER: minimum span between observations in days

    # Rate Limiting & Observation Trust
    MAX_OBSERVATIONS_PER_LISTING_PER_HOUR: int = (
        10  # PLACEHOLDER: max observations per user per listing per hour
    )
    MAX_OBSERVATIONS_PER_USER_PER_DAY: int = 100  # PLACEHOLDER: max observations per user per day
    MAX_FUTURE_TIMESTAMP_MINUTES: int = 5  # PLACEHOLDER: max clock skew in the future
    MAX_AI_CALLS_PER_USER_PER_DAY: int = Field(default=50, ge=1, le=10000)
    GLOBAL_AI_REQUESTS_PER_DAY: int = Field(default=1000, ge=1, le=1000000)
    GLOBAL_SPEECH_REQUESTS_PER_DAY: int = Field(default=2000, ge=1, le=1000000)

    # Policy & Context Limits
    MAX_ACTIVE_ALERTS_PER_USER: int = 20  # PLACEHOLDER: max active alerts per user
    PREFERENCE_WHITELIST: tuple[str, ...] = (
        "color",
        "size",
        "brand",
        "category",
        "delivery_speed",
        "max_delivery_days",
    )
    MAX_PREFERENCE_STRING_LENGTH: int = 50  # PLACEHOLDER: max length of preference string values
    MAX_PREFERENCE_INT_VALUE: int = 365  # PLACEHOLDER: max integer preference value

    # AI Configuration
    # Mock sirf explicit demo mode me hai (AI_DEMO_MODE=true, sirf dev/test).
    # Production me mock fail-closed hai: app start hi nahi hogi, taaki demo
    # jawab kabhi asli model ke naam par na jaye. Asli dimaag: Gemini cloud
    # (AI_PROVIDER=gemini / AI_RUNTIME_PROVIDER=chat) ya Ollama local
    # (AI_RUNTIME_PROVIDER=local).
    AI_DEMO_MODE: bool = False
    AI_BRAIN_MAX_ATTEMPTS: int = Field(default=2, ge=1, le=3)
    AI_PROVIDER: Literal["mock", "gemini"] = "mock"
    # Provider-agnostic saaf naam (lock-in bilkul nahi): provider
    # sirf config/.env se chuna jata hai, kal badalna ho to sirf
    # naam + us provider ki key badlo, code nahi. Ye teeno alias
    # maujuda fields par map hote hain:
    #   STT_PROVIDER -> AI_STT_PROVIDER (local|gemini|inworld|elevenlabs)
    #   TTS_PROVIDER -> AI_VOICE_OUTPUT_PROVIDER (windows|gemini|inworld|elevenlabs)
    #   LLM_PROVIDER -> AI_PROVIDER (gemini|mock) ya
    #                   AI_RUNTIME_PROVIDER (chat|local|mock)
    # Precedence: alias diya ho to wahi jeet-ta hai, purana AI_* naam
    # usi field ke liye nazar-andaaz hota hai. Alias khaali chhoda to
    # purana naam/default chalta hai. Galat provider naam par
    # imaandaar config error aayega, chupke se fallback kabhi nahi.
    STT_PROVIDER: Literal["local", "gemini", "inworld", "elevenlabs"] | None = None
    TTS_PROVIDER: Literal["windows", "gemini", "inworld", "elevenlabs"] | None = None
    LLM_PROVIDER: Literal["mock", "gemini", "chat", "local"] | None = None

    @field_validator("DATABASE_URL", "DIRECT_DATABASE_URL", mode="before")
    @classmethod
    def _normalize_database_url(cls, value):
        # Render/Heroku jaise free host postgresql:// dete hain; hamara
        # driver psycopg (v3) hai, isliye roop yahin theek kar do.
        if isinstance(value, str):
            for prefix in ("postgres://", "postgresql://"):
                if value.startswith(prefix):
                    return "postgresql+psycopg://" + value[len(prefix):]
        return value

    @field_validator("STT_PROVIDER", "TTS_PROVIDER", "LLM_PROVIDER", mode="before")
    @classmethod
    def _clean_provider_alias(cls, value):
        if isinstance(value, str):
            value = value.strip().lower()
            return value or None
        return value
    GEMINI_API_KEY: Optional[str] = Field(default=None, repr=False)
    # Live eval ka sach (2026-12-28): purana gemini-2.5-flash naye
    # users ke liye band hai, isliye default gemini-3.5-flash-lite
    # hai. Live score full 17/48, rules 18/48 — model abhi rules se
    # aage nahi hai; health me live_provider_verified asal model
    # ki safal call ke baad hi True hota hai, jhootha true kabhi nahi.
    GEMINI_MODEL: str = "gemini-3.5-flash-lite"
    # Gemini awaaz (STT/TTS): wahi ek GEMINI_API_KEY, sirf server .env se.
    # Model/voice naam khaali ya whitespace wale nahi chalenge (validator).
    # TTS model naam pakka na hone tak wahi rakha hai jo tha; live
    # TTS NOT VERIFIED hai, naam galat ho to imaandaar 503 milega.
    GEMINI_STT_MODEL: str = Field(default="gemini-3.5-flash-lite", min_length=1, max_length=100)
    GEMINI_TTS_MODEL: str = Field(
        default="gemini-3.8-flash-lite-tts", min_length=1, max_length=100
    )
    GEMINI_TTS_VOICE: str = Field(default="Kore", min_length=1, max_length=100)
    # Free tier seema lagbhag 15 request/minute hai: Gemini speech
    # call ke beech itna antar rakho (4s = 15/minute). Paid tier par
    # 0 karke band kar sakte ho. 429 aaye to imaandaar labelled
    # error (GEMINI_STT/TTS_RATE_LIMITED), nakli success kabhi nahi.
    GEMINI_SPEECH_MIN_INTERVAL_SECONDS: float = Field(default=4.0, ge=0, le=60)
    # Ek STT/TTS call ki hadd. Pehle code me 90s bandha tha aur config
    # se badal hi nahi sakta tha: atki call capacity slot pakde rehti
    # thi. Aam call 2-6s ki hai, 30s me saaf timeout milega.
    GEMINI_SPEECH_TIMEOUT_SECONDS: float = Field(default=30.0, ge=5, le=120)
    AI_TIMEOUT_SECONDS: float = Field(default=5.0, gt=0, le=120)
    AI_MAX_CONCURRENT_CALLS: int = Field(default=8, ge=1, le=64)
    AI_RUNTIME_ENABLED: bool = False
    AI_RUNTIME_PROVIDER: Literal["mock", "chat", "local"] = "mock"
    AI_ANALYSIS_ONLY: bool = True
    AI_LOCAL_ENDPOINT: str = "http://127.0.0.1:11434/v1/chat/completions"
    AI_LOCAL_MODEL: str = "llama3.2"
    AI_LOCAL_NAVIGATION_MODEL: str = Field(default="", max_length=100)
    AI_CHAT_NAVIGATION_MODEL: str = Field(default="", max_length=100)
    AI_LOCAL_TIMEOUT_SECONDS: float = Field(default=5, ge=0.1, le=60)
    AI_LOCAL_FALLBACK: Literal["deterministic", "cloud"] = "deterministic"
    AI_RUNTIME_TIMEOUT_SECONDS: float = Field(default=90, ge=5, le=300)
    AI_CORE_TIMEOUT_SECONDS: float = Field(default=30, ge=1, le=60)
    AI_MAX_STEPS: int = Field(default=8, ge=1, le=30)
    AI_MAX_SNAPSHOT_AGE_SECONDS: int = Field(default=120, ge=1, le=3600)
    AI_SEARCH_TIMEOUT_SECONDS: int = Field(default=120, ge=1, le=600)
    AI_BROWSER_ORIGINS: tuple[str, ...] = (
        "https://www.google.com",
        "https://www.amazon.in", "https://amazon.in", "https://www.flipkart.com", "https://flipkart.com",
    )
    AI_MUTATIONS_ENABLED: bool = False
    AI_SEARCH_STORES: list[dict] = Field(default_factory=list)
    AI_RELEVANT_STORES_ENABLED: bool = False
    AI_CHAT_ENDPOINT: str = ""
    AI_CHAT_MODEL: str = ""
    AI_CHAT_API_KEY: Optional[str] = Field(default=None, repr=False)
    AI_STT_ENDPOINT: str = ""
    AI_STT_MODEL: str = ""
    AI_STT_API_KEY: Optional[str] = Field(default=None, repr=False)
    AI_TTS_ENDPOINT: str = ""
    AI_TTS_MODEL: str = ""
    AI_TTS_API_KEY: Optional[str] = Field(default=None, repr=False)
    AI_TTS_VOICE: str = ""
    AI_TTS_FORMAT: Literal["mp3", "wav"] = "mp3"
    # Awaaz ka master switch (naam purana hai, kaam sab provider par):
    # false = voice status enabled false, transcribe/synthesize 503.
    AI_LOCAL_VOICE_ENABLED: bool = False
    AI_LOCAL_STT_MODEL_PATH: str = ""
    # Sunna (STT): abhi Gemini primary hai (Yash ka faisla: Inworld
    # credits nahi hain, isliye Inworld optional adapter rahega,
    # ElevenLabs ka dhaancha ready hai taaki key aate hi lag jaye).
    # Code default phir bhi "local" hai taaki bina explicit chunav
    # ke audio machine se bahar na jaye; backend/.env.example ka
    # primary setup gemini/gemini/gemini hai — wahan GEMINI_API_KEY
    # bharte hi awaaz chalegi. Cloud provider chuna aur uski key na
    # ho to app crash nahi hogi — voice status not-ready dikhayega
    # aur endpoint imaandaar 503 dega (GEMINI_STT_NOT_CONFIGURED /
    # INWORLD_STT_NOT_CONFIGURED / ELEVENLABS_STT_NOT_CONFIGURED),
    # nakli success ya chupke doosre provider par fallback kabhi
    # nahi. Cloud STT me audio us provider ke cloud jata hai, isliye
    # ye sirf tab chuno jab cloud processing manzoor ho.
    AI_STT_PROVIDER: Literal["local", "gemini", "inworld", "elevenlabs"] = "local"
    # Bolna (TTS): gemini cloud primary, windows local, inworld/
    # elevenlabs optional cloud (key na ho to imaandaar not-ready
    # + 503, fallback kabhi nahi).
    AI_VOICE_OUTPUT_PROVIDER: Literal["windows", "gemini", "inworld", "elevenlabs"] = "windows"
    INWORLD_API_KEY: SecretStr | None = Field(default=None, repr=False)
    INWORLD_STT_MODEL: str = Field(
        default="inworld/inworld-stt-1.5", min_length=1, max_length=100
    )
    INWORLD_STT_LANGUAGE: str = Field(default="hi-IN", min_length=1, max_length=20)
    INWORLD_VOICE_ID: str = Field(default="", max_length=200)
    INWORLD_VOICE_NAME: str = Field(default="Aarav", min_length=1, max_length=100)
    INWORLD_MODEL_ID: str = Field(default="inworld-tts-2", min_length=1, max_length=100)
    # ElevenLabs adapter dhaancha ready hai: key + voice id server
    # .env me bharte hi STT_PROVIDER/TTS_PROVIDER=elevenlabs chalega,
    # code badalna nahi padega. Key khaali = imaandaar not-ready.
    ELEVENLABS_API_KEY: SecretStr | None = Field(default=None, repr=False)
    ELEVENLABS_VOICE_ID: str = Field(default="", max_length=200)
    ELEVENLABS_STT_MODEL: str = Field(default="scribe_v1", min_length=1, max_length=100)
    ELEVENLABS_TTS_MODEL: str = Field(
        default="eleven_multilingual_v2", min_length=1, max_length=100
    )
    CORS_ALLOWED_ORIGINS: tuple[str, ...] = ()
    # Ek voice turn me STT 1 + TTS ke 1-3 tukde ginte hain, isliye
    # purani 100 ki seema ~33-50 turn me hi din bhar ke liye awaaz
    # band kar deti thi. 500 par normal lambi baat-cheet chalti hai;
    # kul kharch GLOBAL_SPEECH_REQUESTS_PER_DAY se bandha rehta hai.
    # Nakam call quota wapas kar deti hai (router refund), isliye ye
    # seema sirf asal safal speech par lagti hai.
    MAX_SPEECH_CALLS_PER_USER_PER_DAY: int = Field(default=500, ge=1, le=10000)
    MAX_SNAPSHOTS_PER_USER_PER_DAY: int = Field(default=200, ge=1, le=100000)
    # Per-IP HTTP rate limits (in-process; edge limits still recommended).
    REGISTER_RATE_LIMIT_PER_HOUR: int = Field(default=20, ge=1, le=100000)
    INTERNAL_RATE_LIMIT_PER_MINUTE: int = Field(default=30, ge=1, le=100000)
    HEALTH_RATE_LIMIT_PER_MINUTE: int = Field(default=120, ge=1, le=100000)
    # Brain route per-user seema: normal baat-cheet (har kuch second
    # me ek turn) kabhi nahi rukti, par ek minute me 20 se zyada
    # rapid request 429 degi. Emergency is seema se bahar hai.
    BRAIN_RATE_LIMIT_PER_MINUTE: int = Field(default=20, ge=1, le=100000)
    # Reminder double-click/double-POST: itne second ke andar bilkul
    # wahi reminder dobara aaye to wahi row wapas, dusri row nahi.
    REMINDER_DUPLICATE_WINDOW_SECONDS: int = Field(
        default=300, ge=0, le=86400
    )
    AUTH_MAX_TOKEN_LIFETIME_SECONDS: int = Field(default=86400, ge=60, le=604800)
    CHAT_RECENT_MESSAGES_COUNT: int = Field(default=10, ge=1, le=50)

    # Reviews Configuration
    MAX_REVIEWS_PER_SUMMARY: int = 30  # PLACEHOLDER: max reviews in single summary
    MAX_REVIEW_LENGTH_CHARS: int = 1000  # PLACEHOLDER: max length of single review text
    MAX_TOTAL_REVIEWS_CHARS: int = 15000  # PLACEHOLDER: max combined chars of all reviews
    MIN_USABLE_REVIEWS: int = 3  # PLACEHOLDER: minimum usable reviews to generate summary
    REVIEW_SUMMARY_CACHE_DAYS: int = 7  # PLACEHOLDER: cache summary freshness in days
    # Review verdict (deterministic analysis; AI summary apna ai_daily cap
    # alag se lagati hai). Roz ka per-user cap, cost/abuse rokne ke liye.
    MAX_REVIEW_VERDICTS_PER_USER_PER_DAY: int = Field(default=100, ge=1, le=100000)
    # Workflow tool flow: frontend pending-action command kitni der valid
    # rahe; uske baad report expired mana jayega, step dobara chalana hoga.
    WORKFLOW_PENDING_ACTION_TTL_MINUTES: int = Field(default=30, ge=1, le=1440)
    MAX_TOOL_OFFERS: int = Field(default=20, ge=1, le=100)

    # History Resolution
    MAX_HISTORY_DAILY_POINTS: int = 365  # PLACEHOLDER: maximum daily points returned

    # Maintenance & Jobs
    JOB_SECRET: str = Field(default="", repr=False)
    SNAPSHOT_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    MESSAGE_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    NOTIFICATION_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    SESSION_INACTIVE_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    REVIEW_SUMMARY_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    USAGE_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    # Reliability retention: terminal workflow runs (tool context/pending
    # unke saath), terminal pending-action commands, aur shared price
    # observations (knowledge/history source). Active/paused workflow
    # kabhi retention se nahi mitta, chahe kitna bhi purana ho.
    WORKFLOW_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    PENDING_ACTION_RETENTION_DAYS: int = Field(default=30, ge=1, le=3650)
    OBSERVATION_RETENTION_DAYS: int = Field(default=365, ge=30, le=3650)
    # Ek cleanup run me per-table delete ki seema: bada backlog ek hi
    # transaction me table lock nahi karega, bacha agle cycle me mitega.
    MAINTENANCE_DELETE_BATCH_SIZE: int = Field(default=1000, ge=1, le=100000)
    MAINTENANCE_MAX_DELETE_BATCHES: int = Field(default=50, ge=1, le=10000)
    PRIVACY_OPERATOR_NAME: str = Field(default="", max_length=200)
    PRIVACY_CONTACT_EMAIL: str = Field(default="", max_length=254)
    RETENTION_CLEANUP_INTERVAL_SECONDS: int = Field(default=0, ge=0, le=604800)
    # Web process ke andar ka background loop (Render par alag
    # worker nahi hai): due scheduled/reminder/bill yahin process
    # hota hai. None = test ke alawa har env me chalu; env se
    # INTERNAL_WORKER_ENABLED=false karke band ho sakta hai.
    INTERNAL_WORKER_ENABLED: bool | None = None
    INTERNAL_WORKER_INTERVAL_SECONDS: float = Field(
        default=20.0, ge=1, le=3600
    )

    # Integrations (email bhejna / appointment booking). Default none =
    # imaandaar stub: sent/booked false, wajah saaf, kuch invent nahi.
    # Provider chuna to poora config zaroori hai, warna app start hi
    # nahi hogi (fail-closed, production samet har env me). Key/password
    # sirf server .env se, SecretStr + repr False, kabhi log/response me
    # nahi. HTTP key hamesha Authorization header me, URL me kabhi nahi
    # (endpoint me query/userinfo isliye reject hai).
    EMAIL_PROVIDER: Literal[
        "none", "smtp", "http", "gmail", "outlook", "microsoft_graph"
    ] = "none"
    EMAIL_FROM_ADDRESS: str = Field(default="", max_length=254)
    EMAIL_FROM_NAME: str = Field(default="", max_length=100)
    EMAIL_SMTP_HOST: str = Field(default="", max_length=255)
    EMAIL_SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    EMAIL_SMTP_USERNAME: str = Field(default="", max_length=254)
    EMAIL_SMTP_PASSWORD: SecretStr | None = Field(default=None, repr=False)
    EMAIL_SMTP_USE_TLS: bool = True
    EMAIL_SMTP_TIMEOUT_SECONDS: float = Field(default=15, gt=0, le=120)
    EMAIL_HTTP_ENDPOINT: str = Field(default="", max_length=2000)
    EMAIL_HTTP_API_KEY: SecretStr | None = Field(default=None, repr=False)
    EMAIL_HTTP_TIMEOUT_SECONDS: float = Field(default=15, gt=0, le=120)
    # Outlook / Microsoft 365 Graph (official mail ka asal raasta):
    # Azure app registration ke tenant id + client id + client
    # secret (SecretStr, sirf server .env secure entry se) aur
    # sender mailbox ka user id/UPN. App-only Mail.Send permission
    # + admin consent Azure taraf chahiye (docs/DEPLOYMENT.md).
    EMAIL_GRAPH_TENANT_ID: str = Field(default="", max_length=254)
    EMAIL_GRAPH_CLIENT_ID: str = Field(default="", max_length=254)
    EMAIL_GRAPH_CLIENT_SECRET: SecretStr | None = Field(
        default=None, repr=False
    )
    EMAIL_GRAPH_USER_ID: str = Field(default="", max_length=254)
    EMAIL_GRAPH_TIMEOUT_SECONDS: float = Field(default=15, gt=0, le=120)
    BOOKING_PROVIDER: Literal["none", "http"] = "none"
    BOOKING_HTTP_ENDPOINT: str = Field(default="", max_length=2000)
    BOOKING_HTTP_API_KEY: SecretStr | None = Field(default=None, repr=False)
    BOOKING_HTTP_TIMEOUT_SECONDS: float = Field(default=15, gt=0, le=120)
    # Per-user roz ke cap (UTC din): bhejna/booking abuse aur galti se
    # dohra bhejna dono roke. Idempotent replay cap me nahi ginta.
    MAX_EMAIL_SENDS_PER_USER_PER_DAY: int = Field(default=20, ge=1, le=10000)
    MAX_BOOKINGS_PER_USER_PER_DAY: int = Field(default=10, ge=1, le=10000)
    # Email body ki seema (chars). Isse bada draft banta hi nahi.
    EMAIL_MAX_BODY_CHARS: int = Field(default=20000, ge=100, le=200000)
    # Confirmation token (confirm-intent -> send/book) ki umar.
    INTEGRATION_CONFIRM_TOKEN_TTL_MINUTES: int = Field(default=10, ge=1, le=120)
    # Retention: draft/request, attempts (idempotency record) aur audit
    # (masked recipient + content hash/length, poora content kabhi nahi).
    EMAIL_DRAFT_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    APPOINTMENT_REQUEST_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)
    INTEGRATION_ATTEMPT_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)
    INTEGRATION_AUDIT_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)

    # Unique round: review-trust / price-guardian / Hinglish form saathi /
    # on-the-spot study. Form jawab PII hain: DB me sirf AES-256-GCM
    # ciphertext + masked roop jata hai, plain kabhi nahi. Key server
    # .env se (base64/base64url me 32 byte), SecretStr + repr False.
    # Key na ho to form-saathi feature har env (production samet) me
    # imaandaar 503 dega — plain store karke "chal raha hai" ka jhooth
    # kabhi nahi. Key di hai par galat roop ki hai to app start hi nahi
    # hogi (aadha-config fail-closed, har env me).
    FORM_SAATHI_ENCRYPTION_KEY: SecretStr | None = Field(
        default=None, repr=False
    )
    MAX_REVIEW_TRUST_PER_USER_PER_DAY: int = Field(default=100, ge=1, le=100000)
    MAX_COUPON_ANALYSIS_PER_USER_PER_DAY: int = Field(
        default=100, ge=1, le=100000
    )
    MAX_PRICE_GUARDIAN_PER_USER_PER_DAY: int = Field(
        default=200, ge=1, le=100000
    )
    MAX_PRICE_GUARDIAN_ALERTS_PER_USER_PER_DAY: int = Field(
        default=50, ge=1, le=100000
    )
    MAX_FORM_SAATHI_SESSIONS_PER_USER_PER_DAY: int = Field(
        default=20, ge=1, le=10000
    )
    MAX_ACTIVE_FORM_SAATHI_SESSIONS_PER_USER: int = Field(
        default=10, ge=1, le=1000
    )
    MAX_FORM_SAATHI_ANSWERS_PER_USER_PER_DAY: int = Field(
        default=500, ge=1, le=100000
    )
    MAX_STUDY_SESSIONS_PER_USER_PER_DAY: int = Field(
        default=20, ge=1, le=10000
    )
    # Adhoora form (PII pending samet) itne din baad retention se mitega;
    # ready_to_submit thoda lamba rehta hai taaki user asal page par
    # bhar sake, par woh bhi hamesha ke liye nahi.
    FORM_SAATHI_INCOMPLETE_RETENTION_DAYS: int = Field(
        default=30, ge=1, le=3650
    )
    FORM_SAATHI_READY_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)
    STUDY_SESSION_RETENTION_DAYS: int = Field(default=90, ge=1, le=3650)

    # Calendar: reminders + bills/recharges. Sirf record + samay par
    # notification; asli payment kabhi nahi. Cap abuse/growth roke,
    # retention sirf terminal (done/cancelled/paid) purani rows par —
    # active reminder / pending bill kabhi retention se nahi mitta.
    MAX_ACTIVE_REMINDERS_PER_USER: int = Field(default=100, ge=1, le=10000)
    MAX_PENDING_BILLS_PER_USER: int = Field(default=100, ge=1, le=10000)
    DUE_NOTIFICATION_BATCH_SIZE: int = Field(default=100, ge=1, le=10000)
    REMINDER_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)
    BILL_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)

    # Travel (yatra): plan + capture options + booking gate.
    # Asal booking/payment juda hi nahi hai; confirm token sirf
    # ek-baar ka gate hai (hash store hota hai). Cap abuse/growth
    # roke; retention cancel hue purane aur yatra beetne ke baad
    # purane plans par hai — aane wali yatra kabhi nahi mit ti.
    MAX_TRAVEL_PLANS_PER_USER: int = Field(default=50, ge=1, le=10000)
    # Roz ke creation cap (UTC din, usage counter): session/workflow/
    # feedback/draft/appointment bina seema bante the — ek hi account
    # table bhar sakta tha. Seema paar 429, kuch store nahi hota.
    MAX_SESSIONS_PER_USER_PER_DAY: int = Field(default=100, ge=1, le=100000)
    MAX_WORKFLOWS_PER_USER_PER_DAY: int = Field(default=100, ge=1, le=100000)
    MAX_FEEDBACK_PER_USER_PER_DAY: int = Field(default=200, ge=1, le=100000)
    MAX_EMAIL_DRAFTS_PER_USER_PER_DAY: int = Field(
        default=100, ge=1, le=100000
    )
    MAX_APPOINTMENTS_PER_USER_PER_DAY: int = Field(
        default=50, ge=1, le=100000
    )
    TRAVEL_CONFIRM_TOKEN_TTL_MINUTES: int = Field(
        default=15, ge=1, le=120
    )
    TRAVEL_PLAN_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)

    # Parity: saved shortcut + scheduled browser task + per-site
    # permission. Cap abuse/growth roke; retention sirf terminal
    # (done/cancelled) purane schedule par — chalu schedule,
    # shortcut aur site rule kabhi retention se nahi mit te.
    MAX_SAVED_SHORTCUTS_PER_USER: int = Field(default=50, ge=1, le=10000)
    MAX_ACTIVE_SCHEDULED_TASKS_PER_USER: int = Field(
        default=50, ge=1, le=10000
    )
    MAX_SITE_PERMISSION_RULES_PER_USER: int = Field(
        default=200, ge=1, le=10000
    )
    SCHEDULED_TASK_RETENTION_DAYS: int = Field(default=365, ge=1, le=3650)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    @property
    def internal_worker_enabled(self) -> bool:
        if self.INTERNAL_WORKER_ENABLED is not None:
            return self.INTERNAL_WORKER_ENABLED
        return self.ENV != "test"

    @property
    def gemini_configured(self) -> bool:
        """Gemini key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(self.GEMINI_API_KEY and self.GEMINI_API_KEY.strip())

    @property
    def inworld_configured(self) -> bool:
        """Inworld key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(
            self.INWORLD_API_KEY
            and self.INWORLD_API_KEY.get_secret_value().strip()
        )

    @property
    def elevenlabs_configured(self) -> bool:
        """ElevenLabs key set hai ya nahi (key kabhi nahi, sirf bool)."""
        return bool(
            self.ELEVENLABS_API_KEY
            and self.ELEVENLABS_API_KEY.get_secret_value().strip()
        )

    @property
    def email_configured(self) -> bool:
        """Asal email provider juda hai ya nahi (secret kabhi nahi)."""
        return self.EMAIL_PROVIDER != "none"

    @property
    def booking_configured(self) -> bool:
        return self.BOOKING_PROVIDER != "none"

    @property
    def form_saathi_encryption_configured(self) -> bool:
        """Form PII encryption key set hai ya nahi (key kabhi nahi)."""
        return bool(
            self.FORM_SAATHI_ENCRYPTION_KEY
            and self.FORM_SAATHI_ENCRYPTION_KEY.get_secret_value().strip()
        )

    @model_validator(mode="after")
    def production_secrets(self):
        # Saaf provider naam (alias) precedence: diya ho to wahi
        # maujuda field par likh diya jata hai, taaki baaki saara
        # code ek hi jagah se provider padhe aur provider badalna
        # sirf .env ka kaam rahe.
        if self.STT_PROVIDER is not None:
            self.AI_STT_PROVIDER = self.STT_PROVIDER
        if self.TTS_PROVIDER is not None:
            self.AI_VOICE_OUTPUT_PROVIDER = self.TTS_PROVIDER
        if self.LLM_PROVIDER == "gemini":
            self.AI_PROVIDER = "gemini"
        elif self.LLM_PROVIDER == "chat":
            self.AI_RUNTIME_PROVIDER = "chat"
        elif self.LLM_PROVIDER == "local":
            self.AI_RUNTIME_PROVIDER = "local"
        elif self.LLM_PROVIDER == "mock":
            self.AI_PROVIDER = "mock"
            self.AI_RUNTIME_PROVIDER = "mock"
        if (
            self.AI_RUNTIME_PROVIDER == "chat"
            and not (self.AI_CHAT_API_KEY and self.AI_CHAT_API_KEY.strip())
            and self.GEMINI_API_KEY
            and self.GEMINI_API_KEY.strip()
            and urlsplit(self.AI_CHAT_ENDPOINT).hostname
            == "generativelanguage.googleapis.com"
        ):
            # Ek hi Gemini key server env me rakho; chat brain bhi wahi
            # istemal karega, key do jagah bharne ki zaroorat nahi.
            self.AI_CHAT_API_KEY = self.GEMINI_API_KEY
        if self.AUTH_MODE == "oidc":
            issuer = urlsplit(self.AUTH_ISSUER)
            if (
                issuer.scheme != "https"
                or not issuer.hostname
                or len(self.AUTH_ISSUER) > 512
                or not self.AUTH_ISSUER.isascii()
                or issuer.username
                or issuer.password
                or issuer.query
                or issuer.fragment
                or not self.AUTH_AUDIENCE
                or not self.AUTH_JWKS_JSON
            ):
                raise ValueError("OIDC requires an HTTPS issuer, API audience and public JWKS")
        for origin in self.CORS_ALLOWED_ORIGINS:
            parsed = urlsplit(origin)
            if (
                not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.path
                or parsed.query
                or parsed.fragment
                or parsed.scheme not in {"https", "http", "chrome-extension"}
                or parsed.scheme == "http"
                and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            ):
                raise ValueError(
                    "CORS origins must be explicit HTTPS, extension, or localhost origins"
                )
        # Fail closed in every real environment: only the test suite may run
        # without a strong job secret. A forgotten ENV=production must never
        # leave the internal maintenance endpoints on a known default.
        if self.ENV != "test" and (
            self.JOB_SECRET in {"", "dev-job-secret-token"} or len(self.JOB_SECRET) < 32
        ):
            raise ValueError(
                "JOB_SECRET must be separately configured (at least 32 characters) "
                "outside the test environment"
            )
        # Mock AI fail-closed: production me kabhi nahi (demo mode bhi nahi),
        # development me sirf explicit AI_DEMO_MODE=true par. Test suite
        # hamesha chalti hai. Runtime mock tabhi gina jata hai jab runtime
        # enabled ho; legacy provider hamesha gina jata hai.
        mock_selected = self.AI_PROVIDER == "mock" or (
            self.AI_RUNTIME_ENABLED and self.AI_RUNTIME_PROVIDER == "mock"
        )
        if mock_selected and self.ENV == "production":
            raise ValueError(
                "Mock AI provider is not allowed in production. Configure a real "
                "model: AI_PROVIDER=gemini with GEMINI_API_KEY, or "
                "AI_RUNTIME_PROVIDER=chat (Gemini cloud) / local (Ollama). "
                "Mock is demo-only and never runs in production."
            )
        if mock_selected and self.ENV == "development" and not self.AI_DEMO_MODE:
            raise ValueError(
                "Mock AI provider needs explicit demo mode in development: set "
                "AI_DEMO_MODE=true for a demo, or configure a real model "
                "(Gemini cloud / Ollama local)."
            )
        if self.ENV == "production" and self.AI_PROVIDER == "gemini" and not (
            self.GEMINI_API_KEY and self.GEMINI_API_KEY.strip()
        ):
            raise ValueError(
                "AI_PROVIDER=gemini in production requires GEMINI_API_KEY "
                "(server environment only, never committed)"
            )
        # Awaaz ke model/voice/language naam saaf ek-shabd wale hone
        # chahiye; whitespace/newline wala naam provider tak jayega hi
        # nahi. Dhyaan do: sirf voice ke liye cloud provider (inworld/
        # gemini) chuna ho aur key na ho to yahan crash jaan-boojh kar
        # NAHI hai — baaki app chalti hai, voice status not-ready aur
        # endpoint 503 (INWORLD_STT_NOT_CONFIGURED /
        # GEMINI_STT_NOT_CONFIGURED / GEMINI_TTS_NOT_CONFIGURED)
        # imaandaari se batata hai. Brain (AI_PROVIDER=gemini) wala
        # production fail-closed upar waisa hi hai.
        for _name, _value in (
            ("GEMINI_STT_MODEL", self.GEMINI_STT_MODEL),
            ("GEMINI_TTS_MODEL", self.GEMINI_TTS_MODEL),
            ("GEMINI_TTS_VOICE", self.GEMINI_TTS_VOICE),
            ("INWORLD_STT_MODEL", self.INWORLD_STT_MODEL),
            ("INWORLD_STT_LANGUAGE", self.INWORLD_STT_LANGUAGE),
            ("ELEVENLABS_STT_MODEL", self.ELEVENLABS_STT_MODEL),
            ("ELEVENLABS_TTS_MODEL", self.ELEVENLABS_TTS_MODEL),
        ):
            if _value != _value.strip() or any(
                ch.isspace() for ch in _value
            ):
                raise ValueError(
                    f"{_name} must be a single name without whitespace"
                )
        # ElevenLabs voice id URL path me jata hai: sirf saaf
        # akshar/ank/-/_ chalega, slash ya whitespace kabhi nahi.
        if self.ELEVENLABS_VOICE_ID and not _re.fullmatch(
            r"[A-Za-z0-9_-]+", self.ELEVENLABS_VOICE_ID
        ):
            raise ValueError(
                "ELEVENLABS_VOICE_ID must contain only letters, digits, '-' or '_'"
            )
        if self.AI_RUNTIME_ENABLED and self.AI_RUNTIME_PROVIDER == "chat" and not (
            self.AI_CHAT_ENDPOINT.strip() and self.AI_CHAT_MODEL.strip()
        ):
            raise ValueError(
                "AI_RUNTIME_PROVIDER=chat requires AI_CHAT_ENDPOINT and AI_CHAT_MODEL"
            )
        # Model/speech endpoint par API key header me jati hai: email/
        # booking provider jaisi hi sakhti — production me https,
        # userinfo/query/fragment kabhi nahi (key URL me ghus hi nahi
        # sakti, aur http par key saaf nahi jayegi). Local Ollama
        # endpoint operator ka apna hai: scheme http/https aur bina
        # userinfo/query ke hi chalega.
        for name, endpoint in (
            ("AI_CHAT_ENDPOINT", self.AI_CHAT_ENDPOINT),
            ("AI_STT_ENDPOINT", self.AI_STT_ENDPOINT),
            ("AI_TTS_ENDPOINT", self.AI_TTS_ENDPOINT),
        ):
            if endpoint.strip() and not _provider_endpoint_ok(
                endpoint.strip(), production=self.ENV == "production"
            ):
                raise ValueError(
                    f"{name} must be an HTTPS endpoint "
                    "(no credentials or query in the URL; http only on "
                    "localhost outside production)"
                )
        local_parsed = urlsplit(self.AI_LOCAL_ENDPOINT)
        if (
            local_parsed.scheme not in {"http", "https"}
            or not local_parsed.hostname
            or local_parsed.username
            or local_parsed.password
            or local_parsed.query
            or local_parsed.fragment
        ):
            raise ValueError(
                "AI_LOCAL_ENDPOINT must be an http/https URL without "
                "credentials or query"
            )
        import ipaddress

        for proxy in self.TRUSTED_PROXY_IPS:
            try:
                ipaddress.ip_address(proxy)
            except ValueError:
                raise ValueError(
                    "TRUSTED_PROXY_IPS must contain only IP addresses"
                ) from None
        # Form-saathi encryption key: di hai to sahi roop (base64/
        # base64url, theek 32 byte) hona hi chahiye, warna app start
        # nahi hogi — aadhi/galti wali key par PII kabhi nahi jayega.
        # Key khaali hai to feature band (503) rehta hai, baaki app
        # chalti hai; ye haalat /health me saaf dikhti hai.
        if self.form_saathi_encryption_configured:
            from app.services.form_crypto import parse_encryption_key

            try:
                parse_encryption_key(
                    self.FORM_SAATHI_ENCRYPTION_KEY.get_secret_value()
                )
            except ValueError:
                raise ValueError(
                    "FORM_SAATHI_ENCRYPTION_KEY must be base64/base64url "
                    "for exactly 32 bytes (server environment only, "
                    "never committed)"
                ) from None
        # Integrations fail-closed: provider chuna hai to poora config
        # chahiye, aadha-configured provider par app start nahi hogi
        # (production samet har env). provider=none hamesha chalega —
        # woh imaandaar stub hai, jhootha sent/booked kabhi nahi.
        if self.EMAIL_PROVIDER != "none":
            if not is_valid_email_address(self.EMAIL_FROM_ADDRESS):
                raise ValueError(
                    "EMAIL_PROVIDER selected requires a valid EMAIL_FROM_ADDRESS"
                )
            if any(ch in self.EMAIL_FROM_NAME for ch in "\r\n"):
                raise ValueError("EMAIL_FROM_NAME must not contain newlines")
        if self.EMAIL_PROVIDER in ("smtp", "gmail", "outlook"):
            host = self.EMAIL_SMTP_HOST.strip()
            if self.EMAIL_PROVIDER == "gmail" and not host:
                host = "smtp.gmail.com"
            if self.EMAIL_PROVIDER == "outlook" and not host:
                host = "smtp.office365.com"
            if not host or any(ch.isspace() for ch in host):
                raise ValueError("EMAIL_PROVIDER=smtp requires EMAIL_SMTP_HOST")
            has_user = bool(self.EMAIL_SMTP_USERNAME.strip())
            has_password = bool(
                self.EMAIL_SMTP_PASSWORD
                and self.EMAIL_SMTP_PASSWORD.get_secret_value()
            )
            if self.EMAIL_PROVIDER in ("gmail", "outlook") and not (
                has_user and has_password
            ):
                raise ValueError(
                    "EMAIL_PROVIDER=gmail/outlook requires "
                    "EMAIL_SMTP_USERNAME and EMAIL_SMTP_PASSWORD "
                    "(app password / OAuth setup, server environment only)"
                )
            if has_user != has_password:
                raise ValueError(
                    "EMAIL_SMTP_USERNAME and EMAIL_SMTP_PASSWORD must be "
                    "set together (server environment only)"
                )
            if self.ENV == "production" and not self.EMAIL_SMTP_USE_TLS:
                raise ValueError(
                    "EMAIL_SMTP_USE_TLS must stay true in production"
                )
            if self.EMAIL_PROVIDER in ("gmail", "outlook") and not (
                self.EMAIL_SMTP_USE_TLS
            ):
                # Gmail/Outlook SMTP (587 STARTTLS) bina TLS login
                # leta hi nahi; preset par TLS band = aadha config.
                raise ValueError(
                    "EMAIL_PROVIDER=gmail/outlook requires "
                    "EMAIL_SMTP_USE_TLS=true (587 STARTTLS)"
                )
        if self.EMAIL_PROVIDER == "http":
            if not _provider_endpoint_ok(
                self.EMAIL_HTTP_ENDPOINT, production=self.ENV == "production"
            ):
                raise ValueError(
                    "EMAIL_PROVIDER=http requires an HTTPS EMAIL_HTTP_ENDPOINT "
                    "(no credentials or query in the URL)"
                )
            if not (
                self.EMAIL_HTTP_API_KEY
                and self.EMAIL_HTTP_API_KEY.get_secret_value().strip()
            ):
                raise ValueError(
                    "EMAIL_PROVIDER=http requires EMAIL_HTTP_API_KEY "
                    "(server environment only, never committed)"
                )
        if self.EMAIL_PROVIDER == "microsoft_graph":
            # Aadha Graph config = app start nahi. Secret sirf server
            # .env (secure entry) se; chat/commit me kabhi nahi.
            for field_name, value in (
                ("EMAIL_GRAPH_TENANT_ID", self.EMAIL_GRAPH_TENANT_ID),
                ("EMAIL_GRAPH_CLIENT_ID", self.EMAIL_GRAPH_CLIENT_ID),
                ("EMAIL_GRAPH_USER_ID", self.EMAIL_GRAPH_USER_ID),
            ):
                if not value.strip() or any(
                    ch.isspace() for ch in value
                ):
                    raise ValueError(
                        "EMAIL_PROVIDER=microsoft_graph requires "
                        + field_name
                    )
            # Sender confirm mailbox id se bandha hai aur woh email
            # roop me hi confirm ho sakti hai; GUID user_id par
            # confirm kabhi ho hi nahi payega, isliye config par
            # hi saaf rok (UPN/mailbox email do).
            if not is_valid_email_address(
                self.EMAIL_GRAPH_USER_ID.strip()
            ):
                raise ValueError(
                    "EMAIL_PROVIDER=microsoft_graph requires "
                    "EMAIL_GRAPH_USER_ID as the sender mailbox "
                    "email/UPN (confirmable sender address)"
                )
            if not (
                self.EMAIL_GRAPH_CLIENT_SECRET
                and self.EMAIL_GRAPH_CLIENT_SECRET.get_secret_value().strip()
            ):
                raise ValueError(
                    "EMAIL_PROVIDER=microsoft_graph requires "
                    "EMAIL_GRAPH_CLIENT_SECRET (server environment "
                    "only, never committed)"
                )
        if self.BOOKING_PROVIDER == "http":
            if not _provider_endpoint_ok(
                self.BOOKING_HTTP_ENDPOINT, production=self.ENV == "production"
            ):
                raise ValueError(
                    "BOOKING_PROVIDER=http requires an HTTPS "
                    "BOOKING_HTTP_ENDPOINT (no credentials or query in the URL)"
                )
            if not (
                self.BOOKING_HTTP_API_KEY
                and self.BOOKING_HTTP_API_KEY.get_secret_value().strip()
            ):
                raise ValueError(
                    "BOOKING_PROVIDER=http requires BOOKING_HTTP_API_KEY "
                    "(server environment only, never committed)"
                )
        if self.ENV == "production":
            # Fail-closed: production me database aur brain dono asal me
            # configure hone chahiye, default/localhost par chupke se nahi.
            if "DATABASE_URL" not in self.model_fields_set:
                raise ValueError(
                    "DATABASE_URL must be explicitly configured in production"
                )
            if not self.AI_RUNTIME_ENABLED:
                raise ValueError(
                    "AI_RUNTIME_ENABLED=true is required in production "
                    "(brain is the core component)"
                )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
