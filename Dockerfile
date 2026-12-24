FROM python:3.13-slim
WORKDIR /app
COPY requirements.lock pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.lock
COPY src ./src
RUN pip install --no-cache-dir --no-deps . && useradd --create-home app \
    && mkdir /app/.threadline && chown app:app /app/.threadline
USER app
EXPOSE 8000
CMD ["uvicorn", "threadline.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]

