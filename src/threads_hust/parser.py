from __future__ import annotations

import html as html_lib
import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.parse import quote, urlparse

from .models import (
    LinkPreview,
    PostMetrics,
    QuotedPostSummary,
    ReplySample,
    TagStats,
    ThreadsPost,
    UserAccountSummary,
)

BASE_URL = "https://www.threads.com"
_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
_INDEX = {c: i for i, c in enumerate(_ALPHABET)}
_MEDIA_TYPES = {19: "text", 1: "image", 2: "video", 8: "carousel", 18: "repost"}

_SCRIPT_RE = re.compile(
    r'<script\b(?=[^>]*application/json)[^>]*>(.*?)</script>',
    re.S,
)
_META_RE = re.compile(r'<meta\s+property="(og:[a-z:_]+)"\s+content="([^"]*)"')
_TAG_COUNT_RE = re.compile(r"([\d.,]+)\s*([KMB])?\s+(?:recent\s+)?threads?\b", re.I)
_TAG_SCALE = {"K": 1_000, "M": 1_000_000, "B": 1_000_000_000}
_GATING_RE = re.compile(r'BarcelonaLoggedOutExpansionGating"\s*,\s*\[\]\s*,\s*(\{[^}]+\})')
_VIEW_HTML_RE = re.compile(r'>\s*([\d.,]+)\s*([KMB]|Tr|N)?\s*(?:lượt\s+xem|views?)\s*<', re.I)
_VIEW_JSON_RE = re.compile(r'"(?:view_count|play_count)"\s*:\s*(\d+)')
_HASHTAG_RE = re.compile(r"(?<!\w)#([^\s#.,!?;:()\[\]{}\"']+)")
_POST_LINK_RE = re.compile(r"https?://(?:www\.)?threads\.(?:com|net)/@([^/]+)/post/([A-Za-z0-9_-]+)")
_AFFILIATE_RE = re.compile(
    r"(?:s\.shopee\.vn|shopee\.vn/s/|shp\.ee|lazada\.vn|s\.lazada\.vn|vt\.tiktok\.com|"
    r"tiki\.vn|link\s*(?:bio|dưới\s*cmt|duoi\s*cmt)|aff\.)",
    re.I,
)


def _sanitize_unicode_lines(s: str) -> str:
    return s.replace("\u2028", "\n").replace("\u2029", "\n").replace("\x85", "\n").replace("\x00", "")


def code_to_id(code: str) -> str:
    clean = (code or "").strip()
    if not clean:
        raise ValueError(f"Invalid Threads shortcode: {code!r}")
    value = 0
    for ch in clean:
        idx = _INDEX.get(ch)
        if idx is None:
            raise ValueError(f"Invalid Threads shortcode: {code!r}")
        value = value * 64 + idx
    return str(value)


def id_to_code(post_id: str) -> str:
    value = int(post_id)
    if value <= 0:
        return ""
    chars: list[str] = []
    while value > 0:
        value, rem = divmod(value, 64)
        chars.append(_ALPHABET[rem])
    return "".join(reversed(chars))


def extract_code_from_ref(post_ref: str) -> str:
    ref = (post_ref or "").strip()
    match = _POST_LINK_RE.search(ref)
    if match:
        return match.group(2)
    t_match = re.search(r"https?://(?:www\.)?threads\.(?:com|net)/t/([A-Za-z0-9_-]+)", ref)
    if t_match:
        return t_match.group(1)
    ref = ref.split("?", 1)[0].split("#", 1)[0].strip("/")
    if ref.isdigit():
        return id_to_code(ref)
    if "_" in ref and ref.split("_", 1)[0].isdigit():
        return id_to_code(ref.split("_", 1)[0])
    return ref


def _to_int(value: Any, default: int | None = 0) -> int | None:
    if value is None or isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_str(value: Any) -> str:
    if value is None:
        return ""
    return _sanitize_unicode_lines(str(value)).strip()


def epoch_to_iso(epoch: int | None) -> str | None:
    if not epoch:
        return None
    try:
        seconds = epoch / 1000 if epoch > 10_000_000_000 else epoch
        return datetime.fromtimestamp(seconds, timezone.utc).isoformat().replace("+00:00", "Z")
    except (OSError, OverflowError, ValueError):
        return None


def compute_age_days(epoch: int | None) -> float | None:
    if not epoch:
        return None
    seconds = epoch / 1000 if epoch > 10_000_000_000 else epoch
    now_epoch = datetime.now(timezone.utc).timestamp()
    return round(max((now_epoch - seconds) / 86400.0, 0.0), 3)


