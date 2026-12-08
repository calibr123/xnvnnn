from __future__ import annotations

import re
from pathlib import Path

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import FSInputFile, InlineKeyboardMarkup, Message

CAPTION_LIMIT = 1024
TEXT_LIMIT = 4096

_TAG = re.compile(r"</?([A-Za-z][A-Za-z0-9-]*)[^>]*>")


def fit_html(text: str, limit: int) -> str:
    """Cuts HTML text to `limit` characters and closes whatever tag it opened.

    Telegram rejects a message above its cap with a parse error, and a cut that
    lands inside `<code>` turns a long log list into a screen that never renders.
    """
    if limit <= 0 or len(text) <= limit:
        return text

    budget = max(128, limit - 48)
    cut = text[:budget]

    newline = cut.rfind("\n")
    if newline > budget // 2:
        cut = cut[:newline]

    tag_start = cut.rfind("<")
    if tag_start > cut.rfind(">"):
        cut = cut[:tag_start]

    stack: list[str] = []
    for match in _TAG.finditer(cut):
        name = match.group(1).lower()
        if match.group(0).startswith("</"):
            if name in stack:
                while stack and stack.pop() != name:
                    pass
        else:
            stack.append(name)

    closing = "".join(f"</{name}>" for name in reversed(stack))
    return cut + "…" + closing


def _unchanged(exc: TelegramBadRequest) -> bool:
    return "message is not modified" in (exc.message or "").lower()


def _not_a_photo(exc: TelegramBadRequest) -> bool:
    message = (exc.message or "").lower()
    return "no photo" in message or "no caption" in message


async def show(
    message: Message, text: str, markup: InlineKeyboardMarkup | None = None
) -> None:
    """Renders `text` in place of `message`, whatever kind of message it is.

    Panel screens are reused by editing the previous one, but the main screen may
    be a photo (brand banner) or a document (a delivered build), and Telegram
    refuses `edit_text` on both. Falls back to caption, then to a fresh message.
    """
    try:
        await message.edit_text(fit_html(text, TEXT_LIMIT), reply_markup=markup)
        return
    except TelegramBadRequest as exc:
        if _unchanged(exc):
            return

    try:
        await message.edit_caption(
            caption=fit_html(text, CAPTION_LIMIT), reply_markup=markup
        )
        return
    except TelegramBadRequest as exc:
        if _unchanged(exc):
            return

    try:
        await message.delete()
    except TelegramBadRequest:
        pass

    await message.answer(fit_html(text, TEXT_LIMIT), reply_markup=markup)


async def show_photo(
    message: Message,
    path: Path,
    caption: str,
    markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Shows `path` as a banner under `caption`. True when the photo landed.

    The previous screen is always replaced rather than edited: Telegram cannot
    swap the image of a photo message, so editing a caption would keep the stale
    banner on screen — exactly the bug where the new avatar "does not change".
    The file itself is never deleted: a rejected upload falls back to text, it
    does not destroy the admin's banner on disk.
    """
    caption = fit_html(caption, CAPTION_LIMIT)

    try:
        await message.delete()
    except TelegramBadRequest:
        pass

    try:
        await message.answer_photo(
            FSInputFile(path, filename="banner.jpg"),
            caption=caption,
            reply_markup=markup,
        )
        return True
    except TelegramBadRequest:
        return False
