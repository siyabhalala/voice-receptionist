# Application Flow — Phase 1

> **Status:** Draft v0.1 — design document. Apart from the Milestone 1 foundation described in the implementation-status note below, nothing here is implemented or tested.
> **Date of provider research:** 2026-11-05.
> **Based on:** `project_overview.md`, `phase_1_requirements.md`, `acceptance_criteria.md`, and `system_architecture.md` (read that first; this document uses its terms).
> **Evidence tags** (**[VERIFIED]**, **[PARTIAL]**, **[UNVERIFIED]**, **[PROPOSED]**) mean the same as in `system_architecture.md` §0.1. Anything without a tag is our own design reasoning.
> **Nature of project:** Simulated client and portfolio engineering exercise.
> **Implementation status:** every flow below is the **target architecture**. The current backend has only `GET /health` and a `POST /webhooks/vapi` skeleton protected by Stage 1 Bearer authentication (D-06; payload-shape validation, event-type classification, tests with synthetic payloads and synthetic credentials only). The one tool that exists is `check_availability` (read-only Calendly availability, reduced form: no slot tokens, no window widening; **Tested with mocked integrations only**, see `docs/integrations/vapi.md`); every other tool is target design. HMAC is a future target and is **not implemented**. Event deduplication, idempotency and replay protection are **not implemented** (AC-18 pending). Where a flow says the backend dedupes, that is target behaviour. The Bearer 401 behaviour exists but has not been verified against a live Vapi delivery.

## How to read this document

Section 1 to 4 define the shared vocabulary: how a call ends, which tools the assistant can use, what it is allowed to say, and the timing numbers. Section 5 walks through the ten workflows, each with a diagram, the exact steps, the failure branches and the acceptance criteria it supports. Section 6 maps workflows to requirements. Section 7 lists every assumption in this document that still needs checking.

A recurring idea: **the assistant talks, the backend decides.** In every diagram below, the decision boxes that matter (valid token, confirmed booking, transfer allowed, lead qualified) are backend logic.

---

## 1. Call lifecycle and outcome model

### 1.1 Call lifecycle **[PROPOSED]**

A call record moves only forward: `in_progress` → `ended` → `closed`.

- `in_progress`: created by the first event we see for this call ID (status update or tool call). Every handler does "get or create" because event order is not guaranteed **[UNVERIFIED]**.
- `ended`: set when `end-of-call-report` arrives (or the call is found stale, see §5.10).
- `closed`: the outcome and summary are computed and all follow-up work is in the outbox.

### 1.2 Primary outcome plus flags **[PROPOSED]**

Each call gets exactly **one primary outcome**. Details live in flags, so nothing is lost when several things happened.

| Primary outcome | Meaning |
|---|---|
| `booked` | A consultation is confirmed and verified |
| `booking_unconfirmed` | A booking attempt ended in an unknown state at call end (reconciliation continues) |
| `escalation_failed_callback` | A transfer was attempted and failed, and a callback was recorded |
| `escalated_unconfirmed` | A transfer was attempted; no failure signal; success is **not confirmable** from Vapi events (see §5.8) |
| `callback_requested` | A callback was recorded (caller request, closed hours, booking problem, unanswerable question) |
| `lead_qualified` | Lead details complete, no booking |
| `lead_incomplete` | Lead details incomplete |
| `faq_answered` | Only approved FAQ answers were given |
| `abandoned` | The caller hung up before any of the above |
| `error` | An internal failure prevented a meaningful outcome |

**Precedence when several apply:** `booked` > `booking_unconfirmed` > `escalation_failed_callback` > `escalated_unconfirmed` > `callback_requested` > `lead_qualified` > `lead_incomplete` > `faq_answered` > `abandoned`. `error` overrides only when nothing else was achieved.

**Flags stored with the call:** `booking_state`, `escalation_state`, `callback_created`, `crm_sync_state`, `lead_status`, `intent`.

### 1.3 Call summary **[PROPOSED, decision D-09]**

The summary is built **by backend code from structured data**, not from a transcript, and not by asking a model to summarise the conversation. It is a fixed template filled with: intent, primary outcome, flags, the lead's name and company (if given), the booked time (if any), the escalation state and reason, whether a callback exists, and the CRM sync state. A short model-written note field is optional and may be absent (for example if the caller hangs up abruptly). The same summary text is what goes into the HubSpot note.

---

## 2. The tools the assistant can call

These are our function tools. Vapi's mechanism is **[VERIFIED]** (see `system_architecture.md` §3.2). The specific tools are **[PROPOSED]**.

| Tool | Purpose | Arguments (from the model, untrusted) | Result `status` values |
|---|---|---|---|
| `identify_caller` | Read-only CRM lookup using the caller's number | None. The number comes from call metadata (`customer` is documented as common metadata **[VERIFIED]**; exact field name **[UNVERIFIED]**) | `ok` with `existing_client_match` true or false; `lookup_unavailable` (treated as "unknown") |
| `record_intent` | Store the classified intent | `intent`: one of `new_prospect`, `existing_client`, `faq`, `callback_request`, `other` | `ok` |
| `get_faq_answer` | Return an approved answer | `topic_id`: one value from a closed list, or `none` | `found` with approved text; `not_found` |
| `save_lead_details` | Store and validate what the caller said | Any of: `name`, `email`, `company`, `need_summary`, `timeframe`, `callback_phone` | `ok` with `lead_status` (`qualified` or `incomplete`), `missing_fields`, and per-field validation errors |
| `check_availability` | Offer consultation times | Optional preferred date or window | `offers_available` (up to 3 offers with tokens and spoken times), `no_availability`, `needs_details`, `scheduling_unavailable` |
| `book_appointment` | Book a previously offered time | `slot_token` only. **Name and email come from the stored lead details, never from tool arguments** | `booked_verified`, `slot_unavailable`, `invalid_or_expired_token`, `needs_details`, `already_booked`, `outcome_unknown`, `scheduling_unavailable` |
| `request_callback` | Record a callback | `reason`, optional `preferred_time` (short text), optional phone | `callback_recorded`, `invalid_phone` |
| `check_escalation_availability` | Only if D-08 option B is used | None | `available`, `closed` |
| Vapi's built-in transfer tool | Starts the transfer **[VERIFIED]** | Configured on the Vapi side | Not our tool. Outcome is interpreted from events (§5.8) |

