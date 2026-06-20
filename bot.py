"""The live voice pipeline (the part that actually talks).

For one phone call this wires together:

    Twilio audio in  ->  OpenAI Realtime (speech-to-speech patient)  ->  Twilio audio out

while recording the audio and writing a transcript on the side.

OpenAI's Realtime API is "speech-to-speech": it hears audio and speaks audio
directly, with no separate transcribe -> think -> speak round trip. That is the
single biggest reason the conversation sounds natural instead of laggy.
"""

from __future__ import annotations

import asyncio
import datetime
import os
import wave

from loguru import logger

from pipecat.frames.frames import (
    BotStartedSpeakingFrame,
    BotStoppedSpeakingFrame,
    Frame,
    InputAudioRawFrame,
    TTSAudioRawFrame,
    UserStartedSpeakingFrame,
    UserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.processors.transcript_processor import TranscriptProcessor
from pipecat.serializers.twilio import TwilioFrameSerializer
from pipecat.services.openai.realtime.events import (
    AudioConfiguration,
    AudioInput,
    AudioOutput,
    InputAudioTranscription,
    PCMAudioFormat,
    SessionProperties,
    TurnDetection,
)
from pipecat.services.openai.realtime.llm import OpenAIRealtimeLLMService
from pipecat.transports.network.fastapi_websocket import (
    FastAPIWebsocketParams,
    FastAPIWebsocketTransport,
)

RECORDINGS_DIR = os.path.join(os.path.dirname(__file__), "recordings")
TRANSCRIPTS_DIR = os.path.join(os.path.dirname(__file__), "transcripts")

# OpenAI Realtime GA works in 24 kHz PCM, both directions. The Twilio serializer
# converts between that and Twilio's 8 kHz μ-law at the phone edge. The pipeline
# therefore runs at 24 kHz so the audio we hand OpenAI matches the format we
# declare in the session (audio/pcm @ 24000). Running it at 8 kHz — as we did
# first — made OpenAI misread the stream as 24 kHz, so it never heard the agent
# and never spoke. See REALTIME_SAMPLE_RATE.
REALTIME_SAMPLE_RATE = 24000

# Hard safety cap so a stuck/looping call can't run for 10–15 minutes. A scenario
# can override it (scenario.max_call_seconds) if it is intentionally long; the
# global default is overridable via the MAX_CALL_SECONDS env var.
DEFAULT_MAX_CALL_SECONDS = int(os.getenv("MAX_CALL_SECONDS", "240"))


def _stamp() -> str:
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


class _LoggingRealtimeService(OpenAIRealtimeLLMService):
    """Thin subclass that logs the OpenAI Realtime websocket events we care about
    while debugging the mute-patient issue. Each override just logs and defers to
    the real handler, so behavior is unchanged."""

    async def _handle_evt_session_created(self, evt):
        logger.debug("[OAI] session.created")
        return await super()._handle_evt_session_created(evt)

    async def _handle_evt_session_updated(self, evt):
        logger.debug("[OAI] session.updated (our session config was accepted)")
        return await super()._handle_evt_session_updated(evt)

    async def _handle_evt_speech_started(self, evt):
        logger.debug("[OAI] input_audio_buffer.speech_started (OpenAI hears the agent)")
        return await super()._handle_evt_speech_started(evt)

    async def _handle_evt_speech_stopped(self, evt):
        logger.debug("[OAI] input_audio_buffer.speech_stopped")
        return await super()._handle_evt_speech_stopped(evt)

    async def _handle_evt_audio_delta(self, evt):
        self._dbg_delta_count = getattr(self, "_dbg_delta_count", 0) + 1
        if self._dbg_delta_count == 1:
            logger.debug("[OAI] response.output_audio.delta #1 (patient is speaking)")
        elif self._dbg_delta_count % 50 == 0:
            logger.debug(f"[OAI] response.output_audio.delta x{self._dbg_delta_count}")
        return await super()._handle_evt_audio_delta(evt)


class _DebugFrameLogger(FrameProcessor):
    """Pass-through processor that counts/audits audio frames flowing each way so
    we can see, locally and in call logs, that Twilio audio reaches the pipeline
    and that OpenAI audio is flowing back out toward Twilio."""

    def __init__(self, label: str):
        super().__init__()
        self._label = label
        self._in_audio = 0
        self._out_audio = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, InputAudioRawFrame):
            self._in_audio += 1
            if self._in_audio == 1 or self._in_audio % 100 == 0:
                logger.debug(
                    f"[{self._label}] Twilio->pipeline InputAudioRawFrame "
                    f"x{self._in_audio} ({frame.sample_rate} Hz) -> forwarded to OpenAI"
                )
        elif isinstance(frame, TTSAudioRawFrame):
            self._out_audio += 1
            if self._out_audio == 1 or self._out_audio % 100 == 0:
                logger.debug(
                    f"[{self._label}] OpenAI->pipeline TTSAudioRawFrame "
                    f"x{self._out_audio} ({frame.sample_rate} Hz) -> sent to Twilio"
                )
        elif isinstance(frame, UserStartedSpeakingFrame):
            logger.debug(f"[{self._label}] VAD: agent started speaking")
        elif isinstance(frame, UserStoppedSpeakingFrame):
            logger.debug(f"[{self._label}] VAD: agent stopped speaking")
        elif isinstance(frame, BotStartedSpeakingFrame):
            logger.debug(f"[{self._label}] patient started speaking")
        elif isinstance(frame, BotStoppedSpeakingFrame):
            logger.debug(f"[{self._label}] patient stopped speaking")
        await self.push_frame(frame, direction)


