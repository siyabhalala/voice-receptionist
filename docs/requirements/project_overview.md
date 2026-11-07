# Project Overview — Anderson Growth Partners AI Voice Receptionist

> **Status:** Draft v0.1 — requirements baseline. Nothing is implemented or tested yet.
> **Nature of project:** Simulated client and portfolio engineering exercise. This is **not** a deployed production system and **not** a signed client engagement.

## 1. Simulated client

| | |
|---|---|
| Client | Michael Anderson, Founder |
| Business | Anderson Growth Partners — Business Consulting & Digital Transformation |
| Location | Austin, Texas, USA |

## 2. Business problem

Inbound calls to the main business number are answered by staff during business hours. Missed calls go to voicemail and are reviewed manually. Lead follow-up and appointment coordination are manual.

## 3. Objective

Build an AI inbound receptionist that handles **routine** enquiries and reduces manual work. It supports human judgment; it does not replace it. It must never claim an action succeeded unless the backend has verified it.

## 4. Proposed stack (proposed, not final — see `docs/decisions/technology_decisions.md`)

| Layer | Technology |
|---|---|
| Voice platform | Vapi (managed voice infrastructure) |
| Telephony | Vapi-provided number for development/demo; Twilio only if a need is demonstrated |
| Backend | Python + FastAPI |
| Database | PostgreSQL |
| Scheduling | Calendly |
| CRM | HubSpot |
| Version control | Git + GitHub (`siyabhalala/voice-receptionist`) |

## 5. Responsibility split

- **Vapi owns:** audio bridging, speech-to-text, turn-taking, text-to-speech, interruptions, transfer mechanics.
- **Our backend owns:** business rules, lead qualification, tool validation, booking workflow, CRM synchronisation, session isolation, error handling, retries and recovery, escalation logic, call outcomes.

## 6. Delivery plan (initial, to be refined)

| Week | Focus |
|---|---|
| 1 | Foundation, requirements, architecture, FastAPI skeleton, DB design |
| 2 | Voice receptionist: greeting, intent, lead capture, FAQ, call outcomes |
| 3 | Calendly + HubSpot, booking verification, outbox/retry foundation |
| 4 | Concurrency, escalation, callbacks, outage recovery, privacy |
| 5 | End-to-end, concurrency and failure testing, documentation, handover |

Known schedule risk: Weeks 3 and 4 are overloaded; the outbox/retry foundation moves into Week 3.

## 7. Status vocabulary used across all documents

Every feature and test claim must use exactly one of these labels:

1. **Implemented** — code exists, not yet tested.
2. **Tested locally** — unit/integration tests pass on a developer machine.
3. **Tested with mocked integrations** — end-to-end logic verified against fakes.
4. **Tested against provider sandbox** — verified against real provider test accounts.
5. **Verified in production** — verified in a real, authorised production deployment.

Test results are never recorded without evidence (see `acceptance_criteria.md`).

## 8. Related documents

- `phase_1_requirements.md` — scope, requirements, constraints, open questions
- `acceptance_criteria.md` — testable acceptance criteria and evidence
