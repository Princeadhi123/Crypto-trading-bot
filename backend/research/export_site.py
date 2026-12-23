"""Write the data and README charts of the results page (docs/).

    python -m research.export_site

Same runs as research.evaluate. The page works out returns, Sharpe and drawdown in the
browser from these daily account values.
"""
import json
from pathlib import Path

from engine.portfolio_backtester import simulate
from engine.strategies.donchian_strategy import DonchianEnsembleStrategy
from engine.strategies.encoder_strategy import EncoderFilterStrategy
from engine.strategies.llm_strategy import LLMOverseerStrategy
from engine.strategies.trend_mix_strategy import TrendMixStrategy
from research import baselines
from research.data import load_panel

DOCS = Path(__file__).resolve().parents[2] / "docs"
RUNS = {"2024-2026": ("2024-01-08", None), "2022-2023": ("2022-01-01", "2023-12-31")}
CHART = [("trend", "BTC+ETH Trend"), ("mix", "Trend Mix"), ("all", "All five"), ("donchian", "Donchian"),
         ("llm", "LLM Overseer"), ("encoder", "Encoder Filter"), ("btc", "Hold Bitcoin")]
THEMES = {
    "light": {"bg": "#ffffff", "ink": "#191919", "soft": "#666666", "grid": "#e6e6e6", "btc": "#8a8a8a",
              "trend": "#257de0", "donchian": "#f47230", "llm": "#00b894", "encoder": "#f2a600",
              "mix": "#b0287a", "all": "#191919"},
    "dark": {"bg": "#0d1117", "ink": "#efefef", "soft": "#9c9c9c", "grid": "#2a2f37", "btc": "#8f8f8f",
             "trend": "#338ced", "donchian": "#e76624", "llm": "#00a888", "encoder": "#d28e05",
             "mix": "#d6409f", "all": "#efefef"},
}


def chart_svg(run: dict, theme: dict) -> str:
    """Static growth-of-$10,000 chart for the README, which cannot run scripts."""
    width, height, left, right, top, bottom = 880, 400, 62, 190, 56, 34
    dates, low, high = run["dates"], 0, 30000
    x = lambda i: left + (width - left - right) * i / (len(dates) - 1)
    y = lambda v: top + (height - top - bottom) * (high - v) / (high - low)
    text = lambda px, py, s, fill, size=13, extra="": (
        f'<text x="{px:.0f}" y="{py:.0f}" fill="{fill}" font-size="{size}" {extra}>{s}</text>')
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
             f'aria-label="Growth of $10,000 from January 2024 to December 2026, after costs" '
             f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif">',
             f'<rect width="{width}" height="{height}" fill="{theme["bg"]}"/>',
             text(left, 26, "Growth of $10,000, backtest after costs", theme["ink"], 16, 'font-weight="600"')]
    for value in range(0, high + 1, 6000):
        parts.append(f'<line x1="{left}" x2="{width - right}" y1="{y(value):.1f}" y2="{y(value):.1f}" stroke="{theme["grid"]}"/>')
        parts.append(text(left - 8, y(value) + 4, f"${value:,}", theme["soft"], 12, 'text-anchor="end"'))
    for i, day in enumerate(dates):
        if day.endswith("-01-01") or i == 0:
            parts.append(text(x(i), height - 10, day[:4], theme["soft"], 12))
    ends = []
    for key, name in reversed(CHART):
        account = run["series"]["1"][key]
        values = [v / account[0] * 10000 for v in account]
        points = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(values) if i % 4 == 0 or i == len(values) - 1)
        parts.append(f'<polyline points="{points}" fill="none" stroke="{theme[key]}" stroke-width="{3 if key == "all" else 2}" stroke-linejoin="round"/>')
        ends.append((y(values[-1]), key, name, values[-1]))
    ends.sort()
    label_y = [e[0] for e in ends]
    for _ in range(50):                                     # push touching labels apart
        for i in range(len(label_y) - 1):
            overlap = 19 - (label_y[i + 1] - label_y[i])
            if overlap > 0:
                label_y[i] -= overlap / 2
                label_y[i + 1] += overlap / 2
    for ly, (ey, key, name, value) in zip(label_y, ends):
        x_end = width - right
        parts.append(f'<path d="M{x_end + 3},{ey:.1f} L{x_end + 14},{ly:.1f} H{x_end + 24}" fill="none" stroke="{theme[key]}" stroke-width="2"/>')
        parts.append(text(x_end + 30, ly + 4, f"{name} {value / 100 - 100:+.0f}%", theme["ink"]))
    return "\n".join(parts + ["</svg>\n"])


def main() -> None:
    panel = load_panel()
    trend, donchian = baselines.btc_eth_trend(panel), DonchianEnsembleStrategy().weights_history(panel)
    llm = LLMOverseerStrategy()
    books = {
        "trend": trend, "donchian": donchian, "llm": llm.weights_history(panel),
        "encoder": EncoderFilterStrategy().weights_history(panel),
        "nollm": DonchianEnsembleStrategy(top_n=llm.top_n).weights_history(panel),
        "btc": baselines.buy_and_hold(panel, ["BTC/USDT"]), "mix": TrendMixStrategy().weights_history(panel),
    }
    books["all"] = sum(books[k] for k in ("trend", "mix", "donchian", "llm", "encoder")) / 5       # the live setup
    data = {}
    for period, (start, end) in RUNS.items():
        series, dates = {}, []
        for cost in (1, 2):
            series[str(cost)] = {}
            for key, weights in books.items():
                if key in ("llm", "nollm", "all") and period == "2022-2023":
                    continue                                # the LLMs may know these years, and only three voted
                hold = key == "btc"
                equity = simulate(weights, panel, start, end, stop_pct=0 if hold else 25, threshold=1e9 if hold else 0.2,
                                  fee_rate=0.001 * cost, slippage_bps=5 * cost).equity
                dates = [f"{d:%Y-%m-%d}" for d in equity.index]
                series[str(cost)][key] = [round(v * 10) for v in equity]
        data[period] = {"dates": dates, "series": series}
    DOCS.mkdir(exist_ok=True)
    (DOCS / "data.js").write_text("window.RESULTS=" + json.dumps(data, separators=(",", ":")) + ";\n", encoding="utf-8")
    for name, theme in THEMES.items():
        (DOCS / f"results-{name}.svg").write_text(chart_svg(data["2024-2026"], theme), encoding="utf-8")


if __name__ == "__main__":
    main()
