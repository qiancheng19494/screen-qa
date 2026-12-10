#!/bin/bash
# 授权 key 平滑轮换：阶段 1（只部署双 key 代码，仍用 old 签发）
# 用法：sudo bash server/rotate-deploy.sh
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
cd "$ROOT"

if [ ! -f secrets/new-license_priv.json ]; then
  echo "缺少 secrets/new-license_priv.json（root:600）。先生成/上传新私钥再运行。" >&2
  exit 1
fi
chmod 600 secrets/new-license_priv.json || true

echo "==> 当前分支与最近提交"
git log --oneline -3 || true

echo "==> 构建并重启（SQA_LICENSE_KEY 默认 old）"
docker compose up -d --build

echo "==> 健康检查"
sleep 2
curl -fsS http://127.0.0.1:8080/api/health && echo
echo -n "keyid: "; curl -fsS http://127.0.0.1:8080/api/license/keyid && echo

cat <<'EOF'

阶段 1 完成：线上仍用 old 签发，新客户端（含两把公钥）照常可用。
下一步：
  1) 发布新版 Windows/macOS 客户端（双公钥）。
  2) 客户端铺开后在 .env 或 compose 里设 SQA_LICENSE_KEY=new，再 `docker compose up -d`。
  3) 用 /api/license/keyid 确认 kid=new。
回滚：SQA_LICENSE_KEY=old docker compose up -d
EOF
