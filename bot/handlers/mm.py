from __future__ import annotations

import asyncio
import logging

from aiogram import Router
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.filters import Command
from aiogram.types import Message

from bot import texts
from bot.db import Database

router = Router(name="mm")
log = logging.getLogger("panel.mm")

# Telegram allows ~30 messages/second per bot. 20/s leaves headroom so a large
# list does not trip a flood wait halfway through a broadcast.
SEND_DELAY = 0.05


@router.message(Command("mm"))
async def handle_mm(message: Message, db: Database, is_admin: bool) -> None:
    """Broadcasts the admin's text to everyone who ever pressed /start.

    `/mm <текст>` — the body is sent as-is, so HTML formatting the panel already
    uses works here too. Blocked users count as failed and never abort the run.
    """
    if not is_admin:
        await message.answer(texts.MM_ADMIN_ONLY)
        return

    parts = (message.text or "").split(maxsplit=1)
    body = parts[1].strip() if len(parts) > 1 else ""
    if not body:
        await message.answer(texts.MM_NEED_TEXT)
        return

    sender = message.from_user.id if message.from_user else 0
    targets = [user_id for user_id in await db.broadcast_targets() if user_id != sender]

    delivered = 0
    failed = 0
    for user_id in targets:
        try:
            await message.bot.send_message(user_id, body)
            delivered += 1
        except TelegramRetryAfter as exc:
            await asyncio.sleep(exc.retry_after)
            try:
                await message.bot.send_message(user_id, body)
                delivered += 1
            except (TelegramBadRequest, TelegramForbiddenError):
                failed += 1
        except (TelegramBadRequest, TelegramForbiddenError) as exc:
            # A user who blocked the bot is a failed delivery, not a crash.
            log.info("broadcast to %s failed: %s", user_id, exc)
            failed += 1
        await asyncio.sleep(SEND_DELAY)

    await message.answer(
        texts.MM_DONE.format(
            total=len(targets), delivered=delivered, failed=failed
        )
    )
