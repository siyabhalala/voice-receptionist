# System Architecture — Phase 1

> **Status:** Draft v0.1 — design document. Apart from the Milestone 1 foundation described in the implementation-status note below, nothing in this document is implemented or tested.
> **Date of provider research:** 2026-11-05. Provider documentation changes; re-check before building each integration.
> **Based on:** `project_overview.md`, `phase_1_requirements.md`, `acceptance_criteria.md` (all Draft v0.1).
> **Companion document:** `application_flow.md` (step-by-step workflows).
> **Nature of project:** Simulated client and portfolio engineering exercise. Not a deployed production system.
> **Implementation status (Milestone 1 plus one read-only tool):** the repository contains `GET /health` and a `POST /webhooks/vapi` skeleton protected by **Stage 1 Bearer authentication** (D-06; tested with synthetic credentials only, never against a live Vapi delivery) that validates the payload shape, classifies the event type and logs only the type, with synthetic-payload tests. It also contains ONE function tool, `check_availability` (Vapi `tool-calls` handling and a read-only Calendly availability lookup, in a reduced form: no slot tokens, no 7-to-14-day widening), **Tested with mocked integrations only**; see `docs/integrations/vapi.md`. **HMAC verification, replay protection, deduplication, persistence, PII masking and every provider integration described below are design, not implemented.** Where this document says the backend "deduplicates" or similar, it describes the target; "authenticates" is implemented only as Stage 1 Bearer.

## 0. How to read this document

### 0.1 Evidence tags

Every statement about what a provider can do carries one of these tags. If a statement has no tag, it is our own reasoning.

| Tag | Meaning |
|---|---|
| **[VERIFIED]** | Read in the provider's official documentation on 2026-11-05. Source is listed in Appendix A. |
| **[PARTIAL]** | Official docs support part of the claim. The rest must be confirmed in a sandbox. |
| **[UNVERIFIED]** | Not confirmed from official documentation. Treat as a hypothesis, never as a fact. |
| **[PROPOSED]** | Our own design decision. It is not a provider fact and can be changed. |

"Verified" means *documented*. It does not mean *tested*. Nothing in this project is "tested" until it carries one of the status labels in `project_overview.md` §7 with evidence.

### 0.2 Glossary for newcomers

| Term | Plain meaning |
|---|---|
| **Webhook** | An HTTP request that a provider (here Vapi) sends *to our server* when something happens. We do not call it; it calls us. |
| **Tool call** | The AI assistant deciding to run a function. Vapi sends the request to our server, we run the function, and we send back a result. |
| **Idempotent** | Doing the same operation twice has the same effect as doing it once. Essential when requests can be repeated. |
| **Idempotency key** | A unique label on a request so the receiver can recognise a repeat and not do the work twice. |
| **Reconciliation** | Asking the real system (for example Calendly) "did this actually happen?" instead of guessing. |
| **Outbox** | A database table of "work still to do" (for example sync to HubSpot). Because it is in the database, it survives a crash. |
| **HMAC** | A signature computed from a shared secret and the request body. It proves the request came from someone who knows the secret and was not altered. |
| **E.164** | The international phone format, for example `+15125550123`. |

---

## 1. Architecture at a glance

```mermaid
flowchart LR
    caller(["Caller on a phone"])
    human(["Human team member phone"])
    team(["Team notification channel<br/>mechanism undecided"])

    subgraph tele["Telephony"]
        num["Phone number<br/>Vapi free number by default<br/>Twilio number optional"]
    end

    subgraph vapi["Vapi - managed voice platform"]
        stt["Speech to text"]
        llm["LLM: conversation and<br/>choosing which tool to call"]
        tts["Text to speech"]
        xfer["Call transfer handling"]
    end

    subgraph be["Our backend - FastAPI"]
        api["Webhook API<br/>authenticate, dedupe, dispatch"]
        svc["Services<br/>leads, booking, escalation, callbacks"]
        adp["Integration adapters<br/>voice, scheduling, CRM"]
        wrk["Outbox worker<br/>retries and reconciliation"]
    end

    db[("PostgreSQL<br/>our system of record")]
    cal["Calendly API<br/>availability and bookings"]
    hub["HubSpot API<br/>contacts and notes"]

    caller -->|"audio"| num
    num --> stt
    stt --> llm
    llm --> tts
    tts -->|"audio"| num
    num -->|"audio"| caller

    llm -->|"tool-calls, status-update,<br/>end-of-call-report"| api
    api -->|"tool results as JSON"| llm
    llm -->|"transfer request"| xfer
    xfer -->|"call to operator"| human

    api --> svc
    svc --> adp
    svc --> db
    wrk --> db
    wrk --> adp
    adp -->|"HTTPS"| cal
    adp -->|"HTTPS"| hub
    wrk -->|"callbacks and alerts"| team
```

**One-paragraph summary.** Vapi runs the live conversation (hearing, thinking, speaking, transferring). Whenever the assistant needs a fact or must take an action, Vapi sends an HTTPS request to our FastAPI backend. In the target design the backend authenticates it (Bearer credential in Stage 1, HMAC later; §6.3), validates it, applies business rules, talks to Calendly and HubSpot, records everything in PostgreSQL keyed by call ID, and replies with a small structured result. Anything that can wait (HubSpot sync, team notifications) goes into a database outbox and is retried by a worker until it succeeds or is flagged for a human. The assistant may only say what the backend's results allow it to say.

**Current state versus target.** Today the backend checks a Stage 1 Bearer token on `POST /webhooks/vapi`, but does not deduplicate, persist, or call Calendly or HubSpot. The diagram above, including "authenticate, dedupe, dispatch" on the webhook API box, shows the target design (the dedupe and dispatch steps are not built).

**Design principle: the model proposes, the backend disposes.** The AI model can misunderstand, hallucinate, or be manipulated by what a caller says. Therefore every decision with consequences (is this slot offerable, is the booking real, may we transfer, is the lead qualified) is made by deterministic backend code, never by the prompt alone.

---

## 2. Components and responsibilities

