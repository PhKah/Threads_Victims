from __future__ import annotations

import html as html_lib
import json
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
import pandas as pd

from .audit import compute_statistical_analysis
from .filters import deduplicate_analyzed_posts, deduplicate_posts
from .models import (
    AnalyzedPost,
    AuditQualityReport,
    B5_LABELS_VI,
    ThreadsPost,
    TrendingTopic,
    UserAccountSummary,
)

_ILLEGAL_XL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean_xl_str(val: str) -> str:
    return _ILLEGAL_XL_RE.sub("", val) if val else ""


def save_jsonl(
    records: Iterable[ThreadsPost | AnalyzedPost | TrendingTopic | UserAccountSummary],
    path: Path,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            line = rec.model_dump_json().replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
            fh.write(line + "\n")
    return path


def load_posts_jsonl(
    path: Path,
    *,
    deduplicate: bool = True,
    near_dedup: bool = False,
) -> list[ThreadsPost]:
    posts: list[ThreadsPost] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                posts.append(ThreadsPost.model_validate_json(line))
            except Exception:
                obj = json.loads(line)
                if "post" in obj and isinstance(obj["post"], dict):
                    posts.append(ThreadsPost.model_validate(obj["post"]))
                else:
                    posts.append(ThreadsPost.model_validate(obj))
    if deduplicate and len(posts) > 1:
        return deduplicate_posts(posts, near_dedup=near_dedup)
    return posts


def load_analyzed_jsonl(
    path: Path,
    *,
    deduplicate: bool = True,
    near_dedup: bool = False,
) -> list[AnalyzedPost]:
    items: list[AnalyzedPost] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                ap = AnalyzedPost.model_validate_json(line)
                # Ensure raw ThreadsPost lines don't silently coerce if 'post' key is missing
                if ap.post is not None:
                    items.append(ap)
                    continue
            except Exception:
                pass
            obj = json.loads(line)
            if "post" in obj and isinstance(obj["post"], dict):
                items.append(AnalyzedPost.model_validate(obj))
            else:
                items.append(AnalyzedPost(post=ThreadsPost.model_validate(obj)))
    if deduplicate and len(items) > 1:
        return deduplicate_analyzed_posts(items, near_dedup=near_dedup)
    return items


def _is_relevant_item(item: AnalyzedPost) -> bool:
    if item.ai is not None:
        return bool(item.ai.is_relevant)
    return True


def _is_direct_hust(item: AnalyzedPost) -> bool:
    if item.ai is not None:
        return bool(item.ai.is_relevant and item.ai.hust_scope == "direct_hust")
    return item.post.heuristic_bucket == "direct_hust_candidate"


def flatten_analyzed_post(item: AnalyzedPost) -> dict[str, Any]:
    p = item.post
    m = p.metrics
    ai = item.ai
    replies_preview = " || ".join(
        f"@{r.author_username}: {r.text[:140]}" for r in p.replies_sample[:5]
    )
    return {
        "post_id": p.id,
        "code": p.code,
        "url": p.url,
        "author_username": p.author_username,
        "author_name": p.author_name or "",
        "author_verified": p.author_verified,
        "published_at": p.published_at or "",
        "published_month": p.published_month or "",
        "age_days": p.age_days,
        "source_surface": p.source_surface,
        "surfaces_seen": " | ".join(p.source_surfaces_seen),
        "source_query": _clean_xl_str(p.source_query),
        "duplicate_cluster_size": p.duplicate_cluster_size,
        "media_type": p.media_type,
        "carousel_count": p.carousel_count,
        "ai_detection_method": p.ai_detection_method or "",
        "topic_tag": _clean_xl_str(p.topic_tag or ""),
        "has_affiliate_link": p.has_affiliate_link,
        "author_replied_self": p.author_replied_self,
        "link_preview_domain": _clean_xl_str(p.link_preview.domain if p.link_preview else ""),
        "link_preview_title": _clean_xl_str(p.link_preview.title if p.link_preview else ""),
        "text": _clean_xl_str(p.text),
        "quoted_text": _clean_xl_str(p.quoted_text or ""),
        "like_count": m.like_count,
        "reply_count": m.reply_count,
        "repost_count": m.repost_count,
        "quote_count": m.quote_count,
        "share_count": m.share_count,
        "view_count": m.view_count,
        "total_engagement": m.total_engagement,
        "engagement_rate_per_view": m.engagement_rate_per_view,
        "weighted_virality_score": m.weighted_virality_score,
        "controversy_ratio": m.controversy_ratio,
        "velocity_per_hour": p.engagement_velocity_per_hour,
        "trending_score": p.trending_score,
        "delta_snapshots": p.delta.snapshots_count if p.delta else 0,
        "delta_views": p.delta.delta_views if p.delta else None,
        "delta_virality_per_hour": p.delta.delta_virality_per_hour if p.delta else 0.0,
        "heuristic_bucket": p.heuristic_bucket,
        "heuristic_score": p.heuristic_score,
        "replies_collected": len(p.replies_sample),
        "replies_preview": _clean_xl_str(replies_preview),
        "ai_provider": item.ai_provider or "",
        "ai_model": item.ai_model or "",
        "ai_is_relevant": ai.is_relevant if ai else None,
        "ai_hust_scope": ai.hust_scope if ai else "",
        "ai_b5_category": ai.b5_category if ai else "",
        "ai_b5_label_vi": B5_LABELS_VI.get(ai.b5_category, "") if ai else "",
        "secondary_b5_categories": " | ".join(item.secondary_b5_categories),
        "ai_sentiment": ai.sentiment if ai else "",
        "ai_elm_route": ai.elm_processing_route if ai else "",
        "ai_double_decoding_slang": ai.double_decoding_slang if ai else None,
        "ai_slang_examples": _clean_xl_str(" | ".join(ai.slang_or_irony_examples) if ai else ""),
        "ai_cognitive_mechanisms": " | ".join(ai.cognitive_mechanisms) if ai else "",
        "ai_awareness_risk_level": ai.awareness_risk_level if ai else None,
        "ai_credibility_flag": ai.credibility_flag if ai else "",
        "ai_key_narratives": _clean_xl_str(" | ".join(ai.key_narratives) if ai else ""),
        "ai_recommended_guidance": _clean_xl_str(ai.recommended_guidance_angle if ai else ""),
        "ai_rationale": _clean_xl_str(ai.rationale if ai else ""),
        "audit_status": item.audit_status,
        "audited_by": item.audited_by or "",
        "audit_confidence": item.audit_confidence,
        "audit_notes": _clean_xl_str(item.audit_notes or ""),
    }


def _build_b5_distribution_rows(items: list[AnalyzedPost]) -> list[dict[str, Any]]:
    relevant_ai = [x for x in items if x.ai is not None and x.ai.is_relevant]
    pool = relevant_ai if relevant_ai else [x for x in items if x.ai is not None]

    grouped: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in pool:
        if item.ai:
            grouped[item.ai.b5_category].append(item)

    total_ai = sum(len(v) for v in grouped.values())
    rows: list[dict[str, Any]] = []
    for code, label in B5_LABELS_VI.items():
        bucket = grouped.get(code, [])
        n = len(bucket)
        views_vals = [x.post.metrics.view_count for x in bucket if x.post.metrics.view_count is not None]
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        rows.append(
            {
                "b5_code": code,
                "b5_label_vi": label,
                "post_count": n,
                "share_pct": round((n / total_ai * 100.0), 2) if total_ai else 0.0,
                "hust_direct_count": sum(1 for x in bucket if x.ai and x.ai.hust_scope == "direct_hust"),
                "avg_views": round(sum(views_vals) / len(views_vals), 1) if views_vals else 0.0,
                "avg_likes": round(sum(x.post.metrics.like_count for x in bucket) / n, 1) if n else 0.0,
                "avg_replies": round(sum(x.post.metrics.reply_count for x in bucket) / n, 1) if n else 0.0,
                "avg_reposts": round(sum(x.post.metrics.repost_count for x in bucket) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "avg_risk_level": (
                    round(sum(x.ai.awareness_risk_level for x in bucket if x.ai) / n, 2) if n else 0.0
                ),
                "slang_double_decoding_count": sum(
                    1 for x in bucket if x.ai and x.ai.double_decoding_slang
                ),
            }
        )
    return rows


def _build_summary_rows(
    items: list[AnalyzedPost],
    *,
    audit_report: AuditQualityReport | None = None,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    total = len(items)
    if total == 0:
        return [{"metric": "overview", "category": "total_posts", "count": 0, "avg_virality": 0.0}]

    has_ai = any(i.ai is not None for i in items)
    relevant = [i for i in items if _is_relevant_item(i)] if has_ai else list(items)
    if not relevant:
        relevant = list(items)

    rows.append({"metric": "overview", "category": "total_posts", "count": total, "avg_virality": 0.0})
    rows.append({"metric": "overview", "category": "relevant_posts", "count": len(relevant), "avg_virality": 0.0})
    rows.append(
        {
            "metric": "overview",
            "category": "noise_rejected_posts",
            "count": total - len(relevant),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_likes",
            "count": sum(x.post.metrics.like_count for x in relevant),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_replies",
            "count": sum(x.post.metrics.reply_count for x in relevant),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_reposts",
            "count": sum(x.post.metrics.repost_count for x in relevant),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_quotes",
            "count": sum(x.post.metrics.quote_count for x in relevant),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_shares_visible",
            "count": sum(x.post.metrics.share_count_effective for x in relevant),
            "avg_virality": 0.0,
        }
    )
    views_present = [x.post.metrics.view_count for x in relevant if x.post.metrics.view_count is not None]
    rows.append(
        {
            "metric": "overview",
            "category": "posts_with_views",
            "count": len(views_present),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "sum_views_visible",
            "count": sum(views_present),
            "avg_virality": 0.0,
        }
    )
    rows.append(
        {
            "metric": "overview",
            "category": "posts_with_affiliate_link",
            "count": sum(1 for x in relevant if x.post.has_affiliate_link),
            "avg_virality": 0.0,
        }
    )

    by_media: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for x in relevant:
        by_media[x.post.media_type].append(x)
    for m_type, bucket in sorted(by_media.items()):
        avg_v = round(sum(b.post.metrics.weighted_virality_score for b in bucket) / len(bucket), 1)
        rows.append({"metric": "media_type", "category": m_type, "count": len(bucket), "avg_virality": avg_v})

    for label, counter in (
        ("heuristic_bucket", Counter(x.post.heuristic_bucket for x in items)),
        ("source_surface", Counter(x.post.source_surface for x in relevant)),
        ("published_month", Counter(x.post.published_month or "unknown" for x in relevant)),
        ("audit_status", Counter(x.audit_status for x in items)),
        ("ai_hust_scope", Counter(x.ai.hust_scope for x in items if x.ai)),
        ("ai_sentiment", Counter(x.ai.sentiment for x in relevant if x.ai)),
        ("ai_elm_route", Counter(x.ai.elm_processing_route for x in relevant if x.ai)),
        ("ai_double_decoding_slang", Counter(str(x.ai.double_decoding_slang) for x in relevant if x.ai)),
        ("ai_awareness_risk_level", Counter(str(x.ai.awareness_risk_level) for x in relevant if x.ai)),
    ):
        for k, v in counter.most_common():
            rows.append({"metric": label, "category": k, "count": v, "avg_virality": 0.0})

    if audit_report and audit_report.inter_rater_comparison:
        overall = audit_report.inter_rater_comparison.get("overall_external_vs_agent") or {}
        for field_name, f_stats in (overall.get("fields") or {}).items():
            kappa = f_stats.get("cohens_kappa")
            rows.append(
                {
                    "metric": "inter_rater_kappa_vs_legacy",
                    "category": field_name,
                    "count": overall.get("overlap_count", 0),
                    "avg_virality": kappa if kappa is not None else 0.0,
                }
            )
    return rows


def _style_workbook(wb: openpyxl.Workbook) -> None:
    header_fill = PatternFill(start_color="1B365D", end_color="1B365D", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
    wrap_align = Alignment(wrap_text=True, vertical="top")
    wrap_cols = {
        "text",
        "quoted_text",
        "replies_preview",
        "ai_rationale",
        "ai_recommended_guidance",
        "audit_notes",
        "b5_label_vi",
        "ai_key_narratives",
        "ai_slang_examples",
    }

    for ws in wb.worksheets:
        if ws.max_row < 1 or ws.max_column < 1:
            continue
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
        col_names: dict[int, str] = {}
        for col_idx in range(1, ws.max_column + 1):
            cell = ws.cell(row=1, column=col_idx)
            col_names[col_idx] = str(cell.value or "")
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align

        for col_idx in range(1, ws.max_column + 1):
            col_letter = get_column_letter(col_idx)
            name = col_names[col_idx]
            max_len = len(name)
            for row_idx in range(2, min(ws.max_row, 200) + 1):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is not None:
                    s_len = len(str(val).splitlines()[0]) if str(val) else 0
                    if s_len > max_len:
                        max_len = s_len
                if name in wrap_cols:
                    ws.cell(row=row_idx, column=col_idx).alignment = wrap_align
            width = min(max(max_len + 3, 12), 52 if name in wrap_cols else 32)
            ws.column_dimensions[col_letter].width = width


def export_csv(items: list[AnalyzedPost], out_path: Path) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df = pd.DataFrame([flatten_analyzed_post(i) for i in items])
    df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return out_path


def export_excel(
    items: list[AnalyzedPost],
    out_path: Path,
    *,
    recent_days: float = 30.0,
    extended_sheets: bool = False,
    audit_report: AuditQualityReport | None = None,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    items = deduplicate_analyzed_posts(items)
    flat_map = {id(i): flatten_analyzed_post(i) for i in items}
    rows = [flat_map[id(i)] for i in items]
    df_all = pd.DataFrame(rows)

    def _subset(subset_items: list[AnalyzedPost]) -> pd.DataFrame:
        sub = [flat_map[id(i)] for i in subset_items]
        return pd.DataFrame(sub) if sub else pd.DataFrame(columns=df_all.columns)

    has_ai = any(i.ai is not None for i in items)
    relevant_items = [i for i in items if _is_relevant_item(i)] if has_ai else list(items)
    df_relevant = _subset(relevant_items) if has_ai else df_all
    df_hust = _subset([i for i in items if _is_direct_hust(i)])
    platform_pool = relevant_items if (has_ai and relevant_items) else items
    df_platform = _subset(
        [
            i
            for i in platform_pool
            if i.post.source_surface.startswith("platform_feed")
            or i.post.source_surface.startswith("playwright_")
        ]
    )
    recent_items = sorted(
        [i for i in platform_pool if i.post.age_days is not None and i.post.age_days <= recent_days],
        key=lambda i: (i.post.trending_score, i.post.engagement_velocity_per_hour),
        reverse=True,
    )
    df_trending_now = _subset(recent_items)
    df_risk_slang = _subset(
        [
            i
            for i in platform_pool
            if (i.ai is not None and (i.ai.awareness_risk_level >= 4 or i.ai.double_decoding_slang))
            or i.post.metrics.controversy_ratio >= 0.15
        ]
    )
    df_b5 = pd.DataFrame(_build_b5_distribution_rows(items))
    df_summary = pd.DataFrame(_build_summary_rows(items, audit_report=audit_report))

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df_relevant.to_excel(writer, sheet_name="Filtered_Relevant", index=False)
        df_hust.to_excel(writer, sheet_name="HUST_Direct", index=False)
        df_platform.to_excel(writer, sheet_name="Platform_Trending_VN", index=False)
        df_trending_now.to_excel(writer, sheet_name="Trending_Now_Recent", index=False)
        df_b5.to_excel(writer, sheet_name="B5_Content_Distribution", index=False)
        df_risk_slang.to_excel(writer, sheet_name="Slang_DoubleDecoding_Risk", index=False)
        df_summary.to_excel(writer, sheet_name="Summary_Stats", index=False)

        if extended_sheets:
            stats = compute_statistical_analysis(items, recent_days=recent_days)
            df_monthly = pd.DataFrame(stats["monthly_trends"])
            if df_monthly.empty:
                df_monthly = pd.DataFrame(columns=["month", "post_count", "direct_hust_count"])
            df_monthly.to_excel(writer, sheet_name="Monthly_Trends_6M", index=False)

            elm_rows = [{"table": "elm_route", **r} for r in stats["elm_matrix"]]
            mech_rows = [{"table": "cognitive_mechanism", **r} for r in stats["cognitive_mechanisms"]]
            df_elm = pd.DataFrame(elm_rows + mech_rows)
            df_elm.to_excel(writer, sheet_name="ELM_Cognitive_Matrix", index=False)

            df_media = pd.DataFrame(stats["media_hybridity"])
            df_media.to_excel(writer, sheet_name="Media_Hybridity_Stats", index=False)

            qa_rows = [
                {
                    "post_id": x.post.id,
                    "code": x.post.code,
                    "url": x.post.url,
                    "author_username": x.post.author_username,
                    "published_month": x.post.published_month or "",
                    "ai_is_relevant": x.ai.is_relevant if x.ai else None,
                    "ai_hust_scope": x.ai.hust_scope if x.ai else "",
                    "ai_b5_category": x.ai.b5_category if x.ai else "",
                    "secondary_b5_categories": " | ".join(x.secondary_b5_categories),
                    "has_affiliate_link": x.post.has_affiliate_link,
                    "audit_status": x.audit_status,
                    "audited_by": x.audited_by or "",
                    "audit_confidence": x.audit_confidence,
                    "audit_notes": x.audit_notes or "",
                    "ai_rationale": x.ai.rationale if x.ai else "",
                }
                for x in items
            ]
            pd.DataFrame(qa_rows).to_excel(writer, sheet_name="Audit_QA_Log", index=False)

        _style_workbook(writer.book)

    return out_path


def _pick_diverse(
    candidates: list[AnalyzedPost],
    limit: int,
    *,
    exclude_ids: set[str] | None = None,
    max_per_author: int = 2,
) -> list[AnalyzedPost]:
    chosen: list[AnalyzedPost] = []
    chosen_ids: set[str] = set()
    author_counts: Counter[str] = Counter()
    excluded = exclude_ids or set()

    for pass_exclude in (True, False):
        if len(chosen) >= limit:
            break
        for ap in candidates:
            pid = ap.post.id
            if pid in chosen_ids or (pass_exclude and pid in excluded):
                continue
            uname = (ap.post.author_username or "").strip().lower()
            if pass_exclude and uname and uname != "unknown" and author_counts[uname] >= max_per_author:
                continue
            chosen_ids.add(pid)
            if uname and uname != "unknown":
                author_counts[uname] += 1
            chosen.append(ap)
            if len(chosen) >= limit:
                break
    return chosen


def export_markdown_report(
    items: list[AnalyzedPost],
    out_path: Path,
    *,
    llm_synthesis: str | None = None,
    recent_days: float = 30.0,
    audit_report: AuditQualityReport | None = None,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    items = deduplicate_analyzed_posts(items)
    stats = compute_statistical_analysis(items, recent_days=recent_days)
    summary_rows = _build_summary_rows(items, audit_report=audit_report)
    b5_rows = _build_b5_distribution_rows(items)

    has_ai = any(i.ai is not None for i in items)
    relevant_pool = [i for i in items if _is_relevant_item(i)] if has_ai else list(items)
    if not relevant_pool:
        relevant_pool = list(items)

    shown_ids: set[str] = set()
    top_trending = _pick_diverse(
        sorted(
            [i for i in relevant_pool if i.post.age_days is None or i.post.age_days <= recent_days],
            key=lambda x: x.post.trending_score,
            reverse=True,
        ),
        10,
        exclude_ids=shown_ids,
        max_per_author=2,
    )
    shown_ids.update(ap.post.id for ap in top_trending)

    top_all_time = _pick_diverse(
        sorted(relevant_pool, key=lambda x: x.post.metrics.weighted_virality_score, reverse=True),
        10,
        exclude_ids=shown_ids,
        max_per_author=2,
    )
    shown_ids.update(ap.post.id for ap in top_all_time)

    hust_posts = _pick_diverse(
        [i for i in relevant_pool if _is_direct_hust(i)],
        15,
        exclude_ids=shown_ids,
        max_per_author=2,
    )
    shown_ids.update(ap.post.id for ap in hust_posts)

    slang_cases = _pick_diverse(
        [i for i in relevant_pool if i.ai and i.ai.double_decoding_slang],
        10,
        exclude_ids=shown_ids,
        max_per_author=2,
    )

    auditor_names = sorted({i.audited_by for i in items if i.audited_by})
    verified_cnt = sum(1 for i in items if i.audit_status in ("agent_verified", "rejected_noise"))

    lines: list[str] = [
        "# Báo cáo Thu thập & Phân tích Threads Phục vụ NCKH 2026-2027 (ĐHBK Hà Nội)",
        "",
        f"- **Tổng số bài viết đầu vào:** {len(items)}",
        f"- **Bài hợp lệ sau lọc & kiểm định (`is_relevant=True`):** {len(relevant_pool)}",
        f"- **Bài bị loại do nhiễu (`noise_unrelated`):** {len(items) - len(relevant_pool)}",
        f"- **Bài đã mã hóa chuẩn hóa:** {sum(1 for i in items if i.ai is not None)}",
        f"- **Bài kiểm định trực tiếp bởi Agent (`agent_verified` / `rejected_noise`):** {verified_cnt} ({', '.join(auditor_names) if auditor_names else 'N/A'})",
        f"- **Bài trực tiếp HUST (`direct_hust`):** {sum(1 for i in relevant_pool if _is_direct_hust(i))}",
        f"- **Bài mới trong {int(recent_days)} ngày gần nhất (Trending Now):** {sum(1 for i in relevant_pool if i.post.age_days is not None and i.post.age_days <= recent_days)}",
        "",
    ]

    if audit_report is not None:
        lines.extend(
            [
                "## 0. Nhật ký Kiểm định Chất lượng & Độ Tin Cậy (Audit QA)",
                "",
                f"- **Độ phủ lượt xem (`view_count`):** {audit_report.views_coverage_pct}%",
                f"- **Độ phủ bình luận tầng 2 (`replies_sample`):** {audit_report.replies_coverage_pct}%",
                f"- **Bài phát hiện gài link Affiliate ngoài nhóm B5.9:** {audit_report.affiliate_bait_count}",
                f"- **Số cảnh báo/lỗi nhất quán còn lại:** {sum(1 for a in audit_report.anomalies if a.severity == 'error')} error / {sum(1 for a in audit_report.anomalies if a.severity == 'warning')} warning",
                "",
            ]
        )
        overall_ir = (audit_report.inter_rater_comparison or {}).get("overall_external_vs_agent") or {}
        if overall_ir and overall_ir.get("fields"):
            lines.extend(
                [
                    f"### Đối chiếu Độ đồng thuận (Cohen's Kappa) với các model API ngoài (N = {overall_ir.get('overlap_count', 0)})",
                    "",
                    "| Trường phân loại | Tỷ lệ trùng (%) | Cohen's Kappa (κ) |",
                    "|---|---:|---:|",
                ]
            )
            for fname, fval in overall_ir["fields"].items():
                lines.append(
                    f"| `{fname}` | {fval.get('agreement_pct', 0.0)}% | {fval.get('cohens_kappa')} |"
                )
            lines.append("")

    lines.extend(
        [
            "## 1. Thống kê Tổng quan & Visual-Textual Hybridity (Mean vs Median)",
            "",
            "| Định dạng | Số bài | Tỷ lệ (%) | Mean Virality | Median Virality | IQR | Mean Views | Mean ER/View |",
            "|---|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for mh in stats["media_hybridity"]:
        er_txt = f"{mh['mean_er_per_view']:.5f}" if mh["mean_er_per_view"] is not None else "N/A"
        lines.append(
            f"| `{mh['media_type']}` | {mh['count']} | {mh['share_pct']}% | {mh['mean_virality']} | "
            f"{mh['median_virality']} | {mh['iqr_virality']} | {mh['mean_views']} | {er_txt} |"
        )

    lines.extend(
        [
            "",
            "| Nhóm chỉ số | Phân loại | Số lượng | Giá trị phụ |",
            "|---|---|---:|---:|",
        ]
    )
    for row in summary_rows:
        lines.append(
            f"| {row['metric']} | `{row['category']}` | {row['count']} | {row['avg_virality']} |"
        )

    if stats["monthly_trends"]:
        lines.extend(
            [
                "",
                "## 2. Biến thiên Dữ liệu Theo Từng Tháng (Longitudinal 6 Tháng)",
                "",
                "| Tháng | Số bài | Trực tiếp HUST | Avg Likes | Median Virality | Slang (%) | Peripheral ELM (%) | High Risk (%) | Nhóm B5 dẫn đầu |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---|",
            ]
        )
        for mr in stats["monthly_trends"]:
            lines.append(
                f"| `{mr['month']}` | {mr['post_count']} | {mr['direct_hust_count']} | {mr['avg_likes']} | "
                f"{mr['median_virality']} | {mr['slang_pct']}% | {mr['peripheral_elm_pct']}% | {mr['high_risk_pct']}% | `{mr['top_b5_code']}` |"
            )

    if any(r["post_count"] > 0 for r in b5_rows):
        lines.extend(
            [
                "",
                "## 3. Phân bố 15 Nhóm Nội Dung Xu Hướng (Khớp Bảng hỏi B5.1–B5.15)",
                "",
                "| Mã B5 | Nhóm nội dung | Số bài | Tỷ lệ (%) | HUST | Avg Likes | Median Virality | Avg Risk | Giải mã kép |",
                "|---|---|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for r in b5_rows:
            if r["post_count"] > 0:
                lines.append(
                    f"| `{r['b5_code']}` | {r['b5_label_vi']} | {r['post_count']} | {r['share_pct']}% | {r['hust_direct_count']} | "
                    f"{r['avg_likes']} | {r['median_virality']} | {r['avg_risk_level']} | {r['slang_double_decoding_count']} |"
                )

    if any(e["count"] > 0 for e in stats["elm_matrix"]):
        lines.extend(
            [
                "",
                "## 4. Ma trận ELM, Cơ chế Nhận thức & Hiện tượng Affiliate Seeding",
                "",
                "| Tuyến ELM | Số bài | Tỷ lệ (%) | Mean Virality | Median Virality | Avg Risk | Slang (%) |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for er in stats["elm_matrix"]:
            lines.append(
                f"| `{er['elm_route']}` | {er['count']} | {er['share_pct']}% | {er['mean_virality']} | "
                f"{er['median_virality']} | {er['mean_risk']} | {er['slang_pct']}% |"
            )
        aff = stats["affiliate_seeding"]
        lines.append(
            f"\n- **Tổng bài có dấu hiệu gắn link Affiliate/Seeding:** {aff['total_with_affiliate_link']} ({aff['affiliate_rate_pct']}%), "
            f"trong đó **{aff['bait_disguised_non_b59']}** bài ngụy trang dưới chủ đề ngoài `B5.9`."
        )

    lines.extend(["", f"## 5. Trending Now (<= {int(recent_days)} ngày gần nhất, xếp theo Trending Score)", ""])
    for idx, ap in enumerate(top_trending, start=1):
        p = ap.post
        m = p.metrics
        lines.append(
            f"{idx}. **@{p.author_username}** ({p.published_at or 'N/A'}, age={p.age_days}d) ([link]({p.url})) — "
            f"View `{m.view_count if m.view_count is not None else 'N/A'}`, "
            f"Like `{m.like_count}`, Reply `{m.reply_count}`, Repost `{m.repost_count}`, "
            f"Quote `{m.quote_count}`, Share `{m.share_count if m.share_count is not None else 'N/A'}`\n"
            f"   > {p.text.replace(chr(10), ' ')[:240]}"
        )

    lines.extend(["", "## 6. Top Tích Lũy Toàn Thời Gian (So sánh đối chứng 6 tháng)", ""])
    for idx, ap in enumerate(top_all_time, start=1):
        p = ap.post
        m = p.metrics
        lines.append(
            f"{idx}. **@{p.author_username}** ({p.published_at or 'N/A'}) ([link]({p.url})) — "
            f"View `{m.view_count if m.view_count is not None else 'N/A'}`, "
            f"Like `{m.like_count}`, Reply `{m.reply_count}`, Repost `{m.repost_count}`, Share `{m.share_count if m.share_count is not None else 'N/A'}`\n"
            f"   > {p.text.replace(chr(10), ' ')[:220]}"
        )

    lines.extend(["", "## 7. Bài Viết Trực Tiếp Liên Quan Sinh Viên HUST (Đã Kiểm Định)", ""])
    for idx, ap in enumerate(hust_posts, start=1):
        p = ap.post
        m = p.metrics
        lines.append(
            f"{idx}. **@{p.author_username}** ({p.published_at or 'N/A'}) ([link]({p.url})) — "
            f"View `{m.view_count if m.view_count is not None else 'N/A'}`, "
            f"Like `{m.like_count}`, Reply `{m.reply_count}`, Repost `{m.repost_count}`, Share `{m.share_count if m.share_count is not None else 'N/A'}`\n"
            f"   > {p.text.replace(chr(10), ' ')[:240]}"
        )

    if slang_cases:
        lines.extend(
            [
                "",
                "## 8. Mẫu Từ Lóng Tiêu Cực / Giải Mã Kép (Phục vụ Mục 1.4.2.2 & Câu B7)",
                "",
            ]
        )
        for idx, ap in enumerate(slang_cases, start=1):
            assert ap.ai is not None
            p = ap.post
            lines.append(
                f"{idx}. **@{p.author_username}** ([link]({p.url})) — Cụm từ: `{', '.join(ap.ai.slang_or_irony_examples)}`\n"
                f"   > {p.text.replace(chr(10), ' ')[:220]}"
            )

    if llm_synthesis:
        lines.extend(["", "## 9. Tổng hợp Học thuật Cho NCKH 2026-2027", "", llm_synthesis])

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def export_nckh_evidence_pack(
    items: list[AnalyzedPost],
    out_path: Path,
    *,
    recent_days: float = 30.0,
) -> Path:
    """Generate a strictly vetted qualitative + quantitative evidence pack for NCKH 2026-2027."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    items = deduplicate_analyzed_posts(items)
    has_ai = any(i.ai is not None for i in items)
    pool = [i for i in items if _is_relevant_item(i)] if has_ai else list(items)
    if not pool:
        pool = list(items)

    slang_candidates = sorted(
        [i for i in pool if i.ai and i.ai.double_decoding_slang and i.ai.slang_or_irony_examples],
        key=lambda x: (
            1 if (x.ai and x.ai.hust_scope == "direct_hust") else 0,
            x.post.metrics.weighted_virality_score,
        ),
        reverse=True,
    )
    if not slang_candidates:
        slang_candidates = sorted(
            pool,
            key=lambda x: x.post.metrics.controversy_ratio,
            reverse=True,
        )
    slang_items = _pick_diverse(slang_candidates, 10, max_per_author=2)
    used_ev_ids: set[str] = {ap.post.id for ap in slang_items}

    recent_cases = _pick_diverse(
        sorted(
            [i for i in pool if i.post.age_days is not None and i.post.age_days <= recent_days],
            key=lambda x: x.post.trending_score,
            reverse=True,
        ),
        8,
        exclude_ids=used_ev_ids,
        max_per_author=2,
    )
    used_ev_ids.update(ap.post.id for ap in recent_cases)

    aff_bait_cases = sorted(
        [
            i
            for i in pool
            if i.post.has_affiliate_link and i.ai and i.ai.b5_category != "B5.9_quang_cao_affiliate"
        ],
        key=lambda x: x.post.metrics.weighted_virality_score,
        reverse=True,
    )[:6]

    # Select 10 balanced in-depth interview cases spanning HUST, FOMO, academic pressure, drama/rumor, AI/deepfake.
    high_risk_pool = sorted(
        [
            i
            for i in pool
            if (i.ai and i.ai.awareness_risk_level >= 3) or i.post.metrics.controversy_ratio >= 0.12
        ],
        key=lambda x: (
            1 if (x.ai and x.ai.hust_scope == "direct_hust") else 0,
            x.ai.awareness_risk_level if x.ai else 2,
            x.post.metrics.weighted_virality_score,
        ),
        reverse=True,
    )
    interview_cases: list[AnalyzedPost] = []
    seen_case_ids: set[str] = set()
    b5_quota: Counter[str] = Counter()
    author_quota: Counter[str] = Counter()
    for pass_exclude in (True, False):
        if len(interview_cases) >= 10:
            break
        for cand in high_risk_pool:
            if cand.post.id in seen_case_ids:
                continue
            if pass_exclude and cand.post.id in used_ev_ids:
                continue
            b5_key = cand.ai.b5_category if cand.ai else "none"
            uname = (cand.post.author_username or "").strip().lower()
            if pass_exclude and b5_quota[b5_key] >= 2 and len(high_risk_pool) > 10:
                continue
            if pass_exclude and uname and uname != "unknown" and author_quota[uname] >= 2:
                continue
            seen_case_ids.add(cand.post.id)
            b5_quota[b5_key] += 1
            if uname and uname != "unknown":
                author_quota[uname] += 1
            interview_cases.append(cand)
            if len(interview_cases) >= 10:
                break

    lines = [
        "# Gói Tư Liệu Thực Chứng & Tình Huống Phỏng Vấn Sâu — NCKH 2026-2027 (ĐHBK Hà Nội)",
        "",
        "Tài liệu này được kiểm định trực tiếp từ dữ liệu thật 6 tháng trên `threads.com` (đã loại nhiễu ngoại ngữ/HCMUT/typo) để lấp trực tiếp các mục trong bản thảo `NCKH 2026-2027` (song hành cùng **511 phiếu khảo sát hợp lệ**):",
        "",
        "## 1. Tư liệu Minh họa cho Mục 1.4.2.2 (`<HÌNH ẢNH CÁC TỪ LÓNG / THÔNG ĐIỆP KÉP TRÊN THÀNH PHỐ SỢI CHỈ>`)",
        "",
    ]
    for idx, ap in enumerate(slang_items, start=1):
        p = ap.post
        m = p.metrics
        slang_note = (
            f" | Cụm giải mã kép: `{', '.join(ap.ai.slang_or_irony_examples)}`"
            if ap.ai and ap.ai.slang_or_irony_examples
            else ""
        )
        lines.append(
            f"- **Ca {idx}** — @{p.author_username} ([Mở link chụp ảnh minh họa]({p.url})) | "
            f"`views={m.view_count if m.view_count is not None else 'N/A'}, like={m.like_count}, reply={m.reply_count}, repost={m.repost_count}, controversy={m.controversy_ratio}`"
            f"{slang_note}\n"
            f"  > {p.text.replace(chr(10), ' ')[:240]}"
        )

    lines.extend(
        [
            "",
            f"## 2. Tư liệu 'Trending Now' ({int(recent_days)} ngày gần nhất) cho Mục 2.4 (Đánh giá xu hướng hiện nay)",
            "",
        ]
    )
    for idx, ap in enumerate(recent_cases, start=1):
        p = ap.post
        m = p.metrics
        b5_txt = f" | `{ap.ai.b5_category}`" if ap.ai else ""
        lines.append(
            f"- **Trend {idx}** — @{p.author_username} (`{p.published_at}`, age=`{p.age_days}d`{b5_txt}) ([link]({p.url})) — "
            f"`views={m.view_count if m.view_count is not None else 'N/A'}, like={m.like_count}, reply={m.reply_count}, repost={m.repost_count}, share={m.share_count}`\n"
            f"  > {p.text.replace(chr(10), ' ')[:240]}"
        )

    if aff_bait_cases:
        lines.extend(
            [
                "",
                "## 3. Hiện tượng 'Drama-Bait / Tâm sự Gài Link Affiliate' Trong Bình Luận Tầng 2",
                "",
            ]
        )
        for idx, ap in enumerate(aff_bait_cases, start=1):
            p = ap.post
            m = p.metrics
            lines.append(
                f"- **Affiliate-Bait {idx}** — @{p.author_username} (`{ap.ai.b5_category if ap.ai else ''}`) ([link]({p.url})) — "
                f"`like={m.like_count}, reply={m.reply_count}, author_replied_self={p.author_replied_self}`\n"
                f"  > {p.text.replace(chr(10), ' ')[:220]}"
            )

    lines.extend(
        [
            "",
            "## 4. Bộ 10 Tình Huống Phỏng Vấn Sâu Định Tính (In-depth Interview Cases sau 511 phiếu khảo sát)",
            "",
            "_Gợi ý câu hỏi dùng kèm mỗi tình huống: (1) Bạn có từng thấy bài tương tự trên bảng tin For You không? (2) Số lượt tim/bình luận có làm bạn tin hơn hoặc muốn bấm vào đọc bình luận không? (3) Bạn kiểm chứng thông tin bằng cách nào (ELM central vs peripheral)?_",
            "",
        ]
    )
    for idx, ap in enumerate(interview_cases, start=1):
        p = ap.post
        m = p.metrics
        ai_note = (
            f" | Scope=`{ap.ai.hust_scope}`, B5=`{ap.ai.b5_category}`, ELM=`{ap.ai.elm_processing_route}`, Risk=`{ap.ai.awareness_risk_level}/5`"
            if ap.ai
            else ""
        )
        lines.append(
            f"### Tình huống {idx}: @{p.author_username}{ai_note}\n"
            f"- Link gốc: {p.url}\n"
            f"- Tương tác: `views={m.view_count if m.view_count is not None else 'N/A'}`, `like={m.like_count}`, `reply={m.reply_count}`, `repost={m.repost_count}`, `quote={m.quote_count}`, `controversy={m.controversy_ratio}`\n"
            f"- Nội dung: > {p.text.replace(chr(10), ' ')[:300]}\n"
        )
        if p.replies_sample:
            top_rep = p.replies_sample[0]
            lines.append(f"- Bình luận tiêu biểu dưới bài: `@{top_rep.author_username}`: _{top_rep.text[:180]}_\n")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def export_html_dashboard(
    items: list[AnalyzedPost],
    out_path: Path,
    *,
    recent_days: float = 30.0,
    audit_report: AuditQualityReport | None = None,
    synthesis_md: str | None = None,
) -> Path:
    """Generate a zero-dependency interactive HTML5 dashboard for HUST NCKH 2026-2027."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    items = deduplicate_analyzed_posts(items)
    stats = compute_statistical_analysis(items, recent_days=recent_days)

    has_ai = any(i.ai is not None for i in items)
    relevant = [i for i in items if _is_relevant_item(i)] if has_ai else list(items)
    if not relevant:
        relevant = list(items)

    records_payload = [
        {
            "id": ap.post.id,
            "code": ap.post.code,
            "url": ap.post.url,
            "author": ap.post.author_username,
            "month": ap.post.published_month or "unknown",
            "age_days": ap.post.age_days,
            "media_type": ap.post.media_type,
            "views": ap.post.metrics.view_count,
            "likes": ap.post.metrics.like_count,
            "replies": ap.post.metrics.reply_count,
            "reposts": ap.post.metrics.repost_count,
            "virality": ap.post.metrics.weighted_virality_score,
            "controversy": ap.post.metrics.controversy_ratio,
            "has_affiliate": ap.post.has_affiliate_link,
            "scope": ap.ai.hust_scope if ap.ai else ap.post.heuristic_bucket,
            "b5": ap.ai.b5_category if ap.ai else "",
            "b5_label": B5_LABELS_VI.get(ap.ai.b5_category, "") if ap.ai else "",
            "elm": ap.ai.elm_processing_route if ap.ai else "",
            "slang": bool(ap.ai and ap.ai.double_decoding_slang),
            "slang_examples": ap.ai.slang_or_irony_examples if ap.ai else [],
            "risk": ap.ai.awareness_risk_level if ap.ai else 0,
            "sentiment": ap.ai.sentiment if ap.ai else "",
            "rationale": ap.ai.rationale if ap.ai else "",
            "audit_status": ap.audit_status,
            "audited_by": ap.audited_by or "",
            "text": (ap.post.text or "")[:400],
            "top_reply": ap.post.replies_sample[0].text[:180] if ap.post.replies_sample else "",
        }
        for ap in relevant
    ]

    payload = {
        "stats": stats,
        "audit_report": audit_report.model_dump() if audit_report else None,
        "total_input": len(items),
        "total_relevant": len(relevant),
        "direct_hust": sum(1 for i in relevant if _is_direct_hust(i)),
        "views_coverage_pct": round(
            sum(1 for i in relevant if i.post.metrics.view_count is not None) / max(len(relevant), 1) * 100.0, 1
        ),
        "slang_rate_pct": round(
            sum(1 for i in relevant if i.ai and i.ai.double_decoding_slang) / max(len(relevant), 1) * 100.0, 1
        ),
        "high_risk_count": sum(1 for i in relevant if i.ai and i.ai.awareness_risk_level >= 4),
        "posts": records_payload,
    }
    safe_json = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    synth_html = (
        f"<pre class='synth-box'>{html_lib.escape(synthesis_md)}</pre>"
        if synthesis_md
        else "<p class='muted'>Chưa đính kèm bản tổng hợp học thuật.</p>"
    )

    html_doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Threads HUST NCKH 2026-2027 — Interactive Verified Dashboard (V4.0)</title>
<style>
  :root {{
    --bg: #0b1220; --card: #121c2e; --border: #24324a;
    --text: #e6edf7; --muted: #93a4bd; --accent: #38bdf8;
    --good: #34d399; --warn: #fbbf24; --danger: #f87171;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap {{ max-width: 1280px; margin: 0 auto; padding: 24px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 20px; }}
  h1 {{ margin: 0; font-size: 1.45rem; }}
  .badge {{ background: #16324f; color: var(--accent); border: 1px solid #295682; padding: 5px 12px; border-radius: 999px; font-size: 0.85rem; font-weight: 600; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 12px; margin-bottom: 22px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .kpi .label {{ font-size: 0.8rem; color: var(--muted); }}
  .kpi .val {{ font-size: 1.55rem; font-weight: 700; margin-top: 4px; color: var(--accent); }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(380px, 1fr)); gap: 16px; margin-bottom: 22px; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }}
  .panel h2 {{ margin: 0 0 12px; font-size: 1.05rem; color: #f1f5f9; }}
  .bar-row {{ display: grid; grid-template-columns: 165px 1fr 64px; align-items: center; gap: 8px; margin-bottom: 7px; font-size: 0.84rem; }}
  .bar-track {{ background: #1b283f; border-radius: 6px; height: 14px; overflow: hidden; }}
  .bar-fill {{ background: linear-gradient(90deg, #0284c7, #38bdf8); height: 100%; }}
  .filters {{ display: flex; flex-wrap: wrap; gap: 10px; background: var(--card); border: 1px solid var(--border); padding: 14px; border-radius: 10px; margin-bottom: 16px; }}
  .filters input, .filters select {{ background: #0f172a; color: var(--text); border: 1px solid var(--border); border-radius: 6px; padding: 7px 10px; font-size: 0.88rem; }}
  .filters label {{ display: inline-flex; align-items: center; gap: 6px; font-size: 0.88rem; color: var(--muted); }}
  .posts-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 12px; }}
  .post-card {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; display: flex; flex-direction: column; gap: 8px; }}
  .post-meta {{ display: flex; justify-content: space-between; font-size: 0.82rem; color: var(--muted); }}
  .tags {{ display: flex; flex-wrap: wrap; gap: 6px; font-size: 0.75rem; }}
  .tag {{ background: #1e293b; border: 1px solid #334155; border-radius: 5px; padding: 2px 7px; }}
  .tag.hust {{ border-color: #10b981; color: var(--good); }}
  .tag.risk {{ border-color: #ef4444; color: var(--danger); }}
  .tag.aff {{ border-color: #f59e0b; color: var(--warn); }}
  .post-text {{ font-size: 0.9rem; color: #e2e8f0; white-space: pre-wrap; }}
  .post-rat {{ font-size: 0.82rem; color: var(--muted); border-left: 2px solid var(--accent); padding-left: 8px; }}
  a {{ color: var(--accent); text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .synth-box {{ white-space: pre-wrap; font-family: inherit; font-size: 0.9rem; color: #dbeafe; margin: 0; }}
  .muted {{ color: var(--muted); }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>Threads HUST NCKH 2026-2027 — Interactive Verified Dashboard</h1>
      <div class="muted">Dữ liệu 6 tháng được kiểm định trực tiếp bởi Antigravity (Zero External API Keys)</div>
    </div>
    <span class="badge">V4.0 Agent-Verified</span>
  </header>

  <section class="kpis" id="kpis"></section>

  <section class="grid-2">
    <div class="panel"><h2>Phân bố 15 Nhóm Nội Dung (B5.1–B5.15)</h2><div id="chart-b5"></div></div>
    <div class="panel"><h2>Biến thiên 6 Tháng (YYYY-MM)</h2><div id="chart-month"></div></div>
    <div class="panel"><h2>Tuyến Xử Lý ELM/HSM</h2><div id="chart-elm"></div></div>
    <div class="panel"><h2>Visual-Textual Hybridity (Median vs Mean Virality)</h2><div id="chart-media"></div></div>
  </section>

  <section class="filters">
    <input id="f-q" type="search" placeholder="Tìm nội dung, tác giả, từ lóng..." style="min-width:230px;flex:1;" />
    <select id="f-scope"><option value="">Tất cả phạm vi</option><option value="direct_hust">direct_hust</option><option value="hanoi_student_general">hanoi_student_general</option><option value="vietnam_viral_trend">vietnam_viral_trend</option></select>
    <select id="f-month"><option value="">Tất cả các tháng</option></select>
    <select id="f-b5"><option value="">Tất cả nhóm B5</option></select>
    <select id="f-elm"><option value="">Tất cả tuyến ELM</option><option value="central_analytical">central_analytical</option><option value="peripheral_emotional_cues">peripheral_emotional_cues</option><option value="mixed_processing">mixed_processing</option></select>
    <label><input id="f-slang" type="checkbox" /> Giải mã kép</label>
    <label><input id="f-risk" type="checkbox" /> Rủi ro ≥ 4</label>
    <label><input id="f-aff" type="checkbox" /> Gài Affiliate</label>
  </section>

  <div class="muted" id="match-count" style="margin-bottom:10px;"></div>
  <section class="posts-grid" id="posts-grid"></section>

  <section class="panel" style="margin-top:24px;">
    <h2>Tổng Hợp Học Thuật Chuyên Gia (NCKH 2026-2027)</h2>
    {synth_html}
  </section>
</div>

<script>
const DATA = {safe_json};
function esc(s) {{
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}}
function renderKPIs() {{
  const cards = [
    ['Bài hợp lệ (6 tháng)', DATA.total_relevant + ' / ' + DATA.total_input],
    ['Trực tiếp HUST', DATA.direct_hust],
    ['Độ phủ View Count', DATA.views_coverage_pct + '%'],
    ['Giải mã kép / Lóng', DATA.slang_rate_pct + '%'],
    ['Rủi ro nhận thức ≥ 4', DATA.high_risk_count],
    ['Bài gài Affiliate ngoài B5.9', (DATA.stats.affiliate_seeding || {{}}).bait_disguised_non_b59 || 0],
  ];
  document.getElementById('kpis').innerHTML = cards.map(([k,v]) =>
    `<div class="kpi"><div class="label">${{esc(k)}}</div><div class="val">${{esc(v)}}</div></div>`
  ).join('');
}}
function renderBars(elId, rows, labelFn, valFn, displayFn) {{
  const maxV = Math.max(1, ...rows.map(valFn));
  document.getElementById(elId).innerHTML = rows.map(r => {{
    const pct = Math.round((valFn(r) / maxV) * 100);
    return `<div class="bar-row"><div title="${{esc(labelFn(r))}}">${{esc(labelFn(r))}}</div><div class="bar-track"><div class="bar-fill" style="width:${{pct}}%"></div></div><div style="text-align:right">${{esc(displayFn(r))}}</div></div>`;
  }}).join('');
}}
function initSelects() {{
  const months = [...new Set(DATA.posts.map(p => p.month).filter(Boolean))].sort();
  const mSel = document.getElementById('f-month');
  months.forEach(m => mSel.insertAdjacentHTML('beforeend', `<option value="${{esc(m)}}">${{esc(m)}}</option>`));
  const b5s = [...new Set(DATA.posts.map(p => p.b5).filter(Boolean))].sort();
  const bSel = document.getElementById('f-b5');
  b5s.forEach(b => bSel.insertAdjacentHTML('beforeend', `<option value="${{esc(b)}}">${{esc(b)}}</option>`));
}}
function applyFilters() {{
  const q = document.getElementById('f-q').value.trim().toLowerCase();
  const scope = document.getElementById('f-scope').value;
  const month = document.getElementById('f-month').value;
  const b5 = document.getElementById('f-b5').value;
  const elm = document.getElementById('f-elm').value;
  const slangOnly = document.getElementById('f-slang').checked;
  const riskOnly = document.getElementById('f-risk').checked;
  const affOnly = document.getElementById('f-aff').checked;

  const filtered = DATA.posts.filter(p => {{
    if (scope && p.scope !== scope) return false;
    if (month && p.month !== month) return false;
    if (b5 && p.b5 !== b5) return false;
    if (elm && p.elm !== elm) return false;
    if (slangOnly && !p.slang) return false;
    if (riskOnly && p.risk < 4) return false;
    if (affOnly && !p.has_affiliate) return false;
    if (q) {{
      const hay = (p.text + ' ' + p.author + ' ' + p.rationale + ' ' + p.slang_examples.join(' ')).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  document.getElementById('match-count').textContent = `Hiển thị ${{Math.min(filtered.length, 120)}} / ${{filtered.length}} bài phù hợp`;
  document.getElementById('posts-grid').innerHTML = filtered.slice(0, 120).map(p => `
    <article class="post-card">
      <div class="post-meta">
        <span><strong>@${{esc(p.author)}}</strong> · ${{esc(p.month)}} · ${{esc(p.media_type)}}</span>
        <a href="${{esc(p.url)}}" target="_blank" rel="noopener">Mở Threads ↗</a>
      </div>
      <div class="tags">
        <span class="tag ${{p.scope==='direct_hust'?'hust':''}}">${{esc(p.scope)}}</span>
        <span class="tag">${{esc(p.b5)}}</span>
        <span class="tag">${{esc(p.elm)}}</span>
        <span class="tag ${{p.risk>=4?'risk':''}}">Risk ${{p.risk}}/5</span>
        ${{p.slang ? '<span class="tag">Giải mã kép</span>' : ''}}
        ${{p.has_affiliate ? '<span class="tag aff">Affiliate</span>' : ''}}
      </div>
      <div class="post-text">${{esc(p.text)}}</div>
      <div class="post-meta">
        <span>Views: ${{p.views ?? 'N/A'}} · Likes: ${{p.likes}} · Replies: ${{p.replies}} · Reposts: ${{p.reposts}}</span>
      </div>
      ${{p.rationale ? `<div class="post-rat">${{esc(p.rationale)}}</div>` : ''}}
    </article>
  `).join('');
}}
renderKPIs();
renderBars('chart-b5', (DATA.stats.b5_relevant_distribution || []).filter(r => r.post_count > 0), r => r.b5_code, r => r.post_count, r => `${{r.post_count}} (${{r.share_pct}}%)`);
renderBars('chart-month', DATA.stats.monthly_trends || [], r => r.month, r => r.post_count, r => `${{r.post_count}} (HUST:${{r.direct_hust_count}})`);
renderBars('chart-elm', DATA.stats.elm_matrix || [], r => r.elm_route, r => r.count, r => `${{r.count}} (${{r.share_pct}}%)`);
renderBars('chart-media', DATA.stats.media_hybridity || [], r => r.media_type, r => r.median_virality, r => `Med:${{r.median_virality}} | Avg:${{r.mean_virality}}`);
initSelects();
['f-q','f-scope','f-month','f-b5','f-elm','f-slang','f-risk','f-aff'].forEach(id => {{
  document.getElementById(id).addEventListener('input', applyFilters);
  document.getElementById(id).addEventListener('change', applyFilters);
}});
applyFilters();
</script>
</body>
</html>
"""
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path
