# Architecture & design choices

## The pipeline

```
clinic AI  <->  Twilio  <->  ngrok  <->  FastAPI server  <->  Pipecat  <->  OpenAI Realtime GA
(phone)        (PSTN↔net)   (tunnel)     (/twiml, /ws)      (pipeline)     (the AI "patient")
```

A single outbound call flows through these layers:

1. **Twilio** bridges the phone network and the internet. `main.py` uses Twilio's
   REST API to dial the test line and tells Twilio to fetch call instructions from
   our server's `/twiml` endpoint. Twilio streams the live call audio as
   **μ‑law / 8 kHz** ("g711_ulaw") over a WebSocket (its Media Streams protocol).
   The scenario id is passed as a `<Stream><Parameter>` element (Twilio does **not**
   preserve query‑string params on the media socket), and read back from the
   `start` event's `customParameters`.

2. **ngrok** exposes the local server to Twilio with a public HTTPS/WSS URL.
   Twilio can only reach a publicly addressable endpoint; ngrok provides that
   tunnel during development without deploying. The tunnel URL goes into
   `PUBLIC_URL`, which `/twiml` uses to build the `wss://…/ws` stream URL.

3. **FastAPI server** (`server.py`) has two endpoints: `/twiml` (returns the TwiML
   that opens the media stream) and `/ws` (the per‑call audio WebSocket). It reads
   the Twilio `start` event for `streamSid` / `callSid` / scenario, then hands the
   socket to the Pipecat pipeline.

4. **Pipecat** (`bot.py`) runs the realtime pipeline: it handles the Twilio media
   protocol and the **μ‑law↔PCM resampling** at the phone edge (via
   `TwilioFrameSerializer`), and connects the audio to the OpenAI Realtime service.

5. **OpenAI Realtime GA** (`/v1/realtime`, model `gpt-realtime`) is the "patient":
   speech in, speech out, no text round‑trip. A per‑scenario system prompt defines
   the persona, the goal, and rules to actively steer and stay in character. Each
   scenario is a small YAML file, so adding test cases never touches code.

## Key implementation details (and the bugs they fixed)

- **Realtime GA, not the retired beta.** OpenAI shut off the beta Realtime API
  (`beta_api_shape_disabled`). We use `pipecat.services.openai.realtime`
  (`OpenAIRealtimeLLMService`) — plain `Authorization: Bearer`, no
  `OpenAI-Beta: realtime=v1` header. GA also reshaped the session: transcription
  and turn detection live under `audio.input`, and audio formats are declared
  explicitly (`audio/pcm @ 24000` both directions).

- **24 kHz pipeline.** GA reads/writes PCM at **24 kHz**, and the service forwards
  audio frames to OpenAI without resampling. So the pipeline runs at 24 kHz and the
  Twilio serializer converts to/from Twilio's 8 kHz μ‑law at the edge. Running it at
  8 kHz (our first attempt) made OpenAI misread the audio → the patient stayed mute.

- **Server‑side VAD, no local VAD.** Turn‑taking and barge‑in are driven by OpenAI's
  `server_vad` turn detection, which emits the speaking frames and interruptions.
  A local Silero VAD would be redundant — and Silero only supports 8/16 kHz, so it
  cannot sit in the 24 kHz path. Removing it fixed a crash and barge‑in still works.

- **Stereo recording.** `AudioBufferProcessor(num_channels=2)` records the **clinic
  agent on the left channel and our patient on the right**. Keeping the speakers on
  separate channels is what makes a reliable both‑sides transcript possible —
  Whisper cannot separate speakers from a mono mix.

- **Safety watchdog.** A per‑call task cancels the pipeline at `MAX_CALL_SECONDS`
  (default 240 s, per‑scenario override) so a stuck/looping call can't run 10–15
  minutes. The WAV/transcript are still written on cancel.

- **Patient‑prompt guardrails.** The base prompt forbids the bot from acting as the
  clinic (no offering slots, no confirming bookings on the clinic's behalf — it
  surfaced a real role‑flip in a bilingual call) and tells it to wrap up if the
  agent loops.

## Postprocessing → deliverables

`postprocess.py` turns each recording into the submission artifacts:

- **mp3 export** (the brief accepts mp3/ogg) via pydub/ffmpeg.
- **Both‑sides transcript** (`*.dialog.txt`): for a stereo recording it splits the
  two channels, transcribes each with **Whisper** independently, and merges the
  segments by timestamp into `[mm:ss] AGENT:` / `[mm:ss] PATIENT:` lines — so
  speaker labels are exact (one speaker per channel), not diarization guesswork.
  Transcription runs on a compressed mp3 of each channel to stay under Whisper's
  25 MB upload limit. (A legacy mono recording falls back to labelling Whisper
  segments against the live patient transcript, which is approximate.)

`evaluate.py` is an optional helper that runs an LLM over transcripts against a
rubric of clinic‑agent failure modes to propose candidate bugs. Final bugs are
**hand‑picked and verified against the audio** ([BUGS.md](BUGS.md),
[CALL_INDEX.md](CALL_INDEX.md)) — the assessment rewards a few well‑described,
real issues over a long list of automated nitpicks.

## Why these choices

The assessment's first gate is whether the voice conversation is *lucid*, so the
design optimizes for latency and natural turn‑taking above all. That is why it uses
OpenAI's speech‑to‑speech Realtime API rather than a stitched STT→LLM→TTS pipeline:
skipping the text round‑trip cuts response latency to a few hundred milliseconds and
preserves natural rhythm and barge‑in. Pipecat handles the fiddly, error‑prone parts
(μ‑law↔PCM resampling, the Twilio media‑stream protocol, interruption handling), so
the effort goes into persona quality and scenario coverage. Twilio provides reliable
outbound calling from one rentable number — matching the "single caller number"
requirement — plus clean per‑call audio. Bug detection is deliberately
human‑in‑the‑loop.
