# SkillQuest: Build Specification for Cursor AI (v3 — Quiz A/B MCQ design)

> **How to use:** Keep this file in the project root as `SKILLQUEST_SPEC.md`. Also create `.cursor/rules/skillquest-sync.mdc` (content is in the separate rules file given with this spec). Then tell Cursor: *"Read SKILLQUEST_SPEC.md fully. Follow it exactly. Build one phase at a time (Section 15). After each phase, stop and tell me how to run and test it."*

---

## 0. Rules for the AI (read first)

1. Build **exactly** what is written here. If something is unclear, pick the simplest option, leave a `TODO:` comment, and continue. Do not stop to ask.
2. Build in the **phases in Section 15**, in order. Confirm each phase runs before the next.
3. **DB <-> UI SYNC RULE (most important, see Section 3):** whenever any UI field, page, API response or feature changes, the database models, migration, `schema.sql`, seed data, API and `docs/DB_UI_MAP.md` must be updated **in the same task**. Never leave them out of sync. The user may forget to ask, so do it automatically.
4. Never hardcode secrets. Use `.env` and provide `.env.example`.
5. Every API returns `{ "success": true/false, "data": ..., "message": "..." }`.
6. Keep code simple and commented. This is a college project and the student must explain every file in the viva.
7. After each phase, tell me: (a) files created/changed, (b) exact commands to run, (c) how to test.
8. Gameplay must work without Gemini after real questions are saved. Synthetic demo questions or accounts must be confined to an isolated non-production database; never auto-seed them into a real MySQL database.
9. Never place the real Gemini API key in source files, frontend code, documentation, seed data or Git. Keep it only in local backend environment configuration.

---

## 1. Project Overview

**Name:** SkillQuest, a Gamified, Story-Driven Adaptive Learning Platform

**Idea:** A student uploads a syllabus. AI extracts units and topics. For every **new subtopic**, an optional Gemini job creates a bank of saved four-option MCQs, which are reused. Every unit requires two 25-question sets, Set 1 (Quiz A) and Set 2 (Quiz B), in one assessment. Both use a mixed-difficulty plan and adaptive question selection. Coding subjects use MCQs about code output, debugging, tracing and programming logic; they never open a code editor or create a separate code quiz. The next unit unlocks only after both sets are completed with at least 36/50 combined correct answers; earlier passed progress is grandfathered. The system records responses, XP-powered hints and tab switches, helps students recover with easier unseen questions, marks subtopics needing revision, and provides evidence-based analytics.

**Focus subjects:** interview-relevant subjects. Examples: Data Structures, Java, Python, C++, Operating Systems, DBMS, Computer Networks. Some are theory-only (e.g. OS), some are coding.

