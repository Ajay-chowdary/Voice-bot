"""Local, no-phone-call verification for the Realtime GA audio path.

Two independent checks, neither of which dials a phone:

  1. Audio conversion round-trip — Twilio μ-law 8 kHz <-> pipeline PCM 24 kHz,
     using the same pipecat helpers the TwilioFrameSerializer uses. Confirms the
     serializer is converting (not double-converting) and yields sane, non-empty
     audio at the rates we declare to OpenAI.

  2. OpenAI Realtime GA session smoke test — opens a websocket straight to
     wss://api.openai.com/v1/realtime (NOT a Twilio call), sends the exact
     session config bot.py uses, drives one text turn, and reports whether we
     see session.created / session.updated and, crucially, response audio delta
     events. That proves the session is accepted and is allowed to produce audio.

Usage:  python verify_realtime.py
"""

from __future__ import annotations

import asyncio
import json
import os

from dotenv import load_dotenv

from pipecat.audio.utils import create_stream_resampler, pcm_to_ulaw, ulaw_to_pcm
from pipecat.services.openai.realtime.events import (
    AudioConfiguration,
    AudioInput,
    AudioOutput,
    InputAudioTranscription,
    PCMAudioFormat,
    SessionProperties,
    TurnDetection,
)

load_dotenv()

TWILIO_RATE = 8000
REALTIME_RATE = 24000


def _session_config() -> dict:
    """The SAME session shape bot.py sends to OpenAI (24 kHz PCM both ways)."""
    sp = SessionProperties(
        instructions="You are a patient. Reply in one short sentence.",
        output_modalities=["audio"],
        audio=AudioConfiguration(
            input=AudioInput(
                format=PCMAudioFormat(),
                transcription=InputAudioTranscription(),
                turn_detection=TurnDetection(type="server_vad"),
            ),
            output=AudioOutput(format=PCMAudioFormat()),
        ),
    )
    return sp.model_dump(exclude_none=True)


async def check_audio_roundtrip() -> bool:
    print("=== 1. Audio conversion round-trip (μ-law 8k <-> PCM 24k) ===")
    # Feed a stream of 20 ms μ-law chunks (like Twilio does) so the SOXR stream
    # resampler warms up — its VHQ filter emits nothing on the very first tiny
    # chunk, exactly as in a real call's first frames.
    chunk = bytes((i * 7) % 256 for i in range(TWILIO_RATE // 50))  # 20 ms @ 8k
    in_resampler = create_stream_resampler()
    out_resampler = create_stream_resampler()

    total_ulaw_in = total_pcm = total_ulaw_back = 0
    for _ in range(100):  # ~2 s of audio (dwarfs resampler warmup latency)
        pcm = await ulaw_to_pcm(chunk, TWILIO_RATE, REALTIME_RATE, in_resampler)
        ulaw_back = await pcm_to_ulaw(pcm, REALTIME_RATE, TWILIO_RATE, out_resampler)
        total_ulaw_in += len(chunk)
        total_pcm += len(pcm)
        total_ulaw_back += len(ulaw_back)

    print(f"  Twilio μ-law in : {total_ulaw_in} bytes @ {TWILIO_RATE} Hz")
    print(f"  -> pipeline PCM : {total_pcm} bytes @ {REALTIME_RATE} Hz (16-bit)")
    print(f"  -> μ-law back   : {total_ulaw_back} bytes @ {TWILIO_RATE} Hz")

    # PCM @ 24k 16-bit carries ~6x the bytes of μ-law @ 8k; round-trip μ-law
    # should come back close to the input length once the stream has warmed up.
    ok = total_pcm > total_ulaw_in and total_ulaw_back > 0.7 * total_ulaw_in
    print(f"  result: {'PASS' if ok else 'FAIL'}\n")
    return ok


async def check_realtime_session() -> bool:
    print("=== 2. OpenAI Realtime GA session smoke test (no phone call) ===")
    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime")
    if not api_key:
        print("  SKIP: OPENAI_API_KEY not set\n")
        return False

    from websockets.asyncio.client import connect as websocket_connect

    url = f"wss://api.openai.com/v1/realtime?model={model}"
    seen = {"session.created": False, "session.updated": False, "audio_delta": 0,
            "text": "", "error": None, "response_done": False}

    try:
        async with websocket_connect(
            url, additional_headers={"Authorization": f"Bearer {api_key}"}
        ) as ws:
            print(f"  connected to /v1/realtime (model={model})")

            async def send(evt):
                await ws.send(json.dumps(evt))

            # 1) push our session config, 2) one text turn, 3) ask for a response
            await send({"type": "session.update", "session": _session_config()})
            await send({
                "type": "conversation.item.create",
                "item": {"type": "message", "role": "user",
                         "content": [{"type": "input_text",
                                      "text": "Say hello in one short sentence."}]},
            })
            await send({"type": "response.create"})

            async def pump():
                async for raw in ws:
                    evt = json.loads(raw)
                    t = evt.get("type", "")
                    if t == "session.created":
                        seen["session.created"] = True
                        print("  <- session.created")
                    elif t == "session.updated":
                        seen["session.updated"] = True
                        print("  <- session.updated (our config accepted)")
                    elif t in ("response.output_audio.delta", "response.audio.delta"):
                        seen["audio_delta"] += 1
                        if seen["audio_delta"] == 1:
                            print(f"  <- {t} #1 (model IS producing audio)")
                    elif t in ("response.output_audio_transcript.delta",
                               "response.audio_transcript.delta"):
                        seen["text"] += evt.get("delta", "")
                    elif t == "error":
                        seen["error"] = evt.get("error")
                        print(f"  <- ERROR: {evt.get('error')}")
                        return
                    elif t == "response.done":
                        seen["response_done"] = True
                        return

            await asyncio.wait_for(pump(), timeout=30)
    except Exception as e:
        print(f"  FAIL: connection/exchange error: {e}\n")
        return False

    if seen["text"]:
        print(f"  model transcript: {seen['text'].strip()!r}")
    print(f"  audio delta events: {seen['audio_delta']}")
    ok = (seen["session.created"] and seen["session.updated"]
          and seen["audio_delta"] > 0 and seen["error"] is None)
    print(f"  result: {'PASS' if ok else 'FAIL'}\n")
    return ok


async def main() -> None:
    r1 = await check_audio_roundtrip()
    r2 = await check_realtime_session()
    print("=== SUMMARY ===")
    print(f"  audio round-trip      : {'PASS' if r1 else 'FAIL'}")
    print(f"  realtime audio output : {'PASS' if r2 else 'FAIL'}")
    print("  overall:", "PASS" if (r1 and r2) else "FAIL")


if __name__ == "__main__":
    asyncio.run(main())