def _parse_compact_number(num_str: str, suffix: str | None = None) -> int | None:
    raw = (num_str or "").strip().replace(" ", "")
    if not raw:
        return None
    suf = (suffix or "").upper()
    scale_map = {"K": 1_000, "N": 1_000, "M": 1_000_000, "TR": 1_000_000, "B": 1_000_000_000}
    scale = scale_map.get(suf, 1)
    try:
        if scale > 1:
            # Handle both vi-VN decimal comma ("19,4K") and en-US decimal dot ("19.4K")
            if "," in raw and "." not in raw:
                val = float(raw.replace(",", "."))
            elif "." in raw and "," in raw:
                val = float(raw.replace(",", ""))
            else:
                val = float(raw)
            return int(round(val * scale))
        # Plain integer with possible thousands separators ("1,234" or "1.234")
        if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", raw):
            return int(raw.replace(",", "").replace(".", ""))
        return int(float(raw.replace(",", "")))
    except ValueError:
        return None


def extract_view_count_from_html(html: str) -> int | None:
    """Extract exact post view count from Threads SSR HTML (or compact DOM text fallback)."""
    if not html:
        return None
    match = _GATING_RE.search(html)
    if match:
        try:
            gating = json.loads(match.group(1))
        except json.JSONDecodeError:
            gating = None
        if isinstance(gating, dict):
            vc = _to_int(gating.get("view_counts"), default=None)
            if vc is not None and vc >= 0:
                return vc

    dom_match = _VIEW_HTML_RE.search(html)
    if dom_match:
        return _parse_compact_number(dom_match.group(1), dom_match.group(2))

    json_match = _VIEW_JSON_RE.search(html)
    if json_match:
        vc = _to_int(json_match.group(1), default=None)
        if vc is not None and vc >= 0:
            return vc
    return None


def detect_affiliate_signals(post: ThreadsPost) -> bool:
    """Detect affiliate marketing or reply-seeding links across text, URLs, and replies."""
    parts = [
        post.text or "",
        post.quoted_text or "",
        post.reposted_text or "",
        " ".join(post.links),
        " ".join(r.text for r in post.replies_sample),
    ]
    return any(_AFFILIATE_RE.search(part) for part in parts if part)


def refresh_post_behavioral_flags(post: ThreadsPost) -> ThreadsPost:
    """Synchronize derived behavioral flags (affiliate seeding, author self-replies, surfaces)."""
    post.has_affiliate_link = detect_affiliate_signals(post)
    author_lower = (post.author_username or "").strip().lower()
    if author_lower and author_lower != "unknown" and post.replies_sample:
        post.author_replied_self = any(
            (r.author_username or "").strip().lower() == author_lower
            for r in post.replies_sample
        )
    if post.source_surface and post.source_surface != "unknown":
        if post.source_surface not in post.source_surfaces_seen:
            post.source_surfaces_seen.append(post.source_surface)
    return post


def extract_relay_preloaders(html: str) -> dict[str, Any]:
    """Extract all RelayPrefetchedStreamCache payloads from threads.com SSR HTML."""
    preloaders: dict[str, Any] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            req_list = node.get("require")
            if isinstance(req_list, list):
                for entry in req_list:
                    if (
                        isinstance(entry, list)
                        and len(entry) >= 4
                        and entry[0] == "RelayPrefetchedStreamCache"
                        and isinstance(entry[3], list)
                        and len(entry[3]) >= 2
                    ):
                        key, payload = entry[3][0], entry[3][1]
                        if isinstance(key, str) and isinstance(payload, dict):
                            name = key.split("RelayPreloader")[0]
                            if name.startswith("adp_"):
                                name = name[4:]
                            result = (payload.get("__bbox") or {}).get("result") or {}
                            if isinstance(result, dict) and result.get("data") is not None:
                                if name not in preloaders:
                                    preloaders[name] = result["data"]
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    for match in _SCRIPT_RE.finditer(html or ""):
        raw = match.group(1).strip()
        if "RelayPrefetchedStreamCache" not in raw:
            continue
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError:
            continue
        walk(parsed)
    return preloaders


