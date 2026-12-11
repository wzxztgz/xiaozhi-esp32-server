#!/usr/bin/env bash
# 构建带 Markdown 切片修复的 RAGFlow 0.22 镜像。
# 可用 RAGFLOW_IMAGE 指定基础镜像，RAGFLOW_OUTPUT_IMAGE 指定输出标签。
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAGFLOW_IMAGE="${RAGFLOW_IMAGE:-infiniflow/ragflow:v0.22.0}"
RAGFLOW_OUTPUT_IMAGE="${RAGFLOW_OUTPUT_IMAGE:-xiaozhi-ragflow:markdown-v0.22.0}"

docker build \
  --build-arg "RAGFLOW_IMAGE=${RAGFLOW_IMAGE}" \
  --tag "${RAGFLOW_OUTPUT_IMAGE}" \
  "${ROOT_DIR}/main/xiaozhi-server/ragflow"

printf '已构建镜像 %s\n' "${RAGFLOW_OUTPUT_IMAGE}"

cat <<'EOF'

使用本仓库的 Compose 时，可在仓库根目录执行以下命令启动或更新 RAGFlow：
cd main/xiaozhi-server
docker compose -f docker-compose.local.yml --profile ragflow up -d --build ragflow
EOF
