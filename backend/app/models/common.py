"""Shared declarative mixin: TenantOwned adds a mandatory company_id column to tenant-scoped models."""

from sqlalchemy import (
    Column,
    ForeignKey,
    Integer,
)


class TenantOwned:
    company_id = Column(
        Integer, ForeignKey("companies.id", ondelete="RESTRICT"), nullable=False, index=True
    )
