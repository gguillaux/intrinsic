"""
Tests for multi-provider AI Analyst chat service and /api/chat endpoints.
"""
import datetime
import json
from contextlib import asynccontextmanager
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from peewee import SqliteDatabase

from app.main import app
from app.models import InsiderTrade, News, ParsedMetricsCache, Provento
from app.services.chat_service import (
    LLM_PROVIDERS,
    MAX_CONTEXT_CHARS,
    _build_request_spec,
    build_system_prompt,
    enrich_pinned_tickers_from_db,
    list_providers,
    parse_openai_sse_line,
    resolve_api_key,
    resolve_oauth_callback_url,
    sanitize_error,
)

client = TestClient(app)


class TestProviderConfigAndSecurity:
    def test_list_providers_includes_only_oauth_capable(self, monkeypatch):
        monkeypatch.setenv("GEMINI_API_KEY", "test-gem-key")
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        items = list_providers()
        by_id = {p["id"]: p for p in items}
        assert set(by_id.keys()) == {"gemini", "copilot"}
        for cfg in by_id.values():
            assert "url" not in cfg
            assert cfg["oauth_mode"] in ("google_oauth", "github_oauth")
        assert by_id["gemini"]["env_configured"] is True
        assert by_id["copilot"]["env_configured"] is False

    @pytest.mark.parametrize("bad_provider", ["openrouter", "claude", "grok", "openai", "ollama", "http://evil.example/api"])
    def test_resolve_api_key_rejects_removed_or_unknown_providers(self, bad_provider):
        with pytest.raises(ValueError, match="Unsupported LLM provider"):
            resolve_api_key(bad_provider, "secret")

    def test_resolve_api_key_missing_raises_permission_error(self, monkeypatch):
        monkeypatch.delenv("GITHUB_TOKEN", raising=False)
        with pytest.raises(PermissionError, match="Missing API key or OAuth token"):
            resolve_api_key("copilot", None)

    def test_sanitize_error_redacts_key_and_truncates(self):
        secret = "sk-super-secret-12345"
        raw = f"Auth failed for {secret}: " + ("x" * 400)
        cleaned = sanitize_error(raw, secret)
        assert secret not in cleaned
        assert "[REDACTED]" in cleaned
        assert len(cleaned) == 300


class TestSseParsers:
    def test_parse_openai_sse_line(self):
        assert parse_openai_sse_line('data: {"choices":[{"delta":{"content":"Hello"}}]}') == "Hello"
        assert parse_openai_sse_line('data: {"choices":[{"delta":{}}]}') is None
        assert parse_openai_sse_line("data: [DONE]") is None
        assert parse_openai_sse_line("event: ping") is None
        assert parse_openai_sse_line("data: {malformed") is None


class TestContextAndDbEnrichment:
    def test_build_system_prompt_includes_context_and_caps_length(self):
        context = {
            "tab": "us-reits",
            "tab_title": "US REITs",
            "active_index": "RWR",
            "filters": {"hide_mreits": True},
            "total_rows": 2,
            "visible_rows": [
                {"final_rank": 1, "ticker": "O", "ffo_yield": 7.25, "dividend_yield": 5.6},
                {"final_rank": 2, "ticker": "ADC", "ffo_yield": 6.4, "dividend_yield": 4.2},
            ],
            "pinned_tickers": [
                {
                    "ticker": "O",
                    "metrics": {"ticker": "O", "p_ffo": 13.75, "ffo_payout": 77.0},
                    "valuation": {"model_used": "Gordon DDM", "fair_value_base": 62.5},
                }
            ],
        }
        with patch("app.services.chat_service.enrich_pinned_tickers_from_db", return_value=[{"ticker": "O"}]):
            prompt = build_system_prompt(context)
        assert "Active Tab: US REITs (us-reits)" in prompt
        assert "Active Index: RWR" in prompt
        assert '"hide_mreits": true' in prompt
        assert "O" in prompt and "7.25" in prompt
        assert "Gordon DDM" in prompt

        # Verify large context truncation (cells are capped at 60 chars, so use a huge filters dict)
        huge_context = {
            "tab": "br-stocks",
            "filters": {"blob": "A" * (MAX_CONTEXT_CHARS + 5000)},
        }
        huge_prompt = build_system_prompt(huge_context)
        assert len(huge_prompt) < MAX_CONTEXT_CHARS + 2000
        assert "[context truncated]" in huge_prompt

    def test_enrich_pinned_tickers_from_isolated_db(self):
        test_db = SqliteDatabase(":memory:")
        models = [ParsedMetricsCache, News, Provento, InsiderTrade]
        with test_db.bind_ctx(models):
            test_db.create_tables(models)
            ParsedMetricsCache.create(
                ticker="PETR4.SA",
                data=json.dumps({"ticker": "PETR4.SA", "price": 38.5, "pe": 4.2, "ignored_key": "x"}),
            )
            News.create(
                title="PETR4 Dividend Announcement",
                link="https://example.com/1",
                published_at=datetime.datetime(2026, 12, 1, 18, 0),
                source="B3",
                market="BR",
                asset="PETR",
                news_type="Aviso aos Acionistas",
                category="proventos",
            )
            Provento.create(
                ticker="PETR4.SA",
                asset_root="PETR",
                kind="DIVIDENDO",
                value_gross=1.25,
                value_net=1.25,
                data_com="2026-12-10",
                pay_date="2026-12-20",
            )
            InsiderTrade.create(
                accession="0001",
                cik="0000123456",
                ticker="AAPL",
                insider_name="Tim Cook",
                insider_role="CEO",
                transaction_code="S",
                shares=1000.0,
                price=220.0,
                value_usd=220000.0,
                trade_date="2026-12-05",
            )

            enriched = enrich_pinned_tickers_from_db(["PETR4.SA", "AAPL"])
            by_tk = {e["ticker"]: e for e in enriched}
            assert by_tk["PETR4.SA"]["cached_metrics"]["price"] == 38.5
            assert "ignored_key" not in by_tk["PETR4.SA"]["cached_metrics"]
            assert by_tk["PETR4.SA"]["recent_filings"][0]["title"] == "PETR4 Dividend Announcement"
            assert by_tk["PETR4.SA"]["recent_proventos"][0]["value_net"] == 1.25
            assert by_tk["AAPL"]["recent_insiders"][0]["insider_name"] == "Tim Cook"


