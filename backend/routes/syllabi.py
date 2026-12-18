from pathlib import Path
import uuid

from flask import Blueprint, current_app, request
from flask_jwt_extended import jwt_required
from sqlalchemy import delete, inspect, select
from sqlalchemy.exc import SQLAlchemyError
from werkzeug.utils import secure_filename

from extensions import db
from models import (
    Attempt,
    Level,
    LevelProgress,
    LevelRun,
    Subject,
    Syllabus,
    Topic,
    Unit,
    UnitAssessment,
    UserQuestionHistory,
)
from routes.common import current_student, response
from services.file_parser import (
    ExtractionError,
    ExtractionPending,
    UploadValidationError,
    extract_text,
    validate_upload,
)
from services.analysis_status import recover_stale_analysis


syllabi_bp = Blueprint("syllabi", __name__)
syllabus_upload_bp = Blueprint("syllabus_upload", __name__)


def _safe_display_name(filename, extension):
    safe_name = secure_filename(filename or "")
    if not safe_name:
        safe_name = f"syllabus{extension}"
    return safe_name[:255]


@syllabi_bp.get("")
@jwt_required()
def list_syllabi():
    student, error = current_student()
    if error:
        return error

    query = Syllabus.query.filter_by(user_id=student.id)
    subject_value = request.args.get("subject_id")
    if subject_value:
        try:
            subject_id = int(subject_value)
        except ValueError:
            return response(None, "subject_id must be an integer.", 400, False)
        query = query.filter_by(subject_id=subject_id)

    syllabi = query.order_by(Syllabus.uploaded_at.desc(), Syllabus.id.desc()).all()
    stale_changed = False
    for item in syllabi:
        stale_changed = recover_stale_analysis(item) or stale_changed
    if stale_changed:
        syllabi = query.order_by(Syllabus.uploaded_at.desc(), Syllabus.id.desc()).all()
    return response([item.to_dict() for item in syllabi], "Syllabi loaded successfully.")


@syllabi_bp.get("/<int:syllabus_id>")
@jwt_required()
def get_syllabus(syllabus_id):
    student, error = current_student()
    if error:
        return error

    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)
    recover_stale_analysis(syllabus)
    return response(syllabus.to_dict(include_text=True), "Syllabus loaded successfully.")


@syllabi_bp.post("/<int:syllabus_id>/extract")
@jwt_required()
def retry_syllabus_extraction(syllabus_id):
    """Retry local text extraction for an owned syllabus; never calls Gemini."""
    student, error = current_student()
    if error:
        return error

    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)

    if syllabus.extracted_text and syllabus.extracted_text.strip():
        if syllabus.status != "processed":
            syllabus.status = "processed"
            syllabus.error_message = None
            db.session.commit()
        return response(
            syllabus.to_dict(),
            "Text is already extracted. You can analyze this syllabus now.",
        )

    if syllabus.status not in {"uploaded", "failed", "processing"}:
        return response(
            {"status": syllabus.status, "text_available": False},
            "This syllabus is not ready for text extraction.",
            409,
            False,
        )

    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    file_path = (upload_dir / syllabus.storage_name).resolve()
    if file_path.parent != upload_dir or not file_path.is_file():
        syllabus.status = "failed"
        syllabus.error_message = (
            "The stored syllabus file is missing. Upload the file again to extract its text."
        )
        db.session.commit()
        return response(
            syllabus.to_dict(),
            syllabus.error_message,
            404,
            False,
        )

    syllabus.status = "processing"
    syllabus.error_message = None
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return response(None, "The extraction status could not be updated.", 500, False)

    try:
        extracted_text = extract_text(file_path, syllabus.file_extension)
    except ExtractionPending as pending_error:
        syllabus.status = "uploaded"
        syllabus.error_message = str(pending_error)
        db.session.commit()
        return response(
            syllabus.to_dict(),
            str(pending_error),
            409,
            False,
        )
    except ExtractionError as extraction_error:
        syllabus.status = "failed"
        syllabus.error_message = str(extraction_error)
        db.session.commit()
        return response(
            syllabus.to_dict(),
            str(extraction_error),
            422,
            False,
        )

    syllabus.extracted_text = extracted_text
    syllabus.status = "processed"
    syllabus.error_message = None
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        return response(None, "Extracted text could not be saved.", 500, False)

    return response(
        syllabus.to_dict(),
        "Text extraction completed locally. Click Analyze with Gemini when you are ready.",
    )


