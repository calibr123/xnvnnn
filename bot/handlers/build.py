from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from pathlib import Path

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, FSInputFile, Message

from bot import keyboards, texts, ui
from bot.config import Settings
from bot.db import Database
from bot.services.builder import (
    BuildError,
    build_executable,
    human_size,
    new_build_id,
)
from bot.services.icon import ICON_SUPPORTED, IconError, image_to_ico

router = Router(name="build")

MAX_ICON_BYTES = 8 * 1024 * 1024
SAFE_STEM = re.compile(r"[^0-9A-Za-zА-Яа-яЁё _.-]+")


class BuildStates(StatesGroup):
    name = State()
    icon = State()


def _stamp(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%d.%m %H:%M")


def _clean_name(raw: str) -> str:
    """Keeps the label readable and the file name legal on Windows."""
    cleaned = SAFE_STEM.sub("", raw).strip(" .")
    return cleaned[:48] or "build"


def _file_stem(name: str) -> str:
    return name.replace(" ", "_") or "build"


async def _deliver(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
    name: str,
    icon_ico: bytes | None,
    owner: int,
) -> None:
    await state.clear()

    # A Linux host cannot rewrite PE resources: drop the icon up front so the
    # delivered file and the caption both report the default icon honestly.
    if icon_ico and not ICON_SUPPORTED:
        icon_ico = None

    status = await message.answer(texts.BUILD_PROGRESS)

    build_id = new_build_id()
    try:
        exe = build_executable(settings, build_id, name, icon_ico=icon_ico)
    except (BuildError, OSError) as exc:
        await status.edit_text(
            texts.BUILD_FAILED.format(error=html.escape(str(exc)[:200]))
        )
        return

    await db.add_build(
        build_id, name, exe, {"label": name, "icon": bool(icon_ico)}, owner
    )
    size = exe.stat().st_size

    try:
        await status.delete()
    except TelegramBadRequest:
        pass  # the progress note can be gone already; the file still ships

    await message.answer_document(
        FSInputFile(exe, filename=f"{_file_stem(name)}.exe"),
        caption=texts.BUILD_DONE.format(
            name=html.escape(name),
            id=build_id,
            size=human_size(size),
            icon="своя" if icon_ico else "по умолчанию",
        ),
        reply_markup=keyboards.build_menu(),
    )


@router.callback_query(F.data == "build:new")
async def ask_name(call: CallbackQuery, state: FSMContext, settings: Settings) -> None:
    if not settings.grabber_exe.exists():
        await ui.show(call.message, texts.BUILD_NO_GRABBER, keyboards.back_menu())
        await call.answer()
        return

    await state.set_state(BuildStates.name)
    await ui.show(call.message, texts.BUILD_ASK_NAME, keyboards.cancel_only())
    await call.answer()


@router.message(BuildStates.name, F.text)
async def receive_name(message: Message, state: FSMContext) -> None:
    name = _clean_name(message.text or "")
    await state.update_data(name=name)
    await state.set_state(BuildStates.icon)
    await message.answer(texts.BUILD_ASK_ICON, reply_markup=keyboards.icon_prompt())


@router.message(BuildStates.name)
async def reject_name(message: Message) -> None:
    await message.answer(texts.NEED_TEXT_NAME)


@router.message(BuildStates.icon, F.photo | F.document)
async def receive_icon(
    message: Message, state: FSMContext, db: Database, settings: Settings
) -> None:
    data = await state.get_data()
    name = data.get("name", "build")

    if message.photo:
        file_id = message.photo[-1].file_id
        size = message.photo[-1].file_size or 0
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file_id = message.document.file_id
        size = message.document.file_size or 0
    else:
        await message.answer(texts.BUILD_ICON_BAD)
        return

    if size > MAX_ICON_BYTES:
        await message.answer(texts.BUILD_ICON_TOO_BIG)
        return

    try:
        buffer = await message.bot.download(file_id)
    except TelegramBadRequest as exc:
        await message.answer(
            f"Telegram не отдал картинку: <code>{html.escape(exc.message or '')}</code>"
        )
        return
    raw = buffer.read() if buffer is not None else b""

    try:
        ico = image_to_ico(raw)
    except IconError as exc:
        await message.answer(f"⚠️ <code>{html.escape(str(exc))}</code>")
        return

    await _deliver(message, state, db, settings, name, ico, message.from_user.id)


@router.message(BuildStates.icon)
async def reject_icon(message: Message) -> None:
    await message.answer(texts.BUILD_ICON_BAD)


@router.callback_query(BuildStates.icon, F.data == "build:skipicon")
async def skip_icon(
    call: CallbackQuery, state: FSMContext, db: Database, settings: Settings
) -> None:
    data = await state.get_data()
    name = data.get("name", "build")
    try:
        await call.message.delete()
    except TelegramBadRequest:
        pass  # the prompt may be gone; the build still goes anyway
    await _deliver(call.message, state, db, settings, name, None, call.from_user.id)
    await call.answer()


@router.callback_query(F.data == "menu:builds")
async def list_builds(call: CallbackQuery, db: Database) -> None:
    builds = await db.list_builds(call.from_user.id, 25)
    if not builds:
        await ui.show(call.message, texts.BUILD_LIST_EMPTY, keyboards.back_menu())
        await call.answer()
        return

    chunks = [texts.BUILD_LIST_HEAD]
    for row in builds:
        runs = int(row["runs"])
        mark = "🔥" if runs else "💤"
        chunks.append(
            f"{mark} <b>{html.escape(row['name'])}</b> · 🚀 {runs}\n"
            f"     🆔 <code>{row['id']}</code> · 🕒 {_stamp(row['created'])}\n\n"
        )

    await ui.show(
        call.message, "".join(chunks).strip(), keyboards.build_list(builds)
    )
    await call.answer()


@router.callback_query(F.data.startswith("build:get:"))
async def send_build(call: CallbackQuery, db: Database) -> None:
    build_id = call.data.split(":", 2)[2]
    row = await db.get_build(build_id)
    if row is None or int(row["owner"]) != call.from_user.id:
        await call.answer(texts.BUILD_NOT_FOUND, show_alert=True)
        return

    path = Path(row["exe_path"])
    if not path.exists():
        await call.answer(texts.BUILD_FILE_GONE, show_alert=True)
        return

    await call.message.answer_document(
        FSInputFile(path, filename=f"{_file_stem(row['name'])}.exe"),
        caption=f"<b>{html.escape(row['name'])}</b> · <code>{row['id']}</code>",
    )
    await call.answer()
