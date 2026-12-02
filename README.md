# Face Attendance — P1

A consent-based face-verification portfolio demo. FastAPI serves the existing browser interface and versioned JSON APIs. SQLAlchemy and Alembic manage the database; PostgreSQL is the deployment target. The existing LBPH engine is retained until P2. This is not suitable for consequential attendance decisions: recognition thresholds are uncalibrated, spoofing protection is absent and independent identity verification is not implemented.

## Local setup (PowerShell)

```powershell
python -m pip install -r requirements.txt -r requirements-dev.txt
$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"
$env:DATABASE_URL = 'sqlite:///./p1_local.db'
python -m alembic upgrade head
python -m backend.create_admin
python app.py
```

SQLite is supported for development only. For PostgreSQL, set `DATABASE_URL` to a PostgreSQL connection URL (e.g. `postgresql+psycopg://USER:PASSWORD@HOST:5432/postgres?sslmode=require`). Use the Supabase direct connection or session pooler, not the transaction pooler. URL-encode special characters in credentials. Run the migration and administrator creation again for the new database. Environment variables are not loaded from `.env` automatically. Do not commit credentials.

The schema is new: P0 accounts, attendance and facial models are not imported. Back up the old database; users must register and enroll again. No legacy files are required. Models are stored in the configured database, not in the source tree. Treat them as sensitive biometric data and limit database access; application-level encryption and retention controls are future work.

Open http://127.0.0.1:5000. Sign in with the administrator enrollment number and password created by the CLI, open an attendance session, then sign out. Register a student and capture three distinct images. Students mark attendance for the most recently opened active session; close old sessions in the admin page. Duplicate attendance for a student/session is prevented by a database constraint. Close the session when finished. Camera access requires localhost or HTTPS. Browser sessions use signed HttpOnly cookies, CSRF checks and a 15-minute session-cookie lifetime. Sign out after use.

## APIs

Swagger UI: `/docs`. The JSON endpoints use 15-minute JWT access tokens and opaque, single-use rotating refresh tokens (7 days). Login uses an enrollment number and password. Use Bearer authorization for protected JSON endpoints. API logout revokes the provided refresh token; existing access tokens remain valid until expiry. Browser endpoints continue to support camera enrollment and attendance with session cookies and CSRF tokens; JSON equivalents are also available for API clients. Public registration creates students only. Administrator accounts must be created through the CLI.

- `POST /api/v1/auth/register`, `/login`, `/refresh`, `/logout` (under `/api/v1/auth`)
- `GET /api/v1/me`
- `GET /api/v1/admin/students`
- `POST /api/v1/admin/sessions`
- `POST /api/v1/admin/sessions/{session_id}/close`
- `GET /api/v1/admin/sessions/{session_id}/attendance`
- `GET /health`

## Tests

```powershell
python -m pytest -v
```

Tests use isolated SQLite databases and mock vision for workflow tests. Test real webcam operation, PostgreSQL migrations, TLS and recognition performance separately before any public deployment.

## Deployment

Render and Docker configurations are included. Configure `DATABASE_URL`, a strong `SECRET_KEY` and `COOKIE_SECURE=1` for HTTPS deployment. The startup command migrates the schema and starts Uvicorn. Do not publish real student biometric data. Rate limiting, email/identity verification, calibrated thresholds, liveness, and secure data retention policies remain necessary before public use.

## P2: SFace verification (prototype)

Use the pretrained OpenCV Zoo models `face_detection_yunet_2023mar.onnx` and
`face_recognition_sface_2021dec.onnx`. Download the actual ONNX files (not Git LFS
pointer files) from https://github.com/opencv/opencv_zoo into `models/`.
Alternatively set `FACE_MODEL_DIR` to their directory. They are not bundled or
committed. Generate a separate persistent encryption key with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
and place it in `.env` as `BIOMETRIC_KEY`. Losing the key requires re-enrollment;
keep a secure backup. Never commit the key. Existing LBPH enrollments are replaced
only after a successful new enrollment; existing attendance records are retained.

The pipeline detects exactly one face, checks framing, lighting and blur, aligns
five landmarks, extracts normalized 128-dimensional SFace embeddings and stores
an encrypted centroid of three consistent samples. The default cosine threshold
0.5 is a provisional configuration, not a measured accuracy claim. It must be
validated with representative, consented held-out genuine/impostor pairs.
`python evaluation/metrics.py private_data/pairs.csv --threshold 0.5` reports
FAR, FRR, approximate EER and ROC-AUC from a CSV with `score,genuine` columns.
Do not commit evaluation data. No liveness or presentation-attack detection is
implemented; static photos may be accepted. This is a portfolio prototype, not
suitable for consequential attendance decisions. A manual alternative is needed.
Cloud deployment must provision both model files and the persistent encryption key.

