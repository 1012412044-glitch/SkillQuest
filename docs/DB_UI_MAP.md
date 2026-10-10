# Database to UI Map

This table records the implemented API/UI mapping. Quiz A/B runs use the existing level, run, attempt, progress and question-history tables; no schema change was needed. New runs are fixed at 25 MCQs and use a target plan of 8 Easy, 11 Moderate and 6 Hard. If a planned difficulty has no unseen saved questions, gameplay serves the nearest available difficulty and reports the adjustment. The question-bank target remains 80 per subtopic (26 Easy, 35 Moderate, 19 Hard), with local duplicate checks and quota-safe generation documented in [MCQ_REDESIGN.md](MCQ_REDESIGN.md).

| UI screen | Field | API endpoint | Table column |
|---|---|---|---|
| Register | Name | `POST /api/auth/register` | `users.name` |
| Register | Email | `POST /api/auth/register` | `users.email` |
| Register | Password | `POST /api/auth/register` | `users.password_hash` (bcrypt hash; plaintext is never stored) |
| Login | Email and account role | `POST /api/auth/login` | `users.email`, `users.role` |
| Login | Password | `POST /api/auth/login` | `users.password_hash` (verified server-side) |
| Protected student/teacher routes | Current account | `GET /api/auth/me` | `users.id`, `users.name`, `users.email`, `users.role` |
| Student dashboard | Four canonical starting subjects | `GET /api/subjects` | `subjects.id`, `subjects.code`, `subjects.name`, `subjects.subject_type`, `subjects.language` |
| Subject page | Subject and latest syllabus status | `GET /api/subjects/<id>` | `subjects.*`, `syllabi.user_id`, `syllabi.subject_id`, `syllabi.status` |
| My Syllabus | Upload a selected syllabus | `POST /api/subjects/<id>/syllabus` | `syllabi.user_id`, `syllabi.subject_id`, `syllabi.file_name`, `syllabi.file_type`, `syllabi.storage_name`, `syllabi.extracted_text`, `syllabi.status` |
| My Syllabus | List this student's uploads | `GET /api/syllabi` | `syllabi.user_id`, `syllabi.subject_id`, `syllabi.status` |
| My Syllabus | Read/delete an owned upload | `GET/DELETE /api/syllabi/<id>` | `syllabi.user_id`, `syllabi.id` |
| My Syllabus | Explicit AI analysis status | `POST /api/syllabi/<id>/analyze` | `syllabi.analysis_status`, `syllabi.analysis_error`, `syllabi.subject_type`, `syllabi.language` |
| Subject page | This student's extracted units/topics | `GET /api/subjects/<id>/units` | `units.syllabus_id`, `units.subject_id`, `topics.unit_id`, `topics.topic_bank_id` |
| My Syllabus | Extracted unit/topic structure | `GET /api/syllabi/<id>/units` | `units.*`, `topics.*`, `topic_banks.status` |
| Topic bank status | Generation counts, pause reason and job state | `GET /api/topic-banks/<id>`; syllabus/subject unit views | `topic_banks.status`, `topic_banks.last_error`, `topic_banks.generated_count`, `generation_jobs.status`, `generation_jobs.error`, `llm_call_log.*` |
| Topic bank generation | Explicit generation trigger | `POST /api/topic-banks/<id>/generate` | `generation_jobs.*`, `generation_jobs.is_top_up`, `questions.*`, `llm_call_log.*` |
| Student topic list | Distinct wrong question count and Needs Revision flag (threshold 5) | `GET /api/subjects/<id>/units`, `GET /api/syllabi/<id>/units` | `attempts.user_id`, `attempts.outcome`, `attempts.question_id` joined to `questions.topic_bank_id`; count distinct question IDs |
| Student analytics | Own quiz scores/outcomes, accuracy by subtopic and difficulty, response time, hint usage, tab-switch observations and Needs Revision | `GET /api/analytics/student/summary` (`/api/analytics/student` compatibility alias) | Owned `level_runs`, `attempts`, `questions`, `topic_banks`, `levels`, `units`, `subjects`, and `syllabi`; user identity comes from the authenticated session |
| Teacher dashboard | Class and student quiz summaries; subject/unit/subtopic accuracy, incorrect counts and difficulty breakdowns; quiz scores and outcomes; hint usage; tab-switch observations; Needs Revision | `GET /api/analytics/teacher/overview` | `users`, `syllabi`, `subjects`, `units`, `level_runs`, `attempts`, `questions`, `topic_banks`; grouped by student and quiz context; teacher role required |
| Teacher dashboard (compatibility route) | Subtopics meeting Needs Revision threshold | `GET /api/analytics/teacher/needs-revision` | Distinct wrong MCQ question IDs grouped by `users.id` and `questions.topic_bank_id`; teacher role required |

