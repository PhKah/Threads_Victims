from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, Field, computed_field


B5Category = Literal[
    "B5.1_ap_luc_hoc_tap_doi_song",
    "B5.2_boc_phot_drama",
    "B5.3_hoc_thuat_cong_nghe",
    "B5.4_nghe_nghiep_tuyen_dung",
    "B5.5_flexing_thanh_tich_tai_chinh",
    "B5.6_giai_tri_meme",
    "B5.7_tam_ly_chua_lanh",
    "B5.8_thoi_su_xa_hoi",
    "B5.9_quang_cao_affiliate",
    "B5.10_su_kien_hust_doan_hoi",
    "B5.11_review_mon_gv_ktx",
    "B5.12_tam_linh_tarot",
    "B5.13_tin_don_chua_kiem_chung",
    "B5.14_xuyen_tac_kich_dong_chia_re",
    "B5.15_noi_dung_ai_deepfake",
]

B5_LABELS_VI: dict[str, str] = {
    "B5.1_ap_luc_hoc_tap_doi_song": "B5.1 Chia sẻ về áp lực học tập, đời sống sinh viên",
    "B5.2_boc_phot_drama": "B5.2 Bóc phốt, drama, mâu thuẫn cá nhân",
    "B5.3_hoc_thuat_cong_nghe": "B5.3 Kiến thức học thuật, mẹo công nghệ",
    "B5.4_nghe_nghiep_tuyen_dung": "B5.4 Cơ hội nghề nghiệp, tuyển dụng, việc làm",
    "B5.5_flexing_thanh_tich_tai_chinh": "B5.5 Khoe thành tích, tài chính, lối sống (flexing)",
    "B5.6_giai_tri_meme": "B5.6 Giải trí, meme, nội dung hài hước",
    "B5.7_tam_ly_chua_lanh": "B5.7 Tâm lý, tình cảm, bài viết chữa lành",
    "B5.8_thoi_su_xa_hoi": "B5.8 Thời sự, sự kiện xã hội nóng",
    "B5.9_quang_cao_affiliate": "B5.9 Quảng cáo, bán hàng, tiếp thị liên kết",
    "B5.10_su_kien_hust_doan_hoi": "B5.10 Thông tin, sự kiện trong trường (CLB, Đoàn, học vụ)",
    "B5.11_review_mon_gv_ktx": "B5.11 Review, kinh nghiệm (môn học, giảng viên, KTX, quán ăn)",
    "B5.12_tam_linh_tarot": "B5.12 Tâm linh, tarot, tử vi, cung hoàng đạo, phong thủy",
    "B5.13_tin_don_chua_kiem_chung": "B5.13 Tin đồn, thông tin chưa được kiểm chứng",
    "B5.14_xuyen_tac_kich_dong_chia_re": "B5.14 Nội dung tiêu cực mang tính xuyên tạc, kích động, chia rẽ",
    "B5.15_noi_dung_ai_deepfake": "B5.15 Ảnh, video, bài viết do AI tạo ra / giả mạo",
}

StudyArm = Literal["arm1_hust", "arm2_community", "unassigned"]

CommentStance = Literal[
    "agree_amplify",
    "disagree_critique",
    "neutral_info",
    "satire_joke",
    "off_topic_spam",
]

HustLikelihood = Literal["high", "medium", "low", "non_hust"]

CognitiveMechanism = Literal[
    "social_proof_bandwagon",
    "fomo_comparison",
    "emotional_contagion",
    "echo_chamber_bias",
    "information_overload",
    "algorithmic_closeness",
    "critical_reflection",
]


class PostMetrics(BaseModel):
    """Engagement counters exposed by Threads GraphQL/SSR payloads."""

    like_count: int = 0
    reply_count: int = 0
    repost_count: int = 0
    quote_count: int = 0
    share_count: int | None = None
    view_count: int | None = None
    is_like_count_hidden: bool = False

    @computed_field
    @property
    def share_count_effective(self) -> int:
        return max(self.share_count or 0, 0)

    @computed_field
    @property
    def total_engagement(self) -> int:
        return (
            self.like_count
            + self.reply_count
            + self.repost_count
            + self.quote_count
            + self.share_count_effective
        )

    @computed_field
    @property
    def weighted_virality_score(self) -> int:
        return (
            self.like_count
            + 3 * self.reply_count
            + 4 * self.repost_count
            + 5 * self.quote_count
            + 2 * self.share_count_effective
        )

    @computed_field
    @property
    def controversy_ratio(self) -> float:
        return round((self.reply_count + self.quote_count) / max(self.like_count, 1), 4)

    @computed_field
    @property
    def engagement_rate_per_view(self) -> float | None:
        if not self.view_count or self.view_count <= 0:
            return None
        return round(self.total_engagement / self.view_count, 6)


