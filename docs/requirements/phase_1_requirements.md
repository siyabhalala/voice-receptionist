# Phase 1 Requirements

> **Status:** Draft v0.1 — nothing implemented or tested.
> Items marked **PROPOSED** are defaults chosen by the engineering lead because the simulated client has not specified them. They need explicit confirmation by the project owner.

## 1. Functional requirements (confirmed Phase 1 scope)

| ID | Requirement |
|---|---|
| FR-01 | Answer inbound phone calls and greet the caller professionally, disclosing that the caller is speaking with an AI assistant (**PROPOSED** wording requirement). |
| FR-02 | Identify the caller's intent: new prospect, existing client, FAQ, callback request, or other. |
| FR-03 | Answer **only** from the approved FAQ set. Anything outside it results in an offer of a callback, never an invented answer. |
| FR-04 | Collect and basically qualify prospective-customer information (see §5.4). |
| FR-05 | Offer real availability from Calendly and book a new introductory consultation. |
| FR-06 | Confirm a booking to the caller only after the backend has verified it. |
| FR-07 | Match, create or update the HubSpot contact for the caller. |
| FR-08 | Escalate urgent existing-client issues to a human (see §5.2). |
| FR-09 | Handle transfer outcomes: success, failure, no answer, timeout, human unavailable. |
| FR-10 | Capture callback requests and notify the team through an approved channel when a human is unavailable or a transfer fails. |
| FR-11 | Produce a structured call summary and call outcome for every call. |
| FR-12 | Handle integration failures gracefully, with honest messages to the caller. |
| FR-13 | Support five simultaneous calls with independent session state. |

## 2. Explicitly out of scope for Phase 1

- Automated outbound AI calling
- Appointment cancellation (Phase 2)
- Appointment rescheduling (Phase 2)
- Advanced analytics dashboards
- Unnecessary multi-agent architectures
- Any feature not listed in §1

Any scope addition requires a written statement of cost, complexity and benefit before work starts.

## 3. Non-functional requirements

### 3.1 Concurrency and isolation
- NFR-01: Each call has a unique call ID, independent conversation state, caller data, tool-execution context, and booking/CRM operations.
- NFR-02: No shared mutable global caller state. State is keyed by call ID in PostgreSQL and loaded per request.
- NFR-03: One caller must never receive another caller's information.
- NFR-04: Concurrency is tested with simultaneous calls, not only sequential ones.

### 3.2 Booking reliability
- NFR-05: The assistant never says a booking is confirmed until the backend verifies it.
- NFR-06: Required order: collect details → check availability → present options → confirm selected time → execute booking → verify result → communicate result.
- NFR-07: After a timeout or uncertain outcome, reconcile with the provider **before** any retry. No duplicate appointments.
- NFR-08: If Calendly succeeds and HubSpot fails: keep the booking, record the CRM failure, retry safely via durable storage, make the unresolved operation visible to the team. Never book again.

### 3.3 Escalation honesty
- NFR-09: The assistant never says a human has received the call unless that has actually happened.
- NFR-10: A failed escalation always produces a callback record and a team notification.

### 3.4 Privacy and security
- NFR-11: Call recording disabled by default; full transcripts not retained by our system.
- NFR-12: Store only information required for business operations; no personal data in logs (mask phone and email).
- NFR-13: Secrets only in environment variables or a secret manager; `.env` never committed.
- NFR-14: Every incoming webhook is authenticated; invalid requests are rejected without state change.
- NFR-15: HTTPS in every deployed environment; input validation on every endpoint; least-privilege API tokens.
- NFR-16: Retention and deletion behaviour is documented per provider. "Recording disabled" is never presented as "no data is stored".

### 3.5 Reliability
- NFR-17: Request timeouts, bounded retries, error classification, idempotency, webhook deduplication, structured logging (with call ID), health check, and durable recovery for unresolved operations.
- NFR-18: No distributed infrastructure (queues, caches) unless a demonstrated requirement exists.

## 4. Business constraints

| Item | Value |
|---|---|
| Development budget | $1,200 |
| Timeline | 4–5 weeks (an engineering target, not a reason to cut reliability) |
| Third-party service costs | Separate from the development budget |
| Paid services | **None purchased or activated without explicit approval from the project owner** |
| Five simultaneous calls | Must be demonstrated |
| Production deployment | Requires appropriate authorisation |

## 5. Business rules

### 5.1 Business hours (**PROPOSED**)
Monday–Friday, 09:00–17:00, America/Chicago. Outside hours the assistant still answers, collects lead details or a callback request, and offers booking; it does not attempt a live transfer.