def _extract_links_and_preview(info: dict[str, Any]) -> tuple[list[str], LinkPreview | None]:
    links: list[str] = []
    preview_model: LinkPreview | None = None
    preview = info.get("link_preview_attachment")
    if isinstance(preview, dict) and isinstance(preview.get("url"), str):
        p_url = preview["url"].strip()
        if p_url:
            links.append(p_url)
            domain = urlparse(p_url).netloc or None
            title = _to_str(preview.get("title") or preview.get("display_url")) or None
            preview_model = LinkPreview(url=p_url, domain=domain, title=title)

    entities = ((info.get("text_with_entities") or {}).get("entities")) or []
    for entity in entities:
        if not isinstance(entity, dict):
            continue
        ext_url = (entity.get("external_url") or {}).get("url")
        if isinstance(ext_url, str) and ext_url not in links:
            links.append(ext_url)
    return links, preview_model


def _parse_quoted_post(quoted_raw: dict[str, Any]) -> QuotedPostSummary | None:
    if not quoted_raw:
        return None
    q_info = (
        quoted_raw.get("text_post_app_info")
        if isinstance(quoted_raw.get("text_post_app_info"), dict)
        else {}
    )
    q_user = quoted_raw.get("user") if isinstance(quoted_raw.get("user"), dict) else {}
    q_caption = quoted_raw.get("caption") if isinstance(quoted_raw.get("caption"), dict) else {}
    q_text = _to_str(q_caption.get("text") or quoted_raw.get("text"))
    if not q_text and not quoted_raw.get("code"):
        return None
    return QuotedPostSummary(
        id=_to_str(quoted_raw.get("pk") or _to_str(quoted_raw.get("id")).split("_")[0]) or None,
        code=_to_str(quoted_raw.get("code")) or None,
        author_username=_to_str(q_user.get("username")) or None,
        text=q_text,
        like_count=_to_int(quoted_raw.get("like_count"), default=0) or 0,
        reply_count=_to_int(q_info.get("direct_reply_count"), default=0) or 0,
        repost_count=_to_int(q_info.get("repost_count"), default=0) or 0,
    )


def parse_raw_post(
    raw: dict[str, Any],
    *,
    source_surface: str = "unknown",
    source_query: str = "",
) -> ThreadsPost | None:
    """Convert a raw Threads post object (GraphQL or SSR) into a ThreadsPost."""
    if not isinstance(raw, dict):
        return None
    post_id = _to_str(raw.get("pk") or _to_str(raw.get("id")).split("_")[0])
    code = _to_str(raw.get("code"))
    if not post_id and code:
        try:
            post_id = code_to_id(code)
        except (KeyError, ValueError):
            post_id = ""
    if not code and post_id.isdigit():
        code = id_to_code(post_id)
    if not post_id or not code:
        return None

    user = raw.get("user") if isinstance(raw.get("user"), dict) else {}
    username = _to_str(user.get("username")) or "unknown"
    info = raw.get("text_post_app_info") if isinstance(raw.get("text_post_app_info"), dict) else {}
    caption = raw.get("caption") if isinstance(raw.get("caption"), dict) else {}
    text = _to_str(caption.get("text") or raw.get("text"))

    share_info = info.get("share_info") if isinstance(info.get("share_info"), dict) else {}
    quoted_raw = share_info.get("quoted_post") if isinstance(share_info.get("quoted_post"), dict) else {}
    reposted_raw = share_info.get("reposted_post") if isinstance(share_info.get("reposted_post"), dict) else {}
    quoted_summary = _parse_quoted_post(quoted_raw)
    quoted_text = quoted_summary.text if quoted_summary else None
    reposted_text = _to_str((reposted_raw.get("caption") or {}).get("text")) or None

    tag_header = info.get("tag_header") if isinstance(info.get("tag_header"), dict) else {}
    topic_tag = _to_str(tag_header.get("display_name") or tag_header.get("name")) or None

    epoch = _to_int(raw.get("taken_at"), default=None)
    media_type_int = _to_int(raw.get("media_type"), default=19)
    media_type = _MEDIA_TYPES.get(media_type_int or 19, "text")
    carousel_media = raw.get("carousel_media") if isinstance(raw.get("carousel_media"), list) else []
    carousel_count = _to_int(raw.get("carousel_media_count"), default=None)
    if carousel_count is None:
        carousel_count = len(carousel_media)

    detection_raw = (
        raw.get("gen_ai_detection_method")
        if isinstance(raw.get("gen_ai_detection_method"), dict)
        else {}
    )
    ai_detection = _to_str(detection_raw.get("detection_method")).lower() or None
    if ai_detection == "none":
        ai_detection = None

    pinned_raw = (
        info.get("pinned_post_info") if isinstance(info.get("pinned_post_info"), dict) else {}
    )
    self_thread_count = _to_int(info.get("self_thread_count"), default=None)
    links, link_preview = _extract_links_and_preview(info)

    pvc_info = (
        info.get("public_view_count_card_attachment_info")
        if isinstance(info.get("public_view_count_card_attachment_info"), dict)
        else {}
    )
    raw_view_count: int | None = None
    for candidate in (
        _to_int(raw.get("view_count"), default=None),
        _to_int(info.get("view_count"), default=None),
        _to_int(info.get("impression_count"), default=None),
        _to_int(raw.get("play_count"), default=None),
        _parse_compact_number(_to_str(pvc_info.get("view_count_str"))),
    ):
        if candidate is not None and candidate >= 0:
            raw_view_count = candidate
            break

    metrics = PostMetrics(
        like_count=_to_int(raw.get("like_count"), default=0) or 0,
        reply_count=_to_int(info.get("direct_reply_count"), default=0) or 0,
        repost_count=_to_int(info.get("repost_count"), default=0) or 0,
        quote_count=_to_int(info.get("quote_count"), default=0) or 0,
        share_count=_to_int(info.get("reshare_count"), default=None),
        view_count=raw_view_count,
        is_like_count_hidden=bool(raw.get("like_and_view_counts_disabled")),
    )

    hashtags = list(dict.fromkeys(_HASHTAG_RE.findall(text)))
    url = f"{BASE_URL}/@{username}/post/{code}"
    follower_count = _to_int(user.get("follower_count"), default=None)

    post = ThreadsPost(
        id=post_id,
        code=code,
        url=url,
        author_username=username,
        author_name=_to_str(user.get("full_name")) or None,
        author_id=_to_str(user.get("pk") or user.get("id")) or None,
        author_verified=bool(user.get("is_verified")),
        author_followers=follower_count,
        text=text,
        language=_to_str(raw.get("detected_language")) or None,
        published_at=epoch_to_iso(epoch),
        published_epoch=epoch,
        media_type=media_type,
        carousel_count=carousel_count or 0,
        topic_tag=topic_tag,
        hashtags=hashtags,
        links=links,
        link_preview=link_preview,
        quoted_text=quoted_text,
        quoted_post=quoted_summary,
        reposted_text=reposted_text,
        ai_detection_method=ai_detection,
        reply_control=_to_str(info.get("reply_control")).lower() or None,
        is_pinned=bool(pinned_raw.get("is_pinned_to_profile")),
        is_self_thread=bool(self_thread_count and self_thread_count > 1),
        self_thread_count=self_thread_count,
        source_surface=source_surface,
        source_query=source_query,
        metrics=metrics,
        age_days=compute_age_days(epoch),
        source_surfaces_seen=[source_surface] if source_surface and source_surface != "unknown" else [],
    )
    post.engagement_velocity_per_hour = compute_velocity(post)
    return refresh_post_behavioral_flags(post)


