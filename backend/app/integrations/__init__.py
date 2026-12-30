"""Integrations package: config se provider chunav (factory).

Config validator pehle hi aadha-configured provider par app rok deta
hai, isliye yahan provider banna surakshit hai. Secret sirf yahan
config se adapter tak jata hai — response/log me kabhi nahi.
"""

from app.config import Settings, get_settings
from app.integrations.base import (
    BookingProvider,
    BookingRequestData,
    BookingResult,
    EmailMessage,
    EmailProvider,
    EmailSendResult,
    StubBookingProvider,
    StubEmailProvider,
)
from app.integrations.booking_providers import HttpBookingProvider
from app.integrations.email_providers import (
    HttpEmailProvider,
    MicrosoftGraphEmailProvider,
    SmtpEmailProvider,
)

__all__ = [
    "BookingProvider",
    "BookingRequestData",
    "BookingResult",
    "EmailMessage",
    "EmailProvider",
    "EmailSendResult",
    "HttpBookingProvider",
    "HttpEmailProvider",
    "MicrosoftGraphEmailProvider",
    "SmtpEmailProvider",
    "StubBookingProvider",
    "StubEmailProvider",
    "build_booking_provider",
    "build_email_provider",
]


def build_email_provider(settings: Settings | None = None) -> EmailProvider:
    settings = settings or get_settings()
    if settings.EMAIL_PROVIDER in ("smtp", "gmail", "outlook"):
        host = settings.EMAIL_SMTP_HOST.strip() or (
            "smtp.gmail.com"
            if settings.EMAIL_PROVIDER == "gmail"
            else "smtp.office365.com"
            if settings.EMAIL_PROVIDER == "outlook"
            else settings.EMAIL_SMTP_HOST
        )
        return SmtpEmailProvider(
            name=settings.EMAIL_PROVIDER,
            host=host,
            port=settings.EMAIL_SMTP_PORT,
            from_address=settings.EMAIL_FROM_ADDRESS,
            from_name=settings.EMAIL_FROM_NAME,
            username=settings.EMAIL_SMTP_USERNAME,
            password=(
                settings.EMAIL_SMTP_PASSWORD.get_secret_value()
                if settings.EMAIL_SMTP_PASSWORD
                else None
            ),
            use_tls=settings.EMAIL_SMTP_USE_TLS,
            timeout_seconds=settings.EMAIL_SMTP_TIMEOUT_SECONDS,
        )
    if settings.EMAIL_PROVIDER == "microsoft_graph":
        return MicrosoftGraphEmailProvider(
            tenant_id=settings.EMAIL_GRAPH_TENANT_ID,
            client_id=settings.EMAIL_GRAPH_CLIENT_ID,
            client_secret=(
                settings.EMAIL_GRAPH_CLIENT_SECRET.get_secret_value()
                if settings.EMAIL_GRAPH_CLIENT_SECRET
                else ""
            ),
            user_id=settings.EMAIL_GRAPH_USER_ID,
            from_address=settings.EMAIL_FROM_ADDRESS,
            timeout_seconds=settings.EMAIL_GRAPH_TIMEOUT_SECONDS,
        )
    if settings.EMAIL_PROVIDER == "http":
        return HttpEmailProvider(
            endpoint=settings.EMAIL_HTTP_ENDPOINT,
            api_key=(
                settings.EMAIL_HTTP_API_KEY.get_secret_value()
                if settings.EMAIL_HTTP_API_KEY
                else ""
            ),
            from_address=settings.EMAIL_FROM_ADDRESS,
            from_name=settings.EMAIL_FROM_NAME,
            timeout_seconds=settings.EMAIL_HTTP_TIMEOUT_SECONDS,
        )
    return StubEmailProvider()


def build_booking_provider(settings: Settings | None = None) -> BookingProvider:
    settings = settings or get_settings()
    if settings.BOOKING_PROVIDER == "http":
        return HttpBookingProvider(
            endpoint=settings.BOOKING_HTTP_ENDPOINT,
            api_key=(
                settings.BOOKING_HTTP_API_KEY.get_secret_value()
                if settings.BOOKING_HTTP_API_KEY
                else ""
            ),
            timeout_seconds=settings.BOOKING_HTTP_TIMEOUT_SECONDS,
        )
    return StubBookingProvider()
