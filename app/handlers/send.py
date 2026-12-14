import secrets

from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select

from app.config import ADMIN_CHAT_ID, MAX_PER_USER, MAX_VIDEO_SEC
from app.db.models import Message as MessageModel
from app.db.session import async_session
from app.keyboards import moderation_kb, recipient_kb, rules_kb, type_kb
from app.services.content import check_content
from app.services.rules import count_active, intake_open
from app.states import Form

router = Router()

GREETING = "Hello! The AITU Live team congratulates you on the upcoming New Year! 🎄"

INTRO = (
    f"{GREETING}\n\n"
    "This bot lets you send a message to the future: write a text or record a video circle, "
    "and on December 31 at 23:59 (Astana time) we will deliver it — "
    "to yourself or to someone you choose.\n\n"
    "Questions or problems? Send /help\n\n"
    "Who do you want to send your message to?"
)

SIGNATURE = "With love,\nthe AITU Live team ❤️"


def build_rules(ctype: str, rtype: str) -> str:
    lines = ["Please read the rules:"]
    if ctype == "video_note":
        lines.append(f"• the video circle must be no longer than {MAX_VIDEO_SEC} seconds")
    lines.append("• no profanity or insults")
    lines.append("• the organizers may review messages")
    if rtype == "other":
        if ctype == "video_note":
            lines.append("• a video circle for another person is reviewed by a moderator before sending")
        lines.append("• the recipient must open your link and press Start, "
                     "otherwise the message will be returned to you")
    lines.append("\nYour message will be delivered on December 31 at 23:59 (Astana time).")
    return "\n".join(lines)


# --- /start with a sender's link (must be registered above the plain /start) ---
@router.message(CommandStart(deep_link=True))
async def start_with_link(message: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    arg = command.args or ""
    if not arg.startswith("msg_"):
        await start(message, state)
        return

    token = arg[4:]
    async with async_session() as session:
        record = await session.scalar(
            select(MessageModel).where(MessageModel.token == token)
        )
        if record is None or record.status not in ("pending", "approved"):
            await message.answer("This message is unavailable 😔")
            return
        if record.sender_id == message.from_user.id:
            await message.answer(
                "This is your own link 🙂 Send it to the person the message is meant for."
            )
            return
        if record.recipient_id is not None and record.recipient_id != message.from_user.id:
            await message.answer("This message is already linked to another recipient.")
            return
        record.recipient_id = message.from_user.id
        await session.commit()
        sender_id = record.sender_id

    await message.answer(
        f"{GREETING}\n\n"
        "Someone left a message from the past for you 🎁\n"
        "It will arrive in this chat on December 31 at 23:59 (Astana time). "
        "Please don't block the bot or delete this chat!\n\n"
        "Want to send a message to the future too? Tap /start"
    )
    try:
        await message.bot.send_message(sender_id, "The recipient has activated your message ✅")
    except Exception:
        pass


@router.message(CommandStart())
async def start(message: Message, state: FSMContext):
    await state.clear()
    if not intake_open():
        await message.answer("Submissions are closed 🎄 You can still check your messages: /my")
        return
    if await count_active(message.from_user.id) >= MAX_PER_USER:
        await message.answer(
            f"You've reached the maximum number of messages ({MAX_PER_USER}). "
            "You can manage them here: /my"
        )
        return
    await message.answer(INTRO, reply_markup=recipient_kb())
    await state.set_state(Form.recipient)


@router.callback_query(Form.recipient, F.data.startswith("rcpt:"))
async def choose_recipient(call: CallbackQuery, state: FSMContext):
    value = call.data.split(":")[1]
    await state.update_data(recipient_type=value)
    await call.message.edit_text("What would you like to send?", reply_markup=type_kb())
    await state.set_state(Form.content_type)
    await call.answer()


@router.callback_query(Form.content_type, F.data.startswith("type:"))
async def choose_type(call: CallbackQuery, state: FSMContext):
    value = call.data.split(":")[1]
    data = await state.get_data()
    await state.update_data(content_type=value)
    await call.message.edit_text(
        build_rules(value, data["recipient_type"]), reply_markup=rules_kb()
    )
    await state.set_state(Form.rules)
    await call.answer()


@router.callback_query(Form.rules, F.data == "rules:ok")
async def accept_rules(call: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    prompt = "Send your text message:" if data["content_type"] == "text" \
        else "Record and send your video circle:"
    await call.message.edit_text(prompt)
    await state.set_state(Form.message)
    await call.answer()


@router.message(Form.message)
async def receive_message(message: Message, state: FSMContext):
    data = await state.get_data()
    ctype = data["content_type"]
    rtype = data["recipient_type"]
    is_other = rtype == "other"
    user = message.from_user

    if not intake_open():
        await state.clear()
        await message.answer("Submissions are closed 🎄")
        return
    if await count_active(user.id) >= MAX_PER_USER:
        await state.clear()
        await message.answer(
            f"You've reached the message limit ({MAX_PER_USER}). Manage your messages: /my"
        )
        return

    err, fields = check_content(message, ctype)
    if err:
        await message.answer(err)
        return

    pre = is_other and ctype == "video_note"  # needs review before sending
    record = MessageModel(
        sender_id=user.id,
        sender_name=user.first_name,
        recipient_id=None if is_other else user.id,
        recipient_type=rtype,
        content_type=ctype,
        token=secrets.token_urlsafe(9) if is_other else None,
        status="pending" if pre else "approved",
        revision=1,
        **fields,
    )
    async with async_session() as session:
        session.add(record)
        await session.commit()

    await state.clear()

    if ctype == "video_note":
        await message.bot.send_video_note(
            ADMIN_CHAT_ID, record.file_id,
            reply_markup=moderation_kb(record.id, pre, record.revision),
        )

    if is_other:
        me = await message.bot.me()
        link = f"https://t.me/{me.username}?start=msg_{record.token}"
        reply = (
            "Accepted! Now send this link to the recipient — "
            "they need to open it and press Start:\n\n"
            f"{link}\n\n"
            "If they don't, your message will be returned to you on December 31."
        )
        if pre:
            reply += ("\n\nYour video circle is under review. "
                      "If it doesn't pass, the link will stop working.")
        reply += "\n\nEdit, delete, or change the recipient: /my"
    else:
        reply = (
            "Accepted! See you on December 31 at 23:59 🎄\n\n"
            "View or edit your messages: /my"
        )
    await message.answer(f"{reply}\n\n{SIGNATURE}", disable_web_page_preview=True)