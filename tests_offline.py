"""Feeds real aiogram updates through the routers with a fake bot.

Covers the reported crash (main screen is a photo, `edit_text` fails), the
branding flow (name, bio, avatar upload, reset), the join-request gate end to
end, plus the full build and merge flows, so a handler regression fails here
before it fails in Telegram.
"""

from __future__ import annotations

import asyncio
import io
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageCaption,
    EditMessageText,
    SendDocument,
    SendMessage,
    SendPhoto,
)
from aiogram.types import (
    CallbackQuery,
    Chat,
    Document,
    Message,
    PhotoSize,
    Update,
    User,
)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from bot import handlers  # noqa: E402
from bot.config import Settings  # noqa: E402
from bot.db import APPROVED, PENDING, REJECTED, Database  # noqa: E402
from bot.middleware import AccessMiddleware  # noqa: E402

calls: list[str] = []


class FakeBot(Bot):
    def __init__(self) -> None:
        super().__init__(token="123456789:AAFakeTokenForOfflineDispatcherTestOnly")
        self.payload = b"%PDF-1.4 fake document body" * 32
        self.texts: list[str] = []
        self.sent: list[tuple[int, str]] = []
        self.markups: list = []
        self.delivered_to: list[int] = []

    async def download(self, file, destination=None, **kwargs):  # noqa: ANN001, D401
        payload = self.payload
        if destination is None:
            return io.BytesIO(payload)
        target = Path(destination)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)
        return target

    async def __call__(self, method, request_timeout=None):  # noqa: ANN001, D401
        calls.append(type(method).__name__)
        self.texts.append(
            getattr(method, "text", None) or getattr(method, "caption", None) or ""
        )
        self.markups.append(getattr(method, "reply_markup", None))

        # Mirrors Telegram: editing text on a caption-only message is refused.
        if isinstance(method, EditMessageText):
            raise TelegramBadRequest(
                method=method, message="there is no text in the message to edit"
            )

        if isinstance(method, SendMessage):
            self.sent.append((method.chat_id, method.text or ""))
            self.delivered_to.append(int(method.chat_id))
            return self._message(method.text or "")

        if isinstance(method, (EditMessageCaption,)):
            return self._message(getattr(method, "text", None) or method.caption or "")

        if isinstance(method, AnswerCallbackQuery):
            return True

        if isinstance(method, (SendDocument, SendPhoto)):
            self.delivered_to.append(int(method.chat_id))
            return self._message(method.caption or "")

        return True

    def _message(self, text: str) -> Message:
        message = Message.model_construct(
            message_id=1,
            date=datetime.now(timezone.utc),
            chat=Chat(id=1, type="private"),
            text=text,
        )
        return message.as_(self)


def photo_message(bot: Bot, user_id: int = 1) -> Message:
    message = Message.model_construct(
        message_id=1,
        date=datetime.now(timezone.utc),
        chat=Chat(id=user_id, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="olivia"),
        photo=[PhotoSize(file_id="f", file_unique_id="u", width=100, height=100)],
        caption="<b>Панель управления</b>",
    )
    return message.as_(bot)


def bot_text_message(bot: Bot) -> Message:
    """A message the bot itself sent — the only kind Telegram lets it edit."""
    message = Message.model_construct(
        message_id=8,
        date=datetime.now(timezone.utc),
        chat=Chat(id=1, type="private"),
        from_user=User(id=999, is_bot=True, first_name="panel"),
        text="<b>Логи</b>",
    )
    return message.as_(bot)


def callback(bot: Bot, data: str, message: Message, user_id: int = 1) -> Update:
    query = CallbackQuery.model_construct(
        id="cb1",
        from_user=User(id=user_id, is_bot=False, first_name="olivia"),
        chat_instance="ci",
        message=message,
        data=data,
    )
    return Update.model_construct(update_id=1, callback_query=query.as_(bot))


def text_update(bot: Bot, text: str, user_id: int = 1) -> Update:
    message = Message.model_construct(
        message_id=2,
        date=datetime.now(timezone.utc),
        chat=Chat(id=user_id, type="private"),
        from_user=User(id=user_id, is_bot=False, first_name="olivia"),
        text=text,
    )
    return Update.model_construct(update_id=2, message=message.as_(bot))


