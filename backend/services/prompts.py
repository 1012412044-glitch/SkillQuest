SYLLABUS_SCHEMA = {
    "type": "object",
    "properties": {
        "subject_type": {"type": "string", "enum": ["coding", "theory"]},
        "detected_language": {
            "type": ["string", "null"],
            "enum": ["python", "java", "cpp", None],
        },
        "units": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "unit_no": {"type": "integer", "minimum": 1},
                    "title": {"type": "string"},
                    "has_coding": {"type": "boolean"},
                    "topics": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["unit_no", "title", "has_coding", "topics"],
            },
        },
    },
    "required": ["subject_type", "detected_language", "units"],
}

QUESTION_FIELDS = {
    "q_type": {"type": "string", "enum": ["mcq"]},
    "difficulty": {"type": "integer", "enum": [1, 2, 3]},
    "story": {"type": "string"},
    "question_text": {"type": "string"},
    "options": {
        "type": "object",
        "properties": {key: {"type": "string"} for key in "ABCD"},
        "required": list("ABCD"),
    },
    "correct_option": {"type": "string", "enum": list("ABCD")},
    "expected_answer": {"type": "string"},
    "code_snippet": {"type": "string"},
    "language": {"type": ["string", "null"], "enum": ["python", "java", "cpp", None]},
    "starter_code": {"type": "string"},
    "reference_solution": {"type": "string"},
    "test_cases": {
        "type": "array",
        "items": {
            "type": "object",
            "properties": {"input": {"type": "string"}, "expected_output": {"type": "string"}},
            "required": ["input", "expected_output"],
        },
    },
    "explanation": {"type": "string"},
    "hint": {"type": "string"},
    "visual_type": {"type": "string", "enum": ["none", "data_structure", "diagram", "chart", "table", "gantt", "memory_blocks"]},
    "visual_data": {"type": "object"},
    "is_complex": {"type": "boolean"},
}

QUESTION_CHUNK_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": QUESTION_FIELDS,
                "required": [
                    "q_type", "difficulty", "story", "question_text", "options",
                    "correct_option", "explanation", "hint", "visual_type",
                    "visual_data", "is_complex",
                ],
            },
        },
        "revision_notes": {"type": "string"},
        "secret_clues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["questions", "revision_notes", "secret_clues"],
}


def syllabus_prompt(subject_name, extracted_text):
    return f"""Extract the real syllabus structure from this student's document.
Return only JSON matching the supplied schema. Identify numbered units and meaningful subtopics; do not invent missing material. Set has_coding only when the unit clearly includes implementation, programming, or algorithms. The subject type/language should reflect the source and selected subject.

Selected subject: {subject_name}
Syllabus text:
{extracted_text[:100000]}"""


def question_chunk_prompt(subject_name, topic_name, type_group, difficulty, count, language):
    return f"""Create exactly {count} distinct scenario-driven interview-level MCQs for this topic.
Subject: {subject_name}
Topic: {topic_name}
Difficulty: {difficulty} (1 Easy, 2 Moderate, 3 Hard)
Programming language: {language or 'not applicable'}
Test application, logic, problem solving, code tracing, debugging, or output prediction; do not test definition recall. Each question must have a realistic scenario, exactly four distinct options A-D, one correct option, a clear explanation, and a stored hint that does not reveal the answer. Avoid superficial rewrites of common question templates. Use a visual only if it genuinely helps. Return only JSON matching the supplied schema. Every item must use the requested difficulty. Do not repeat questions in this batch."""
