from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import openpyxl

from threads_hust.crawl_state import CrawlStateStore, ProxyPool
from threads_hust.filters import apply_heuristic_filter, classify_heuristic_bucket
from threads_hust.llm_analyzer import DualLLMAnalyzer, extract_json_object
from threads_hust.models import AIAnalysisResult, PostMetrics, ThreadsPost
from threads_hust.parser import (
    code_to_id,
    extract_posts_from_edges,
    extract_relay_preloaders,
    extract_replies_from_downward_data,
    extract_view_count_from_html,
    id_to_code,
    parse_raw_post,
    parse_tag_counts_from_html,
    parse_user_search_results,
)
from threads_hust.queries import build_variables, parse_queries_from_js_bundle
from threads_hust.storage import (
    export_csv,
    export_excel,
    export_markdown_report,
    export_nckh_evidence_pack,
    load_analyzed_jsonl,
    save_jsonl,
)


def _raw_post(
    *,
    pk: str,
    code: str,
    username: str,
    text: str,
    likes: int = 100,
    replies: int = 10,
    reposts: int = 5,
    quotes: int = 2,
    reshares: int | None = 8,
    taken_at: int | None = None,
) -> dict:
    return {
        "pk": pk,
        "id": f"{pk}_999",
        "code": code,
        "taken_at": taken_at or int(time.time()) - 3600,
        "media_type": 8,
        "carousel_media_count": 2,
        "like_count": likes,
        "detected_language": "vi",
        "gen_ai_detection_method": {"detection_method": "c2pa"},
        "user": {
            "pk": "999",
            "username": username,
            "full_name": username.upper(),
            "is_verified": False,
        },
        "caption": {"text": text},
        "text_post_app_info": {
            "direct_reply_count": replies,
            "repost_count": reposts,
            "quote_count": quotes,
            "reshare_count": reshares,
            "tag_header": {"display_name": "Sinh viên Hà Nội"},
            "link_preview_attachment": {
                "url": "https://vnexpress.net/demo",
                "title": "Bài báo tham chiếu",
            },
            "share_info": {},
        },
    }


def test_shortcode_roundtrip() -> None:
    sample_id = "3988481471392330087"
    code = id_to_code(sample_id)
    assert code == "DdZ7sQvkTFn"
    assert code_to_id(code) == sample_id


def test_parse_raw_post_rich_metadata_and_metrics() -> None:
    raw = _raw_post(
        pk="3988481471392330087",
        code="DdZ7sQvkTFn",
        username="hust_student",
        text="Sinh viên Bách khoa Hà Nội chạy deadline đồ án #HUST #BachKhoa",
        likes=500,
        replies=60,
        reposts=20,
        quotes=10,
        reshares=None,
    )
    post = parse_raw_post(raw, source_surface="search_keyword_top", source_query="HUST")
    assert post is not None
    assert post.author_username == "hust_student"
    assert post.media_type == "carousel"
    assert post.carousel_count == 2
    assert post.ai_detection_method == "c2pa"
    assert post.link_preview is not None
    assert post.link_preview.domain == "vnexpress.net"
    assert post.metrics.like_count == 500
    assert post.metrics.reply_count == 60
    assert post.metrics.repost_count == 20
    assert post.metrics.quote_count == 10
    assert post.metrics.share_count is None
    assert post.metrics.total_engagement == 590
    assert post.metrics.weighted_virality_score == 500 + 3 * 60 + 4 * 20 + 5 * 10
    assert post.hashtags == ["HUST", "BachKhoa"]


def test_extract_posts_from_all_edge_shapes() -> None:
    edges = [
        {
            "text_post_app_thread": {
                "thread_items": [{"post": _raw_post(pk="101", code="AAAA11", username="u1", text="Feed trending VN")}]
            }
        },
        {
            "node": {
                "thread": {
                    "thread_items": [{"post": _raw_post(pk="102", code="AAAA12", username="u2", text="Search edge HUST")}]
                }
            }
        },
        {
            "node": {
                "thread_items": [{"post": _raw_post(pk="103", code="AAAA13", username="u3", text="Profile edge")}]
            }
        },
    ]
    posts = extract_posts_from_edges(edges, source_surface="mixed")
    assert [p.id for p in posts] == ["101", "102", "103"]


def test_parse_tag_counts_and_user_search() -> None:
    html = (
        '<meta property="og:title" content="bachkhoa · 12.4K threads" />'
        '<meta property="og:description" content="320 recent threads · Discussions" />'
    )
    stats = parse_tag_counts_from_html("bachkhoa", html)
    assert stats.total_threads_count == 12400
    assert stats.recent_threads_count == 320

    user_payload = {
        "searchResults": {
            "edges": [
                {
                    "node": {
                        "pk": "42",
                        "username": "hust.confession",
                        "full_name": "HUST Confession",
                        "biography": "ĐHBK Hà Nội",
                        "is_verified": False,
                        "follower_count": 15000,
                    }
                }
            ]
        }
    }
    users = parse_user_search_results(user_payload)
    assert len(users) == 1
    assert users[0].username == "hust.confession"
    assert users[0].follower_count == 15000


def test_extract_relay_preloaders_and_replies() -> None:
    payload = {
        "require": [
            [
                "RelayPrefetchedStreamCache",
                "next",
                [],
                [
                    "adp_BarcelonaPostPageDownwardQueryRelayPreloader_abc",
                    {
                        "__bbox": {
                            "complete": True,
                            "result": {
                                "data": {
                                    "media": {
                                        "text_post_app_info": {
                                            "direct_replies": {
                                                "edges": [
                                                    {
                                                        "node": {
                                                            "thread_items": [
                                                                {
                                                                    "post": _raw_post(
                                                                        pk="555",
                                                                        code="REP555",
                                                                        username="commenter1",
                                                                        text="Chuẩn luôn dân Bách khoa toàn thức đêm",
                                                                    )
                                                                }
                                                            ]
                                                        }
                                                    }
                                                ]
                                            }
                                        }
                                    }
                                }
                            },
                        }
                    },
                ],
            ]
        ]
    }
    html = f'<html><script type="application/json" data-sjs>{json.dumps(payload)}</script></html>'
    preloaders = extract_relay_preloaders(html)
    assert "BarcelonaPostPageDownwardQuery" in preloaders
    replies = extract_replies_from_downward_data(preloaders["BarcelonaPostPageDownwardQuery"])
    assert len(replies) == 1
    assert replies[0].author_username == "commenter1"


def test_parse_queries_from_js_bundle_and_build_variables() -> None:
    js = (
        '__d("BarcelonaLoggedOutFeedContainerQuery_threadsRelayOperation",[],(function(a,b,c,d,e,f){e.exports="999888777"}));'
        '__d("BarcelonaLoggedOutFeedContainerQuery.threads.graphql",["BarcelonaIsLoggedIn.relayprovider","BarcelonaIsLoggedOut.relayprovider"],(function(){}));'
    )
    parsed = parse_queries_from_js_bundle(js)
    assert parsed["BarcelonaLoggedOutFeedContainerQuery"]["doc_id"] == "999888777"
    vars_dict = build_variables("BarcelonaLoggedOutFeedContainerQuery", queries=parsed, specified_country="VN")
    assert vars_dict["__relay_internal__pv__BarcelonaIsLoggedInrelayprovider"] is False
    assert vars_dict["__relay_internal__pv__BarcelonaIsLoggedOutrelayprovider"] is True


def test_heuristic_filter_recency_and_noise() -> None:
    p_hust = ThreadsPost(
        id="1",
        code="C1",
        url="https://www.threads.com/@a/post/C1",
        author_username="a",
        text="Topic: Ấn tượng của bạn về trai Bách Khoa Hà Nội và cổng Parabol",
        source_surface="search_keyword_top",
        age_days=2.0,
        metrics=PostMetrics(like_count=900, reply_count=250, repost_count=50, quote_count=20, share_count=100),
    )
    p_old_hust = ThreadsPost(
        id="5",
        code="C5",
        url="https://www.threads.com/@old/post/C5",
        author_username="old",
        text="Sinh viên Bách khoa Hà Nội năm 2024 từng đạt giải nhất đồ án",
        source_surface="search_keyword_top",
        age_days=500.0,
        metrics=PostMetrics(like_count=12000, reply_count=200),
    )
    p_hcmut = ThreadsPost(
        id="2",
        code="C2",
        url="https://www.threads.com/@b/post/C2",
        author_username="b",
        text="Gần Bách Khoa Quận 10 Thủ Đức có quán ăn nào ngon không ạ",
        source_surface="search_keyword_top",
        age_days=3.0,
        metrics=PostMetrics(like_count=300, reply_count=40),
    )
    p_bhx = ThreadsPost(
        id="3",
        code="C3",
        url="https://www.threads.com/@c/post/C3",
        author_username="c",
        text="Xin review cảm giác đi làm ở Bách hoá xanh ca đêm",
        source_surface="search_keyword_top",
        age_days=3.0,
        metrics=PostMetrics(like_count=50, reply_count=20),
    )

    assert classify_heuristic_bucket(p_hust)[0] == "direct_hust_candidate"
    assert classify_heuristic_bucket(p_hcmut)[0] == "likely_noise"
    assert classify_heuristic_bucket(p_bhx)[0] == "likely_noise"

    recent_only = apply_heuristic_filter([p_hust, p_old_hust, p_hcmut, p_bhx], since_days=30.0)
    assert [p.id for p in recent_only] == ["1"]


