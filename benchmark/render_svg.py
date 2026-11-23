"""Render an animated SVG comparison from the benchmark results.

Usage:
    uv run python benchmark/benchmark.py --repeat 3 --out benchmark/results.json
    uv run python benchmark/render_svg.py

The SVG is self-contained: bars grow with SMIL animations and need no script.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

PANELS = (
    ("Base import RSS", "import_rss", "lower", "bytes"),
    ("After client setup", "client_rss", "lower", "bytes"),
    ("Cache RAM (total)", "total_rss", "lower", "bytes"),
    ("Peak RSS", "peak_rss", "lower", "bytes"),
    ("Fill CPU", "fill_cpu", "lower", "seconds"),
    ("HTTP requests / s", "http_rps", "higher", "rate"),
)
COLORS = {
    "rum": "#A371F7",
    "pycord": "#F0883E",
    "disnake": "#DB61A2",
    "discordpy": "#5865F2",
    "nextcord": "#3FB950",
    "shoal": "#39C5CF",
}
LABELS = {
    "rum": "rum",
    "pycord": "pycord",
    "disnake": "disnake",
    "discordpy": "discord.py",
    "nextcord": "nextcord",
    "shoal": "shoal",
}
PANEL_W, PANEL_H = 380, 290
LEFT, GAP, TOP = 30, 20, 112
WIDTH, HEIGHT = 1240, 800
BAR_X, BAR_W = 96, 176


def fmt(value: float, kind: str) -> str:
    if kind == "bytes":
        if abs(value) < 1024**2:
            return f"{value / 1024:.0f} KiB"
        return f"{value / 1024**2:.1f} MiB"
    if kind == "seconds":
        return f"{value:.1f}s"
    return f"{value:,.0f}"


def panel(
    index: int, rows: list[dict[str, Any]], spec: tuple[str, str, str, str]
) -> list[str]:
    title, key, direction, kind = spec
    px = LEFT + (index % 3) * (PANEL_W + GAP)
    py = TOP + (index // 3) * (PANEL_H + GAP)
    best = (
        min(row[key] for row in rows)
        if direction == "lower"
        else max(row[key] for row in rows)
    )
    largest = max(row[key] for row in rows) or 1

    lines = [
        (
            f'<rect x="{px}" y="{py}" width="{PANEL_W}" height="{PANEL_H}" rx="12" '
            'fill="#161b22" stroke="#30363d"/>'
        ),
        (
            f'<text x="{px + 16}" y="{py + 28}" fill="#e6edf3" font-size="17" '
            f'font-weight="700">{title}</text>'
        ),
        (
            f'<text x="{px + 16}" y="{py + 48}" fill="#8b949e" font-size="12">'
            f"{'lower is better' if direction == 'lower' else 'higher is better'}</text>"
        ),
    ]

    for slot, row in enumerate(rows):
        value = row[key]
        width = max(2, value / largest * BAR_W)
        ry = py + 76 + slot * 32
        begin = 0.25 + index * 0.1 + slot * 0.06
        color = COLORS[row["lib"]]
        lines.extend(
            [
                (
                    f'<text x="{px + 16}" y="{ry + 12}" fill="{color}" font-size="13" '
                    f'font-weight="600">{LABELS[row["lib"]]}</text>'
                ),
                (
                    f'<rect x="{px + BAR_X}" y="{ry}" width="0" height="14" rx="4" '
                    f'fill="{color}" opacity="0.85">'
                    f'<animate attributeName="width" from="0" to="{width:.1f}" '
                    f'begin="{begin:.2f}s" dur="0.8s" fill="freeze" '
                    f'calcMode="spline" keyTimes="0;1" keySplines="0.16 0.8 0.3 1"/>'
                    f"</rect>"
                ),
                (
                    f'<text x="{px + 364}" y="{ry + 12}" fill="#e6edf3" font-size="12" '
                    f'text-anchor="end" opacity="0">{fmt(value, kind)}'
                    f'<animate attributeName="opacity" from="0" to="1" '
                    f'begin="{begin + 0.6:.2f}s" dur="0.25s" fill="freeze"/></text>'
                ),
            ]
        )
        if value == best:
            lines.append(
                f'<rect x="{px + BAR_X - 4}" y="{ry - 4}" width="{width + 8:.1f}" '
                f'height="22" rx="7" fill="none" stroke="{color}" stroke-width="1.2" '
                f'opacity="0"><animate attributeName="opacity" values="0;0.85;0" '
                'begin="1.6s" dur="2.6s" repeatCount="indefinite"/></rect>'
            )
    return lines


def render(rows: list[dict[str, Any]]) -> str:
    lines = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
            f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
            'aria-label="Benchmark comparison of six Discord Python libraries">'
        ),
        "<title>Discord library benchmarks</title>",
        (
            "<desc>Animated comparison of import memory, cache RAM, peak RSS, fill CPU "
            "and HTTP requests per second for rum, pycord, disnake, discord.py, "
            "nextcord and shoal.</desc>"
        ),
        '<rect width="100%" height="100%" fill="#0d1117"/>',
        (
            '<text x="30" y="46" fill="#e6edf3" font-size="28" font-weight="700" '
            'font-family="Inter, Segoe UI, Roboto, Helvetica, Arial, sans-serif">'
            "Discord libraries, measured</text>"
        ),
        (
            '<text x="30" y="72" fill="#8b949e" font-size="14" '
            'font-family="Inter, Segoe UI, Roboto, Helvetica, Arial, sans-serif">'
            "20,000 guilds · 25 members, 25 presences, 5 roles, 6 channels each · "
            "1,000 messages · all intents and cache flags · 3-run median</text>"
        ),
        (
            '<rect x="30" y="86" width="0" height="3" rx="1.5" fill="#A371F7">'
            '<animate attributeName="width" from="0" to="1180" begin="0.1s" '
            'dur="1.4s" fill="freeze"/></rect>'
        ),
    ]
    for index, spec in enumerate(PANELS):
        lines.append(
            '<g font-family="Inter, Segoe UI, Roboto, Helvetica, Arial, sans-serif">'
        )
        lines.extend(panel(index, rows, spec))
        lines.append("</g>")
    lines.extend(
        [
            (
                '<text x="30" y="748" fill="#8b949e" font-size="12" '
                'font-family="Inter, Segoe UI, Roboto, Helvetica, Arial, sans-serif">'
                "Base import is measured before client setup; Total RAM is resident memory above "
                "the interpreter baseline.</text>"
            ),
            (
                '<text x="30" y="770" fill="#8b949e" font-size="12" '
                'font-family="Inter, Segoe UI, Roboto, Helvetica, Arial, sans-serif">'
                "Nextcord and shoal keep a stock 50 req/s global limiter, which caps their "
                "HTTP bars. Generated from benchmark/results.json.</text>"
            ),
            "</svg>",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=root / "benchmark/results.json")
    parser.add_argument(
        "--out", type=Path, default=root / "docs/assets/library-benchmark.svg"
    )
    args = parser.parse_args()

    rows = json.loads(args.results.read_text(encoding="utf-8"))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(rows), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
