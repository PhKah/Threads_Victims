from __future__ import annotations

import asyncio
import random
from pathlib import Path
from typing import Any
from urllib.parse import quote

from .models import ThreadsPost, TrendingTopic
from .parser import BASE_URL, extract_posts_deep_walk, extract_relay_preloaders

DEFAULT_PROFILE_DIR = Path(".pw_profile")


def _extract_trending_topics_from_payloads(
    raw_payloads: list[tuple[str, str, Any]],
    country: str = "VN",
) -> list[TrendingTopic]:
    """Walk intercepted GraphQL/API JSON payloads for Threads Trending Now topic objects."""
    topics: list[TrendingTopic] = []
    seen_keys: set[str] = set()
    stack: list[Any] = [payload for _, _, payload in raw_payloads]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if any(k in node for k in ("trend_fbid", "trending_keyword", "trend_name")) or (
                "topic" in node and "search_query" in node
            ):
                title = str(
                    node.get("trending_keyword")
                    or node.get("trend_name")
                    or node.get("title")
                    or node.get("topic")
                    or node.get("search_query")
                    or ""
                ).strip()
                trend_id = str(node.get("trend_fbid") or node.get("id") or "").strip() or None
                if title and title.lower() not in seen_keys:
                    seen_keys.add(title.lower())
                    q_url = f"{BASE_URL}/search?q={quote(title)}"
                    if trend_id:
                        q_url += f"&trend_fbid={quote(trend_id)}"
                    topics.append(TrendingTopic(title=title, trend_id=trend_id, url=q_url, country=country))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return topics


async def _collect_trending_topics_from_dom(page: Any, country: str = "VN") -> list[TrendingTopic]:
    """Read visible Trending Now topic links/chips on the Search page when logged in."""
    items = await page.evaluate(
        """
        () => {
          const anchors = Array.from(document.querySelectorAll('a[href*="/search"]'));
          const seen = new Set();
          const out = [];
          for (const a of anchors) {
            const href = a.href || "";
            const text = (a.innerText || "").trim();
            if (!text || seen.has(href) || text.length > 140) continue;
            if (href.includes("serp_type=tags") || href.includes("trend_fbid") || href.includes("q=")) {
              seen.add(href);
              out.push({ title: text.split("\\n")[0].trim(), url: href });
            }
          }
          return out;
        }
        """
    )
    topics: list[TrendingTopic] = []
    seen_titles: set[str] = set()
    for entry in items or []:
        title = (entry.get("title") or "").strip()
        if not title or title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        topics.append(
            TrendingTopic(
                title=title,
                url=entry.get("url"),
                country=country,
            )
        )
    return topics


def _flush_checkpoint(checkpoint_path: Path | None, posts: dict[str, ThreadsPost]) -> None:
    if not checkpoint_path:
        return
    checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
    with checkpoint_path.open("w", encoding="utf-8") as fh:
        for post in posts.values():
            fh.write(post.model_dump_json() + "\n")