@syllabi_bp.delete("/<int:syllabus_id>")
@jwt_required()
def delete_syllabus(syllabus_id):
    student, error = current_student()
    if error:
        return error

    syllabus = Syllabus.query.filter_by(id=syllabus_id, user_id=student.id).first()
    if syllabus is None:
        return response(None, "Syllabus not found.", 404, False)

    storage_name = syllabus.storage_name
    owner_id = syllabus.user_id
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    file_path = (upload_dir / storage_name).resolve()

    try:
        # Use explicit SQL deletes instead of ORM relationship cascades. Older
        # local databases may not yet have the optional assessment migration,
        # and ORM cascades would query its missing table/columns while loading
        # child relationships. Keep this entire database cleanup transactional.
        unit_ids = db.session.execute(
            select(Unit.id).where(Unit.syllabus_id == syllabus.id)
        ).scalars().all()
        level_ids = (
            db.session.execute(
                select(Level.id).where(Level.unit_id.in_(unit_ids))
            ).scalars().all()
            if unit_ids
            else []
        )
        run_rows = (
            db.session.execute(
                select(LevelRun.id, LevelRun.user_id).where(LevelRun.level_id.in_(level_ids))
            ).all()
            if level_ids
            else []
        )
        run_ids = [row.id for row in run_rows]

        # Units belong to one student's syllabus. Refuse to erase another
        # student's records if legacy or manually edited data crossed owners.
        progress_rows = (
            db.session.execute(
                select(LevelProgress.user_id).where(LevelProgress.level_id.in_(level_ids))
            ).scalars().all()
            if level_ids
            else []
        )
        foreign_attempt_count = (
            db.session.execute(
                select(Attempt.id)
                .where(Attempt.run_id.in_(run_ids), Attempt.user_id != owner_id)
                .limit(1)
            ).first()
            if run_ids
            else None
        )
        foreign_history_count = (
            db.session.execute(
                select(UserQuestionHistory.id)
                .where(
                    UserQuestionHistory.run_id.in_(run_ids),
                    UserQuestionHistory.user_id != owner_id,
                )
                .limit(1)
            ).first()
            if run_ids
            else None
        )
        assessment_table_exists = inspect(db.engine).has_table(
            UnitAssessment.__tablename__
        )
        assessment_rows = []
        if assessment_table_exists and unit_ids:
            assessment_rows = db.session.execute(
                select(UnitAssessment.user_id).where(
                    UnitAssessment.unit_id.in_(unit_ids)
                )
            ).scalars().all()

        if (
            any(row.user_id != owner_id for row in run_rows)
            or any(user_id != owner_id for user_id in progress_rows)
            or any(user_id != owner_id for user_id in assessment_rows)
            or foreign_attempt_count
            or foreign_history_count
        ):
            db.session.rollback()
            return response(
                None,
                "This syllabus is linked to learning records owned by another student and cannot be deleted here.",
                409,
                False,
            )

        if run_ids:
            db.session.execute(
                delete(UserQuestionHistory).where(UserQuestionHistory.run_id.in_(run_ids))
            )
            db.session.execute(delete(Attempt).where(Attempt.run_id.in_(run_ids)))
            db.session.execute(delete(LevelRun).where(LevelRun.id.in_(run_ids)))
        if level_ids:
            db.session.execute(
                delete(LevelProgress).where(LevelProgress.level_id.in_(level_ids))
            )
        if assessment_table_exists and unit_ids:
            assessment = UnitAssessment.__table__
            db.session.execute(
                delete(assessment).where(assessment.c.unit_id.in_(unit_ids))
            )
        if level_ids:
            db.session.execute(delete(Level).where(Level.id.in_(level_ids)))
        if unit_ids:
            db.session.execute(delete(Topic).where(Topic.unit_id.in_(unit_ids)))
            db.session.execute(delete(Unit).where(Unit.id.in_(unit_ids)))

        # Topic banks, questions and generation jobs are global reusable assets.
        # Deleting one student's syllabus removes only that student's tree/history.
        db.session.execute(
            delete(Syllabus).where(
                Syllabus.id == syllabus.id,
                Syllabus.user_id == owner_id,
            )
        )
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to delete a syllabus and its owned learning history.")
        return response(
            None,
            "The syllabus and its learning records could not be deleted. No database changes were committed.",
            500,
            False,
        )

    file_deleted = False
    if file_path.parent == upload_dir and file_path.is_file():
        try:
            file_path.unlink()
            file_deleted = not file_path.exists()
        except OSError:
            current_app.logger.warning("Unable to remove a deleted syllabus file.")
    if file_deleted or not file_path.exists():
        return response(
            {
                "id": syllabus_id,
                "file_deleted": True,
            },
            "Syllabus and its learning records deleted successfully. Shared question banks were preserved.",
        )
    return response(
        {
            "id": syllabus_id,
            "file_deleted": False,
        },
        "Syllabus and its learning records were deleted, but the stored file could not be removed. Shared question banks were preserved.",
    )


