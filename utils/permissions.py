import config


def is_owner(user_id: int | None) -> bool:
    """Owner is identified by numeric Telegram ID only — never by username."""
    return user_id is not None and user_id == config.OWNER_ID


def is_admin(user_id: int | None) -> bool:
    """Admins (ADMIN_IDS) and the owner."""
    return user_id is not None and (user_id == config.OWNER_ID or user_id in config.ADMIN_IDS)
