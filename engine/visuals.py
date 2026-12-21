"""Local 3D sensitivity charts. Inputs are dated assumptions, never trading signals."""

from datetime import date
from hashlib import sha256
from io import BytesIO
from math import isfinite
import json
import re

from .storage import ROOT, checked, private_dir, write_private


def _amount(x):
    if (
        isinstance(x, bool)
        or not isinstance(x, (int, float))
        or not isfinite(x)
        or not 0 < x <= 1e15
    ):
        raise ValueError("Expected a positive finite number")
    return float(x)


def valuation(symbol, as_of, price, eps, multiples, *, synthetic=False, fmt="png"):
    """Price surface over EPS changes and three explicit P/E assumptions."""
    if not re.fullmatch(r"(?:NSE:|BSE:)?[A-Z0-9][A-Z0-9.&_-]{0,17}", symbol):
        raise ValueError("Use an exchange symbol")
    price, eps = _amount(price), _amount(eps)
    low, base, high = map(_amount, multiples)
    if not low < base < high:
        raise ValueError("Supply three increasing P/E assumptions")
    points = [(-20, low), (0, base), (0, high)]
    rows = [
        (f"{'EPS −20%' if x else 'Flat EPS'}   /   {y:g}× P/E", eps * (1 + x / 100) * y)
        for x, y in points
    ]
    return _render("valuation", symbol, as_of, price, eps, points, rows, synthetic, fmt)


def stress(as_of, invested, *, synthetic=False, fmt="png"):
    """Direct market shock × invested exposure, with cash excluded."""
    invested = _amount(invested)
    points = [(100, 10), (100, 20), (100, 30)]
    rows = [(f"{y}% decline", invested * y / 100) for _, y in points]
    return _render(
        "stress", "Portfolio", as_of, invested, 1, points, rows, synthetic, fmt
    )


