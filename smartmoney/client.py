"""币安跟单（Copy Trading）带单员接口客户端。

所有接口均为网页端公开 JSON 接口，无需登录。
实测于 2026-08：binance.com 需要代理访问，本客户端通过 HTTPS_PROXY 环境变量走代理。
"""

import os
import time
import logging

import requests

BASE = "https://www.binance.com/bapi/futures/v1/friendly/future/copy-trade"

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "clienttype": "web",
    "lang": "zh-CN",
    "Content-Type": "application/json",
}

log = logging.getLogger(__name__)


class BinanceClient:
    def __init__(self, proxy: str = "", request_interval: float = 0.2, max_retries: int = 3):
        self.request_interval = request_interval
        self.max_retries = max_retries
        self._last_req = 0.0
        self.session = requests.Session()
        self.session.headers.update(HEADERS)
        proxy = proxy or os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy") or ""
        if proxy:
            self.session.proxies.update({"http": proxy, "https": proxy})

    def _throttle(self):
        wait = self.request_interval - (time.monotonic() - self._last_req)
        if wait > 0:
            time.sleep(wait)
        self._last_req = time.monotonic()

    def _request(self, method: str, path: str, **kwargs) -> dict | None:
        """带限速和重试的请求。成功返回 data 字段，失败返回 None。"""
        url = BASE + path
        for attempt in range(1, self.max_retries + 1):
            self._throttle()
            try:
                resp = self.session.request(method, url, timeout=30, **kwargs)
            except requests.RequestException as e:
                log.warning("请求异常 %s %s (第%d次): %s", method, path, attempt, e)
                time.sleep(2 * attempt)
                continue
            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except ValueError:
                    log.warning("非 JSON 响应 %s", path)
                    return None
                if payload.get("code") == "000000":
                    return payload.get("data")
                # 11012005 "当前系统正忙" 是临时性错误，退避重试
                if payload.get("code") == "11012005":
                    log.warning("系统正忙 %s (第%d次)，退避重试", path, attempt)
                    time.sleep(3 * attempt)
                    continue
                # 例如 11012030: portfolio is closed —— 属于正常业务结果，不重试
                log.info("业务返回 %s: code=%s msg=%s", path, payload.get("code"), payload.get("message"))
                return None
            if resp.status_code in (418, 429) or resp.status_code >= 500:
                log.warning("HTTP %s %s (第%d次)，退避重试", resp.status_code, path, attempt)
                time.sleep(5 * attempt)
                continue
            log.warning("HTTP %s %s，放弃: %s", resp.status_code, path, resp.text[:200])
            return None
        log.error("重试耗尽 %s %s", method, path)
        return None

    # ---- 榜单 ----
    def leaderboard_page(self, time_range: str, page: int, page_size: int) -> dict | None:
        """返回 {"total": int, "list": [...]} 或 None。"""
        return self._request("POST", "/home-page/query-list", json={
            "pageNumber": page,
            "pageSize": page_size,
            "timeRange": time_range,
            "dataType": "ROI",
            "order": "DESC",
            "favoriteOnly": False,
            "hideFull": False,
            "nickname": "",
            "userAssets": 0,
            "traderLessThanCopyCount": False,
            "portfolioId": "",
        })

    def leaderboard_all(self, time_range: str, page_size: int = 50,
                        max_pages: int | None = None) -> list[dict]:
        """翻页抓全量榜单。

        注意：接口无视 pageSize 参数，固定每页返回 30 条，
        因此页数必须按实际返回条数推算，抓到累计 >= total 为止。
        """
        first = self.leaderboard_page(time_range, 1, page_size)
        if not first:
            log.error("榜单第一页抓取失败 (%s)", time_range)
            return []
        total = first["total"]
        items = list(first["list"])
        per_page = len(first["list"]) or page_size
        pages = -(-total // per_page)
        if max_pages:
            pages = min(pages, max_pages)
        log.info("榜单 %s: total=%d, 每页%d条, 共%d页", time_range, total, per_page, pages)
        seen = {it["leadPortfolioId"] for it in items}
        for page in range(2, pages + 1):
            data = self.leaderboard_page(time_range, page, page_size)
            if data is None or not data.get("list"):
                log.warning("榜单 %s 第%d页失败或为空，跳过", time_range, page)
                continue
            for it in data["list"]:
                if it["leadPortfolioId"] not in seen:  # 排名实时变动可能导致跨页重复
                    seen.add(it["leadPortfolioId"])
                    items.append(it)
        return items

    # ---- 组合详情 ----
    def portfolio_detail(self, portfolio_id: str) -> dict | None:
        return self._request("GET", "/lead-portfolio/detail",
                             params={"portfolioId": portfolio_id})

    # ---- 历史记录（POST 分页） ----
    def _paged(self, path: str, portfolio_id: str, page: int, page_size: int) -> dict | None:
        return self._request("POST", path, json={
            "portfolioId": portfolio_id,
            "pageNumber": page,
            "pageSize": page_size,
        })

    def trade_history_page(self, portfolio_id: str, page: int, page_size: int = 50):
        return self._paged("/lead-portfolio/trade-history", portfolio_id, page, page_size)

    def position_history_page(self, portfolio_id: str, page: int, page_size: int = 50):
        return self._paged("/lead-portfolio/position-history", portfolio_id, page, page_size)

    def order_history_page(self, portfolio_id: str, page: int, page_size: int = 50):
        return self._paged("/lead-portfolio/order-history", portfolio_id, page, page_size)
