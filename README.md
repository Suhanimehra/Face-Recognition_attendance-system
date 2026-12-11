# Presence — Face Verification Attendance

Presence is a consent-based, full-stack computer vision portfolio project for managing class attendance. It uses one FastAPI service for the browser interface and REST API, with PostgreSQL for persistent records. No React, Node.js or email service is required to run it.

**Demonstration only:** self-registration does not establish institutional identity, recognition accuracy is not yet benchmarked, and photographs or screen replays may defeat verification. Use consenting adult demo participants and a manual alternative; do not use this system for consequential attendance decisions.

## Features

- Administrator and student roles, Argon2 password hashing, signed session cookies, CSRF protection, JWT access tokens and rotating refresh tokens.
- Immediate student registration; passwords of 8 to 128 characters, profile and password changes, administrator-assisted recovery and account deactivation. No email verification, approval or public forgot-password flow.
- Class and subject management, student membership, simultaneous attendance sessions, duration and late cutoffs, immutable session roster snapshots and audited attendance corrections.
- Browser camera with user-controlled capture, individual sample feedback and account-scoped face verification.
- Encrypted facial embeddings with administrator-managed resets and re-enrollment. Students can request biometric removal from the administrator.
- Attendance dashboards, subject-wise percentages, IST history, filters, CSV export and polling for eligible open sessions.

## Architecture

```text
Browser (Jinja2 / CSS / JavaScript, HTTPS camera)
                   |
           FastAPI application
          /        |          \
  Authentication  Attendance  Computer vision
          |        |          YuNet + SFace (ONNX)
          +--------+-------------+
                   |
      PostgreSQL (SQLAlchemy / Alembic)
```

`backend/main.py` composes routes and application dependencies. Shared configuration, schemas, health router, account helpers, attendance and analytics live in separate modules. `vision.py` contains the vision pipeline. `templates/` and `static/` serve the UI. `migrations/` tracks schema history; `tests/` covers application regressions. `evaluation/` contains score-based metrics and a CPU inference benchmark.

## Local setup (Windows PowerShell)

Python 3.11 is the deployment target. From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
Copy-Item .env.example .env
```

Only copy the template for a new setup; never overwrite existing keys. Edit `.env` using your real values. Generate keys for a new database:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

| Variable | Purpose |
|---|---|
| `SECRET_KEY` | At least 32 random characters for signed credentials |
| `DATABASE_URL` | PostgreSQL connection string or `sqlite:///./local.db` for development |
| `BIOMETRIC_KEY` | Persistent Fernet encryption key |
| `COOKIE_SECURE` | `0` for local HTTP; `1` for HTTPS deployment |
| `SFACE_THRESHOLD` | Provisional cosine similarity threshold, default 0.5 |
| `FACE_MODEL_DIR` | Optional model directory override |

Use a Supabase direct connection or session pooler with port 5432 and `sslmode=require`, not transaction pooling. URL-encode password special characters. The app loads the root `.env` automatically; existing process environment variables take precedence. Never commit secrets. Back up the biometric key securely: losing it requires re-enrollment.

```powershell
python scripts/fetch_models.py
python -m alembic upgrade head
python -m alembic current
python -m backend.create_admin
python app.py
```

The migration head is `0007`. Back up an existing database before upgrading; this revision adds indexes without deleting records. Create an administrator only when needed. Open http://127.0.0.1:5000. The camera works on localhost or HTTPS.

## Using Presence

Administrators create classes and subjects, assign students, then open sessions with a duration and late cutoff. Students select an eligible session, explicitly enable their camera and verify attendance. Rosters are fixed at session creation. Present and late count toward attendance; excused, pending and unknown historical rosters are excluded. Expired sessions reject new marks. Manual corrections require a reason. Historical records remain available when accounts are deactivated. The class selector displays one class at a time; deleting a class with attendance history requires the administrator password and typed DELETE confirmation and permanently removes that class's sessions, records, rosters and attendance audit entries. Student accounts and other classes are preserved. Use deactivation or retain the class if historical reporting is needed.

The student directory has one Manage button per account; its detail page contains profile edits, activation, face reset, session revocation, password reset, attendance history, clear marks and permanent deletion. Students can update their name and change their password while signed in. Enrollment number and email are read-only. For forgotten passwords, an administrator verifies the student's identity and confirms their own password before resetting the student's password. A trusted operator can recover an administrator account with `python -m backend.reset_admin_password`.