Migration `6b8d41c2a905` changes the default for newly created banks to 80 but preserves existing `target_count` values and all generated question rows. Its downgrade maps paused banks to `generating` and paused jobs to `queued`; the exact pre-pause state cannot be reconstructed.

Student analytics are derived from existing saved records and scoped to the authenticated student's own syllabus and runs; no schema change was required. Teacher analytics currently cover all registered students because the schema has no teacher-to-class assignment relationship.
| Unit quiz map | Quiz A/B availability and unit completion | `GET /api/units/<id>/levels` | `levels.level_no` (1=A, 2=B), `level_progress.user_id`, `level_progress.status`, shared `user_question_history`, saved MCQs |
| Quiz setup | Create a fixed 25-question run; no difficulty/count selection | `POST /api/levels/<id>/runs` | `level_runs.level_id`, `level_runs.question_count` (25 for new runs), `level_progress.runs_count` |
| Run status | Current student's run | `GET /api/runs/<id>` | `level_runs.user_id`, `level_runs.status`, `level_runs.answered_count` |
| Results foundation | Saved run outcome/counts | `GET /api/runs/<id>` | `level_runs.status`, `level_runs.answered_count`, `level_runs.correct_count`, `level_runs.question_count` |
| MCQ play screen | Saved question, choices and selection context (without answer key); after a wrong answer, prioritize an unseen easier MCQ from the same topic bank | `GET /api/runs/<id>/next` | `questions.question_text`, `questions.options`, `questions.difficulty`, `attempts.outcome`, `attempts.question_id`; `user_question_history.*` |
| MCQ play screen | Fetch stored hint for the active attempt; a missing hint returns a friendly unavailable state | `GET /api/attempts/<id>/hint` | `questions.hint`, `attempts.hints_viewed` |
| Active MCQ play screen | Record a visibility-loss/tab-switch event after the client debounce | `POST /api/attempts/<id>/events` | `attempts.tab_switch_count` |
| MCQ play screen | Submit or timeout; reveal grading feedback after submission | `POST /api/attempts/<id>/submit`, `POST /api/attempts/<id>/timeout` | `attempts.submitted_answer`, `attempts.outcome`, `attempts.is_correct`, `attempts.time_taken_sec`, `level_runs.answered_count`, `level_runs.correct_count`, `level_runs.score_pct` |
| Run controls | Abandon the current run | `POST /api/runs/<id>/abandon` | `level_runs.status`, `level_runs.finished_at`, `attempts.outcome` |
| Run results | Pass/fail (70%), score, XP, quiz label and unit completion | `GET /api/runs/<id>` | `level_runs.status`, `level_runs.score_pct`, `level_runs.xp_earned`, `level_progress.status`, `level_progress.best_score_pct`, `users.total_xp` |
| Next unit | Unlock after either quiz is passed | `GET /api/units/<id>/levels` | Prior unit's passed `level_progress` or `level_runs` rows |
| Teacher dashboard ML fields | Conditional revision-risk probability/category and descriptive K-Means pattern per eligible student-subtopic; evaluation and insufficient-data messages | `GET /api/analytics/teacher/overview` | Derived from chronological `attempts.outcome`, `attempts.time_taken_sec`, `attempts.hints_viewed`, `attempts.served_difficulty` and `questions.topic_bank_id`; no model table |
