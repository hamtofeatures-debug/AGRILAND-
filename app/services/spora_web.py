"""
SPORA web helper – optional public-web lookup for farm questions.

Flow:
  1. Search the open web (DuckDuckGo HTML, no API key)
  2. Keep a few short snippets
  3. Filter into simple farmer advice (no raw page dump)

If the network fails, callers fall back to built-in SPORA knowledge.
"""

from __future__ import annotations

import html
import re
from urllib.parse import quote_plus

import requests

# Prefer these domains when ranking snippets (extension / research style)
PREFERRED = (
    'fao.org', 'cgiar.org', 'cimmyt.org', 'iita.org',
    'extension.', 'gov', 'ac.ug', 'ac.ke', 'edu',
    'wikipedia.org', 'nationalgeographic',
)

SKIP_DOMAINS = (
    'pinterest.', 'facebook.', 'instagram.', 'tiktok.',
    'spam', 'casino', 'betting',
)

USER_AGENT = (
    'AGRILAND-SPORA/1.0 (farm advisory; educational use)'
)


def needs_web(message: str) -> bool:
    """Heuristic: only hit the web when local knowledge is likely not enough."""
    msg = (message or '').lower()
    triggers = (
        'price', 'market', 'today', 'this year', '2024', '2025', '2026',
        'weather', 'forecast', 'disease', 'pest', 'outbreak', 'latest',
        'news', 'current', 'where to buy', 'extension', 'research says',
        'according to', 'online', 'website', 'internet',
        'variety name', 'hybrid', 'new variety',
    )
    return any(t in msg for t in triggers)


def _clean_text(html_or_text: str, limit: int = 280) -> str:
    text = re.sub(r'<[^>]+>', ' ', html_or_text or '')
    text = html.unescape(text)
    text = re.sub(r'\s+', ' ', text).strip()
    if len(text) > limit:
        text = text[: limit - 1].rsplit(' ', 1)[0] + '…'
    return text


def search_web(query: str, max_results: int = 5) -> list[dict]:
    """
    Lightweight search via DuckDuckGo HTML endpoint.
    Returns list of {title, url, snippet}.
    """
    q = (query or '').strip()
    if not q:
        return []

    url = 'https://html.duckduckgo.com/html/?q=' + quote_plus(q + ' agriculture farming')
    try:
        r = requests.get(
            url,
            headers={'User-Agent': USER_AGENT},
            timeout=8,
        )
        r.raise_for_status()
        html = r.text
    except Exception:
        return []

    results = []
    # Parse result blocks (DuckDuckGo HTML layout)
    blocks = re.findall(
        r'<a[^>]+class="result__a"[^>]*href="([^"]+)"[^>]*>(.*?)</a>.*?'
        r'(?:class="result__snippet"[^>]*>(.*?)</(?:a|td|div)>)?',
        html,
        flags=re.I | re.S,
    )
    if not blocks:
        # Fallback simpler pattern
        blocks = re.findall(
            r'result__a[^>]*href="([^"]+)"[^>]*>(.*?)</a>',
            html,
            flags=re.I | re.S,
        )
        blocks = [(u, t, '') for u, t in blocks]

    for item in blocks:
        if len(item) == 3:
            href, title, snippet = item
        else:
            href, title = item[0], item[1]
            snippet = ''
        title = _clean_text(title, 120)
        snippet = _clean_text(snippet, 220)
        href = href.strip()
        # DuckDuckGo redirect links sometimes: extract uddg=
        m = re.search(r'uddg=([^&]+)', href)
        if m:
            from urllib.parse import unquote
            href = unquote(m.group(1))
        low = href.lower()
        if any(s in low for s in SKIP_DOMAINS):
            continue
        if not title:
            continue
        score = 0
        if any(p in low for p in PREFERRED):
            score += 2
        if snippet:
            score += 1
        results.append({
            'title': title,
            'url': href,
            'snippet': snippet,
            'score': score,
        })
        if len(results) >= max_results * 2:
            break

    results.sort(key=lambda x: -x['score'])
    return results[:max_results]


def filter_to_farmer_advice(query: str, results: list[dict]) -> dict:
    """
    Turn web snippets into short, simple advice.
    Never invent facts beyond the snippets; stay cautious.
    """
    if not results:
        return {
            'advice': (
                "I could not reach the internet for extra information right now. "
                "I will use AGRILAND farm knowledge only."
            ),
            'sources': [],
            'ok': False,
        }

    lines = []
    sources = []
    for i, r in enumerate(results[:4], 1):
        bit = r.get('snippet') or r.get('title') or ''
        bit = bit.strip()
        if not bit:
            continue
        lines.append(f"• {bit}")
        sources.append({
            'title': r.get('title') or f'Source {i}',
            'url': r.get('url') or '',
        })

    if not lines:
        return {
            'advice': "I found some web pages but no clear text to use. Ask in another way, or use soil data in the app.",
            'sources': sources,
            'ok': False,
        }

    advice = (
        "Here is simple advice after checking public web information "
        f"about “{query}”:\n\n"
        + "\n".join(lines)
        + "\n\n"
        "Important: websites can be wrong or out of date. "
        "Confirm with a local extension officer before spending money on chemicals or new seed."
    )
    return {'advice': advice, 'sources': sources, 'ok': True}


def web_advice(message: str) -> dict:
    """Search + filter pipeline for SPORA."""
    results = search_web(message)
    return filter_to_farmer_advice(message, results)