Rules for every tool: arguments are validated with Pydantic; the call ID comes from the request metadata, never from an argument; each tool is idempotent by `toolCall.id`; results are short JSON in the `result` string.

Why `identify_caller` is a tool and not Vapi's `assistant-request`: that message has a fixed 7.5-second deadline and is only used when the phone number has no assistant bound **[VERIFIED]**. A tool avoids that constraint.

---

## 3. What the assistant may say (honest messaging rules)

These rules are what the assistant prompt (written in Week 2) must encode. They map each backend `status` to permitted statements. The hard rule is in the left column.

| Situation | The assistant **must not** say | The assistant **may** say |
|---|---|---|
| Any booking state other than `booked_verified` | "Your appointment is booked / confirmed / scheduled" | `outcome_unknown`: "I wasn't able to confirm the booking, so I've recorded your details and a team member will follow up." |
| `booked_verified` | — | "Your consultation is booked for {time}." Calendly runs its normal notifications for bookings made via the API **[VERIFIED]**, so "you should receive a confirmation by email" is reasonable, but exact content is **[UNVERIFIED]** |
| Escalation requested or attempted | "A team member has your call" / "You're now connected to…" | "I'll try to connect you with a team member. One moment." The AI cannot speak after a successful transfer |
| Transfer refused or failed | "Someone will call you right now" | "I couldn't reach anyone right now. I can record a callback request." |
| `callback_recorded` | "The team has been notified" / "They will call within {time}" | "I've recorded your request and your number {number}." No time promise unless the business approves wording (Q-13) |
| HubSpot / CRM | "I've saved you in our system" | Say nothing about the CRM |
| FAQ `not_found` | Any made-up answer | "I don't have approved information on that. I can take a message or book a consultation." |
| `existing_client_match` | "I see you're an existing client, Mr. X" (a phone-number match is not authentication) | Use the match only for routing and context. Never read out CRM data |
| Tool failure of any kind | "Something went wrong with the calendar" in technical detail | A short apology and the next step (callback) |

---

## 4. Shared timing and retry values **[PROPOSED, to be tuned after measurement]**

| Item | Value | Note |
|---|---|---|
| Database query | 2 s | |
| HubSpot caller lookup during a live call | 1.5 s | On timeout: treat as "unknown caller" |
| Calendly availability | 4 s | |
| Calendly booking POST | 8 s | |
| Calendly verification GET | 3 s | |
| Calendly reconciliation list | 3 s | |
| Worst-case live booking time | about 22 s (one repeat attempt) | Vapi's tool timeout default is **[UNVERIFIED]** (Q-03). Vapi's docs mention "Dynamic tool messages" for speaking during a tool call; whether it applies here is **[UNVERIFIED]** |
| Slot token lifetime | 10 minutes | |
| Offers per request | up to 3 | Spread across different days where possible |
| Availability window | 7 days, widened once to 14 | Calendly allows up to 31 days **[VERIFIED]** |
| Re-ask limit per lead field | 2 attempts | Then store as `lead_incomplete` |
| Outbox retry schedule | +30 s, +2 min, +10 min, +30 min, +1 h, +2 h, each with about 20% jitter | Then `needs_attention` |
| Booking reconciliation schedule (after the call) | +30 s, +2 min, +5 min, +15 min, +1 h | Then `needs_attention` |
| Outbox lease (a claimed row not finished) | 5 minutes | Then it returns to `pending` |
| Business hours | Mon to Fri, 09:00 to 17:00, America/Chicago | From `phase_1_requirements.md` §5.1 (itself **PROPOSED**) |

---

## 5. Workflows

### 5.1 Workflow 1 — Incoming call

**Goal:** answer every call, create an isolated record, and never depend on the backend for the first words the caller hears.

```mermaid
flowchart TD
    dial(["Caller dials the business number"])
    route["Phone number routes the call to Vapi<br/>the saved assistant answers"]
    greet["Assistant plays its fixed first message<br/>includes AI disclosure<br/>no backend needed"]
    stat["Vapi sends status-update<br/>target: backend authenticates and dedupes<br/>creates the call record and stores caller phone"]
    next(["Continue to greeting and intent workflow"])

    dial --> route
    route --> greet
    route --> stat
    greet --> next
    stat --> next
```

**Steps**
1. The caller dials the number. A free Vapi number is inbound-only **[VERIFIED]**; the number is bound to a **saved** assistant that has the backend's server URL and credential (`system_architecture.md` §6.1).
2. The assistant plays a fixed first message. Proposed wording: *"Thank you for calling Anderson Growth Partners. I'm an AI assistant. I can answer common questions, help book an introductory consultation, or take a message. How can I help you today?"* The text is part of the assistant configuration, so it plays even if our backend is down.
3. Vapi sends a `status-update` **[VERIFIED: sent by default]**. In the target design the backend verifies the credential (Bearer in Stage 1, HMAC later), dedupes, creates the call record (state `in_progress`) and stores the caller's number in E.164 form, if present. Only the Stage 1 Bearer check is implemented (tested with synthetic credentials, never against a live Vapi delivery); the remaining steps are not, and the skeleton otherwise only validates and acknowledges the event.

