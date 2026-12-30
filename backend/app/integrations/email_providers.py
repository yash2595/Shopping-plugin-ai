"""Email adapters: SMTP presets (Gmail/Outlook), Microsoft Graph
aur generic HTTP API. Provider sirf config se badalta hai; har
adapter wahi EmailMessage leta hai aur wahi EmailSendResult deta
hai, isliye sick-leave jaisa flow provider se alag rehta hai.

HTTP adapter ka contract (kisi bhi provider ke saamne adapter lagane
ke liye saaf dhaancha):
  POST {EMAIL_HTTP_ENDPOINT}
  Authorization: Bearer {EMAIL_HTTP_API_KEY}   (header me, URL me kabhi nahi)
  Idempotency-Key: {key}
  JSON: {"from": {"address": ..., "name": ...}, "to": [...],
         "subject": ..., "text": ..., "idempotency_key": ...}
  Safal jawab (2xx): JSON me "id" ya "message_id" zaroor ho — wahi
  asal provider message id record hota hai. Id na mile to imaandaar
  fail (bheja gaya daava nahi), chahe status 2xx ho.

SMTP me server koi id wapas nahi deta; bheje gaye Message-ID header
ki value hi record hoti hai, aur saboot hai server ka bina-refusal
accept karna. Refusal/auth/server error par sirf error code wapas
jata hai, server ka raw text (PII/secret leak ka raasta) kabhi nahi.
"""

import logging
import smtplib
import ssl
import threading
import time
from email.headerregistry import Address
from email.message import EmailMessage as MimeMessage
from email.utils import format_datetime, make_msgid
from datetime import datetime, timezone
from typing import Optional
from urllib.parse import quote

import httpx

from app.integrations.base import EmailMessage, EmailSendResult

logger = logging.getLogger("ai_shopping_copilot.integrations")


def _fail(provider: str, code: str, reason: str) -> EmailSendResult:
    # Log me sirf provider + code; recipient/subject/body/secret kabhi nahi.
    logger.warning("email send failed provider=%s code=%s", provider, code)
    return EmailSendResult(
        sent=False, provider=provider, error_code=code, reason=reason
    )


