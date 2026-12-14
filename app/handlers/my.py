import secrets

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select

from app.config import ADMIN_CHAT_ID
from app.db.models import Message as MessageModel
from app.db.session import async_session
from app.keyboards import moderation_kb
from app.services.content import check_content
from app.services.rules import ACTIVE, EDITABLE, deletion_open, intake_open
from app.states import Edit

router = Router()

EMOJI = {"pending": "⏳", "approved": "✅", "rejected": "❌",
         "sent": "📨", "returned": "↩️", "failed": "⚠️"}


# ---------- helpers ----------
def status_label(rec: MessageModel) -> str:
    if rec.status == "pending":
        return "⏳ under review"
    if rec.status == "rejected":
        return "❌ rejected (you can edit it and send it again)"
    if rec.status == "sent":
        return "📨 delivered"
    if rec.status == "returned":
        return "↩️ returned to you (the recipient didn't join)"
    if rec.status == "failed":
        return "⚠️ could not be delivered"
    if rec.recipient_type == "other":
        return ("✅ accepted, the recipient has joined" if rec.recipient_id
                else "✅ accepted, waiting for the recipient to open the link")
    return "✅ accepted, will arrive on December 31"


def card_text(rec: MessageModel, username: str) -> str:
    who = "Myself" if rec.recipient_type == "self" else "Someone else"
    kind = "text" if rec.content_type == "text" else f"video circle ({rec.duration} sec)"
    lines = [f"To: {who}", f"Type: {kind}", f"Status: {status_label(rec)}"]
    if rec.content_type == "text" and rec.text:
        preview = rec.text if len(rec.text) <= 300 else rec.text[:300] + "…"
        lines.append(f"\n«{preview}»")
    if rec.token and rec.status in ACTIVE:
        lines.append(f"\nLink for the recipient:\nhttps://t.me/{username}?start=msg_{rec.token}")
    if rec.status in EDITABLE and not intake_open():
        lines.append("\nEditing is closed, you can only delete this message.")
    return "\n".join(lines)


def card_kb(rec: MessageModel):
    kb = InlineKeyboardBuilder()
    if rec.status in EDITABLE and intake_open():
        kb.button(text="✏️ Edit", callback_data=f"my:edit:{rec.id}")
        if rec.status in ACTIVE:
            if rec.recipient_type == "self":
                kb.button(text="➡️ Send to someone else", callback_data=f"my:toother:{rec.id}")
            else:
                kb.button(text="🔗 New link (different recipient)", callback_data=f"my:newlink:{rec.id}")
                kb.button(text="⬅️ Send to myself", callback_data=f"my:toself:{rec.id}")
    if rec.status in EDITABLE and deletion_open():
        kb.button(text="🗑 Delete", callback_data=f"my:del:{rec.id}")
    kb.button(text="↩️ Back to list", callback_data="my:list")
    kb.adjust(1)
    return kb.as_markup()


async def get_own(session, msg_id: int, user_id: int) -> MessageModel | None:
    rec = await session.get(MessageModel, msg_id)
    if rec is None or rec.sender_id != user_id:
        return None
    return rec


async def build_list(user_id: int):
    async with async_session() as session:
        rows = (await session.scalars(
            select(MessageModel)
            .where(MessageModel.sender_id == user_id)
            .order_by(MessageModel.id)
        )).all()
    if not rows:
        return "You don't have any messages yet. Create one: /start", None
    kb = InlineKeyboardBuilder()
    for i, r in enumerate(rows, 1):
        who = "to myself" if r.recipient_type == "self" else "to someone else"
        kind = "text" if r.content_type == "text" else "video circle"
        kb.button(text=f"{i}. {EMOJI.get(r.status, '')} {who} · {kind}",
                  callback_data=f"my:open:{r.id}")
    kb.adjust(1)
    return "Your messages:", kb.as_markup()


async def safe_edit(call: CallbackQuery, text: str, kb=None):
    try:
        await call.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    except TelegramBadRequest:
        pass  # text did not change


async def show_card(call: CallbackQuery, msg_id: int):
    async with async_session() as session:
        rec = await get_own(session, msg_id, call.from_user.id)
    if rec is None:
        await call.answer("Message not found", show_alert=True)
        return
    me = await call.bot.me()
    await safe_edit(call, card_text(rec, me.username), card_kb(rec))
    await call.answer()


async def send_admin_card(bot, rec: MessageModel):
    pre = rec.recipient_type == "other"
    await bot.send_video_note(
        ADMIN_CHAT_ID, rec.file_id,
        reply_markup=moderation_kb(rec.id, pre, rec.revision),
    )


async def notify_old_recipient(bot, recipient_id: int | None, sender_id: int):
    if recipient_id and recipient_id != sender_id:
        try:
            await bot.send_message(
                recipient_id,
                "The sender has withdrawn the message meant for you. "
                "It won't arrive on December 31."
            )
        except Exception:
            pass


async def guard(call: CallbackQuery, session, msg_id: int, rtype: str):
    """Shared checks for changing the recipient."""
    if not intake_open():
        await call.answer("Changes are closed", show_alert=True)
        return None
    rec = await get_own(session, msg_id, call.from_user.id)
    if rec is None or rec.status not in ACTIVE:
        await call.answer("This message can't be changed right now", show_alert=True)
        return None
    if rec.recipient_type != rtype:
        await call.answer("This message has already been changed", show_alert=True)
        return None
    return rec


# ---------- list and card ----------
@router.message(Command("my"))
async def my_cmd(message: Message, state: FSMContext):
    await state.clear()
    text, kb = await build_list(message.from_user.id)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "my:list")
async def my_list(call: CallbackQuery, state: FSMContext):
    await state.clear()
    text, kb = await build_list(call.from_user.id)
    await safe_edit(call, text, kb)
    await call.answer()


