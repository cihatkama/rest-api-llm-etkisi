FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir fastapi uvicorn httpx
COPY bench ./bench
ENV BENCH_VARIANT=GD
EXPOSE 8000
CMD ["uvicorn", "bench.app:create_app_from_env", "--factory", "--host", "0.0.0.0", "--port", "8000"]