**Data written:** `calls` row (`call_id`, `started_at`, `caller_phone`).

**Failure branches**
- *Backend unreachable at call start:* the greeting still plays. Later tool calls will fail and follow §5.10.
- *All concurrent lines in use:* what callers hear is **[UNVERIFIED]** (Vapi has a "Call queue management" page that was not read). This must be observed before the five-call demo (Q-09).
- *Caller number withheld:* stored as missing; later callback uses a number the caller states.

**Supports:** AC-01, AC-22. **Tests:** call record created exactly once even if the status event is delivered twice; two concurrent calls create two independent records.

---

### 5.2 Workflow 2 — Greeting and intent identification

**Goal:** route the caller to the right flow with the fewest steps.

```mermaid
flowchart TD
    ident["Assistant calls identify_caller<br/>read-only, 1.5 second timeout"]
    listen["Assistant listens and classifies intent<br/>then calls record_intent"]
    intent{"Intent"}
    faq(["FAQ workflow"])
    lead(["Lead qualification workflow"])
    urgent{"Existing client with an urgent<br/>issue, or caller asks for a human?"}
    esc(["Human escalation workflow"])
    cbk(["Callback workflow"])
    clar{"Already asked a clarifying<br/>question twice?"}
    ask["Ask one clarifying question"]

    ident --> listen
    listen --> intent
    intent -->|"question"| faq
    intent -->|"new prospect"| lead
    intent -->|"existing client"| urgent
    intent -->|"wants a callback"| cbk
    intent -->|"unclear or other"| clar
    urgent -->|"yes"| esc
    urgent -->|"no"| cbk
    clar -->|"no"| ask
    ask --> listen
    clar -->|"yes"| cbk
```

**Steps**
1. Early in the call the assistant calls `identify_caller`. The backend searches HubSpot by phone number with a 1.5-second limit and returns only a boolean: `existing_client_match`. HubSpot phone-search behaviour is **[UNVERIFIED]** (Q-07). The match is **advisory**: caller ID can be spoofed (`system_architecture.md` §8, threat 4), so the assistant may not read out CRM data.
2. The assistant classifies the intent and calls `record_intent` with one of the closed values.
3. Routing (rules from `phase_1_requirements.md` §5.2):
   - existing client **and** time-sensitive or blocking issue, or the caller asks for a human → **escalation** (§5.8);
   - existing client, not urgent → **callback** (§5.9);
   - prospect → **lead qualification** (§5.4);
   - general question → **FAQ** (§5.3);
   - unclear → one clarifying question at most twice, then callback.

**Failure branches:** HubSpot lookup fails or times out → `lookup_unavailable`, treated as an unknown caller, the call continues. No customer-visible error.

**Supports:** AC-02, AC-01. **Tests:** unknown caller (no CRM match) follows the prospect path with no existing-client behaviour; a CRM timeout never delays the conversation beyond the limit.

---

### 5.3 Workflow 3 — FAQ handling

**Goal:** answer only from an approved set (FR-03). Never invent.

```mermaid
flowchart TD
    q(["Caller asks a question"])
    map["Assistant picks a topic id from the closed list<br/>or none"]
    isnone{"Topic is none?"}
    tool["Tool: get_faq_answer with the topic id"]
    found{"Backend has an approved answer?"}
    say["Assistant gives the approved answer<br/>and adds no new facts"]
    nf["Assistant says it has no approved information<br/>offers a callback or a consultation"]
    done(["Return to the matching workflow or end the call"])

    q --> map
    map --> isnone
    isnone -->|"no"| tool
    isnone -->|"yes"| nf
    tool --> found
    found -->|"yes"| say
    found -->|"no"| nf
    say --> done
    nf --> done
```

**Design notes**
- The topic list is a **closed enum in the tool schema**, so the model can only choose a known topic or `none`. The approved text is stored in the backend (a file or table), not in the prompt. Decision D-10.
- A topic never answers a question about price, legal terms or commitments unless the business supplies approved text. The FAQ content itself is an open input (Q-13); until then a placeholder set is used for development only.
- The answer is returned as text the assistant reads aloud. The prompt tells it not to add facts. Prompt rules are not security (§3 of the architecture), which is why the *content* comes from the backend.

**Failure branches:** `not_found` → the assistant offers a callback or a consultation. Backend failure → short apology and callback offer.

**Supports:** AC-15. **Tests:** an approved topic returns exactly the approved text; `none` and unknown topics never produce an answer; no FAQ path creates a booking or CRM record on its own.

---

### 5.4 Workflow 4 — Lead qualification

**Goal:** collect what is needed and let the **backend** decide whether the lead is qualified (FR-04, rule in `phase_1_requirements.md` §5.4).

```mermaid
flowchart TD
    start(["Caller is a prospect"])
    askf["Assistant asks for the next missing item<br/>name, email, company, need, timeframe"]
    save["Tool: save_lead_details with what the caller said"]
    val{"Backend validation<br/>email and phone format"}
    fix["Result names the invalid field<br/>assistant repeats it back and re-asks"]
    miss{"Required fields still missing?"}
    qual["Backend marks the lead qualified"]
    inc["Backend marks lead_incomplete<br/>stores only what was given"]
    nxt(["Offer a consultation: availability workflow"])
    cbk(["Offer a callback: callback workflow"])

    start --> askf
    askf --> save
    save --> val
    val -->|"invalid, under 2 attempts"| fix
    fix --> askf
    val -->|"invalid or declined after 2 attempts"| inc
    val -->|"valid"| miss
    miss -->|"yes"| askf
    miss -->|"no"| qual
    qual --> nxt
    inc --> cbk
```

