"""Shared, evidence-first chart selection and rendering for Seepsight.

Charts are only rendered when the supplied table contains the required fields.
No missing values are invented and no chart is inferred from a narrative alone.
"""
from __future__ import annotations

import re

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go


ALIASES = {
    "date": ("po_month", "month", "period", "date", "invoice_date", "payment_date", "market_price_date"),
    "supplier": ("supplier", "supplier_name", "vendor", "entity"),
    "product": ("product", "commodity", "item", "sku"),
    "issue": ("finding_type", "issue", "issue_type", "category", "risk_type"),
    "spend": ("spend", "po_total", "po_total_amount", "purchase_value", "amount"),
    "exposure": ("exposure", "leakage", "potential_exposure", "total_exposure", "total"),
    "count": ("findings", "orders", "count", "transactions", "records"),
    "actual": ("actual_price", "avg_po_unit_price", "invoice_unit_price", "po_unit_price", "actual"),
    "benchmark": ("benchmark_price", "market_price", "reference_price", "contract_unit_price", "benchmark"),
    "x": ("x", "ordered_qty", "quantity", "spend"),
    "y": ("y", "exposure", "leakage", "price_gap_pct", "days_late"),
}


def _column(frame, key):
    lookup = {str(col).strip().casefold(): col for col in frame.columns}
    for candidate in ALIASES.get(key, ()):
        if candidate.casefold() in lookup:
            return lookup[candidate.casefold()]
    return None


def _numeric(frame, column):
    if column is None:
        return pd.Series(dtype=float)
    return pd.to_numeric(frame[column], errors="coerce")


def _clean(frame):
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return pd.DataFrame()
    result = frame.copy()
    result.columns = [str(c).strip() for c in result.columns]
    return result


def select_chart(frame, question="", chart_type=None):
    """Choose one chart from the data structure and question intent."""
    data = _clean(frame)
    if data.empty:
        return None
    q = str(question or "").casefold()
    date = _column(data, "date")
    supplier = _column(data, "supplier")
    product = _column(data, "product")
    issue = _column(data, "issue")
    spend = _column(data, "spend")
    exposure = _column(data, "exposure")
    count = _column(data, "count")
    actual = _column(data, "actual")
    benchmark = _column(data, "benchmark")
    x = _column(data, "x")
    y = _column(data, "y")

    requested = str(chart_type or "").strip().casefold()
    group = supplier or product or issue
    value = exposure or spend or count or actual
    if requested:
        if requested == "line":
            return "line" if date and value else None
        if requested == "bar":
            return "bar" if group and value else None
        if requested == "donut":
            return "donut" if group and value else None
        if requested == "scatter":
            return "scatter" if x and y and x != y else None
        return None

    if any(t in q for t in ("flow", "from supplier to", "sankey")):
        return "sankey" if supplier and product and issue and exposure else None
    if any(t in q for t in ("distribution", "spread", "outlier", "quartile")) and actual:
        return "box"
    if any(t in q for t in ("benchmark", "market price", "versus", " vs ")):
        if not (actual and benchmark):
            return None
        return "dual_line" if date else "dumbbell"
    if any(t in q for t in ("relationship", "correlation", "correlate")) and x and y:
        return "scatter"
    if any(t in q for t in ("composition", "breakdown over time", "stacked")) and date and issue and (spend or count):
        return "stacked"
    if any(t in q for t in ("trend", "over time", "monthly", "quarterly")) and date and (spend or exposure or count or actual):
        return "area" if "cumulative" in q else "line"
    if any(t in q for t in ("waterfall", "components of exposure", "exposure components")) and issue and exposure:
        return "waterfall"
    if any(t in q for t in ("share", "proportion", "percentage", "mix")) and (supplier or product or issue) and (spend or exposure or count):
        return "donut"
    if supplier and issue and exposure and any(t in q for t in ("intersection", "across", "matrix", "heatmap")):
        return "heatmap"
    if any(t in q for t in ("supplier", "vendor")) and supplier and exposure:
        return "bubble" if spend and any(t in q for t in ("risk", "spend", "exposure")) else "bar"
    if any(t in q for t in ("commodity", "product", "item")) and product and (spend or actual or exposure):
        return "bar"
    if supplier and issue and exposure and any(t in q for t in ("intersection", "across", "matrix", "heatmap")):
        return "heatmap"
    if issue and (exposure or count):
        return "bar"
    if date and (spend or exposure or count or actual):
        return "area" if "cumulative" in q else "line"
    if x and y and x != y:
        return "scatter"
    if supplier or product or issue:
        return "bar"
    return None