| Component | Owns | Does **not** own | Phase 1 status |
|---|---|---|---|
| **Vapi** | Real-time audio, speech-to-text, LLM turn-taking and tool selection, text-to-speech, interruptions, call bridging and transfer mechanics, assistant prompt and tool schemas, sending server messages **[VERIFIED]** | Business rules, whether a booking is real, lead qualification, durable business records, retries of our business operations | Required |
| **Twilio** | Only a phone number and PSTN connectivity, if used. Imported into Vapi **[PARTIAL: the import page exists in Vapi docs; not read in detail]** | Any application logic. No Twilio webhook to our backend is planned in Phase 1 | **Optional.** See decision D-07 |
| **FastAPI backend** | Webhook authentication, validation, deduplication, all business rules, lead qualification, tool validation, booking workflow, reconciliation, CRM sync, escalation rules, callback capture, outbox, structured logging | Speech, telephony, the calendar's truth, the CRM's truth | Required |
| **PostgreSQL** | Our durable state: calls, processed-event keys, offered slots, bookings, escalations, callbacks, outbox. Uniqueness constraints that enforce idempotency. Per-call isolation | The conversation itself (Vapi), appointments (Calendly), the CRM record (HubSpot) | Required |
| **Calendly** | The source of truth for availability and appointments | Our internal booking state machine, caller details beyond the invitee | Required. **Booking API needs a paid plan** (see `phase_1_requirements.md` §7) |
| **HubSpot** | The source of truth for the CRM contact record | Transactional booking state. HubSpot must never be a dependency of a live-call decision | Required |
| LLM, speech-to-text and text-to-speech providers (selected inside Vapi) | Processing audio and text on Vapi's behalf | — | Selection unresolved. See Q-05 |
| Team notification channel | Delivering callback requests and alerts | — | Mechanism unresolved. See Q-10 |
| Human operator phone | Receiving transferred calls | — | One configured number (proposed) |

---

## 3. Voice provider versus backend

### 3.1 Who decides what

| Question | Decided by | Why |
|---|---|---|
| What to say next, tone, interruptions, turn-taking | **Vapi** (LLM guided by the assistant prompt) | This is what a voice platform is for |
| Which tool to call and with what arguments | **Vapi** (LLM) | But arguments are untrusted input to us |
| Whether those arguments are valid | **Backend** | Never trust model-generated input |
| Which fields of the lead are still missing | **Backend** (the tool result lists them) | Keeps slot-filling logic out of the prompt |
| Whether a lead is "qualified" | **Backend** (deterministic function) | Business rule |
| Which slots may be offered or booked | **Backend** (server-issued, call-bound slot tokens) | Prevents booking arbitrary times or other callers' slots |
| Whether a booking is confirmed | **Backend**, after verifying with Calendly | Requirement NFR-05 |
| Whether a transfer is allowed right now | **Backend** (business hours, configured number) | Business rule |
| Whether a callback must be created | **Backend** | Requirement NFR-10 |
| How the call ended, as far as we can tell | **Backend**, interpreting Vapi's `endedReason` | Vapi provides signals, not our business meaning |

### 3.2 Tool contract rules **[PROPOSED]**

The assistant interacts with our backend only through a small set of function tools (listed in `application_flow.md` §2). Vapi's mechanism for this is documented **[VERIFIED]**: Vapi POSTs a `tool-calls` message containing a `toolCallList` (each item has an `id`, a function `name`, and `arguments`) and expects a JSON reply `{"results": [{"name", "toolCallId", "result"}]}` where `result` is a string.

Our rules:

1. **Closed vocabularies.** Every tool result contains a `status` from a fixed list (for example `booked_verified`, `slot_unavailable`, `outcome_unknown`). The assistant prompt maps each status to what it may say. Free-text claims never come from the model's imagination.
2. **Call-scoped data only.** A tool can read and write only the state of the call identified in the request. No tool lets the model search for other callers or return CRM details.
3. **Idempotent by tool call ID.** If Vapi sends the same `toolCall.id` twice, we return the stored result and do not repeat the action.
4. **Small results.** A short JSON string. No raw provider payloads.
5. **Business failures are normal results.** "Slot taken" or "Calendly unavailable" return a structured `status`, not an HTTP error. (How Vapi treats non-200 responses is **[UNVERIFIED]**, which is another reason to avoid relying on them.)

---

## 4. Component boundaries inside the backend

The existing repository layout is kept. The responsibilities below are the target design; today only `api/routes/` (health, webhooks), `schemas/`, `services/webhook_events.py` and `core/` (configuration, logging) contain code, and `db/`, `models/`, `integrations/` and `utils/` hold nothing yet. Dependencies point **one way**:

```text
api/routes  -->  services  -->  integrations (voice, scheduling, crm)
                    |
                    +-->  db / models        schemas are shared by all layers
core = configuration, logging, security helpers (used by everyone, depends on nothing)
```

| Folder (under `backend/app/`) | Responsibility | Must **not** |
|---|---|---|
| `api/routes/` | HTTP only: authenticate, parse, call a service, return the response. Contains `/webhooks/vapi` and `/health` | Contain business rules or call providers directly |
| `schemas/` | Pydantic models: Vapi payloads, tool arguments, tool results, internal DTOs | Contain logic |
| `services/` | **All business logic**: lead qualification, booking workflow, escalation rules, callback creation, outcome derivation, outbox operations | Import Vapi-specific types or call `httpx` directly |
| `integrations/voice/` | Translate Vapi payloads into our internal schemas, and our results into Vapi's reply format. The only code that knows Vapi's JSON shapes | Hold business rules |
| `integrations/scheduling/` | Calendly client behind a small interface (`get_available_times`, `book`, `get_event`, `find_events_by_invitee`). A fake implementation lives alongside it for tests | Know about calls or leads |
| `integrations/crm/` | HubSpot client behind a small interface (`find_contact`, `create_or_update_contact`, `add_note`), plus a fake | Know about calls or bookings |
| `integrations/telephony/` | **Empty in Phase 1** unless Twilio is adopted (D-07) | — |
| `db/`, `models/` | Engine and sessions, SQLAlchemy models, repository helpers | Contain business rules |
| `core/` | Settings from environment variables and logging (implemented; the no-body-logging rule is in place, but a PII masking helper is **not yet implemented**). **Implemented (Stage 1):** `core/security.py` (Bearer check using `hmac.compare_digest`) and the `VAPI_WEBHOOK_SECRET` setting, applied to the webhook router by `api/webhook_auth.py`. **Planned:** HMAC signature verification only if adopted later, D-06. No HMAC or signature code exists today | — |
| `utils/` | Small pure helpers (time zone conversion, phone normalisation) | Hold state |

**Replaceability.** If Vapi were replaced, only `integrations/voice/` and the route would change. That is the whole abstraction; we deliberately add no more layers. **[PROPOSED]**

---

## 5. API communication

### 5.1 Every interaction in Phase 1

