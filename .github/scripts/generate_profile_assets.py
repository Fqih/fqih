#!/usr/bin/env python3
"""Render the profile README SVGs (header, stats, languages).

Live numbers come from the GitHub GraphQL API. Static copy mirrors the
portfolio (faqihhakim.tech: site.config.ts, lib/copy.ts) and must be
updated by hand when the portfolio changes. No timestamps are rendered,
so the workflow only commits when a number actually changes.
"""

import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections import Counter

GRAPHQL_URL = "https://api.github.com/graphql"
OUTPUT_DIR = "svg"
WIDTH = 960

# Portfolio palette (porto/tailwind.config.js).
PAPER = "#F8F7F3"
BORDER = "#DED8CA"
GRID = "#C8BAA3"
INK = "#161512"
MUTED = "#77664F"
SUBTLE = "#AD9D7F"
ACCENT = "#B7361A"
STATUS = "#0F9D58"
SUN = "#F4B400"

# Dark variant: same layout, palette remapped in one pass onto GitHub's
# dark neutrals so cards blend into the page; accent lifted for contrast.
DARK = {
    PAPER: "#0D1117",
    BORDER: "#30363D",
    GRID: "#3D444D",
    INK: "#E6EDF3",
    MUTED: "#9198A1",
    SUBTLE: "#6E7681",
    ACCENT: "#F0714F",
    STATUS: "#3FB950",
}
DARK_PATTERN = re.compile("|".join(map(re.escape, DARK)))

SERIF = "Newsreader, Georgia, 'Times New Roman', serif"
SANS = "Inter, 'Segoe UI', system-ui, sans-serif"
MONO = "'Roboto Mono', ui-monospace, SFMono-Regular, Menlo, monospace"

PROFILE = {
    "name": "Muhammad Faqih Hakim",
    "initials": "FH",
    "title": "AI/ML Engineer",
    "focus": "Agentic AI · Graph ML · HPC / Local LLMs",
    "now": "AI Engineer @ Telkom Indonesia",
    "status": "Open to full-time roles · early 2027",
    "location": "JAKARTA, ID",
}

# Rank lower bounds per metric, best first: SSS, SS, S, A, B; below that is C.
RANKS = ("SSS", "SS", "S", "A", "B")
THRESHOLDS = {
    "contributions": (3000, 2000, 1000, 500, 100),
    "followers": (200, 100, 50, 20, 5),
    "stars": (500, 200, 100, 30, 5),
    "repo_count": (100, 60, 40, 20, 8),
    "prs": (500, 300, 150, 50, 10),
    "issues": (200, 100, 50, 20, 5),
    "languages": (14, 11, 8, 6, 4),
}


def rank(metric, value):
    return next((name for name, bound in zip(RANKS, THRESHOLDS[metric]) if value >= bound), "C")

ICONS_FILE = os.path.join(os.path.dirname(__file__), "..", "icons", "simple-icons.json")

STACK = [
    "python", "pytorch", "tensorflow", "scikitlearn", "huggingface", "langchain",
    "ollama", "nvidia", "neo4j", "qdrant", "postgresql", "docker", "googlecloud",
    "typescript", "react", "tailwindcss",
]

PROJECTS = [  # (file, name, metric, kind)
    ("fraud", "Fraud Detection", "25M+ txn · F1 94.28%", "Graph ML + RAG"),
    ("dgx", "DGX Chatbot", "2,000+ students", "Hybrid RAG · DGX A100"),
    ("vera", "Vera", "97%+ acc · 159 branches", "Agentic finance"),
    ("avo", "Avo", "sandboxed · 3-tier failover", "Autonomous agent"),
]

# Simple Icons dropped LinkedIn, so its glyph is drawn by hand.
LINKEDIN_PATH = (
    "M6.5 8.5h3v9h-3zM8 4.2a1.75 1.75 0 1 1 0 3.5 1.75 1.75 0 0 1 0-3.5z"
    "M11.5 8.5h2.9v1.3c.4-.8 1.4-1.5 2.9-1.5 3 0 3.6 2 3.6 4.6v4.6h-3v-4.1"
    "c0-1 0-2.3-1.4-2.3s-1.6 1.1-1.6 2.2v4.2h-3z"
)
ARROW_PATH = "M7 17 17 7M9 7h8v8"
LINK_PATH = (
    "M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1"
    "M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"
)

