"""The local web server Twilio talks to.

Two endpoints:

  POST /twiml   -> Twilio fetches this when a call connects. We answer with
                   TwiML that tells Twilio to stream the call audio to /ws.
  WS   /ws      -> The live audio stream for one call. We hand it to bot.run_bot.

Run it with:   python server.py     (or: uvicorn server:app --port 8000)
Then expose it with ngrok so Twilio can reach it:   ngrok http 8000
"""

from __future__ import annotations

import json
import os

from dotenv import load_dotenv
from fastapi import FastAPI, Request, WebSocket
from fastapi.responses import HTMLResponse
from loguru import logger

from bot import run_bot
from scenarios import load_scenario

load_dotenv()

app = FastAPI()


@app.get("/health")
async def health():
    return {"ok": True}


@app.api_route("/twiml", methods=["GET", "POST"])
async def twiml(request: Request):
    """Tell Twilio to open a bidirectional media stream to our /ws endpoint.

    Twilio does NOT preserve query-string params on the media-stream WebSocket,
    so the scenario id is passed as a <Parameter> child of <Stream>. It arrives
    in the "start" event's customParameters, which /ws reads below.
    """
    scenario = request.query_params.get("scenario", "01_schedule_simple")
    public_url = os.getenv("PUBLIC_URL", "").replace("https://", "").replace("http://", "").rstrip("/")
    ws_url = f"wss://{public_url}/ws"

    twiml_response = f"""<?xml version="1.0" encoding="UTF-8"?>
<Response>
  <Connect>
    <Stream url="{ws_url}">
      <Parameter name="scenario" value="{scenario}" />
    </Stream>
  </Connect>
</Response>"""
    return HTMLResponse(content=twiml_response, media_type="application/xml")


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()

    # Twilio's first two messages are "connected" then "start"; the "start"
    # message carries the streamSid, callSid, and our custom <Parameter>s
    # (the scenario id) — query-string params are NOT preserved on this socket.
    stream_sid = None
    call_sid = None
    scenario_id = "01_schedule_simple"
    for _ in range(2):
        message = await websocket.receive_text()
        data = json.loads(message)
        if data.get("event") == "start":
            start = data["start"]
            stream_sid = start["streamSid"]
            call_sid = start.get("callSid")
            scenario_id = start.get("customParameters", {}).get("scenario", scenario_id)
            break

    if not stream_sid:
        logger.error("Did not receive a Twilio 'start' event; closing.")
        await websocket.close()
        return

    scenario = load_scenario(scenario_id)
    logger.info(f"WebSocket connected for scenario '{scenario_id}'")

    await run_bot(websocket, stream_sid, call_sid, scenario)


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8000"))
    uvicorn.run(app, host="0.0.0.0", port=port)
