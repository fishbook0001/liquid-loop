"""L4 输出脱敏（output_privacy）契约测试。"""
from __future__ import annotations

from liquid_loop.output_privacy import scrub_text, scrub_value


def test_scrub_email_phone_and_api_key() -> None:
    text = "contact a@b.com or 13812345678; sk-abcdefghijkl123456"
    clean, hits = scrub_text(text)

    assert "[REDACTED:email]" in clean
    assert "[REDACTED:phone_cn]" in clean
    assert "[REDACTED:api_key]" in clean
    assert set(hits) == {"email", "phone_cn", "api_key"}


def test_plain_text_unchanged() -> None:
    clean, hits = scrub_text("普通中文内容，没有敏感字段")
    assert clean == "普通中文内容，没有敏感字段"
    assert hits == []


def test_scrub_value_recurses_into_dict() -> None:
    value = {"note": "mail a@b.com", "meta": {"id": 7}}
    cleaned, hits = scrub_value(value)

    assert cleaned["note"] == "mail [REDACTED:email]"
    assert cleaned["meta"]["id"] == 7
    assert "email" in hits


def test_scrub_bearer_token() -> None:
    token = "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.signaturepart"
    clean, hits = scrub_text(token)
    assert "[REDACTED:bearer_token]" in clean
    assert "bearer_token" in hits


def test_scrub_jwt() -> None:
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghijklmnop"
    clean, hits = scrub_text(jwt)
    assert "[REDACTED:jwt]" in clean
    assert "jwt" in hits