async def run_playwright_crawl(
    *,
    queries: list[str],
    crawl_home: bool = True,
    crawl_trending_topics: bool = True,
    scrolls_per_target: int = 5,
    headless: bool = True,
    login_wait_seconds: int = 0,
    profile_dir: Path = DEFAULT_PROFILE_DIR,
    proxy: str | None = None,
    checkpoint_path: Path | None = Path("cache/playwright_checkpoint.jsonl"),
) -> tuple[list[ThreadsPost], list[TrendingTopic]]:
    """Run Playwright network-interception crawl using an optional persistent profile.

    When `login_wait_seconds > 0` and `headless=False`, opens a visible browser window so
    the user can log in manually before scraping begins. Never bypasses CAPTCHA or MFA.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError(
            "Playwright chưa được cài đặt. Hãy chạy: pip install playwright && playwright install chromium"
        ) from exc

    profile_dir.mkdir(parents=True, exist_ok=True)
    posts_by_id: dict[str, ThreadsPost] = {}
    topics_by_title: dict[str, TrendingTopic] = {}

    async with async_playwright() as p:
        launch_kwargs: dict[str, Any] = {
            "user_data_dir": str(profile_dir.resolve()),
            "headless": headless,
            "viewport": {"width": 1366, "height": 900},
            "locale": "vi-VN",
        }
        if proxy:
            launch_kwargs["proxy"] = {"server": proxy}

        try:
            context = await p.chromium.launch_persistent_context(**launch_kwargs)
        except Exception:
            context = await p.chromium.launch_persistent_context(channel="msedge", **launch_kwargs)
        page = context.pages[0] if context.pages else await context.new_page()

        current_surface = "playwright_home"
        current_query = ""
        raw_payloads: list[tuple[str, str, Any]] = []

        async def on_response(response: Any) -> None:
            url = response.url.lower()
            if "threads." not in url:
                return
            if not any(marker in url for marker in ("graphql", "api/", "query")):
                return
            try:
                data = await response.json()
            except Exception:
                return
            if isinstance(data, (dict, list)):
                raw_payloads.append((current_surface, current_query, data))

        page.on("response", on_response)

        await page.goto(f"{BASE_URL}/", wait_until="domcontentloaded", timeout=60000)
        await page.wait_for_timeout(2000)

        if login_wait_seconds > 0 and not headless:
            print(
                f"[Playwright] Đang mở trình duyệt tại {BASE_URL}/. "
                f"Nếu muốn thu thập luồng 'Trending Now' đã đăng nhập, bạn có {login_wait_seconds}s để đăng nhập thủ công..."
            )
            await page.wait_for_timeout(login_wait_seconds * 1000)

        async def harvest_page(url: str, surface: str, q_label: str, scrolls: int) -> None:
            nonlocal current_surface, current_query
            current_surface = surface
            current_query = q_label
            await page.goto(url, wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(2200)
            html = await page.content()
            for preloader_data in extract_relay_preloaders(html).values():
                for post in extract_posts_deep_walk(
                    preloader_data,
                    source_surface=surface,
                    source_query=q_label,
                ):
                    posts_by_id.setdefault(post.id, post)
            for _ in range(scrolls):
                await page.mouse.wheel(0, random.randint(1400, 2200))
                await page.wait_for_timeout(random.randint(1800, 3000))
            for surf, q_lbl, payload in raw_payloads:
                for post in extract_posts_deep_walk(payload, source_surface=surf, source_query=q_lbl):
                    posts_by_id.setdefault(post.id, post)
            raw_payloads.clear()
            _flush_checkpoint(checkpoint_path, posts_by_id)

        if crawl_home:
            await harvest_page(f"{BASE_URL}/", "playwright_platform_feed", "home", scrolls_per_target)

        if crawl_trending_topics:
            current_surface = "playwright_trending_index"
            current_query = "trending_now"
            await page.goto(f"{BASE_URL}/search", wait_until="domcontentloaded", timeout=60000)
            await page.wait_for_timeout(2500)
            dom_topics = await _collect_trending_topics_from_dom(page)
            json_topics = _extract_trending_topics_from_payloads(raw_payloads)
            for topic in [*json_topics, *dom_topics]:
                topics_by_title.setdefault(topic.title.lower(), topic)
            for topic in list(topics_by_title.values())[:8]:
                if topic.url:
                    await harvest_page(
                        topic.url,
                        "playwright_trending_topic",
                        topic.title,
                        max(2, scrolls_per_target // 2),
                    )

        for query in queries:
            for suffix, surf_name in (("", "playwright_search_top"), ("&filter=latest", "playwright_search_recent")):
                search_url = f"{BASE_URL}/search?q={quote(query)}{suffix}"
                await harvest_page(search_url, surf_name, query, scrolls_per_target)

        await context.close()

    return list(posts_by_id.values()), list(topics_by_title.values())


def crawl_with_playwright(**kwargs: Any) -> tuple[list[ThreadsPost], list[TrendingTopic]]:
    return asyncio.run(run_playwright_crawl(**kwargs))
