from __future__ import annotations

import json
import os
import random
import re
import secrets
import shutil
import string
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .crawl_state import ProxyPool
from .models import ReplySample, TagStats, ThreadsPost, UserAccountSummary
from .resilience import AdaptiveTokenBucket, SurfaceCircuitBreaker, TLSFingerprintPool
from .parser import (
    BASE_URL,
    code_to_id,
    extract_code_from_ref,
    extract_page_info,
    extract_posts_from_edges,
    extract_relay_preloaders,
    extract_replies_from_downward_data,
    extract_view_count_from_html,
    parse_raw_post,
    parse_tag_counts_from_html,
    parse_user_search_results,
    refresh_post_behavioral_flags,
)
from .queries import (
    build_variables,
    clone_default_queries,
    parse_queries_from_js_bundle,
)

try:
    from curl_cffi import requests as curl_requests  # type: ignore

    HAS_CURL_CFFI = True
except ImportError:
    curl_requests = None
    HAS_CURL_CFFI = False

GRAPHQL_URL = f"{BASE_URL}/graphql/query"
APP_ID = "238260118697367"
ASBD_ID = "359341"
_TOKEN_CHARS = string.ascii_letters + string.digits
_BUNDLE_RE = re.compile(r'https?://static\.cdninstagram\.com/rsrc\.php/[^"\'\s\\]+\.js')
_DDG_CODE_RE = re.compile(r'threads\.(?:com|net)/(?:%40|@)[^/"&\s]+/post/([A-Za-z0-9_-]+)')
_WEB_POST_CODE_RE = re.compile(r'threads\.(?:com|net)/(?:%40|@)[^/"&\s<>]+/post/([A-Za-z0-9_-]+)')


def _resolve_ascii_ca_bundle(source_path: str | None = None) -> str | None:
    """Return an ASCII-only CA bundle path to prevent curl (77) errors on Windows Unicode paths."""
    if source_path is None:
        try:
            import certifi

            source_path = certifi.where()
        except Exception:
            return None
    src = Path(source_path)
    if not src.exists():
        return None
    if str(src).isascii():
        return str(src)

    candidates = [
        Path(tempfile.gettempdir()) / "threads_hust_cacert.pem",
        Path("C:/ProgramData/threads_hust_cacert.pem"),
    ]
    for dst in candidates:
        if not str(dst).isascii():
            continue
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            if not dst.exists() or dst.stat().st_size != src.stat().st_size:
                shutil.copy2(src, dst)
            return str(dst)
        except OSError:
            continue
    return None


class ThreadsClientError(RuntimeError):
    """Raised when Threads returns an unrecoverable upstream or block error."""


def _random_token(length: int) -> str:
    return "".join(secrets.choice(_TOKEN_CHARS) for _ in range(length))


@dataclass(slots=True)
class HttpResponse:
    status_code: int
    text: str
    url: str


