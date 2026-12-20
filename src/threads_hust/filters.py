from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Iterable

from .models import AnalyzedPost, ExtractedComment, StudyArm, ThreadsPost, UserAccountSummary
from .parser import _AFFILIATE_RE, compute_age_days, compute_velocity, refresh_post_behavioral_flags
from .resilience import SimHashIndex, compute_simhash64

DEFAULT_HUST_QUERIES: list[str] = [
    "Bách khoa Hà Nội",
    "Đại học Bách khoa Hà Nội",
    "Bách khoa",
    "bachkhoa",
    "HUST",
    "svbk",
    "sinh viên Bách khoa",
    "trai bách khoa",
]

DEFAULT_HUST_TAGS: list[str] = [
    "Bách khoa",
    "bachkhoa",
    "Bách khoa Hà Nội",
    "HUST",
    "svbk",
]

DEFAULT_TREND_STUDENT_QUERIES: list[str] = [
    "sinh viên Hà Nội",
    "sinh viên",
    "đại học",
    "áp lực đồng trang lứa",
    "FOMO",
    "bóc phốt",
    "tin giả",
    "chữa lành",
    "tâm lý",
    "học bổng",
    "thực tập",
    "tuyển dụng",
    "flex",
    "flexing",
    "lương",
    "ngành IT",
    "review đại học",
    "threads city",
    "confession",
]

DEFAULT_TREND_TAGS: list[str] = [
    "fomo",
    "sinhvien",
]

DEFAULT_USER_SEARCH_QUERIES: list[str] = [
    "Bách khoa Hà Nội",
    "sinh viên bách khoa",
    "Bách khoa",
    "HUST",
    "svbk",
]

DEFAULT_WEB_DORK_QUERIES: list[str] = [
    '"Bách khoa Hà Nội"',
    '"Đại học Bách khoa Hà Nội"',
    '"gái Bách khoa"',
    '"Tạ Quang Bửu" "Bách khoa"',
    '"HUST" "sinh viên"',
]

EXTENDED_6M_HUST_QUERIES: list[str] = [
    *DEFAULT_HUST_QUERIES,
    "K70 Bách khoa",
    "K69 Bách khoa",
    "K71 Bách khoa",
    "tuyển sinh Bách khoa",
    "xét tuyển tài năng HUST",
    "đánh giá tư duy HUST",
    "TSA Bách khoa",
    "KTX Bách khoa",
    "SOICT",
    "Tạ Quang Bửu",
    "cổng Parabol",
    "đồ án Bách khoa",
    "học phí Bách khoa",
    "học bổng Bách khoa",
    "HUST confession",
    "giảng viên Bách khoa",
    "gái Bách khoa",
    "Đại Cồ Việt",
]

EXTENDED_6M_NCKH_QUERIES: list[str] = [
    *DEFAULT_TREND_STUDENT_QUERIES,
    "tarot sinh viên",
    "tử vi threads",
    "tin đồn đại học",
    "deepfake",
    "AI tạo ảnh",
    "review giảng viên",
    "review KTX",
    "đoàn thanh niên HUST",
    "CLB Bách khoa",
    "lừa đảo sinh viên",
    "shopee affiliate",
    "thất nghiệp sinh viên",
    "peer pressure",
    "tâm lý sinh viên",
    "bài viết AI",
]

EXTENDED_6M_TAGS: list[str] = [
    "HUST",
    "bachkhoa",
    "Bách khoa",
    "Bách khoa Hà Nội",
    "svbk",
    "sinhvien",
    "fomo",
    "threadscity",
    "daihoc",
    "tuyendung",
    "chualanh",
    "review",
    "confession",
    "tarot",
]

EXTENDED_6M_WEB_DORKS: list[str] = [
    *DEFAULT_WEB_DORK_QUERIES,
    '"Bách khoa Hà Nội" 2026',
    '"HUST" "sinh viên" 2026',
    '"KTX Bách khoa"',
    '"SOICT" "HUST"',
    '"trai Bách khoa"',
    '"Đại Cồ Việt" "Bách khoa"',
]

# Arm 2: Neutral Vietnamese Threads General Community Benchmark queries (NO HUST bias!)
COMMUNITY_VN_QUERIES: list[str] = [
    "threads city",
    "xu hướng threads",
    "áp lực cuộc sống",
    "FOMO",
    "flexing",
    "bóc phốt",
    "drama",
    "chữa lành",
    "tâm lý",
    "chuyện công sở",
    "lương tháng",
    "tài chính cá nhân",
    "tuyển dụng",
    "thất nghiệp",
    "công nghệ AI",
    "deepfake",
    "ảnh AI",
    "tin đồn",
    "tin giả",
    "thời sự",
    "xã hội",
    "meme hài",
    "giải trí",
    "review quán ăn",
    "review phim",
    "tarot",
    "tử vi",
    "cung hoàng đạo",
    "shopee affiliate",
    "chuyện tình cảm",
    "áp lực đồng trang lứa",
    "giới trẻ Việt Nam",
]

COMMUNITY_VN_TAGS: list[str] = [
    "threadscity",
    "vietnam",
    "fomo",
    "chualanh",
    "meme",
    "review",
    "tamsu",
    "congso",
    "taichinh",
    "tarot",
    "ai",
    "drama",
    "tuyendung",
    "hanoi",
    "saigon",
]