class _GraphTokenError(Exception):
    """Token na milne ki wajah sirf code me; raw jawab kabhi nahi."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class SmtpEmailProvider:
    name = "smtp"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        from_address: str,
        from_name: str = "",
        username: str = "",
        password: Optional[str] = None,
        use_tls: bool = True,
        timeout_seconds: float = 15,
        smtp_factory=None,
        name: str = "smtp",
    ):
        self.host = host
        self.port = port
        self.from_address = from_address
        self.from_name = from_name
        self.username = username
        self._password = password
        self.use_tls = use_tls
        self.timeout_seconds = timeout_seconds
        # Tests apna fake factory de sakte hain; asal me stdlib smtplib.
        self._smtp_factory = smtp_factory or smtplib.SMTP
        self.name = name

    def _build_mime(self, message: EmailMessage) -> tuple[MimeMessage, str]:
        domain = self.from_address.rsplit("@", 1)[-1]
        message_id = make_msgid(domain=domain)
        mime = MimeMessage()
        if self.from_name:
            local, _, host = self.from_address.partition("@")
            mime["From"] = Address(self.from_name, local, host)
        else:
            mime["From"] = self.from_address
        mime["To"] = message.to_address
        mime["Subject"] = message.subject
        mime["Message-ID"] = message_id
        mime["Date"] = format_datetime(datetime.now(timezone.utc))
        # Provider/server taraf bhi dohra bhejna rokne ka sanket.
        mime["X-Idempotency-Key"] = message.idempotency_key
        mime.set_content(message.body_text)
        return mime, message_id

    def send(self, message: EmailMessage) -> EmailSendResult:
        mime, message_id = self._build_mime(message)
        try:
            with self._smtp_factory(
                self.host, self.port, timeout=self.timeout_seconds
            ) as server:
                if self.use_tls:
                    server.starttls(context=ssl.create_default_context())
                if self.username:
                    server.login(self.username, self._password or "")
                refused = server.send_message(
                    mime,
                    from_addr=self.from_address,
                    to_addrs=[message.to_address],
                )
        except smtplib.SMTPAuthenticationError as exc:
            return _fail(
                self.name,
                f"smtp_auth_{exc.smtp_code}",
                "Email server ne login nahi mana. Account ki setting "
                "server par jaanchni hogi; email bheja nahi gaya.",
            )
        except smtplib.SMTPRecipientsRefused as exc:
            codes = sorted(
                {
                    int(v[0])
                    for v in (exc.recipients or {}).values()
                    if v and str(v[0]).isdigit()
                }
            )
            return _fail(
                self.name,
                f"smtp_{codes[0]}" if codes else "smtp_recipient_refused",
                "Email server ne recipient ka pata nahi mana; "
                "email bheja nahi gaya.",
            )
        except smtplib.SMTPResponseException as exc:
            return _fail(
                self.name,
                f"smtp_{exc.smtp_code}",
                f"Email server ne bhejna mana kiya (code {exc.smtp_code}); "
                "email bheja nahi gaya.",
            )
        except (OSError, smtplib.SMTPException):
            return _fail(
                self.name,
                "smtp_unreachable",
                "Email server tak pahuncha nahi gaya; email bheja nahi gaya. "
                "Thodi der baad dobara koshish karo.",
            )
        if refused:
            # Kuch recipient refuse hue: poora bheja daava jhooth hoga.
            codes = sorted(
                {int(v[0]) for v in refused.values() if v and str(v[0]).isdigit()}
            )
            code = f"smtp_{codes[0]}" if codes else "smtp_recipient_refused"
            return _fail(
                self.name,
                code,
                "Email server ne recipient ko email nahi diya; "
                "bheja nahi gaya mana jayega.",
            )
        logger.info("email sent provider=%s", self.name)
        return EmailSendResult(
            sent=True, provider=self.name, provider_message_id=message_id
        )


class HttpEmailProvider:
    name = "http"

    def __init__(
        self,
        *,
        endpoint: str,
        api_key: str,
        from_address: str,
        from_name: str = "",
        timeout_seconds: float = 15,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.endpoint = endpoint
        self._api_key = api_key
        self.from_address = from_address
        self.from_name = from_name
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def send(self, message: EmailMessage) -> EmailSendResult:
        payload = {
            "from": {"address": self.from_address, "name": self.from_name or None},
            "to": [message.to_address],
            "subject": message.subject,
            "text": message.body_text,
            "idempotency_key": message.idempotency_key,
        }
        headers = {
            # Key sirf header me; URL me kabhi nahi.
            "Authorization": f"Bearer {self._api_key}",
            "Idempotency-Key": message.idempotency_key,
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                response = client.post(self.endpoint, json=payload, headers=headers)
        except httpx.HTTPError:
            return _fail(
                self.name,
                "http_unreachable",
                "Email provider tak pahuncha nahi gaya; email bheja nahi "
                "gaya. Thodi der baad dobara koshish karo.",
            )
        if response.status_code >= 300:
            return _fail(
                self.name,
                f"http_{response.status_code}",
                f"Email provider ne bhejna mana kiya "
                f"(code {response.status_code}); email bheja nahi gaya.",
            )
        try:
            data = response.json()
        except ValueError:
            data = None
        message_id = None
        if isinstance(data, dict):
            raw = data.get("id") or data.get("message_id")
            if isinstance(raw, (str, int)) and str(raw).strip():
                message_id = str(raw).strip()[:255]
        if not message_id:
            return _fail(
                self.name,
                "http_invalid_response",
                "Email provider ne message id nahi diya, isliye bheja gaya "
                "pakka nahi kaha ja sakta.",
            )
        logger.info("email sent provider=http")
        return EmailSendResult(
            sent=True, provider=self.name, provider_message_id=message_id
        )


class MicrosoftGraphEmailProvider:
    """Outlook / Microsoft 365 official mail Microsoft Graph se.

    OAuth2 client-credentials (app-only) flow:
      POST https://login.microsoftonline.com/{tenant}/oauth2/v2.0/token
        body (form): grant_type=client_credentials, client_id,
        client_secret, scope=https://graph.microsoft.com/.default
      POST https://graph.microsoft.com/v1.0/users/{mailbox}/sendMail
        Authorization: Bearer {token}   (header me, URL me kabhi nahi)

    App-only token ke saath /me nahi chalta (koi signed-in user nahi
    hai), isliye sender mailbox ka user id/UPN config se aata hai.
    Azure app ko application permission Mail.Send + admin consent
    chahiye (docs/DEPLOYMENT.md). Client secret sirf token request
    ki body me jata hai; token sirf Authorization header me. Dono
    URL/log/response me kabhi nahi.

    Graph sendMail safal hone par 202 Accepted deta hai aur koi
    message id wapas nahi deta. Imaandaar saboot wahi hai: 202 =
    Microsoft ne email accept kiya. provider_message_id invent
    nahi hota (None rehta hai) aur result ke reason me saaf likha
    hota hai ki id provider ne nahi diya. 4xx/5xx par sent daava
    kabhi nahi; sirf error code wapas jata hai, provider ka raw
    text (PII/secret leak ka raasta) kabhi nahi.

    Token expiry (expires_in) tak cache hota hai, 60 second pehle
    hi purana mana jata hai. 401 aaye to cache saaf karke ek baar
    naya token lekar dobara koshish hoti hai (401 ka matlab hai
    pehli koshish accept hi nahi hui, dohra bhejna nahi hoga).
    """

    name = "microsoft_graph"

    # 202 par user/record ke liye saaf note: id provider ne nahi diya.
    ACCEPTED_NO_ID_REASON = (
        "Outlook/Microsoft 365 ne email accept kar liya hai (202). "
        "Provider ne message id nahi diya, isliye id record me "
        "khaali hai — id invent nahi kiya gaya."
    )

    def __init__(
        self,
        *,
        tenant_id: str,
        client_id: str,
        client_secret: str,
        user_id: str,
        from_address: str = "",
        timeout_seconds: float = 15,
        transport: Optional[httpx.BaseTransport] = None,
        graph_base_url: str = "https://graph.microsoft.com/v1.0",
        login_base_url: str = "https://login.microsoftonline.com",
        time_fn=None,
    ):
        self._tenant_id = tenant_id
        self._client_id = client_id
        self._client_secret = client_secret
        self.user_id = user_id
        self.from_address = from_address
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self.graph_base_url = graph_base_url.rstrip("/")
        self.login_base_url = login_base_url.rstrip("/")
        # Tests apni ghadi de sakte hain; asal me time.monotonic.
        self._time_fn = time_fn or time.monotonic
        self._token: Optional[str] = None
        self._token_expires_at: float = 0.0
        self._token_lock = threading.Lock()

    def _fetch_token(self, client: httpx.Client) -> Optional[str]:
        """Naya access token; fail ho to None (wajah caller deta hai).

        Secret sirf form body me. Jawab ka raw text kabhi bahar nahi.
        """
        tenant = quote(self._tenant_id, safe=".-")
        try:
            response = client.post(
                f"{self.login_base_url}/{tenant}/oauth2/v2.0/token",
                data={
                    "grant_type": "client_credentials",
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "scope": "https://graph.microsoft.com/.default",
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError:
            raise _GraphTokenError("graph_token_unreachable") from None
        if response.status_code >= 300:
            raise _GraphTokenError(f"graph_token_{response.status_code}")
        try:
            data = response.json()
        except ValueError:
            data = None
        token = data.get("access_token") if isinstance(data, dict) else None
        if not isinstance(token, str) or not token.strip():
            raise _GraphTokenError("graph_token_invalid_response")
        expires_in = data.get("expires_in")
        try:
            ttl = float(expires_in)
        except (TypeError, ValueError):
            ttl = 0.0
        # Expiry pata na ho to cache par bharosa nahi: har baar naya
        # token. Pata ho to 60s pehle hi purana maan lo.
        self._token = token
        self._token_expires_at = (
            self._time_fn() + ttl - 60 if ttl > 60 else 0.0
        )
        return token

    def _get_token(
        self, client: httpx.Client, *, force_refresh: bool = False
    ) -> str:
        with self._token_lock:
            if (
                not force_refresh
                and self._token
                and self._time_fn() < self._token_expires_at
            ):
                return self._token
            if force_refresh:
                self._token = None
                self._token_expires_at = 0.0
            return self._fetch_token(client)

    def _send_once(
        self, client: httpx.Client, token: str, message: EmailMessage
    ) -> httpx.Response:
        user = quote(self.user_id, safe="@._-")
        payload = {
            "message": {
                "subject": message.subject,
                "body": {
                    "contentType": "Text",
                    "content": message.body_text,
                },
                "toRecipients": [
                    {"emailAddress": {"address": message.to_address}}
                ],
            },
            "saveToSentItems": True,
        }
        return client.post(
            f"{self.graph_base_url}/users/{user}/sendMail",
            json=payload,
            headers={
                # Token sirf header me; URL me kabhi nahi.
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
        )

    def send(self, message: EmailMessage) -> EmailSendResult:
        try:
            with httpx.Client(
                timeout=self.timeout_seconds, transport=self._transport
            ) as client:
                token = self._get_token(client)
                response = self._send_once(client, token, message)
                if response.status_code == 401:
                    # Token purana/radd: cache saaf, naya token, ek
                    # hi dobara koshish. Pehli koshish accept nahi
                    # hui thi, isliye dohra email nahi jayega.
                    token = self._get_token(client, force_refresh=True)
                    response = self._send_once(client, token, message)
        except _GraphTokenError as exc:
            return _fail(
                self.name,
                exc.code,
                "Outlook/Microsoft 365 ka login token nahi mila "
                f"({exc.code}); email bheja nahi gaya. Server par "
                "Azure app ki setting jaanchni hogi.",
            )
        except httpx.HTTPError:
            return _fail(
                self.name,
                "graph_unreachable",
                "Outlook/Microsoft 365 tak pahuncha nahi gaya; email "
                "bheja nahi gaya. Thodi der baad dobara koshish karo.",
            )
        if response.status_code == 202:
            logger.info("email sent provider=microsoft_graph")
            return EmailSendResult(
                sent=True,
                provider=self.name,
                provider_message_id=None,
                reason=self.ACCEPTED_NO_ID_REASON,
            )
        if response.status_code == 429:
            return _fail(
                self.name,
                "graph_429",
                "Outlook/Microsoft 365 ne abhi bhejna roka hai "
                "(code 429, zyada koshishein); email bheja nahi "
                "gaya. Thodi der baad dobara koshish karo.",
            )
        return _fail(
            self.name,
            f"graph_{response.status_code}",
            "Outlook/Microsoft 365 ne bhejna mana kiya "
            f"(code {response.status_code}); email bheja nahi gaya.",
        )
