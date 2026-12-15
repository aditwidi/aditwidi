#!/usr/bin/env python3
"""Generate private-safe aggregate GitHub profile cards; never emit repository names or code."""

from __future__ import annotations

import calendar
import html
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

USERNAME = "aditwidi"
API = "https://api.github.com"
OUT = Path(__file__).resolve().parents[1] / "assets" / "profile"
TOKEN = os.environ.get("GITHUB_READ_TOKEN") or os.environ.get("github_read_token")
HEADERS = {
    "Accept": "application/vnd.github+json",
    "User-Agent": "aditwidi-profile-stats-generator",
}
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
# Authenticated Search API is limited to 30 requests/minute; keep 24 monthly lookups below it.
SEARCH_MIN_INTERVAL_SECONDS = 2.1
_last_search_request = 0.0


def _pace_search(url: str) -> None:
    global _last_search_request
    if "/search/" not in url:
        return
    now = time.monotonic()
    delay = _last_search_request + SEARCH_MIN_INTERVAL_SECONDS - now
    if delay > 0:
        time.sleep(delay)
    _last_search_request = time.monotonic()


def _rate_limit_delay(error: urllib.error.HTTPError, attempt: int) -> float | None:
    if error.code != 403:
        return None
    remaining = error.headers.get("X-RateLimit-Remaining")
    try:
        body = json.loads(error.read().decode("utf-8"))
        message = str(body.get("message", "")).casefold()
    except (ValueError, UnicodeDecodeError):
        message = ""
    if remaining == "0":
        try:
            return max(1.0, min(300.0, float(error.headers.get("X-RateLimit-Reset", "0")) - time.time() + 2.0))
        except ValueError:
            return 60.0
    if "secondary rate limit" not in message and "abuse detection" not in message and "rate limit exceeded" not in message:
        return None
    try:
        retry_after = float(error.headers.get("Retry-After", ""))
        return max(1.0, retry_after)
    except ValueError:
        return min(60.0 * (2**attempt), 180.0)


def get_json(url: str):
    request = urllib.request.Request(url, headers=HEADERS)
    for attempt in range(3):
        _pace_search(url)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            delay = _rate_limit_delay(error, attempt)
            if delay is not None and attempt < 2:
                time.sleep(delay)
                continue
            # Avoid logging URLs or request headers; repo URLs can contain private names.
            if delay is not None:
                raise RuntimeError("GitHub rate limit persisted after retries; refusing to publish incomplete stats.") from None
            raise RuntimeError(f"GitHub API request failed with HTTP {error.code}.") from None
    raise RuntimeError("GitHub API request failed after retries.")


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


def month_range(year: int, month: int) -> tuple[str, str]:
    last_day = calendar.monthrange(year, month)[1]
    return f"{year:04d}-{month:02d}-01", f"{year:04d}-{month:02d}-{last_day:02d}"


def search_url(query: str, page: int = 1) -> str:
    params = urllib.parse.urlencode({"q": query, "per_page": 100, "page": page})
    return f"{API}/search/commits?{params}"


def fetch_commit_count(year: int, month: int) -> int:
    start, end = month_range(year, month)
    query = f"author:{USERNAME} author-date:{start}..{end}"
    result = get_json(search_url(query))
    total = int(result.get("total_count", 0))
    if result.get("incomplete_results") or total > 1000:
        raise RuntimeError("GitHub returned an incomplete commit search; refusing to publish partial activity totals.")
    return total


def fetch_merged_pr_count(year: int, month: int) -> int:
    start, end = month_range(year, month)
    query = f"is:pr is:merged author:{USERNAME} merged:{start}..{end}"
    params = urllib.parse.urlencode({"q": query})
    result = get_json(f"{API}/search/issues?{params}")
    total = int(result.get("total_count", 0))
    if result.get("incomplete_results") or total > 1000:
        raise RuntimeError("GitHub returned an incomplete merged-PR search; refusing to publish partial activity totals.")
    return total


def fetch_month_activity(year: int, month: int) -> dict[str, int]:
    commits = fetch_commit_count(year, month)
    merged_prs = fetch_merged_pr_count(year, month)
    return {"commits": commits, "merged_prs": merged_prs}


def relative_grade(ratio: float | None) -> str:
    if ratio is None:
        return "—"
    if ratio >= 1.50:
        return "A+"
    if ratio >= 1.25:
        return "A"
    if ratio >= 1.10:
        return "A−"
    if ratio >= 0.90:
        return "B+"
    if ratio >= 0.75:
        return "B"
    if ratio >= 0.50:
        return "C+"
    return "C"


