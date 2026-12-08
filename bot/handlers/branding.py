from __future__ import annotations

import html

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot import keyboards, panel, texts, ui
from bot.config import Settings
from bot.db import Database
from bot.services.banner import BannerError, prepare_banner

router = Router(name="branding")

MAX_AVATAR_BYTES = 10 * 1024 * 1024


class BrandStates(StatesGroup):
    name = State()
    bio = State()
    avatar = State()


async def branding_text(db: Database, settings: Settings) -> str:
    name = await db.get_setting("brand_name", "")
    bio = await db.get_setting("brand_bio", "")
    has = panel.has_banner(settings)

    return texts.BRANDING.format(
        name=html.escape(name) if name else texts.BRAND_EMPTY,
        bio=html.escape(bio) if bio else f"<i>{texts.BRAND_EMPTY}</i>",
        avatar="загружено — оно выше ↑" if has else "<i>не задано</i>",
    )


async def render_branding(message: Message, db: Database, settings: Settings) -> None:
    """Branding screen, with the current banner shown as the photo above it."""
    text = await branding_text(db, settings)
    markup = keyboards.branding_menu(has_avatar=panel.has_banner(settings))

    if panel.has_banner(settings):
        if await ui.show_photo(message, panel.banner_path(settings), text, markup):
            return
        # The stored banner is not something Telegram will show: park it so the
        # screen stays usable and the file is still on disk for a look.
        panel.banner_path(settings).replace(panel.stash_path(settings))

    await ui.show(message, text, markup)


@router.callback_query(F.data == "menu:brand")
async def open_branding(
    call: CallbackQuery, state: FSMContext, db: Database, settings: Settings, is_admin: bool
) -> None:
    if not is_admin:
        await call.answer(texts.BRAND_ADMIN_ONLY, show_alert=True)
        return
    await state.clear()
    await render_branding(call.message, db, settings)
    await call.answer()


@router.callback_query(F.data == "brand:name")
async def ask_name(call: CallbackQuery, state: FSMContext, is_admin: bool) -> None:
    if not is_admin:
        await call.answer(texts.BRAND_ADMIN_ONLY, show_alert=True)
        return
    await state.set_state(BrandStates.name)
    await ui.show(call.message, texts.BRAND_ASK_NAME, keyboards.cancel_only())
    await call.answer()


@router.message(BrandStates.name, F.text)
async def set_name(
    message: Message,
    state: FSMContext,
    db: Database,
    bot: Bot,
    settings: Settings,
    is_admin: bool,
) -> None:
    if not is_admin:
        await state.clear()
        await message.answer(texts.BRAND_ADMIN_ONLY)
        return

    name = (message.text or "").strip()[:64]
    if not name:
        await message.answer(texts.BRAND_NAME_EMPTY)
        return

    await db.set_setting("brand_name", name)
    note = ""
    try:
        await bot.set_my_name(name=name)
    except Exception as exc:  # noqa: BLE001 - Telegram refusing is not a panel failure
        note = texts.BRAND_TELEGRAM_REFUSED_NAME.format(
            error=html.escape(str(exc)[:200])
        )

    await state.clear()
    await message.answer(texts.BRAND_NAME_SAVED.format(name=html.escape(name), note=note))
    await render_branding(message, db, settings)


@router.message(BrandStates.name)
async def reject_name(message: Message) -> None:
    await message.answer(texts.NEED_TEXT)


@router.callback_query(F.data == "brand:bio")
async def ask_bio(call: CallbackQuery, state: FSMContext, is_admin: bool) -> None:
    if not is_admin:
        await call.answer(texts.BRAND_ADMIN_ONLY, show_alert=True)
        return
    await state.set_state(BrandStates.bio)
    await ui.show(call.message, texts.BRAND_ASK_BIO, keyboards.cancel_only())
    await call.answer()


