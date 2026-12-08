from __future__ import annotations

import html
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, Message

from bot import keyboards, texts, ui
from bot.config import Settings
from bot.db import Database

BANNER_NAME = "avatar.jpg"


def banner_path(settings: Settings) -> Path:
    """The panel banner lives beside the builds, one file per install."""
    return settings.assets_dir / BANNER_NAME


def stash_path(settings: Settings) -> Path:
    """Where a rejected banner is parked instead of being deleted."""
    return settings.assets_dir / "avatar.rejected.jpg"


def has_banner(settings: Settings) -> bool:
    path = banner_path(settings)
    return path.is_file() and path.stat().st_size > 0


def caption(name: str, stats: dict[str, int], branded: bool) -> str:
    # The brand name is arbitrary text an admin typed; unescaped `<` breaks
    # every screen that renders it.
    if not branded:
        return texts.MAIN_NO_BRAND.format(**stats)
    return texts.MAIN.format(name=html.escape(name), **stats)


async def caption_for(db: Database, owner: int) -> str:
    stats = await db.stats(owner)
    name = await db.get_setting("brand_name", "")
    return caption(name or "ollie", stats, bool(name))


async def menu(db: Database, is_admin: bool) -> InlineKeyboardMarkup:
    pending = await db.pending_count() if is_admin else 0
    return keyboards.main_menu(is_admin=is_admin, pending=pending)


async def render(
    message: Message,
    db: Database,
    settings: Settings,
    owner: int,
    is_admin: bool = False,
) -> None:
    """Draws the panel: banner above the caption, plain text when there is none.

    A banner Telegram refuses is moved aside once (`avatar.rejected.jpg`) so the
    panel keeps working and the broken file is still there to look at.
    """
    text = await caption_for(db, owner)
    markup = await menu(db, is_admin)

    if has_banner(settings):
        if await ui.show_photo(message, banner_path(settings), text, markup):
            return
        banner_path(settings).replace(stash_path(settings))

    await ui.show(message, text, markup)


async def send(
    bot, db: Database, settings: Settings, chat_id: int, owner: int, is_admin: bool = False
) -> None:
    """Pushes the panel into a chat with no previous message to edit.

    Used right after an admin approves a join request, so the approved user
    lands on the panel instead of a "press /start" line.
    """
    text = await caption_for(db, owner)
    markup = await menu(db, is_admin)

    if has_banner(settings):
        try:
            await bot.send_photo(
                chat_id,
                FSInputFile(banner_path(settings), filename="banner.jpg"),
                caption=ui.fit_html(text, ui.CAPTION_LIMIT),
                reply_markup=markup,
            )
            return
        except TelegramBadRequest:
            pass

    await bot.send_message(chat_id, text, reply_markup=markup)