def activity_ratio(commits: float, prs: float, avg_commits: float, avg_prs: float) -> float | None:
    ratios = []
    if avg_commits > 0:
        ratios.append(commits / avg_commits)
    if avg_prs > 0:
        ratios.append(prs / avg_prs)
    return sum(ratios) / len(ratios) if ratios else None


def calculate_grades(months: list[dict[str, int] | None], current_month: int, today: int, year: int) -> tuple[list[str], str]:
    completed = [item for item in months[: current_month - 1] if item is not None]
    if not completed:
        return ["—"] * len(months), "—"

    avg_commits = sum(item["commits"] for item in completed) / len(completed)
    avg_prs = sum(item["merged_prs"] for item in completed) / len(completed)
    grades = []
    for index, item in enumerate(months, start=1):
        if item is None:
            ratio = None
        elif index < current_month:
            ratio = activity_ratio(item["commits"], item["merged_prs"], avg_commits, avg_prs)
        elif index == current_month:
            elapsed = max(1, today)
            days_in_month = calendar.monthrange(year, current_month)[1]
            pace_factor = days_in_month / elapsed
            ratio = activity_ratio(
                item["commits"] * pace_factor,
                item["merged_prs"] * pace_factor,
                avg_commits,
                avg_prs,
            )
        else:
            ratio = None
        grades.append(relative_grade(ratio))

    completed_count = len(completed)
    elapsed_days = max(1, today)
    days_in_current_month = calendar.monthrange(year, current_month)[1]
    equivalent_months = completed_count + elapsed_days / days_in_current_month
    ytd_months = [item for item in months[:current_month] if item is not None]
    ytd_commits_per_month = sum(item["commits"] for item in ytd_months) / equivalent_months
    ytd_prs_per_month = sum(item["merged_prs"] for item in ytd_months) / equivalent_months
    ytd_ratio = activity_ratio(ytd_commits_per_month, ytd_prs_per_month, avg_commits, avg_prs)
    return grades, relative_grade(ytd_ratio)


def svg_card(title: str, subtitle: str, body: str, height: int = 180, width: int = 495) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
  <title id="title">{html.escape(title)}</title>
  <desc id="desc">{html.escape(subtitle)}</desc>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="#0d1117" stroke="#30363d"/>
  <text x="24" y="36" fill="#e6edf3" font-family="Arial,Helvetica,sans-serif" font-size="18" font-weight="700">{html.escape(title)}</text>
  <text x="24" y="58" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="11">{html.escape(subtitle)}</text>
  {body}
