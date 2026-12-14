import asyncio
import logging
from collections import Counter
from datetime import datetime

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from sqlalchemy import select

from app.config import ADMIN_CHAT_ID, SEND_START, TZ
from app.db.models import Message
from app.db.session import async_session

log = logging.getLogger(__name__)

PAUSE = 0.08  # на сообщение 2 отправки, итого ~6 сообщений/сек, лимит Telegram 30/сек


async def _safe(func, *args, **kwargs):
    """Вызов с ожиданием, если Telegram просит притормозить."""
    while True:
        try:
            return await func(*args, **kwargs)
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after + 1)


def _greeting(rec: Message, fallback: bool) -> str:
    if fallback:
        return ("The recipient didn't activate the bot, so your message is coming back to you 🎄 "
                "Happy New Year from the AITU Live team!")
    if rec.recipient_type == "self":
        return ("🎄 Happy New Year from the AITU Live team! "
                "In December 2026 you left this message for yourself:")
    return ("🎁 Happy New Year from the AITU Live team! "
            f"You have a message from the past, sent by {rec.sender_name or 'a friend'}:")


async def _deliver(bot: Bot, chat_id: int, greeting: str, rec: Message):
    await _safe(bot.send_message, chat_id, greeting)
    await asyncio.sleep(PAUSE)
    if rec.content_type == "text":
        await _safe(bot.send_message, chat_id, rec.text)
    else:
        await _safe(bot.send_video_note, chat_id, rec.file_id)
    await asyncio.sleep(PAUSE)


async def _process(bot: Bot, rec: Message) -> str:
    if rec.recipient_type == "other":
        if rec.recipient_id is not None:
            try:
                await _deliver(bot, rec.recipient_id, _greeting(rec, False), rec)
                return "sent"
            except TelegramForbiddenError:
                pass  # получатель заблокировал бота, вернём отправителю
        await _deliver(bot, rec.sender_id, _greeting(rec, True), rec)
        return "returned"

    await _deliver(bot, rec.recipient_id, _greeting(rec, False), rec)
    return "sent"


async def send_all(bot: Bot) -> tuple[Counter, int]:
    async with async_session() as session:
        ids = (await session.scalars(
            select(Message.id).where(Message.status == "approved").order_by(Message.id)
        )).all()

    stats: Counter = Counter()
    errors = 0
    for mid in ids:
        async with async_session() as session:
            rec = await session.get(Message, mid)
            if rec is None or rec.status != "approved":
                continue
            try:
                result = await _process(bot, rec)
            except (TelegramForbiddenError, TelegramBadRequest):
                result = "failed"  # адресат недоступен, повтор не поможет
            except Exception:
                log.exception("Не удалось отправить сообщение #%s", mid)
                errors += 1  # сетевая ошибка, попробуем в следующем проходе
                continue
            rec.status = result
            rec.sent_at = datetime.now(TZ)
            await session.commit()
            stats[result] += 1
    return stats, errors


async def scheduler(bot: Bot):
    log.info("Рассылка начнётся в %s", SEND_START)
    while True:
        try:
            now = datetime.now(TZ)
            if now < SEND_START:
                await asyncio.sleep(min((SEND_START - now).total_seconds(), 30))
                continue

            stats, errors = await send_all(bot)
            if stats:
                text = (
                    "📬 Рассылка:\n"
                    f"отправлено: {stats['sent']}\n"
                    f"возвращено отправителям: {stats['returned']}\n"
                    f"не доставлено: {stats['failed']}"
                )
                try:
                    await bot.send_message(ADMIN_CHAT_ID, text)
                except Exception:
                    log.exception("Не удалось отправить сводку в админ-чат")
            await asyncio.sleep(60 if errors else 10)
        except Exception:
            log.exception("Ошибка планировщика, повтор через 30 сек")
            await asyncio.sleep(30)