"""Attach provider attempts to their syllabus or generation job.

Revision ID: a61e4b2d9c70
Revises: e41c7f2a9b30
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa


revision = "a61e4b2d9c70"
down_revision = "e41c7f2a9b30"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("llm_call_log") as batch_op:
        batch_op.add_column(
            sa.Column("attempt_no", sa.Integer(), server_default="1", nullable=False)
        )
        batch_op.add_column(sa.Column("retry_after_seconds", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("syllabus_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("generation_job_id", sa.Integer(), nullable=True))
        batch_op.create_index("ix_llm_call_log_syllabus_id", ["syllabus_id"])
        batch_op.create_index("ix_llm_call_log_generation_job_id", ["generation_job_id"])
        batch_op.create_foreign_key(
            "fk_llm_call_log_syllabus_id_syllabi",
            "syllabi",
            ["syllabus_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_foreign_key(
            "fk_llm_call_log_generation_job_id_generation_jobs",
            "generation_jobs",
            ["generation_job_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade():
    with op.batch_alter_table("llm_call_log") as batch_op:
        batch_op.drop_constraint(
            "fk_llm_call_log_generation_job_id_generation_jobs", type_="foreignkey"
        )
        batch_op.drop_constraint("fk_llm_call_log_syllabus_id_syllabi", type_="foreignkey")
        batch_op.drop_index("ix_llm_call_log_generation_job_id")
        batch_op.drop_index("ix_llm_call_log_syllabus_id")
        batch_op.drop_column("generation_job_id")
        batch_op.drop_column("syllabus_id")
        batch_op.drop_column("retry_after_seconds")
        batch_op.drop_column("attempt_no")
