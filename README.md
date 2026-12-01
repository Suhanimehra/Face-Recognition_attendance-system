# Face Attendance — security baseline

A consent-based, single-account face verification demo using Flask, SQLite and OpenCV LBPH. Not a production biometric attendance system: no liveness detection, verified student identity, model calibration, distributed rate limiting, or manual attendance workflow. Do not use for grading or employment decisions.

## Run locally

Python 3.11 or 3.12 recommended.

```sh
python -m venv .venv
# Activate the environment for your OS
python -m pip install -r requirements.txt
export SECRET_KEY=$(python -c 'import secrets; print(secrets.token_hex(32))')
python app.py
```

PowerShell: `$env:SECRET_KEY = python -c "import secrets; print(secrets.token_hex(32))"`.
Open http://127.0.0.1:5000. Register with synthetic details, consent, and capture three images of your own face. Sign in to verify attendance. Records are unique per account per UTC day. Delete your facial model from the attendance page.

## Privacy and migration

Old CSVs, face images and global model are not imported. Untrack them separately with `git rm -r --ignore-unmatch dataset` and `git rm --ignore-unmatch attendance.csv users.csv labels.pickle trainer.yml`. Do not publish personal data. Coordinate removal from Git history with repository owners; deleting tracked files does not remove old commits. Private SQLite contains biometric models and personal details; restrict filesystem access, never upload it, and establish retention/deletion procedures. Model deletion does not erase backups or attendance history.

## Testing

`python -m pip install pytest` then `python -m pytest -q`.

## Deployment

Render configuration is a disposable demonstration only. Free instances have ephemeral storage; data can be lost during restarts/deployments. HTTPS is required for remote browser camera access. Use local storage for local testing, and do not publicly deploy with actual student data until access controls, enrollment verification, storage encryption, liveness and model evaluation are addressed.

## Changes from the previous version

This baseline replaces the old admin/student portal with a single authenticated student workflow. Admin features will be reintroduced with role-based access in a later phase. The old `database.py` and unused portal templates are removed. Untrack `face_attendance.db` and `__pycache__/` separately; review the project report for personal information before publishing.
