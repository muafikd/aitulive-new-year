from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from app.config import ADMIN_CHAT_ID
from app.db.models import Message as MessageModel
from app.db.session import async_session

router = Router()


@router.message(Command("id"))
async def get_chat_id(message: Message):
    await message.answer(f"ID этого чата: {message.chat.id}")


@router.callback_query(F.data.startswith("mod:"))
async def moderate(call: CallbackQuery):
    if call.message.chat.id != ADMIN_CHAT_ID:
        await call.answer("Нет доступа", show_alert=True)
        return

    parts = call.data.split(":")
    action, msg_id = parts[1], parts[2]
    rev = int(parts[3]) if len(parts) > 3 else None

    async with async_session() as session:
        record = await session.get(MessageModel, int(msg_id))
        if record is None or record.status not in ("pending", "approved"):
            await call.message.edit_reply_markup(reply_markup=None)
            await call.answer("Уже обработано")
            return
        if rev is not None and record.revision != rev:
            await call.message.edit_reply_markup(reply_markup=None)
            await call.answer("Сообщение изменено, смотри новую карточку", show_alert=True)
            return
        was_pending = record.status == "pending"
        approved = action == "ok"
        record.status = "approved" if approved else "rejected"
        await session.commit()
        sender_id = record.sender_id

    await call.message.edit_reply_markup(reply_markup=None)

    if approved:
        label, user_text = "✅ Одобрен", (
            "Your video circle passed review ✅ "
            "The recipient will see it on December 31 at 23:59 🎄"
        )
    elif was_pending:
        label, user_text = "❌ Отклонён", (
            "Your video circle didn't pass review ❌ "
            "You can edit it and send it again: /my"
        )
    else:
        label, user_text = "🗑 Удалён", (
            "Your video circle was removed by the organizers ❌ "
            "You can record a new one: /my"
        )

    await call.message.reply(f"{label} (#{msg_id}), модератор: {call.from_user.first_name}")
    await call.answer()

    try:
        await call.bot.send_message(sender_id, user_text)
    except Exception:
        pass  # человек мог заблокировать бота