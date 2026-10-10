from io import BytesIO
from pathlib import Path
import secrets

import bcrypt
from docx import Document
from flask_jwt_extended import create_access_token
from PIL import Image
import pytest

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
    User,
    UserQuestionHistory,
)
from services.level_service import create_levels_for_unit
from services.bank_service import plan_generation_jobs, validate_question, QuestionValidationError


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
    GEMINI_MAX_QUESTIONS_PER_CHUNK = 20
    LLM_DAILY_REQUEST_BUDGET = 15
    LLM_MIN_SECONDS_BETWEEN_CALLS = 0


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
        )
        db.session.add(user)
        db.session.commit()
        token = create_access_token(identity=str(user.id), additional_claims={"role": role})
        return user.id, {"Authorization": f"Bearer {token}"}


def create_gameplay_level(
    app, *, subject_id=1, question_total=25, time_limit=180, question_difficulties=None, question_hint="Think about how the stored concept applies."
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


def submit_wrong_answers(client, headers, run_id, count):
    attempt_ids = []
    question_ids = []
    for _ in range(count):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        attempt_ids.append(served["attempt_id"])
        question_ids.append(served["question"]["id"])
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit", headers=headers, json={"answer": "B"}
        )
        assert submitted.status_code == 200
        assert submitted.json["data"]["is_correct"] is False
    return attempt_ids, question_ids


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


def test_anonymous_requests_cannot_access_subject_or_syllabus_endpoints(client):
    assert client.get("/api/subjects").status_code == 401
    assert client.get("/api/syllabi").status_code == 401
    assert client.post("/api/subjects/1/syllabus").status_code == 401


def test_student_can_upload_text_syllabus_and_it_is_owned_and_extracted(app, client):
    user_id, headers = create_account(app)
    response = client.post(
        "/api/subjects/1/syllabus",
        headers=headers,
        data={"file": (BytesIO(b"Unit 1: Classes\nTopic: Objects"), "intro.txt", "text/plain")},
        content_type="multipart/form-data",
    )

    assert response.status_code == 201
    record = response.json["data"]
    assert record["status"] == "processed"
    assert record["subject_id"] == 1
    assert record["user_id"] == user_id
    assert record["file_type"] == "text"
    assert record["file_name"] == "intro.txt"
    assert record["extracted_text"] == "Unit 1: Classes\nTopic: Objects"

    with app.app_context():
        saved = db.session.get(Syllabus, record["id"])
        assert saved is not None
        assert saved.user_id == user_id
        assert saved.subject.name == "Java"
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
            subject_id=1,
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
    monkeypatch.setattr("routes.analysis.extract_syllabus_structure", lambda *_args: structure)
    response = client.post(f"/api/syllabi/{syllabus_id}/analyze", headers=headers)

    assert response.status_code == 200
    assert response.json["data"]["units"][0]["title"] == "Detected Real Unit"
    assert len(response.json["data"]["units"][0]["levels"]) == 2
    with app.app_context():
        assert Unit.query.count() == 1
        assert Topic.query.count() == 1
        assert TopicBank.query.count() == 1
        assert GenerationJob.query.count() == 5
        assert max(job.requested_count for job in GenerationJob.query.all()) <= 20
        assert sum(job.requested_count for job in GenerationJob.query.all()) == 80
        assert Question.query.count() == 0
        assert LlmCallLog.query.count() == 0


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


def test_hint_endpoint_returns_only_stored_hint_and_records_usage(app, client):
    user_id, headers, level_id = create_gameplay_level(app)
    _other_user_id, other_headers = create_account(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]

    wrong_owner = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=other_headers)
    assert wrong_owner.status_code == 404
    response = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
    assert response.status_code == 200
    assert response.json["data"] == {
        "available": True,
        "hint": "Think about how the stored concept applies.",
    }
    assert "correct_option" not in response.json["data"]
    assert "correct_answer" not in response.json["data"]
    assert "explanation" not in response.json["data"]
    assert "The saved answer is A." not in response.get_data(as_text=True)
    with app.app_context():
        attempt = Attempt.query.filter_by(user_id=user_id, id=served["attempt_id"]).one()
        assert attempt.hints_viewed == 1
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


