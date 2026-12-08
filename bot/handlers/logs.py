from __future__ import annotations

import html
import logging
import re
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, FSInputFile

from bot import keyboards, texts, ui
from bot.config import Settings
from bot.db import Database
from bot.services.builder import human_size
from bot.services.server import (
    extract_report,
    part_label,
    split_archive,
    synthesize_report,
)

router = Router(name="logs")
log = logging.getLogger("panel.logs")

ICONS = {"start": "🚀", "upload": "📦", "merge": "🧩"}

# The collector stores "<summary> | <zip> | <txt>" in logs.text; those names are
# the only handle the panel has to files on disk after a restart.
FILE_RE = re.compile(r"\d{8}_\d{6}_[0-9A-Za-zА-Яа-яЁё_-]+\.(?:zip|txt)")


def _time(ts: int) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%m-%d %H:%M")


def _existing(row, uploads_dir: Path) -> list[str]:
    """Files this log points at that still exist, digest first.

    The digest may have been created after the log row was written (old
    payloads), so the sibling `<zip>.txt` is probed even when logs.text
    never mentioned it.
    """
    if not row["text"]:
        return []
    names: list[str] = []
    for name in FILE_RE.findall(row["text"]):
        if name in names:
            continue
        if not (uploads_dir / name).is_file():
            continue
        names.append(name)
        if name.lower().endswith(".zip"):
            digest = name[:-4] + ".txt"
            if digest not in names and (uploads_dir / digest).is_file():
                names.append(digest)
    names.sort(key=lambda n: n.lower().endswith(".txt"))  # archive first, digest after
    return names


def _archive(row, uploads_dir: Path) -> Path | None:
    for name in _existing(row, uploads_dir):
        if name.lower().endswith(".zip"):
            return uploads_dir / name
    return None


def _header(row) -> str:
    return (
        "ollie digest (сгенерирован панелью)\n"
        f"build: {row['build_id'] or ''}\n"
        f"label: {row['event']}\n"
        f"host:  {row['host'] or ''}\n"
        f"user:  {row['user'] or ''}\n"
        f"time:  {_time(row['ts'])}"
    )


def _ensure_digest(row, uploads_dir: Path) -> Path | None:
    """Returns the digest for this log, building one from the archive if needed.

    Payloads built before the digest existed ship a bare zip; the panel writes
    the .txt on first request so old logs answer the same way as new ones.
    """
    for name in _existing(row, uploads_dir):
        if name.lower().endswith(".txt"):
            return uploads_dir / name

    archive = _archive(row, uploads_dir)
    if archive is None:
        return None

    target = archive.with_suffix(".txt")
    found = extract_report(archive, target)
    if found is not None:
        return found
    return synthesize_report(archive, target, _header(row))


@router.callback_query(F.data == "menu:logs")
async def show_logs(call: CallbackQuery, db: Database, settings: Settings) -> None:
    rows = await db.recent_logs(call.from_user.id, 20)
    if not rows:
        await ui.show(call.message, texts.LOGS_EMPTY, keyboards.back_menu())
        await call.answer()
        return

    chunks = [texts.LOGS_HEAD]
    entries: list[dict] = []

    for row in rows:
        icon = ICONS.get(row["event"], "•")
        chunks.append(
            texts.LOG_LINE.format(
                icon=icon,
                event=row["event"],
                host=row["host"] or "—",
                user=row["user"] or "—",
                time=_time(row["ts"]),
            )
        )
        if row["text"]:
            chunks.append(
                texts.LOG_DETAIL.format(text=html.escape(str(row["text"])[:120]))
            )

        archive = _archive(row, settings.uploads_dir)
        if archive is None:
            continue

        try:
            size = human_size(archive.stat().st_size)
        except OSError:
            size = "—"

        entries.append(
            {
                "id": row["id"],
                "host": row["host"],
                "size": size,
                # The digest is built on demand for old archives, so the button
                # is always available while the zip is still on disk.
                "has_txt": True,
            }
        )

    markup = keyboards.logs_menu(entries) if entries else keyboards.back_menu()
    await ui.show(call.message, "".join(chunks), markup)
    await call.answer()


@router.callback_query(F.data.startswith("log:zip:"))
async def send_log_archive(call: CallbackQuery, db: Database, settings: Settings) -> None:
    row = await _row_from(call, db, "log:zip:")
    if row is None:
        return

    archive = _archive(row, settings.uploads_dir)
    if archive is None:
        await call.answer(texts.LOG_ARCHIVE_GONE, show_alert=True)
        return

    await _send(call, archive, row, _limit(settings))


@router.callback_query(F.data.startswith("log:txt:"))
async def send_log_digest(call: CallbackQuery, db: Database, settings: Settings) -> None:
    row = await _row_from(call, db, "log:txt:")
    if row is None:
        return

    try:
        digest = _ensure_digest(row, settings.uploads_dir)
    except Exception as exc:  # noqa: BLE001 - a broken archive answers, not crashes
        await call.answer(
            texts.LOG_DIGEST_FAILED.format(error=str(exc)[:120]), show_alert=True
        )
        return

    if digest is None:
        await call.answer(texts.LOG_ARCHIVE_GONE, show_alert=True)
        return

    await _send(call, digest, row, _limit(settings))