@router.callback_query(F.data.startswith("my:open:"))
async def my_open(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await show_card(call, int(call.data.split(":")[2]))


# ---------- editing content ----------
@router.callback_query(F.data.startswith("my:edit:"))
async def my_edit(call: CallbackQuery, state: FSMContext):
    msg_id = int(call.data.split(":")[2])
    if not intake_open():
        await call.answer("Changes are closed", show_alert=True)
        return
    async with async_session() as session:
        rec = await get_own(session, msg_id, call.from_user.id)
    if rec is None or rec.status not in EDITABLE:
        await call.answer("This message can't be edited", show_alert=True)
        return
    await state.set_state(Edit.content)
    await state.update_data(edit_id=msg_id)
    prompt = ("Send the new text:" if rec.content_type == "text"
              else "Record and send the new video circle:")
    kb = InlineKeyboardBuilder()
    kb.button(text="Cancel", callback_data=f"my:open:{msg_id}")
    await safe_edit(call, prompt, kb.as_markup())
    await call.answer()


@router.message(Edit.content)
async def my_edit_content(message: Message, state: FSMContext):
    data = await state.get_data()
    msg_id = data.get("edit_id")

    if not intake_open():
        await state.clear()
        await message.answer("Changes are closed.")
        return

    async with async_session() as session:
        rec = await get_own(session, msg_id, message.from_user.id)
        if rec is None or rec.status not in EDITABLE:
            await state.clear()
            await message.answer("This message can no longer be edited.")
            return
        err, fields = check_content(message, rec.content_type)
        if err:
            await message.answer(err)
            return
        for key, value in fields.items():
            setattr(rec, key, value)
        rec.revision += 1
        is_video = rec.content_type == "video_note"
        needs_check = rec.recipient_type == "other" and is_video
        rec.status = "pending" if needs_check else "approved"
        await session.commit()

    await state.clear()
    if is_video:
        await send_admin_card(message.bot, rec)

    me = await message.bot.me()
    text = "Done, updated ✅"
    if needs_check:
        text += "\nYour video circle is under review again."
    await message.answer(text)
    await message.answer(card_text(rec, me.username), reply_markup=card_kb(rec),
                         disable_web_page_preview=True)


# ---------- deleting ----------
@router.callback_query(F.data.startswith("my:del:"))
async def my_delete_ask(call: CallbackQuery):
    msg_id = int(call.data.split(":")[2])
    if not deletion_open():
        await call.answer("Sending has already started, deletion is no longer possible", show_alert=True)
        return
    kb = InlineKeyboardBuilder()
    kb.button(text="Yes, delete", callback_data=f"my:delok:{msg_id}")
    kb.button(text="Cancel", callback_data=f"my:open:{msg_id}")
    kb.adjust(1)
    await safe_edit(call, "Delete this message? This can't be undone.", kb.as_markup())
    await call.answer()


@router.callback_query(F.data.startswith("my:delok:"))
async def my_delete(call: CallbackQuery):
    msg_id = int(call.data.split(":")[2])
    if not deletion_open():
        await call.answer("Sending has already started, deletion is no longer possible", show_alert=True)
        return
    async with async_session() as session:
        rec = await get_own(session, msg_id, call.from_user.id)
        if rec is None or rec.status not in EDITABLE:
            await call.answer("This message can't be deleted", show_alert=True)
            return
        old_recipient = rec.recipient_id
        await session.delete(rec)
        await session.commit()

    await notify_old_recipient(call.bot, old_recipient, call.from_user.id)
    kb = InlineKeyboardBuilder()
    kb.button(text="↩️ Back to list", callback_data="my:list")
    await safe_edit(call, "Message deleted 🗑", kb.as_markup())
    await call.answer()


# ---------- changing the recipient ----------
@router.callback_query(F.data.startswith("my:toother:"))
async def my_to_other(call: CallbackQuery):
    msg_id = int(call.data.split(":")[2])
    async with async_session() as session:
        rec = await guard(call, session, msg_id, "self")
        if rec is None:
            return
        rec.recipient_type = "other"
        rec.recipient_id = None
        rec.token = secrets.token_urlsafe(9)
        rec.revision += 1
        is_video = rec.content_type == "video_note"
        if is_video:
            rec.status = "pending"  # a video circle for someone else is reviewed
        await session.commit()

    if is_video:
        await send_admin_card(call.bot, rec)
    await show_card(call, msg_id)


@router.callback_query(F.data.startswith("my:newlink:"))
async def my_new_link(call: CallbackQuery):
    msg_id = int(call.data.split(":")[2])
    async with async_session() as session:
        rec = await guard(call, session, msg_id, "other")
        if rec is None:
            return
        old_recipient = rec.recipient_id
        rec.token = secrets.token_urlsafe(9)
        rec.recipient_id = None
        await session.commit()

    await notify_old_recipient(call.bot, old_recipient, call.from_user.id)
    await show_card(call, msg_id)


@router.callback_query(F.data.startswith("my:toself:"))
async def my_to_self(call: CallbackQuery):
    msg_id = int(call.data.split(":")[2])
    async with async_session() as session:
        rec = await guard(call, session, msg_id, "other")
        if rec is None:
            return
        old_recipient = rec.recipient_id
        rec.recipient_type = "self"
        rec.recipient_id = rec.sender_id
        rec.token = None
        rec.revision += 1
        rec.status = "approved"  # no review needed for yourself
        is_video = rec.content_type == "video_note"
        await session.commit()

    if is_video:
        await send_admin_card(call.bot, rec)  # copy with a "Delete" button
    await notify_old_recipient(call.bot, old_recipient, call.from_user.id)
    await show_card(call, msg_id)