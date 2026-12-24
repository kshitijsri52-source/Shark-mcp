FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY server.py alerts.py funnel_live.py .
ENV PORT=8000
EXPOSE 8000
CMD ["python", "server.py"]
