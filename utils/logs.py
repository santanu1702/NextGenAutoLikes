"""Console + rotating-file logging."""
import logging
from logging.handlers import RotatingFileHandler

import config

_configured = False


def setup_logging() -> logging.Logger:
    global _configured
    log = logging.getLogger("FFLike")
    if _configured:
        return log
    fmt = logging.Formatter("[%(asctime)s - %(levelname)s] - %(name)s: %(message)s", "%d-%b-%y %H:%M:%S")
    handlers = [logging.StreamHandler()]
    try:
        handlers.append(RotatingFileHandler("log.txt", maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"))
    except OSError:
        pass
    root = logging.getLogger()
    for h in handlers:
        h.setFormatter(fmt)
        root.addHandler(h)
    root.setLevel(getattr(logging, config.LOG_LEVEL, logging.INFO))
    # Our HTTP client logs URLs that contain the API key — keep libraries quiet.
    for noisy in ("pyrogram", "aiohttp", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _configured = True
    return log
