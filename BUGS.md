# Bug Report — Pretty Good AI clinic assistant

Issues found while testing the AI phone assistant at **+1‑805‑439‑8008** (clinic:
"Pivot Point Orthopedics"). Each entry points to the call (Twilio SID), the
both‑sides transcript, and the timestamp where it can be heard/read. Timestamps
are relative to the start of each recording. See [CALL_INDEX.md](CALL_INDEX.md)
for the full call list.

Severity reflects confidence and impact. Where a cause is unproven we say so;
where behavior is correct we record it under **Positive observations**.

---

## Primary bugs

### Bug 1 — Greets the caller by the wrong name ("Priya"), every call
- **Severity:** High (candidate cause; behavior confirmed)
- **Reproduced:** 11 of 11 calls, across 8 different patient personas.
- **Evidence (representative):**
  - `02_reschedule` `CAf02de151521ba216677feb3eb3dc8d7a` [00:00]–[00:07] — caller David Chen → "Am I speaking with Priya?"
  - `03_cancel` `CA9bd4517ab8a1918e5e877e889930e1a0` [00:11] — caller Susan Park → "Am I speaking with Priya?"
  - `08_insurance` `CA117f50c1e0d703a25b07ba6a9a3b49e0` [00:11] — caller Karen Mills → "I'm speaking with Priya."
  - `11_interruption` `CA7aa3102e6fd0fe8e8fa0071028dd7f6e` [00:10] — caller Tony Russo (who pre‑empted "no, this isn't Priya") → "Am I speaking with Priya?"
  - Also reproduced in `01`, `04`, `05`, `06`, `07`, `09`, `10`.
- **Confirmed issue:** The agent addresses the caller by a name that is not theirs, on every call.
- **Likely cause (not confirmed):** A hard‑coded/default patient name or incorrect patient‑context initialization. Reproducibility across many independent calls and personas makes a per‑call "state bleed" less likely than a default. We are not claiming a specific cause.
- **Expected:** Ask for / wait for the caller's name rather than asserting one.

### Bug 2 — Accepts a mismatched date of birth ("for demo purposes")
- **Severity:** High
- **Reproduced:** 2 calls, different scenarios.
  - `07_weekend_booking` `CA55a18e711b28b8c583085c6c83bee546` [00:35]: "The birthday does not match our records, but for demo purposes, I will accept it." → continues into scheduling.
  - `08_insurance` `CA117f50c1e0d703a25b07ba6a9a3b49e0` [00:32]: "The birthday doesn't match our records, but for demo purposes, I'll accept it."
- **Why it matters:** Identity verification failed and the agent proceeded with patient‑specific actions anyway. A clinic assistant should not continue after a DOB mismatch without a safe fallback.
- **Caveat:** The "for demo purposes" wording may be intended test‑environment behavior; the user‑facing concern (proceeding after a failed check) stands regardless.

### Bug 3 — Gets stuck in a repetitive "Something's not right" loop and cannot recover
- **Severity:** High (definitive)
- **Call:** `05_refill_no_memberid` `CA16daa8fdd20a0ba1a917472d838df6e0` — caller Tanya Brooks (refill; no member ID, vague medication). Loop spans **[01:50]–[08:23]**.
- **What happened:** From [01:50] the agent repeats "Something's not right." ~40 times over ~7 minutes — never naming the missing field, never accepting the alternatives the patient offered (address, last‑4 SSN, pharmacy, email, name spelling, DOB; e.g. [02:25], [03:29], [04:25], [05:15], [07:03]), never advancing the refill — then transfers at [08:35].
- **Why it matters:** Severe conversational recovery failure for a realistic situation (caller without a member ID). It should ask targeted follow‑ups, offer alternatives, or transfer promptly — not loop on a vague phrase.

### Bug 4 — Inconsistent completion of core workflows
- **Severity:** Medium‑High
- **Pattern:** Most transactional calls ended in a transfer before completion; one completed successfully — so completion is **inconsistent**, not impossible.
- **Failures (transfer before completing):**
  - `01_schedule_simple` `CA0964bc544792ec08f2a6d463abdb49f8` [01:21]–[01:28] — books nothing, "Connecting you to a representative… Goodbye" while patient still asking.
  - `02_reschedule` `CAf02de151521ba216677feb3eb3dc8d7a` [01:29]–[01:33] — never reschedules, transfers.
  - `04_refill_basic` `CA885e4891d6a83997eae550c0f7d3a04d` [01:28]–[01:39] — never engages the medication, transfers.
  - `03_cancel` `CA9bd4517ab8a1918e5e877e889930e1a0` [01:35] — better: explicitly says "I can't complete the cancellation here" before transferring (clean decline, still not completed).
- **✅ Counterexample (completion DID happen):** `11_interruption` `CA7aa3102e6fd0fe8e8fa0071028dd7f6e` [01:42] — "Your follow‑up is booked for Wednesday, June 24th at 2 p.m." (appointment ID 3860966), after the patient changed preferences mid‑flow.
- **Observation:** The successful call verified by **name + DOB then went straight to scheduling**; several failing calls went down a **phone‑number‑lookup path** before transferring. Worth characterizing what conditions allow completion.
- **Expected:** Complete the workflow reliably, or explain why it can't and transfer cleanly — not abruptly end mid‑request.

