FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    IGP_HOST=0.0.0.0 IGP_DATA=/data PYTHONPATH=/app/src

LABEL org.opencontainers.image.title="igpsport-mcp"

WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir --require-hashes -r requirements.lock
COPY src ./src
# A restrictive umask on the host must not make the code unreadable to the service user.
RUN chmod -R a+rX /app/src

RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin igp \
    && mkdir /data && chown igp:igp /data && chmod 700 /data
USER 10001
VOLUME /data
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)"]

CMD ["python", "-m", "igpsport_mcp", "serve"]
