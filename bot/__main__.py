from __future__ import annotations

import asyncio
import html
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from bot import handlers, texts
from bot.config import load_settings
from bot.db import Database
from bot.middleware import AccessMiddleware
from bot.services.server import CollectorServer

log = logging.getLogger("panel")


async def on_error(event: ErrorEvent) -> bool:
    """Last line of defence: a failed update answers instead of spinning forever."""
    log.exception("update failed: %s", event.exception)

    update = event.update
    reason = html.escape(str(event.exception)[:200])

    try:
        if update.callback_query is not None:
            await update.callback_query.answer(
                f"{texts.ERROR_HEAD}: {reason}", show_alert=True
            )
        elif update.message is not None:
            await update.message.answer(
                "<b>⚠️ Ошибка</b>\n"
                "\n"
                f"<blockquote><code>{reason}</code></blockquote>\n"
                "\n"
                "🔁 попробуй ещё раз или жми /start"
            )
    except Exception:  # noqa: BLE001 - never let the reporter throw
        pass

    return True


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    settings = load_settings()

    # The panel is started hidden by start.ps1, so stdout is a void: keep a real
    # file next to the database or every crash is invisible.
    from logging.handlers import RotatingFileHandler

    handler = RotatingFileHandler(
        settings.work_dir / "panel.log",
        maxBytes=5 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    )
    logging.getLogger().addHandler(handler)

    db = Database(settings.db_path)
    await db.connect()

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=(
            AiohttpSession(api=TelegramAPIServer.from_base(settings.bot_api_base))
            if settings.bot_api_base
            else None
        ),
    )
    if settings.bot_api_base:
        log.info(
            "Bot API: local server %s, documents up to %d MB ship whole",
            settings.bot_api_base,
            settings.upload_limit_mb,
        )
    dispatcher = Dispatcher(storage=MemoryStorage())

    access = AccessMiddleware(settings)
    dispatcher.message.outer_middleware(access)
    dispatcher.callback_query.outer_middleware(access)

    for router in (
        handlers.access.router,
        handlers.start.router,
        handlers.branding.router,
        handlers.build.router,
        handlers.merge.router,
        handlers.logs.router,
        handlers.mm.router,
        handlers.tunnel.router,
        handlers.fallback.router,
    ):
        dispatcher.include_router(router)

    dispatcher["db"] = db
    dispatcher["settings"] = settings
    dispatcher.errors.register(on_error)

    if not settings.admin_ids:
        log.warning("ADMIN_IDS is empty — nobody can approve join requests")
    if settings.open_access:
        log.warning("OPEN_ACCESS is on — the join-request gate is disabled")

    collector = CollectorServer(settings, db, bot)
    try:
        await collector.start()
    except OSError as exc:
        # Port taken by an older instance: the panel still runs, only log intake is dead.
        log.error(
            "collector could not bind %s:%s (%s) — panel runs, but /report and /upload "
            "will not arrive until the port is free",
            settings.server_host,
            settings.server_port,
            exc,
        )

    try:
        await bot.delete_webhook(drop_pending_updates=True)
        try:
            await bot.set_my_commands(
                [
                    BotCommand(command="start", description="Открыть панель"),
                    BotCommand(command="menu", description="Меню"),
                ]
            )
        except TelegramBadRequest as exc:
            # A token without the command scope still polls; only the hint dies.
            log.warning("set_my_commands refused: %s", exc.message)
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
            db=db,
            settings=settings,
        )
    finally:
        await collector.stop()
        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        pass