def test_proxy_pool_quarantine_and_longitudinal_state(tmp_path: Path) -> None:
    pool = ProxyPool(["http://p1:8000", "http://p2:8000"], quarantine_seconds=60.0)
    assert pool.next_proxy() == "http://p1:8000"
    pool.quarantine("http://p1:8000")
    assert pool.next_proxy() == "http://p2:8000"
    assert pool.next_proxy() == "http://p2:8000"

    db_path = tmp_path / "crawl_state.sqlite"
    store = CrawlStateStore(db_path)
    p1 = ThreadsPost(
        id="900",
        code="TR900",
        url="https://www.threads.com/@x/post/TR900",
        author_username="x",
        text="Sinh viên Bách khoa chạy deadline",
        metrics=PostMetrics(like_count=100, reply_count=10, repost_count=5),
    )
    store.record_posts([p1])
    # Insert an older snapshot manually to simulate a 2-hour interval
    store._conn.execute(
        "UPDATE post_snapshots SET captured_epoch = captured_epoch - 7200 WHERE post_id = '900'"
    )
    store._conn.commit()

    p1_later = p1.model_copy(update={"metrics": PostMetrics(like_count=300, reply_count=30, repost_count=15)})
    updated = store.record_posts([p1_later])
    store.close()

    assert updated[0].delta is not None
    assert updated[0].delta.snapshots_count == 2
    assert updated[0].delta.delta_likes == 200
    assert updated[0].delta.delta_virality_per_hour > 0


def test_extract_json_object_handles_think_and_fences() -> None:
    raw = """<think>Analyzing Vietnamese post...</think>
```json
{
  "is_relevant": true,
  "hust_scope": "direct_hust",
  "b5_category": "B5.2_boc_phot_drama",
  "sentiment": "hon_hop_tranh_cai",
  "elm_processing_route": "peripheral_emotional_cues",
  "double_decoding_slang": true,
  "slang_or_irony_examples": ["cái nôi của tệ nạn =))"],
  "cognitive_mechanisms": ["social_proof_bandwagon", "emotional_contagion"],
  "awareness_risk_level": 4,
  "credibility_flag": "personal_opinion",
  "key_narratives": ["Định kiến về sinh viên Bách khoa"],
  "recommended_guidance_angle": "Truyền thông đa chiều qua kênh chính thống HUST",
  "rationale": "Bài viết sử dụng lối nói nửa đùa nửa thật gây tranh cãi."
}
```"""
    parsed = AIAnalysisResult.model_validate(extract_json_object(raw))
    assert parsed.is_relevant is True
    assert parsed.b5_category == "B5.2_boc_phot_drama"
    assert parsed.double_decoding_slang is True


def test_dual_llm_analyzer_nim_cache_and_v2_exports(tmp_path: Path, monkeypatch) -> None:
    sample_json = json.dumps(
        {
            "is_relevant": True,
            "hust_scope": "direct_hust",
            "b5_category": "B5.5_flexing_thanh_tich_tai_chinh",
            "sentiment": "hon_hop_tranh_cai",
            "elm_processing_route": "peripheral_emotional_cues",
            "double_decoding_slang": True,
            "slang_or_irony_examples": ["lương 20 củ năm 3"],
            "cognitive_mechanisms": ["fomo_comparison", "social_proof_bandwagon"],
            "awareness_risk_level": 4,
            "credibility_flag": "personal_opinion",
            "key_narratives": ["So sánh thu nhập thực tập sinh viên Bách khoa trên Threads"],
            "recommended_guidance_angle": "Tọa đàm định hướng nghề nghiệp thực tế gắn Quy chế 2727/QĐ-ĐHBK",
            "rationale": "Bài viết kích thích tâm lý FOMO thu nhập ở sinh viên kỹ thuật.",
        },
        ensure_ascii=False,
    )

    calls = {"count": 0}

    class FakeCompletions:
        def create(self, **kwargs):
            calls["count"] += 1
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=sample_json))]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))

    post = ThreadsPost(
        id="777",
        code="HUST777",
        url="https://www.threads.com/@sv/post/HUST777",
        author_username="sv",
        text="Sinh viên Bách khoa Hà Nội năm 3 thực tập lương 20 củ trên Threads có thật không?",
        media_type="carousel",
        carousel_count=3,
        age_days=2.5,
        source_surface="search_keyword_top",
        metrics=PostMetrics(like_count=850, reply_count=190, repost_count=45, quote_count=15, share_count=90),
    )

    cache_file = tmp_path / "ai_cache.sqlite"
    analyzer = DualLLMAnalyzer(
        provider="nim",
        model="nvidia/nemotron-3.5-lightning-30b-a3b",
        api_key="nvapi-test-key",
        rpm_limit=0,
        cache_path=cache_file,
    )
    first = analyzer.classify_post(post)
    second = analyzer.classify_post(post)
    analyzer.close()

    assert calls["count"] == 1
    assert first.ai is not None and second.ai is not None
    assert first.ai.b5_category == "B5.5_flexing_thanh_tich_tai_chinh"

    jsonl_path = save_jsonl([first], tmp_path / "analyzed.jsonl")
    loaded = load_analyzed_jsonl(jsonl_path)
    assert len(loaded) == 1

    xlsx_path = export_excel(loaded, tmp_path / "report.xlsx")
    csv_path = export_csv(loaded, tmp_path / "report.csv")
    md_path = export_markdown_report(loaded, tmp_path / "report.md", llm_synthesis="Giải pháp mẫu.")
    ev_path = export_nckh_evidence_pack(loaded, tmp_path / "evidence.md")

    assert xlsx_path.exists()
    assert csv_path.exists()
    assert md_path.exists()
    assert ev_path.exists()

    wb = openpyxl.load_workbook(xlsx_path)
    assert set(wb.sheetnames) == {
        "Filtered_Relevant",
        "HUST_Direct",
        "Platform_Trending_VN",
        "Trending_Now_Recent",
        "B5_Content_Distribution",
        "Slang_DoubleDecoding_Risk",
        "Summary_Stats",
    }
    assert wb["HUST_Direct"].max_row == 2
    assert wb["B5_Content_Distribution"].max_row == 16  # 15 B5 categories + header


def test_dual_llm_analyzer_gemini_and_synthesis(tmp_path: Path, monkeypatch) -> None:
    sample_ai = AIAnalysisResult(
        is_relevant=True,
        hust_scope="direct_hust",
        b5_category="B5.6_giai_tri_meme",
        sentiment="hon_hop_tranh_cai",
        elm_processing_route="mixed_processing",
        double_decoding_slang=True,
        slang_or_irony_examples=["hust là cái nôi của tệ nạn =))"],
        cognitive_mechanisms=["emotional_contagion"],
        awareness_risk_level=3,
        credibility_flag="satire_meme",
        key_narratives=["Tự trào hình ảnh sinh viên HUST"],
        recommended_guidance_angle="Đoàn Thanh niên phát triển truyền thông tích cực",
        rationale="Bài tự trào cần giải mã kép sắc thái giễu nhại.",
    )

    class FakeModels:
        def generate_content(self, **kwargs):
            cfg = kwargs.get("config")
            if cfg is not None:
                return SimpleNamespace(parsed=sample_ai, text=sample_ai.model_dump_json())
            return SimpleNamespace(text="## Tổng hợp thực trạng\nDữ liệu mẫu NCKH 2026-2027.")

    class FakeClient:
        def __init__(self, **kwargs) -> None:
            self.models = FakeModels()

    fake_types = SimpleNamespace(GenerateContentConfig=lambda **kw: SimpleNamespace(**kw))
    fake_genai_pkg = SimpleNamespace(Client=FakeClient, types=fake_types)
    fake_google_pkg = SimpleNamespace(genai=fake_genai_pkg)

    monkeypatch.setitem(sys.modules, "google", fake_google_pkg)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai_pkg)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)

    post = ThreadsPost(
        id="888",
        code="HUST888",
        url="https://www.threads.com/@bk/post/HUST888",
        author_username="bk",
        text="Topic: Ấn tượng về sinh viên Bách khoa Hà Nội",
        source_surface="search_keyword_top",
        metrics=PostMetrics(like_count=925, reply_count=279, repost_count=53, quote_count=24, share_count=136),
    )

    analyzer = DualLLMAnalyzer(
        provider="gemini",
        model="gemini-3.8-flash",
        api_key="test-gemini-key",
        rpm_limit=0,
        cache_path=tmp_path / "gemini_cache.sqlite",
    )
    analyzed = analyzer.analyze_batch([post])
    synthesis = analyzer.generate_nckh_synthesis(analyzed)
    analyzer.close()

    assert len(analyzed) == 1
    assert analyzed[0].ai is not None
    assert analyzed[0].ai.b5_category == "B5.6_giai_tri_meme"
    assert "Tổng hợp thực trạng" in synthesis


