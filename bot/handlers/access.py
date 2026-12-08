from __future__ import annotations

import html
import logging
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, Message

from bot import keyboards, panel, texts, ui
from bot.config import Settings
from bot.db import APPROVED, PENDING, PERCENT, REJECTED, Database

router = Router(name="access")
log = logging.getLogger("panel.access")


def _when(ts: int | None) -> str:
    if not ts:
        return "—"
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%d.%m.%Y %H:%M")


def _who(row) -> str:
    name = row["full_name"] or row["username"] or str(row["user_id"])
    return html.escape(name)


def _handle(row) -> str:
    username = f"@{row['username']}" if row["username"] else "—"
    return (
        f'<a href="tg://user?id={row["user_id"]}">{_who(row)}</a>'
        f" · <code>{row['user_id']}</code> · {username}"
    )


async def show_request(message: Message, db: Database, state: str | None) -> None:
    """The one screen a stranger sees: a single "подать заявку" button.

    Nothing else is offered before the door opens — no menu, no second button.
    After the request is filed the screen just says to wait, and a rejection
    leaves the same single button to try again.
    """
    user_id = message.from_user.id

    if state == PENDING:
        row = await db.access_row(user_id)
        await ui.show(
            message,
            texts.ACCESS_SALE
            + texts.ACCESS_PENDING.format(
                user_id=user_id, when=_when(row["requested"] if row else 0)
            ),
        )
        return

    if state == REJECTED:
        row = await db.access_row(user_id)
        await ui.show(
            message,
            texts.ACCESS_SALE
            + texts.ACCESS_REJECTED.format(
                user_id=user_id, when=_when(row["decided"] if row else 0)
            ),
            keyboards.request_access(),
        )
        return

    await ui.show(
        message, texts.ACCESS_SALE + texts.ACCESS_INTRO, keyboards.request_access()
    )


async def notify_admins(
    bot: Bot, settings: Settings, text: str, markup=None
) -> int:
    """Posts the request to every admin in ADMIN_IDS; returns how many landed.

    An admin who never opened the bot cannot be messaged — that is logged, not
    swallowed, so the panel owner can see why a request "went nowhere".
    """
    delivered = 0
    for admin_id in settings.admin_ids:
        try:
            await bot.send_message(admin_id, text, reply_markup=markup)
            delivered += 1
        except TelegramBadRequest as exc:
            log.warning("admin %s unreachable: %s", admin_id, exc.message)
    if not settings.admin_ids:
        log.warning("ADMIN_IDS is empty — join request %s has nowhere to go", text[:80])
    return delivered


@router.callback_query(F.data == "access:request")
async def submit_request(call: CallbackQuery, db: Database, settings: Settings) -> None:
    user = call.from_user
    prior = await db.access_status(user.id)

    if prior == PENDING:
        # A stale button pressed twice must not spam every admin again.
        await ui.show(
            call.message, texts.ACCESS_PENDING.format(
                user_id=user.id, when=_when((await db.access_row(user.id))["requested"])
            )
        )
        await call.answer(texts.ACCESS_ALREADY_SENT)
        return

    status = await db.request_access(user.id, user.username or "", user.full_name or "")
    if status != PENDING:
        await call.answer(texts.ACCESS_ALREADY, show_alert=True)
        return

    row = await db.access_row(user.id)
    # The admin decides on a person, not a number: name, @username, id and link.
    await notify_admins(
        call.bot,
        settings,
        texts.ACCESS_CARD.format(
            who=_handle(row),
            when=_when(row["requested"]),
        ),
        keyboards.decision(int(row["user_id"])),
    )

    await ui.show(call.message, texts.ACCESS_SENT.format(user_id=user.id))
    await call.answer(texts.ACCESS_SENT_TOAST)


# Admin side --------------------------------------------------------------


