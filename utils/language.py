from database import db
from strings import DEFAULT_LANG, get_string


async def user_strings(user_id: int | None) -> dict:
    """Strings in the user's saved language (English if unknown / on any error)."""
    if not user_id:
        return get_string(DEFAULT_LANG)
    try:
        return get_string(await db.get_lang(user_id))
    except Exception:
        return get_string(DEFAULT_LANG)
