"""
HelloBob config client.

Fetches per-tenant assistant configuration from the HelloBob app via the
public endpoint /api/public/agent/config.

Two modes:
  - DNIS  : inbound SIP call → lookup by dialed E.164 number
  - ORG   : web test room    → lookup by org_id (carried in room metadata)

Auth: HMAC-SHA256 over `${timestamp}.${payload}` using WORKER_SHARED_SECRET.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import time
from typing import Any

import httpx

log = logging.getLogger("hellobob.config")

BASE_URL = os.environ.get("HELLOBOB_BASE_URL", "https://hellobob.pro").rstrip("/")
SHARED_SECRET = os.environ.get("WORKER_SHARED_SECRET", "")
TIMEOUT_S = float(os.environ.get("HELLOBOB_CONFIG_TIMEOUT", "5"))


def _sign(payload: str) -> tuple[str, str]:
    if not SHARED_SECRET:
        raise RuntimeError("WORKER_SHARED_SECRET is not set")
    ts = str(int(time.time()))
    msg = f"{ts}.{payload}".encode()
    sig = hmac.new(SHARED_SECRET.encode(), msg, hashlib.sha256).hexdigest()
    return ts, sig


async def _fetch(params: dict[str, str], signed_payload: str) -> dict[str, Any]:
    ts, sig = _sign(signed_payload)
    headers = {"x-hb-timestamp": ts, "x-hb-signature": sig}
    url = f"{BASE_URL}/api/public/agent/config"
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        r = await client.get(url, params=params, headers=headers)
        r.raise_for_status()
        return r.json()


async def fetch_config_by_dnis(dnis: str) -> dict[str, Any]:
    """Inbound SIP: lookup config by the dialed E.164 number."""
    log.info("fetch_config_by_dnis dnis=%s", dnis)
    return await _fetch({"dnis": dnis}, dnis)


async def fetch_config_by_org(org_id: str) -> dict[str, Any]:
    """Web test: lookup config by org_id (from room metadata)."""
    log.info("fetch_config_by_org org_id=%s", org_id)
    return await _fetch({"org_id": org_id}, org_id)
