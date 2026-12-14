import re
import time
from collections import defaultdict, deque

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select

from app.config import ADMIN_CHAT_ID, CLOSE_AT, MAX_PER_USER, MAX_VIDEO_SEC
from app.db.models import Message as MessageModel
from app.db.session import async_session
from app.states import Support


router = Router()

CLOSE_TEXT = CLOSE_AT.strftime("%B %d at %H:%M")

FAQ = [
    ("how", "How does the bot work?",
     "Choose who the message is for (yourself or someone else), choose text or a video circle, "
     "read the rules and send it. On December 31 at 23:59 (Astana time) the bot delivers it.\n\n"
     "If it's for someone else, send them the link the bot gives you. "
     "They must open it and press Start."),
    ("when", "When will my message arrive?",
     "Delivery starts a little before 23:59 on December 31 (Astana time) and may take a few "
     "minutes if there are many messages. Please don't block the bot, otherwise it can't reach you."),
    ("recipient", "The recipient didn't get my message",
     "Telegram bots can't message people who haven't started them, so the recipient must open "
     "your link and press Start. In /my you can see whether they have joined.\n\n"
     "If they haven't by December 31, the message is returned to you. "
     "You can also get a new link in /my."),
    ("review", "My video circle is on review or was rejected",
     "Video circles for other people are reviewed by a moderator before sending, so it can take "
     "some time. Check the status in /my.\n\n"
     f"If a circle is rejected, edit it in /my and send a new one. "
     f"Circles must be up to {MAX_VIDEO_SEC} seconds, with no profanity."),
    ("profanity", "My text was refused",
     "Text is checked automatically for inappropriate words. Try rewording your message.\n\n"
     "If you think it's a mistake, tap \"Contact the team\" and tell us what you wrote."),
    ("edit", "Can I edit or delete my message?",
     f"Yes. Open /my to see your messages. You can edit them or change the recipient until "
     f"{CLOSE_TEXT} (Astana time), and delete them until delivery starts."),
    ("limit", "How many messages can I send?",
     f"You can have up to {MAX_PER_USER} active messages. Deleting one, or having one rejected, "
     "frees a slot. Manage them in /my."),
    ("noresponse", "The bot doesn't respond or buttons don't work",
     "Send /start and begin again. If the bot was restarted while you were in the middle of a "
     "dialog, the old buttons stop working, so just start over."),
    ("privacy", "Who can see my message?",
     "Your message is stored only to deliver it on December 31. "
     "Organizers may look at messages to check that the rules are followed."),
]
FAQ_BY_KEY = {key: (q, a) for key, q, a in FAQ}

# --- simple flood protection: 5 requests per 10 minutes per user ---
_recent: dict[int, deque] = defaultdict(deque)
LIMIT, WINDOW = 5, 600


def allowed(user_id: int) -> bool:
    now = time.monotonic()
    q = _recent[user_id]
    while q and now - q[0] > WINDOW:
        q.popleft()
    if len(q) >= LIMIT:
        return False
    q.append(now)
    return True


def menu_kb():
    kb = InlineKeyboardBuilder()
    for key, question, _ in FAQ:
        kb.button(text=question, callback_data=f"help:{key}")
    kb.button(text="💬 Contact the team", callback_data="help:contact")
    kb.adjust(1)
    return kb.as_markup()


async def safe_edit(call: CallbackQuery, text: str, kb=None):
    try:
        await call.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest:
        pass


# ---------- user side ----------
@router.message(Command("help"), F.chat.type == "private")
async def help_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(
        "How can we help? Pick a question, or contact the team:",
        reply_markup=menu_kb(),
    )


@router.message(Command("cancel"), F.chat.type == "private")
async def cancel_cmd(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("Cancelled. Send /start to create a message or /help for questions.")


@router.callback_query(F.data == "help:menu")
async def help_menu(call: CallbackQuery, state: FSMContext):
    await state.clear()
    await safe_edit(call, "How can we help? Pick a question, or contact the team:", menu_kb())
    await call.answer()


@router.callback_query(F.data == "help:contact")
async def help_contact(call: CallbackQuery, state: FSMContext):
    await state.set_state(Support.message)
    kb = InlineKeyboardBuilder()
    kb.button(text="Cancel", callback_data="help:menu")
    await safe_edit(
        call,
        "Describe your problem in one message. You can send text or a screenshot.",
        kb.as_markup(),
    )
    await call.answer()


@router.callback_query(F.data.startswith("help:"))
async def help_answer(call: CallbackQuery):
    item = FAQ_BY_KEY.get(call.data.split(":")[1])
    if item is None:
        await call.answer()
        return
    question, answer = item
    kb = InlineKeyboardBuilder()
    kb.button(text="↩️ Back", callback_data="help:menu")
    kb.button(text="💬 Contact the team", callback_data="help:contact")
    kb.adjust(1)
    await safe_edit(call, f"{question}\n\n{answer}", kb.as_markup())
    await call.answer()


@router.message(Support.message, F.chat.type == "private")
async def support_message(message: Message, state: FSMContext):
    if not (message.text or message.photo):
        await message.answer("Please send text or a screenshot.")
        return
    user = message.from_user
    if not allowed(user.id):
        await message.answer("You've sent several requests recently. Please wait a few minutes and try again.")
        return

    async with async_session() as session:
        rows = (await session.scalars(
            select(MessageModel)
            .where(MessageModel.sender_id == user.id)
            .order_by(MessageModel.id)
        )).all()
    summary = ", ".join(f"#{r.id} {r.recipient_type}/{r.content_type}/{r.status}" for r in rows) or "нет"
    username = f"@{user.username}" if user.username else "без username"
    header = (
        f"🆘 Обращение от {user.full_name} ({username})\n"
        f"ID: {user.id}\n"
        f"Сообщения: {summary}\n"
        "Чтобы ответить, нажми Reply на это сообщение.\n\n"
    )

    if message.text:
        await message.bot.send_message(ADMIN_CHAT_ID, header + message.text[:3000])
    else:
        await message.copy_to(
            ADMIN_CHAT_ID, caption=header + (message.caption or "")[:500]
        )

    await state.clear()
    await message.answer(
        "Thank you! Your message has been sent to the AITU Live team. "
        "We'll reply right here in this chat."
    )


# ---------- moderator side: reply in the admin group goes to the user ----------
def find_user_id(message: Message) -> int | None:
    reply = message.reply_to_message
    if reply is None or reply.from_user is None or reply.from_user.id != message.bot.id:
        return None
    match = re.search(r"ID: (\d+)", reply.text or reply.caption or "")
    return int(match.group(1)) if match else None


@router.message(F.chat.id == ADMIN_CHAT_ID, F.reply_to_message)
async def support_reply(message: Message):
    user_id = find_user_id(message)
    if user_id is None:
        raise  # not a support thread, let other handlers work

    header = "💬 Reply from the AITU Live team:"
    try:
        if message.text:
            await message.bot.send_message(
                user_id, f"{header}\n\n{message.text}\n\nNeed more help? Send /help"
            )
        else:
            await message.bot.send_message(user_id, header)
            await message.copy_to(user_id)
    except Exception:
        await message.reply("⚠️ Не удалось доставить ответ (пользователь мог заблокировать бота).")
        return
    await message.reply("✅ Ответ отправлен пользователю")