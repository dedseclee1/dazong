from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

from .models import FetchResult

DEFAULT_TIMEOUT = 30
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/135.0.0.0 Safari/537.36"
)


class FetchError(RuntimeError):
    """Raised when a remote page cannot be fetched."""


@dataclass
class HTTPFetcher:
    timeout: int = DEFAULT_TIMEOUT
    user_agent: str = DEFAULT_USER_AGENT

    def fetch(self, url: str) -> FetchResult:
        session = requests.Session()
        headers = {"User-Agent": self.user_agent}
        verify = self._should_verify_ssl(url)

        try:
            response = session.get(url, timeout=self.timeout, headers=headers, verify=verify)
        except requests.exceptions.SSLError:
            response = session.get(url, timeout=self.timeout, headers=headers, verify=False)

        response.encoding = response.apparent_encoding or response.encoding
        challenge_value = self._extract_hw_check_cookie(response.text)
        method = "HTTP"

        if challenge_value:
            host = urlparse(url).hostname or ""
            session.cookies.set("HW_CHECK", challenge_value, path="/", domain=host)
            response = session.get(url, timeout=self.timeout, headers=headers, verify=verify)
            response.encoding = response.apparent_encoding or response.encoding
            method = "HTTP+HW_CHECK"

        if response.status_code >= 400:
            raise FetchError(f"请求失败: {url} -> HTTP {response.status_code}")

        return FetchResult(
            html=response.text,
            url=response.url,
            method=method,
            challenge_solved=bool(challenge_value),
        )

    @staticmethod
    def _extract_hw_check_cookie(html: str) -> str | None:
        match = re.search(r'var _0x2 = "([^"]+)"', html)
        return match.group(1) if match else None

    @staticmethod
    def _should_verify_ssl(url: str) -> bool:
        host = urlparse(url).hostname or ""
        return host != "m.ccmn.cn"


@dataclass
class PlaywrightFetcher:
    timeout_ms: int = 30000
    user_agent: str = DEFAULT_USER_AGENT

    def fetch(self, url: str) -> FetchResult:
        try:
            from playwright.sync_api import Error as PlaywrightError
            from playwright.sync_api import sync_playwright
        except ImportError as exc:
            raise FetchError(
                "未安装 playwright。请执行 `python -m pip install -e .[browser]` "
                "并安装 Chromium。"
            ) from exc

        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(user_agent=self.user_agent)
                page.goto(url, wait_until="networkidle", timeout=self.timeout_ms)
                html = page.content()
                final_url = page.url
                browser.close()
        except PlaywrightError as exc:
            raise FetchError(f"Playwright 抓取失败: {exc}") from exc

        return FetchResult(
            html=html,
            url=final_url,
            method="Playwright",
            challenge_solved=False,
        )

