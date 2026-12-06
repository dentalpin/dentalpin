# syntax=docker/dockerfile:1
# Pinned by digest (#356): a tagged release rebuilds on exactly this base.
# Refresh deliberately (docker manifest inspect python:3.11-slim), not
# implicitly on every build.
FROM python:3.11-slim@sha256:9534e5a8e315485d4061ed659af0fd78a284c015f9b73661b41d6bab25604534

# uv (pinned) resolves from the committed lockfile — two builds of the
# same commit install byte-identical dependency sets.
COPY --from=ghcr.io/astral-sh/uv:0.12.9 /uv /uvx /bin/

WORKDIR /app

# Install system dependencies (including WeasyPrint requirements for PDF generation)
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    postgresql-client \
    libcairo2 \
    libpango-1.0-0 \
    libpangocairo-1.0-0 \
    libgdk-pixbuf-2.0-0 \
    libffi-dev \
    shared-mime-info \
    fonts-noto-core \
    && rm -rf /var/lib/apt/lists/*

# The PDFs use the Simplified Chinese sans family. Install its regular OTF
# instead of Debian's full pan-CJK collection; pin both files and keep the OFL.
ADD --chmod=644 --checksum=sha256:2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b \
    https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf \
    /usr/local/share/fonts/noto/NotoSansCJKsc-Regular.otf
ADD --chmod=644 --checksum=sha256:6a73f9541c2de74158c0e7cf6b0a58ef774f5a780bf191f2d7ec9cc53efe2bf2 \
    https://raw.githubusercontent.com/notofonts/noto-cjk/f8d157532fbfaeda587e826d4cd5b21a49186f7c/Sans/LICENSE \
    /usr/share/doc/noto-cjk-sc/LICENSE

# Install Python dependencies from the lockfile (#356). The venv lives
# outside /app so a dev bind-mount of ./backend can't shadow it.
# --frozen: fail instead of silently re-resolving when uv.lock is stale.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    PATH="/opt/venv/bin:$PATH"
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy application code, then install the project itself on top of the
# already-cached dependency layer.
COPY . .
RUN uv sync --frozen --no-dev

# Seed pip into the venv (#571). uv seeds no pip and ensurepip is absent
# from the slim base, so without this any in-container `pip install`
# lands in the system python, invisible to the /opt/venv interpreter
# that runs the app and the tests. Pinned like the uv binary above;
# refresh deliberately. Must run before USER appuser (writes /opt/venv).
RUN uv pip install --python /opt/venv/bin/python "pip==26.2.1"

# Create non-root user and storage directory
RUN useradd -m -u 1000 appuser \
    && mkdir -p /app/storage \
    && chmod +x /app/docker-entrypoint.sh \
    && chown -R appuser:appuser /app
RUN chmod 755 /usr/local/share/fonts/noto /usr/share/doc/noto-cjk-sc \
    && fc-cache -f
USER appuser

# Expose port
EXPOSE 8000

ENTRYPOINT ["/app/docker-entrypoint.sh"]
# No --forwarded-allow-ips flag on purpose (#623). Without it uvicorn
# reads $FORWARDED_ALLOW_IPS, so the trusted-proxy set is deployment
# configuration instead of a baked-in "*". With "*" uvicorn takes the
# LEFTMOST X-Forwarded-For entry, which the client writes, so anyone who
# can reach this port picks their own rate-limit bucket and audit IP.
# uvicorn's own fallback is "127.0.0.1,::1"; every compose file here sets
# a value that also covers the proxy container's network.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
