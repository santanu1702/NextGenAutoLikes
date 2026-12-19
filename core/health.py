"""Optional tiny HTTP server (PORT env) for hosts that need a health check."""
import logging

from aiohttp import web

import config

log = logging.getLogger("FFLike.health")
_runner = None


async def start() -> None:
    global _runner
    if not config.PORT:
        return
    app = web.Application()
    app.router.add_get("/", lambda r: web.Response(text=f"{config.BOT_NAME} is running"))
    app.router.add_get("/health", lambda r: web.Response(text="OK"))
    _runner = web.AppRunner(app)
    await _runner.setup()
    await web.TCPSite(_runner, "0.0.0.0", config.PORT).start()
    log.info("Health server on port %s", config.PORT)


async def stop() -> None:
    if _runner is not None:
        await _runner.cleanup()
