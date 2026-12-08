from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot import texts
from bot.config import Settings
from bot.db import APPROVED, PERCENT, Database

# Commands and buttons a user without access is still allowed to touch: without
# them a stranger cannot even ask to be let in.
OPEN_COMMANDS = ("/start", "/begin", "/access", "/help", "/menu")
OPEN_CALLBACK_PREFIXES = ("access:",)


def _command(message: Message) -> str:
    text = (message.text or "").strip()
    if not text.startswith("/"):
        return ""
    return text.split(maxsplit=1)[0].split("@", 1)[0].lower()


def _is_open(event: TelegramObject) -> bool:
    if isinstance(event, Message):
        command = _command(event)
        if command in OPEN_COMMANDS:
            return True
        # A bare greeting in private chat reads as "let me in", not as a crash.
        return bool(event.text) and event.text.strip().lower() in ("start", "старт")
    if isinstance(event, CallbackQuery):
        data = event.data or ""
        return data.startswith(OPEN_CALLBACK_PREFIXES)
    return False


class AccessMiddleware(BaseMiddleware):
    """Closed-door gate: the panel opens only for admins and approved users.

    A stranger who writes gets the join-request screen; everything else is
    answered and dropped before a handler can touch it. Builds, logs and
    archives stay isolated per user inside the database.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def _is_admin(self, user_id: int | None) -> bool:
        admins = self._settings.admin_ids
        if not admins:
            return True  # nobody configured — the install is solo
        return user_id is not None and user_id in admins

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user")
        user_id = user.id if user else None

        is_admin = self._is_admin(user_id)
        data["is_admin"] = is_admin

        if is_admin or self._settings.open_access:
            data["has_access"] = True
            data["access_state"] = APPROVED
            return await handler(event, data)

        db: Database | None = data.get("db")
        status = None
        if db is not None and user_id is not None:
            status = await db.access_status(user_id)

        approved = status in (APPROVED, PERCENT)
        data["has_access"] = approved
        data["access_state"] = status

        if approved or _is_open(event):
            return await handler(event, data)

        # Denied. Answer in place so the client never spins on a dead button.
        if isinstance(event, CallbackQuery):
            await event.answer(texts.ACCESS_GATE_CLOSED, show_alert=True)
            return None

        if isinstance(event, Message):
            await event.answer(
                "<b>Доступ по заявке</b>\n\n"
                "Этот бот работает по одобрению админа.\n"
                "Жми /start и подай заявку.",
            )
            return None

        return None
