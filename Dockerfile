FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
WORKDIR /app

# Explicit copies keep local credentials and generated reports out of the image.
COPY pyproject.toml load_data.py ./
COPY survey_monitor ./survey_monitor
RUN pip install --no-cache-dir . \
    && useradd --create-home --uid 10001 reporter \
    && mkdir -p /app/output /app/config \
    && chown -R reporter:reporter /app/output /app/config
COPY config/settings.example.toml ./config/settings.toml
COPY config/mappings.json config/recipients.example.csv config/virtual_units.example.json ./config/
USER reporter
ENTRYPOINT ["survey-monitor"]
CMD ["--send"]
