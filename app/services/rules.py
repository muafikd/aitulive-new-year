from datetime import datetime

from sqlalchemy import func, select

from app.config import CLOSE_AT, SEND_START, TZ
from app.db.models import Message
from app.db.session import async_session

ACTIVE = ("pending", "approved")
EDITABLE = ("pending", "approved", "rejected")


def intake_open() -> bool:
    """Приём новых сообщений и изменений."""
    return datetime.now(TZ) < CLOSE_AT


def deletion_open() -> bool:
    """Удалять можно до начала рассылки."""
    return datetime.now(TZ) < SEND_START


async def count_active(user_id: int) -> int:
    async with async_session() as session:
        return await session.scalar(
            select(func.count()).select_from(Message).where(
                Message.sender_id == user_id, Message.status.in_(ACTIVE)
            )
        ) or 0