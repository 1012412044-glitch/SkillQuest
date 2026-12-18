import sys
from pathlib import Path

from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable


BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BACKEND_DIR.parent
sys.path.insert(0, str(BACKEND_DIR))

from app import create_app, db
from models import User


def export_schema():
    app = create_app()
    with app.app_context():
        dialect = mysql.dialect()
        statements = [
            "CREATE DATABASE IF NOT EXISTS skillquest CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;",
            "USE skillquest;",
        ]

        for table in db.metadata.sorted_tables:
            statements.append(
                str(CreateTable(table).compile(dialect=dialect)).strip() + ";"
            )
            statements.extend(
                str(CreateIndex(index).compile(dialect=dialect)).strip() + ";"
                for index in sorted(table.indexes, key=lambda item: item.name or "")
            )

        schema_path = PROJECT_DIR / "database" / "schema.sql"
        schema_path.parent.mkdir(parents=True, exist_ok=True)
        schema_text = "\n\n".join(statements)
        schema_text = "\n".join(line.rstrip() for line in schema_text.splitlines()) + "\n"
        schema_path.write_text(schema_text, encoding="utf-8")
        print(f"Exported schema for {len(db.metadata.tables)} model table(s).")


if __name__ == "__main__":
    export_schema()
