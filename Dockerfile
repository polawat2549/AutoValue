FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY *.py ./
COPY app/ ./app/
COPY templates/ ./templates/
COPY static/ ./static/
USER 10001:10001
EXPOSE 10000
CMD ["python", "cloud_start.py"]
