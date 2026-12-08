# Panel host image: the aiogram panel plus its collector endpoint.
# The repository is filled by hand through the GitHub web UI, which drops folder
# structure on a drag-and-drop, so the image does not trust the layout: it finds
# the package (or rebuilds bot/ from a flat upload) before the container starts.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY . .

# requirements.txt may arrive at the root or inside the uploaded folder.
RUN set -eu; \
    req=$(find /app -maxdepth 3 -type f -name requirements.txt | head -n1); \
    if [ -z "$req" ]; then \
        echo "requirements.txt not found"; find /app -maxdepth 2 | head -n 40; exit 1; \
    fi; \
    echo "installing from $req"; \
    python -m pip install --no-cache-dir -r "$req"

# Normalise the tree so `python -m bot` always resolves:
#   1. bot/__main__.py already at the root      -> nothing to do
#   2. package nested somewhere (x/bot/...)     -> hoist x/* into /app
#   3. flat upload, folders lost                -> rebuild bot/{,handlers,services}
RUN set -eu; \
    if [ -f /app/bot/__main__.py ]; then echo "layout: bot/ present"; exit 0; fi; \
    nested=$(find /app -type f -path '*/bot/__main__.py' | grep -v '^/app/bot/' | head -n1 || true); \
    if [ -n "${nested:-}" ]; then \
        src=$(dirname "$(dirname "$nested")"); \
        echo "layout: hoisting $src"; \
        find "$src" -mindepth 1 -maxdepth 1 -exec mv {} /app/ \; ; \
        exit 0; \
    fi; \
    panel=$(find /app -maxdepth 4 -type f -name 'panel.py' | head -n1 || true); \
    if [ -n "${panel:-}" ] && [ -f "$(dirname "$panel")/config.py" ]; then \
        src=$(dirname "$panel"); \
        echo "layout: flat upload in $src, rebuilding bot/"; \
        mkdir -p "$src/bot/handlers" "$src/bot/services"; \
        for f in __init__ __main__ config db keyboards middleware panel texts ui; do \
            if [ -f "$src/$f.py" ]; then mv "$src/$f.py" "$src/bot/"; fi; \
        done; \
        for f in access branding build fallback logs merge start; do \
            if [ -f "$src/$f.py" ]; then mv "$src/$f.py" "$src/bot/handlers/"; fi; \
        done; \
        for f in banner binder builder icon server; do \
            if [ -f "$src/$f.py" ]; then mv "$src/$f.py" "$src/bot/services/"; fi; \
        done; \
        : > "$src/bot/handlers/__init__.py"; \
        : > "$src/bot/services/__init__.py"; \
        if [ "$src" != "/app" ]; then find "$src" -mindepth 1 -maxdepth 1 -exec mv {} /app/ \; ; fi; \
        ls /app/bot; exit 0; \
    fi; \
    echo "layout: cannot find the panel sources"; find /app -maxdepth 2 -type f -name '*.py' | head -n 40; exit 1

# Create required data directories and grant write permissions before VOLUME
RUN mkdir -p /app/data/builds /app/data/uploads /app/data/assets && chmod -R 777 /app/data

# data/ (panel.db, builds, uploads, assets) lives outside the image.
VOLUME ["/app/data"]

# Render and friends inject PORT; the panel binds it when SERVER_PORT is unset.
EXPOSE 10000

CMD ["python", "-m", "bot"]
