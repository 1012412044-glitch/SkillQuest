CREATE DATABASE IF NOT EXISTS skillquest CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

USE skillquest;

CREATE TABLE gemini_usage_gate (
	id INTEGER NOT NULL AUTO_INCREMENT,
	touched_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id)
);

CREATE TABLE subjects (
	id INTEGER NOT NULL AUTO_INCREMENT,
	code VARCHAR(40) NOT NULL,
	name VARCHAR(150) NOT NULL,
	domain VARCHAR(100),
	subject_type ENUM('coding','theory') NOT NULL DEFAULT 'theory',
	language ENUM('python','java','cpp'),
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	UNIQUE (code),
	UNIQUE (name)
);

CREATE TABLE topic_banks (
	id INTEGER NOT NULL AUTO_INCREMENT,
	topic_key VARCHAR(255) NOT NULL,
	name VARCHAR(255) NOT NULL,
	category VARCHAR(150),
	language ENUM('python','java','cpp'),
	has_coding BOOL NOT NULL DEFAULT '0',
	status ENUM('pending','generating','paused','ready','failed') NOT NULL DEFAULT 'pending',
	target_count INTEGER NOT NULL DEFAULT '80',
	generated_count INTEGER NOT NULL DEFAULT '0',
	revision_notes TEXT,
	secret_clues JSON,
	last_error TEXT,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	UNIQUE (topic_key)
);

CREATE TABLE users (
	id INTEGER NOT NULL AUTO_INCREMENT,
	name VARCHAR(100) NOT NULL,
	email VARCHAR(150) NOT NULL,
	password_hash VARCHAR(255) NOT NULL,
	`role` ENUM('student','teacher') NOT NULL,
	total_xp INTEGER NOT NULL,
	current_streak INTEGER NOT NULL,
	last_active_date DATE,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_users_email ON users (email);

CREATE TABLE generation_jobs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	topic_bank_id INTEGER NOT NULL,
	chunk_no INTEGER NOT NULL,
	type_group ENUM('mcq','code') NOT NULL,
	difficulty SMALLINT NOT NULL,
	requested_count INTEGER NOT NULL,
	saved_count INTEGER NOT NULL DEFAULT '0',
	is_top_up BOOL NOT NULL DEFAULT '0',
	status ENUM('queued','running','paused','done','failed') NOT NULL DEFAULT 'queued',
	retry_count INTEGER NOT NULL DEFAULT '0',
	error TEXT,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	started_at DATETIME,
	finished_at DATETIME,
	PRIMARY KEY (id),
	CONSTRAINT uq_bank_generation_chunk UNIQUE (topic_bank_id, chunk_no),
	FOREIGN KEY(topic_bank_id) REFERENCES topic_banks (id) ON DELETE CASCADE
);

CREATE INDEX ix_generation_jobs_topic_bank_id ON generation_jobs (topic_bank_id);

CREATE TABLE questions (
	id INTEGER NOT NULL AUTO_INCREMENT,
	topic_bank_id INTEGER NOT NULL,
	q_type ENUM('mcq','predict_output','fill_blank','find_bug','write_code') NOT NULL,
	difficulty SMALLINT NOT NULL,
	story TEXT,
	question_text TEXT NOT NULL,
	options JSON,
	correct_option VARCHAR(1),
	expected_answer TEXT,
	code_snippet TEXT,
	language VARCHAR(20),
	starter_code TEXT,
	reference_solution TEXT,
	test_cases JSON,
	explanation TEXT NOT NULL,
	hint TEXT,
	visual_type ENUM('none','data_structure','diagram','chart','table','gantt','memory_blocks') NOT NULL DEFAULT 'none',
	visual_data JSON,
	is_complex BOOL NOT NULL DEFAULT '0',
	time_limit_sec INTEGER NOT NULL DEFAULT '180',
	content_hash VARCHAR(64) NOT NULL,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	CONSTRAINT uq_bank_question_hash UNIQUE (topic_bank_id, content_hash),
	FOREIGN KEY(topic_bank_id) REFERENCES topic_banks (id) ON DELETE CASCADE
);

CREATE INDEX ix_questions_bank_type_difficulty ON questions (topic_bank_id, q_type, difficulty);

CREATE INDEX ix_questions_topic_bank_id ON questions (topic_bank_id);

CREATE TABLE syllabi (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	subject_id INTEGER NOT NULL,
	file_name VARCHAR(255) NOT NULL,
	storage_name VARCHAR(80) NOT NULL,
	file_extension VARCHAR(10) NOT NULL,
	file_type ENUM('pdf','text','image') NOT NULL,
	file_size_bytes INTEGER NOT NULL,
	extracted_text LONGTEXT,
	status ENUM('uploaded','processing','processed','failed') NOT NULL DEFAULT 'uploaded',
	error_message TEXT,
	analysis_status ENUM('pending','running','completed','failed') NOT NULL DEFAULT 'pending',
	analysis_error TEXT,
	analysis_started_at DATETIME,
	subject_type ENUM('coding','theory'),
	language ENUM('python','java','cpp'),
	uploaded_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE CASCADE,
	UNIQUE (storage_name)
);