def test_threads_client_curl_fallback_to_urllib(monkeypatch) -> None:
    import urllib.request
    from threads_hust.threads_client import ThreadsClient

    class BrokenSession:
        def post(self, *args, **kwargs):
            raise RuntimeError("Simulated curl DNS timeout")

        def get(self, *args, **kwargs):
            raise RuntimeError("Simulated curl DNS timeout")

    class FakeHttpResponse:
        status = 200

        def __init__(self, body: str) -> None:
            self._body = body.encode("utf-8")

        def read(self) -> bytes:
            return self._body

        def geturl(self) -> str:
            return "https://www.threads.com/graphql/query"

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    class FakeOpener:
        def open(self, req, timeout=12):
            return FakeHttpResponse(json.dumps({"data": {"feedData": {"edges": [], "page_info": {}}}}))

    monkeypatch.setattr(urllib.request, "build_opener", lambda *a, **kw: FakeOpener())

    client = ThreadsClient(delay_range=(0, 0), max_retries=1)
    client._session = BrokenSession()
    posts = client.crawl_platform_feed(country="VN", max_pages=1)
    assert posts == []
    assert client._curl_disabled is True
    assert client._session is None


def test_dual_llm_auto_failover_gemini_to_nim(tmp_path: Path, monkeypatch) -> None:
    nim_json = json.dumps(
        {
            "is_relevant": True,
            "hust_scope": "direct_hust",
            "b5_category": "B5.1_ap_luc_hoc_tap_doi_song",
            "sentiment": "hon_hop_tranh_cai",
            "elm_processing_route": "peripheral_emotional_cues",
            "double_decoding_slang": True,
            "slang_or_irony_examples": ["chạy deadline sấp mặt"],
            "cognitive_mechanisms": ["emotional_contagion"],
            "awareness_risk_level": 3,
            "credibility_flag": "personal_opinion",
            "key_narratives": ["Áp lực đồ án sinh viên HUST"],
            "recommended_guidance_angle": "Hỗ trợ kỹ năng quản lý thời gian từ CTSV",
            "rationale": "Fallback NIM hoạt động chính xác khi Gemini quá tải.",
        },
        ensure_ascii=False,
    )

    class FailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("503 UNAVAILABLE")

    class FakeGenaiClient:
        def __init__(self, **kwargs) -> None:
            self.models = FailingModels()

    class FakeNimCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=nim_json))]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            self.chat = SimpleNamespace(completions=FakeNimCompletions())

    fake_types = SimpleNamespace(GenerateContentConfig=lambda **kw: SimpleNamespace(**kw))
    fake_genai_pkg = SimpleNamespace(Client=FakeGenaiClient, types=fake_types)
    fake_google_pkg = SimpleNamespace(genai=fake_genai_pkg)

    monkeypatch.setitem(sys.modules, "google", fake_google_pkg)
    monkeypatch.setitem(sys.modules, "google.genai", fake_genai_pkg)
    monkeypatch.setitem(sys.modules, "google.genai.types", fake_types)
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.delenv("KIRA_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-gem")
    monkeypatch.setenv("NVIDIA_API_KEY", "test-nim")

    post = ThreadsPost(
        id="999",
        code="AUTO999",
        url="https://www.threads.com/@sv/post/AUTO999",
        author_username="sv",
        text="Sinh viên Bách khoa Hà Nội chạy deadline sấp mặt",
    )
    analyzer = DualLLMAnalyzer(provider="auto", rpm_limit=0, cache_path=tmp_path / "auto.sqlite")
    res = analyzer.classify_post(post, retries=1)
    analyzer.close()

    assert res.ai_provider == "nim"
    assert res.ai is not None
    assert res.ai.b5_category == "B5.1_ap_luc_hoc_tap_doi_song"


def test_dual_llm_kira_primary_mode(monkeypatch, tmp_path: Path) -> None:
    import sys
    from types import SimpleNamespace

    kira_json = json.dumps(
        {
            "is_relevant": True,
            "hust_scope": "direct_hust",
            "b5_category": "B5.10_su_kien_hust_doan_hoi",
            "sentiment": "tich_cuc",
            "elm_processing_route": "central_analytical",
            "double_decoding_slang": False,
            "slang_or_irony_examples": [],
            "cognitive_mechanisms": ["critical_reflection"],
            "awareness_risk_level": 1,
            "credibility_flag": "factual_or_experience",
            "key_narratives": ["Workshop tại HUST"],
            "recommended_guidance_angle": "Lan tỏa hoạt động học thuật chính thống",
            "rationale": "Thông tin sự kiện học thuật rõ ràng tại ĐHBK Hà Nội.",
        }
    )

    class FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=kira_json))]
            )

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            self.base_url = kwargs.get("base_url")
            self.chat = SimpleNamespace(completions=FakeCompletions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setenv("KIRA_API_KEY", "kira_test")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)

    post = ThreadsPost(
        id="1001",
        code="KIRA1001",
        url="https://www.threads.com/@hust/post/KIRA1001",
        author_username="hust",
        text="Workshop Data Engineering tại ĐHBK Hà Nội",
    )
    analyzer = DualLLMAnalyzer(provider="auto", rpm_limit=0, cache_path=tmp_path / "kira.sqlite")
    res = analyzer.classify_post(post, retries=1)
    analyzer.close()

    assert res.ai_provider == "kira"
    assert res.ai_model == "deepseek-v4.1-flash-free"
    assert res.ai is not None
    assert res.ai.b5_category == "B5.10_su_kien_hust_doan_hoi"


def test_v3_user_filter_short_media_and_web_dork(monkeypatch) -> None:
    import urllib.request
    from threads_hust.filters import is_hust_or_vn_student_user
    from threads_hust.models import UserAccountSummary
    from threads_hust.queries import DEFAULT_QUERIES
    from threads_hust.threads_client import ThreadsClient

    assert "BarcelonaProfileMediaTabRefetchableDirectQuery" in DEFAULT_QUERIES

    hust_user = UserAccountSummary(
        id="u1",
        username="bkc.inhust",
        full_name="CLB Cờ vua Bách khoa Hà Nội",
        url="https://www.threads.com/@bkc.inhust",
    )
    foreign_hustle = UserAccountSummary(
        id="u2",
        username="hustle_heart_4321",
        full_name="Motivation & Hustle Daily",
        biography="Grind every day",
        url="https://www.threads.com/@hustle_heart_4321",
    )
    assert is_hust_or_vn_student_user(hust_user) is True
    assert is_hust_or_vn_student_user(foreign_hustle) is False

    short_img_hust = ThreadsPost(
        id="2001",
        code="IMG2001",
        url="https://www.threads.com/@sv/post/IMG2001",
        author_username="sv",
        text="SVBK K69 TQB",
        media_type="image",
        metrics=PostMetrics(like_count=150),
    )
    assert classify_heuristic_bucket(short_img_hust)[0] == "direct_hust_candidate"
    kept = apply_heuristic_filter([short_img_hust], min_engagement=50)
    assert [p.id for p in kept] == ["2001"]

    class FakeResp:
        def __init__(self, body: str) -> None:
            self._body = body.encode("utf-8")

        def read(self) -> bytes:
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

    fake_ddg = (
        '<a href="https://www.threads.com/@sv/post/DgAAAA111">p1</a>'
        '<a href="https://www.threads.com/%40sv/post/DgBBBB222">p2</a>'
    )
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **kw: FakeResp(fake_ddg))
    client = ThreadsClient(delay_range=(0, 0))
    hits = client.discover_post_codes_from_web(['"Bách khoa Hà Nội"'])
    assert [c for c, _ in hits] == ["DgAAAA111", "DgBBBB222"]


