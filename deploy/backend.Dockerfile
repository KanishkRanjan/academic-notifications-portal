FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir uv==0.13.6
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY backend ./backend
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN useradd --create-home --uid 10001 portal && mkdir -p /app/.runtime/tmp /app/.runtime/private /app/.runtime/static /app/.runtime/mail && chown -R portal:portal /app
USER portal
EXPOSE 8100
CMD ["gunicorn", "--chdir", "backend", "config.wsgi:application", "--bind", "0.0.0.0:8100", "--workers", "2", "--timeout", "90"]
