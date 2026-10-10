from io import BytesIO
from pathlib import Path
import zipfile

import pdfplumber
import pytesseract
from docx import Document
from PIL import Image, UnidentifiedImageError


class UploadValidationError(ValueError):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class ExtractionError(ValueError):
    pass


class ExtractionPending(Exception):
    """The uploaded file is safe, but an optional local parser is unavailable."""


ALLOWED_MIME_TYPES = {
    ".pdf": {"application/pdf"},
    ".docx": {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
    },
    ".txt": {"text/plain"},
    ".jpg": {"image/jpeg"},
    ".jpeg": {"image/jpeg"},
    ".png": {"image/png"},
}


def validate_upload(file_name, mime_type, content, max_bytes):
    """Validate extension, declared MIME, file signature, and basic content."""
    extension = Path(file_name).suffix.lower()
    if extension not in ALLOWED_MIME_TYPES:
        raise UploadValidationError("Supported files are PDF, DOCX, TXT, JPG, JPEG, and PNG.", 415)

    if len(content) > max_bytes:
        raise UploadValidationError("The file exceeds the 10 MB upload limit.", 413)
    if not content:
        raise UploadValidationError("The selected file is empty.")

    supplied_mime = (mime_type or "").split(";", 1)[0].strip().lower()
    if supplied_mime not in ALLOWED_MIME_TYPES[extension] | {"application/octet-stream"}:
        raise UploadValidationError("The file type does not match its extension.", 415)

    if extension == ".pdf" and not content.startswith(b"%PDF-"):
        raise UploadValidationError("The file is not a valid PDF.", 415)
    if extension == ".docx":
        try:
            with zipfile.ZipFile(BytesIO(content)) as archive:
                if "word/document.xml" not in archive.namelist():
                    raise UploadValidationError("The DOCX file has no document content.", 415)
                expanded_size = sum(item.file_size for item in archive.infolist())
                if expanded_size > max_bytes * 20:
                    raise UploadValidationError("The DOCX expands beyond the allowed processing size.", 413)
        except zipfile.BadZipFile as error:
            raise UploadValidationError("The file is not a valid DOCX document.", 415) from error
    if extension in {".jpg", ".jpeg"} and not content.startswith(b"\xff\xd8\xff"):
        raise UploadValidationError("The file is not a valid JPEG image.", 415)
    if extension == ".png" and not content.startswith(b"\x89PNG\r\n\x1a\n"):
        raise UploadValidationError("The file is not a valid PNG image.", 415)
    if extension == ".txt":
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise UploadValidationError("Text files must use UTF-8 encoding.") from error

    file_type = "image" if extension in {".jpg", ".jpeg", ".png"} else (
        "pdf" if extension == ".pdf" else "text"
    )
    return extension, file_type


def extract_text(file_path, extension):
    """Extract text locally; no external AI service is called here."""
    path = Path(file_path)
    try:
        if extension == ".pdf":
            with pdfplumber.open(path) as pdf:
                text = "\n\n".join(page.extract_text() or "" for page in pdf.pages)
        elif extension == ".docx":
            document = Document(path)
            paragraphs = [paragraph.text for paragraph in document.paragraphs]
            table_rows = [
                "\t".join(cell.text for cell in row.cells)
                for table in document.tables
                for row in table.rows
            ]
            text = "\n".join(paragraphs + table_rows)
        elif extension == ".txt":
            text = path.read_text(encoding="utf-8-sig")
        else:
            try:
                with Image.open(path) as image:
                    text = pytesseract.image_to_string(image)
            except pytesseract.TesseractNotFoundError as error:
                raise ExtractionPending(
                    "Image stored; the Tesseract OCR executable is not installed, so extraction is pending."
                ) from error
            except UnidentifiedImageError as error:
                raise ExtractionError("The image could not be decoded.") from error
    except ExtractionPending:
        raise
    except Exception as error:
        raise ExtractionError("Text extraction failed for this file.") from error

    if not text.strip():
        raise ExtractionError("No readable text was found in this file.")
    return text.strip()