class PostSnapshot(BaseModel):
    """Point-in-time engagement capture for longitudinal delta tracking."""

    post_id: str
    captured_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    captured_epoch: float = Field(default_factory=lambda: datetime.now(timezone.utc).timestamp())
    like_count: int = 0
    reply_count: int = 0
    repost_count: int = 0
    quote_count: int = 0
    share_count: int | None = None
    view_count: int | None = None
    weighted_virality_score: int = 0


class DeltaMetrics(BaseModel):
    """Observed engagement growth between earliest and latest snapshots."""

    snapshots_count: int = 1
    hours_elapsed: float = 0.0
    delta_likes: int = 0
    delta_replies: int = 0
    delta_reposts: int = 0
    delta_quotes: int = 0
    delta_shares: int = 0
    delta_views: int | None = None
    delta_virality_per_hour: float = 0.0


class LinkPreview(BaseModel):
    url: str
    domain: str | None = None
    title: str | None = None


class QuotedPostSummary(BaseModel):
    id: str | None = None
    code: str | None = None
    author_username: str | None = None
    text: str = ""
    like_count: int = 0
    reply_count: int = 0
    repost_count: int = 0


class ReplySample(BaseModel):
    """Top reply / comment collected from a Threads post."""

    id: str
    author_username: str = ""
    author_name: str | None = None
    text: str = ""
    like_count: int = 0
    reply_count: int = 0
    published_at: str | None = None
    is_nested_reply: bool = False


class ThreadsPost(BaseModel):
    """Normalized Threads post record with rich metadata and trending telemetry."""

    id: str
    code: str
    url: str
    author_username: str
    author_name: str | None = None
    author_id: str | None = None
    author_verified: bool = False
    author_followers: int | None = None
    text: str = ""
    language: str | None = None
    published_at: str | None = None
    published_epoch: int | None = None
    crawled_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    media_type: str = "text"
    carousel_count: int = 0
    topic_tag: str | None = None
    hashtags: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    link_preview: LinkPreview | None = None
    quoted_text: str | None = None
    quoted_post: QuotedPostSummary | None = None
    reposted_text: str | None = None
    ai_detection_method: str | None = None
    reply_control: str | None = None
    is_pinned: bool = False
    is_self_thread: bool = False
    self_thread_count: int | None = None
    source_surface: str = "unknown"
    source_query: str = ""
    metrics: PostMetrics = Field(default_factory=PostMetrics)
    replies_sample: list[ReplySample] = Field(default_factory=list)
    delta: DeltaMetrics | None = None
    heuristic_score: float = 0.0
    trending_score: float = 0.0
    heuristic_bucket: str = "unclassified"
    engagement_velocity_per_hour: float = 0.0
    age_days: float | None = None
    has_affiliate_link: bool = False
    author_replied_self: bool = False
    source_surfaces_seen: list[str] = Field(default_factory=list)
    duplicate_cluster_size: int = 1
    merged_codes: list[str] = Field(default_factory=list)
    content_fingerprint: str | None = None

    @computed_field
    @property
    def published_month(self) -> str | None:
        if self.published_at and len(self.published_at) >= 7:
            return self.published_at[:7]
        return None


class UserAccountSummary(BaseModel):
    """Public Threads profile discovered via user search."""

    id: str
    username: str
    full_name: str | None = None
    biography: str | None = None
    is_verified: bool = False
    is_private: bool = False
    follower_count: int | None = None
    url: str


class TagStats(BaseModel):
    """Threads tag / topic metadata including total and recent thread counts."""

    name: str
    tag_id: str | None = None
    url: str
    total_threads_count: int | None = None
    recent_threads_count: int | None = None


class TrendingTopic(BaseModel):
    """Trending topic chip captured via Playwright or Threads discovery."""

    title: str
    trend_id: str | None = None
    url: str | None = None
    country: str = "VN"
    captured_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    sample_posts_count: int = 0


