from __future__ import annotations

import argparse
import json
import math
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .filters import (
    _BK_AMBIGUOUS_RE,
    _HUST_POSITIVE_RE,
    _HUST_TYPO_FALSE_POSITIVE_RE,
    _OTHER_BK_OR_NOISE_RE,
    classify_heuristic_bucket,
    deduplicate_posts,
    is_vietnamese_text,
)
from .llm_analyzer import AICache
from .models import (
    AIAnalysisResult,
    AnalyzedPost,
    AuditAnomaly,
    AuditQualityReport,
    B5_LABELS_VI,
    B5Category,
    ThreadsPost,
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _iqr(values: list[float | int]) -> float:
    if len(values) < 4:
        return 0.0
    qs = statistics.quantiles(values, n=4)
    return round(float(qs[2] - qs[0]), 2)


def compute_cohens_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    """Compute exact unweighted Cohen's Kappa agreement between two raters."""
    if len(labels_a) != len(labels_b) or not labels_a:
        return None
    n = len(labels_a)
    agree = sum(1 for a, b in zip(labels_a, labels_b) if a == b)
    p_o = agree / n
    counts_a = Counter(labels_a)
    counts_b = Counter(labels_b)
    categories = set(counts_a) | set(counts_b)
    p_e = sum((counts_a[c] / n) * (counts_b[c] / n) for c in categories)
    if abs(1.0 - p_e) < 1e-12:
        return 1.0 if abs(p_o - 1.0) < 1e-12 else 0.0
    return round((p_o - p_e) / (1.0 - p_e), 4)


def stratified_select_for_audit(
    posts: list[ThreadsPost],
    *,
    target_count: int | None = None,
    hust_all: bool = True,
) -> list[ThreadsPost]:
    """Select all direct HUST candidates plus a 6-month balanced sample across buckets."""
    if target_count is None or len(posts) <= target_count:
        return list(posts)

    def _priority(p: ThreadsPost) -> tuple[float, float, float]:
        aff_bonus = 15.0 if p.has_affiliate_link else 0.0
        rep_bonus = 10.0 if p.replies_sample else 0.0
        return (
            p.trending_score + aff_bonus + rep_bonus,
            float(p.metrics.weighted_virality_score),
            p.metrics.controversy_ratio,
        )

    selected: list[ThreadsPost] = []
    seen_ids: set[str] = set()

    if hust_all:
        hust_posts = sorted(
            [p for p in posts if p.heuristic_bucket == "direct_hust_candidate"],
            key=_priority,
            reverse=True,
        )
        for p in hust_posts:
            if p.id not in seen_ids:
                seen_ids.add(p.id)
                selected.append(p)

    remaining_budget = target_count - len(selected)
    if remaining_budget <= 0:
        return selected

    pool = [p for p in posts if p.id not in seen_ids]
    by_month: dict[str, list[ThreadsPost]] = defaultdict(list)
    for p in pool:
        m = p.published_month or "unknown"
        by_month[m].append(p)

    for bucket_posts in by_month.values():
        bucket_posts.sort(
            key=lambda p: (
                1 if p.heuristic_bucket == "hanoi_student_candidate" else 0,
                *_priority(p),
            ),
            reverse=True,
        )

    # Round-robin across months so earlier months (2026-06..2026-10) stay well represented.
    month_keys = sorted(by_month.keys())
    cursors = {m: 0 for m in month_keys}
    while len(selected) < target_count:
        progressed = False
        for m in month_keys:
            idx = cursors[m]
            bucket = by_month[m]
            if idx < len(bucket):
                cand = bucket[idx]
                cursors[m] = idx + 1
                if cand.id not in seen_ids:
                    seen_ids.add(cand.id)
                    selected.append(cand)
                    progressed = True
                    if len(selected) >= target_count:
                        break
        if not progressed:
            break

    return selected


def _build_rubric_markdown() -> str:
    b5_lines = "\n".join(f"- `{k}`: {v}" for k, v in B5_LABELS_VI.items())
    return f"""# Rubric Kiểm Định Chuyên Gia NCKH 2026-2027 (Agent-Direct Coding)

Mỗi bài đăng trong `shard_XX.json` PHẢI được đọc trực tiếp cả nội dung bài (`text`), bài trích dẫn (`quoted_text`), link đính kèm (`link_preview`), và chuỗi bình luận (`replies_sample`) để gán nhãn chuẩn học thuật theo đúng schema JSONL.

## 1. Phân tầng phạm vi (`hust_scope` & `is_relevant`)
- `direct_hust` (`is_relevant=true`): Nhắc trực tiếp ĐHBK Hà Nội (HUST, SVBK Hà Nội, Tạ Quang Bửu, Cổng Parabol, SOICT, SEEE, SAMI, SBFT, KTX Bách khoa Hà Nội, giảng viên/sinh viên HUST, ĐGTD/TSA/XTTN Bách khoa Hà Nội).
  - **CẢNH BÁO NHIỄU**: Bách khoa TP.HCM (`HCMUT`, `BKU`, `VNU-HCM`, `ĐHQG TP.HCM`, `Dĩ An`, `Quận 10`, `Thủ Đức`, `Lý Thường Kiệt`), ĐHBK Đà Nẵng (`DUT`), `Bách Hóa Xanh`, hoặc lỗi chính tả `"sức hust"` (= sức hút) **PHẢI** gán `is_relevant=false`, `hust_scope="noise_unrelated"`.
  - Bài tiếng nước ngoài (Indonesia, Malaysia, tiếng Anh không liên quan Việt Nam) **PHẢI** gán `is_relevant=false`, `hust_scope="noise_unrelated"`.
- `hanoi_student_general` (`is_relevant=true`): Đời sống sinh viên, đại học, học tập, KTX, thực tập, áp lực đồng trang lứa tại Hà Nội / đại học Việt Nam nói chung.
- `vietnam_viral_trend` (`is_relevant=true`): Xu hướng viral tiếng Việt trên Threads (FOMO, flexing, drama, chữa lành, meme, affiliate, tin đồn, nội dung AI) có tác động nhận thức tới sinh viên HUST.
- `noise_unrelated` (`is_relevant=false`): Rác, tiếng nước ngoài, HCMUT/BHX, typo `"sức hust"`, hoặc quảng cáo vô nghĩa không ngữ cảnh sinh viên/VN.

## 2. 15 Nhóm Nội Dung B5 (`b5_category` + `secondary_b5_categories`)
{b5_lines}
- Nếu bài là drama/tâm sự/review nhưng cố tình gài link Shopee/Lazada/affiliate ở phần bình luận (`has_affiliate_link=true`), giữ `b5_category` theo chủ đề bề mặt và **BẮT BUỘC** thêm `"B5.9_quang_cao_affiliate"` vào `secondary_b5_categories` (hoặc đặt `B5.9` làm chính nếu bài thuần quảng cáo).

## 3. Tuyến xử lý ELM/HSM (`elm_processing_route`)
- `central_analytical`: Lập luận mạch lạc, có dẫn chứng, trải nghiệm cụ thể, thông tin kiểm chứng được.
- `peripheral_emotional_cues`: Kích thích cảm xúc mạnh, giật gân, câu view, meme ngắn, lối tắt đám đông.
- `mixed_processing`: Kết hợp cả trải nghiệm/dẫn chứng thực tế lẫn yếu tố cảm xúc/lan truyền.

## 4. Giải mã kép (`double_decoding_slang`) & Bắt buộc trích dẫn nguyên văn
- `double_decoding_slang=true` CHỈ khi bài hoặc bình luận thật sự chứa từ lóng tiêu cực, mỉa mai, giễu nhại, nói ngược, hoặc thông điệp kép nửa đùa nửa thật. KHÔNG đánh `true` cho quảng cáo thuần túy, ngày tháng hay emoji bình thường.
- Mọi cụm trong `slang_or_irony_examples` (1–3 cụm khi `true`, `[]` khi `false`) **PHẢI là trích đoạn nguyên văn có thật** trong `text`, `quoted_text`, hoặc `replies_sample`.

## 5. Định dạng mỗi dòng trong `verdict_XX.jsonl`
```json
{{
  "post_id": "...",
  "code": "...",
  "ai": {{
    "is_relevant": true,
    "hust_scope": "direct_hust",
    "b5_category": "B5.1_ap_luc_hoc_tap_doi_song",
    "sentiment": "hon_hop_tranh_cai",
    "elm_processing_route": "mixed_processing",
    "double_decoding_slang": false,
    "slang_or_irony_examples": [],
    "cognitive_mechanisms": ["social_proof_bandwagon"],
    "awareness_risk_level": 2,
    "credibility_flag": "personal_opinion",
    "key_narratives": ["..."],
    "recommended_guidance_angle": "...",
    "rationale": "..."
  }},
  "secondary_b5_categories": [],
  "audit_status": "agent_verified",
  "audit_confidence": 0.95,
  "audit_notes": ""
}}
```
"""


def prepare_audit_shards(
    posts: list[ThreadsPost],
    out_dir: Path,
    *,
    target_count: int | None = None,
    shard_size: int = 45,
) -> dict[str, Any]:
    """Export stratified shards + rubric for parallel agent-direct verification."""
    out_dir.mkdir(parents=True, exist_ok=True)
    posts = deduplicate_posts(posts, near_dedup=True)
    selected = stratified_select_for_audit(posts, target_count=target_count, hust_all=True)

    shards_meta: list[dict[str, Any]] = []
    monthly_counts: Counter[str] = Counter()
    bucket_counts: Counter[str] = Counter()

    for p in selected:
        if p.published_month:
            monthly_counts[p.published_month] += 1
        bucket_counts[p.heuristic_bucket] += 1

    total_shards = max(1, math.ceil(len(selected) / shard_size)) if selected else 0
    for idx in range(total_shards):
        chunk = selected[idx * shard_size : (idx + 1) * shard_size]
        shard_num = idx + 1
        shard_file = out_dir / f"shard_{shard_num:02d}.json"
        records = []
        for p in chunk:
            records.append(
                {
                    "post_id": p.id,
                    "code": p.code,
                    "url": p.url,
                    "author_username": p.author_username,
                    "author_name": p.author_name,
                    "author_verified": p.author_verified,
                    "published_at": p.published_at,
                    "published_month": p.published_month,
                    "age_days": p.age_days,
                    "media_type": p.media_type,
                    "carousel_count": p.carousel_count,
                    "ai_detection_method": p.ai_detection_method,
                    "source_surface": p.source_surface,
                    "source_query": p.source_query,
                    "topic_tag": p.topic_tag,
                    "heuristic_bucket": p.heuristic_bucket,
                    "has_affiliate_link": p.has_affiliate_link,
                    "author_replied_self": p.author_replied_self,
                    "link_preview": p.link_preview.model_dump() if p.link_preview else None,
                    "metrics": {
                        "view_count": p.metrics.view_count,
                        "like_count": p.metrics.like_count,
                        "reply_count": p.metrics.reply_count,
                        "repost_count": p.metrics.repost_count,
                        "quote_count": p.metrics.quote_count,
                        "share_count": p.metrics.share_count,
                        "controversy_ratio": p.metrics.controversy_ratio,
                        "velocity_per_hour": p.engagement_velocity_per_hour,
                    },
                    "text": (p.text or "")[:1800],
                    "quoted_text": (p.quoted_text or "")[:600] if p.quoted_text else None,
                    "replies_sample": [
                        {
                            "author_username": r.author_username,
                            "like_count": r.like_count,
                            "text": r.text[:240],
                        }
                        for r in p.replies_sample[:6]
                    ],
                }
            )
        shard_file.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
        shards_meta.append(
            {
                "shard": shard_num,
                "file": str(shard_file),
                "count": len(records),
                "post_ids": [r["post_id"] for r in records],
            }
        )

    rubric_path = out_dir / "RUBRIC.md"
    rubric_path.write_text(_build_rubric_markdown(), encoding="utf-8")

    manifest = {
        "created_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "total_input": len(posts),
        "selected_count": len(selected),
        "shard_size": shard_size,
        "shard_count": total_shards,
        "monthly_counts": dict(sorted(monthly_counts.items())),
        "bucket_counts": dict(bucket_counts),
        "rubric_file": str(rubric_path),
        "shards": shards_meta,
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def _slang_quote_matches_source(quote: str, haystack: str) -> bool:
    q_norm = _norm_ws(quote)
    h_norm = _norm_ws(haystack)
    if not q_norm:
        return False
    if q_norm in h_norm:
        return True
    tokens = [tok for tok in re.findall(r"\w+", q_norm) if len(tok) >= 2]
    if not tokens:
        return any(ch in h_norm for ch in q_norm if not ch.isspace())
    hits = sum(1 for tok in tokens if tok in h_norm)
    return (hits / len(tokens)) >= 0.6


def validate_verdict_consistency(
    post: ThreadsPost,
    ai: AIAnalysisResult,
    *,
    secondary_b5: list[str] | None = None,
) -> list[AuditAnomaly]:
    """Run deterministic self-consistency & grounding checks on an expert verdict."""
    anomalies: list[AuditAnomaly] = []

    if not ai.is_relevant and ai.hust_scope != "noise_unrelated":
        anomalies.append(
            AuditAnomaly(
                post_id=post.id,
                code=post.code,
                severity="error",
                rule="relevance_scope_consistency",
                detail=f"is_relevant=False requires hust_scope='noise_unrelated', got {ai.hust_scope!r}.",
            )
        )
    if ai.is_relevant and ai.hust_scope == "noise_unrelated":
        anomalies.append(
            AuditAnomaly(
                post_id=post.id,
                code=post.code,
                severity="error",
                rule="relevance_scope_consistency",
                detail="is_relevant=True cannot pair with hust_scope='noise_unrelated'.",
            )
        )

    combined = " ".join(
        p
        for p in (post.text, post.quoted_text or "", post.author_username, post.author_name or "")
        if p
    )
    cleaned = _HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", combined)
    if ai.is_relevant and ai.hust_scope == "direct_hust":
        if _OTHER_BK_OR_NOISE_RE.search(cleaned) and not _HUST_POSITIVE_RE.search(cleaned):
            anomalies.append(
                AuditAnomaly(
                    post_id=post.id,
                    code=post.code,
                    severity="error",
                    rule="hust_disambiguation_violation",
                    detail="Tagged direct_hust but matches non-HUST campus/noise pattern without HUST marker.",
                )
            )
        elif (
            _HUST_TYPO_FALSE_POSITIVE_RE.search(combined)
            and not _HUST_POSITIVE_RE.search(cleaned)
            and not _BK_AMBIGUOUS_RE.search(cleaned)
        ):
            anomalies.append(
                AuditAnomaly(
                    post_id=post.id,
                    code=post.code,
                    severity="error",
                    rule="hust_typo_false_positive",
                    detail="Tagged direct_hust solely due to 'sức hust' typo.",
                )
            )

    if ai.is_relevant and ai.hust_scope != "direct_hust":
        text_only = f"{post.text} {post.quoted_text or ''}".strip()
        if text_only and not is_vietnamese_text(text_only, language=post.language):
            anomalies.append(
                AuditAnomaly(
                    post_id=post.id,
                    code=post.code,
                    severity="warning",
                    rule="non_vietnamese_marked_relevant",
                    detail="Post text is not detected as Vietnamese yet is_relevant=True.",
                )
            )

    haystack = " ".join(
        [
            post.text or "",
            post.quoted_text or "",
            post.reposted_text or "",
            *(r.text for r in post.replies_sample),
        ]
    )
    if ai.double_decoding_slang:
        if not ai.slang_or_irony_examples:
            anomalies.append(
                AuditAnomaly(
                    post_id=post.id,
                    code=post.code,
                    severity="error",
                    rule="missing_slang_examples",
                    detail="double_decoding_slang=True requires 1-3 verbatim examples.",
                )
            )
        elif not any(_slang_quote_matches_source(ex, haystack) for ex in ai.slang_or_irony_examples):
            anomalies.append(
                AuditAnomaly(
                    post_id=post.id,
                    code=post.code,
                    severity="error",
                    rule="ungrounded_slang_quote",
                    detail=f"None of {ai.slang_or_irony_examples!r} matched verbatim source text/replies.",
                )
            )
    elif ai.slang_or_irony_examples:
        anomalies.append(
            AuditAnomaly(
                post_id=post.id,
                code=post.code,
                severity="error",
                rule="non_slang_examples_present",
                detail="double_decoding_slang=False must have empty slang_or_irony_examples.",
            )
        )

    sec_list = list(secondary_b5 or [])
    if (
        post.has_affiliate_link
        and ai.is_relevant
        and ai.b5_category != "B5.9_quang_cao_affiliate"
        and "B5.9_quang_cao_affiliate" not in sec_list
    ):
        anomalies.append(
            AuditAnomaly(
                post_id=post.id,
                code=post.code,
                severity="warning",
                rule="affiliate_link_untagged",
                detail="Post/reply contains affiliate link without B5.9 primary or secondary tag.",
            )
        )

    if ai.awareness_risk_level >= 4 and ai.sentiment == "tich_cuc":
        anomalies.append(
            AuditAnomaly(
                post_id=post.id,
                code=post.code,
                severity="warning",
                rule="risk_sentiment_mismatch",
                detail=f"High awareness_risk_level={ai.awareness_risk_level} paired with positive sentiment.",
            )
        )

    return anomalies


def _collect_verdict_files(paths: list[Path]) -> list[Path]:
    files: list[Path] = []
    for p in paths:
        if p.is_dir():
            files.extend(sorted(p.glob("*.jsonl")))
            files.extend(f for f in sorted(p.glob("*.json")) if f.name != "manifest.json")
        elif p.exists():
            files.append(p)
    return list(dict.fromkeys(files))


def _read_verdict_records(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for fpath in _collect_verdict_files(paths):
        if fpath.suffix.lower() == ".json":
            loaded = json.loads(fpath.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                records.extend(x for x in loaded if isinstance(x, dict))
            elif isinstance(loaded, dict):
                records.append(loaded)
        else:
            with fpath.open("r", encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if not line:
                        continue
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        records.append(obj)
    return records


def _compare_with_legacy_cache(
    audited: list[AnalyzedPost],
    compare_cache_path: Path,
) -> dict[str, Any]:
    if not compare_cache_path.exists():
        return {}
    conn = sqlite3.connect(str(compare_cache_path))
    try:
        rows = conn.execute(
            "SELECT post_id, provider, model, result_json, analyzed_at FROM ai_results_v2 WHERE provider != 'agent_verified'"
        ).fetchall()
    except sqlite3.Error:
        conn.close()
        return {}
    conn.close()

    by_provider_model: dict[str, dict[str, AIAnalysisResult]] = defaultdict(dict)
    any_external: dict[str, tuple[str, AIAnalysisResult]] = {}
    for post_id, prov, model, res_json, _ in rows:
        try:
            parsed = AIAnalysisResult.model_validate_json(res_json)
        except Exception:
            continue
        label = f"{prov}/{model}"
        by_provider_model[label][str(post_id)] = parsed
        any_external.setdefault(str(post_id), (label, parsed))

    def _pairwise(label: str, ext_map: dict[str, AIAnalysisResult]) -> dict[str, Any] | None:
        matched: list[tuple[AnalyzedPost, AIAnalysisResult]] = []
        for ap in audited:
            if ap.ai is not None and ap.post.id in ext_map:
                matched.append((ap, ext_map[ap.post.id]))
        if not matched:
            return None
        fields = {
            "is_relevant": (
                [str(ap.ai.is_relevant) for ap, _ in matched if ap.ai],
                [str(ext.is_relevant) for _, ext in matched],
            ),
            "hust_scope": (
                [ap.ai.hust_scope for ap, _ in matched if ap.ai],
                [ext.hust_scope for _, ext in matched],
            ),
            "b5_category": (
                [ap.ai.b5_category for ap, _ in matched if ap.ai],
                [ext.b5_category for _, ext in matched],
            ),
            "elm_processing_route": (
                [ap.ai.elm_processing_route for ap, _ in matched if ap.ai],
                [ext.elm_processing_route for _, ext in matched],
            ),
            "double_decoding_slang": (
                [str(ap.ai.double_decoding_slang) for ap, _ in matched if ap.ai],
                [str(ext.double_decoding_slang) for _, ext in matched],
            ),
        }
        metrics: dict[str, Any] = {"overlap_count": len(matched), "fields": {}}
        for fname, (a_vals, b_vals) in fields.items():
            agree_pct = round(
                sum(1 for x, y in zip(a_vals, b_vals) if x == y) / len(a_vals) * 100.0, 2
            )
            metrics["fields"][fname] = {
                "agreement_pct": agree_pct,
                "cohens_kappa": compute_cohens_kappa(a_vals, b_vals),
            }
        return metrics

    per_model: dict[str, Any] = {}
    for label, ext_map in sorted(by_provider_model.items()):
        res = _pairwise(label, ext_map)
        if res:
            per_model[label] = res

    overall = _pairwise("all_external_models", {pid: val[1] for pid, val in any_external.items()})
    disagreements: list[dict[str, Any]] = []
    for ap in audited:
        if ap.ai is None or ap.post.id not in any_external:
            continue
        ext_label, ext_ai = any_external[ap.post.id]
        diffs: list[str] = []
        if ext_ai.is_relevant != ap.ai.is_relevant:
            diffs.append(f"is_relevant: {ext_ai.is_relevant} -> {ap.ai.is_relevant}")
        if ext_ai.hust_scope != ap.ai.hust_scope:
            diffs.append(f"hust_scope: {ext_ai.hust_scope} -> {ap.ai.hust_scope}")
        if ext_ai.b5_category != ap.ai.b5_category:
            diffs.append(f"b5: {ext_ai.b5_category} -> {ap.ai.b5_category}")
        if ext_ai.double_decoding_slang != ap.ai.double_decoding_slang:
            diffs.append(f"slang: {ext_ai.double_decoding_slang} -> {ap.ai.double_decoding_slang}")
        if diffs:
            disagreements.append(
                {
                    "post_id": ap.post.id,
                    "code": ap.post.code,
                    "author": ap.post.author_username,
                    "url": ap.post.url,
                    "text_snippet": (ap.post.text or "").replace("\n", " ")[:180],
                    "external_model": ext_label,
                    "differences": diffs,
                    "agent_rationale": ap.ai.rationale,
                }
            )

    return {
        "overall_external_vs_agent": overall or {},
        "per_external_model": per_model,
        "disagreement_examples": disagreements[:15],
        "total_disagreements": len(disagreements),
    }


def load_and_apply_verdicts(
    posts: list[ThreadsPost],
    verdict_paths: list[Path],
    *,
    auditor_id: str = "antigravity-expert-auditor",
    cache_path: Path | None = None,
    compare_cache_path: Path | None = None,
) -> tuple[list[AnalyzedPost], AuditQualityReport]:
    """Merge verified agent verdicts onto crawled posts and compute QA + Kappa report."""
    posts = deduplicate_posts(posts, near_dedup=True)
    records = _read_verdict_records(verdict_paths)
    by_id: dict[str, dict[str, Any]] = {}
    by_code: dict[str, dict[str, Any]] = {}
    for rec in records:
        pid = str(rec.get("post_id") or "").strip()
        code = str(rec.get("code") or "").strip()
        if pid:
            by_id[pid] = rec
        if code:
            by_code[code] = rec

    now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    cache = AICache(cache_path) if cache_path else None
    analyzed: list[AnalyzedPost] = []
    anomalies: list[AuditAnomaly] = []

    try:
        for post in posts:
            bucket, score = classify_heuristic_bucket(post)
            post.heuristic_bucket = bucket
            post.heuristic_score = score

            rec = by_id.get(post.id) or by_code.get(post.code)
            if rec is None:
                continue

            ai_obj = AIAnalysisResult.model_validate(rec["ai"])
            raw_secondary = rec.get("secondary_b5_categories") or []
            secondary: list[B5Category] = list(dict.fromkeys(raw_secondary))
            post_anoms = validate_verdict_consistency(post, ai_obj, secondary_b5=secondary)
            anomalies.extend(post_anoms)

            raw_status = rec.get("audit_status")
            if raw_status in ("agent_verified", "flagged_revision", "rejected_noise", "unverified"):
                status = raw_status
            else:
                status = "rejected_noise" if not ai_obj.is_relevant else "agent_verified"
            if any(a.severity == "error" for a in post_anoms):
                status = "flagged_revision"

            conf = rec.get("audit_confidence")
            conf_val = float(conf) if conf is not None else 0.95
            notes = str(rec.get("audit_notes") or "").strip() or None

            if cache is not None:
                cache.put(post.id, "agent_verified", auditor_id, ai_obj, now_iso)

            analyzed.append(
                AnalyzedPost(
                    post=post,
                    ai=ai_obj,
                    ai_provider="agent_verified",
                    ai_model=auditor_id,
                    analyzed_at=now_iso,
                    audit_status=status,
                    audited_by=auditor_id,
                    audit_confidence=conf_val,
                    audit_notes=notes,
                    secondary_b5_categories=secondary,
                )
            )
    finally:
        if cache is not None:
            cache.close()

    total_audited = len(analyzed)
    relevant = [a for a in analyzed if a.ai and a.ai.is_relevant]
    noise_rejected = [a for a in analyzed if a.ai and not a.ai.is_relevant]
    direct_hust = [a for a in relevant if a.ai and a.ai.hust_scope == "direct_hust"]
    hanoi_stu = [a for a in relevant if a.ai and a.ai.hust_scope == "hanoi_student_general"]
    vn_viral = [a for a in relevant if a.ai and a.ai.hust_scope == "vietnam_viral_trend"]

    with_views = sum(1 for a in analyzed if a.post.metrics.view_count is not None)
    with_replies = sum(1 for a in analyzed if a.post.replies_sample)
    monthly: Counter[str] = Counter(
        a.post.published_month for a in relevant if a.post.published_month
    )

    inter_rater: dict[str, Any] = {}
    if compare_cache_path is not None and compare_cache_path.exists():
        inter_rater = _compare_with_legacy_cache(analyzed, compare_cache_path)

    report = AuditQualityReport(
        total_input=len(posts),
        total_audited=total_audited,
        relevant_count=len(relevant),
        noise_rejected_count=len(noise_rejected),
        direct_hust_count=len(direct_hust),
        hanoi_student_count=len(hanoi_stu),
        vn_viral_count=len(vn_viral),
        views_coverage_pct=round((with_views / total_audited * 100.0), 2) if total_audited else 0.0,
        replies_coverage_pct=round((with_replies / total_audited * 100.0), 2) if total_audited else 0.0,
        double_decoding_count=sum(1 for a in relevant if a.ai and a.ai.double_decoding_slang),
        high_risk_count=sum(1 for a in relevant if a.ai and a.ai.awareness_risk_level >= 4),
        affiliate_bait_count=sum(
            1
            for a in relevant
            if a.post.has_affiliate_link and a.ai and a.ai.b5_category != "B5.9_quang_cao_affiliate"
        ),
        monthly_counts=dict(sorted(monthly.items())),
        anomalies=anomalies,
        inter_rater_comparison=inter_rater,
    )
    return analyzed, report


def compute_statistical_analysis(
    items: list[AnalyzedPost],
    *,
    recent_days: float = 30.0,
) -> dict[str, Any]:
    """Compute academic descriptive & non-parametric statistics (mean, median, IQR) for NCKH."""
    has_ai = any(i.ai is not None for i in items)
    relevant = [i for i in items if (i.ai.is_relevant if i.ai is not None else True)] if has_ai else list(items)
    if not relevant and items:
        relevant = list(items)

    # 1. Monthly longitudinal trends (6-month arc)
    by_month: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        m = item.post.published_month or "unknown"
        by_month[m].append(item)

    monthly_trends: list[dict[str, Any]] = []
    for month_key in sorted(by_month.keys()):
        bucket = by_month[month_key]
        n = len(bucket)
        likes = [x.post.metrics.like_count for x in bucket]
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        views = [x.post.metrics.view_count for x in bucket if x.post.metrics.view_count is not None]
        b5_counts = Counter(x.ai.b5_category for x in bucket if x.ai)
        top_b5 = b5_counts.most_common(1)[0][0] if b5_counts else ""
        ai_n = sum(1 for x in bucket if x.ai is not None)
        monthly_trends.append(
            {
                "month": month_key,
                "post_count": n,
                "direct_hust_count": sum(
                    1
                    for x in bucket
                    if (x.ai and x.ai.hust_scope == "direct_hust")
                    or (x.ai is None and x.post.heuristic_bucket == "direct_hust_candidate")
                ),
                "avg_likes": round(sum(likes) / n, 1) if n else 0.0,
                "median_likes": round(float(statistics.median(likes)), 1) if likes else 0.0,
                "avg_views": round(sum(views) / len(views), 1) if views else 0.0,
                "avg_virality": round(sum(virals) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "slang_pct": round(
                    sum(1 for x in bucket if x.ai and x.ai.double_decoding_slang) / ai_n * 100.0, 2
                )
                if ai_n
                else 0.0,
                "peripheral_elm_pct": round(
                    sum(1 for x in bucket if x.ai and x.ai.elm_processing_route == "peripheral_emotional_cues")
                    / ai_n
                    * 100.0,
                    2,
                )
                if ai_n
                else 0.0,
                "high_risk_pct": round(
                    sum(1 for x in bucket if x.ai and x.ai.awareness_risk_level >= 4) / ai_n * 100.0,
                    2,
                )
                if ai_n
                else 0.0,
                "top_b5_code": top_b5,
            }
        )

    # 2. Visual-Textual Hybridity across media formats
    by_media: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        by_media[item.post.media_type].append(item)

    media_hybridity: list[dict[str, Any]] = []
    for m_type in sorted(by_media.keys()):
        bucket = by_media[m_type]
        n = len(bucket)
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        likes = [x.post.metrics.like_count for x in bucket]
        views = [x.post.metrics.view_count for x in bucket if x.post.metrics.view_count is not None]
        ers = [
            x.post.metrics.engagement_rate_per_view
            for x in bucket
            if x.post.metrics.engagement_rate_per_view is not None
        ]
        conts = [x.post.metrics.controversy_ratio for x in bucket]
        media_hybridity.append(
            {
                "media_type": m_type,
                "count": n,
                "share_pct": round(n / len(relevant) * 100.0, 2) if relevant else 0.0,
                "mean_virality": round(sum(virals) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "iqr_virality": _iqr(virals),
                "mean_likes": round(sum(likes) / n, 1) if n else 0.0,
                "median_likes": round(float(statistics.median(likes)), 1) if likes else 0.0,
                "mean_views": round(sum(views) / len(views), 1) if views else 0.0,
                "median_views": round(float(statistics.median(views)), 1) if views else 0.0,
                "mean_er_per_view": round(sum(ers) / len(ers), 5) if ers else None,
                "mean_controversy": round(sum(conts) / n, 4) if n else 0.0,
            }
        )

    # 3. ELM Route Matrix
    by_elm: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        if item.ai:
            by_elm[item.ai.elm_processing_route].append(item)
    ai_total = sum(len(v) for v in by_elm.values())
    elm_matrix: list[dict[str, Any]] = []
    for route in ("central_analytical", "peripheral_emotional_cues", "mixed_processing"):
        bucket = by_elm.get(route, [])
        n = len(bucket)
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        risks = [x.ai.awareness_risk_level for x in bucket if x.ai]
        conts = [x.post.metrics.controversy_ratio for x in bucket]
        elm_matrix.append(
            {
                "elm_route": route,
                "count": n,
                "share_pct": round(n / ai_total * 100.0, 2) if ai_total else 0.0,
                "mean_virality": round(sum(virals) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "mean_risk": round(sum(risks) / len(risks), 2) if risks else 0.0,
                "slang_pct": round(
                    sum(1 for x in bucket if x.ai and x.ai.double_decoding_slang) / n * 100.0, 2
                )
                if n
                else 0.0,
                "mean_controversy": round(sum(conts) / n, 4) if n else 0.0,
            }
        )

    # 4. Cognitive Mechanisms
    by_mech: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        if item.ai:
            for mech in item.ai.cognitive_mechanisms:
                by_mech[mech].append(item)
    cognitive_mechanisms: list[dict[str, Any]] = []
    for mech, bucket in sorted(by_mech.items(), key=lambda kv: len(kv[1]), reverse=True):
        n = len(bucket)
        risks = [x.ai.awareness_risk_level for x in bucket if x.ai]
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        cognitive_mechanisms.append(
            {
                "mechanism": mech,
                "count": n,
                "share_pct": round(n / ai_total * 100.0, 2) if ai_total else 0.0,
                "mean_risk": round(sum(risks) / len(risks), 2) if risks else 0.0,
                "mean_virality": round(sum(virals) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
            }
        )

    # 5. B5 Distribution over relevant posts
    by_b5: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        if item.ai:
            by_b5[item.ai.b5_category].append(item)
    b5_relevant_distribution: list[dict[str, Any]] = []
    for code, label in B5_LABELS_VI.items():
        bucket = by_b5.get(code, [])
        n = len(bucket)
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        views = [x.post.metrics.view_count for x in bucket if x.post.metrics.view_count is not None]
        slang_n = sum(1 for x in bucket if x.ai and x.ai.double_decoding_slang)
        b5_relevant_distribution.append(
            {
                "b5_code": code,
                "b5_label_vi": label,
                "post_count": n,
                "share_pct": round(n / ai_total * 100.0, 2) if ai_total else 0.0,
                "hust_direct_count": sum(1 for x in bucket if x.ai and x.ai.hust_scope == "direct_hust"),
                "avg_views": round(sum(views) / len(views), 1) if views else 0.0,
                "avg_likes": round(sum(x.post.metrics.like_count for x in bucket) / n, 1) if n else 0.0,
                "avg_replies": round(sum(x.post.metrics.reply_count for x in bucket) / n, 1) if n else 0.0,
                "avg_reposts": round(sum(x.post.metrics.repost_count for x in bucket) / n, 1) if n else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "avg_risk_level": round(sum(x.ai.awareness_risk_level for x in bucket if x.ai) / n, 2)
                if n
                else 0.0,
                "slang_double_decoding_count": slang_n,
                "slang_pct": round(slang_n / n * 100.0, 2) if n else 0.0,
            }
        )

    # 6. Affiliate Seeding & Drama-Bait Telemetry
    aff_posts = [x for x in relevant if x.post.has_affiliate_link]
    aff_bait = [
        x for x in aff_posts if x.ai is not None and x.ai.b5_category != "B5.9_quang_cao_affiliate"
    ]
    recent_relevant = [
        x for x in relevant if x.post.age_days is not None and x.post.age_days <= recent_days
    ]

    return {
        "total_relevant": len(relevant),
        "total_ai_relevant": ai_total,
        "recent_relevant_count": len(recent_relevant),
        "monthly_trends": monthly_trends,
        "media_hybridity": media_hybridity,
        "elm_matrix": elm_matrix,
        "cognitive_mechanisms": cognitive_mechanisms,
        "b5_relevant_distribution": b5_relevant_distribution,
        "affiliate_seeding": {
            "total_with_affiliate_link": len(aff_posts),
            "affiliate_rate_pct": round(len(aff_posts) / len(relevant) * 100.0, 2) if relevant else 0.0,
            "bait_disguised_non_b59": len(aff_bait),
            "bait_b5_breakdown": dict(
                Counter(x.ai.b5_category for x in aff_bait if x.ai).most_common()
            ),
        },
    }


def validate_shard_verdict_file(shard_path: Path, verdict_path: Path) -> dict[str, Any]:
    """Validate a subagent's verdict JSONL against its input shard JSON."""
    shard_items = json.loads(shard_path.read_text(encoding="utf-8"))
    verdicts = _read_verdict_records([verdict_path])

    by_id: dict[str, dict[str, Any]] = {}
    for v in verdicts:
        pid = str(v.get("post_id") or "").strip()
        if pid:
            by_id[pid] = v

    missing_ids = [str(item["post_id"]) for item in shard_items if str(item["post_id"]) not in by_id]
    schema_errors: list[str] = []
    anomalies: list[AuditAnomaly] = []

    for item in shard_items:
        pid = str(item["post_id"])
        rec = by_id.get(pid)
        if rec is None:
            continue
        try:
            ai_obj = AIAnalysisResult.model_validate(rec.get("ai"))
        except Exception as exc:
            schema_errors.append(f"{pid}: {exc}")
            continue
        post_stub = ThreadsPost.model_validate(
            {
                "id": pid,
                "code": item.get("code") or pid,
                "url": item.get("url") or f"https://www.threads.com/@u/post/{item.get('code') or pid}",
                "author_username": item.get("author_username") or "unknown",
                "author_name": item.get("author_name"),
                "text": item.get("text") or "",
                "quoted_text": item.get("quoted_text"),
                "has_affiliate_link": bool(item.get("has_affiliate_link")),
                "replies_sample": [
                    {
                        "id": f"r_{idx}",
                        "author_username": r.get("author_username") or "",
                        "text": r.get("text") or "",
                        "like_count": r.get("like_count") or 0,
                    }
                    for idx, r in enumerate(item.get("replies_sample") or [])
                ],
            }
        )
        anomalies.extend(
            validate_verdict_consistency(
                post_stub,
                ai_obj,
                secondary_b5=rec.get("secondary_b5_categories") or [],
            )
        )

    errors = [a for a in anomalies if a.severity == "error"]
    warnings = [a for a in anomalies if a.severity == "warning"]
    return {
        "shard_count": len(shard_items),
        "verdict_count": len(verdicts),
        "missing_ids": missing_ids,
        "schema_errors": schema_errors,
        "error_anomalies": [a.model_dump() for a in errors],
        "warning_anomalies": [a.model_dump() for a in warnings],
        "ok": not missing_ids and not schema_errors and not errors,
    }


def _main() -> int:
    parser = argparse.ArgumentParser(description="Validate shard verdict JSONL consistency.")
    parser.add_argument("--validate-shard", required=True, help="Path to shard_XX.json")
    parser.add_argument("--verdict", required=True, help="Path to verdict_XX.jsonl")
    args = parser.parse_args()
    summary = validate_shard_verdict_file(Path(args.validate_shard), Path(args.verdict))
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    sys.exit(_main())
