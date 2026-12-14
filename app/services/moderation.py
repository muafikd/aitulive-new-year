import re

# латиница, похожая на кириллицу (х -> x, у -> y и т.д.)
_LAT = str.maketrans("aeopcxykmtbh0", "аеорсхукмтвно")

# корни ищем внутри слова (ловит "нахуй", "заебал", "пиздец")
RU_ROOTS = [
    "хуй", "хуе", "хуя", "пизд", "ебан", "ебат", "ебал", "ебну", "ебуч",
    "бляд", "блят", "пидор", "пидар", "пидр", "залуп", "мудак", "мудил",
    "гондон", "шлюх", "гандон"
]
# слова целиком (корень слишком короткий и даст ложные срабатывания)
RU_WORDS = {"сука", "суки", "суку", "сучка", "бля", "блять"}

# казахские матерные слова добавь сюда сам
KZ_ROOTS: list[str] = []

EN_ROOTS = ["fuck"]
EN_WORDS = {"shit", "bitch", "cunt", "dick", "asshole", "bastard"}

# слова-исключения, если фильтр ловит лишнее
WHITELIST = {"небанальный", "небанально"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zа-яёәіңғүұқөһ0]+", text.lower())


def _collapse(word: str) -> str:
    return re.sub(r"(.)\1+", r"\1", word)  # "хуууй" -> "хуй"


def has_profanity(text: str) -> bool:
    for raw in _words(text):
        # английский: по оригинальному слову
        if raw in EN_WORDS or any(r in raw for r in EN_ROOTS):
            return True

        word = _collapse(raw.replace("ё", "е").translate(_LAT))
        if word in WHITELIST:
            continue
        if word in RU_WORDS:
            return True
        if any(root in word for root in RU_ROOTS + KZ_ROOTS):
            return True

    # обход пробелами и знаками: "х у й", "п.и.з.д"
    compact = re.sub(r"[^a-zа-яё]", "", text.lower().replace("ё", "е").translate(_LAT))
    compact = _collapse(compact)
    return any(root in compact for root in ("хуй", "пизд", "бляд"))

