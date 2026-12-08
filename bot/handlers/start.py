from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from bot import keyboards, panel, texts, ui
from bot.config import Settings
from bot.db import Database
from bot.handlers import access

router = Router(name="start")


@router.message(CommandStart())
async def handle_start(
    message: Message,
    db: Database,
    settings: Settings,
    is_admin: bool,
    has_access: bool,
    access_state: str | None,
) -> None:
    if not has_access:
        await access.show_request(message, db, access_state)
        return
    await panel.render(message, db, settings, message.from_user.id, is_admin)


@router.message(Command("menu"))
async def handle_menu(
    message: Message, db: Database, settings: Settings, is_admin: bool, has_access: bool
) -> None:
    if not has_access:
        await access.show_request(message, db, None)
        return
    await panel.render(message, db, settings, message.from_user.id, is_admin)


@router.callback_query(F.data == "menu:main")
async def handle_main_callback(
    call: CallbackQuery,
    state: FSMContext,
    db: Database,
    settings: Settings,
    is_admin: bool,
) -> None:
    await state.clear()
    await panel.render(call.message, db, settings, call.from_user.id, is_admin)
    await call.answer()


@router.callback_query(F.data == "menu:build")
async def handle_build_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await ui.show(call.message, texts.BUILD_MENU, keyboards.build_menu())
    await call.answer()


@router.callback_query(F.data == "menu:merge")
async def handle_merge_menu(call: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await ui.show(call.message, texts.MERGE_INTRO, keyboards.merge_menu())
    await call.answer()
