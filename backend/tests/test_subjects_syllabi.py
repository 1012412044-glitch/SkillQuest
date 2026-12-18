from io import BytesIO
from pathlib import Path
import secrets
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import bcrypt
from docx import Document
from flask_jwt_extended import create_access_token
from PIL import Image
import pytest
from sqlalchemy.exc import SQLAlchemyError

from app import create_app, db
from models import (
    Attempt,
    GenerationJob,
    Level,
    LevelProgress,
    LevelRun,
    LlmCallLog,
    Question,
    Subject,
    Syllabus,
    Topic,
    TopicBank,
    Unit,
    UnitAssessment,
    User,
    UserQuestionHistory,
)
from services.level_service import create_levels_for_unit
from services.bank_service import plan_generation_jobs, validate_question, QuestionValidationError
from services import llm_service


CATALOG = (
    ("JAVA", "Java", "coding", "java"),
    ("PYTHON", "Python", "coding", "python"),
    ("DATA_STRUCTURES", "Data Structures", "coding", None),
    ("OPERATING_SYSTEMS", "Operating Systems", "theory", None),
)


class TestConfig:
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    JWT_SECRET_KEY = secrets.token_urlsafe(32)
    SECRET_KEY = JWT_SECRET_KEY
    JWT_ACCESS_TOKEN_EXPIRES = False
    CORS_ORIGINS = ["http://localhost:5173"]
    MAX_SYLLABUS_FILE_SIZE = 64 * 1024
    MAX_CONTENT_LENGTH = 128 * 1024
    UPLOAD_FOLDER = ""
    QUESTION_COUNT_OPTIONS = (20, 25, 30, 35, 40)
    GEMINI_API_KEY = ""
    GEMINI_MODEL = "test-model"
    GEMINI_MAX_QUESTIONS_PER_CHUNK = 20
    LLM_DAILY_REQUEST_BUDGET = 15
    LLM_DAILY_TOKEN_BUDGET = 0
    LLM_MAX_CONCURRENT_REQUESTS = 1
    LLM_MAX_OUTPUT_TOKENS = 4096
    LLM_MAX_INPUT_CHARS = 300000
    LLM_REQUEST_TIMEOUT_MS = 90000
    LLM_MAX_RETRIES = 1
    LLM_RETRY_BASE_DELAY_SECONDS = 0
    LLM_RETRY_MAX_DELAY_SECONDS = 30
    LLM_MIN_SECONDS_BETWEEN_CALLS = 0
    LLM_CONCURRENCY_WAIT_SECONDS = 0
    LLM_CONCURRENCY_POLL_SECONDS = 0.01
    SYLLABUS_ANALYSIS_BACKGROUND = False
    # Keep assertions for the pre-slot selector deterministic; progressive behavior
    # is enabled explicitly in the new slot-plan tests.
    SET_DIFFICULTY_MODE = "mixed"


@pytest.fixture
def app(tmp_path):
    config = type(
        "TemporaryTestConfig",
        (TestConfig,),
        {"UPLOAD_FOLDER": str(tmp_path)},
    )
    test_app = create_app(config)
    with test_app.app_context():
        db.create_all()
        for code, name, subject_type, language in CATALOG:
            db.session.add(
                Subject(
                    code=code,
                    name=name,
                    subject_type=subject_type,
                    language=language,
                )
            )
        db.session.commit()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def create_account(app, role="student"):
    with app.app_context():
        user = User(
            name="Temporary Test Account",
            email=f"{secrets.token_hex(10)}@example.invalid",
            password_hash=bcrypt.hashpw(b"test-only-password", bcrypt.gensalt()).decode(),
            role=role,
            total_xp=0,
        )
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id), additional_claims={"role": role})
        return user.id, {"Authorization": f"Bearer {token}"}


def create_gameplay_level(
    app, *, subject_id=1, question_total=50, time_limit=180, question_difficulties=None, question_hint="Think about how the stored concept applies."
):
    """Create isolated, stored MCQs for gameplay API tests."""
    user_id, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=subject_id,
            file_name="gameplay-test.txt",
            storage_name=f"{secrets.token_hex(16)}.txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=1,
            extracted_text="Test syllabus",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(
            syllabus_id=syllabus.id,
            subject_id=subject_id,
            unit_no=1,
            title="Gameplay test unit",
            has_coding=subject_id != 4,
        )
        bank = TopicBank(
            topic_key=f"gameplay-test-{secrets.token_hex(8)}",
            name="Gameplay test topic",
            status="ready",
            generated_count=question_total,
            secret_clues=["A test-only clue"],
        )
        db.session.add_all([unit, bank])
        db.session.flush()
        topic = Topic(unit_id=unit.id, name="Gameplay test topic", topic_bank_id=bank.id)
        db.session.add(topic)
        db.session.flush()
        levels = create_levels_for_unit(unit)
        difficulties = question_difficulties or [1] * question_total
        for index in range(question_total):
            db.session.add(
                Question(
                    topic_bank_id=bank.id,
                    q_type="mcq",
                    difficulty=difficulties[index],
                    question_text=f"Saved gameplay test question {index + 1}?",
                    options={"A": "Correct option", "B": "Wrong one", "C": "Wrong two", "D": "Wrong three"},
                    correct_option="A",
                    explanation="The saved answer is A.",
                    hint=question_hint,
                    reference_solution="must never be sent",
                    expected_answer="must never be sent",
                    time_limit_sec=time_limit,
                    content_hash=secrets.token_hex(32),
                )
            )
        db.session.commit()
        level_id = levels[0].id
    return user_id, headers, level_id


def start_gameplay_run(client, headers, level_id):
    response = client.post(
        f"/api/levels/{level_id}/runs",
        headers=headers,
        json={},
    )
    assert response.status_code == 201, response.json
    return response.json["data"]["run_id"]


def next_gameplay_question(client, headers, run_id):
    """Resolve student prompts as No so shared gameplay helpers can continue."""
    for _ in range(32):
        response = client.get(f"/api/runs/{run_id}/next", headers=headers)
        assert response.status_code == 200, response.json
        data = response.json["data"]
        if data.get("pending_topic_offer"):
            offer = data["pending_topic_offer"]
            choice = client.post(
                f"/api/runs/{run_id}/topic-difficulty", headers=headers,
                json={"topic_id": offer["topic_id"], "choice": "decline"},
            )
            assert choice.status_code == 200, choice.json
            continue
        if data.get("pending_offer"):
            choice = client.post(
                f"/api/runs/{run_id}/difficulty-mode", headers=headers,
                json={"choice": "decline"},
            )
            assert choice.status_code == 200, choice.json
            continue
        return data
    raise AssertionError("Too many unresolved gameplay offers")


def submit_wrong_answers(client, headers, run_id, count):
    attempt_ids = []
    question_ids = []
    for _ in range(count):
        served = next_gameplay_question(client, headers, run_id)
        attempt_ids.append(served["attempt_id"])
        question_ids.append(served["question"]["id"])
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "B"}
        )
        assert submitted.status_code == 200
        assert submitted.json["data"]["is_correct"] is False
    return attempt_ids, question_ids


def complete_set(client, headers, run_id, correct_count):
    """Submit all 25 answers for one isolated set and return its last response."""
    last_response = None
    for index in range(25):
        question = next_gameplay_question(client, headers, run_id)
        assert question["finished"] is False
        answer = "A" if index < correct_count else "B"
        last_response = client.post(
            f"/api/attempts/{question['attempt_id']}/submit",
            headers=headers,
            json={"answer": answer},
        )
        assert last_response.status_code == 200, last_response.json
    return last_response


