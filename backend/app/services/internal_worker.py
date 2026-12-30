"""Web process ke andar ka background loop (due kaam ke liye).

Render par alag worker process nahi hai, isliye scheduled task /
reminder / bill due pehle live me chalta hi nahi tha (run_count 0
reh jata tha). Ye loop web process ke lifespan ke saath chalta hai
aur wahi existing service code istemal karta hai jo alag worker
(``app.ai.worker``) chalata hai:

- ``CalendarService.process_due`` — reminder + bill notification
- ``ParityService.run_due_scheduled`` — scheduled task claim +
  workflow + notification

Duplicate-safe hai kyunki dono raaste atomic claim + dedupe_key
par khade hain: loop aur alag worker dono chal bhi jayein to ek
due pal ek hi baar chalega. Band karna ho to env me
``INTERNAL_WORKER_ENABLED=false``; test env me default band hai
(``Settings.internal_worker_enabled``) taaki suite asal DB ko
na chhue — test chahe to ``run_due_once`` seedha chala sakta hai.
"""

import asyncio
import logging

logger = logging.getLogger("ai_shopping_copilot.internal_worker")


def _process_calendar_due(session_factory) -> dict:
    from app.services.calendar_service import CalendarService

    with session_factory() as db:
        return CalendarService().process_due(db)


async def run_due_once(session_factory=None) -> dict:
    """Ek cycle: reminder/bill due + scheduled due, dono asal code se.

    Ek hissa fail ho to dusra phir bhi chalta hai; fail wala agle
    cycle me imaandaari se dobara koshish karega (claim idempotent
    hai, duplicate nahi banta). Exception ka text/SQL kabhi log
    nahi hota, sirf type.
    """
    if session_factory is None:
        from app.db import SessionLocal

        session_factory = SessionLocal
    result: dict = {
        "reminder_notifications_created": 0,
        "bill_notifications_created": 0,
        "scheduled_tasks_fired": 0,
        "scheduled_notifications_created": 0,
        "errors": [],
    }
    try:
        calendar = await asyncio.to_thread(
            _process_calendar_due, session_factory
        )
        result.update(calendar)
    except Exception as exc:  # noqa: BLE001 - agla cycle retry karega
        logger.warning(
            "internal worker calendar due failed type=%s",
            type(exc).__name__,
        )
        result["errors"].append("calendar_due")
    try:
        from app.services.parity_service import ParityService

        with session_factory() as db:
            scheduled = await ParityService().run_due_scheduled(db)
        result["scheduled_tasks_fired"] = scheduled.get(
            "scheduled_tasks_fired", 0
        )
        result["scheduled_notifications_created"] = scheduled.get(
            "scheduled_notifications_created", 0
        )
    except Exception as exc:  # noqa: BLE001 - agla cycle retry karega
        logger.warning(
            "internal worker scheduled due failed type=%s",
            type(exc).__name__,
        )
        result["errors"].append("scheduled_due")
    return result


async def internal_worker_loop(
    stop_event: asyncio.Event,
    *,
    interval_seconds: float,
    session_factory=None,
) -> None:
    """Pehla cycle turant, phir har interval par, stop tak."""
    while not stop_event.is_set():
        await run_due_once(session_factory)
        try:
            await asyncio.wait_for(
                stop_event.wait(), timeout=interval_seconds
            )
        except TimeoutError:
            pass


def start_internal_worker(settings) -> tuple[asyncio.Task, asyncio.Event] | None:
    """Settings ke hisaab se loop shuru karo; band ho to None."""
    if not settings.internal_worker_enabled:
        logger.info("internal worker disabled by settings")
        return None
    stop_event = asyncio.Event()
    task = asyncio.create_task(
        internal_worker_loop(
            stop_event,
            interval_seconds=settings.INTERNAL_WORKER_INTERVAL_SECONDS,
        ),
        name="vaani-internal-worker",
    )
    logger.info(
        "internal worker started interval_seconds=%s",
        settings.INTERNAL_WORKER_INTERVAL_SECONDS,
    )
    return task, stop_event


async def stop_internal_worker(
    handle: tuple[asyncio.Task, asyncio.Event] | None,
) -> None:
    if handle is None:
        return
    task, stop_event = handle
    stop_event.set()
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
