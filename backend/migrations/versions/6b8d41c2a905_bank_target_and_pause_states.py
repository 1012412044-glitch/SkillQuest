"""Use 80-question MCQ bank targets and persist generation pauses.

Revision ID: 6b8d41c2a905
Revises: 39fd6df3e1d0
Create Date: 2026-10-10
"""
from alembic import op
import sqlalchemy as sa


revision = "6b8d41c2a905"
down_revision = "39fd6df3e1d0"
branch_labels = None
depends_on = None


def upgrade():
    # New rows default to the revised target. Existing targets and their saved
    # questions are intentionally left untouched.
    op.alter_column(
        "topic_banks",
        "target_count",
        existing_type=sa.Integer(),
        server_default="80",
        existing_nullable=False,
    )
    op.alter_column(
        "topic_banks",
        "status",
        existing_type=sa.Enum("pending", "generating", "ready", "failed", name="topic_bank_status"),
        type_=sa.Enum("pending", "generating", "paused", "ready", "failed", name="topic_bank_status"),
        existing_nullable=False,
        existing_server_default="pending",
    )
    op.alter_column(
        "generation_jobs",
        "status",
        existing_type=sa.Enum("queued", "running", "done", "failed", name="generation_job_status"),
        type_=sa.Enum("queued", "running", "paused", "done", "failed", name="generation_job_status"),
        existing_nullable=False,
        existing_server_default="queued",
    )


def downgrade():
    # The prior status cannot be recovered because the pause does not record
    # whether a row was queued, running, or generating. Map pauses to resumable
    # valid legacy states before narrowing either enum.
    op.execute("UPDATE topic_banks SET status = 'generating' WHERE status = 'paused'")
    op.execute("UPDATE generation_jobs SET status = 'queued' WHERE status = 'paused'")
    op.alter_column(
        "generation_jobs",
        "status",
        existing_type=sa.Enum("queued", "running", "paused", "done", "failed", name="generation_job_status"),
        type_=sa.Enum("queued", "running", "done", "failed", name="generation_job_status"),
        existing_nullable=False,
        existing_server_default="queued",
    )
    op.alter_column(
        "topic_banks",
        "status",
        existing_type=sa.Enum("pending", "generating", "paused", "ready", "failed", name="topic_bank_status"),
        type_=sa.Enum("pending", "generating", "ready", "failed", name="topic_bank_status"),
        existing_nullable=False,
        existing_server_default="pending",
    )
    op.alter_column(
        "topic_banks",
        "target_count",
        existing_type=sa.Integer(),
        server_default="100",
        existing_nullable=False,
    )
