#!/usr/bin/env python3
"""Generate aggregate GitHub stats for owned repositories; never emit repository names or code."""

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
TOKEN = os.environ.get("GITHUB_READ_TOKEN") or os.environ.get("github_read_token")
if not TOKEN:
    raise SystemExit("The stored GitHub read token is required to build aggregate stats.")
HEADERS = {
    "Accept": "application/vnd.github+json",
    "Authorization": f"Bearer {TOKEN}",
    "User-Agent": "aditwidi-profile-stats-generator",
}


def get_json(url: str):
    request = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Avoid logging URLs or request headers; repo URLs can contain private names.
        if error.code == 403 and error.headers.get("X-RateLimit-Remaining") == "0":
            raise RuntimeError("GitHub API rate limit is exhausted.") from None
        raise RuntimeError(f"GitHub API request failed with HTTP {error.code}.") from None


def fetch_repositories() -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        batch = get_json(
            f"{API}/user/repos?visibility=all&affiliation=owner&per_page=100&page={page}&sort=updated"
        )
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    # Keep identifiers only in memory to request language totals; emit only aggregate values.
    return repos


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

    stat_items = [("Repositories", str(len(repos))), ("Stars", str(stars)), ("Languages", str(len(languages)))]
    stat_body_parts = []
    for index, (label, value) in enumerate(stat_items):
        x = 26 + index * 157
        stat_body_parts.append(
            f'<text x="{x}" y="105" fill="#58a6ff" font-family="Arial,Helvetica,sans-serif" font-size="26" font-weight="700">{html.escape(value)}</text>'
            f'<text x="{x}" y="128" fill="#c9d1d9" font-family="Arial,Helvetica,sans-serif" font-size="12">{html.escape(label)}</text>'
        )
    stat_body_parts.append('<text x="24" y="153" fill="#6e7681" font-family="Arial,Helvetica,sans-serif" font-size="10">Public and private repositories · aggregate stats only</text>')
    stats_svg = svg_card("GitHub at a glance", "Aggregate activity across Adit's repositories", "\n  ".join(stat_body_parts), 170)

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
    langs_svg = svg_card(
        "Top languages",
        "By source-code bytes across owned public and private repositories",
        "\n  ".join(bars + language_lines),
        174,
    )

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "github-stats.svg").write_text(stats_svg, encoding="utf-8")
    (OUT / "top-languages.svg").write_text(langs_svg, encoding="utf-8")
    # Deliberately report only aggregate counts, never repository metadata.
    print(f"Generated aggregate stats for {len(repos)} owned repositories and {len(languages)} languages.")


if __name__ == "__main__":
    main()