@router.message(BrandStates.bio, F.text)
async def set_bio(
    message: Message,
    state: FSMContext,
    db: Database,
    bot: Bot,
    settings: Settings,
    is_admin: bool,
) -> None:
    if not is_admin:
        await state.clear()
        await message.answer(texts.BRAND_ADMIN_ONLY)
        return

    bio = (message.text or "").strip()[:512]
    if not bio:
        await message.answer(texts.BRAND_BIO_EMPTY)
        return

    await db.set_setting("brand_bio", bio)
    note = ""
    try:
        await bot.set_my_description(description=bio)
        await bot.set_my_short_description(short_description=bio[:120])
    except Exception as exc:  # noqa: BLE001
        note = texts.BRAND_TELEGRAM_REFUSED_BIO.format(
            error=html.escape(str(exc)[:200])
        )

    await state.clear()
    await message.answer(texts.BRAND_BIO_SAVED.format(note=note))
    await render_branding(message, db, settings)


@router.message(BrandStates.bio)
async def reject_bio(message: Message) -> None:
    await message.answer(texts.NEED_TEXT)


@router.callback_query(F.data == "brand:avatar")
async def ask_avatar(call: CallbackQuery, state: FSMContext, is_admin: bool) -> None:
    if not is_admin:
        await call.answer(texts.BRAND_ADMIN_ONLY, show_alert=True)
        return
    await state.set_state(BrandStates.avatar)
    await ui.show(call.message, texts.BRAND_ASK_AVATAR, keyboards.cancel_only())
    await call.answer()


@router.message(BrandStates.avatar, F.photo | F.document)
async def set_avatar(
    message: Message,
    state: FSMContext,
    db: Database,
    bot: Bot,
    settings: Settings,
    is_admin: bool,
) -> None:
    if not is_admin:
        await state.clear()
        await message.answer(texts.BRAND_ADMIN_ONLY)
        return

    if message.photo:
        file_id = message.photo[-1].file_id
        size = message.photo[-1].file_size or 0
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        file_id = message.document.file_id
        size = message.document.file_size or 0
    else:
        await message.answer(texts.BRAND_BAD_IMAGE)
        return

    if size > MAX_AVATAR_BYTES:
        await message.answer(texts.BRAND_TOO_BIG)
        return

    try:
        buffer = await bot.download(file_id)
    except TelegramBadRequest as exc:
        await message.answer(
            texts.BRAND_TELEGRAM_NO_FILE.format(error=html.escape(exc.message or ""))
        )
        return
    raw = buffer.read() if buffer is not None else b""

    try:
        jpeg = prepare_banner(raw)
    except BannerError as exc:
        await message.answer(f"⚠️ <code>{html.escape(str(exc))}</code>")
        return

    target = panel.banner_path(settings)
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_suffix(".tmp")
    staged.write_bytes(jpeg)
    staged.replace(target)

    await db.set_setting("brand_avatar_path", str(target))
    await db.set_setting("brand_avatar_file_id", file_id)

    await state.clear()
    await message.answer(texts.BRAND_AVATAR_SAVED)
    # Straight to the real panel: the admin sees the exact frame /start shows,
    # which is the whole point of uploading one.
    await panel.render(message, db, settings, message.from_user.id, True)


@router.message(BrandStates.avatar)
async def reject_avatar(message: Message) -> None:
    await message.answer(texts.BRAND_BAD_IMAGE)


@router.callback_query(F.data == "brand:reset")
async def reset_avatar(
    call: CallbackQuery, state: FSMContext, db: Database, settings: Settings, is_admin: bool
) -> None:
    if not is_admin:
        await call.answer(texts.BRAND_ADMIN_ONLY, show_alert=True)
        return

    await state.clear()
    for path in (panel.banner_path(settings), panel.stash_path(settings)):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue
    await db.set_setting("brand_avatar_file_id", "")

    await call.answer(texts.BRAND_AVATAR_RESET)
    await render_branding(call.message, db, settings)