class _FakeStreamResponse:
    def __init__(self, status_code: int, lines: list[str], body: bytes = b""):
        self.status_code = status_code
        self._lines = lines
        self._body = body

    async def aiter_lines(self):
        for line in self._lines:
            yield line

    async def aread(self):
        return self._body


class _FakePostResponse:
    def __init__(self, status_code: int, json_data=None, text: str = ""):
        self.status_code = status_code
        self._json_data = json_data or {}
        self.text = text
        self.content = b"1" if (json_data is not None or text) else b""

    def json(self):
        return self._json_data


def _make_fake_async_client(stream_resp=None, post_resp=None):
    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        @asynccontextmanager
        async def stream(self, method, url, headers=None, json=None):
            yield stream_resp

        async def post(self, url, headers=None, json=None, data=None):
            return post_resp

    return _FakeAsyncClient


class TestChatEndpoints:
    def test_get_providers_endpoint(self):
        resp = client.get("/api/chat/providers")
        assert resp.status_code == 200
        ids = {p["id"] for p in resp.json()["providers"]}
        assert ids == {"gemini", "copilot"}

    def test_chat_rejects_removed_or_unknown_provider_and_missing_key(self, monkeypatch):
        monkeypatch.delenv("GEMINI_API_KEY", raising=False)
        for bad in ("unknown", "openrouter", "claude"):
            r1 = client.post(
                "/api/chat",
                json={"provider": bad, "messages": [{"role": "user", "content": "hi"}]},
            )
            assert r1.status_code == 400

        r2 = client.post(
            "/api/chat",
            json={"provider": "gemini", "messages": [{"role": "user", "content": "hi"}]},
        )
        assert r2.status_code == 401

    def test_chat_streams_openai_compatible_sse(self):
        fake_stream = _FakeStreamResponse(
            200,
            [
                'data: {"choices":[{"delta":{"content":"Top "}}]}',
                'data: {"choices":[{"delta":{"content":"REIT is O"}}]}',
                "data: [DONE]",
            ],
        )
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(stream_resp=fake_stream),
        ):
            resp = client.post(
                "/api/chat",
                headers={"X-LLM-Key": "fake-gemini-key"},
                json={
                    "provider": "gemini",
                    "messages": [{"role": "user", "content": "Analyze"}],
                },
            )
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        frames = [
            json.loads(line[5:].strip())
            for line in resp.text.splitlines()
            if line.startswith("data:")
        ]
        assert frames == [
            {"delta": "Top "},
            {"delta": "REIT is O"},
            {"done": True},
        ]

    def test_chat_upstream_401_emits_redacted_error_frame(self):
        secret = "sk-my-secret-token"
        fake_stream = _FakeStreamResponse(
            401, [], body=f"Invalid key {secret}".encode("utf-8")
        )
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(stream_resp=fake_stream),
        ):
            resp = client.post(
                "/api/chat",
                headers={"X-LLM-Key": secret},
                json={
                    "provider": "copilot",
                    "messages": [{"role": "user", "content": "Hello"}],
                },
            )
        assert resp.status_code == 200
        frames = [
            json.loads(line[5:].strip())
            for line in resp.text.splitlines()
            if line.startswith("data:")
        ]
        assert len(frames) == 1
        assert "error" in frames[0]
        assert secret not in frames[0]["error"]
        assert "[REDACTED]" in frames[0]["error"]

    def test_verify_provider_success_and_redacted_failure(self):
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(post_resp=_FakePostResponse(200, {"id": "ok"})),
        ):
            ok_resp = client.post(
                "/api/chat/verify",
                headers={"X-LLM-Key": "sk-good-key-123"},
                json={"provider": "gemini", "model": "gemini-2.5-flash"},
            )
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {
            "ok": True,
            "provider": "gemini",
            "model": "gemini-2.5-flash",
        }

        secret = "sk-bad-key-999"
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(
                post_resp=_FakePostResponse(401, text=f"Rejected {secret}")
            ),
        ):
            err_resp = client.post(
                "/api/chat/verify",
                headers={"X-LLM-Key": secret},
                json={"provider": "copilot"},
            )
        assert err_resp.status_code == 502
        assert secret not in err_resp.json()["detail"]
        assert "[REDACTED]" in err_resp.json()["detail"]

    def test_verify_uses_safe_token_budgets_for_standard_and_reasoning_models(self):
        captured = []

        class _CapturingClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

            async def post(self, url, headers=None, json=None):
                captured.append(json)
                return _FakePostResponse(200, {"id": "ok"})

        with patch("app.services.chat_service.httpx.AsyncClient", _CapturingClient):
            r1 = client.post(
                "/api/chat/verify",
                headers={"X-LLM-Key": "sk-1"},
                json={"provider": "gemini", "model": "gemini-2.5-flash"},
            )
            r2 = client.post(
                "/api/chat/verify",
                headers={"X-LLM-Key": "sk-2"},
                json={"provider": "copilot", "model": "openai/o3-mini"},
            )
        assert r1.status_code == 200 and r2.status_code == 200
        assert captured[0]["max_tokens"] == 16
        assert captured[1]["max_completion_tokens"] == 64
        assert LLM_PROVIDERS["copilot"]["url"] == "https://models.github.ai/inference/chat/completions"
        assert LLM_PROVIDERS["copilot"]["default_model"] == "openai/gpt-4o"

    def test_chat_rejects_oversized_context_with_413(self):
        resp = client.post(
            "/api/chat",
            headers={"X-LLM-Key": "sk-test"},
            json={
                "provider": "gemini",
                "messages": [{"role": "user", "content": "hi"}],
                "context": {"blob": "x" * 210_000},
            },
        )
        assert resp.status_code == 413

    def test_chat_sse_bypasses_gzip_middleware(self):
        fake_stream = _FakeStreamResponse(
            200,
            [f'data: {{"choices":[{{"delta":{{"content":"{"A" * 1500}"}}}}]}}', "data: [DONE]"],
        )
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(stream_resp=fake_stream),
        ):
            resp = client.post(
                "/api/chat",
                headers={"X-LLM-Key": "sk-test", "Accept-Encoding": "gzip"},
                json={"provider": "gemini", "messages": [{"role": "user", "content": "hi"}]},
            )
        assert resp.status_code == 200
        assert resp.headers.get("content-encoding") != "gzip"


