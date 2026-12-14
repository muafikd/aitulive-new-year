from aiogram.fsm.state import State, StatesGroup


class Form(StatesGroup):
    recipient = State()
    content_type = State()
    rules = State()
    message = State()


class Edit(StatesGroup):
    content = State()

class Support(StatesGroup):
    message = State()