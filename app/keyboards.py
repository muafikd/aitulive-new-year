from aiogram.utils.keyboard import InlineKeyboardBuilder


def recipient_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="To myself", callback_data="rcpt:self")
    kb.button(text="To someone else", callback_data="rcpt:other")
    kb.adjust(1)
    return kb.as_markup()


def type_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Text", callback_data="type:text")
    kb.button(text="Video circle", callback_data="type:video_note")
    kb.adjust(1)
    return kb.as_markup()


def rules_kb():
    kb = InlineKeyboardBuilder()
    kb.button(text="Got it", callback_data="rules:ok")
    return kb.as_markup()


def moderation_kb(msg_id: int, pre: bool = True, rev: int = 1):
    kb = InlineKeyboardBuilder()
    if pre:
        kb.button(text="✅ Одобрить", callback_data=f"mod:ok:{msg_id}:{rev}")
        kb.button(text="❌ Отклонить", callback_data=f"mod:no:{msg_id}:{rev}")
        kb.adjust(2)
    else:
        kb.button(text="🗑 Удалить", callback_data=f"mod:no:{msg_id}:{rev}")
    return kb.as_markup()