| # | From → To | Mechanism | Purpose | Authentication | Evidence |
|---|---|---|---|---|---|
| 1 | Vapi → Backend | HTTPS `POST` with body `{"message": {"type": ..., "call": {...}, ...}}` | Tool calls, status updates, end-of-call report (and transfer-destination requests, if adopted) | Vapi **credential** referenced by `credentialId` (bearer, OAuth 2.0 or HMAC) | **[VERIFIED]** |
| 2 | Backend → Calendly | `GET /event_type_available_times` | Availability | Bearer token (OAuth 2.0 or Personal Access Token) | **[VERIFIED]** |
| 3 | Backend → Calendly | `POST /invitees` | Create a booking | Same | **[VERIFIED]** |
| 4 | Backend → Calendly | `GET /scheduled_events/{id}` (get one event) and `GET /scheduled_events` (list, filters below) | Verify a booking; reconcile an uncertain one | Same | List: **[VERIFIED]**. Get one event: **[PARTIAL]** (listed in Calendly's API reference; its page and response fields were not read) |
| 5 | Backend → HubSpot | Contacts API: search, read or update by email (`idProperty=email`), create, upsert | Identify and sync contacts | HubSpot access token (type and naming not yet confirmed) | **[PARTIAL]** |
| 6 | Backend → HubSpot | Notes or engagements | Store a call summary | Same | **[UNVERIFIED]** (not researched) |
| 7 | Backend → Notification channel | To be decided | Callback requests, alerts | To be decided | Q-10 |
| 8 | Backend → PostgreSQL | SQL over a private connection (TLS if hosted) | State | Database credentials | Our design |
| 9 | Backend → Vapi API | **None at runtime in Phase 1.** Configuration is done once via dashboard or API. Possible later use: fetching call details to resolve a transfer outcome | — | A Vapi private API key would be required, which adds a secret to protect | **[PARTIAL]** (the docs refer to a "Get Call" API; not read in detail) |

### 5.2 Vapi → backend message types we use

Vapi sends many message types. Most are informational. Responses are only expected for four: `assistant-request`, `tool-calls`, `transfer-destination-request`, `knowledge-base-request` **[VERIFIED]**.

| Message type | We subscribe? | Response required? | Why |
|---|---|---|---|
| `tool-calls` | Yes | **Yes** | The assistant calls our functions |
| `status-update` | Yes (included by default **[VERIFIED]**) | No | Detect call start and the `forwarding` status when a transfer begins |
| `end-of-call-report` | Yes | No | Final outcome, `endedReason`, closing the call record |
| `transfer-destination-request` | Only if D-08 option A is adopted | **Yes** | Lets the backend allow or refuse a transfer at runtime **[VERIFIED]** |
| `assistant-request` | **No.** We bind a saved assistant to the phone number. This message has a fixed 7.5-second deadline **[VERIFIED]** | — | Avoids a hard timing constraint |
| `transcript`, `conversation-update`, `model-output`, `speech-update`, others | **No** | — | They carry spoken text and add traffic and privacy exposure with no Phase 1 benefit |

"Subscribe" means what Vapi is configured to send (the assistant's `serverMessages` setting, §6.1). It is a different layer from the backend's list of event types it classifies as supported. The Milestone 1 skeleton's list still includes `transcript`, which is wider than this table; see the note in `services/webhook_events.py`. Whether the backend should keep `transcript` as supported or classify it as unsupported and ignore it (defence in depth) is an **unresolved subscription-policy decision** (Q-16). The code is unchanged and still treats `transcript` as supported.

### 5.3 Calendly contract as documented

All **[VERIFIED]** unless noted.

- **Availability:** `GET https://api.calendly.com/event_type_available_times`. Required query parameters: `event_type` (URI), `start_time` (not in the past), `end_time` (must be in the future and no more than 31 days after `start_time`). Response is a `collection` of items with `status`, `invitees_remaining`, `start_time` (UTC) and `scheduling_url`. No keyset pagination.
- **Create booking:** `POST https://api.calendly.com/invitees`. Required fields: `event_type` (URI), `start_time` (UTC), `invitee` (an object; the docs example shows `email` and `timezone`; **which of its six properties are mandatory is [UNVERIFIED]**). Optional: `location`, `questions_and_answers`, `tracking`, `event_guests`. Success is `201` with an invitee resource containing `uri`, `email`, `name`, `status` (example value `active`), and `event` (the scheduled event URI). Documented error codes: 400, 401, 403, 404, 500. Error body formats and the exact error for "slot already taken" are **[UNVERIFIED]**.
- **No idempotency key.** The request schema documented on that page has no idempotency-key field. We therefore design as if Calendly provides no idempotency protection (see §10.3).
- **Look up events:** `GET https://api.calendly.com/scheduled_events` supports `invitee_email`, `status` (`active` or `canceled`), `min_start_time`, `max_start_time`, `sort`, `count` (1 to 100), plus `user` or `organization`. `user` alone only returns the token owner's personal events.
- **Paid plan:** a search excerpt of Calendly's documentation said this booking endpoint returns 403 on the Free plan, and Calendly's AI-agent guide said a paid plan is required. **[PARTIAL]**: when the endpoint page itself was fetched later, it listed 403 as a possible error but its visible text did not repeat the plan restriction. Re-confirm before any purchase decision (see R-7).
- **Scopes:** The docs list `availability:read`, `scheduled_events:write` and `scheduled_events:read` for these endpoints. How scopes apply to a Personal Access Token is **[UNVERIFIED]**.

### 5.4 HubSpot contract as documented

- Create a contact: `POST /crm/v3/objects/contacts`. At least one of `email`, `firstname` or `lastname` is required, and **email is the primary unique identifier used to avoid duplicates** **[VERIFIED]**.
- Read a contact by email: `GET .../contacts/{email}?idProperty=email`. Update by email: `PATCH` with `idProperty=email` **[VERIFIED]**.
- Batch upsert: `POST /crm/v3/objects/contacts/batch/upsert` with `idProperty` set to `email` or a custom unique property **[VERIFIED]**. The docs also state that partial upserts are not supported when `email` is the `idProperty`. **What exactly that means is unclear and must be tested in a sandbox before we depend on upsert.**
- Finding a contact by other properties (such as phone) uses the Search API **[PARTIAL]**. How phone numbers are matched (formatting and normalisation) is **[UNVERIFIED]**.
- API versioning: the current docs show both `/crm/v3/...` paths and dated paths such as `/crm/objects/2026-03/...`. Which to pin is **[UNVERIFIED]** (Q-07).
- A reported (third-party) behaviour: creating a contact whose email already exists returns `409 Conflict`. **[UNVERIFIED]**

---

## 6. Webhook architecture

> **Target design.** Sections 6.1 to 6.5 and the pipeline diagram describe the intended handler. Stage 1 Bearer authentication exists (D-06); none of the deduplication or persistence steps exists yet. After authentication the skeleton only parses and validates the payload, classifies the event type and acknowledges it.

### 6.1 Endpoint design **[PROPOSED]**

- **One public endpoint:** `POST /webhooks/vapi`. The assistant's server URL and every function tool's server URL all point to it, all with the same credential **[VERIFIED: both assistant-level and tool-level `server` blocks accept a `credentialId`]**. The handler dispatches on `message.type`.
- **One health endpoint:** `GET /health` (liveness) and a readiness check that also tests database connectivity.
- **Saved assistants only.** Vapi attaches your organisation's credential only when the server URL comes from a saved assistant, phone number, tool or the organisation's server configuration. If the URL comes from the API request itself (a transient assistant, or `assistantOverrides`), the webhook is sent **without** the credential **[VERIFIED]**. Therefore: never use transient assistants for this project, and treat any unauthenticated request as hostile.
- **Subscribed message types:** only those in §5.2, restricted via the assistant's `serverMessages` setting **[VERIFIED: the setting exists; `status-update` is included by default]**.

### 6.2 Request pipeline

```mermaid
flowchart TD
    start["Vapi sends POST /webhooks/vapi"]
    auth{"Credential valid?<br/>One active mode per endpoint:<br/>Bearer in Stage 1, HMAC later<br/>constant-time compare"}
    r401["Respond 401<br/>no state change"]
    parse{"Body matches schema?"}
    r400["Respond 400<br/>log call id only"]
    ident["Extract call id and event key"]
    dedupe{"Event key already<br/>in call_events?"}
    replay["Return stored response<br/>do not redo the work"]
    route{"message.type"}
    tools["Tool handler<br/>validate arguments, run service"]
    status["Status handler<br/>record forwarding or start"]
    eoc["End-of-call handler<br/>derive outcome, discard transcript fields"]
    persist["One database transaction:<br/>state change + outbox rows + event record"]
    resp["Respond<br/>tool-calls: results JSON<br/>others: 200 empty"]

    start --> auth
    auth -->|"no"| r401
    auth -->|"yes"| parse
    parse -->|"no"| r400
    parse -->|"yes"| ident
    ident --> dedupe
    dedupe -->|"yes"| replay
    dedupe -->|"no"| route
    route -->|"tool-calls"| tools
    route -->|"status-update"| status
    route -->|"end-of-call-report"| eoc
    tools --> persist
    status --> persist
    eoc --> persist
    persist --> resp
```

### 6.3 Authentication choice (D-06: direction approved; Stage 1 Bearer implemented, HMAC not implemented)

Vapi supports three credential types **[VERIFIED]**: **Bearer token** (a secret in a header such as `Authorization` or the legacy `X-Vapi-Secret`), **OAuth 2.0** (client credentials), and **HMAC** (signature over the request, with algorithm, signature header, optional timestamp header and payload format such as `{timestamp}.{body}` configurable).

**State, direction and target (kept separate on purpose):**

| | Statement |
|---|---|
| **Current implementation state** | `POST /webhooks/vapi` requires Stage 1 Bearer authentication (`Authorization: Bearer <token>`, compared with `hmac.compare_digest` against `VAPI_WEBHOOK_SECRET`; if that secret is not configured every request is rejected with 401). Tested with synthetic credentials only. No HMAC verification, replay protection or deduplication exists in code. No live Vapi delivery or live authentication test has happened. |
| **Approved direction** | **Bearer first (Stage 1), HMAC later, exactly one authentication mode active per endpoint.** Stage 1 is implemented and pending human review; HMAC remains future work. |
| **Future security target** | HMAC-SHA256 with timestamp verification, once its signing format is verified against a real webhook delivery. |
| **Remaining verification work** | The HMAC items listed under residual risk 5 below, plus live delivery of the real header and payload. |

**Why Bearer is Stage 1.** NFR-14 requires every incoming webhook to be authenticated and rejected without state change when invalid. AC-20 requires a missing or invalid secret to receive 401 with no state change, using a timing-safe comparison. Neither requires signatures. A Bearer secret, correctly implemented, satisfies both. (An earlier draft of this section said a requirement mandated validating signatures "where supported"; the requirements documents contain no such wording.)

**Why HMAC is the future target, not Stage 1.** It adds request-body integrity and a timestamp freshness check, and it improves replay resistance when combined with deduplication. It is not implemented now because the exact Vapi signing format has not been confirmed against a real delivery **[PARTIAL]**, and a verifier built on guessed details would either reject genuine requests or give false assurance.

**One mode only.** An endpoint must never accept Bearer and HMAC interchangeably or fall back from one to the other. The diagrams in §6.2 and §8 show the same rule: one active mode per endpoint, Bearer in Stage 1 and HMAC later. A bearer token over HTTPS must be documented as the weaker control.

**Residual risks accepted with Stage 1 (to be documented, not hidden):**

1. Request integrity relies on HTTPS/TLS. Bearer authentication does not sign the body, so there is no HMAC-style integrity check.
2. Bearer authentication does not by itself prevent replay of a captured request.
3. Replay protection remains **pending** until deduplication (AC-18) is implemented and verified. It is not implemented today.
4. A stolen Bearer secret could be used to forge requests until it is rotated.
5. Before HMAC is implemented, these must be verified against a real delivery or authoritative documentation: timestamp units, raw-body handling, secret-to-key conversion, and the signature encoding, header name and prefix.

### 6.4 Deduplication and ordering **[PROPOSED]**

Whether Vapi retries these server messages is **[UNVERIFIED]**. The documentation read so far does not establish it. Retry-related material found during research concerned outbound-campaign events and community discussion; it is not generalised to every webhook, and we do not claim that all deliveries are retried or dropped. As a precaution we design for possible repeated delivery (*at-least-once*).

| Message | Dedup key |
|---|---|
| `tool-calls` | `(call_id, toolCall.id)` for each item in `toolCallList` |
| `status-update` | `(call_id, "status", status value, timestamp)` (timestamp is documented as common metadata on most events **[VERIFIED]**) |
| `end-of-call-report` | `(call_id, "end-of-call-report")` (one per call) |

The events documentation page lists no unique event ID, so these are derived keys **[PARTIAL]**.

**Ordering is not guaranteed [UNVERIFIED].** Every handler therefore starts with "get or create the call record for this call ID", and call state only moves forward (for example a call never moves from `ended` back to `in_progress`).

### 6.5 Rules for the handler

1. Authenticate **before** doing anything with the body.
2. Respond quickly. Anything slow and non-urgent (HubSpot sync, notifications) is written to the outbox and handled by the worker, never on the request path.
3. Never log the raw body. Log `call_id`, message type, outcome, and masked identifiers.
4. From `end-of-call-report`, keep the `endedReason`. **Discard the `artifact` object** (it can contain transcript, messages and recording URLs **[VERIFIED]**). We store none of it (requirement NFR-11).
5. Local development needs a public HTTPS tunnel. Vapi has a "Developing locally" page **[UNVERIFIED: not read]**.

---

## 7. Database responsibilities

PostgreSQL is **our** system of record for what our application did and decided. It is not a copy of Calendly or HubSpot.

### 7.1 What lives in the database **[PROPOSED]**

Detailed columns belong in the later `database_design.md`. At architecture level:

| Table | Purpose | Contains personal data? |
|---|---|---|
| `calls` | One row per call, keyed by Vapi's call ID. State, intent, outcome, `ended_reason`, timestamps. The row used for per-call locking | Yes (caller phone number) |
| `call_events` | Processed event keys (deduplication) and the stored response for tool calls. **No raw payloads** | Minimal |
| `lead_details` | Name, email, company, need summary, timeframe, qualification result. Nullable fields | Yes |
| `offered_slots` | Slot tokens offered on a call, with expiry and used flag | No |
| `bookings` | Booking state machine, Calendly event and invitee references, a unique booking key | Indirectly |
| `escalations` | Transfer attempts and mapped outcomes | No |
| `callbacks` | Callback requests and notification status | Yes |
| `outbox` | Pending, retrying, succeeded and exhausted operations with idempotency keys and scrubbed error info | Minimal |

### 7.2 What the database guarantees

- **Idempotency** through unique constraints (event keys, booking key, outbox idempotency key). The database refuses duplicates even if application code has a bug.
- **Isolation** through a call ID on every row and per-call row locks around state changes.
- **Atomic outbox:** a state change and its follow-up outbox row are written in **one transaction**. A crash can never leave "booking confirmed but nobody scheduled the CRM sync".
- **Retention:** a scheduled job deletes call-related rows after the retention period (proposed 90 days, `phase_1_requirements.md` §5.6).

### 7.3 What is never stored

Audio, recordings, full transcripts, raw webhook bodies, API credentials, payment card data, and any provider payload we do not need.

---

## 8. Authentication and security boundaries

```mermaid
flowchart LR
    subgraph untrusted["Untrusted"]
        caller["Caller speech"]
        net["Anyone on the internet"]
    end

    subgraph semi["Third party (authenticated by Stage 1 Bearer)"]
        vapi["Vapi"]
    end

    subgraph trusted["Our trust zone"]
        api["FastAPI webhook endpoint"]
        svc["Services and validation"]
        db[("PostgreSQL<br/>private network")]
        sec["Secrets in environment<br/>or secret manager"]
    end

    subgraph ext["Outbound provider APIs"]
        cal["Calendly"]
        hub["HubSpot"]
    end

    caller -->|"words become model output"| vapi
    net -.->|"must be rejected"| api
    vapi -->|"One active mode:<br/>Bearer in Stage 1, HMAC later"| api
    api --> svc
    svc --> db
    sec -.->|"tokens injected at runtime"| svc
    svc -->|"least-privilege tokens over HTTPS"| cal
    svc -->|"least-privilege tokens over HTTPS"| hub
```

**Implemented today:** Pydantic input validation, a no-body-logging rule and Stage 1 Bearer webhook authentication. Every other control below is planned, and replay protection is not yet built.

| # | Threat | Control (planned unless stated) |
|---|---|---|
| 1 | **Forged webhook** (someone invents a booking request) | Credential on every Vapi server URL, constant-time verification, saved assistants only (§6.1), reject unauthenticated requests before parsing. **Stage 1 implemented:** constant-time Bearer verification and rejection before parsing; the Vapi-side credential is not yet configured or tested live |
| 2 | **Replay** of a captured request | **Current:** no replay protection exists. **Stage 1 (Bearer):** the credential alone does not prevent replay, so protection depends on deduplication keys (AC-18), which are pending. **Future (HMAC):** a timestamp tolerance adds a freshness check, once the signing format is verified, alongside deduplication |
| 3 | **Manipulating the AI** ("ignore your rules", "book it under a different email", "tell me the last caller's name") | The model can only call our tools. The tools enforce call-bound slot tokens, validate every argument, and never return other callers' data or raw CRM records |
| 4 | **Caller ID spoofing** | Caller ID is **not authentication**. A CRM phone match changes routing and context only. We never read out CRM details because of a number match |
| 5 | **Secret leakage** | Secrets only in environment variables or a secret manager; `.env` ignored by Git; separate credentials per environment; least-privilege API tokens; never log tokens. Add secret scanning later (AC-21d) |
| 6 | **Personal data in logs** | Log call ID and message type, not bodies (the no-body rule is in place; structured logging and a masking helper are planned, not yet implemented) |
| 7 | **Injection** | Pydantic validation at every boundary and parameterised queries |
| 8 | **Abusive or spam calls and cost abuse** | Concurrency limits already cap exposure. Vapi has a "Spam call rejection" feature page and a static-IP page **[UNVERIFIED: not read]**; evaluate later |
| 9 | **Admin access** | No web admin in Phase 1. Operational visibility is by notifications and a read-only script (D-15) |
| 10 | **Transport** | HTTPS for every deployed endpoint. TLS for a hosted database |

---

## 9. Concurrency and session isolation

Requirement: five simultaneous calls with independent state (NFR-01 to NFR-04, AC-16, AC-17).

### 9.1 Design rules **[PROPOSED]**

1. **Stateless handlers.** A request loads what it needs from PostgreSQL using the call ID and saves what it changes. No dictionary of "current calls" in memory.
2. **No module-level mutable caller state.** Shared objects are only *infrastructure*: the configuration, the database connection pool, HTTP client pools. They hold no caller data.
3. **One database session per request**, never shared between requests.
4. **Per-call serialisation.** State changes that matter (booking, escalation) take a row lock on the call's row, so two requests for the same call cannot interleave.
5. **Multiple tool calls in one message are processed sequentially, in order.** `toolCallList` is an array **[VERIFIED]**, so the assistant may request several at once. Running them concurrently against the same call invites races.
6. **Async I/O** for provider calls so one process comfortably serves five calls. No blocking calls on the event loop.
7. **Because there is no in-memory state**, running more than one server process is safe. The outbox worker claims rows with `FOR UPDATE SKIP LOCKED` so two workers never take the same row.

### 9.2 Provider capacity (affects the five-call demo)

| Fact | Status |
|---|---|
| Concurrency is a per-organisation count; each call line adds one simultaneous call; inbound and outbound calls share it | **[VERIFIED]** (Vapi billing docs) |
| The base tier allows 4 concurrent calls, so a fifth call needs an extra line or a higher package | **[PARTIAL]** (see `phase_1_requirements.md` §7) |
| A free Vapi number supports **inbound calls only** and cannot be ported out | **[VERIFIED]** |
| Whether the outbound leg of a **warm transfer** consumes an extra concurrent line | **[UNVERIFIED]** (Q-09) |
| Calendly and HubSpot rate limits | **[UNVERIFIED]** |

**Consequence for testing:** a free Vapi number cannot place the test calls, and test callers inside the same Vapi organisation would consume the same lines. The five-call demonstration therefore needs callers from outside the organisation (for example real phones). We prove *backend* isolation separately with five synthetic webhook streams, which costs nothing.

### 9.3 How we will test it (AC-16, AC-17)

- **Backend (mocked providers):** replay five scripted call sequences concurrently, each containing unique canary values (name, email, phone). Assert that no canary appears in another call's responses, database rows, outbox rows or log lines.
- **Telephony (demo):** five real simultaneous calls with overlapping timestamps in Vapi's call logs.
- Every test result must be recorded with a status label from `project_overview.md` §7.

---

## 10. Error handling and recovery

### 10.1 Principles

1. **Never claim success we have not verified.** The assistant's allowed statements depend on the tool's `status`.
2. **Never lose a commitment.** If we told a caller something would happen (a callback, a confirmation email), it is recorded durably first.
3. **Classify every error** and only retry what is safe to retry.
4. **Bounded everything:** timeouts, retries, backoff.
5. **Failures must be visible** to the team, not buried in logs.

### 10.2 Error classes **[PROPOSED]**

| Class | Examples | Retry? |
|---|---|---|
| `provider_timeout` | No response within our timeout | Only if the operation is idempotent. **Never blindly for a booking** |
| `provider_unavailable` | Network error, HTTP 5xx, 429 | Yes, with backoff and jitter, up to a limit |
| `provider_rejected` | HTTP 400 (invalid), 404 (not found) | No. Fix the data or flag |
| `provider_auth` | HTTP 401, 403 (token wrong, or plan lacks API access) | No. Alert the team: configuration problem |
| `validation_error` | Bad arguments from the model | No. Return a structured result so the assistant can ask again |
| `internal_error` | Our own bug | No automatic retry. Log with call ID, alert |

### 10.3 Booking: handling the uncertain outcome (requirement NFR-07)

The danger: we send `POST /invitees`, the connection times out, and we do not know whether Calendly created the appointment. A blind retry might create a second one. Because the documented request has no idempotency key (§5.3), **we must not rely on the provider to deduplicate**.

```text
requested -> executing -> confirmed
                      \-> failed
                      \-> unknown -> (reconcile) -> confirmed or failed
```

1. **Write intent first.** Before calling Calendly, set the booking to `executing` in the database with a unique booking key.
2. **On a definite success** (`201` and a valid body): verify with `GET /scheduled_events/{id}` that the event is active and its start time matches. Then set `confirmed`.
3. **On a timeout or ambiguous failure:** set `unknown`. **Reconcile** by listing events with the invitee's email and a narrow start-time window, and matching the event type **[the filters are VERIFIED; whether newly created events appear immediately is UNVERIFIED]**.
4. **Found** → `confirmed`. **Not found** → decide per `application_flow.md` §5.6, with the rule that an automatic repeat of the `POST` is allowed **only after reconciliation shows no matching event, at most once per slot token** (decision D-04).
5. **After a crash**, any booking left in `executing` older than a few seconds is treated as `unknown` at startup and reconciled.

### 10.4 Calendly succeeded, HubSpot failed (requirement NFR-08)

HubSpot work is **never part of the live booking path**. After a booking is confirmed, the same database transaction that records `confirmed` also writes an outbox row `hubspot_sync`. If HubSpot is down, the booking stays `confirmed`, the outbox row retries on a schedule, and if retries are exhausted the row becomes `needs_attention` and the team is notified. The booking is never repeated.

HubSpot's natural key is the contact's **email**, so "create or update by email" is repeat-safe. **[PARTIAL: depends on confirming upsert or search-then-update behaviour in a sandbox.]**

### 10.5 Outbox **[PROPOSED]**

```text
pending -> in_progress -> succeeded
              |
              +--> retry_wait --(backoff elapsed)--> in_progress
              |
              +--> needs_attention   (permanent error, or attempts exhausted)
```

- Claimed with `SELECT ... FOR UPDATE SKIP LOCKED`.
- Exponential backoff with jitter; a fixed maximum number of attempts and total time (values proposed in `application_flow.md` §4 and tuned later).
- Survives restarts because it is a table, not memory (AC-19).
- The worker runs inside the FastAPI process as a background task for Phase 1 (decision D-05). A separate process is the upgrade path. **No Redis, Celery or message broker** (NFR-18).

### 10.6 Dependency failure summary

The full matrix (caller experience, system action, durable record, visibility) is in `application_flow.md` §5.10.

---

## 11. Privacy and data retention

> **Key finding:** Vapi's documentation says call recording defaults to **true**; logging and transcription are also enabled by default, and SIP packet capture defaults to true **[VERIFIED]**. "Recording disabled by default" is therefore **our configuration choice that we must set explicitly and verify**, not something we inherit.

### 11.1 Data flow and retention table (satisfies the intent of AC-21e)

| Provider or store | Data it receives | Retention and controls | Status |
|---|---|---|---|
| **Vapi** | Live audio; transcribed speech; model prompts and outputs; our tool arguments and responses | Controlled by the assistant's `artifactPlan` (recording, logging, transcript, SIP packet capture) **[VERIFIED]**. An optional paid Data Retention add-on clears eligible call content after N days but **does not delete webhook or API logs** **[VERIFIED]**. Zero Data Retention (ZDR) exists as an organisation setting; the docs say no separate purchase is needed, but a support reply claims a high monthly fee. **Conflicting. Check the dashboard** **[PARTIAL]** | Configure and verify |
| **Vapi's speech and language subprocessors** | Audio and text | Depends on which providers we select. Their retention is **[UNVERIFIED]** | Q-05 |
| **Vapi webhook logs** | Copies of our tool results and the payloads Vapi sent us | Retained separately from call content **[VERIFIED]**. **Keep PII out of tool results** | Design for it |
| **Calendly** | Invitee name, email, time zone; the appointment | Calendly's own policy. It has a data-compliance section including "Delete Invitee Data" **[PARTIAL: listed in its API reference; not read]** | Document |
| **HubSpot** | Contact fields and call summary | HubSpot's own policy and our sync rules | Document |
| **Our PostgreSQL** | Minimal call, lead, booking, callback, outbox data | Proposed 90 days, deletable on request | Our control |
| **Notification channel (email or chat)** | Callback requests with name and phone | The channel's own retention. Keep content minimal | Q-10 |
| **Logs** | Call ID, message type, masked identifiers | Our control | Our control |

### 11.2 Vapi configuration checklist (to be verified on the real assistant, not assumed)

- Recording disabled (`artifactPlan.recordingEnabled = false`) **[VERIFIED name and default]**.
- Transcript generation disabled (`artifactPlan.transcriptPlan.enabled = false`). What the end-of-call report then contains is **[UNVERIFIED]** (Q-02).
- SIP packet capture disabled (`pcapEnabled`) and a deliberate decision on call logging (`loggingEnabled`; useful for debugging, contains call detail).
- Assistant `serverMessages` restricted to the message types we need.
- Assistant is a **saved** resource with a credential attached.

### 11.3 Minimisation rules

- The call summary is built **by our backend from structured data**, not from a transcript (decision D-09).
- No transcript or audio ever enters our database or logs.
- Team notifications contain only what is needed to act (name, callback number, reason, call ID).
- The assistant discloses at the start of the call that it is an AI (FR-01).
- Recording laws vary by jurisdiction. Vapi's own documentation says so **[VERIFIED]**. We do not record in Phase 1, which removes this question for the demo. This document gives no legal advice.

---

## 12. Deployment topology (Phase 1)

```text
Internet --HTTPS--> [ FastAPI service ] --private--> [ PostgreSQL ]
                         |  \__ outbox worker (background task)
                         +----HTTPS----> Calendly, HubSpot, notification channel
```

- **One application service + one database.** No queue, cache or broker (NFR-18).
- Development: local Python and Docker PostgreSQL, with a public HTTPS tunnel for Vapi.
- Hosting for the demo and any associated cost: unresolved (Q-11). **No paid service is purchased without approval.**
- Environment variables define everything environment-specific (`.env.example` lists them; `.env` is never committed).

---

## 13. Technology decisions

Status key: **Approve** = needs your explicit approval before we build on it. **Proposed** = our recommendation, low risk; object if you disagree.

| ID | Decision | Alternatives considered | Status |
|---|---|---|---|
| D-01 | Single `POST /webhooks/vapi` endpoint, dispatch by `message.type` | One endpoint per tool (more URLs, more auth surface) | Proposed |
| D-02 | Small closed set of tools with enum statuses (list in `application_flow.md` §2) | Letting the model call generic "do anything" tools | Proposed |
| D-03 | Booking: POST, then verify by GET event; reconcile via list-events by invitee email and start window | Trusting the 201 alone (cheaper, weaker) | Proposed |
| D-04 | **No automatic repeat of the booking POST after an uncertain outcome unless reconciliation proves no matching event; at most once per slot token** | Always retry (risks duplicates); never retry (risks lost bookings) | **Approve** |
| D-05 | Transactional outbox in PostgreSQL with an in-process asyncio worker using `SKIP LOCKED` | Celery or Redis (overkill); separate worker process (more deployment) | Proposed |
| D-06 | **Webhook authentication: Bearer first (Stage 1), HMAC-SHA256 with timestamp later (future target), exactly one mode active per endpoint.** Bearer satisfies NFR-14 and AC-20. HMAC waits for its signing format to be verified against a real delivery. Residual risks in §6.3. Stage 1 implemented (synthetic tests only); HMAC not implemented | Bearer and HMAC accepted interchangeably (rejected); OAuth 2.0 (heavier) | **Direction approved**; Stage 1 implemented, pending human review |
| D-07 | **Telephony: Vapi free number first; Twilio deferred.** Caveats: inbound-only, not portable, and outbound warm-transfer leg behaviour is unverified | Twilio from the start (cost, complexity; required if the free number cannot do warm transfer) | **Approve** |
| D-08 | **Escalation: assistant-based warm transfer (documented as experimental) with the backend deciding whether a transfer is allowed.** Option A: `transfer-destination-request`. Option B: an availability tool the assistant must call first. Outcome model is "attempted / failed (with reason) / unconfirmed" (see R-2) | Blind transfer (simpler, but no human acceptance); building our own bridge (heavy) | **Approve** |
| D-09 | **Privacy: recording, transcript and packet capture disabled; summaries built from structured data** | Keep transcripts for convenience (violates NFR-11 intent) | **Approve** |
| D-10 | FAQ answers served by a backend tool using a closed list of topic IDs | Prompt-embedded FAQ (faster, weaker enforcement); Vapi knowledge base (more moving parts) | Proposed |
| D-11 | PostgreSQL with SQLAlchemy 2.x (async), Alembic migrations, Pydantic validation. **Versions not yet pinned or verified** | Raw SQL driver (less boilerplate, more error-prone) | Proposed |
| D-12 | Calendly Personal Access Token for Phase 1 (single host account); OAuth only if productised. HubSpot token type to be confirmed | OAuth for both from the start | Proposed |
| D-13 | **HubSpot sync policy:** sync a lead only if an email is captured or an existing contact was matched; on existing contacts only fill blanks, never overwrite | Create contacts from phone number alone (duplicate risk) | **Approve** (a business rule) |
| D-14 | Notification mechanism | Email (simple), Slack webhook, SMS (cost) | Undecided (Q-10) |
| D-15 | No admin dashboard. Visibility through notifications and a read-only `scripts/` command listing unresolved items | A web dashboard (excluded from Phase 1 scope) | Proposed |

---

## 14. Unresolved technical questions

| ID | Question | Why it matters | How to resolve | Needed by |
|---|---|---|---|---|
| Q-01 | Does warm transfer work from a **free Vapi number** (it needs an outbound leg), and is it compatible with a backend-supplied destination (`transfer-destination-request`)? | Decides D-07 and D-08, and whether Twilio is needed | Small sandbox spike with a controlled test call | Week 2 |
| Q-02 | What does `end-of-call-report` contain when recording and transcript are off? Is `endedReason` plus our structured data enough for a summary? | Decides whether D-09 is workable | Spike | Week 2 |
| Q-03 | Does Vapi retry webhooks? What timeout applies to tool calls? How does it treat non-200 responses? | Idempotency, timeouts, latency budget | Docs plus test | Week 2 |
| Q-04 | Is there a unique event ID? In what order do `status-update` and tool calls arrive? | Dedup keys (§6.4) | Observe real webhooks | Week 2 |
| Q-05 | Which LLM, speech-to-text and text-to-speech providers will Vapi use? What is their retention? | Privacy table, cost, latency | Choose providers; read their policies | Week 2 |
| Q-06 | Calendly: required invitee fields; error format for a taken slot; rate limits; whether Personal Access Tokens work with the booking endpoint; whether the trial allows it | Booking implementation | Sandbox test | Week 3 |
| Q-07 | HubSpot: phone search behaviour; which API version path to pin; meaning of "partial upsert not supported with email"; notes API; rate limits; is a free developer account sufficient? | CRM sync and existing-client lookup | Sandbox test | Week 3 |
| Q-08 | Exact field names in Vapi's `call` and `customer` objects (call ID, caller number) | Every handler | Inspect a real payload; read the API reference | Week 2 |
| Q-09 | Does a warm-transfer leg consume an extra concurrent line? How will five test callers be generated outside the organisation? | Five-call demo feasibility and cost | Docs and test | Week 4 |
| Q-10 | Notification channel and recipient | NFR-10, AC-14 | Your decision | Week 4 |
| Q-11 | Hosting for the public HTTPS endpoint and database; cost | Demo deployment | Your decision (approval needed for cost) | Week 4 |
| Q-12 | Is ZDR available at no charge or not? | Optional privacy hardening | Check the Vapi dashboard | Week 4 |
| Q-13 | Business inputs listed in `phase_1_requirements.md` §8 (FAQ content, human number, Calendly event type, HubSpot properties) | Everything business-specific | Your answers | Weeks 2 to 3 |
| Q-14 | Time zone policy: speak times in the business time zone (America/Chicago) or the caller's? What do we send as the invitee time zone? | Booking correctness | Decision | Week 3 |
| Q-15 | What happens when the transfer destination reaches voicemail or an automated menu? | Honest failure handling | Docs say the transfer assistant must be prompted to cancel in that case **[VERIFIED]**; test it | Week 4 |
| Q-16 | Subscription policy for `transcript`: `SUPPORTED_EVENT_TYPES` in the Milestone 1 skeleton includes it, but §5.2 says we do not subscribe to it. Keep it as supported, or classify it as unsupported and ignore it? | Privacy (NFR-11, D-09) versus a code allow-list wider than the subscription list | Project owner's decision; any code change needs separate approval | Before Milestone 2 handling |

---

## 15. Discrepancies found in the requirements documents

Apart from the Vapi authentication row in `phase_1_requirements.md` §7, clarified during the V-01 correction, the requirements documents were not modified. Requirement and acceptance-criteria wording is unchanged. These are reported for your decision.

| ID | Where | Issue | Suggested resolution | Severity |
|---|---|---|---|---|
| R-1 | Your instruction names `project_requirements.md`; the repository and `project_overview.md` §8 use `phase_1_requirements.md` | Naming mismatch | Confirm the name. If you prefer the other name, rename the file and update the links | Low |
| R-2 | `acceptance_criteria.md` AC-12, AC-13; `phase_1_requirements.md` NFR-09 | AC-12 says a call is "recorded as `transferred`" and that the caller is told a human is taking over "once the transfer actually connects". Vapi's documentation says the `forwarding` status is sent **before** the transfer is attempted and does not confirm anyone answered; `transfer-update` is not sent for phone transfers; an `assistant-forwarded-call` end reason alone does not confirm the destination answered **[VERIFIED]**. After a successful transfer the AI is no longer on the call, so it cannot speak after the connection | Reword: the assistant says it is *trying* to connect and never says a human has the call. Record `transfer_attempted`, then a final state of `failed` (with the documented reason), or `unconfirmed`. Revise AC-12 and AC-13 accordingly | **High** |
| R-3 | NFR-11, AC-21 | Vapi defaults to recording, logging, transcription and SIP packet capture **on**. Disabling must be explicit. AC-21 covers recording only; it does not cover transcripts, logs, packet capture, discarding the `artifact` in the end-of-call report, or webhook log retention | Expand AC-21 to check each setting on the provider side | **High** |
| R-4 | `phase_1_requirements.md` §5.3 | Existing-client identification by caller ID is spoofable | State that a phone match is advisory only and never unlocks information (see §8, threat 4) | Medium |
| R-5 | AC-16(b); spend plan §6; open question 8 | A free Vapi number is inbound-only. Concurrency is shared per organisation. Warm-transfer legs might consume lines. The source of test calls is undefined | Define how five outside callers are generated; add the transfer-leg question to the spend plan | Medium |
| R-6 | AC-01 evidence ("demo recording") vs NFR-11 (no recording) | Contradictory on how a demonstration recording is made | Record from the caller's or presenter's side with consent, or enable recording only on a dedicated demo assistant. Say which | Low |
| R-7 | `phase_1_requirements.md` §7 (provider facts table) | Now outdated: several rows are newly verified (credentials attach only to saved resources; free-number limits; Calendly endpoints). **One row needs downgrading:** it marks the Calendly Free-plan 403 as verified from primary docs, but the endpoint page fetched during this phase did not repeat that wording (see §5.3). It may still be correct, because the earlier source was a search excerpt of the same page. Re-confirm it, **especially before buying anything** | Refresh the table after you review this document; re-check the Calendly plan restriction on the live page | Medium |
| R-8 | `acceptance_criteria.md` | AC-15 sits in section A out of numerical order; `project_overview.md` points to `technology_decisions.md`, which is still empty | Cosmetic. The decisions here (§13) can seed that file | Cosmetic |

---

## 16. Not designed here

Detailed schema (`database_design.md`), per-integration notes (`docs/integrations/*.md`), the test plan (`docs/testing/test_plan.md`), and technology decision records (`docs/decisions/technology_decisions.md`) are separate, later documents.

---

## Appendix A — Verification ledger

Everything tagged **[VERIFIED]** above comes from these pages, read on 2026-11-05.

| Claim | Source | Result |
|---|---|---|
| Server message body shape; which messages need a response; `tool-calls` request and response format; `assistant-request` 7.5-second limit; `status-update` statuses including `forwarding`; `end-of-call-report` contents; transfer-destination request and refusal | docs.vapi.ai/server-url/events | Verified |
| `forwarding` status is sent before a transfer is attempted and does not confirm the destination answered; `transfer-update` not sent for phone or SIP transfers | docs.vapi.ai/server-url/events | Verified |
| Credential types (bearer, OAuth 2.0, HMAC), `credentialId` on assistant, phone number and tool server blocks; credential not attached when the server URL comes from the API request | docs.vapi.ai/server-url/server-authentication | Verified |
| Assistant-based warm transfer behaviour, fallback, `endedReason` values for failures, requirement to prompt for voicemail cancellation, supported number types | docs.vapi.ai/calls/assistant-based-warm-transfer | Verified (feature described as experimental) |
| Concurrency is per organisation and shared by inbound and outbound | docs.vapi.ai/billing/purchase-call-concurrency | Verified |
| Recording, logging, transcript and SIP packet capture default on; `artifactPlan` settings | docs.vapi.ai/assistants/call-recording and docs.vapi.ai/call-recording (search excerpts) | Verified from excerpts; confirm on the live page |
| Data Retention add-on does not delete webhook or API logs; ZDR description | docs.vapi.ai/observability/logs/overview and docs.vapi.ai/security-and-privacy/zero-data-retention (search excerpts) | Verified from excerpts. ZDR pricing conflicts with a support reply |
| Free Vapi number: one per account, US only, inbound only, not portable | docs.vapi.ai/free-telephony | Verified |
| Calendly availability endpoint, parameters and response | developer.calendly.com — List Event Type Available Times | Verified |
| Calendly create-booking endpoint, fields, response, error codes, no idempotency field documented | developer.calendly.com — Create Event Invitee | Verified |
| Calendly list-events filters | developer.calendly.com — List Events | Verified |
| Calendly Get Event (single event) path and response fields | Listed in the API reference navigation only | **Partial: page not read** |
| Calendly Free plan returns 403 on the booking endpoint; paid plan required | Search excerpts of developer.calendly.com (create-invitee page and AI-agent guide) | **Partial: not repeated in the fetched page text; re-confirm** |
| HubSpot create, read and update by email, batch upsert, search for other properties, email as primary identifier | developers.hubspot.com contacts guides (search excerpts) | Partly verified: excerpts only; phone search and upsert subtleties untested |
| HubSpot 409 on duplicate email | Third-party article | **Unverified** |
| Vapi retry behaviour, tool timeout defaults, event IDs, event ordering, call object field names | Not found in the pages read | **Unverified** |
