# SkillQuest

SkillQuest is a syllabus-based, gamified platform for technical interview preparation. This repository already contains a React/Vite frontend; backend features are being built phase by phase.

## Current Phase

The application includes syllabus storage and analysis, topic-bank generation, level setup, MCQ gameplay, student analytics, and teacher analytics. Gameplay uses only MCQs already saved in a topic bank. Each unit offers Quiz A and Quiz B as alternative 25-question runs with shared no-repeat history; either quiz passing at 70% completes the unit. The MySQL database contains four canonical catalog rows and schema only; it has no users, syllabi, units, topics, banks, questions, or runs by default.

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

The health endpoint is `http://127.0.0.1:5000/api/health`. Student accounts can register through the UI. Public registration cannot create teacher accounts. To create a local demonstration teacher, open PowerShell and run:

```powershell
cd E:\Final_year_project\backend
.\venv\Scripts\python.exe seed.py --email ankita@your-domain.example
```

Replace the example with Ankita's actual email. The command checks that address first: an existing teacher is left unchanged and reported without prompting; an address already assigned to a student is refused. If no account exists, the script prompts for the teacher name and asks for the password twice through hidden prompts. It stores only a bcrypt hash and never prints the password. You can omit `--email` to enter the email at a prompt; it is checked before the script asks for a name or password. Run the command against the locally configured database from `backend/.env`; never pass a password as a command argument or put it in source code or the frontend. Sign in through **Teacher Login** on the website. Public registration remains student-only.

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

Gameplay serves saved MCQs only. Quiz A and Quiz B each target 25 questions and share the student's no-repeat history; passing either at 70% completes the unit. The baseline difficulty plan is 8 Easy, 11 Moderate and 6 Hard, with adaptive selection allowed to adjust it. Each subtopic question bank targets 80 saved MCQs with a 26/35/19 difficulty mix and uses local exact and near-duplicate checks during generation.

The teacher dashboard uses the teacher-only `/api/analytics/teacher/overview` endpoint to summarize saved student attempts and quiz runs by student, subject, unit and subtopic. It includes difficulty outcomes, Needs Revision flags, quiz scores/statuses, hint usage and tab-switch counts. Tab switches are observations only. Where historical data supports evaluation, the overview also shows Logistic Regression revision-risk estimates and descriptive K-Means performance patterns. Insufficient data is shown explicitly; ML never replaces the five-distinct-wrong-question Needs Revision rule. These insights use existing tables and do not require a migration.

Students can view their own saved attempt and quiz summaries at `/student/analytics`; the backend scopes this endpoint to the authenticated account. Teacher dashboards currently summarize all registered students because teacher-to-class assignments are not stored.