**Steps**
1. The backend, not the prompt, tracks what is missing. Every `save_lead_details` result includes `missing_fields`, so the assistant only asks for what the backend says is missing.
2. **Required for "qualified":** a stated business-consulting or digital-transformation need, plus name, email and company. Timeframe is collected but not required.
3. **Email is high-risk over voice.** Speech recognition frequently mishears email addresses. The assistant must read the email back letter by letter and get explicit confirmation. Vapi has an "Email address reading" page in its docs that was not read, so any built-in help is **[UNVERIFIED]**.
4. **Phone:** the caller's number from call metadata is offered as the default and confirmed aloud. Numbers are normalised to E.164 on the backend.
5. Each field is re-asked at most twice. After that, or if the caller declines, the lead is stored as `lead_incomplete` with only the data actually given (AC-03). A booking is not offered without a valid email, because the booking needs an invitee email.
6. Only data the caller actually provided is stored (minimisation, NFR-12).

**Failure branches:** backend unavailable → the assistant offers a callback and explains that it cannot save details right now (§5.10).

**Supports:** AC-03. **Tests:** incomplete leads never reach availability or booking; invalid email is rejected and re-asked; the qualification function has exhaustive unit tests (it is pure logic).

---

### 5.5 Workflow 5 — Calendly availability checking

**Goal:** offer only real, current times, bound to this call.

```mermaid
flowchart TD
    start(["Lead is qualified, or has a valid name and email"])
    gate{"Name and email stored and valid?"}
    needs["Result: needs_details<br/>return to lead qualification"]
    q1["Backend asks Calendly for available times<br/>from now, next 7 days"]
    answered{"Calendly answered within the timeout?"}
    unavail["Result: scheduling_unavailable"]
    anyt{"Any times returned?"}
    widen{"Already widened to 14 days?"}
    wide["Query again for 14 days"]
    noav["Result: no_availability"]
    pick["Pick up to 3 times spread across days<br/>convert to the business time zone"]
    tok["Store one slot token per time for this call<br/>expires in 10 minutes"]
    offer["Result: offers with tokens and spoken times"]
    cbk(["Offer a callback: callback workflow"])
    speak(["Assistant reads the options aloud"])

    start --> gate
    gate -->|"no"| needs
    gate -->|"yes"| q1
    q1 --> answered
    answered -->|"no"| unavail
    unavail --> cbk
    answered -->|"yes"| anyt
    anyt -->|"yes"| pick
    pick --> tok
    tok --> offer
    offer --> speak
    anyt -->|"no"| widen
    widen -->|"no"| wide
    wide --> answered
    widen -->|"yes"| noav
    noav --> cbk
```

**Steps (provider facts [VERIFIED] unless stated)**
1. Request: `GET /event_type_available_times` with `event_type` (the configured event type URI), `start_time` **not in the past**, `end_time` in the future and at most 31 days after the start. We use 7 days, widened once to 14.
2. Calendly returns available start times in UTC. The backend converts them to the **business time zone (America/Chicago)** for speaking and states the zone aloud. Whether to use the caller's zone instead is open (Q-14).
3. The backend stores up to 3 offers in `offered_slots`, each with a **random single-use token** bound to the call ID, with a 10-minute expiry. The tool returns tokens and spoken times only.
4. If the caller asks for a time that was not offered, the backend re-queries around that time. It never fabricates a slot. The caller can only book a token the backend issued.

**Failure branches**
- Timeout, 5xx or 429: `scheduling_unavailable` → callback offer. No guessing.
- HTTP 401/403 (bad token, or a plan without API access): `provider_auth` → same caller message, plus an immediate team alert, because this is a configuration fault, not a transient one.
- No times in 14 days: `no_availability` → callback offer.

**Supports:** AC-06, AC-07. **Tests:** offers come from the mocked Calendly response; a token from call A is rejected on call B; an expired token is rejected; a time outside the offers cannot be booked.

---

### 5.6 Workflow 6 — Appointment booking and verification

**Goal:** never tell the caller "booked" unless the backend has verified it (NFR-05 to NFR-07).

```mermaid
flowchart TD
    sel(["Caller chooses one of the offered times"])
    conf["Assistant repeats the exact date, time and zone<br/>and asks the caller to confirm"]
    isyes{"Caller confirms?"}
    back(["Return to availability workflow"])
    book["Tool: book_appointment with the slot token"]
    chk{"Token valid for this call, unused, not expired,<br/>and lead details present?"}
    bad["Result: invalid_or_expired_token<br/>or needs_details"]
    lock["Lock the call row<br/>write the booking as executing"]
    post["POST to Calendly invitees"]
    resp{"Response"}
    ver["GET the scheduled event<br/>check it is active and the start time matches"]
    match{"Matches what we requested?"}
    ok["Set booking confirmed<br/>write outbox rows in the same transaction"]
    sayok["Result: booked_verified"]
    taken["Result: slot_unavailable"]
    fail["Set booking failed<br/>Result: scheduling_unavailable"]
    unk["Set booking unknown"]
    rec["Reconcile: list events by invitee email<br/>and a narrow start window"]
    found{"Matching active event found?"}
    retry{"First attempt, connection-level failure,<br/>and the call is still live?"}
    once["One repeat POST allowed"]
    stop["Result: outcome_unknown<br/>worker keeps reconciling after the call"]

    sel --> conf
    conf --> isyes
    isyes -->|"no"| back
    isyes -->|"yes"| book
    book --> chk
    chk -->|"no"| bad
    chk -->|"yes"| lock
    lock --> post
    post --> resp
    resp -->|"201 created"| ver
    ver --> match
    match -->|"yes"| ok
    match -->|"no"| unk
    ok --> sayok
    resp -->|"slot taken"| taken
    resp -->|"other client error"| fail
    resp -->|"timeout, 5xx or network error"| unk
    unk --> rec
    rec --> found
    found -->|"yes"| ok
    found -->|"no"| retry
    retry -->|"yes"| once
    once --> post
    retry -->|"no"| stop
```