def test_tab_switch_event_is_recorded_only_for_active_attempt_and_never_fails_run(app, client):
    _user_id, headers, level_id = create_gameplay_level(app)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
    attempt_id = served["attempt_id"]
    recorded = client.post(
        f"/api/attempts/{attempt_id}/events", headers=headers, json={"event": "tab_switch"}
    )
    assert recorded.status_code == 200
    assert recorded.json["data"]["tab_switch_count"] == 1
    with app.app_context():
        attempt = db.session.get(Attempt, attempt_id)
        run = db.session.get(LevelRun, run_id)
        assert attempt.outcome is None
        assert attempt.tab_switch_count == 1
        assert run.status == "in_progress"
        assert run.answered_count == 0
        assert run.correct_count == 0

    submitted = client.post(f"/api/attempts/{attempt_id}/submit", headers=headers, json={"answer": "A"})
    assert submitted.status_code == 200
    inactive = client.post(
        f"/api/attempts/{attempt_id}/events", headers=headers, json={"event": "tab_switch"}
    )
    assert inactive.status_code == 409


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


def test_mixed_difficulty_plan_and_safe_shortage_fallback(app, client):
    difficulties = [1] * 8 + [2] * 11 + [3] * 6
    _, headers, level_id = create_gameplay_level(app, question_total=25, question_difficulties=difficulties)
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

    _, shortage_headers, shortage_level_id = create_gameplay_level(app, question_total=25)
    shortage_run = start_gameplay_run(client, shortage_headers, shortage_level_id)
    for _ in range(8):
        served = client.get(f"/api/runs/{shortage_run}/next", headers=shortage_headers).json["data"]
        client.post(f"/api/attempts/{served['attempt_id']}/submit", headers=shortage_headers, json={"answer": "A"})
    shortage = client.get(f"/api/runs/{shortage_run}/next", headers=shortage_headers).json["data"]
    assert shortage["planned_difficulty"] == "Moderate"
    assert shortage["delivered_difficulty"] == "Easy"
    assert "No unseen Moderate MCQ" in shortage["difficulty_adjustment"]


def test_wrong_answer_prioritizes_unseen_easier_question_from_same_subtopic(app, client):
    difficulties = [1, 2, 2, 3] + [3] * 21
    _, headers, level_id = create_gameplay_level(
        app, question_total=25, question_difficulties=difficulties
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
    difficulties = [1, 2, 3] + [3] * 22
    _, headers, level_id = create_gameplay_level(
        app, question_total=25, question_difficulties=difficulties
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
    teacher_result = client.get("/api/analytics/teacher/needs-revision", headers=teacher_headers)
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
    updated_topic = client.get("/api/subjects/1/units", headers=headers).json["data"][0]["topics"][0]
    assert updated_topic["incorrect_distinct_questions"] == 5
    assert updated_topic["needs_revision"] is True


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
    response = client.get("/api/analytics/teacher/overview", headers=teacher_headers)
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
    assert row["incorrect_distinct_questions"] == 5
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
        }
    ]
    assert len(data["needs_revision"]) == 1


def test_teacher_analytics_empty_data_and_role_protection(app, client):
    _teacher_id, teacher_headers = create_account(app, role="teacher")
    empty = client.get("/api/analytics/teacher/overview", headers=teacher_headers)
    assert empty.status_code == 200
    assert empty.json["data"]["summary"]["student_count"] == 0
    assert empty.json["data"]["ml"]["revision_risk"]["status"] == "insufficient_data_to_train"
    assert empty.json["data"]["ml"]["performance_clusters"]["status"] == "insufficient_data"
    assert empty.json["data"]["summary"]["quiz_attempts"] == 0
    assert empty.json["data"]["performance"] == []
    assert empty.json["data"]["needs_revision"] == []
    assert empty.json["data"]["ml"]["revision_risk"]["status"] == "insufficient_data_to_train"
    assert empty.json["data"]["ml"]["performance_clusters"]["status"] == "insufficient_data"

    _student_id, student_headers = create_account(app)
    forbidden = client.get("/api/analytics/teacher/overview", headers=student_headers)
    assert forbidden.status_code == 403
    assert client.get("/api/analytics/teacher/overview").status_code == 401


def test_run_requires_25_unseen_mcqs_without_creating_partial_run(app, client):
    _, headers, level_id = create_gameplay_level(app, question_total=24)
    response = client.post(f"/api/levels/{level_id}/runs", headers=headers, json={})
    assert response.status_code == 409
    assert response.json["data"]["available_questions"] == 24
    assert response.json["data"]["required_questions"] == 25
    with app.app_context():
        assert LevelRun.query.count() == 0


