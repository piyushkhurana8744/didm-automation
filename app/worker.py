"""Dedicated owned-server worker: python -m app.worker (no HTTP listener).

Requires DIDM_EXECUTION_ROLE=worker, DIDM_WORKER_ENABLED=true and an owner ID.
Do not run as a Vercel request/background function.
"""
import asyncio
import signal
import os
import threading

from .config import settings
from .db_runtime import DatabaseConfigurationError
from .main import create_app


def shutdown_watchdog(seconds=30):
    # A separate daemon thread works even if synchronous lifespan cleanup blocks
    # the event loop. This is armed only by the dedicated worker entry point.
    timer = threading.Timer(seconds, lambda: os._exit(1))
    timer.daemon = True
    timer.start()
    return timer


async def run():
    if settings.execution_role != "worker" or not settings.worker_enabled or not settings.worker_owner_id:
        raise DatabaseConfigurationError("Explicit worker role, enablement and owner ID required.")
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    app = create_app(settings, defer_database=True)
    watchdog = None
    def stop():
        nonlocal watchdog
        app.state.work_gate.stop()
        if watchdog is None:
            # A blocked provider/thread must not keep this worker alive forever.
            # Process exit closes all sockets; durable sending claims stay quarantined.
            watchdog = shutdown_watchdog()
        stopped.set()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop)
    try:
        async with app.router.lifespan_context(app):
            while not stopped.is_set():
                try:
                    # Detect idle ownership loss too; a timeout permanently stops
                    # this process rather than scheduling a reconnect/takeover.
                    await asyncio.wait_for(asyncio.to_thread(app.state.work_gate.check), timeout=6)
                except Exception:
                    stop()
                try:
                    await asyncio.wait_for(stopped.wait(), timeout=1)
                except asyncio.TimeoutError:
                    pass
    finally:
        # Keep the watchdog armed if threads have not drained. They must not
        # survive indefinitely in ThreadPoolExecutor's interpreter-exit join.
        if watchdog and app.state.work_gate.active == 0:
            watchdog.cancel()


if __name__ == "__main__":
    asyncio.run(run())