### 5.2 Urgent existing-client escalation (**PROPOSED**)
Escalate when the caller identifies as an existing client **and** describes a time-sensitive or blocking issue, or explicitly asks for a human. During hours: attempt transfer to a single configured human number. Otherwise, or on any transfer failure: callback record + team notification.

### 5.3 Existing-client identification (**PROPOSED**)
Match the caller's phone number against HubSpot contacts. A matching contact with lifecycle stage "customer" is treated as an existing client. HubSpot property behaviour must be verified in a sandbox before this rule is relied on.

### 5.4 Lead qualification (**PROPOSED**)
Collect: full name, callback phone (confirm caller ID), email, company, a short description of the need, and desired timeframe. A lead is **qualified** when the caller states a business-consulting or digital-transformation need and provides name, email and company. Otherwise the outcome is `lead_incomplete`; whatever was provided is still stored.

### 5.5 Notification channel (**PROPOSED, mechanism undecided**)
Team notifications (callback requests, unresolved CRM syncs, failed escalations) go to a single team email address. The delivery mechanism is decided in Week 4.

### 5.6 Data retention (**PROPOSED**)
Store structured call outcome, summary and extracted fields only. No audio, no full transcript. Call records retained 90 days, deletable on request.

## 6. Spend plan (no purchase has been made)

| Week | Item | Reason | Expected cost |
|---|---|---|---|
| 1–2 | Nothing paid | Fake scheduling interface covers development | $0 |
| 3 | Calendly paid plan, **monthly billing**, cancelled afterwards (try the 14-day trial first) | Booking via API is blocked on the Free plan | ~$12 (Standard, monthly) |
| 4–5 | One extra Vapi concurrent line, or the Core package, demo window only | Free tier allows 4 concurrent calls; 5 are required | $10 (one line) or $29 (Core) |
| — | Twilio | Not needed while a Vapi-provided number suffices | $0 |

All prices must be re-checked on the provider's site on the day of purchase. A cancellation reminder is set on the day of any subscription. Nothing is purchased without the project owner saying so.

## 7. Provider facts — verification status

| Claim | Status | Source |
|---|---|---|
| Calendly booking endpoint returns 403 on the Free plan | **Verified (primary docs)** | developer.calendly.com — Create Event Invitee |
| Calendly Scheduling API requires a paid plan | **Verified (primary docs)** | developer.calendly.com — AI agents use-case |
| Vapi base tier allows 4 concurrent calls (pricing changed Sept 2026) | **Partly verified**: a row on docs.vapi.ai's pricing page lists 4 / 10 / 30 / custom, and third-party trackers describe the base tier as 4 and Core ($29/mo) as 10. The column headers were not visible to me — confirm on the live pricing page. Older sources say 10 and are stale. | docs.vapi.ai pricing page |
| Vapi extra concurrency costs $10 per line per month | Third-party only — re-verify | |
| Vapi concurrency is per organisation and counts inbound + outbound together | Support/community answers — re-verify | |
| Vapi server URLs have no authentication until a credential is attached | **Partly verified (documentation only; no live Vapi delivery or authentication test has passed)**: Vapi's docs describe credential types (Bearer, OAuth 2.0, HMAC) and attaching a credential per server URL on saved resources; the explicit "no auth by default" statement comes from a third-party guide (Hookdeck). Confirm when configuring. | docs.vapi.ai — server authentication |
| Vapi tool-call messages block the live call until we respond | Third-party — re-verify | |
| Calendly API trial access to the booking endpoint | **Unverified** | |
| Calendly availability and invitee-lookup endpoints; booking idempotency | **Unverified** | |
| Vapi recording default, data retention, transfer events, tool timeouts | **Unverified** | |
| HubSpot matching, deduplication and API limits; Twilio trial limits | **Unverified** | |

## 8. Open questions

1. Confirm or change each **PROPOSED** rule in §5.
2. Who writes the approved FAQ set? (The engineering lead can draft a placeholder FAQ for the simulated client.)
3. Which human number receives transfers in the demo? (A phone the project owner controls.)
4. Which Calendly event type, duration and host timezone?
5. HubSpot: free developer/test account available? Which custom properties?
6. Where is the backend hosted for webhooks (public HTTPS required)? Any cost needs approval.
7. Is the GitHub repository public or private? (Affects commit-email exposure and `.gitignore` hygiene.)
8. How will the five-call demo be driven? The test callers must not consume the same Vapi organisation's concurrency lines.
