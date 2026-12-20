from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import (
    AIAnalysisResult,
    AnalyzedComment,
    AnalyzedPost,
    B5_LABELS_VI,
    CommentAnalysisResult,
    ExtractedComment,
    ThreadsPost,
)

KIRA_BASE_URL = "https://kiraai.vn/api/v1"
NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"
DEFAULT_KIRA_MODEL = "deepseek-v4.1-flash-free"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_NIM_MODEL = "qwen/qwen4-35b-a3b"
KIRA_FALLBACK_MODELS = ("deepseek-v4.1-flash-free", "glm-5.3-flash-free", "deepseek-v4.1-flash")
GEMINI_FALLBACK_MODELS = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-4-hydrogen", "gemini-3.1-flash-lite")

_B5_CODEBOOK_TEXT = "\n".join(f"- {k}: {v}" for k, v in B5_LABELS_VI.items())

_SYSTEM_PROMPT = f"""Bạn là chuyên gia nghiên cứu khoa học (NCKH) truyền thông số và tâm lý nhận thức sinh viên tại Đại học Bách khoa Hà Nội (HUST).
Nhiệm vụ: Mã hóa bài đăng từ mạng xã hội Threads (cùng chuỗi bình luận mẫu nếu có) theo đúng khung lý thuyết và bảng mã của đề tài:
"Thực trạng và giải pháp định hướng nhận thức cho sinh viên Đại học Bách khoa Hà Nội trước thông tin 'được xu hướng' trên mạng xã hội Threads".

15 mã nhóm nội dung B5 khớp với Bảng khảo sát sinh viên HUST:
{_B5_CODEBOOK_TEXT}

Quy tắc mã hóa nghiêm ngặt:
1. PHÂN BIỆT ĐHBK HÀ NỘI (HUST) với BKU/HCMUT (TP.HCM, Quận 10, Thủ Đức, Dĩ An), ĐHBK Đà Nẵng (DUT) và nhiễu từ khóa ("Bách Hóa Xanh"). Nếu chỉ nói về các đối tượng nhiễu đó mà không liên quan sinh viên HUST/Hà Nội -> is_relevant=false, hust_scope="noise_unrelated".
2. Nếu là xu hướng viral chung của giới trẻ/sinh viên Việt Nam trên Threads (flexing, FOMO nghề nghiệp, drama, tin đồn chưa kiểm chứng, AI giả mạo...) -> giữ is_relevant=true với hust_scope="hanoi_student_general" hoặc "vietnam_viral_trend".
3. Xác định tuyến xử lý nhận thức theo ELM/HSM (`elm_processing_route`): `central_analytical` nếu lập luận có dẫn chứng rõ ràng; `peripheral_emotional_cues` nếu dựa vào kích thích cảm xúc, giật gân, lối tắt đám đông (like/repost cao); `mixed_processing` nếu kết hợp cả hai.
4. Nhận diện `double_decoding_slang` (câu B7 & mục 1.4.2.2): đánh dấu True nếu bài hoặc bình luận dùng từ lóng tiêu cực, giễu nhại, mỉa mai, nửa đùa nửa thật cần giải mã kép, và trích đúng 1-3 cụm tiêu biểu vào `slang_or_irony_examples`.
5. Gợi ý giải pháp (`recommended_guidance_angle`) gắn với kỹ năng phản biện số, kênh truyền thông chính thống của Nhà trường/Đoàn-Hội, Quy chế CTSV 2727/QĐ-ĐHBK và Luật An ninh mạng 116/2025/QH15.
6. Luôn trả lời ĐÚNG JSON theo schema yêu cầu, tiếng Việt chuẩn học thuật, ngắn gọn."""