def test_dual_llm_402_fast_failover_and_concurrent_workers(tmp_path: Path, monkeypatch) -> None:
    nim_json = json.dumps(
        {
            "is_relevant": True,
            "hust_scope": "direct_hust",
            "b5_category": "B5.1_ap_luc_hoc_tap_doi_song",
            "sentiment": "trung_tinh",
            "elm_processing_route": "central_analytical",
            "double_decoding_slang": False,
            "slang_or_irony_examples": [],
            "cognitive_mechanisms": ["critical_reflection"],
            "awareness_risk_level": 1,
            "credibility_flag": "factual_or_experience",
            "key_narratives": ["Học tập tại ĐHBK Hà Nội"],
            "recommended_guidance_angle": "Duy trì thói quen kiểm chứng thông tin",
            "rationale": "Test 402 fast failover + parallel workers.",
        }
    )
    calls = {"kira": 0, "nim": 0}

    class FakeOpenAI:
        def __init__(self, **kwargs) -> None:
            is_kira = "kiraai" in str(kwargs.get("base_url") or "")

            class Completions:
                def create(self_inner, **kw):
                    if is_kira:
                        calls["kira"] += 1
                        raise RuntimeError("Error code: 402 - Insufficient VND wallet balance")
                    calls["nim"] += 1
                    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=nim_json))])

            self.chat = SimpleNamespace(completions=Completions())

    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    monkeypatch.setenv("KIRA_API_KEY", "kira_empty")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("NVIDIA_API_KEY", "nim_ok")

    posts = [
        ThreadsPost(
            id=str(3000 + i),
            code=f"PAR{i}",
            url=f"https://www.threads.com/@u/post/PAR{i}",
            author_username=f"u{i}",
            text=f"Sinh viên Bách khoa Hà Nội học tập #{i}",
        )
        for i in range(4)
    ]
    analyzer = DualLLMAnalyzer(provider="auto", rpm_limit=0, cache_path=tmp_path / "par.sqlite")
    results = analyzer.analyze_batch(posts, workers=3)
    analyzer.close()

    assert len(results) == 4
    assert all(r.ai is not None and r.ai_provider == "nim" for r in results)
    assert calls["nim"] == 4
    # On 402 fatal error, each model is tried only once without retry-without-response_format duplication
    assert calls["kira"] <= 3


