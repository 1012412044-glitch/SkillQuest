-- Ensure each student's completed Data Structures syllabus has the same
-- six-unit learning-map structure as the existing complete syllabus.
--
-- This script copies only missing units, topic links, and Set 1/Set 2 level
-- rows from a complete Data Structures syllabus already in MySQL.
-- It reuses existing topic_bank_id values and never creates questions/banks.
-- It does not write to users, level_progress, unit_assessments, level_runs,
-- attempts, XP, or question-history tables. Existing rows are never updated
-- or deleted. The API derives each student's lock/pass state from saved data.
--
-- Safety gates: at least one complete source must exist, all complete source
-- syllabi must have the same structure, and every existing Unit 1-6 must
-- match it. Otherwise all INSERTs add zero rows. This remains rerunnable
-- after every student has been given the six mapped units.
--
-- Target tables were confirmed as InnoDB in the live MySQL database.
-- Run this file as one batch. If any statement errors, issue ROLLBACK on the
-- same connection and do not continue to COMMIT.

START TRANSACTION;

SET @ds_subject_id := (
    SELECT id
    FROM subjects
    WHERE code = 'DATA_STRUCTURES'
    LIMIT 1
);

-- A source must be a completed student syllabus with exactly Units 1-6,
-- at least one topic per unit, and the application's two quiz levels. If
-- several complete syllabi exist, the lowest ID is the source and the next
-- gate verifies that every complete source has identical learning-map data.
SELECT COUNT(*), MIN(candidate.id)
INTO @ds_template_candidate_count, @ds_template_syllabus_id
FROM (
    SELECT s.id
    FROM syllabi AS s
    JOIN users AS owner ON owner.id = s.user_id AND owner.role = 'student'
    WHERE s.subject_id = @ds_subject_id
      AND s.analysis_status = 'completed'
      AND (SELECT COUNT(*) FROM units AS u WHERE u.syllabus_id = s.id) = 6
      AND (SELECT COUNT(*) FROM units AS u
           WHERE u.syllabus_id = s.id AND u.unit_no BETWEEN 1 AND 6) = 6
      AND NOT EXISTS (
          SELECT 1
          FROM units AS u
          WHERE u.syllabus_id = s.id
            AND u.unit_no BETWEEN 1 AND 6
            AND (
                NOT EXISTS (SELECT 1 FROM topics AS t WHERE t.unit_id = u.id)
                OR (SELECT COUNT(*) FROM levels AS l
                    WHERE l.unit_id = u.id AND l.level_no IN (1, 2)) <> 2
            )
      )
) AS candidate;

-- Do not copy from one source if another complete source differs in unit,
-- topic, topic-bank, level-number, or level-type structure. Legacy level
-- display titles are intentionally ignored; the API exposes fixed set labels.
-- This also keeps reruns safe after the first run has filled the other
-- students' syllabi.
SELECT COUNT(DISTINCT candidate_syllabus.id)
INTO @ds_template_conflict_count
FROM syllabi AS candidate_syllabus
JOIN users AS candidate_owner
  ON candidate_owner.id = candidate_syllabus.user_id
 AND candidate_owner.role = 'student'
JOIN units AS candidate_unit
  ON candidate_unit.syllabus_id = candidate_syllabus.id
LEFT JOIN units AS source_unit
       ON source_unit.syllabus_id = @ds_template_syllabus_id
      AND source_unit.unit_no = candidate_unit.unit_no