def _render(kind, name, as_of, reference, eps, points, rows, synthetic, fmt):
    if fmt not in ("png", "pdf"):
        raise ValueError("Choose png or pdf")
    day = date.fromisoformat(as_of).strftime("%d %b %Y")
    stock = kind == "valuation"
    key = json.dumps(
        [2, kind, name, day, reference, eps, points, synthetic, fmt], allow_nan=False
    )
    path = checked(
        ROOT / "reports" / f"{kind}-{sha256(key.encode()).hexdigest()[:24]}.{fmt}", ROOT
    )
    metrics = [
        dict(case=k, inr=v, percent=(v / reference - int(stock)) * 100) for k, v in rows
    ]
    result = dict(
        chart=path,
        scenarios=metrics,
        reference=reference,
        as_of=day,
        synthetic=synthetic,
    )
    if path.exists() and path.stat().st_size:
        return result
    private_dir(path.parent)
    import numpy as np
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.colors import LinearSegmentedColormap
    from matplotlib.lines import Line2D
    from matplotlib.ticker import MaxNLocator, StrMethodFormatter
    from matplotlib import rc_context

    ink, sub, accent = "#112b42", "#456079", "#007d73"
    with rc_context(
        {"text.usetex": False, "text.parse_math": False, "font.family": "DejaVu Sans"}
    ):
        fig = Figure(figsize=(13.6, 7.65), dpi=140, facecolor="#f7f9fb")
        FigureCanvasAgg(fig)

        def label(x, y, text, size=11, color=ink, weight="normal", align="left"):
            fig.text(
                x,
                y,
                text,
                fontsize=size,
                color=color,
                weight=weight,
                ha=align,
                va="center",
            )

        def rule(x, end, y):
            fig.add_artist(
                Line2D(
                    [x, end], [y, y], transform=fig.transFigure, color="#cad7df", lw=1
                )
            )

        label(0.046, 0.938, "ATLAS   /   3D RESEARCH", 11, accent, "bold")
        label(
            0.954,
            0.938,
            ("SYNTHETIC DEMO    /    " if synthetic else "SCENARIO ANALYSIS    /    ")
            + day,
            10,
            sub,
            "bold",
            "right",
        )
        rule(0.046, 0.954, 0.898)
        label(
            0.046,
            0.832,
            name
            + (
                "   /   Implied share price"
                if stock
                else "   /   Loss under a market decline"
            ),
            23,
            ink,
            "bold",
        )
        label(
            0.046,
            0.768,
            (
                "Surface height and colour show price in INR. Higher earnings or P/E raise the implied price."
                if stock
                else "Surface height and colour show the loss in INR. Cash is held flat."
            ),
            11,
            sub,
        )
        ax = fig.add_axes(
            [0.015, 0.105, 0.59, 0.635], projection="3d", facecolor="#f7f9fb"
        )
        ax.set_box_aspect((1.45, 1, 0.65), zoom=1.09)
        ax.view_init(elev=25, azim=-54)
        xs = np.linspace(-30, 20, 26) if stock else np.linspace(0, 100, 26)
        ys = (
            np.linspace(points[0][1], points[-1][1], 21)
            if stock
            else np.linspace(0, 40, 21)
        )
        x, y = np.meshgrid(xs, ys)
        z = eps * (1 + x / 100) * y if stock else reference * (x / 100) * (y / 100)
        cmap = LinearSegmentedColormap.from_list(
            "atlas",
            (
                ["#173c68", "#137e99", "#34b9a6", "#ecce69"]
                if stock
                else ["#123f62", "#278793", "#f4b85f", "#cb493b"]
            ),
        )
        ax.plot_surface(
            x, y, z, cmap=cmap, linewidth=0.4, edgecolor="#ffffff65", antialiased=True
        )
        ax.set_xticks([-30, -20, -10, 0, 10, 20] if stock else [0, 25, 50, 75, 100])
        ax.set_yticks([p[1] for p in points] if stock else [0, 10, 20, 30, 40])
        ax.set_xlabel(
            "EPS change (%)" if stock else "Exposure retained (%)",
            labelpad=9,
            color=ink,
        )
        ax.set_ylabel(
            "P/E multiple" if stock else "Market fall (%)", labelpad=9, color=ink
        )
        ax.zaxis.set_major_locator(MaxNLocator(4))
        ax.zaxis.set_major_formatter(StrMethodFormatter("{x:,.4g}"))
        ax.tick_params(colors=sub, labelsize=9, pad=1)
        for axis in [ax.xaxis, ax.yaxis, ax.zaxis]:
            axis.set_pane_color((0.92, 0.95, 0.97, 1))
            axis.line.set_color("#abc2cf")
        from mpl_toolkits.mplot3d import proj3d

        fig.canvas.draw()
        for i, ((x0, y0), (_, z0)) in enumerate(zip(points, rows)):
            u, v, _ = proj3d.proj_transform(x0, y0, z0, ax.get_proj())
            ax.text2D(
                u,
                v,
                str(i + 1),
                ha="center",
                va="center",
                color="white",
                weight="bold",
                fontsize=9,
                zorder=10,
                bbox=dict(boxstyle="circle,pad=0.36", fc=ink, ec="white", lw=1.4),
            )
        label(
            0.646,
            0.68,
            "REFERENCE PRICE" if stock else "INVESTED VALUE",
            10,
            sub,
            "bold",
        )
        label(0.646, 0.617, f"₹{reference:,.2f}", 23, ink, "bold")
        label(
            0.646,
            0.556,
            f"Trailing EPS   ₹{eps:,.2f}" if stock else "Full exposure in each example",
            11,
            sub,
        )
        for i, m in enumerate(metrics):
            top = 0.508 - i * 0.121
            rule(0.646, 0.954, top)
            label(0.646, top - 0.036, f'{i+1}    {m["case"]}', 10, sub, "bold")
            label(0.646, top - 0.084, f"₹{m['inr']:,.2f}", 15, ink, "bold")
            change = m["percent"] * (1 if stock else -1)
            label(
                0.954,
                top - 0.084,
                f"{change:+.1f}%",
                13,
                accent if change >= 0 else "#b23a34",
                "bold",
                "right",
            )
        rule(0.046, 0.954, 0.093)
        label(
            0.046,
            0.048,
            (
                "Implied price = earnings per share × P/E. Dividends and charges excluded."
                if stock
                else "Loss = invested value × exposure retained × market decline. Uniform shock across holdings."
            ),
            10,
            sub,
        )
        label(0.954, 0.048, "Illustrative assumptions only", 10, ink, "bold", "right")
        buf = BytesIO()
        fig.savefig(buf, format=fmt)
        fig.clear()
        write_private(path, buf.getvalue())
    return result
