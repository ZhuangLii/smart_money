"""每日快照主流程：榜单全量 + 活跃/关闭 diff + 全量 detail。

用法：
    python -m smartmoney.snapshot                # 全量
    python -m smartmoney.snapshot --max-pages 2 --max-details 5   # 小规模试跑
"""

import argparse
import datetime as dt
import json
import logging
import sys
import tomllib
from pathlib import Path

from .client import BinanceClient
from .db import connect

ROOT = Path(__file__).resolve().parent.parent
log = logging.getLogger("smartmoney.snapshot")


def load_config() -> dict:
    with open(ROOT / "config.toml", "rb") as f:
        return tomllib.load(f)


def setup_logging(today: str):
    (ROOT / "logs").mkdir(exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[
            logging.FileHandler(ROOT / "logs" / f"{today}.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def ms_to_date(ms: int) -> str:
    return dt.datetime.fromtimestamp(ms / 1000).strftime("%Y-%m-%d")


def save_leaderboard(conn, today: str, time_range: str, items: list[dict]):
    lb_rows, curve_rows = [], []
    for i, it in enumerate(items, 1):
        lb_rows.append((
            today, it["leadPortfolioId"], time_range, i,
            it.get("roi"), it.get("pnl"), it.get("aum"), it.get("mdd"),
            it.get("winRate"), it.get("copierPnl"), it.get("currentCopyCount"),
            it.get("sharpRatio"), it.get("badgeName"), it.get("startTime"),
        ))
        for pt in it.get("chartItems") or []:
            if pt.get("dateTime"):
                curve_rows.append((it["leadPortfolioId"], ms_to_date(pt["dateTime"]), pt.get("value")))
    conn.executemany(
        "INSERT OR REPLACE INTO leaderboard_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", lb_rows)
    conn.executemany(
        "INSERT OR REPLACE INTO roi_curve_daily VALUES (?,?,?)", curve_rows)
    conn.commit()


def diff_traders(conn, today: str, active_ids: set[str], nicknames: dict[str, str]):
    """维护 traders 表：新出现→active，消失→closed。"""
    known = {r[0]: r[1] for r in conn.execute("SELECT lead_portfolio_id, status FROM traders")}
    new_ids = active_ids - known.keys()
    gone_ids = {pid for pid, st in known.items() if st == "active"} - active_ids

    conn.executemany(
        "INSERT INTO traders (lead_portfolio_id, nickname, first_seen_date, last_seen_date, status) "
        "VALUES (?,?,?,?,'active')",
        [(pid, nicknames.get(pid, ""), today, today) for pid in new_ids])
    conn.executemany(
        "UPDATE traders SET last_seen_date=?, nickname=? WHERE lead_portfolio_id=? AND status='active'",
        [(today, nicknames.get(pid, ""), pid) for pid in active_ids & known.keys()])
    conn.executemany(
        "UPDATE traders SET status='closed', closed_date=? WHERE lead_portfolio_id=?",
        [(today, pid) for pid in gone_ids])
    conn.commit()
    log.info("traders diff: 新增 %d，关闭 %d，现存活跃 %d", len(new_ids), len(gone_ids), len(active_ids))
    return len(new_ids), len(gone_ids)


def save_detail(conn, today: str, pid: str, d: dict):
    conn.execute(
        "INSERT OR REPLACE INTO trader_detail_daily VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (today, pid,
         _f(d.get("marginBalance")), _f(d.get("aumAmount")), _f(d.get("copierPnl")),
         d.get("currentCopyCount"), d.get("totalCopyCount"),
         _f(d.get("profitSharingRate")), d.get("favoriteCount"),
         json.dumps(d.get("tag") or [], ensure_ascii=False),
         1 if d.get("positionShow") else 0,
         d.get("startTime"), d.get("status")))


def _f(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def run(max_pages: int | None = None, max_details: int | None = None):
    cfg = load_config()
    today = dt.date.today().isoformat()
    setup_logging(today)

    client = BinanceClient(proxy=cfg.get("proxy", ""),
                           request_interval=cfg.get("request_interval", 0.2))
    conn = connect(ROOT / "data" / "smartmoney.db")

    # 1. 榜单全量（多个 timeRange 合并去重得到活跃集合）
    active: dict[str, str] = {}  # pid -> nickname
    for tr in cfg.get("time_ranges", ["7D"]):
        items = client.leaderboard_all(tr, page_size=cfg.get("page_size", 50),
                                       max_pages=max_pages)
        log.info("榜单 %s 抓到 %d 条", tr, len(items))
        save_leaderboard(conn, today, tr, items)
        for it in items:
            active[it["leadPortfolioId"]] = it.get("nickname") or ""

    if not active:
        log.error("榜单为空，中止（避免把全量误标为 closed）")
        sys.exit(1)

    # 2. diff 活跃/关闭（试跑模式跳过，防止把未抓到的误标为关闭）
    if max_pages is None:
        diff_traders(conn, today, set(active), active)
    else:
        log.info("试跑模式：跳过 traders diff")

    # 3. 全量 detail
    pids = sorted(active)
    if max_details:
        pids = pids[:max_details]
    ok = 0
    for i, pid in enumerate(pids, 1):
        d = client.portfolio_detail(pid)
        if d:
            save_detail(conn, today, pid, d)
            ok += 1
        if i % 500 == 0:
            conn.commit()
            log.info("detail 进度 %d/%d", i, len(pids))
    conn.commit()
    log.info("detail 完成 %d/%d", ok, len(pids))

    # 4. watchlist 历史抓取
    from .history import run_watchlist
    run_watchlist(conn, client, cfg, today,
                  limit_portfolios=max_details)

    conn.execute(
        "INSERT OR REPLACE INTO run_log VALUES (?,?,?,?)",
        (today, dt.datetime.now().isoformat(timespec="seconds"), 1,
         f"active={len(active)}"))
    conn.commit()
    conn.close()
    log.info("当日快照完成")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-pages", type=int, default=None, help="每个榜单最多翻页数（试跑用）")
    ap.add_argument("--max-details", type=int, default=None, help="最多抓多少个 detail/watchlist（试跑用）")
    args = ap.parse_args()
    run(max_pages=args.max_pages, max_details=args.max_details)


if __name__ == "__main__":
    main()
