"""Providers a key set can hold."""

from __future__ import annotations

from enum import StrEnum


class Provider(StrEnum):
    """A provider whose keys a key set stores (one entry per provider)."""

    ALPACA = "alpaca"
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    WEB_SEARCH = "web_search"
    PUSHOVER = "pushover"


class SearchProvider(StrEnum):
    """The web-search backend a web-search key belongs to."""

    SERPER = "serper"
    SERPAPI = "serpapi"


#: Human names used in messages ("Add your Alpaca keys …").
PROVIDER_LABELS: dict[Provider, str] = {
    Provider.ALPACA: "Alpaca",
    Provider.OPENAI: "OpenAI",
    Provider.ANTHROPIC: "Anthropic",
    Provider.WEB_SEARCH: "web search",
    Provider.PUSHOVER: "Pushover",
}


class VerifyStatus(StrEnum):
    """Outcome of the check made when a key was saved."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"  # the provider offers no free check (web search)


def provider_for_model(model: str) -> Provider:
    """The AI provider whose key a catalog model needs (``claude-*`` → Anthropic)."""
    return Provider.ANTHROPIC if model.startswith("claude") else Provider.OPENAI
