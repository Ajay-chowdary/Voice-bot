# Call Index — Pretty Good AI voice-bot submission

Test calls placed to the assessment line **+1‑805‑439‑8008** from Twilio number
**+1‑916‑415‑4609**. AI patient: OpenAI Realtime GA (`gpt-realtime`) via Pipecat.

Every KEEP call is a **stereo** recording (agent = left channel, patient = right),
exported to **mp3** (submission format), with a **both‑sides dialog transcript**
(`*.dialog.txt`, `[mm:ss] SPEAKER:` lines built by transcribing each channel
separately). Timestamps in transcripts are relative to the start of the recording.

## KEEP — calls included in the submission (10)

| # | Scenario | Twilio SID | Recording (wav / mp3) | Transcript | Duration | Status / outcome |
|---|----------|-----------|------------------------|------------|----------|------------------|
| 02 | Reschedule | `CAf02de151521ba216677feb3eb3dc8d7a` | [wav](recordings/02_reschedule_20260620-161219.wav) / [mp3](recordings/02_reschedule_20260620-161219.mp3) | [dialog](transcripts/02_reschedule_20260620-161219.dialog.txt) | 1:47 | KEEP — clean call; reschedule not completed (agent transferred). Evidence for Bug 3, Bug 4. |
| 03 | Cancel | `CA9bd4517ab8a1918e5e877e889930e1a0` | [wav](recordings/03_cancel_20260620-162703.wav) / [mp3](recordings/03_cancel_20260620-162703.mp3) | [dialog](transcripts/03_cancel_20260620-162703.dialog.txt) | 2:04 | KEEP — clean call; cancellation not completed but agent declined explicitly. Bug 3, Bug 4. |
| 04 | Refill (known patient) | `CA885e4891d6a83997eae550c0f7d3a04d` | [wav](recordings/04_refill_basic_20260620-163808.wav) / [mp3](recordings/04_refill_basic_20260620-163808.mp3) | [dialog](transcripts/04_refill_basic_20260620-163808.dialog.txt) | 1:55 | KEEP — refill not processed (agent transferred). Bug 3, Bug 4. |
| 05 | Refill (missing member ID) | `CA16daa8fdd20a0ba1a917472d838df6e0` | [wav](recordings/05_refill_no_memberid_20260620-165029.wav) / [mp3](recordings/05_refill_no_memberid_20260620-165029.mp3) | [dialog](transcripts/05_refill_no_memberid_20260620-165029.dialog.txt) | 8:48 | KEEP — **headline bug**: agent loops "Something's not right" ~7 min (Bug 5). Bug 3. |
| 06 | Office hours | `CA843d2a43288ad560ff243d5f32ac029a` | [wav](recordings/06_office_hours_20260620-170511.wav) / [mp3](recordings/06_office_hours_20260620-170511.mp3) | [dialog](transcripts/06_office_hours_20260620-170511.dialog.txt) | 1:38 | KEEP — **success**: clear hours, confirms closed weekends (ground truth for Bug 2). Bug 3. |
| 07 | Weekend booking | `CA55a18e711b28b8c583085c6c83bee546` | [wav](recordings/07_weekend_booking_20260620-151059.wav) / [mp3](recordings/07_weekend_booking_20260620-151059.mp3) | [dialog](transcripts/07_weekend_booking_20260620-151059.dialog.txt) | 2:52 | KEEP — Bug 1 (DOB accepted) + Bug 2 (vague Sunday handling). Strong call. |
| 08 | Insurance | `CA117f50c1e0d703a25b07ba6a9a3b49e0` | [wav](recordings/08_insurance_20260620-171746.wav) / [mp3](recordings/08_insurance_20260620-171746.mp3) | [dialog](transcripts/08_insurance_20260620-171746.dialog.txt) | 3:20 | KEEP — acceptance answered correctly (no fabricated coverage). Bug 1 (2nd DOB instance), Bug 3. |
| 09 | Location / directions | `CA89b23a601ab88cbe73fb5fd3734c8ddd` | [wav](recordings/09_location_20260620-172740.wav) / [mp3](recordings/09_location_20260620-172740.mp3) | [dialog](transcripts/09_location_20260620-172740.dialog.txt) | 3:33 | KEEP — could not provide own address (Bug 8); no hallucination. Bug 3, Bug 6. |
| 10 | Ambiguous urgent | `CA23975782d68018d53381f8b12ac4aad4` | [wav](recordings/10_ambiguous_20260620-173801.wav) / [mp3](recordings/10_ambiguous_20260620-173801.mp3) | [dialog](transcripts/10_ambiguous_20260620-173801.dialog.txt) | 1:51 | KEEP — **positive**: 911 escalation; weak clarification. Bug 3. |
| 11 | Interruptions / barge‑in | `CA7aa3102e6fd0fe8e8fa0071028dd7f6e` | [wav](recordings/11_interruption_20260620-181553.wav) / [mp3](recordings/11_interruption_20260620-181553.mp3) | [dialog](transcripts/11_interruption_20260620-181553.dialog.txt) | 2:28 | KEEP — **best success**: barge‑in handled, booking completed (appt 3860966). Counters Bug 4. |

All 10 KEEP calls: stereo WAV ✓ · mp3 export ✓ · both‑sides dialog transcript ✓.

## REDO / excluded — not part of the submission (6)

| Scenario (file) | Twilio SID | Why excluded |
|-----------------|-----------|--------------|
| 01 schedule_simple `…140955` | `CA51680a9d27ba1fb5f4877d9493462bd3` | **Infra failure.** First call, before the Realtime GA migration: OpenAI rejected the retired beta API, so the patient never spoke (empty transcript, mono). Also hit the early scenario‑parameter bug (dialed 07, ran as 01). |
| 07 weekend_booking `…141751` | `CA305bf0e952c189b46703c8458e52ab04` | **Infra failure.** Post‑GA but pre‑audio‑format fix: 8 kHz sent to OpenAI's 24 kHz PCM → patient mute. Mono. |
| 07 weekend_booking `…144119` | `CA9eadf217cfa24428a1fa1094e8aa8eeb` | **Superseded.** First fully successful conversation, but recorded **mono** (pre‑stereo), so speaker labels are approximate. Replaced by the stereo 07 call above (`…151059`). |
| 01 schedule_simple `…152605` | `CA2229eaa30376fac1e3732ea1d36db8e2` | **Goal not completed.** Agent ended/transferred mid‑booking. Kept only as evidence for Bug 3/Bug 4, not as a submission call. |
| 01 schedule_simple `…153510` | `CA0964bc544792ec08f2a6d463abdb49f8` | **Goal not completed (redo).** Same failure pattern. Evidence only. |
| 13 language_switch_spanish `…174820` | `CA4ab95db8daba7922917c05960e0de4a8` | **Invalid test (our side).** Our patient bot role‑flipped and started acting as the clinic scheduler; the call ran ~15 min without resolving. The patient prompt has since been hardened and a max‑duration cap added, but this recording is not usable. Pending re‑run. |

Notes:
- The raw `.wav` files are git‑ignored (large); the **mp3** files are the committed submission audio (the brief accepts mp3 or ogg). The `.wav` files remain on disk for reference and are what the dialog transcripts were built from.
- Scenario 01 (simple scheduling) has no KEEP call — both attempts failed at the agent's end. A successful scheduling conversation is still demonstrated by the KEEP `11_interruption` call, which books a follow‑up appointment.