def compute_velocity(post: ThreadsPost) -> float:
    """Compute weighted engagement per hour since publication."""
    if not post.published_epoch:
        return float(post.metrics.weighted_virality_score)
    now_epoch = datetime.now(timezone.utc).timestamp()
    pub_epoch = post.published_epoch / 1000 if post.published_epoch > 10_000_000_000 else post.published_epoch
    age_hours = max((now_epoch - pub_epoch) / 3600.0, 0.5)
    return round(post.metrics.weighted_virality_score / age_hours, 2)


def extract_thread_items_from_edge(edge: dict[str, Any]) -> list[dict[str, Any]]:
    """Handle all container shapes observed on threads.com feeds, search, and profiles."""
    if not isinstance(edge, dict):
        return []
    candidates: list[Any] = [
        edge.get("text_post_app_thread"),
        (edge.get("node") or {}).get("thread") if isinstance(edge.get("node"), dict) else None,
        edge.get("node"),
        edge,
    ]
    for container in candidates:
        if isinstance(container, dict) and isinstance(container.get("thread_items"), list):
            return container["thread_items"]
    return []


def extract_posts_from_edges(
    edges: list[dict[str, Any]],
    *,
    source_surface: str,
    source_query: str = "",
) -> list[ThreadsPost]:
    posts: list[ThreadsPost] = []
    seen_ids: set[str] = set()
    for edge in edges or []:
        for item in extract_thread_items_from_edge(edge):
            raw_post = item.get("post") if isinstance(item, dict) else None
            if not isinstance(raw_post, dict):
                continue
            parsed = parse_raw_post(
                raw_post,
                source_surface=source_surface,
                source_query=source_query,
            )
            if parsed and parsed.id not in seen_ids:
                seen_ids.add(parsed.id)
                posts.append(parsed)
    return posts