COMMUNITY_VN_WEB_DORKS: list[str] = [
    '"threads city" việt nam 2026',
    '"bóc phốt" threads 2026',
    '"chữa lành" threads 2026',
    '"flex" lương threads 2026',
    '"fomo" threads việt nam',
]

_HUST_COMMENTER_STRONG_RE = re.compile(
    r"\b(hust|huster|husters|ehust|svbk|svbkhn|bker|bkers|soict|seee|sami|sbft|smse|sme|"
    r"đhbk\s*hà\s*nội|đhbkhn|bách\s*khoa\s*(?:hn|hà\s*nội)|đại\s*học\s*bách\s*khoa\s*hà\s*nội|"
    r"tạ\s*quang\s*bửu|cổng\s*parabol|parabol|trần\s*đại\s*nghĩa|đại\s*cồ\s*việt|"
    r"ktx\s*bách\s*khoa|nhà\s*b[1-9]|nhà\s*b10|tòa\s*(?:c[1-9]|d[3579]|d3-5|b1)|"
    r"giảng\s*đường\s*(?:c[1-9]|d[3579]|d3-5)|nhà\s*xe\s*b1|thư\s*viện\s*tạ\s*quang\s*bửu|"
    r"trường\s*bk|dân\s*bk|trai\s*bk|gái\s*bk|sv\s*bk|k6[5-9]\s*(?:bk|hust)|k7[0-1]\s*(?:bk|hust))\b",
    re.I,
)

_HUST_COMMENTER_MEDIUM_RE = re.compile(
    r"\b(k6[5-9]|k7[0-1]|giải\s*tích\s*[123]|đại\s*số|vật\s*lý\s*đại\s*cương|đồ\s*án|"
    r"cảnh\s*cáo\s*học\s*vụ|cpa|gpa|đrl|điểm\s*rèn\s*luyện|xttn|tsa|đgtd|học\s*lại|"
    r"trường\s*mình|trường\s*tao|trường\s*t|bên\s*bk|học\s*bk|vào\s*bk|đậu\s*bk|đỗ\s*bk|"
    r"thầy\s*cô\s*bk|bách\s*khoa)\b",
    re.I,
)

_COMMENT_SPAM_RE = re.compile(
    r"(inbox\s*zalo|ib\s*zalo|lh\s*zalo|sẵn\s*ship|nhà\s*cái|nổ\s*hũ|cược\s*bóng|"
    r"link\s*bio\s*mua\s*ngay|tuyển\s*ctv\s*lương|vay\s*tiền\s*nhanh)",
    re.I,
)

_VIETNAMESE_UNIQUE_RE = re.compile(
    r"[ăâđêơưằắặẳẵầấậẩẫềếệểễồốộổỗờớợởỡừứựửữạảãẹẻẽịỉĩọỏõụủũỳýỵỷỹ"
    r"ĂÂĐÊƠƯẰẮẶẲẴẦẤẬẨẪỀẾỆỂỄỒỐỘỔỖỜỚỢỞỠỪỨỰỬỮẠẢÃẸẺẼỊỈĨỌỎÕỤỦŨỲÝỴỶỸ]"
)

_VIETNAMESE_WORDS_RE = re.compile(
    r"\b(của|không|người|mình|những|được|trong|với|này|cũng|nhiều|làm|thì|bạn|"
    r"sinh\s*viên|đại\s*học|trường|bách\s*khoa|hà\s*nội|việt\s*nam|mọi\s*người|cảm\s*ơn|"
    r"thực\s*tập|học\s*bổng|tuyển\s*dụng|bóc\s*phốt|chữa\s*lành|áp\s*lực|lương|đi\s*học|"
    r"ra\s*trường|giảng\s*viên|thầy|cô|ký\s*túc\s*xá|kí\s*túc\s*xá|ktx|mày|tao|tui|"
    r"đang|nhưng|nếu|phải|vẫn|rồi|luôn|quá|lắm|thật|chứ|chưa|đã|vậy|nên|bài|học|lớp)\b",
    re.I,
)

_VIETNAMESE_ASCII_STUDENT_RE = re.compile(
    r"\b(hust|huster|husters|bach\s*khoa|bachkhoa|svbk|svbkhn|ta\s*quang\s*buu|"
    r"sinh\s*vien|ha\s*noi|trai\s*bk|gai\s*bk|chay\s*deadline|hoc\s*bong)\b",
    re.I,
)

_HUST_TYPO_FALSE_POSITIVE_RE = re.compile(r"\bsức\s+hust\b", re.I)

_HUST_POSITIVE_RE = re.compile(
    r"\b(hust|huster|husters|ehust|soict|seee|sami|sbft|svbk|svbkhn|bker|bkers|"
    r"đhbk\s*hà\s*nội|đhbkhn|đh\s*bách\s*khoa\s*(?:hn|hà\s*nội)|bách\s*khoa\s*(?:hn|hà\s*nội)|"
    r"đại\s*học\s*bách\s*khoa\s*hà\s*nội|hanoi\s+university\s+of\s+science\s+and\s+technology|"
    r"tạ\s*quang\s*bửu|parabol\s*bách\s*khoa|cổng\s*parabol|trần\s*đại\s*nghĩa|lê\s*thanh\s*nghị|"
    r"đại\s*cồ\s*việt|hồ\s*tiền|trai\s*bách\s*khoa|gái\s*bách\s*khoa|sv\s*bk|ktx\s*bách\s*khoa|"
    r"hust\s*confession|2727/qđ-đhbk|(?:tsa|đgtd|xttn|ctsv)\s*(?:hust|bách\s*khoa)|"
    r"nhà\s*xe\s*b1|b1\s*(?:hust|bách\s*khoa)|giảng\s*đường\s*(?:c[0-9]|d3-5|d3|d5|d7|d9)|"
    r"(?:tòa|nhà)\s*(?:c[0-9]|d3-5|d3|d5|d7|d9)\s*(?:hust|bách\s*khoa|bk))\b",
    re.I,
)