**Booking state machine**

```mermaid
stateDiagram-v2
    [*] --> requested
    requested --> executing: intent written before calling Calendly
    executing --> confirmed: 201 and event verified
    executing --> failed: definite rejection
    executing --> unknown: timeout, 5xx, crash, or mismatch
    unknown --> confirmed: reconciliation finds the event
    unknown --> unknown: still ambiguous, check again later
    unknown --> failed: bounded checks prove absence
    confirmed --> [*]
    failed --> [*]
```

**Steps in the order required by NFR-06**
1. *Collect required details*: done in §5.4.
2. *Check availability*, 3. *present options*: §5.5.
4. *Confirm the caller's selected time*: the assistant repeats the exact date, time and zone and waits for an explicit yes.
5. *Execute the booking*: `book_appointment` takes only the slot token. The backend reads name and email from the stored lead (so a manipulated argument cannot change who is booked). It locks the call row, writes the booking as `executing` with a unique booking key **before** calling Calendly, then sends `POST /invitees` with `event_type`, `start_time` (UTC) and the invitee **[VERIFIED endpoint; required invitee fields [UNVERIFIED]]**.
6. *Verify the result*: on `201`, the backend calls `GET` for the scheduled event and checks it is active and has the requested start time. Only then is the booking `confirmed` **[PROPOSED: the extra GET is a deliberate choice; relax it only after measuring latency]**. The list-events response documents `status` and `start_time` fields **[VERIFIED]**; the single-event endpoint is listed in Calendly's API reference but its page was not read **[PARTIAL]**, so field names must be confirmed in a sandbox.
7. *Communicate*: the assistant may say "booked" only for `booked_verified` (§3).

**The uncertain-outcome rule (decision D-04, needs approval)**
- Calendly's documented request has no idempotency key **[VERIFIED: not in the schema page]**, so we cannot ask Calendly to deduplicate.
- After a timeout or other ambiguous failure: reconcile first, using `GET /scheduled_events` with `invitee_email`, `status=active`, and `min_start_time`/`max_start_time` around the requested time **[VERIFIED filters]**, then confirm the event type matches. Whether a just-created event is immediately visible is **[UNVERIFIED]**.
- If found: `confirmed`. If not found: **one** repeat POST is allowed, **only** while the call is live, **only** for a first-attempt connection-level failure or timeout, and **only** once per slot token. After that: `unknown` and stop.
- After the call ends, **never re-POST automatically.** The caller has not confirmed again. The worker only *reconciles* (read-only). If it finds the event: `confirmed`, and the team is informed. If bounded checks find nothing: `failed`, and a callback ensures a human follows up.
- If the process crashes while a booking is `executing`, startup treats it as `unknown` and reconciles.

**Other cases**
- *Duplicate tool call (same token or tool call ID):* returns the stored result; nothing is booked twice.
- *One booking per call in Phase 1:* a second booking request returns `already_booked` and offers a callback. **[PROPOSED]**
- *How Calendly signals "slot already taken" is [UNVERIFIED]* (Q-06). Until the real error shape is seen in a sandbox, any 4xx other than clearly identified ones is treated as `failed` and logged, never as success.

**Supports:** AC-08, AC-09, AC-10. **Tests:** success path with mocks; injected timeout → single appointment; injected 5xx; injected 403; token reuse; crash during `executing` (restart then reconcile); five concurrent bookings on five calls with no cross-contamination.

---

### 5.7 Workflow 7 — HubSpot contact creation or updating

**Goal:** keep the CRM accurate without ever blocking or endangering a call (FR-07, NFR-08).

```mermaid
flowchart TD
    trig(["Booking confirmed or lead qualified<br/>outbox row hubspot_sync written in the same transaction"])
    claim["Worker claims the row"]
    elig{"Email captured, or contact already matched?"}
    skip["Mark succeeded as skipped<br/>lead stays in our database only"]
    find["Find the contact by email"]
    exists{"Contact exists?"}
    upd["Update: fill blank fields only<br/>never overwrite, never change lifecycle stage"]
    cre["Create the contact with mapped fields"]
    dup{"Create reports a duplicate?"}
    reread["Re-read by email, then update"]
    memo["Queue hubspot_note with the call summary"]
    done(["Mark succeeded"])
    err{"Error class"}
    retry["Schedule a retry with backoff"]
    attn["Mark needs_attention<br/>notify the team"]

    trig --> claim
    claim --> elig
    elig -->|"no"| skip
    elig -->|"yes"| find
    find --> exists
    exists -->|"yes"| upd
    upd --> memo
    memo --> done
    exists -->|"no"| cre
    cre --> dup
    dup -->|"yes"| reread
    reread --> upd
    dup -->|"no"| memo
    find -.->|"failure"| err
    cre -.->|"failure"| err
    upd -.->|"failure"| err
    err -->|"retryable"| retry
    err -->|"permanent or exhausted"| attn
```

**Steps and rules**
1. **Live-call part (read-only):** the early `identify_caller` lookup (§5.2). Nothing else about HubSpot happens during the call.
2. **After the call (outbox):** `hubspot_sync` runs in the worker. Email is the unique key: HubSpot documents email as the primary unique identifier to avoid duplicates **[VERIFIED]**, and read/update by email with `idProperty=email` is documented **[VERIFIED]**. Because the key is natural, "find, then create or update" is safe to repeat.
3. **Sync policy (decision D-13, needs approval):**
   - sync only when an email was captured or an existing contact was matched. Creating a contact from a phone number alone invites duplicates, and HubSpot requires at least one of email, first name or last name for creation **[VERIFIED]**;
   - on existing contacts, **fill blank fields only**, never overwrite;
   - **never change lifecycle stage** in Phase 1 (we must not demote an existing customer).
