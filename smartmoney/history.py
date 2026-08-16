"""watchlist 重点组合的逐笔成交 / 持仓 / 委托增量抓取。"""

import datetime as dt
import logging

log = logging.getLogger("smartmoney.history")

PAGE_SIZE = 50


def pick_watchlist(conn, cfg, today: str) -> list[str]:
    """按 config 规则选重点组合：存活 >= min_age_days，或当日 90D 榜前 top_n。"""
    wl_cfg = cfg.get("watchlist", {})
    min_age = wl_cfg.get("min_age_days", 30)
    top_n = wl_cfg.get("top_n", 200)

    cutoff = (dt.date.today() - dt.timedelta(days=min_age)).isoformat()
    old = {r[0] for r in conn.execute(
        "SELECT lead_portfolio_id FROM traders WHERE status='active' AND first_seen_date <= ?",
        (cutoff,))}
    top = {r[0] for r in conn.execute(
        "SELECT portfolio_id FROM leaderboard_daily WHERE date=? AND time_range='90D' AND rank<=?",
        (today, top_n))}
    watchlist = sorted(old | top)
    log.info("watchlist: 存活>=%d天 %d 个，90D前%d 名 %d 个，合计 %d 个",
             min_age, len(old), top_n, len(top), len(watchlist))
    return watchlist


def _max_trade_time(conn, pid: str) -> int:
    r = conn.execute("SELECT MAX(time) FROM trades WHERE portfolio_id=?", (pid,)).fetchone()
    return r[0] or 0


def fetch_trades(conn, client, pid: str, max_pages: int) -> int:
    """增量抓逐笔成交：从第 1 页往后翻，撞到已存记录即停。"""
    known_max = _max_trade_time(conn, pid)
    n = 0
    stop = False
    for page in range(1, max_pages + 1):
        data = client.trade_history_page(pid, page, PAGE_SIZE)
        if not data or not data.get("list"):
            break
        rows = []
        for t in data["list"]:
            if t["time"] <= known_max:
                stop = True
                continue
            rows.append((pid, t["time"], t["symbol"], t.get("side"),
                         t.get("price"), t.get("qty"), t.get("quantity"),
                         t.get("fee"), t.get("realizedProfit")))
        conn.executemany("INSERT OR IGNORE INTO trades VALUES (?,?,?,?,?,?,?,?,?)", rows)
        n += len(rows)
        if stop or page * PAGE_SIZE >= data.get("total", 0):
            break
    conn.commit()
    return n


def fetch_positions(conn, client, pid: str, max_pages: int) -> int:
    """已平仓头寸按接口 id 去重，全量翻页（INSERT OR IGNORE）。"""
    n = 0
    for page in range(1, max_pages + 1):
        data = client.position_history_page(pid, page, PAGE_SIZE)
        if not data or not data.get("list"):
            break
        rows = [(p["id"], pid, p.get("symbol"), p.get("side"),
                 _int(p.get("leverage")), p.get("opened"), p.get("closed"),
                 p.get("avgCost"), p.get("avgClosePrice"), p.get("closingPnl"),
                 _float(p.get("roi")), p.get("status"))
                for p in data["list"]]
        conn.executemany(
            "INSERT OR IGNORE INTO positions_closed VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        n += len(rows)
        if page * PAGE_SIZE >= data.get("total", 0):
            break
    conn.commit()
    return n


def fetch_orders(conn, client, pid: str, max_pages: int) -> int:
    n = 0
    for page in range(1, max_pages + 1):
        data = client.order_history_page(pid, page, PAGE_SIZE)
        if not data or not data.get("list"):
            break
        rows = [(pid, o["orderUpdateTime"], o["symbol"], o.get("side"), o.get("type"),
                 o.get("executedQty"), o.get("avgPrice"), o.get("totalPnl"), o.get("orderTime"))
                for o in data["list"]]
        conn.executemany("INSERT OR IGNORE INTO orders VALUES (?,?,?,?,?,?,?,?,?)", rows)
        n += len(rows)
        if page * PAGE_SIZE >= data.get("total", 0):
            break
    conn.commit()
    return n


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def run_watchlist(conn, client, cfg, today: str, limit_portfolios: int | None = None):
    max_pages = cfg.get("watchlist", {}).get("max_pages_per_portfolio", 40)
    watchlist = pick_watchlist(conn, cfg, today)
    if limit_portfolios:
        watchlist = watchlist[:limit_portfolios]
    for i, pid in enumerate(watchlist, 1):
        try:
            nt = fetch_trades(conn, client, pid, max_pages)
            np_ = fetch_positions(conn, client, pid, max_pages)
            no = fetch_orders(conn, client, pid, max_pages)
            log.info("watchlist %d/%d %s: trades+%d positions+%d orders+%d",
                     i, len(watchlist), pid, nt, np_, no)
        except Exception:
            log.exception("watchlist %s 抓取异常，跳过", pid)
