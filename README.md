# Anderson Growth Partners – AI Voice Receptionist

An AI-powered voice receptionist designed to handle incoming business calls, assist callers, collect lead information, and schedule appointments through an automated voice-based interaction.

## Overview

The Anderson Growth Partners AI Voice Receptionist is a backend-driven voice automation system designed to provide businesses with an intelligent first point of contact.

The system aims to:

- Answer incoming phone calls using an AI voice assistant.
- Understand caller requests and respond conversationally.
- Collect and securely store potential customer information.
- Check appointment availability through Calendly.
- Schedule appointments while preventing duplicate bookings.
- Synchronize eligible customer leads with Zoho CRM.
- Handle errors and recover from interrupted operations safely.
- Provide monitoring and email notifications for important system failures.

This project is currently under development and verification.

## Key Features

### 1. AI Voice Receptionist

- Natural voice-based interaction.
- Caller intent recognition.
- Backend tool integration.
- Lead information collection.
- Appointment scheduling assistance.

### 2. Lead Management

Collects customer information such as:

- Full name
- Email address
- Company
- Business requirements
- Expected timeframe (optional)

Customer information is saved in PostgreSQL before attempting CRM synchronization.

### 3. Appointment Scheduling

Uses Calendly integration to support:

- Availability checking.
- Appointment scheduling.
- Booking identity verification.
- Duplicate booking protection.
- Safe handling of uncertain booking outcomes.
- Controlled retry authorization.

### 4. Zoho CRM Integration

The system is designed to synchronize eligible leads with Zoho CRM.

Key safeguards include:

- Contact matching before creating new contacts.
- Duplicate contact protection.
- Controlled updates to existing contact information.
- Background synchronization through an outbox mechanism.
- Recovery of leads that have not yet been queued for synchronization.

### 5. Database and Reliability

PostgreSQL provides persistent storage.

The backend uses:

- SQLAlchemy for database access.
- Alembic for database migrations.
- Transaction management.
- Database constraints and indexes.
- Idempotency safeguards.
- Recovery mechanisms for unfinished operations.

### 6. Error Handling and Monitoring

Planned reliability capabilities include:

- Centralized error classification.
- Service failure monitoring.
- Worker health monitoring.
- Incident notifications through email.
- Developer and business-owner alerts.

Monitoring and email alert implementation remains a future development phase.

## Technology Stack

| Component | Technology |
|---|---|
| Voice AI | Vapi |
| Backend | Python |
| API Framework | FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| Scheduling | Calendly API |
| CRM | Zoho CRM API |
| Testing | Pytest |
| Environment | Conda / Python virtual environment |
| Version Control | Git |

## System Architecture

```text
                 Incoming Phone Call
                         |
                         v
                  Vapi Voice Agent
                         |
                         v
                 FastAPI Backend
                         |
             +-----------+-----------+
             |                       |
             v                       v
        Lead Management         Scheduling
             |                       |
             v                       v
         PostgreSQL              Calendly API
             |
             v
        Zoho Outbox
             |
             v
       Background Worker
             |
             v
          Zoho CRM
```

## Project Structure

```text
Anderson-Voice-Receptionist/
│
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   └── routes/
│   │   ├── core/
│   │   ├── db/
│   │   │   └── models/
│   │   ├── integrations/
│   │   │   └── scheduling/
│   │   ├── services/
│   │   ├── workers/
│   │   └── main.py
│   │
│   ├── migrations/
│   │   └── versions/
│   │
│   ├── tests/
│   │
│   └── requirements.txt
│
├── docs/
│   ├── integrations/
│   └──
│
├── README.md
└── .gitignore
```

*The structure above is a simplified overview. Actual project files may include additional modules.*

## Local Development Setup

### Prerequisites

- Python
- Conda or another Python environment manager
- PostgreSQL
- Git
- Vapi account and API configuration
- Calendly API credentials
- Zoho CRM API credentials

### 1. Clone the Repository

```bash
git clone <repository-url>
cd Anderson-Voice-Receptionist
```

### 2. Activate the Environment

```bash
conda activate anderson-voice
```

### 3. Navigate to Backend

```bash
cd backend
```

### 4. Install Dependencies

```bash
pip install -r requirements.txt
```

### 5. Configure Environment Variables

Create a local `.env` file using the project's configuration requirements.

Typical configuration categories include:

```env
DATABASE_URL=
VAPI_API_KEY=
CALENDLY_ACCESS_TOKEN=
ZOHO_CLIENT_ID=
ZOHO_CLIENT_SECRET=
```

**Security:** Never commit `.env` files, API keys, OAuth tokens, or database passwords to Git.

Use the project's actual configuration names and secure credential-loading mechanism.

### 6. Start the Backend

```bash
uvicorn app.main:app --reload
```

Only start integrations and background workers after their configuration and operational safety have been verified.

## Testing

The project uses Pytest.

Run the unit test suite from the backend directory:

```bash
pytest
```

Database integration tests require a correctly configured, isolated disposable PostgreSQL test database.

Never run destructive database tests against production or a database containing valuable data.

## Reliability and Data Safety

The system follows several important design principles:

1. Save customer information before attempting external CRM synchronization.
2. Use separate transactions for customer persistence and CRM task enqueueing.
3. Use idempotency protections to reduce duplicate operations.
4. Verify booking identity before confirming an appointment.
5. Do not blindly repeat an external booking or CRM create request after an uncertain outcome.
6. Preserve unfinished synchronization work for recovery.
7. Keep sensitive credentials outside source control.

## Development Status

| Area | Status |
|---|---|
| Backend foundations | Implemented |
| Lead persistence | Implemented; database verification pending |
| Booking safety mechanisms | Implemented; integration verification pending |
| Calendly integration | Further verification pending |
| Zoho outbox and synchronization logic | Implemented; database and live verification pending |
| ORM index corrections | Implemented |
| PostgreSQL integration testing | Pending |
| Monitoring and email alerts | Planned |
| Full voice-agent acceptance testing | Pending |
| Production deployment | Not yet verified |

Implementation does not automatically mean that a feature has passed database or live-service testing.

## Future Improvements

- Complete PostgreSQL integration testing.
- Complete Calendly end-to-end verification.
- Complete Zoho CRM integration verification.
- Implement centralized monitoring and email alerts.
- Improve background worker health monitoring.
- Complete Vapi voice conversation testing.
- Perform end-to-end failure and recovery testing.
- Prepare production deployment and operational documentation.

## Project Goal

The ultimate goal is to build a reliable AI voice receptionist that can handle business calls, capture customer enquiries, schedule appointments, and maintain accurate CRM records while minimizing manual receptionist work.

---

**Project:** Anderson Growth Partners – AI Voice Receptionist

**Type:** AI Voice Automation / Backend Engineering

**Development Stage:** In Development

**Primary Focus:** Voice automation, appointment scheduling, lead management, CRM integration, and backend reliability.
