"""币安聪明钱数据看板。

运行：.venv/bin/streamlit run dashboard/app.py
"""

import sqlite3
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

DB = Path(__file__).resolve().parent.parent / "data" / "smartmoney.db"

st.set_page_config(page_title="币安聪明钱看板", layout="wide")


@st.cache_data(ttl=300)
def q(sql: str, params: tuple = ()) -> pd.DataFrame:
    # WAL 模式下只读连接可与抓取进程并发
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return pd.read_sql(sql, conn, params=params)
    finally:
        conn.close()


@st.cache_data(ttl=300)
def latest_date() -> str:
    return q("SELECT MAX(date) d FROM leaderboard_daily")["d"][0]


@st.cache_data(ttl=300)
def all_dates() -> list[str]:
    return q("SELECT DISTINCT date FROM leaderboard_daily ORDER BY date DESC")["date"].tolist()


def page_overview(d: str):
    st.header("总览：幸存者偏差监控")
    st.caption(f"数据日期：{d}")

    c1, c2, c3, c4 = st.columns(4)
    n_active = q("SELECT COUNT(*) n FROM traders "
                 "WHERE first_seen_date <= ? AND (closed_date IS NULL OR closed_date > ?)", (d, d))["n"][0]
    n_closed = q("SELECT COUNT(*) n FROM traders WHERE closed_date <= ?", (d,))["n"][0]
    lb = q("SELECT roi, mdd, copier_pnl FROM leaderboard_daily WHERE date=? AND time_range='90D'", (d,))
    c1.metric("活跃带单员", int(n_active))
    c2.metric("已关闭（截至当日）", int(n_closed))
    c3.metric("90D ROI 中位数", f"{lb['roi'].median():.1f}%")
    c4.metric("90D ROI 为正比例", f"{(lb['roi'] > 0).mean() * 100:.1f}%")

    st.subheader(f"带单员生死记录（截至 {d}）")
    st.dataframe(
        q("SELECT lead_portfolio_id, nickname, first_seen_date, last_seen_date, "
          "CASE WHEN closed_date IS NULL OR closed_date > ? THEN 'active' ELSE 'closed' END AS status_asof, "
          "closed_date "
          "FROM traders WHERE first_seen_date <= ? ORDER BY first_seen_date DESC LIMIT 200",
          (d, d)),
        width='stretch')
    st.info("关闭潮要等数据积累几天到几周后才会在这张表上显现——这正是这份数据的核心价值。")


def page_distribution(d: str):
    st.header("榜单收益分布（90D ROI）")
    lb = q("SELECT roi, mdd, win_rate, aum, copy_count FROM leaderboard_daily "
           "WHERE date=? AND time_range='90D'", (d,))

    clip = st.slider("裁剪极端值（ROI% 显示范围）", 100, 5000, 500, step=100)
    fig = px.histogram(lb.clip(-clip, clip), x="roi", nbins=120,
                       labels={"roi": "90D ROI (%)"}, title=f"共 {len(lb)} 个带单员")
    fig.add_vline(x=0, line_dash="dash", line_color="red")
    st.plotly_chart(fig, width='stretch')

    st.subheader("ROI vs 最大回撤")
    fig2 = px.scatter(lb.clip(-clip, clip), x="mdd", y="roi", opacity=0.3,
                      labels={"mdd": "最大回撤 (%)", "roi": "90D ROI (%)"},
                      hover_data=["win_rate", "aum"])
    st.plotly_chart(fig2, width='stretch')


def page_copier(d: str):
    st.header("带单员赚钱 ≠ 跟随者赚钱")
    lb = q("SELECT l.roi, l.copier_pnl, l.copy_count, l.aum, t.nickname "
           "FROM leaderboard_daily l JOIN traders t ON t.lead_portfolio_id = l.portfolio_id "
           "WHERE l.date=? AND l.time_range='90D' AND l.copy_count > 0", (d,))
    st.caption(f"有跟随者的带单员：{len(lb)} 个")
    fig = px.scatter(lb, x="roi", y="copier_pnl", size="copy_count", opacity=0.4,
                     hover_data=["nickname"],
                     labels={"roi": "带单员 90D ROI (%)", "copier_pnl": "跟随者总盈亏 (USDT)"},
                     log_y=False)
    st.plotly_chart(fig, width='stretch')
    neg = (lb["copier_pnl"] < 0).mean() * 100
    st.metric("跟随者整体亏损的比例", f"{neg:.1f}%")


def page_trader(d: str):
    st.header("带单员详情")
    kw = st.text_input("搜索昵称或 portfolio ID")
    if not kw:
        st.caption("输入关键字搜索")
        return
    hits = q("SELECT lead_portfolio_id, nickname, status, first_seen_date FROM traders "
             "WHERE nickname LIKE ? OR lead_portfolio_id = ? LIMIT 50",
             (f"%{kw}%", kw))
    if hits.empty:
        st.warning("没查到")
        return
    pick = st.selectbox("选择带单员",
                        hits["lead_portfolio_id"].tolist(),
                        format_func=lambda pid: f"{hits.set_index('lead_portfolio_id').loc[pid, 'nickname']} ({pid})")

    lb = q("SELECT * FROM leaderboard_daily WHERE portfolio_id=? AND date=?", (pick, d))
    if not lb.empty:
        cols = st.columns(5)
        for col, tr in zip(cols, ["7D", "90D"]):
            row = lb[lb.time_range == tr]
            if not row.empty:
                col.metric(f"{tr} ROI", f"{row.iloc[0]['roi']:.1f}%",
                           f"回撤 {row.iloc[0]['mdd']:.1f}%")

    curve = q("SELECT date, roi FROM roi_curve_daily WHERE portfolio_id=? ORDER BY date", (pick,))
    if not curve.empty:
        st.plotly_chart(px.line(curve, x="date", y="roi", title="逐日 ROI 曲线 (%)"),
                        width='stretch')

    pos = q("SELECT symbol, side, leverage, closing_pnl, roi*100 roi_pct, "
            "datetime(opened/1000,'unixepoch','localtime') opened_at, "
            "datetime(closed/1000,'unixepoch','localtime') closed_at "
            "FROM positions_closed WHERE portfolio_id=? ORDER BY closed DESC LIMIT 100", (pick,))
    st.subheader(f"最近平仓头寸（{len(pos)} 条）")
    st.dataframe(pos, width='stretch')

    trades = q("SELECT datetime(time/1000,'unixepoch','localtime') t, symbol, side, price, qty, "
               "realized_profit FROM trades WHERE portfolio_id=? ORDER BY time DESC LIMIT 200", (pick,))
    st.subheader(f"最近成交（{len(trades)} 条）")
    st.dataframe(trades, width='stretch')


PAGES = {
    "总览 / 幸存者偏差": page_overview,
    "收益分布": page_distribution,
    "跟随者盈亏": page_copier,
    "带单员详情": page_trader,
}

st.sidebar.title("币安聪明钱")
dates = all_dates()
sel = st.sidebar.selectbox(
    "数据日期",
    dates,
    index=0,
    format_func=lambda dt_: f"{dt_}" + ("（最新）" if dt_ == dates[0] else ""),
)
PAGES[st.sidebar.radio("视图", list(PAGES))](sel)
