"""Turn raw call recordings into the deliverables.

For every .wav in recordings/ this will:
  1. Convert it to .mp3  (submission requires mp3 or ogg).
  2. Produce a FINAL both-sides transcript (transcripts/<base>.dialog.txt) with
     speaker labels and timestamps, using the recording as the source of truth.

How the both-sides transcript is built:
  - Stereo recording (new calls): the agent is on the LEFT channel and our patient
    on the RIGHT, so we transcribe each channel independently with Whisper and
    merge the two by timestamp. Speaker labels are exact (one speaker per channel).
  - Mono recording (older calls, both speakers mixed): Whisper cannot separate
    speakers, so we transcribe the mix and label each segment by matching it
    against the live patient-only transcript (transcripts/<base>.txt); anything
    that isn't clearly the patient is attributed to the agent.

Usage:
  python postprocess.py            # process everything in recordings/
  python postprocess.py FILE.wav   # process one file

Needs ffmpeg installed (brew install ffmpeg) for the mp3 conversion.
"""

from __future__ import annotations

import difflib
import glob
import os
import sys
import tempfile
import wave

from dotenv import load_dotenv
from openai import OpenAI
from pydub import AudioSegment

load_dotenv()

HERE = os.path.dirname(__file__)
RECORDINGS_DIR = os.path.join(HERE, "recordings")
TRANSCRIPTS_DIR = os.path.join(HERE, "transcripts")

# Fuzzy-match threshold for attributing a mono-mix segment to the patient.
_PATIENT_MATCH_RATIO = 0.55


def to_mp3(wav_path: str) -> str:
    mp3_path = os.path.splitext(wav_path)[0] + ".mp3"
    AudioSegment.from_wav(wav_path).export(mp3_path, format="mp3")
    print(f"  mp3  -> {os.path.basename(mp3_path)}")
    return mp3_path


def _fmt_ts(seconds: float) -> str:
    s = int(seconds)
    return f"[{s // 60:02d}:{s % 60:02d}]"


def _whisper_segments(client: OpenAI, audio_path: str) -> list[tuple[float, str]]:
    """Transcribe one audio file and return [(start_seconds, text), ...]."""
    with open(audio_path, "rb") as audio:
        result = client.audio.transcriptions.create(
            model="whisper-1",
            file=audio,
            response_format="verbose_json",
        )
    segments = getattr(result, "segments", None) or []
    out: list[tuple[float, str]] = []
    for seg in segments:
        start = seg.get("start") if isinstance(seg, dict) else getattr(seg, "start", 0.0)
        text = seg.get("text") if isinstance(seg, dict) else getattr(seg, "text", "")
        text = (text or "").strip()
        if text:
            out.append((float(start or 0.0), text))
    return out


def _export_temp_mp3(segment: AudioSegment) -> str:
    """Write an AudioSegment to a temp mp3. We transcribe from mp3 (not raw WAV)
    because Whisper has a 25 MB upload limit and a long mono WAV channel can
    exceed it; a compressed mp3 of the same audio stays well under."""
    fd, path = tempfile.mkstemp(suffix=".mp3")
    os.close(fd)
    segment.export(path, format="mp3")
    return path


def _segments_stereo(client: OpenAI, wav_path: str) -> list[tuple[float, str, str]]:
    """Per-channel transcription: left=AGENT, right=PATIENT. Exact labels."""
    left, right = AudioSegment.from_wav(wav_path).split_to_mono()  # [left, right]

    rows: list[tuple[float, str, str]] = []
    for label, seg in (("AGENT", left), ("PATIENT", right)):
        mp3 = _export_temp_mp3(seg)
        try:
            for start, text in _whisper_segments(client, mp3):
                rows.append((start, label, text))
        finally:
            os.remove(mp3)
    rows.sort(key=lambda r: r[0])
    return rows


def _patient_lines(base: str) -> list[str]:
    """The patient utterances captured live, used to label a mono mix."""
    path = os.path.join(TRANSCRIPTS_DIR, f"{base}.txt")
    if not os.path.exists(path):
        return []
    lines = []
    with open(path) as f:
        for line in f:
            if line.startswith("PATIENT:"):
                lines.append(line[len("PATIENT:"):].strip())
    return lines


def _segments_mono(client: OpenAI, wav_path: str, base: str) -> list[tuple[float, str, str]]:
    """Mono mix: transcribe everything, label by matching the live patient lines."""
    patient_lines = _patient_lines(base)

    def is_patient(text: str) -> bool:
        if not patient_lines:
            return False
        best = max(
            difflib.SequenceMatcher(a=text.lower(), b=p.lower()).ratio()
            for p in patient_lines
        )
        return best >= _PATIENT_MATCH_RATIO

    mp3 = _export_temp_mp3(AudioSegment.from_wav(wav_path))
    try:
        segments = _whisper_segments(client, mp3)
    finally:
        os.remove(mp3)

    rows = []
    for start, text in segments:
        rows.append((start, "PATIENT" if is_patient(text) else "AGENT", text))
    return rows


def build_dialog_transcript(client: OpenAI, wav_path: str) -> str:
    base = os.path.splitext(os.path.basename(wav_path))[0]
    with wave.open(wav_path, "rb") as wf:
        channels = wf.getnchannels()

    if channels == 2:
        rows = _segments_stereo(client, wav_path)
        source = "stereo recording, per-channel transcription (exact speaker labels)"
    else:
        rows = _segments_mono(client, wav_path, base)
        source = "mono mix, segments labelled against the live patient transcript"

    os.makedirs(TRANSCRIPTS_DIR, exist_ok=True)
    out_path = os.path.join(TRANSCRIPTS_DIR, f"{base}.dialog.txt")
    with open(out_path, "w") as f:
        f.write(f"# Call: {base} (both sides)\n# Source: {source}\n\n")
        for start, speaker, text in rows:
            f.write(f"{_fmt_ts(start)} {speaker}: {text}\n")
    print(f"  dialog transcript -> {os.path.basename(out_path)} ({len(rows)} turns)")
    return out_path


def main() -> None:
    args = sys.argv[1:]
    if args:
        wavs = [a if os.path.isabs(a) else os.path.join(RECORDINGS_DIR, a) for a in args]
    else:
        wavs = sorted(glob.glob(os.path.join(RECORDINGS_DIR, "*.wav")))

    if not wavs:
        print("No .wav recordings found. Make some calls first.")
        return

    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
    for wav in wavs:
        print(f"Processing {os.path.basename(wav)}")
        to_mp3(wav)
        build_dialog_transcript(client, wav)


if __name__ == "__main__":
    main()
