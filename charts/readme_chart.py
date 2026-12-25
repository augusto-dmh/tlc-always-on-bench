#!/usr/bin/env python3
"""Draws the README chart (results-light.svg, results-dark.svg) from results/stripe/."""
import json
import pathlib

HERE = pathlib.Path(__file__).resolve().parent
RESULTS = HERE.parent / "results" / "stripe"
WAYS = [("plain", "Plain session"), ("chain", "Skill chain"), ("persona", "Personas"), ("openbot-role", "Role bots")]
THEMES = {
    "light": {"bg": "#ffffff", "ink": "#191919", "muted": "#666666", "line": "#d9d9d9", "mark": "#257de0"},
    "dark": {"bg": "#0d1117", "ink": "#efefef", "muted": "#9c9c9c", "line": "#3a3f47", "mark": "#338ced"},
}
W, H, TOP, ROW = 960, 372, 122, 58
LEFT, RIGHT = (190, 530), (620, 860)   # x range of each panel
LO, HI = 56, 64


def runs(way: str) -> list:
    out = []
    for d in sorted((RESULTS / way).iterdir()):
        score, result = (json.loads((d / f).read_text(encoding="utf-8")) for f in ("score.json", "result.json"))
        out.append((score["i_met"] + score["t_met"], result["api_price_usd"]))
    return out


def draw(c: dict) -> str:
    data = {way: runs(way) for way, _ in WAYS}
    cost = {way: sum(p for _, p in r) / len(r) for way, r in data.items()}
    x = lambda v: LEFT[0] + (v - LO) / (HI - LO) * (LEFT[1] - LEFT[0])
    text = lambda px, py, s, size=14, fill="ink", weight=400, anchor="start": (
        f'<text x="{px:.1f}" y="{py:.1f}" font-size="{size}" fill="{c[fill]}" font-weight="{weight}" text-anchor="{anchor}">{s}</text>')
    bottom = TOP + ROW * len(WAYS) - 14
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
         f'font-family="-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif">',
         "<title>Checks passed and cost per run on the Stripe feature, by way of working</title>",
         f'<rect width="{W}" height="{H}" fill="{c["bg"]}"/>',
         text(24, 34, "Similar quality, very different cost", 20, weight=600),
         text(LEFT[0], 72, "Checks passed, out of 64", 14, weight=600),
         text(LEFT[0], 91, "one dot per run, axis starts at 56", 12, "muted"),
         text(RIGHT[0], 72, "Cost per run", 14, weight=600),
         text(RIGHT[0], 91, "average of three runs, API list price", 12, "muted")]
    for v in range(LO, HI + 1, 2):
        o.append(f'<line x1="{x(v):.1f}" x2="{x(v):.1f}" y1="{TOP - 14}" y2="{bottom}" stroke="{c["line"]}" stroke-width="1"/>')
        o.append(text(x(v), bottom + 20, v, 12, "muted", anchor="middle"))
    for i, (way, name) in enumerate(WAYS):
        y = TOP + ROW * i + 12
        o.append(text(24, y + 5, name, 15, weight=600))
        scores = [s for s, _ in data[way]]
        for s in sorted(set(scores)):
            n = scores.count(s)
            for k in range(n):                       # equal scores stack vertically
                o.append(f'<circle cx="{x(s):.1f}" cy="{y + (k - (n - 1) / 2) * 17:.1f}" r="7" fill="{c["mark"]}" stroke="{c["bg"]}" stroke-width="2"/>')
        w = cost[way] / max(cost.values()) * (RIGHT[1] - RIGHT[0])
        o.append(f'<path d="M{RIGHT[0]} {y - 11}h{w - 4:.1f}a4 4 0 0 1 4 4v14a4 4 0 0 1 -4 4h-{w - 4:.1f}z" fill="{c["mark"]}"/>')
        o.append(text(RIGHT[0] + w + 10, y + 5, f"${cost[way]:.2f}", 15, weight=600))
    o.append(f'<line x1="{RIGHT[0]}" x2="{RIGHT[0]}" y1="{TOP - 14}" y2="{bottom}" stroke="{c["muted"]}" stroke-width="1"/>')
    return "\n".join(o + ["</svg>", ""])


for theme, colors in THEMES.items():
    (HERE / f"results-{theme}.svg").write_text(draw(colors), encoding="utf-8", newline="\n")
