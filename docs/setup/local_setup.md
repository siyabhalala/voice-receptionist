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
- The webhook is NOT authenticated. Vapi's real auth mechanism is unverified (spike V-01). Do not expose it publicly.
- The webhook payload shape and event type names are assumptions, tested only with synthetic payloads.
- No idempotency yet: duplicate deliveries are not detected. Nothing happens on receipt today, but idempotent processing is still an outstanding requirement.
- Nothing is verified against real Vapi, Twilio, Calendly or HubSpot.