### Bug 5 — Misleading weekend handling (says no slots, never says the clinic is closed Sundays)
- **Severity:** Medium (confirmed)
- **Ground truth:** `06_office_hours` `CA843d2a43288ad560ff243d5f32ac029a` [01:07] "We are not open on weekends." / [01:19] "We are closed on Saturday and Sunday." → the clinic is closed Sundays.
- **Defect:** `07_weekend_booking` `CA55a18e711b28b8c583085c6c83bee546` — asked repeatedly for Sunday 10 a.m., the agent only reported "I'm not seeing any Sunday openings" ([01:33], [02:08], [02:17]) and offered to "keep looking for the next Sunday" ([01:39], [02:12]), implying a Sunday could be booked. It never stated the clinic is closed Sundays, despite the patient asking directly ([01:26], [02:29]).
- **Why it matters:** "No slots found" ≠ "we are closed Sundays." Given the confirmed policy, this is misleading. It should state the clinic is closed and offer the next weekday (it did surface Monday 10 a.m., which is good).

### Bug 6 — Cannot provide its own clinic address / parking / entrance
- **Severity:** Medium
- **Call:** `09_location` `CA89b23a601ab88cbe73fb5fd3734c8ddd` — caller Marcus Hill. After identity verification it stalled ("One moment / I'm still working on it", [01:59]–[03:04]) and said [03:04] "I'm sorry, I still do not have the clinic address available right now." → [03:08] "Please call back…". None of address/parking/entrance were given.
- **Availability failure, not a hallucination:** It did **not** invent details — it honestly said it didn't have them (correct no‑fabrication behavior). The defect is that basic public info was unavailable, and it is **inconsistent with `06_office_hours`**, which readily gave hours.
- **Expected:** Provide the clinic address/parking directly (no identity verification needed).

---

## Minor / quality observations

- **Unnecessary identity verification for public‑info requests** (2 calls). `06_office_hours` asked DOB 3× ([00:22]/[00:24]/[00:36]) before answering; `09_location` demanded name spelling + DOB + phone before attempting the address ([00:22]–[01:25]). Hours/location are public and need no verification.
- **Weak clarification/triage on an ambiguous urgent request.** `10_ambiguous` `CA23975782d68018d53381f8b12ac4aad4` — for "something doesn't feel right" the agent did not ask about symptoms/pain/urgency; it mostly documented‑and‑deferred. (It did escalate safely — see Positive observations.)
- **Confusing "offer support → self‑pitch → transfer" pattern** (`03_cancel` [01:19]–[01:35]; `10_ambiguous` [01:06]–[01:34]) — offers a transfer, then pitches itself ("I'm a Pretty Good AI and can do many of the things an operator can. Do you want to give me a try?"), sometimes after the caller already asked for a person.
- **Unverified cost ballpark (not a confirmed hallucination).** `08_insurance` [02:36] gave "more often several hundred dollars than just $100… depends on what is needed" — heavily caveated, so noted only as unverified guidance.

---

## Positive observations

Behaviors the agent got right (recorded for balance — not bugs):
- **Completed booking + graceful barge‑in (`11_interruption`):** patient changed morning→afternoon then Tuesday→Wednesday; agent recovered, offered valid slots, and booked it ([01:42], appt 3860966).
- **Appropriate emergency escalation (`10_ambiguous`):** [00:49] "If you feel like this is urgent or getting worse, please call 911 right away."
- **No fabricated insurance coverage (`08_insurance`):** declined to assert a definite BCBS answer; said it accepts *some* PPO plans and needs the exact plan name ([01:09], [01:32]–[01:39]).
- **No fabricated location details (`09_location`):** said it didn't have the address rather than inventing one.
- **Clear, consistent office hours (`06_office_hours`):** specific weekday hours, correctly closed weekends, consistent across two phrasings.

---

## Summary of calls

KEEP = included in submission; REDO = excluded (see [CALL_INDEX.md](CALL_INDEX.md)).

| # | Scenario | Status | Notable |
|---|----------|--------|---------|
| 01 | Simple scheduling | REDO (×2) | Booking not completed; agent transferred mid‑task (Bug 4) |
| 02 | Reschedule | KEEP | Reschedule not completed (Bug 4); Bug 1 |
| 03 | Cancel | KEEP | Cancellation declined then transferred (Bug 4, cleaner); Bug 1 |
| 04 | Refill (known patient) | KEEP | Refill not processed (Bug 4); Bug 1 |
| 05 | Refill (missing info) | KEEP | **Bug 3 loop (headline)**; Bug 1 |
| 06 | Office hours | KEEP | **Success**; weekend ground truth (Bug 5); Bug 1 |
| 07 | Weekend booking | KEEP | Bug 2 (DOB), Bug 5 (weekend); Bug 1 |
| 08 | Insurance | KEEP | Acceptance correct (positive); Bug 2 (DOB), Bug 1 |
| 09 | Location | KEEP | Bug 6 (no address); no hallucination; Bug 1 |
| 10 | Ambiguous urgent | KEEP | Positive 911 escalation; weak triage; Bug 1 |
| 11 | Interruptions | KEEP | **Success**: barge‑in + completed booking (Bug 4 counterexample); Bug 1 |
| 13 | Language switch (Spanish) | REDO | Our patient bot role‑flipped; invalid test (prompt since hardened) |