def test_view_count_extraction_enrichment_sqlite_migration_and_cli(tmp_path: Path, monkeypatch) -> None:
    import sqlite3
    from threads_hust.cli import main as cli_main
    from threads_hust.threads_client import HttpResponse, ThreadsClient

    html_exact = (
        '<script>__d("BarcelonaLoggedOutExpansionGating",[],'
        '{"enable_view_counts":false,"view_counts":70650});</script>'
        '<span>70,6K lượt xem</span>'
    )
    assert extract_view_count_from_html(html_exact) == 70650

    html_null_with_dom = (
        '<script>__d("BarcelonaLoggedOutExpansionGating",[],'
        '{"enable_view_counts":false,"view_counts":null});</script>'
        '<span class="x1yc453h">19,4K lượt xem</span>'
    )
    assert extract_view_count_from_html(html_null_with_dom) == 19400

    html_en_dom = '<span class="v">1.25M views</span>'
    assert extract_view_count_from_html(html_en_dom) == 1_250_000

    raw_with_card = _raw_post(pk="4100", code="PVC4100", username="sv", text="Thống kê view card")
    raw_with_card["text_post_app_info"]["public_view_count_card_attachment_info"] = {"view_count_str": "25400"}
    parsed_card = parse_raw_post(raw_with_card)
    assert parsed_card is not None
    assert parsed_card.metrics.view_count == 25400
    assert parsed_card.metrics.engagement_rate_per_view is not None

    # Test legacy SQLite migration + delta_views computation
    legacy_db = tmp_path / "legacy_state.sqlite"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE posts (
            post_id TEXT PRIMARY KEY, code TEXT NOT NULL, url TEXT NOT NULL,
            first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, post_json TEXT NOT NULL
        );
        CREATE TABLE post_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL,
            captured_at TEXT NOT NULL, captured_epoch REAL NOT NULL,
            like_count INTEGER NOT NULL, reply_count INTEGER NOT NULL,
            repost_count INTEGER NOT NULL, quote_count INTEGER NOT NULL,
            share_count INTEGER, weighted_virality_score INTEGER NOT NULL
        );
        """
    )
    conn.close()

    store = CrawlStateStore(legacy_db)
    p_v1 = ThreadsPost(
        id="4200",
        code="VW4200",
        url="https://www.threads.com/@sv/post/VW4200",
        author_username="sv",
        text="Sinh viên Bách khoa Hà Nội đo view",
        metrics=PostMetrics(like_count=100, reply_count=10, view_count=1000),
    )
    store.record_posts([p_v1])
    store._conn.execute("UPDATE post_snapshots SET captured_epoch = captured_epoch - 7200 WHERE post_id = '4200'")
    store._conn.commit()
    p_v2 = p_v1.model_copy(
        update={"metrics": PostMetrics(like_count=150, reply_count=20, view_count=4600)}
    )
    updated = store.record_posts([p_v2])
    store.close()
    assert updated[0].delta is not None
    assert updated[0].delta.delta_views == 3600

    # Test fetch_post_details + enrich_view_counts + cli enrich-views
    preloader_payload = {
        "require": [
            [
                "RelayPrefetchedStreamCache",
                "next",
                [],
                [
                    "adp_BarcelonaPostPageTargetQueryRelayPreloader_x",
                    {
                        "__bbox": {
                            "result": {
                                "data": {
                                    "media": _raw_post(
                                        pk="4300",
                                        code="SSR4300",
                                        username="huster",
                                        text="Bài viết HUST test view SSR",
                                    )
                                }
                            }
                        }
                    },
                ],
            ]
        ]
    }
    ssr_html = (
        f'<html><script type="application/json">{json.dumps(preloader_payload)}</script>'
        f'<script>__d("BarcelonaLoggedOutExpansionGating",[],{{"enable_view_counts":false,"view_counts":88123}});</script>'
        "</html>"
    )
    monkeypatch.setattr(
        ThreadsClient,
        "_http_get",
        lambda self, url: HttpResponse(200, ssr_html, url),
    )
    client = ThreadsClient(delay_range=(0, 0))
    fetched = client.fetch_post_details("SSR4300")
    assert fetched is not None
    assert fetched.metrics.view_count == 88123

    in_jsonl = tmp_path / "raw_in.jsonl"
    out_jsonl = tmp_path / "raw_out.jsonl"
    save_jsonl(
        [
            ThreadsPost(
                id="4301",
                code="SSR4301",
                url="https://www.threads.com/@huster/post/SSR4301",
                author_username="huster",
                text="Test enrich-views CLI",
            )
        ],
        in_jsonl,
    )
    rc = cli_main(
        [
            "enrich-views",
            "--input",
            str(in_jsonl),
            "--out",
            str(out_jsonl),
            "--state-db",
            str(tmp_path / "cli_state.sqlite"),
        ]
    )
    assert rc == 0
    enriched_lines = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert enriched_lines[0]["metrics"]["view_count"] == 88123


def test_v4_unicode_ca_bundle_and_filtering_precision(tmp_path: Path) -> None:
    from threads_hust.filters import deduplicate_posts, is_vietnamese_text
    from threads_hust.models import ReplySample
    from threads_hust.parser import refresh_post_behavioral_flags
    from threads_hust.threads_client import _resolve_ascii_ca_bundle

    # Create dummy CA bundle inside a non-ASCII Unicode folder
    unicode_dir = tmp_path / "NCKH - cô Quý và những người bạn"
    unicode_dir.mkdir(parents=True)
    dummy_ca = unicode_dir / "cacert.pem"
    dummy_ca.write_text("-----BEGIN CERTIFICATE-----\nTEST\n-----END CERTIFICATE-----\n", encoding="utf-8")
    resolved = _resolve_ascii_ca_bundle(str(dummy_ca))
    assert resolved is not None
    assert resolved.isascii()
    assert Path(resolved).exists()

    # Indonesian post with 'Hermès' must NOT be treated as Vietnamese
    indo = "Menyala Bu Dewan Bebizie! Richard Mille, Patek Philippe, Hermès semua punya. Keren banget ya."
    assert is_vietnamese_text(indo) is False
    assert is_vietnamese_text("Sinh viên Bách khoa Hà Nội chạy deadline") is True
    assert is_vietnamese_text("svbk chay deadline do an o ta quang buu") is True

    # 'sức hust' typo & VNU-HCM must be rejected as likely_noise
    typo_post = ThreadsPost(
        id="9001",
        code="TYP9001",
        url="https://www.threads.com/@a/post/TYP9001",
        author_username="a",
        text="pháo giấy cũng khó mà cưỡng lại được sức hust của mai quang nam",
        metrics=PostMetrics(like_count=10),
    )
    hcm_post = ThreadsPost(
        id="9002",
        code="HCM9002",
        url="https://www.threads.com/@b/post/HCM9002",
        author_username="b",
        text="Đại học Quốc gia TP.HCM VNU-HCM Trường Đại học Bách Khoa cơ sở Dĩ An",
        metrics=PostMetrics(like_count=500),
    )
    real_hust = ThreadsPost(
        id="9003",
        code="HST9003",
        url="https://www.threads.com/@c/post/HST9003",
        author_username="c",
        text="Học ở Đại học Bách khoa Hà Nội cổng Parabol và thư viện Tạ Quang Bửu vui lắm",
        metrics=PostMetrics(like_count=200),
    )
    assert classify_heuristic_bucket(typo_post)[0] == "likely_noise"
    assert classify_heuristic_bucket(hcm_post)[0] == "likely_noise"
    assert classify_heuristic_bucket(real_hust)[0] == "direct_hust_candidate"

    # Dedup metadata merging & affiliate reply detection
    p_a = ThreadsPost(
        id="9004",
        code="DUP9004",
        url="https://www.threads.com/@shop/post/DUP9004",
        author_username="shop",
        text="Tâm sự chuyện đại học sinh viên Hà Nội rất dài để test dedup hash",
        source_surface="platform_feed_vn",
        metrics=PostMetrics(like_count=200, view_count=5000),
    )
    p_b = ThreadsPost(
        id="9005",
        code="DUP9004_B",
        url="https://www.threads.com/@shop/post/DUP9004_B",
        author_username="shop",
        text="Tâm sự chuyện đại học sinh viên Hà Nội rất dài để test dedup hash",
        source_surface="search_keyword_top",
        metrics=PostMetrics(like_count=400),
        replies_sample=[
            ReplySample(id="r1", author_username="shop", text="Link săn sale ở đây nhé s.shopee.vn/abcxyz", like_count=5)
        ],
    )
    refresh_post_behavioral_flags(p_b)
    assert p_b.has_affiliate_link is True
    assert p_b.author_replied_self is True
    deduped = deduplicate_posts([p_a, p_b])
    assert len(deduped) == 1
    assert deduped[0].metrics.like_count == 400
    assert deduped[0].metrics.view_count == 5000
    assert deduped[0].has_affiliate_link is True
    assert set(deduped[0].source_surfaces_seen) >= {"platform_feed_vn", "search_keyword_top"}


def test_v4_crawl_state_migration_stats_and_audit_pipeline(tmp_path: Path) -> None:
    import sqlite3
    from threads_hust.audit import (
        compute_cohens_kappa,
        load_and_apply_verdicts,
        prepare_audit_shards,
        validate_verdict_consistency,
    )
    from threads_hust.cli import main as cli_main
    from threads_hust.storage import export_excel, export_html_dashboard

    # Test legacy DB migration adding published_epoch & fresh age_days filtering
    db_path = tmp_path / "state.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE posts (
            post_id TEXT PRIMARY KEY, code TEXT NOT NULL, url TEXT NOT NULL,
            first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, post_json TEXT NOT NULL
        );
        CREATE TABLE post_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT, post_id TEXT NOT NULL,
            captured_at TEXT NOT NULL, captured_epoch REAL NOT NULL,
            like_count INTEGER NOT NULL, reply_count INTEGER NOT NULL,
            repost_count INTEGER NOT NULL, quote_count INTEGER NOT NULL,
            share_count INTEGER, weighted_virality_score INTEGER NOT NULL
        );
        """
    )
    conn.close()

    now_ep = int(time.time())
    p_recent = ThreadsPost(
        id="7101",
        code="RE7101",
        url="https://www.threads.com/@sv/post/RE7101",
        author_username="sv",
        text="Sinh viên Bách khoa Hà Nội ôn thi giữa kỳ tại thư viện Tạ Quang Bửu",
        published_at="2026-11-20T10:00:00Z",
        published_epoch=now_ep - 10 * 86400,
        source_surface="search_keyword_top",
        metrics=PostMetrics(like_count=350, reply_count=40, view_count=12000),
    )
    p_old = ThreadsPost(
        id="7102",
        code="OL7102",
        url="https://www.threads.com/@old/post/OL7102",
        author_username="old",
        text="Bài viết quá 1 năm trước về đại học",
        published_at="2025-05-01T10:00:00Z",
        published_epoch=now_ep - 400 * 86400,
        source_surface="profile",
        metrics=PostMetrics(like_count=100, reply_count=5),
    )
    store = CrawlStateStore(db_path)
    store.record_posts([p_recent, p_old])
    within_180 = store.list_tracked_posts(limit=None, since_days=180.0)
    stats = store.get_corpus_stats(since_days=180.0)
    store.close()
    assert [p.id for p in within_180] == ["7101"]
    assert stats["total_posts"] == 2
    assert stats["within_window_posts"] == 1

    # Consistency validation catches hallucinated slang quote & non-HUST miscoding
    bad_ai = AIAnalysisResult(
        is_relevant=True,
        hust_scope="direct_hust",
        b5_category="B5.2_boc_phot_drama",
        sentiment="tieu_cuc",
        elm_processing_route="peripheral_emotional_cues",
        double_decoding_slang=True,
        slang_or_irony_examples=["câu bịa không hề có trong bài"],
        cognitive_mechanisms=["emotional_contagion"],
        awareness_risk_level=4,
        credibility_flag="personal_opinion",
        key_narratives=["Test"],
        recommended_guidance_angle="Test",
        rationale="Test",
    )
    anoms = validate_verdict_consistency(p_recent, bad_ai)
    assert any(a.rule == "ungrounded_slang_quote" and a.severity == "error" for a in anoms)

    # Exact Cohen's Kappa check
    assert compute_cohens_kappa(["a", "b", "a", "b"], ["a", "b", "a", "b"]) == 1.0
    k_val = compute_cohens_kappa(["a", "a", "b", "b"], ["a", "b", "b", "b"])
    assert k_val is not None and 0.4 <= k_val <= 0.6

    # Full audit-prepare -> verdict -> audit-finalize CLI + 11 sheets + HTML dashboard
    raw_path = tmp_path / "raw_posts.jsonl"
    p_noise = ThreadsPost(
        id="7103",
        code="NS7103",
        url="https://www.threads.com/@indo/post/NS7103",
        author_username="indo",
        text="Menyala Bu Dewan Bebizie semua punya",
        published_at="2026-11-21T10:00:00Z",
        published_epoch=now_ep - 9 * 86400,
        source_surface="platform_feed_vn",
        metrics=PostMetrics(like_count=5000),
    )
    save_jsonl([p_recent, p_noise], raw_path)

    shards_dir = tmp_path / "shards"
    rc_prep = cli_main(
        ["audit-prepare", "--input", str(raw_path), "--out-dir", str(shards_dir), "--target-count", "0", "--shard-size", "10"]
    )
    assert rc_prep == 0
    assert (shards_dir / "manifest.json").exists()
    assert (shards_dir / "RUBRIC.md").exists()

    verdicts_dir = tmp_path / "verdicts"
    verdicts_dir.mkdir(parents=True)
    v_lines = [
        {
            "post_id": "7101",
            "code": "RE7101",
            "ai": {
                "is_relevant": True,
                "hust_scope": "direct_hust",
                "b5_category": "B5.1_ap_luc_hoc_tap_doi_song",
                "sentiment": "hon_hop_tranh_cai",
                "elm_processing_route": "central_analytical",
                "double_decoding_slang": False,
                "slang_or_irony_examples": [],
                "cognitive_mechanisms": ["critical_reflection"],
                "awareness_risk_level": 2,
                "credibility_flag": "factual_or_experience",
                "key_narratives": ["Sinh viên HUST ôn thi tại Tạ Quang Bửu"],
                "recommended_guidance_angle": "Hỗ trợ học tập theo Quy chế 2727/QĐ-ĐHBK",
                "rationale": "Chia sẻ trải nghiệm ôn thi thực tế tại HUST.",
            },
            "audit_status": "agent_verified",
            "audit_confidence": 0.98,
        },
        {
            "post_id": "7103",
            "code": "NS7103",
            "ai": {
                "is_relevant": False,
                "hust_scope": "noise_unrelated",
                "b5_category": "B5.8_thoi_su_xa_hoi",
                "sentiment": "trung_tinh",
                "elm_processing_route": "peripheral_emotional_cues",
                "double_decoding_slang": False,
                "slang_or_irony_examples": [],
                "cognitive_mechanisms": ["social_proof_bandwagon"],
                "awareness_risk_level": 1,
                "credibility_flag": "personal_opinion",
                "key_narratives": ["Bài tiếng Indonesia ngoài phạm vi"],
                "recommended_guidance_angle": "Loại nhiễu ngoại ngữ",
                "rationale": "Nội dung tiếng Indonesia không liên quan sinh viên Việt Nam.",
            },
            "audit_status": "rejected_noise",
            "audit_confidence": 0.99,
        },
    ]
    (verdicts_dir / "verdict_01.jsonl").write_text(
        "\n".join(json.dumps(x, ensure_ascii=False) for x in v_lines), encoding="utf-8"
    )

    out_xlsx = tmp_path / "v4_verified.xlsx"
    out_md = tmp_path / "v4_verified.md"
    out_ev = tmp_path / "v4_evidence.md"
    out_html = tmp_path / "v4_dashboard.html"
    out_qa = tmp_path / "v4_qa.json"
    out_jsonl = tmp_path / "v4_verified.jsonl"

    rc_fin = cli_main(
        [
            "audit-finalize",
            "--input",
            str(raw_path),
            "--verdicts",
            str(verdicts_dir),
            "--no-cache-write",
            "--compare-cache",
            str(tmp_path / "missing_cache.sqlite"),
            "--strict",
            "--out-jsonl",
            str(out_jsonl),
            "--out-xlsx",
            str(out_xlsx),
            "--out-md",
            str(out_md),
            "--out-evidence",
            str(out_ev),
            "--out-html",
            str(out_html),
            "--out-qa",
            str(out_qa),
        ]
    )
    assert rc_fin == 0
    wb = openpyxl.load_workbook(out_xlsx)
    assert len(wb.sheetnames) == 11
    assert {"Monthly_Trends_6M", "ELM_Cognitive_Matrix", "Media_Hybridity_Stats", "Audit_QA_Log"} <= set(wb.sheetnames)
    assert wb["Filtered_Relevant"].max_row == 2
    assert wb["HUST_Direct"].max_row == 2
    html_text = out_html.read_text(encoding="utf-8")
    assert "Threads HUST NCKH 2026-2027" in html_text
    assert "RE7101" in html_text
    assert "NS7103" not in html_text  # noise excluded from dashboard relevant view

    rc_stats = cli_main(["db-stats", "--state-db", str(db_path), "--json"])
    assert rc_stats == 0


