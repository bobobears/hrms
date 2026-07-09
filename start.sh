#!/usr/bin/env bash
# HRMS 启动脚本
# 启动人事管理系统 Web 服务，局域网内可通过 http://<本机IP>:8000 访问

set -e

cd "$(dirname "$0")"

echo "📋 HRMS 人事管理系统"
echo "─────────────────"

# 检查虚拟环境
if [ ! -f venv/bin/uvicorn ]; then
    echo "❌ 未检测到虚拟环境，请先运行: python3 -m venv venv && venv/bin/pip install fastapi uvicorn aiosqlite jinja2"
    exit 1
fi

# 检查数据库
if [ ! -f db/hrms.db ]; then
    echo "📦 首次启动，初始化数据库..."
    venv/bin/python db/init_db.py
fi

# 获取本机局域网 IP
HOST_IP=$(hostname -I | awk '{print $1}')
echo "🔗 局域网访问: http://${HOST_IP}:8000"
echo "🔗 本机访问:    http://localhost:8000"
echo ""

# 启动服务
exec venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