CREATE INDEX ix_syllabi_subject_id ON syllabi (subject_id);

CREATE INDEX ix_syllabi_user_id ON syllabi (user_id);

CREATE TABLE llm_call_log (
	id INTEGER NOT NULL AUTO_INCREMENT,
	purpose ENUM('syllabus','questions') NOT NULL,
	model VARCHAR(80),
	ok BOOL NOT NULL,
	http_status INTEGER,
	provider_error_code VARCHAR(80),
	prompt_tokens INTEGER,
	input_tokens INTEGER,
	estimated_input_tokens INTEGER,
	output_tokens INTEGER,
	total_tokens INTEGER,
	reserved_tokens INTEGER NOT NULL DEFAULT '0',
	usage_quality ENUM('exact','estimated','unavailable') NOT NULL DEFAULT 'unavailable',
	user_id INTEGER,
	syllabus_id INTEGER,
	generation_job_id INTEGER,
	attempt_no INTEGER NOT NULL DEFAULT '1',
	retry_after_seconds INTEGER,
	is_retry BOOL NOT NULL DEFAULT '0',
	duration_ms INTEGER,
	started_at DATETIME,
	finished_at DATETIME,
	error TEXT,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	FOREIGN KEY(generation_job_id) REFERENCES generation_jobs (id) ON DELETE SET NULL,
	FOREIGN KEY(syllabus_id) REFERENCES syllabi (id) ON DELETE SET NULL,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX ix_llm_call_log_generation_job_id ON llm_call_log (generation_job_id);

CREATE INDEX ix_llm_call_log_syllabus_id ON llm_call_log (syllabus_id);

CREATE INDEX ix_llm_call_log_user_id ON llm_call_log (user_id);

CREATE TABLE units (
	id INTEGER NOT NULL AUTO_INCREMENT,
	syllabus_id INTEGER NOT NULL,
	subject_id INTEGER NOT NULL,
	unit_no INTEGER NOT NULL,
	title VARCHAR(255) NOT NULL,
	has_coding BOOL NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_syllabus_unit_no UNIQUE (syllabus_id, unit_no),
	FOREIGN KEY(syllabus_id) REFERENCES syllabi (id) ON DELETE CASCADE,
	FOREIGN KEY(subject_id) REFERENCES subjects (id) ON DELETE CASCADE
);

CREATE INDEX ix_units_subject_id ON units (subject_id);

CREATE INDEX ix_units_syllabus_id ON units (syllabus_id);

CREATE TABLE levels (
	id INTEGER NOT NULL AUTO_INCREMENT,
	unit_id INTEGER NOT NULL,
	level_no INTEGER NOT NULL,
	level_type ENUM('mcq','code') NOT NULL,
	title VARCHAR(150) NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_unit_level_no UNIQUE (unit_id, level_no),
	FOREIGN KEY(unit_id) REFERENCES units (id) ON DELETE CASCADE
);

CREATE INDEX ix_levels_unit_id ON levels (unit_id);

CREATE TABLE topics (
	id INTEGER NOT NULL AUTO_INCREMENT,
	unit_id INTEGER NOT NULL,
	name VARCHAR(255) NOT NULL,
	topic_bank_id INTEGER NOT NULL,
	PRIMARY KEY (id),
	CONSTRAINT uq_unit_topic_name UNIQUE (unit_id, name),
	FOREIGN KEY(unit_id) REFERENCES units (id) ON DELETE CASCADE,
	CONSTRAINT fk_topics_topic_bank_id_topic_banks FOREIGN KEY(topic_bank_id) REFERENCES topic_banks (id) ON DELETE RESTRICT
);

CREATE INDEX ix_topics_topic_bank_id ON topics (topic_bank_id);

CREATE INDEX ix_topics_unit_id ON topics (unit_id);

CREATE TABLE unit_assessments (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	unit_id INTEGER NOT NULL,
	status ENUM('in_progress','passed','failed','abandoned') NOT NULL DEFAULT 'in_progress',
	question_count INTEGER NOT NULL DEFAULT '50',
	correct_count INTEGER NOT NULL DEFAULT '0',
	score_pct FLOAT NOT NULL DEFAULT '0',
	practice_bank_ids JSON,
	hint_xp_spent INTEGER NOT NULL DEFAULT '0',
	xp_earned INTEGER NOT NULL DEFAULT '0',
	started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	finished_at DATETIME,
	PRIMARY KEY (id),
	CONSTRAINT ck_unit_assessment_question_count CHECK (question_count = 50),
	CONSTRAINT ck_unit_assessment_correct_count CHECK (correct_count >= 0 AND correct_count <= question_count),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(unit_id) REFERENCES units (id) ON DELETE CASCADE
);

CREATE INDEX ix_unit_assessments_unit_id ON unit_assessments (unit_id);

CREATE INDEX ix_unit_assessments_user_id ON unit_assessments (user_id);

CREATE INDEX ix_unit_assessments_user_unit_status ON unit_assessments (user_id, unit_id, status);

CREATE TABLE level_progress (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	level_id INTEGER NOT NULL,
	status ENUM('locked','unlocked','passed') NOT NULL DEFAULT 'locked',
	best_score_pct FLOAT NOT NULL DEFAULT '0',
	runs_count INTEGER NOT NULL DEFAULT '0',
	hint_unlocked VARCHAR(500),
	passed_at DATETIME,
	created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_level_progress UNIQUE (user_id, level_id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(level_id) REFERENCES levels (id) ON DELETE CASCADE
);

CREATE INDEX ix_level_progress_level_id ON level_progress (level_id);

CREATE INDEX ix_level_progress_user_id ON level_progress (user_id);

CREATE TABLE level_runs (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	level_id INTEGER NOT NULL,
	assessment_id INTEGER,
	set_number SMALLINT,
	difficulty_mode ENUM('beginner','intermediate','hard') NOT NULL,
	question_count INTEGER NOT NULL,
	status ENUM('in_progress','passed','failed','abandoned') NOT NULL DEFAULT 'in_progress',
	answered_count INTEGER NOT NULL DEFAULT '0',
	correct_count INTEGER NOT NULL DEFAULT '0',
	score_pct FLOAT NOT NULL DEFAULT '0',
	adaptive_state ENUM('normal','lacking') NOT NULL DEFAULT 'normal',
	slot_plan JSON,
	easy_moderate_mode BOOL NOT NULL DEFAULT '0',
	adaptive_prompt_answer ENUM('accepted','declined'),
	xp_earned INTEGER NOT NULL DEFAULT '0',
	started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	finished_at DATETIME,
	PRIMARY KEY (id),
	CONSTRAINT ck_level_run_question_count CHECK (question_count IN (20, 25, 30, 35, 40)),
	CONSTRAINT ck_level_run_set_number CHECK (set_number IS NULL OR set_number IN (1, 2)),
	CONSTRAINT uq_assessment_set_number UNIQUE (assessment_id, set_number),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(level_id) REFERENCES levels (id) ON DELETE CASCADE,
	FOREIGN KEY(assessment_id) REFERENCES unit_assessments (id) ON DELETE SET NULL
);

CREATE INDEX ix_level_runs_assessment_id ON level_runs (assessment_id);

CREATE INDEX ix_level_runs_level_id ON level_runs (level_id);

CREATE INDEX ix_level_runs_user_id ON level_runs (user_id);

CREATE TABLE attempts (
	id INTEGER NOT NULL AUTO_INCREMENT,
	run_id INTEGER NOT NULL,
	user_id INTEGER NOT NULL,
	level_id INTEGER NOT NULL,
	question_id INTEGER NOT NULL,
	seq_no INTEGER NOT NULL,
	served_difficulty SMALLINT NOT NULL,
	submitted_answer TEXT,
	outcome ENUM('correct','wrong','timeout','abandoned'),
	is_correct BOOL,
	time_taken_sec INTEGER,
	hints_viewed INTEGER NOT NULL DEFAULT '0',
	tab_switch_count INTEGER NOT NULL DEFAULT '0',
	total_hidden_sec INTEGER NOT NULL DEFAULT '0',
	total_idle_sec INTEGER NOT NULL DEFAULT '0',
	stop_reason ENUM('bored','distracted','too_time_consuming','unknown'),
	code_result JSON,
	started_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	submitted_at DATETIME,
	PRIMARY KEY (id),
	FOREIGN KEY(run_id) REFERENCES level_runs (id) ON DELETE CASCADE,
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(level_id) REFERENCES levels (id) ON DELETE CASCADE,
	FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE
);

CREATE INDEX ix_attempts_level_id ON attempts (level_id);

CREATE INDEX ix_attempts_question_id ON attempts (question_id);

CREATE INDEX ix_attempts_run_id ON attempts (run_id);

CREATE INDEX ix_attempts_user_id ON attempts (user_id);

CREATE TABLE user_question_history (
	id INTEGER NOT NULL AUTO_INCREMENT,
	user_id INTEGER NOT NULL,
	question_id INTEGER NOT NULL,
	run_id INTEGER NOT NULL,
	seen_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
	answered_at DATETIME,
	PRIMARY KEY (id),
	CONSTRAINT uq_user_question UNIQUE (user_id, question_id),
	FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE CASCADE,
	FOREIGN KEY(question_id) REFERENCES questions (id) ON DELETE CASCADE,
	FOREIGN KEY(run_id) REFERENCES level_runs (id) ON DELETE CASCADE
);

CREATE INDEX ix_user_question_history_question_id ON user_question_history (question_id);

CREATE INDEX ix_user_question_history_run_id ON user_question_history (run_id);

CREATE INDEX ix_user_question_history_user_id ON user_question_history (user_id);
