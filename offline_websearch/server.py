"""offline_websearch — a DuckDuckGo-backed web search for MCP clients.

A local, self-hosted alternative to Claude Code's native ``WebSearch`` tool.
The native tool depends on Anthropic's server-side ``web_search_20250305``
capability, which only works on first-party / Vertex / Foundry backends. When
Claude Code runs against a third-party model gateway (DeepSeek, Ollama, ...),
WebSearch silently fails. This server performs the search on the client side
via DuckDuckGo — no API key, no Anthropic dependency.
"""

from __future__ import annotations

import time
from urllib.parse import urlparse

from ddgs import DDGS
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("offline_websearch")

DEFAULT_MAX_RESULTS = 8
MAX_RESULTS = 20
_RETRIES = 2
_RETRY_DELAY_SECONDS = 1.0


def _host(url: str) -> str:
    """Return the normalized hostname of a URL, or '' if it can't be parsed."""
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return ""
    return host.lower().removeprefix("www.")


def _domain_matches(host: str, domain: str) -> bool:
    """Match a host against a domain, including subdomains."""
    return host == domain or host.endswith("." + domain)


def _normalize_domains(domains: list[str] | None) -> list[str]:
    """Normalize a list of domain strings, dropping empties and duplicates."""
    if not domains:
        return []
    out: list[str] = []
    for d in domains:
        d = d.strip().lower().removeprefix("www.").removeprefix(".")
        if d and d not in out:
            out.append(d)
    return out


def _keep(host: str, allowed: list[str], blocked: list[str]) -> bool:
    """Decide whether a result's host passes the domain filters."""
    if allowed and not any(_domain_matches(host, d) for d in allowed):
        return False
    if blocked and any(_domain_matches(host, d) for d in blocked):
        return False
    return True


def _format_result(index: int, result: dict) -> str:
    title = (result.get("title") or "").strip() or "(no title)"
    href = (result.get("href") or "").strip()
    body = (result.get("body") or result.get("description") or "").strip()
    lines = [f"{index}. {title}", f"   {href}"]
    if body:
        lines.append(f"   {body}")
    return "\n".join(lines)


@mcp.tool()
def web_search(
    query: str,
    max_results: int = DEFAULT_MAX_RESULTS,
    allowed_domains: list[str] | None = None,
    blocked_domains: list[str] | None = None,
    region: str = "wt-wt",
) -> str:
    """Search the web via DuckDuckGo and return title/URL/snippet results.

    Args:
        query: The search query.
        max_results: How many results to return (1-20, default 8).
        allowed_domains: Optional list; keep only results on these domains.
            Matches subdomains too (e.g. "github.com" also matches
            "docs.github.com").
        blocked_domains: Optional list; drop results on these domains.
        region: DuckDuckGo region code ("wt-wt" = worldwide).
    """
    query = (query or "").strip()
    if not query:
        return "Error: query must not be empty."

    try:
        max_results = max(1, min(int(max_results), MAX_RESULTS))
    except (TypeError, ValueError):
        max_results = DEFAULT_MAX_RESULTS

    allowed = _normalize_domains(allowed_domains)
    blocked = _normalize_domains(blocked_domains)

    last_error: Exception | None = None
    results: list[dict] = []
    for attempt in range(_RETRIES + 1):
        try:
            # Over-fetch, then apply domain filters so we don't come back short.
            with DDGS() as ddgs:
                for raw in ddgs.text(query, region=region, max_results=max_results * 2):
                    host = _host(raw.get("href", ""))
                    if not _keep(host, allowed, blocked):
                        continue
                    results.append(raw)
                    if len(results) >= max_results:
                        break
            break
        except Exception as exc:  # noqa: BLE001 - surface any backend error to the model
            last_error = exc
            if attempt < _RETRIES:
                time.sleep(_RETRY_DELAY_SECONDS)
    else:
        name = type(last_error).__name__
        return f"Error: web search failed after {_RETRIES + 1} attempts: {name}: {last_error}"

    if not results:
        return f"No results found for: {query}"

    body = "\n\n".join(_format_result(i, r) for i, r in enumerate(results, 1))
    return f'Search results for "{query}":\n\n{body}'


def main() -> None:
    """Entry point for the ``offline-websearch`` console script."""
    mcp.run()


if __name__ == "__main__":
    main()