class ThreadsClient:
    """Dual-transport Threads GraphQL + SSR client with proxy quarantine and auto-doc_id refresh."""

    def __init__(
        self,
        *,
        proxy: str | None = None,
        proxies_file: Path | None = None,
        proxy_pool: ProxyPool | None = None,
        accept_language: str = "vi-VN,vi;q=0.9,en-US;q=0.8",
        delay_range: tuple[float, float] = (0.45, 0.95),
        timeout: int = 12,
        max_retries: int = 3,
    ) -> None:
        self.proxy_pool = proxy_pool or ProxyPool.from_sources(
            proxy=proxy or os.getenv("THREADS_PROXY") or os.getenv("THREADS_PROXIES"),
            proxies_file=proxies_file,
        )
        self.accept_language = accept_language
        self.delay_range = delay_range
        self.timeout = timeout
        self.max_retries = max_retries
        self.queries = clone_default_queries()
        self._csrf = _random_token(32)
        self._lsd = "AV" + _random_token(9)
        self._bundle_refreshed = False
        self._curl_disabled = False
        self._ca_bundle = _resolve_ascii_ca_bundle()
        self._owner_tid = threading.get_ident()
        self._thread_local = threading.local()
        self._state_lock = threading.Lock()
        self._metrics_lock = threading.Lock()
        self._bundle_lock = threading.Lock()
        self._user_id_lock = threading.Lock()
        self._view_cache_lock = threading.Lock()
        self._rate_lock = threading.Lock()
        self._next_slot_ts = 0.0
        self._session_gen = 0
        self._consecutive_curl_failures = 0
        self._metrics: dict[str, int] = {"ok": 0, "retried": 0, "failed": 0, "throttled": 0}
        self._view_count_cache: dict[str, int] = {}
        self._user_id_cache: dict[str, str] = {}
        self._identity_pool = TLSFingerprintPool()
        self._current_identity = self._identity_pool.next_identity()
        avg_delay = max(sum(delay_range) / 2.0, 0.15)
        self._rate_limiter = AdaptiveTokenBucket(
            base_rps=min(max(1.0 / avg_delay, 1.2), 4.0),
            min_rps=0.35,
            max_rps=6.5,
            burst=4.0,
        )
        self._circuit_breaker = SurfaceCircuitBreaker(failure_threshold=6, reset_timeout=18.0)
        self._current_proxy: str | None = self.proxy_pool.next_proxy()
        self._session = self._build_session(self._current_proxy)

    def _build_session(self, proxy_url: str | None = None) -> Any:
        if not self._curl_disabled and HAS_CURL_CFFI and curl_requests is not None:
            ident = self._identity_pool.next_identity()
            self._current_identity = ident
            sess = None
            for target_imp in (ident.impersonate, "chrome"):
                try:
                    kwargs: dict[str, Any] = {"impersonate": target_imp}
                    if self._ca_bundle:
                        kwargs["verify"] = self._ca_bundle
                    sess = curl_requests.Session(**kwargs)
                    break
                except Exception:
                    self._identity_pool.mark_unsupported(target_imp)
            if sess is None:
                return None
            eff_proxy = proxy_url if proxy_url is not None else self._current_proxy
            if eff_proxy:
                sess.proxies = {"http": eff_proxy, "https": eff_proxy}
            sess.cookies.set("csrftoken", self._csrf, domain=".threads.com")
            return sess
        return None

    def _get_session(self) -> Any:
        if self._curl_disabled:
            return None
        if threading.get_ident() == self._owner_tid:
            return self._session
        sess = getattr(self._thread_local, "session", None)
        sess_gen = getattr(self._thread_local, "session_gen", -1)
        if sess is None or sess_gen != self._session_gen:
            worker_proxy = (
                self.proxy_pool.next_proxy()
                if len(self.proxy_pool) > 1
                else self._current_proxy
            )
            sess = self._build_session(worker_proxy)
            self._thread_local.session = sess
            self._thread_local.session_gen = self._session_gen
        return sess

    def _rotate_session(self, *, quarantine_current: bool = False) -> None:
        with self._state_lock:
            if quarantine_current and self._current_proxy:
                self.proxy_pool.quarantine(self._current_proxy)
            self._current_proxy = self.proxy_pool.next_proxy()
            self._csrf = _random_token(32)
            self._lsd = "AV" + _random_token(9)
            self._session_gen += 1
            if threading.get_ident() == self._owner_tid:
                self._session = self._build_session(self._current_proxy)
            else:
                self._thread_local.session = self._build_session(self._current_proxy)
                self._thread_local.session_gen = self._session_gen

    def _pace_request(self) -> None:
        lo, hi = self.delay_range
        if hi <= 0:
            return
        self._rate_limiter.acquire(1.0)

    def telemetry(self) -> dict[str, Any]:
        """Expose live crawler health: AIMD rate limiter, circuit breakers, proxy pool, and HTTP counters."""
        with self._metrics_lock:
            metrics_copy = dict(self._metrics)
        return {
            "http_metrics": metrics_copy,
            "rate_limiter": self._rate_limiter.stats(),
            "circuit_breakers": self._circuit_breaker.stats(),
            "proxy_pool": self.proxy_pool.stats(),
        }

    def _sleep_jitter(self) -> None:
        self._pace_request()

    def _inc_metric(self, key: str, delta: int = 1) -> None:
        with self._metrics_lock:
            self._metrics[key] = self._metrics.get(key, 0) + delta

    @staticmethod
    def _is_real_curl_session(sess: Any) -> bool:
        return bool(HAS_CURL_CFFI and curl_requests is not None and isinstance(sess, curl_requests.Session))

    def _handle_curl_exception(self, sess: Any) -> bool:
        """Return True if caller should retry once with a rebuilt real curl_cffi session."""
        if not self._is_real_curl_session(sess):
            if threading.get_ident() == self._owner_tid:
                self._curl_disabled = True
                self._session = None
            else:
                self._thread_local.session = None
            return False

        with self._state_lock:
            self._consecutive_curl_failures += 1
            if self._consecutive_curl_failures >= 4:
                self._curl_disabled = True
                self._session = None
                self._thread_local.session = None
                return False

        rebuilt = self._build_session(self._current_proxy)
        if threading.get_ident() == self._owner_tid:
            self._session = rebuilt
        else:
            self._thread_local.session = rebuilt
            self._thread_local.session_gen = self._session_gen
        return rebuilt is not None

    def _urllib_open(self, req: urllib.request.Request) -> HttpResponse:
        opener = (
            urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": self._current_proxy, "https": self._current_proxy})
            )
            if self._current_proxy
            else urllib.request.build_opener()
        )
        for attempt in range(2):
            try:
                with opener.open(req, timeout=self.timeout) as resp:
                    body = resp.read().decode("utf-8", errors="replace")
                    return HttpResponse(resp.status, body, resp.geturl())
            except urllib.error.HTTPError as err:
                body = err.read().decode("utf-8", errors="replace")
                return HttpResponse(err.code, body, err.geturl())
            except urllib.error.URLError:
                if attempt == 0:
                    time.sleep(0.35)
                    continue
                raise
        raise RuntimeError("Unreachable urllib request state")

    def _http_get(self, url: str) -> HttpResponse:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            "Accept-Language": self.accept_language,
            "sec-fetch-dest": "document",
            "sec-fetch-mode": "navigate",
            "sec-fetch-site": "none",
            "upgrade-insecure-requests": "1",
        }
        for _ in range(2):
            sess = self._get_session()
            if sess is None:
                break
            try:
                resp = sess.get(
                    url,
                    headers=headers,
                    timeout=(4, max(self.timeout, 10)),
                    allow_redirects=True,
                )
                with self._state_lock:
                    self._consecutive_curl_failures = 0
                self._inc_metric("ok")
                self.proxy_pool.record_result(self._current_proxy, ok=True)
                return HttpResponse(resp.status_code, resp.text or "", str(resp.url or url))
            except Exception:
                if self._handle_curl_exception(sess):
                    continue
                break

        return self._urllib_open(urllib.request.Request(url, headers=headers))

    def _http_post_form(self, url: str, form_data: dict[str, str], headers: dict[str, str]) -> HttpResponse:
        for _ in range(2):
            sess = self._get_session()
            if sess is None:
                break
            try:
                resp = sess.post(
                    url,
                    data=form_data,
                    headers=headers,
                    timeout=(4, max(self.timeout, 10)),
                )
                with self._state_lock:
                    self._consecutive_curl_failures = 0
                self._inc_metric("ok")
                self.proxy_pool.record_result(self._current_proxy, ok=True)
                return HttpResponse(resp.status_code, resp.text or "", str(resp.url or url))
            except Exception:
                if self._handle_curl_exception(sess):
                    continue
                break

        encoded = urllib.parse.urlencode(form_data).encode("utf-8")
        return self._urllib_open(urllib.request.Request(url, data=encoded, headers=headers, method="POST"))

    def refresh_queries_from_live_bundles(self, max_bundles: int = 40) -> int:
        """Scan threads.com JS bundles concurrently to auto-update rotated GraphQL doc_ids."""
        with self._bundle_lock:
            if self._bundle_refreshed:
                return 0
            resp = self._http_get(f"{BASE_URL}/")
            if resp.status_code != 200:
                return 0
            normalized = resp.text.replace("\\/", "/")
            bundle_urls = list(dict.fromkeys(_BUNDLE_RE.findall(normalized)))[:max_bundles]
            updated = 0
            target_queries = set(self.queries.keys())
            found_queries: set[str] = set()

            def _fetch_bundle(b_url: str) -> dict[str, dict[str, Any]]:
                try:
                    js_resp = self._http_get(b_url)
                except Exception:
                    return {}
                if js_resp.status_code != 200 or "_threadsRelayOperation" not in js_resp.text:
                    return {}
                return parse_queries_from_js_bundle(js_resp.text)

            with ThreadPoolExecutor(max_workers=min(6, max(1, len(bundle_urls)))) as pool:
                for found in pool.map(_fetch_bundle, bundle_urls):
                    for q_name, q_spec in found.items():
                        if q_name in self.queries and q_spec.get("doc_id") and q_spec.get("providers"):
                            self.queries[q_name]["doc_id"] = q_spec["doc_id"]
                            self.queries[q_name]["providers"] = q_spec["providers"]
                            found_queries.add(q_name)
                            updated += 1
                    if found_queries >= target_queries:
                        break
            self._bundle_refreshed = True
            return updated

    def graphql(
        self,
        query_name: str,
        *,
        variables: dict[str, Any],
        allow_bundle_refresh: bool = True,
    ) -> dict[str, Any]:
        spec = self.queries[query_name]
        full_vars = build_variables(query_name, queries=self.queries, **variables)
        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 1):
            form = {
                "doc_id": spec["doc_id"],
                "variables": json.dumps(full_vars, separators=(",", ":")),
                "fb_api_req_friendly_name": query_name,
                "fb_api_caller_class": "RelayModern",
                "server_timestamps": "true",
                "lsd": self._lsd,
                "__a": "1",
                "__comet_req": "29",
                "__user": "0",
                "av": "0",
            }
            headers = {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                ),
                "accept": "*/*",
                "accept-language": self.accept_language,
                "content-type": "application/x-www-form-urlencoded",
                "origin": BASE_URL,
                "referer": f"{BASE_URL}/",
                "Cookie": f"csrftoken={self._csrf}",
                "sec-fetch-dest": "empty",
                "sec-fetch-mode": "cors",
                "sec-fetch-site": "same-origin",
                "x-asbd-id": ASBD_ID,
                "x-csrftoken": self._csrf,
                "x-fb-friendly-name": query_name,
                "x-fb-lsd": self._lsd,
                "x-ig-app-id": APP_ID,
                "x-logged-out-threads-migrated-request": "true",
            }
            if spec.get("root"):
                headers["x-root-field-name"] = spec["root"]

            try:
                resp = self._http_post_form(GRAPHQL_URL, form, headers)
            except Exception as exc:
                last_error = exc
                self._inc_metric("retried")
                self._rotate_session(quarantine_current=True)
                time.sleep(min(2**attempt, 8))
                continue

            if resp.status_code in (401, 403, 429):
                last_error = ThreadsClientError(f"Blocked HTTP {resp.status_code} on {query_name}")
                self._inc_metric("retried")
                self._inc_metric("throttled")
                self._rate_limiter.on_throttle()
                self._circuit_breaker.record_failure(f"graphql:{query_name}")
                self._rotate_session(quarantine_current=True)
                time.sleep(min((2**attempt) + random.uniform(0.15, 0.75), 10.0))
                continue

            if resp.status_code >= 500:
                last_error = ThreadsClientError(f"Upstream HTTP {resp.status_code} on {query_name}")
                self._inc_metric("retried")
                self._rate_limiter.on_throttle(retry_after=1.2)
                self._circuit_breaker.record_failure(f"graphql:{query_name}")
                time.sleep(min((2**attempt) + random.uniform(0.1, 0.5), 8.0))
                continue

            try:
                payload = json.loads(resp.text)
            except json.JSONDecodeError as exc:
                last_error = ThreadsClientError(f"Non-JSON response on {query_name}: {exc}")
                self._inc_metric("retried")
                self._rotate_session(quarantine_current=True)
                time.sleep(min(2**attempt, 8))
                continue

            data = payload.get("data")
            if isinstance(data, dict):
                self._rate_limiter.on_success()
                self._circuit_breaker.record_success(f"graphql:{query_name}")
                return data

            errors = payload.get("errors") or []
            last_error = ThreadsClientError(f"GraphQL execution error on {query_name}: {errors}")
            if allow_bundle_refresh and not self._bundle_refreshed:
                if self.refresh_queries_from_live_bundles() > 0:
                    spec = self.queries[query_name]
                    full_vars = build_variables(query_name, queries=self.queries, **variables)
                    continue
            time.sleep(min(2**attempt, 6))

        self._inc_metric("failed")
        raise ThreadsClientError(str(last_error or f"Unknown failure on {query_name}"))

    def crawl_platform_feed(
        self,
        *,
        country: str = "VN",
        max_pages: int = 5,
    ) -> list[ThreadsPost]:
        """Crawl Threads logged-out 'For You' / Trending platform feed localized to `country`."""
        all_posts: list[ThreadsPost] = []
        seen_ids: set[str] = set()
        cursor: str | None = None

        try:
            for page_idx in range(max_pages):
                q_name = (
                    "BarcelonaLoggedOutFeedPaginationQuery"
                    if cursor
                    else "BarcelonaLoggedOutFeedContainerQuery"
                )
                data = self.graphql(
                    q_name,
                    variables={
                        "after": cursor,
                        "before": None,
                        "first": 10,
                        "last": None,
                        "injected_media_ids": None,
                        "specified_country": country,
                    },
                )
                connection = data.get("feedData") or {}
                edges = connection.get("edges") or []
                batch = extract_posts_from_edges(
                    edges,
                    source_surface=f"platform_feed_{country.lower()}",
                    source_query=f"country={country}",
                )
                for post in batch:
                    if post.id not in seen_ids:
                        seen_ids.add(post.id)
                        all_posts.append(post)
                next_cursor, has_more = extract_page_info(connection)
                if not has_more or not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor
                if page_idx + 1 < max_pages:
                    self._sleep_jitter()
        except ThreadsClientError:
            pass

        if not all_posts:
            resp = self._http_get(f"{BASE_URL}/")
            preloaders = extract_relay_preloaders(resp.text)
            feed_data = (preloaders.get("BarcelonaLoggedOutFeedContainerQuery") or {}).get("feedData") or {}
            all_posts = extract_posts_from_edges(
                feed_data.get("edges") or [],
                source_surface=f"platform_feed_{country.lower()}",
                source_query="ssr_home",
            )
        return all_posts

    def crawl_search(
        self,
        query: str,
        *,
        search_mode: str = "keyword",
        sort: str = "top",
        tag_id: str | None = None,
        max_pages: int = 3,
        since_days: float | None = None,
    ) -> list[ThreadsPost]:
        """Search Threads posts by keyword or tag (`top` or `recent`), following cursors when exposed."""
        surface = "tags" if search_mode == "tag" else "default"
        recent = 1 if sort == "recent" else 0
        posts: list[ThreadsPost] = []
        seen_ids: set[str] = set()
        cursor: str | None = None

        try:
            for page_idx in range(max_pages):
                data = self.graphql(
                    "BarcelonaSearchResultsRefetchableQuery",
                    variables={
                        "after": cursor,
                        "before": None,
                        "first": 25,
                        "last": None,
                        "meta_place_id": None,
                        "pinned_ids": None,
                        "power_search_info": None,
                        "tagID": tag_id,
                        "trend_fbid": None,
                        "has_communities": False,
                        "has_community_green_dot": False,
                        "has_favicons": False,
                        "has_live_chats": False,
                        "has_serp_header": False,
                        "query": query,
                        "search_surface": surface,
                        "recent": recent,
                    },
                )
                sr = data.get("searchResults") or {}
                edges = sr.get("edges") or []
                batch = extract_posts_from_edges(
                    edges,
                    source_surface=f"search_{search_mode}_{sort}",
                    source_query=query,
                )
                added_on_page = 0
                for post in batch:
                    if post.id not in seen_ids:
                        seen_ids.add(post.id)
                        posts.append(post)
                        added_on_page += 1
                if added_on_page == 0:
                    break
                if sort == "recent" and since_days is not None and batch:
                    dated = [p for p in batch if p.age_days is not None]
                    if dated and all(p.age_days is not None and p.age_days > since_days + 3.0 for p in dated):
                        break
                next_cursor, has_more = extract_page_info(sr)
                if not next_cursor and edges and isinstance(edges[-1], dict):
                    edge_cursor = edges[-1].get("cursor")
                    if isinstance(edge_cursor, str) and edge_cursor.strip():
                        next_cursor = edge_cursor
                if not has_more or not next_cursor or next_cursor == cursor:
                    break
                cursor = next_cursor
                if page_idx + 1 < max_pages:
                    self._sleep_jitter()
        except ThreadsClientError:
            pass

        if not posts:
            url = f"{BASE_URL}/search?q={urllib.parse.quote(query)}"
            if search_mode == "tag":
                url += "&serp_type=tags"
            if sort == "recent":
                url += "&filter=latest"
            resp = self._http_get(url)
            preloaders = extract_relay_preloaders(resp.text)
            sr = (preloaders.get("BarcelonaSearchResultsQuery") or {}).get("searchResults") or {}
            posts = extract_posts_from_edges(
                sr.get("edges") or [],
                source_surface=f"search_{search_mode}_{sort}_ssr",
                source_query=query,
            )
        return posts

    def crawl_search_batch(
        self,
        tasks: list[tuple[str, str, str]],
        *,
        max_pages: int = 3,
        since_days: float | None = None,
        workers: int = 6,
    ) -> list[ThreadsPost]:
        """Execute deduplicated (query, search_mode, sort) searches concurrently."""
        deduped_tasks: list[tuple[str, str, str]] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for q, mode, sort in tasks:
            clean_q = q.strip()
            if not clean_q:
                continue
            key = (clean_q.lower(), mode, sort)
            if key not in seen_keys:
                seen_keys.add(key)
                deduped_tasks.append((clean_q, mode, sort))
        if not deduped_tasks:
            return []

        def _run_one(item: tuple[str, str, str]) -> list[ThreadsPost]:
            q, mode, sort = item
            self._pace_request()
            try:
                return self.crawl_search(
                    q,
                    search_mode=mode,
                    sort=sort,
                    max_pages=max_pages,
                    since_days=since_days,
                )
            except Exception:
                return []

        collected: list[ThreadsPost] = []
        if workers > 1 and len(deduped_tasks) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(deduped_tasks))) as pool:
                for batch in pool.map(_run_one, deduped_tasks):
                    collected.extend(batch)
        else:
            for t in deduped_tasks:
                collected.extend(_run_one(t))
        return collected

    def discover_post_codes_from_web(
        self,
        dork_queries: list[str],
        *,
        max_codes_per_query: int = 8,
        include_bing: bool = False,
        workers: int = 4,
    ) -> list[tuple[str, str]]:
        """Discover indexed threads.com post shortcodes via DuckDuckGo (and optionally Bing) search."""
        def _query_one(q: str) -> list[tuple[str, str]]:
            search_q = f"site:threads.com {q}"
            url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(search_q)}"
            req = urllib.request.Request(
                url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
                    ),
                    "Accept-Language": self.accept_language,
                },
            )
            hits: list[tuple[str, str]] = []
            local_seen: set[str] = set()
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    html = resp.read().decode("utf-8", errors="replace")
                for code in _DDG_CODE_RE.findall(html):
                    if code not in local_seen:
                        local_seen.add(code)
                        hits.append((code, q))
                        if len(hits) >= max_codes_per_query:
                            break
            except Exception:
                pass

            if include_bing and len(hits) < max_codes_per_query:
                bing_url = f"https://www.bing.com/search?q={urllib.parse.quote(search_q)}&count=20"
                try:
                    b_resp = self._http_get(bing_url)
                    if b_resp.status_code == 200:
                        for code in _WEB_POST_CODE_RE.findall(b_resp.text):
                            if code not in local_seen:
                                local_seen.add(code)
                                hits.append((code, q))
                                if len(hits) >= max_codes_per_query:
                                    break
                except Exception:
                    pass
            return hits

        discovered: list[tuple[str, str]] = []
        seen_codes: set[str] = set()
        if workers > 1 and len(dork_queries) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(dork_queries))) as pool:
                for batch in pool.map(_query_one, dork_queries):
                    for code, q in batch:
                        if code not in seen_codes:
                            seen_codes.add(code)
                            discovered.append((code, q))
        else:
            for q in dork_queries:
                self._sleep_jitter()
                for code, q_lbl in _query_one(q):
                    if code not in seen_codes:
                        seen_codes.add(code)
                        discovered.append((code, q_lbl))
        return discovered

    def crawl_search_users(self, query: str, *, limit: int = 30) -> list[UserAccountSummary]:
        """Discover Threads user accounts / community pages matching `query`."""
        data = self.graphql(
            "BarcelonaSearchUserResultsQuery",
            variables={
                "query": query,
                "search_surface": "default",
                "after": None,
                "before": None,
                "first": min(max(limit, 1), 50),
                "last": None,
            },
        )
        return parse_user_search_results(data, limit=limit)

    def crawl_search_users_batch(
        self,
        queries: list[str],
        *,
        limit: int = 30,
        workers: int = 4,
    ) -> list[UserAccountSummary]:
        """Search user accounts across multiple queries concurrently."""
        clean_queries = list(dict.fromkeys(q.strip() for q in queries if q and q.strip()))
        if not clean_queries:
            return []

        def _run_u(q: str) -> list[UserAccountSummary]:
            self._pace_request()
            try:
                return self.crawl_search_users(q, limit=limit)
            except Exception:
                return []

        found: dict[str, UserAccountSummary] = {}
        if workers > 1 and len(clean_queries) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(clean_queries))) as pool:
                for users in pool.map(_run_u, clean_queries):
                    for u in users:
                        found.setdefault(u.id, u)
        else:
            for q in clean_queries:
                for u in _run_u(q):
                    found.setdefault(u.id, u)
        return list(found.values())

    def crawl_tag_with_counts(self, tag_name: str) -> tuple[TagStats, list[ThreadsPost]]:
        """Fetch hashtag posts plus total & recent thread counts from /tag/<name>."""
        clean_tag = tag_name.strip().lstrip("#")
        posts = self.crawl_search(clean_tag, search_mode="tag", sort="top")
        resp = self._http_get(f"{BASE_URL}/tag/{urllib.parse.quote(clean_tag, safe='')}")
        stats = parse_tag_counts_from_html(clean_tag, resp.text)
        return stats, posts

    def fetch_post_details(self, post_ref: str) -> ThreadsPost | None:
        """Fetch fresh engagement metrics for a post by code, numeric ID, or URL."""
        code = extract_code_from_ref(post_ref)
        if not code:
            return None

        # Prefer single-GET SSR /t/<code> first (fast, avoids GraphQL doc_id rotation stalls)
        resp = self._http_get(f"{BASE_URL}/t/{code}")
        if resp.status_code == 200 and "/login" not in resp.url:
            view_count = extract_view_count_from_html(resp.text)
            if view_count is not None:
                with self._view_cache_lock:
                    self._view_count_cache[code] = view_count
            preloaders = extract_relay_preloaders(resp.text)
            target = (preloaders.get("BarcelonaPostPageTargetQuery") or {}).get("media")
            if isinstance(target, dict) and target.get("pk"):
                post = parse_raw_post(target, source_surface="snapshot_refresh", source_query=code)
                if post:
                    if post.metrics.view_count is None and view_count is not None:
                        post.metrics.view_count = view_count
                    downward = preloaders.get("BarcelonaPostPageDownwardQuery") or {}
                    replies = extract_replies_from_downward_data(downward)
                    if replies:
                        post.replies_sample = replies
                    return post

        try:
            post_id = post_ref if post_ref.isdigit() else code_to_id(code)
            data = self.graphql(
                "BarcelonaPostPageTargetQuery",
                variables={"postID": post_id},
                allow_bundle_refresh=False,
            )
            media = data.get("media")
            if isinstance(media, dict) and media.get("pk"):
                return parse_raw_post(media, source_surface="snapshot_refresh", source_query=code)
        except (ThreadsClientError, ValueError):
            pass
        return None

    def fetch_posts_details_batch(
        self,
        post_refs: list[str],
        *,
        workers: int = 6,
    ) -> dict[str, ThreadsPost]:
        """Fetch SSR/GraphQL details for multiple post codes/IDs concurrently."""
        clean_refs = list(dict.fromkeys(r.strip() for r in post_refs if r and r.strip()))
        if not clean_refs:
            return {}

        def _fetch_one(ref: str) -> tuple[str, ThreadsPost | None]:
            self._pace_request()
            try:
                return ref, self.fetch_post_details(ref)
            except Exception:
                return ref, None

        out: dict[str, ThreadsPost] = {}
        if workers > 1 and len(clean_refs) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(clean_refs))) as pool:
                for ref, post in pool.map(_fetch_one, clean_refs):
                    if post is not None:
                        out[ref] = post
        else:
            for ref in clean_refs:
                _, post = _fetch_one(ref)
                if post is not None:
                    out[ref] = post
        return out

    def crawl_related_posts(
        self,
        post_ref: str,
        *,
        owner_id: str | None = None,
        post_id: str | None = None,
        owner_posts_count: int = 4,
        skip_owner_threads: bool = False,
    ) -> list[ThreadsPost]:
        """Snowball related viral posts & optional author posts recommended under `post_ref`."""
        code = extract_code_from_ref(post_ref)
        if not code:
            return []
        resolved_post_id = post_id or (post_ref if post_ref.isdigit() else code_to_id(code))
        resolved_owner_id = owner_id
        if resolved_owner_id is None and not skip_owner_threads:
            target = self.fetch_post_details(resolved_post_id)
            resolved_owner_id = target.author_id if target else None

        data = self.graphql(
            "BarcelonaLoggedOutRelatedPostsQuery",
            variables={
                "targetPostID": resolved_post_id,
                "ownerID": resolved_owner_id,
                "ownerPostsCount": owner_posts_count,
                "relatedPostIgids": None,
                "skipOwnerThreads": skip_owner_threads or (resolved_owner_id is None),
                "skipRelatedPosts": False,
                "trendingKeyword": None,
            },
        )
        related_raw = (data.get("relatedPosts") or {}).get("threads") or []
        owner_edges = (data.get("ownerThreads") or {}).get("edges") or []
        out = extract_posts_from_edges(
            related_raw + owner_edges,
            source_surface="related_snowball",
            source_query=code,
        )
        return [p for p in out if p.id != resolved_post_id]

    def crawl_related_batch(
        self,
        seeds: list[ThreadsPost | str],
        *,
        owner_posts_count: int = 4,
        skip_owner_threads: bool = False,
        workers: int = 4,
    ) -> list[ThreadsPost]:
        """Snowball related posts concurrently from ThreadsPost objects or post refs."""
        if not seeds:
            return []

        def _run_seed(seed: ThreadsPost | str) -> list[ThreadsPost]:
            self._pace_request()
            try:
                if isinstance(seed, ThreadsPost):
                    return self.crawl_related_posts(
                        seed.code,
                        post_id=seed.id,
                        owner_id=seed.author_id,
                        owner_posts_count=owner_posts_count,
                        skip_owner_threads=skip_owner_threads,
                    )
                return self.crawl_related_posts(
                    seed,
                    owner_posts_count=owner_posts_count,
                    skip_owner_threads=skip_owner_threads,
                )
            except Exception:
                return []

        collected: list[ThreadsPost] = []
        if workers > 1 and len(seeds) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(seeds))) as pool:
                for batch in pool.map(_run_seed, seeds):
                    collected.extend(batch)
        else:
            for s in seeds:
                collected.extend(_run_seed(s))
        return collected

    def resolve_user_id(self, username: str) -> str | None:
        clean_user = username.strip().lstrip("@").lower()
        if not clean_user:
            return None
        with self._user_id_lock:
            cached = self._user_id_cache.get(clean_user)
        if cached:
            return cached

        try:
            data = self.graphql(
                "BarcelonaUsernameHovercardImplDirectQuery",
                variables={"username": clean_user},
            )
            user = data.get("user") or {}
            uid = user.get("pk") or user.get("id")
            if uid:
                uid_str = str(uid)
                with self._user_id_lock:
                    self._user_id_cache[clean_user] = uid_str
                return uid_str
        except ThreadsClientError:
            pass

        resp = self._http_get(f"{BASE_URL}/@{urllib.parse.quote(clean_user)}")
        preloaders = extract_relay_preloaders(resp.text)
        for pdata in preloaders.values():
            if isinstance(pdata, dict):
                user = pdata.get("user") or pdata.get("userData", {}).get("user")
                if isinstance(user, dict) and (user.get("pk") or user.get("id")):
                    uid_str = str(user.get("pk") or user.get("id"))
                    with self._user_id_lock:
                        self._user_id_cache[clean_user] = uid_str
                    return uid_str
        return None

    def _crawl_profile_tab(
        self,
        *,
        query_name: str,
        user_id: str,
        clean_user: str,
        surface: str,
        max_pages: int,
        page_size: int = 25,
        since_days: float | None = None,
    ) -> list[ThreadsPost]:
        posts: list[ThreadsPost] = []
        seen_ids: set[str] = set()
        cursor: str | None = None

        for page_idx in range(max_pages):
            data = self.graphql(
                query_name,
                variables={
                    "after": cursor,
                    "before": None,
                    "first": page_size,
                    "last": None,
                    "userID": user_id,
                },
            )
            conn = data.get("mediaData") or {}
            edges = conn.get("edges") or []
            batch = extract_posts_from_edges(
                edges,
                source_surface=surface,
                source_query=f"@{clean_user}",
            )
            for post in batch:
                if post.id not in seen_ids:
                    seen_ids.add(post.id)
                    posts.append(post)
            if since_days is not None and batch:
                non_pinned = [
                    p for p in batch if not p.is_pinned and p.age_days is not None
                ]
                if non_pinned and all(p.age_days is not None and p.age_days > since_days + 7.0 for p in non_pinned):
                    break
            next_cursor, has_more = extract_page_info(conn)
            if not has_more or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
            if page_idx + 1 < max_pages:
                self._sleep_jitter()
        return posts

    def crawl_user_profile(
        self,
        username: str,
        *,
        max_pages: int = 3,
        include_replies: bool = False,
        include_reposts: bool = False,
        include_media: bool = False,
        since_days: float | None = None,
    ) -> list[ThreadsPost]:
        """Crawl Threads, and optionally Replies/Reposts/Media tabs, from a public profile."""
        clean_user = username.strip().lstrip("@").lower()
        user_id = self.resolve_user_id(clean_user)
        if not user_id:
            return []

        tabs: list[tuple[str, str, int]] = [
            ("BarcelonaProfileThreadsTabRefetchableDirectQuery", "profile", 25),
        ]
        if include_replies:
            tabs.append(("BarcelonaProfileRepliesTabRefetchableDirectQuery", "profile_replies", 25))
        if include_reposts:
            tabs.append(("BarcelonaProfileRepostsTabRefetchableDirectQuery", "profile_reposts", 25))
        if include_media:
            tabs.append(("BarcelonaProfileMediaTabRefetchableDirectQuery", "profile_media", 15))

        collected: list[ThreadsPost] = []
        seen: set[str] = set()
        for q_name, surf, pg_size in tabs:
            try:
                batch = self._crawl_profile_tab(
                    query_name=q_name,
                    user_id=user_id,
                    clean_user=clean_user,
                    surface=surf,
                    max_pages=max_pages,
                    page_size=pg_size,
                    since_days=since_days,
                )
            except ThreadsClientError:
                continue
            for post in batch:
                if post.id not in seen:
                    seen.add(post.id)
                    collected.append(post)
        return collected

    def crawl_profiles_batch(
        self,
        usernames: list[str],
        *,
        max_pages: int = 3,
        include_replies: bool = False,
        include_reposts: bool = False,
        include_media: bool = False,
        since_days: float | None = None,
        workers: int = 4,
    ) -> list[ThreadsPost]:
        """Crawl multiple public profiles concurrently."""
        clean_users = list(dict.fromkeys(u.strip().lstrip("@").lower() for u in usernames if u and u.strip()))
        if not clean_users:
            return []

        def _crawl_one(uname: str) -> list[ThreadsPost]:
            self._pace_request()
            try:
                return self.crawl_user_profile(
                    uname,
                    max_pages=max_pages,
                    include_replies=include_replies,
                    include_reposts=include_reposts,
                    include_media=include_media,
                    since_days=since_days,
                )
            except Exception:
                return []

        collected: list[ThreadsPost] = []
        if workers > 1 and len(clean_users) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(clean_users))) as pool:
                for batch in pool.map(_crawl_one, clean_users):
                    collected.extend(batch)
        else:
            for uname in clean_users:
                collected.extend(_crawl_one(uname))
        return collected

    def crawl_post_replies(
        self,
        post_ref: str,
        *,
        max_replies: int = 35,
        expected_reply_count: int | None = None,
    ) -> list[ReplySample]:
        """Fetch top, recent, and unreplied comment trees for a post using SSR page variants."""
        code = extract_code_from_ref(post_ref)
        if not code:
            return []

        variants = ["", "?sort_order=recent", "?filter_type=unreplied_to", "?sort_order=top"]
        merged: list[ReplySample] = []
        seen_ids: set[str] = set()

        for idx, suffix in enumerate(variants):
            if len(merged) >= max_replies:
                break
            resp = self._http_get(f"{BASE_URL}/t/{code}{suffix}")
            if resp.status_code in (429, 403):
                self._rate_limiter.on_throttle()
                continue
            if resp.status_code != 200 or "/login" in resp.url:
                continue
            self._rate_limiter.on_success()
            if idx == 0:
                vc = extract_view_count_from_html(resp.text)
                if vc is not None:
                    with self._view_cache_lock:
                        self._view_count_cache[code] = vc
            preloaders = extract_relay_preloaders(resp.text)
            downward = preloaders.get("BarcelonaPostPageDownwardQuery") or {}
            before_cnt = len(merged)
            for reply in extract_replies_from_downward_data(downward):
                if reply.id not in seen_ids:
                    seen_ids.add(reply.id)
                    merged.append(reply)
                    if len(merged) >= max_replies:
                        break
            if idx == 0 and expected_reply_count is not None and len(merged) >= min(max_replies, expected_reply_count):
                break
            # Early stop if last variant added 0 new replies after already checking top + recent
            if idx >= 2 and len(merged) == before_cnt:
                break
            if idx + 1 < len(variants) and len(merged) < max_replies:
                self._sleep_jitter()

        return merged

    def fetch_post_view_count(self, post_ref: str) -> int | None:
        """Fetch exact post view count via single-GET SSR /t/<code>."""
        code = extract_code_from_ref(post_ref)
        if not code:
            return None
        with self._view_cache_lock:
            cached = self._view_count_cache.get(code)
        if cached is not None:
            return cached
        for attempt in range(2):
            try:
                resp = self._http_get(f"{BASE_URL}/t/{code}")
            except Exception:
                if attempt == 0:
                    time.sleep(0.35)
                    continue
                return None
            if resp.status_code == 200 and "/login" not in resp.url:
                vc = extract_view_count_from_html(resp.text)
                if vc is not None:
                    with self._view_cache_lock:
                        self._view_count_cache[code] = vc
                return vc
            if resp.status_code in (429, 500, 502, 503, 504) and attempt == 0:
                time.sleep(0.5)
                continue
            return None
        return None

    def enrich_view_counts(
        self,
        posts: list[ThreadsPost],
        *,
        max_posts: int | None = None,
        workers: int = 6,
    ) -> int:
        """Hydrate `metrics.view_count` for posts missing view counts via parallel SSR /t/<code>."""
        if max_posts == 0:
            return 0
        targets = [
            p
            for p in posts
            if p.metrics.view_count is None and not p.metrics.is_like_count_hidden and p.code
        ]
        if max_posts is not None and max_posts > 0:
            targets = targets[:max_posts]
        if not targets:
            return 0

        updated = 0
        first = targets[0]
        vc0 = self.fetch_post_view_count(first.code)
        if vc0 is not None:
            first.metrics.view_count = vc0
            updated += 1

        remaining = targets[1:]
        if not remaining:
            return updated

        if workers > 1:
            def _fetch_one(p: ThreadsPost) -> int | None:
                return self.fetch_post_view_count(p.code)

            with ThreadPoolExecutor(max_workers=min(workers, len(remaining))) as pool:
                results = list(pool.map(_fetch_one, remaining))
            for post, vc in zip(remaining, results):
                if vc is not None:
                    post.metrics.view_count = vc
                    updated += 1
        else:
            for post in remaining:
                self._sleep_jitter()
                vc = self.fetch_post_view_count(post.code)
                if vc is not None:
                    post.metrics.view_count = vc
                    updated += 1
        return updated

    def enrich_replies_batch(
        self,
        posts: list[ThreadsPost],
        *,
        max_posts: int = 40,
        max_replies: int = 20,
        workers: int = 4,
    ) -> int:
        """Hydrate top replies for high-reply posts in parallel and update behavioral flags."""
        if max_posts <= 0:
            return 0
        targets = [p for p in posts if p.metrics.reply_count > 0 and not p.replies_sample][:max_posts]
        if not targets:
            return 0

        enriched = 0

        def _fetch_rep(p: ThreadsPost) -> list[ReplySample]:
            try:
                return self.crawl_post_replies(
                    p.code,
                    max_replies=max_replies,
                    expected_reply_count=p.metrics.reply_count,
                )
            except Exception:
                return []

        if workers > 1 and len(targets) > 1:
            with ThreadPoolExecutor(max_workers=min(workers, len(targets))) as pool:
                batches = list(pool.map(_fetch_rep, targets))
            for post, reps in zip(targets, batches):
                if post.metrics.view_count is None:
                    with self._view_cache_lock:
                        cached_vc = self._view_count_cache.get(post.code)
                    if cached_vc is not None:
                        post.metrics.view_count = cached_vc
                if reps:
                    post.replies_sample = reps
                    refresh_post_behavioral_flags(post)
                    enriched += 1
        else:
            for post in targets:
                reps = _fetch_rep(post)
                if post.metrics.view_count is None:
                    with self._view_cache_lock:
                        cached_vc = self._view_count_cache.get(post.code)
                    if cached_vc is not None:
                        post.metrics.view_count = cached_vc
                if reps:
                    post.replies_sample = reps
                    refresh_post_behavioral_flags(post)
                    enriched += 1
        return enriched
