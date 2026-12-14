import asyncio
import logging

from aiogram import Bot, Dispatcher

from app.config import BOT_TOKEN
from app.db.session import init_db
from app.handlers.admin import router as admin_router
from app.handlers.send import router
from app.services.sender import scheduler
from app.handlers.my import router as my_router
from app.handlers.help import router as help_router

dp = Dispatcher()
dp.include_router(my_router)
dp.include_router(help_router)
dp.include_router(router)
dp.include_router(admin_router)

async def main():
    logging.basicConfig(level=logging.INFO)
    await init_db()
    bot = Bot(token=BOT_TOKEN)
    sender_task = asyncio.create_task(scheduler(bot))  # фоновая рассылка
    try:
        await dp.start_polling(bot)
    finally:
        sender_task.cancel()


if __name__ == "__main__":
    asyncio.run(main())