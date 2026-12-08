# One image for both ECS tasks: the demo service (default CMD) and the copilot (command override).
FROM python:3.11-slim
WORKDIR /app
COPY pyproject.toml README.md ./
COPY rootsense rootsense
COPY demo_service demo_service
COPY chaos chaos
RUN pip install --no-cache-dir ".[bedrock,aws]"
COPY skills skills
COPY data data
ENV DEMO_STDOUT=1 PYTHONUNBUFFERED=1
EXPOSE 8080
CMD ["uvicorn", "demo_service.app:app", "--host", "0.0.0.0", "--port", "8080"]
