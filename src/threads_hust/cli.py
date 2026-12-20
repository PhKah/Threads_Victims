from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from rich.console import Console
from rich.table import Table

from .audit import (
    load_and_apply_verdicts,
    prepare_audit_shards,
)
from .crawl_state import CrawlStateStore
from .filters import (
    COMMUNITY_VN_QUERIES,
    COMMUNITY_VN_TAGS,
    COMMUNITY_VN_WEB_DORKS,
    DEFAULT_HUST_QUERIES,
    DEFAULT_HUST_TAGS,
    DEFAULT_TREND_STUDENT_QUERIES,
    DEFAULT_TREND_TAGS,
    DEFAULT_USER_SEARCH_QUERIES,
    DEFAULT_WEB_DORK_QUERIES,
    EXTENDED_6M_HUST_QUERIES,
    EXTENDED_6M_NCKH_QUERIES,
    EXTENDED_6M_TAGS,
    EXTENDED_6M_WEB_DORKS,
    apply_heuristic_filter,
    classify_heuristic_bucket,
    deduplicate_analyzed_posts,
    deduplicate_posts,
    extract_unique_comments,
    filter_for_arm,
    is_hust_or_vn_student_user,
)
from .llm_analyzer import DualLLMAnalyzer, list_gemini_models, list_kira_models, list_nim_models
from .models import AnalyzedComment, AnalyzedPost, ExtractedComment, ThreadsPost
from .playwright_crawler import crawl_with_playwright
from .storage import (
    export_csv,
    export_excel,
    export_html_dashboard,
    export_markdown_report,
    export_nckh_evidence_pack,
    load_analyzed_jsonl,
    load_posts_jsonl,
    save_jsonl,
)
from .threads_client import ThreadsClient, ThreadsClientError
from .two_arm import (
    compare_two_arms,
    export_arm_excel,
    export_two_arm_comparison_excel,
    export_two_arm_dashboard_html,
    export_two_arm_markdown,
    load_analyzed_comments_jsonl,
    load_extracted_comments_jsonl,
    save_comments_jsonl,
)

console = Console()


def _run_tag() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _print_posts_preview(posts: list[ThreadsPost], limit: int = 10) -> None:
    table = Table(title=f"Top {min(len(posts), limit)} / {len(posts)} bài Threads thu thập được")
    table.add_column("Bucket", style="cyan")
    table.add_column("Tác giả", style="green")
    table.add_column("Age(d)", justify="right")
    table.add_column("Views", justify="right")
    table.add_column("Likes", justify="right")
    table.add_column("Replies", justify="right")
    table.add_column("Reposts", justify="right")
    table.add_column("Quotes", justify="right")
    table.add_column("Shares", justify="right")
    table.add_column("Nội dung", overflow="fold", max_width=46)
    for p in posts[:limit]:
        m = p.metrics
        table.add_row(
            p.heuristic_bucket,
            f"@{p.author_username}",
            f"{p.age_days:.1f}" if p.age_days is not None else "N/A",
            str(m.view_count) if m.view_count is not None else "N/A",
            str(m.like_count),
            str(m.reply_count),
            str(m.repost_count),
            str(m.quote_count),
            str(m.share_count) if m.share_count is not None else "N/A",
            p.text.replace("\n", " ")[:110],
        )
    console.print(table)


def _enrich_top_replies(
    client: ThreadsClient,
    posts: list[ThreadsPost],
    top_n: int,
    max_replies: int,
    *,
    workers: int = 1,
) -> int:
    if top_n <= 0:
        return 0
    ranked = sorted(
        posts,
        key=lambda p: (
            1 if p.heuristic_bucket == "direct_hust_candidate" else 0,
            p.metrics.reply_count,
            p.metrics.controversy_ratio,
        ),
        reverse=True,
    )
    if workers > 1 and hasattr(client, "enrich_replies_batch"):
        return client.enrich_replies_batch(
            ranked,
            max_posts=top_n,
            max_replies=max_replies,
            workers=workers,
        )
    targets = [p for p in ranked if p.metrics.reply_count > 0 and not p.replies_sample][:top_n]
    enriched = 0
    for p in targets:
        try:
            reps = client.crawl_post_replies(p.code, max_replies=max_replies)
            if reps:
                p.replies_sample = reps
                enriched += 1
        except Exception as exc:
            console.print(f"[yellow]Bỏ qua replies bài {p.code}: {exc}[/yellow]")
    return enriched


def _enrich_top_views(
    client: ThreadsClient,
    posts: list[ThreadsPost],
    top_n: int,
    state_db: Path | None = None,
    *,
    workers: int = 6,
) -> int:
    if top_n == 0 or not posts:
        return 0
    ranked = sorted(
        posts,
        key=lambda p: (
            1 if p.heuristic_bucket == "direct_hust_candidate" else 0,
            p.trending_score,
            p.metrics.weighted_virality_score,
        ),
        reverse=True,
    )
    limit = None if top_n < 0 else top_n
    updated = client.enrich_view_counts(ranked, max_posts=limit, workers=workers)
    if updated > 0 and state_db:
        store = CrawlStateStore(state_db)
        try:
            store.update_enriched_posts(ranked)
        finally:
            store.close()
    if updated > 0:
        console.print(f"[cyan]Đã bổ sung view_count cho {updated} bài viết qua SSR /t/<code>[/cyan]")
    return updated


def _record_state_if_enabled(posts: list[ThreadsPost], state_db: Path | None) -> list[ThreadsPost]:
    if not state_db:
        return posts
    store = CrawlStateStore(state_db)
    try:
        return store.record_posts(posts)
    finally:
        store.close()


def _make_client(args: argparse.Namespace) -> ThreadsClient:
    proxies_file = Path(args.proxies_file) if getattr(args, "proxies_file", None) else None
    return ThreadsClient(proxy=getattr(args, "proxy", None), proxies_file=proxies_file)


def cmd_crawl_feed(args: argparse.Namespace) -> int:
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    posts = client.crawl_platform_feed(country=args.country, max_pages=args.pages)
    if args.enrich_replies > 0:
        _enrich_top_replies(client, posts, args.enrich_replies, args.max_replies, workers=min(workers, 6))
    posts = _record_state_if_enabled(posts, Path(args.state_db))
    filtered = apply_heuristic_filter(
        posts,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None, workers=workers)
    out = Path(args.out or f"data/raw/feed_{args.country.lower()}_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài nền tảng vào {out}[/green]")
    return 0


def cmd_crawl_search(args: argparse.Namespace) -> int:
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    queries = args.queries or [*DEFAULT_HUST_QUERIES, *DEFAULT_TREND_STUDENT_QUERIES]
    tasks = [(q, args.mode, sort) for q in queries for sort in args.sorts]
    collected = client.crawl_search_batch(tasks, since_days=args.since_days, workers=workers)
    console.print(f"[cyan]Tìm kiếm song song {len(tasks)} tác vụ ({workers} luồng): {len(collected)} bài thô[/cyan]")
    collected = _record_state_if_enabled(collected, Path(args.state_db))
    filtered = apply_heuristic_filter(
        collected,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    if args.enrich_replies > 0:
        _enrich_top_replies(client, filtered, args.enrich_replies, args.max_replies, workers=min(workers, 6))
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None, workers=workers)
    out = Path(args.out or f"data/raw/search_hust_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài sau khử trùng & lọc sơ bộ vào {out}[/green]")
    return 0


def cmd_crawl_profile(args: argparse.Namespace) -> int:
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    collected = client.crawl_profiles_batch(
        args.users,
        max_pages=args.pages,
        include_replies=args.include_replies,
        include_reposts=args.include_reposts,
        since_days=args.since_days,
        workers=min(workers, 4),
    )
    console.print(f"[cyan]Đã crawl song song {len(args.users)} profile: {len(collected)} bài thô[/cyan]")
    collected = _record_state_if_enabled(collected, Path(args.state_db))
    filtered = apply_heuristic_filter(
        collected,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=False,
        sort_by=args.sort_by,
    )
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None, workers=workers)
    out = Path(args.out or f"data/raw/profiles_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài vào {out}[/green]")
    return 0


def cmd_crawl_users(args: argparse.Namespace) -> int:
    client = _make_client(args)
    queries = args.queries or ["Bách khoa Hà Nội", "HUST", "hust confession", "sinh viên bách khoa"]
    users = client.crawl_search_users_batch(queries, limit=args.limit, workers=4)
    found = {u.id: u for u in users}

    out = Path(args.out or f"data/raw/users_hust_{_run_tag()}.jsonl")
    save_jsonl(found.values(), out)
    table = Table(title=f"Top {min(len(found), 15)} / {len(found)} tài khoản Threads liên quan")
    table.add_column("Username", style="green")
    table.add_column("Full Name")
    table.add_column("Verified")
    table.add_column("Bio", overflow="fold", max_width=60)
    for u in list(found.values())[:15]:
        table.add_row(f"@{u.username}", u.full_name or "", str(u.is_verified), (u.biography or "")[:100])
    console.print(table)
    console.print(f"[green]Đã lưu {len(found)} tài khoản vào {out}[/green]")
    return 0


def cmd_crawl_tag(args: argparse.Namespace) -> int:
    client = _make_client(args)
    collected: list[ThreadsPost] = []
    for tag in args.tags:
        stats, posts = client.crawl_tag_with_counts(tag)
        console.print(
            f"Tag [bold]#{stats.name}[/bold]: {len(posts)} bài | "
            f"total_threads={stats.total_threads_count} | recent_threads={stats.recent_threads_count}"
        )
        collected.extend(posts)
    collected = _record_state_if_enabled(collected, Path(args.state_db))
    filtered = apply_heuristic_filter(
        collected,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None)
    out = Path(args.out or f"data/raw/tags_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài tag vào {out}[/green]")
    return 0