_BK_AMBIGUOUS_RE = re.compile(r"\b(bách\s*khoa|bach\s*khoa|bk|svbk|sinh\s*viên\s*bách\s*khoa)\b", re.I)

_OTHER_BK_OR_NOISE_RE = re.compile(
    r"\b(bách\s*(?:h[oóò]a|ho[aáà])\s*xanh|bhx|bku|hcmut|vnu[\s-]*hcm|"
    r"đhqg[\s-]*(?:tp\.?\s*hcm|hcm)|đại\s*học\s*quốc\s*gia\s*(?:tp\.?\s*hcm|thành\s*phố\s*hồ\s*chí\s*minh)|"
    r"thành\s*phố\s*hồ\s*chí\s*minh|tp\.?\s*hcm|sài\s*gòn|quận\s*10|dĩ\s*an|cơ\s*sở\s*dĩ\s*an|thủ\s*đức|"
    r"lý\s*thường\s*kiệt|tô\s*hiến\s*thành|bách\s*khoa\s*(?:đà\s*nẵng|tp\.?\s*hcm|hcm|đn|sài\s*gòn)|"
    r"bk[\s-]*(?:hcm|đn|tp\.?\s*hcm)|dut|đà\s*nẵng|hòa\s*khánh|liên\s*chiểu|thanh\s*vinh|"
    r"nguyễn\s*lương\s*bằng|đh\s*đà\s*nẵng|đại\s*học\s*đà\s*nẵng|"
    r"cao\s*đẳng\s*bách\s*khoa|bách\s*khoa\s*aptech|bách\s*khoa\s*toàn\s*thư|từ\s*điển\s*bách\s*khoa|"
    r"bệnh\s*viện\s*đa\s*khoa|phòng\s*khám\s*đa\s*khoa|cán\s*bộ\s*tú|bà\s*phiến)\b",
    re.I,
)

_HANOI_STUDENT_RE = re.compile(
    r"\b(sinh\s*viên|tân\s*sinh\s*viên|đại\s*học|trường\s*đh|giảng\s*đường|tín\s*chỉ|học\s*phí|"
    r"học\s*bổng|đồ\s*án|khóa\s*luận|luận\s*văn|tiểu\s*luận|ôn\s*thi|thi\s*cuối\s*kỳ|thi\s*giữa\s*kỳ|"
    r"điểm\s*rèn\s*luyện|gpa|rớt\s*môn|trượt\s*môn|qua\s*môn|học\s*lại|fomo|"
    r"peer\s*pressure|áp\s*lực\s*đồng\s*trang\s*lứa|chạy\s*deadline|thực\s*tập(?:\s*sinh)?|"
    r"ký\s*túc\s*xá|kí\s*túc\s*xá|ktx|confession|"
    r"neu|ftu|ptit|uet|vnu|nuce|huce|hanu|dav|hvtc|hvnh|tmu|ajc|phenikaa|hust)\b",
    re.I,
)

_SPAM_RE = re.compile(
    r"(inbox[/\s.-]*zalo|ib[/\s.-]*zalo|hotline[/\s.-]*zalo|lh[/\s.-]*zalo|link\s*bio\s*mua|"
    r"shopee\.vn/s/|aff\.|tuyển\s*ctv\s*online\s*lương|sẵn\s*ship|giá\s*siêu\s*mềm|"
    r"thanh\s*lý\s*(?:iphone|ipad|macbook|\d+\s*gb|1[1-7]\s*(?:pro|prm|air|plus))|"
    r"(?:xem\s*phòng|thuê\s*phòng|phòng\s*trọ).{0,80}(?:zalo|0\d{9})|"
    r"bán\s*tài\s*khoản\s*netflix|cược\s*bóng|nhà\s*cái|nổ\s*hũ)",
    re.I,
)

_COMMERCIAL_ACCOUNT_RE = re.compile(
    r"(?:aquarium|tiệm\s*hoa|tiemhoa|oceancity|bất\s*động\s*sản|\bbds\b|"
    r"thẩm\s*mỹ|nha\s*khoa|\bspa\b|\bsalon\b|\bshop\b|\bstore\b)",
    re.I,
)

_URL_RE = re.compile(r"(?:https?://\S+|www\.\S+)", re.I)
_HASHTAG_DEDUP_RE = re.compile(r"(?<!\w)#\S+")
_MENTION_DEDUP_RE = re.compile(r"(?<!\w)@[a-z0-9._]+", re.I)
_VN_PHONE_RE = re.compile(r"(?:\+?84|0)\d[\d\s.-]{7,10}\d")
_HYPE_PREFIX_RE = re.compile(r"^(?:[\W_]*(?:hot|hót|tin\s*nóng|breaking|gấp|loa\s*loa)\b[:!\s-]*)+", re.I)
_SERIAL_COUNTER_RE = re.compile(r"\b(ngày|day|phần|part|tập|ep)\s*\d+\b", re.I)
_NON_WORD_SPACE_RE = re.compile(r"[^\w\s]")
_MULTI_SPACE_RE = re.compile(r"\s+")
_TOKEN_RE = re.compile(r"\w+")