def document_update(
    bot: Bot,
    name: str = "invoice.pdf",
    mime: str = "application/pdf",
    size: int = 1024,
) -> Update:
    message = Message.model_construct(
        message_id=3,
        date=datetime.now(timezone.utc),
        chat=Chat(id=1, type="private"),
        from_user=User(id=1, is_bot=False, first_name="olivia"),
        document=Document(
            file_id="doc1",
            file_unique_id="docu1",
            file_name=name,
            mime_type=mime,
            file_size=size,
        ),
    )
    return Update.model_construct(update_id=3, message=message.as_(bot))


def photo_update(bot: Bot, size: int = 4096) -> Update:
    message = Message.model_construct(
        message_id=4,
        date=datetime.now(timezone.utc),
        chat=Chat(id=1, type="private"),
        from_user=User(id=1, is_bot=False, first_name="olivia"),
        photo=[
            PhotoSize(
                file_id="ph1", file_unique_id="phu1", width=64, height=64, file_size=size
            )
        ],
    )
    return Update.model_construct(update_id=4, message=message.as_(bot))


def make_settings(tmp: Path, open_access: bool = False) -> Settings:
    settings = Settings(
        bot_token="123456789:AAFakeTokenForOfflineDispatcherTestOnly",
        admin_ids=(1,),
        db_path=tmp / "d.db",
        work_dir=tmp,
        builds_dir=tmp / "b",
        uploads_dir=tmp / "u",
        assets_dir=tmp / "a",
        grabber_exe=tmp / "g.exe",
        stub_exe=tmp / "s.exe",
        c2_public_url="http://127.0.0.1:8080",
        server_host="127.0.0.1",
        server_port=8099,
        api_secret="k" * 32,
        open_access=open_access,
    )
    for directory in (settings.builds_dir, settings.uploads_dir, settings.assets_dir):
        directory.mkdir(parents=True, exist_ok=True)

    real_grabber = (
        Path(__file__).resolve().parent.parent / "stealer/build/Release/grabber.exe"
    )
    settings.grabber_exe.write_bytes(
        real_grabber.read_bytes() if real_grabber.exists() else b"MZ" + b"\x00" * 4096
    )
    settings.stub_exe.write_bytes(b"MZ" + b"\x11" * 1024)
    return settings


