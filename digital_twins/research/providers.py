"""028 Deep Research — web-search provider implementations.

Each provider wraps a web-search API and returns a list of
:class:`WebResult` (title, url, snippet).  The ``get_provider(cfg)``
factory selects the right implementation from ``research.web_provider``.

Provider credentials are resolved from the *shipped* knobs
(``research.tavily_api_key``, ``research.serpapi_key``,
``research.searxng_url``), with a fallback to the conventional
environment variables (``TAVILY_API_KEY`` / ``SERPAPI_API_KEY``) so that
``.env``-based deployments keep working.  When a selected provider has
no resolvable credential, :meth:`search` raises
:class:`ProviderNotConfiguredError` (a typed sentinel the surface
layers convert to ``{"ok": false, "error": "provider_unconfigured"}``).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class ResearchDisabledError(Exception):
    """Raised by :class:`DisabledProvider.search()` to signal that
    web research is not enabled in the current configuration."""


class ProviderNotConfiguredError(Exception):
    """Raised when a selected provider has no resolvable credential
    (API key or base URL).  The MCP dispatch layer and the Web API
    convert this to the user-facing ``provider_unconfigured`` error
    code (HTTP 200, ``{"ok": false, "error": "provider_unconfigured"}``).

    This is the typed sentinel that replaces the previous bare
    ``EnvironmentError`` so surfaces can distinguish "no key" from a
    genuine network/auth failure.
    """


@dataclass(frozen=True)
class WebResult:
    """A single web-search hit."""
    title: str
    url: str
    snippet: str


@runtime_checkable
class WebSearchProvider(Protocol):
    """Structural protocol every web-search provider satisfies."""

    def search(self, query: str, max_results: int = 5) -> list[WebResult]:
        """Execute a web search and return up to *max_results* hits."""
        ...


# ---------------------------------------------------------------------------
# Tavily
# ---------------------------------------------------------------------------

class TavilyProvider:
    """Tavily search API (https://tavily.com).

    The API key is supplied by the caller (``api_key``).  When empty,
    :meth:`search` raises :class:`ProviderNotConfiguredError`.
    """

    def __init__(self, api_key: str = "", timeout_s: int = 30):
        self._api_key = api_key or ""
        self._timeout_s = timeout_s

    def search(self, query: str, max_results: int = 5) -> list[WebResult]:
        import requests

        if not self._api_key:
            raise ProviderNotConfiguredError(
                "research.tavily_api_key is not set "
                "(and TAVILY_API_KEY env var is empty)"
            )

        resp = requests.post(
            "https://api.tavily.com/search",
            json={
                "api_key": self._api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            WebResult(
                title=r.get("title", ""),
                url=r.get("url", ""),
                snippet=r.get("content", ""),
            )
            for r in data.get("results", [])
        ]


# ---------------------------------------------------------------------------
# SerpApi
# ---------------------------------------------------------------------------

class SerpApiProvider:
    """SerpApi Google-Search endpoint (https://serpapi.com).

    The API key is supplied by the caller (``api_key``).  When empty,
    :meth:`search` raises :class:`ProviderNotConfiguredError`.
    """

    def __init__(self, api_key: str = "", timeout_s: int = 30):
        self._api_key = api_key or ""
        self._timeout_s = timeout_s

    def search(self, query: str, max_results: int = 5) -> list[WebResult]:
        import requests

        if not self._api_key:
            raise ProviderNotConfiguredError(
                "research.serpapi_key is not set "
                "(and SERPAPI_API_KEY env var is empty)"
            )

        resp = requests.get(
            "https://serpapi.com/search.json",
            params={
                "engine": "google",
                "q": query,
                "api_key": self._api_key,
                "num": max_results,
            },
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            WebResult(
                title=r.get("title", ""),
                url=r.get("link", ""),
                snippet=r.get("snippet", ""),
            )
            for r in data.get("organic", [])[:max_results]
        ]


# ---------------------------------------------------------------------------
# Searxng (self-hosted, no API key)
# ---------------------------------------------------------------------------

class SearxngProvider:
    """Searxng instance (self-hosted meta-search engine).

    Connects to the base URL supplied by the caller (``base_url``),
    which ``get_provider`` resolves from ``research.searxng_url``.
    No API key required.
    """

    def __init__(self, base_url: str = "http://localhost:8888",
                 timeout_s: int = 30):
        self._base_url = (base_url or "http://localhost:8888").rstrip("/")
        self._timeout_s = timeout_s

    def search(self, query: str, max_results: int = 5) -> list[WebResult]:
        import requests

        resp = requests.get(
            f"{self._base_url}/search",
            params={"q": query, "format": "json"},
            timeout=self._timeout_s,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            WebResult(
                title=r.get("title", ""),
                url=r.get("url", ""),
                snippet=r.get("content", ""),
            )
            for r in data.get("results", [])[:max_results]
        ]


# ---------------------------------------------------------------------------
# Disabled
# ---------------------------------------------------------------------------

class DisabledProvider:
    """No-op provider that raises :class:`ResearchDisabledError` on
    :meth:`search`.  Selected when ``research.web_provider == "disabled"``."""

    def search(self, query: str, max_results: int = 5) -> list[WebResult]:
        raise ResearchDisabledError(
            "web research is disabled (research.web_provider=disabled)"
        )


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def _first_nonempty(*values: str | None) -> str:
    """Return the first non-empty value, else ``""``."""
    for v in values:
        if v:
            return str(v)
    return ""


def get_provider(cfg) -> WebSearchProvider:
    """Return the :class:`WebSearchProvider` selected by
    ``research.web_provider`` in *cfg* (a nested dict).

    Credential / endpoint resolution (shipped knobs first, env fallback):

    ====================  ==========================================
    Provider              Resolution
    ====================  ==========================================
    ``tavily``            ``research.tavily_api_key`` → ``TAVILY_API_KEY`` env
    ``serpapi``           ``research.serpapi_key``    → ``SERPAPI_API_KEY`` env
    ``searxng``           ``research.searxng_url``    (default localhost:8888)
    ``disabled``          (no credential needed)
    ====================  ==========================================

    Raises ``ValueError`` for an unknown provider name.
    """
    research = cfg.get("research", {}) if isinstance(cfg, dict) else {}
    name = research.get("web_provider", "disabled")
    timeout_s = int(research.get("timeout_s", 30))

    if name == "tavily":
        api_key = _first_nonempty(
            research.get("tavily_api_key"),
            os.environ.get("TAVILY_API_KEY"),
        )
        return TavilyProvider(api_key=api_key, timeout_s=timeout_s)
    if name == "serpapi":
        api_key = _first_nonempty(
            research.get("serpapi_key"),
            os.environ.get("SERPAPI_API_KEY"),
        )
        return SerpApiProvider(api_key=api_key, timeout_s=timeout_s)
    if name == "searxng":
        base_url = research.get("searxng_url") or "http://localhost:8888"
        return SearxngProvider(base_url=base_url, timeout_s=timeout_s)
    if name == "disabled":
        return DisabledProvider()

    raise ValueError(f"unknown research.web_provider: {name!r}")