class TestNativeOAuthPopups:
    def test_oauth_start_unconfigured_and_bad_origin(self, monkeypatch):
        monkeypatch.delenv("GITHUB_OAUTH_CLIENT_ID", raising=False)
        monkeypatch.delenv("GITHUB_OAUTH_CLIENT_SECRET", raising=False)
        r_unconf = client.get(
            "/api/chat/oauth/copilot/start?origin=http://localhost:3000",
            follow_redirects=False,
        )
        assert r_unconf.status_code == 501

        r_bad_origin = client.get(
            "/api/chat/oauth/copilot/start?origin=https://evil.example",
            follow_redirects=False,
        )
        assert r_bad_origin.status_code == 400

    def test_github_and_google_oauth_popup_roundtrip(self, monkeypatch):
        from urllib.parse import parse_qs, urlparse

        monkeypatch.setenv("GITHUB_OAUTH_CLIENT_ID", "gh-id")
        monkeypatch.setenv("GITHUB_OAUTH_CLIENT_SECRET", "gh-secret")
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "gg-id")
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "gg-secret")

        # 1. GitHub (Copilot) start -> callback
        r_gh = client.get(
            "/api/chat/oauth/copilot/start?origin=http://localhost:3000",
            follow_redirects=False,
        )
        assert r_gh.status_code == 302
        loc_gh = r_gh.headers["location"]
        assert loc_gh.startswith("https://github.com/login/oauth/authorize?")
        gh_state = parse_qs(urlparse(loc_gh).query)["state"][0]

        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(post_resp=_FakePostResponse(200, {"access_token": "gho_test_token"})),
        ):
            cb_gh = client.get(f"/api/chat/oauth/copilot/callback?code=c1&state={gh_state}")
        assert cb_gh.status_code == 200
        assert cb_gh.headers.get("cache-control") == "no-store"
        assert "gho_test_token" in cb_gh.text
        assert '"http://localhost:3000"' in cb_gh.text
        assert 'postMessage' in cb_gh.text

        # Replaying same state must fail
        cb_replay = client.get(f"/api/chat/oauth/copilot/callback?code=c1&state={gh_state}")
        assert cb_replay.status_code == 400

        # 2. Google (Gemini) start -> callback (includes offline refresh_token & expires_at)
        r_gg = client.get(
            "/api/chat/oauth/gemini/start?origin=http://localhost:3000",
            follow_redirects=False,
        )
        assert r_gg.status_code == 302
        loc_gg = r_gg.headers["location"]
        assert loc_gg.startswith("https://accounts.google.com/o/oauth2/v2/auth?")
        gg_qs = parse_qs(urlparse(loc_gg).query)
        gg_state = gg_qs["state"][0]
        assert gg_qs["access_type"] == ["offline"]
        assert "https://www.googleapis.com/auth/generative-language" in gg_qs["scope"][0]

        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(
                post_resp=_FakePostResponse(
                    200,
                    {
                        "access_token": "ya29_test_token",
                        "refresh_token": "1//test_refresh_token",
                        "expires_in": 3600,
                    },
                )
            ),
        ):
            cb_gg = client.get(f"/api/chat/oauth/gemini/callback?code=c2&state={gg_state}")
        assert cb_gg.status_code == 200
        assert "ya29_test_token" in cb_gg.text
        assert "1//test_refresh_token" in cb_gg.text
        assert "expires_at" in cb_gg.text
        assert '"http://localhost:3000"' in cb_gg.text

    def test_resolve_oauth_callback_url_normalization_and_override(self, monkeypatch):
        monkeypatch.delenv("OAUTH_REDIRECT_BASE", raising=False)
        assert (
            resolve_oauth_callback_url("gemini", "http://127.0.0.1:8000/api/chat/oauth/gemini/callback")
            == "http://localhost:8000/api/chat/oauth/gemini/callback"
        )
        monkeypatch.setenv("OAUTH_REDIRECT_BASE", "https://intrinsic.example.com/")
        assert (
            resolve_oauth_callback_url("github", "http://127.0.0.1:8000/api/chat/oauth/github/callback")
            == "https://intrinsic.example.com/api/chat/oauth/copilot/callback"
        )

    def test_google_oauth_refresh_and_quota_project_header(self, monkeypatch):
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "gg-id")
        monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "gg-secret")
        monkeypatch.setenv("GOOGLE_CLOUD_PROJECT", "my-gcp-project")

        _, _, headers_oauth, _ = _build_request_spec(
            "gemini", "gemini-2.5-flash", [{"role": "user", "content": "hi"}], "sys", "ya29_tok", True, 100
        )
        assert headers_oauth["x-goog-user-project"] == "my-gcp-project"

        _, _, headers_aiza, _ = _build_request_spec(
            "gemini", "gemini-2.5-flash", [{"role": "user", "content": "hi"}], "sys", "AIzaSyFakeKey", True, 100
        )
        assert "x-goog-user-project" not in headers_aiza

        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(
                post_resp=_FakePostResponse(200, {"access_token": "ya29_fresh", "expires_in": 3600})
            ),
        ):
            r_ok = client.post(
                "/api/chat/oauth/gemini/refresh",
                json={"refresh_token": "1//secret_rt"},
            )
        assert r_ok.status_code == 200
        assert r_ok.json()["key"] == "ya29_fresh"
        assert isinstance(r_ok.json()["expires_at"], int)

        secret_rt = "1//very_secret_refresh_token"
        with patch(
            "app.services.chat_service.httpx.AsyncClient",
            _make_fake_async_client(
                post_resp=_FakePostResponse(400, text=f"bad token {secret_rt}")
            ),
        ):
            r_err = client.post(
                "/api/chat/oauth/gemini/refresh",
                json={"refresh_token": secret_rt},
            )
        assert r_err.status_code == 502
        assert secret_rt not in r_err.json()["detail"]
        assert "[REDACTED]" in r_err.json()["detail"]