QUERY = """
query($login: String!, $after: String) {
  user(login: $login) {
    followers { totalCount }
    issues { totalCount }
    pullRequests { totalCount }
    contributionsCollection {
      contributionCalendar { totalContributions }
    }
    repositories(first: 100, after: $after, ownerAffiliations: OWNER,
                 isFork: false, privacy: PUBLIC) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        stargazerCount
        primaryLanguage { name color }
        languages(first: 10) { nodes { name } }
      }
    }
  }
}
"""


def esc(value):
    return html.escape(str(value), quote=True)


def graphql(token, variables):
    request = urllib.request.Request(
        GRAPHQL_URL,
        data=json.dumps({"query": QUERY, "variables": variables}).encode(),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "profile-assets",
        },
    )
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read())
    if "errors" in data:
        raise RuntimeError(json.dumps(data["errors"]))
    return data["data"]["user"]


def fetch_profile(token, login):
    after, repos, user = None, [], None
    while True:
        user = graphql(token, {"login": login, "after": after})
        page = user["repositories"]
        repos += page["nodes"]
        if not page["pageInfo"]["hasNextPage"]:
            break
        after = page["pageInfo"]["endCursor"]
    return {
        "contributions": user["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        "repo_count": user["repositories"]["totalCount"],
        "stars": sum(repo["stargazerCount"] for repo in repos),
        "followers": user["followers"]["totalCount"],
        "issues": user["issues"]["totalCount"],
        "prs": user["pullRequests"]["totalCount"],
        "languages": len({n["name"] for repo in repos for n in repo["languages"]["nodes"]}),
        "repos": repos,
    }


def fetch_with_fallback(login):
    # STATS_TOKEN (PAT) sees private contributions but expires; the
    # workflow's own GITHUB_TOKEN never expires, so it is the fallback.
    tokens = [(name, os.environ.get(name)) for name in ("STATS_TOKEN", "GH_TOKEN", "GITHUB_TOKEN")]
    tokens = [(name, token) for name, token in tokens if token]
    if not tokens:
        sys.exit("Set STATS_TOKEN, GH_TOKEN or GITHUB_TOKEN")
    for index, (name, token) in enumerate(tokens):
        try:
            return fetch_profile(token, login)
        except urllib.error.HTTPError as exc:
            if exc.code not in (401, 403) or index == len(tokens) - 1:
                raise
            print(f"::warning::{name} rejected (HTTP {exc.code}); falling back", file=sys.stderr)


def compact(value):
    return f"{value / 1000:.1f}k".replace(".0k", "k") if value >= 10_000 else f"{value:,}"


def card(height, label, body, width=WIDTH):
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {width} {height}' width='100%' "
        f"role='img' aria-label='{esc(label)}'><title>{esc(label)}</title>"
        "<defs><pattern id='g' width='32' height='32' patternUnits='userSpaceOnUse'>"
        f"<path d='M32 0H0V32' fill='none' stroke='{GRID}' stroke-opacity='.28'/></pattern></defs>"
        f"<rect x='.5' y='.5' width='{width - 1}' height='{height - 1}' rx='14' fill='{PAPER}' stroke='{BORDER}'/>"
        f"<rect x='.5' y='.5' width='{width - 1}' height='{height - 1}' rx='14' fill='url(#g)'/>"
        f"{body}</svg>\n"
    )


def text(x, y, content, font, size, fill, extra=""):
    return f"<text x='{x}' y='{y}' font-family=\"{font}\" font-size='{size}' fill='{fill}' {extra}>{esc(content)}</text>"