## P3 Presence workspace

The application serves its Jinja2 templates, CSS and browser camera JavaScript from FastAPI. No Node.js or npm is needed. Run `python app.py` and visit http://127.0.0.1:5000. The UI uses secure session cookies and CSRF protection; the bearer-token API remains available for optional clients. Administrator records are role protected. Camera access requires localhost or HTTPS. The application is a demonstration; no liveness detection is implemented.

## P4 deployment (single FastAPI service)

Run `python scripts/fetch_models.py` to provision official OpenCV Zoo models locally. Docker downloads them at build time; the models are not committed. The upstream URLs currently track main and are size-checked and parsed, not cryptographically pinned. Set `DATABASE_URL`, `SECRET_KEY` and `BIOMETRIC_KEY` in Render, retaining the original biometric key if using existing enrollments. Set `COOKIE_SECURE=1` on HTTPS only, and leave it 0 locally. Run `alembic upgrade head` before local startup. Render's Docker command runs migrations automatically. `/health` checks database connectivity and `/ready` checks the schema, model loading and encryption configuration. Use one worker for the bounded in-memory per-IP limiter; distributed deployments require a shared rate limiter. Do not expose the service as a high-stakes attendance system: liveness and real-world accuracy are not established. Use consenting demo participants and provide a manual alternative. Admin session records can be exported as CSV. A new hosted database needs an administrator created using `python -m backend.create_admin` locally against the same database. Never commit `.env`, biometric data or model keys.

## P5: Classes and attendance rosters

Back up your database and run `python -m alembic upgrade head` before starting the updated app. Revision 0002 adds classes, subjects, class membership, session roster snapshots and correction history without deleting historical records or facial enrollments. Existing open legacy sessions are closed during migration; their expected rosters are unknown, so no historical absences are inferred. Downgrade is deliberately disabled because it would destroy the new audit history.

Administrators can open **Manage classes and subjects**, create a class, add subjects and assign registered students. Open a session with a subject, duration (1–480 minutes) and late cutoff (0–duration minutes). General sessions explicitly include all currently registered students. Membership changes only affect future sessions. Students select an eligible open session. Expired sessions reject new marks automatically; no background scheduler is required. Missing marks become absent on closure or expiration. Manual status corrections require a reason and preserve the original verification timestamp and audit history. CSV and student history reflect effective statuses. Session times are UTC. This remains a demonstration system; no reliable liveness detection is provided.

## P6: Account lifecycle

Back up the database, then run `python -m alembic upgrade head` (revision 0003).
Existing accounts are grandfathered as approved and email-verification-exempt;
this is not proof of email ownership. Existing attendance, classes and biometric
models are retained. All existing login sessions and refresh tokens are invalidated.

Visit `/admin/students` for search, pagination, editing, approval, activation,
face enrollment reset, attendance history and account audit events. `/profile`
allows name changes and password changes. Enrollment number and email remain
immutable here to avoid changing identity or bypassing verification.

For a local demo, both `REQUIRE_STUDENT_APPROVAL` and `REQUIRE_EMAIL_VERIFICATION`
default to `0`. Enable approval with `REQUIRE_STUDENT_APPROVAL=1`; new students
must be approved before sign-in. To enable verification for new registrations,
set `REQUIRE_EMAIL_VERIFICATION=1`, `RESEND_API_KEY`, `EMAIL_FROM` (an authorized
sender on a verified Resend domain) and `PUBLIC_BASE_URL` (the actual HTTPS
application origin, or http://127.0.0.1:5000 for local testing). Password recovery
also requires these email delivery settings, even if verification is disabled.
Verification links expire after 24 hours and reset links after 30 minutes;
requesting another link invalidates the previous one. Tokens are hashed in the
database and never logged by the application. Email delivery failures are logged
without credentials or tokens. Resend verification is available at sign-in.
Test delivery to a real address before requiring email verification. Keep the
existing biometric key unchanged. Session revocation invalidates browser and JWT
sessions on subsequent requests; it does not cancel work already in progress.
Rate limits remain per-process and are not a substitute for production abuse protection.
