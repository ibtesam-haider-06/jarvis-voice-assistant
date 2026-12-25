"""Free web access: DuckDuckGo search + reading a page. No API key needed."""
import re

import requests
from bs4 import BeautifulSoup


def web_search(query: str, news: bool = False, max_results: int = 6) -> str:
    try:
        from ddgs import DDGS
        with DDGS() as d:
            results = list(d.news(query, max_results=max_results) if news
                           else d.text(query, max_results=max_results))
    except Exception as e:
        return f"Search failed: {e}"
    if not results:
        return "No results."
    lines = []
    for r in results:
        title = r.get("title", "")
        body = r.get("body") or r.get("excerpt") or ""
        date = f" ({r['date'][:10]})" if r.get("date") else ""
        url = r.get("href") or r.get("url") or ""
        lines.append(f"- {title}{date}: {body} [{url}]")
    return "\n".join(lines)


def read_webpage(url: str, max_chars: int = 6000) -> str:
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": "Mozilla/5.0 (JARVIS assistant)"})
        r.raise_for_status()
    except Exception as e:
        return f"Could not open page: {e}"
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form"]):
        tag.decompose()
    text = re.sub(r"\n\s*\n+", "\n", soup.get_text("\n")).strip()
    return text[:max_chars] or "Page had no readable text."
