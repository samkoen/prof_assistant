"""Entête des PDF d'examen : modèle par enseignant, champs modifiés par examen.

Revision ID: 037
Revises: 036
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

from app.migration_utils import has_column, has_table

revision: str = "037"
down_revision: Union[str, None] = "036"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    if not has_table("pdf_header_templates"):
        op.create_table(
            "pdf_header_templates",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("teacher_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("institution_name", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("logo_url", sa.String(length=500), nullable=True),
            sa.Column("teacher_name", sa.String(length=255), nullable=False, server_default=""),
            sa.Column("instructions", sa.Text(), nullable=False, server_default=""),
            sa.Column("allowed_material", sa.Text(), nullable=False, server_default=""),
            sa.Column("student_fields", JSONB(), nullable=False, server_default="{}"),
            sa.Column(
                "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
            ),
        )
        op.create_index(
            "ix_pdf_header_templates_teacher_id", "pdf_header_templates", ["teacher_id"], unique=True
        )
    if not has_column("exams", "pdf_header_overrides"):
        op.add_column("exams", sa.Column("pdf_header_overrides", JSONB(), nullable=True))


def downgrade() -> None:
    if has_column("exams", "pdf_header_overrides"):
        op.drop_column("exams", "pdf_header_overrides")
    if has_table("pdf_header_templates"):
        op.drop_index("ix_pdf_header_templates_teacher_id", table_name="pdf_header_templates")
        op.drop_table("pdf_header_templates")