async def run_flow(bot: FakeBot, dp: Dispatcher, db: Database, settings: Settings) -> None:
    async def feed(update: Update) -> None:
        calls.clear()
        try:
            await dp.feed_update(bot, update, db=db, settings=settings)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL {type(exc).__name__}: {exc}")
            raise
        print(f"ok   {calls}")

    panel = photo_message(bot)

    print("-- меню на фото-сообщении --")
    for data in (
        "menu:merge",
        "menu:build",
        "menu:brand",
        "menu:logs",
        "menu:builds",
        "menu:access",
        "menu:main",
    ):
        await feed(callback(bot, data, panel))

    print("-- сборка: имя -> без иконки --")
    await feed(callback(bot, "build:new", panel))
    await feed(text_update(bot, "invoice_2026"))
    await feed(callback(bot, "build:skipicon", panel))

    print("-- сборка: имя -> своя иконка --")
    from PIL import Image

    icon_buffer = io.BytesIO()
    Image.new("RGBA", (256, 256), (30, 140, 220, 255)).save(icon_buffer, format="PNG")
    bot.payload = icon_buffer.getvalue()

    await feed(callback(bot, "build:new", panel))
    await feed(text_update(bot, "crypto_wallet"))
    await feed(document_update(bot, "avatar.png", "image/png"))

    builds = await db.list_builds(1, 5)
    assert builds, "build was not stored"
    print("stored build:", builds[0]["name"], builds[0]["exe_path"])
    assert Path(builds[0]["exe_path"]).exists(), "exe missing on disk"

    print("-- изоляция: у второго пользователя пусто --")
    assert await db.list_builds(2, 5) == [], "builds leaked to another user"
    assert await db.recent_logs(2, 20) == [], "logs leaked to another user"
    stats_two = await db.stats(2)
    assert stats_two == {"builds": 0, "runs": 0, "uploads": 0}, stats_two
    stats_one = await db.stats(1)
    assert stats_one["builds"] >= 1, stats_one

    print("-- склейка: файл -> выбор сборки --")
    await feed(callback(bot, "merge:start", panel))
    await feed(document_update(bot))
    await feed(callback(bot, f"merge:pick:{builds[0]['id']}", panel))

    bound = list(settings.builds_dir.glob("bound_*.exe"))
    print("bound files:", [p.name for p in bound])
    assert bound, "merge produced no file"
    assert any("Склейка готова" in t for t in bot.texts), [
        t for t in bot.texts if "клейка" in t
    ]

    print("-- брендинг: имя, описание, аватар --")
    await feed(callback(bot, "menu:brand", panel))
    await feed(callback(bot, "brand:name", panel))
    await feed(text_update(bot, "Panel <&> Co"))
    assert await db.get_setting("brand_name", "") == "Panel <&> Co"

    await feed(callback(bot, "menu:brand", panel))
    await feed(callback(bot, "brand:bio", panel))
    await feed(text_update(bot, "сборка и логи"))
    assert await db.get_setting("brand_bio", "") == "сборка и логи"

    await feed(callback(bot, "menu:brand", panel))
    await feed(callback(bot, "brand:avatar", panel))

    # A panorama with alpha: normalisation must flatten it and crop the ratio.
    avatar_buffer = io.BytesIO()
    Image.new("RGBA", (2400, 90), (10, 20, 30, 140)).save(avatar_buffer, format="PNG")
    bot.payload = avatar_buffer.getvalue()
    await feed(photo_update(bot))
    assert "SendPhoto" in calls, calls

    avatar = settings.assets_dir / "avatar.jpg"
    assert avatar.is_file(), "avatar was not stored"
    assert avatar.read_bytes()[:2] == b"\xff\xd8", "avatar is not a normalised JPEG"

    print("-- главный экран: баннер вместо текста --")
    await feed(callback(bot, "menu:main", bot_text_message(bot)))
    assert "SendPhoto" in calls, calls
    assert any("&amp;" in text for text in bot.texts), bot.texts

    print("-- брендинг: экран показывает сам баннер --")
    await feed(callback(bot, "menu:brand", bot_text_message(bot)))
    assert "SendPhoto" in calls, calls

    print("-- фото сбрасывается кнопкой --")
    await feed(callback(bot, "brand:reset", bot_text_message(bot)))
    assert not avatar.exists(), "reset left the banner on disk"

    print("-- заявка: stranger закрыт, админ одобряет --")
    stranger_panel = photo_message(bot, user_id=2)
    await feed(text_update(bot, "/start", user_id=2))
    assert await db.access_status(2) is None, "a bare /start must not approve anyone"
    assert not any(call == "SendPhoto" for call in calls), calls

    # The requirement, locked down: one screen, one button, nothing else.
    intro = bot.markups[-1]
    assert intro is not None, "the request screen had no keyboard"
    assert len(intro.inline_keyboard) == 1, intro.inline_keyboard
    assert len(intro.inline_keyboard[0]) == 1, intro.inline_keyboard
    assert intro.inline_keyboard[0][0].text == "📨 Подать заявку"
    assert intro.inline_keyboard[0][0].callback_data == "access:request"

    await feed(callback(bot, "access:request", stranger_panel, user_id=2))
    assert await db.access_status(2) == PENDING, await db.access_status(2)

    # Every admin got a card naming the applicant, with exactly two buttons.
    cards = [
        m
        for m in bot.markups
        if m is not None
        and len(m.inline_keyboard) == 1
        and len(m.inline_keyboard[0]) == 2
        and m.inline_keyboard[0][0].callback_data == "access:approve:2"
    ]
    assert cards, "admins got no approval card"
    assert [b.text for b in cards[-1].inline_keyboard[0]] == ["✅ Принять", "⛔ Отклонить"]
    admin_texts = [text for chat, text in bot.sent if chat == 1]
    assert any("olivia" in text and "2" in text for text in admin_texts), admin_texts
    assert any("tg://user?id=2" in text for text in admin_texts), "no profile link"

    # Pressing the same stale button again must not re-spam the admins.
    before = len(admin_texts)
    await feed(callback(bot, "access:request", stranger_panel, user_id=2))
    assert len([t for c, t in bot.sent if c == 1]) == before, "request re-sent to admins"

    # Strangers cannot reach the panel while the request is pending.
    calls.clear()
    await dp.feed_update(bot, callback(bot, "menu:build", stranger_panel, user_id=2),
                         db=db, settings=settings)
    assert calls == ["AnswerCallbackQuery"], calls

    await feed(callback(bot, "menu:access", panel))
    await feed(callback(bot, "access:card:2", panel))
    bot.delivered_to.clear()
    bot.texts.clear()
    await feed(callback(bot, "access:approve:2", panel))
    assert await db.access_status(2) == APPROVED, await db.access_status(2)
    # Approval must open the door with the panel already in the chat.
    assert 2 in bot.delivered_to, bot.delivered_to
    assert any("сборок" in text for text in bot.texts if text), [
        t[:60] for t in bot.texts if t
    ]

    print("-- одобренный видит панель --")
    await feed(callback(bot, "menu:main", stranger_panel, user_id=2))
    # The screen renders (text or banner) — not silently swallowed.
    assert "AnswerCallbackQuery" in calls, calls
    assert {"SendMessage", "SendPhoto", "EditMessageCaption"} & set(calls), calls
    assert await db.stats(2) == {"builds": 0, "runs": 0, "uploads": 0}

    print("-- отклонение и повторная заявка --")
    await db.request_access(3, "third", "third user")
    bot.delivered_to.clear()
    await feed(callback(bot, "access:reject:3", panel))
    assert await db.access_status(3) == REJECTED
    assert 3 in bot.delivered_to, "rejected user was never told"

    retry_screen = photo_message(bot, user_id=3)
    await feed(callback(bot, "access:request", retry_screen, user_id=3))
    assert await db.access_status(3) == PENDING

    # Pending: reopening the bot shows the wait screen with nothing to press.
    bot.markups.clear()
    await feed(text_update(bot, "/start", user_id=3))
    assert bot.markups and bot.markups[-1] is None, bot.markups
    assert any("рассмотрении" in t for t in bot.texts if t), [
        t[:60] for t in bot.texts if t
    ]
    assert await db.access_status(3) == PENDING

    print("-- брендинг закрыт для не-админа --")
    await feed(callback(bot, "menu:brand", stranger_panel, user_id=2))
    assert "SendPhoto" not in calls, calls

    print("-- логи --")
    await feed(callback(bot, "menu:logs", panel))

    print("-- устаревшая кнопка и случайный текст --")
    await feed(callback(bot, "merge:pick:deadbeef", panel))
    await feed(text_update(bot, "привет"))

    print("-- слишком большой файл в склейке --")
    await feed(callback(bot, "merge:start", panel))
    await feed(
        document_update(bot, "big.iso", "application/octet-stream", 30 * 1024 * 1024)
    )