def wave_path(top, amp, period, bottom):
    # Two card-widths long so a translateX of -WIDTH loops seamlessly;
    # period must divide WIDTH.
    d = f"M0 {top} Q{period / 4} {top - amp} {period / 2} {top}"
    d += "".join(f" T{x} {top}" for x in range(period, 2 * WIDTH + 1, period // 2))
    return f"{d} V{bottom} H0Z"


def render_waves(height, band=46):
    top = height - band
    layers = [  # (color, opacity, amplitude, period, seconds, reverse)
        (GRID, 0.45, 9, 480, 18, False),
        (SUBTLE, 0.22, 7, 320, 12, True),
        (ACCENT, 0.5, 5, 240, 8, False),
    ]
    style = (
        "<style>"
        f"@keyframes drift{{to{{transform:translateX(-{WIDTH}px)}}}}"
        "@keyframes pulse{50%{opacity:.25}}"
        ".wave{animation:drift linear infinite}.pulse{animation:pulse 2.4s ease-in-out infinite}"
        "@media (prefers-reduced-motion:reduce){.wave,.pulse{animation:none}}"
        "</style>"
    )
    paths = "".join(
        f"<path class='wave' d='{wave_path(top + 10 + index * 10, amp, period, height)}' fill='{color}' "
        f"fill-opacity='{opacity}' style='animation-duration:{seconds}s"
        f"{';animation-direction:reverse' if reverse else ''}'/>"
        for index, (color, opacity, amp, period, seconds, reverse) in enumerate(layers)
    )
    clip = f"<clipPath id='edge'><rect x='1' y='1' width='{WIDTH - 2}' height='{height - 2}' rx='13'/></clipPath>"
    return f"{style}{clip}<g clip-path='url(#edge)'>{paths}</g>"


def render_sun(cx, cy, r=22):
    rays = "".join(
        f"<line x1='{cx}' y1='{cy - r - 6}' x2='{cx}' y2='{cy - r - 14}' stroke='{SUN}' stroke-width='3' "
        f"stroke-linecap='round' transform='rotate({angle} {cx} {cy})'/>"
        for angle in range(0, 360, 30)
    )
    style = (
        "<style>"
        "@keyframes rise{50%{transform:translateY(-7px)}}"
        "@keyframes spin{to{transform:rotate(360deg)}}"
        "@keyframes glow{50%{opacity:.04}}"
        ".sun{animation:rise 9s ease-in-out infinite}"
        f".rays{{animation:spin 40s linear infinite;transform-origin:{cx}px {cy}px}}"
        ".halo{animation:glow 4s ease-in-out infinite}"
        "@media (prefers-reduced-motion:reduce){.sun,.rays,.halo{animation:none}}"
        "</style>"
    )
    return (
        f"{style}<g class='sun'>"
        f"<circle class='halo' cx='{cx}' cy='{cy}' r='{r + 18}' fill='{SUN}' fill-opacity='.12'/>"
        f"<g class='rays' stroke-opacity='.85'>{rays}</g>"
        f"<circle cx='{cx}' cy='{cy}' r='{r}' fill='{SUN}'/></g>"
    )


def language_shares(repos, top=4):
    colors, counts = {}, Counter()
    for repo in repos:
        language = repo["primaryLanguage"]
        if language:
            counts[language["name"]] += 1
            colors[language["name"]] = language["color"] or SUBTLE
    total = sum(counts.values()) or 1
    ranked = counts.most_common(top)
    other = total - sum(count for _, count in ranked)
    if other:
        ranked.append(("Other", other))
        colors["Other"] = BORDER
    return [(name, count / total, colors[name]) for name, count in ranked]


def render_identity(p):
    return "".join([
        f"<circle class='pulse' cx='44' cy='41' r='5' fill='{STATUS}'/>",
        text(58, 46, p["status"].upper(), MONO, 12, MUTED, "letter-spacing='1.2'"),
        text(916, 46, p["location"], MONO, 12, SUBTLE, "text-anchor='end' letter-spacing='1.2'"),
        text(36, 98, p["name"], SERIF, 44, INK, "font-weight='500' letter-spacing='-1'"),
        text(38, 130, p["title"], SANS, 20, ACCENT, "font-weight='600'"),
        text(202, 130, p["focus"], SANS, 17, MUTED),
        text(38, 158, "NOW", MONO, 11, ACCENT, "font-weight='700' letter-spacing='1.5'"),
        text(82, 158, p["now"], MONO, 13, INK),
        f"<g transform='rotate(-4 880 92)'>"
        f"<rect x='852' y='64' width='56' height='56' rx='6' fill='{ACCENT}'/>"
        f"<rect x='856.5' y='68.5' width='47' height='47' rx='4' fill='none' stroke='{PAPER}' stroke-opacity='.7'/>"
        + text(880, 101, p["initials"], SERIF, 25, PAPER, "text-anchor='middle' font-weight='600'")
        + "</g>",
        f"<line x1='38' y1='178' x2='922' y2='178' stroke='{BORDER}'/>",
    ])


def render_rank_tag(x, y, label, top):
    # Tracked mono micro-label with a hairline underline; only SSS/SS shimmer.
    width = len(label) * 5.4 + (len(label) - 1) * 1.6
    color = ACCENT if top else MUTED
    shimmer = " class='shimmer'" if top else ""
    return (
        f"<g{shimmer}>"
        + text(f"{x:.1f}", y, label, MONO, 9, color, "font-weight='700' letter-spacing='1.6'")
        + f"<line x1='{x:.1f}' y1='{y + 4}' x2='{x + width:.1f}' y2='{y + 4}' stroke='{color}' "
        f"stroke-opacity='{0.9 if top else 0.45}' stroke-width='1'/></g>"
    )


def render_stats_row(data, y=228):
    cells = [  # (metric, value, label)
        ("contributions", compact(data["contributions"]), "contributions"),
        ("followers", str(data["followers"]), "followers"),
        ("stars", str(data["stars"]), "stars earned"),
        ("repo_count", str(data["repo_count"]), "public repos"),
        ("prs", str(data["prs"]), "pull requests"),
        ("issues", str(data["issues"]), "issues"),
        ("languages", str(data["languages"]), "languages"),
    ]
    cell_w = (WIDTH - 76) / len(cells)
    parts = []
    for index, (metric, value, label) in enumerate(cells):
        x = 38 + index * cell_w + (14 if index else 0)
        tier = rank(metric, data[metric])
        parts.append(
            f"<g class='rk' style='animation-delay:{index * 0.12:.2f}s'>"
            + render_rank_tag(x, y - 28, tier, tier in ("SSS", "SS"))
            + text(f"{x:.1f}", y, value, SERIF, 30, ACCENT if index < 3 else INK, "font-weight='500'")
            + text(f"{x:.1f}", y + 17, label.upper(), MONO, 10, MUTED, "letter-spacing='1'")
            + "</g>"
        )
        if index:
            parts.append(
                f"<line x1='{x - 14:.1f}' y1='{y - 30}' x2='{x - 14:.1f}' y2='{y + 18}' stroke='{BORDER}'/>"
            )
    style = (
        "<style>@keyframes rk{from{opacity:0;transform:translateY(5px)}to{opacity:1;transform:none}}"
        "@keyframes shimmer{50%{opacity:.45}}"
        ".rk{opacity:0;animation:rk .7s ease-out forwards}"
        ".shimmer{animation:shimmer 2.8s ease-in-out infinite}"
        "@media (prefers-reduced-motion:reduce){.rk{opacity:1;animation:none}.shimmer{animation:none}}</style>"
    )
    summary = ", ".join(f"{value} {label} (rank {rank(metric, data[metric])})" for metric, value, label in cells)
    return style + "".join(parts), summary


def render_languages_row(shares, y=270):
    bar_x, bar_w = 38, WIDTH - 76
    parts = [f"<clipPath id='bar'><rect x='{bar_x}' y='{y}' width='{bar_w}' height='6' rx='3'/></clipPath><g clip-path='url(#bar)'>"]
    x = bar_x
    for _, share, color in shares:
        parts.append(f"<rect x='{x:.1f}' y='{y}' width='{bar_w * share + 0.5:.1f}' height='6' fill='{color}'/>")
        x += bar_w * share
    parts.append("</g>")
    x = bar_x
    for name, share, color in shares:
        label = f"{name} {share * 100:.0f}%"
        parts.append(f"<circle cx='{x + 4}' cy='{y + 24}' r='4' fill='{color}'/>")
        parts.append(text(x + 14, y + 28, label, MONO, 11, MUTED))
        x += 14 + len(label) * 7 + 22
    return "".join(parts)


def render_profile(data):
    p = PROFILE
    height = 340
    stats, summary = render_stats_row(data)
    shares = language_shares(data["repos"])
    body = render_sun(700, 78, r=18) + render_waves(height, band=40) + render_identity(p) + stats + render_languages_row(shares)
    languages = ", ".join(f"{name} {share * 100:.0f}%" for name, share, _ in shares)
    return card(height, f"{p['name']}, {p['title']}. {summary}. Languages: {languages}", body)


def load_icons():
    with open(ICONS_FILE, encoding="utf-8") as handle:
        return json.load(handle)


def is_dark(hex_color):
    r, g, b = (int(hex_color[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b < 60


def icon(path, x, y, size, fill):
    scale = size / 24
    return f"<path transform='translate({x} {y}) scale({scale:.3f})' d='{path}' fill='{fill}'/>"


def render_stack(icons, size=30, gap=24):
    count = len(STACK)
    row_w = count * size + (count - 1) * gap
    x0 = (WIDTH - row_w) / 2
    parts = []
    for index, slug in enumerate(STACK):
        brand = icons[slug]
        fill = INK if is_dark(brand["hex"]) else brand["hex"]
        parts.append(icon(brand["path"], round(x0 + index * (size + gap), 1), 21, size, fill))
    names = ", ".join(icons[slug]["title"] for slug in STACK)
    return card(72, f"Stack: {names}", "".join(parts))


def render_project(index, name, metric, kind, width=228, height=92):
    body = "".join([
        text(18, 28, f"{index:02d}", MONO, 11, ACCENT, "font-weight='700' letter-spacing='1'"),
        text(46, 28, kind.upper(), MONO, 9, SUBTLE, "letter-spacing='1'"),
        f"<path transform='translate({width - 34} 14) scale(.75)' d='{ARROW_PATH}' fill='none' "
        f"stroke='{MUTED}' stroke-width='2' stroke-linecap='round'/>",
        text(18, 58, name, SERIF, 22, INK, "font-weight='500'"),
        text(18, 78, metric, MONO, 10, MUTED),
    ])
    return card(height, f"{name}: {kind}, {metric}", body, width)


def render_link(label, path, background, glyph="#FFFFFF", stroke=False):
    paint = f"fill='none' stroke='{glyph}' stroke-width='2.2' stroke-linecap='round'" if stroke else f"fill='{glyph}'"
    return (
        "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 44 44' width='44' height='44' "
        f"role='img' aria-label='{esc(label)}'><title>{esc(label)}</title>"
        f"<rect width='44' height='44' rx='12' fill='{background}'/>"
        f"<path transform='translate(10 10) scale(1)' d='{path}' {paint}/></svg>\n"
    )


def write_static(name, content):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    with open(os.path.join(OUTPUT_DIR, f"{name}.svg"), "w", encoding="utf-8") as handle:
        handle.write(content)


def write(name, content):
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    variants = {"light": content, "dark": DARK_PATTERN.sub(lambda m: DARK[m.group()], content)}
    for theme, svg in variants.items():
        with open(os.path.join(OUTPUT_DIR, f"{name}-{theme}.svg"), "w", encoding="utf-8") as handle:
            handle.write(svg)


def main():
    login = os.environ.get("GH_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "Fqih"
    data = fetch_with_fallback(login)
    icons = load_icons()
    write("profile", render_profile(data))
    write("stack", render_stack(icons))
    for index, (slug, name, metric, kind) in enumerate(PROJECTS, start=1):
        write(f"project-{slug}", render_project(index, name, metric, kind))
    write_static("link-portfolio", render_link("Portfolio", ARROW_PATH, ACCENT, stroke=True))
    write_static("link-connect", render_link("Connect", LINK_PATH, "#5F5142", stroke=True))
    write_static("link-linkedin", render_link("LinkedIn", LINKEDIN_PATH, "#0A66C2"))
    write_static("link-huggingface", render_link("Hugging Face", icons["huggingface"]["path"], "#FFD21E", glyph="#161512"))
    write_static("link-email", render_link("Email", icons["gmail"]["path"], "#EA4335"))
    print(f"{login}: {data['contributions']} contributions, {data['repo_count']} repos, {data['stars']} stars")


if __name__ == "__main__":
    main()