def test_gameplay_timeout_requires_elapsed_limit_and_saves_timeout(app, client):
    user_id, headers, level_id = create_gameplay_level(app, time_limit=60)
    run_id = start_gameplay_run(client, headers, level_id)
    served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]

    early = client.post(
        f"/api/attempts/{served['attempt_id']}/timeout",
        headers=headers,
        json={},
    )
    assert early.status_code == 409

    with app.app_context():
        attempt = db.session.get(Attempt, served["attempt_id"])
        from datetime import datetime, timedelta
        attempt.started_at = datetime.utcnow() - timedelta(seconds=61)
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


def test_gameplay_passes_at_or_above_70_percent_and_completes_unit(app, client):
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
        db.session.commit()
    run_id = start_gameplay_run(client, headers, level_id)
    last_response = None
    for index in range(25):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        answer = "A" if index < 18 else "B"
        last_response = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": answer},
        )
        assert last_response.status_code == 200

    result = last_response.json["data"]["result"]
    assert result["passed"] is True
    assert result["score_pct"] == 72.0
    assert result["xp_earned"] == 230  # 18 correct x 10 XP + first-run bonus
    with app.app_context():
        run = db.session.get(LevelRun, run_id)
        progress = LevelProgress.query.filter_by(user_id=user_id, level_id=level_id).one()
        unit_id = run.level.unit_id
        user = db.session.get(User, user_id)
        assert run.status == "passed"
        assert run.answered_count == 25
        assert run.correct_count == 18
        assert progress.status == "passed"
        assert progress.best_score_pct == 72.0
        assert user.total_xp == 230
    unit_levels = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    assert unit_levels.status_code == 200
    assert unit_levels.json["data"]["unit_complete"] is True
    assert [item["quiz_label"] for item in unit_levels.json["data"]["levels"]] == ["Quiz A", "Quiz B"]
    assert [item["status"] for item in unit_levels.json["data"]["levels"]] == ["passed", "unlocked"]
    next_unit_levels = client.get(f"/api/units/{next_unit_id}/levels", headers=headers)
    assert next_unit_levels.status_code == 200
    assert [item["status"] for item in next_unit_levels.json["data"]["levels"]] == ["unlocked", "unlocked"]


def test_passing_quiz_b_also_completes_the_unit(app, client):
    user_id, headers, level_a_id = create_gameplay_level(app)
    with app.app_context():
        level_a = db.session.get(Level, level_a_id)
        unit_id = level_a.unit_id
        level_b_id = next(level.id for level in level_a.unit.levels if level.level_no == 2)
    run_response = client.post(f"/api/levels/{level_b_id}/runs", headers=headers, json={})
    assert run_response.status_code == 201
    run_id = run_response.json["data"]["run_id"]
    for index in range(25):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        submitted = client.post(
            f"/api/attempts/{served['attempt_id']}/submit",
            headers=headers,
            json={"answer": "A" if index < 18 else "B"},
        )
        assert submitted.status_code == 200
    status = client.get(f"/api/units/{unit_id}/levels", headers=headers)
    assert status.json["data"]["unit_complete"] is True
    assert [item["status"] for item in status.json["data"]["levels"]] == ["unlocked", "passed"]
    with app.app_context():
        assert LevelProgress.query.filter_by(user_id=user_id, level_id=level_b_id, status="passed").count() == 1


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
        question_difficulties=[1, 2, 3] + [1] * 22,
    )
    other_student_id, other_headers = create_account(app)
    run_id = start_gameplay_run(client, headers, level_id)

    for _ in range(3):
        served = client.get(f"/api/runs/{run_id}/next", headers=headers).json["data"]
        hint = client.get(f"/api/attempts/{served['attempt_id']}/hint", headers=headers)
        event = client.post(
            f"/api/attempts/{served['attempt_id']}/events",
            headers=headers,
            json={"event": "tab_switch"},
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
    assert data["quiz_runs"][0]["quiz_label"] == "Quiz A"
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


def test_all_four_canonical_subjects_use_mcq_quiz_runs(app, client):
    for subject_id in range(1, 5):
        _student_id, headers, level_id = create_gameplay_level(app, subject_id=subject_id)
        level = client.get(f"/api/levels/{level_id}", headers=headers)
        assert level.status_code == 200
        assert level.json["data"]["level_type"] == "mcq"
        assert level.json["data"]["required_question_count"] == 25

        run_id = start_gameplay_run(client, headers, level_id)
        served = client.get(f"/api/runs/{run_id}/next", headers=headers)
        assert served.status_code == 200
        assert served.json["data"]["question"]["q_type"] == "mcq"
        assert set(served.json["data"]["question"]["options"]) == {"A", "B", "C", "D"}
        assert "correct_option" not in served.json["data"]["question"]