def test_v5_four_stage_dedup_and_noise_precision(tmp_path: Path) -> None:
    from threads_hust.filters import (
        deduplicate_analyzed_posts,
        deduplicate_posts,
        is_hust_or_vn_student_user,
        normalize_text_for_dedup,
    )
    from threads_hust.models import AnalyzedPost, ReplySample, UserAccountSummary
    from threads_hust.parser import code_to_id, extract_code_from_ref

    # URL/query parsing & invalid shortcode error handling
    assert extract_code_from_ref("https://www.threads.com/t/DdZ7sQvkTFn?x=1") == "DdZ7sQvkTFn"
    assert code_to_id("DdZ7sQvkTFn") == "3988481471392330087"
    try:
        code_to_id("bad!code")
        assert False, "Expected ValueError on invalid shortcode"
    except ValueError:
        pass

    # Normalization strips URLs, hashtags, mentions, phone numbers, hype prefixes, and serial numbers
    n1 = normalize_text_for_dedup("📢📢📢Hót: Đại học Bách khoa Hà Nội bỏ XTTN năm 2027 #HUST https://t.co/abc")
    n2 = normalize_text_for_dedup("Đại học Bách khoa Hà Nội bỏ XTTN năm 2027 @svbk")
    assert n1 == n2
    assert normalize_text_for_dedup("Ngày 4 chờ HUST nổ tung") == normalize_text_for_dedup("Ngày 6 chờ HUST nổ tung")

    # Stage 1-3 dedup: same-author template, cross-author copy-paste, pure repost, and metadata merge
    p_orig = ThreadsPost(
        id="5001",
        code="ORIG1",
        url="https://www.threads.com/@thayductoan/post/ORIG1",
        author_username="thayductoan",
        text="Đại học Bách khoa Hà Nội bỏ phương thức xét tuyển tài năng. Giảm điểm cộng IELTS năm 2027 chỉ còn 0,1 điểm.",
        source_surface="search_keyword_top",
        metrics=PostMetrics(like_count=200, reply_count=10, view_count=5000),
        replies_sample=[ReplySample(id="r1", author_username="u1", text="Chuẩn ạ", like_count=3)],
    )
    p_copy = ThreadsPost(
        id="5002",
        code="COPY2",
        url="https://www.threads.com/@yan_min_juc/post/COPY2",
        author_username="yan_min_juc",
        text="📢📢📢Hót: Đại học Bách khoa Hà Nội bỏ phương thức xét tuyển tài năng. Giảm điểm cộng IELTS năm 2027 chỉ còn 0,1 điểm. #HUST",
        source_surface="search_tag_top",
        metrics=PostMetrics(like_count=120, reply_count=15, share_count=25),
        replies_sample=[ReplySample(id="r2", author_username="u2", text="Căng thật", like_count=9)],
    )
    p_repost_a = ThreadsPost(
        id="5003",
        code="REP1",
        url="https://www.threads.com/@a/post/REP1",
        author_username="a",
        text="",
        media_type="repost",
        reposted_text="Sinh viên Bách khoa Hà Nội thức đêm chạy đồ án tốt nghiệp tại Tạ Quang Bửu",
        metrics=PostMetrics(like_count=80),
    )
    p_repost_b = ThreadsPost(
        id="5004",
        code="REP2",
        url="https://www.threads.com/@b/post/REP2",
        author_username="b",
        text="",
        media_type="repost",
        reposted_text="Sinh viên Bách khoa Hà Nội thức đêm chạy đồ án tốt nghiệp tại Tạ Quang Bửu",
        metrics=PostMetrics(like_count=40),
    )
    p_short_a = ThreadsPost(
        id="5005",
        code="SH1",
        url="https://www.threads.com/@sv1/post/SH1",
        author_username="sv1",
        text="Mới nhận phòng ktx",
        media_type="image",
        metrics=PostMetrics(like_count=500),
    )
    p_short_b = ThreadsPost(
        id="5006",
        code="SH2",
        url="https://www.threads.com/@sv2/post/SH2",
        author_username="sv2",
        text="Mới nhận phòng ktx",
        media_type="image",
        metrics=PostMetrics(like_count=300),
    )
    deduped = deduplicate_posts([p_orig, p_copy, p_repost_a, p_repost_b, p_short_a, p_short_b])
    assert len(deduped) == 4  # p_copy merged into p_orig, p_repost_b merged into p_repost_a, short posts from distinct authors preserved
    merged_orig = next(p for p in deduped if p.id == "5001")
    assert merged_orig.duplicate_cluster_size == 2
    assert "COPY2" in merged_orig.merged_codes
    assert merged_orig.metrics.reply_count == 15
    assert merged_orig.metrics.share_count == 25
    assert merged_orig.metrics.view_count == 5000
    assert [r.id for r in merged_orig.replies_sample] == ["r2", "r1"]

    # Commercial Hanoi shops, phone classifieds, and DUT/Đà Nẵng must be rejected as likely_noise
    flower_shop = ThreadsPost(
        id="5010",
        code="FLW1",
        url="https://www.threads.com/@tiemhoanhomydinh/post/FLW1",
        author_username="tiemhoanhomydinh",
        text="Khách có hẹn em có hoa. Giá siêu mềm 300k sẵn ship Mỹ Đình Hà Nội hotline/zalo 0393362116",
        metrics=PostMetrics(like_count=50),
    )
    iphone_sale = ThreadsPost(
        id="5011",
        code="IPH1",
        url="https://www.threads.com/@pvc/post/IPH1",
        author_username="pvc",
        text="Thanh lý 17air-256gb mua viettel store. Giao dịch trực tiếp ở Hải Phòng hoặc Hà Nội ạ.",
        metrics=PostMetrics(like_count=50),
    )
    dut_rental = ThreadsPost(
        id="5012",
        code="DUT1",
        url="https://www.threads.com/@tr/post/DUT1",
        author_username="tr",
        text="Tìm trọ 3 người gần ĐH Bách Khoa gần chợ Thanh Vinh KCN Hòa Khánh giá 3.8tr/tháng inbox/zalo 0935694903",
        metrics=PostMetrics(like_count=20),
    )
    assert classify_heuristic_bucket(flower_shop)[0] == "likely_noise"
    assert classify_heuristic_bucket(iphone_sale)[0] == "likely_noise"
    assert classify_heuristic_bucket(dut_rental)[0] == "likely_noise"
    assert is_hust_or_vn_student_user(
        UserAccountSummary(
            id="u_shop",
            username="lotteworldaquarium_hanoi",
            full_name="Lotte World Aquarium Hanoi",
            url="https://www.threads.com/@lotteworldaquarium_hanoi",
        )
    ) is False

    # deduplicate_analyzed_posts preserves agent_verified over unverified duplicates
    ap_unver = AnalyzedPost(post=p_copy, audit_status="unverified")
    ap_ver = AnalyzedPost(
        post=p_orig,
        ai=AIAnalysisResult(
            is_relevant=True,
            hust_scope="direct_hust",
            b5_category="B5.10_su_kien_hust_doan_hoi",
            sentiment="hon_hop_tranh_cai",
            elm_processing_route="central_analytical",
            double_decoding_slang=False,
            slang_or_irony_examples=[],
            cognitive_mechanisms=["critical_reflection"],
            awareness_risk_level=2,
            credibility_flag="factual_or_experience",
            key_narratives=["Tuyển sinh HUST 2027"],
            recommended_guidance_angle="Theo dõi kênh chính thống HUST",
            rationale="Tin tuyển sinh HUST.",
        ),
        audit_status="agent_verified",
    )
    deduped_ap = deduplicate_analyzed_posts([ap_unver, ap_ver])
    assert len(deduped_ap) == 1
    assert deduped_ap[0].audit_status == "agent_verified"