WHERE candidate_syllabus.subject_id = @ds_subject_id
  AND candidate_syllabus.analysis_status = 'completed'
  AND (SELECT COUNT(*) FROM units AS u
       WHERE u.syllabus_id = candidate_syllabus.id) = 6
  AND (SELECT COUNT(*) FROM units AS u
       WHERE u.syllabus_id = candidate_syllabus.id AND u.unit_no BETWEEN 1 AND 6) = 6
  AND NOT EXISTS (
      SELECT 1
      FROM units AS u
      WHERE u.syllabus_id = candidate_syllabus.id
        AND u.unit_no BETWEEN 1 AND 6
        AND (
            NOT EXISTS (SELECT 1 FROM topics AS t WHERE t.unit_id = u.id)
            OR (SELECT COUNT(*) FROM levels AS l
                WHERE l.unit_id = u.id AND l.level_no IN (1, 2)) <> 2
        )
  )
  AND @ds_template_candidate_count > 0
  AND (
      source_unit.id IS NULL
      OR NOT (candidate_unit.title <=> source_unit.title)
      OR candidate_unit.has_coding <> source_unit.has_coding
      OR EXISTS (
          SELECT 1
          FROM topics AS candidate_topic
          WHERE candidate_topic.unit_id = candidate_unit.id
            AND NOT EXISTS (
                SELECT 1
                FROM topics AS source_topic
                WHERE source_topic.unit_id = source_unit.id
                  AND source_topic.name = candidate_topic.name
                  AND source_topic.topic_bank_id = candidate_topic.topic_bank_id
            )
      )
      OR EXISTS (
          SELECT 1
          FROM topics AS source_topic
          WHERE source_topic.unit_id = source_unit.id
            AND NOT EXISTS (
                SELECT 1
                FROM topics AS candidate_topic
                WHERE candidate_topic.unit_id = candidate_unit.id
                  AND candidate_topic.name = source_topic.name
                  AND candidate_topic.topic_bank_id = source_topic.topic_bank_id
            )
      )
      OR EXISTS (
          SELECT 1
          FROM levels AS candidate_level
          LEFT JOIN levels AS source_level
                 ON source_level.unit_id = source_unit.id
                AND source_level.level_no = candidate_level.level_no
          WHERE candidate_level.unit_id = candidate_unit.id
            AND candidate_level.level_no IN (1, 2)
            AND (
                source_level.id IS NULL
                OR NOT (candidate_level.level_type <=> source_level.level_type)
            )
      )
      OR EXISTS (
          SELECT 1
          FROM levels AS source_level
          WHERE source_level.unit_id = source_unit.id
            AND source_level.level_no IN (1, 2)
            AND NOT EXISTS (
                SELECT 1
                FROM levels AS candidate_level
                WHERE candidate_level.unit_id = candidate_unit.id
                  AND candidate_level.level_no = source_level.level_no
                  AND candidate_level.level_type = source_level.level_type
            )
      )
  );

-- Fail closed if an existing unit conflicts with the complete source.
-- Missing topics are allowed and will be inserted; extra/different topics
-- or a different unit title/coding flag block all writes for review.
SELECT COUNT(DISTINCT target_unit.id)
INTO @ds_existing_conflict_count
FROM syllabi AS target_syllabus
JOIN users AS owner ON owner.id = target_syllabus.user_id AND owner.role = 'student'
JOIN units AS target_unit ON target_unit.syllabus_id = target_syllabus.id
LEFT JOIN units AS source_unit
       ON source_unit.syllabus_id = @ds_template_syllabus_id
      AND source_unit.unit_no = target_unit.unit_no
WHERE target_syllabus.subject_id = @ds_subject_id
  AND target_syllabus.analysis_status = 'completed'
  AND target_unit.unit_no BETWEEN 1 AND 6
  AND @ds_template_candidate_count > 0
  AND @ds_template_conflict_count = 0
  AND (
      source_unit.id IS NULL
      OR NOT (target_unit.title <=> source_unit.title)
      OR target_unit.has_coding <> source_unit.has_coding
      OR EXISTS (
          SELECT 1
          FROM topics AS target_topic
          WHERE target_topic.unit_id = target_unit.id
            AND NOT EXISTS (
                SELECT 1
                FROM topics AS source_topic
                WHERE source_topic.unit_id = source_unit.id
                  AND source_topic.name = target_topic.name
                  AND source_topic.topic_bank_id = target_topic.topic_bank_id
            )
      )
  );

-- Review this row before using the file. Expected for the inspected database:
-- one or more equivalent source syllabi and zero conflicts.
SELECT
    @ds_subject_id AS data_structures_subject_id,
    @ds_template_candidate_count AS complete_source_count,
    @ds_template_syllabus_id AS selected_source_syllabus_id,
    @ds_template_conflict_count AS conflicting_complete_sources,
    @ds_existing_conflict_count AS conflicting_existing_units,
    CASE
        WHEN @ds_subject_id IS NULL THEN 'SKIP: subject catalog row not found'
        WHEN @ds_template_candidate_count = 0 THEN 'SKIP: no complete six-unit source exists'
        WHEN @ds_template_conflict_count <> 0 THEN 'SKIP: complete sources disagree'
        WHEN @ds_existing_conflict_count <> 0 THEN 'SKIP: existing syllabus structures need review'
        ELSE 'READY: guarded inserts may proceed'
    END AS preflight_result;

