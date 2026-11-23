"""028 Deep Research — providers.py tests.

Verifies the WebSearchProvider Protocol implementations:
- TavilyProvider: correct API call shape, result mapping
- SerpApiProvider: correct API call shape, result mapping
- SearxngProvider: correct API call shape, result mapping
- DisabledProvider.search() raises ResearchDisabledError
- get_provider(cfg) factory: correct provider for each research.web_provider value
- WebResult dataclass shape
- S0 knob mapping: get_provider honors research.tavily_api_key /
  research.serpapi_key / research.searxng_url (with env fallback)
- ProviderNotConfiguredError is raised (not bare EnvironmentError)
  when a key-bearing provider has no resolvable credential.
"""
from __future__ import annotations

import pytest

from digital_twins.research.providers import (
    DisabledProvider,
    ProviderNotConfiguredError,
    ResearchDisabledError,
    SerpApiProvider,
    SearxngProvider,
    TavilyProvider,
    WebResult,
    get_provider,
)


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------

def _cfg(**overrides):
    """Build a minimal nested config dict with research.* knobs."""
    base = {
        "research": {
            "web_provider": "tavily",
            "max_results": 5,
        },
    }
    # Flatten dot-notation overrides into nested dict
    for key, val in overrides.items():
        parts = key.split(".")
        node = base
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = val
    return base


# ---------------------------------------------------------------------------
# WebResult
# ---------------------------------------------------------------------------

class TestWebResult:
    def test_fields(self):
        r = WebResult(title="T", url="http://x", snippet="S")
        assert r.title == "T"
        assert r.url == "http://x"
        assert r.snippet == "S"


# ---------------------------------------------------------------------------
# DisabledProvider
# ---------------------------------------------------------------------------

class TestDisabledProvider:
    def test_search_raises_research_disabled_error(self):
        p = DisabledProvider()
        with pytest.raises(ResearchDisabledError):
            p.search("topic")

    def test_search_error_message_mentions_disabled(self):
        p = DisabledProvider()
        try:
            p.search("topic")
        except ResearchDisabledError as exc:
            assert "disabled" in str(exc).lower()


# ---------------------------------------------------------------------------
# TavilyProvider
# ---------------------------------------------------------------------------

class TestTavilyProvider:
    def test_search_returns_web_results(self, monkeypatch):
        """Mock requests.post to verify the API call + result mapping."""
        import requests

        captured = {}

        def fake_post(url, **kwargs):
            captured["url"] = url
            captured["json"] = kwargs.get("json")
            captured["timeout"] = kwargs.get("timeout")
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b'{"results": [{"title": "A", "url": "http://a", "content": "snippet-a"}]}'
            return resp

        monkeypatch.setattr(requests, "post", fake_post)

        p = TavilyProvider(api_key="tvly-test-key", timeout_s=30)
        results = p.search("test topic", max_results=5)

        assert isinstance(results, list)
        assert len(results) == 1
        assert isinstance(results[0], WebResult)
        assert results[0].title == "A"
        assert results[0].url == "http://a"
        assert results[0].snippet == "snippet-a"

        # Verify the API was called correctly
        assert "tavily" in captured["url"].lower()
        assert captured["json"]["api_key"] == "tvly-test-key"
        assert captured["json"]["query"] == "test topic"
        assert captured["timeout"] == 30

    def test_search_missing_api_key_raises_provider_not_configured(self):
        """S0: empty api_key -> ProviderNotConfiguredError (typed sentinel)."""
        p = TavilyProvider(api_key="", timeout_s=30)
        with pytest.raises(ProviderNotConfiguredError):
            p.search("topic")

    def test_provider_not_configured_message_mentions_knob(self):
        p = TavilyProvider(api_key="")
        try:
            p.search("topic")
        except ProviderNotConfiguredError as exc:
            assert "tavily_api_key" in str(exc)


# ---------------------------------------------------------------------------
# SerpApiProvider
# ---------------------------------------------------------------------------

class TestSerpApiProvider:
    def test_search_returns_web_results(self, monkeypatch):
        import requests

        captured = {}

        def fake_get(url, **kwargs):
            captured["url"] = url
            captured["params"] = kwargs.get("params")
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b'{"organic": [{"title": "B", "link": "http://b", "snippet": "snippet-b"}]}'
            return resp

        monkeypatch.setattr(requests, "get", fake_get)

        p = SerpApiProvider(api_key="serp-key", timeout_s=30)
        results = p.search("test topic", max_results=5)

        assert len(results) == 1
        assert results[0].title == "B"
        assert results[0].url == "http://b"
        assert results[0].snippet == "snippet-b"
        assert "serpapi" in captured["url"].lower()

    def test_search_missing_api_key_raises_provider_not_configured(self):
        """S0: empty api_key -> ProviderNotConfiguredError."""
        p = SerpApiProvider(api_key="", timeout_s=30)
        with pytest.raises(ProviderNotConfiguredError):
            p.search("topic")

    def test_provider_not_configured_message_mentions_knob(self):
        p = SerpApiProvider(api_key="")
        try:
            p.search("topic")
        except ProviderNotConfiguredError as exc:
            assert "serpapi_key" in str(exc)


# ---------------------------------------------------------------------------
# SearxngProvider
# ---------------------------------------------------------------------------

