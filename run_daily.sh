#!/bin/bash
# 每日快照入口：设置代理 → 检查连通性 → 运行抓取
set -u
cd "$(dirname "$0")"

export HTTPS_PROXY=http://127.0.0.1:7890
export HTTP_PROXY=http://127.0.0.1:7890
export https_proxy=$HTTPS_PROXY
export http_proxy=$HTTP_PROXY

TODAY=$(date +%F)
LOG="logs/$TODAY.cron.log"

# 代理连通性检查，不通则放弃（避免榜单为空误标全部 closed）
if ! curl -s -m 15 -o /dev/null https://api.binance.com/api/v3/ping; then
    echo "$(date '+%F %T') 代理/网络不通，本次跳过" >> "$LOG"
    exit 1
fi

# 漏跑提示
LAST=$(ls logs/*.log 2>/dev/null | grep -oE '[0-9]{4}-[0-9]{2}-[0-9]{2}' | sort | tail -1)
if [ -n "$LAST" ] && [ "$LAST" != "$TODAY" ]; then
    echo "$(date '+%F %T') 上次运行: ${LAST}，期间漏跑的历史成交类数据会自动补抓" >> "$LOG"
fi

.venv/bin/python -m smartmoney.snapshot >> "$LOG" 2>&1
echo "$(date '+%F %T') exit=$?" >> "$LOG"