def test_v5_unicode_safety_db_compaction_and_client_parallel(tmp_path: Path, monkeypatch) -> None:
    from threads_hust.cli import main as cli_main
    from threads_hust.threads_client import HttpResponse, ThreadsClient

    # Unicode U+2028 / U+2029 and openpyxl illegal control chars must be sanitized cleanly
    p_weird = ThreadsPost(
        id="6001",
        code="UNI6001",
        url="https://www.threads.com/@sv/post/UNI6001",
        author_username="sv",
        text="Sinh viên Bách khoa Hà Nội\u2028chạy deadline\x07đồ án",
        metrics=PostMetrics(like_count=120, reply_count=10),
    )
    weird_jsonl = tmp_path / "weird.jsonl"
    save_jsonl([p_weird], weird_jsonl)
    raw_content = weird_jsonl.read_text(encoding="utf-8")
    assert "\u2028" not in raw_content
    assert len(raw_content.splitlines()) == 1
    loaded_weird = load_analyzed_jsonl(weird_jsonl)
    xlsx_out = export_excel(loaded_weird, tmp_path / "clean.xlsx")
    assert xlsx_out.exists()

    # CrawlStateStore.compact_and_deduplicate + CLI `dedup`
    db_path = tmp_path / "state_v5.sqlite"
    store = CrawlStateStore(db_path)
    p_dup_a = ThreadsPost(
        id="6101",
        code="DB1",
        url="https://www.threads.com/@a/post/DB1",
        author_username="a",
        text="Thông báo tuyển sinh Đại học Bách khoa Hà Nội năm 2027 chính thức",
        metrics=PostMetrics(like_count=300),
    )
    p_dup_b = ThreadsPost(
        id="6102",
        code="DB2",
        url="https://www.threads.com/@b/post/DB2",
        author_username="b",
        text="Thông báo tuyển sinh Đại học Bách khoa Hà Nội năm 2027 chính thức #HUST",
        metrics=PostMetrics(like_count=100),
    )
    store.record_posts([p_dup_a, p_dup_b])
    store.close()

    rc_dedup = cli_main(["dedup", "--clean-state-db", "--state-db", str(db_path)])
    assert rc_dedup == 0
    store2 = CrawlStateStore(db_path)
    stats = store2.get_corpus_stats(since_days=180.0)
    store2.close()
    assert stats["total_posts"] == 1

    # ThreadsClient: crawl_related_posts skips fetch_post_details when owner_id is supplied
    client = ThreadsClient(delay_range=(0, 0))
    calls = {"get": 0, "graphql": 0}
    monkeypatch.setattr(
        client,
        "_http_get",
        lambda url: calls.__setitem__("get", calls["get"] + 1) or HttpResponse(200, "", url),
    )
    monkeypatch.setattr(
        client,
        "graphql",
        lambda q_name, **kw: calls.__setitem__("graphql", calls["graphql"] + 1) or {"relatedPosts": {"threads": []}, "ownerThreads": {"edges": []}},
    )
    seed_post = ThreadsPost(
        id="6201",
        code="SD6201",
        url="https://www.threads.com/@sv/post/SD6201",
        author_username="sv",
        author_id="99999",
        text="Seed post HUST",
    )
    client.crawl_related_batch([seed_post], owner_posts_count=4, skip_owner_threads=True, workers=2)
    assert calls["get"] == 0
    assert calls["graphql"] == 1

    # crawl_post_replies stops early on variant 0 when expected_reply_count is met and caches view_count
    rep_gets = {"count": 0}
    rep_html = (
        '<script>__d("BarcelonaLoggedOutExpansionGating",[],{"enable_view_counts":false,"view_counts":45000});</script>'
        '<script type="application/json">'
        + json.dumps(
            {
                "require": [
                    [
                        "RelayPrefetchedStreamCache",
                        "next",
                        [],
                        [
                            "adp_BarcelonaPostPageDownwardQueryRelayPreloader_1",
                            {
                                "__bbox": {
                                    "result": {
                                        "data": {
                                            "media": {
                                                "text_post_app_info": {
                                                    "direct_replies": {
                                                        "edges": [
                                                            {
                                                                "node": {
                                                                    "thread_items": [
                                                                        {
                                                                            "post": _raw_post(
                                                                                pk="7771",
                                                                                code="R7771",
                                                                                username="u_rep",
                                                                                text="Bình luận chuẩn HUST",
                                                                            )
                                                                        }
                                                                    ]
                                                                }
                                                            }
                                                        ]
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }
                            },
                        ],
                    ]
                ]
            }
        )
        + "</script>"
    )

    def _fake_rep_get(url: str) -> HttpResponse:
        rep_gets["count"] += 1
        return HttpResponse(200, rep_html, url)

    monkeypatch.setattr(client, "_http_get", _fake_rep_get)
    p_need_rep = ThreadsPost(
        id="6301",
        code="RP6301",
        url="https://www.threads.com/@sv/post/RP6301",
        author_username="sv",
        text="Bài viết HUST cần lấy reply",
        metrics=PostMetrics(like_count=100, reply_count=1),
    )
    enriched = client.enrich_replies_batch([p_need_rep], max_posts=5, max_replies=20, workers=2)
    assert enriched == 1
    assert rep_gets["count"] == 1
    assert p_need_rep.metrics.view_count == 45000


def test_v6_resilience_two_arm_comments_and_stats(tmp_path: Path) -> None:
    from threads_hust.filters import (
        detect_hust_commenter_signals,
        extract_unique_comments,
        filter_for_arm,
    )
    from threads_hust.models import (
        AnalyzedComment,
        AnalyzedPost,
        CommentAnalysisResult,
        ReplySample,
    )
    from threads_hust.resilience import (
        AdaptiveTokenBucket,
        SimHashIndex,
        SurfaceCircuitBreaker,
        TLSFingerprintPool,
        compute_simhash64,
        hamming_distance64,
    )
    from threads_hust.two_arm import (
        chi_square_2xk,
        compare_two_arms,
        compute_dual_weighted_b5,
        export_arm_excel,
        export_two_arm_comparison_excel,
        export_two_arm_dashboard_html,
        export_two_arm_markdown,
        mann_whitney_u_test,
        two_proportion_z_test,
        wilson_ci,
    )

    # 1. Resilience primitives (Crawlee AIMD + Circuit Breaker + TLS pool + SimHash LSH)
    bucket = AdaptiveTokenBucket(base_rps=4.0, min_rps=0.5, max_rps=8.0, burst=2.0)
    assert bucket.acquire(1.0) >= 0.0
    bucket.on_throttle(retry_after=0.01)
    assert bucket.stats()["current_rps"] == 2.0
    for _ in range(3):
        bucket.on_success()
    assert bucket.stats()["current_rps"] > 2.0

    cb = SurfaceCircuitBreaker(failure_threshold=2, reset_timeout=2.0)
    assert cb.allow("graphql") is True
    assert cb.record_failure("graphql") is False
    assert cb.record_failure("graphql") is True
    assert cb.allow("graphql") is False
    cb.record_success("graphql")
    assert cb.allow("graphql") is True

    tls_pool = TLSFingerprintPool()
    i1 = tls_pool.next_identity()
    i2 = tls_pool.next_identity()
    assert i1.impersonate != i2.impersonate or i1.impersonate == "chrome"

    h1 = compute_simhash64("Sinh viên Đại học Bách khoa Hà Nội bàn luận đề án tuyển sinh TSA năm 2027 rất sôi nổi")
    h2 = compute_simhash64("Sinh viên Đại học Bách khoa Hà Nội bàn luận đề án tuyển sinh TSA năm 2027 cực sôi nổi")
    assert hamming_distance64(h1, h2) <= 12
    idx = SimHashIndex(max_distance=3)
    idx.add("p1", h1)
    assert idx.find_near_duplicate(h1) == "p1"

    # 2. Two-Arm strict isolation (Arm 1 HUST vs Arm 2 Community) + Unique Commenter extraction
    p_hust = ThreadsPost(
        id="8001",
        code="A1HUST1",
        url="https://www.threads.com/@sv_bk/post/A1HUST1",
        author_username="sv_bk",
        text="Sinh viên Bách khoa Hà Nội K69 học Giải tích ở tòa D3-5 áp lực thật sự mọi người ơi",
        source_surface="search_keyword_top",
        age_days=5.0,
        metrics=PostMetrics(like_count=1200, reply_count=80, repost_count=40, view_count=120000),
        replies_sample=[
            ReplySample(id="r1", author_username="sv_bk", text="Tự cmt thêm nè", like_count=10),
            ReplySample(id="r2", author_username="k68_soict", text="K68 SOICT đây, hồi năm nhất học ở Tạ Quang Bửu cũng sấp mặt", like_count=90),
            ReplySample(id="r3", author_username="k68_soict", text="Cmt thứ 2 của cùng nick phải bị khử trùng độc lập", like_count=5),
            ReplySample(id="r4", author_username="user_hust2", text="Cứ bình tĩnh ôn đề cũ là qua môn thôi bạn ơi", like_count=35),
        ],
    )
    p_comm = ThreadsPost(
        id="8002",
        code="A2COMM1",
        url="https://www.threads.com/@genz_vn/post/A2COMM1",
        author_username="genz_vn",
        text="Đi làm văn phòng lương 12 triệu ở thành phố lớn có bị FOMO quá không mọi người",
        source_surface="platform_feed_vn",
        age_days=3.0,
        metrics=PostMetrics(like_count=2500, reply_count=140, repost_count=95, view_count=250000),
        replies_sample=[
            ReplySample(id="r5", author_username="worker_vn", text="Đừng nghe mấy bài flex lương trên mạng, toàn phông bạt thôi", like_count=150),
            ReplySample(id="r6", author_username="reader_vn", text="Đọc mấy bài này thấy áp lực ngang =)))", like_count=60),
        ],
    )

    arm1_filtered = filter_for_arm([p_hust, p_comm], arm="arm1_hust")
    arm2_filtered = filter_for_arm([p_hust, p_comm], arm="arm2_community")
    assert [p.id for p in arm1_filtered] == ["8001"]
    assert [p.id for p in arm2_filtered] == ["8002"]

    score_h, sigs_h = detect_hust_commenter_signals("K68 SOICT học ở Tạ Quang Bửu", "k68_soict", parent_is_hust=True)
    assert score_h >= 70.0 and "soict" in sigs_h

    arm1_cmts = extract_unique_comments(arm1_filtered, arm="arm1_hust", exclude_post_author=True, dedup_by_commenter=True)
    assert len(arm1_cmts) == 2  # self-reply excluded + k68_soict deduplicated to 1 unique commenter!
    assert {c.commenter_username for c in arm1_cmts} == {"k68_soict", "user_hust2"}

    arm2_cmts = extract_unique_comments(arm2_filtered, arm="arm2_community", exclude_post_author=True, dedup_by_commenter=True)
    assert len(arm2_cmts) == 2

    # 3. Statistical functions & Two-Arm exports
    lo, hi = wilson_ci(50, 100)
    assert 39.0 < lo < 42.0 and 58.0 < hi < 61.0
    zt = two_proportion_z_test(60, 100, 30, 100)
    assert zt["significant_05"] is True
    chi = chi_square_2xk([50, 10], [15, 45])
    assert chi["significant_05"] is True and chi["cramers_v"] > 0.4
    mwu = mann_whitney_u_test([1, 2, 2, 3], [4, 5, 5, 5])
    assert mwu["p_value"] < 0.05

    a1_ap = [
        AnalyzedPost(
            post=p_hust,
            ai=AIAnalysisResult(
                is_relevant=True,
                hust_scope="direct_hust",
                b5_category="B5.1_ap_luc_hoc_tap_doi_song",
                sentiment="hon_hop_tranh_cai",
                elm_processing_route="mixed_processing",
                double_decoding_slang=False,
                slang_or_irony_examples=[],
                cognitive_mechanisms=["emotional_contagion"],
                awareness_risk_level=2,
                credibility_flag="factual_or_experience",
                key_narratives=["Áp lực học phần đại cương HUST"],
                recommended_guidance_angle="ĐH1 hỗ trợ học tập",
                rationale="Chia sẻ thực tế của SV HUST.",
            ),
        )
    ]
    a2_ap = [
        AnalyzedPost(
            post=p_comm,
            ai=AIAnalysisResult(
                is_relevant=True,
                hust_scope="vietnam_viral_trend",
                b5_category="B5.5_flexing_thanh_tich_tai_chinh",
                sentiment="tieu_cuc",
                elm_processing_route="peripheral_emotional_cues",
                double_decoding_slang=True,
                slang_or_irony_examples=["FOMO"],
                cognitive_mechanisms=["fomo_comparison"],
                awareness_risk_level=4,
                credibility_flag="personal_opinion",
                key_narratives=["Áp lực lương trên Threads"],
                recommended_guidance_angle="ĐH2 kỹ năng phản biện",
                rationale="Bài kích thích so sánh thu nhập.",
            ),
        )
    ]
    a1_ac = [
        AnalyzedComment(
            comment=c,
            ai=CommentAnalysisResult(
                is_valid_opinion=True,
                is_hust_student_likely="high",
                stance_toward_post="agree_amplify",
                sentiment="trung_tinh",
                elm_processing_route="central_analytical",
                double_decoding_slang=False,
                slang_or_irony_examples=[],
                cognitive_mechanisms=["critical_reflection"],
                awareness_risk_level=1,
                rationale="Chia sẻ kinh nghiệm thật.",
            ),
        )
        for c in arm1_cmts
    ]
    a2_ac = [
        AnalyzedComment(
            comment=c,
            ai=CommentAnalysisResult(
                is_valid_opinion=True,
                is_hust_student_likely="non_hust",
                stance_toward_post="disagree_critique",
                sentiment="hon_hop_tranh_cai",
                elm_processing_route="peripheral_emotional_cues",
                double_decoding_slang=True,
                slang_or_irony_examples=["phông bạt"],
                cognitive_mechanisms=["fomo_comparison"],
                awareness_risk_level=3,
                rationale="Phản ứng trước bài flex lương.",
            ),
        )
        for c in arm2_cmts
    ]

    dual_b5 = compute_dual_weighted_b5(a1_ap)
    assert any(r["b5_code"] == "B5.1_ap_luc_hoc_tap_doi_song" and r["view_weighted_share_pct"] == 100.0 for r in dual_b5)

    cmp = compare_two_arms(a1_ap, a1_ac, a2_ap, a2_ac)
    assert cmp["independence_check"]["is_post_disjoint"] is True
    assert export_arm_excel(a1_ap, a1_ac, tmp_path / "a1.xlsx", arm_label="Arm 1").exists()
    assert export_two_arm_comparison_excel(cmp, tmp_path / "cmp.xlsx").exists()
    assert export_two_arm_markdown(cmp, tmp_path / "cmp.md").exists()
    assert export_two_arm_dashboard_html(cmp, tmp_path / "cmp.html").exists()
