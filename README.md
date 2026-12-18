# SkillQuest

SkillQuest is a syllabus-based, gamified platform for technical interview preparation. This repository already contains a React/Vite frontend; backend features are being built phase by phase.

## Current Phase

The application includes syllabus storage and analysis, topic-bank generation, level setup, MCQ gameplay, student analytics, and teacher analytics. Gameplay uses only MCQs already saved in a topic bank. Each unit requires Set 1 (Quiz A) and Set 2 (Quiz B), each a 25-question run with shared no-repeat history. Set 2 opens after Set 1 is completed; only a combined score of at least 36/50 passes the unit and unlocks the next one. Prior passed progress is grandfathered. Migration `b71a7e90d2c4` stores combined assessments and links each set run. A fresh migrated database starts with the canonical subject catalog and no user learning data; this baseline does not describe an existing MySQL database, whose accounts and records must be preserved.

Students can open **Learning quests** to view subjects with an analyzed syllabus, then open a unit from its syllabus overview. Opening a unit prepares only its incomplete topic banks, using the existing quota-protected, resumable worker. Ready banks are reused. Starting a new assessment requires 50 eligible unseen saved MCQs; Set 2 requires 25 unseen questions and a completed Set 1. Gemini syllabus analysis still starts only when the student explicitly selects **Analyze with Gemini**.

## Requirements

- Node.js 22 or newer and npm
- Python 3.11 or newer
- MySQL 8

The current workspace already has frontend and Python environments. Check those before installing anything. The frontend lockfile is the source for its installed package versions; `backend/requirements.txt` documents backend dependencies. Only the missing `python-docx` parser was installed into the existing backend virtual environment for this phase.

## Run the frontend

```powershell
cd frontend
npm run dev
```

Vite prints the local URL, normally `http://localhost:5173`.

## Run the API

Create the schema once in MySQL Workbench or a MySQL client. From PowerShell, run `mysql -u your_mysql_user -p` (replace the username placeholder) and enter the password only at its hidden prompt, then execute:

```sql
CREATE DATABASE IF NOT EXISTS skillquest
	CHARACTER SET utf8mb4
	COLLATE utf8mb4_unicode_ci;
```

Apply the checked-in migrations:

```powershell
cd backend
.\venv\Scripts\Activate.ps1
flask --app app db upgrade
python app.py
```

The health endpoint is `http://127.0.0.1:5000/api/health`. Students and teachers can create accounts through **Create an account**. Select the account type, enter the same password twice, then sign in using the matching option on the login page. Registration uses the shared `users` table and stores a bcrypt password hash. The optional `backend/seed.py` command remains available for an administrator who prefers local, interactive teacher provisioning; it is not required for normal registration.

```powershell
cd E:\Final_year_project\backend
.\venv\Scripts\python.exe seed.py --email teacher@your-domain.example
```

The command checks the address before prompting, refuses to take over a student account, and stores only a bcrypt hash. Never pass a password as a command argument or put it in source code or the frontend.

Password recovery is available automatically while the API runs in Flask debug mode (`FLASK_DEBUG=true`) and accepts requests from this computer only. It asks for the registered email and matching new passwords, then stores a bcrypt hash. A deployed application needs verified, expiring email reset links; email delivery is not configured in this project.

## Clean database behavior

The application does not run seed scripts, call Gemini, or insert users at startup. Migrations create tables and the four canonical global subject catalog rows only. A fresh migrated database has zero users, syllabi, units, topics, banks, jobs, questions, and runs. Gemini analysis and question generation require explicit authenticated actions; without a key they return a configuration-pending response. `backend/seed.py` creates one teacher only when explicitly invoked; tests use isolated SQLite.

## Environment and secrets

The application loads `backend/.env` with python-dotenv. Keep the existing local file and its values; only create it from `backend/.env.example` if it does not already exist. Set the MySQL URL and JWT secret locally. Keep `.env` out of source control. The Gemini key belongs only in `backend/.env`; it is never a frontend variable.

Install only dependencies that are missing from the relevant environment. PDF, DOCX, and TXT extraction runs locally. PNG/JPG/JPEG extraction uses the existing `pytesseract` integration and requires the Tesseract OCR executable on the computer running Flask. Install Tesseract, add the folder containing `tesseract.exe` to that machine's `PATH`, restart Flask, and verify it with `tesseract --version`. For an image already in My Syllabus, select **Retry text extraction** after setup; no re-upload is needed. When its file status becomes processed, select **Analyze with Gemini** to explicitly start analysis. Upload and retry actions do not start Gemini automatically. Gemini is called only by the explicit analysis or bank-generation endpoints; an empty key returns a configuration-pending response and does not affect startup or uploads.

## Build check

```powershell
cd frontend
npm run build
```

## Database sync notes

The SQLAlchemy model is the source of truth. When database-backed UI/API fields change, update the migration, `database/schema.sql`, seed support, API/UI mapping, and `docs/SCHEMA_CHANGELOG.md` together. Regenerate the schema with `python scripts/export_schema.py` from `backend/`.
## MCQ gameplay and teacher analytics

Gameplay serves saved MCQs only. Set 1 and Set 2 each contain 25 questions and share the student's no-repeat history; both must finish and reach a combined score of 36/50 to pass. Exactly 35/50 fails. The baseline difficulty plan per set is 8 Easy, 11 Moderate and 6 Hard, with adaptive selection allowed to adjust it. Easy, Moderate and Hard questions have 120, 180 and 300 second server-checked timers that resume after refresh. Stored hints cost 10 XP, are charged once per question and are limited to five per set. Each subtopic question bank targets 80 saved MCQs with a 26/35/19 difficulty mix and uses local exact and near-duplicate checks during generation.

The teacher dashboard uses the teacher-only `/api/analytics/teacher/overview` endpoint to summarize saved student attempts and quiz runs by student, subject, unit and subtopic. It includes difficulty outcomes, Needs Revision flags, quiz scores/statuses, hint usage and tab-switch counts. Tab switches are observations only. Where historical data supports evaluation, the overview also shows Logistic Regression revision-risk estimates and descriptive K-Means performance patterns. Needs Revision requires at least five graded answers and accuracy below 60%; timeouts count as incorrect. Insufficient ML data is shown explicitly and predictions do not replace this rule.

Students can view their own saved attempt and quiz summaries at `/student/analytics`; the backend scopes this endpoint to the authenticated account. Teacher dashboards currently summarize all registered students because teacher-to-class assignments are not stored.