@syllabus_upload_bp.post("/<int:subject_id>/syllabus")
@jwt_required()
def upload_syllabus(subject_id):
    student, error = current_student()
    if error:
        return error

    subject = db.session.get(Subject, subject_id)
    if subject is None:
        return response(None, "Subject not found.", 404, False)

    upload = request.files.get("file")
    plain_text = request.form.get("text")
    if upload is None and plain_text is None:
        return response(None, "Choose a syllabus file or enter plain text.", 400, False)
    if upload is not None and plain_text is not None:
        return response(None, "Upload a file or enter text, not both.", 400, False)

    max_size = current_app.config["MAX_SYLLABUS_FILE_SIZE"]
    if upload is not None:
        raw_filename = upload.filename or ""
        if not raw_filename:
            return response(None, "The selected file has no filename.", 400, False)
        safe_name = secure_filename(raw_filename)
        extension = Path(safe_name).suffix.lower()
        content = upload.stream.read(max_size + 1)
        try:
            extension, file_type = validate_upload(
                safe_name,
                upload.mimetype,
                content,
                max_size,
            )
        except UploadValidationError as validation_error:
            return response(None, str(validation_error), validation_error.status_code, False)
        display_name = _safe_display_name(safe_name, extension)
    else:
        if not isinstance(plain_text, str) or not plain_text.strip():
            return response(None, "Enter non-empty syllabus text.", 400, False)
        content = plain_text.encode("utf-8")
        if len(content) > max_size:
            return response(None, "The text exceeds the 10 MB upload limit.", 413, False)
        extension = ".txt"
        file_type = "text"
        display_name = "syllabus.txt"

    storage_name = f"{uuid.uuid4().hex}{extension}"
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"]).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_path = (upload_dir / storage_name).resolve()
    if file_path.parent != upload_dir:
        return response(None, "Unable to store this file safely.", 400, False)

    try:
        with file_path.open("xb") as stored_file:
            stored_file.write(content)
        syllabus = Syllabus(
            user_id=student.id,
            subject_id=subject.id,
            file_name=display_name,
            storage_name=storage_name,
            file_extension=extension,
            file_type=file_type,
            file_size_bytes=len(content),
            status="uploaded",
        )
        db.session.add(syllabus)
        db.session.commit()
    except (OSError, SQLAlchemyError):
        db.session.rollback()
        if file_path.is_file():
            file_path.unlink()
        return response(None, "The syllabus could not be stored.", 500, False)

    try:
        syllabus.status = "processing"
        syllabus.error_message = None
        db.session.commit()
        extracted_text = extract_text(file_path, extension)
    except ExtractionPending as pending_error:
        syllabus.status = "uploaded"
        syllabus.error_message = str(pending_error)
        db.session.commit()
        return response(
            syllabus.to_dict(include_text=True),
            "Syllabus stored; text extraction is pending.",
            201,
        )
    except ExtractionError as extraction_error:
        syllabus.status = "failed"
        syllabus.error_message = str(extraction_error)
        db.session.commit()
        return response(
            syllabus.to_dict(include_text=True),
            "Syllabus stored, but text extraction failed.",
            201,
        )
    except SQLAlchemyError:
        db.session.rollback()
        return response(None, "The syllabus was stored, but its status could not be updated.", 500, False)

    syllabus.extracted_text = extracted_text
    syllabus.status = "processed"
    syllabus.error_message = None
    db.session.commit()
    return response(
        syllabus.to_dict(include_text=True),
        "Syllabus uploaded and text extracted. Click Analyze with Gemini when you are ready.",
        201,
    )