def cmd_crawl_related(args: argparse.Namespace) -> int:
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    collected = client.crawl_related_batch(args.posts, workers=min(workers, 4))
    console.print(f"[cyan]Snowball song song {len(args.posts)} bài gốc: {len(collected)} bài liên quan[/cyan]")
    collected = _record_state_if_enabled(collected, Path(args.state_db))
    filtered = apply_heuristic_filter(
        collected,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None, workers=workers)
    out = Path(args.out or f"data/raw/related_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài snowball vào {out}[/green]")
    return 0


def cmd_refresh_snapshots(args: argparse.Namespace) -> int:
    store = CrawlStateStore(Path(args.state_db))
    workers = max(1, getattr(args, "workers", 6))
    try:
        tracked = store.list_tracked_posts(limit=args.limit, since_days=args.since_days)
        if not tracked:
            console.print("[yellow]Chưa có bài viết nào trong crawl_state.sqlite để cập nhật snapshot.[/yellow]")
            return 0
        client = _make_client(args)
        fresh_map = client.fetch_posts_details_batch([p.code for p in tracked], workers=workers)
        refreshed: list[ThreadsPost] = []
        for p in tracked:
            fresh = fresh_map.get(p.code)
            if fresh:
                fresh.source_surface = p.source_surface
                fresh.source_query = p.source_query
                if p.replies_sample:
                    if not fresh.replies_sample:
                        fresh.replies_sample = p.replies_sample
                    else:
                        seen_r = {r.id for r in fresh.replies_sample}
                        for r in p.replies_sample:
                            if r.id not in seen_r:
                                fresh.replies_sample.append(r)
                                seen_r.add(r.id)
                refreshed.append(fresh)
        updated = store.record_posts(refreshed)
    finally:
        store.close()

    filtered = apply_heuristic_filter(updated, vietnamese_only=False, sort_by="trending")
    out = Path(args.out or f"data/raw/snapshots_refreshed_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered)
    console.print(f"[green]Đã cập nhật longitudinal snapshot cho {len(filtered)} bài -> {out}[/green]")
    return 0


def cmd_crawl_playwright(args: argparse.Namespace) -> int:
    queries = args.queries or DEFAULT_HUST_QUERIES[:5]
    posts, topics = crawl_with_playwright(
        queries=queries,
        crawl_home=not args.no_home,
        crawl_trending_topics=not args.no_trending,
        scrolls_per_target=args.scrolls,
        headless=not (args.headful or args.login_wait > 0),
        login_wait_seconds=args.login_wait,
        proxy=args.proxy,
    )
    posts = _record_state_if_enabled(posts, Path(args.state_db))
    filtered = apply_heuristic_filter(
        posts,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    if args.enrich_views != 0:
        client = _make_client(args)
        _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None)
    out = Path(args.out or f"data/raw/playwright_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    if topics:
        topics_out = out.with_name(f"{out.stem}_topics.jsonl")
        save_jsonl(topics, topics_out)
        console.print(f"[cyan]Thu được {len(topics)} Trending Topics -> {topics_out}[/cyan]")
    _print_posts_preview(filtered)
    console.print(f"[green]Đã lưu {len(filtered)} bài Playwright vào {out}[/green]")
    return 0


def cmd_list_models(args: argparse.Namespace) -> int:
    if args.provider == "kira":
        models = list_kira_models(args.api_key)
    elif args.provider == "gemini":
        models = list_gemini_models(args.api_key)
    else:
        models = list_nim_models(args.api_key)
    console.print(f"[bold cyan]Danh sách model khả dụng ({args.provider}): {len(models)}[/bold cyan]")
    for m in models:
        console.print(f"  - {m}")
    return 0


def _make_ai_progress_cb():
    def _on_progress(idx: int, total: int, ap: AnalyzedPost) -> None:
        if idx == 1 or idx % 10 == 0 or idx == total:
            tag_ai = f"{ap.ai_provider}/{ap.ai.b5_category}" if ap.ai else "failed"
            console.print(f"  [AI {idx}/{total}] @{ap.post.author_username} -> {tag_ai}", markup=False)

    return _on_progress


def cmd_analyze(args: argparse.Namespace) -> int:
    raw_posts = load_posts_jsonl(Path(args.input))
    filtered = apply_heuristic_filter(
        raw_posts,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
    )
    analyzer = DualLLMAnalyzer(
        provider=args.provider,
        model=args.model,
        api_key=args.api_key,
        rpm_limit=args.rpm,
    )
    try:
        analyzed = analyzer.analyze_batch(
            filtered,
            max_items=args.max_items,
            workers=args.workers,
            progress_cb=_make_ai_progress_cb(),
        )
        synthesis = analyzer.generate_nckh_synthesis(analyzed) if args.with_synthesis and analyzed else None
    finally:
        analyzer.close()

    tag = _run_tag()
    out_jsonl = Path(args.out or f"data/filtered/analyzed_{args.provider}_{tag}.jsonl")
    save_jsonl(analyzed, out_jsonl)
    out_xlsx = Path(args.out_xlsx or f"data/reports/nckh_{args.provider}_{tag}.xlsx")
    export_excel(analyzed, out_xlsx, recent_days=args.recent_days)
    out_md = Path(args.out_md or f"data/reports/nckh_{args.provider}_{tag}.md")
    export_markdown_report(analyzed, out_md, llm_synthesis=synthesis, recent_days=args.recent_days)
    out_ev = Path(args.out_evidence or f"data/reports/nckh_evidence_pack_{args.provider}_{tag}.md")
    export_nckh_evidence_pack(analyzed, out_ev, recent_days=args.recent_days)

    console.print(f"[green]Phân tích xong {len(analyzed)} bài![/green]")
    console.print(f"  - JSONL: {out_jsonl}")
    console.print(f"  - Excel 7 sheet: {out_xlsx}")
    console.print(f"  - Báo cáo Markdown: {out_md}")
    console.print(f"  - Gói Tư liệu NCKH 2026-2027: {out_ev}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    items = load_analyzed_jsonl(Path(args.input))
    tag = _run_tag()
    if args.out_csv:
        export_csv(items, Path(args.out_csv))
    out_xlsx = Path(args.out_xlsx or f"data/reports/nckh_report_{tag}.xlsx")
    out_md = Path(args.out_md or f"data/reports/nckh_report_{tag}.md")
    out_ev = Path(args.out_evidence or f"data/reports/nckh_evidence_pack_{tag}.md")
    export_excel(
        items,
        out_xlsx,
        recent_days=args.recent_days,
        extended_sheets=bool(getattr(args, "extended_sheets", False)),
    )
    export_markdown_report(items, out_md, recent_days=args.recent_days)
    export_nckh_evidence_pack(items, out_ev, recent_days=args.recent_days)
    out_html_arg = getattr(args, "out_html", None)
    if out_html_arg:
        export_html_dashboard(items, Path(out_html_arg), recent_days=args.recent_days)
    console.print(f"[green]Đã xuất báo cáo:\n  - {out_xlsx}\n  - {out_md}\n  - {out_ev}[/green]")
    return 0


def cmd_crawl_6months(args: argparse.Namespace) -> int:
    """Level-Max 6-month multi-surface Threads crawler (parallel V5.0 engine, zero external LLM calls)."""
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    state_path = Path(args.state_db)
    store = CrawlStateStore(state_path)
    all_posts: list[ThreadsPost] = []

    try:
        if args.feed_pages > 0:
            feed_posts = client.crawl_platform_feed(country=args.country, max_pages=args.feed_pages)
            console.print(f"[cyan]Luồng Nền tảng ({args.country}, {args.feed_pages}p): {len(feed_posts)} bài[/cyan]")
            all_posts.extend(feed_posts)

        queries = args.queries or [*EXTENDED_6M_HUST_QUERIES, *EXTENDED_6M_NCKH_QUERIES]
        search_tasks = [(q, "keyword", sort) for q in queries for sort in ("top", "recent")]
        search_batch = client.crawl_search_batch(
            search_tasks,
            max_pages=3,
            since_days=args.since_days,
            workers=workers,
        )
        all_posts.extend(search_batch)
        all_posts = deduplicate_posts(all_posts, near_dedup=False)
        store.set_checkpoint("6m_search:batch", len(all_posts))
        console.print(f"[cyan]Tìm kiếm song song {len(search_tasks)} truy vấn ({workers} luồng): {len(all_posts)} bài duy nhất[/cyan]")

        if not args.no_tags and not args.queries:
            dynamic_tags: list[str] = list(EXTENDED_6M_TAGS)
            seen_tags_lower = {t.lower() for t in dynamic_tags}
            for post in all_posts:
                bucket, _ = classify_heuristic_bucket(post)
                if bucket == "direct_hust_candidate":
                    for tg in post.hashtags[:2]:
                        if tg.lower() not in seen_tags_lower and len(tg) <= 16 and len(dynamic_tags) < 20:
                            seen_tags_lower.add(tg.lower())
                            dynamic_tags.append(tg)
            tag_tasks = [(tag_q, "tag", "top") for tag_q in dynamic_tags]
            tag_batch = client.crawl_search_batch(tag_tasks, max_pages=2, since_days=args.since_days, workers=workers)
            all_posts.extend(tag_batch)
            all_posts = deduplicate_posts(all_posts, near_dedup=False)
            console.print(f"[cyan]Tag surface ({len(dynamic_tags)} tags song song): +{len(tag_batch)} bài thô[/cyan]")

        if args.profile_expand > 0:
            candidate_usernames: list[str] = []
            seen_users: set[str] = set()
            for post in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True):
                bucket, _ = classify_heuristic_bucket(post)
                uname = (post.author_username or "").strip().lower()
                if bucket == "direct_hust_candidate" and uname and uname != "unknown" and uname not in seen_users:
                    seen_users.add(uname)
                    candidate_usernames.append(uname)

            found_users = client.crawl_search_users_batch(
                [*DEFAULT_USER_SEARCH_QUERIES, "KTX Bách khoa", "SOICT"],
                limit=30,
                workers=min(workers, 4),
            )
            for user in found_users:
                if user.username not in seen_users and is_hust_or_vn_student_user(user):
                    seen_users.add(user.username)
                    candidate_usernames.append(user.username)

            target_users = candidate_usernames[: args.profile_expand]
            prof_posts = client.crawl_profiles_batch(
                target_users,
                max_pages=args.profile_pages,
                include_reposts=True,
                include_replies=False,
                include_media=False,
                since_days=args.since_days,
                workers=min(workers, 4),
            )
            all_posts.extend(prof_posts)
            all_posts = deduplicate_posts(all_posts, near_dedup=False)
            console.print(f"[cyan]Profile expansion ({len(target_users)} tài khoản song song): +{len(prof_posts)} bài thô[/cyan]")

        if args.snowball_top > 0:
            hust_seeds = [
                p for p in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True)
                if classify_heuristic_bucket(p)[0] == "direct_hust_candidate"
            ]
            viral_seeds = sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True)
            seeds: list[ThreadsPost] = []
            seen_seed_ids: set[str] = set()
            half = max(1, args.snowball_top // 2)
            for seed in [*hust_seeds[:half], *viral_seeds]:
                if seed.id not in seen_seed_ids:
                    seen_seed_ids.add(seed.id)
                    seeds.append(seed)
                if len(seeds) >= args.snowball_top:
                    break
            rel_posts = client.crawl_related_batch(
                seeds,
                owner_posts_count=4,
                skip_owner_threads=True,
                workers=min(workers, 4),
            )
            all_posts.extend(rel_posts)
            console.print(f"[cyan]Snowball ({len(seeds)} seeds song song): +{len(rel_posts)} bài liên quan[/cyan]")

        if not args.no_web_dorks and not args.queries:
            existing_codes = {p.code for p in all_posts}
            dork_hits = client.discover_post_codes_from_web(
                EXTENDED_6M_WEB_DORKS,
                max_codes_per_query=8,
                include_bing=bool(args.use_bing),
                workers=min(workers, 4),
            )
            missing_hits = [(c, dq) for c, dq in dork_hits if c not in existing_codes]
            details_map = client.fetch_posts_details_batch([c for c, _ in missing_hits], workers=workers)
            hydrated = 0
            for code, dq in missing_hits:
                post = details_map.get(code)
                if post:
                    post.source_surface = "web_dork_discovery"
                    post.source_query = dq
                    all_posts.append(post)
                    hydrated += 1
            console.print(f"[cyan]Web Dork Discovery: +{hydrated} bài bổ sung[/cyan]")

        if args.refresh_top_snapshots > 0:
            tracked_existing = store.list_tracked_posts(limit=300, since_days=args.since_days)
            tracked_existing.sort(
                key=lambda p: (
                    1 if classify_heuristic_bucket(p)[0] == "direct_hust_candidate" else 0,
                    p.metrics.weighted_virality_score,
                ),
                reverse=True,
            )
            snap_targets = tracked_existing[: args.refresh_top_snapshots]
            fresh_map = client.fetch_posts_details_batch([p.code for p in snap_targets], workers=workers)
            refreshed_cnt = 0
            for old_p in snap_targets:
                fresh = fresh_map.get(old_p.code)
                if fresh:
                    fresh.source_surface = old_p.source_surface
                    fresh.source_query = old_p.source_query
                    if not fresh.replies_sample and old_p.replies_sample:
                        fresh.replies_sample = old_p.replies_sample
                    all_posts.append(fresh)
                    refreshed_cnt += 1
            console.print(f"[cyan]Longitudinal Snapshot Refresh: cập nhật {refreshed_cnt} bài[/cyan]")

        all_posts = store.record_posts(all_posts)
        if args.merge_state_db:
            historical = store.list_tracked_posts(limit=None, since_days=args.since_days)
            console.print(f"[cyan]Hợp nhất State DB ({args.since_days}d): +{len(historical)} bản ghi lịch sử[/cyan]")
            all_posts.extend(historical)
    finally:
        store.close()

    max_author = getattr(args, "max_per_author", 15)
    filtered = apply_heuristic_filter(
        all_posts,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
        max_per_author=max_author if max_author > 0 else None,
    )
    if args.enrich_replies > 0:
        rep_cnt = _enrich_top_replies(
            client,
            filtered,
            args.enrich_replies,
            args.max_replies,
            workers=min(workers, 6),
        )
        console.print(f"[cyan]Đã bổ sung replies_sample cho {rep_cnt} bài viết[/cyan]")
    _enrich_top_views(client, filtered, args.enrich_views, state_path, workers=workers)

    if filtered:
        store_upd = CrawlStateStore(state_path)
        try:
            store_upd.update_enriched_posts(filtered)
        finally:
            store_upd.close()

    out = Path(args.out or f"data/raw/crawl_6m_{_run_tag()}.jsonl")
    save_jsonl(filtered, out)
    _print_posts_preview(filtered, limit=15)

    from collections import Counter as _Counter

    months = _Counter(p.published_month or "unknown" for p in filtered)
    hust_cnt = sum(1 for p in filtered if p.heuristic_bucket == "direct_hust_candidate")
    view_cnt = sum(1 for p in filtered if p.metrics.view_count is not None)
    rep_have = sum(1 for p in filtered if p.replies_sample)
    console.print(
        f"[bold green]Hoàn tất Crawl 6 Tháng (V4.0 Apex)![/bold green]\n"
        f"  - Output JSONL: {out} ({len(filtered)} bài duy nhất trong {args.since_days} ngày)\n"
        f"  - Ứng viên HUST trực tiếp: {hust_cnt}\n"
        f"  - Phủ view_count: {view_cnt}/{len(filtered)} | Phủ replies_sample: {rep_have}/{len(filtered)}\n"
        f"  - Phân bố theo tháng: {dict(sorted(months.items()))}\n"
        f"  - Trạng thái curl_cffi HTTP/3: active={not client._curl_disabled}"
    )
    return 0


def cmd_audit_prepare(args: argparse.Namespace) -> int:
    posts = load_posts_jsonl(Path(args.input))
    for p in posts:
        if p.heuristic_bucket == "unclassified":
            bucket, score = classify_heuristic_bucket(p)
            p.heuristic_bucket = bucket
            p.heuristic_score = score
    out_dir = Path(args.out_dir or f"data/audit_shards/audit_{_run_tag()}")
    target = None if args.target_count <= 0 else args.target_count
    manifest = prepare_audit_shards(
        posts,
        out_dir,
        target_count=target,
        shard_size=args.shard_size,
    )
    console.print(
        f"[bold green]Đã chuẩn bị {manifest['shard_count']} audit shards tại {out_dir}[/bold green]\n"
        f"  - Tổng đầu vào: {manifest['total_input']} | Được chọn: {manifest['selected_count']}\n"
        f"  - Phân bố bucket: {manifest['bucket_counts']}\n"
        f"  - Phân bố tháng: {manifest['monthly_counts']}"
    )
    return 0


def cmd_audit_finalize(args: argparse.Namespace) -> int:
    posts = load_posts_jsonl(Path(args.input))
    verdict_paths = [Path(v) for v in args.verdicts]
    cache_path = None if args.no_cache_write else Path("cache/ai_cache.sqlite")
    compare_cache = Path(args.compare_cache) if args.compare_cache else None

    analyzed, report = load_and_apply_verdicts(
        posts,
        verdict_paths,
        auditor_id=args.auditor_id,
        cache_path=cache_path,
        compare_cache_path=compare_cache,
    )

    synthesis_md: str | None = None
    if args.synthesis_file:
        synthesis_md = Path(args.synthesis_file).read_text(encoding="utf-8")

    tag = _run_tag()
    out_jsonl = Path(args.out_jsonl or f"data/filtered/nckh_v4_agent_verified_{tag}.jsonl")
    out_xlsx = Path(args.out_xlsx or f"data/reports/nckh_v4_agent_verified_{tag}.xlsx")
    out_md = Path(args.out_md or f"data/reports/nckh_v4_agent_verified_{tag}.md")
    out_ev = Path(args.out_evidence or f"data/reports/nckh_v4_agent_verified_evidence_{tag}.md")
    out_html = Path(args.out_html or f"data/reports/nckh_v4_agent_verified_dashboard_{tag}.html")
    out_qa = Path(args.out_qa or f"data/reports/nckh_v4_audit_qa_{tag}.json")

    save_jsonl(analyzed, out_jsonl)
    export_excel(
        analyzed,
        out_xlsx,
        recent_days=args.recent_days,
        extended_sheets=True,
        audit_report=report,
    )
    export_markdown_report(
        analyzed,
        out_md,
        llm_synthesis=synthesis_md,
        recent_days=args.recent_days,
        audit_report=report,
    )
    export_nckh_evidence_pack(analyzed, out_ev, recent_days=args.recent_days)
    export_html_dashboard(
        analyzed,
        out_html,
        recent_days=args.recent_days,
        audit_report=report,
        synthesis_md=synthesis_md,
    )
    out_qa.parent.mkdir(parents=True, exist_ok=True)
    out_qa.write_text(report.model_dump_json(indent=2), encoding="utf-8")

    err_cnt = sum(1 for a in report.anomalies if a.severity == "error")
    warn_cnt = sum(1 for a in report.anomalies if a.severity == "warning")
    console.print(
        f"[bold green]Hoàn tất Audit Finalize ({args.auditor_id})![/bold green]\n"
        f"  - Đã kiểm định: {report.total_audited}/{report.total_input} | Hợp lệ: {report.relevant_count} | Loại nhiễu: {report.noise_rejected_count}\n"
        f"  - Direct HUST: {report.direct_hust_count} | Hanoi Student: {report.hanoi_student_count} | VN Viral: {report.vn_viral_count}\n"
        f"  - Anomalies: {err_cnt} error / {warn_cnt} warning\n"
        f"  - JSONL: {out_jsonl}\n"
        f"  - Excel 11 sheet: {out_xlsx}\n"
        f"  - Markdown Report: {out_md}\n"
        f"  - Evidence Pack: {out_ev}\n"
        f"  - HTML Dashboard: {out_html}\n"
        f"  - QA Report JSON: {out_qa}"
    )
    if args.strict and err_cnt > 0:
        return 1
    return 0


def cmd_db_stats(args: argparse.Namespace) -> int:
    store = CrawlStateStore(Path(args.state_db))
    try:
        stats = store.get_corpus_stats(since_days=args.since_days)
    finally:
        store.close()

    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
        return 0

    table = Table(title=f"Thống kê CrawlStateStore ({args.state_db}, window={args.since_days}d)")
    table.add_column("Chỉ số", style="cyan")
    table.add_column("Giá trị", justify="right", style="green")
    table.add_row("Tổng bài trong DB", str(stats["total_posts"]))
    table.add_row(f"Bài trong {args.since_days} ngày", str(stats["within_window_posts"]))
    table.add_row("Tổng snapshots", str(stats["snapshots_count"]))
    table.add_row("Bài có >= 2 snapshots (Delta)", str(stats["posts_with_multi_snapshots"]))
    table.add_row("Bài có view_count", str(stats["views_count"]))
    table.add_row("Bài có replies_sample", str(stats["replies_count"]))
    console.print(table)

    if stats["monthly_counts"]:
        m_tbl = Table(title="Phân bố theo tháng (YYYY-MM)")
        m_tbl.add_column("Tháng", style="cyan")
        m_tbl.add_column("Số bài", justify="right", style="green")
        for m, c in stats["monthly_counts"].items():
            m_tbl.add_row(m, str(c))
        console.print(m_tbl)

    if stats["surface_counts"]:
        s_tbl = Table(title="Phân bố theo bề mặt thu thập")
        s_tbl.add_column("Surface", style="cyan")
        s_tbl.add_column("Số bài", justify="right", style="green")
        for s, c in stats["surface_counts"].items():
            s_tbl.add_row(s, str(c))
        console.print(s_tbl)
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    store = CrawlStateStore(Path(args.state_db))
    known_ids = store.known_post_ids() if args.incremental else set()
    all_posts: list[ThreadsPost] = []

    try:
        if args.feed_pages > 0:
            feed_posts = client.crawl_platform_feed(country=args.country, max_pages=args.feed_pages)
            console.print(f"[cyan]Luồng Nền tảng ({args.country}): {len(feed_posts)} bài[/cyan]")
            all_posts.extend(feed_posts)

        queries = args.queries or [*DEFAULT_HUST_QUERIES, *DEFAULT_TREND_STUDENT_QUERIES]
        search_tasks = [(q, "keyword", sort) for q in queries for sort in ("top", "recent")]
        search_batch = client.crawl_search_batch(
            search_tasks,
            since_days=args.since_days,
            workers=workers,
        )
        all_posts.extend(search_batch)
        all_posts = deduplicate_posts(all_posts, near_dedup=False)
        store.set_checkpoint("search:batch", len(all_posts))
        console.print(f"[cyan]Tìm kiếm song song {len(search_tasks)} truy vấn ({workers} luồng): {len(all_posts)} bài duy nhất[/cyan]")

        if not args.no_tags and not args.queries:
            dynamic_tags: list[str] = [*DEFAULT_HUST_TAGS, *DEFAULT_TREND_TAGS]
            seen_tags_lower = {t.lower() for t in dynamic_tags}
            for post in all_posts:
                bucket, _ = classify_heuristic_bucket(post)
                if bucket == "direct_hust_candidate":
                    for tg in post.hashtags[:2]:
                        if tg.lower() not in seen_tags_lower and len(tg) <= 14 and len(dynamic_tags) < 10:
                            seen_tags_lower.add(tg.lower())
                            dynamic_tags.append(tg)
            tag_tasks = [(tag_q, "tag", "top") for tag_q in dynamic_tags]
            tag_batch = client.crawl_search_batch(tag_tasks, since_days=args.since_days, workers=workers)
            all_posts.extend(tag_batch)
            all_posts = deduplicate_posts(all_posts, near_dedup=False)
            console.print(f"[cyan]Tag surface ({len(dynamic_tags)} tags): +{len(tag_batch)} bài thô[/cyan]")

        if args.profile_expand > 0:
            candidate_usernames: list[str] = []
            seen_users: set[str] = set()
            for post in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True):
                bucket, _ = classify_heuristic_bucket(post)
                uname = (post.author_username or "").strip().lower()
                if bucket == "direct_hust_candidate" and uname and uname != "unknown" and uname not in seen_users:
                    seen_users.add(uname)
                    candidate_usernames.append(uname)
            found_users = client.crawl_search_users_batch(
                DEFAULT_USER_SEARCH_QUERIES,
                limit=30,
                workers=min(workers, 4),
            )
            for user in found_users:
                if user.username not in seen_users and is_hust_or_vn_student_user(user):
                    seen_users.add(user.username)
                    candidate_usernames.append(user.username)
            target_users = candidate_usernames[: args.profile_expand]
            prof_posts = client.crawl_profiles_batch(
                target_users,
                max_pages=args.profile_pages,
                include_reposts=True,
                include_media=False,
                since_days=args.since_days,
                workers=min(workers, 4),
            )
            all_posts.extend(prof_posts)
            all_posts = deduplicate_posts(all_posts, near_dedup=False)
            console.print(f"[cyan]Profile expansion ({len(target_users)} tài khoản): +{len(prof_posts)} bài thô[/cyan]")

        if args.snowball_top > 0:
            hust_seeds = [
                p for p in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True)
                if classify_heuristic_bucket(p)[0] == "direct_hust_candidate"
            ]
            viral_seeds = sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True)
            seeds: list[ThreadsPost] = []
            seen_seed_ids: set[str] = set()
            half = max(1, args.snowball_top // 2)
            for seed in [*hust_seeds[:half], *viral_seeds]:
                if seed.id not in seen_seed_ids:
                    seen_seed_ids.add(seed.id)
                    seeds.append(seed)
                if len(seeds) >= args.snowball_top:
                    break
            rel = client.crawl_related_batch(
                seeds,
                owner_posts_count=4,
                skip_owner_threads=True,
                workers=min(workers, 4),
            )
            all_posts.extend(rel)
            console.print(f"[cyan]Snowball ({len(seeds)} seeds): +{len(rel)} bài liên quan[/cyan]")

        if not args.no_web_dorks and not args.queries:
            existing_codes = {p.code for p in all_posts}
            dork_hits = client.discover_post_codes_from_web(
                DEFAULT_WEB_DORK_QUERIES,
                max_codes_per_query=6,
                workers=min(workers, 4),
            )
            missing_hits = [(c, dq) for c, dq in dork_hits if c not in existing_codes]
            details_map = client.fetch_posts_details_batch([c for c, _ in missing_hits], workers=workers)
            hydrated = 0
            for code, dq in missing_hits:
                post = details_map.get(code)
                if post:
                    post.source_surface = "web_dork_discovery"
                    post.source_query = dq
                    all_posts.append(post)
                    hydrated += 1
            console.print(f"[cyan]Web Dork Discovery: +{hydrated} bài bổ sung ngoài search cap[/cyan]")

        # Record ALL crawled posts first so longitudinal snapshots are preserved even in --incremental mode
        all_posts = store.record_posts(all_posts)
        if args.incremental and known_ids:
            fresh_only = [p for p in all_posts if p.id not in known_ids]
            console.print(
                f"[cyan]Chế độ incremental: {len(fresh_only)} bài mới / {len(all_posts)} bài thu được[/cyan]"
            )
            all_posts = fresh_only
    finally:
        store.close()

    max_author = getattr(args, "max_per_author", 12)
    filtered = apply_heuristic_filter(
        all_posts,
        min_engagement=args.min_engagement,
        since_days=args.since_days,
        vietnamese_only=not args.all_languages,
        sort_by=args.sort_by,
        max_per_author=max_author if max_author > 0 else None,
    )
    if args.enrich_replies > 0:
        _enrich_top_replies(client, filtered, args.enrich_replies, args.max_replies, workers=min(workers, 6))
    _enrich_top_views(client, filtered, args.enrich_views, Path(args.state_db) if args.state_db else None, workers=workers)

    tag = _run_tag()
    raw_out = Path(f"data/raw/pipeline_raw_{tag}.jsonl")
    save_jsonl(filtered, raw_out)
    _print_posts_preview(filtered, limit=12)

    provider = args.provider
    has_key = bool(
        args.api_key
        or (provider in ("kira", "auto") and os.getenv("KIRA_API_KEY"))
        or (provider in ("gemini", "auto") and os.getenv("GEMINI_API_KEY"))
        or (provider in ("nim", "auto") and os.getenv("NVIDIA_API_KEY"))
    )

    synthesis: str | None = None
    if provider != "none" and has_key:
        analyzer = DualLLMAnalyzer(
            provider=provider,
            model=args.model,
            api_key=args.api_key,
            rpm_limit=args.rpm,
        )
        try:
            analyzed = analyzer.analyze_batch(
                filtered,
                max_items=args.max_ai_items,
                workers=args.workers,
                progress_cb=_make_ai_progress_cb(),
            )
            if args.with_synthesis and analyzed:
                synthesis = analyzer.generate_nckh_synthesis(analyzed)
        finally:
            analyzer.close()
    else:
        if provider != "none":
            console.print(
                f"[yellow]Chưa có API key cho {provider}. Đã xuất dữ liệu lọc Heuristic; "
                "khi có key hãy chạy lệnh `threads-hust analyze`![/yellow]"
            )
        analyzed = [AnalyzedPost(post=p) for p in filtered]

    analyzed_out = Path(f"data/filtered/pipeline_analyzed_{tag}.jsonl")
    save_jsonl(analyzed, analyzed_out)
    out_xlsx = Path(args.out_xlsx or f"data/reports/nckh_hust_{tag}.xlsx")
    out_md = Path(args.out_md or f"data/reports/nckh_hust_{tag}.md")
    out_ev = Path(args.out_evidence or f"data/reports/nckh_evidence_pack_{tag}.md")
    export_excel(analyzed, out_xlsx, recent_days=args.recent_days)
    export_markdown_report(analyzed, out_md, llm_synthesis=synthesis, recent_days=args.recent_days)
    export_nckh_evidence_pack(analyzed, out_ev, recent_days=args.recent_days)

    console.print(
        f"[bold green]Hoàn tất Pipeline V2![/bold green]\n"
        f"  - Raw filtered JSONL: {raw_out}\n"
        f"  - Analyzed JSONL: {analyzed_out}\n"
        f"  - Excel 7 sheet: {out_xlsx}\n"
        f"  - Báo cáo Markdown: {out_md}\n"
        f"  - Gói Tư liệu NCKH 2026-2027: {out_ev}"
    )
    return 0


def cmd_enrich_views(args: argparse.Namespace) -> int:
    in_path = Path(args.input)
    first_line = ""
    with in_path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                first_line = line.strip()
                break
    if not first_line:
        console.print(f"[yellow]File {in_path} trống.[/yellow]")
        return 0

    first_obj = json.loads(first_line)
    is_analyzed = "post" in first_obj and isinstance(first_obj["post"], dict)
    items = load_analyzed_jsonl(in_path) if is_analyzed else [AnalyzedPost(post=p) for p in load_posts_jsonl(in_path)]
    posts = [it.post for it in items]

    client = _make_client(args)
    updated = _enrich_top_views(
        client,
        posts,
        args.max_items,
        Path(args.state_db) if args.state_db else None,
        workers=max(1, getattr(args, "workers", 6)),
    )
    out_path = Path(args.out) if args.out else in_path.with_name(f"{in_path.stem}_views{in_path.suffix}")
    if is_analyzed:
        save_jsonl(items, out_path)
    else:
        save_jsonl(posts, out_path)
    _print_posts_preview(posts)
    console.print(f"[green]Đã bổ sung lượt xem cho {updated}/{len(posts)} bài -> {out_path}[/green]")
    return 0


def cmd_dedup(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    near_dedup = not bool(args.no_near_dedup)
    if args.clean_state_db:
        store = CrawlStateStore(Path(args.state_db))
        try:
            db_res = store.compact_and_deduplicate(near_dedup=near_dedup)
        finally:
            store.close()
        console.print(
            f"[cyan]Dọn trùng & nén State DB ({args.state_db}): "
            f"{db_res['before']} -> {db_res['after']} bài (gộp {db_res['removed']} bản trùng)[/cyan]"
        )

    if args.input:
        in_path = Path(args.input)
        first_line = ""
        with in_path.open("r", encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    first_line = line.strip()
                    break
        if not first_line:
            console.print(f"[yellow]File {in_path} trống.[/yellow]")
            return 0
        first_obj = json.loads(first_line)
        is_analyzed = "post" in first_obj and isinstance(first_obj["post"], dict)
        out_path = Path(args.out) if args.out else in_path.with_name(f"{in_path.stem}_deduped{in_path.suffix}")

        if is_analyzed:
            raw_items = load_analyzed_jsonl(in_path, deduplicate=False)
            before_n = len(raw_items)
            deduped_items = deduplicate_analyzed_posts(raw_items, near_dedup=near_dedup)
            if args.drop_noise:
                deduped_items = [ap for ap in deduped_items if ap.ai is None or ap.ai.is_relevant]
            save_jsonl(deduped_items, out_path)
            after_n = len(deduped_items)
        else:
            raw_posts = load_posts_jsonl(in_path, deduplicate=False)
            before_n = len(raw_posts)
            if args.drop_noise:
                deduped_posts = apply_heuristic_filter(
                    raw_posts,
                    near_dedup=near_dedup,
                    max_per_author=args.max_per_author if args.max_per_author > 0 else None,
                    sort_by="trending",
                )
            else:
                deduped_posts = deduplicate_posts(raw_posts, near_dedup=near_dedup)
            save_jsonl(deduped_posts, out_path)
            after_n = len(deduped_posts)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        console.print(
            f"[bold green]Hoàn tất khử trùng 4 tầng ({elapsed_ms} ms):[/bold green] "
            f"{before_n} -> {after_n} bài duy nhất (loại/gộp {before_n - after_n}) -> {out_path}"
        )
    elif not args.clean_state_db:
        console.print("[yellow]Hãy truyền --input <file.jsonl> hoặc --clean-state-db.[/yellow]")
        return 1
    return 0


def cmd_crawl_arm(args: argparse.Namespace) -> int:
    """V6.0 Sovereign Apex Two-Arm crawler: strictly isolated Arm 1 (HUST) or Arm 2 (Threads General Community)."""
    arm = args.arm
    client = _make_client(args)
    workers = max(1, getattr(args, "workers", 6))
    state_path = Path(args.state_db)
    store = CrawlStateStore(state_path)
    all_posts: list[ThreadsPost] = []

    exclude_ids: set[str] = set()
    if args.exclude_jsonl:
        ex_path = Path(args.exclude_jsonl)
        if ex_path.exists():
            exclude_ids = {p.id for p in load_posts_jsonl(ex_path, deduplicate=False)}
            console.print(f"[cyan]Loại trừ {len(exclude_ids)} bài từ {ex_path} để đảm bảo độc lập 2 nhánh[/cyan]")

    try:
        if arm == "arm1_hust":
            queries = args.queries or list(EXTENDED_6M_HUST_QUERIES)
            tags = list(DEFAULT_HUST_TAGS)
            dorks = list(EXTENDED_6M_WEB_DORKS)
            feed_pages = args.feed_pages if args.feed_pages is not None else 0
        else:
            queries = args.queries or list(COMMUNITY_VN_QUERIES)
            tags = list(COMMUNITY_VN_TAGS)
            dorks = list(COMMUNITY_VN_WEB_DORKS)
            feed_pages = args.feed_pages if args.feed_pages is not None else 22

        if feed_pages > 0:
            feed_posts = client.crawl_platform_feed(country=args.country, max_pages=feed_pages)
            console.print(f"[cyan][{arm}] Platform Feed ({args.country}, {feed_pages}p): {len(feed_posts)} bài[/cyan]")
            all_posts.extend(feed_posts)

        if not args.no_live_crawl:
            search_tasks = [(q, "keyword", sort) for q in queries for sort in ("top", "recent")]
            search_batch = client.crawl_search_batch(
                search_tasks,
                max_pages=args.search_pages,
                since_days=args.since_days,
                workers=workers,
            )
            all_posts.extend(search_batch)
            all_posts = deduplicate_posts(all_posts, near_dedup=False)
            console.print(f"[cyan][{arm}] Search ({len(search_tasks)} truy vấn): {len(all_posts)} bài duy nhất[/cyan]")

            if not args.no_tags and tags:
                tag_tasks = [(tg, "tag", "top") for tg in tags]
                tag_batch = client.crawl_search_batch(
                    tag_tasks,
                    max_pages=2,
                    since_days=args.since_days,
                    workers=workers,
                )
                all_posts.extend(tag_batch)
                all_posts = deduplicate_posts(all_posts, near_dedup=False)
                console.print(f"[cyan][{arm}] Tag surface ({len(tags)} tags): +{len(tag_batch)} bài thô[/cyan]")

            if args.profile_expand > 0:
                cand_users: list[str] = []
                seen_u: set[str] = set()
                if arm == "arm1_hust":
                    for post in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True):
                        if classify_heuristic_bucket(post)[0] == "direct_hust_candidate":
                            u = (post.author_username or "").strip().lower()
                            if u and u != "unknown" and u not in seen_u:
                                seen_u.add(u)
                                cand_users.append(u)
                    found_u = client.crawl_search_users_batch(
                        [*DEFAULT_USER_SEARCH_QUERIES, "KTX Bách khoa", "SOICT", "HUST confession"],
                        limit=30,
                        workers=min(workers, 4),
                    )
                    for usr in found_u:
                        if usr.username not in seen_u and is_hust_or_vn_student_user(usr):
                            seen_u.add(usr.username)
                            cand_users.append(usr.username)
                else:
                    for post in sorted(all_posts, key=lambda p: p.metrics.weighted_virality_score, reverse=True):
                        bkt, _ = classify_heuristic_bucket(post)
                        if bkt != "direct_hust_candidate" and bkt != "likely_noise":
                            u = (post.author_username or "").strip().lower()
                            if u and u != "unknown" and u not in seen_u:
                                seen_u.add(u)
                                cand_users.append(u)

                target_u = cand_users[: args.profile_expand]
                if target_u:
                    prof_posts = client.crawl_profiles_batch(
                        target_u,
                        max_pages=args.profile_pages,
                        include_reposts=True,
                        include_replies=False,
                        since_days=args.since_days,
                        workers=min(workers, 4),
                    )
                    all_posts.extend(prof_posts)
                    console.print(f"[cyan][{arm}] Profile expand ({len(target_u)} acc): +{len(prof_posts)} bài thô[/cyan]")

            if args.snowball_top > 0 and all_posts:
                if arm == "arm1_hust":
                    seed_pool = [
                        p for p in sorted(all_posts, key=lambda x: x.metrics.weighted_virality_score, reverse=True)
                        if classify_heuristic_bucket(p)[0] == "direct_hust_candidate"
                    ]
                else:
                    seed_pool = [
                        p for p in sorted(all_posts, key=lambda x: x.metrics.weighted_virality_score, reverse=True)
                        if classify_heuristic_bucket(p)[0] not in ("direct_hust_candidate", "likely_noise")
                    ]
                seeds = seed_pool[: args.snowball_top]
                if seeds:
                    rel_posts = client.crawl_related_batch(
                        seeds,
                        owner_posts_count=3,
                        skip_owner_threads=True,
                        workers=min(workers, 4),
                    )
                    all_posts.extend(rel_posts)
                    console.print(f"[cyan][{arm}] Snowball ({len(seeds)} seeds): +{len(rel_posts)} bài[/cyan]")

            if not args.no_web_dorks and dorks:
                existing_codes = {p.code for p in all_posts}
                dork_hits = client.discover_post_codes_from_web(
                    dorks,
                    max_codes_per_query=8,
                    include_bing=bool(args.use_bing),
                    workers=min(workers, 4),
                )
                missing_hits = [(c, dq) for c, dq in dork_hits if c not in existing_codes]
                if missing_hits:
                    details_map = client.fetch_posts_details_batch([c for c, _ in missing_hits], workers=workers)
                    hyd = 0
                    for code, dq in missing_hits:
                        post = details_map.get(code)
                        if post:
                            post.source_surface = "web_dork_discovery"
                            post.source_query = dq
                            all_posts.append(post)
                            hyd += 1
                    console.print(f"[cyan][{arm}] Web Dork: +{hyd} bài[/cyan]")

        if all_posts:
            all_posts = store.record_posts(all_posts)

        if args.merge_state_db:
            historical = store.list_tracked_posts(limit=None, since_days=args.since_days)
            console.print(f"[cyan][{arm}] Hợp nhất State DB ({args.since_days}d): +{len(historical)} bản ghi[/cyan]")
            all_posts.extend(historical)
    finally:
        store.close()

    filtered = filter_for_arm(
        all_posts,
        arm=arm,
        since_days=args.since_days,
        min_engagement=args.min_engagement,
        sort_by=args.sort_by,
        max_per_author=args.max_per_author,
        exclude_post_ids=exclude_ids,
    )
    if args.max_posts > 0 and len(filtered) > args.max_posts:
        # Preserve 6-month balance while prioritizing high-discussion & trending posts
        filtered = filtered[: args.max_posts]

    if args.enrich_replies > 0 and filtered:
        # Sort copy by reply_count descending so comment extraction harvests maximum unique commenters!
        by_replies = sorted(
            filtered,
            key=lambda p: (p.metrics.reply_count, p.metrics.weighted_virality_score),
            reverse=True,
        )
        rep_cnt = client.enrich_replies_batch(
            by_replies,
            max_posts=args.enrich_replies,
            max_replies=args.max_replies,
            workers=min(workers, 6),
        )
        console.print(f"[cyan][{arm}] Đã bổ sung chuỗi bình luận tầng 2 cho {rep_cnt} bài viết[/cyan]")

    _enrich_top_views(client, filtered, args.enrich_views, state_path, workers=workers)

    if filtered:
        store_upd = CrawlStateStore(state_path)
        try:
            store_upd.update_enriched_posts(filtered)
        finally:
            store_upd.close()

    out_posts = Path(args.out or f"data/raw/{arm}_posts_{_run_tag()}.jsonl")
    save_jsonl(filtered, out_posts)

    comments = extract_unique_comments(
        filtered,
        arm=arm,
        max_comments_per_post=args.max_comments_per_post,
        exclude_post_author=True,
        dedup_by_commenter=True,
        min_text_len=8,
        vietnamese_only=True,
    )
    out_cmts = Path(args.out_comments or f"data/raw/{arm}_unique_comments_{_run_tag()}.jsonl")
    save_comments_jsonl(comments, out_cmts)

    _print_posts_preview(filtered, limit=12)
    tel = client.telemetry()
    console.print(
        f"[bold green]Hoàn tất crawl-arm ({arm}):[/bold green] "
        f"{len(filtered)} bài viết sạch -> {out_posts} | "
        f"{len(comments)} người bình luận độc nhất -> {out_cmts}"
    )
    console.print(
        f"[cyan]Telemetry V6.0:[/cyan] HTTP={tel['http_metrics']} | "
        f"AIMD_RPS={tel['rate_limiter']['current_rps']} (throttles={tel['rate_limiter']['throttles']})"
    )
    return 0


def cmd_analyze_comments(args: argparse.Namespace) -> int:
    """Analyze extracted unique-user comments (1 account = 1 independent observation)."""
    in_path = Path(args.input)
    comments = load_extracted_comments_jsonl(in_path)
    if args.max_items and args.max_items > 0:
        comments = comments[: args.max_items]
    console.print(f"[cyan]Đang mã hóa {len(comments)} bình luận độc lập bằng {args.provider} ({args.model or 'default'})...[/cyan]")

    analyzer = DualLLMAnalyzer(
        provider=args.provider,
        model=args.model,
        api_key=args.api_key,
        rpm_limit=args.rpm,
    )
    try:
        def _progress(done: int, total: int, res: AnalyzedComment) -> None:
            if done % 25 == 0 or done == total:
                st = res.ai.stance_toward_post if res.ai else "error"
                console.print(f"  [{done}/{total}] @{res.comment.commenter_username} -> {st}")

        analyzed = analyzer.analyze_comments_batch(
            comments,
            max_items=args.max_items if args.max_items > 0 else None,
            workers=max(1, args.workers),
            progress_cb=_progress,
        )
    finally:
        analyzer.close()

    out_path = Path(args.out or f"data/filtered/{in_path.stem}_coded.jsonl")
    save_comments_jsonl(analyzed, out_path)
    ok_n = sum(1 for a in analyzed if a.ai is not None)
    valid_n = sum(1 for a in analyzed if a.ai and a.ai.is_valid_opinion)
    console.print(
        f"[bold green]Đã mã hóa {ok_n}/{len(analyzed)} bình luận (hợp lệ: {valid_n}) -> {out_path}[/bold green]"
    )
    return 0


def cmd_compare_arms(args: argparse.Namespace) -> int:
    """Generate Arm 1 workbook, Arm 2 workbook, and Master Cross-Arm Comparative reports + HTML5 Dashboard."""
    a1_posts = load_analyzed_jsonl(Path(args.arm1_posts))
    a1_cmts = load_analyzed_comments_jsonl(Path(args.arm1_comments))
    a2_posts = load_analyzed_jsonl(Path(args.arm2_posts))
    a2_cmts = load_analyzed_comments_jsonl(Path(args.arm2_comments))

    out_dir = Path(args.out_dir or "data/reports")
    out_dir.mkdir(parents=True, exist_ok=True)
    prefix = args.prefix or "nckh_v6"

    a1_xlsx = export_arm_excel(
        a1_posts, a1_cmts, out_dir / f"{prefix}_arm1_hust.xlsx", arm_label="Arm 1 — HUST Internal Validation", recent_days=args.recent_days
    )
    a2_xlsx = export_arm_excel(
        a2_posts, a2_cmts, out_dir / f"{prefix}_arm2_community.xlsx", arm_label="Arm 2 — Threads General Community Benchmark", recent_days=args.recent_days
    )

    cmp_data = compare_two_arms(a1_posts, a1_cmts, a2_posts, a2_cmts, recent_days=args.recent_days)
    cmp_json = out_dir / f"{prefix}_two_arm_comparison.json"
    cmp_json.write_text(json.dumps(cmp_data, ensure_ascii=False, indent=2), encoding="utf-8")

    bench_md = ""
    if args.benchmark_md and Path(args.benchmark_md).exists():
        bench_md = Path(args.benchmark_md).read_text(encoding="utf-8")

    cmp_xlsx = export_two_arm_comparison_excel(cmp_data, out_dir / f"{prefix}_two_arm_comparison.xlsx")
    cmp_md = export_two_arm_markdown(cmp_data, out_dir / f"{prefix}_two_arm_comparison.md", model_benchmark_md=bench_md)
    cmp_html = export_two_arm_dashboard_html(cmp_data, out_dir / f"{prefix}_two_arm_dashboard.html")

    console.print(
        f"[bold green]Hoàn tất xuất bộ báo cáo V6.0 Two-Arm:[/bold green]\n"
        f"  - Arm 1 HUST Excel: {a1_xlsx}\n"
        f"  - Arm 2 Community Excel: {a2_xlsx}\n"
        f"  - Master Comparison Excel: {cmp_xlsx}\n"
        f"  - Master Comparison MD: {cmp_md}\n"
        f"  - Interactive Dashboard HTML: {cmp_html}\n"
        f"  - Stats JSON: {cmp_json}"
    )
    return 0


def _add_common_crawl_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--since-days", type=float, default=None, help="Chỉ giữ bài đăng trong N ngày gần nhất")
    p.add_argument("--sort-by", choices=("heuristic", "trending", "virality"), default="trending")
    p.add_argument("--all-languages", action="store_true")
    p.add_argument("--enrich-views", type=int, default=15, help="Số bài top cần lấy lượt xem từ /t/<code> (0 để bỏ qua, -1 để lấy toàn bộ)")
    p.add_argument("--workers", type=int, default=6, help="Số luồng crawl & enrich song song")
    p.add_argument("--proxy", default=None)
    p.add_argument("--proxies-file", default=None, help="File danh sách proxy xoay vòng (mỗi dòng 1 proxy)")
    p.add_argument("--state-db", default="cache/crawl_state.sqlite", help="SQLite lưu lịch sử snapshot")
    p.add_argument("--out", default=None)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="threads-hust",
        description="Threads Trending & HUST NCKH 2026-2027 Crawler + Gemini / NVIDIA NIM Filter (V2)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_feed = sub.add_parser("crawl-feed", help="Crawl luồng 'For You / Trending' nền tảng theo quốc gia")
    p_feed.add_argument("--country", default="VN", help="Mã quốc gia (mặc định: VN)")
    p_feed.add_argument("--pages", type=int, default=4, help="Số trang phân trang cursor")
    p_feed.add_argument("--enrich-replies", type=int, default=5)
    p_feed.add_argument("--max-replies", type=int, default=20)
    p_feed.add_argument("--min-engagement", type=int, default=0)
    _add_common_crawl_args(p_feed)
    p_feed.set_defaults(func=cmd_crawl_feed)

    p_search = sub.add_parser("crawl-search", help="Crawl bài Threads theo từ khóa hoặc tag HUST")
    p_search.add_argument("--queries", nargs="+", default=None)
    p_search.add_argument("--mode", choices=("keyword", "tag"), default="keyword")
    p_search.add_argument("--sorts", nargs="+", choices=("top", "recent"), default=["top", "recent"])
    p_search.add_argument("--enrich-replies", type=int, default=8)
    p_search.add_argument("--max-replies", type=int, default=25)
    p_search.add_argument("--min-engagement", type=int, default=0)
    _add_common_crawl_args(p_search)
    p_search.set_defaults(func=cmd_crawl_search)

    p_prof = sub.add_parser("crawl-profile", help="Crawl bài viết/replies/reposts từ tài khoản công khai")
    p_prof.add_argument("--users", nargs="+", required=True)
    p_prof.add_argument("--pages", type=int, default=3)
    p_prof.add_argument("--include-replies", action="store_true")
    p_prof.add_argument("--include-reposts", action="store_true")
    p_prof.add_argument("--min-engagement", type=int, default=0)
    _add_common_crawl_args(p_prof)
    p_prof.set_defaults(func=cmd_crawl_profile)

    p_users = sub.add_parser("crawl-users", help="Tìm tài khoản/confession/cộng đồng liên quan HUST")
    p_users.add_argument("--queries", nargs="+", default=None)
    p_users.add_argument("--limit", type=int, default=30)
    p_users.add_argument("--proxy", default=None)
    p_users.add_argument("--proxies-file", default=None)
    p_users.add_argument("--out", default=None)
    p_users.set_defaults(func=cmd_crawl_users)

    p_tag = sub.add_parser("crawl-tag", help="Crawl hashtag kèm tổng số bài & số bài mới của tag")
    p_tag.add_argument("--tags", nargs="+", required=True)
    _add_common_crawl_args(p_tag)
    p_tag.set_defaults(func=cmd_crawl_tag)

    p_rel = sub.add_parser("crawl-related", help="Snowball crawl các bài liên quan thuật toán từ bài gốc")
    p_rel.add_argument("--posts", nargs="+", required=True, help="Link/shortcode/ID bài Threads")
    _add_common_crawl_args(p_rel)
    p_rel.set_defaults(func=cmd_crawl_related)

    p_snap = sub.add_parser("refresh-snapshots", help="Quét lại các bài trong state DB để đo tốc độ tăng delta/giờ")
    p_snap.add_argument("--limit", type=int, default=40)
    _add_common_crawl_args(p_snap)
    p_snap.set_defaults(func=cmd_refresh_snapshots)

    p_views = sub.add_parser("enrich-views", help="Bổ sung lượt xem (view_count) cho file JSONL đã thu thập")
    p_views.add_argument("--input", required=True)
    p_views.add_argument("--max-items", type=int, default=-1, help="Số bài top cần lấy lượt xem (-1 = toàn bộ)")
    p_views.add_argument("--workers", type=int, default=6)
    p_views.add_argument("--proxy", default=None)
    p_views.add_argument("--proxies-file", default=None)
    p_views.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_views.add_argument("--out", default=None)
    p_views.set_defaults(func=cmd_enrich_views)

    p_pw = sub.add_parser("crawl-playwright", help="Crawl bằng Playwright (hỗ trợ đăng nhập lấy Trending Now)")
    p_pw.add_argument("--queries", nargs="+", default=None)
    p_pw.add_argument("--scrolls", type=int, default=5)
    p_pw.add_argument("--headful", action="store_true")
    p_pw.add_argument("--login-wait", type=int, default=0)
    p_pw.add_argument("--no-home", action="store_true")
    p_pw.add_argument("--no-trending", action="store_true")
    _add_common_crawl_args(p_pw)
    p_pw.set_defaults(func=cmd_crawl_playwright)

    p_models = sub.add_parser("list-models", help="Liệt kê model đang mở trên Kira AI, Gemini hoặc NVIDIA NIM")
    p_models.add_argument("--provider", choices=("kira", "gemini", "nim"), required=True)
    p_models.add_argument("--api-key", default=None)
    p_models.set_defaults(func=cmd_list_models)

    p_analyze = sub.add_parser("analyze", help="Mã hóa 15 nhóm B5 + ELM + Giải mã kép bằng Kira AI, Gemini hoặc NVIDIA NIM")
    p_analyze.add_argument("--input", required=True)
    p_analyze.add_argument("--provider", choices=("auto", "kira", "gemini", "nim"), default="auto")
    p_analyze.add_argument("--model", default=None)
    p_analyze.add_argument("--api-key", default=None)
    p_analyze.add_argument("--max-items", type=int, default=100)
    p_analyze.add_argument("--min-engagement", type=int, default=0)
    p_analyze.add_argument("--since-days", type=float, default=None)
    p_analyze.add_argument("--recent-days", type=float, default=30.0)
    p_analyze.add_argument("--sort-by", choices=("heuristic", "trending", "virality"), default="trending")
    p_analyze.add_argument("--rpm", type=int, default=None)
    p_analyze.add_argument("--workers", type=int, default=4, help="Số luồng gọi AI song song")
    p_analyze.add_argument("--all-languages", action="store_true")
    p_analyze.add_argument("--with-synthesis", action="store_true")
    p_analyze.add_argument("--out", default=None)
    p_analyze.add_argument("--out-xlsx", default=None)
    p_analyze.add_argument("--out-md", default=None)
    p_analyze.add_argument("--out-evidence", default=None)
    p_analyze.set_defaults(func=cmd_analyze)

    p_rep = sub.add_parser("report", help="Xuất lại Excel/CSV/Markdown/Evidence Pack từ file JSONL đã có")
    p_rep.add_argument("--input", required=True)
    p_rep.add_argument("--recent-days", type=float, default=30.0)
    p_rep.add_argument("--extended-sheets", action="store_true", help="Xuất đủ 11 sheet thống kê mở rộng V4.0")
    p_rep.add_argument("--out-csv", default=None)
    p_rep.add_argument("--out-xlsx", default=None)
    p_rep.add_argument("--out-md", default=None)
    p_rep.add_argument("--out-evidence", default=None)
    p_rep.add_argument("--out-html", default=None)
    p_rep.set_defaults(func=cmd_report)

    p_c6 = sub.add_parser("crawl-6months", help="Crawl sâu 6 tháng đa bề mặt V4.0 (không gọi API LLM ngoài)")
    p_c6.add_argument("--country", default="VN")
    p_c6.add_argument("--feed-pages", type=int, default=16)
    p_c6.add_argument("--queries", nargs="+", default=None)
    p_c6.add_argument("--profile-expand", type=int, default=28)
    p_c6.add_argument("--profile-pages", type=int, default=6)
    p_c6.add_argument("--snowball-top", type=int, default=14)
    p_c6.add_argument("--no-tags", action="store_true")
    p_c6.add_argument("--no-web-dorks", action="store_true")
    p_c6.add_argument("--use-bing", action="store_true", help="Mở rộng web discovery qua Bing HTML")
    p_c6.add_argument("--merge-state-db", action="store_true", help="Hợp nhất thêm bài lịch sử trong state DB")
    p_c6.add_argument("--refresh-top-snapshots", type=int, default=30)
    p_c6.add_argument("--enrich-replies", type=int, default=50)
    p_c6.add_argument("--max-replies", type=int, default=20)
    p_c6.add_argument("--enrich-views", type=int, default=250)
    p_c6.add_argument("--min-engagement", type=int, default=0)
    p_c6.add_argument("--since-days", type=float, default=180.0)
    p_c6.add_argument("--recent-days", type=float, default=30.0)
    p_c6.add_argument("--sort-by", choices=("heuristic", "trending", "virality"), default="trending")
    p_c6.add_argument("--all-languages", action="store_true")
    p_c6.add_argument("--max-per-author", type=int, default=15, help="Giới hạn tối đa số bài/tác giả (0 = không giới hạn)")
    p_c6.add_argument("--workers", type=int, default=6)
    p_c6.add_argument("--proxy", default=None)
    p_c6.add_argument("--proxies-file", default=None)
    p_c6.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_c6.add_argument("--out", default=None)
    p_c6.set_defaults(func=cmd_crawl_6months)

    p_ap = sub.add_parser("audit-prepare", help="Chia shard phân tầng 6 tháng để Agent kiểm định trực tiếp")
    p_ap.add_argument("--input", required=True)
    p_ap.add_argument("--out-dir", default=None)
    p_ap.add_argument("--target-count", type=int, default=540, help="Số bài chọn kiểm định (0 = toàn bộ)")
    p_ap.add_argument("--shard-size", type=int, default=45)
    p_ap.set_defaults(func=cmd_audit_prepare)

    p_af = sub.add_parser("audit-finalize", help="Hợp nhất phán quyết Agent + xuất báo cáo V4.0 (11 sheets + HTML)")
    p_af.add_argument("--input", required=True)
    p_af.add_argument("--verdicts", nargs="+", required=True)
    p_af.add_argument("--auditor-id", default="antigravity-expert-auditor")
    p_af.add_argument("--synthesis-file", default=None)
    p_af.add_argument("--compare-cache", default="cache/ai_cache.sqlite")
    p_af.add_argument("--no-cache-write", action="store_true")
    p_af.add_argument("--recent-days", type=float, default=30.0)
    p_af.add_argument("--strict", action="store_true")
    p_af.add_argument("--out-jsonl", default=None)
    p_af.add_argument("--out-xlsx", default=None)
    p_af.add_argument("--out-md", default=None)
    p_af.add_argument("--out-evidence", default=None)
    p_af.add_argument("--out-html", default=None)
    p_af.add_argument("--out-qa", default=None)
    p_af.set_defaults(func=cmd_audit_finalize)

    p_dbs = sub.add_parser("db-stats", help="Xem thống kê 6 tháng trong cache/crawl_state.sqlite")
    p_dbs.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_dbs.add_argument("--since-days", type=float, default=180.0)
    p_dbs.add_argument("--json", action="store_true")
    p_dbs.set_defaults(func=cmd_db_stats)

    p_dedup = sub.add_parser("dedup", help="Khử trùng lặp 4 tầng (JSONL + State DB) và lọc nhiễu V5.0")
    p_dedup.add_argument("--input", default=None, help="File JSONL đầu vào (raw hoặc analyzed)")
    p_dedup.add_argument("--out", default=None, help="File JSONL đầu ra sau khử trùng")
    p_dedup.add_argument("--clean-state-db", action="store_true", help="Gộp trùng & nén cache/crawl_state.sqlite")
    p_dedup.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_dedup.add_argument("--drop-noise", action="store_true", help="Loại bỏ bài nhiễu theo bộ lọc V5.0")
    p_dedup.add_argument("--max-per-author", type=int, default=0, help="Giới hạn bài/tác giả (0 = không giới hạn)")
    p_dedup.add_argument("--no-near-dedup", action="store_true", help="Chỉ khử trùng chính xác ID/code/fingerprint")
    p_dedup.set_defaults(func=cmd_dedup)

    p_carm = sub.add_parser(
        "crawl-arm",
        help="V6.0 Crawl tách nhánh độc lập: arm1_hust (kiểm chứng HUST) hoặc arm2_community (cộng đồng Threads VN)",
    )
    p_carm.add_argument("--arm", choices=("arm1_hust", "arm2_community"), required=True)
    p_carm.add_argument("--country", default="VN")
    p_carm.add_argument("--feed-pages", type=int, default=None)
    p_carm.add_argument("--search-pages", type=int, default=3)
    p_carm.add_argument("--queries", nargs="+", default=None)
    p_carm.add_argument("--profile-expand", type=int, default=18)
    p_carm.add_argument("--profile-pages", type=int, default=4)
    p_carm.add_argument("--snowball-top", type=int, default=12)
    p_carm.add_argument("--no-tags", action="store_true")
    p_carm.add_argument("--no-web-dorks", action="store_true")
    p_carm.add_argument("--no-live-crawl", action="store_true", help="Chỉ lọc/enrich từ state DB có sẵn")
    p_carm.add_argument("--use-bing", action="store_true")
    p_carm.add_argument("--merge-state-db", action="store_true")
    p_carm.add_argument("--exclude-jsonl", default=None, help="Loại trừ post_id từ nhánh còn lại để đảm bảo độc lập 100%%")
    p_carm.add_argument("--enrich-replies", type=int, default=120)
    p_carm.add_argument("--max-replies", type=int, default=35)
    p_carm.add_argument("--max-comments-per-post", type=int, default=18)
    p_carm.add_argument("--enrich-views", type=int, default=400)
    p_carm.add_argument("--min-engagement", type=int, default=0)
    p_carm.add_argument("--since-days", type=float, default=180.0)
    p_carm.add_argument("--sort-by", choices=("heuristic", "trending", "virality"), default="trending")
    p_carm.add_argument("--max-per-author", type=int, default=10)
    p_carm.add_argument("--max-posts", type=int, default=650)
    p_carm.add_argument("--workers", type=int, default=6)
    p_carm.add_argument("--proxy", default=None)
    p_carm.add_argument("--proxies-file", default=None)
    p_carm.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_carm.add_argument("--out", default=None)
    p_carm.add_argument("--out-comments", default=None)
    p_carm.set_defaults(func=cmd_crawl_arm)

    p_acmt = sub.add_parser("analyze-comments", help="V6.0 Mã hóa nhận thức tầng người bình luận độc nhất (1 user = 1 obs)")
    p_acmt.add_argument("--input", required=True)
    p_acmt.add_argument("--provider", choices=("auto", "kira", "gemini", "nim"), default="auto")
    p_acmt.add_argument("--model", default=None)
    p_acmt.add_argument("--api-key", default=None)
    p_acmt.add_argument("--max-items", type=int, default=600)
    p_acmt.add_argument("--rpm", type=int, default=None)
    p_acmt.add_argument("--workers", type=int, default=6)
    p_acmt.add_argument("--out", default=None)
    p_acmt.set_defaults(func=cmd_analyze_comments)

    p_cmp = sub.add_parser("compare-arms", help="V6.0 Xuất báo cáo đối chiếu thống kê Arm 1 (HUST) vs Arm 2 (Community)")
    p_cmp.add_argument("--arm1-posts", required=True)
    p_cmp.add_argument("--arm1-comments", required=True)
    p_cmp.add_argument("--arm2-posts", required=True)
    p_cmp.add_argument("--arm2-comments", required=True)
    p_cmp.add_argument("--recent-days", type=float, default=30.0)
    p_cmp.add_argument("--out-dir", default="data/reports")
    p_cmp.add_argument("--prefix", default="nckh_v6")
    p_cmp.add_argument("--benchmark-md", default=None)
    p_cmp.set_defaults(func=cmd_compare_arms)

    p_pipe = sub.add_parser("pipeline", help="Chạy trọn gói Crawl -> Snapshot -> Lọc -> AI (B5/ELM) -> Excel/MD")
    p_pipe.add_argument("--country", default="VN")
    p_pipe.add_argument("--feed-pages", type=int, default=4)
    p_pipe.add_argument("--queries", nargs="+", default=None)
    p_pipe.add_argument("--snowball-top", type=int, default=6, help="Số bài top (ưu tiên HUST + viral) để snowball bài liên quan")
    p_pipe.add_argument("--profile-expand", type=int, default=12, help="Số tài khoản HUST/tác giả khám phá được để cào sâu profile")
    p_pipe.add_argument("--profile-pages", type=int, default=3, help="Số trang phân trang mỗi profile HUST")
    p_pipe.add_argument("--no-tags", action="store_true", help="Bỏ qua bước mở rộng tag surface")
    p_pipe.add_argument("--no-web-dorks", action="store_true", help="Bỏ qua bước tìm bài qua web index DuckDuckGo")
    p_pipe.add_argument("--incremental", action="store_true", help="Chỉ xử lý bài mới chưa có trong state DB")
    p_pipe.add_argument("--enrich-replies", type=int, default=10)
    p_pipe.add_argument("--max-replies", type=int, default=20)
    p_pipe.add_argument("--enrich-views", type=int, default=30, help="Số bài top cần lấy lượt xem từ /t/<code> (0 để bỏ qua, -1 để lấy toàn bộ)")
    p_pipe.add_argument("--min-engagement", type=int, default=0)
    p_pipe.add_argument("--since-days", type=float, default=None)
    p_pipe.add_argument("--recent-days", type=float, default=30.0)
    p_pipe.add_argument("--sort-by", choices=("heuristic", "trending", "virality"), default="trending")
    p_pipe.add_argument("--all-languages", action="store_true")
    p_pipe.add_argument("--max-per-author", type=int, default=12, help="Giới hạn tối đa số bài/tác giả (0 = không giới hạn)")
    p_pipe.add_argument("--provider", choices=("auto", "kira", "gemini", "nim", "none"), default="auto")
    p_pipe.add_argument("--model", default=None)
    p_pipe.add_argument("--api-key", default=None)
    p_pipe.add_argument("--max-ai-items", type=int, default=80)
    p_pipe.add_argument("--rpm", type=int, default=None)
    p_pipe.add_argument("--workers", type=int, default=4, help="Số luồng gọi AI song song")
    p_pipe.add_argument("--with-synthesis", action="store_true")
    p_pipe.add_argument("--proxy", default=None)
    p_pipe.add_argument("--proxies-file", default=None)
    p_pipe.add_argument("--state-db", default="cache/crawl_state.sqlite")
    p_pipe.add_argument("--out-xlsx", default=None)
    p_pipe.add_argument("--out-md", default=None)
    p_pipe.add_argument("--out-evidence", default=None)
    p_pipe.set_defaults(func=cmd_pipeline)

    return parser


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    load_dotenv(Path(".env"))
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
