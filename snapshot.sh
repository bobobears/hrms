#!/usr/bin/env bash
# snapshot.sh — HRMS 状态快照
#
# 用法:
#   ./snapshot.sh                         # 自动快照（带时间戳）
#   ./snapshot.sh "加字段: 组织归属"      # 带描述
#   ./snapshot.sh list                    # 查看历史快照
#   ./snapshot.sh show <标签>             # 查看快照详情
#
# 效果:
#   1. 备份 hrms.db → snapshots/YYYYMMDD_HHMMSS_描述/hrms.db
#   2. 代码 + 模板 + 脚本 → git commit
#   3. 打标签方便回溯

set -e
cd "$(dirname "$0")"

SNAPSHOT_DIR="snapshots"
REPO_ROOT="$(pwd)"

# ── 显示帮助 ──
usage() {
    sed -n '/^# 用法:/,/^$/p' "$0" | head -n -1
    echo ""
    echo "现有快照:"
    git tag -l 'snapshot-*' --sort=-creatordate | head -20
    exit 0
}

# ── list: 列出快照 ──
if [ "$1" = "list" ]; then
    echo "═══════════════ HRMS 快照历史 ═══════════════"
    git tag -l 'snapshot-*' --sort=-creatordate | while IFS= read -r tag; do
        date_str=$(git log -1 --format="%ci" "$tag" 2>/dev/null | cut -d' ' -f1-2)
        msg=$(git tag -l --format="%(contents:lines=1)" "$tag" 2>/dev/null)
        printf "  %-30s %s  %s\n" "$tag" "$date_str" "$msg"
    done
    echo "═══════════════════════════════════════════════"
    echo ""
    echo "快照目录: $(ls -d "$SNAPSHOT_DIR"/2* 2>/dev/null | wc -l) 个备份"
    exit 0
fi

# ── show: 查看快照详情 ──
if [ "$1" = "show" ]; then
    [ -z "$2" ] && { echo "用法: $0 show <标签名>"; exit 1; }
    git show --stat "$2" 2>/dev/null || echo "❌ 标签 '$2' 不存在"
    exit 0
fi

# ── help ──
if [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
    usage
fi

# ── 检查状态 ──
if [ ! -d .git ]; then
    echo "❌ 不是 Git 仓库，请先执行: git init"
    exit 1
fi

# ── 1. 备份数据库 ──
TIMESTAMP=$(date '+%Y%m%d_%H%M%S')
SEQUENCE=$(git tag -l 'snapshot-*' --sort=-creatordate | head -1 | grep -oP 's\d+' || echo "s00")
NEXT_SEQ=$(echo "$SEQUENCE" | sed 's/s0*//' | awk '{printf "s%02d", $1+1}')
TAG_NAME="snapshot-${TIMESTAMP}-${NEXT_SEQ}"
DESCRIPTION="${*:-自动快照}"

echo "📸 HRMS 快照: $DESCRIPTION"
echo "═══════════════════════════════════════"

# 创建快照目录
BACKUP_PATH="${SNAPSHOT_DIR}/${TIMESTAMP}"
mkdir -p "$BACKUP_PATH"

# 确保 snapshots 目录本身被 Git 跟踪（放一个占位文件）
if [ ! -f "${SNAPSHOT_DIR}/.gitkeep" ]; then
    touch "${SNAPSHOT_DIR}/.gitkeep"
fi

# 备份数据库（如果存在）
if [ -f db/hrms.db ]; then
    cp db/hrms.db "${BACKUP_PATH}/hrms.db"
    DB_SIZE=$(ls -lh db/hrms.db | awk '{print $5}')
    echo "  ✅ 数据库备份: ${BACKUP_PATH}/hrms.db (${DB_SIZE})"
else
    echo "  ⚠️ 数据库文件不存在，跳过"
fi

# 快照目录本身可被 git 跟踪，但只跟踪目录结构
# 数据库备份文件默认不跟踪（用户可手动 cp 到其他地方）

# ── 2. Git 提交 ──
echo ""
echo "  提交代码变更..."

# 先检查是否有变更
GIT_CHANGES=$(git status --porcelain 2>/dev/null | grep -v "^?? ${SNAPSHOT_DIR}/" | grep -v "^?? db/hrms.db" || true)
if [ -z "$GIT_CHANGES" ]; then
    echo "  ℹ️  代码无变更，仅打标签"
else
    git add -A
    # 检查是否有 staged 变更（排除 snapshot dir 和 db 本身）
    STAGED=$(git diff --cached --stat 2>/dev/null | tail -1 || true)
    if [ -n "$STAGED" ]; then
        git commit -m "📸 ${DESCRIPTION}" --allow-empty
        echo "  ✅ 提交: $(git rev-parse --short HEAD)"
    fi
fi

# ── 3. 打标签 ──
git tag -f "$TAG_NAME" -m "$DESCRIPTION"
echo "  🏷️  标签: ${TAG_NAME}"

echo ""
echo "✨ 快照完成"
echo "  回溯命令: git checkout tags/${TAG_NAME}"
echo "  恢复数据库: cp ${BACKUP_PATH}/hrms.db db/hrms.db"
echo "═══════════════════════════════════════"