4. **Upsert alternative:** HubSpot offers `batch/upsert` with `idProperty=email` **[VERIFIED]**. Its docs say partial upserts are not supported with email as `idProperty`; what that means for us is unclear, so the default design uses find-then-create/update and upsert is considered only after a sandbox test (Q-07).
5. **Duplicate on create:** a third-party article reports `409` for an existing email **[UNVERIFIED]**. The design handles it anyway: re-read by email, then update.
6. **Call summary:** `hubspot_note` stores the structured summary from §1.3. The HubSpot API for notes or engagements was **not researched** and is **[UNVERIFIED]**.
7. The caller is never told that the CRM was updated (§3).

**Failure branches:** retryable (timeouts, 5xx, 429) → backoff; permanent (4xx such as invalid property, auth) or retries exhausted → `needs_attention` and a team alert. The booking is never touched by any of this.

**Supports:** AC-04, AC-05, AC-11. **Tests:** existing contact is updated and no duplicate is created; new contact created with mapped fields; HubSpot down after a confirmed booking leaves exactly one booking and a retrying outbox row; retries survive a worker restart.

---

### 5.8 Workflow 8 — Human escalation

**Goal:** try to reach a human for urgent existing-client issues, handle every outcome, and never claim a human has the call unless that is true (FR-08, FR-09, NFR-09).

```mermaid
flowchart TD
    trig(["Existing client with an urgent issue<br/>or the caller asks for a human"])
    say1["Assistant says it will try to connect the caller<br/>and makes no promise"]
    gate{"Backend gate: inside business hours<br/>and a destination configured?"}
    refused["Transfer refused with a message<br/>office closed or no destination"]
    attempt["Vapi starts the assistant-based warm transfer<br/>status-update forwarding is received<br/>backend records the attempt"]
    hold["Caller is on hold<br/>the operator hears the transfer assistant"]
    result{"Operator result"}
    joined["Operator accepts<br/>caller is connected<br/>the AI leaves the call"]
    failed["Busy, no answer, declined, voicemail or menu,<br/>maximum duration, or silence timeout"]
    back["Caller returns to the original assistant"]
    cbk(["Callback workflow"])
    eoc["End-of-call report: map the end reason"]
    unc["Record escalation as unconfirmed<br/>team verifies in Vapi logs"]
    fl["Record escalation as failed with the reason"]

    trig --> say1
    say1 --> gate
    gate -->|"no"| refused
    refused --> cbk
    gate -->|"yes"| attempt
    attempt --> hold
    hold --> result
    result -->|"accepted"| joined
    joined --> eoc
    result -->|"not accepted"| failed
    failed --> back
    back --> cbk
    back --> eoc
    eoc -->|"forwarded, no failure signal"| unc
    eoc -->|"failure reason present"| fl
```

**What Vapi documents about transfers (all [VERIFIED])**
- *Assistant-based warm transfer* puts the caller on hold while a transfer assistant calls the destination, speaks with the operator, and then either completes the transfer (`transferSuccessful`) or cancels it (`transferCancel`). It is labelled **experimental**. It works on a Twilio number, a Vapi number, or a bring-your-own SIP trunk.
- Busy or unanswered destinations roll back to the configured fallback. A transfer that does not finish in the maximum duration (default 120 seconds) rolls back. The transfer assistant can cancel when an operator declines, or when it reaches voicemail or an automated system, **but nothing detects voicemail automatically**: the transfer assistant's prompt must say so.
- On failure the caller returns to the original assistant, which says the fallback message. If `fallbackPlan.endCallEnabled` is not set, the caller stays on the call.
- If the call then ends, `endedReason` gives the cause: `call.forwarding.operator-busy` (busy, no answer, or failed to reach), `call.in-progress.error-warm-transfer-assistant-cancelled`, `call.in-progress.error-warm-transfer-max-duration`, `call.in-progress.error-warm-transfer-silence-timeout`.
- A `status-update` with status `forwarding` is sent when the transfer **starts**, **not** when it succeeds. Phone and SIP transfers do **not** send `transfer-update`. An `assistant-forwarded-call` end reason alone does **not** confirm that the destination answered.

**Consequences for our design (see discrepancy R-2)**
- The backend can reliably record **that a transfer was attempted** and, for the listed failure reasons, **that it failed and why**.
- It **cannot reliably confirm success** from Vapi events alone. The best signal for success is the operator's acceptance inside the transfer assistant, and whether that acceptance is visible to our server is **[UNVERIFIED]** (Q-01). So the success state is `unconfirmed` (likely transferred), and the team can check in Vapi's logs.
- The caller-facing promise is limited to "I'll try to connect you" (§3). After a successful transfer the AI is not on the call and cannot say anything further.

**Backend gate (decision D-08, needs approval)**
- *Option A (preferred if compatible):* leave the transfer destination unset in the tool, so Vapi sends a `transfer-destination-request`; the backend returns the configured number inside business hours, or returns an error such as "office closed, offer to take a message". Vapi documents this refusal path: the caller is not transferred and the assistant receives the error **[VERIFIED]**. Whether this works together with warm-transfer mode is **[UNVERIFIED]** (Q-01).
- *Option B (fallback):* the assistant must call `check_escalation_availability` before transferring. This relies on the prompt for enforcement, which is weaker.

**Failure branches:** see the next workflow for what happens after any non-success.

