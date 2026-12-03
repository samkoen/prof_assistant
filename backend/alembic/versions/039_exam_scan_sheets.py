"""Feuilles de réponses scannées et leurs images (phase 3 du PDF d'examen).

Revision ID: 039
Revises: 038
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.migration_utils import has_table

revision: str = "039"
down_revision: Union[str, None] = "038"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_INDEXED = ("exam_id", "version_id", "student_id", "exam_session_id", "attempt_id")


def upgrade() -> None:
    if not has_table("exam_scan_sheets"):
        op.create_table(
            "exam_scan_sheets",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("exam_id", sa.Integer(), sa.ForeignKey("exams.id"), nullable=False),
            sa.Column("version_id", sa.Integer(), sa.ForeignKey("exam_paper_versions.id"), nullable=False),
            sa.Column("sheet_no", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("uploaded_by_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column(
                "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
            ),
            sa.Column("student_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("exam_session_id", sa.Integer(), sa.ForeignKey("exam_sessions.id"), nullable=True),
            sa.Column("detected", JSONB(), nullable=False, server_default="{}"),
            sa.Column("answers", JSONB(), nullable=False, server_default="{}"),
            sa.Column("flags", JSONB(), nullable=False, server_default="{}"),
            sa.Column("fill", JSONB(), nullable=False, server_default="{}"),
            sa.Column("attempt_id", sa.Integer(), sa.ForeignKey("student_exam_attempts.id"), nullable=True),
            sa.Column("validated_at", sa.DateTime(timezone=True), nullable=True),
        )
        for column in _INDEXED:
            op.create_index(f"ix_exam_scan_sheets_{column}", "exam_scan_sheets", [column])
    if not has_table("exam_scan_images"):
        op.create_table(
            "exam_scan_images",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sheet_id", sa.Integer(), sa.ForeignKey("exam_scan_sheets.id"), nullable=False),
            sa.Column("content_type", sa.String(length=40), nullable=False, server_default="image/jpeg"),
            sa.Column("content", sa.LargeBinary(), nullable=False),
        )
        op.create_index("ix_exam_scan_images_sheet_id", "exam_scan_images", ["sheet_id"], unique=True)


def downgrade() -> None:
    if has_table("exam_scan_images"):
        op.drop_index("ix_exam_scan_images_sheet_id", table_name="exam_scan_images")
        op.drop_table("exam_scan_images")
    if has_table("exam_scan_sheets"):
        for column in _INDEXED:
            op.drop_index(f"ix_exam_scan_sheets_{column}", table_name="exam_scan_sheets")
        op.drop_table("exam_scan_sheets")
