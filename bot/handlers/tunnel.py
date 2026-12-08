from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

from bot.config import Settings
from bot.services import tunnel

router = Router(name="tunnel")


@router.message(Command("tunnel"))
async def handle_tunnel(message: Message, settings: Settings, is_admin: bool) -> None:
    if not is_admin:
        await message.answer("Команда только для админов.")
        return

    status = await message.answer("Поднимаю тоннель, это до минуты…")
    try:
        url = await tunnel.start(settings.work_dir, settings.server_port)
    except RuntimeError as exc:
        await status.edit_text(f"⚠️ {exc}")
        return

    await status.edit_text(
        "Тоннель поднят:\n"
        f"<code>{url}</code>\n\n"
        "Этот адрес попадёт в следующие сборки. Сделай Сборку заново.",
    )