**Supports:** AC-12, AC-13 (as revised per R-2). **Tests:** outside business hours the transfer is refused and a callback follows; each documented failure `endedReason` maps to a recorded failed state with its reason; a forwarded call with no failure reason is recorded `unconfirmed`, never `transferred`; duplicate `forwarding` events record one attempt.

---

### 5.9 Workflow 9 — Failed escalation and callback request

**Goal:** a callback request is never lost, and the caller is never given promises we cannot keep (FR-10, NFR-10).

```mermaid
flowchart TD
    src(["Reason for a callback:<br/>closed hours, failed transfer, caller request,<br/>booking problem, or unanswerable question"])
    ask["Assistant confirms the callback number<br/>caller ID or a number the caller gives"]
    tool["Tool: request_callback with reason and preferred time"]
    val{"Valid phone number?"}
    reask["Re-ask once"]
    nophone["Record with a phone_missing flag"]
    txn["One transaction: callbacks row and outbox row notify_callback"]
    ret["Result: callback_recorded"]
    say["Assistant says the request is recorded<br/>never says the team was notified"]
    worker["Worker sends the notification"]
    sent{"Delivered?"}
    mark["Mark notified"]
    retry["Retry with backoff"]
    attn["After retries are exhausted: needs_attention"]
    safety["Safety net at end of call:<br/>transfer failed and no callback exists yet<br/>create one from stored data"]

    src --> ask
    ask --> tool
    tool --> val
    val -->|"yes"| txn
    val -->|"no"| reask
    reask --> val
    reask -.->|"still invalid"| nophone
    nophone --> txn
    txn --> ret
    ret --> say
    txn --> worker
    worker --> sent
    sent -->|"yes"| mark
    sent -->|"no"| retry
    retry --> worker
    retry -.->|"exhausted"| attn
    safety --> txn
```

**Steps**
1. The assistant confirms the number. The default is the caller's number from call metadata. If caller ID is withheld, the caller states one.
2. `request_callback` validates the phone number (E.164), stores `reason`, `preferred_time` (short free text, length-limited) and the call ID.
3. In **one database transaction**, the backend writes the `callbacks` row and a `notify_callback` outbox row. The tool returns `callback_recorded`. The commitment is durable before the assistant says anything.
4. The assistant says only what is true: the request is **recorded**. It must not say the team "has been notified" (notification happens later, asynchronously) and must not promise a time (§3).
5. The worker sends the notification through the approved channel (mechanism undecided, Q-10) with minimal content: name if known, callback number, reason, call ID.
6. **Safety net at end of call:** if an escalation was attempted, it failed, and no callback exists (for example the caller hung up on the fallback message), the end-of-call handler creates a callback from stored data and queues the notification. This implements NFR-10: a failed escalation always produces a callback record and a team notification. For `escalated_unconfirmed` (likely success) no callback is forced, to avoid false alarms; the team notification states that success could not be confirmed and where to check.
7. If no phone number exists at all, the callback is recorded with `phone_missing`, and the notification says so, so a human can look the call up by ID.

**Failure branches:** notification delivery failing is retried (§5.10). The caller was told only "recorded", which is true.

**Supports:** AC-13, AC-14. **Tests:** every refusal and failure reason produces a callback row and an outbox row; the hang-up-after-failed-transfer case still produces a callback; a duplicate `request_callback` tool call produces one record; notification failure retries and finally flags `needs_attention`.

---

### 5.10 Workflow 10 — Integration failure and recovery

**Goal:** failures are classified, bounded, durable and visible (NFR-17, NFR-08).

```mermaid
flowchart TD
    op["An operation fails"]
    cls["Classify the error:<br/>timeout, unavailable, rejected, auth, validation, internal"]
    live{"Is a caller waiting?"}
    msg["Return a structured status<br/>assistant uses the allowed honest wording"]
    safe{"Safe to repeat?<br/>idempotent, or reconciled first"}
    keep["Write or keep an outbox row"]
    retry["Retry later with backoff and jitter"]
    result{"Retry succeeded?"}
    left{"Attempts left?"}
    attn["needs_attention<br/>notify the team and list it in the unresolved report"]
    okend(["Succeeded"])

    op --> cls
    cls --> live
    live -->|"yes"| msg
    live -->|"no"| safe
    msg --> safe
    safe -->|"no"| attn
    safe -->|"yes"| keep
    keep --> retry
    retry --> result
    result -->|"yes"| okend
    result -->|"no"| left
    left -->|"yes"| retry
    left -->|"no"| attn
```

**Outbox lifecycle**

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> in_progress: worker claims the row
    in_progress --> succeeded: operation done
    in_progress --> retry_wait: retryable error
    retry_wait --> in_progress: backoff elapsed
    in_progress --> needs_attention: permanent error or attempts exhausted
    in_progress --> pending: lease expired after a crash
    succeeded --> [*]
    needs_attention --> [*]
