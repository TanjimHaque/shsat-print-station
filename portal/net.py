"""Small HTTP helpers shared by the cloud source adapters."""

from __future__ import annotations

import time
import urllib.error
import urllib.request

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def fetch(url: str, timeout: int = 30, retries: int = 2,
          headers: dict | None = None) -> bytes:
    """GET *url* and return the body, retrying transient failures."""
    last: Exception | None = None
    for attempt in range(retries + 1):
        req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as exc:
            last = exc
            if exc.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(0.6 * (attempt + 1))
                continue
            raise
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last = exc
            if attempt < retries:
                time.sleep(0.6 * (attempt + 1))
                continue
            raise
    raise last  # pragma: no cover


def download(url: str, dest_path: str, max_bytes: int, timeout: int = 180) -> int:
    """Stream *url* into *dest_path*, enforcing a size cap. Returns byte count."""
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    total = 0
    tmp = dest_path + ".part"
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        length = resp.headers.get("Content-Length")
        if length and int(length) > max_bytes:
            raise ValueError(f"file too large ({int(length)} bytes)")
        with open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1024 * 256)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    fh.close()
                    raise ValueError("file too large")
                fh.write(chunk)
    import os

    os.replace(tmp, dest_path)
    return total