**Research gap it fills** (from the project's literature review): existing quiz apps use static admin-made question banks, lack syllabus ingestion, lack adaptive difficulty, lack explainable performance feedback. SkillQuest integrates syllabus-based AI question generation, story-driven questions, adaptive difficulty, gamification and analytics in one platform.

---

## 2. Tech Stack (fixed, do not change)

| Layer | Choice |
|---|---|
| Frontend | React (Vite, JavaScript) + React Router + Axios + Tailwind CSS + Recharts + framer-motion (animations) + canvas-confetti + mermaid (diagrams) |
| Backend | Python Flask + Flask-CORS + Flask-JWT-Extended + SQLAlchemy + **Flask-Migrate (Alembic)** + PyMySQL + bcrypt |
| Database | MySQL 8 |
| AI | **Google Gemini API (free tier)** via the `google-genai` Python SDK. JSON output mode (`response_mime_type="application/json"` with a schema). Model name comes from `.env` (`GEMINI_MODEL`), key from `GEMINI_API_KEY`. Only `backend/services/llm_service.py` talks to Gemini. |
| File parsing | `pdfplumber` (PDF), plain read (txt), `pytesseract` + `Pillow` (image OCR) |
| Auth | JWT + bcrypt |

---

## 3. DB <-> UI Sync Rule (mandatory)

**Single source of truth = SQLAlchemy models in `backend/models/`.** Use Flask-Migrate for every schema change.

**Whenever anything changes on the UI or in the API (new field, new page, new option, renamed label that maps to data), do ALL of these in the same task:**
1. Update/add the SQLAlchemy model.
2. Generate a migration: `flask db migrate -m "<message>"` then `flask db upgrade`.
3. Regenerate `database/schema.sql` by running `python scripts/export_schema.py` (this script must exist).
4. Update `database/seed.sql` / `backend/seed.py` so demo data still loads.
5. Update the API route + serializer.
6. Update the frontend page/form/service.
7. Update `docs/DB_UI_MAP.md` (a table: **UI screen -> field -> API endpoint -> table.column**).
8. Append a line to `docs/SCHEMA_CHANGELOG.md` (date, what changed, why).

**Safety net (build in Phase 1):**
- `scripts/check_sync.py`: fails with a clear message if the DB is behind the models (`Run: flask db upgrade`) or if a model column is missing in the DB.
- The Flask app runs this check at startup and prints a visible warning if out of sync.
- `README.md` has a "Changing the UI? Read this" section repeating the 8 steps.

---

## 4. Roles

- **student:** uploads syllabus, plays levels, sees own analytics.
- **teacher:** sees aggregated analytics; cannot play. Created by the seed script.

---

## 5. Key Concepts (use these exact meanings)

- **Subject:** e.g. "Data Structures". Has a type: `coding` or `theory`. Coding subjects have a `language` (python / java / cpp).
- **Unit:** part of a subject. Has `has_coding` (true/false) as subject-content metadata. It never changes quiz type or exposes code-editor UI.
- **Topic:** part of a unit. Each topic is linked to a **topic bank** (global, shared by all students).
- **Topic bank:** target 80 saved questions for one subtopic. Banks are global reusable assets keyed by subject, topic, language and content mode. Students with the same topic key reuse the saved bank and its questions instead of generating another copy. Deleting one student's syllabus removes that student's syllabus tree and learning history, but never deletes shared topic banks, questions or generation jobs.
- **Unit assessment:** one required assessment made of Set 1 and Set 2, each exactly 25 MCQs and shown to students as Quiz A and Quiz B.
- **Run:** one student's attempt at one 25-question set within a unit assessment. The two runs share one parent assessment and one question-history pool.
- **Subtopic:** the topic-bank-backed learning area used for question selection and revision tracking.
- **Difficulty:** Easy, Moderate or Hard. Both quizzes use a mixed plan; students do not choose a single-difficulty mode.
- **Needs Revision:** a subtopic state reached after five wrong answers on distinct questions from that subtopic across the student's attempts.

### 5.1 Required two-set assessment per unit
- Every unit displays **Set 1 (Quiz A)** and **Set 2 (Quiz B)**. Both sets are required for a new assessment; finishing Set 1 unlocks Set 2 regardless of Set 1's score.
- Each set contains exactly 25 four-option MCQs, regardless of subject type or unit `has_coding` value. Set 1 uses standard MCQs; Set 2 emphasizes visual and applied MCQs when saved question data includes a supported visual. No visuals or questions are fabricated when the bank does not contain them.
- Each set has its own descriptive score and completion outcome. A set-level pass alone never completes the unit or unlocks the next unit.
- The combined assessment passes only when both sets are completed and the combined score is **strictly greater than 35/50**, which means at least **36 correct answers**. Exactly 35/50 (70%) fails.
- Set 1 and Set 2, including later retries, share the student's no-repeat history. Starting a fresh assessment requires 50 eligible unseen saved MCQs; starting Set 2 requires 25 eligible unseen MCQs. If a bank runs out during a set, preserve its attempts and history and do not pass on a partial denominator.
- A failed combined assessment remains in history. A retry is a fresh Set 1 + Set 2 pair and uses only eligible questions the student has never seen.
- Existing passed progress from the previous single-quiz design remains grandfathered and does not get re-locked. The combined rule governs assessments created after this change.

### 5.2 Question count, scoring and timers
- Every set run contains exactly **25 questions**; students do not select the run size or a single-difficulty mode. Each set targets 8 Easy, 11 Moderate and 6 Hard questions; adaptive selection may adjust the delivered mix.
- Score the unit assessment across all 50 questions. Set scores remain visible, but only the combined >=36 correct rule unlocks the next unit.
- Difficulty timers are Easy 120 seconds, Moderate 180 seconds and Hard 300 seconds. The server validates expiry from the saved attempt start time. Refreshing or reconnecting resumes the remaining wall-clock time; it does not restart the timer.
- When a bank is exhausted early, preserve the partial attempt and score it against the fixed set size. It cannot pass using a reduced denominator.

---

## 6. Main User Flow

```
Register/Login
 -> Dashboard (subjects, XP, streak, badges)
 -> Add subject -> upload syllabus (PDF / text / image)
 -> AI extracts Units -> Topics + has_coding per unit (student can edit)
    (coding subject: student picks language Python/Java/C++)
 -> New topics get question banks generated in background (progress shown)
 -> Unit page -> required Set 1 and Set 2 (25 MCQs each; Set 2 opens after Set 1 is completed)
 -> Start Set 1 with its fixed mixed-difficulty target plan
 -> Play: one question at a time with timer and optional stored hint
      - after a wrong answer, prioritize an unseen easier MCQ from the same subtopic
      - if correct on the easier question, resume the planned mixed selection
      - if still wrong, continue learning in that subtopic while unseen questions remain
 -> Set 1 ends: show its score and open Set 2; do not unlock the next unit
 -> Set 2 ends: combined score shown; >=36/50 passes and unlocks the next unit
                <=35/50 -> preserve history and offer a fresh assessment when 50 unseen questions are available
 -> Student and teacher reports show subtopic accuracy by difficulty and supporting attempts
```

---

## 7. Gemini Usage: Strictly Minimal (free tier friendly)

**Golden rule: Gemini is optional and is never required for gameplay.** It may be used only for syllabus analysis and creating a new subtopic bank. Gameplay, analytics, easier alternatives and hints never call Gemini. Keep the real API key only in local backend environment configuration; never put it in source, frontend code, documentation, seeds or Git.

### 7.1 Topic bank generation
- Topic bank key: `topic_key` = lowercase slug of `subject::subtopic::language-or-none::mcq` (e.g. `data-structures::stack::java::mcq`).
- When a topic is added: look up `topic_banks` by `topic_key`.
  - Found with status `ready` -> **reuse, make zero Gemini calls.**
  - Found with status `generating` -> just show progress.
  - If a generation job is paused for the daily budget or rate limiting, show its paused state and resume the same job when eligible; do not enqueue a duplicate job.
  - Not found or `failed` -> create/resume it and queue generation.
- **Target = 80 MCQs per subtopic**, for theory and coding subjects alike. Every question has four distinct options A-D, one correct option, a clear explanation, a stored hint, and Easy/Moderate/Hard difficulty. Coding-related MCQs may ask students to reason about output, debugging, tracing or programming logic. There is no separate code-editor question type.
- The target bank distribution is 26 Easy, 35 Moderate and 19 Hard. Each Quiz A/B run has 25 slots with a baseline target distribution of 8 Easy, 11 Moderate and 6 Hard; adaptive learning may change the delivered distribution.
- **Generate in chunks of at most 20 questions per Gemini call.** A chunk may contain one difficulty or a bounded difficulty mix. Validate and save each successful chunk immediately so partial progress is never lost.
- Store hints on individual question records. Hints and easier alternatives come only from saved bank data and never make a Gemini call.
- Run generation in a **background worker thread** using the `generation_jobs` table (resumable after restart).
- **Rate-limit and budget safety:** configure a conservative application-side daily request budget (`LLM_DAILY_REQUEST_BUDGET`, default 15 attempted Gemini requests per quota day) and a minimum gap between requests (`LLM_MIN_SECONDS_BETWEEN_CALLS`, default 6). Count every attempted request, including failures, from persistent `llm_call_log` entries. Gemini API RPD quotas reset at midnight Pacific Time; calculate the local budget window on that basis. This application budget is not a live reading of Google's project-wide usage, which can also be consumed by other clients. On budget exhaustion or sustained 429/5xx responses, pause safely without losing completed chunks; remaining work must be resumable. Use bounded exponential backoff (at most 5 attempts total). Never crash the app or spin on paused jobs.
- Log every call in `llm_call_log` (purpose, ok, tokens, error) so usage can be monitored.
- **Validation before saving each question:** valid JSON; `q_type` is `mcq`; exactly four distinct, non-empty options A-D; `correct_option` in A-D; non-empty explanation and hint; difficulty is valid. Reject malformed or duplicate items. If a chunk saves fewer than requested, queue one top-up chunk (once).
- **De-duplicate before saving:** compute `content_hash` as SHA-256 of normalized question text and enforce uniqueness per topic bank. Also compare wording locally for near-duplicates; never make an additional Gemini call solely to detect duplicates. If duplicate rejection leaves a short batch, request replacements only when needed, subject to the daily request budget, pacing and resumable job rules. Save each successful validated batch and reuse existing banks.
- Quiz A/B become playable when enough unseen MCQs exist for a 25-question run and adaptive follow-ups; remaining chunks continue in the background. Show per-subtopic preparation progress in the UI.
- Any manual teacher regeneration remains budget-limited, logged, resumable, and must not create duplicate questions.

### 7.2 Syllabus -> structure (1 call per syllabus)
Output:
```json
{"subject": "string",
 "subject_type": "coding|theory",
 "detected_language": "python|java|cpp|null",
 "units": [{"unit_no": 1, "title": "string", "has_coding": true,
            "topics": ["string"]}]}
```
`has_coding` is true only if the unit clearly involves programming/algorithms/implementation.

### 7.3 Question JSON (each item in a chunk)
```json
{
 "q_type": "mcq",
 "difficulty": 1,
 "story": "2-4 sentence real-world scenario (optional when not useful)",
 "question_text": "string",
 "options": {"A": "", "B": "", "C": "", "D": ""},
 "correct_option": "A",
 "explanation": "why the answer is correct",
 "hint": "stored clue that does not reveal the correct option",
 "visual_type": "none|data_structure|diagram|chart|table|gantt|memory_blocks",
 "visual_data": {},
 "is_complex": false
}
```
Prompt rules (put in `prompts.py`):
- Test **application and logic**, not definition recall. MCQs are story-driven scenarios.
- Exactly one correct option; the story, code snippet or visual must not give the answer away.
- Interview-style: the kind of question asked in campus/tech interviews.
- Include a `visual` for roughly **30-40% of MCQs**, only where it naturally helps (see Section 10). Otherwise `visual_type = "none"`.
- Do not repeat questions in the same chunk.
- Output **only** JSON matching the schema.

---

## 8. Question Selection: No Repeats + Adaptive Learning + Needs Revision

### 8.1 Never repeat a question for a student
- Table `user_question_history` has `UNIQUE(user_id, question_id)`. A question is inserted the moment it is served.
- The selector always filters `question_id NOT IN (history for this user)`.
- If a needed difficulty is exhausted, borrow from the adjacent difficulty (closest first). If the whole topic bank is exhausted for that student, skip that topic; if all topics of the unit are exhausted, end the run early and show "You've completed every question in this unit" (teacher can generate more).
- Quiz A, Quiz B and all retries share the student's history. Each question is recorded when served and cannot be served again to that student.

### 8.2 Planned mixed difficulty
Each 25-question set starts with a target plan of 8 Easy, 11 Moderate and 6 Hard questions. This is a target, not a constraint that overrides adaptive learning. Track planned difficulty separately from delivered difficulty so an adaptive easier question does not silently erase its planned slot. Borrow from the nearest available difficulty only when no unseen question exists at the planned difficulty. There is no single-difficulty selection mode.

### 8.3 Wrong-answer adaptation and revision state
- Every delivered question, including an adaptive follow-up, consumes one of the set's 25 slots; adaptation substitutes for a planned selection and never extends the set length.
- After a wrong answer, prioritize a different, unseen MCQ from the same subtopic at an easier difficulty, where available.
- If the student answers that easier question correctly, resume the planned mixed selection.
- If it is wrong, continue selecting unseen questions from that same subtopic while available, prioritizing further easier questions. Never repeat an item.
- After five wrong answers on distinct questions from the same subtopic across all of that student's attempts, mark the subtopic **Needs Revision**. Do not automatically fail the quiz or unit because of this state.
- Preserve question, subtopic, delivered difficulty, correctness, hint usage, tab-switch count and response time for each attempt so student and teacher views can show evidence and accuracy by difficulty.

### 8.4 Topic choice and availability
Use each question's topic-bank link as its subtopic identity. Adaptive follow-ups prioritize the just-missed subtopic; otherwise select across that unit's subtopics according to the planned mix. If unseen questions run out before 25 are served, end the set early, report exhaustion, and score against the full 25-question set rather than a partial denominator.

---

## 9. MCQ gameplay safety and hints

- Every gameplay item is an MCQ with options A, B, C and D, including programming-related questions. A code snippet may appear as question content, but no code editor, typed-code answer, hidden test case or separate code quiz exists.
- Compare the submitted option on the server. Before submission, responses must exclude `correct_option`, answer explanations, and any answer-bearing private metadata. After submission, return correctness and explanation.
- Hints come only from the selected question's stored `hint`; a non-empty hint costs 10 XP, is charged once per question, and each set allows up to five hints. Deduct XP only after successfully granting the stored hint. Expose balance and remaining count. Gameplay and hint routes never call Gemini.
- Easy, Moderate and Hard questions use 120, 180 and 300 second timers. Validate expiry on the server from `attempts.started_at`; refresh resumes remaining time instead of resetting it.
- Track response time on the attempt. Record tab-switch events/counts for analytics, but tab switches alone never fail, abandon or lower the score of a quiz.
- A wrong answer is still an ordinary wrong answer for scoring. Adaptive same-subtopic follow-ups are extra learning selections governed by Section 8; they do not create a quiz failure state on their own.

---

## 10. Visuals and Game Feel (some in every quiz, not overdone)

**Visual data** is stored in `questions.visual_type` + `visual_data` (JSON) and drawn by React components in `frontend/src/components/visuals/`. No AI image generation.

| visual_type | visual_data shape | Rendered as |
|---|---|---|
| `data_structure` | `{structure: "array\|stack\|queue\|linked_list\|bst\|graph", values/nodes/edges, highlight: [], steps?: [...]}` | SVG boxes/arrows; if `steps` exist, a small Play/Next button animates the operations |
| `diagram` | `{mermaid: "graph TD; A-->B"}` | mermaid (wrap in try/catch; hide on error) |
| `chart` | `{kind: "bar\|line\|pie", labels: [], values: [], title}` | Recharts |
| `table` | `{headers: [], rows: [[]]}` | styled table |
| `gantt` | `{processes: [{name, start, end}]}` | OS CPU-scheduling Gantt chart |
| `memory_blocks` | `{blocks: [{label, size, status}]}` | OS memory allocation blocks |

**If `visual_data` is invalid or a renderer throws, show the question without the visual. Never crash.**

**Animations / game feel (framer-motion, canvas-confetti):**
- Animated unit map: required Set 1/Set 2 are shown together; Set 2 unlocks after Set 1 finishes, and the next unit unlocks only after the combined pass.
- Correct answer: green pulse. Wrong answer: gentle shake. Show assessment XP only when awarded after a combined pass; hint costs update the balance.
- Combined assessment pass: confetti and clear unit-completion status. Progress bar across each 25-question set.
- Timer: circular countdown, turns red in the last 20%.
- Keep it light and fast; no heavy assets.

---

## 11. Behaviour Tracking and Stop-Reason Detection

The currently implemented `tab_switch` event goes to `POST /api/attempts/<id>/events` for the active attempt. It increments only `attempts.tab_switch_count`. Other play-screen events below remain planned for a future behavior-tracking phase:

`question_started`, `tab_hidden`/`tab_visible` (with duration), `window_blur`/`window_focus`, `idle_start`/`idle_end` (30 s no input), `hint_viewed`, `question_abandoned`.

- A `tab_hidden` shorter than **3 s** is ignored (accidental).
- Tab switching is recorded for evidence and analytics only. It must never automatically fail or abandon a quiz.
- On timeout/abandon, `behavior_service.py` labels `attempts.stop_reason`:
  - `distracted`: 2+ valid tab switches, or hidden time >= 25% of time spent
  - `bored`: idle time >= 40% of time spent with no tab switches, and the question is easy or the student's recent accuracy is high
  - `too_time_consuming`: student active, used >= 90% of the time limit, or the question is complex/hard
  - `unknown`: none of the above
- Analytics show these labels with a plain-English explanation.

---

## 11.1 Teacher ML analytics

- Teacher overview may use scikit-learn Logistic Regression to estimate the probability that a student-subtopic history will reach the existing five-distinct-wrong-question Needs Revision threshold within the next five questions.
- Build each training snapshot from attempts strictly before its prediction point. Label it only from subsequent attempts; exclude right-censored negative examples that do not have a full five-question horizon. Use actual student history only.
- Split evaluation data by student-subtopic group so one group's snapshots cannot appear in both train and test. Report accuracy, precision, recall, F1, ROC AUC and Brier score only when a valid grouped split with both target classes is available. Otherwise return insufficient_data_to_train with a clear explanation. Do not describe a model as accurate without evaluation evidence.
- Use predict_proba from Logistic Regression for the probability. Display bands are Low (<35%), Moderate (35-64.9%) and High (65%+); these are presentation thresholds, not validated decision cutoffs. Prediction and rule-based Needs Revision remain separate.
- Current minimums are 50 labeled snapshots across 12 student-subtopic groups, with at least four positive and four negative groups. K-Means requires six histories with at least three attempts each and at least two distinct feature vectors.
- Use scaled numerical attempt features for scikit-learn K-Means: overall and difficulty-specific accuracy, response time, hint use, timeouts and attempt volume. Require enough non-identical student-subtopic histories, select a valid cluster count using silhouette score, and handle empty/identical data without inventing assignments.
- Cluster labels and explanations describe observed patterns only. They are not diagnoses or fixed student types. Tab-switch counts are not used as proof of cheating.
- Cache calculations in process while the underlying attempt-data fingerprint is unchanged. ML runs only in teacher analytics, never during gameplay, and does not call Gemini. No new tables are required because features are derived from existing attempts, questions, level_runs and syllabus ownership relationships.

---

## 12. XP, Streaks, Badges

- Award XP once when a new combined unit assessment passes: `10 x combined correct answers`, plus 50 XP for the first passed assessment of that unit. Failed or partial assessments award no completion XP. Existing historical XP is preserved.
- A stored hint costs 10 XP, is charged only when a non-empty hint is successfully granted, and is granted at most once per question. Limit each 25-question set to five hints; expose the remaining hint count and XP balance. If XP is insufficient, do not expose the hint or deduct XP.
- Streak = consecutive days with at least one completed question.
- Seed badges: First Quiz, 3-Day Streak, Unit Complete, Speedster (10 answers under 30% of time limit in one run), Comeback (pass a quiz after a failed attempt).
- Unlock the next unit only after both sets are complete and the combined score is at least 36/50. Preserve any unit progress already passed under the previous single-quiz rule.

---

## 13. MySQL Schema (Cursor must create these as SQLAlchemy models + migrations, and export to `database/schema.sql`)

```sql
CREATE DATABASE IF NOT EXISTS skillquest CHARACTER SET utf8mb4;
USE skillquest;

CREATE TABLE users (
  id INT AUTO_INCREMENT PRIMARY KEY,
  name VARCHAR(100) NOT NULL,
  email VARCHAR(150) NOT NULL UNIQUE,
  password_hash VARCHAR(255) NOT NULL,
  role ENUM('student','teacher') NOT NULL DEFAULT 'student',
  total_xp INT NOT NULL DEFAULT 0,
  current_streak INT NOT NULL DEFAULT 0,
  last_active_date DATE NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE subjects (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  name VARCHAR(150) NOT NULL,
  domain VARCHAR(100) NULL,
  subject_type ENUM('coding','theory') NOT NULL DEFAULT 'theory',
  language ENUM('python','java','cpp') NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE syllabi (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  file_name VARCHAR(255),
  file_type ENUM('pdf','text','image') NOT NULL,
  extracted_text LONGTEXT,
  status ENUM('uploaded','processed','failed') DEFAULT 'uploaded',
  uploaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);

CREATE TABLE topic_banks (
  id INT AUTO_INCREMENT PRIMARY KEY,
  topic_key VARCHAR(255) NOT NULL UNIQUE,
  name VARCHAR(255) NOT NULL,
  category VARCHAR(150) NULL,
  language ENUM('python','java','cpp') NULL,
  has_coding BOOLEAN NOT NULL DEFAULT FALSE,
  status ENUM('pending','generating','paused','ready','failed') NOT NULL DEFAULT 'pending',
  target_count INT NOT NULL DEFAULT 80,
  generated_count INT NOT NULL DEFAULT 0,
  revision_notes TEXT NULL,
  last_error TEXT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);

CREATE TABLE units (
  id INT AUTO_INCREMENT PRIMARY KEY,
  subject_id INT NOT NULL,
  unit_no INT NOT NULL,
  title VARCHAR(255) NOT NULL,
  has_coding BOOLEAN NOT NULL DEFAULT FALSE,
  FOREIGN KEY (subject_id) REFERENCES subjects(id) ON DELETE CASCADE
);

CREATE TABLE topics (
  id INT AUTO_INCREMENT PRIMARY KEY,
  unit_id INT NOT NULL,
  name VARCHAR(255) NOT NULL,
  topic_bank_id INT NOT NULL,
  FOREIGN KEY (unit_id) REFERENCES units(id) ON DELETE CASCADE,
  FOREIGN KEY (topic_bank_id) REFERENCES topic_banks(id)
);

CREATE TABLE generation_jobs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  topic_bank_id INT NOT NULL,
  chunk_no INT NOT NULL,
  type_group ENUM('mcq') NOT NULL,
  difficulty TINYINT NOT NULL CHECK (difficulty IN (1,2,3)),
  requested_count INT NOT NULL,
  saved_count INT NOT NULL DEFAULT 0,
  status ENUM('queued','running','paused','done','failed') NOT NULL DEFAULT 'queued',
  retry_count INT NOT NULL DEFAULT 0,
  error TEXT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  finished_at TIMESTAMP NULL,
  FOREIGN KEY (topic_bank_id) REFERENCES topic_banks(id) ON DELETE CASCADE
);

CREATE TABLE llm_call_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  purpose ENUM('syllabus','questions') NOT NULL,
  model VARCHAR(80),
  ok BOOLEAN NOT NULL,
  http_status INT NULL,
  prompt_tokens INT NULL,
  output_tokens INT NULL,
  error TEXT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE questions (
  id INT AUTO_INCREMENT PRIMARY KEY,
  topic_bank_id INT NOT NULL,
  q_type ENUM('mcq') NOT NULL,
  difficulty TINYINT NOT NULL CHECK (difficulty IN (1,2,3)),
  story TEXT NULL,
  question_text TEXT NOT NULL,
  options JSON NOT NULL,
  correct_option CHAR(1) NOT NULL,
  explanation TEXT NOT NULL,
  hint TEXT NOT NULL,
  visual_type ENUM('none','data_structure','diagram','chart','table','gantt','memory_blocks') NOT NULL DEFAULT 'none',
  visual_data JSON NULL,
  is_complex BOOLEAN NOT NULL DEFAULT FALSE,
  time_limit_sec INT NOT NULL DEFAULT 180,
  content_hash CHAR(64) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_bank_hash (topic_bank_id, content_hash),
  KEY idx_bank_type_diff (topic_bank_id, q_type, difficulty),
  FOREIGN KEY (topic_bank_id) REFERENCES topic_banks(id) ON DELETE CASCADE
);

CREATE TABLE levels (
  id INT AUTO_INCREMENT PRIMARY KEY,
  unit_id INT NOT NULL,
  level_no INT NOT NULL,
  level_type ENUM('mcq') NOT NULL,
  title VARCHAR(150) NOT NULL,
  UNIQUE KEY uq_unit_level (unit_id, level_no),
  FOREIGN KEY (unit_id) REFERENCES units(id) ON DELETE CASCADE
);

CREATE TABLE level_progress (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  level_id INT NOT NULL,
  status ENUM('locked','unlocked','passed') NOT NULL DEFAULT 'locked',
  best_score_pct FLOAT NOT NULL DEFAULT 0,
  runs_count INT NOT NULL DEFAULT 0,
  hint_unlocked VARCHAR(500) NULL,
  passed_at TIMESTAMP NULL,
  UNIQUE KEY uq_user_level (user_id, level_id),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE
);

CREATE TABLE unit_assessments (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  unit_id INT NOT NULL,
  status ENUM('in_progress','passed','failed','abandoned') NOT NULL DEFAULT 'in_progress',
  question_count INT NOT NULL DEFAULT 50 CHECK (question_count = 50),
  correct_count INT NOT NULL DEFAULT 0,
  score_pct FLOAT NOT NULL DEFAULT 0,
  hint_xp_spent INT NOT NULL DEFAULT 0,
  xp_earned INT NOT NULL DEFAULT 0,
  started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  finished_at TIMESTAMP NULL,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (unit_id) REFERENCES units(id) ON DELETE CASCADE
);

CREATE TABLE level_runs (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  level_id INT NOT NULL,
  assessment_id INT NULL,
  set_number TINYINT NULL,
  question_count INT NOT NULL,
  difficulty_mode ENUM('beginner','intermediate','hard') NULL,
  status ENUM('in_progress','passed','failed','abandoned') NOT NULL DEFAULT 'in_progress',
  answered_count INT NOT NULL DEFAULT 0,
  correct_count INT NOT NULL DEFAULT 0,
  score_pct FLOAT NOT NULL DEFAULT 0,
  xp_earned INT NOT NULL DEFAULT 0,
  started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  finished_at TIMESTAMP NULL,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE,
  FOREIGN KEY (assessment_id) REFERENCES unit_assessments(id) ON DELETE SET NULL,
  UNIQUE KEY uq_assessment_set_number (assessment_id, set_number)
);

CREATE TABLE user_question_history (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  question_id INT NOT NULL,
  run_id INT NOT NULL,
  seen_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_user_question (user_id, question_id),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE,
  FOREIGN KEY (run_id) REFERENCES level_runs(id) ON DELETE CASCADE
);

CREATE TABLE attempts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  run_id INT NOT NULL,
  user_id INT NOT NULL,
  level_id INT NOT NULL,
  question_id INT NOT NULL,
  seq_no INT NOT NULL,
  planned_difficulty TINYINT NOT NULL,
  served_difficulty TINYINT NOT NULL,
  submitted_answer TEXT NULL,
  outcome ENUM('correct','wrong','timeout','abandoned') NULL,
  is_correct BOOLEAN NULL,
  time_taken_sec INT NULL,
  hints_viewed INT NOT NULL DEFAULT 0,
  tab_switch_count INT NOT NULL DEFAULT 0,
  total_hidden_sec INT NOT NULL DEFAULT 0,
  total_idle_sec INT NOT NULL DEFAULT 0,
  stop_reason ENUM('bored','distracted','too_time_consuming','unknown') NULL,
  code_result JSON NULL,
  started_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  submitted_at TIMESTAMP NULL,
  KEY idx_attempts_user_level (user_id, level_id),
  KEY idx_attempts_question (question_id),
  FOREIGN KEY (run_id) REFERENCES level_runs(id) ON DELETE CASCADE,
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (level_id) REFERENCES levels(id) ON DELETE CASCADE,
  FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
);

CREATE TABLE run_alerts (
  id INT AUTO_INCREMENT PRIMARY KEY,
  run_id INT NOT NULL,
  alert_type ENUM('needs_revision') NOT NULL,
  topic_bank_id INT NULL,
  message VARCHAR(500) NOT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (run_id) REFERENCES level_runs(id) ON DELETE CASCADE,
  FOREIGN KEY (topic_bank_id) REFERENCES topic_banks(id) ON DELETE SET NULL
);

CREATE TABLE behavior_events (
  id BIGINT AUTO_INCREMENT PRIMARY KEY,
  attempt_id INT NOT NULL,
  event_type VARCHAR(40) NOT NULL,
  duration_sec INT NULL,
  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  FOREIGN KEY (attempt_id) REFERENCES attempts(id) ON DELETE CASCADE
);

CREATE TABLE topic_performance (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  topic_bank_id INT NOT NULL,
  total_attempts INT NOT NULL DEFAULT 0,
  correct_count INT NOT NULL DEFAULT 0,
  wrong_count INT NOT NULL DEFAULT 0,
  distinct_wrong_count INT NOT NULL DEFAULT 0,
  needs_revision BOOLEAN NOT NULL DEFAULT FALSE,
  avg_time_sec FLOAT NOT NULL DEFAULT 0,
  hints_used INT NOT NULL DEFAULT 0,
  strength ENUM('strong','average','weak') NOT NULL DEFAULT 'average',
  updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  UNIQUE KEY uq_user_topic (user_id, topic_bank_id),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (topic_bank_id) REFERENCES topic_banks(id) ON DELETE CASCADE
);

CREATE TABLE badges (
  id INT AUTO_INCREMENT PRIMARY KEY,
  code VARCHAR(50) NOT NULL UNIQUE,
  name VARCHAR(100) NOT NULL,
  description VARCHAR(255)
);

CREATE TABLE user_badges (
  id INT AUTO_INCREMENT PRIMARY KEY,
  user_id INT NOT NULL,
  badge_id INT NOT NULL,
  earned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  UNIQUE KEY uq_user_badge (user_id, badge_id),
  FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
  FOREIGN KEY (badge_id) REFERENCES badges(id) ON DELETE CASCADE
);
```

**Migration compatibility:** New gameplay creates 25-question MCQ set runs grouped into 50-question unit assessments and no longer asks students for a difficulty mode. Existing runs and question banks may contain legacy sizes, difficulty values, question types, code fields, secret clues or hints. Preserve historical rows and columns unless a reviewed migration safely archives or transforms them. The application must generate and serve only four-option MCQs; a legacy enum value does not authorize code UI or code-question delivery. Preserve history and attempt foreign-key relationships. Legacy single-quiz passes remain grandfathered; new assessments use the combined 36/50 rule.

**Strength rule (topic_performance):** accuracy >= 75% -> `strong`; 40-74% -> `average`; < 40% -> `weak`. Recalculate after every attempt.

---

## 14. Backend API (Flask, prefix `/api`)

**Auth:** `POST /auth/register`, `POST /auth/login`, `GET /auth/me`

**Subjects / syllabus**
- `POST /subjects` `{name, domain}` | `GET /subjects`
- `POST /subjects/<id>/syllabus` (multipart pdf/txt/image) -> extract text -> **one Gemini call** -> save units/topics -> attach or create topic banks (reuse existing by `topic_key`) -> queue generation only for new banks. Deleting a syllabus removes only that student's syllabus, unit tree, learning history and stored file. Global topic banks, saved questions and generation jobs are preserved, including when no syllabus currently references them, so another student's matching topic can reuse them.
- `PUT /subjects/<id>` (student edits `subject_type`, `language`)
- `PUT /units/<id>` (edit title, `has_coding`; if `has_coding` changes, recreate that unit's levels and ensure banks match, see note) | `PUT /topics/<id>`
- `GET /subjects/<id>/units` (units, topics, progress %)
- `GET /subjects/<id>/generation-status` (per topic bank: status, `generated_count/target_count`)

> Note: changing `has_coding` or `language` changes the `topic_key`, so it may need a new bank. Reuse if it exists, otherwise queue generation.

**Gameplay**
- `GET /units/<id>/levels` (compatibility route; returns required Set 1 and Set 2, per-user availability and progress; Set 2 opens after all 25 Set 1 questions finish)
- `POST /levels/<id>/runs` `{}` -> creates/resumes one 25-question set in its parent 50-question assessment; Set 2 requires completed Set 1 and 25 unseen eligible questions. A new Set 1 requires 50 unseen eligible questions.
- `GET /runs/<id>/next` -> next unseen MCQ (all four options; **never includes correct option, explanation, or hint before submission**) plus `attempt_id`, `seq_no`, planned/delivered difficulty, time limit and progress. After a wrong answer, prioritize an unseen easier MCQ from the same subtopic. Returns `{finished: true, result}` after completion or bank exhaustion.
- `POST /attempts/<id>/submit` `{answer: "A"|"B"|"C"|"D"}` -> server validates ownership and elapsed time, records correctness, response time and score; then returns correctness and explanation.
- `POST /attempts/<id>/timeout`
- `POST /runs/<id>/abandon`
- `GET /attempts/<id>/hint` -> returns the saved hint for the owned active attempt and records `hints_viewed`; no Gemini call.
- `POST /attempts/<id>/events` with `{ "event": "tab_switch" }` -> increments `tab_switch_count` for the owned active attempt; tab switches never affect quiz outcome.
- `POST /events` (future single or batch behavior-event endpoint)

**Analytics**
- `GET /analytics/student/summary`, `GET /analytics/student/topics?subject_id=`, `GET /analytics/student/unit/<id>`
- `GET /analytics/teacher/overview`, `GET /analytics/teacher/stuck-points`, `GET /analytics/teacher/failure-patterns`, `GET /analytics/teacher/llm-usage` (from `llm_call_log`), plus Needs Revision evidence grouped by subtopic and difficulty.
- Every analytics item includes a plain-English **"why"** line. Example: *"Marked weak: 2 of 7 correct (29%), average 142 s per question."*
- The implemented teacher overview also returns conditional Logistic Regression revision-risk estimates, grouped holdout metrics and K-Means performance patterns. Missing or sparse history returns explicit insufficient-data statuses.
- Needs Revision is set after five wrong answers to distinct questions from a subtopic; teacher evidence includes attempt outcomes, difficulty and response time. Recommendations use stored hints and explanations. **No Gemini call.**

---

## 15. Build Phases (in order; stop after each)

1. **Setup + sync safety net:** folders, Flask app factory, config, `.env.example`, MySQL connection, Flask-Migrate initialized, all models from Section 13, first migration, `scripts/export_schema.py`, `scripts/check_sync.py`, `docs/DB_UI_MAP.md` + `docs/SCHEMA_CHANGELOG.md` (empty templates), health endpoint, React (Vite+Tailwind) skeleton. Also create `.cursor/rules/skillquest-sync.mdc` if it does not exist.
2. **Auth:** register/login/me, JWT, role guards, login/register pages, protected routes.
3. **Subjects + syllabus:** file parsing, `llm_service.py` (Gemini + demo mode), syllabus call, units/topics editor UI (with `has_coding` toggle and language picker), topic-bank reuse logic.
4. **Question bank generation:** MCQ-only generation worker, batch size at most 20, daily budget/pacing, safe pause/resume, validation, dedupe, status endpoint + progress UI. Demo questions are restricted to an isolated non-production demo database.
5. **Quiz map + run start:** create two 25-question sets per unit and unlock Set 2 after Set 1 completes; only a combined score of at least 36/50 unlocks the next unit.
6. **MCQ gameplay:** play screen, timer, global no-repeat history, planned 8/11/6 mixed difficulty, submit/timeout, score against 25, results and progress update. No selected difficulty mode or question count.
7. **Visuals + animations:** all visual renderers (Section 10) with safe fallbacks, game animations.
8. **Adaptive learning:** after a wrong answer prioritize an unseen easier MCQ from the same subtopic; continue there after another wrong answer; resume planned selection after an easier correct answer. Mark Needs Revision after five distinct wrong questions; never automatically fail a quiz for this state.
9. **Hints and study support:** serve stored question hints, record hint use, and show saved explanations. No gameplay Gemini calls.
10. **Behaviour tracking:** frontend events, `/events`, response times and tab-switch counts. Tab switches are evidence only and never auto-fail.
11. **Analytics:** `topic_performance`, student pages, unit report with "why" lines, teacher evidence grouped by subtopic/difficulty, teacher dashboard and LLM usage/budget panel.
12. **Gamification polish, demo data, README, tests:** badges and streaks; any sample questions/accounts stay in a dedicated non-production demo database; never seed fake production attempts or progress. Test bank reuse, no-repeat across both assessment sets, adaptive same-subtopic selection, Needs Revision threshold, XP hint limits, timers, tracking, 25-question set scoring and combined unit unlock.
13. **Teacher ML insights:** use saved chronological attempts for evaluated Logistic Regression revision-risk estimates and scaled K-Means performance patterns; preserve rule-based Needs Revision and show insufficient-data states where required.

---

## 16. Folder Structure

```
skillquest/
  .cursor/rules/skillquest-sync.mdc
  backend/
    app.py  config.py  extensions.py
    models/  routes/
    services/
      llm_service.py  prompts.py  file_parser.py
      bank_service.py        (topic-bank reuse + generation worker)
      selector_service.py    (no-repeat + planned mix + adaptive subtopic selection)
      behavior_service.py  analytics_service.py  gamification_service.py
    migrations/
    seed.py  requirements.txt  .env.example
  frontend/src/
    api/ components/ (visuals/, play/, map/) pages/ context/ hooks/ utils/
  database/  schema.sql  seed.sql
  scripts/   export_schema.py  check_sync.py
  docs/      DB_UI_MAP.md  SCHEMA_CHANGELOG.md  MCQ_REDESIGN.md
  README.md  SKILLQUEST_SPEC.md
```

## 17. Demo Data (Phase 12)
- Optional demo accounts and saved MCQ banks may be loaded only into a dedicated non-production demo database.
- Never auto-seed sample questions, users, attempts, progress, XP, badges or analytics into a real MySQL database.
- Gameplay works without Gemini once saved questions exist; no Gemini key is needed to play or access stored hints.

## 18. Out of Scope (do NOT build)
Payments, email verification, social login, multiplayer, code editors and code execution, mobile apps, AI image generation.

## 19. Definition of Done
A student can upload a syllabus, see units/topics and saved MCQ banks, complete required Set 1 and Set 2 (25 questions each), receive the target 8/11/6 mix with adaptive same-subtopic easier follow-ups, and never see a repeated question across the sets or retries. The next unit unlocks only after at least 36 of 50 answers are correct; exactly 35 fails. Existing passes remain grandfathered. Each subtopic bank targets 80 MCQs with a 26/35/19 Easy/Moderate/Hard distribution. Generation checks exact normalized hashes and local near-duplicate wording before saving, with replacements requested only as needed under the daily budget and resumable-job rules. Five distinct wrong answers mark only that subtopic Needs Revision. Student and teacher views count each combined assessment once while showing its two set scores. Hints cost 10 XP each, with at most five per set and one charge per question; timers are 120/180/300 seconds by difficulty and resume from server time. Tab switches never auto-fail, and gameplay works without Gemini. Changing any UI field never leaves the database, migration, schema.sql, seed or docs out of sync.