```

**Outbox operation types and idempotency keys [PROPOSED]**

| Operation | Idempotency key | Retry? |
|---|---|---|
| `hubspot_sync` | `hubspot_sync:{call_id}` | Yes (find-then-create/update by email is repeat-safe) |
| `hubspot_note` | `hubspot_note:{call_id}` | Yes, once the note API is verified. A repeat could add a second note, so the key must be recorded after success |
| `notify_callback` | `notify_callback:{callback_id}` | Yes. A repeat could send a second email: acceptable and preferable to losing it |
| `notify_attention` | `notify_attention:{outbox_id}:{state}` | Yes |
| `reconcile_booking` | `reconcile_booking:{booking_id}` | Yes, **read-only**; never re-POSTs |

**Failure matrix**

| # | Failure | What the caller experiences | What the system does | Durable record | Visible to the team |
|---|---|---|---|---|---|
| 1 | Calendly availability times out or 5xx | "I can't check the calendar right now." Offered a callback | `scheduling_unavailable`; callback flow | `callbacks`, outbox | Callback notification |
| 2 | Calendly 401/403 (token or plan) | Same as above | Treated as a configuration fault, not transient | Outbox `notify_attention` | **Immediate alert** |
| 3 | Calendly booking rejected definitively | "I couldn't complete the booking." Callback offered | Booking `failed`; log with call ID | `bookings`, `callbacks` | Alert and callback notification |
| 4 | Calendly booking outcome uncertain | "I wasn't able to confirm; the team will follow up." | `unknown`; live reconcile; at most one repeat; else worker reconciles read-only | `bookings`, `reconcile_booking` | Notification if unresolved or when found |
| 5 | HubSpot lookup fails during the call | Nothing visible | Treat as unknown caller | Log only | None needed |
| 6 | HubSpot sync fails after a booking | Nothing visible | Booking stays `confirmed`; outbox retries; **no second booking** | `outbox` | Alert if exhausted |
| 7 | Notification channel fails | Nothing visible | Outbox retries | `outbox` | Unresolved report; risk if this is the only alert channel (Q-10) |
| 8 | Database unavailable | "I'm having a technical problem; please call again shortly." Nothing can be recorded | Readiness check fails; tools return `system_unavailable` | None possible. **Accepted limitation** | Health monitoring only (Phase 1) |
| 9 | Backend crashes mid-booking | Call likely continues with tool failures | On restart `executing` bookings become `unknown` and are reconciled | `bookings` | If unresolved |
| 10 | Worker crashes mid-operation | Nothing visible | Lease expires, row returns to `pending` | `outbox` | None unless exhausted |
| 11 | Duplicate webhook | Nothing visible | Target: dedupe returns the stored response (not implemented; AC-18 pending) | `call_events` | None |
| 12 | Webhook authentication fails (for example a rotated credential) | Tools fail on every call | 401 on every request (Stage 1 Bearer implemented per D-06, tested with synthetic credentials only; not verified live) | Logs | **Alert on repeated 401s** |
| 13 | Vapi or its model/voice providers fail | Call fails before reaching us | Outside our control. Vapi has fallback-plan features that were not read | Vapi's own records | Out of scope |
| 14 | Concurrent-line limit reached | **[UNVERIFIED]** | **[UNVERIFIED]** | — | Observe in Q-09 |

**Unresolved-items report [PROPOSED, D-15]:** a read-only command in `scripts/` lists `needs_attention` outbox rows, `unknown` bookings and callbacks not yet notified. There is no dashboard (out of Phase 1 scope).

**Stale calls:** a call with no end-of-call report after a long period is marked `ended` by a periodic sweep so it can be closed and any pending work finished.

**Supports:** AC-10, AC-11, AC-18, AC-19, AC-20, AC-22, AC-23. **Tests:** one test per row where the failure can be injected with mocks; restart tests for rows 9 and 10; latency measurement under five concurrent calls.

---

## 6. Traceability

| Workflow | Functional requirements | Non-functional requirements | Acceptance criteria |
|---|---|---|---|
| 1 Incoming call | FR-01, FR-11, FR-13 | NFR-01 to NFR-04, NFR-14, NFR-17 | AC-01, AC-16, AC-17, AC-20, AC-22 |
| 2 Greeting and intent | FR-02 | NFR-12 | AC-01, AC-02 |
| 3 FAQ | FR-03 | — | AC-15 |
| 4 Lead qualification | FR-04 | NFR-12 | AC-03 |
| 5 Availability | FR-05 | NFR-06 | AC-06, AC-07 |
| 6 Booking | FR-05, FR-06 | NFR-05 to NFR-08 | AC-08, AC-09, AC-10 |
| 7 HubSpot | FR-07 | NFR-08 | AC-04, AC-05, AC-11 |
| 8 Escalation | FR-08, FR-09 | NFR-09 | AC-12 (revise per R-2) |
| 9 Failed escalation and callback | FR-10 | NFR-10 | AC-13, AC-14 |
| 10 Failure and recovery | FR-12 | NFR-08, NFR-17 | AC-10, AC-11, AC-18, AC-19, AC-20, AC-22, AC-23 |
| Cross-cutting | FR-13 | NFR-01 to NFR-04 | AC-16, AC-17, AC-21 |

---

## 7. Assumptions in this document that still need checking

| # | Assumption | Check | Question |
|---|---|---|---|
| 1 | Event order and repeats of Vapi messages | Observe real webhooks | Q-03, Q-04 |
| 2 | Names of `call` and `customer` fields (call ID, caller number) | Inspect a real payload | Q-08 |
| 3 | Calendly: required invitee fields, taken-slot error, immediate visibility of a new event in the list, rate limits, trial access to booking | Sandbox | Q-06 |
| 4 | HubSpot: phone search, version path, upsert semantics, notes API, rate limits | Sandbox | Q-07 |
| 5 | Warm transfer from a free Vapi number, and with a backend-supplied destination | Spike | Q-01 |
| 6 | Whether acceptance by the operator is visible to our server | Spike | Q-01 |
| 7 | What the end-of-call report contains with recording and transcripts off | Spike | Q-02 |
| 8 | What callers hear when all lines are busy; whether a transfer leg uses a line | Test | Q-09 |
| 9 | Spoken-time zone policy | Decision | Q-14 |
| 10 | Notification channel and what is acceptable to send in it | Decision | Q-10 |
| 11 | The FAQ content, escalation number and callback wording | Your input | Q-13 |
| 12 | All numeric values in §4 (timeouts, schedules, expiry) | Measure and tune | — |
