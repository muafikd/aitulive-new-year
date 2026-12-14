import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))
DATABASE_URL = os.getenv("DATABASE_URL")

MAX_VIDEO_SEC = 20

TZ = ZoneInfo("Asia/Almaty")
SEND_AT = datetime.fromisoformat(os.getenv("SEND_AT", "2026-12-31T23:59:00")).replace(tzinfo=TZ)
SEND_LEAD_SEC = int(os.getenv("SEND_LEAD_SEC", "20"))
SEND_START = SEND_AT - timedelta(seconds=SEND_LEAD_SEC)

CLOSE_AT = datetime.fromisoformat(os.getenv("CLOSE_AT", "2026-12-28T23:59:00")).replace(tzinfo=TZ)
MAX_PER_USER = int(os.getenv("MAX_PER_USER", "3"))