async def run_bot(websocket, stream_sid: str, call_sid: str, scenario) -> None:
    """Run a single call to completion.

    `scenario` is a scenarios.Scenario; its system_prompt() defines the patient.
    Audio is saved to recordings/, the live transcript to transcripts/.
    """
    call_tag = f"{scenario.id}_{_stamp()}"
    logger.info(f"Starting call {call_tag} (stream={stream_sid})")

    # --- Transport: speaks Twilio's Media Streams protocol over the WebSocket.
    serializer = TwilioFrameSerializer(
        stream_sid=stream_sid,
        call_sid=call_sid,
        account_sid=os.getenv("TWILIO_ACCOUNT_SID", ""),
        auth_token=os.getenv("TWILIO_AUTH_TOKEN", ""),
    )

    transport = FastAPIWebsocketTransport(
        websocket=websocket,
        params=FastAPIWebsocketParams(
            audio_in_enabled=True,
            audio_out_enabled=True,
            add_wav_header=False,
            # No local VAD analyzer: OpenAI Realtime's server-side VAD (the
            # server_vad turn_detection in the session) already decides when the
            # agent has started/stopped talking, emits UserStarted/StoppedSpeaking
            # frames, and drives interruptions. A local Silero VAD would be
            # redundant — and Silero only supports 8/16 kHz, not the 24 kHz the
            # pipeline runs at for OpenAI, so it cannot sit in this audio path.
            serializer=serializer,
        ),
    )

    # --- The AI brain: speech-to-speech patient.
    # GA Realtime (/v1/realtime). In the GA API audio config lives under audio.input
    # / audio.output (transcription + turn detection were top-level in the retired
    # beta API). We declare 24 kHz PCM explicitly in BOTH directions so OpenAI reads
    # the audio we send at the right rate; server-side VAD makes it respond after
    # the agent speaks, and output_modalities includes "audio" so it speaks back.
    session_properties = SessionProperties(
        instructions=scenario.system_prompt(),
        # GA accepts ONLY ["audio"] or ["text"] (not both). "audio" gives spoken
        # responses; the patient's words still reach the transcript via OpenAI's
        # audio-transcript events.
        output_modalities=["audio"],
        audio=AudioConfiguration(
            input=AudioInput(
                format=PCMAudioFormat(),  # audio/pcm @ 24000
                transcription=InputAudioTranscription(),
                turn_detection=TurnDetection(
                    type="server_vad",
                    threshold=0.5,
                    prefix_padding_ms=300,
                    silence_duration_ms=600,
                ),
            ),
            output=AudioOutput(format=PCMAudioFormat()),  # audio/pcm @ 24000
        ),
    )

    llm = _LoggingRealtimeService(
        api_key=os.getenv("OPENAI_API_KEY"),
        model=os.getenv("OPENAI_REALTIME_MODEL", "gpt-realtime"),
        session_properties=session_properties,
        start_audio_paused=False,
    )

    # --- Records both sides of the call so we have a recording deliverable.
    # Stereo: agent (incoming) on the LEFT channel, patient (our TTS) on the
    # RIGHT. Keeping the two speakers on separate channels lets postprocess.py
    # transcribe each side independently and produce a labelled both-sides
    # transcript (Whisper cannot separate speakers from a mono mix).
    audiobuffer = AudioBufferProcessor(num_channels=2)

    # --- Captures a running transcript of both sides.
    transcript = TranscriptProcessor()

    # Two probes: "in" sees Twilio audio + agent VAD heading into OpenAI; "out"
    # sees OpenAI's response audio + patient speaking heading toward Twilio.
    debug_in = _DebugFrameLogger("in")
    debug_out = _DebugFrameLogger("out")

    pipeline = Pipeline(
        [
            transport.input(),
            debug_in,                # logs Twilio->pipeline audio (-> OpenAI)
            llm,
            debug_out,               # logs OpenAI audio (-> Twilio)
            transport.output(),
            audiobuffer,
            transcript.user(),       # incoming audio = the clinic agent
            transcript.assistant(),  # our synthesized patient
        ]
    )

    task = PipelineTask(
        pipeline,
        params=PipelineParams(
            # Run the pipeline at OpenAI Realtime's 24 kHz; the Twilio serializer
            # resamples to/from Twilio's 8 kHz μ-law at the phone edge.
            audio_in_sample_rate=REALTIME_SAMPLE_RATE,
            audio_out_sample_rate=REALTIME_SAMPLE_RATE,
            allow_interruptions=True,
        ),
    )

    # ----- Recording: accumulate audio, write a WAV when the call ends. -----
    os.makedirs(RECORDINGS_DIR, exist_ok=True)
    wav_path = os.path.join(RECORDINGS_DIR, f"{call_tag}.wav")
    _audio_chunks: list[bytes] = []
    _audio_meta = {"sample_rate": REALTIME_SAMPLE_RATE, "num_channels": 2}

    @audiobuffer.event_handler("on_audio_data")
    async def _on_audio_data(buffer, audio, sample_rate, num_channels):
        _audio_chunks.append(audio)
        _audio_meta["sample_rate"] = sample_rate
        _audio_meta["num_channels"] = num_channels

    # ----- Transcript: append each finalized utterance to a text file. -----
    os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)
    txt_path = os.path.join(TRANSCRIPTS_DIR, f"{call_tag}.txt")
    with open(txt_path, "w") as f:
        f.write(f"# Call: {call_tag}\n# Scenario: {scenario.title}\n\n")

    @transcript.event_handler("on_transcript_update")
    async def _on_transcript(processor, frame):
        # From the bot's point of view the incoming audio is the "user"
        # (the clinic agent) and our patient is the "assistant".
        label = {"user": "AGENT", "assistant": "PATIENT"}
        with open(txt_path, "a") as fh:
            for msg in frame.messages:
                who = label.get(msg.role, msg.role.upper())
                fh.write(f"{who}: {msg.content}\n")

    # ----- Start the patient talking as soon as the call connects. -----
    @transport.event_handler("on_client_connected")
    async def _on_connected(transport, client):
        # The clinic's receptionist answers the phone and speaks first, so our
        # patient simply starts listening and responds naturally. We just begin
        # recording here. (The persona prompt tells it to greet + state its goal
        # once the assistant has spoken.)
        await audiobuffer.start_recording()

    @transport.event_handler("on_client_disconnected")
    async def _on_disconnected(transport, client):
        logger.info(f"Call {call_tag} disconnected; finalizing.")
        await task.cancel()

    # ----- Safety watchdog: force the call to end at the time cap. -----
    max_seconds = scenario.max_call_seconds or DEFAULT_MAX_CALL_SECONDS

    async def _watchdog() -> None:
        await asyncio.sleep(max_seconds)
        logger.warning(
            f"Call {call_tag} hit max duration ({max_seconds}s); cancelling."
        )
        await task.cancel()

    runner = PipelineRunner(handle_sigint=False)
    watchdog = asyncio.create_task(_watchdog())
    try:
        await runner.run(task)
    finally:
        watchdog.cancel()
        _write_wav(wav_path, _audio_chunks, _audio_meta)
        logger.info(f"Saved recording -> {wav_path}")
        logger.info(f"Saved transcript -> {txt_path}")


def _write_wav(path: str, chunks: list[bytes], meta: dict) -> None:
    if not chunks:
        logger.warning(f"No audio captured for {path}; skipping WAV.")
        return
    with wave.open(path, "wb") as wf:
        wf.setnchannels(meta["num_channels"])
        wf.setsampwidth(2)  # 16-bit PCM
        wf.setframerate(meta["sample_rate"])
        wf.writeframes(b"".join(chunks))
