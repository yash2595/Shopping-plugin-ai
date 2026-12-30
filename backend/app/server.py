"""Production server entrypoint: python -m app.server

Uvicorn yahin se chalta hai taaki workers/timeout/graceful-shutdown ki
setting ek jagah, config se aaye — Dockerfile/compose me bikhri na ho.
Proxy headers uvicorn ko nahi diye jate (proxy_headers=False): asal
client IP ki pehchan app ke andar TRUSTED_PROXY_IPS se hoti hai, warna
koi bhi X-Forwarded-For bana kar rate limit ghuma sakta tha.
"""

import os

import uvicorn

from app.config import get_settings


def main() -> None:
    settings = get_settings()
    uvicorn.run(
        "app.main:app",
        host=settings.SERVER_HOST,
        port=int(os.environ.get("PORT") or settings.SERVER_PORT),  # Render PORT deta hai
        workers=settings.SERVER_WORKERS,
        timeout_keep_alive=settings.SERVER_KEEP_ALIVE_SECONDS,
        timeout_graceful_shutdown=settings.SERVER_GRACEFUL_SHUTDOWN_SECONDS,
        limit_concurrency=settings.SERVER_LIMIT_CONCURRENCY,
        proxy_headers=False,
        access_log=False,  # structured access log app.observability deta hai
        server_header=False,
        date_header=False,
    )


if __name__ == "__main__":
    main()
