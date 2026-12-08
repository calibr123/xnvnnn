from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

# Emoji go in front of every label so a row is readable at a glance. The emoji
# matches the screen's icon, not the action — Telegram already ships a
# direction arrow in the callback, not in the text.

BACK = "⬅️  В меню"
CANCEL = "✖️  Отмена"


def main_menu(is_admin: bool = False, pending: int = 0) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🛠  Сборка", callback_data="menu:build")
    builder.button(text="🧩  Склейка", callback_data="menu:merge")
    builder.button(text="📊  Логи", callback_data="menu:logs")
    builder.button(text="📁  Мои сборки", callback_data="menu:builds")

    if is_admin:
        builder.button(text="🎨  Брендинг", callback_data="menu:brand")
        badge = f"👥  Доступ · {pending}" if pending else "👥  Доступ"
        builder.button(text=badge, callback_data="menu:access")

    builder.adjust(2, 2, 2)
    return builder.as_markup()


def back_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=BACK, callback_data="menu:main")]]
    )


def cancel_only() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=CANCEL, callback_data="menu:main")]]
    )


def branding_menu(has_avatar: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️  Имя", callback_data="brand:name")
    builder.button(text="📝  Описание", callback_data="brand:bio")
    builder.button(text="🖼  Фото на старте", callback_data="brand:avatar")
    if has_avatar:
        builder.button(text="🗑  Убрать фото", callback_data="brand:reset")
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(2, 1, 1)
    return builder.as_markup()


def build_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⚡️  Новая сборка", callback_data="build:new")
    builder.button(text="📁  Мои сборки", callback_data="menu:builds")
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(2, 1)
    return builder.as_markup()


def merge_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📎  Прислать файл", callback_data="merge:start")
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


def build_picker(builds) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in builds:
        builder.button(
            text=f"📦 {row['name']} · {row['runs']} 🚀",
            callback_data=f"merge:pick:{row['id']}",
        )
    builder.button(text=CANCEL, callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


def build_list(builds) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in builds:
        builder.button(
            text=f"⬇️  {row['name']}",
            callback_data=f"build:get:{row['id']}",
        )
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


def icon_prompt() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⏭  Без иконки", callback_data="build:skipicon")
    builder.button(text=CANCEL, callback_data="menu:main")
    builder.adjust(2)
    return builder.as_markup()


def logs_menu(entries: list[dict]) -> InlineKeyboardMarkup:
    """One archive button per log, plus a digest button when the txt exists."""
    builder = InlineKeyboardBuilder()
    for entry in entries:
        label = entry.get("host") or str(entry["id"])
        builder.button(
            text=f"🗜  Данные · {label[:24]} · {entry.get('size', '—')}",
            callback_data=f"log:zip:{entry['id']}",
        )
        if entry.get("has_txt"):
            builder.button(
                text=f"📄  Текст · {label[:24]}",
                callback_data=f"log:txt:{entry['id']}",
            )
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()


# Access -----------------------------------------------------------------


def request_access() -> InlineKeyboardMarkup:
    """The only door a stranger gets: one button, nothing else to press."""
    builder = InlineKeyboardBuilder()
    builder.button(text="📨 Подать заявку", callback_data="access:request")
    builder.adjust(1)
    return builder.as_markup()


def decision(user_id: int, decided: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if not decided:
        builder.button(text="✅ Принять", callback_data=f"access:approve:{user_id}")
        builder.button(text="🤝 Под проценты", callback_data=f"access:percent:{user_id}")
        builder.button(text="⛔ Отклонить", callback_data=f"access:reject:{user_id}")
        builder.adjust(2, 1)
    return builder.as_markup()


def percent_take(log_id: int) -> InlineKeyboardMarkup:
    """The take button that rides under a percent log card."""
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Принять", callback_data=f"plog:take:{log_id}")
    builder.adjust(1)
    return builder.as_markup()


def clean_markup() -> InlineKeyboardMarkup:
    """An empty keyboard — the way to strip buttons from a message already sent."""
    return InlineKeyboardMarkup(inline_keyboard=[])


def access_menu(rows) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for row in rows:
        who = row["full_name"] or row["username"] or str(row["user_id"])
        builder.button(
            text=f"📨  {who[:26]}",
            callback_data=f"access:card:{row['user_id']}",
        )
    builder.button(text=BACK, callback_data="menu:main")
    builder.adjust(1)
    return builder.as_markup()
