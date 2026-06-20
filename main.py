"""Place an outbound test call.

This is the thing you actually run to make a call. It uses Twilio's REST API to
dial the assessment line, telling Twilio to fetch call instructions from your
running server's /twiml endpoint (which streams the audio back to the bot).

Prerequisites (all in .env):
  - server.py is already running           (python server.py)
  - ngrok is exposing it                    (ngrok http 8000)
  - PUBLIC_URL in .env matches the ngrok https URL

Usage:
  python main.py                     # uses the default scenario
  python main.py 03_refill_basic     # pick a scenario by id
  python main.py --list              # list available scenarios
"""

from __future__ import annotations

import os
import sys

from dotenv import load_dotenv
from twilio.rest import Client

from scenarios import list_scenarios, load_scenario

load_dotenv()


def main() -> None:
    args = sys.argv[1:]
    if args and args[0] in ("--list", "-l"):
        print("Available scenarios:")
        for s in list_scenarios():
            print(f"  - {s}")
        return

    scenario_id = args[0] if args else "01_schedule_simple"
    scenario = load_scenario(scenario_id)  # validates it exists

    account_sid = _require("TWILIO_ACCOUNT_SID")
    auth_token = _require("TWILIO_AUTH_TOKEN")
    from_number = _require("TWILIO_FROM_NUMBER")
    target = _require("TARGET_NUMBER")
    public_url = _require("PUBLIC_URL").rstrip("/")

    if target != "+18054398008":
        sys.exit(f"Refusing to call {target}. TARGET_NUMBER must be the assessment line +18054398008.")

    twiml_url = f"{public_url}/twiml?scenario={scenario_id}"

    client = Client(account_sid, auth_token)
    call = client.calls.create(
        to=target,
        from_=from_number,
        url=twiml_url,
        method="POST",
    )

    print(f"Placing call for scenario: {scenario.title}")
    print(f"  -> Twilio call SID: {call.sid}")
    print(f"  -> TwiML URL:       {twiml_url}")
    print("Audio + transcript will be saved under recordings/ and transcripts/ when the call ends.")


def _require(key: str) -> str:
    val = os.getenv(key)
    if not val or val.startswith("your") or "XXXX" in val:
        sys.exit(f"Missing or placeholder value for {key} in .env — fill it in first.")
    return val


if __name__ == "__main__":
    main()
