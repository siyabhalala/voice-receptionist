# Local setup

Run everything from the repository root.

```powershell
conda activate anderson-voice          # Python 3.12
pip install -r backend\requirements.txt
copy backend\.env.example backend\.env # optional for /health and /docs; the webhook needs VAPI_WEBHOOK_SECRET (see below)
python -m pytest -v                    # run the tests
cd backend
python -m uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/docs and http://127.0.0.1:8000/health.

## Endpoints (implemented)
- `GET /health` -> `{"status":"ok","service":"anderson-voice-receptionist"}`
- `POST /webhooks/vapi` -> requires `Authorization: Bearer <token>` (401 otherwise); then validates a Vapi-style event. Most events return `received` or `ignored`. A `tool-calls` event returns Vapi's `{"results": [...]}` (see `docs/integrations/vapi.md`); the only tool is `check_availability`.

## Webhook authentication (Stage 1: Bearer)
`POST /webhooks/vapi` requires `Authorization: Bearer <token>`. The expected token is the `VAPI_WEBHOOK_SECRET` environment variable (a `SecretStr` setting in `backend/app/core/config.py`). `GET /health` and the docs pages need no credentials.

For local work, generate a SYNTHETIC secret and put it in `backend/.env` (git-ignored):

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
# then add this line to backend\.env, using the printed value:
# VAPI_WEBHOOK_SECRET=<printed value>
```

- Never commit the secret, paste it into documents or chat, or reuse a real Vapi credential for local testing.
- If `VAPI_WEBHOOK_SECRET` is unset or blank, the app still starts but rejects EVERY webhook request with 401 (fail closed). The server log shows an ERROR line saying authentication is not configured; the caller sees the same generic 401 as for a wrong token.
- Only the `Authorization: Bearer` header is accepted, not query parameters, the request body or `X-Vapi-Secret`. Which header Vapi really sends for a Bearer credential is unverified (V-01 findings, C.5).
- `Settings` reads `backend/.env` through an absolute path, so it loads no matter which directory you start uvicorn from (checked on 2026-11-17; an earlier version of this note said otherwise).
- The automated tests use their own synthetic secret and ignore your `.env`.

## Calendly availability (`check_availability`)
Add three more lines to `backend\.env` (names only here; values come from YOUR test Calendly account, never paste them into chat or commit them):

```
CALENDLY_API_TOKEN=<your personal access token>
CALENDLY_EVENT_TYPE_URI=https://api.calendly.com/event_types/<your event type id>
CALENDLY_TIMEZONE=Asia/Calcutta
```

Details: `docs/integrations/calendly.md`. On Windows the time-zone data comes from the `tzdata` package in `requirements.txt`; re-run `pip install -r backend\requirements.txt` after pulling this change.

Run only the new tests (all use mocked HTTP: no Calendly request, no booking, no Vapi call, no cost):

```powershell
python -m pytest tests/test_tool_calls.py tests/test_calendly_client.py -v
python -m pytest -v          # the whole suite, including the authentication tests
```

Try it by hand once the server is running (replace the token with your own synthetic webhook secret; this WILL query your real Calendly account if the three variables above are set, which is read-only and free):

```powershell
curl.exe -X POST http://127.0.0.1:8000/webhooks/vapi -H "Authorization: Bearer <your VAPI_WEBHOOK_SECRET>" -H "Content-Type: application/json" -d "{\"message\":{\"type\":\"tool-calls\",\"toolCallList\":[{\"id\":\"test-1\",\"type\":\"function\",\"function\":{\"name\":\"check_availability\",\"arguments\":{}}}]}}"
```

## Known limitations
- `check_availability` is implemented and tested with mocked HTTP only. It has not been run against live Calendly through this code, and no live Vapi request has reached it. It offers times but books nothing; slot tokens and booking are later milestones.
- The webhook has only Stage 1 Bearer authentication. It has NO HMAC signature verification, no request-body integrity check beyond HTTPS, no replay protection and no deduplication: a captured request with a valid token is accepted again, and a stolen token can forge requests until it is rotated. Serve it only over HTTPS.
- Vapi's authentication options are documented (Bearer, OAuth 2.0, HMAC; spike V-01 findings in `docs/research/v01_webhook_authentication_findings.md`). The approved direction is Bearer first, HMAC-SHA256 later, one mode active per endpoint. Bearer (Stage 1) is implemented; HMAC is not.
- The payload structure and event type names come from Vapi's documentation, not from a real delivery. They are tested only with synthetic payloads, and field names inside `call` are unconfirmed.
- No live Vapi webhook delivery has been received, no authentication test against Vapi has passed, and no HMAC signature has been verified.
- No idempotency yet: duplicate deliveries are not detected. Nothing happens on receipt today, but idempotent processing (AC-18) is still an outstanding requirement.
- Nothing is verified against real Vapi, Twilio, Calendly or HubSpot.
