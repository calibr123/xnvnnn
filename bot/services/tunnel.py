from __future__ import annotations

import asyncio
import re
import stat
import sys
from pathlib import Path

# Quick tunnel from cloudflared: free, no account, prints its public URL on
# stderr. The URL lives only while the process lives, so the panel rebuilds
# payloads with whatever URL is current at build time.
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

BINARY = "cloudflared.exe" if sys.platform == "win32" else "cloudflared"
DOWNLOAD = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    + (
        "cloudflared-windows-amd64.exe"
        if sys.platform == "win32"
        else "cloudflared-linux-amd64"
    )
)

_state: dict = {"url": "", "process": None}


def current_url() -> str:
    """The live tunnel URL, or "" when the tunnel is not running."""
    process = _state["process"]
    if process is not None and process.returncode is None:
        return _state["url"]
    return ""


async def _ensure_binary(path: Path) -> None:
    if path.exists():
        return

    import urllib.request

    partial = path.with_name(path.name + ".part")

    def _fetch() -> None:
        urllib.request.urlretrieve(DOWNLOAD, partial)
        partial.chmod(partial.stat().st_mode | stat.S_IEXEC)
        partial.replace(path)

    await asyncio.to_thread(_fetch)


async def start(work_dir: Path, port: int) -> str:
    """Starts the quick tunnel and returns its public URL.

    Raises RuntimeError with a readable reason when it cannot come up.
    """
    process = _state["process"]
    if process is not None and process.returncode is None and _state["url"]:
        return _state["url"]

    binary = work_dir / BINARY
    try:
        await _ensure_binary(binary)
    except Exception as exc:  # noqa: BLE001 - any download failure is the same story
        raise RuntimeError(f"не удалось скачать cloudflared: {exc}") from exc

    process = await asyncio.create_subprocess_exec(
        str(binary),
        "tunnel",
        "--url",
        f"http://127.0.0.1:{port}",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    _state["process"] = process
    _state["url"] = ""

    loop = asyncio.get_running_loop()
    deadline = loop.time() + 60
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            process.kill()
            raise RuntimeError("cloudflared не выдал URL за минуту")
        try:
            line = await asyncio.wait_for(process.stderr.readline(), timeout=remaining)
        except asyncio.TimeoutError:
            process.kill()
            raise RuntimeError("cloudflared не выдал URL за минуту") from None
        if not line:
            raise RuntimeError(
                "cloudflared завершился без URL - сеть контейнера не пускает Cloudflare"
            )
        match = URL_RE.search(line.decode(errors="ignore"))
        if match:
            _state["url"] = match.group(0)
            return _state["url"]