async def _row_from(call: CallbackQuery, db: Database, prefix: str):
    try:
        log_id = int(call.data[len(prefix):])
    except (ValueError, TypeError):
        await call.answer(texts.LOG_STALE, show_alert=True)
        return None

    row = await db.get_log(log_id)
    if row is None or int(row["owner"]) != call.from_user.id:
        await call.answer(texts.LOG_NOT_FOUND, show_alert=True)
        return None
    return row


PART_RE = re.compile(r"\.part(\d+)(?:\.[A-Za-z0-9_+-]+)?\.zip$")


def _limit(settings: Settings) -> int:
    """Bytes one document may take on the transport this bot is wired to."""
    return max(1, settings.upload_limit_mb) * 1024 * 1024


def _parts_for(path: Path, limit: int) -> list[Path]:
    """Cuts an archive that exceeds the Bot API cap, reusing earlier parts."""
    if path.suffix.lower() != ".zip":
        return [path]  # a digest is never re-cut; a fake zip would not open
    try:
        if path.stat().st_size <= limit:
            return [path]
    except OSError:
        return []

    cached = [p for p in path.parent.glob(f"{path.stem}.part*.zip") if PART_RE.search(p.name)]
    if cached:
        return sorted(cached, key=lambda p: int(PART_RE.search(p.name).group(1)))
    return split_archive(path, limit)


async def _send(call: CallbackQuery, path: Path, row, limit: int) -> None:
    parts = _parts_for(path, limit)
    if not parts:
        await call.answer(texts.LOG_ARCHIVE_GONE, show_alert=True)
        return

    delivered = 0
    for index, part in enumerate(parts):
        try:
            size = human_size(part.stat().st_size)
        except OSError:
            size = "—"

        caption = f"<code>{part.name}</code> · {size} · {row['host'] or '—'}"
        if len(parts) > 1:
            note = f"часть {index + 1}/{len(parts)}"
            label = part_label(part)
            if label:
                note += f" · {label}"
            caption += f"\n📦 {note}"

        try:
            await call.message.answer_document(
                FSInputFile(part, filename=part.name),
                caption=caption,
            )
            delivered += 1
        except Exception as exc:  # noqa: BLE001 - one part failing must not hide the rest
            await call.answer(
                texts.LOG_PART_FAILED.format(name=part.name, error=str(exc)[:110]),
                show_alert=True,
            )

    if delivered:
        await call.answer(texts.LOG_SENT)


# Percent logs ------------------------------------------------------------


def _admin_handle(user) -> str:
    if getattr(user, "username", None):
        return f"@{user.username}"
    name = getattr(user, "full_name", None) or str(getattr(user, "id", ""))
    return html.escape(name)


@router.callback_query(F.data.startswith("plog:take:"))
async def take_percent_log(
    call: CallbackQuery, db: Database, bot: Bot, is_admin: bool
) -> None:
    """Claims a percent log and tells its worker the log is being cashed out.

    Claiming is a single conditional UPDATE in the database, so when three
    admins all press the same card the first one wins and the rest get an
    "already taken" alert instead of a duplicate promise to the worker.
    """
    if not is_admin:
        await call.answer(texts.LOG_TAKEN_ADMIN_ONLY, show_alert=True)
        return

    try:
        log_id = int(call.data[len("plog:take:"):])
    except (ValueError, TypeError):
        await call.answer(texts.LOG_STALE, show_alert=True)
        return

    row = await db.get_log(log_id)
    if row is None:
        await call.answer(texts.LOG_TAKEN_MISSING, show_alert=True)
        return
    if not int(row["percent"] or 0):
        await call.answer(texts.LOG_TAKEN_NOT_PERCENT, show_alert=True)
        return

    taken = await db.take_log(log_id, call.from_user.id)
    if taken is None:
        current = await db.get_log(log_id)
        who = current["taken_by"] if current else 0
        await call.answer(
            texts.LOG_TAKEN_ALREADY.format(admin=str(who)),
            show_alert=True,
        )
        return

    handle = _admin_handle(call.from_user)
    worker = int(taken["worker"] or 0)
    if worker:
        try:
            await bot.send_message(
                worker, texts.WORKER_LOG_TAKEN.format(admin=html.escape(handle))
            )
        except TelegramBadRequest:
            # A worker who blocked the bot keeps the log; only the ping is lost.
            log.warning("worker %s unreachable for log %s", worker, log_id)

    await ui.show(
        call.message,
        texts.LOG_TAKEN_HEAD.format(admin=html.escape(handle), time=_time(int(taken["ts"]))),
        keyboards.clean_markup(),
    )
    await call.answer(texts.LOG_TAKEN_DONE)
