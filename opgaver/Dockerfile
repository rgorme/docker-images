FROM python:3.15-slim

WORKDIR /app
COPY requirements.txt .
# pip is only needed here; its bundled packages show up as CVEs in the image.
RUN pip install --no-cache-dir -r requirements.txt \
    && pip uninstall -y pip
COPY VERSION ./
COPY opgaver ./opgaver

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Europe/Copenhagen
USER 65534
EXPOSE 8000
CMD ["python", "-m", "opgaver", "serve"]
