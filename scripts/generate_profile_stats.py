#!/usr/bin/env python3
"""Generate GitHub profile stats cards from public GitHub repository data only."""

from __future__ import annotations

import html
import json
import os
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

USERNAME = "aditwidi"
API = "https://api.github.com"
OUT = Path(__file__).resolve().parents[1] / "assets" / "profile"
HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "aditwidi-profile-stats-generator",
}
# Use the scheduled job's least-privilege stored token to avoid anonymous API rate limits.
# The API requests only public endpoints; private repo data is never queried.
if os.environ.get("GITHUB_READ_TOKEN"):
    HEADERS["Authorization"] = f"Bearer {os.environ['GITHUB_READ_TOKEN']}"


def get_json(url: str):
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Do not dump request headers: they include the secret authorization value.
        if error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0":
            raise RuntimeError("GitHub API rate limit is exhausted; authenticated token may lack public repository access.") from None
        raise RuntimeError(f"GitHub API request failed with HTTP {error.code} for {url.split('?')[0]}") from None


def fetch_repositories() -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        batch = get_json(
            f"{API}/users/{USERNAME}/repos?type=owner&per_page=100&page={page}&sort=updated"
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    # The unauthenticated public user endpoint never returns private repositories.
    return [repo for repo in repos if not repo.get("fork") and not repo.get("archived")]


def fetch_language_bytes(repo: dict) -> dict[str, int]:
    return get_json(repo["languages_url"])


def svg_card(title: str, subtitle: str, body: str, height: int = 170) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="495" height="{height}" viewBox="0 0 495 {height}" role="img" aria-labelledby="title desc">
  <title id="title">{html.escape(title)}</title>
  <desc id="desc">{html.escape(subtitle)}</desc>
  <rect x="0.5" y="0.5" width="494" height="{height - 1}" rx="8" fill="#0d1117" stroke="#30363d"/>
  <text x="24" y="36" fill="#e6edf3" font-family="Arial,Helvetica,sans-serif" font-size="18" font-weight="700">{html.escape(title)}</text>
  <text x="24" y="58" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="11">{html.escape(subtitle)}</text>
  {body}
</svg>
'''


def main() -> None:
    repos = fetch_repositories()
    with ThreadPoolExecutor(max_workers=6) as pool:
        language_sets = list(pool.map(fetch_language_bytes, repos))

    stars = sum(int(repo.get("stargazers_count", 0)) for repo in repos)
    languages: dict[str, int] = {}
    for language_set in language_sets:
        for name, count in language_set.items():
            languages[name] = languages.get(name, 0) + int(count)

    stat_items = [("Public projects", str(len(repos))), ("Stars earned", str(stars)), ("Languages used", str(len(languages)))]
    stat_body_parts = []
    for index, (label, value) in enumerate(stat_items):
        x = 26 + index * 157
        stat_body_parts.append(
            f'<text x="{x}" y="105" fill="#58a6ff" font-family="Arial,Helvetica,sans-serif" font-size="26" font-weight="700">{html.escape(value)}</text>'
            f'<text x="{x}" y="128" fill="#c9d1d9" font-family="Arial,Helvetica,sans-serif" font-size="12">{html.escape(label)}</text>'
        )
    stat_body_parts.append('<text x="24" y="153" fill="#6e7681" font-family="Arial,Helvetica,sans-serif" font-size="10">Public, original, non-archived repositories</text>')
    stats_svg = svg_card("GitHub at a glance", "A snapshot of Adit's public development activity", "\n  ".join(stat_body_parts), 170)

    top_languages = sorted(languages.items(), key=lambda item: (-item[1], item[0].lower()))[:5]
    total = sum(languages.values()) or 1
    palette = ["#58a6ff", "#3fb950", "#d2a8ff", "#f0883e", "#f778ba"]
    bars = []
    x = 24
    bar_y = 82
    available_width = 447
    for (name, value), color in zip(top_languages, palette):
        width = max(3, available_width * value / total)
        bars.append(f'<rect x="{x:.1f}" y="{bar_y}" width="{width:.1f}" height="9" fill="{color}"/>')
        x += width
    language_lines = []
    for index, ((name, value), color) in enumerate(zip(top_languages, palette)):
        col = index % 2
        row = index // 2
        x = 26 + col * 228
        y = 116 + row * 20
        percent = value * 100 / total
        language_lines.append(
            f'<circle cx="{x + 4}" cy="{y - 4}" r="4" fill="{color}"/>'
            f'<text x="{x + 15}" y="{y}" fill="#c9d1d9" font-family="Arial,Helvetica,sans-serif" font-size="12">{html.escape(name)}</text>'
            f'<text x="{x + 200}" y="{y}" text-anchor="end" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="11">{percent:.1f}%</text>'
        )
    lang_body = "\n  ".join(bars + language_lines)
    langs_svg = svg_card("Top languages", "By source-code bytes across public, original, non-archived repositories", lang_body, 174)

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "github-stats.svg").write_text(stats_svg, encoding="utf-8")
    (OUT / "top-languages.svg").write_text(langs_svg, encoding="utf-8")
    print(f"Generated public stats for {len(repos)} repositories and {len(languages)} languages in {OUT}")


if __name__ == "__main__":
    main()
