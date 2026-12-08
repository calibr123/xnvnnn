from __future__ import annotations

from io import BytesIO

# Telegram's sendPhoto rejects images whose sides exceed these bounds; a phone
# screenshot or a 4K wallpaper lands outside them, so everything is normalised
# to a plain RGB JPEG before it is stored as the panel banner.
MAX_SIDE = 1280
MAX_RATIO = 19.0  # Bot API refuses photos wider or taller than 20:1


class BannerError(RuntimeError):
    pass


def prepare_banner(raw: bytes) -> bytes:
    """Turns any uploaded image into a JPEG the Bot API will accept.

    Transparency is flattened onto white, the long side is capped at MAX_SIDE
    and a panorama is cropped to MAX_RATIO so `answer_photo` cannot answer with
    IMAGE_PROCESS_FAILED later.
    """
    from PIL import Image

    if not raw:
        raise BannerError("пустой файл")

    try:
        image = Image.open(BytesIO(raw))
        image.load()
    except Exception as exc:  # noqa: BLE001 - any decoder failure is a bad upload
        raise BannerError(f"не удалось прочитать картинку: {exc}") from exc

    if image.width < 1 or image.height < 1:
        raise BannerError("картинка пустая")

    if image.mode in ("RGBA", "LA", "P", "PA"):
        image = image.convert("RGBA")
        canvas = Image.new("RGB", image.size, (255, 255, 255))
        canvas.paste(image, mask=image.getchannel("A"))
        image = canvas
    else:
        image = image.convert("RGB")

    image.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)

    width, height = image.size
    if width / height > MAX_RATIO:
        image = image.crop((0, 0, max(1, int(height * MAX_RATIO)), height))
    elif height / width > MAX_RATIO:
        image = image.crop((0, 0, width, max(1, int(width * MAX_RATIO))))

    out = BytesIO()
    try:
        image.save(out, format="JPEG", quality=90, optimize=True)
    except Exception as exc:  # noqa: BLE001
        raise BannerError(f"не удалось собрать баннер: {exc}") from exc
    return out.getvalue()
