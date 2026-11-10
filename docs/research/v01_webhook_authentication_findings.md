# V-01 — Vapi Webhook Authentication: Corrected Findings

> **Status:** Draft for review. Documentation-only correction. This document describes research and implements nothing. Stage 1 Bearer authentication has since been implemented in code and tested with synthetic credentials only (see §0 and §F).
> **Nature of project:** Simulated client and portfolio exercise. Not a production deployment or an authorised live client integration.
> **Evidence basis of this document:** the repository snapshot (ZIP) and the project owner's task brief. **No network requests were made** while preparing it, so no Vapi page was re-read. Where a fact below comes from the repository's own 2026-11-05 research ledger (`docs/architecture/system_architecture.md`, Appendix A), it is attributed to that ledger, not re-confirmed here.

## 0. Current state in one paragraph

`POST /webhooks/vapi` requires **Stage 1 Bearer authentication** (`Authorization: Bearer <token>`, timing-safe comparison against `VAPI_WEBHOOK_SECRET`; if the secret is not configured every request is rejected with 401). It has **no HMAC verification, no replay protection and no deduplication**. The approved direction is **Bearer first (Stage 1), HMAC-SHA256 later, exactly one mode active per endpoint**; only Stage 1 exists. It has been tested with synthetic credentials only. No real Vapi webhook has been received.

## A. Documentation-confirmed facts

Source: the repository ledger (Appendix A of `system_architecture.md`), which records these as read on 2026-11-05. They are limited to what that ledger says; I did not re-open the pages.

| Fact | Page recorded in the ledger |
|---|---|
| Vapi supports three credential types: Bearer token, OAuth 2.0 (client credentials) and HMAC. | https://docs.vapi.ai/server-url/server-authentication |
| A Bearer secret is sent in a header such as `Authorization` or the legacy `X-Vapi-Secret`. | same |
| HMAC credentials let you configure the algorithm, signature header, an optional timestamp header and a payload format such as `{timestamp}.{body}`. | same |
| A credential is referenced by `credentialId` on assistant, phone-number and tool `server` blocks. | same |
| The credential is attached only when the server URL comes from a saved assistant, phone number, tool or organisation configuration. A URL supplied in the API request itself (transient assistant, `assistantOverrides`) is sent **without** the credential. | same |
| Server messages have the shape `{"message": {"type": ..., "call": {...}, ...}}`; only four message types expect a response (`assistant-request`, `tool-calls`, `transfer-destination-request`, `knowledge-base-request`); `status-update` is included by default. | https://docs.vapi.ai/server-url/events |
| The events page lists no unique event ID; a timestamp is documented as common metadata on most events. | same |

## B. Assumptions

- Our webhook handler will receive the shape in section A for the message types we use. (Assumption until a real delivery arrives.)
- The signature scheme Vapi would use for an HMAC credential matches our planned verifier. (Assumption; see C.)
- Treating deliveries as possibly repeated (at-least-once) is a **precaution**, not a documented fact.
- A Bearer secret will be stored only in environment configuration (NFR-13).

## C. Unverified details

Requiring a real Vapi webhook delivery or further authoritative documentation:

1. HMAC timestamp units (seconds or milliseconds).
2. Raw-body handling: exactly which bytes are signed, and whether a framework that parses JSON first changes them.
3. Secret-to-key conversion (for example whether the stored secret is used as plain text or decoded first).
4. Signature encoding (hex or base64), header name, and any prefix.
5. The exact header Vapi sends for a Bearer credential in practice.
6. Field names inside the `call` object (Q-08), event ordering, unique event IDs (Q-04), tool timeout defaults.
7. Whether Vapi retries these server messages (see E).
8. Subscription policy for `transcript` (architecture Q-16): the Milestone 1 allow-list includes it but the architecture says it is not subscribed. This is an unresolved decision for the project owner, not a V-01 authentication finding, and the code is unchanged.

## D. Security decision

**Bearer is Stage 1.** NFR-14: "Every incoming webhook is authenticated; invalid requests are rejected without state change." AC-20: "Requests with a missing or invalid secret receive 401 and cause no state change; comparison is timing-safe." Neither requires signatures, and a Bearer secret implemented correctly satisfies both. Note: an earlier architecture draft claimed a requirement mandated validating signatures "where supported". That wording does not appear in the requirements documents, and §6.3 has been corrected.

**HMAC-SHA256 with timestamp is the future target.** It adds body-integrity protection, a timestamp freshness check, and better replay resistance when combined with deduplication. It is deferred because the items in C.1 to C.4 are unverified and a guessed verifier is worse than none.

**Exactly one mode per endpoint.** Never accept Bearer or HMAC as interchangeable fallbacks.

**Residual risks (to be documented with Stage 1):**

1. Request integrity relies on HTTPS/TLS, not HMAC.
2. Bearer authentication does not independently prevent replay.
3. Replay protection stays pending until AC-18 deduplication is implemented and verified. It is **not** implemented today.
4. A stolen Bearer secret could be used to forge requests.
5. HMAC needs C.1 to C.4 verified first.

## E. Retry behaviour

**Not established for these webhooks.** The repository ledger records Vapi retry behaviour as "not found in the pages read". The project owner reports that earlier research found documentation about **campaign-event** retry behaviour plus some support-forum discussion. I have not seen that text, and:

- Campaign-specific behaviour (lead: https://docs.vapi.ai/outbound-campaigns/webhooks) is **not** generalised to `tool-calls`, `status-update` or `end-of-call-report`.
- Forum discussion is not authoritative documentation.
- This document does **not** claim that all deliveries are retried, or that failed deliveries are dropped.

Design consequence: deduplication (AC-18) is needed regardless as a precaution, and Q-03 stays open.

## F. Live verification limitations

- **No real Vapi webhook delivery has been tested.**
- **No live authentication test has passed.**
- **No HMAC signature has been independently verified.**
- Documentation review is not equivalent to live integration verification. The 18 backend tests from the previous milestone use synthetic payloads only, and none exercises authentication. The Stage 1 authentication tests added since also use synthetic credentials and a simulated client only.

## G. Sources and evidence quality

| URL | Evidence status in this repository |
|---|---|
| https://docs.vapi.ai/server-url/server-authentication | Recorded as read and "Verified" in the 2026-11-05 ledger. Not re-read here. |
| https://docs.vapi.ai/server-url/events | Recorded as read and "Verified" in the ledger. Not re-read here. |
| https://docs.vapi.ai/server-url/setting-server-urls | **Research lead only.** No ledger entry; no repository content derived from it. |
| https://docs.vapi.ai/observability/logs/webhook-logs | **Research lead only.** (The ledger cites a different page, `observability/logs/overview`, from search excerpts.) |
| https://docs.vapi.ai/outbound-campaigns/webhooks | **Research lead only.** Campaign-event scope; see E. |

I could not access any of these pages (no network by instruction), and no quotations are given because none are available to me verbatim.