async def run_open_access(tmp: Path) -> None:
    """The gate itself: OPEN_ACCESS lets a stranger through, closed door does not.

    A second Dispatcher cannot share the module-level routers (aiogram rejects
    re-parenting them), so the middleware is driven directly.
    """
    print("-- OPEN_ACCESS: гейт выключен --")
    settings = make_settings(tmp / "open", open_access=True)
    db = Database(settings.db_path)
    await db.connect()
    bot = FakeBot()

    passed: list[bool] = []

    async def handler(event, data):  # noqa: ANN001
        passed.append(True)
        return "ok"

    try:
        event = text_update(bot, "привет", user_id=9).message
        data: dict = {"event_from_user": event.from_user, "db": db}
        await AccessMiddleware(settings)(handler, event, data)
        assert passed, "open access blocked a stranger"
        assert data["has_access"] is True
        assert await db.access_status(9) is None, "open access must not write rows"

        print("-- закрытый гейт: мимо панели --")
        closed = make_settings(tmp / "closed")
        passed.clear()
        calls.clear()
        event = text_update(bot, "привет", user_id=9).message
        data = {"event_from_user": event.from_user, "db": db}
        await AccessMiddleware(closed)(handler, event, data)
        assert not passed, "closed gate let a stranger through"
        assert data["has_access"] is False
        assert "SendMessage" in calls, calls

        print("-- /start проходит даже без доступа --")
        passed.clear()
        event = text_update(bot, "/start", user_id=9).message
        data = {"event_from_user": event.from_user, "db": db}
        await AccessMiddleware(closed)(handler, event, data)
        assert passed, "/start was blocked — nobody could ever ask"
    finally:
        await db.close()
        await bot.session.close()


async def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    settings = make_settings(tmp)

    db = Database(settings.db_path)
    await db.connect()

    bot = FakeBot()
    dp = Dispatcher(storage=MemoryStorage())
    dp.message.outer_middleware(AccessMiddleware(settings))
    dp.callback_query.outer_middleware(AccessMiddleware(settings))
    for module in (
        handlers.access,
        handlers.start,
        handlers.branding,
        handlers.build,
        handlers.merge,
        handlers.logs,
        handlers.fallback,
    ):
        dp.include_router(module.router)

    try:
        await run_flow(bot, dp, db, settings)
        await run_open_access(tmp)
    finally:
        # aiosqlite's worker thread is not a daemon: without this an assertion
        # failure would leave the process alive forever.
        await db.close()
        await bot.session.close()

    print("all flows ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
