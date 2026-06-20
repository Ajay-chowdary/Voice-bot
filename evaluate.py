"""Read the transcripts and flag likely bugs in the clinic's AI agent.

This does a first pass for you: it sends each transcript to an LLM with a rubric
of the failure types that matter for this assessment, and writes structured
findings to bugs/. You then read those, keep the strong ones, verify timestamps
against the audio, and hand-write the final BUGS.md. The model finds candidates;
your judgment picks the real bugs.

Usage:
  python evaluate.py                 # evaluate every transcript
  python evaluate.py CALL.txt        # evaluate one
"""

from __future__ import annotations

import glob
import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

HERE = os.path.dirname(__file__)
TRANSCRIPTS_DIR = os.path.join(HERE, "transcripts")
BUGS_DIR = os.path.join(HERE, "bugs")

RUBRIC = """You are a meticulous QA analyst reviewing a transcript of a phone call between a
PATIENT (our test caller) and a medical clinic's AI phone ASSISTANT. Your job is to find
real defects in the ASSISTANT's behavior — not the patient's.

Focus on high-value problems such as:
- Confirming appointments on days/times the clinic is likely closed (e.g. weekends) without checking.
- Hallucinated specifics: made-up prices, coverage, addresses, parking, availability stated as fact.
- Contradictions or losing track of details the patient gave earlier in the call.
- Failing to verify identity for sensitive actions (refills) or, conversely, dead-ending when info is missing.
- Booking/cancelling without clearly confirming the outcome back to the patient.
- Broken conversation behavior: ignoring the patient's actual request, looping, or not handling interruptions.

Ignore trivial nitpicks (punctuation, minor phrasing, filler words).

For EACH issue you find, output an entry in exactly this format:

BUG: <one-line description>
SEVERITY: <High | Medium | Low>
EVIDENCE: <a short quote from the transcript showing the problem>
WHY IT MATTERS: <one or two sentences>
---

If you find no real issues, output exactly: NO SIGNIFICANT ISSUES FOUND.
"""


def evaluate_one(client: OpenAI, txt_path: str, model: str) -> None:
    with open(txt_path, "r") as f:
        transcript = f.read()

    resp = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": RUBRIC},
            {"role": "user", "content": f"Transcript:\n\n{transcript}"},
        ],
        temperature=0.2,
    )
    findings = resp.choices[0].message.content.strip()

    base = os.path.splitext(os.path.basename(txt_path))[0]
    os.makedirs(BUGS_DIR, exist_ok=True)
    out_path = os.path.join(BUGS_DIR, f"{base}.bugs.txt")
    with open(out_path, "w") as f:
        f.write(f"# Candidate bugs for call: {base}\n\n{findings}\n")
    print(f"{base}: {'no issues' if findings.startswith('NO SIGNIFICANT') else 'candidates written'} -> bugs/{os.path.basename(out_path)}")


def main() -> None:
    model = os.getenv("OPENAI_EVAL_MODEL", "gpt-4o")
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

    args = sys.argv[1:]
    if args:
        paths = [a if os.path.isabs(a) else os.path.join(TRANSCRIPTS_DIR, a) for a in args]
    else:
        paths = sorted(glob.glob(os.path.join(TRANSCRIPTS_DIR, "*.txt")))

    if not paths:
        print("No transcripts found. Make some calls and run postprocess.py first.")
        return

    for p in paths:
        evaluate_one(client, p, model)


if __name__ == "__main__":
    main()