def build_chart(frame, question="", currency="NGN", title=None, chart_type=None):
    """Build a Plotly figure only when the data supports the selected visual."""
    data = _clean(frame)
    kind = select_chart(data, question, chart_type=chart_type)
    if kind is None:
        return None
    date = _column(data, "date")
    supplier = _column(data, "supplier")
    product = _column(data, "product")
    issue = _column(data, "issue")
    spend = _column(data, "spend")
    exposure = _column(data, "exposure")
    count = _column(data, "count")
    actual = _column(data, "actual")
    benchmark = _column(data, "benchmark")
    x = _column(data, "x")
    y = _column(data, "y")
    group = supplier or product or issue
    value = exposure or spend or count or actual

    if kind in ("line", "area") and date and value:
        line_group = group if group and group not in {date, value} else None
        plot_columns = [date, value] + ([line_group] if line_group else [])
        plot = data[plot_columns].copy()
        plot[value] = _numeric(plot, value)
        plot = plot.dropna().sort_values(date)
        if plot.empty:
            return None
        fig = (px.area if kind == "area" else px.line)(
            plot, x=date, y=value, color=line_group, markers=True, title=title
        )
    elif kind == "dual_line" and date and actual and benchmark:
        plot = data[[date, actual, benchmark]].copy()
        plot[actual], plot[benchmark] = _numeric(plot, actual), _numeric(plot, benchmark)
        plot = plot.dropna(subset=[date, actual, benchmark]).sort_values(date)
        if plot.empty:
            return None
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=plot[date], y=plot[actual], mode="lines+markers", name="Actual"))
        fig.add_trace(go.Scatter(x=plot[date], y=plot[benchmark], mode="lines+markers", name="Benchmark"))
        fig.update_layout(title=title or "Actual versus benchmark over time")
    elif kind == "dumbbell" and group and actual and benchmark:
        plot = data[[group, actual, benchmark]].copy()
        plot[actual], plot[benchmark] = _numeric(plot, actual), _numeric(plot, benchmark)
        plot = plot.dropna().head(30)
        if plot.empty:
            return None
        fig = go.Figure()
        for _, row in plot.iterrows():
            fig.add_trace(go.Scatter(x=[row[actual], row[benchmark]], y=[str(row[group]), str(row[group])],
                                     mode="lines", line=dict(color="#AAB4C0"), showlegend=False, hoverinfo="skip"))
        fig.add_trace(go.Scatter(x=plot[actual], y=plot[group].astype(str), mode="markers", name="Actual"))
        fig.add_trace(go.Scatter(x=plot[benchmark], y=plot[group].astype(str), mode="markers", name="Benchmark"))
        fig.update_layout(title=title or "Actual versus benchmark by category")
    elif kind == "scatter" and x and y and x != y:
        plot = data.copy()
        plot[x], plot[y] = _numeric(plot, x), _numeric(plot, y)
        plot = plot.dropna(subset=[x, y])
        if plot.empty:
            return None
        fig = px.scatter(plot, x=x, y=y, color=group if group else None, hover_name=group if group else None, title=title)
    elif kind == "bubble" and group and spend and exposure:
        plot = data.copy()
        plot[spend], plot[exposure] = _numeric(plot, spend), _numeric(plot, exposure)
        plot = plot.dropna(subset=[spend, exposure])
        if plot.empty:
            return None
        fig = px.scatter(plot, x=spend, y=exposure, size=exposure, color=group, hover_name=group,
                         title=title or "Supplier spend versus potential exposure")
    elif kind == "donut" and group and value:
        plot = data.groupby(group, dropna=False)[value].apply(lambda s: _numeric(pd.DataFrame({value:s}), value).sum()).reset_index()
        plot = plot[plot[value] > 0].nlargest(12, value)
        if plot.empty:
            return None
        fig = px.pie(plot, names=group, values=value, hole=0.55, title=title)
    elif kind == "stacked" and date and issue and value:
        plot = data.copy()
        plot[value] = _numeric(plot, value)
        plot = plot.dropna(subset=[date, issue, value])
        plot = plot.groupby([date, issue], as_index=False)[value].sum()
        if plot.empty:
            return None
        fig = px.bar(plot, x=date, y=value, color=issue, barmode="stack", title=title)
    elif kind == "heatmap" and supplier and issue and exposure:
        plot = data.copy()
        plot[exposure] = _numeric(plot, exposure)
        pivot = plot.pivot_table(index=supplier, columns=issue, values=exposure, aggfunc="sum", fill_value=0)
        if pivot.empty:
            return None
        fig = px.imshow(pivot, aspect="auto", color_continuous_scale="Reds", title=title or "Supplier and issue exposure")
    elif kind == "waterfall" and issue and exposure:
        plot = data.copy()
        plot[exposure] = _numeric(plot, exposure)
        plot = plot.groupby(issue, as_index=False)[exposure].sum().sort_values(exposure, ascending=False)
        if plot.empty:
            return None
        labels = plot[issue].astype(str).tolist() + ["Total potential exposure"]
        amounts = plot[exposure].astype(float).tolist()
        fig = go.Figure(go.Waterfall(
            x=labels,
            y=amounts + [sum(amounts)],
            measure=["relative"] * len(amounts) + ["total"],
            name="Exposure",
        ))
        fig.update_layout(title=title or "Potential exposure components")
    elif kind == "box" and actual:
        plot = data.copy()
        plot[actual] = _numeric(plot, actual)
        plot = plot.dropna(subset=[actual])
        if plot.empty:
            return None
        fig = px.box(plot, x=group if group else None, y=actual, points="outliers", title=title)
    elif kind == "sankey" and supplier and product and issue and exposure:
        plot = data.copy()
        plot[exposure] = _numeric(plot, exposure)
        plot = plot.dropna(subset=[supplier, product, issue, exposure])
        plot = plot[plot[exposure] > 0]
        if plot.empty:
            return None
        node_keys = (
            [("supplier", str(value)) for value in plot[supplier].dropna().unique()]
            + [("product", str(value)) for value in plot[product].dropna().unique()]
            + [("issue", str(value)) for value in plot[issue].dropna().unique()]
        )
        node_keys = list(dict.fromkeys(node_keys))
        ids = {key: i for i, key in enumerate(node_keys)}
        labels = [f"{kind.title()}: {value}" for kind, value in node_keys]
        sources, targets, values = [], [], []
        for _, row in plot.iterrows():
            sources.extend([
                ids[("supplier", str(row[supplier]))],
                ids[("product", str(row[product]))],
            ])
            targets.extend([
                ids[("product", str(row[product]))],
                ids[("issue", str(row[issue]))],
            ])
            values.extend([float(row[exposure]), float(row[exposure])])
        fig = go.Figure(go.Sankey(node=dict(label=labels), link=dict(source=sources, target=targets, value=values)))
        fig.update_layout(title=title or "Supplier to commodity to issue flow")
    else:
        if group is None or value is None:
            return None
        plot = data.copy()
        plot[value] = _numeric(plot, value)
        plot = plot.dropna(subset=[value]).groupby(group, as_index=False)[value].sum().nlargest(15, value)
        if plot.empty:
            return None
        if "column" in str(question).casefold() or "compare" in str(question).casefold():
            fig = px.bar(plot, x=group, y=value, title=title)
        else:
            fig = px.bar(plot, x=value, y=group, orientation="h", title=title)
    fig.update_layout(
        template="plotly_white",
        title=title or chart_title(question, kind),
        margin=dict(l=20, r=20, t=65, b=25),
        height=380,
    )
    return fig



def available_chart_types(frame, question=""):
    """Return chart choices supported by the supplied fields.

    Time-series data is deliberately limited to line charts so monthly/yearly
    trends are not misrepresented as categorical bars.
    """
    data = _clean(frame)
    if data.empty:
        return ["Recommended", "Table"]
    date = _column(data, "date")
    supplier = _column(data, "supplier")
    product = _column(data, "product")
    issue = _column(data, "issue")
    group = supplier or product or issue
    value = _column(data, "exposure") or _column(data, "spend") or _column(data, "count") or _column(data, "actual")
    x, y = _column(data, "x"), _column(data, "y")
    choices = ["Recommended"]
    if date and value:
        choices.append("Line")
    elif group and value:
        choices.extend(["Bar", "Donut"])
        if x and y and x != y:
            choices.append("Scatter")
    choices.append("Table")
    return choices

def chart_title(question, kind=None):
    clean = re.sub(r"\s+", " ", str(question or "").strip())
    return clean[:100] if clean else "Procurement analysis"
