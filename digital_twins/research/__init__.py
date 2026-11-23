"""028 Deep Research — web-search-backed research pipeline.

Provides a pluggable web-search provider layer (Tavily, SerpApi, Searxng,
or disabled) and a pipeline that queries the provider, synthesises an
answer via the LLM, optionally ingests results into the KB, and records
every run in the ``research_runs`` SQLite table.
"""
from digital_twins.research.providers import (  # noqa: F401
    DisabledProvider,
    ResearchDisabledError,
    SerpApiProvider,
    SearxngProvider,
    TavilyProvider,
    WebResult,
    WebSearchProvider,
    get_provider,
)
from digital_twins.research.pipeline import list_runs, run_research  # noqa: F401
from digital_twins.research.state import create_research_runs_table  # noqa: F401
