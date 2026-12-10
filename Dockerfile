FROM node:22-alpine AS web
WORKDIR /src/frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
COPY data/cards.json /src/data/cards.json
RUN npm run build
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --timeout 120 --retries 8 -i https://mirrors.aliyun.com/pypi/simple -r requirements.txt
COPY app app
COPY scripts/recover-interrupted-generations.py scripts/recover-interrupted-generations.py
# Versioned public editorial content, including localized articles and policies.
COPY data data
COPY assets assets
COPY mcp mcp
COPY skill skill
COPY static static
COPY --from=web /src/frontend/dist frontend/dist
COPY frontend/src/site-chrome.json frontend/src/pricing-copy.json frontend/src/
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
EXPOSE 8011
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8011","--proxy-headers"]
