FROM python:3.12-alpine@sha256:cacea6413405af7efdaae645a67f890109dc8a3b5f138162491a2e56e87306a8

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PHOTO_RENTAL_DB=/data/photo-rental.sqlite3
WORKDIR /app
RUN addgroup -S -g 10001 rental && adduser -S -D -H -u 10001 -G rental rental && install -d -o rental -g rental /data
COPY requirements.txt .
RUN python -m pip install --no-cache-dir --disable-pip-version-check -r requirements.txt \
    && python -m pip uninstall --yes pip
COPY app.py .
COPY rental/ rental/
USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