def extract_posts_deep_walk(
    payload: Any,
    *,
    source_surface: str,
    source_query: str = "",
) -> list[ThreadsPost]:
    """Fallback recursive walker for arbitrary GraphQL / Playwright intercepted JSON."""
    posts: list[ThreadsPost] = []
    seen_ids: set[str] = set()
    stack: list[Any] = [payload]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if "code" in node and ("caption" in node or "text_post_app_info" in node) and "user" in node:
                parsed = parse_raw_post(
                    node,
                    source_surface=source_surface,
                    source_query=source_query,
                )
                if parsed and parsed.id not in seen_ids:
                    seen_ids.add(parsed.id)
                    posts.append(parsed)
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return posts


def extract_replies_from_downward_data(data: dict[str, Any]) -> list[ReplySample]:
    """Extract top-level, pinned, and nested sub-replies from Threads downward SSR/GraphQL payloads."""
    info = ((data.get("media") or {}).get("text_post_app_info")) or {}
    replies: list[ReplySample] = []
    seen: set[str] = set()
    for key in ("pinned_replies", "direct_replies"):
        conn = info.get(key) or {}
        for edge in conn.get("edges") or []:
            node = (edge or {}).get("node") or {}
            items = node.get("thread_items") or []
            if not items:
                posts_conn = ((node.get("posts") or {}).get("edges")) or []
                items = [{"post": (pe or {}).get("node")} for pe in posts_conn]
            for item_idx, item in enumerate(items):
                raw = (item or {}).get("post") if isinstance(item, dict) else None
                if not isinstance(raw, dict):
                    continue
                parsed = parse_raw_post(raw, source_surface="reply")
                if not parsed or parsed.id in seen or not parsed.text:
                    continue
                seen.add(parsed.id)
                replies.append(
                    ReplySample(
                        id=parsed.id,
                        author_username=parsed.author_username,
                        author_name=parsed.author_name,
                        text=parsed.text,
                        like_count=parsed.metrics.like_count,
                        reply_count=parsed.metrics.reply_count,
                        published_at=parsed.published_at,
                        is_nested_reply=item_idx > 0,
                    )
                )
    return replies


def parse_user_search_results(data: dict[str, Any], limit: int = 30) -> list[UserAccountSummary]:
    users: list[UserAccountSummary] = []
    seen: set[str] = set()
    edges = ((data.get("searchResults") or {}).get("edges")) or []
    for edge in edges:
        node = (edge or {}).get("node") if isinstance(edge, dict) else None
        if not isinstance(node, dict):
            continue
        username = _to_str(node.get("username")).lower()
        uid = _to_str(node.get("pk") or node.get("id"))
        if not username or not uid or uid in seen:
            continue
        seen.add(uid)
        users.append(
            UserAccountSummary(
                id=uid,
                username=username,
                full_name=_to_str(node.get("full_name")) or None,
                biography=_to_str(node.get("biography")) or None,
                is_verified=bool(node.get("is_verified")),
                is_private=bool(node.get("text_post_app_is_private")),
                follower_count=_to_int(node.get("follower_count"), default=None),
                url=f"{BASE_URL}/@{username}",
            )
        )
        if len(users) >= limit:
            break
    return users


def _parse_rounded_count(text: str) -> int | None:
    match = _TAG_COUNT_RE.search(text or "")
    if not match:
        return None
    try:
        number = float(match.group(1).replace(",", ""))
    except ValueError:
        return None
    return int(round(number * _TAG_SCALE.get((match.group(2) or "").upper(), 1)))


def parse_tag_counts_from_html(tag_name: str, html: str, tag_id: str | None = None) -> TagStats:
    """Parse total and recent thread counts from a Threads /tag/<name> page's og metadata."""
    og = {k: html_lib.unescape(v) for k, v in _META_RE.findall(html or "")}
    title = og.get("og:title") or ""
    description = og.get("og:description") or ""
    total = _parse_rounded_count(title.split("·", 1)[1]) if "·" in title else None
    first_desc = description.split("·", 1)[0]
    recent = _parse_rounded_count(first_desc) if "recent" in first_desc.lower() else None
    return TagStats(
        name=tag_name,
        tag_id=tag_id,
        url=f"{BASE_URL}/tag/{quote(tag_name, safe='')}",
        total_threads_count=total,
        recent_threads_count=recent,
    )


def extract_page_info(connection: dict[str, Any] | None) -> tuple[str | None, bool]:
    info = (connection or {}).get("page_info") or {}
    return info.get("end_cursor"), bool(info.get("has_next_page"))
