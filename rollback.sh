#!/usr/bin/env bash
# rollback.sh — HRMS 状态回溯
#
# 用法:
#   ./rollback.sh list                    # 查看可用快照
#   ./rollback.sh <标签名>                 # 回滚到指定快照
#   ./rollback.sh show <标签名>            # 预览回滚影响
#   ./rollback.sh last                     # 回滚到上一个快照
#
# ⚠️  回滚前会备份当前状态到 rollback_before_ 标签
# ⚠️  此操作不可逆，建议先确认

set -e
cd "$(dirname "$0")"

# ── list ──
if [ "$1" = "list" ]; then
    echo "═══════════ 可用快照 ═══════════"
    git tag -l 'snapshot-*' --sort=-creatordate | while IFS= read -r tag; do
        date_str=$(git log -1 --format="%ci" "$tag" 2>/dev/null | cut -d' ' -f1-2)
        msg=$(git tag -l --format="%(contents:lines=1)" "$tag" 2>/dev/null)
        printf "  %-40s %s  %s\n" "$tag" "$date_str" "$msg"
    done
    echo "═════════════════════════════════"
    exit 0
fi

# ── show（预览） ──
if [ "$1" = "show" ]; then
    [ -z "$2" ] && { echo "用法: $0 show <标签名>"; exit 1; }
    TAG="$2"
    if ! git rev-parse "$TAG" &>/dev/null; then
        echo "❌ 标签 '$TAG' 不存在"
        exit 1
    fi
    echo "═══════════ 预览回滚: $TAG ═══════════"
    echo ""
    echo "变更文件:"
    git diff --stat HEAD.."$TAG" 2>/dev/null | head -30
    echo ""
    echo "提交信息:"
    git log -1 --format="%s%n%b" "$TAG" 2>/dev/null
    echo ""
    echo "所含文件 (tag):"
    git ls-tree -r --name-only "$TAG" 2>/dev/null | grep -v '^snapshots/' | head -30
    echo "════════════════════════════════════════"
    exit 0
fi

# ── help ──
if [ "$1" = "-h" ] || [ "$1" = "--help" ]; then
    echo "用法:"
    echo "  ./rollback.sh list                   # 列出快照"
    echo "  ./rollback.sh <标签名>               # 回滚到快照"
    echo "  ./rollback.sh show <标签名>           # 预览"
    echo "  ./rollback.sh last                   # 回滚到上一个快照"
    exit 0
fi

# ── 确定目标 ──
if [ -z "$1" ] || [ "$1" = "last" ]; then
    TAG=$(git tag -l 'snapshot-*' --sort=-creatordate | head -1)
    if [ -z "$TAG" ]; then
        echo "❌ 没有找到任何快照"
        exit 1
    fi
    echo "→ 回滚到上一个快照: $TAG"
else
    TAG="$1"
fi

# ── 验证 ──
if ! git rev-parse "$TAG" &>/dev/null; then
    echo "❌ 标签 '$TAG' 不存在"
    echo "运行 ./rollback.sh list 查看可用快照"
    exit 1
fi

# ── 回滚前备份当前状态 ──
BACKUP_TAG="rollback_before_$(date '+%Y%m%d_%H%M%S')"
echo ""
echo "⏺️  备份当前状态到标签: ${BACKUP_TAG}"
git add -A
git commit -m "🔄 回滚前自动备份 (即将回滚到 ${TAG})" --allow-empty || true
CURRENT_HASH=$(git rev-parse HEAD)
git tag -f "$BACKUP_TAG" -m "回滚前自动备份（于 $(date '+%Y-%m-%d %H:%M:%S')）"

echo "  当前提交: $(git rev-parse --short HEAD)"
echo "  回滚目标: $TAG ($(git rev-parse --short "$TAG"))"

# ── 回滚代码 ──
echo ""
echo "⚠️  即将回滚代码到 $TAG"
echo "    数据库文件会恢复为快照中的版本（如果存在）"
echo ""
read -rp "确认回滚? (yes/no): " CONFIRM
if [ "$CONFIRM" != "yes" ]; then
    echo "❌ 已取消"
    exit 1
fi

echo ""
echo "⏪ 回滚代码..."
git reset --hard "$TAG"
echo "  ✅ 代码已回滚到: $(git rev-parse --short HEAD)"

# ── 恢复数据库 ──
# 从标签中提取时间戳部分，找到对应的备份目录
SNAPSHOT_TIME=$(echo "$TAG" | sed 's/^snapshot-//' | sed 's/-.*$//')
BACKUP_DIR="snapshots"
MATCHES=$(find "$BACKUP_DIR" -maxdepth 1 -type d -name "${SNAPSHOT_TIME}_*" 2>/dev/null || true)

if [ -n "$MATCHES" ]; then
    # 取第一个匹配
    LATEST_DB=$(echo "$MATCHES" | head -1)
    if [ -f "${LATEST_DB}/hrms.db" ]; then
        cp "${LATEST_DB}/hrms.db" db/hrms.db
        echo "  ✅ 数据库已恢复: ${LATEST_DB}/hrms.db"
    else
        echo "  ⚠️  标签对应的备份目录中无 hrms.db"
    fi
else
    echo "  ℹ️  没有找到对应的数据库备份，数据库未更改"
fi

echo ""
echo "🎉 回滚完成"
echo "  如需恢复回滚前的状态: git reset --hard ${BACKUP_TAG}"
echo "════════════════════════════════"
