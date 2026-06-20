# Patient Voice Bot — AI Engineering Challenge

An automated voice bot that calls the Pretty Good AI test line
(**+1‑805‑439‑8008**), role‑plays a realistic patient, holds a natural spoken
conversation with the clinic's AI assistant, and records + transcribes each call
so we can find bugs in the agent's behavior.

## How it works (30‑second version)

```
AI patient (OpenAI Realtime)  <->  Pipecat  <->  your server  <->  Twilio  <->  clinic AI
```

Twilio dials the test line and streams the call audio to a local server over a
WebSocket. Pipecat pipes that audio to the OpenAI **Realtime GA** API
(`/v1/realtime`, model `gpt-realtime`), which acts as the patient using a
per‑scenario persona prompt — speech in, speech out, no laggy
transcribe→think→speak loop. The call is recorded in **stereo** (clinic agent on
the left channel, our patient on the right); afterward we export mp3 and build a
both‑sides transcript by transcribing each channel separately. See
`architecture.md` for the why.

## One‑time setup

1. **Install Python deps.** Use **Python 3.10–3.13** (the audio deps do **not**
   build on 3.14 yet — `python3.13 -m venv` if your default is newer):
   ```bash
   python3.13 -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```
   Also install ffmpeg (used for mp3 export and channel splitting):
   `brew install ffmpeg` (macOS).

2. **Install [ngrok](https://ngrok.com)** and authenticate it
   (`ngrok config add-authtoken <token>`).

3. **Create your secrets file:**
   ```bash
   cp .env.example .env
   ```
   Fill in `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER`, and
   `OPENAI_API_KEY`. (Twilio account must be upgraded with a little credit so it
   can call the test line; OpenAI must have billing enabled.)

## Making a call

You need three terminals (server, tunnel, caller):

```bash
# 1. start the server
python server.py

# 2. expose it publicly, then copy the https URL into PUBLIC_URL in .env
ngrok http 8000

# 3. place a call (pick any scenario)
python main.py 07_weekend_booking
python main.py --list          # see all scenarios
```

When the call ends, the stereo recording lands in `recordings/<scenario>_<ts>.wav`
and a live (patient‑side) transcript in `transcripts/`. A safety watchdog ends
any call at **4 minutes** by default (`MAX_CALL_SECONDS`, or per‑scenario
`max_call_seconds` in the YAML) so a stuck/looping call can't run away.

## Turning calls into deliverables

```bash
python postprocess.py     # recordings/*.wav -> *.mp3 + *.dialog.txt (both-sides transcript)
python evaluate.py        # transcripts -> candidate bug reports in bugs/ (optional helper)
```

`postprocess.py` is the authoritative transcriber: for a **stereo** recording it
transcribes each channel with Whisper and merges them by timestamp into
`transcripts/<call>.dialog.txt` with exact `AGENT:` / `PATIENT:` labels. (Older
**mono** recordings fall back to labelling against the live patient transcript.)

Then read the transcripts, keep the strong findings, verify against the audio,
and write them up in `BUGS.md`. The final picks are catalogued in
[CALL_INDEX.md](CALL_INDEX.md) (KEEP vs REDO) and [BUGS.md](BUGS.md).

## Project layout

| File | What it does |
|------|--------------|
| `main.py` | Places an outbound call for a chosen scenario. |
| `server.py` | FastAPI server: returns TwiML and hosts the call WebSocket. |
| `bot.py` | The live Pipecat pipeline (Twilio ↔ OpenAI Realtime), recording + transcript. |
| `scenarios.py` + `scenarios/` | The patient personas/goals, one YAML per scenario. |
| `postprocess.py` | stereo wav → mp3 + both‑sides `*.dialog.txt` transcript. |
| `evaluate.py` | Optional LLM pass over transcripts to surface candidate bugs. |
| `CALL_INDEX.md` | Final catalogue of KEEP/REDO calls (deliverable). |
| `BUGS.md` | Hand‑written bug report (deliverable). |
| `recordings/`, `transcripts/`, `bugs/` | Outputs. |

## Notes

- Only ever calls `+1‑805‑439‑8008` — `main.py` refuses any other number.
- Secrets live in `.env` (gitignored). Only `.env.example` is committed.
- The patient prompt forbids the bot from acting as the clinic (no role‑flip) and
  tells it to wrap up if the agent loops; the 4‑minute watchdog is the hard backstop.
- Pipecat's API moves fast; this project targets `pipecat-ai==0.0.99` with the
  OpenAI Realtime **GA** service (`pipecat.services.openai.realtime`). If an import
  in `bot.py` errors, bump the pinned versions together and adjust import names.
