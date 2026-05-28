"""
HelloBob LiveKit agent.

Routes:
  - Web test rooms (name starts with "web-test-"): config via org_id from
    room.metadata (fallback: first non-agent participant metadata).
  - SIP inbound rooms: config via DNIS read from the SIP participant
    attributes (`sip.trunkPhoneNumber` or `sip.phoneNumber`).

Requires env:
  LIVEKIT_URL, LIVEKIT_API_KEY, LIVEKIT_API_SECRET
  OPENAI_API_KEY, DEEPGRAM_API_KEY, CARTESIA_API_KEY
  HELLOBOB_BASE_URL, WORKER_SHARED_SECRET
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any

from livekit import rtc
from livekit.agents import (
    Agent,
    AgentSession,
    JobContext,
    WorkerOptions,
    cli,
)
from livekit.plugins import cartesia, deepgram, openai, silero

from config_client import fetch_config_by_dnis, fetch_config_by_org

log = logging.getLogger("hellobob.agent")
logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"))

AGENT_NAME = os.environ.get("LIVEKIT_AGENT_NAME", "hellobob")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _is_web_test(room: rtc.Room) -> bool:
    return (room.name or "").startswith("web-test-")


def _parse_metadata(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        return json.loads(raw)
    except Exception:
        return {}


async def _wait_for_sip_participant(
    room: rtc.Room, timeout_s: float = 10.0
) -> rtc.RemoteParticipant | None:
    """Wait for a SIP participant to join (they may arrive after the agent)."""
    deadline = asyncio.get_event_loop().time() + timeout_s
    while asyncio.get_event_loop().time() < deadline:
        for p in room.remote_participants.values():
            if p.kind == rtc.ParticipantKind.PARTICIPANT_KIND_SIP:
                return p
            attrs = getattr(p, "attributes", {}) or {}
            if any(k.startswith("sip.") for k in attrs):
                return p
        await asyncio.sleep(0.1)
    return None


def _extract_dnis(sip_participant: rtc.RemoteParticipant) -> str | None:
    attrs = getattr(sip_participant, "attributes", {}) or {}
    return attrs.get("sip.trunkPhoneNumber") or attrs.get("sip.phoneNumber")


def _extract_org_id(room: rtc.Room) -> str | None:
    meta = _parse_metadata(room.metadata)
    if meta.get("org_id"):
        return meta["org_id"]
    # Fallback: scan non-agent participants
    for p in room.remote_participants.values():
        pmeta = _parse_metadata(getattr(p, "metadata", None))
        if pmeta.get("org_id"):
            return pmeta["org_id"]
    return None


# ---------------------------------------------------------------------------
# Agent construction
# ---------------------------------------------------------------------------

def build_agent(config: dict[str, Any]) -> Agent:
    """Build the Agent instance from HelloBob config payload."""
    instructions = config.get("system_prompt") or config.get("instructions") or (
        "Tu es l'assistant téléphonique de cette entreprise. Réponds en français, "
        "sois bref, chaleureux et professionnel."
    )
    greeting = config.get("greeting") or "Bonjour, comment puis-je vous aider ?"

    agent = Agent(instructions=instructions)
    agent._hb_greeting = greeting  # noqa: SLF001 - stash for entrypoint use
    return agent


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------

async def entrypoint(ctx: JobContext) -> None:
    await ctx.connect()
    room = ctx.room
    log.info("Job accepted room=%s mode=%s", room.name, "web" if _is_web_test(room) else "sip")

    # ---- Load tenant config -------------------------------------------------
    config: dict[str, Any]
    if _is_web_test(room):
        org_id = _extract_org_id(room)
        if not org_id:
            # The frontend hasn't joined yet; wait briefly.
            for _ in range(50):
                await asyncio.sleep(0.1)
                org_id = _extract_org_id(room)
                if org_id:
                    break
        if not org_id:
            log.error("web-test room without org_id metadata; disconnecting")
            await ctx.shutdown()
            return
        config = await fetch_config_by_org(org_id)
    else:
        sip = await _wait_for_sip_participant(room)
        if sip is None:
            log.error("no SIP participant joined; disconnecting")
            await ctx.shutdown()
            return
        dnis = _extract_dnis(sip)
        if not dnis:
            log.error("SIP participant has no dialed number; disconnecting")
            await ctx.shutdown()
            return
        config = await fetch_config_by_dnis(dnis)

    # ---- Build session ------------------------------------------------------
    agent = build_agent(config)

    voice_id = config.get("voice_id") or os.environ.get("CARTESIA_VOICE_ID")
    tts = cartesia.TTS(voice=voice_id) if voice_id else cartesia.TTS()

    session = AgentSession(
        vad=silero.VAD.load(),
        stt=deepgram.STT(language="fr"),
        llm=openai.LLM(model=os.environ.get("OPENAI_MODEL", "gpt-4o-mini")),
        tts=tts,
    )

    await session.start(agent=agent, room=room)
    await session.say(agent._hb_greeting, allow_interruptions=True)  # noqa: SLF001


# ---------------------------------------------------------------------------
# Worker entry
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
            agent_name=AGENT_NAME,
        )
    )