class AIAnalysisResult(BaseModel):
    """Structured NCKH coding output aligned with HUST NCKH 2026-2027 survey & theories."""

    is_relevant: bool = Field(
        description=(
            "True nếu bài viết liên quan trực tiếp đến sinh viên ĐHBK Hà Nội (HUST), "
            "hoặc là xu hướng Threads nổi bật tại Việt Nam có tác động nhận thức/tâm lý tới sinh viên HUST. "
            "False nếu là Bách Hóa Xanh, Bách Khoa TP.HCM (HCMUT/BKU) không liên quan HUST, hoặc rác/quảng cáo ngoại ngữ."
        )
    )
    hust_scope: Literal[
        "direct_hust",
        "hanoi_student_general",
        "vietnam_viral_trend",
        "noise_unrelated",
    ] = Field(
        description="Phân tầng phạm vi: trực tiếp ĐHBK Hà Nội, sinh viên Hà Nội chung, xu hướng viral Việt Nam, hoặc nhiễu."
    )
    b5_category: B5Category = Field(
        description=(
            "Phân loại khớp chính xác 15 nhóm nội dung B5.1-B5.15 trong Bảng khảo sát NCKH HUST 2026-2027."
        )
    )
    sentiment: Literal[
        "tich_cuc",
        "tieu_cuc",
        "trung_tinh",
        "hon_hop_tranh_cai",
    ] = Field(description="Sắc thái cảm xúc chủ đạo của bài viết và chuỗi bình luận.")
    elm_processing_route: Literal[
        "central_analytical",
        "peripheral_emotional_cues",
        "mixed_processing",
    ] = Field(
        description=(
            "Theo Mô hình ELM/HSM: central_analytical (lập luận có chứng cứ/trải nghiệm rõ), "
            "peripheral_emotional_cues (dựa vào cảm xúc mạnh/lối tắt đám đông/like-repost), hoặc mixed_processing."
        )
    )
    double_decoding_slang: bool = Field(
        description=(
            "True nếu bài hoặc bình luận chứa từ lóng tiêu cực, lối nói mỉa mai, giễu nhại, "
            "châm biếm hoặc thông điệp kép nửa đùa nửa thật (tương ứng câu B7 và mục 1.4.2.2)."
        )
    )
    slang_or_irony_examples: list[str] = Field(
        default_factory=list,
        description="Trích xuất 1-3 cụm từ lóng/mỉa mai/thông điệp kép tiêu biểu trong bài nếu double_decoding_slang=True.",
    )
    cognitive_mechanisms: list[CognitiveMechanism] = Field(
        default_factory=list,
        description=(
            "Các cơ chế tâm lý-thuật toán thể hiện rõ trong bài/bình luận: social_proof_bandwagon, "
            "fomo_comparison, emotional_contagion, echo_chamber_bias, information_overload, "
            "algorithmic_closeness, critical_reflection."
        ),
    )
    awareness_risk_level: int = Field(
        ge=1,
        le=5,
        description="Thang Likert 1-5 đo mức độ rủi ro lệch lạc nhận thức/tâm lý (1: rất tích cực/lành mạnh, 5: rất tiêu cực/FOMO/tin giả/kích động).",
    )
    credibility_flag: Literal[
        "factual_or_experience",
        "personal_opinion",
        "unverified_rumor_or_bait",
        "satire_meme",
        "ai_synthetic_or_deepfake",
    ] = Field(description="Đánh giá mức độ xác thực nguồn tin trong bài.")
    key_narratives: list[str] = Field(
        default_factory=list,
        description="1-3 luận điểm/định kiến/thông điệp chính mà bài viết và các bình luận đang lan truyền.",
    )
    recommended_guidance_angle: str = Field(
        description="Gợi ý giải pháp định hướng nhận thức gắn với ĐH1-ĐH5 (phản biện số, kênh chính thống HUST, Quy chế 2727/QĐ-ĐHBK, Luật ANM)."
    )
    rationale: str = Field(
        description="Lý giải ngắn gọn (1-2 câu tiếng Việt) vì sao phân loại như trên."
    )


class AnalyzedPost(BaseModel):
    """Combined crawled ThreadsPost and AI classification metadata."""

    post: ThreadsPost
    ai: AIAnalysisResult | None = None
    ai_provider: str | None = None
    ai_model: str | None = None
    analyzed_at: str | None = None
    audit_status: Literal["unverified", "agent_verified", "flagged_revision", "rejected_noise"] = "unverified"
    audited_by: str | None = None
    audit_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    audit_notes: str | None = None
    secondary_b5_categories: list[B5Category] = Field(default_factory=list)


class AuditAnomaly(BaseModel):
    """Consistency or provenance issue detected during agent audit QA."""

    post_id: str
    code: str
    severity: Literal["error", "warning"]
    rule: str
    detail: str