class TestSearxngProvider:
    def test_search_returns_web_results(self, monkeypatch):
        import requests

        captured = {}

        def fake_get(url, **kwargs):
            captured["url"] = url
            captured["params"] = kwargs.get("params")
            resp = requests.Response()
            resp.status_code = 200
            resp._content = b'{"results": [{"title": "C", "url": "http://c", "content": "snippet-c"}]}'
            return resp

        monkeypatch.setattr(requests, "get", fake_get)

        p = SearxngProvider(base_url="http://localhost:8888", timeout_s=30)
        results = p.search("test topic", max_results=5)

        assert len(results) == 1
        assert results[0].title == "C"
        assert results[0].url == "http://c"
        assert results[0].snippet == "snippet-c"


# ---------------------------------------------------------------------------
# get_provider factory (provider selection)
# ---------------------------------------------------------------------------

class TestGetProviderSelection:
    def test_tavily(self):
        p = get_provider(_cfg())
        assert isinstance(p, TavilyProvider)

    def test_serpapi(self):
        cfg = _cfg()
        cfg["research"]["web_provider"] = "serpapi"
        p = get_provider(cfg)
        assert isinstance(p, SerpApiProvider)

    def test_searxng(self):
        cfg = _cfg()
        cfg["research"]["web_provider"] = "searxng"
        p = get_provider(cfg)
        assert isinstance(p, SearxngProvider)

    def test_disabled(self):
        cfg = _cfg()
        cfg["research"]["web_provider"] = "disabled"
        p = get_provider(cfg)
        assert isinstance(p, DisabledProvider)

    def test_unknown_provider_raises(self):
        cfg = _cfg()
        cfg["research"]["web_provider"] = "nonexistent"
        with pytest.raises(ValueError, match="nonexistent"):
            get_provider(cfg)


# ---------------------------------------------------------------------------
# S0 — knob-based credential / endpoint resolution
# ---------------------------------------------------------------------------

class TestProviderKnobMapping:
    """get_provider must resolve credentials from the six shipped
    research.* knobs (with env fallback), not from the un-shipped
    ``api_key_env`` / ``timeout_s`` design-era knobs."""

    def test_tavily_key_from_knob(self, monkeypatch):
        """research.tavily_api_key is honored even when env is empty."""
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        cfg = _cfg(**{"research.tavily_api_key": "from-knob"})
        p = get_provider(cfg)
        assert isinstance(p, TavilyProvider)
        assert p._api_key == "from-knob"

    def test_tavily_key_from_env_fallback(self, monkeypatch):
        """When research.tavily_api_key is unset, TAVILY_API_KEY env is used."""
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        monkeypatch.setenv("TAVILY_API_KEY", "from-env")
        cfg = _cfg()  # no tavily_api_key knob
        p = get_provider(cfg)
        assert isinstance(p, TavilyProvider)
        assert p._api_key == "from-env"

    def test_tavily_knob_wins_over_env(self, monkeypatch):
        """Knob value takes precedence over env when both are set."""
        monkeypatch.setenv("TAVILY_API_KEY", "from-env")
        cfg = _cfg(**{"research.tavily_api_key": "from-knob"})
        p = get_provider(cfg)
        assert p._api_key == "from-knob"

    def test_tavily_no_credential_anywhere(self, monkeypatch):
        """No knob + no env -> api_key is empty (search will raise
        ProviderNotConfiguredError)."""
        monkeypatch.delenv("TAVILY_API_KEY", raising=False)
        cfg = _cfg()
        p = get_provider(cfg)
        assert p._api_key == ""

    def test_serpapi_key_from_knob(self, monkeypatch):
        monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
        cfg = _cfg(
            **{"research.web_provider": "serpapi",
               "research.serpapi_key": "serp-from-knob"},
        )
        p = get_provider(cfg)
        assert isinstance(p, SerpApiProvider)
        assert p._api_key == "serp-from-knob"

    def test_serpapi_key_from_env_fallback(self, monkeypatch):
        monkeypatch.delenv("SERPAPI_API_KEY", raising=False)
        monkeypatch.setenv("SERPAPI_API_KEY", "serp-from-env")
        cfg = _cfg(**{"research.web_provider": "serpapi"})
        p = get_provider(cfg)
        assert p._api_key == "serp-from-env"

    def test_serpapi_knob_wins_over_env(self, monkeypatch):
        monkeypatch.setenv("SERPAPI_API_KEY", "serp-from-env")
        cfg = _cfg(
            **{"research.web_provider": "serpapi",
               "research.serpapi_key": "serp-from-knob"},
        )
        p = get_provider(cfg)
        assert p._api_key == "serp-from-knob"

    def test_searxng_url_from_knob(self):
        cfg = _cfg(
            **{"research.web_provider": "searxng",
               "research.searxng_url": "http://my-searxng:8888"},
        )
        p = get_provider(cfg)
        assert isinstance(p, SearxngProvider)
        assert p._base_url == "http://my-searxng:8888"

    def test_searxng_url_default_when_knob_unset(self):
        cfg = _cfg(**{"research.web_provider": "searxng"})
        p = get_provider(cfg)
        assert p._base_url == "http://localhost:8888"

    def test_searxng_url_trailing_slash_stripped(self):
        cfg = _cfg(
            **{"research.web_provider": "searxng",
               "research.searxng_url": "http://host:8888/"},
        )
        p = get_provider(cfg)
        assert p._base_url == "http://host:8888"
