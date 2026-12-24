"""
H3's figure, from impl.csv and h3_accuracy.csv: accuracy against area, and what writable costs.

    python results/plot_h3.py        # writes results/h3_figure.png and .pdf; needs pandas and matplotlib
"""

from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

HERE = Path(__file__).resolve().parent
INK, MUTED, GRID = "#191919", "#666666", "#e4e4e4"
CLOCKS = {6.67: "6p67", 3.33: "3p33"}

def style(clock, colour):
    """6.67 ns a small solid mark, 3.33 ns a larger ring, so both show where they coincide"""
    return dict(s=28, color=colour, zorder=4) if clock == 6.67 else \
        dict(s=120, facecolors="none", edgecolors=colour, linewidths=1.6, zorder=3)

DECIDERS = [  # name, builds, colour, marker
    ("Rule", ["r1", "r2", "r3"], "#257de0", "o"),
    ("MLP, weights fixed", ["m1", "m2", "m1_lut", "m2_lut"], "#f47230", "s"),
    ("MLP, weights writable", ["m3", "m3_lut"], "#00b894", "^")]
COSTS = [  # name, writable bits, the two builds
    ("Rule: T\n15 bits", 15, "r2", "r3"),
    ("H1: all registers\n224 bits", 224, "a", "b"),
    ("MLP: weights, 196 bits\n(multipliers: tool's choice)", 196, "m3", "m1"),
    ("MLP: weights, 196 bits\n(multipliers: LUTs)", 196, "m3_lut", "m1_lut")]

def build(impl, name, clock):
    v, _, lut = name.partition("_")
    cfg = "CfgLandslide16_p2" if v in "ab" else "CfgBurn16" + ("_lut" if lut else "")
    return impl.loc[f"top_{v}_{cfg}_{CLOCKS[clock]}ns"]

def main():
    impl = pd.read_csv(HERE / "impl.csv").set_index("build")
    acc = pd.read_csv(HERE / "h3_accuracy.csv").query("f == 0.05")
    score = {"Rule": acc[acc.decider == "rule"].balanced.item(),
             "MLP": acc[(acc.decider == "mlp") & (acc.width == 4)].balanced.item()}
    plt.rcParams.update({"font.family": "sans-serif", "font.sans-serif": ["Inter", "DejaVu Sans"], "font.size": 9,
                         "text.color": INK, "axes.labelcolor": MUTED, "xtick.color": MUTED, "ytick.color": MUTED,
                         "axes.edgecolor": GRID, "axes.spines.top": False, "axes.spines.right": False})
    fig = plt.figure(figsize=(10, 7.4), layout="constrained")
    top, bottom = fig.subfigures(2, 1, height_ratios=[1, 1.05], hspace=0.04)

    ax = top.subplots()
    for name, names, colour, marker in DECIDERS:
        y = score[name.split(",")[0]]
        for clock in CLOCKS:
            x = [build(impl, n, clock).LUT for n in names]
            ax.scatter(x, [y] * len(x), marker=marker, **style(clock, colour))
        both = [build(impl, n, c).LUT for n in names for c in CLOCKS]
        ax.annotate(f"{name}\n{min(both):,} to {max(both):,} LUT", ((min(both) + max(both)) / 2, y), (0, 13),
                    textcoords="offset points", ha="center", va="bottom", linespacing=1.4)
    ax.set(xlim=(0, 4000), ylim=(0.86, 0.962), xlabel="LUTs, whole design",
           ylabel="Balanced accuracy on unseen ground")
    ax.xaxis.set_major_formatter("{x:,.0f}")
    ax.set_title("The MLP beats the rule, for about 1.4 times its LUTs with fixed weights and 3 times if writable",
                 loc="left", fontsize=11, fontweight="semibold", color=INK)

    axes = bottom.subplots(1, 2, sharey=True)
    for a, unit in zip(axes, ("LUT", "FF")):
        for i, (_, bits, w, f) in enumerate(COSTS):
            v = {c: (build(impl, w, c)[unit] - build(impl, f, c)[unit]) / bits for c in CLOCKS}
            a.plot(list(v.values()), [i, i], color="#9dc8f7", lw=2, zorder=2)
            for c, x in v.items():
                a.scatter(x, i, **style(c, "#257de0"))
            lo, hi = sorted(round(x, 1) + 0.0 for x in v.values())
            text = f"{lo:.1f}" if lo == hi else f"{lo:.1f} to {hi:.1f}"
            a.annotate(text.replace("-", "\u2212"), (max(v.values()), i), (11, 0),
                       textcoords="offset points", va="center")
        a.set(xlim=(-1.2, 13), xlabel=f"{unit}s added per writable bit")
        a.axvline(0, color="#9c9c9c", lw=1, zorder=1)
    axes[0].set_yticks(range(len(COSTS)), [c[0] for c in COSTS], color=INK)
    axes[0].set_ylim(len(COSTS) - 0.5, -0.5)
    axes[0].set_title("What it costs to make a value writable", loc="left", fontsize=11, fontweight="semibold",
                      color=INK)
    for a in (ax, *axes):
        a.grid(color=GRID, lw=0.8)
        a.set_axisbelow(True)
        a.tick_params(length=0)
    for clock in CLOCKS:
        ax.scatter([], [], label=f"{clock} ns", **style(clock, MUTED))
    ax.legend(title="Clock target, all panels", loc="lower right", frameon=False, alignment="left")
    for ext in ("png", "pdf"):
        fig.savefig(HERE / f"h3_figure.{ext}", dpi=200, facecolor="white")

if __name__ == "__main__":
    main()