def is_vietnamese_text(text: str, *, language: str | None = None) -> bool:
    if not text:
        return False
    norm = unicodedata.normalize("NFC", text)
    if _VIETNAMESE_UNIQUE_RE.search(norm):
        return True
    if _VIETNAMESE_WORDS_RE.search(norm):
        return True
    cleaned = _HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", norm)
    if _VIETNAMESE_ASCII_STUDENT_RE.search(cleaned):
        return True
    if language and language.lower().startswith("vi") and not re.search(
        r"\b(semua|yang|tidak|banget|dengan|untuk|adalah|keren|kalian)\b", norm, re.I
    ):
        return True
    return False


def is_hust_or_vn_student_user(user: UserAccountSummary) -> bool:
    """Filter out unrelated foreign or commercial accounts before profile crawling."""
    combined = unicodedata.normalize(
        "NFC",
        f"{user.username} {user.full_name or ''} {user.biography or ''}",
    )
    cleaned = _HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", combined)
    if _OTHER_BK_OR_NOISE_RE.search(cleaned) and not _HUST_POSITIVE_RE.search(cleaned):
        return False
    if _COMMERCIAL_ACCOUNT_RE.search(cleaned) and not _HUST_POSITIVE_RE.search(cleaned):
        return False
    if _HUST_POSITIVE_RE.search(cleaned) or _BK_AMBIGUOUS_RE.search(cleaned):
        return is_vietnamese_text(cleaned) or bool(re.search(r"\b(hust|svbk|bach\s*khoa)\b", cleaned, re.I))
    return _HANOI_STUDENT_RE.search(cleaned) is not None and is_vietnamese_text(cleaned)


