"""Tirages de versions papier d'un examen (ordre des questions et des options, corrigé figé).

Revision ID: 038
Revises: 037
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.migration_utils import has_table

revision: str = "038"
down_revision: Union[str, None] = "037"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not has_table("exam_paper_sets"):
        op.create_table(
            "exam_paper_sets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("exam_id", sa.Integer(), sa.ForeignKey("exams.id"), nullable=False),
            sa.Column("created_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
            ),
            sa.Column("version_count", sa.Integer(), nullable=False),
            sa.Column("seed", sa.BigInteger(), nullable=False),
            sa.Column("shuffle_questions", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("shuffle_options", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("answer_sheet", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("color", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("rtl", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("header_snapshot", JSONB(), nullable=False, server_default="{}"),
            sa.Column("sheet_layout_version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("content_hash", sa.String(length=64), nullable=False),
        )
        op.create_index("ix_exam_paper_sets_exam_id", "exam_paper_sets", ["exam_id"])
        op.create_index("ix_exam_paper_sets_created_by_id", "exam_paper_sets", ["created_by_id"])
    if not has_table("exam_paper_versions"):
        op.create_table(
            "exam_paper_versions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("set_id", sa.Integer(), sa.ForeignKey("exam_paper_sets.id"), nullable=False),
            sa.Column("label", sa.String(length=2), nullable=False),
            sa.Column("public_code", sa.String(length=16), nullable=False),
            sa.Column("question_order", JSONB(), nullable=False, server_default="[]"),
            sa.Column("option_orders", JSONB(), nullable=False, server_default="{}"),
            sa.Column("answer_key", JSONB(), nullable=False, server_default="{}"),
        )
        op.create_index("ix_exam_paper_versions_set_id", "exam_paper_versions", ["set_id"])
        op.create_index(
            "ix_exam_paper_versions_public_code", "exam_paper_versions", ["public_code"], unique=True
        )


def downgrade() -> None:
    if has_table("exam_paper_versions"):
        op.drop_index("ix_exam_paper_versions_public_code", table_name="exam_paper_versions")
        op.drop_index("ix_exam_paper_versions_set_id", table_name="exam_paper_versions")
        op.drop_table("exam_paper_versions")
    if has_table("exam_paper_sets"):
        op.drop_index("ix_exam_paper_sets_created_by_id", table_name="exam_paper_sets")
        op.drop_index("ix_exam_paper_sets_exam_id", table_name="exam_paper_sets")
        op.drop_table("exam_paper_sets")
