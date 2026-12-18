"""Persist combined two-set unit assessments.

Revision ID: b71a7e90d2c4
Revises: 6b8d41c2a905
Create Date: 2026-10-10
"""
from alembic import op
import sqlalchemy as sa


revision = "b71a7e90d2c4"
down_revision = "6b8d41c2a905"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "unit_assessments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("unit_id", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("in_progress", "passed", "failed", "abandoned", name="unit_assessment_status"),
            server_default="in_progress",
            nullable=False,
        ),
        sa.Column("question_count", sa.Integer(), server_default="50", nullable=False),
        sa.Column("correct_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("score_pct", sa.Float(), server_default="0", nullable=False),
        sa.Column("hint_xp_spent", sa.Integer(), server_default="0", nullable=False),
        sa.Column("xp_earned", sa.Integer(), server_default="0", nullable=False),
        sa.Column("started_at", sa.DateTime(), server_default=sa.func.current_timestamp(), nullable=False),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.CheckConstraint("question_count = 50", name="ck_unit_assessment_question_count"),
        sa.CheckConstraint(
            "correct_count >= 0 AND correct_count <= question_count",
            name="ck_unit_assessment_correct_count",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["unit_id"], ["units.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_unit_assessments_user_id", "unit_assessments", ["user_id"])
    op.create_index("ix_unit_assessments_unit_id", "unit_assessments", ["unit_id"])
    op.create_index(
        "ix_unit_assessments_user_unit_status",
        "unit_assessments",
        ["user_id", "unit_id", "status"],
    )

    with op.batch_alter_table("level_runs") as batch_op:
        batch_op.add_column(sa.Column("assessment_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("set_number", sa.SmallInteger(), nullable=True))
        batch_op.create_foreign_key(
            "fk_level_runs_assessment_id_unit_assessments",
            "unit_assessments",
            ["assessment_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_check_constraint(
            "ck_level_run_set_number",
            "set_number IS NULL OR set_number IN (1, 2)",
        )
        batch_op.create_unique_constraint(
            "uq_assessment_set_number", ["assessment_id", "set_number"]
        )
    op.create_index("ix_level_runs_assessment_id", "level_runs", ["assessment_id"])


def downgrade():
    connection = op.get_bind()
    assessment_count = connection.execute(
        sa.text("SELECT COUNT(*) FROM unit_assessments")
    ).scalar_one()
    if assessment_count:
        raise RuntimeError(
            "Cannot downgrade while unit assessments exist; export or preserve their results first."
        )

    op.drop_index("ix_level_runs_assessment_id", table_name="level_runs")
    with op.batch_alter_table("level_runs") as batch_op:
        batch_op.drop_constraint("uq_assessment_set_number", type_="unique")
        batch_op.drop_constraint("ck_level_run_set_number", type_="check")
        batch_op.drop_constraint(
            "fk_level_runs_assessment_id_unit_assessments", type_="foreignkey"
        )
        batch_op.drop_column("set_number")
        batch_op.drop_column("assessment_id")
    op.drop_index("ix_unit_assessments_user_unit_status", table_name="unit_assessments")
    op.drop_index("ix_unit_assessments_unit_id", table_name="unit_assessments")
    op.drop_index("ix_unit_assessments_user_id", table_name="unit_assessments")
    op.drop_table("unit_assessments")