def make_minimal_pdf(text):
    """Build a small real text PDF without adding a test-only PDF dependency."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length " + str(len(content)).encode("ascii") + b" >>\nstream\n" + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    parts = [b"%PDF-1.4\n"]
    offsets = []
    for index, body in enumerate(objects, start=1):
        offsets.append(sum(map(len, parts)))
        parts.extend((f"{index} 0 obj\n".encode("ascii"), body, b"\nendobj\n"))
    xref_offset = sum(map(len, parts))
    parts.append(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    parts.extend(f"{offset:010d} 00000 n \n".encode("ascii") for offset in offsets)
    parts.append(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_offset}\n%%EOF\n".encode("ascii")
    )
    return b"".join(parts)


def test_authenticated_student_lists_four_catalog_subjects_and_empty_syllabi(app, client):
    _, headers = create_account(app)

    subjects = client.get("/api/subjects", headers=headers)
    syllabi = client.get("/api/syllabi", headers=headers)

    assert subjects.status_code == 200
    assert [subject["name"] for subject in subjects.json["data"]] == [
        "Java",
        "Python",
        "Data Structures",
        "Operating Systems",
    ]
    assert all(subject["latest_syllabus"] is None for subject in subjects.json["data"])
    assert syllabi.status_code == 200
    assert syllabi.json["data"] == []


def test_subject_list_loads_latest_syllabus_with_analysis_lease_fields(app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=1,
            file_name="latest.txt",
            storage_name=f"{secrets.token_hex(16)}.txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=12,
            extracted_text="saved syllabus",
            status="processed",
            analysis_status="failed",
            analysis_error="previous attempt failed",
            analysis_started_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    result = client.get("/api/subjects", headers=headers)
    assert result.status_code == 200
    java = next(item for item in result.json["data"] if item["id"] == 1)
    assert java["latest_syllabus"]["id"] == syllabus_id
    assert java["latest_syllabus"]["analysis_status"] == "failed"


def test_anonymous_requests_cannot_access_subject_or_syllabus_endpoints(client):
    assert client.get("/api/subjects").status_code == 401
    assert client.get("/api/syllabi").status_code == 401
    assert client.post("/api/subjects/1/syllabus").status_code == 401


@pytest.mark.parametrize(("subject_id", "subject_name"), [(1, "Java"), (3, "Data Structures")])
def test_student_can_upload_text_syllabus_and_it_is_owned_and_extracted(app, client, subject_id, subject_name):
    user_id, headers = create_account(app)
    response = client.post(
        f"/api/subjects/{subject_id}/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"Unit 1: Classes\nTopic: Objects"), "intro.txt", "text/plain")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    record = response.json["data"]
    assert record["status"] == "processed"
    assert record["subject_id"] == subject_id
    assert record["user_id"] == user_id
    assert record["file_type"] == "text"
    assert record["file_name"] == "intro.txt"
    assert record["extracted_text"] == "Unit 1: Classes\nTopic: Objects"

    with app.app_context():
        saved = db.session.get(Syllabus, record["id"])
        assert saved is not None
        assert saved.user_id == user_id
        assert saved.subject.name == subject_name
        assert (tmp_path := (app.config["UPLOAD_FOLDER"] + "/" + saved.storage_name))
        assert "intro.txt" not in saved.storage_name
        assert __import__("pathlib").Path(tmp_path).is_file()


@pytest.mark.parametrize(
    ("content", "expected_status", "expected_file_status"),
    [(b"", 400, None), (b" \n\t", 201, "failed")],
)
def test_empty_or_whitespace_text_upload_has_a_clear_error(app, client, content, expected_status, expected_file_status):
    _, headers = create_account(app)
    response = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(content), "empty.txt", "text/plain")},
        content_type="multipart/form-data",
    )

    assert response.status_code == expected_status
    if expected_file_status is None:
        assert response.json["message"] == "The selected file is empty."
        return
    assert response.json["data"]["status"] == expected_file_status
    assert response.json["data"]["text_available"] is False
    assert response.json["data"]["error_message"] == "No readable text was found in this file."


def test_docx_upload_is_extracted(app, client):
    _, headers = create_account(app)
    document_buffer = BytesIO()
    document = Document()
    document.add_paragraph("Unit 1: Operating Systems")
    document.save(document_buffer)

    response = client.post(
        "/api/subjects/4/syllabus",
        headers=headers,
        data={
            "file": (
                BytesIO(document_buffer.getvalue()),
                "os.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.json["data"]["file_type"] == "text"
    assert "Operating Systems" in response.json["data"]["extracted_text"]


def test_pdf_upload_validation_accepts_pdf_and_extracts_without_gemini(monkeypatch, app, client):
    _, headers = create_account(app)
    monkeypatch.setattr("routes.syllabi.extract_text", lambda _path, _extension: "PDF extracted text")

    response = client.post(
        "/api/subjects/2/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"%PDF-1.7\nfixture bytes"), "python.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.json["data"]["file_type"] == "pdf"
    assert response.json["data"]["extracted_text"] == "PDF extracted text"


@pytest.mark.parametrize(
    ("extension", "mime_type", "image_format"),
    [("jpg", "image/jpeg", "JPEG"), ("jpeg", "image/jpeg", "JPEG")],
)
def test_jpeg_upload_is_stored_when_ocr_is_pending(monkeypatch, app, client, extension, mime_type, image_format):
    from services.file_parser import ExtractionPending

    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (4, 4), color="white").save(image_buffer, format=image_format)

    def ocr_unavailable(_path, _extension):
        raise ExtractionPending("Tesseract OCR executable is not installed.")

    monkeypatch.setattr("routes.syllabi.extract_text", ocr_unavailable)
    response = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={
            "file": (
                BytesIO(image_buffer.getvalue()),
                f"scan.{extension}",
                mime_type,
            )
        },
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.json["data"]["file_type"] == "image"
    assert response.json["data"]["status"] == "uploaded"
    assert response.json["data"]["text_available"] is False


def test_image_upload_is_stored_when_ocr_executable_is_unavailable(monkeypatch, app, client):
    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

    def ocr_unavailable(_path, _extension):
        from services.file_parser import ExtractionPending

        raise ExtractionPending("OCR pending")

    monkeypatch.setattr("routes.syllabi.extract_text", ocr_unavailable)
    response = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={"file": (BytesIO(image_buffer.getvalue()), "scan.png", "image/png")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.json["data"]["file_type"] == "image"
    assert response.json["data"]["status"] == "uploaded"
    assert response.json["data"]["error_message"] == "OCR pending"
    assert response.json["data"]["text_available"] is False


def test_retry_image_extraction_saves_text_locally_without_running_analysis(monkeypatch, app, client):
    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

    def ocr_unavailable(_path, _extension):
        from services.file_parser import ExtractionPending

        raise ExtractionPending("Tesseract OCR executable is missing.")

    monkeypatch.setattr("routes.syllabi.extract_text", ocr_unavailable)
    upload = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={"file": (BytesIO(image_buffer.getvalue()), "scan.png", "image/png")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]

    monkeypatch.setattr(
        "routes.syllabi.extract_text",
        lambda _path, _extension: "OCR extracted syllabus text",
    )
    monkeypatch.setattr(
        "routes.analysis.extract_syllabus_structure",
        lambda *_args: pytest.fail("local extraction must not start Gemini analysis"),
    )
    retry = client.post(f"/api/syllabi/{syllabus_id}/extract", headers=headers)

    assert retry.status_code == 200
    assert retry.json["data"]["status"] == "processed"
    assert retry.json["data"]["text_available"] is True
    assert "Click Analyze with Gemini" in retry.json["message"]
    assert "extracted_text" not in retry.json["data"]
    with app.app_context():
        syllabus = db.session.get(Syllabus, syllabus_id)
        assert syllabus.extracted_text == "OCR extracted syllabus text"
        assert syllabus.analysis_status == "pending"
        assert Unit.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_retry_extraction_keeps_pending_status_when_tesseract_is_missing(monkeypatch, app, client):
    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

    def ocr_unavailable(_path, _extension):
        from services.file_parser import ExtractionPending

        raise ExtractionPending("Tesseract OCR executable is not installed.")

    monkeypatch.setattr("routes.syllabi.extract_text", ocr_unavailable)
    upload = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={"file": (BytesIO(image_buffer.getvalue()), "scan.png", "image/png")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]

    retry = client.post(f"/api/syllabi/{syllabus_id}/extract", headers=headers)

    assert retry.status_code == 409
    assert retry.json["data"]["status"] == "uploaded"
    assert retry.json["data"]["text_available"] is False
    assert "Tesseract OCR executable is not installed" in retry.json["message"]
    with app.app_context():
        syllabus = db.session.get(Syllabus, syllabus_id)
        assert syllabus.status == "uploaded"
        assert syllabus.extracted_text is None


def test_retry_extraction_persists_parser_error_for_user(monkeypatch, app, client):
    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

    def no_readable_text(_path, _extension):
        from services.file_parser import ExtractionError

        raise ExtractionError("No readable text was found in this file.")

    monkeypatch.setattr("routes.syllabi.extract_text", no_readable_text)
    upload = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={"file": (BytesIO(image_buffer.getvalue()), "blank.png", "image/png")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]

    retry = client.post(f"/api/syllabi/{syllabus_id}/extract", headers=headers)

    assert retry.status_code == 422
    assert retry.json["data"]["status"] == "failed"
    assert retry.json["data"]["error_message"] == "No readable text was found in this file."
    with app.app_context():
        syllabus = db.session.get(Syllabus, syllabus_id)
        assert syllabus.status == "failed"
        assert syllabus.extracted_text is None


def test_invalid_signature_and_extension_are_rejected(client, app):
    _, headers = create_account(app)
    response = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"not a PDF"), "malformed.pdf", "application/pdf")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 415
    assert Syllabus.query.count() == 0


def test_oversized_syllabus_is_rejected(client, app):
    _, headers = create_account(app)
    response = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"a" * (65 * 1024)), "large.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 413
    assert Syllabus.query.count() == 0


def test_student_cannot_read_or_delete_another_students_syllabus(app, client):
    owner_id, owner_headers = create_account(app)
    _, other_headers = create_account(app)
    upload = client.post(
        "/api/subjects/1/syllabus",
        headers=owner_headers,
        data={"file": (BytesIO(b"Private syllabus"), "private.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]

    assert client.get(f"/api/syllabi/{syllabus_id}", headers=other_headers).status_code == 404
    assert client.delete(f"/api/syllabi/{syllabus_id}", headers=other_headers).status_code == 404
    assert client.post(f"/api/syllabi/{syllabus_id}/extract", headers=other_headers).status_code == 404
    assert client.get("/api/syllabi", headers=other_headers).json["data"] == []

    with app.app_context():
        assert Syllabus.query.filter_by(user_id=owner_id).count() == 1


def test_owner_delete_preserves_shared_question_bank_for_other_students(app, client):
    user_id, headers, level_id = create_gameplay_level(
        app, subject_id=3, question_total=25
    )
    other_user_id, _other_headers = create_account(app)
    with app.app_context():
        level = db.session.get(Level, level_id)
        unit = db.session.get(Unit, level.unit_id)
        syllabus = db.session.get(Syllabus, unit.syllabus_id)
        bank_id = Topic.query.filter_by(unit_id=unit.id).first().topic_bank_id
        question_id = Question.query.filter_by(topic_bank_id=bank_id).first().id
        stored_file = Path(app.config["UPLOAD_FOLDER"]) / syllabus.storage_name
        stored_file.write_bytes(b"stored test image")

        other_syllabus = Syllabus(
            user_id=other_user_id,
            subject_id=3,
            file_name="other-student.txt",
            storage_name=f"{secrets.token_hex(16)}.txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=1,
            extracted_text="Other student's syllabus",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(other_syllabus)
        db.session.flush()
        other_syllabus_id = other_syllabus.id
        other_unit = Unit(
            syllabus_id=other_syllabus.id,
            subject_id=3,
            unit_no=1,
            title="Other student's unit",
            has_coding=True,
        )
        db.session.add(other_unit)
        db.session.flush()
        db.session.add(
            Topic(unit_id=other_unit.id, name="Shared topic", topic_bank_id=bank_id)
        )

        assessment = UnitAssessment(
            user_id=user_id,
            unit_id=unit.id,
            status="failed",
            question_count=50,
            correct_count=20,
        )
        db.session.add(assessment)
        db.session.flush()
        run = LevelRun(
            user_id=user_id,
            level_id=level_id,
            assessment_id=assessment.id,
            set_number=1,
            difficulty_mode="beginner",
            question_count=25,
            status="failed",
            answered_count=1,
            correct_count=0,
            score_pct=0,
        )
        db.session.add(run)
        db.session.flush()
        db.session.add_all(
            [
                Attempt(
                    run_id=run.id,
                    user_id=user_id,
                    level_id=level_id,
                    question_id=question_id,
                    seq_no=1,
                    served_difficulty=1,
                    submitted_answer="B",
                    outcome="wrong",
                    is_correct=False,
                ),
                UserQuestionHistory(
                    user_id=user_id,
                    question_id=question_id,
                    run_id=run.id,
                ),
                LevelProgress(
                    user_id=user_id,
                    level_id=level_id,
                    status="unlocked",
                    best_score_pct=0,
                    runs_count=1,
                ),
                GenerationJob(
                    topic_bank_id=bank_id,
                    chunk_no=1,
                    type_group="mcq",
                    difficulty=1,
                    requested_count=20,
                    status="paused",
                ),
            ]
        )
        account = db.session.get(User, user_id)
        account.total_xp = 60
        db.session.commit()
        syllabus_id = syllabus.id

    deleted = client.delete(f"/api/syllabi/{syllabus_id}", headers=headers)

    assert deleted.status_code == 200, deleted.json
    assert deleted.json["success"] is True
    assert deleted.json["data"] == {
        "id": syllabus_id,
        "file_deleted": True,
    }
    assert "shared question banks were preserved" in deleted.json["message"].lower()
    with app.app_context():
        assert db.session.get(Syllabus, syllabus_id) is None
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 0
        assert Topic.query.count() == 1
        assert Level.query.filter_by(id=level_id).count() == 0
        assert LevelRun.query.count() == 0
        assert Attempt.query.count() == 0
        assert UserQuestionHistory.query.count() == 0
        assert LevelProgress.query.count() == 0
        assert UnitAssessment.query.count() == 0
        assert TopicBank.query.filter_by(id=bank_id).count() == 1
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 25
        assert GenerationJob.query.filter_by(topic_bank_id=bank_id).count() == 1
        assert Syllabus.query.filter_by(id=other_syllabus_id, user_id=other_user_id).count() == 1
        assert Unit.query.filter_by(syllabus_id=other_syllabus_id).count() == 1
        assert db.session.get(User, user_id).total_xp == 60
        assert not stored_file.exists()


def test_owner_delete_works_when_assessment_migration_is_not_applied(monkeypatch, app, client):
    user_id, headers, level_id = create_gameplay_level(
        app, subject_id=3, question_total=25
    )
    with app.app_context():
        level = db.session.get(Level, level_id)
        unit = db.session.get(Unit, level.unit_id)
        syllabus_id = unit.syllabus_id

    class LegacySchemaInspector:
        @staticmethod
        def has_table(_table_name):
            return False

    monkeypatch.setattr("routes.syllabi.inspect", lambda _engine: LegacySchemaInspector())
    deleted = client.delete(f"/api/syllabi/{syllabus_id}", headers=headers)

    assert deleted.status_code == 200, deleted.json
    with app.app_context():
        assert Syllabus.query.filter_by(id=syllabus_id).count() == 0
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 0
        assert Level.query.filter_by(id=level_id).count() == 0
        assert TopicBank.query.count() == 1
        assert Question.query.count() == 25


def test_owner_delete_preserves_an_active_generation_job_and_bank(app, client):
    _user_id, headers, level_id = create_gameplay_level(
        app, subject_id=3, question_total=25
    )
    with app.app_context():
        level = db.session.get(Level, level_id)
        unit = db.session.get(Unit, level.unit_id)
        syllabus_id = unit.syllabus_id
        topic = Topic.query.filter_by(unit_id=unit.id).first()
        bank_id = topic.topic_bank_id
        db.session.add(
            GenerationJob(
                topic_bank_id=topic.topic_bank_id,
                chunk_no=1,
                type_group="mcq",
                difficulty=1,
                requested_count=20,
                status="running",
            )
        )
        db.session.commit()

    deleted = client.delete(f"/api/syllabi/{syllabus_id}", headers=headers)

    assert deleted.status_code == 200, deleted.json
    with app.app_context():
        assert Syllabus.query.filter_by(id=syllabus_id).count() == 0
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 0
        assert TopicBank.query.filter_by(id=bank_id).count() == 1
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 25
        assert GenerationJob.query.filter_by(status="running").count() == 1


def test_teacher_cannot_use_student_subject_or_syllabus_endpoints(app, client):
    _, headers = create_account(app, role="teacher")
    assert client.get("/api/subjects", headers=headers).status_code == 403
    assert client.get("/api/syllabi", headers=headers).status_code == 403


def test_missing_gemini_key_blocks_explicit_analysis_without_ai_or_records(app, client):
    _, headers = create_account(app)
    upload = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"Unit 1: Real content"), "real.txt", "text/plain")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]
    analysis = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert analysis.status_code == 503
    assert analysis.json["data"]["gemini_configured"] is False
    with app.app_context():
        assert Unit.query.count() == 0
        assert Topic.query.count() == 0
        assert TopicBank.query.count() == 0
        assert GenerationJob.query.count() == 0
        assert Question.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_analysis_reports_pending_extraction_before_gemini_configuration(monkeypatch, app, client):
    _, headers = create_account(app)
    image_buffer = BytesIO()
    Image.new("RGB", (2, 2), color="white").save(image_buffer, format="PNG")

    def ocr_unavailable(_path, _extension):
        from services.file_parser import ExtractionPending

        raise ExtractionPending("Tesseract OCR executable is not installed.")

    monkeypatch.setattr("routes.syllabi.extract_text", ocr_unavailable)
    upload = client.post(
        "/api/subjects/3/syllabus",
        headers=headers,
        data={"file": (BytesIO(image_buffer.getvalue()), "pending.png", "image/png")},
        content_type="multipart/form-data",
    )
    syllabus_id = upload.json["data"]["id"]
    monkeypatch.setattr(
        "routes.analysis.extract_syllabus_structure",
        lambda *_args: pytest.fail("analysis must not run without extracted text"),
    )

    response = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert response.status_code == 409
    assert response.json["data"]["file_status"] == "uploaded"
    assert response.json["data"]["text_available"] is False
    assert "Retry text extraction" in response.json["message"]
    with app.app_context():
        assert Unit.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_new_topic_generation_is_blocked_when_gemini_key_is_empty(app, client):
    _, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=User.query.order_by(User.id.desc()).first().id,
            subject_id=1,
            file_name="real.txt",
            storage_name="a" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=4,
            extracted_text="Real syllabus",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(syllabus_id=syllabus.id, subject_id=1, unit_no=1, title="Real unit", has_coding=True)
        db.session.add(unit)
        db.session.flush()
        bank = TopicBank(topic_key="java::real-topic::java::code", name="Real topic", category="Java", language="java", has_coding=True)
        db.session.add(bank)
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Real topic", topic_bank_id=bank.id))
        db.session.commit()
        bank_id = bank.id

    response = client.post(f"/api/topic-banks/{bank_id}/generate", headers=headers)
    assert response.status_code == 503
    assert response.json["data"]["gemini_configured"] is False
    with app.app_context():
        assert GenerationJob.query.count() == 0
        assert Question.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_ready_topic_bank_is_reused_without_gemini(app, client):
    _, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=User.query.order_by(User.id.desc()).first().id,
            subject_id=1,
            file_name="real.txt",
            storage_name="b" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=4,
            extracted_text="Real syllabus",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(syllabus_id=syllabus.id, subject_id=1, unit_no=1, title="Real unit", has_coding=False)
        db.session.add(unit)
        db.session.flush()
        bank = TopicBank(topic_key="java::existing-topic::none::theory", name="Existing topic", category="Java", status="ready", generated_count=1)
        db.session.add(bank)
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Existing topic", topic_bank_id=bank.id))
        db.session.flush()
        db.session.add(
            Question(
                topic_bank_id=bank.id,
                q_type="mcq",
                difficulty=1,
                question_text="Stored test question for reuse check",
                options={"A": "one", "B": "two", "C": "three", "D": "four"},
                correct_option="A",
                explanation="Stored test answer explanation.",
                content_hash="d" * 64,
            )
        )
        db.session.commit()
        bank_id = bank.id

    response = client.post(f"/api/topic-banks/{bank_id}/generate", headers=headers)
    assert response.status_code == 200
    assert "reused" in response.json["message"]
    with app.app_context():
        assert GenerationJob.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_second_students_analysis_reuses_shared_bank_questions(monkeypatch, app, client):
    second_user_id, second_headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        bank = TopicBank(
            topic_key="data-structures::shared-concept::none::theory",
            name="Shared Concept",
            category="Data Structures",
            status="ready",
            generated_count=1,
            target_count=1,
        )
        db.session.add(bank)
        db.session.flush()
        db.session.add(
            Question(
                topic_bank_id=bank.id,
                q_type="mcq",
                difficulty=1,
                question_text="Shared reusable question",
                options={"A": "One", "B": "Two", "C": "Three", "D": "Four"},
                correct_option="A",
                explanation="Stored explanation.",
                content_hash="e" * 64,
            )
        )
        syllabus = Syllabus(
            user_id=second_user_id,
            subject_id=3,
            file_name="same-concept.txt",
            storage_name="g" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=18,
            extracted_text="Shared concept text",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id
        bank_id = bank.id

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{"unit_no": 1, "title": "Shared unit", "has_coding": False, "topics": ["Shared Concept"]}],
    }
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    analyzed = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=second_headers)

    assert analyzed.status_code == 200
    assert analyzed.json["data"]["units"][0]["topics"][0]["topic_bank_id"] == bank_id
    with app.app_context():
        assert TopicBank.query.count() == 1
        assert Question.query.filter_by(topic_bank_id=bank_id).count() == 1
        assert GenerationJob.query.count() == 0


def test_level_map_uses_only_real_units_and_run_waits_for_real_questions(app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=1,
            file_name="real.txt",
            storage_name="c" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=4,
            extracted_text="Actual Unit Only",
            status="processed",
            analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(syllabus_id=syllabus.id, subject_id=1, unit_no=7, title="Actual Unit Only", has_coding=False)
        db.session.add(unit)
        db.session.flush()
        bank = TopicBank(topic_key="java::only-real-topic::none::theory", name="Only real topic", category="Java")
        db.session.add(bank)
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Only real topic", topic_bank_id=bank.id))
        db.session.flush()
        levels = create_levels_for_unit(unit)
        db.session.commit()
        unit_id = unit.id
        level_id = levels[0].id
        syllabus_id = syllabus.id

    units_response = client.get("/api/subjects/1/units", headers=headers)
    levels_response = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    level_detail = client.get(f"/api/levels/{level_id}", headers=headers)
    invalid_count = client.post(
        f"/api/levels/{level_id}/runs",
        headers=headers,
        json={"question_count": 25},
    )
    start_response = client.post(
        f"/api/levels/{level_id}/runs",
        headers=headers,
        json={},
    )

    assert units_response.status_code == 200
    assert len(units_response.json["data"]) == 1
    assert units_response.json["data"][0]["title"] == "Actual Unit Only"
    assert levels_response.status_code == 200
    assert len(levels_response.json["data"]["levels"]) == 2
    assert levels_response.json["data"]["levels"][0]["status"] == "unlocked"
    assert level_detail.status_code == 200
    assert level_detail.json["data"]["status"] == "unlocked"
    assert invalid_count.status_code == 400
    assert start_response.status_code == 409
    assert start_response.json["data"]["available_questions"] == 0
    with app.app_context():
        assert LevelRun.query.count() == 0
        assert Syllabus.query.filter_by(id=syllabus_id).count() == 1


def test_explicit_analysis_saves_only_detected_structure_and_queues_generation(monkeypatch, app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="source.txt",
            storage_name="e" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="Unit information from test fixture",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [
            {
                "unit_no": 7,
                "title": "Detected Real Unit",
                "has_coding": False,
                "topics": ["Detected Real Topic"],
            }
        ],
    }
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    response = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert response.status_code == 200
    assert response.json["data"]["units"][0]["title"] == "Detected Real Unit"
    assert response.json["data"]["units"][0]["subject_id"] == 3
    assert len(response.json["data"]["units"][0]["levels"]) == 2
    listed_units = client.get("/api/subjects/3/units", headers=headers)
    assert listed_units.status_code == 200
    assert listed_units.json["data"][0]["subject_id"] == 3
    with app.app_context():
        assert Unit.query.count() == 1
        assert Unit.query.one().subject_id == 3
        assert Topic.query.count() == 1
        assert TopicBank.query.count() == 1
        assert GenerationJob.query.count() == 5
        assert max(job.requested_count for job in GenerationJob.query.all()) <= 20
        assert sum(job.requested_count for job in GenerationJob.query.all()) == 80
        assert Question.query.count() == 0
        assert LlmCallLog.query.count() == 0


def test_provider_network_failure_is_logged_against_the_syllabus(app, client, monkeypatch):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "mock-key-never-used-on-network"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="network-failure.txt",
            storage_name="n" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="1. Arrays\n- Indexing\n- Traversal",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            raise llm_service.httpx.ConnectError("simulated transport failure")

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    monkeypatch.setattr(llm_service.time, "sleep", lambda _seconds: None)
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert result.status_code == 502
    assert result.json["data"]["error_code"] == "provider_network_error"
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        rows = LlmCallLog.query.filter_by(syllabus_id=syllabus_id).order_by(LlmCallLog.id).all()
        assert saved.analysis_status == "failed"
        assert saved.analysis_error == "provider_network_error"
        assert saved.extracted_text == "1. Arrays\n- Indexing\n- Traversal"
        assert [row.attempt_no for row in rows] == [1, 2]
        assert [row.is_retry for row in rows] == [False, True]
        assert all(row.http_status is None and row.error == "provider_network_error" for row in rows)


def test_successful_gemini_analysis_records_syllabus_and_attempt_context(app, client, monkeypatch):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "mock-key-never-used-on-network"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="provider-success.txt",
            storage_name="p" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="1. Arrays\n- Indexing",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{"unit_no": 1, "title": "Arrays", "has_coding": False, "topics": ["Indexing"]}],
    }

    class FakeClient:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            return SimpleNamespace(parsed=structure, usage_metadata=None)

    monkeypatch.setattr(llm_service.genai, "Client", FakeClient)
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert result.status_code == 200
    assert result.json["data"]["analysis_status"] == "completed"
    assert result.json["data"]["units"][0]["title"] == "Arrays"
    with app.app_context():
        log = LlmCallLog.query.filter_by(syllabus_id=syllabus_id).one()
        assert log.purpose == "syllabus"
        assert log.model == "test-model"
        assert log.ok is True
        assert log.attempt_no == 1
        assert log.is_retry is False


def test_background_analysis_is_pollable_and_duplicate_post_is_deduplicated(app, client, monkeypatch):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        app.config["SYLLABUS_ANALYSIS_BACKGROUND"] = True
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="background.txt",
            storage_name="w" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="1. Arrays\n- Indexing",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{"unit_no": 1, "title": "Arrays", "has_coding": False, "topics": ["Indexing"]}],
    }
    workers = []

    class DeferredThread:
        def __init__(self, target, args, **_kwargs):
            self.target = target
            self.args = args
            workers.append(self)

        def start(self):
            return None

    monkeypatch.setattr("routes.analysis.Thread", DeferredThread)
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)

    queued = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    duplicate = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert queued.status_code == 202
    assert queued.json["data"]["analysis_status"] == "running"
    assert duplicate.status_code == 409
    assert len(workers) == 1

    workers[0].target(*workers[0].args)
    listed = client.get("/api/syllabi", headers=headers)
    assert listed.status_code == 200
    assert listed.json["data"][0]["analysis_status"] == "completed"
    with app.app_context():
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 1
        assert Topic.query.count() == 1


def test_invalid_structure_is_reported_and_does_not_create_units(app, client, monkeypatch):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="invalid-structure.txt",
            storage_name="v" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="1. Arrays\n- Indexing",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    monkeypatch.setattr(
        "routes.analysis.extract_syllabus_structure",
        lambda *_args, **_kwargs: {"subject_type": "theory", "detected_language": None, "units": []},
    )
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert result.status_code == 502
    assert result.json["data"]["error_code"] == "invalid_analysis_response"
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.analysis_status == "failed"
        assert saved.analysis_error == "invalid_analysis_response"
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 0


def test_analysis_retry_upserts_units_without_deleting_saved_learning_history(app, client, monkeypatch):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="history-preservation.txt",
            storage_name="h" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=20,
            extracted_text="1. Arrays\n- Traversal",
            status="processed",
            analysis_status="failed",
            analysis_error="provider_network_error",
        )
        db.session.add(syllabus)
        db.session.flush()
        unit = Unit(
            syllabus_id=syllabus.id,
            subject_id=3,
            unit_no=1,
            title="Old unit title",
            has_coding=False,
        )
        bank = TopicBank(
            topic_key="history-preservation::topic",
            name="Traversal",
            category="Data Structures",
            status="pending",
        )
        db.session.add_all([unit, bank])
        db.session.flush()
        db.session.add(Topic(unit_id=unit.id, name="Traversal", topic_bank_id=bank.id))
        levels = create_levels_for_unit(unit)
        db.session.add(LevelProgress(
            user_id=user_id,
            level_id=levels[0].id,
            status="passed",
            best_score_pct=90,
            runs_count=1,
        ))
        db.session.commit()
        syllabus_id, old_unit_id, old_level_id = syllabus.id, unit.id, levels[0].id

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{
            "unit_no": 1,
            "title": "Updated arrays unit",
            "has_coding": False,
            "topics": ["Traversal", "Indexing"],
        }],
    }
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert result.status_code == 200
    with app.app_context():
        units = Unit.query.filter_by(syllabus_id=syllabus_id).all()
        assert len(units) == 1
        assert units[0].id == old_unit_id
        assert units[0].title == "Updated arrays unit"
        assert Topic.query.filter_by(unit_id=old_unit_id).count() == 2
        progress = LevelProgress.query.filter_by(user_id=user_id, level_id=old_level_id).one()
        assert progress.status == "passed"
        assert progress.best_score_pct == 90


def test_failed_analysis_is_retryable_without_reupload_and_saves_no_partial_units(monkeypatch, app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
        syllabus = Syllabus(
            user_id=user_id,
            subject_id=3,
            file_name="retry-source.txt",
            storage_name="f" * 32 + ".txt",
            file_extension=".txt",
            file_type="text",
            file_size_bytes=24,
            extracted_text="Saved syllabus text for retry",
            status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    def fail_once(*_args, **_kwargs):
        raise RuntimeError("provider connection dropped")

    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", fail_once)
    failed = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert failed.status_code == 502
    assert failed.json["data"]["analysis_status"] == "failed"
    assert "provider connection dropped" not in failed.json["message"]
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.analysis_status == "failed"
        assert saved.extracted_text == "Saved syllabus text for retry"
        assert Unit.query.count() == 0

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{"unit_no": 1, "title": "Retry unit", "has_coding": False, "topics": ["Retry topic"]}],
    }
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    retried = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert retried.status_code == 200
    assert retried.json["data"]["analysis_status"] == "completed"
    assert retried.json["data"]["units"][0]["title"] == "Retry unit"


def test_polling_recovers_stale_analysis_without_starting_gemini(monkeypatch, app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id, subject_id=3, file_name="stale.txt", storage_name="s" * 32 + ".txt",
            file_extension=".txt", file_type="text", file_size_bytes=8,
            extracted_text="stale text", status="processed", analysis_status="running",
            analysis_started_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=2),
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    monkeypatch.setattr(
        "routes.analysis.extract_syllabus_structure",
        lambda *_args, **_kwargs: pytest.fail("polling must never start Gemini"),
    )
    result = client.get("/api/syllabi", headers=headers)
    assert result.status_code == 200
    assert result.json["data"][0]["analysis_status"] == "failed"
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.analysis_status == "failed"
        assert saved.extracted_text == "stale text"

    structure = {
        "subject_type": "theory",
        "detected_language": None,
        "units": [{"unit_no": 1, "title": "Recovered unit", "has_coding": False, "topics": ["Recovered topic"]}],
    }
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "configured-only-for-stub-test"
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    retried = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert retried.status_code == 200
    assert retried.json["data"]["analysis_status"] == "completed"
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.extracted_text == "stale text"
        assert Unit.query.filter_by(syllabus_id=syllabus_id).count() == 1


def test_teacher_llm_usage_report_is_aggregate_and_role_protected(app, client):
    _, teacher_headers = create_account(app, role="teacher")
    student_id, student_headers = create_account(app)
    with app.app_context():
        db.session.add(LlmCallLog(
            purpose="syllabus", model="test-model", ok=True, user_id=student_id,
            prompt_tokens=12, input_tokens=12, estimated_input_tokens=10, output_tokens=5,
            total_tokens=17, reserved_tokens=17, usage_quality="exact", is_retry=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        db.session.commit()
    report = client.get("/api/analytics/teacher/llm-usage", headers=teacher_headers)
    assert report.status_code == 200
    data = report.json["data"]
    assert data["timezone"] == "UTC"
    assert data["total_attempts"] == 1
    assert data["input_tokens"] == 12 and data["output_tokens"] == 5
    assert data["retry_count"] == 1
    assert "user_id" not in str(data)
    assert client.get("/api/analytics/teacher/llm-usage", headers=student_headers).status_code == 403
    assert client.get("/api/analytics/teacher/llm-usage").status_code == 401


def test_completed_analysis_is_idempotent_and_does_not_call_gemini(monkeypatch, app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        syllabus = Syllabus(
            user_id=user_id, subject_id=3, file_name="done.txt", storage_name="d" * 32 + ".txt",
            file_extension=".txt", file_type="text", file_size_bytes=8,
            extracted_text="saved text", status="processed", analysis_status="completed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id
    monkeypatch.setattr(
        "routes.analysis.extract_syllabus_structure",
        lambda *_args, **_kwargs: pytest.fail("completed analysis must not call Gemini again"),
    )
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert result.status_code == 200
    assert result.json["data"]["analysis_status"] == "completed"


def test_exhausted_daily_budget_marks_analysis_failed_without_provider_call(monkeypatch, app, client, caplog):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "test-only-key"
        app.config["LLM_DAILY_REQUEST_BUDGET"] = 1
        app.config["LLM_DAILY_TOKEN_BUDGET"] = 0
        syllabus = Syllabus(
            user_id=user_id, subject_id=1, file_name="budget.txt", storage_name="q" * 32 + ".txt",
            file_extension=".txt", file_type="text", file_size_bytes=20,
            extracted_text="Valid extracted syllabus text.", status="processed",
        )
        db.session.add(syllabus)
        db.session.add(LlmCallLog(
            purpose="questions", model="test-model", ok=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        db.session.commit()
        syllabus_id = syllabus.id

    class ClientThatMustNotDispatch:
        def __init__(self, **_kwargs):
            self.models = self

        def generate_content(self, **_kwargs):
            pytest.fail("the exhausted application budget must block provider dispatch")

    monkeypatch.setattr("services.llm_service.genai.Client", ClientThatMustNotDispatch)
    first = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    second = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert first.status_code == second.status_code == 429
    assert "daily AI request limit" in first.json["message"]
    assert first.json["data"]["error_code"] == "application_daily_request_budget_exhausted"
    assert "category=application_daily_request_budget_exhausted" in caplog.text
    assert "test-only-key" not in caplog.text
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.analysis_status == "failed"
        assert saved.analysis_error == "application_daily_request_budget_exhausted"
        assert saved.extracted_text == "Valid extracted syllabus text."
        assert LlmCallLog.query.count() == 1


def test_analysis_database_save_failure_leaves_retryable_failed_status(monkeypatch, app, client):
    user_id, headers = create_account(app)
    with app.app_context():
        app.config["GEMINI_API_KEY"] = "stub-only"
        syllabus = Syllabus(
            user_id=user_id, subject_id=3, file_name="db-failure.txt", storage_name="b" * 32 + ".txt",
            file_extension=".txt", file_type="text", file_size_bytes=8,
            extracted_text="saved text", status="processed",
        )
        db.session.add(syllabus)
        db.session.commit()
        syllabus_id = syllabus.id

    structure = {
        "subject_type": "theory", "detected_language": None,
        "units": [{"unit_no": 1, "title": "Uncommitted unit", "has_coding": False, "topics": ["Test topic"]}],
    }
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args, **_kwargs: structure)
    original_commit = db.session.commit
    count = {"value": 0}

    def fail_final_save():
        count["value"] += 1
        if count["value"] == 2:
            raise SQLAlchemyError("simulated save failure")
        return original_commit()

    monkeypatch.setattr(db.session, "commit", fail_final_save)
    result = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)
    assert result.status_code == 500
    with app.app_context():
        saved = db.session.get(Syllabus, syllabus_id)
        assert saved.analysis_status == "failed"
        assert saved.extracted_text == "saved text"
        assert Unit.query.count() == 0


def test_coding_generation_plan_is_chunked_and_targets_80_mcqs(app):
    with app.app_context():
        bank = TopicBank(
            topic_key="java::planning-only::java::code",
            name="Planning-only topic",
            category="Java",
            language="java",
            has_coding=True,
        )
        db.session.add(bank)
        db.session.flush()
        plan_generation_jobs(bank)
        jobs = GenerationJob.query.filter_by(topic_bank_id=bank.id).all()

        assert sum(job.requested_count for job in jobs) == 80
        assert max(job.requested_count for job in jobs) <= 20
        assert {job.type_group for job in jobs} == {"mcq"}
        assert {difficulty: sum(job.requested_count for job in jobs if job.difficulty == difficulty)
                for difficulty in (1, 2, 3)} == {1: 26, 2: 35, 3: 19}
        assert Question.query.count() == 0


def test_question_validator_rejects_simple_or_malformed_generation_output():
    item = {
        "q_type": "mcq",
        "difficulty": 2,
        "story": "A service needs a rollback mechanism. The most recent change must be reversed first.",
        "question_text": "A service needs ordered rollback; which choice supports last-in-first-out?",
        "options": {"A": "Queue", "B": "Stack", "C": "Tree", "D": "Graph"},
        "correct_option": "B",
        "explanation": "A stack removes the newest action first.",
        "hint": "Think about the most recently added item.",
        "visual_type": "none",
        "visual_data": {},
    }
    assert validate_question(item, "mcq", 2) == item
    malformed = {**item, "options": {"A": "same", "B": "same", "C": "three", "D": "four"}}
    with pytest.raises(QuestionValidationError):
        validate_question(malformed, "mcq", 2)


def test_unsafe_client_filename_is_sanitized(client, app):
    _, headers = create_account(app)
    response = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"actual syllabus text"), "../../outside.txt", "text/plain")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    assert response.json["data"]["file_name"] == "outside.txt"
    assert "/" not in response.json["data"]["file_name"]
    stored = Syllabus.query.order_by(Syllabus.id.desc()).first()
    stored_path = Path(app.config["UPLOAD_FOLDER"]) / stored.storage_name
    assert ".." not in stored.storage_name
    assert stored_path.resolve().parent == Path(app.config["UPLOAD_FOLDER"]).resolve()
    assert "storage_name" not in response.json["data"]


def test_gameplay_delivery_hides_answer_records_history_and_rejects_duplicate_submit(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)

    first = client.get(f"/api/runs/{run_id}/next", headers=headers)
    assert first.status_code == 200
    served = first.json["data"]
    question = served["question"]
    assert "correct_option" not in question
    assert "correct_answer" not in question
    assert "expected_answer" not in question
    assert "reference_solution" not in question
    assert "must never be sent" not in first.get_data(as_text=True)

    # Re-fetching while the question is open returns that same attempt.
    same = client.get(f"/api/runs/{run_id}/next", headers=headers)
    assert same.json["data"]["attempt_id"] == served["attempt_id"]
    assert same.json["data"]["question"]["id"] == question["id"]

    submitted = client.post(
        f"/api/attempts/{served['attempt_id']}/submit",
        headers=headers,
        json={"answer": "A"},
    )
    assert submitted.status_code == 200
    assert submitted.json["data"]["is_correct"] is True
    assert submitted.json["data"]["correct_answer"] == "A"

    duplicate = client.post(
        f"/api/attempts/{served['attempt_id']}/submit",
        headers=headers,
        json={"answer": "B"},
    )
    assert duplicate.status_code == 409

    second = client.get(f"/api/runs/{run_id}/next", headers=headers)
    assert second.status_code == 200
    assert second.json["data"]["question"]["id"] != question["id"]
    with app.app_context():
        assert UserQuestionHistory.query.filter_by(user_id=user_id).count() == 2
        assert Attempt.query.filter_by(run_id=run_id).count() == 2


def test_new_registered_student_starts_with_twenty_xp(client):
    response = client.post("/api/auth/register", json={
        "name": "New XP Student",
        "email": f"{secrets.token_hex(10)}@example.invalid",
        "password": "test-only-password",
        "confirm_password": "test-only-password",
    })
    assert response.status_code == 201
    assert response.json["data"]["user"]["total_xp"] == 20


def test_hint_endpoint_returns_only_stored_hint_and_records_usage(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    _other_user_id, other_headers = create_account(app)
    with app.app_context():
        db.session.get(User, user_id).total_xp = 100
        db.session.commit()
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]

    wrong_owner = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=other_headers)
    assert wrong_owner.status_code == 404
    response = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert response.status_code == 200
    assert response.json["data"]["available"] is True
    assert response.json["data"]["hint"] == "Think about how the stored concept applies."
    assert response.json["data"]["xp_deducted"] == 10
    assert response.json["data"]["xp_balance"] == 90
    assert response.json["data"]["hints_remaining"] == 4
    assert "correct_option" not in response.json["data"]
    assert "correct_answer" not in response.json["data"]
    assert "explanation" not in response.json["data"]
    assert "The saved answer is A." not in response.get_data(as_text=True)
    with app.app_context():
        attempt = Attempt.query.filter_by(user_id=user_id, id=served["attempt_id"]).one()
        assert attempt.hints_viewed == 1
        assert db.session.get(User, user_id).total_xp == 90
    repeated_hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert repeated_hint.status_code == 200
    assert repeated_hint.json["data"]["already_granted"] is True
    assert repeated_hint.json["data"]["xp_deducted"] == 0
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 90
    submitted = client.post(
        f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "A"}
    )
    assert submitted.status_code == 200
    inactive_hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert inactive_hint.status_code == 409


def test_missing_stored_hint_returns_friendly_message_without_counting_usage(app, client):
    _user_id, headers, level_id = create_gameplay_level(app, question_hint=None)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    response = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert response.status_code == 200
    assert response.json["data"] == {"available": False, "hint": None}
    assert "No hint is available" in response.json["message"]
    with app.app_context():
        assert db.session.get(Attempt, served["attempt_id"]).hints_viewed == 0


def test_hint_requires_xp_without_exposing_hint_or_charging(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]

    response = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)

    assert response.status_code == 409
    assert response.json["data"]["hint"] is None
    assert response.json["data"]["xp_balance"] == 0
    assert response.json["data"]["xp_deducted"] == 0
    assert "Think about how the stored concept applies." not in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 0
        assert db.session.get(Attempt, served["attempt_id"]).hints_viewed == 0


def test_tab_switch_event_is_idempotent_and_never_fails_run(app, client):
    _user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    attempt_id = served["attempt_id"]
    recorded = client.post(
        f"/api/attempts/{attempt_id}/events", headers=headers,
        json={"event": "tab_switch", "event_index": 1, "hidden_seconds": 4}
    )
    assert recorded.status_code == 200
    assert recorded.json["data"]["tab_switch_count"] == 1
    with app.app_context():
        attempt = db.session.get(Attempt, attempt_id)
        run = db.session.get(LevelRun, run_id)
        assert attempt.outcome is None
        assert attempt.tab_switch_count == 1
        assert attempt.total_hidden_sec == 4
        assert run.status == "in_progress"
        assert run.answered_count == 0
        assert run.correct_count == 0

    submitted = client.post(f"/api/attempts/{attempt_id}/submit", headers=headers, json={"answer": "A"})
    assert submitted.status_code == 200
    inactive = client.post(
        f"/api/attempts/{attempt_id}/events", headers=headers,
        json={"event": "tab_switch", "event_index": 1, "hidden_seconds": 4}
    )
    assert inactive.status_code == 200
    assert inactive.json["data"]["already_recorded"] is True


def test_tab_switch_records_after_submission_and_duplicate_retry_does_not_add_duration(app, client):
    _user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    attempt_id = served["attempt_id"]
    client.post(f"/api/attempts/{attempt_id}/submit", headers=headers, json={"answer": "B"})
    payload = {"event": "tab_switch", "event_index": 1, "hidden_seconds": 7}
    first = client.post(f"/api/attempts/{attempt_id}/events", headers=headers, json=payload)
    retry = client.post(f"/api/attempts/{attempt_id}/events", headers=headers, json=payload)
    assert first.status_code == retry.status_code == 200
    assert retry.json["data"]["tab_switch_count"] == 1
    with app.app_context():
        attempt = db.session.get(Attempt, attempt_id)
        assert attempt.total_hidden_sec == 7


def test_correct_answer_awards_ten_xp_once_and_refresh_retry_does_not_double_award(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    answer_url = f"/api/attempts/{served['attempt_id']}/submit"
    correct = client.post(answer_url, headers=headers, json={"answer": "A"})
    duplicate = client.post(answer_url, headers=headers, json={"answer": "A"})
    assert correct.status_code == 200
    assert duplicate.status_code == 409
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 10
        assert db.session.get(LevelRun, run_id).xp_earned == 10


def test_wrong_answer_awards_no_xp(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    wrong = client.post(
        f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "B"}
    )
    assert wrong.status_code == 200
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 0
        assert db.session.get(LevelRun, run_id).xp_earned == 0


def test_hint_costs_ten_xp_and_is_refused_at_zero_xp(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    with app.app_context():
        db.session.get(User, user_id).total_xp = 10
        db.session.commit()
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert hint.status_code == 200
    assert hint.json["data"]["xp_deducted"] == 10
    assert hint.json["data"]["xp_balance"] == 0
    next_question = client.post(
        f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "B"}
    )
    assert next_question.status_code == 200
    next_served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    denied = client.get(f"/api/attempts/{next_served['attempt_id']}/hint", headers=headers)
    assert denied.status_code == 409
    assert denied.json["data"]["xp_deducted"] == 0
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 0


def test_quiz_a_and_b_are_fixed_size_mcq_alternatives_with_shared_no_repeat_history(app, client):
    user_id, headers, level_a_id = create_gameplay_level(app, question_total=60)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit_id = level_a.unit_id
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
        level_b = db.session.get(Level, level_b_id)
        # Simulate a historical code-level row. Its history and id remain intact;
        # the compatibility serializer and new gameplay still treat it as MCQ.
        level_b.level_type = "code"
        db.session.commit()

    levels_response = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    levels = levels_response.json["data"]["levels"]
    assert [(item["quiz_label"], item["level_type"]) for item in levels] == [
        ("Quiz A", "mcq"), ("Quiz B", "mcq")
    ]
    run_a_id = start_gameplay_run(client, headers, level_a_id)
    with app.app_context():
        run_a = db.session.get(LevelRun, run_a_id)
        assert run_a.question_count == 25
    seen_in_a = set()
    for _ in range(25):
        served = client.get(f"/api/runs/{run_a_id}/next", headers=headers).json["data"]
        assert served["question"]["q_type"] == "mcq"
        seen_in_a.add(served["question"]["id"])
        result = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "A"}
        )
        assert result.status_code == 200

    run_b_response = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert run_b_response.status_code == 201
    assert run_b_response.json["data"]["question_count"] == 25
    run_b_id = run_b_response.json["data"]["run_id"]
    first_b = client.get(f"/api/runs/{run_b_id}/next", headers=headers).json["data"]
    assert first_b["question"]["q_type"] == "mcq"
    assert first_b["question"]["id"] not in seen_in_a
    with app.app_context():
        assert UserQuestionHistory.query.filter_by(user_id=user_id).count() == 26


def test_set_two_prefers_saved_visual_mcqs_and_set_one_uses_standard_when_available(app, client):
    _user_id, headers, level_a_id = create_gameplay_level(app, question_total=50)
    with app.app_context():
        questions = Question.query.order_by(Question.id.asc()).all()
        for index, question in enumerate(questions):
            if index < 25:
                question.visual_type = "none"
                question.visual_data = None
            else:
                question.visual_type = "table"
                question.visual_data = {
                    "headers": ["Index", "Value"],
                    "rows": [[str(index - 24), f"Item {index - 24}"]],
                }
        level_a = db.session.get(Level, level_a_id)
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
        db.session.commit()

    set_one_id = start_gameplay_run(client, headers, level_a_id)
    first_set_question = client.get(f"/api/runs/{set_one_id}/next", headers=headers).json["data"]
    assert first_set_question["question"]["visual_type"] == "none"
    complete_set(client, headers, set_one_id, 25)

    set_two = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert set_two.status_code == 201
    set_two_question = client.get(
        f"/api/runs/{set_two.json['data']['run_id']}/next", headers=headers
    ).json["data"]
    assert set_two_question["question"]["visual_type"] == "table"
    assert set_two_question["question"]["visual_data"]["headers"] == ["Index", "Value"]
    assert "correct_option" not in set_two_question["question"]


def test_mixed_difficulty_plan_and_safe_shortage_fallback(app, client):
    one_set = [1] * 8 + [2] * 11 + [3] * 6
    difficulties = one_set + one_set
    _, headers, level_id = create_gameplay_level(app, question_total=50, question_difficulties=difficulties)
    run_id = start_gameplay_run(client, headers, level_id)
    delivered = []
    planned = []
    for _ in range(25):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        planned.append(served["planned_difficulty"])
        delivered.append(served["delivered_difficulty"])
        assert served["difficulty_adjustment"] is None
        submit = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "A"}
        )
        assert submit.status_code == 200
    assert {name: delivered.count(name) for name in ("Easy", "Moderate", "Hard")} == {
        "Easy": 8, "Moderate": 11, "Hard": 6
    }
    assert planned == delivered

    _, shortage_headers, shortage_level_id = create_gameplay_level(app, question_total=50)
    shortage_run = start_gameplay_run(client, shortage_headers, shortage_level_id)
    for _ in range(8):
        served = client.get(f"/api/runs/{shortage_run}/next", headers=shortage_headers).json["data"]
        client.post(f"/api/attempts/{served['attempt_id']}/submit", headers=shortage_headers, json={"answer": "A"})
    shortage = client.get(f"/api/runs/{shortage_run}/next", headers=shortage_headers).json["data"]
    assert shortage["planned_difficulty"] == "Moderate"
    assert shortage["delivered_difficulty"] == "Easy"
    assert "No unseen Moderate MCQ" in shortage["difficulty_adjustment"]


def test_wrong_answer_prioritizes_unseen_easier_question_from_same_subtopic(app, client):
    difficulties = [1, 2, 2, 3] + [3] * 46
    _, headers, level_id = create_gameplay_level(
        app, question_total=50, question_difficulties=difficulties
    )
    run_id = start_gameplay_run(client, headers, level_id)
    served_ids = []
    for answer in ("A", "A", "B"):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        served_ids.append(served["question"]["id"])
        assert "correct_option" not in served["question"]
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": answer}
        )
        assert submitted.status_code == 200
    adaptive = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert adaptive["adaptive_follow_up"] is True
    assert adaptive["planned_difficulty"] == "Easy"
    assert adaptive["delivered_difficulty"] == "Moderate"
    assert "same subtopic" in adaptive["difficulty_adjustment"]
    assert adaptive["question"]["difficulty"] == 2
    assert adaptive["question"]["id"] not in served_ids
    assert "correct_option" not in adaptive["question"]


def test_wrong_answer_without_easier_same_subtopic_question_falls_back_to_plan(app, client):
    difficulties = [1, 2, 3] + [3] * 47
    _, headers, level_id = create_gameplay_level(
        app, question_total=50, question_difficulties=difficulties
    )
    run_id = start_gameplay_run(client, headers, level_id)
    for answer in ("A", "A", "B"):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": answer}
        )
        assert submitted.status_code == 200
    fallback = client.get(f"/api/runs/{run_id}/next", headers=headers)
    assert fallback.status_code == 200
    selected = fallback.json["data"]
    assert selected["adaptive_follow_up"] is False
    assert selected["planned_difficulty"] == "Easy"
    assert selected["delivered_difficulty"] == "Hard"
    assert "No unseen Easy MCQ" in selected["difficulty_adjustment"]
    assert selected["question"]["q_type"] == "mcq"
    assert "correct_option" not in selected["question"]


def test_needs_revision_flags_after_five_distinct_wrong_questions_and_stays_flagged(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    _attempt_ids, question_ids = submit_wrong_answers(client, headers, run_id, 5)
    assert len(set(question_ids)) == 5

    student_units = client.get("/api/subjects/1/units", headers=headers)
    topic = student_units.json["data"][0]["topics"][0]
    assert topic["incorrect_distinct_questions"] == 5
    assert topic["needs_revision"] is True

    teacher_id, teacher_headers = create_account(app, role="teacher")
    teacher_result = client.get(
        "/api/analytics/teacher/needs-revision?subject_id=1", headers=teacher_headers
    )
    assert teacher_result.status_code == 200
    matching = [row for row in teacher_result.json["data"] if row["student_id"] == user_id]
    assert len(matching) == 1
    assert matching[0]["subtopic"] == topic["name"]
    assert matching[0]["incorrect_distinct_questions"] == 5
    assert matching[0]["status"] == "Needs Revision"
    assert teacher_id != user_id
    assert client.get("/api/analytics/teacher/needs-revision", headers=headers).status_code == 403

    # A later correct answer does not erase the five distinct historical errors.
    next_question = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    recovered = client.post(
        f"/api/attempts/{next_question['attempt_id']}/submit", headers=headers, json={"answer": "A"}
    )
    assert recovered.status_code == 200
    with app.app_context():
        bank_id = db.session.get(Level, level_id).unit.topics[0].topic_bank_id
        db.session.get(TopicBank, bank_id).status = "paused"
        db.session.commit()
    updated_topic = client.get("/api/subjects/1/units", headers=headers).json["data"][0]["topics"][0]
    assert updated_topic["incorrect_distinct_questions"] == 5
    assert updated_topic["needs_revision"] is True
    assert updated_topic["bank_status"] == "paused"


def test_needs_revision_remains_clear_below_five_distinct_wrong_questions(app, client):
    _, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    _attempt_ids, question_ids = submit_wrong_answers(client, headers, run_id, 4)
    assert len(set(question_ids)) == 4
    topic = client.get("/api/subjects/1/units", headers=headers).json["data"][0]["topics"][0]
    assert topic["incorrect_distinct_questions"] == 4
    assert topic["needs_revision"] is False


def test_duplicate_submission_does_not_add_another_distinct_wrong_question(app, client):
    _, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    submit_url = f"/api/attempts/{served['attempt_id']}/submit"
    first = client.post(submit_url, headers=headers, json={"answer": "B"})
    repeated = client.post(submit_url, headers=headers, json={"answer": "C"})
    assert first.status_code == 200
    assert repeated.status_code == 409
    topic = client.get("/api/subjects/1/units", headers=headers).json["data"][0]["topics"][0]
    assert topic["incorrect_distinct_questions"] == 1
    assert topic["needs_revision"] is False


def test_teacher_analytics_aggregates_real_performance_by_difficulty_and_quiz(app, client):
    user_id, _student_headers, level_a_id = create_gameplay_level(
        app,
        question_total=25,
        question_difficulties=[1, 1, 2, 2, 3, 3, 1, 1] + [1] * 17,
    )
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
        passed_run = LevelRun(
            user_id=user_id,
            level_id=level_a_id,
            difficulty_mode="intermediate",
            question_count=25,
            status="passed",
            answered_count=25,
            correct_count=20,
            score_pct=80,
        )
        failed_run = LevelRun(
            user_id=user_id,
            level_id=level_b_id,
            difficulty_mode="intermediate",
            question_count=25,
            status="failed",
            answered_count=25,
            correct_count=16,
            score_pct=64,
        )
        db.session.add_all([passed_run, failed_run])
        db.session.flush()
        questions = Question.query.order_by(Question.id.asc()).all()
        attempt_evidence = [
            (0, "wrong", 0, 1),
            (1, "correct", 2, 0),
            (2, "wrong", 1, 0),
            (3, "timeout", 0, 1),
            (4, "wrong", 0, 0),
            (5, "correct", 0, 0),
            (6, "wrong", 0, 0),
            (7, "wrong", 0, 0),
        ]
        for seq_no, (question_index, outcome, hints_viewed, tab_switch_count) in enumerate(attempt_evidence, 1):
            question = questions[question_index]
            db.session.add(
                Attempt(
                    run_id=passed_run.id,
                    user_id=user_id,
                    level_id=level_a_id,
                    question_id=question.id,
                    seq_no=seq_no,
                    served_difficulty=question.difficulty,
                    outcome=outcome,
                    is_correct=outcome == "correct",
                    hints_viewed=hints_viewed,
                    tab_switch_count=tab_switch_count,
                )
            )
        db.session.commit()
        passed_run_id = passed_run.id

    _teacher_id, teacher_headers = create_account(app, role="teacher")
    response = client.get("/api/analytics/teacher/overview?subject_id=1", headers=teacher_headers)
    assert response.status_code == 200
    data = response.json["data"]
    assert data["summary"]["student_count"] == 1
    assert data["summary"]["quiz_attempts"] == 2
    assert data["summary"]["passed_quiz_attempts"] == 1
    assert data["summary"]["failed_quiz_attempts"] == 1
    assert data["summary"]["average_quiz_score_pct"] == 72.0
    assert data["summary"]["question_attempts"] == 8
    assert data["summary"]["correct_answers"] == 2
    assert data["summary"]["accuracy_pct"] == 25.0
    assert data["summary"]["needs_revision_count"] == 1
    assert data["summary"]["hint_usage_count"] == 3
    assert data["summary"]["tab_switch_count"] == 2

    row = data["performance"][0]
    assert (row["subject"], row["unit"], row["subtopic"]) == (
        "Java", "Gameplay test unit", "Gameplay test topic"
    )
    assert row["incorrect_answers"] == 5
    assert row["incorrect_distinct_questions"] == 6
    assert row["needs_revision"] is True
    assert row["difficulty_breakdown"]["easy"] == {
        "question_attempts": 4,
        "correct_answers": 1,
        "incorrect_answers": 3,
        "timeouts": 0,
        "accuracy_pct": 25.0,
    }
    assert row["difficulty_breakdown"]["moderate"]["timeouts"] == 1
    assert row["difficulty_breakdown"]["hard"]["incorrect_answers"] == 1
    assert row["hint_usage_count"] == 3
    assert row["tab_switch_count"] == 2
    assert row["quiz_runs"] == [
        {
            "run_id": passed_run_id,
            "quiz_label": "Quiz A",
            "status": "passed",
            "score_pct": 80.0,
            "correct_count": 20,
            "answered_count": 25,
            "question_count": 25,
            "student_name": "Temporary Test Account",
        }
    ]
    assert len(data["needs_revision"]) == 1
    assert data["class_weaknesses"][0]["classification"] == "individual_gap"
    assert "more students" in data["class_weaknesses"][0]["message"]
    assert data["unit_failure_rates"][0]["failed"] == 1
    assert data["unit_failure_rates"][0]["completed_runs"] == 2


def test_teacher_outcomes_use_latest_completed_result_per_unit_and_preserve_source_paths(app, client):
    base = datetime(2025, 1, 1)
    cases = {}

    def add_assessment(case_name, status, started, finished=None, correct=30):
        if case_name in cases:
            case = cases[case_name]
            user_id, student_headers, level_a_id = case["user_id"], case["headers"], case["level_a_id"]
        else:
            user_id, student_headers, level_a_id = create_gameplay_level(app, subject_id=3)
        with app.app_context():
            level_a = db.session.get(Level, level_a_id)
            unit_id = level_a.unit_id
            level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
            assessment = UnitAssessment(
                user_id=user_id,
                unit_id=level_a.unit_id,
                status=status,
                question_count=50,
                correct_count=correct,
                score_pct=correct * 2,
                started_at=started,
                finished_at=finished,
            )
            db.session.add(assessment)
            db.session.flush()
            assessment_id = assessment.id
            db.session.commit()
        if case_name not in cases:
            cases[case_name] = {
                "user_id": user_id,
                "headers": student_headers,
                "level_a_id": level_a_id,
                "level_b_id": level_b_id,
                "unit_id": unit_id,
                "assessment_ids": [],
            }
        cases[case_name]["assessment_ids"].append(assessment_id)
        return assessment_id

    # 1. A saved combined assessment pass.
    add_assessment("passed_unit_1", "passed", base, base + timedelta(hours=1), correct=40)

    # 2. A saved failed Unit 1 result; its next unit remains locked.
    failed_id = add_assessment("failed_unit_1", "failed", base, base + timedelta(hours=1), correct=20)

    # 3. Progress with no completed assessment is classified In Progress.
    add_assessment("in_progress_only", "in_progress", base, correct=12)

    # 4. A previous failure followed by a newer pass resolves to Passed.
    older_failed = add_assessment("failed_then_passed", "failed", base, base + timedelta(hours=1), correct=25)
    newer_passed = add_assessment("failed_then_passed", "passed", base + timedelta(days=1), base + timedelta(days=1, hours=1), correct=39)

    # 5. A newer unfinished record does not replace a previous completed pass.
    old_pass = add_assessment("passed_then_in_progress", "passed", base, base + timedelta(hours=1), correct=38)
    newer_active = add_assessment("passed_then_in_progress", "in_progress", base + timedelta(days=1), correct=16)

    # 6. Completed Set 1 plus unfinished Set 2 is still one in-progress assessment.
    split_assessment = add_assessment("set_1_complete_set_2_active", "in_progress", base, correct=20)
    with app.app_context():
        case = cases["set_1_complete_set_2_active"]
        for set_number, status, correct in ((1, "passed", 18), (2, "in_progress", 2)):
            db.session.add(LevelRun(
                user_id=case["user_id"],
                level_id=case["level_a_id"] if set_number == 1 else case["level_b_id"],
                assessment_id=split_assessment,
                set_number=set_number,
                difficulty_mode="intermediate",
                question_count=25,
                status=status,
                answered_count=25 if status == "passed" else 2,
                correct_count=correct,
                started_at=base + timedelta(minutes=set_number),
                finished_at=base + timedelta(minutes=set_number + 1) if status == "passed" else None,
            ))
        db.session.commit()

    # 7. A completed UnitAssessment remains the outcome when a legacy standalone run is unfinished.
    mixed_source_assessment = add_assessment("assessment_with_standalone_progress", "failed", base, base + timedelta(hours=1), correct=24)
    with app.app_context():
        case = cases["assessment_with_standalone_progress"]
        db.session.add(LevelRun(
            user_id=case["user_id"],
            level_id=case["level_a_id"],
            assessment_id=None,
            difficulty_mode="intermediate",
            question_count=25,
            status="in_progress",
            started_at=base + timedelta(days=1),
        ))
        db.session.commit()

    # 8. A failed standalone LevelRun is included even without UnitAssessment.
    user_id, student_headers, level_a_id = create_gameplay_level(app, subject_id=3)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit_id = level_a.unit_id
        db.session.add(LevelRun(
            user_id=user_id,
            level_id=level_a_id,
            assessment_id=None,
            difficulty_mode="intermediate",
            question_count=25,
            status="failed",
            answered_count=25,
            correct_count=12,
            score_pct=48,
            started_at=base,
            finished_at=base + timedelta(hours=1),
        ))
        db.session.commit()
        cases["standalone_failed"] = {
            "user_id": user_id,
            "headers": student_headers,
            "level_a_id": level_a_id,
            "unit_id": unit_id,
            "assessment_ids": [],
        }

    # Add a future unit behind the failed student to verify the API still blocks starts.
    with app.app_context():
        failed_unit = db.session.get(Unit, cases["failed_unit_1"]["unit_id"])
        next_unit = Unit(
            syllabus_id=failed_unit.syllabus_id,
            subject_id=3,
            unit_no=2,
            title="Locked next unit",
            has_coding=True,
        )
        db.session.add(next_unit)
        db.session.flush()
        next_unit_id = next_unit.id
        next_level_ids = [level.id for level in create_levels_for_unit(next_unit)]
        db.session.commit()

    _teacher_id, teacher_headers = create_account(app, role="teacher")
    response = client.get("/api/analytics/teacher/overview?subject_id=3", headers=teacher_headers)
    assert response.status_code == 200
    data = response.json["data"]
    assert data["summary"]["quiz_attempts"] == 11
    assert data["summary"]["failed_quiz_attempts"] == 4
    assert data["summary"]["students_with_failed_attempts"] == 4
    assert {
        key: data["summary"][key]
        for key in ("passed_student_count", "failed_student_count", "in_progress_student_count", "no_assessment_student_count")
    } == {"passed_student_count": 3, "failed_student_count": 3, "in_progress_student_count": 2, "no_assessment_student_count": 0}

    outcomes = {row["student_id"]: row for row in data["student_outcomes"]}
    expected = {
        "passed_unit_1": "passed",
        "failed_unit_1": "failed",
        "in_progress_only": "in_progress",
        "failed_then_passed": "passed",
        "passed_then_in_progress": "passed",
        "set_1_complete_set_2_active": "in_progress",
        "assessment_with_standalone_progress": "failed",
        "standalone_failed": "failed",
    }
    for case_name, status in expected.items():
        assert outcomes[cases[case_name]["user_id"]]["status"] == status
        student_row = next(row for row in data["students"] if row["student_id"] == cases[case_name]["user_id"])
        assert student_row["latest_outcome"]["status"] == status

    unit_one = next(row for row in data["unit_outcomes"] if row["unit_no"] == 1)
    assert {key: unit_one[key] for key in ("passed", "failed", "in_progress", "not_attempted", "failed_attempts")} == {
        "passed": 3, "failed": 3, "in_progress": 2, "not_attempted": 0, "failed_attempts": 4,
    }
    assert set(unit_one["student_ids_by_status"]["failed"]) == {
        cases["failed_unit_1"]["user_id"],
        cases["assessment_with_standalone_progress"]["user_id"],
        cases["standalone_failed"]["user_id"],
    }
    assert sum(unit_one[key] for key in ("passed", "failed", "in_progress", "not_attempted")) == 8
    assert next(row for row in data["unit_failure_rates"] if row["unit_no"] == 1)["failed"] == 3

    split_report = next(
        row for row in data["quiz_runs"]
        if row.get("assessment_id") == cases["set_1_complete_set_2_active"]["assessment_ids"][0]
    )
    assert [item["status"] for item in split_report["sets"]] == ["passed", "in_progress"]
    assert split_report["run_id"] is None
    assert next(row for row in data["quiz_runs"] if row.get("run_id") and row["student_id"] == cases["standalone_failed"]["user_id"])["status"] == "failed"
    assert sum(row["student_id"] == cases["set_1_complete_set_2_active"]["user_id"] for row in data["quiz_runs"]) == 1

    passed_map = client.get("/api/subjects/3/units", headers=cases["passed_unit_1"]["headers"])
    assert passed_map.status_code == 200
    assert passed_map.json["data"][0]["unit_status"] == "passed"
    assert [level["status"] for level in passed_map.json["data"][0]["levels"]] == ["passed", "passed"]
    assert client.post(f"/api/levels/{cases['passed_unit_1']['level_a_id']}/runs", headers=cases["passed_unit_1"]["headers"], json={}).status_code == 409

    failed_map = client.get("/api/subjects/3/units", headers=cases["failed_unit_1"]["headers"])
    assert failed_map.status_code == 200
    assert failed_map.json["data"][0]["unit_status"] == "failed"
    assert [level["status"] for level in failed_map.json["data"][0]["levels"]] == ["unlocked", "locked"]
    locked_start = client.post(f"/api/levels/{next_level_ids[0]}/runs", headers=cases["failed_unit_1"]["headers"], json={})
    assert locked_start.status_code == 403

    with app.app_context():
        db.session.add(UnitAssessment(
            user_id=cases["failed_unit_1"]["user_id"],
            unit_id=next_unit_id,
            status="in_progress",
            question_count=50,
            started_at=base + timedelta(days=2),
        ))
        db.session.commit()
    future_map = client.get("/api/subjects/3/units", headers=cases["failed_unit_1"]["headers"])
    locked_future = next(row for row in future_map.json["data"] if row["unit_no"] == 2)
    assert locked_future["unit_status"] == "locked"
    assert [level["status"] for level in locked_future["levels"]] == ["locked", "locked"]

    in_progress_map = client.get("/api/subjects/3/units", headers=cases["in_progress_only"]["headers"])
    assert in_progress_map.json["data"][0]["unit_status"] == "in_progress"
    assert cases["failed_then_passed"]["assessment_ids"] == [older_failed, newer_passed]
    assert cases["passed_then_in_progress"]["assessment_ids"] == [old_pass, newer_active]
    assert mixed_source_assessment in cases["assessment_with_standalone_progress"]["assessment_ids"]


def test_teacher_analytics_empty_data_and_role_protection(app, client):
    _teacher_id, teacher_headers = create_account(app, role="teacher")
    empty = client.get("/api/analytics/teacher/overview?subject_id=1", headers=teacher_headers)
    assert empty.status_code == 200
    assert empty.json["data"]["summary"]["student_count"] == 0
    assert empty.json["data"]["ml"]["revision_risk"]["status"] == "insufficient_data_to_train"
    assert empty.json["data"]["ml"]["performance_clusters"]["status"] == "insufficient_data"
    assert empty.json["data"]["summary"]["quiz_attempts"] == 0
    assert empty.json["data"]["status"] == "empty"
    assert empty.json["data"]["has_processed_syllabi"] is False
    assert "No processed syllabus" in empty.json["data"]["message"]
    assert empty.json["data"]["performance"] == []
    assert empty.json["data"]["needs_revision"] == []
    assert empty.json["data"]["ml"]["revision_risk"]["status"] == "insufficient_data_to_train"
    assert empty.json["data"]["ml"]["performance_clusters"]["status"] == "insufficient_data"

    _student_id, student_headers = create_account(app)
    forbidden = client.get("/api/analytics/teacher/overview", headers=student_headers)
    assert forbidden.status_code == 403
    assert client.get("/api/analytics/teacher/overview").status_code == 401


def test_run_requires_50_unseen_mcqs_without_creating_partial_assessment(app, client):
    _, headers, level_id = create_gameplay_level(app, question_total=24)
    response = client.post(f"/api/levels/{level_id}/runs", headers=headers, json={})
    assert response.status_code == 409
    assert response.json["data"]["available_questions"] == 24
    assert response.json["data"]["required_questions"] == 50
    with app.app_context():
        assert LevelRun.query.count() == 0
        assert UnitAssessment.query.count() == 0


def test_gameplay_timeout_requires_elapsed_limit_and_saves_timeout(app, client):
    user_id, headers, level_id = create_gameplay_level(app, time_limit=60)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    assert served["time_limit_sec"] == 120

    early = client.post(
        f"/api/attempts/{served['attempt_id']}/timeout",
        headers=headers,
        json={},
    )
    assert early.status_code == 409

    with app.app_context():
        attempt = db.session.get(Attempt, served["attempt_id"])
        from datetime import datetime, timedelta
        attempt.started_at = datetime.utcnow() - timedelta(seconds=121)
        db.session.commit()

    timeout = client.post(
        f"/api/attempts/{served['attempt_id']}/timeout",
        headers=headers,
        json={},
    )
    assert timeout.status_code == 200
    assert timeout.json["data"]["timed_out"] is True
    assert timeout.json["data"]["is_correct"] is False
    with app.app_context():
        attempt = db.session.get(Attempt, served["attempt_id"])
        run = db.session.get(LevelRun, run_id)
        assert attempt.outcome == "timeout"
        assert run.answered_count == 1
        assert run.correct_count == 0


def test_combined_assessment_passes_at_exactly_36_of_50_and_unlocks_next_unit(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    with app.app_context():
        first_level = db.session.get(Level, level_id)
        next_unit = Unit(
            syllabus_id=first_level.unit.syllabus_id,
            subject_id=first_level.unit.subject_id,
            unit_no=2,
            title="Next unit",
            has_coding=False,
        )
        db.session.add(next_unit)
        db.session.flush()
        next_levels = create_levels_for_unit(next_unit)
        next_unit_id = next_unit.id
        level_b_id = next(level.id for level in first_level.unit.levels if level.level_no == 2)
        db.session.commit()
    locked_levels = client.get(f"/api/subjects/units/{next_unit_id}", headers=headers)
    assert locked_levels.status_code == 200
    assert [item["status"] for item in locked_levels.json["data"]["levels"]] == ["locked", "locked"]
    locked_prepare = client.post(f"/api/topic-banks/units/{next_unit_id}/prepare", headers=headers)
    assert locked_prepare.status_code == 403
    with app.app_context():
        assert GenerationJob.query.count() == 0
    run_id = start_gameplay_run(client, headers, level_id)
    first_set_last = None
    for index in range(25):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        answer = "A" if index < 18 else "B"
        first_set_last = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": answer},
        )
        assert first_set_last.status_code == 200

    first_set_result = first_set_last.json["data"]["result"]
    assert first_set_result["passed"] is True  # Set score is descriptive only.
    assert first_set_result["unit_complete"] is False
    assert first_set_result["assessment"]["status"] == "in_progress"
    assert first_set_result["assessment"]["correct_count"] == 18
    assert first_set_result["xp_earned"] == 180
    still_locked = client.get(f"/api/subjects/units/{next_unit_id}", headers=headers)
    assert [item["status"] for item in still_locked.json["data"]["levels"]] == ["locked", "locked"]

    set_two = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert set_two.status_code == 201
    run_b_id = set_two.json["data"]["run_id"]
    last_response = None
    for index in range(25):
        served = client.get(f"/api/runs/{run_b_id}/next", headers=headers).json["data"]
        answer = "A" if index < 18 else "B"
        last_response = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": answer},
        )
        assert last_response.status_code == 200

    result = last_response.json["data"]["result"]
    assert last_response.json["data"]["correct_answer"] == "A"
    assert last_response.json["data"]["explanation"] == "The saved answer is A."
    assert result["passed"] is True
    assert result["score_pct"] == 72.0
    assert result["assessment"]["correct_count"] == 36
    assert result["assessment"]["status"] == "passed"
    assert result["assessment"]["xp_earned"] == 410  # 36 immediate awards + first-assessment bonus.
    with app.app_context():
        run = db.session.get(LevelRun, run_b_id)
        progress_rows = LevelProgress.query.join(Level).filter(
            LevelProgress.user_id == user_id, Level.unit_id == run.level.unit_id
        ).all()
        unit_id = run.level.unit_id
        user = db.session.get(User, user_id)
        assert run.status == "passed"
        assert run.answered_count == 25
        assert run.correct_count == 18
        assert len(progress_rows) == 2
        assert all(progress.status == "passed" for progress in progress_rows)
        assert user.total_xp == 410
    unit_levels = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    assert unit_levels.status_code == 200
    assert unit_levels.json["data"]["unit_complete"] is True
    assert [item["quiz_label"] for item in unit_levels.json["data"]["levels"]] == ["Quiz A", "Quiz B"]
    assert [item["status"] for item in unit_levels.json["data"]["levels"]] == ["passed", "passed"]
    next_unit_levels = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert next_unit_levels.status_code == 200
    assert [item["status"] for item in next_unit_levels.json["data"]["levels"]] == ["unlocked", "locked"]

    student_report = client.get("/api/analytics/student/summary?subject_id=1", headers=headers)
    assert student_report.status_code == 200
    student_assessments = student_report.json["data"]["quiz_runs"]
    assert len(student_assessments) == 1
    assert student_assessments[0]["status"] == "passed"
    assert student_assessments[0]["correct_count"] == 36
    assert [item["correct_count"] for item in student_assessments[0]["sets"]] == [18, 18]

    _teacher_id, teacher_headers = create_account(app, role="teacher")
    teacher_report = client.get(
        "/api/analytics/teacher/overview?subject_id=1", headers=teacher_headers
    )
    assert teacher_report.status_code == 200
    assert teacher_report.json["data"]["summary"]["quiz_attempts"] == 1
    assert teacher_report.json["data"]["summary"]["passed_quiz_attempts"] == 1
    assert len(teacher_report.json["data"]["quiz_runs"]) == 1
    assert [item["correct_count"] for item in teacher_report.json["data"]["quiz_runs"][0]["sets"]] == [18, 18]

    saved_result = client.get(f"/api/runs/{run_b_id}", headers=headers)
    assert saved_result.status_code == 200
    assert saved_result.json["data"]["result"]["unit_id"] == unit_id
    assert saved_result.json["data"]["result"]["subject_id"] == 1


def test_exactly_35_of_50_does_not_pass_or_unlock_next_unit(app, client):
    _user_id, headers, level_a_id = create_gameplay_level(app)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit = level_a.unit
        next_unit = Unit(
            syllabus_id=unit.syllabus_id,
            subject_id=unit.subject_id,
            unit_no=2,
            title="Next locked unit",
            has_coding=False,
        )
        db.session.add(next_unit)
        db.session.flush()
        create_levels_for_unit(next_unit)
        next_unit_id = next_unit.id
        level_b_id = next(level.id for level in unit.levels if level.level_no == 2)
        db.session.commit()

    first_run = start_gameplay_run(client, headers, level_a_id)
    complete_set(client, headers, first_run, 18)
    second_run_response = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert second_run_response.status_code == 201
    second_run = second_run_response.json["data"]["run_id"]
    last = complete_set(client, headers, second_run, 17)

    result = last.json["data"]["result"]
    assert result["assessment"]["correct_count"] == 35
    assert result["assessment"]["score_pct"] == 70.0
    assert result["assessment"]["status"] == "failed"
    assert result["unit_complete"] is False
    assert result["assessment"]["xp_earned"] == 350
    next_status = client.get(f"/api/subjects/units/{next_unit_id}", headers=headers)
    assert [item["status"] for item in next_status.json["data"]["levels"]] == ["locked", "locked"]
    with app.app_context():
        assert UnitAssessment.query.count() == 1
        assert UnitAssessment.query.one().correct_count == 35


def test_preexisting_passed_progress_stays_grandfathered(app, client):
    user_id, headers, first_level_id = create_gameplay_level(app)
    with app.app_context():
        first_level = db.session.get(Level, first_level_id)
        unit = Unit(
            syllabus_id=first_level.unit.syllabus_id,
            subject_id=first_level.unit.subject_id,
            unit_no=2,
            title="Previously locked next unit",
            has_coding=False,
        )
        db.session.add(unit)
        db.session.flush()
        create_levels_for_unit(unit)
        next_unit_id = unit.id
        old_progress = LevelProgress(
            user_id=user_id,
            level_id=first_level_id,
            status="passed",
            best_score_pct=80,
            runs_count=1,
        )
        db.session.add(old_progress)
        db.session.commit()
        progress_id = old_progress.id

    next_unit = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert next_unit.status_code == 200
    assert [item["status"] for item in next_unit.json["data"]["levels"]] == ["unlocked", "locked"]
    with app.app_context():
        saved = db.session.get(LevelProgress, progress_id)
        assert saved.status == "passed"
        assert saved.best_score_pct == 80
        assert UnitAssessment.query.count() == 0


def test_syllabus_subject_controls_unit_listing_and_analytics(app, client):
    _student_id, headers, level_id = create_gameplay_level(app, subject_id=3)
    with app.app_context():
        # Simulate a stale redundant unit subject value; the saved syllabus is authoritative.
        unit = db.session.get(Level, level_id).unit
        unit.subject_id = 1
        db.session.commit()

    data_structures_units = client.get("/api/subjects/3/units", headers=headers)
    java_units = client.get("/api/subjects/1/units", headers=headers)
    assert data_structures_units.status_code == 200
    assert data_structures_units.json["data"][0]["subject_id"] == 3
    assert java_units.status_code == 200
    assert java_units.json["data"] == []

    run_id = start_gameplay_run(client, headers, level_id)
    student_analytics = client.get("/api/analytics/student/summary", headers=headers)
    assert student_analytics.status_code == 200
    assert student_analytics.json["data"]["quiz_runs"][0]["subject"] == "Data Structures"
    assert student_analytics.json["data"]["quiz_runs"][0]["run_id"] is None
    assert student_analytics.json["data"]["quiz_runs"][0]["assessment_id"] is not None

    _teacher_id, teacher_headers = create_account(app, role="teacher")
    teacher_analytics = client.get("/api/analytics/teacher/overview?subject_id=3", headers=teacher_headers)
    assert teacher_analytics.status_code == 200
    saved_run = next(
        row for row in teacher_analytics.json["data"]["quiz_runs"]
        if row["assessment_id"] == student_analytics.json["data"]["quiz_runs"][0]["assessment_id"]
    )
    assert saved_run["subject"] == "Data Structures"
    assert saved_run["run_id"] is None


def test_teacher_analytics_requires_a_subject_and_subject_list_is_teacher_only(app, client):
    _teacher_id, teacher_headers = create_account(app, role="teacher")
    catalog = client.get("/api/analytics/teacher/subjects", headers=teacher_headers)
    assert catalog.status_code == 200
    assert {row["name"] for row in catalog.json["data"]} == {
        "Java", "Python", "Data Structures", "Operating Systems"
    }
    missing_subject = client.get("/api/analytics/teacher/overview", headers=teacher_headers)
    assert missing_subject.status_code == 400
    invalid_subject = client.get("/api/analytics/teacher/overview?subject_id=not-a-number", headers=teacher_headers)
    assert invalid_subject.status_code == 400

    _student_id, student_headers = create_account(app)
    assert client.get("/api/analytics/teacher/subjects", headers=student_headers).status_code == 403


def test_teacher_and_student_analytics_do_not_mix_subjects(app, client):
    ds_user_id, ds_headers, ds_level_id = create_gameplay_level(app, subject_id=3)
    java_user_id, java_headers, java_level_id = create_gameplay_level(app, subject_id=1)
    ds_run_id = start_gameplay_run(client, ds_headers, ds_level_id)
    java_run_id = start_gameplay_run(client, java_headers, java_level_id)

    _teacher_id, teacher_headers = create_account(app, role="teacher")
    ds_report = client.get("/api/analytics/teacher/overview?subject_id=3", headers=teacher_headers)
    java_report = client.get("/api/analytics/teacher/overview?subject_id=1", headers=teacher_headers)
    assert ds_report.status_code == java_report.status_code == 200
    assert ds_report.json["data"]["subject"] == "Data Structures"
    assert {row["student_id"] for row in ds_report.json["data"]["students"]} == {ds_user_id}
    assert {row["subject_id"] for row in ds_report.json["data"]["quiz_runs"]} == {3}
    assert len(ds_report.json["data"]["quiz_runs"]) == 1
    assert ds_report.json["data"]["quiz_runs"][0]["run_id"] is None
    assert ds_report.json["data"]["quiz_runs"][0]["assessment_id"] is not None
    assert java_report.json["data"]["subject"] == "Java"
    assert {row["student_id"] for row in java_report.json["data"]["students"]} == {java_user_id}
    assert len(java_report.json["data"]["quiz_runs"]) == 1
    assert java_report.json["data"]["quiz_runs"][0]["run_id"] is None
    assert java_report.json["data"]["quiz_runs"][0]["assessment_id"] is not None

    student_other_subject = client.get(
        "/api/analytics/student/summary?subject_id=1", headers=ds_headers
    )
    assert student_other_subject.status_code == 200
    assert student_other_subject.json["data"]["status"] == "empty"
    assert student_other_subject.json["data"]["quiz_runs"] == []


def test_set_two_can_pass_combined_assessment_after_set_one_fails(app, client):
    user_id, headers, level_a_id = create_gameplay_level(app)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit_id = level_a.unit_id
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
    locked = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert locked.status_code == 403
    first_run_id = start_gameplay_run(client, headers, level_a_id)
    complete_set(client, headers, first_run_id, 11)

    run_response = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert run_response.status_code == 201
    run_id = run_response.json["data"]["run_id"]
    complete_set(client, headers, run_id, 25)
    status = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    assert status.json["data"]["unit_complete"] is True
    assert [item["status"] for item in status.json["data"]["levels"]] == ["passed", "passed"]
    with app.app_context():
        assert LevelProgress.query.filter_by(user_id=user_id, level_id=level_b_id, status="passed").count() == 1


def test_uneven_set_scores_pass_on_combined_total_of_36(app, client):
    _user_id, headers, level_a_id = create_gameplay_level(app)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit = level_a.unit
        next_unit = Unit(
            syllabus_id=unit.syllabus_id,
            subject_id=unit.subject_id,
            unit_no=2,
            title="Next unit after uneven pass",
            has_coding=False,
        )
        db.session.add(next_unit)
        db.session.flush()
        create_levels_for_unit(next_unit)
        next_unit_id = next_unit.id
        level_b_id = next(level.id for level in unit.levels if level.level_no == 2)
        db.session.commit()

    first_run_id = start_gameplay_run(client, headers, level_a_id)
    first = complete_set(client, headers, first_run_id, 15)
    first_result = first.json["data"]["result"]
    assert first_result["status"] == "failed"  # Set 1 is only 60%.
    assert first_result["assessment"]["status"] == "in_progress"

    second = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert second.status_code == 201
    second_run_id = second.json["data"]["run_id"]
    final = complete_set(client, headers, second_run_id, 21)
    assessment = final.json["data"]["result"]["assessment"]

    assert assessment["correct_count"] == 36
    assert assessment["status"] == "passed"
    assert final.json["data"]["result"]["unit_complete"] is True
    next_status = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert [row["status"] for row in next_status.json["data"]["levels"]] == ["unlocked", "locked"]


def test_failed_assessment_can_be_retaken_and_passed_history_stays_unlocked(app, client):
    user_id, headers, level_a_id = create_gameplay_level(app, question_total=100)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit_id = level_a.unit_id
        next_unit = Unit(
            syllabus_id=level_a.unit.syllabus_id,
            subject_id=level_a.unit.subject_id,
            unit_no=2,
            title="Next unit after retake",
            has_coding=False,
        )
        db.session.add(next_unit)
        db.session.flush()
        create_levels_for_unit(next_unit)
        next_unit_id = next_unit.id
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
        db.session.commit()

    failed_set_one = complete_set(client, headers, start_gameplay_run(client, headers, level_a_id), 13)
    failed_assessment_id = failed_set_one.json["data"]["result"]["assessment"]["assessment_id"]
    failed_set_two_response = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert failed_set_two_response.status_code == 201
    failed_set_two = complete_set(client, headers, failed_set_two_response.json["data"]["run_id"], 13)
    assert failed_set_two.json["data"]["result"]["assessment"]["status"] == "failed"
    assert failed_set_two.json["data"]["result"]["assessment"]["correct_count"] == 26
    locked = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert [row["status"] for row in locked.json["data"]["levels"]] == ["locked", "locked"]

    retake_start = client.post(f"/api/levels/{level_a_id}/runs", headers=headers, json={})
    assert retake_start.status_code == 201
    retake_assessment_id = retake_start.json["data"]["assessment_id"]
    assert retake_assessment_id != failed_assessment_id
    retake_first = complete_set(client, headers, retake_start.json["data"]["run_id"], 19)
    retake_second_start = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert retake_second_start.status_code == 201
    passed = complete_set(client, headers, retake_second_start.json["data"]["run_id"], 19)
    assert passed.json["data"]["result"]["assessment"]["status"] == "passed"
    assert passed.json["data"]["result"]["assessment"]["correct_count"] == 38

    with app.app_context():
        failed = db.session.get(UnitAssessment, failed_assessment_id)
        retaken = db.session.get(UnitAssessment, retake_assessment_id)
        assert failed.status == "failed" and failed.correct_count == 26
        assert retaken.status == "passed" and retaken.correct_count == 38
        # A later failed record must not erase the earlier successful unit pass.
        from datetime import datetime, timedelta
        later_failed = UnitAssessment(
            user_id=user_id,
            unit_id=unit_id,
            status="failed",
            question_count=50,
            correct_count=20,
            score_pct=40,
            started_at=datetime.utcnow() + timedelta(seconds=1),
            finished_at=datetime.utcnow() + timedelta(seconds=1),
        )
        db.session.add(later_failed)
        db.session.commit()

    next_status = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert [row["status"] for row in next_status.json["data"]["levels"]] == ["unlocked", "locked"]
    passed_again = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    assert [row["status"] for row in passed_again.json["data"]["levels"]] == ["passed", "passed"]
    forbidden_retake = client.post(f"/api/levels/{level_a_id}/runs", headers=headers, json={})
    assert forbidden_retake.status_code == 409

    history = client.get("/api/analytics/student/summary?subject_id=1", headers=headers)
    assert history.status_code == 200
    assessments = [row for row in history.json["data"]["quiz_runs"] if row.get("assessment_id")]
    assert len(assessments) == 3
    saved_statuses = {row["assessment_id"]: row["status"] for row in assessments}
    assert saved_statuses[failed_assessment_id] == "failed"
    assert saved_statuses[retake_assessment_id] == "passed"


def test_gameplay_marks_run_failed_when_questions_are_exhausted_early(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    first = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    submitted = client.post(
        f"/api/attempts/{first['attempt_id']}/submit",
        headers=headers,
        json={"answer": "B"},
    )
    assert submitted.status_code == 200

    with app.app_context():
        seen_ids = {
            row[0]
            for row in db.session.query(UserQuestionHistory.question_id)
            .filter_by(user_id=user_id)
            .all()
        }
        run = db.session.get(LevelRun, run_id)
        remaining = Question.query.filter_by(topic_bank_id=run.level.unit.topics[0].topic_bank_id).all()
        for question in remaining:
            if question.id not in seen_ids:
                db.session.add(UserQuestionHistory(user_id=user_id, question_id=question.id, run_id=run_id))
        db.session.commit()

    exhausted = client.get(f"/api/runs/{run_id}/next", headers=headers)
    assert exhausted.status_code == 200
    assert exhausted.json["data"]["finished"] is True
    assert exhausted.json["data"]["result"]["questions_exhausted"] is True
    assert exhausted.json["data"]["result"]["status"] == "failed"
    assert exhausted.json["data"]["result"]["score_pct"] == 0.0
    with app.app_context():
        assert db.session.get(LevelRun, run_id).answered_count == 1


def test_pdf_parser_extracts_text_from_a_real_isolated_pdf(tmp_path):
    from services.file_parser import extract_text

    pdf_path = tmp_path / "local-test.pdf"
    pdf_path.write_bytes(make_minimal_pdf("Operating Systems Process Scheduling"))

    assert "Process Scheduling" in extract_text(pdf_path, ".pdf")


def test_real_image_parser_reports_pending_when_ocr_executable_is_missing(tmp_path, monkeypatch):
    import pytesseract
    from services.file_parser import ExtractionPending, extract_text

    image_path = tmp_path / "local-test.png"
    Image.new("RGB", (120, 40), color="white").save(image_path, format="PNG")
    monkeypatch.setattr(
        pytesseract.pytesseract,
        "tesseract_cmd",
        str(tmp_path / "tesseract-not-installed.exe"),
    )

    with pytest.raises(ExtractionPending, match="Tesseract OCR executable is not installed"):
        extract_text(image_path, ".png")


def test_student_analytics_returns_only_own_saved_activity_and_difficulty_breakdown(app, client):
    student_id, headers, level_id = create_gameplay_level(
        app,
        question_difficulties=([1, 2, 3] + [1] * 22) * 2,
    )
    other_student_id, other_headers = create_account(app)
    with app.app_context():
        db.session.get(User, student_id).total_xp = 30
        db.session.commit()
    run_id = start_gameplay_run(client, headers, level_id)

    for _ in range(3):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
        event = client.post(
            f"/api/attempts/{served['attempt_id']}/events",
            headers=headers,
            json={"event": "tab_switch", "event_index": 1, "hidden_seconds": 3},
        )
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": "A"},
        )
        assert hint.status_code == 200
        assert event.status_code == 200
        assert submitted.status_code == 200

    response = client.get(
        f"/api/analytics/student?user_id={other_student_id}",
        headers=headers,
    )
    assert response.status_code == 200
    data = response.json["data"]
    assert data["status"] == "ready"
    assert data["summary"]["question_attempts"] == 3
    assert data["summary"]["correct_answers"] == 3
    assert data["summary"]["accuracy_pct"] == 100.0
    assert data["summary"]["hint_usage_count"] == 3
    assert data["summary"]["tab_switch_count"] == 3
    assert data["quiz_runs"][0]["quiz_label"] == "Combined unit assessment"
    assert len(data["quiz_runs"][0]["sets"]) == 2
    assert len(data["subtopics"]) == 1
    assert all(
        data["subtopics"][0]["difficulty_breakdown"][difficulty]["question_attempts"] == 1
        for difficulty in ("easy", "moderate", "hard")
    )
    assert "correct_option" not in response.text
    assert "reference_solution" not in response.text
    assert "expected_answer" not in response.text

    other_analytics = client.get("/api/analytics/student", headers=other_headers)
    assert other_analytics.status_code == 200
    assert other_analytics.json["data"]["status"] == "empty"
    assert other_analytics.json["data"]["summary"]["question_attempts"] == 0
    assert student_id != other_student_id


def test_student_analytics_empty_state_and_role_protection(app, client):
    _, student_headers = create_account(app)
    _, teacher_headers = create_account(app, role="teacher")

    empty = client.get("/api/analytics/student/summary", headers=student_headers)
    assert empty.status_code == 200
    assert empty.json["data"]["status"] == "empty"
    assert empty.json["data"]["summary"]["accuracy_pct"] is None
    assert empty.json["data"]["subtopics"] == []
    assert client.get("/api/analytics/student", headers=student_headers).status_code == 200
    assert client.get("/api/analytics/student").status_code == 401
    assert client.get("/api/analytics/student", headers=teacher_headers).status_code == 403


def test_student_analytics_marks_needs_revision_after_five_distinct_wrong_answers(app, client):
    _student_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    _attempt_ids, question_ids = submit_wrong_answers(client, headers, run_id, 5)

    response = client.get("/api/analytics/student", headers=headers)
    assert response.status_code == 200
    data = response.json["data"]
    assert len(set(question_ids)) == 5
    assert data["summary"]["needs_revision_count"] == 1
    assert data["subtopics"][0]["incorrect_distinct_questions"] == 5
    assert data["subtopics"][0]["needs_revision"] is True


def test_hints_cost_xp_once_and_stop_at_five_per_set(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    with app.app_context():
        db.session.get(User, user_id).total_xp = 100
        db.session.commit()
    run_id = start_gameplay_run(client, headers, level_id)
    first = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]

    for _ in range(5):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
        assert hint.status_code == 200
        assert hint.json["data"]["xp_deducted"] == 10
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": "A"},
        )
        assert submitted.status_code == 200

    sixth = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    blocked = client.get(f"/api/attempts/{sixth['attempt_id']}/hint", headers=headers)
    assert blocked.status_code == 409
    assert blocked.json["data"]["hints_remaining"] == 0
    assert first["hints_remaining"] == 5
    saved = client.get(f"/api/runs/{run_id}", headers=headers)
    assert saved.status_code == 200
    assert saved.json["data"]["assessment"]["xp_earned"] == 50
    assert saved.json["data"]["assessment"]["hint_xp_spent"] == 50
    assert saved.json["data"]["assessment"]["xp_balance"] == 100
    with app.app_context():
        assert db.session.get(User, user_id).total_xp == 100
        assert UnitAssessment.query.one().xp_earned == 50
        assert UnitAssessment.query.one().hint_xp_spent == 50
        assert Attempt.query.filter(Attempt.run_id == run_id, Attempt.hints_viewed > 0).count() == 5


def test_question_timer_uses_difficulty_and_resumes_after_refresh(app, client):
    one_set = [1] * 8 + [2] * 11 + [3] * 6
    difficulties = one_set + one_set
    _user_id, headers, level_id = create_gameplay_level(
        app, question_total=50, question_difficulties=difficulties
    )
    run_id = start_gameplay_run(client, headers, level_id)
    expected = {1: 120, 2: 180, 3: 300}
    for _ in range(3):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        difficulty = served["question"]["difficulty"]
        assert served["time_limit_sec"] == expected[difficulty]
        assert served["time_limit_total_sec"] == expected[difficulty]
        with app.app_context():
            from datetime import datetime, timedelta
            attempt = db.session.get(Attempt, served["attempt_id"])
            attempt.started_at = datetime.utcnow() - timedelta(seconds=31)
            db.session.commit()
        resumed = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        assert resumed["attempt_id"] == served["attempt_id"]
        assert 88 <= resumed["time_limit_sec"] <= expected[difficulty] - 31
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": "A"},
        )
        assert submitted.status_code == 200


def test_all_four_canonical_subjects_use_mcq_quiz_runs(app, client):
    for subject_id in range(1, 5):
        _student_id, headers, level_id = create_gameplay_level(app, subject_id=subject_id)
        level = client.get(f"/api/levels/{level_id}", headers=headers)
        assert level.status_code == 200
        assert level.json["data"]["level_type"] == "mcq"
        assert level.json["data"]["required_question_count"] == 50

        run_id = start_gameplay_run(client, headers, level_id)
        served = client.get(f"/api/runs/{run_id}/next", headers=headers)
        assert served.status_code == 200
        assert served.json["data"]["question"]["q_type"] == "mcq"
        assert set(served.json["data"]["question"]["options"]) == {"A", "B", "C", "D"}
        assert "correct_option" not in served.json["data"]["question"]
