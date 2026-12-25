FROM python:3.13-slim-trixie AS app
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.6
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY backend ./backend
COPY --chmod=755 scripts/clamav-ask ./scripts/clamav-ask
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 portal && mkdir -p /app/.runtime/tmp /app/.runtime/scan /app/.runtime/static /app/.runtime/mail && chown -R portal:portal /app
USER portal
EXPOSE 8100
# Without keep-alive, a refused message ends the connection. Otherwise its rest would be waited for.
CMD ["gunicorn", "--chdir", "backend", "config.wsgi:application", "--bind", "0.0.0.0:8100", "--worker-class", "gthread", "--workers", "2", "--threads", "12", "--keep-alive", "0", "--timeout", "90", "--max-requests", "5000", "--max-requests-jitter", "500", "--worker-tmp-dir", "/dev/shm"]

FROM app AS scanner
USER root
RUN apt-get update && apt-get install -y --no-install-recommends clamav clamav-freshclam && rm -rf /var/lib/apt/lists/* \
    && install -d -o portal -g portal /var/lib/clamav && chown -R portal:portal /var/lib/clamav
# Its own user has to read these, whatever rights the files had where the image was built.
COPY --chmod=755 scripts/clamav-scan scripts/clamav-service /app/scripts/
COPY --chmod=644 deploy/freshclam.conf /app/freshclam.conf
USER portal