class ExtractedComment(BaseModel):
    """Independent comment-level observation tied to a parent ThreadsPost and StudyArm."""

    comment_id: str
    post_id: str
    post_code: str
    post_url: str
    post_author: str
    post_text_snippet: str = ""
    post_b5_category: str = ""
    post_views: int | None = None
    post_likes: int = 0
    post_published_month: str | None = None
    arm: StudyArm = "unassigned"
    commenter_username: str
    commenter_name: str | None = None
    text: str
    like_count: int = 0
    reply_count: int = 0
    published_at: str | None = None
    is_nested_reply: bool = False
    is_author_self_reply: bool = False
    hust_commenter_score: float = 0.0
    hust_commenter_signals: list[str] = Field(default_factory=list)
    has_affiliate_link: bool = False
    content_fingerprint: str | None = None


class CommentAnalysisResult(BaseModel):
    """Structured NCKH coding output for an individual Threads user comment (1 user = 1 observation)."""

    is_valid_opinion: bool = Field(
        description=(
            "True nếu bình luận thể hiện ý kiến, thái độ, trải nghiệm hoặc phản ứng nhận thức có nghĩa bằng tiếng Việt; "
            "False nếu chỉ là spam, tag tên rỗng, bán hàng rác, ký tự vô nghĩa hoặc tiếng nước ngoài."
        )
    )
    is_hust_student_likely: HustLikelihood = Field(
        description=(
            "Khả năng người bình luận là sinh viên/cựu SV ĐHBK Hà Nội (HUST): "
            "high (tự xưng/dấu hiệu HUST rất rõ), medium (bàn luận nội bộ HUST), low (sinh viên chung), non_hust."
        )
    )
    stance_toward_post: CommentStance = Field(
        description=(
            "Thái độ/lập trường của người bình luận đối với bài đăng gốc: "
            "agree_amplify (đồng tình/hùa theo/khuếch đại), disagree_critique (phản biện/nghi ngờ/bóc mẽ), "
            "neutral_info (bổ sung thông tin trung lập/hỏi đáp), satire_joke (cà khịa/mỉa mai/đùa cợt), off_topic_spam."
        )
    )
    sentiment: Literal[
        "tich_cuc",
        "tieu_cuc",
        "trung_tinh",
        "hon_hop_tranh_cai",
    ] = Field(description="Sắc thái cảm xúc của bình luận.")
    elm_processing_route: Literal[
        "central_analytical",
        "peripheral_emotional_cues",
        "mixed_processing",
    ] = Field(
        description=(
            "Tuyến xử lý nhận thức thể hiện trong bình luận theo ELM/HSM: "
            "central_analytical (lập luận/kiểm chứng/dẫn chứng), peripheral_emotional_cues (cảm xúc ngắn/hùa đám đông), mixed_processing."
        )
    )
    double_decoding_slang: bool = Field(
        description="True nếu bình luận sử dụng từ lóng tiêu cực, giễu nhại, mỉa mai, nói ngược hoặc thông điệp kép (câu B7)."
    )
    slang_or_irony_examples: list[str] = Field(
        default_factory=list,
        description="1-2 cụm từ lóng/mỉa mai nguyên văn có thật trong bình luận nếu double_decoding_slang=True.",
    )
    cognitive_mechanisms: list[CognitiveMechanism] = Field(
        default_factory=list,
        description="Các cơ chế tâm lý-nhận thức thể hiện rõ trong bình luận.",
    )
    awareness_risk_level: int = Field(
        ge=1,
        le=5,
        description="Thang Likert 1-5 đo mức rủi ro lệch lạc nhận thức/tâm lý trong bình luận (1: phản biện lành mạnh, 5: hùa tin giả/công kích cực đoan).",
    )
    rationale: str = Field(
        description="Lý giải ngắn gọn (1 câu tiếng Việt) căn cứ mã hóa."
    )


class AnalyzedComment(BaseModel):
    """Combined ExtractedComment and CommentAnalysisResult metadata."""

    comment: ExtractedComment
    ai: CommentAnalysisResult | None = None
    ai_provider: str | None = None
    ai_model: str | None = None
    analyzed_at: str | None = None
    audit_status: Literal["unverified", "agent_verified", "flagged_revision", "rejected_noise"] = "unverified"
    audited_by: str | None = None


class AuditQualityReport(BaseModel):
    """Aggregate QA and inter-rater audit summary across the analyzed corpus."""

    total_input: int
    total_audited: int
    relevant_count: int
    noise_rejected_count: int
    direct_hust_count: int
    hanoi_student_count: int
    vn_viral_count: int
    views_coverage_pct: float
    replies_coverage_pct: float
    double_decoding_count: int
    high_risk_count: int
    affiliate_bait_count: int
    monthly_counts: dict[str, int] = Field(default_factory=dict)
    anomalies: list[AuditAnomaly] = Field(default_factory=list)
    inter_rater_comparison: dict[str, Any] = Field(default_factory=dict)
