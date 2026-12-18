"""Store dynamic quiz slots, retry focus, and student difficulty choice.

Revision ID: d3e8610c2a17
Revises: c7e82a4b190d
Create Date: 2026-10-15
"""
from alembic import op
import sqlalchemy as sa


revision = "d3e8610c2a17"
down_revision = "c7e82a4b190d"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("unit_assessments") as batch_op:
        batch_op.add_column(sa.Column("practice_bank_ids", sa.JSON(), nullable=True))
    with op.batch_alter_table("level_runs") as batch_op:
        batch_op.add_column(sa.Column("slot_plan", sa.JSON(), nullable=True))
        batch_op.add_column(
            sa.Column("easy_moderate_mode", sa.Boolean(), server_default=sa.false(), nullable=False)
        )
        batch_op.add_column(
            sa.Column(
                "adaptive_prompt_answer",
                sa.Enum("accepted", "declined", name="adaptive_prompt_answer"),
                nullable=True,
            )
        )


def downgrade():
    with op.batch_alter_table("level_runs") as batch_op:
        batch_op.drop_column("adaptive_prompt_answer")
        batch_op.drop_column("easy_moderate_mode")
        batch_op.drop_column("slot_plan")
    with op.batch_alter_table("unit_assessments") as batch_op:
        batch_op.drop_column("practice_bank_ids")
