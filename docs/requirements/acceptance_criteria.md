# Acceptance Criteria — Phase 1

> **Status:** Draft v0.1. Every criterion is currently **Not started**.
> A criterion is only marked complete when its **evidence** exists in `docs/testing/evidence/` (or a linked CI run) and the status label from `project_overview.md` §7 is recorded honestly.
> Never record a result that was not actually produced.

**Test levels:** `U` unit · `I` integration with mocked providers · `S` provider sandbox · `D` live telephony demo.

## A. Call handling and lead capture

| ID | Criterion (Given / When / Then) | Maps to | Level | Evidence required |
|---|---|---|---|---|
| AC-01 | **Normal inbound call.** Given a call arrives, when it is answered, then the caller hears a greeting including AI disclosure, intent is identified, a call record with a unique call ID is created, and a structured outcome and summary are stored when the call ends. | FR-01, FR-02, FR-11 | I, D | Test report; DB rows; demo recording of the demo call only (not stored by the system) |
| AC-02 | **Unknown caller.** Given a number with no HubSpot match, then the caller is handled as a prospect and no existing-client rules apply. | FR-02, FR-07 | I, S | Test report; sandbox contact lookup log |
| AC-03 | **Incomplete lead information.** Given the caller declines or omits required fields, then no booking is attempted, outcome is `lead_incomplete`, and only the data actually provided is stored. | FR-04 | U, I | Test report |
| AC-04 | **Existing HubSpot contact.** Given a matching contact, then it is updated and no duplicate is created. | FR-07 | I, S | Sandbox contact count before/after |
| AC-05 | **New HubSpot contact.** Given no match, then a contact is created with correctly mapped fields. | FR-07 | I, S | Sandbox contact record |
| AC-15 | **FAQ.** Given a question in the approved set, the answer matches approved text; given a question outside it, the assistant offers a callback and does not invent an answer. | FR-03 | I, D | Test report; demo call log |

## B. Booking

| ID | Criterion | Maps to | Level | Evidence required |
|---|---|---|---|---|
| AC-06 | **Available appointment.** Offered times come from Calendly availability. Each slot carries a server-issued token bound to that call ID. | FR-05 | I, S | Test report; sandbox availability response |
| AC-07 | **Unavailable appointment.** Given the requested time is not offered, then no booking is made; alternatives are offered or a callback is captured. | FR-05 | U, I | Test report |
| AC-08 | **Successful booking.** The caller is told the booking is confirmed only after the backend has verified the appointment exists; the stored state is `confirmed`. | FR-06, NFR-05 | I, S | Test report; sandbox calendar entry |
| AC-09 | **Uncertain booking.** Given the booking request times out, then state is `unknown`, the system reconciles with Calendly before any retry, and at most one appointment exists afterwards. | NFR-07 | I, S | Test with injected timeout; sandbox event count |
| AC-10 | **Calendly failure.** Given Calendly is unavailable or rejects the request, then the caller is told the booking could not be completed, a callback record is created, the team is notified, and no confirmation is ever spoken. | FR-12 | I | Test report |
| AC-11 | **HubSpot failure after booking.** Given Calendly succeeds and HubSpot fails, then the booking remains `confirmed`, no second booking is made, the CRM operation is recorded as failed, retried via the outbox, and visible to the team. | NFR-08 | I, S | Test report; outbox rows before/after retry |

## C. Escalation and callbacks

| ID | Criterion | Maps to | Level | Evidence required |
|---|---|---|---|---|
| AC-12 | **Transfer success.** Given an urgent existing-client issue during business hours and a human answers, then the call is recorded as `transferred`. The caller is only told a human is taking over once the transfer actually connects. | FR-08, NFR-09 | I, D | Test report; demo log |
| AC-13 | **Transfer failure.** For each of: failure, no answer, timeout, human unavailable — a callback record is created, the team is notified, and the caller is never told a human received the call. | FR-09, FR-10, NFR-10 | I, D | One test per case; demo log |
| AC-14 | **Callback request.** A caller-initiated callback stores name, phone, reason and preferred time, and the team is notified. | FR-10 | I | Test report; notification log |

## D. Concurrency and isolation

| ID | Criterion | Maps to | Level | Evidence required |
|---|---|---|---|---|
| AC-16 | **Five simultaneous calls.** (a) Backend: five concurrent synthetic call streams complete with correct, independent outcomes. (b) Telephony: five real calls run at the same time and all complete correctly. | FR-13 | I (a), D (b) | (a) Concurrency test report; (b) Vapi call logs showing overlapping timestamps |
| AC-17 | **Cross-session isolation.** Using unique canary values per call, no canary from call A appears in any response, DB row, or log line belonging to call B. | NFR-01–03 | I | Test report with canary assertions |

## E. Reliability and security

| ID | Criterion | Maps to | Level | Evidence required |
|---|---|---|---|---|
| AC-18 | **Duplicate webhook delivery.** The same event delivered twice is processed once and receives the same response. | NFR-17 | U, I | Test report |
| AC-19 | **Retry and recovery.** An outbox operation survives an application restart, is retried a bounded number of times, and when exhausted is flagged as needing human attention. | NFR-08, NFR-17 | I | Test that restarts the worker; rows |
| AC-20 | **Webhook authentication.** Requests with a missing or invalid secret receive 401 and cause no state change; comparison is timing-safe. | NFR-14 | U, I | Test report |
| AC-21 | **Privacy.** (a) Recording is verified disabled in provider configuration. (b) Our database holds no audio or full transcripts. (c) Logs contain masked phone and email only. (d) No `.env` or secret is present in Git history. (e) A per-provider retention table exists. | NFR-11–13, NFR-16 | U, S | Config screenshot; DB schema review; log sample; secret scan output; retention document |
| AC-22 | **Observability.** A health-check endpoint exists; every log line from a call carries its call ID; failures are classified (retryable / non-retryable). | NFR-17 | U, I | Test report; log sample |
| AC-23 | **Latency.** Backend tool endpoints respond fast enough to avoid noticeable dead air. Target (**PROPOSED**): measured p95 under two seconds for non-provider work, with provider calls under bounded timeouts. | NFR-17 | I, D | Latency measurements under five concurrent calls |

## F. Traceability to the original 18-item test list

1 Normal inbound → AC-01 · 2 Unknown caller → AC-02 · 3 Incomplete lead → AC-03 · 4 Existing contact → AC-04 · 5 New contact → AC-05 · 6 Available appointment → AC-06 · 7 Unavailable appointment → AC-07 · 8 Successful booking → AC-08 · 9 Uncertain booking → AC-09 · 10 Calendly failure → AC-10 · 11 HubSpot failure → AC-11 · 12 Transfer success → AC-12 · 13 Transfer failure → AC-13 · 14 Callback → AC-14 · 15 Five simultaneous calls → AC-16 · 16 Cross-session isolation → AC-17 · 17 Duplicate webhook → AC-18 · 18 Retry/recovery → AC-19.

AC-15 (FAQ) and AC-20 to AC-23 are additions that follow directly from the requirements.
