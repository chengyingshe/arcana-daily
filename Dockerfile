FROM node:22-alpine AS web
WORKDIR /src
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --timeout 120 --retries 8 -i https://mirrors.aliyun.com/pypi/simple -r requirements.txt
COPY app app
COPY frontend/src/site-chrome.json frontend/src/site-chrome.json
COPY scripts/recover-interrupted-generations.py scripts/recover-interrupted-generations.py
COPY data/cards.json data/cards.json
COPY data/hidden_cards.json data/hidden_cards.json
COPY assets assets
COPY mcp mcp
COPY skill skill
COPY static static
COPY --from=web /src/dist frontend/dist
ENV PYTHONUNBUFFERED=1 DATA_DIR=/data
EXPOSE 8011
CMD ["uvicorn","app.main:app","--host","0.0.0.0","--port","8011","--proxy-headers"]
