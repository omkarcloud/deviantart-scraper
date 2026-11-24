"""Configuration for the DeviantArt Scraper. Everything can be set with an environment
variable; the defaults work out of the box.

    PORT               port the API listens on (default 8000)
    DEVIANTART_PROXY   proxy URL for every request, e.g. http://user:pass@host:port
                       (default: none, requests go out from your own connection).
                       A home or office connection needs no proxy. DeviantArt refuses
                       cloud servers (AWS, Google Cloud), so on one set a residential proxy.

Everything else below is a plain constant with a working default.
"""
import os

PORT = int(os.environ.get("PORT", "8000"))

DEVIANTART_PROXY = os.environ.get("DEVIANTART_PROXY") or None


# ---- what the code reads off config: defaults for a direct run ----
DEVIANTART_BUSY_PAUSE = 1.0
DEVIANTART_BUSY_RETRIES = 6
DEVIANTART_DOWNLOAD_LINKS = False
DEVIANTART_EXIT = DEVIANTART_PROXY      # the exit every session leaves through: your proxy, or direct
DEVIANTART_MATURE_IMAGE_LINKS = False
DEVIANTART_TOKEN_EXIT = None
DEVIANTART_TOKEN_MAX_AGE = 1800
MAX_RETRIES = 3
RETRY_BACKOFF = 2
