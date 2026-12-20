from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from .filters import _merge_post_metadata, compute_content_fingerprint, deduplicate_posts
from .models import DeltaMetrics, PostSnapshot, ThreadsPost
from .parser import compute_age_days, refresh_post_behavioral_flags


class ProxyPool:
    """Thread-safe rotating proxy pool with temporary quarantine on blocks/errors."""

    def __init__(
        self,
        proxies: list[str] | None = None,
        *,
        quarantine_seconds: float = 180.0,
    ) -> None:
        cleaned = [p.strip() for p in (proxies or []) if p and p.strip()]
        self._proxies: list[str] = list(dict.fromkeys(cleaned))
        self._quarantine_until: dict[str, float] = {}
        self._quarantine_seconds = quarantine_seconds
        self._cursor = 0
        self._lock = threading.Lock()
        self._stats: dict[str, dict[str, int]] = {p: {"ok": 0, "fail": 0} for p in self._proxies}

    @classmethod
    def from_sources(
        cls,
        *,
        proxy: str | None = None,
        proxies_file: Path | None = None,
        quarantine_seconds: float = 180.0,
    ) -> ProxyPool:
        items: list[str] = []
        if proxy:
            items.extend(part.strip() for part in proxy.split(",") if part.strip())
        if proxies_file and proxies_file.exists():
            for line in proxies_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    items.append(line)
        return cls(items, quarantine_seconds=quarantine_seconds)

    def __len__(self) -> int:
        return len(self._proxies)

    def next_proxy(self) -> str | None:
        with self._lock:
            if not self._proxies:
                return None
            now = time.monotonic()
            total = len(self._proxies)
            for _ in range(total):
                candidate = self._proxies[self._cursor % total]
                self._cursor += 1
                if self._quarantine_until.get(candidate, 0.0) <= now:
                    return candidate
            # All proxies currently quarantined -> pick the one whose cooldown expires earliest
            return min(self._proxies, key=lambda p: self._quarantine_until.get(p, 0.0))

    def quarantine(self, proxy: str | None) -> None:
        if not proxy:
            return
        with self._lock:
            self._quarantine_until[proxy] = time.monotonic() + self._quarantine_seconds
            if proxy in self._stats:
                self._stats[proxy]["fail"] += 1

    def record_result(self, proxy: str | None, *, ok: bool) -> None:
        if not proxy:
            return
        with self._lock:
            bucket = self._stats.setdefault(proxy, {"ok": 0, "fail": 0})
            bucket["ok" if ok else "fail"] += 1

    def stats(self) -> dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            quarantined = sum(1 for p in self._proxies if self._quarantine_until.get(p, 0.0) > now)
            return {
                "total": len(self._proxies),
                "quarantined": quarantined,
                "proxies": {p: dict(v) for p, v in self._stats.items()},
            }


