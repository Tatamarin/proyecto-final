"""Vincular las ejecuciones con su necesidad de origen.

Revision ID: 0004_execution_need
Revises: 0003_test_case_data
"""
from alembic import op
import sqlalchemy as sa

revision = "0004_execution_need"
down_revision = "0003_test_case_data"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("ai_executions") as batch:
        batch.add_column(sa.Column("need_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "fk_ai_executions_need_id", "needs", ["need_id"], ["id"], ondelete="SET NULL"
        )
        batch.create_index("ix_ai_executions_need_id", ["need_id"])

    op.execute("""
        UPDATE ai_executions
        SET need_id = COALESCE(
            (SELECT MIN(r.need_id) FROM requirements AS r
             WHERE r.ai_execution_id = ai_executions.id),
            (SELECT MIN(r.need_id) FROM test_cases AS t
             JOIN requirements AS r ON r.id = t.requirement_id
             WHERE t.ai_execution_id = ai_executions.id)
        )
    """)


def downgrade():
    with op.batch_alter_table("ai_executions") as batch:
        batch.drop_index("ix_ai_executions_need_id")
        batch.drop_constraint("fk_ai_executions_need_id", type_="foreignkey")
        batch.drop_column("need_id")
