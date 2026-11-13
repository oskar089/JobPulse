"""Self-contained HTML insights report.

The page carries inline CSS and inline SVG only: no scripts and no external
requests. Every dynamic value comes from scraped postings or user input, so it
is HTML-escaped before it reaches the markup.
"""

from collections import Counter
from html import escape

BAR_HEIGHT = 22
BAR_GAP = 8
LABEL_WIDTH = 160
CHART_WIDTH = 520
DATE_LENGTH = len("YYYY-MM-DD")

_STYLE = """
body{font-family:system-ui,sans-serif;margin:2rem;color:#1f2933;background:#f7f9fb}
h1{margin-bottom:.25rem}section{margin-top:2rem}
table{border-collapse:collapse;width:100%;background:#fff}
th,td{border:1px solid #d9e2ec;padding:.4rem .6rem;text-align:left}
th{background:#e4ecf3}.empty{color:#829ab1}
svg text{font-size:12px;fill:#1f2933}svg rect{fill:#3e7cb1}
"""


def _bar_chart(title: str, rows: list[tuple[str, int]]) -> str:
    height = max(len(rows), 1) * (BAR_HEIGHT + BAR_GAP)
    peak = max((value for _, value in rows), default=0) or 1
    bars_width = CHART_WIDTH - LABEL_WIDTH - 40
    parts = [
        f'<svg role="img" aria-label="{escape(title)}" width="{CHART_WIDTH}" '
        f'height="{height}" viewBox="0 0 {CHART_WIDTH} {height}">'
    ]
    if not rows:
        parts.append(f'<text x="0" y="{BAR_HEIGHT - 6}" class="empty">No data</text>')
    for index, (label, value) in enumerate(rows):
        y = index * (BAR_HEIGHT + BAR_GAP)
        width = round(value / peak * bars_width)
        text_y = y + BAR_HEIGHT - 6
        parts.append(
            f'<text x="0" y="{text_y}">{escape(label)}</text>'
            f'<rect x="{LABEL_WIDTH}" y="{y}" width="{width}" height="{BAR_HEIGHT}"></rect>'
            f'<text x="{LABEL_WIDTH + width + 6}" y="{text_y}">{value}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)


def _cell(value: object) -> str:
    return f"<td>{escape(str(value))}</td>" if value not in (None, "") else "<td>-</td>"


def _application_rows(applications: list[dict]) -> str:
    if not applications:
        return '<tr><td colspan="5" class="empty">No applications yet</td></tr>'
    rows = []
    for item in applications:
        score = item.get("match_score")
        submitted = item.get("submitted_at")
        rows.append(
            "<tr>"
            + _cell(item.get("company"))
            + _cell(item.get("title"))
            + _cell(item.get("status"))
            + _cell(f"{score:.1f}" if isinstance(score, int | float) else None)
            + _cell(str(submitted)[:DATE_LENGTH] if submitted else None)
            + "</tr>"
        )
    return "".join(rows)


def render_report_html(user_name: str, applications: list[dict], skill_gaps: list[dict]) -> str:
    """Render the insights dashboard as one standalone HTML document."""
    statuses = Counter(str(item.get("status") or "unknown") for item in applications)
    status_rows = sorted(statuses.items(), key=lambda item: (-item[1], item[0]))
    gap_rows = [(str(gap["skill"]), int(gap["count"])) for gap in skill_gaps]
    return (
        "<!DOCTYPE html>"
        '<html lang="en"><head><meta charset="utf-8">'
        f"<title>Job search report - {escape(user_name)}</title>"
        f"<style>{_STYLE}</style></head><body>"
        f"<h1>Job search report</h1><p>{escape(user_name)} - "
        f"{len(applications)} applications</p>"
        "<section><h2>Status distribution</h2>"
        f"{_bar_chart('Applications by status', status_rows)}</section>"
        "<section><h2>Top skill gaps</h2>"
        f"{_bar_chart('Most frequent skill gaps', gap_rows)}</section>"
        "<section><h2>Applications</h2><table><thead><tr>"
        "<th>Company</th><th>Title</th><th>Status</th><th>Match score</th><th>Submitted</th>"
        f"</tr></thead><tbody>{_application_rows(applications)}</tbody></table></section>"
        "</body></html>"
    )
