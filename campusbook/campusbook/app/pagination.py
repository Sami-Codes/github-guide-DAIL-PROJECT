from dataclasses import dataclass
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session


@dataclass(frozen=True)
class Pagination:
    page: int = 1
    page_size: int = 20


def paginate(db: Session, statement: Select, pagination: Pagination) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    offset = (pagination.page - 1) * pagination.page_size
    items = db.scalars(statement.offset(offset).limit(pagination.page_size)).all()
    return {
        "items": items,
        "total": total,
        "page": pagination.page,
        "page_size": pagination.page_size,
    }
