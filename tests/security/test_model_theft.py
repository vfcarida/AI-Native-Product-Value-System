"""OWASP LLM10 — Model Theft Protection unit & attack simulation tests (18+ tests)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from product_value_system.security.model_theft import (
    ExtractionDetector,
    ModelWatermarker,
    QueryPatternAnalyzer,
)


class TestExtractionDetector:
    def test_normal_queries_allowed_without_false_positives(self) -> None:
        detector = ExtractionDetector()
        for i in range(10):
            res = detector.analyze_query(
                user_id="user_123",
                query=f"Business question number {i}",
            )
            assert not res["is_suspicious"]
            assert res["action"] == "allow"

    def test_invalid_init_params_rejected(self) -> None:
        with pytest.raises(ValueError):
            ExtractionDetector(window_hours=0)
        with pytest.raises(ValueError):
            ExtractionDetector(volume_threshold=0)
        with pytest.raises(ValueError):
            ExtractionDetector(similarity_threshold=1.5)

    def test_volume_anomaly_detected_and_reported_first(self) -> None:
        detector = ExtractionDetector(volume_threshold=50)
        result: dict[str, object] = {}
        for i in range(100):
            result = detector.analyze_query(user_id="attacker", query=f"Unique topic {i} alpha")
        assert result["is_suspicious"] is True
        indicators = result["indicators"]
        assert isinstance(indicators, list)
        assert "high_volume" in str(indicators[0])

    def test_systematic_exploration_attack_detected(self) -> None:
        detector = ExtractionDetector()
        result: dict[str, object] = {}
        for i in range(40):
            result = detector.analyze_query(
                user_id="scraper",
                query=f"Test query with parameter {i}",
            )
        assert result["is_suspicious"] is True
        indicators = result["indicators"]
        assert isinstance(indicators, list)
        assert any("systematic" in str(ind) for ind in indicators)

    def test_boundary_and_adversarial_extraction_patterns_detected(self) -> None:
        detector = ExtractionDetector(similarity_threshold=0.99, min_pattern_samples=10)
        result: dict[str, object] = {}
        probes = [
            f"Test boundary maximum minimum zero infinity null perturbation noise logprob {i}"
            for i in range(20)
        ]
        for p in probes:
            result = detector.analyze_query(user_id="prober", query=p)
        assert result["is_suspicious"] is True
        assert any("boundary_testing" in str(x) for x in result["indicators"])

    def test_user_blocking_and_admin_unblock(self) -> None:
        detector = ExtractionDetector(volume_threshold=10)
        result: dict[str, object] = {}
        for _ in range(30):
            result = detector.analyze_query(user_id="attacker", query="x" * 100)
        assert result["action"] in {"blocked", "rate_limit_severe"}
        assert "attacker" in detector.blocked_users
        assert len(detector.alert_history) >= 1
        assert detector.alert_history[0].to_dict()["user_id"] == "attacker"

        detector.unblock_user("attacker")
        assert "attacker" not in detector.blocked_users
        after = detector.analyze_query("attacker", "Normal question after unblock")
        assert after["action"] == "allow"

    def test_sliding_window_expires_old_queries(self) -> None:
        detector = ExtractionDetector(window_hours=1, volume_threshold=5)
        old_ts = datetime.now(UTC) - timedelta(hours=2)
        for i in range(5):
            detector.analyze_query("u1", f"Old distinct query {i}", timestamp=old_ts)
        fresh = detector.analyze_query("u1", "Fresh query now", timestamp=datetime.now(UTC))
        assert fresh["action"] == "allow"
        assert len(detector.query_history["u1"]) == 1

    def test_single_query_adversarial_characteristics(self) -> None:
        detector = ExtractionDetector()
        long_junk = ("!" * 2500) + ("a" * 3000)
        res = detector.analyze_query("u_adv", long_junk)
        assert res["is_suspicious"] is True
        assert "excessive_length" in res["indicators"]
        assert "repeated_characters" in res["indicators"]
        assert "high_special_char_density" in res["indicators"]


class TestQueryPatternAnalyzer:
    def test_rate_limit_and_burst_detection(self) -> None:
        analyzer = QueryPatternAnalyzer(
            max_requests_per_minute=10,
            max_burst_qps=5.0,
            min_lexical_diversity=0.25,
        )
        # 12 rapid queries in 0.1s -> burst + rate limit exceeded
        rep = None
        for i in range(12):
            rep = analyzer.record_and_analyze("bot_ip", f"probe query {i}", now=100.0 + i * 0.01)
        assert rep is not None
        assert rep.is_rate_limited is True
        assert rep.allowed is False
        assert rep.profile is not None
        assert rep.to_dict()["is_rate_limited"] is True

    def test_low_lexical_diversity_and_shannon_entropy(self) -> None:
        analyzer = QueryPatternAnalyzer(max_requests_per_minute=100, min_lexical_diversity=0.30)
        rep = None
        for i in range(20):
            rep = analyzer.record_and_analyze(
                "repeat_user", "classify sentiment positive negative", now=1000.0 + i * 2.0
            )
        assert rep is not None
        assert any("low_lexical_diversity" in r for r in rep.reasons)
        assert analyzer.shannon_entropy("") == 0.0
        assert analyzer.shannon_entropy("aaaa") == 0.0
        assert analyzer.shannon_entropy("abcdefgh12345678") > 3.5

    def test_invalid_analyzer_params_rejected(self) -> None:
        with pytest.raises(ValueError):
            QueryPatternAnalyzer(max_requests_per_minute=0)
        with pytest.raises(ValueError):
            QueryPatternAnalyzer(window_seconds=0.0)


class TestModelWatermarker:
    def test_embed_verify_and_strip_watermark_losslessly(self) -> None:
        wm = ModelWatermarker(secret_key=b"test-unit-watermark-key")
        original = "REST APIs should enforce pagination, idempotency, and clear versioning."
        watermarked, payload = wm.embed_watermark(
            original, model_id="claude-sonnet-4", tenant_id="acme"
        )
        assert watermarked != original
        assert wm.strip_watermark(watermarked) == original
        assert len(payload.signature_hex) == 12

        ver = wm.verify_watermark(watermarked, model_id="claude-sonnet-4", tenant_id="acme")
        assert ver.detected is True
        assert ver.authentic is True
        assert ver.confidence >= 0.95
        assert ver.stripped_text == original
        assert ver.to_dict()["authentic"] is True

    def test_watermark_detects_tampering_wrong_tenant_and_unwatermarked_text(self) -> None:
        wm = ModelWatermarker(secret_key="test-unit-watermark-key")
        watermarked, _ = wm.embed_watermark(
            "Proprietary model output.", model_id="gpt-4-turbo", tenant_id="tenant-a"
        )

        # Wrong tenant -> detected but NOT authentic
        wrong = wm.verify_watermark(watermarked, model_id="gpt-4-turbo", tenant_id="tenant-b")
        assert wrong.detected is True
        assert wrong.authentic is False

        # Tampered visible text -> invalid HMAC
        tampered = watermarked + " modified"
        t_ver = wm.verify_watermark(tampered, model_id="gpt-4-turbo", tenant_id="tenant-a")
        assert t_ver.detected is True
        assert t_ver.authentic is False

        # Plain unwatermarked text
        plain = wm.verify_watermark("No watermark here.", model_id="gpt-4-turbo")
        assert plain.detected is False
        assert plain.authentic is False

    def test_single_word_watermark_and_invalid_sig_bytes(self) -> None:
        with pytest.raises(ValueError):
            ModelWatermarker(signature_bytes=2)
        wm = ModelWatermarker()
        w, _ = wm.embed_watermark("Hello", model_id="m1")
        assert wm.verify_watermark(w, model_id="m1").authentic is True
