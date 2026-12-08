from __future__ import annotations

from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from bot import keyboards, texts

router = Router(name="fallback")


@router.callback_query()
async def stale_button(call: CallbackQuery) -> None:
    """Answers buttons whose state is gone, so the client never spins forever."""
    await call.answer(texts.STALE_BUTTON, show_alert=True)


@router.message(F.text)
async def stray_text(message: Message, is_admin: bool = False) -> None:
    await message.answer(texts.UNKNOWN, reply_markup=keyboards.main_menu(is_admin))