-- Add only absent unit rows for completed student Data Structures syllabi.
INSERT INTO units (syllabus_id, subject_id, unit_no, title, has_coding)
SELECT target_syllabus.id,
       target_syllabus.subject_id,
       source_unit.unit_no,
       source_unit.title,
       source_unit.has_coding
FROM syllabi AS target_syllabus
JOIN users AS owner ON owner.id = target_syllabus.user_id AND owner.role = 'student'
JOIN units AS source_unit
  ON source_unit.syllabus_id = @ds_template_syllabus_id
 AND source_unit.unit_no BETWEEN 1 AND 6
WHERE target_syllabus.subject_id = @ds_subject_id
  AND target_syllabus.analysis_status = 'completed'
  AND @ds_template_candidate_count > 0
  AND @ds_template_conflict_count = 0
  AND @ds_existing_conflict_count = 0
  AND NOT EXISTS (
      SELECT 1
      FROM units AS existing_unit
      WHERE existing_unit.syllabus_id = target_syllabus.id
        AND existing_unit.unit_no = source_unit.unit_no
  );

-- Add only absent topic links, reusing the source's existing topic banks.
INSERT INTO topics (unit_id, name, topic_bank_id)
SELECT target_unit.id,
       source_topic.name,
       source_topic.topic_bank_id
FROM syllabi AS target_syllabus
JOIN users AS owner ON owner.id = target_syllabus.user_id AND owner.role = 'student'
JOIN units AS target_unit
  ON target_unit.syllabus_id = target_syllabus.id
 AND target_unit.unit_no BETWEEN 1 AND 6
JOIN units AS source_unit
  ON source_unit.syllabus_id = @ds_template_syllabus_id
 AND source_unit.unit_no = target_unit.unit_no
JOIN topics AS source_topic ON source_topic.unit_id = source_unit.id
WHERE target_syllabus.subject_id = @ds_subject_id
  AND target_syllabus.analysis_status = 'completed'
  AND @ds_template_candidate_count > 0
  AND @ds_template_conflict_count = 0
  AND @ds_existing_conflict_count = 0
  AND NOT EXISTS (
      SELECT 1
      FROM topics AS existing_topic
      WHERE existing_topic.unit_id = target_unit.id
        AND existing_topic.name = source_topic.name
  );

-- Add only absent Set 1 / Set 2 level rows for the mapped units.
INSERT INTO levels (unit_id, level_no, level_type, title)
SELECT target_unit.id,
       source_level.level_no,
       source_level.level_type,
       source_level.title
FROM syllabi AS target_syllabus
JOIN users AS owner ON owner.id = target_syllabus.user_id AND owner.role = 'student'
JOIN units AS target_unit
  ON target_unit.syllabus_id = target_syllabus.id
 AND target_unit.unit_no BETWEEN 1 AND 6
JOIN units AS source_unit
  ON source_unit.syllabus_id = @ds_template_syllabus_id
 AND source_unit.unit_no = target_unit.unit_no
JOIN levels AS source_level
  ON source_level.unit_id = source_unit.id
 AND source_level.level_no IN (1, 2)
WHERE target_syllabus.subject_id = @ds_subject_id
  AND target_syllabus.analysis_status = 'completed'
  AND @ds_template_candidate_count > 0
  AND @ds_template_conflict_count = 0
  AND @ds_existing_conflict_count = 0
  AND NOT EXISTS (
      SELECT 1
      FROM levels AS existing_level
      WHERE existing_level.unit_id = target_unit.id
        AND existing_level.level_no = source_level.level_no
  );

-- Post-insert check: each row should report zero missing student syllabi.
SELECT expected.unit_no,
       SUM(CASE WHEN mapped_unit.id IS NULL THEN 1 ELSE 0 END)
           AS student_syllabi_missing_this_unit
FROM (
    SELECT 1 AS unit_no UNION ALL SELECT 2 UNION ALL SELECT 3
    UNION ALL SELECT 4 UNION ALL SELECT 5 UNION ALL SELECT 6
) AS expected
JOIN syllabi AS target_syllabus
  ON target_syllabus.subject_id = @ds_subject_id
 AND target_syllabus.analysis_status = 'completed'
JOIN users AS owner
  ON owner.id = target_syllabus.user_id AND owner.role = 'student'
LEFT JOIN units AS mapped_unit
  ON mapped_unit.syllabus_id = target_syllabus.id
 AND mapped_unit.unit_no = expected.unit_no
WHERE @ds_template_candidate_count > 0
  AND @ds_template_conflict_count = 0
GROUP BY expected.unit_no
ORDER BY expected.unit_no;

COMMIT;