def normalize_text_for_dedup(text: str) -> str:
    """Normalize text for exact & near-duplicate clustering (NFC, strip URLs/tags/phones/hype)."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFC", text).lower()
    norm = _URL_RE.sub(" ", norm)
    norm = _HASHTAG_DEDUP_RE.sub(" ", norm)
    norm = _MENTION_DEDUP_RE.sub(" ", norm)
    norm = _VN_PHONE_RE.sub(" ", norm)
    norm = _HYPE_PREFIX_RE.sub("", norm)
    norm = _SERIAL_COUNTER_RE.sub(r"\1", norm)
    norm = _NON_WORD_SPACE_RE.sub(" ", norm)
    return _MULTI_SPACE_RE.sub(" ", norm).strip()


def compute_content_fingerprint(post: ThreadsPost) -> str:
    """Compute a deterministic content fingerprint for post deduplication."""
    raw_body = (post.text or "").strip()
    core = normalize_text_for_dedup(raw_body or (post.reposted_text or ""))
    if len(core) >= 20:
        return hashlib.sha256(f"body:{core}".encode("utf-8")).hexdigest()[:16]
    if not raw_body and post.reposted_text:
        rep_core = normalize_text_for_dedup(post.reposted_text)
        return hashlib.sha256(f"repost:{rep_core}".encode("utf-8")).hexdigest()[:16]
    if core or post.quoted_text:
        q_code = post.quoted_post.code if (post.quoted_post and post.quoted_post.code) else ""
        q_core = normalize_text_for_dedup(post.quoted_text or "")[:80]
        author = (post.author_username or "").strip().lower()
        key = f"short:{author}:{post.media_type}:{q_code}:{core}:{q_core}"
        return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]
    return f"id:{post.id}"


def _merge_post_metadata(winner: ThreadsPost, loser: ThreadsPost) -> None:
    wm = winner.metrics
    lm = loser.metrics
    wm.like_count = max(wm.like_count, lm.like_count)
    wm.reply_count = max(wm.reply_count, lm.reply_count)
    wm.repost_count = max(wm.repost_count, lm.repost_count)
    wm.quote_count = max(wm.quote_count, lm.quote_count)
    if lm.share_count is not None:
        wm.share_count = lm.share_count if wm.share_count is None else max(wm.share_count, lm.share_count)
    if lm.view_count is not None:
        wm.view_count = lm.view_count if wm.view_count is None else max(wm.view_count, lm.view_count)

    if loser.replies_sample:
        merged_replies: dict[str, Any] = {}
        for rep in [*winner.replies_sample, *loser.replies_sample]:
            key = rep.id or f"{(rep.author_username or '').lower()}:{rep.text[:80]}"
            prev = merged_replies.get(key)
            if prev is None or rep.like_count > prev.like_count:
                merged_replies[key] = rep
        winner.replies_sample = sorted(
            merged_replies.values(), key=lambda r: r.like_count, reverse=True
        )[:30]

    if loser.delta is not None:
        if winner.delta is None:
            winner.delta = loser.delta
        elif (loser.delta.snapshots_count, loser.delta.hours_elapsed) > (
            winner.delta.snapshots_count,
            winner.delta.hours_elapsed,
        ):
            winner.delta = loser.delta

    if loser.has_affiliate_link and not winner.has_affiliate_link:
        winner.has_affiliate_link = True
    if loser.author_replied_self and not winner.author_replied_self:
        winner.author_replied_self = True
    for tg in loser.hashtags:
        if tg and tg not in winner.hashtags:
            winner.hashtags.append(tg)
    for lk in loser.links:
        if lk and lk not in winner.links:
            winner.links.append(lk)
    for surf in [loser.source_surface, *loser.source_surfaces_seen]:
        if surf and surf != "unknown" and surf not in winner.source_surfaces_seen:
            winner.source_surfaces_seen.append(surf)
    if winner.source_surface and winner.source_surface != "unknown" and winner.source_surface not in winner.source_surfaces_seen:
        winner.source_surfaces_seen.append(winner.source_surface)

    winner.duplicate_cluster_size = max(1, winner.duplicate_cluster_size) + max(1, loser.duplicate_cluster_size)
    existing_codes = set(winner.merged_codes)
    for c in [loser.code, *loser.merged_codes]:
        if c and c != winner.code and c not in existing_codes and len(winner.merged_codes) < 25:
            existing_codes.add(c)
            winner.merged_codes.append(c)


def _shingle_tokens_and_set(post: ThreadsPost) -> tuple[list[str], set[str]]:
    core = normalize_text_for_dedup((post.text or "").strip() or (post.reposted_text or ""))
    tokens = [w for w in _TOKEN_RE.findall(core) if len(w) >= 2]
    if len(tokens) < 6:
        return tokens, set()
    k = 3 if len(tokens) >= 9 else 2
    shingles = {" ".join(tokens[i : i + k]) for i in range(len(tokens) - k + 1)}
    return tokens, shingles


def deduplicate_posts(
    posts: Iterable[ThreadsPost],
    *,
    near_dedup: bool = True,
    same_author_threshold: float = 0.50,
    cross_author_threshold: float = 0.72,
) -> list[ThreadsPost]:
    """4-stage O(N) deduplication: ID/code -> content fingerprint -> shingle near-dup -> metadata merge."""
    by_id: dict[str, ThreadsPost] = {}
    code_to_pid: dict[str, str] = {}

    for post in posts:
        if post.source_surface and post.source_surface != "unknown" and post.source_surface not in post.source_surfaces_seen:
            post.source_surfaces_seen.append(post.source_surface)

        target_pid = post.id if post.id in by_id else code_to_pid.get(post.code)
        if target_pid is None:
            by_id[post.id] = post
            if post.code:
                code_to_pid[post.code] = post.id
            continue

        existing = by_id[target_pid]
        if post.metrics.weighted_virality_score >= existing.metrics.weighted_virality_score:
            _merge_post_metadata(post, existing)
            by_id.pop(target_pid, None)
            by_id[post.id] = post
            if post.code:
                code_to_pid[post.code] = post.id
            if existing.code:
                code_to_pid[existing.code] = post.id
        else:
            _merge_post_metadata(existing, post)
            if post.code:
                code_to_pid.setdefault(post.code, existing.id)

    # Stage 2: Exact content fingerprint deduplication
    by_fp: dict[str, ThreadsPost] = {}
    stage2_posts: list[ThreadsPost] = []
    for post in by_id.values():
        fp = compute_content_fingerprint(post)
        post.content_fingerprint = fp
        prev = by_fp.get(fp)
        if prev is None:
            by_fp[fp] = post
            stage2_posts.append(post)
        else:
            if post.metrics.weighted_virality_score > prev.metrics.weighted_virality_score:
                _merge_post_metadata(post, prev)
                idx = stage2_posts.index(prev)
                stage2_posts[idx] = post
                by_fp[fp] = post
            else:
                _merge_post_metadata(prev, post)

    if not near_dedup or len(stage2_posts) <= 1:
        return stage2_posts

    # Stage 3: Near-duplicate clustering via inverted word-shingle index (process highest virality first)
    ranked_indices = sorted(
        range(len(stage2_posts)),
        key=lambda i: (
            stage2_posts[i].metrics.weighted_virality_score,
            len(stage2_posts[i].text or ""),
        ),
        reverse=True,
    )
    accepted: list[ThreadsPost] = []
    accepted_tokens: list[list[str]] = []
    accepted_shingles: list[set[str]] = []
    inv_index: dict[str, list[int]] = defaultdict(list)

    for idx in ranked_indices:
        cand = stage2_posts[idx]
        tokens, sh = _shingle_tokens_and_set(cand)
        if not sh:
            accepted.append(cand)
            accepted_tokens.append(tokens)
            accepted_shingles.append(sh)
            continue

        cand_hits: Counter[int] = Counter()
        for s in sh:
            postings = inv_index.get(s)
            if postings and len(postings) <= 64:
                for acc_idx in postings:
                    cand_hits[acc_idx] += 1

        cand_author = (cand.author_username or "").strip().lower()
        merged_into: int | None = None
        for acc_idx, hit_count in cand_hits.most_common():
            if hit_count < 2:
                break
            other_sh = accepted_shingles[acc_idx]
            inter = len(sh & other_sh)
            union = len(sh | other_sh)
            jaccard = inter / union if union else 0.0
            other_author = (accepted[acc_idx].author_username or "").strip().lower()
            same_author = bool(cand_author and cand_author != "unknown" and cand_author == other_author)
            if same_author and jaccard >= same_author_threshold:
                merged_into = acc_idx
                break
            min_sh = min(len(sh), len(other_sh))
            containment = inter / min_sh if min_sh else 0.0
            min_tok = min(len(tokens), len(accepted_tokens[acc_idx]))
            if jaccard >= cross_author_threshold or (min_tok >= 10 and containment >= 0.88):
                merged_into = acc_idx
                break

        if merged_into is not None:
            _merge_post_metadata(accepted[merged_into], cand)
        else:
            new_acc_idx = len(accepted)
            accepted.append(cand)
            accepted_tokens.append(tokens)
            accepted_shingles.append(sh)
            for s in sh:
                inv_index[s].append(new_acc_idx)

    return accepted


def deduplicate_analyzed_posts(
    items: Iterable[AnalyzedPost],
    *,
    near_dedup: bool = True,
    same_author_threshold: float = 0.50,
    cross_author_threshold: float = 0.72,
) -> list[AnalyzedPost]:
    """Deduplicate AnalyzedPost records while preserving the highest-quality audit/AI verdict."""
    def _rank(ap: AnalyzedPost) -> tuple[int, int, int, int]:
        return (
            1 if ap.audit_status == "agent_verified" else 0,
            1 if (ap.ai is not None and ap.ai.is_relevant) else 0,
            1 if ap.ai is not None else 0,
            ap.post.metrics.weighted_virality_score,
        )

    ordered = sorted(items, key=_rank, reverse=True)
    by_post_id: dict[str, AnalyzedPost] = {}
    for ap in ordered:
        by_post_id[ap.post.id] = ap

    deduped_posts = deduplicate_posts(
        [ap.post.model_copy(deep=True) for ap in ordered],
        near_dedup=near_dedup,
        same_author_threshold=same_author_threshold,
        cross_author_threshold=cross_author_threshold,
    )

    sec_map: dict[str, list[Any]] = {}
    for ap in ordered:
        if ap.secondary_b5_categories:
            sec_map[ap.post.id] = list(ap.secondary_b5_categories)

    result: list[AnalyzedPost] = []
    for post in deduped_posts:
        winner_ap = by_post_id[post.id]
        merged_sec = list(dict.fromkeys(winner_ap.secondary_b5_categories))
        result.append(
            winner_ap.model_copy(
                update={
                    "post": post,
                    "secondary_b5_categories": merged_sec,
                }
            )
        )
    return result


def classify_heuristic_bucket(post: ThreadsPost) -> tuple[str, float]:
    """Classify a Threads post into an NCKH pre-filter bucket and priority score."""
    combined = unicodedata.normalize(
        "NFC",
        " ".join(
            part
            for part in (
                post.text,
                post.topic_tag or "",
                post.quoted_text or "",
                post.author_username,
                post.author_name or "",
            )
            if part
        ),
    )
    if _SPAM_RE.search(combined):
        return "likely_noise", 0.0

    cleaned = _HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", combined)
    has_hust = bool(_HUST_POSITIVE_RE.search(cleaned))
    has_other_bk_noise = bool(_OTHER_BK_OR_NOISE_RE.search(cleaned))
    has_bk_ambig = bool(_BK_AMBIGUOUS_RE.search(cleaned))
    has_student_ctx = bool(_HANOI_STUDENT_RE.search(cleaned))
    is_vn = is_vietnamese_text(cleaned, language=post.language)

    if has_other_bk_noise and not has_hust:
        return "likely_noise", 0.0

    eng_bonus = math.log1p(max(post.metrics.weighted_virality_score, 0)) * 4.5
    controversy_bonus = min(post.metrics.controversy_ratio * 12.0, 12.0)

    if has_hust:
        return "direct_hust_candidate", round(70.0 + eng_bonus + controversy_bonus, 2)
    if has_bk_ambig and is_vn and not has_other_bk_noise:
        return "direct_hust_candidate", round(58.0 + eng_bonus + controversy_bonus, 2)
    if has_student_ctx and is_vn:
        return "hanoi_student_candidate", round(45.0 + eng_bonus + controversy_bonus, 2)
    if post.source_surface.startswith("platform_feed") or post.source_surface.startswith("playwright_"):
        if is_vn:
            return "vietnam_viral_trend", round(30.0 + eng_bonus + controversy_bonus, 2)
    if is_vn and post.metrics.weighted_virality_score >= 30:
        return "vietnam_viral_trend", round(20.0 + eng_bonus, 2)

    return "likely_noise", 0.0


def compute_trending_score(post: ThreadsPost) -> float:
    """Compute time-decayed Trending Now score favoring fresh acceleration over stale classics."""
    age_days = post.age_days if post.age_days is not None else 30.0
    recency_factor = 1.0 / (1.0 + (age_days / 7.0))
    velocity_term = math.log1p(max(post.engagement_velocity_per_hour, 0.0)) * 12.0
    delta_term = 0.0
    if post.delta and post.delta.snapshots_count >= 2:
        delta_term = math.log1p(max(post.delta.delta_virality_per_hour, 0.0)) * 16.0
    surface_bonus = 10.0 if post.source_surface.startswith(("platform_feed", "playwright_trending")) else 0.0
    return round((velocity_term + delta_term + surface_bonus) * recency_factor + post.heuristic_score * 0.25, 2)


def apply_heuristic_filter(
    posts: Iterable[ThreadsPost],
    *,
    min_text_length: int = 15,
    min_engagement: int = 0,
    since_days: float | None = None,
    keep_noise: bool = False,
    vietnamese_only: bool = True,
    sort_by: str = "heuristic",
    near_dedup: bool = True,
    max_per_author: int | None = None,
) -> list[ThreadsPost]:
    """Deduplicate, score, optionally window by recency, and filter crawled posts."""
    deduped = deduplicate_posts(posts, near_dedup=near_dedup)
    filtered: list[ThreadsPost] = []
    for post in deduped:
        if post.published_epoch is not None:
            post.age_days = compute_age_days(post.published_epoch)
            post.engagement_velocity_per_hour = compute_velocity(post)
        refresh_post_behavioral_flags(post)

        text_len = len((post.text or "").strip())
        if text_len < min_text_length and not post.quoted_text and not post.reposted_text and post.media_type == "text":
            continue
        if post.metrics.total_engagement < min_engagement:
            continue
        if since_days is not None and post.age_days is not None and post.age_days > since_days:
            continue

        bucket, score = classify_heuristic_bucket(post)
        post.heuristic_bucket = bucket
        post.heuristic_score = score
        post.trending_score = compute_trending_score(post)

        if not keep_noise and bucket == "likely_noise":
            continue
        if vietnamese_only and bucket != "direct_hust_candidate":
            combined = f"{post.text} {post.quoted_text or ''}"
            if not is_vietnamese_text(combined, language=post.language):
                continue

        filtered.append(post)

    if sort_by == "trending":
        filtered.sort(key=lambda p: (p.trending_score, p.engagement_velocity_per_hour), reverse=True)
    elif sort_by == "virality":
        filtered.sort(key=lambda p: p.metrics.weighted_virality_score, reverse=True)
    else:
        filtered.sort(key=lambda p: (p.heuristic_score, p.trending_score), reverse=True)

    if max_per_author is not None and max_per_author > 0:
        author_counts: Counter[str] = Counter()
        capped: list[ThreadsPost] = []
        for post in filtered:
            uname = (post.author_username or "").strip().lower()
            if not uname or uname == "unknown":
                capped.append(post)
                continue
            cap = max_per_author * 2 if post.heuristic_bucket == "direct_hust_candidate" else max_per_author
            if author_counts[uname] < cap:
                author_counts[uname] += 1
                capped.append(post)
        filtered = capped
    return filtered


def detect_hust_commenter_signals(
    text: str,
    username: str = "",
    *,
    parent_is_hust: bool = False,
) -> tuple[float, list[str]]:
    """Score likelihood (0..100) that a comment comes from a HUST student or HUST insider."""
    norm_text = unicodedata.normalize("NFC", text or "")
    norm_user = unicodedata.normalize("NFC", username or "")
    cleaned = _HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", f"{norm_text} {norm_user}")

    if _OTHER_BK_OR_NOISE_RE.search(cleaned) and not _HUST_COMMENTER_STRONG_RE.search(cleaned):
        return 0.0, []

    signals: list[str] = []
    score = 0.0
    strong_hits = list(dict.fromkeys(m.group(0).strip().lower() for m in _HUST_COMMENTER_STRONG_RE.finditer(cleaned)))
    if strong_hits:
        score += min(70.0, 50.0 + 10.0 * (len(strong_hits) - 1))
        signals.extend(strong_hits[:4])

    med_hits = list(dict.fromkeys(m.group(0).strip().lower() for m in _HUST_COMMENTER_MEDIUM_RE.finditer(cleaned)))
    if med_hits:
        score += min(35.0, 20.0 + 7.5 * (len(med_hits) - 1))
        signals.extend(h for h in med_hits[:4] if h not in signals)

    if parent_is_hust and is_vietnamese_text(norm_text):
        score += 20.0
        if "parent_hust_thread" not in signals:
            signals.append("parent_hust_thread")

    return round(min(score, 100.0), 1), signals[:6]


def filter_for_arm(
    posts: Iterable[ThreadsPost],
    *,
    arm: StudyArm,
    since_days: float | None = 180.0,
    min_engagement: int = 0,
    sort_by: str = "trending",
    max_per_author: int = 12,
    exclude_post_ids: set[str] | None = None,
) -> list[ThreadsPost]:
    """Strictly partition and filter posts for Arm 1 (HUST Validation) vs Arm 2 (Threads General Community).

    - Arm 1 (`arm1_hust`): Keeps ONLY `direct_hust_candidate` posts, zero HCMUT/DUT/BHX noise.
    - Arm 2 (`arm2_community`): Explicitly EXCLUDES `direct_hust_candidate` & excluded IDs for 100% independence,
      keeping genuine Vietnamese Threads general-community posts (`platform_feed_vn`, `vietnam_viral_trend`,
      non-HUST general discussion).
    """
    excluded = exclude_post_ids or set()
    base = apply_heuristic_filter(
        posts,
        min_engagement=min_engagement,
        since_days=since_days,
        vietnamese_only=True,
        sort_by=sort_by,
        near_dedup=True,
        max_per_author=None,
    )

    sim_index = SimHashIndex(max_distance=3)
    arm_posts: list[ThreadsPost] = []
    author_counts: Counter[str] = Counter()

    for post in base:
        if post.id in excluded:
            continue
        if arm == "arm1_hust":
            if post.heuristic_bucket != "direct_hust_candidate":
                continue
        elif arm == "arm2_community":
            # Strictly exclude direct HUST posts so Arm 2 is an independent external benchmark
            if post.heuristic_bucket == "direct_hust_candidate":
                continue
            combined_chk = unicodedata.normalize("NFC", f"{post.text} {post.topic_tag or ''} {post.quoted_text or ''}")
            if _HUST_POSITIVE_RE.search(_HUST_TYPO_FALSE_POSITIVE_RE.sub(" ", combined_chk)):
                continue

        # Fast 64-bit SimHash near-duplicate check for substantive bodies
        norm_body = normalize_text_for_dedup(post.text or "")
        if len(norm_body) >= 35:
            sh = compute_simhash64(norm_body)
            if sim_index.find_near_duplicate(sh) is not None:
                continue
            sim_index.add(post.id, sh)

        uname = (post.author_username or "").strip().lower()
        if max_per_author > 0 and uname and uname != "unknown":
            cap = max_per_author * 2 if arm == "arm1_hust" else max_per_author
            if author_counts[uname] >= cap:
                continue
            author_counts[uname] += 1

        arm_posts.append(post)

    return arm_posts


def extract_unique_comments(
    posts: Iterable[ThreadsPost | AnalyzedPost],
    *,
    arm: StudyArm,
    max_comments_per_post: int = 18,
    exclude_post_author: bool = True,
    dedup_by_commenter: bool = True,
    min_text_len: int = 8,
    vietnamese_only: bool = True,
) -> list[ExtractedComment]:
    """Extract independent comment-level observations (1 unique commenter = 1 observation) from posts.

    Directly resolves the ecological fallacy / unit-of-analysis mismatch when comparing Threads community
    reactions against an individual-level survey (N=511).
    """
    candidates: list[ExtractedComment] = []
    seen_comment_ids: set[str] = set()
    sim_index = SimHashIndex(max_distance=3)

    for item in posts:
        if isinstance(item, AnalyzedPost):
            post = item.post
            b5_cat = item.ai.b5_category if item.ai else ""
            if item.ai is not None and not item.ai.is_relevant:
                continue
            parent_is_hust = bool(
                (item.ai and item.ai.hust_scope == "direct_hust")
                or post.heuristic_bucket == "direct_hust_candidate"
            )
        else:
            post = item
            b5_cat = ""
            parent_is_hust = post.heuristic_bucket == "direct_hust_candidate"

        if not post.replies_sample:
            continue

        post_author_low = (post.author_username or "").strip().lower()
        per_post_count = 0

        # Prioritize higher-liked and richer comments within each post
        sorted_replies = sorted(
            post.replies_sample,
            key=lambda r: (r.like_count, len((r.text or "").strip())),
            reverse=True,
        )
        for rep in sorted_replies:
            if per_post_count >= max_comments_per_post:
                break
            if not rep.id or rep.id in seen_comment_ids:
                continue
            text = (rep.text or "").strip()
            if len(text) < min_text_len:
                continue
            if _COMMENT_SPAM_RE.search(text):
                continue
            if vietnamese_only and not is_vietnamese_text(text):
                continue

            uname_low = (rep.author_username or "").strip().lower()
            if not uname_low or uname_low == "unknown":
                continue
            is_self = bool(post_author_low and uname_low == post_author_low)
            if exclude_post_author and is_self:
                continue

            norm_c = normalize_text_for_dedup(text)
            if len(norm_c) < 6:
                continue
            fp = hashlib.sha256(f"cmt:{norm_c}".encode("utf-8")).hexdigest()[:16]
            if len(norm_c) >= 28:
                sh = compute_simhash64(norm_c)
                if sim_index.find_near_duplicate(sh) is not None:
                    continue
                sim_index.add(rep.id, sh)

            hust_score, hust_sigs = detect_hust_commenter_signals(
                text,
                rep.author_username,
                parent_is_hust=parent_is_hust,
            )
            has_aff = bool(_AFFILIATE_RE.search(text))

            seen_comment_ids.add(rep.id)
            candidates.append(
                ExtractedComment(
                    comment_id=rep.id,
                    post_id=post.id,
                    post_code=post.code,
                    post_url=post.url,
                    post_author=post.author_username,
                    post_text_snippet=(post.text or "").replace("\n", " ")[:240],
                    post_b5_category=b5_cat,
                    post_views=post.metrics.view_count,
                    post_likes=post.metrics.like_count,
                    post_published_month=post.published_month,
                    arm=arm,
                    commenter_username=rep.author_username,
                    commenter_name=rep.author_name,
                    text=text,
                    like_count=rep.like_count,
                    reply_count=rep.reply_count,
                    published_at=rep.published_at,
                    is_nested_reply=rep.is_nested_reply,
                    is_author_self_reply=is_self,
                    hust_commenter_score=hust_score,
                    hust_commenter_signals=hust_sigs,
                    has_affiliate_link=has_aff,
                    content_fingerprint=fp,
                )
            )
            per_post_count += 1

    if not dedup_by_commenter:
        return candidates

    # Enforce strict 1 unique commenter = 1 independent observation per arm (keep richest/highest-signal comment)
    best_by_user: dict[str, ExtractedComment] = {}
    for cmt in candidates:
        ukey = cmt.commenter_username.strip().lower()
        prev = best_by_user.get(ukey)
        if prev is None:
            best_by_user[ukey] = cmt
            continue
        cur_rank = (
            cmt.hust_commenter_score if arm == "arm1_hust" else 0.0,
            cmt.like_count,
            len(cmt.text),
        )
        prev_rank = (
            prev.hust_commenter_score if arm == "arm1_hust" else 0.0,
            prev.like_count,
            len(prev.text),
        )
        if cur_rank > prev_rank:
            best_by_user[ukey] = cmt

    result = list(best_by_user.values())
    result.sort(
        key=lambda c: (
            c.hust_commenter_score if arm == "arm1_hust" else 0.0,
            c.like_count,
            len(c.text),
        ),
        reverse=True,
    )
    return result