</svg>
'''


def activity_svg(year: int, months: list[dict[str, int] | None], grades: list[str], ytd_grade: str, through_date: str) -> str:
    available = [item for item in months if item is not None]
    total_commits = sum(item["commits"] for item in available)
    total_prs = sum(item["merged_prs"] for item in available)
    peak = max((max(item["commits"], item["merged_prs"]) for item in available), default=0) or 1
    width, height = 1024, 340
    body: list[str] = []
    body.append(f'<rect x="748" y="14" width="252" height="58" rx="8" fill="#111820" stroke="#30363d"/>')
    body.append(f'<text x="764" y="35" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="9">YEAR-TO-DATE GRADE</text>')
    body.append(f'<text x="764" y="59" fill="#7ee787" font-family="Arial,Helvetica,sans-serif" font-size="21" font-weight="700">{html.escape(ytd_grade)}</text>')
    body.append(f'<text x="832" y="39" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="9">COMMITS</text>')
    body.append(f'<text x="832" y="58" fill="#8fc6ff" font-family="Arial,Helvetica,sans-serif" font-size="16" font-weight="700">{total_commits}</text>')
    body.append(f'<text x="914" y="39" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="9">MERGED PRs</text>')
    body.append(f'<text x="914" y="58" fill="#7ee787" font-family="Arial,Helvetica,sans-serif" font-size="16" font-weight="700">{total_prs}</text>')

    chart_left, chart_width = 24, 976
    column = chart_width / 12
    baseline, max_bar = 222, 112
    for index, item in enumerate(months):
        center = chart_left + column * (index + 0.5)
        grade = grades[index]
        item = months[index]
        if grade != "—":
            grade_color = "#e3b341" if grade.startswith("C") else ("#79c0ff" if grade.startswith("B") else "#7ee787")
            body.append(f'<text x="{center:.1f}" y="94" text-anchor="middle" fill="{grade_color}" font-family="Arial,Helvetica,sans-serif" font-size="11" font-weight="700">{html.escape(grade)}</text>')
        if item is not None:
            commit_height = max_bar * item["commits"] / peak
            pr_height = max_bar * item["merged_prs"] / peak
            if item["commits"]:
                body.append(f'<rect x="{center - 14:.1f}" y="{baseline - commit_height:.1f}" width="12" height="{commit_height:.1f}" rx="2" fill="#58a6ff"/>')
            if item["merged_prs"]:
                body.append(f'<rect x="{center + 2:.1f}" y="{baseline - pr_height:.1f}" width="12" height="{pr_height:.1f}" rx="2" fill="#3fb950"/>')
        body.append(f'<text x="{center:.1f}" y="{baseline + 17}" text-anchor="middle" fill="#c9d1d9" font-family="Arial,Helvetica,sans-serif" font-size="11">{MONTHS[index]}</text>')
        commits_label = f'{item["commits"]} commits' if item is not None else "—"
        prs_label = f'{item["merged_prs"]} merged PRs' if item is not None else "—"
        body.append(f'<text x="{center:.1f}" y="{baseline + 34}" text-anchor="middle" fill="#8fc6ff" font-family="Arial,Helvetica,sans-serif" font-size="9">{commits_label}</text>')
        body.append(f'<text x="{center:.1f}" y="{baseline + 48}" text-anchor="middle" fill="#7ee787" font-family="Arial,Helvetica,sans-serif" font-size="9">{prs_label}</text>')
    body.append(f'<line x1="24" y1="{baseline}" x2="1000" y2="{baseline}" stroke="#46515e"/>')
    body.append('<line x1="24" y1="295" x2="1000" y2="295" stroke="#252d37"/>')
    body.append(f'<text x="24" y="318" fill="#8b949e" font-family="Arial,Helvetica,sans-serif" font-size="10">Grades compare each month with your own completed-month averages; they describe activity, not coding skill.</text>')
    body.append(f'<text x="1000" y="318" text-anchor="end" fill="#6e7681" font-family="Arial,Helvetica,sans-serif" font-size="10">Counts through {html.escape(through_date)} · Asia/Shanghai · aggregate activity</text>')
    return svg_card(
        f"{year} Activity",
        "Commits authored and pull requests merged · exact monthly totals shown below the chart",
        "\n  ".join(body),
        height=340,
        width=width,
    )


def main(now: datetime | None = None) -> None:
    if not TOKEN:
        raise SystemExit("The stored GitHub read token is required to build aggregate stats.")
    now = now or datetime.now(ZoneInfo("Asia/Shanghai"))
    year = now.year
    repos = fetch_repositories()
    with ThreadPoolExecutor(max_workers=6) as pool:
        language_sets = list(pool.map(fetch_language_bytes, repos))

    stars = sum(int(repo.get("stargazers_count", 0)) for repo in repos)
    languages: dict[str, int] = {}
    for language_set in language_sets:
        for name, count in language_set.items():
            languages[name] = languages.get(name, 0) + int(count)

    activity: list[dict[str, int] | None] = [fetch_month_activity(year, month) for month in range(1, now.month + 1)]
    activity.extend(None for _ in range(now.month, 12))
    grades, ytd_grade = calculate_grades(activity, now.month, now.day, year)
    through_date = now.strftime("%b %d").replace(" 0", " ")
    activity_card = activity_svg(year, activity, grades, ytd_grade, through_date)
    available_activity = [item for item in activity if item is not None]
    year_commits = sum(item["commits"] for item in available_activity)
    year_merged_prs = sum(item["merged_prs"] for item in available_activity)
    stat_items = [("Commits", str(year_commits)), ("PRs merged", str(year_merged_prs)), ("Repositories", str(len(repos))), ("Stars", str(stars))]
    stat_body_parts = []
    for index, (label, value) in enumerate(stat_items):
        x = 26 + index * 116
        stat_body_parts.append(
            f'<text x="{x}" y="105" fill="#58a6ff" font-family="Arial,Helvetica,sans-serif" font-size="26" font-weight="700">{html.escape(value)}</text>'
            f'<text x="{x}" y="128" fill="#c9d1d9" font-family="Arial,Helvetica,sans-serif" font-size="12">{html.escape(label)}</text>'
        )
    stat_body_parts.append(f'<text x="24" y="160" fill="#6e7681" font-family="Arial,Helvetica,sans-serif" font-size="10">{len(languages)} languages · aggregate public and private repo stats</text>')
    stats_svg = svg_card(f"{year} at a glance", f"Year-to-date contributions through {through_date} · Asia/Shanghai", "\n  ".join(stat_body_parts), 180)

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
        180,
    )

    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "github-stats.svg").write_text(stats_svg, encoding="utf-8")
    (OUT / "top-languages.svg").write_text(langs_svg, encoding="utf-8")
    (OUT / "activity.svg").write_text(activity_card, encoding="utf-8")
    # Deliberately report only aggregate counts, never repository metadata.
    print(f"Generated aggregate stats for {len(repos)} owned repositories and {len(languages)} languages; activity covers {year} year-to-date.")


if __name__ == "__main__":
    main()
