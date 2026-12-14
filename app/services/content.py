from aiogram.types import Message

from app.config import MAX_VIDEO_SEC
from app.services.moderation import has_profanity


def check_content(message: Message, ctype: str) -> tuple[str | None, dict]:
    """Returns (error text or None, fields to save)."""
    if ctype == "text":
        if not message.text:
            return "Please send a text message. Try again.", {}
        if has_profanity(message.text):
            return "Your message contains inappropriate words. Please rewrite it without profanity 🙏", {}
        return None, {"text": message.text}

    if not message.video_note:
        return "Please send a video circle. Try again.", {}
    if message.video_note.duration > MAX_VIDEO_SEC:
        return f"Your video circle is longer than {MAX_VIDEO_SEC} seconds. Please record a shorter one.", {}
    return None, {
        "file_id": message.video_note.file_id,
        "duration": message.video_note.duration,
    }