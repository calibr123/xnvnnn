from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _load_env(path: Path) -> None:
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Settings:
    bot_token: str
    admin_ids: tuple[int, ...]
    db_path: Path
    work_dir: Path
    builds_dir: Path
    uploads_dir: Path
    assets_dir: Path
    grabber_exe: Path
    stub_exe: Path
    c2_public_url: str
    server_host: str
    server_port: int
    api_secret: str
    # A local Bot API server (telegram-bot-api --local) lifts the 50 MB
    # sendDocument ceiling to 2 GB, so one archive always fits.
    bot_api_base: str = ""
    upload_limit_mb: int = 45
    # Closed by default: a stranger lands on the join-request screen and waits
    # for an admin. OPEN_ACCESS=1 lets everyone in, for a solo install.
    open_access: bool = False

    @property
    def is_admin_configured(self) -> bool:
        return bool(self.admin_ids)


def load_settings(base_dir: Path | None = None) -> Settings:
    root = base_dir or Path(__file__).resolve().parent.parent
    _load_env(root / ".env")

    work_dir = Path(os.environ.get("WORK_DIR", root / "data")).expanduser()
    if not work_dir.is_absolute():
        work_dir = (root / work_dir).resolve()

    builds_dir = work_dir / "builds"
    uploads_dir = work_dir / "uploads"
    assets_dir = work_dir / "assets"
    for directory in (work_dir, builds_dir, uploads_dir, assets_dir):
        directory.mkdir(parents=True, exist_ok=True)

    admin_raw = os.environ.get("ADMIN_IDS", "")
    admin_ids = tuple(
        int(item) for item in admin_raw.replace(" ", "").split(",") if item.strip().isdigit()
    )

    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("BOT_TOKEN is not set — fill .env first")

    secret = os.environ.get("API_SECRET", "").strip()
    if len(secret) < 16:
        raise SystemExit("API_SECRET must be at least 16 characters")

    def resolve(name: str, default: str) -> Path:
        value = Path(os.environ.get(name, default)).expanduser()
        return value if value.is_absolute() else (root / value).resolve()

    # A local Bot API server accepts documents up to 2 GB; the cloud one stops
    # at 50 MB. The limit below decides whether an archive ships whole or gets
    # cut, so it follows whichever server the session talks to.
    bot_api_base = os.environ.get("BOT_API_BASE", "").strip().rstrip("/")
    default_limit = 1900 if bot_api_base else 45
    raw_limit = os.environ.get("UPLOAD_LIMIT_MB", "").strip()
    upload_limit_mb = int(raw_limit) if raw_limit.isdigit() else default_limit

    return Settings(
        bot_token=token,
        admin_ids=admin_ids,
        db_path=work_dir / "panel.db",
        work_dir=work_dir,
        builds_dir=builds_dir,
        uploads_dir=uploads_dir,
        assets_dir=assets_dir,
        grabber_exe=resolve("GRABBER_EXE", "../stealer/build/Release/grabber.exe"),
        stub_exe=resolve("STUB_EXE", "./stub/build/Release/stub.exe"),
        c2_public_url=os.environ.get("C2_PUBLIC_URL", "").rstrip("/"),
        server_host=os.environ.get("SERVER_HOST", "0.0.0.0"),
        # Hosted platforms inject PORT and route to it; SERVER_PORT stays the
        # local override so start.ps1 keeps using 8080.
        server_port=int(
            os.environ.get("SERVER_PORT") or os.environ.get("PORT") or "8080"
        ),
        api_secret=secret,
        bot_api_base=bot_api_base,
        upload_limit_mb=upload_limit_mb,
        open_access=os.environ.get("OPEN_ACCESS", "").strip().lower()
        in ("1", "true", "yes", "on"),
    )
