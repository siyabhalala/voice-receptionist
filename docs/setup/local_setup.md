# Local setup (Milestone 1)

Run everything from the repository root.

```powershell
conda activate anderson-voice          # Python 3.12
pip install -r backend\requirements.txt
copy backend\.env.example backend\.env # optional; defaults work without it
python -m pytest -v                    # run the tests
cd backend
python -m uvicorn app.main:app --reload
```

Then open http://127.0.0.1:8000/docs and http://127.0.0.1:8000/health.

## Endpoints (implemented)
- `GET /health` -> `{"status":"ok","service":"anderson-voice-receptionist"}`
- `POST /webhooks/vapi` -> validates a Vapi-style event; returns `received` or `ignored`.

## Known limitations
- The webhook is NOT authenticated. It is a skeleton with no authentication, replay protection or deduplication. Do not expose it publicly.
- Vapi's authentication options are documented (Bearer, OAuth 2.0, HMAC; spike V-01 findings in `docs/research/v01_webhook_authentication_findings.md`). The approved direction is Bearer first, HMAC-SHA256 later, one mode active per endpoint. Neither is implemented; Bearer needs separate approval before it is built.
- The payload structure and event type names come from Vapi's documentation, not from a real delivery. They are tested only with synthetic payloads, and field names inside `call` are unconfirmed.
- No live Vapi webhook delivery has been received, no authentication test against Vapi has passed, and no HMAC signature has been verified.
- No idempotency yet: duplicate deliveries are not detected. Nothing happens on receipt today, but idempotent processing (AC-18) is still an outstanding requirement.
- Nothing is verified against real Vapi, Twilio, Calendly or HubSpot.