@router.callback_query(F.data == "menu:access")
async def access_menu(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    if not is_admin:
        await call.answer(texts.ACCESS_ADMIN_ONLY, show_alert=True)
        return

    rows = await db.list_access(PENDING, 20)
    counters = {
        "pending": await db.count_access(PENDING),
        "approved": await db.count_access(APPROVED),
        "percent": await db.count_access(PERCENT),
        "rejected": await db.count_access(REJECTED),
    }

    if not rows:
        await ui.show(call.message, texts.ACCESS_EMPTY, keyboards.back_menu())
        await call.answer()
        return

    await ui.show(
        call.message,
        texts.ACCESS_LIST.format(**counters),
        keyboards.access_menu(rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("access:card:"))
async def show_card(call: CallbackQuery, db: Database, is_admin: bool) -> None:
    if not is_admin:
        await call.answer(texts.ACCESS_ADMIN_ONLY, show_alert=True)
        return

    user_id = _parse_id(call.data, "access:card:")
    row = await db.access_row(user_id) if user_id else None
    if row is None:
        await call.answer(texts.ACCESS_NOT_FOUND, show_alert=True)
        return

    decided = row["status"] != PENDING
    card = texts.ACCESS_CARD.format(
        who=_handle(row),
        when=_when(row["requested"]),
    )
    if row["status"] == PERCENT:
        card += texts.ACCESS_CARD_PERCENT_TAG
    await ui.show(
        call.message,
        card,
        keyboards.decision(int(row["user_id"]), decided=decided),
    )
    await call.answer()


@router.callback_query(
    F.data.startswith(("access:approve:", "access:percent:", "access:reject:"))
)
async def decide(
    call: CallbackQuery,
    db: Database,
    bot: Bot,
    settings: Settings,
    is_admin: bool,
) -> None:
    if not is_admin:
        await call.answer(texts.ACCESS_ADMIN_ONLY, show_alert=True)
        return

    if call.data.startswith("access:approve:"):
        mode, prefix = "approve", "access:approve:"
    elif call.data.startswith("access:percent:"):
        mode, prefix = "percent", "access:percent:"
    else:
        mode, prefix = "reject", "access:reject:"

    decisions = {
        "approve": (APPROVED, "принята ✅"),
        "percent": (PERCENT, "принята под проценты 🤝"),
        "reject": (REJECTED, "отклонена ⛔"),
    }
    status, label = decisions[mode]

    user_id = _parse_id(call.data, prefix)
    row = await db.access_row(user_id) if user_id else None
    if user_id is None or row is None:
        await call.answer(texts.ACCESS_NOT_FOUND, show_alert=True)
        return

    if row["status"] != PENDING:
        await call.answer(
            f"Уже {texts.ACCESS_STATUS_RU.get(row['status'], row['status'])}",
            show_alert=True,
        )
        return

    await db.set_access(user_id, status, call.from_user.id)

    try:
        if mode == "reject":
            await bot.send_message(user_id, texts.ACCESS_USER_REJECTED)
        elif mode == "percent":
            # The worker keeps the panel, but his logs now land on the admins:
            # the split is announced before anything is built.
            await bot.send_message(user_id, texts.ACCESS_USER_PERCENT)
            await panel.send(bot, db, settings, user_id, user_id)
        else:
            # The door opens with the panel already in the chat: no "press /start"
            # round trip after a "yes".
            await panel.send(bot, db, settings, user_id, user_id)
    except TelegramBadRequest:
        # Only a user who blocked the bot fails here; the decision still stands.
        await notify_admins(
            bot, settings, texts.ACCESS_UNREACHABLE.format(who=_handle(row))
        )

    await ui.show(
        call.message,
        texts.ACCESS_CARD_DECIDED.format(
            who=_handle(row),
            status=label,
            admin=call.from_user.id,
        ),
        keyboards.decision(int(row["user_id"]), decided=True),
    )
    await call.answer(texts.ACCESS_DECIDED)


def _parse_id(data: str, prefix: str) -> int | None:
    try:
        return int(data[len(prefix):])
    except (ValueError, TypeError):
        return None
