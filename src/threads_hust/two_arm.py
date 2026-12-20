from __future__ import annotations

import html as html_lib
import json
import math
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import openpyxl
import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .audit import compute_statistical_analysis
from .models import (
    AnalyzedComment,
    AnalyzedPost,
    B5_LABELS_VI,
    ExtractedComment,
    StudyArm,
)
from .storage import _clean_xl_str, _style_workbook

try:
    from scipy import stats as scipy_stats  # type: ignore

    HAS_SCIPY = True
except ImportError:
    scipy_stats = None
    HAS_SCIPY = False


def wilson_ci(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Exact 95% Wilson score confidence interval (returned in percentage 0..100)."""
    if n <= 0:
        return 0.0, 0.0
    p = k / n
    denom = 1.0 + (z * z) / n
    center = (p + (z * z) / (2.0 * n)) / denom
    half = (z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * n)) / n)) / denom
    lo = max(0.0, center - half) * 100.0
    hi = min(1.0, center + half) * 100.0
    return round(lo, 2), round(hi, 2)


def _normal_two_sided_p(z: float) -> float:
    return round(float(math.erfc(abs(z) / math.sqrt(2.0))), 6)


def two_proportion_z_test(k1: int, n1: int, k2: int, n2: int) -> dict[str, Any]:
    """Two-sided Z-test comparing two independent proportions (e.g. Arm 1 vs Arm 2 or vs Survey N=511)."""
    if n1 <= 0 or n2 <= 0:
        return {"p1_pct": 0.0, "p2_pct": 0.0, "diff_pp": 0.0, "z": 0.0, "p_value": 1.0, "significant_05": False}
    p1 = k1 / n1
    p2 = k2 / n2
    pooled = (k1 + k2) / (n1 + n2)
    se = math.sqrt(max(pooled * (1.0 - pooled) * (1.0 / n1 + 1.0 / n2), 0.0))
    z_val = (p1 - p2) / se if se > 1e-12 else 0.0
    p_val = _normal_two_sided_p(z_val)
    return {
        "p1_pct": round(p1 * 100.0, 2),
        "p2_pct": round(p2 * 100.0, 2),
        "diff_pp": round((p1 - p2) * 100.0, 2),
        "z": round(z_val, 4),
        "p_value": p_val,
        "significant_05": p_val < 0.05,
    }


def _chi2_survival_approx(chi2: float, df: int) -> float:
    """Compute P(Chi2_df >= chi2) using scipy if installed or Wilson-Hilferty cube-root approximation."""
    if chi2 <= 0.0 or df <= 0:
        return 1.0
    if HAS_SCIPY and scipy_stats is not None:
        return round(float(scipy_stats.chi2.sf(chi2, df)), 6)
    if df == 1:
        return _normal_two_sided_p(math.sqrt(chi2))
    # Wilson-Hilferty transformation: ((chi2/df)^(1/3) - (1 - 2/(9*df))) / sqrt(2/(9*df)) ~ N(0,1)
    k = float(df)
    z = ((chi2 / k) ** (1.0 / 3.0) - (1.0 - 2.0 / (9.0 * k))) / math.sqrt(2.0 / (9.0 * k))
    p = 0.5 * math.erfc(z / math.sqrt(2.0))
    return round(max(0.0, min(1.0, float(p))), 6)


def chi_square_2xk(counts_a: list[int], counts_b: list[int]) -> dict[str, Any]:
    """Pearson Chi-square test of homogeneity across 2 arms x K categories (+ Cramér's V)."""
    if len(counts_a) != len(counts_b) or not counts_a:
        return {"chi2": 0.0, "df": 0, "p_value": 1.0, "cramers_v": 0.0, "significant_05": False}
    # Drop categories with zero sum across both arms
    paired = [(a, b) for a, b in zip(counts_a, counts_b) if (a + b) > 0]
    if len(paired) < 2:
        return {"chi2": 0.0, "df": 0, "p_value": 1.0, "cramers_v": 0.0, "significant_05": False}
    n_a = sum(a for a, _ in paired)
    n_b = sum(b for _, b in paired)
    total = n_a + n_b
    if n_a == 0 or n_b == 0 or total == 0:
        return {"chi2": 0.0, "df": 0, "p_value": 1.0, "cramers_v": 0.0, "significant_05": False}

    chi2 = 0.0
    low_expected = 0
    for a, b in paired:
        col_sum = a + b
        exp_a = n_a * col_sum / total
        exp_b = n_b * col_sum / total
        if exp_a < 5.0 or exp_b < 5.0:
            low_expected += 1
        chi2 += ((a - exp_a) ** 2) / exp_a + ((b - exp_b) ** 2) / exp_b

    df = len(paired) - 1
    p_val = _chi2_survival_approx(chi2, df)
    cramers_v = math.sqrt(chi2 / total) if total > 0 else 0.0
    return {
        "chi2": round(chi2, 4),
        "df": df,
        "p_value": p_val,
        "cramers_v": round(cramers_v, 4),
        "low_expected_cells": low_expected,
        "significant_05": p_val < 0.05,
    }


def _average_ranks(values: list[float]) -> list[float]:
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(indexed):
        j = i
        while j + 1 < len(indexed) and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_r = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_r
        i = j + 1
    return ranks


def mann_whitney_u_test(xs: list[float | int], ys: list[float | int]) -> dict[str, Any]:
    """Two-sided Mann-Whitney U test + rank-biserial effect size r for skewed social metrics."""
    x_clean = [float(v) for v in xs if v is not None]
    y_clean = [float(v) for v in ys if v is not None]
    n1, n2 = len(x_clean), len(y_clean)
    if n1 < 2 or n2 < 2:
        return {"u": 0.0, "z": 0.0, "p_value": 1.0, "rank_biserial_r": 0.0, "median_1": 0.0, "median_2": 0.0}

    combined = x_clean + y_clean
    ranks = _average_ranks(combined)
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    mean_u = n1 * n2 / 2.0
    # Tie correction
    tie_counts = Counter(combined)
    n_tot = n1 + n2
    tie_term = sum(t * (t * t - 1) for t in tie_counts.values() if t > 1)
    var_u = (n1 * n2 / 12.0) * ((n_tot + 1.0) - tie_term / max(n_tot * (n_tot - 1.0), 1.0))
    z_val = (u1 - mean_u) / math.sqrt(var_u) if var_u > 1e-12 else 0.0
    p_val = _normal_two_sided_p(z_val)
    # Positive r means group 1 tends to be larger than group 2
    r_rb = (2.0 * u1) / (n1 * n2) - 1.0
    return {
        "u": round(min(u1, u2), 1),
        "z": round(z_val, 4),
        "p_value": p_val,
        "rank_biserial_r": round(r_rb, 4),
        "median_1": round(float(statistics.median(x_clean)), 2),
        "median_2": round(float(statistics.median(y_clean)), 2),
        "mean_1": round(sum(x_clean) / n1, 2),
        "mean_2": round(sum(y_clean) / n2, 2),
        "significant_05": p_val < 0.05,
    }


def spearman_rank_corr(xs: list[float], ys: list[float]) -> float:
    """Compute Spearman's rho rank correlation between two equal-length vectors."""
    if len(xs) != len(ys) or len(xs) < 3:
        return 0.0
    rx = _average_ranks([float(v) for v in xs])
    ry = _average_ranks([float(v) for v in ys])
    mx = sum(rx) / len(rx)
    my = sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return round(num / den, 4) if den > 1e-12 else 0.0


def compute_dual_weighted_b5(items: list[AnalyzedPost]) -> list[dict[str, Any]]:
    """Compute BOTH Unweighted Post Share (%) and Attention/View/Virality-Weighted Share (%) per B5 category."""
    relevant = [x for x in items if x.ai is not None and x.ai.is_relevant]
    if not relevant:
        relevant = [x for x in items if x.ai is not None]
    total_n = len(relevant)
    total_views = sum(max(x.post.metrics.view_count or 0, 0) for x in relevant)
    total_virality = sum(max(x.post.metrics.weighted_virality_score, 0) for x in relevant)
    total_likes = sum(max(x.post.metrics.like_count, 0) for x in relevant)

    grouped: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for item in relevant:
        if item.ai:
            grouped[item.ai.b5_category].append(item)

    rows: list[dict[str, Any]] = []
    for code, label in B5_LABELS_VI.items():
        bucket = grouped.get(code, [])
        n = len(bucket)
        ci_lo, ci_hi = wilson_ci(n, total_n)
        sum_v = sum(max(x.post.metrics.view_count or 0, 0) for x in bucket)
        sum_vir = sum(max(x.post.metrics.weighted_virality_score, 0) for x in bucket)
        sum_lk = sum(max(x.post.metrics.like_count, 0) for x in bucket)
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        risks = [x.ai.awareness_risk_level for x in bucket if x.ai]
        slang_n = sum(1 for x in bucket if x.ai and x.ai.double_decoding_slang)
        rows.append(
            {
                "b5_code": code,
                "b5_label_vi": label,
                "post_count": n,
                "unweighted_share_pct": round(n / total_n * 100.0, 2) if total_n else 0.0,
                "ci95_lo_pct": ci_lo,
                "ci95_hi_pct": ci_hi,
                "view_weighted_share_pct": round(sum_v / total_views * 100.0, 2) if total_views else 0.0,
                "virality_weighted_share_pct": round(sum_vir / total_virality * 100.0, 2) if total_virality else 0.0,
                "like_weighted_share_pct": round(sum_lk / total_likes * 100.0, 2) if total_likes else 0.0,
                "sum_views": sum_v,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "avg_risk": round(sum(risks) / len(risks), 2) if risks else 0.0,
                "slang_count": slang_n,
                "slang_pct": round(slang_n / n * 100.0, 2) if n else 0.0,
            }
        )
    return rows


def compute_dual_weighted_elm(items: list[AnalyzedPost]) -> list[dict[str, Any]]:
    """Compute Unweighted & View/Virality-Weighted shares across ELM processing routes."""
    relevant = [x for x in items if x.ai is not None and x.ai.is_relevant]
    total_n = len(relevant)
    total_views = sum(max(x.post.metrics.view_count or 0, 0) for x in relevant)
    total_virality = sum(max(x.post.metrics.weighted_virality_score, 0) for x in relevant)

    grouped: dict[str, list[AnalyzedPost]] = defaultdict(list)
    for x in relevant:
        if x.ai:
            grouped[x.ai.elm_processing_route].append(x)

    rows: list[dict[str, Any]] = []
    for route in ("central_analytical", "peripheral_emotional_cues", "mixed_processing"):
        bucket = grouped.get(route, [])
        n = len(bucket)
        ci_lo, ci_hi = wilson_ci(n, total_n)
        sum_v = sum(max(x.post.metrics.view_count or 0, 0) for x in bucket)
        sum_vir = sum(max(x.post.metrics.weighted_virality_score, 0) for x in bucket)
        virals = [x.post.metrics.weighted_virality_score for x in bucket]
        risks = [x.ai.awareness_risk_level for x in bucket if x.ai]
        slang_n = sum(1 for x in bucket if x.ai and x.ai.double_decoding_slang)
        rows.append(
            {
                "elm_route": route,
                "post_count": n,
                "unweighted_share_pct": round(n / total_n * 100.0, 2) if total_n else 0.0,
                "ci95_lo_pct": ci_lo,
                "ci95_hi_pct": ci_hi,
                "view_weighted_share_pct": round(sum_v / total_views * 100.0, 2) if total_views else 0.0,
                "virality_weighted_share_pct": round(sum_vir / total_virality * 100.0, 2) if total_virality else 0.0,
                "median_virality": round(float(statistics.median(virals)), 1) if virals else 0.0,
                "avg_risk": round(sum(risks) / len(risks), 2) if risks else 0.0,
                "slang_pct": round(slang_n / n * 100.0, 2) if n else 0.0,
            }
        )
    return rows


def compute_comment_level_stats(comments: list[AnalyzedComment]) -> dict[str, Any]:
    """Aggregate unique-commenter (1 user = 1 observation) NCKH metrics with 95% Wilson CIs."""
    total_input = len(comments)
    valid = [c for c in comments if c.ai is not None and c.ai.is_valid_opinion]
    n = len(valid)
    unique_users = len({c.comment.commenter_username.strip().lower() for c in valid})
    unique_posts = len({c.comment.post_id for c in valid})

    def _dist_rows(field_name: str, categories: tuple[str, ...]) -> list[dict[str, Any]]:
        counts = Counter(getattr(c.ai, field_name) for c in valid if c.ai)
        out = []
        for cat in categories:
            k = counts.get(cat, 0)
            lo, hi = wilson_ci(k, n)
            out.append(
                {
                    "category": cat,
                    "count": k,
                    "share_pct": round(k / n * 100.0, 2) if n else 0.0,
                    "ci95_lo_pct": lo,
                    "ci95_hi_pct": hi,
                }
            )
        return out

    slang_k = sum(1 for c in valid if c.ai and c.ai.double_decoding_slang)
    slang_lo, slang_hi = wilson_ci(slang_k, n)
    high_risk_k = sum(1 for c in valid if c.ai and c.ai.awareness_risk_level >= 4)
    hr_lo, hr_hi = wilson_ci(high_risk_k, n)
    risks = [c.ai.awareness_risk_level for c in valid if c.ai]

    mech_counts: Counter[str] = Counter()
    for c in valid:
        if c.ai:
            for m in c.ai.cognitive_mechanisms:
                mech_counts[m] += 1
    mech_rows = [
        {
            "mechanism": m,
            "count": k,
            "share_pct": round(k / n * 100.0, 2) if n else 0.0,
            "ci95_lo_pct": wilson_ci(k, n)[0],
            "ci95_hi_pct": wilson_ci(k, n)[1],
        }
        for m, k in mech_counts.most_common()
    ]

    return {
        "total_input": total_input,
        "valid_comments": n,
        "rejected_spam": total_input - n,
        "unique_commenters": unique_users,
        "unique_parent_posts": unique_posts,
        "mean_risk": round(sum(risks) / len(risks), 3) if risks else 0.0,
        "median_risk": round(float(statistics.median(risks)), 2) if risks else 0.0,
        "slang_count": slang_k,
        "slang_pct": round(slang_k / n * 100.0, 2) if n else 0.0,
        "slang_ci95": [slang_lo, slang_hi],
        "high_risk_count": high_risk_k,
        "high_risk_pct": round(high_risk_k / n * 100.0, 2) if n else 0.0,
        "high_risk_ci95": [hr_lo, hr_hi],
        "stance_distribution": _dist_rows(
            "stance_toward_post",
            ("agree_amplify", "disagree_critique", "neutral_info", "satire_joke", "off_topic_spam"),
        ),
        "elm_distribution": _dist_rows(
            "elm_processing_route",
            ("central_analytical", "peripheral_emotional_cues", "mixed_processing"),
        ),
        "sentiment_distribution": _dist_rows(
            "sentiment",
            ("tich_cuc", "tieu_cuc", "trung_tinh", "hon_hop_tranh_cai"),
        ),
        "hust_likelihood_distribution": _dist_rows(
            "is_hust_student_likely",
            ("high", "medium", "low", "non_hust"),
        ),
        "cognitive_mechanisms": mech_rows,
    }


def compare_two_arms(
    arm1_posts: list[AnalyzedPost],
    arm1_comments: list[AnalyzedComment],
    arm2_posts: list[AnalyzedPost],
    arm2_comments: list[AnalyzedComment],
    *,
    recent_days: float = 30.0,
) -> dict[str, Any]:
    """Full cross-arm statistical comparison (Post-level Dual-Weighted + Unique Commenter-level)."""
    a1_rel = [x for x in arm1_posts if x.ai is not None and x.ai.is_relevant]
    a2_rel = [x for x in arm2_posts if x.ai is not None and x.ai.is_relevant]

    a1_b5 = compute_dual_weighted_b5(a1_rel)
    a2_b5 = compute_dual_weighted_b5(a2_rel)
    a1_elm = compute_dual_weighted_elm(a1_rel)
    a2_elm = compute_dual_weighted_elm(a2_rel)

    a1_cstats = compute_comment_level_stats(arm1_comments)
    a2_cstats = compute_comment_level_stats(arm2_comments)

    # Post-level statistical tests
    b5_chi2 = chi_square_2xk([r["post_count"] for r in a1_b5], [r["post_count"] for r in a2_b5])
    b5_spearman = spearman_rank_corr(
        [r["unweighted_share_pct"] for r in a1_b5],
        [r["unweighted_share_pct"] for r in a2_b5],
    )
    elm_post_chi2 = chi_square_2xk([r["post_count"] for r in a1_elm], [r["post_count"] for r in a2_elm])

    a1_slang_k = sum(1 for x in a1_rel if x.ai and x.ai.double_decoding_slang)
    a2_slang_k = sum(1 for x in a2_rel if x.ai and x.ai.double_decoding_slang)
    post_slang_z = two_proportion_z_test(a1_slang_k, len(a1_rel), a2_slang_k, len(a2_rel))

    a1_hr_k = sum(1 for x in a1_rel if x.ai and x.ai.awareness_risk_level >= 4)
    a2_hr_k = sum(1 for x in a2_rel if x.ai and x.ai.awareness_risk_level >= 4)
    post_high_risk_z = two_proportion_z_test(a1_hr_k, len(a1_rel), a2_hr_k, len(a2_rel))

    post_risk_mwu = mann_whitney_u_test(
        [x.ai.awareness_risk_level for x in a1_rel if x.ai],
        [x.ai.awareness_risk_level for x in a2_rel if x.ai],
    )
    post_virality_mwu = mann_whitney_u_test(
        [x.post.metrics.weighted_virality_score for x in a1_rel],
        [x.post.metrics.weighted_virality_score for x in a2_rel],
    )
    post_controversy_mwu = mann_whitney_u_test(
        [x.post.metrics.controversy_ratio for x in a1_rel],
        [x.post.metrics.controversy_ratio for x in a2_rel],
    )

    # Comment-level (Unique Users: 1 account = 1 observation) statistical tests
    n_c1 = a1_cstats["valid_comments"]
    n_c2 = a2_cstats["valid_comments"]
    cmt_stance_chi2 = chi_square_2xk(
        [r["count"] for r in a1_cstats["stance_distribution"]],
        [r["count"] for r in a2_cstats["stance_distribution"]],
    )
    cmt_elm_chi2 = chi_square_2xk(
        [r["count"] for r in a1_cstats["elm_distribution"]],
        [r["count"] for r in a2_cstats["elm_distribution"]],
    )
    cmt_sentiment_chi2 = chi_square_2xk(
        [r["count"] for r in a1_cstats["sentiment_distribution"]],
        [r["count"] for r in a2_cstats["sentiment_distribution"]],
    )
    cmt_slang_z = two_proportion_z_test(a1_cstats["slang_count"], n_c1, a2_cstats["slang_count"], n_c2)
    cmt_high_risk_z = two_proportion_z_test(a1_cstats["high_risk_count"], n_c1, a2_cstats["high_risk_count"], n_c2)

    a1_c_valid = [c for c in arm1_comments if c.ai and c.ai.is_valid_opinion]
    a2_c_valid = [c for c in arm2_comments if c.ai and c.ai.is_valid_opinion]
    cmt_risk_mwu = mann_whitney_u_test(
        [c.ai.awareness_risk_level for c in a1_c_valid if c.ai],
        [c.ai.awareness_risk_level for c in a2_c_valid if c.ai],
    )

    # Per-category B5 Z-tests
    b5_comparison_rows: list[dict[str, Any]] = []
    for r1, r2 in zip(a1_b5, a2_b5):
        zt = two_proportion_z_test(r1["post_count"], len(a1_rel), r2["post_count"], len(a2_rel))
        b5_comparison_rows.append(
            {
                "b5_code": r1["b5_code"],
                "b5_label_vi": r1["b5_label_vi"],
                "arm1_count": r1["post_count"],
                "arm1_unweighted_pct": r1["unweighted_share_pct"],
                "arm1_view_weighted_pct": r1["view_weighted_share_pct"],
                "arm1_avg_risk": r1["avg_risk"],
                "arm2_count": r2["post_count"],
                "arm2_unweighted_pct": r2["unweighted_share_pct"],
                "arm2_view_weighted_pct": r2["view_weighted_share_pct"],
                "arm2_avg_risk": r2["avg_risk"],
                "diff_unweighted_pp": zt["diff_pp"],
                "z_stat": zt["z"],
                "p_value": zt["p_value"],
                "significant_05": zt["significant_05"],
            }
        )

    overlap_post_ids = {x.post.id for x in a1_rel} & {x.post.id for x in a2_rel}
    overlap_commenters = (
        {c.comment.commenter_username.strip().lower() for c in a1_c_valid}
        & {c.comment.commenter_username.strip().lower() for c in a2_c_valid}
    )

    return {
        "arm1_summary": {
            "total_posts_audited": len(arm1_posts),
            "valid_posts": len(a1_rel),
            "views_coverage_pct": round(
                sum(1 for x in a1_rel if x.post.metrics.view_count is not None) / max(len(a1_rel), 1) * 100.0, 2
            ),
            "total_views": sum(max(x.post.metrics.view_count or 0, 0) for x in a1_rel),
            "slang_pct": round(a1_slang_k / max(len(a1_rel), 1) * 100.0, 2),
            "high_risk_pct": round(a1_hr_k / max(len(a1_rel), 1) * 100.0, 2),
            "post_stats": compute_statistical_analysis(a1_rel, recent_days=recent_days),
            "b5_dual": a1_b5,
            "elm_dual": a1_elm,
            "comment_stats": a1_cstats,
        },
        "arm2_summary": {
            "total_posts_audited": len(arm2_posts),
            "valid_posts": len(a2_rel),
            "views_coverage_pct": round(
                sum(1 for x in a2_rel if x.post.metrics.view_count is not None) / max(len(a2_rel), 1) * 100.0, 2
            ),
            "total_views": sum(max(x.post.metrics.view_count or 0, 0) for x in a2_rel),
            "slang_pct": round(a2_slang_k / max(len(a2_rel), 1) * 100.0, 2),
            "high_risk_pct": round(a2_hr_k / max(len(a2_rel), 1) * 100.0, 2),
            "post_stats": compute_statistical_analysis(a2_rel, recent_days=recent_days),
            "b5_dual": a2_b5,
            "elm_dual": a2_elm,
            "comment_stats": a2_cstats,
        },
        "independence_check": {
            "overlapping_post_ids": len(overlap_post_ids),
            "overlapping_commenters": len(overlap_commenters),
            "is_post_disjoint": len(overlap_post_ids) == 0,
        },
        "hypothesis_tests": {
            "post_b5_chi2": b5_chi2,
            "post_b5_spearman_rho": b5_spearman,
            "post_elm_chi2": elm_post_chi2,
            "post_slang_z": post_slang_z,
            "post_high_risk_z": post_high_risk_z,
            "post_risk_mwu": post_risk_mwu,
            "post_virality_mwu": post_virality_mwu,
            "post_controversy_mwu": post_controversy_mwu,
            "comment_stance_chi2": cmt_stance_chi2,
            "comment_elm_chi2": cmt_elm_chi2,
            "comment_sentiment_chi2": cmt_sentiment_chi2,
            "comment_slang_z": cmt_slang_z,
            "comment_high_risk_z": cmt_high_risk_z,
            "comment_risk_mwu": cmt_risk_mwu,
        },
        "b5_comparison_rows": b5_comparison_rows,
    }


def flatten_analyzed_comment(item: AnalyzedComment) -> dict[str, Any]:
    c = item.comment
    ai = item.ai
    return {
        "arm": c.arm,
        "comment_id": c.comment_id,
        "commenter_username": c.commenter_username,
        "commenter_name": _clean_xl_str(c.commenter_name or ""),
        "comment_text": _clean_xl_str(c.text),
        "comment_likes": c.like_count,
        "comment_replies": c.reply_count,
        "published_at": c.published_at or "",
        "is_nested_reply": c.is_nested_reply,
        "hust_signal_score": c.hust_commenter_score,
        "hust_signals": " | ".join(c.hust_commenter_signals),
        "has_affiliate_link": c.has_affiliate_link,
        "post_id": c.post_id,
        "post_code": c.post_code,
        "post_url": c.post_url,
        "post_author": c.post_author,
        "post_b5_category": c.post_b5_category,
        "post_views": c.post_views,
        "post_likes": c.post_likes,
        "post_text_snippet": _clean_xl_str(c.post_text_snippet),
        "ai_valid_opinion": ai.is_valid_opinion if ai else None,
        "ai_hust_likely": ai.is_hust_student_likely if ai else "",
        "ai_stance": ai.stance_toward_post if ai else "",
        "ai_sentiment": ai.sentiment if ai else "",
        "ai_elm_route": ai.elm_processing_route if ai else "",
        "ai_double_decoding_slang": ai.double_decoding_slang if ai else None,
        "ai_slang_examples": _clean_xl_str(" | ".join(ai.slang_or_irony_examples) if ai else ""),
        "ai_cognitive_mechanisms": " | ".join(ai.cognitive_mechanisms) if ai else "",
        "ai_awareness_risk_level": ai.awareness_risk_level if ai else None,
        "ai_rationale": _clean_xl_str(ai.rationale if ai else ""),
        "ai_provider": item.ai_provider or "",
        "ai_model": item.ai_model or "",
        "audit_status": item.audit_status,
    }


def save_comments_jsonl(records: Iterable[ExtractedComment | AnalyzedComment], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            line = rec.model_dump_json().replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
            fh.write(line + "\n")
    return path


def load_extracted_comments_jsonl(path: Path) -> list[ExtractedComment]:
    out: list[ExtractedComment] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "comment" in obj and isinstance(obj["comment"], dict):
                out.append(ExtractedComment.model_validate(obj["comment"]))
            else:
                out.append(ExtractedComment.model_validate(obj))
    return out


def load_analyzed_comments_jsonl(path: Path) -> list[AnalyzedComment]:
    out: list[AnalyzedComment] = []
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "comment" in obj and isinstance(obj["comment"], dict):
                out.append(AnalyzedComment.model_validate(obj))
            else:
                out.append(AnalyzedComment(comment=ExtractedComment.model_validate(obj)))
    return out


def export_arm_excel(
    posts: list[AnalyzedPost],
    comments: list[AnalyzedComment],
    out_path: Path,
    *,
    arm_label: str,
    recent_days: float = 30.0,
) -> Path:
    """Export a comprehensive dual-level (Post + Unique Commenter) Excel workbook for one study arm."""
    from .storage import flatten_analyzed_post

    out_path.parent.mkdir(parents=True, exist_ok=True)
    relevant_posts = [p for p in posts if p.ai is None or p.ai.is_relevant]
    valid_comments = [c for c in comments if c.ai is None or c.ai.is_valid_opinion]

    b5_dual = compute_dual_weighted_b5(relevant_posts)
    elm_dual = compute_dual_weighted_elm(relevant_posts)
    p_stats = compute_statistical_analysis(relevant_posts, recent_days=recent_days)
    c_stats = compute_comment_level_stats(comments)

    df_posts = pd.DataFrame([flatten_analyzed_post(p) for p in relevant_posts])
    df_cmts = pd.DataFrame([flatten_analyzed_comment(c) for c in valid_comments])
    df_b5 = pd.DataFrame(b5_dual)
    df_elm = pd.DataFrame(elm_dual)
    df_media = pd.DataFrame(p_stats["media_hybridity"])
    df_monthly = pd.DataFrame(p_stats["monthly_trends"])
    df_slang_posts = pd.DataFrame(
        [
            flatten_analyzed_post(p)
            for p in relevant_posts
            if p.ai and (p.ai.double_decoding_slang or p.ai.awareness_risk_level >= 4)
        ]
    )

    cmt_summary_rows: list[dict[str, Any]] = []
    for section_name, rows_list in (
        ("stance", c_stats["stance_distribution"]),
        ("elm_route", c_stats["elm_distribution"]),
        ("sentiment", c_stats["sentiment_distribution"]),
        ("hust_likelihood", c_stats["hust_likelihood_distribution"]),
    ):
        for r in rows_list:
            cmt_summary_rows.append({"dimension": section_name, **r})
    for m in c_stats["cognitive_mechanisms"]:
        cmt_summary_rows.append(
            {
                "dimension": "cognitive_mechanism",
                "category": m["mechanism"],
                "count": m["count"],
                "share_pct": m["share_pct"],
                "ci95_lo_pct": m["ci95_lo_pct"],
                "ci95_hi_pct": m["ci95_hi_pct"],
            }
        )
    df_cmt_summary = pd.DataFrame(cmt_summary_rows)

    overview_rows = [
        {"metric": "arm_label", "value": arm_label},
        {"metric": "posts_audited", "value": len(posts)},
        {"metric": "posts_relevant", "value": len(relevant_posts)},
        {"metric": "posts_noise_rejected", "value": len(posts) - len(relevant_posts)},
        {"metric": "posts_total_views", "value": sum(max(p.post.metrics.view_count or 0, 0) for p in relevant_posts)},
        {"metric": "posts_views_coverage_pct", "value": round(sum(1 for p in relevant_posts if p.post.metrics.view_count is not None) / max(len(relevant_posts), 1) * 100.0, 2)},
        {"metric": "comments_extracted", "value": c_stats["total_input"]},
        {"metric": "comments_valid_unique_users", "value": c_stats["valid_comments"]},
        {"metric": "comments_unique_parent_posts", "value": c_stats["unique_parent_posts"]},
        {"metric": "comments_slang_pct", "value": c_stats["slang_pct"]},
        {"metric": "comments_high_risk_pct", "value": c_stats["high_risk_pct"]},
        {"metric": "comments_mean_risk", "value": c_stats["mean_risk"]},
    ]
    df_overview = pd.DataFrame(overview_rows)

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df_overview.to_excel(writer, sheet_name="Arm_Overview", index=False)
        df_b5.to_excel(writer, sheet_name="B5_Dual_Weighted", index=False)
        df_elm.to_excel(writer, sheet_name="ELM_Dual_Weighted", index=False)
        df_cmt_summary.to_excel(writer, sheet_name="Comment_Awareness_Stats", index=False)
        df_media.to_excel(writer, sheet_name="Media_Hybridity", index=False)
        df_monthly.to_excel(writer, sheet_name="Monthly_Trends", index=False)
        df_posts.to_excel(writer, sheet_name="Posts_Relevant", index=False)
        df_cmts.to_excel(writer, sheet_name="Unique_Comments_Coded", index=False)
        df_slang_posts.to_excel(writer, sheet_name="Slang_HighRisk_Posts", index=False)
        _style_workbook(writer.book)

    return out_path


def export_two_arm_comparison_excel(comparison: dict[str, Any], out_path: Path) -> Path:
    """Export Master Cross-Arm Comparative Workbook + N=511 Survey Alignment Template."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    a1 = comparison["arm1_summary"]
    a2 = comparison["arm2_summary"]
    ht = comparison["hypothesis_tests"]

    df_b5_cmp = pd.DataFrame(comparison["b5_comparison_rows"])
    df_b5_cmp["survey_N511_pct_fill_here"] = ""

    # ELM comparison (both Post-level & Comment-level)
    elm_rows = []
    for r1, r2 in zip(a1["elm_dual"], a2["elm_dual"]):
        zt = two_proportion_z_test(r1["post_count"], a1["valid_posts"], r2["post_count"], a2["valid_posts"])
        elm_rows.append(
            {
                "level": "Post (Supply)",
                "elm_route": r1["elm_route"],
                "arm1_hust_n": r1["post_count"],
                "arm1_hust_pct": r1["unweighted_share_pct"],
                "arm1_view_weighted_pct": r1["view_weighted_share_pct"],
                "arm2_comm_n": r2["post_count"],
                "arm2_comm_pct": r2["unweighted_share_pct"],
                "arm2_view_weighted_pct": r2["view_weighted_share_pct"],
                "diff_pp": zt["diff_pp"],
                "z_stat": zt["z"],
                "p_value": zt["p_value"],
                "significant_05": zt["significant_05"],
            }
        )
    for c1, c2 in zip(a1["comment_stats"]["elm_distribution"], a2["comment_stats"]["elm_distribution"]):
        zt = two_proportion_z_test(
            c1["count"],
            a1["comment_stats"]["valid_comments"],
            c2["count"],
            a2["comment_stats"]["valid_comments"],
        )
        elm_rows.append(
            {
                "level": "Unique Commenter (1 User = 1 Obs)",
                "elm_route": c1["category"],
                "arm1_hust_n": c1["count"],
                "arm1_hust_pct": c1["share_pct"],
                "arm1_view_weighted_pct": None,
                "arm2_comm_n": c2["count"],
                "arm2_comm_pct": c2["share_pct"],
                "arm2_view_weighted_pct": None,
                "diff_pp": zt["diff_pp"],
                "z_stat": zt["z"],
                "p_value": zt["p_value"],
                "significant_05": zt["significant_05"],
            }
        )
    df_elm_cmp = pd.DataFrame(elm_rows)

    # Comment Stance comparison (Unique Users)
    stance_rows = []
    for s1, s2 in zip(a1["comment_stats"]["stance_distribution"], a2["comment_stats"]["stance_distribution"]):
        zt = two_proportion_z_test(
            s1["count"],
            a1["comment_stats"]["valid_comments"],
            s2["count"],
            a2["comment_stats"]["valid_comments"],
        )
        stance_rows.append(
            {
                "stance": s1["category"],
                "arm1_hust_users": s1["count"],
                "arm1_hust_pct": s1["share_pct"],
                "arm1_ci95": f"[{s1['ci95_lo_pct']}%, {s1['ci95_hi_pct']}%]",
                "arm2_comm_users": s2["count"],
                "arm2_comm_pct": s2["share_pct"],
                "arm2_ci95": f"[{s2['ci95_lo_pct']}%, {s2['ci95_hi_pct']}%]",
                "diff_pp": zt["diff_pp"],
                "z_stat": zt["z"],
                "p_value": zt["p_value"],
                "significant_05": zt["significant_05"],
            }
        )
    df_stance_cmp = pd.DataFrame(stance_rows)

    # Hypothesis test summary
    test_rows = [
        {
            "test_name": "Post B5 Distribution (Arm 1 vs Arm 2)",
            "method": "Chi-square (2xK)",
            "statistic": f"chi2={ht['post_b5_chi2']['chi2']} (df={ht['post_b5_chi2']['df']})",
            "effect_size": f"Cramer's V={ht['post_b5_chi2']['cramers_v']}, Spearman rho={ht['post_b5_spearman_rho']}",
            "p_value": ht["post_b5_chi2"]["p_value"],
            "significant_05": ht["post_b5_chi2"]["significant_05"],
        },
        {
            "test_name": "Post ELM Route (Arm 1 vs Arm 2)",
            "method": "Chi-square (2x3)",
            "statistic": f"chi2={ht['post_elm_chi2']['chi2']} (df={ht['post_elm_chi2']['df']})",
            "effect_size": f"Cramer's V={ht['post_elm_chi2']['cramers_v']}",
            "p_value": ht["post_elm_chi2"]["p_value"],
            "significant_05": ht["post_elm_chi2"]["significant_05"],
        },
        {
            "test_name": "Post Double-Decoding Slang Rate (B7)",
            "method": "Two-Proportion Z-test",
            "statistic": f"Z={ht['post_slang_z']['z']} ({ht['post_slang_z']['p1_pct']}% vs {ht['post_slang_z']['p2_pct']}%)",
            "effect_size": f"diff={ht['post_slang_z']['diff_pp']} pp",
            "p_value": ht["post_slang_z"]["p_value"],
            "significant_05": ht["post_slang_z"]["significant_05"],
        },
        {
            "test_name": "Post High Risk >= 4 Rate",
            "method": "Two-Proportion Z-test",
            "statistic": f"Z={ht['post_high_risk_z']['z']} ({ht['post_high_risk_z']['p1_pct']}% vs {ht['post_high_risk_z']['p2_pct']}%)",
            "effect_size": f"diff={ht['post_high_risk_z']['diff_pp']} pp",
            "p_value": ht["post_high_risk_z"]["p_value"],
            "significant_05": ht["post_high_risk_z"]["significant_05"],
        },
        {
            "test_name": "Post Awareness Risk Level (1-5)",
            "method": "Mann-Whitney U",
            "statistic": f"U={ht['post_risk_mwu']['u']}, Z={ht['post_risk_mwu']['z']}",
            "effect_size": f"r={ht['post_risk_mwu']['rank_biserial_r']} (mean {ht['post_risk_mwu'].get('mean_1')} vs {ht['post_risk_mwu'].get('mean_2')})",
            "p_value": ht["post_risk_mwu"]["p_value"],
            "significant_05": ht["post_risk_mwu"].get("significant_05", False),
        },
        {
            "test_name": "Unique Commenter Stance (1 User = 1 Obs)",
            "method": "Chi-square",
            "statistic": f"chi2={ht['comment_stance_chi2']['chi2']} (df={ht['comment_stance_chi2']['df']})",
            "effect_size": f"Cramer's V={ht['comment_stance_chi2']['cramers_v']}",
            "p_value": ht["comment_stance_chi2"]["p_value"],
            "significant_05": ht["comment_stance_chi2"]["significant_05"],
        },
        {
            "test_name": "Unique Commenter ELM Route (1 User = 1 Obs)",
            "method": "Chi-square (2x3)",
            "statistic": f"chi2={ht['comment_elm_chi2']['chi2']} (df={ht['comment_elm_chi2']['df']})",
            "effect_size": f"Cramer's V={ht['comment_elm_chi2']['cramers_v']}",
            "p_value": ht["comment_elm_chi2"]["p_value"],
            "significant_05": ht["comment_elm_chi2"]["significant_05"],
        },
        {
            "test_name": "Unique Commenter Double-Decoding Slang (B7)",
            "method": "Two-Proportion Z-test",
            "statistic": f"Z={ht['comment_slang_z']['z']} ({ht['comment_slang_z']['p1_pct']}% vs {ht['comment_slang_z']['p2_pct']}%)",
            "effect_size": f"diff={ht['comment_slang_z']['diff_pp']} pp",
            "p_value": ht["comment_slang_z"]["p_value"],
            "significant_05": ht["comment_slang_z"]["significant_05"],
        },
        {
            "test_name": "Unique Commenter Awareness Risk (1-5)",
            "method": "Mann-Whitney U",
            "statistic": f"U={ht['comment_risk_mwu']['u']}, Z={ht['comment_risk_mwu']['z']}",
            "effect_size": f"r={ht['comment_risk_mwu']['rank_biserial_r']} (mean {ht['comment_risk_mwu'].get('mean_1')} vs {ht['comment_risk_mwu'].get('mean_2')})",
            "p_value": ht["comment_risk_mwu"]["p_value"],
            "significant_05": ht["comment_risk_mwu"].get("significant_05", False),
        },
    ]
    df_tests = pd.DataFrame(test_rows)

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        df_tests.to_excel(writer, sheet_name="Hypothesis_Tests", index=False)
        df_b5_cmp.to_excel(writer, sheet_name="B5_Arm1_vs_Arm2_vs_N511", index=False)
        df_elm_cmp.to_excel(writer, sheet_name="ELM_Post_vs_Commenter", index=False)
        df_stance_cmp.to_excel(writer, sheet_name="Commenter_Stance_Compare", index=False)
        _style_workbook(writer.book)

    return out_path


def export_two_arm_markdown(
    comparison: dict[str, Any],
    out_path: Path,
    *,
    model_benchmark_md: str = "",
) -> Path:
    """Export comprehensive Vietnamese academic Markdown report comparing Arm 1 vs Arm 2 (Dual-Level)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    a1 = comparison["arm1_summary"]
    a2 = comparison["arm2_summary"]
    ht = comparison["hypothesis_tests"]
    ind = comparison["independence_check"]

    lines: list[str] = [
        "# Báo Cáo Thực Nghiệm V6.0 Sovereign Apex — Thiết Kế 2 Nhánh Độc Lập & 2 Tầng Phân Tích (NCKH HUST 2026–2027)",
        "",
        "## 1. Tổng Quan Thiết Kế 2 Nhánh (Two-Arm) & Khắc Phục Lệch Đơn Vị Phân Tích",
        "",
        "- **Nhánh 1 (`Arm 1 — HUST Internal Validation`):** Dữ liệu có xác suất cao sinh viên ĐHBK Hà Nội tham gia (`direct_hust`), dùng để **kiểm chứng chéo (Triangulation)** khảo sát $N = 511$ sinh viên HUST.",
        f"  - Tầng Bài viết (Nguồn cung & Phơi nhiễm): **`{a1['valid_posts']}`** bài hợp lệ (từ `{a1['total_posts_audited']}` bài kiểm định), tổng lượt xem ghi nhận **`{a1['total_views']:,}`** (`view_count` phủ `{a1['views_coverage_pct']}%`).",
        f"  - Tầng Bình luận Độc lập (**1 tài khoản duy nhất = 1 quan sát**): **`{a1['comment_stats']['valid_comments']}`** người bình luận hợp lệ trên `{a1['comment_stats']['unique_parent_posts']}` bài HUST.",
        "- **Nhánh 2 (`Arm 2 — Threads General Community Benchmark`):** Dữ liệu cộng đồng người dùng Threads Việt Nam nói chung, **tách độc lập 100% khỏi bài nội bộ HUST** (`overlapping_post_ids = " + str(ind["overlapping_post_ids"]) + "`), dùng làm **hệ quy chiếu so sánh** với $N = 511$ sinh viên HUST.",
        f"  - Tầng Bài viết (Nguồn cung & Mức độ lan tỏa): **`{a2['valid_posts']}`** bài hợp lệ (từ `{a2['total_posts_audited']}` bài kiểm định), tổng lượt xem ghi nhận **`{a2['total_views']:,}`** (`view_count` phủ `{a2['views_coverage_pct']}%`).",
        f"  - Tầng Bình luận Độc lập (**1 tài khoản duy nhất = 1 quan sát**): **`{a2['comment_stats']['valid_comments']}`** người bình luận hợp lệ trên `{a2['comment_stats']['unique_parent_posts']}` bài cộng đồng.",
        "",
        "## 2. Đối Chiếu 15 Nhóm Nội Dung `B5.1`–`B5.15`: Tỷ Trọng Bài (Unweighted) vs Tỷ Trọng Lượt Xem (View-Weighted)",
        "",
        "| Mã B5 | Arm 1 HUST (Bài / %) | Arm 1 View-Weighted (%) | Arm 2 Cộng đồng (Bài / %) | Arm 2 View-Weighted (%) | Chênh lệch (pp) | Z | p-value |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r in comparison["b5_comparison_rows"]:
        sig = " *" if r["significant_05"] else ""
        lines.append(
            f"| `{r['b5_code']}` | {r['arm1_count']} ({r['arm1_unweighted_pct']}%) | {r['arm1_view_weighted_pct']}% | "
            f"{r['arm2_count']} ({r['arm2_unweighted_pct']}%) | {r['arm2_view_weighted_pct']}% | "
            f"{r['diff_unweighted_pp']:+.2f} | {r['z_stat']:.2f} | {r['p_value']:.4f}{sig} |"
        )

    lines.extend(
        [
            "",
            f"- **Kiểm định tổng thể phân bố B5 (Arm 1 vs Arm 2):** $\\chi^2 = {ht['post_b5_chi2']['chi2']}$ ($df={ht['post_b5_chi2']['df']}$, $p = {ht['post_b5_chi2']['p_value']}$, Cramér's $V = {ht['post_b5_chi2']['cramers_v']}$), tương quan thứ hạng Spearman $\\rho = {ht['post_b5_spearman_rho']}$.",
            "",
            "## 3. Tuyến Xử Lý Nhận Thức ELM/HSM — So Sánh Cấp Bài Viết vs Cấp Người Bình Luận (1 User = 1 Obs)",
            "",
            "| Tầng phân tích | Tuyến ELM | Arm 1 HUST (%) | Arm 1 View-Weighted (%) | Arm 2 Cộng đồng (%) | Arm 2 View-Weighted (%) |",
            "|---|---|---:|---:|---:|---:|",
        ]
    )
    for r1, r2 in zip(a1["elm_dual"], a2["elm_dual"]):
        lines.append(
            f"| Bài viết (Supply) | `{r1['elm_route']}` | {r1['post_count']} ({r1['unweighted_share_pct']}%) | {r1['view_weighted_share_pct']}% | "
            f"{r2['post_count']} ({r2['unweighted_share_pct']}%) | {r2['view_weighted_share_pct']}% |"
        )
    for c1, c2 in zip(a1["comment_stats"]["elm_distribution"], a2["comment_stats"]["elm_distribution"]):
        lines.append(
            f"| Người bình luận (Unique User) | `{c1['category']}` | {c1['count']} ({c1['share_pct']}%) | — | "
            f"{c2['count']} ({c2['share_pct']}%) | — |"
        )

    lines.extend(
        [
            "",
            "## 4. So Sánh Thái Độ & Nhận Thức Tầng Người Dùng Độc Lập (Unique Commenters: Arm 1 vs Arm 2)",
            "",
            "| Lập trường phản ứng (`stance_toward_post`) | Arm 1 HUST (Users / % / 95% CI) | Arm 2 Cộng đồng (Users / % / 95% CI) |",
            "|---|---|---|",
        ]
    )
    for s1, s2 in zip(a1["comment_stats"]["stance_distribution"], a2["comment_stats"]["stance_distribution"]):
        lines.append(
            f"| `{s1['category']}` | {s1['count']} ({s1['share_pct']}%, CI [{s1['ci95_lo_pct']}–{s1['ci95_hi_pct']}%]) | "
            f"{s2['count']} ({s2['share_pct']}%, CI [{s2['ci95_lo_pct']}–{s2['ci95_hi_pct']}%]) |"
        )

    lines.extend(
        [
            "",
            "### Tổng hợp Kiểm định Giả thuyết Thống kê (Arm 1 HUST vs Arm 2 Cộng đồng Threads)",
            "",
            f"- **Giải mã kép / Từ lóng (`B7`) — Cấp Bài viết:** Arm 1 `{ht['post_slang_z']['p1_pct']}%` vs Arm 2 `{ht['post_slang_z']['p2_pct']}%` ($Z = {ht['post_slang_z']['z']}$, $p = {ht['post_slang_z']['p_value']}$).",
            f"- **Giải mã kép / Từ lóng (`B7`) — Cấp Người bình luận độc lập:** Arm 1 `{ht['comment_slang_z']['p1_pct']}%` vs Arm 2 `{ht['comment_slang_z']['p2_pct']}%` ($Z = {ht['comment_slang_z']['z']}$, $p = {ht['comment_slang_z']['p_value']}$).",
            f"- **Rủi ro nhận thức (Likert 1–5) — Cấp Bài viết (Mann-Whitney U):** Arm 1 mean `{ht['post_risk_mwu'].get('mean_1')}` vs Arm 2 mean `{ht['post_risk_mwu'].get('mean_2')}` ($Z = {ht['post_risk_mwu']['z']}$, $p = {ht['post_risk_mwu']['p_value']}$, $r = {ht['post_risk_mwu']['rank_biserial_r']}$).",
            f"- **Rủi ro nhận thức (Likert 1–5) — Cấp Người bình luận độc lập (Mann-Whitney U):** Arm 1 mean `{ht['comment_risk_mwu'].get('mean_1')}` vs Arm 2 mean `{ht['comment_risk_mwu'].get('mean_2')}` ($Z = {ht['comment_risk_mwu']['z']}$, $p = {ht['comment_risk_mwu']['p_value']}$, $r = {ht['comment_risk_mwu']['rank_biserial_r']}$).",
            f"- **Thái độ phản ứng (`stance`) — Cấp Người bình luận độc lập:** $\\chi^2 = {ht['comment_stance_chi2']['chi2']}$ ($df={ht['comment_stance_chi2']['df']}$, $p = {ht['comment_stance_chi2']['p_value']}$, Cramér's $V = {ht['comment_stance_chi2']['cramers_v']}$).",
            f"- **Tuyến ELM — Cấp Người bình luận độc lập:** $\\chi^2 = {ht['comment_elm_chi2']['chi2']}$ ($df={ht['comment_elm_chi2']['df']}$, $p = {ht['comment_elm_chi2']['p_value']}$, Cramér's $V = {ht['comment_elm_chi2']['cramers_v']}$).",
        ]
    )

    if model_benchmark_md:
        lines.extend(["", "## 5. Thẩm Định Thực Nghiệm Các API Model Trước Khi Đồng Hành", "", model_benchmark_md])

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out_path


def export_two_arm_dashboard_html(
    comparison: dict[str, Any],
    out_path: Path,
) -> Path:
    """Zero-dependency Interactive HTML5 Dashboard comparing Arm 1 (HUST) vs Arm 2 (Community)."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    safe_json = json.dumps(comparison, ensure_ascii=False).replace("</", "<\\/")
    html_doc = f"""<!DOCTYPE html>
<html lang="vi">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Threads HUST NCKH 2026–2027 — V6.0 Two-Arm & Comment-Level Dashboard</title>
<style>
  :root {{
    --bg: #080f1e; --card: #111b2e; --border: #223350;
    --text: #e6edf7; --muted: #93a4bd; --a1: #38bdf8; --a2: #f472b6;
    --good: #34d399; --warn: #fbbf24;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  .wrap {{ max-width: 1320px; margin: 0 auto; padding: 24px; }}
  header {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 20px; }}
  h1 {{ margin: 0; font-size: 1.45rem; }}
  .badge {{ background: #16324f; color: var(--a1); border: 1px solid #295682; padding: 5px 12px; border-radius: 999px; font-size: 0.85rem; font-weight: 600; }}
  .kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; margin-bottom: 22px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 14px; }}
  .kpi .label {{ font-size: 0.78rem; color: var(--muted); }}
  .kpi .val {{ font-size: 1.4rem; font-weight: 700; margin-top: 4px; }}
  .a1 {{ color: var(--a1); }} .a2 {{ color: var(--a2); }} .good {{ color: var(--good); }}
  .grid-2 {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(460px, 1fr)); gap: 16px; margin-bottom: 22px; }}
  .panel {{ background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }}
  .panel h2 {{ margin: 0 0 12px; font-size: 1.02rem; }}
  .dual-row {{ margin-bottom: 10px; font-size: 0.82rem; }}
  .dual-head {{ display: flex; justify-content: space-between; margin-bottom: 3px; }}
  .track {{ background: #1a2740; border-radius: 5px; height: 10px; overflow: hidden; margin-bottom: 3px; }}
  .fill-a1 {{ background: linear-gradient(90deg, #0284c7, #38bdf8); height: 100%; }}
  .fill-a2 {{ background: linear-gradient(90deg, #db2777, #f472b6); height: 100%; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.84rem; }}
  th, td {{ border-bottom: 1px solid var(--border); padding: 8px 6px; text-align: left; }}
  th {{ color: var(--muted); font-weight: 600; }}
  .sig {{ color: var(--warn); font-weight: 700; }}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>NCKH HUST 2026–2027 — V6.0 Two-Arm & Unique-Commenter Dashboard</h1>
      <div style="color:var(--muted);font-size:0.88rem">So sánh độc lập <span class="a1">Arm 1 (HUST Validation)</span> vs <span class="a2">Arm 2 (Cộng đồng Threads VN)</span> trên cả 2 tầng: Bài viết (Dual-Weighted) &amp; Người bình luận độc nhất</div>
    </div>
    <span class="badge">V6.0 Sovereign Apex</span>
  </header>
  <section class="kpis" id="kpis"></section>
  <section class="grid-2">
    <div class="panel"><h2>Phân bố B5.1–B5.15 (Arm 1 Xanh vs Arm 2 Hồng — Unweighted %)</h2><div id="chart-b5"></div></div>
    <div class="panel"><h2>Thái độ Người bình luận Độc lập (1 User = 1 Obs)</h2><div id="chart-stance"></div></div>
    <div class="panel"><h2>Tuyến ELM — Tầng Bài viết (Post Supply %)</h2><div id="chart-elm-post"></div></div>
    <div class="panel"><h2>Tuyến ELM — Tầng Người bình luận (Unique Users %)</h2><div id="chart-elm-cmt"></div></div>
  </section>
  <section class="panel">
    <h2>Bảng Kiểm Định Thống Kê Arm 1 vs Arm 2 (Chi-square, Z-test, Mann-Whitney U)</h2>
    <div id="tests-table"></div>
  </section>
</div>
<script>
const C = {safe_json};
const a1 = C.arm1_summary, a2 = C.arm2_summary, ht = C.hypothesis_tests;
document.getElementById('kpis').innerHTML = [
  ['Arm 1 HUST — Bài viết hợp lệ', a1.valid_posts, 'a1'],
  ['Arm 1 HUST — Người bình luận độc nhất', a1.comment_stats.valid_comments, 'a1'],
  ['Arm 2 Cộng đồng — Bài viết hợp lệ', a2.valid_posts, 'a2'],
  ['Arm 2 Cộng đồng — Người bình luận độc nhất', a2.comment_stats.valid_comments, 'a2'],
  ['Độc lập 2 nhánh (Overlap Posts)', C.independence_check.overlapping_post_ids, 'good'],
  ['Tương quan thứ hạng B5 (Spearman ρ)', ht.post_b5_spearman_rho, 'good'],
].map(([k,v,cls]) => `<div class="kpi"><div class="label">${{k}}</div><div class="val ${{cls}}">${{v}}</div></div>`).join('');

function renderDual(elId, items) {{
  const maxP = Math.max(10, ...items.flatMap(x => [x.v1, x.v2]));
  document.getElementById(elId).innerHTML = items.map(x => `
    <div class="dual-row">
      <div class="dual-head"><span>${{x.label}}</span><span><b class="a1">${{x.v1}}%</b> vs <b class="a2">${{x.v2}}%</b></span></div>
      <div class="track"><div class="fill-a1" style="width:${{Math.min(100, x.v1/maxP*100)}}%"></div></div>
      <div class="track"><div class="fill-a2" style="width:${{Math.min(100, x.v2/maxP*100)}}%"></div></div>
    </div>`).join('');
}}

renderDual('chart-b5', C.b5_comparison_rows.filter(r => r.arm1_count > 0 || r.arm2_count > 0).map(r => ({{
  label: r.b5_code, v1: r.arm1_unweighted_pct, v2: r.arm2_unweighted_pct
}})));
renderDual('chart-stance', a1.comment_stats.stance_distribution.map((s1, i) => ({{
  label: s1.category, v1: s1.share_pct, v2: a2.comment_stats.stance_distribution[i].share_pct
}})));
renderDual('chart-elm-post', a1.elm_dual.map((e1, i) => ({{
  label: e1.elm_route, v1: e1.unweighted_share_pct, v2: a2.elm_dual[i].unweighted_share_pct
}})));
renderDual('chart-elm-cmt', a1.comment_stats.elm_distribution.map((e1, i) => ({{
  label: e1.category, v1: e1.share_pct, v2: a2.comment_stats.elm_distribution[i].share_pct
}})));

const rows = [
  ['Post B5 Distribution', 'Chi-square', `χ²=${{ht.post_b5_chi2.chi2}} (df=${{ht.post_b5_chi2.df}})`, `V=${{ht.post_b5_chi2.cramers_v}}`, ht.post_b5_chi2.p_value],
  ['Post ELM Route', 'Chi-square', `χ²=${{ht.post_elm_chi2.chi2}}`, `V=${{ht.post_elm_chi2.cramers_v}}`, ht.post_elm_chi2.p_value],
  ['Post Slang B7', 'Z-test', `Z=${{ht.post_slang_z.z}} (${{ht.post_slang_z.p1_pct}}% vs ${{ht.post_slang_z.p2_pct}}%)`, `Δ=${{ht.post_slang_z.diff_pp}}pp`, ht.post_slang_z.p_value],
  ['Post Risk (1–5)', 'Mann-Whitney U', `Z=${{ht.post_risk_mwu.z}}`, `r=${{ht.post_risk_mwu.rank_biserial_r}}`, ht.post_risk_mwu.p_value],
  ['Commenter Stance', 'Chi-square', `χ²=${{ht.comment_stance_chi2.chi2}}`, `V=${{ht.comment_stance_chi2.cramers_v}}`, ht.comment_stance_chi2.p_value],
  ['Commenter ELM', 'Chi-square', `χ²=${{ht.comment_elm_chi2.chi2}}`, `V=${{ht.comment_elm_chi2.cramers_v}}`, ht.comment_elm_chi2.p_value],
  ['Commenter Slang B7', 'Z-test', `Z=${{ht.comment_slang_z.z}} (${{ht.comment_slang_z.p1_pct}}% vs ${{ht.comment_slang_z.p2_pct}}%)`, `Δ=${{ht.comment_slang_z.diff_pp}}pp`, ht.comment_slang_z.p_value],
  ['Commenter Risk (1–5)', 'Mann-Whitney U', `Z=${{ht.comment_risk_mwu.z}}`, `r=${{ht.comment_risk_mwu.rank_biserial_r}}`, ht.comment_risk_mwu.p_value],
];
document.getElementById('tests-table').innerHTML = `<table><thead><tr><th>Phép kiểm định</th><th>Phương pháp</th><th>Thống kê</th><th>Effect Size</th><th>p-value</th></tr></thead><tbody>` +
  rows.map(([n,m,s,e,p]) => `<tr><td>${{n}}</td><td>${{m}}</td><td>${{s}}</td><td>${{e}}</td><td class="${{p < 0.05 ? 'sig' : ''}}">${{p}}</td></tr>`).join('') + `</tbody></table>`;
</script>
</body>
</html>
"""
    out_path.write_text(html_doc, encoding="utf-8")
    return out_path
