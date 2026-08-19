#!/bin/bash
# 每日快照入口：防并发锁 → 当天已跑过跳过 → 代理检查 → 运行抓取
# 调度：launchd 每天 21:07；RunAtLoad 使开机/登录时自动补跑当天错过的任务。
set -u
cd "$(dirname "$0")"

export HTTPS_PROXY=http://127.0.0.1:7890
export HTTP_PROXY=http://127.0.0.1:7890
export https_proxy=$HTTPS_PROXY
export http_proxy=$HTTP_PROXY

TODAY=$(date +%F)
LOG="logs/$TODAY.cron.log"

# ---- 防并发：定时/开机补跑/手动执行可能重叠，只允许一个实例 ----
LOCK=/tmp/smartmoney.daily.lock
if [ -d "$LOCK" ] && [ -z "$(find "$LOCK" -maxdepth 0 -mmin -180 2>/dev/null)" ]; then
    rmdir "$LOCK" 2>/dev/null   # 超过 3 小时的陈旧锁（异常退出残留），清掉
fi
if ! mkdir "$LOCK" 2>/dev/null; then
    echo "$(date '+%F %T') 已有实例在运行，跳过" >> "$LOG"
    exit 0
fi
trap 'rmdir "$LOCK" 2>/dev/null' EXIT

# ---- 幂等：当天已成功抓取过（run_log ok=1）就直接退出 ----
if [ "$(sqlite3 data/smartmoney.db "SELECT COUNT(*) FROM run_log WHERE date='$TODAY' AND ok=1" 2>/dev/null)" = "1" ]; then
    echo "$(date '+%F %T') 今天已成功抓取过，跳过" >> "$LOG"
    exit 0
fi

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