## Computer vision

The CPU inference pipeline uses YuNet detection and landmarks, validates framing and lighting (no mandatory blur rejection), aligns the face, extracts a normalized 128-dimensional SFace embedding, and compares cosine similarity with the encrypted enrollment centroid. Enrollment requires three consistent images. The browser sends only the oval face-guide region, masking pixels outside the oval before upload. The application does not persist captured images. Inference concurrency is bounded; thresholds need calibration. No reliable liveness or presentation-attack detection is implemented.

Download the two official OpenCV Zoo ONNX models with `python scripts/fetch_models.py`. They are excluded from Git. The downloader checks file sizes and ONNX parsing, but upstream URLs are not cryptographically pinned.

### Evaluation

Use appropriately licensed or consented held-out genuine/impostor scores in a private CSV with columns `score,genuine` (1 for same identity, 0 for different). Calibrate on separate samples from the final evaluation set. Run:

```powershell
python -m evaluation.metrics private_data/pairs.csv --threshold 0.5
python -m evaluation.benchmark private_data/sample1.jpg private_data/sample2.jpg --repeats 5
```

The metrics command reports FAR, FRR, approximate EER and ROC-AUC; the benchmark reports successful and rejected embedding attempts, mean and p95 successful inference times (including cold model loading on first success). Neither command establishes accuracy without real evaluation data. Keep images and scores private.

## Testing and API

```powershell
python -m pytest -v
```

Tests use isolated SQLite databases and mock inference for application workflows. GitHub Actions checks dependencies, Python and JavaScript syntax and regression tests. Actual PostgreSQL concurrency, webcam accuracy, browser rendering and deployment must be tested separately.

Swagger: `/docs`; database health: `/health`; schema, model and encryption readiness: `/ready`. REST endpoints under `/api/v1` support student registration/login, token refresh/logout, administrator sessions and records, and student enrollment/attendance. See Swagger for the actual endpoint contracts. The browser uses session cookies with CSRF checks; the REST API uses bearer tokens. Public registration creates student accounts only.

## Deploy on Render

1. Push and merge the tested branch. Back up the database.
2. Create a Docker web service from the repository, or use the included `render.yaml` Blueprint.
3. Configure `DATABASE_URL`, `SECRET_KEY`, `BIOMETRIC_KEY`, `COOKIE_SECURE=1` and `SFACE_THRESHOLD=0.5`. Retain the original biometric key for an existing database.
4. Docker provisions model files during build and grants the non-root app user read access. Startup runs `alembic upgrade head` and launches a single Uvicorn worker on Render's `PORT`.
5. Set the health check path to `/ready`. Verify `/health` and `/ready` return HTTP 200, then test the HTTPS camera and account workflows with consenting demo participants.

Create an administrator locally against the hosted database if none exists. No persistent disk is needed for attendance records; they live in PostgreSQL. Use one worker for the in-memory rate limiter. Cold starts, memory limits and CPU latency depend on hosting resources. Docker and live Render deployment require independent verification.

## Known limitations

- No independent student identity verification or liveness protection.
- Model weights not pinned by SHA-256; actual accuracy and latency results not yet measured.
- In-memory rate limits reset on restart and are not distributed.
- Signed browser cookies are not individually revocable on logout; password changes and administrator session revocation invalidate credentials via account versioning.
- Some routes remain coupled in the app factory; synchronous ORM operations in async handlers and reporting scalability need further work for institutional use.

### Live camera guidance

Enrollment and attendance use browser-side MediaPipe Face Landmarker (Tasks Vision 0.10.21) to draw facial landmarks and guide positioning. One second of stable positioning enables the Capture or Verify button. Movement or loss of the face disables it. Each sample requires an explicit click. If tracking cannot load, capture stays disabled until the camera is restarted with tracking available. The existing oval crop and server-side YuNet/SFace verification remain unchanged. The browser downloads the pinned SDK/WASM from jsDelivr and the versioned model from Google storage; live frames are processed locally and only captured samples are submitted to Presence. Internet access to these asset hosts is required for live tracking. This is guidance, not liveness or spoof protection.
