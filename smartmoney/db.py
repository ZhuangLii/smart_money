"""SQLite 存储层。"""

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS traders (
    lead_portfolio_id TEXT PRIMARY KEY,
    nickname          TEXT,
    first_seen_date   TEXT NOT NULL,
    last_seen_date    TEXT NOT NULL,
    status            TEXT NOT NULL DEFAULT 'active',  -- active / closed
    closed_date       TEXT
);

CREATE TABLE IF NOT EXISTS leaderboard_daily (
    date           TEXT NOT NULL,
    portfolio_id   TEXT NOT NULL,
    time_range     TEXT NOT NULL,   -- 7D / 90D
    rank           INTEGER,
    roi            REAL,
    pnl            REAL,
    aum            REAL,
    mdd            REAL,
    win_rate       REAL,
    copier_pnl     REAL,
    copy_count     INTEGER,
    sharp_ratio    REAL,
    badge          TEXT,
    start_time     INTEGER,
    PRIMARY KEY (date, portfolio_id, time_range)
);

CREATE TABLE IF NOT EXISTS roi_curve_daily (
    portfolio_id TEXT NOT NULL,
    date         TEXT NOT NULL,     -- 曲线点对应的日期（UTC 毫秒转本地日期）
    roi          REAL,
    PRIMARY KEY (portfolio_id, date)
);

CREATE TABLE IF NOT EXISTS trader_detail_daily (
    date                TEXT NOT NULL,
    portfolio_id        TEXT NOT NULL,
    margin_balance      REAL,
    aum_amount          REAL,
    copier_pnl          REAL,
    current_copy_count  INTEGER,
    total_copy_count    INTEGER,
    profit_sharing_rate REAL,
    favorite_count      INTEGER,
    tags                TEXT,       -- JSON array
    position_show       INTEGER,
    start_time          INTEGER,
    status              TEXT,
    PRIMARY KEY (date, portfolio_id)
);

CREATE TABLE IF NOT EXISTS trades (
    portfolio_id    TEXT NOT NULL,
    time            INTEGER NOT NULL,   -- 成交时间 UTC 毫秒
    symbol          TEXT NOT NULL,
    side            TEXT,
    price           REAL,
    qty             REAL,
    quantity        REAL,               -- USDT 成交额
    fee             REAL,
    realized_profit REAL,
    PRIMARY KEY (portfolio_id, time, symbol, side)
);

CREATE TABLE IF NOT EXISTS positions_closed (
    id              INTEGER PRIMARY KEY,  -- 接口返回的头寸 id
    portfolio_id    TEXT NOT NULL,
    symbol          TEXT,
    side            TEXT,
    leverage        INTEGER,
    opened          INTEGER,
    closed          INTEGER,
    avg_cost        REAL,
    avg_close_price REAL,
    closing_pnl     REAL,
    roi             REAL,
    status          TEXT
);

CREATE TABLE IF NOT EXISTS orders (
    portfolio_id      TEXT NOT NULL,
    order_update_time INTEGER NOT NULL,
    symbol            TEXT NOT NULL,
    side              TEXT,
    type              TEXT,
    executed_qty      REAL,
    avg_price         REAL,
    total_pnl         REAL,
    order_time        INTEGER,
    PRIMARY KEY (portfolio_id, order_update_time, symbol, side)
);

CREATE TABLE IF NOT EXISTS run_log (
    date TEXT PRIMARY KEY,
    finished_at TEXT,
    ok INTEGER,
    note TEXT
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.executescript(SCHEMA)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn
