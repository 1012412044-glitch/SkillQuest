# SkillQuest: paper-writing notes based on the current project

These notes describe the code, tests, and database that were present on **15 October 2026**. A source reference is given with each group of facts. “Implemented” means there is working code in this repository; it does not mean a feature has been evaluated in a classroom study. No research impact or learning benefit is claimed here.

## 1. What the project does today

SkillQuest is a web application for students who want to study technical subjects from their own syllabi. A student can upload a syllabus, have its text extracted, ask Gemini to identify units and topics, and use saved multiple-choice questions (MCQs) to practice. Students can view their results, and teachers can view subject-level reports. Current quiz questions come from saved banks; the quiz does not generate questions while a student is answering.

Sources: `backend/routes/syllabi.py` — `upload_syllabus`; `backend/services/file_parser.py` — `extract_text`; `backend/routes/analysis.py` — `analyze_syllabus`; `backend/services/bank_service.py` — `process_generation_jobs`; `backend/services/gameplay_service.py` — `serve_next`; `backend/services/student_analytics_service.py` — `student_analytics_overview`; `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`.

| Feature | Current status | What the code actually does |
| --- | --- | --- |
| Syllabus upload: PDF, DOCX, TXT | Implemented | Checks allowed file extensions, MIME type, file signatures/content, and size, then extracts text locally. PDF extraction is text-based. Sources: `backend/services/file_parser.py` — `validate_upload`, `extract_text`; `backend/routes/syllabi.py` — `upload_syllabus`. |
| Image syllabus OCR | Partly implemented | JPG/JPEG/PNG text is read with Tesseract. Extraction remains pending when the local Tesseract executable is missing. Sources: `backend/services/file_parser.py` — `extract_text`; `backend/tests/test_subjects_syllabi.py` — `test_real_image_parser_reports_pending_when_ocr_executable_is_missing`. |
| AI syllabus topic extraction | Implemented | A student explicitly requests analysis; Gemini returns a structured set of units and topics which the backend validates and saves. Sources: `backend/routes/analysis.py` — `analyze_syllabus`, `_validate_structure`; `backend/services/llm_service.py` — `extract_syllabus_structure`. |
| AI question generation | Implemented | A bounded worker fills a topic bank with saved MCQs in small jobs. It is a separate preparation step, not a live quiz feature. Sources: `backend/routes/topic_banks.py` — `prepare_unit_banks`; `backend/services/bank_service.py` — `process_generation_jobs`. |
| Scenario/story-based MCQs | Implemented | The question validator requires a non-empty scenario story for each generated MCQ. Source: `backend/services/bank_service.py` — `validate_question`. |
| Question visuals | Implemented, for supported types | Questions can store and render tables, charts, data structures, diagrams, Gantt-style timelines, and memory blocks. Sources: `backend/models/question.py` — `Question`; `frontend/src/components/QuestionVisual.jsx` — `QuestionVisual`. |
| Adaptive difficulty | Partly implemented | A wrong answer can cause the next question to be an easier unseen question from the same subtopic. There is no five-wrong-answer clickable difficulty choice, and the follow-up is automatic. Source: `backend/services/gameplay_service.py` — `_choose_question`, `_previous_wrong_attempt`. |
| Hints and XP | Implemented | Correct answers award XP; stored hints cost XP and are limited per set. Sources: `backend/services/gameplay_service.py` — `grade_attempt`, `grant_hint`; `backend/models/user.py` — `User`. |
| Tab-switch tracking | Implemented as observation | The browser records time away from the quiz. The server stores counts and seconds but does not penalize or fail a run for them. Sources: `frontend/src/pages/QuizScreen.jsx` — tab visibility effect; `backend/routes/levels.py` — `record_attempt_event`. |
| Needs Revision flag | Implemented, rule-based | The flag is set after five distinct question IDs have wrong outcomes for a topic bank. It is not machine learning. Source: `backend/services/revision_service.py` — `incorrect_question_counts_by_topic`. |
| Student analytics | Implemented | Reports the signed-in student's saved quiz and question history, optionally filtered to a subject. Sources: `backend/routes/analytics.py` — `student_overview`; `backend/services/student_analytics_service.py` — `student_analytics_overview`. |
| Teacher analytics | Implemented | Reports subject-level student, question, quiz, weakness, revision, and optional ML summaries. No teacher-to-class assignment table exists, so subject reports are not scoped to an assigned class. Sources: `backend/routes/analytics.py` — `teacher_overview`; `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; `backend/models/` (no class model). |
| Coding-question gameplay | Planned but not built | The question model has code-related columns and question-type names, but generation validation accepts only MCQs and current quiz routes accept only MCQs. Sources: `backend/models/question.py` — `Question`; `backend/services/bank_service.py` — `validate_question`; `backend/routes/levels.py` — `submit_attempt`. |
| Secret codes/clue rewards | Planned but not built | `secret_clues` is a model field and appears in the generation response schema, but no service saves the response clues and no student flow reveals or redeems them. Sources: `backend/models/topic_bank.py` — `TopicBank`; `backend/services/prompts.py` — `QUESTION_CHUNK_SCHEMA`; searches of `backend/services`, `backend/routes`, and `frontend/src` found no use flow. |
| Badges and streak rewards | Planned but not built | A `current_streak` column exists, but no streak update or badge-award logic or badge table was found. Sources: `backend/models/user.py` — `User`; models and routes contain no badge model or award function. |

## 2. Technology stack

`requirements.txt` and `package.json` specify allowed version ranges, not exact pins. The “Resolved/installed” column reports versions observed in this project's lockfile or Python virtual environment; it is a local snapshot, not a promise about another machine. Frontend resolved versions come from `frontend/package-lock.json`; backend installed versions were read from `backend/venv` package metadata. No secrets were read for this table.

### Backend libraries

| Library | Declared constraint; observed installed version | Plain-English purpose and main use |
| --- | --- | --- |
| Flask | `>=3.1,<4`; **3.1.3** | Receives web requests and returns responses. `backend/app.py`, `backend/routes/*.py`. |
| Flask-Cors | `>=6.0,<7`; **6.0.5** | Allows the browser frontend's configured origins to call the API. `backend/app.py` — `create_app`. |
| Flask-JWT-Extended | `>=4.7,<5`; **4.7.4** | Creates and checks signed login tokens. `backend/routes/auth.py`, `backend/routes/common.py`. |
| Flask-Migrate | `>=4.1,<5`; **4.1.0** | Connects database schema changes to Alembic migrations. `backend/extensions.py`, `backend/app.py`. |
| Flask-SQLAlchemy | `>=3.1,<4`; **3.1.1** | Maps Python model classes to database tables and runs queries. `backend/extensions.py`, `backend/models/*.py`. |
| PyMySQL | `>=1.2,<2`; **1.2.3** | Connects SQLAlchemy to MySQL. `backend/config.py` supplies the database URL; the driver is selected by that URL. |
| bcrypt | `>=5,<6`; **5.0.0** | Converts passwords into salted hashes and checks login passwords. `backend/routes/auth.py` — `register`, `login`. |
| python-dotenv | `>=1.2,<2`; **1.2.4** | Loads local environment settings. `backend/config.py`. |
| google-genai | `>=2.28,<3`; **2.28.0** | Sends structured syllabus-analysis and question-generation requests to Gemini. `backend/services/llm_service.py` — `generate_structured_json`. |
| pdfplumber | `>=0.11,<1`; **0.11.10** | Extracts selectable text from PDF pages. `backend/services/file_parser.py` — `extract_text`. |
| python-docx | `>=1.1,<2`; **1.2.0** | Reads DOCX paragraphs and tables. `backend/services/file_parser.py` — `extract_text`. |
| pytesseract | `>=0.3,<1`; **0.3.13** | Calls the local Tesseract OCR program for images. `backend/services/file_parser.py` — `extract_text`. |
| Pillow | `>=10,<13`; **12.3.0** | Opens and checks uploaded image files before OCR. `backend/services/file_parser.py` — `extract_text`. |
| scikit-learn | `>=1.7,<2`; **1.9.1** | Fits the teacher-only logistic-regression and K-Means models. `backend/services/teacher_ml_service.py`. |

Other imported libraries: SQLAlchemy, NumPy, and HTTPX are used by the ORM, teacher analytics, and Gemini error handling respectively. They are not direct entries in `backend/requirements.txt`; exact project-declared versions are therefore **UNVERIFIED**. Main files: `backend/services/teacher_ml_service.py`, `backend/services/llm_service.py`, `backend/extensions.py`.

### Frontend libraries

| Library | `package.json` range; `package-lock.json` resolved version | Purpose and main use |
| --- | --- | --- |
| React | `^19.2.8`; **19.3.0** | Builds interactive pages and components. `frontend/src/App.jsx`, `frontend/src/pages/*.jsx`. |
| React DOM | `^19.2.8`; **19.3.0** | Mounts React in the browser document. `frontend/src/main.jsx`. |
| React Router DOM | `^7.18.4`; **7.18.4** | Selects pages from the current URL. `frontend/src/App.jsx`. |
| Axios | `^1.20.0`; **1.20.0** | Sends API requests and attaches the saved JWT. `frontend/src/services/api.js`. |
| `@monaco-editor/react` | `^4.7.0`; **4.7.0** | Provides a code editor if a coding-question interface uses it. No import was found in `frontend/src`; current use is **UNVERIFIED/not present in source**. |
| `canvas-confetti` | `^1.9.4`; **1.9.4** | Can display confetti effects. No import was found in `frontend/src`; current use is **UNVERIFIED/not present in source**. |
| Framer Motion | `^14.0.0`; **14.0.0** | Can animate React components. No import was found in `frontend/src`; current use is **UNVERIFIED/not present in source**. |
| Mermaid | `^12.1.0`; **12.1.0** | Can render diagrams in a page. No import was found in `frontend/src`; current use is **UNVERIFIED/not present in source**. |
| Recharts | `^3.10.1`; **3.10.1** | Can draw charts. No import was found in `frontend/src`; current use is **UNVERIFIED/not present in source**. |
| Vite | `^8.3.0`; **8.3.3** | Runs the development server and builds frontend files. `frontend/vite.config.js`, `frontend/package.json`. |
| `@vitejs/plugin-react` | `^6.1.1`; **6.1.2** | Enables React support in Vite. `frontend/vite.config.js`. |
| Tailwind CSS | `^3.4.17`; **3.4.17** | Provides CSS utility classes; the app also has a large custom stylesheet. `frontend/tailwind.config.js`, `frontend/src/index.css`. |
| PostCSS | `^8.5.29`; **8.5.29** | Processes CSS during frontend builds. `frontend/postcss.config.js`. |
| Autoprefixer | `^10.6.1`; **10.6.1** | Adds browser-specific CSS prefixes. `frontend/postcss.config.js`. |
| Oxlint | `^1.81.0`; **1.87.0** | JavaScript/TypeScript lint tool. It is declared, but `frontend/package.json` has no lint script. |

## 3. Architecture

The browser app is made with React and served/built by Vite. It sends HTTP requests to Flask routes through Axios. In development, Vite forwards `/api` requests to Flask on port 5000 (`frontend/vite.config.js`). Flask routes check the login token, call services, and use SQLAlchemy models to read or write the configured relational database. The project targets MySQL through PyMySQL (`backend/config.py`, `backend/requirements.txt`). Gemini calls are made only by the backend LLM service; the API key is configured on the server and is not part of frontend code (`backend/services/llm_service.py` — `generate_structured_json`).

```text
skillquest/
├── backend/
│   ├── app.py, config.py, extensions.py       Flask setup and configuration
│   ├── models/                                database table definitions
│   ├── routes/                                HTTP endpoints and role checks
│   ├── services/                              parsing, AI, quiz and analytics logic
│   ├── migrations/                            database schema change scripts
│   └── tests/                                 isolated SQLite tests
├── frontend/
│   ├── src/App.jsx                            routes and shared screens
│   ├── src/pages/                             student and teacher pages
│   ├── src/components/                        reusable visual components
│   ├── src/services/api.js                    browser-to-API calls
│   └── vite.config.js                         development server and API proxy
├── database/schema.sql, seed.sql              MySQL schema and catalog seed
└── docs/                                      project notes and design documents
```

Sources: actual files and directories above; application creation is `backend/app.py` — `create_app`; browser entry point is `frontend/src/main.jsx`; browser API client is `frontend/src/services/api.js`.

```mermaid
flowchart LR
  Student[Student or teacher browser] --> React[React pages]
  React -->|Axios HTTP requests + JWT| Flask[Flask routes]
  Flask --> Services[Backend services]
  Services --> DB[(MySQL database)]
  Upload[PDF, DOCX, TXT, or image] --> Parser[Local text extraction]
  Parser --> DB
  Services -->|Explicit analysis or question preparation| Gemini[Gemini structured JSON API]
  Gemini -->|Validated structured result| Services
  Services --> DB
  DB -->|Saved question, answer, and activity data| Services
  Services --> React
```

The question-preparation flow is triggered when the student opens an unlocked unit: `frontend/src/pages/UnitDetail.jsx` — `UnitDetail` calls `topicBanksAPI.prepareUnit`; `backend/routes/topic_banks.py` — `prepare_unit_banks` queues or resumes incomplete banks. This describes the code path only; opening a page was not part of this audit.

## 4. Database

The database is relational: tables hold separate kinds of records and foreign keys connect them. The table list below comes from the model classes registered in `backend/models/__init__.py`. “Important columns” are selected for explaining the application, not every database column.

| Table (model file/class) | Purpose and important columns | Relationships |
| --- | --- | --- |
| `users` (`user.py`, `User`) | Accounts: `name`, `email`, `password_hash`, `role`, `total_xp`, `current_streak`, `last_active_date`. | Owns syllabi, progress, runs, and assessments; referenced by attempts, question history, and optional LLM logs. |
| `subjects` (`subject.py`, `Subject`) | Fixed subject catalog: `code`, `name`, `domain`, `subject_type`, `language`. | Has syllabi and units. |
| `syllabi` (`syllabus.py`, `Syllabus`) | Uploaded document and extracted/analysis state: `user_id`, `subject_id`, file metadata, `extracted_text`, `status`, `analysis_status`, detected type/language. | Belongs to a user and subject; has units. |
| `units` (`unit.py`, `Unit`) | Syllabus sections: `syllabus_id`, `subject_id`, `unit_no`, `title`, `has_coding`. | Belongs to syllabus and subject; has topics, levels, assessments. |
| `topics` (`topic.py`, `Topic`) | A subtopic within a unit: `unit_id`, `name`, `topic_bank_id`; unique by unit and name. | Belongs to unit and points to a topic bank. |
| `topic_banks` (`topic_bank.py`, `TopicBank`) | Reusable question collections: unique `topic_key`, `name`, `status`, `target_count`, `generated_count`, `revision_notes`, `secret_clues`. | Can be referenced by topics; contains questions and generation jobs. |
| `generation_jobs` (`generation_job.py`, `GenerationJob`) | Durable work chunks: bank, chunk number, type, difficulty, requested/saved counts, status, retry count. | Belongs to a topic bank; `(topic_bank_id, chunk_no)` is unique. |
| `questions` (`question.py`, `Question`) | Saved question content and answer: bank, type, difficulty, story, text, options, `correct_option`, explanation, hint, visual fields, content hash. | Belongs to a topic bank; referenced by attempts and question history. |
| `levels` (`level.py`, `Level`) | One of a unit's quiz-set rows: `unit_id`, `level_no`, `level_type`, title. | Belongs to a unit; has progress rows and runs. |
| `level_progress` (`level_progress.py`, `LevelProgress`) | A user's best/status record for a level: user, level, status, best score, run count, pass date. | Joins one user to one level; unique by `(user_id, level_id)`. |
| `unit_assessments` (`unit_assessment.py`, `UnitAssessment`) | Combined two-set result: user, unit, status, 50-question count, correct count, score, XP earned, hint XP spent. | Belongs to user and unit; has the set runs. |
| `level_runs` (`level_run.py`, `LevelRun`) | One set's saved progress: user, level, assessment, set number, question/answer counts, score, state, XP. | Belongs to user and level; optionally belongs to combined assessment; has attempts. |
| `attempts` (`attempt.py`, `Attempt`) | One served question response: run/user/level/question, sequence, difficulty, submitted answer, outcome, timing, hints, tab-switch observations. | Belongs to run, user, level, and question. |
| `user_question_history` (`user_question_history.py`, `UserQuestionHistory`) | Questions already served to a user: user, question, run, timestamp. | References user, question, and run; unique by `(user_id, question_id)`. |
| `llm_call_log` (`llm_call_log.py`, `LlmCallLog`) | AI request record: purpose, model, success, provider status, token accounting, retry, duration, error category, optional user. | Optional user reference; not a record of calls made outside this backend. |
| `gemini_usage_gate` (`llm_call_log.py`, `GeminiUsageGate`) | Shared reservation row for coordinating AI request/token/concurrency budgets; `id`, `touched_at`. | No foreign-key relationship; code treats row ID 1 as the shared gate. |

Sources for all rows: the named files/classes; model registration is `backend/models/__init__.py`. The models contain no class-assignment, badge, or secret-code-redemption tables.

```mermaid
erDiagram
  USERS ||--o{ SYLLABI : uploads
  SUBJECTS ||--o{ SYLLABI : classifies
  SUBJECTS ||--o{ UNITS : catalogs
  SYLLABI ||--o{ UNITS : contains
  UNITS ||--o{ TOPICS : contains
  TOPIC_BANKS ||--o{ TOPICS : supplies
  TOPIC_BANKS ||--o{ QUESTIONS : stores
  TOPIC_BANKS ||--o{ GENERATION_JOBS : queues
  UNITS ||--o{ LEVELS : has
  USERS ||--o{ LEVEL_PROGRESS : earns
  LEVELS ||--o{ LEVEL_PROGRESS : tracks
  USERS ||--o{ UNIT_ASSESSMENTS : takes
  UNITS ||--o{ UNIT_ASSESSMENTS : assesses
  UNIT_ASSESSMENTS ||--o{ LEVEL_RUNS : groups
  USERS ||--o{ LEVEL_RUNS : starts
  LEVELS ||--o{ LEVEL_RUNS : contains
  LEVEL_RUNS ||--o{ ATTEMPTS : records
  USERS ||--o{ ATTEMPTS : answers
  LEVELS ||--o{ ATTEMPTS : identifies
  QUESTIONS ||--o{ ATTEMPTS : answers
  USERS ||--o{ USER_QUESTION_HISTORY : remembers
  QUESTIONS ||--o{ USER_QUESTION_HISTORY : marks_seen
  LEVEL_RUNS ||--o{ USER_QUESTION_HISTORY : serves
  USERS o|--o{ LLM_CALL_LOG : may_identify
```

`GEMINI_USAGE_GATE` is intentionally absent from the relationship lines because its model has no foreign key. The diagram shows the foreign-key relationships declared by the models; `gemini_usage_gate` remains a standalone coordination table. Source: `backend/models/llm_call_log.py` — `GeminiUsageGate`.

## 5. How the system works, from account to analytics

Each step names its purpose, input, process, output, and source. “JWT” means a signed token the browser sends to prove which account is logged in. “JSON” is a structured text format used for API data.

### Step 1 — Create an account or sign in

- **Purpose:** Identify the user and grant the correct student or teacher access.
- **Input:** Name/email/password at registration, or email/password/account type at login.
- **Process:** Registration accepts student accounts only, validates name/email/password length, hashes the password with bcrypt, and returns a JWT. Login checks the password hash and requested role. A protected route resolves the token's user ID and checks the role from the database.
- **Output:** A signed access token and public user data; the token expires after eight hours.
- **Sources:** `backend/routes/auth.py` — `register`, `login`, `_session_data`, `me`; `backend/routes/common.py` — `current_student`, `current_teacher`; `backend/config.py` — `JWT_ACCESS_TOKEN_EXPIRES`; frontend `frontend/src/pages/Login.jsx`, `Register.jsx`, and `frontend/src/App.jsx` — `RequireRole`.

### Step 2 — Upload a syllabus and validate it

- **Purpose:** Save a student-owned syllabus for a selected subject.
- **Input:** PDF, DOCX, TXT, JPG/JPEG/PNG file, or typed text.
- **Process:** `validate_upload` checks extension, declared MIME, file signature, non-empty content, and size. DOCX archive expansion is limited. The filename is sanitized; a random storage name and resolved-path check prevent choosing an arbitrary storage path. Plain text also has a 10 MB limit.
- **Output:** A `Syllabus` row and stored file; extraction status is reported to the UI.
- **Sources:** `frontend/src/pages/MySyllabus.jsx` — `handleUpload`; `backend/routes/syllabi.py` — `upload_syllabus`, `_safe_display_name`; `backend/services/file_parser.py` — `validate_upload`.

### Step 3 — Extract text locally

- **Purpose:** Convert the uploaded document to text before AI analysis.
- **Input:** Saved file and extension.
- **Process:** `pdfplumber` reads PDF text; `python-docx` reads DOCX paragraphs and tables; TXT is decoded as UTF-8; Pillow opens images and pytesseract calls the local Tesseract executable. No Gemini call occurs during extraction. Empty extracted text is an error; missing Tesseract leaves image extraction pending.
- **Output:** `Syllabus.extracted_text` with `processed`, `failed`, or pending/uploaded status.
- **Sources:** `backend/services/file_parser.py` — `extract_text`; `backend/routes/syllabi.py` — `upload_syllabus`, `retry_syllabus_extraction`.

### Step 4 — Analyze the syllabus with Gemini

- **Purpose:** Turn extracted syllabus text into saved units and topics.
- **Input:** Selected subject and extracted text, after the student explicitly chooses Analyze.
- **Process:** `syllabus_prompt` asks for real units and topics in the supplied schema. `generate_structured_json` calls Gemini. `_validate_structure` checks the response, removes empty/duplicate topic names, requires unique positive unit numbers, and rejects a response without units/topics. New `Unit`, `Level`, and `Topic` rows are saved; each topic points to a reusable or new topic bank.
- **Output:** A processed syllabus with units/topics and two quiz-level rows per unit.
- **Sources:** `frontend/src/pages/MySyllabus.jsx` — `handleAnalyze`; `backend/routes/analysis.py` — `analyze_syllabus`, `_validate_structure`; `backend/services/prompts.py` — `syllabus_prompt`, `SYLLABUS_SCHEMA`; `backend/services/llm_service.py` — `extract_syllabus_structure`.

### Step 5 — Plan and prepare question-bank generation

- **Purpose:** Fill each topic bank with saved practice questions before a quiz starts.
- **Input:** A new bank's target and the questions/jobs already saved for that bank.
- **Process:** `plan_generation_jobs` requests the missing target, in chunks no larger than 20. The first target is 80 MCQs per bank with 26 Easy, 35 Moderate, and 19 Hard planned. When an unlocked unit page opens, `UnitDetail` posts to `prepare_unit_banks`; ready banks are reused. Incomplete banks queue or resume jobs, run sequentially per unit, and preserve committed batches. Stale running jobs can be returned to the queue after a configured lease. A job pauses on budget/rate/concurrency/provider conditions; reopening the unit can requeue paused/failed jobs. Invalid, exact-duplicate, and near-duplicate items are rejected; a top-up job can replace missing saves.
- **Output:** Saved and validated questions plus status/job records. A paused bank stays paused until a preparation action resumes it.
- **Sources:** `backend/services/bank_service.py` — `plan_generation_jobs`, `process_generation_jobs`, `validate_question`, `_store_question`, `_pause_job`; `backend/routes/topic_banks.py` — `_queue_unit_banks`, `prepare_unit_banks`; `frontend/src/pages/UnitDetail.jsx` — `UnitDetail`; `backend/services/llm_service.py` — `_reserve_request`, `generate_structured_json`.

### Step 6 — Choose and start Set 1 or Set 2

- **Purpose:** Create or resume one 25-question run within a 50-question unit assessment.
- **Input:** A selected set and the student's current unit progress.
- **Process:** The set card navigates to `LevelSetup`. Its Start button calls `POST /levels/<level_id>/runs`. Set 1 of a new assessment is blocked unless 50 eligible unseen MCQs are available, because both sets need 25 distinct questions. Set 2 is blocked until Set 1 is complete and needs 25 unseen questions. An active run is resumed. The run stores a 25-question count and joins a `UnitAssessment` row with a 50-question count.
- **Output:** Run ID and navigation to the quiz screen, or a clear not-ready/locked error.
- **Sources:** `frontend/src/pages/UnitDetail.jsx` — set-card click; `frontend/src/App.jsx` — `LevelSetup`, `startRun`; `backend/routes/levels.py` — `start_run`; `backend/services/level_service.py` — `assessment_state_for_level`.

### Step 7 — Select and show each question

- **Purpose:** Serve one eligible stored MCQ without repeating a question already seen by the student.
- **Input:** Current run, its answer count, saved questions across the unit's banks, and the user's question-history rows.
- **Process:** `serve_next` resumes an unanswered pending attempt if one exists. Otherwise `_choose_question` filters to unseen MCQs at difficulties 1–3, chooses the planned difficulty or nearest available one, and rotates through currently eligible banks. Set 1 prefers nonvisual questions and Set 2 prefers questions with saved visuals when such candidates exist. A random question within the chosen bank is selected. The attempt and `UserQuestionHistory` record are saved before the response is returned. The response omits the correct option and explanation until submission.
- **Output:** One question, options, topic name, difficulty label, timer, progress, and hint/XP balance.
- **Sources:** `backend/services/gameplay_service.py` — `_candidate_questions`, `_choose_question`, `_safe_question`, `serve_next`; `backend/routes/levels.py` — `next_question`; `frontend/src/pages/QuizScreen.jsx` — `loadNext`; `backend/models/user_question_history.py` — unique user/question record.

### Step 8 — Answer, time out, or request a hint

- **Purpose:** Save the student's response and explain the result.
- **Input:** An A–D answer, timeout, or request for the stored hint.
- **Process:** The timer comes from the server: Easy 120 seconds, Moderate 180 seconds, Hard 300 seconds. A timeout is saved as an outcome and counts as an answered question. On submission, the server checks the stored answer, increments progress, and awards XP only for a correct answer. Hints are served from the saved question, charged only once for that question, and limited to five per set.
- **Output:** Correct/incorrect/timeout feedback, correct answer and explanation after submission, updated score, and XP/hint data.
- **Sources:** `frontend/src/pages/QuizScreen.jsx` — countdown, `submit`, `showHint`; `backend/routes/levels.py` — `submit_attempt`, `timeout_attempt`, `get_attempt_hint`; `backend/services/gameplay_service.py` — `grade_attempt`, `grant_hint`, `difficulty_time_limit`.

### Step 9 — Handle a wrong answer and revision status

- **Purpose:** Record the result and provide a simple next-question adjustment/revision signal.
- **Input:** A saved wrong outcome for an attempt.
- **Process:** The next selection automatically looks for a lower-difficulty unseen question in the same bank as the immediately preceding wrong answer; it does not wait for a student choice. Separately, the rule-based Needs Revision flag counts distinct question IDs with wrong outcomes for that student and topic bank, across attempts. Five distinct questions trigger the flag. A repeated wrong answer to the same question does not increase that distinct count; a timeout does not count as wrong.
- **Output:** An easier follow-up when available, plus a Needs Revision label in the unit and analytics views.
- **Sources:** `backend/services/gameplay_service.py` — `_previous_wrong_attempt`, `_choose_question`; `backend/services/revision_service.py` — `incorrect_question_counts_by_topic`, `NEEDS_REVISION_THRESHOLD`; `backend/routes/subjects.py` — `_unit_data`.

### Step 10 — Score a set and combined assessment

- **Purpose:** Decide whether an individual set is complete and whether the whole unit assessment passes.
- **Input:** Saved attempt outcomes from Set 1 and Set 2.
- **Process:** Each set has 25 questions. A completed set's run status uses a 70% score threshold. This individual set status does not by itself determine unit completion; Set 2 can follow a failed Set 1. The combined 50-question assessment passes only when both sets are complete and at least 36 of 50 answers are correct. Thirty-five of 50 fails.
- **Output:** Saved run results and a combined assessment result.
- **Sources:** `backend/services/gameplay_service.py` — `finish_run`, `assessment_data`, `result_data`; `backend/routes/levels.py` — `start_run`; tests `test_combined_assessment_passes_at_exactly_36_of_50_and_unlocks_next_unit` and `test_exactly_35_of_50_does_not_pass_or_unlock_next_unit` in `backend/tests/test_subjects_syllabi.py`.

### Step 11 — Unlock the next unit

- **Purpose:** Keep later units closed until the combined prerequisite is passed.
- **Input:** Saved assessment status for the current and previous unit.
- **Process:** `unit_has_passed` accepts a passed combined assessment and preserves some historical passed progress. A later unit requires the previous unit to pass at the combined rule. Set 2, however, only requires Set 1 to be complete.
- **Output:** The next unit's level state changes from locked to unlocked after a qualifying pass.
- **Sources:** `backend/services/level_service.py` — `unit_has_passed`, `assessment_state_for_level`; `backend/services/gameplay_service.py` — `finish_run`; `backend/routes/topic_banks.py` — `prepare_unit_banks` checks previous-unit progress.

### Step 12 — View student and teacher analytics

- **Purpose:** Summarize saved performance for the student or for a teacher's selected subject.
- **Input:** Attempt, run, assessment, hint, revision, and tab-switch records.
- **Process:** Student routes filter to the authenticated student. Teacher routes require a teacher role and group records by subject/student/unit/subtopic. Teacher overview may also call the teacher-only ML services; these are separate estimates and clusters, not the Needs Revision rule.
- **Output:** Scores, question outcome rates, difficulty breakdowns, revision flags, hint/tab counts, and teacher risk/cluster summaries where enough data exists.
- **Sources:** `backend/routes/analytics.py` — `student_overview`, `teacher_overview`; `backend/services/student_analytics_service.py` — `student_analytics_overview`; `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; `backend/services/teacher_ml_service.py` — `teacher_ml_insights`.

## 6. Algorithms and exact parameters

1. **Question-bank target.** Each new topic bank targets **80 MCQs**: **26 Easy (1), 35 Moderate (2), 19 Hard (3)**. Generation jobs request the remaining amount in chunks of at most **20**. Source: `backend/services/bank_service.py` — `QUESTION_TARGET`, `DIFFICULTY_TARGETS`, `plan_generation_jobs`.
2. **Duplicate checking.** Normalize question text with Unicode NFKC normalization, lower/case-fold it, and keep word-like tokens. SHA-256 of that normalized text catches exact duplicates within a bank. `SequenceMatcher` ratio **>= 0.90** rejects near duplicates. Source: `backend/services/bank_service.py` — `normalize_question_text`, `question_content_hash`, `_is_near_duplicate`, `_store_question`.
3. **Set size and planned mix.** Each set has **25** questions. Planned slots: Easy at **1, 4, 8, 12, 16, 20, 24, 25** (8 total); Hard at **3, 7, 11, 15, 19, 23** (6 total); the other 11 slots are Moderate. Set 1 of a new assessment checks for 50 unseen questions; Set 2 checks for 25. Sources: `backend/services/gameplay_service.py` — `QUIZ_QUESTION_COUNT`, `_EASY_SLOTS`, `_HARD_SLOTS`; `backend/routes/levels.py` — `start_run`.
4. **Selecting a question.** Filter out IDs in the user's history and non-MCQs. Try the planned difficulty. If unavailable, choose the nearest available difficulty; if distances tie, choose the lower number/easier one. A preceding wrong answer can override this plan with an easier unseen question in that same bank. Otherwise rotate sorted eligible bank IDs using `answered_count % eligible_bank_count`, then randomly select from that bank. Set 1 prefers nonvisual and Set 2 visual candidates when present. No per-subtopic count is reserved. Source: `backend/services/gameplay_service.py` — `_candidate_questions`, `_choose_question`, `planned_difficulty_for_seq`.
5. **No-repeat rule.** At question service time, insert `(user_id, question_id, run_id)` into `user_question_history`; query unseen questions by excluding every history question for the user. The unique user/question constraint prevents a duplicate history row. Source: `backend/services/gameplay_service.py` — `serve_next`; `backend/models/user_question_history.py` — `UserQuestionHistory`.
6. **Pass mark.** A completed run's status uses **70%**. A new unit assessment passes only after both 25-question sets are complete and correct answers are **>=36 of 50**. Source: `backend/services/gameplay_service.py` — `finish_run`; `UNIT_ASSESSMENT_PASS_COUNT`.
7. **XP and hints.** A correct answer adds **10 XP** to the user, run, and active assessment. The first combined pass awards an additional **50 XP**. A hint costs **10 XP**, is charged once for a question, and the set allows at most **5** hints. A timeout or wrong answer awards no XP. Sources: `backend/services/gameplay_service.py` — `grade_attempt`, `finish_run`, `grant_hint`; `HINT_XP_COST`, `MAX_HINTS_PER_SET`.
8. **Question timer.** Easy: **120 seconds**; Moderate: **180 seconds**; Hard: **300 seconds**. Timer start and elapsed time are stored server-side; refresh returns the active question and remaining time. Source: `backend/services/gameplay_service.py` — `DIFFICULTY_TIME_LIMITS`, `difficulty_time_limit`, `serve_next`, `grade_attempt`.
9. **Needs Revision.** Count distinct question IDs with `outcome == "wrong"` for each student/topic bank. Flag at **5**; repeated misses on one ID count once; timeout is excluded. Source: `backend/services/revision_service.py` — `NEEDS_REVISION_THRESHOLD`, `incorrect_question_counts_by_topic`.
10. **Adaptive follow-up (rule-based).** After the immediately preceding attempt in the same run is wrong, choose an unseen question from the same topic bank at the highest difficulty strictly lower than the missed question, if one exists. It is automatic, lasts only for that next selection, and is not a student-confirmed Easy/Moderate mode. Source: `backend/services/gameplay_service.py` — `_previous_wrong_attempt`, `_choose_question`, `_is_adaptive_follow_up`.
11. **Tab-switch observation.** Frontend records a hidden/unfocused interval only when it lasts at least **3 seconds**. Events have increasing indices; server rejects durations below 3 or out-of-order indices and ignores already-recorded duplicates. It changes no score/status. Sources: `frontend/src/pages/QuizScreen.jsx` — visibility/focus effect; `backend/routes/levels.py` — `record_attempt_event`.
12. **AI request guard defaults in source.** `backend/config.py` defaults: **150 provider attempts per UTC day**, token budget **0 (disabled)**, **1** active call, at least **6 seconds** between calls, input limit **300,000 characters**, output limit **8,192 tokens**, **90,000 ms** timeout, and **1 additional retry** (up to 2 attempts) with base delay **2 seconds** and random jitter capped at 30 seconds. Token reservation estimates input as `ceil(prompt characters / 4)` plus the output-token limit. Environment values may override many defaults; their effective values are **UNVERIFIED** here. Sources: `backend/config.py`; `backend/services/llm_service.py` — `_reserve_request`, `generate_structured_json`.

**Quota-window note:** `_quota_window_start_utc` calculates a Pacific-time quota boundary and has DST tests, but `_reserve_request` currently counts local application calls using UTC midnight instead of calling that helper. Also, `backend/GEMINI_USAGE.md` documents a 15-request/4,096-output-token default while current `backend/config.py` sets 150/8,192. For a paper about current behavior, the executable config and reservation code are the evidence; this documentation mismatch should be resolved before publication. Sources: `backend/services/llm_service.py` — `_quota_window_start_utc`, `_reserve_request`; `backend/tests/test_question_generation_safety.py` — quota-boundary and budget tests; `backend/GEMINI_USAGE.md`.

## 7. Gemini models, prompts, response formats, and teacher ML

### Gemini model and prompts

`Config.GEMINI_MODEL` reads the `GEMINI_MODEL` setting and falls back in source to **`gemini-2.5-flash`** (`backend/config.py`). The current loaded application configuration resolved to **`gemini-3.1-flash-lite`** during this audit; that is the configured model name, not a credential. The database's `llm_call_log` contained 36 records for `gemini-3.1-flash-lite` and 17 for `gemini-3.8-flash` at the audit snapshot. The active value can change through environment configuration. Sources: `backend/config.py` — `Config.GEMINI_MODEL`; `backend/services/llm_service.py` — `_reserve_request`, `generate_structured_json`; SELECT-only aggregate of `llm_call_log`.

The syllabus prompt asks the model to identify numbered units and meaningful subtopics from the user's text and selected subject, and not to invent missing material. The question prompt asks for exactly the job's requested number of distinct, scenario-based interview MCQs, each at the requested level, with four different options, one correct option, explanation, and a hint that does not reveal the answer. Sources: `backend/services/prompts.py` — `syllabus_prompt`, `question_chunk_prompt`.

### Required JSON shapes

The backend requests JSON conforming to a schema and validates the result again before saving it. JSON below is a plain-language outline; `string`, `integer`, and `boolean` indicate value types.

**Syllabus-analysis response** (`SYLLABUS_SCHEMA`):

```json
{
  "subject_type": "coding or theory",
  "detected_language": "python, java, cpp, or null",
  "units": [
    {
      "unit_no": 1,
      "title": "string",
      "has_coding": false,
      "topics": ["string"]
    }
  ]
}
```

Source: `backend/services/prompts.py` — `SYLLABUS_SCHEMA`; `backend/routes/analysis.py` — `_validate_structure`.

**Question-generation response** (`QUESTION_CHUNK_SCHEMA`):

```json
{
  "questions": [
    {
      "q_type": "mcq",
      "difficulty": 1,
      "story": "string",
      "question_text": "string",
      "options": {"A": "string", "B": "string", "C": "string", "D": "string"},
      "correct_option": "A",
      "explanation": "string",
      "hint": "string",
      "visual_type": "none, data_structure, diagram, chart, table, gantt, or memory_blocks",
      "visual_data": {},
      "is_complex": false
    }
  ],
  "revision_notes": "string",
  "secret_clues": ["string"]
}
```

Optional schema properties include expected answer, code snippet, language, starter code, reference solution, and test cases. They do not turn on coding gameplay: current question validation requires `q_type == "mcq"`. The `revision_notes` and `secret_clues` fields are required in the response schema but no current generation service persists them to the bank. Sources: `backend/services/prompts.py` — `QUESTION_FIELDS`, `QUESTION_CHUNK_SCHEMA`; `backend/services/bank_service.py` — `validate_question`, `process_generation_jobs`.

### What the teacher `ml` section does

This section is machine learning because it fits models from saved past responses. It is separate from gameplay's rule-based easier follow-up and five-distinct-wrong rule.

- **Revision-risk estimate:** A scikit-learn pipeline uses `StandardScaler` (puts numeric inputs on comparable scales) and `LogisticRegression` (estimates the chance of a two-outcome event). The predicted event is reaching the existing five-distinct-wrong-question threshold within the next five questions. It needs at least **50 training snapshots** across **12 student-subtopic groups**, plus enough positive and negative groups (at least four of each class) for a grouped train/test split. A current student-topic needs at least **3 saved attempts** to get a prediction. Inadequate data is reported as unavailable rather than fabricated.
- **Risk inputs:** Prior attempt count (log-scaled), prior distinct wrong questions, wrong-plus-timeout rate, overall accuracy, Easy/Moderate/Hard accuracy, attempt counts by difficulty (log-scaled), mean response seconds, whether response time was observed, mean hints per question, and timeout rate. Sources: `backend/services/teacher_ml_service.py` — `FEATURE_NAMES`, `features_from_history`, `prepare_training_samples`, `_revision_risk_predictions`.
- **Evaluation:** Grouped 75/25 holdout by student-subtopic; the same student's subtopic group does not appear in both partitions. Reported metrics include accuracy, precision, recall, F1, ROC AUC, and Brier score. The code also uses group-fold fitting for out-of-group estimates. Source: `backend/services/teacher_ml_service.py` — `_grouped_holdout`, `_evaluation_metrics`, `_revision_risk_predictions`.
- **Performance patterns:** Standardized histories with at least **3 attempts** are eligible. At least **6 student-subtopic groups** and two distinct feature rows are needed; K-Means tries 2 through at most 3 clusters and selects the valid result with the highest silhouette score. Descriptions such as lower/higher observed accuracy are descriptive group labels, not diagnoses. Source: `backend/services/teacher_ml_service.py` — `_cluster_patterns`.
- **Library:** scikit-learn, plus NumPy for numeric arrays. Source: imports and model functions in `backend/services/teacher_ml_service.py`.

The rule-based “Needs Revision” label is still the five-distinct-wrong rule. ML estimates do not replace it. Source: `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; `backend/services/revision_service.py` — `NEEDS_REVISION_THRESHOLD`.

## 8. Analytics and calculation rules

All percentages use `round(numerator * 100 / denominator, 1)`; if the denominator is zero, the service returns `null` rather than zero. “Graded question attempts” in analytics include `correct`, `wrong`, and `timeout` outcomes, but exclude unanswered/pending and abandoned attempts. Sources: `_percent` and `GRADED_OUTCOMES` in `backend/services/student_analytics_service.py` and `backend/services/teacher_analytics_service.py`.

### Student analytics

| Metric | Calculation in code |
| --- | --- |
| Quiz attempts | Number of saved legacy quiz runs plus combined unit-assessment records returned to the student. One combined assessment is counted once, not once per set. |
| Passed / failed / in-progress quiz attempts | Count those status values among the saved run/assessment rows. |
| Average quiz score | Arithmetic mean of score percentages for rows whose status is passed or failed; in-progress rows are excluded. |
| Question attempts | Count saved attempts with correct, wrong, or timeout outcome. |
| Correct answers | Count attempts whose outcome is correct. |
| Accuracy | Correct answers divided by graded question attempts, including timeouts in the denominator. |
| XP earned | Sum saved `xp_earned` values for returned runs and assessments. This is earned XP, not the user's current total XP balance. |
| Needs Revision count | Number of distinct topic-bank IDs represented in the student's subtopic rows and meeting the five-distinct-wrong rule. |
| Hint usage | Sum of `Attempt.hints_viewed`. |
| Tab-switch count | Sum of saved `Attempt.tab_switch_count`; this is observational. |
| Average response time | Mean `time_taken_sec` among graded attempts with a recorded time. |
| Subtopic/difficulty breakdown | For each difficulty and subtopic, count attempts, correct, wrong, timeouts; accuracy is correct divided by attempts. Distinct wrong-question count uses unique question IDs. |
| Quiz history | Includes run/assessment status, score, correct/answered/question counts, set results, and saved timestamps. |

Source for all metrics: `backend/services/student_analytics_service.py` — `student_analytics_overview`; serialization also uses `backend/services/gameplay_service.py` — `assessment_data`.

### Teacher subject analytics

| Metric/group | Calculation in code |
| --- | --- |
| Processed syllabus count | Count subject syllabi with processed file status and completed analysis status. |
| Student count | Distinct relevant students with a processed syllabus or saved subject attempts. |
| Quiz attempts, passes, failures | Count serialized saved runs/combined assessments by status. |
| Average quiz score | Mean terminal (passed or failed) quiz score; active runs are excluded. |
| Question attempts, correct answers, accuracy | Count graded attempts and correct outcomes; accuracy = correct / graded attempts. |
| Needs Revision count | Number of flagged student-topic pairs, where each pair uses five distinct wrong question IDs. |
| Hint usage / tab switches | Sum saved hint-use and tab-switch fields across the subject's student attempts. |
| Student rows | The preceding quiz, outcome, score, revision, hint, and tab metrics calculated for each student. |
| Performance rows | Grouped by student, subject, unit, and topic bank; include outcome/difficulty counts, accuracy, distinct wrong IDs, revision state, quiz runs and scores, hints, tab switches, and available ML fields. |
| Class weakness groups | Group performance by unit/topic bank. Fewer than 2 students is labeled an individual gap. With 2 or more, accuracy below 70% is a common weakness; otherwise it is monitor. This label is a reporting rule, not a statistical test. |
| Unit failure rate | Failed terminal runs / (failed + passed terminal runs); null if there are no terminal runs. In-progress runs are excluded from the denominator. |
| LLM usage endpoint | Counts provider attempts, successes, failures, retries, model/feature totals, token fields, usage-quality labels and error categories; also reports current-day application budget usage. Date range is UTC and at most 90 days. It records only this backend's calls. |

Sources: `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; `backend/services/revision_service.py` — `teacher_needs_revision_rows`; `backend/routes/analytics.py` — `teacher_llm_usage`.

## 9. Security and fairness notes

- **Password storage:** Passwords are bcrypt hashes; the original password is not stored. Registration accepts 8–72 UTF-8 bytes and rejects public teacher-role registration. Source: `backend/routes/auth.py` — `register`, `login`.
- **Login/session:** JWT access tokens expire after eight hours. Protected routes resolve the user ID from the signed token and check the user's database role instead of trusting a role supplied by React. Source: `backend/config.py`; `backend/routes/common.py` — `current_student`, `current_teacher`.
- **Ownership:** Syllabus, unit, bank, level, run, and attempt endpoints check ownership/role before serving data. Sources: `backend/routes/syllabi.py`; `backend/routes/topic_banks.py` — `_owned_topic_bank`; `backend/routes/levels.py` — `_owned_level`, `_owned_active_attempt`.
- **Upload safety:** Allowed type, MIME, file signature, size, DOCX expanded size, sanitized filename, random server-side storage name, and path resolution are checked. Source: `backend/services/file_parser.py` — `validate_upload`; `backend/routes/syllabi.py` — `upload_syllabus`.
- **Answer secrecy:** The question response is made by `_safe_question`, which excludes `correct_option`, explanation, expected answer, and other private visual keys. The correct answer and explanation are returned only after submission. Source: `backend/services/gameplay_service.py` — `_safe_question`, `_safe_visual_data`, `grade_attempt`.
- **Duplicate and repeat protection:** Exact/near duplicate generated text is rejected within a bank; served question IDs are saved to user history and excluded in future selections. Sources: `backend/services/bank_service.py` — `_store_question`; `backend/services/gameplay_service.py` — `_candidate_questions`, `serve_next`.
- **Teacher data scope:** Teacher analytics are protected by teacher-role checks but are subject-wide, not limited to a teacher's assigned class; the models contain no class-assignment relation. Source: `backend/routes/analytics.py` — `teacher_overview`; `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; model inventory in Section 4.
- **Fairness limitation:** The fixed difficulty mix is only a plan. Fallbacks change the delivered level when content is missing, and selection does not guarantee questions from every subtopic. This is a code limitation, not evidence of unfair outcomes. Source: `backend/services/gameplay_service.py` — `_choose_question`.
- **Tab switches:** A long hidden/unfocused interval is measured, stored, and included in analytics. Code comments and tests state it does not affect the attempt or fail a run. Sources: `backend/routes/levels.py` — `record_attempt_event`; `backend/tests/test_subjects_syllabi.py` — tab-switch tests.

## 10. Tests and observed result

The full existing suite was run from `backend` with Python bytecode and pytest cache disabled. Each test module configures an in-memory SQLite database. Result: **116 passed, 0 failed, in 67.35 seconds**. This verifies the tested code paths in isolated test databases; it does not prove production-scale performance or classroom effectiveness.

| Test file | Main coverage |
| --- | --- |
| `backend/tests/test_auth.py` | Student registration/login, role restrictions, token access, and teacher provisioning/password handling. |
| `backend/tests/test_question_generation_safety.py` | Question validation, exact/near duplicate checks, AI request/token/concurrency limits, pacing/retry handling, and job pause/resume using controlled test doubles. |
| `backend/tests/test_subjects_syllabi.py` | Syllabus upload/parsing, analysis/generation route behaviors, question secrecy/history, difficulty/visual selection, XP/hints/timers, revision flags, combined scores/unlocks, student and teacher analytics. |
| `backend/tests/test_teacher_ml_service.py` | Past-only feature creation, grouped validation, Logistic Regression risk model, insufficient-history responses, K-Means, identical/empty data handling. |
| `backend/tests/test_unit_learning_flow.py` | Unit ownership/readiness, topic-bank reuse, queued and paused job behavior, and insufficient question counts. |

Sources: those test files and the captured pytest output: `116 passed in 67.35s`.

## 11. Current database snapshot (SELECT-only)

These are aggregate counts from the configured project database on **15 October 2026**. All reads were SELECT queries; no records or jobs were modified. Counts are a snapshot, not a representative study sample.

| Measure | Observed value | Method |
| --- | ---: | --- |
| Student accounts | 1 | `SELECT COUNT(*) FROM users WHERE role='student'`. |
| Teacher accounts | 1 | `SELECT COUNT(*) FROM users WHERE role='teacher'` (shown to clarify account total). |
| Graded question attempts | 150 | Outcomes correct + wrong + timeout in `attempts`. |
| Correct outcomes | 41 | Count where outcome is `correct`. |
| Wrong outcomes | 109 | Count where outcome is `wrong`. |
| Timeout outcomes | 0 | No timeout rows were returned by the grouped outcome query. |
| Observed accuracy | 27.3% | 41 correct / 150 graded attempts × 100, rounded to one decimal. |
| Saved MCQs, difficulty 1 / 2 / 3 | 130 / 175 / 95 | Grouped `questions` count by `difficulty`, filtered to `q_type='mcq'`; 400 total. |

### Unit ID 7 details

The SELECT-only query found Unit 7, **“Basics & Foundations”**, with five topics. Each bank was `ready`, had target 80, and had exactly **26 Easy, 35 Moderate, 19 Hard** MCQs (80 total). The five topics total **130 Easy, 175 Moderate, 95 Hard** (400 MCQs). The generation-job status aggregate returned **34 done jobs** for Unit 7 and no other status group. These stored counts do not by themselves prove which questions any student saw.

| Unit 7 subtopic | Bank status | Easy (1) | Moderate (2) | Hard (3) | Total |
| --- | --- | ---: | ---: | ---: | ---: |
| Time & Space Complexity | ready | 26 | 35 | 19 | 80 |
| Best, Worst, Average Case Analysis | ready | 26 | 35 | 19 | 80 |
| Asymptotic Analysis | ready | 26 | 35 | 19 | 80 |
| Recursion Basics | ready | 26 | 35 | 19 | 80 |
| Iteration vs Recursion | ready | 26 | 35 | 19 | 80 |
| **Unit 7 total** |  | **130** | **175** | **95** | **400** |

Source: SELECT-only aggregate queries over `users`, `attempts`, `questions`, `units`, `topics`, `topic_banks`, and `generation_jobs`; model definitions in `backend/models/*.py`. No student names, emails, credentials, question text, or secret values were selected or printed.

## 12. Honest limitations and supported future work

- Image OCR depends on a separately installed local Tesseract executable; PDF image-only pages are not OCR'd by `pdfplumber`. Sources: `backend/services/file_parser.py` — `extract_text`; OCR pending test in `backend/tests/test_subjects_syllabi.py`.
- Question generation currently accepts only MCQs even though question model fields include code-related question types. Coding answer execution is therefore not established by this repository. Sources: `backend/services/bank_service.py` — `validate_question`; `backend/routes/levels.py` — `submit_attempt`.
- The first set starts only when 50 unseen questions exist. Users with fewer eligible questions cannot take a smaller quiz through the current set route. Source: `backend/routes/levels.py` — `start_run`.
- Subtopic selection rotates among eligible banks but has no explicit allocation quota, and one set cannot cover more than 25 topics. Some subtopics may receive zero questions in a set. Source: `backend/services/gameplay_service.py` — `_choose_question`.
- The gameplay adaptive rule is immediate and automatic after one wrong answer. The model's five-distinct-wrong Needs Revision flag does not trigger a clickable change to Easy/Moderate-only mode. Sources: `backend/services/gameplay_service.py` — `_choose_question`; `backend/services/revision_service.py` — `NEEDS_REVISION_THRESHOLD`.
- Current XP is not shown on the LevelSetup start screen. The question screen shows current XP near hint controls, and results show saved earned/spent/balance values. Sources: `frontend/src/App.jsx` — `LevelSetup`, results component; `frontend/src/pages/QuizScreen.jsx` — question/hint display.
- Secret clues are schema/model artifacts without a save-and-reveal path; streak storage does not have update logic; no badge model or award flow is present. Sources: `backend/services/prompts.py`; `backend/models/topic_bank.py`; `backend/models/user.py`; model/service search.
- Teacher reports are subject-wide because teacher-to-class assignments are not represented in the models. Source: `backend/services/teacher_analytics_service.py` — `teacher_analytics_overview`; model inventory in Section 4.
- AI quota docs and code disagree on defaults, and the tested Pacific quota-boundary helper is not used by the current UTC reservation counter. Sources: Section 6 references.
- Test fixtures use in-memory SQLite. The checked-in runtime configuration targets MySQL. The tests do not demonstrate behavior under real multi-user production load. Sources: `backend/tests/*.py` — test configs; `backend/config.py`.
- The `ml` metrics summarize the model's internal held-out test split. They are not external validation, a controlled study, or evidence that the platform improves learning. Source: `backend/services/teacher_ml_service.py` — `_evaluation_metrics`, `_revision_risk_predictions`.

Reasonable future work supported by these gaps: add per-subtopic coverage tests and allocation rules; add a persisted, student-confirmed Easy/Moderate selection mode; display current XP before a set; finish coding-question evaluation before claiming coding gameplay; implement or remove unused clue/streak fields; align AI-budget documentation with executable defaults; and evaluate learning outcomes with a separately designed study.

## 13. Beginner glossary

1. **API:** A set of web addresses the browser uses to ask the backend for data or actions; for example, `POST /levels/<id>/runs` starts a set.
2. **Attempt:** One saved response to one served question; stored in `attempts`.
3. **Authentication:** Checking who a user is; SkillQuest uses login credentials and a JWT.
4. **Authorization:** Checking what a logged-in user may access; student and teacher routes have different checks.
5. **Bank/topic bank:** A saved collection of questions for a reusable topic.
6. **Chunk:** A small generation job; the current maximum request is 20 MCQs.
7. **Database migration:** A versioned instruction that changes database tables as the application changes.
8. **Difficulty fallback:** Choosing a nearby level when no unseen question exists at the planned level.
9. **Foreign key:** A column that points to a row in another table, such as `topics.unit_id` pointing to `units.id`.
10. **Gemini:** Google's model API used for structured syllabus analysis and MCQ generation.
11. **Hash:** A fixed-size value derived from text; SkillQuest uses SHA-256 to detect exact repeated question text.
12. **JWT:** A signed login token sent with protected browser requests.
13. **JSON:** A structured text format for API/model data, such as a question with options A–D.
14. **K-Means:** A machine-learning method that groups similar numeric performance histories.
15. **Logistic Regression:** A machine-learning method that estimates the chance of a two-outcome event; here, revision-risk progression.
16. **MCQ:** Multiple-choice question.
17. **OCR:** Optical character recognition; software that tries to read text in an image.
18. **ORM:** A tool that lets code work with database rows as Python objects; here, Flask-SQLAlchemy.
19. **Pacing limit:** A minimum wait between Gemini requests; the code default is six seconds.
20. **Rule-based:** A fixed condition, not a model trained from data; the five-distinct-wrong Needs Revision rule is rule-based.
21. **Schema:** The expected fields and types for data; Gemini responses are checked against JSON schemas.
22. **Subtopic:** A topic listed inside a unit; it points to a topic bank.
23. **Timeout:** An unanswered question whose server timer expired; it counts as an answered question but not as a wrong question for Needs Revision.
24. **Train/test split:** Dividing historical examples so a model can be fit on one part and checked on another.
25. **UTC:** Coordinated Universal Time; the current request-budget counter uses UTC midnight boundaries.

Sources: definitions reflect this project's code, particularly `backend/services/gameplay_service.py`, `backend/services/revision_service.py`, `backend/services/teacher_ml_service.py`, `backend/services/llm_service.py`, and `backend/models/*.py`.

## 14. Twenty likely viva questions and short answers

1. **What problem does SkillQuest address?** It organizes practice questions from topics extracted from a student's syllabus. It does not yet prove improved learning.
2. **What does a student upload?** PDF, DOCX, TXT, JPG/JPEG/PNG, or typed text; the backend validates and extracts text locally.
3. **Does upload immediately call Gemini?** No. Syllabus analysis is a separate student action after text extraction.
4. **What does Gemini return for a syllabus?** Structured subject type, language, units, and topic names, which the backend validates.
5. **What is a topic bank?** A reusable group of saved MCQs associated with a topic identity.
6. **How many questions does one bank target?** 80: 26 Easy, 35 Moderate, and 19 Hard.
7. **How many questions are in one quiz set?** 25. A combined unit assessment has two sets, 50 questions total.
8. **How are questions chosen?** The backend chooses unseen saved questions in sequence according to a fixed difficulty plan, then falls back to a nearby available level.
9. **Can questions repeat for the same student?** A served question is put in user history and excluded from later selections.
10. **Does every subtopic appear in each set?** No. There is rotation but no per-subtopic quota, and a set has only 25 questions.
11. **What is the unit pass rule?** Both sets must be complete and at least 36 of 50 answers must be correct.
12. **What happens after one wrong answer?** The next question may automatically be an easier unseen one from the same subtopic; the student is not asked first.
13. **How is Needs Revision decided?** Five distinct question IDs for a topic bank must have wrong outcomes; it is a rule, not an ML prediction.
14. **How is XP earned?** A correct answer awards 10 XP; the first combined assessment pass adds 50 bonus XP.
15. **How much does a hint cost?** 10 XP, with at most five hints per set and one charge per question.
16. **What are the timers?** 120 seconds Easy, 180 Moderate, and 300 Hard; the server preserves remaining time across refresh.
17. **Does leaving the tab fail the quiz?** No. A hidden/unfocused interval of at least three seconds is recorded for analytics only.
18. **What ML does the teacher dashboard use?** Scikit-learn Logistic Regression for revision-risk estimates and K-Means for descriptive performance groups; both report insufficient data when needed.
19. **How many tests passed?** The existing suite reported 116 passed and 0 failed; test fixtures use in-memory SQLite.
20. **What were the live database results at audit time?** One student account, 150 graded question attempts, 41 correct (27.3%), and 400 saved MCQs split 130/175/95 across difficulties 1/2/3.

Sources for the answers: Sections 1–12 of this document and their linked source functions; test result in Section 10; SELECT-only snapshot in Section 11.

## 15. Suggested mapping from project evidence to a research paper

| Paper section | Suitable facts from this project | Caution |
| --- | --- | --- |
| Abstract | The syllabus-to-topic-to-saved-MCQ workflow and the current test/database snapshot. | Do not claim learning gains without a learning-outcome study. |
| Introduction | The motivation for connecting a learner's syllabus to practice; describe it as the project's aim. | A motivation is not proof that the problem was solved for all learners. |
| Literature Review | External research on personalized learning, retrieval practice, question generation, analytics, and adaptive systems. | **UNVERIFIED by this repository:** the code contains no literature review or cited research sources. Conduct a separate scholarly search. |
| Methodology | Upload/parsing, structured Gemini output, validation, question-bank preparation, quiz selection, scoring, and analytics procedures described in Sections 5–8. | State exact rules and constraints; do not label the fixed rule-based adaptation as ML. |
| System Design | Section 3 architecture, Section 4 model-derived database tables, and the Mermaid diagrams. | Distinguish declared design from measured deployment behavior. |
| Implementation | Flask/React stack, security, endpoints, data models, prompts, generation guards, and quiz behavior. | Package versions in this file are local snapshots; requirements declare ranges. |
| Results | 116 passing tests and the SELECT-only database snapshot in Sections 10–11. | This is software verification and descriptive usage data, not a controlled educational experiment. The database sample is one student. |
| Limitations | Section 12: OCR dependency, MCQ-only gameplay, coverage, adaptation, teacher scope, quota documentation mismatch, and lack of outcome validation. | Include only limitations relevant to the paper's specific claims. |
| Conclusion | Summarize what is implemented and what the current evidence shows. | Do not state that SkillQuest improves learning unless a separate study supports that conclusion. |
