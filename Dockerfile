# ---- 前端构建 ----
FROM node:20-alpine AS fe
WORKDIR /fe
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 运行镜像 ----
FROM python:3.12-slim
ENV TZ=Asia/Shanghai PYTHONUNBUFFERED=1 AR_DATA_DIR=/app/data
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
# 镜像内 api.py 位于 /app/app/api.py → parents[2] = / → 前端放 /frontend/dist
COPY --from=fe /fe/dist /frontend/dist
VOLUME /app/data
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
