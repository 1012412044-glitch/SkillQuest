"""Add answered state to served-question history.

Revision ID: e41c7f2a9b30
Revises: d3e8610c2a17
Create Date: 2026-10-20
"""
from alembic import op
import sqlalchemy as sa


revision = "e41c7f2a9b30"
down_revision = "d3e8610c2a17"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("user_question_history") as batch_op:
        batch_op.add_column(sa.Column("answered_at", sa.DateTime(), nullable=True))
    op.execute(sa.text(
        "UPDATE user_question_history SET answered_at = "
        "(SELECT attempts.submitted_at FROM attempts "
        "WHERE attempts.user_id = user_question_history.user_id "
        "AND attempts.question_id = user_question_history.question_id "
        "AND attempts.outcome IN ('correct', 'wrong', 'timeout') "
        "ORDER BY attempts.submitted_at DESC LIMIT 1) "
        "WHERE EXISTS (SELECT 1 FROM attempts WHERE attempts.user_id = user_question_history.user_id "
        "AND attempts.question_id = user_question_history.question_id "
        "AND attempts.outcome IN ('correct', 'wrong', 'timeout'))"
    ))


def downgrade():
    with op.batch_alter_table("user_question_history") as batch_op:
        batch_op.drop_column("answered_at")