_THINK_TAG_RE = re.compile(r"<think>.*?</think>", re.S)
_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*\})\s*```", re.S)
_AI_SCHEMA_JSON = json.dumps(AIAnalysisResult.model_json_schema(), ensure_ascii=False)
_COMMENT_SCHEMA_JSON = json.dumps(CommentAnalysisResult.model_json_schema(), ensure_ascii=False)

_COMMENT_SYSTEM_PROMPT = """Bạn là chuyên gia nghiên cứu khoa học (NCKH) về truyền thông số và tâm lý nhận thức tại Đại học Bách khoa Hà Nội (HUST).
Nhiệm vụ: Mã hóa MỘT BÌNH LUẬN của một người dùng độc lập trên Threads (1 người bình luận = 1 quan sát nhận thức) kèm ngữ cảnh bài viết gốc.

Quy tắc mã hóa nghiêm ngặt:
1. `is_valid_opinion`: True nếu bình luận thể hiện quan điểm, cảm xúc, trải nghiệm, hỏi đáp hoặc châm biếm có nghĩa bằng tiếng Việt. False nếu là spam bán hàng, chỉ tag tên không nội dung, ký tự rác hoặc tiếng nước ngoài.
2. `is_hust_student_likely`: Đánh giá khả năng người bình luận là sinh viên/cựu SV ĐHBK Hà Nội (`high` nếu tự xưng/nhắc K65-K71, tòa C1/D3-5, Tạ Quang Bửu, KTX BK, SOICT, môn học HUST; `medium` nếu bàn luận như người trong cuộc dưới bài HUST; `low` nếu sinh viên chung; `non_hust` nếu không liên quan HUST).
3. `stance_toward_post`: `agree_amplify` (đồng tình/hùa theo/bồi thêm), `disagree_critique` (phản biện/nghi ngờ/chỉ ra điểm sai), `neutral_info` (chia sẻ thông tin/hỏi đáp trung lập), `satire_joke` (cà khịa/mỉa mai/đùa cợt), `off_topic_spam`.
4. `elm_processing_route`: `central_analytical` (có lý lẽ, trải nghiệm thực tế, kiểm chứng), `peripheral_emotional_cues` (cảm xúc ngắn, hùa đám đông, phán xét vội), `mixed_processing` (kết hợp cả hai).
5. `double_decoding_slang`: True CHỈ khi bình luận thực sự chứa từ lóng tiêu cực, mỉa mai, nói ngược, giễu nhại hoặc ẩn ý kép; trích 1-2 cụm nguyên văn có thật trong bình luận vào `slang_or_irony_examples`.
6. Luôn trả lời ĐÚNG JSON theo schema yêu cầu, tiếng Việt ngắn gọn, chuẩn học thuật."""


def build_comment_prompt(cmt: ExtractedComment) -> str:
    hust_sig = ", ".join(cmt.hust_commenter_signals) if cmt.hust_commenter_signals else "không có"
    return (
        f"Nhánh dữ liệu (arm): {cmt.arm}\n"
        f"Ngữ cảnh bài gốc (@{cmt.post_author}, B5={cmt.post_b5_category or 'chưa gán'}, "
        f"views={cmt.post_views if cmt.post_views is not None else 'N/A'}, likes={cmt.post_likes}):\n"
        f"{cmt.post_text_snippet[:260]}\n\n"
        f"Người bình luận: @{cmt.commenter_username} ({cmt.commenter_name or 'N/A'})\n"
        f"Tương tác bình luận: likes={cmt.like_count}, replies={cmt.reply_count}, nested={cmt.is_nested_reply}\n"
        f"Tín hiệu HUST sơ bộ (heuristic={cmt.hust_commenter_score}): {hust_sig}\n"
        f"Nội dung bình luận:\n{cmt.text[:1000]}"
    ).strip()


def build_post_prompt(post: ThreadsPost) -> str:
    replies_block = ""
    if post.replies_sample:
        lines = [
            f"- @{r.author_username} ({r.like_count} likes): {r.text[:240]}"
            for r in post.replies_sample[:6]
        ]
        replies_block = "\nChuỗi bình luận nổi bật dưới bài (level-2 distribution surface):\n" + "\n".join(lines)

    delta_line = ""
    if post.delta and post.delta.snapshots_count >= 2:
        delta_line = (
            f"\nBiến động longitudinal ({post.delta.snapshots_count} snapshots / {post.delta.hours_elapsed}h): "
            f"+{post.delta.delta_likes} likes, +{post.delta.delta_replies} replies, "
            f"+{post.delta.delta_reposts} reposts ({post.delta.delta_virality_per_hour}/h)"
        )

    link_line = (
        f"\nLink đính kèm: {post.link_preview.domain or ''} — {post.link_preview.title or post.link_preview.url}"
        if post.link_preview
        else ""
    )

    return (
        f"Nguồn thu thập: {post.source_surface} (query={post.source_query})\n"
        f"Định dạng nội dung: media_type={post.media_type}, carousel_count={post.carousel_count}, "
        f"ai_detection_method={post.ai_detection_method or 'none'}\n"
        f"Tác giả: @{post.author_username} ({post.author_name or 'N/A'}, verified={post.author_verified})\n"
        f"Thời gian đăng: {post.published_at or 'N/A'} (age_days={post.age_days})\n"
        f"Chỉ số tương tác: views={post.metrics.view_count if post.metrics.view_count is not None else 'ẩn/N/A'}, "
        f"likes={post.metrics.like_count}, replies={post.metrics.reply_count}, "
        f"reposts={post.metrics.repost_count}, quotes={post.metrics.quote_count}, "
        f"shares={post.metrics.share_count if post.metrics.share_count is not None else 'ẩn/N/A'}, "
        f"controversy_ratio={post.metrics.controversy_ratio}, velocity_per_hour={post.engagement_velocity_per_hour}"
        f"{delta_line}\n"
        f"Topic tag: {post.topic_tag or 'Không có'}{link_line}\n"
        f"Nội dung bài đăng:\n{post.text[:1500]}\n"
        f"{f'Bài trích dẫn kèm theo: {post.quoted_text[:500]}' if post.quoted_text else ''}"
        f"{replies_block}"
    ).strip()


def extract_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = _THINK_TAG_RE.sub("", raw_text or "").strip()
    fence = _JSON_FENCE_RE.search(cleaned)
    if fence:
        cleaned = fence.group(1).strip()
    else:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return json.loads(cleaned)


def _is_fatal_auth_or_balance_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        tok in msg
        for tok in ("401", "402", "insufficient", "wallet balance", "invalid_token", "unauthorized", "top up")
    )


class AICache:
    """Thread-safe SQLite cache keyed by (post_id, provider, model) for V2 B5/ELM coding."""

    def __init__(self, db_path: Path = Path("cache/ai_cache.sqlite")) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.execute("PRAGMA temp_store=MEMORY")
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_results_v2 (
                post_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                result_json TEXT NOT NULL,
                analyzed_at TEXT NOT NULL,
                PRIMARY KEY (post_id, provider, model)
            )
            """
        )
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS ai_comment_results_v6 (
                comment_id TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT NOT NULL,
                result_json TEXT NOT NULL,
                analyzed_at TEXT NOT NULL,
                PRIMARY KEY (comment_id, provider, model)
            )
            """
        )
        self._conn.commit()

    def get_comment(self, comment_id: str, provider: str, model: str) -> tuple[CommentAnalysisResult, str] | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT result_json, analyzed_at FROM ai_comment_results_v6 WHERE comment_id=? AND provider=? AND model=?",
                (comment_id, provider, model),
            )
            row = cur.fetchone()
        if not row:
            return None
        return CommentAnalysisResult.model_validate_json(row[0]), row[1]

    def put_comment(
        self, comment_id: str, provider: str, model: str, result: CommentAnalysisResult, analyzed_at: str
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO ai_comment_results_v6 (comment_id, provider, model, result_json, analyzed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (comment_id, provider, model, result.model_dump_json(), analyzed_at),
            )
            self._conn.commit()

    def get(self, post_id: str, provider: str, model: str) -> tuple[AIAnalysisResult, str] | None:
        with self._lock:
            cur = self._conn.execute(
                "SELECT result_json, analyzed_at FROM ai_results_v2 WHERE post_id=? AND provider=? AND model=?",
                (post_id, provider, model),
            )
            row = cur.fetchone()
        if not row:
            return None
        return AIAnalysisResult.model_validate_json(row[0]), row[1]

    def get_first_matching(
        self,
        post_id: str,
        targets: list[tuple[str, str]],
    ) -> tuple[str, str, AIAnalysisResult, str] | None:
        if not targets:
            return None
        with self._lock:
            rows = self._conn.execute(
                "SELECT provider, model, result_json, analyzed_at FROM ai_results_v2 WHERE post_id=?",
                (post_id,),
            ).fetchall()
        if not rows:
            return None
        by_key = {(prov, mod): (res_json, analyzed_at) for prov, mod, res_json, analyzed_at in rows}
        for prov, mod in targets:
            hit = by_key.get((prov, mod))
            if hit is not None:
                return prov, mod, AIAnalysisResult.model_validate_json(hit[0]), hit[1]
        return None

    def put(self, post_id: str, provider: str, model: str, result: AIAnalysisResult, analyzed_at: str) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO ai_results_v2 (post_id, provider, model, result_json, analyzed_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (post_id, provider, model, result.model_dump_json(), analyzed_at),
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()


def list_gemini_models(api_key: str | None = None) -> list[str]:
    key = api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        raise ValueError("Thiếu GEMINI_API_KEY. Hãy đặt vào .env hoặc truyền --api-key.")
    from google import genai

    client = genai.Client(api_key=key)
    names: list[str] = []
    for model in client.models.list():
        name = getattr(model, "name", None)
        if name:
            names.append(name.removeprefix("models/"))
    return sorted(names)


def _list_openai_models(base_url: str, api_key: str | None) -> list[str]:
    headers = {"User-Agent": "threads-hust-crawler/2.0"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(f"{base_url.rstrip('/')}/models", headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    return sorted(m["id"] for m in payload.get("data", []) if isinstance(m, dict) and m.get("id"))


def list_kira_models(api_key: str | None = None, base_url: str | None = None) -> list[str]:
    return _list_openai_models(
        base_url or os.getenv("KIRA_BASE_URL") or KIRA_BASE_URL,
        api_key or os.getenv("KIRA_API_KEY"),
    )


def list_nim_models(api_key: str | None = None) -> list[str]:
    return _list_openai_models(NVIDIA_BASE_URL, api_key or os.getenv("NVIDIA_API_KEY"))


class DualLLMAnalyzer:
    """Unified semantic classifier and NCKH synthesizer supporting Kira AI, Gemini, NVIDIA NIM, and auto-failover."""

    def __init__(
        self,
        *,
        provider: str = "auto",
        model: str | None = None,
        api_key: str | None = None,
        rpm_limit: int | None = None,
        cache_path: Path = Path("cache/ai_cache.sqlite"),
    ) -> None:
        self.provider = provider.lower().strip()
        if self.provider not in ("auto", "kira", "gemini", "nim"):
            raise ValueError(f"Unsupported provider {provider!r}. Use 'auto', 'kira', 'gemini', or 'nim'.")

        self._kira_client = None
        self._gemini_client = None
        self._nim_client = None
        self.kira_key = (api_key if self.provider == "kira" else None) or os.getenv("KIRA_API_KEY") or ""
        self.kira_base_url = (os.getenv("KIRA_BASE_URL") or KIRA_BASE_URL).rstrip("/")
        self.gemini_key = (api_key if self.provider == "gemini" else None) or os.getenv("GEMINI_API_KEY") or ""
        self.nim_key = (api_key if self.provider == "nim" else None) or os.getenv("NVIDIA_API_KEY") or ""

        self.kira_model = (model if self.provider == "kira" else None) or os.getenv("KIRA_MODEL") or DEFAULT_KIRA_MODEL
        self.gemini_model = (model if self.provider == "gemini" else None) or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        self.nim_model = (model if self.provider == "nim" else None) or os.getenv("NVIDIA_MODEL") or DEFAULT_NIM_MODEL

        if self.provider == "kira":
            if not self.kira_key:
                raise ValueError("Thiếu KIRA_API_KEY (kira_...). Hãy thiết lập trong .env hoặc --api-key.")
            self.model = self.kira_model
            self.rpm_limit = rpm_limit if rpm_limit is not None else 32
            self._init_kira()
        elif self.provider == "gemini":
            if not self.gemini_key:
                raise ValueError("Thiếu GEMINI_API_KEY. Hãy thiết lập trong .env hoặc --api-key.")
            self.model = self.gemini_model
            self.rpm_limit = rpm_limit if rpm_limit is not None else 14
            self._init_gemini()
        elif self.provider == "nim":
            if not self.nim_key:
                raise ValueError("Thiếu NVIDIA_API_KEY (nvapi-...). Hãy thiết lập trong .env hoặc --api-key.")
            self.model = self.nim_model
            self.rpm_limit = rpm_limit if rpm_limit is not None else 32
            self._init_nim()
        else:
            if not self.kira_key and not self.gemini_key and not self.nim_key:
                raise ValueError("Chế độ auto cần ít nhất KIRA_API_KEY, GEMINI_API_KEY hoặc NVIDIA_API_KEY trong .env.")
            if self.kira_key:
                self._init_kira()
            if self.gemini_key:
                self._init_gemini()
            if self.nim_key:
                self._init_nim()
            self.model = self.kira_model if self.kira_key else (self.gemini_model if self.gemini_key else self.nim_model)
            self.rpm_limit = rpm_limit if rpm_limit is not None else 30

        self.cache = AICache(cache_path)
        self._pace_lock = threading.Lock()
        self._last_call_by_provider: dict[str, float] = {}
        self._kira_cooldown_until = 0.0
        self._gemini_cooldown_until = 0.0

    def _init_kira(self) -> None:
        if self._kira_client is None and self.kira_key:
            from openai import OpenAI

            self._kira_client = OpenAI(base_url=self.kira_base_url, api_key=self.kira_key, timeout=90.0)

    def _init_gemini(self) -> None:
        if self._gemini_client is None and self.gemini_key:
            from google import genai

            self._gemini_client = genai.Client(api_key=self.gemini_key, http_options={"timeout": 45000})

    def _init_nim(self) -> None:
        if self._nim_client is None and self.nim_key:
            from openai import OpenAI

            self._nim_client = OpenAI(base_url=NVIDIA_BASE_URL, api_key=self.nim_key, timeout=45.0)

    def _pace(self, provider_key: str = "default") -> None:
        if self.rpm_limit <= 0:
            return
        min_interval = 60.0 / self.rpm_limit
        with self._pace_lock:
            now = time.monotonic()
            last_ts = self._last_call_by_provider.get(provider_key, 0.0)
            wait_for = max(last_ts + min_interval - now, 0.0)
            self._last_call_by_provider[provider_key] = max(now, last_ts + min_interval)
        if wait_for > 0:
            time.sleep(wait_for)

    def _classify_gemini(self, prompt: str, model_name: str | None = None) -> AIAnalysisResult:
        from google.genai import types

        assert self._gemini_client is not None
        response = self._gemini_client.models.generate_content(
            model=model_name or self.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=AIAnalysisResult,
                temperature=0.1,
            ),
        )
        if getattr(response, "parsed", None) is not None:
            parsed = response.parsed
            if isinstance(parsed, AIAnalysisResult):
                return parsed
            return AIAnalysisResult.model_validate(parsed)
        return AIAnalysisResult.model_validate(extract_json_object(response.text or ""))

    def _classify_openai_compatible(self, client: Any, target_model: str, prompt: str) -> AIAnalysisResult:
        full_user_prompt = (
            f"{prompt}\n\n"
            "Hãy trả về DUY NHẤT một JSON object hợp lệ (không markdown, không giải thích ngoài JSON) "
            f"tuân thủ đúng JSON Schema sau:\n{_AI_SCHEMA_JSON}"
        )
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": full_user_prompt},
        ]
        try:
            completion = client.chat.completions.create(
                model=target_model,
                messages=messages,
                temperature=0.1,
                max_tokens=4096,
                response_format={"type": "json_object"},
            )
        except Exception as exc:
            if _is_fatal_auth_or_balance_error(exc):
                raise
            completion = client.chat.completions.create(
                model=target_model,
                messages=messages,
                temperature=0.1,
                max_tokens=4096,
            )
        raw_content = completion.choices[0].message.content or ""
        return AIAnalysisResult.model_validate(extract_json_object(raw_content))

    def _classify_nim(self, prompt: str, model_name: str | None = None) -> AIAnalysisResult:
        assert self._nim_client is not None
        return self._classify_openai_compatible(self._nim_client, model_name or self.nim_model, prompt)

    def _classify_kira(self, prompt: str, model_name: str | None = None) -> AIAnalysisResult:
        assert self._kira_client is not None
        return self._classify_openai_compatible(self._kira_client, model_name or self.kira_model, prompt)

    def _save_and_wrap(self, post: ThreadsPost, provider: str, model: str, result: AIAnalysisResult) -> AnalyzedPost:
        now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
        self.cache.put(post.id, provider, model, result, now_iso)
        return AnalyzedPost(
            post=post,
            ai=result,
            ai_provider=provider,
            ai_model=model,
            analyzed_at=now_iso,
        )

    def classify_post(self, post: ThreadsPost, *, retries: int = 3) -> AnalyzedPost:
        cache_targets: list[tuple[str, str]] = []
        if self.provider in ("kira", "auto") and self.kira_key:
            for k_mod in dict.fromkeys([self.kira_model, *KIRA_FALLBACK_MODELS]):
                cache_targets.append(("kira", k_mod))
        if self.provider in ("gemini", "auto") and self.gemini_key:
            for g_mod in dict.fromkeys([self.gemini_model, *GEMINI_FALLBACK_MODELS]):
                cache_targets.append(("gemini", g_mod))
        if self.provider in ("nim", "auto") and self.nim_key:
            cache_targets.append(("nim", self.nim_model))

        hit = self.cache.get_first_matching(post.id, cache_targets)
        if hit is not None:
            prov, mod, result, analyzed_at = hit
            return AnalyzedPost(
                post=post,
                ai=result,
                ai_provider=prov,
                ai_model=mod,
                analyzed_at=analyzed_at,
            )

        prompt = build_post_prompt(post)
        last_err: Exception | None = None
        for attempt in range(1, retries + 1):
            if self.provider == "kira":
                self._pace("kira")
                for k_mod in dict.fromkeys([self.kira_model, *KIRA_FALLBACK_MODELS]):
                    try:
                        return self._save_and_wrap(post, "kira", k_mod, self._classify_kira(prompt, model_name=k_mod))
                    except Exception as exc:
                        last_err = exc
                        if _is_fatal_auth_or_balance_error(exc):
                            raise RuntimeError(f"LLM classification failed for post {post.id}: {exc}") from exc
                time.sleep(min(2 * attempt, 8))
            elif self.provider == "gemini":
                self._pace("gemini")
                try:
                    return self._save_and_wrap(post, "gemini", self.gemini_model, self._classify_gemini(prompt))
                except Exception as exc:
                    last_err = exc
                    time.sleep(min(2 * attempt, 10))
            elif self.provider == "nim":
                self._pace("nim")
                try:
                    return self._save_and_wrap(post, "nim", self.nim_model, self._classify_nim(prompt))
                except Exception as exc:
                    last_err = exc
                    time.sleep(min(2 * attempt, 10))
            else:
                if self._kira_client is not None and time.monotonic() >= self._kira_cooldown_until:
                    self._pace("kira")
                    fatal_kira = False
                    for k_mod in dict.fromkeys([self.kira_model, *KIRA_FALLBACK_MODELS]):
                        try:
                            return self._save_and_wrap(post, "kira", k_mod, self._classify_kira(prompt, model_name=k_mod))
                        except Exception as exc:
                            last_err = exc
                            if _is_fatal_auth_or_balance_error(exc):
                                fatal_kira = True
                                break
                    if self._gemini_client is not None or self._nim_client is not None:
                        self._kira_cooldown_until = time.monotonic() + (3600.0 if fatal_kira else 90.0)
                if self._gemini_client is not None and time.monotonic() >= self._gemini_cooldown_until:
                    self._pace("gemini")
                    for g_mod in dict.fromkeys([self.gemini_model, *GEMINI_FALLBACK_MODELS]):
                        try:
                            return self._save_and_wrap(post, "gemini", g_mod, self._classify_gemini(prompt, model_name=g_mod))
                        except Exception as exc:
                            last_err = exc
                    if self._nim_client is not None:
                        self._gemini_cooldown_until = time.monotonic() + 90.0
                if self._nim_client is not None:
                    self._pace("nim")
                    try:
                        return self._save_and_wrap(post, "nim", self.nim_model, self._classify_nim(prompt, model_name=self.nim_model))
                    except Exception as exc:
                        last_err = exc
                time.sleep(min(2 * attempt, 8))

        raise RuntimeError(f"LLM classification failed for post {post.id}: {last_err}")

    def analyze_batch(
        self,
        posts: list[ThreadsPost],
        *,
        max_items: int | None = None,
        skip_errors: bool = True,
        workers: int = 1,
        progress_cb: Any = None,
    ) -> list[AnalyzedPost]:
        target = posts[:max_items] if max_items else posts
        total = len(target)
        if total == 0:
            return []

        if workers <= 1:
            results: list[AnalyzedPost] = []
            for idx, post in enumerate(target, start=1):
                try:
                    res = self.classify_post(post)
                except Exception:
                    if not skip_errors:
                        raise
                    res = AnalyzedPost(post=post, ai=None)
                results.append(res)
                if progress_cb is not None:
                    progress_cb(idx, total, res)
            return results

        ordered: list[AnalyzedPost | None] = [None] * total
        completed = 0

        def _work(item: tuple[int, ThreadsPost]) -> tuple[int, AnalyzedPost]:
            pos, p = item
            try:
                return pos, self.classify_post(p)
            except Exception:
                if not skip_errors:
                    raise
                return pos, AnalyzedPost(post=p, ai=None)

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [pool.submit(_work, (idx, p)) for idx, p in enumerate(target)]
            for fut in as_completed(futures):
                pos, res = fut.result()
                ordered[pos] = res
                completed += 1
                if progress_cb is not None:
                    progress_cb(completed, total, res)

        return [item for item in ordered if item is not None]

    def generate_nckh_synthesis(self, analyzed_posts: list[AnalyzedPost]) -> str:
        """Synthesize filtered statistics into academic sections for NCKH 2026-2027."""
        relevant = [ap for ap in analyzed_posts if ap.ai and ap.ai.is_relevant]
        if not relevant:
            relevant = [ap for ap in analyzed_posts if ap.ai is not None]

        sample_lines: list[str] = []
        for idx, ap in enumerate(relevant[:32], start=1):
            assert ap.ai is not None
            p = ap.post
            sample_lines.append(
                f"[{idx}] ({ap.ai.hust_scope} | {ap.ai.b5_category} | ELM={ap.ai.elm_processing_route} | "
                f"slang={ap.ai.double_decoding_slang} | risk={ap.ai.awareness_risk_level}/5 | "
                f"media={p.media_type} | age_days={p.age_days} | "
                f"like={p.metrics.like_count}, cmt={p.metrics.reply_count}, repost={p.metrics.repost_count}, "
                f"quote={p.metrics.quote_count}, share={p.metrics.share_count}) "
                f"@{p.author_username}: {p.text[:220]!r} | Narratives={ap.ai.key_narratives}"
            )

        synthesis_prompt = (
            "Dựa trên tập dữ liệu thực nghiệm đã mã hóa từ Threads dưới đây, hãy viết bản tổng hợp học thuật "
            "bổ sung trực tiếp cho đề tài 'NCKH 2026-2027' của ĐHBK Hà Nội (đã có 511 phiếu khảo sát sinh viên HUST).\n"
            "Cấu trúc bắt buộc (tiếng Việt chuẩn học thuật, chỉ dùng số liệu và dẫn chứng có thật trong danh sách):\n"
            "1. Đối chiếu phân bố 15 nhóm nội dung B5.1–B5.15 thực tế trên Threads với bối cảnh tiếp nhận của sinh viên HUST (phục vụ Mục 2.2 & Mục 2.4)\n"
            "2. Phân tích cơ chế thuật toán & giải mã kép: tuyến ELM (central vs peripheral), tỷ lệ bài có từ lóng/giễu nhại (`double_decoding_slang`), và hiệu quả tương tác theo định dạng (`carousel` vs `text`)\n"
            "3. Xu hướng thông tin Threads hiện nay & rủi ro nhận thức (FOMO, tin chưa kiểm chứng, phân cực bình luận level-2)\n"
            "4. Hàm ý cho Chương 3: Mô hình & Giải pháp định hướng nhận thức gắn với Quy chế CTSV 2727/QĐ-ĐHBK và Luật An ninh mạng 116/2025/QH15\n\n"
            f"Tổng số bài phân tích liên quan: {len(relevant)} / {len(analyzed_posts)}\n"
            "Dữ liệu mẫu tiêu biểu:\n" + "\n".join(sample_lines)
        )

        self._pace()
        if self.provider == "kira" or (self.provider == "auto" and self._kira_client is not None):
            try:
                completion = self._kira_client.chat.completions.create(
                    model=self.kira_model,
                    messages=[
                        {
                            "role": "system",
                            "content": "Bạn là chuyên gia NCKH về truyền thông số và nhận thức sinh viên tại ĐHBK Hà Nội.",
                        },
                        {"role": "user", "content": synthesis_prompt},
                    ],
                    temperature=0.3,
                    max_tokens=2600,
                )
                text = _THINK_TAG_RE.sub("", completion.choices[0].message.content or "").strip()
                if text:
                    return text
            except Exception:
                if self.provider == "kira" or (self._gemini_client is None and self._nim_client is None):
                    raise

        if self.provider == "gemini" or (self.provider == "auto" and self._gemini_client is not None):
            try:
                resp = self._gemini_client.models.generate_content(
                    model=self.gemini_model,
                    contents=synthesis_prompt,
                )
                if resp.text:
                    return resp.text
            except Exception:
                if self.provider == "gemini" or self._nim_client is None:
                    raise

        assert self._nim_client is not None
        completion = self._nim_client.chat.completions.create(
            model=self.nim_model,
            messages=[
                {
                    "role": "system",
                    "content": "Bạn là chuyên gia NCKH về truyền thông số và nhận thức sinh viên tại ĐHBK Hà Nội.",
                },
                {"role": "user", "content": synthesis_prompt},
            ],
            temperature=0.3,
            max_tokens=2600,
        )
        return _THINK_TAG_RE.sub("", completion.choices[0].message.content or "").strip()

    def _classify_comment_gemini(self, prompt: str, model_name: str | None = None) -> CommentAnalysisResult:
        from google.genai import types

        assert self._gemini_client is not None
        response = self._gemini_client.models.generate_content(
            model=model_name or self.gemini_model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=_COMMENT_SYSTEM_PROMPT,
                response_mime_type="application/json",
                response_schema=CommentAnalysisResult,
                temperature=0.1,
            ),
        )
        if getattr(response, "parsed", None) is not None:
            parsed = response.parsed
            if isinstance(parsed, CommentAnalysisResult):
                return parsed
            return CommentAnalysisResult.model_validate(parsed)
        return CommentAnalysisResult.model_validate(extract_json_object(response.text or ""))

    def _classify_comment_openai(self, client: Any, target_model: str, prompt: str) -> CommentAnalysisResult:
        full_user_prompt = (
            f"{prompt}\n\n"
            "Trả về DUY NHẤT một JSON object hợp lệ (không markdown, không giải thích) theo schema:\n"
            f"{_COMMENT_SCHEMA_JSON}"
        )
        messages = [
            {"role": "system", "content": _COMMENT_SYSTEM_PROMPT},
            {"role": "user", "content": full_user_prompt},
        ]
        try:
            completion = client.chat.completions.create(
                model=target_model,
                messages=messages,
                temperature=0.1,
                max_tokens=2048,
                response_format={"type": "json_object"},
            )
        except Exception:
            completion = client.chat.completions.create(
                model=target_model,
                messages=messages,
                temperature=0.1,
                max_tokens=2048,
            )
        content = completion.choices[0].message.content or ""
        return CommentAnalysisResult.model_validate(extract_json_object(content))

    def classify_comment(self, comment: ExtractedComment, *, max_retries: int = 3) -> AnalyzedComment:
        """Classify a single ExtractedComment with SQLite caching and provider failover."""
        targets = self._candidate_targets()
        for prov, mod in targets:
            cached = self.cache.get_comment(comment.comment_id, prov, mod)
            if cached is not None:
                res, ts = cached
                return AnalyzedComment(
                    comment=comment,
                    ai=res,
                    ai_provider=prov,
                    ai_model=mod,
                    analyzed_at=ts,
                )

        prompt = build_comment_prompt(comment)
        last_err: Exception | None = None

        def _wrap(prov: str, mod: str, res: CommentAnalysisResult) -> AnalyzedComment:
            now_iso = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            self.cache.put_comment(comment.comment_id, prov, mod, res, now_iso)
            return AnalyzedComment(
                comment=comment,
                ai=res,
                ai_provider=prov,
                ai_model=mod,
                analyzed_at=now_iso,
            )

        for attempt in range(1, max_retries + 1):
            for prov, mod in targets:
                try:
                    self._pace(prov)
                    if prov == "gemini" and self._gemini_client is not None:
                        return _wrap(prov, mod, self._classify_comment_gemini(prompt, model_name=mod))
                    if prov == "kira" and self._kira_client is not None:
                        return _wrap(prov, mod, self._classify_comment_openai(self._kira_client, mod, prompt))
                    if prov == "nim" and self._nim_client is not None:
                        return _wrap(prov, mod, self._classify_comment_openai(self._nim_client, mod, prompt))
                except Exception as exc:
                    last_err = exc
                    if _is_fatal_auth_or_balance_error(exc):
                        continue
            time.sleep(min(1.5 * attempt, 6.0))

        raise RuntimeError(f"Comment classification failed for {comment.comment_id}: {last_err}")

    def analyze_comments_batch(
        self,
        comments: list[ExtractedComment],
        *,
        max_items: int | None = None,
        skip_errors: bool = True,
        workers: int = 4,
        progress_cb: Any = None,
    ) -> list[AnalyzedComment]:
        target = comments[:max_items] if max_items else comments
        total = len(target)
        if total == 0:
            return []

        ordered: list[AnalyzedComment | None] = [None] * total
        completed = 0

        def _work(item: tuple[int, ExtractedComment]) -> tuple[int, AnalyzedComment]:
            pos, c = item
            try:
                return pos, self.classify_comment(c)
            except Exception:
                if not skip_errors:
                    raise
                return pos, AnalyzedComment(comment=c, ai=None)

        if workers <= 1:
            for idx, c in enumerate(target):
                pos, res = _work((idx, c))
                ordered[pos] = res
                completed += 1
                if progress_cb is not None:
                    progress_cb(completed, total, res)
        else:
            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                futures = [pool.submit(_work, (idx, c)) for idx, c in enumerate(target)]
                for fut in as_completed(futures):
                    pos, res = fut.result()
                    ordered[pos] = res
                    completed += 1
                    if progress_cb is not None:
                        progress_cb(completed, total, res)

        return [item for item in ordered if item is not None]

    def close(self) -> None:
        self.cache.close()
