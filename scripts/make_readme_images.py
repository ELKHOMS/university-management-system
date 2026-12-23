"""Render the README charts from the synthetic demo database (run seed_demo first).

    python scripts/make_readme_images.py
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

import plotly.graph_objects as go  # noqa: E402
from django.db.models import Count  # noqa: E402

from academics import grading, services  # noqa: E402
from academics.models import Enrollment  # noqa: E402

OUT = ROOT / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)
NOTE = "Synthetic demo data from seed_demo"


def save(fig, name):
    import plotly
    from kaleido.scopes.plotly import PlotlyScope
    js = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
    png = PlotlyScope(plotlyjs=str(js)).transform(fig.to_plotly_json(), format="png", width=900, height=480, scale=2)
    (OUT / name).write_bytes(png)
    print("wrote", OUT / name)


def style(fig, title):
    fig.update_layout(title=dict(text=f"{title}<br><sup>{NOTE}</sup>", x=0.02), template="plotly_white",
                      font=dict(family="Inter, Arial", size=14, color="#0f172a"), margin=dict(l=60, r=30, t=90, b=60))
    return fig


order = [s[1] for s in grading.SCALE][::-1]
counts = dict(Enrollment.objects.filter(status="completed").values_list("letter").annotate(n=Count("id")))
fig = go.Figure(go.Bar(x=order, y=[counts.get(g, 0) for g in order], marker_color="#2563eb",
                       text=[counts.get(g, 0) for g in order], textposition="outside"))
fig.update_yaxes(title="Final grades")
save(style(fig, "Final grade distribution, completed terms"), "grade_distribution.png")

xs, ys = [], []
for e in (Enrollment.objects.filter(status="enrolled", section__term__is_current=True)
          .select_related("section").prefetch_related("results", "attendance", "section__exams")):
    rate, mark = services.attendance_rate(e), grading.final_mark(e)
    if rate is not None and mark is not None:
        xs.append(rate * 100)
        ys.append(float(mark))
fig = go.Figure(go.Scatter(x=xs, y=ys, mode="markers", marker=dict(size=6, color="#2563eb", opacity=0.45)))
fig.add_vline(x=75, line_dash="dash", line_color="#dc2626", annotation_text="75% attendance flag")
fig.update_xaxes(title="Attendance rate (%)")
fig.update_yaxes(title="Mark so far")
save(style(fig, "Attendance vs mark so far, current term"), "attendance_vs_mark.png")
