"""Add provider usage reservations and recoverable job leases.

Revision ID: c7e82a4b190d
Revises: b71a7e90d2c4
Create Date: 2026-10-10
"""
from alembic import op
import sqlalchemy as sa


revision = "c7e82a4b190d"
down_revision = "b71a7e90d2c4"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("syllabi") as batch_op:
        batch_op.add_column(sa.Column("analysis_started_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("generation_jobs") as batch_op:
        batch_op.add_column(sa.Column("started_at", sa.DateTime(), nullable=True))
    with op.batch_alter_table("llm_call_log") as batch_op:
        batch_op.add_column(sa.Column("provider_error_code", sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column("input_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("estimated_input_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("total_tokens", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("reserved_tokens", sa.Integer(), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("usage_quality", sa.Enum("exact", "estimated", "unavailable", name="llm_usage_quality"), server_default="unavailable", nullable=False))
        batch_op.add_column(sa.Column("user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("is_retry", sa.Boolean(), server_default="0", nullable=False))
        batch_op.add_column(sa.Column("duration_ms", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("started_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("finished_at", sa.DateTime(), nullable=True))
        batch_op.create_index("ix_llm_call_log_user_id", ["user_id"])
        batch_op.create_foreign_key(
            "fk_llm_call_log_user_id_users", "users", ["user_id"], ["id"], ondelete="SET NULL"
        )

    op.create_table(
        "gemini_usage_gate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("touched_at", sa.DateTime(), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
    )
    op.execute(sa.text("INSERT INTO gemini_usage_gate (id) VALUES (1)"))


def downgrade():
    op.drop_table("gemini_usage_gate")
    with op.batch_alter_table("llm_call_log") as batch_op:
        batch_op.drop_constraint("fk_llm_call_log_user_id_users", type_="foreignkey")
        batch_op.drop_index("ix_llm_call_log_user_id")
        batch_op.drop_column("finished_at")
        batch_op.drop_column("started_at")
        batch_op.drop_column("duration_ms")
        batch_op.drop_column("is_retry")
        batch_op.drop_column("user_id")
        batch_op.drop_column("usage_quality")
        batch_op.drop_column("reserved_tokens")
        batch_op.drop_column("total_tokens")
        batch_op.drop_column("input_tokens")
        batch_op.drop_column("estimated_input_tokens")
        batch_op.drop_column("provider_error_code")
    with op.batch_alter_table("generation_jobs") as batch_op:
        batch_op.drop_column("started_at")
    with op.batch_alter_table("syllabi") as batch_op:
        batch_op.drop_column("analysis_started_at")