class CrawlStateStore:
    """SQLite longitudinal store for incremental crawling and snapshot delta velocity."""

    def __init__(self, db_path: Path = Path("cache/crawl_state.sqlite")) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA temp_store=MEMORY")
        self._conn.execute("PRAGMA cache_size=-16000")
        self._init_schema()

    @staticmethod
    def _norm_epoch(epoch: int | float | None) -> int | None:
        if epoch is None:
            return None
        val = int(epoch)
        return val // 1000 if val > 10_000_000_000 else val

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS posts (
                    post_id TEXT PRIMARY KEY,
                    code TEXT NOT NULL,
                    url TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    published_epoch INTEGER,
                    post_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS post_snapshots (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    post_id TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    captured_epoch REAL NOT NULL,
                    like_count INTEGER NOT NULL,
                    reply_count INTEGER NOT NULL,
                    repost_count INTEGER NOT NULL,
                    quote_count INTEGER NOT NULL,
                    share_count INTEGER,
                    view_count INTEGER,
                    weighted_virality_score INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_snapshots_post_time
                    ON post_snapshots(post_id, captured_epoch);
                CREATE TABLE IF NOT EXISTS query_checkpoints (
                    query_key TEXT PRIMARY KEY,
                    last_run_at TEXT NOT NULL,
                    last_count INTEGER NOT NULL
                );
                """
            )
            snap_cols = {
                row[1]
                for row in self._conn.execute("PRAGMA table_info(post_snapshots)").fetchall()
            }
            if "view_count" not in snap_cols:
                self._conn.execute("ALTER TABLE post_snapshots ADD COLUMN view_count INTEGER")

            post_cols = {
                row[1]
                for row in self._conn.execute("PRAGMA table_info(posts)").fetchall()
            }
            if "published_epoch" not in post_cols:
                self._conn.execute("ALTER TABLE posts ADD COLUMN published_epoch INTEGER")
            if "content_fingerprint" not in post_cols:
                self._conn.execute("ALTER TABLE posts ADD COLUMN content_fingerprint TEXT")

            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_published_epoch ON posts(published_epoch)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_code ON posts(code)"
            )
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_posts_fingerprint ON posts(content_fingerprint)"
            )
            missing_epoch = self._conn.execute(
                "SELECT post_id, post_json FROM posts WHERE published_epoch IS NULL"
            ).fetchall()
            for pid, raw_json in missing_epoch:
                try:
                    ep = self._norm_epoch(json.loads(raw_json).get("published_epoch"))
                except Exception:
                    ep = None
                if ep is not None:
                    self._conn.execute(
                        "UPDATE posts SET published_epoch = ? WHERE post_id = ?",
                        (ep, pid),
                    )
            self._conn.commit()

    def known_post_ids(self) -> set[str]:
        with self._lock:
            cur = self._conn.execute("SELECT post_id FROM posts")
            return {row[0] for row in cur.fetchall()}

    def record_posts(self, posts: Iterable[ThreadsPost]) -> list[ThreadsPost]:
        """Persist posts + snapshots and attach longitudinal DeltaMetrics to each post."""
        deduped_input = deduplicate_posts(posts, near_dedup=False)
        if not deduped_input:
            return []

        updated: list[ThreadsPost] = []
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat().replace("+00:00", "Z")
        now_epoch = now_dt.timestamp()

        with self._lock:
            existing_map: dict[str, tuple[str, str]] = {}
            post_ids = [p.id for p in deduped_input]
            for i in range(0, len(post_ids), 400):
                chunk = post_ids[i : i + 400]
                placeholders = ",".join("?" for _ in chunk)
                rows = self._conn.execute(
                    f"SELECT post_id, first_seen_at, post_json FROM posts WHERE post_id IN ({placeholders})",
                    chunk,
                ).fetchall()
                for pid, first_seen_at, raw_json in rows:
                    existing_map[pid] = (first_seen_at, raw_json)

            for post in deduped_input:
                existing = existing_map.get(post.id)
                if existing:
                    try:
                        prev_post = ThreadsPost.model_validate_json(existing[1])
                    except Exception:
                        prev_post = None
                    if prev_post is not None:
                        _merge_post_metadata(post, prev_post)
                        post.duplicate_cluster_size = max(
                            post.duplicate_cluster_size, prev_post.duplicate_cluster_size
                        )
                refresh_post_behavioral_flags(post)
                fp = post.content_fingerprint or compute_content_fingerprint(post)
                post.content_fingerprint = fp

                m = post.metrics
                last_row = self._conn.execute(
                    """
                    SELECT captured_epoch, like_count, reply_count, repost_count,
                           quote_count, share_count, weighted_virality_score, view_count
                    FROM post_snapshots
                    WHERE post_id = ? ORDER BY captured_epoch DESC LIMIT 1
                    """,
                    (post.id,),
                ).fetchone()

                # Avoid spamming duplicate snapshots taken within 60 seconds
                if not last_row or (now_epoch - float(last_row[0])) >= 60.0:
                    self._conn.execute(
                        """
                        INSERT INTO post_snapshots (
                            post_id, captured_at, captured_epoch,
                            like_count, reply_count, repost_count, quote_count,
                            share_count, view_count, weighted_virality_score
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            post.id,
                            now_iso,
                            now_epoch,
                            m.like_count,
                            m.reply_count,
                            m.repost_count,
                            m.quote_count,
                            m.share_count,
                            m.view_count,
                            m.weighted_virality_score,
                        ),
                    )
                    latest_snap = (
                        now_epoch,
                        m.like_count,
                        m.reply_count,
                        m.repost_count,
                        m.quote_count,
                        m.share_count,
                        m.weighted_virality_score,
                        m.view_count,
                    )
                else:
                    latest_snap = last_row

                snap_count = int(
                    self._conn.execute(
                        "SELECT COUNT(*) FROM post_snapshots WHERE post_id = ?",
                        (post.id,),
                    ).fetchone()[0]
                )

                if snap_count >= 2:
                    first_snap = self._conn.execute(
                        """
                        SELECT captured_epoch, like_count, reply_count, repost_count,
                               quote_count, share_count, weighted_virality_score, view_count
                        FROM post_snapshots
                        WHERE post_id = ?
                        ORDER BY captured_epoch ASC LIMIT 1
                        """,
                        (post.id,),
                    ).fetchone()
                    if first_snap and latest_snap:
                        hours = max((float(latest_snap[0]) - float(first_snap[0])) / 3600.0, 1e-3)
                        d_likes = int(latest_snap[1]) - int(first_snap[1])
                        d_replies = int(latest_snap[2]) - int(first_snap[2])
                        d_reposts = int(latest_snap[3]) - int(first_snap[3])
                        d_quotes = int(latest_snap[4]) - int(first_snap[4])
                        d_shares = int(latest_snap[5] or 0) - int(first_snap[5] or 0)
                        d_virality = int(latest_snap[6]) - int(first_snap[6])
                        d_views = (
                            int(latest_snap[7]) - int(first_snap[7])
                            if (first_snap[7] is not None and latest_snap[7] is not None)
                            else None
                        )
                        post.delta = DeltaMetrics(
                            snapshots_count=snap_count,
                            hours_elapsed=round(hours, 3),
                            delta_likes=d_likes,
                            delta_replies=d_replies,
                            delta_reposts=d_reposts,
                            delta_quotes=d_quotes,
                            delta_shares=d_shares,
                            delta_views=d_views,
                            delta_virality_per_hour=round(d_virality / hours, 2),
                        )
                elif snap_count == 1:
                    post.delta = DeltaMetrics(snapshots_count=1)

                first_seen = existing[0] if existing else now_iso
                pub_ep = self._norm_epoch(post.published_epoch)
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO posts (
                        post_id, code, url, first_seen_at, last_seen_at, published_epoch, content_fingerprint, post_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (post.id, post.code, post.url, first_seen, now_iso, pub_ep, fp, post.model_dump_json()),
                )
                updated.append(post)

            self._conn.commit()
        return updated

    def update_enriched_posts(self, posts: Iterable[ThreadsPost]) -> None:
        """Persist post-enrichment fields (e.g. view_count, replies_sample) onto existing records & latest snapshot."""
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._lock:
            for post in posts:
                refresh_post_behavioral_flags(post)
                fp = post.content_fingerprint or compute_content_fingerprint(post)
                post.content_fingerprint = fp
                pub_ep = self._norm_epoch(post.published_epoch)
                self._conn.execute(
                    "UPDATE posts SET last_seen_at = ?, published_epoch = ?, content_fingerprint = ?, post_json = ? WHERE post_id = ?",
                    (now_iso, pub_ep, fp, post.model_dump_json(), post.id),
                )
                if post.metrics.view_count is not None:
                    latest_snap = self._conn.execute(
                        "SELECT id FROM post_snapshots WHERE post_id = ? ORDER BY captured_epoch DESC LIMIT 1",
                        (post.id,),
                    ).fetchone()
                    if latest_snap:
                        self._conn.execute(
                            "UPDATE post_snapshots SET view_count = ? WHERE id = ? AND view_count IS NULL",
                            (post.metrics.view_count, latest_snap[0]),
                        )
            self._conn.commit()

    def list_tracked_posts(
        self,
        *,
        limit: int | None = 100,
        since_days: float | None = None,
        deduplicate: bool = True,
    ) -> list[ThreadsPost]:
        with self._lock:
            if since_days is not None:
                min_epoch = int(datetime.now(timezone.utc).timestamp() - since_days * 86400.0)
                sql = (
                    "SELECT post_json FROM posts "
                    "WHERE published_epoch IS NULL OR published_epoch >= ? "
                    "ORDER BY last_seen_at DESC"
                )
                params: tuple[Any, ...] = (min_epoch,)
                if limit is not None:
                    sql += " LIMIT ?"
                    params = (min_epoch, limit)
                rows = self._conn.execute(sql, params).fetchall()
            else:
                if limit is not None:
                    rows = self._conn.execute(
                        "SELECT post_json FROM posts ORDER BY last_seen_at DESC LIMIT ?",
                        (limit,),
                    ).fetchall()
                else:
                    rows = self._conn.execute(
                        "SELECT post_json FROM posts ORDER BY last_seen_at DESC"
                    ).fetchall()

        posts: list[ThreadsPost] = []
        for (raw_json,) in rows:
            post = ThreadsPost.model_validate_json(raw_json)
            if post.published_epoch is not None:
                post.age_days = compute_age_days(post.published_epoch)
            if since_days is not None and post.age_days is not None and post.age_days > since_days:
                continue
            refresh_post_behavioral_flags(post)
            posts.append(post)
        if deduplicate and len(posts) > 1:
            posts = deduplicate_posts(posts, near_dedup=False)
        return posts

    def get_corpus_stats(self, *, since_days: float | None = 180.0) -> dict[str, Any]:
        """Summarize DB coverage across months, surfaces, views, replies, and snapshots."""
        with self._lock:
            total_posts = int(self._conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0])
            snapshots_count = int(self._conn.execute("SELECT COUNT(*) FROM post_snapshots").fetchone()[0])
            multi_snap = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM (SELECT post_id FROM post_snapshots GROUP BY post_id HAVING COUNT(*) >= 2)"
                ).fetchone()[0]
            )
            rows = self._conn.execute("SELECT published_epoch, post_json FROM posts").fetchall()

        monthly_counts: Counter[str] = Counter()
        surface_counts: Counter[str] = Counter()
        views_count = 0
        replies_count = 0
        within_window = 0
        delta_posts: list[dict[str, Any]] = []
        now_epoch = datetime.now(timezone.utc).timestamp()

        for pub_ep, raw_json in rows:
            try:
                obj = json.loads(raw_json)
            except Exception:
                continue
            eff_ep = pub_ep if pub_ep is not None else self._norm_epoch(obj.get("published_epoch"))
            age_days = round(max((now_epoch - eff_ep) / 86400.0, 0.0), 3) if eff_ep else obj.get("age_days")
            in_win = since_days is None or age_days is None or age_days <= since_days
            if in_win:
                within_window += 1
                pub_at = obj.get("published_at") or ""
                if len(pub_at) >= 7:
                    monthly_counts[pub_at[:7]] += 1
                surface_counts[obj.get("source_surface") or "unknown"] += 1
                metrics = obj.get("metrics") or {}
                if metrics.get("view_count") is not None:
                    views_count += 1
                if obj.get("replies_sample"):
                    replies_count += 1
                delta = obj.get("delta") or {}
                if (delta.get("snapshots_count") or 0) >= 2:
                    delta_posts.append(
                        {
                            "code": obj.get("code") or "",
                            "author": obj.get("author_username") or "unknown",
                            "snapshots": delta.get("snapshots_count"),
                            "delta_likes": delta.get("delta_likes", 0),
                            "delta_virality_per_hour": delta.get("delta_virality_per_hour", 0.0),
                        }
                    )

        delta_posts.sort(key=lambda d: d["delta_virality_per_hour"], reverse=True)
        return {
            "total_posts": total_posts,
            "within_window_posts": within_window,
            "since_days": since_days,
            "snapshots_count": snapshots_count,
            "posts_with_multi_snapshots": multi_snap,
            "views_count": views_count,
            "replies_count": replies_count,
            "monthly_counts": dict(sorted(monthly_counts.items())),
            "surface_counts": dict(surface_counts.most_common()),
            "top_delta_posts": delta_posts[:10],
        }

    def compact_and_deduplicate(self, *, near_dedup: bool = True) -> dict[str, int]:
        """Deduplicate all stored posts, reassign snapshots to canonical winners, and compact DB."""
        with self._lock:
            rows = self._conn.execute("SELECT post_id, post_json FROM posts").fetchall()
            before = len(rows)
            if before == 0:
                return {"before": 0, "after": 0, "removed": 0}

            parsed: list[ThreadsPost] = []
            code_to_pid: dict[str, str] = {}
            for pid, raw_json in rows:
                try:
                    post = ThreadsPost.model_validate_json(raw_json)
                    parsed.append(post)
                    if post.code:
                        code_to_pid[post.code] = post.id
                except Exception:
                    continue

            winners = deduplicate_posts(parsed, near_dedup=near_dedup)
            winner_by_id = {w.id: w for w in winners}
            loser_to_winner: dict[str, str] = {}
            for w in winners:
                for mc in w.merged_codes:
                    loser_pid = code_to_pid.get(mc)
                    if loser_pid and loser_pid != w.id and loser_pid not in winner_by_id:
                        loser_to_winner[loser_pid] = w.id

            for pid, _ in rows:
                if pid not in winner_by_id and pid not in loser_to_winner:
                    # Fallback if a post was merged by ID/code directly
                    pass

            for loser_pid, winner_pid in loser_to_winner.items():
                self._conn.execute(
                    "UPDATE post_snapshots SET post_id = ? WHERE post_id = ?",
                    (winner_pid, loser_pid),
                )

            loser_ids = [pid for pid, _ in rows if pid not in winner_by_id]
            for i in range(0, len(loser_ids), 400):
                chunk = loser_ids[i : i + 400]
                placeholders = ",".join("?" for _ in chunk)
                self._conn.execute(f"DELETE FROM posts WHERE post_id IN ({placeholders})", chunk)
                self._conn.execute(f"DELETE FROM post_snapshots WHERE post_id IN ({placeholders})", chunk)

            for w in winners:
                fp = w.content_fingerprint or compute_content_fingerprint(w)
                w.content_fingerprint = fp
                pub_ep = self._norm_epoch(w.published_epoch)
                self._conn.execute(
                    "UPDATE posts SET published_epoch = ?, content_fingerprint = ?, post_json = ? WHERE post_id = ?",
                    (pub_ep, fp, w.model_dump_json(), w.id),
                )

            self._conn.execute("PRAGMA optimize")
            self._conn.commit()
            after = len(winners)
            return {"before": before, "after": after, "removed": max(0, before - after)}

    def set_checkpoint(self, query_key: str, count: int) -> None:
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO query_checkpoints (query_key, last_run_at, last_count) VALUES (?, ?, ?)",
                (query_key, now_iso, count),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()
