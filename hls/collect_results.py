"""
Collects what Vivado reported for every pipeline build into small CSV files, for analysis
without the build folders. Run from anywhere, after the builds:

    python3 hls/collect_results.py
    python3 hls/collect_results.py --archive hls/build/reports.tar.gz   # also pack the raw reports

Writes, for every hls/build/top_* folder that has a routed implementation:
  results/hierarchy.csv   resources of each block in the design (hierarchical utilisation)
  results/power.csv       Vivado's power estimate (vectorless, so rough; see results/README.md)
results/impl.csv is written by run_hls.sh, not by this script.

--archive also packs each build's reports, its hls_config.cfg and its log, with the CSV files
of results/, into one .tar.gz, for a release.
"""

from __future__ import annotations
import argparse, csv, re, sys, tarfile
from pathlib import Path

HLS = Path(__file__).resolve().parent
ROOT = HLS.parent
NAME = re.compile(r"^top_(?P<variant>[a-z]\d?)_(?P<cfg>Cfg\w+?)(?:_p(?P<nd_pipe>\d))?_(?P<clock>\d+(?:p\d+)?)ns$")
HIER_COLS = ["LUT", "logic_LUT", "LUTRAM", "SRL", "FF", "RAMB36", "RAMB18", "URAM", "DSP"]
PARTS = [  # (pattern in instance or module name, block); first match wins
    ("control_s_axi", "AXI4-Lite adapter"), ("udiv", "divider"), ("fifo", "FIFO"),
    ("u_upsample", "U"), ("c1_band_sync", "C1"), ("c2_harmonise", "C2"), ("c3_mask", "C3"),
    ("c4_nd", "C4"), ("c5_temporal", "C5"), ("c6_tile", "C6"), ("pipeline", "dataflow region"),
    ("regslice", "stream register slice"), ("line_RAM", "SCL line buffer"),
    ("mac_muladd", "multiply-add"), ("mul_", "multiply"),
]

def builds(build_dir):
    """(name, fields of the name, report folder) for every implemented pipeline build."""
    for d in sorted(Path(build_dir).glob("top_*")):
        m = NAME.match(d.name)
        rep = d / "hls" / "impl" / "verilog" / "report"
        if m and d.is_dir() and any(rep.glob("*_utilization_hierarchical_routed.rpt")):
            f = m.groupdict()
            f["clock_ns"] = f.pop("clock").replace("p", ".")
            yield d.name, f, rep

def block(instance, module, level):
    if level == 0:
        return "whole design"
    if instance == "(inst)":
        return "top level"
    name = f"{instance} {module}"
    return next((b for pat, b in PARTS if pat in name), "")

def hierarchy(path):
    """Rows of a report_utilization -hierarchical table, from the HLS block down."""
    rows, top = [], None
    for line in Path(path).read_text().splitlines():
        cells = line.split("|")
        if len(cells) != 13 or "Instance" in line:
            continue
        inst = cells[1].rstrip()
        depth = (len(inst) - len(inst.lstrip())) // 2
        try:
            nums = [int(c) for c in cells[3:12]]
        except ValueError:
            continue
        if top is None and "_hls_inst_0_top_" in cells[2]:
            top = depth  # bd_0_wrapper / bd_0_i / hls_inst above it are the same numbers
        if top is None or depth < top:
            continue
        level, name, module = depth - top, inst.strip(), cells[2].strip()
        module = re.sub(r"^bd_0_hls_inst_0_", "", module)
        rows.append({"level": level, "instance": name, "module": module,
                     "block": block(name, module, level),
                     "in_parentheses": int(name.startswith("(")),
                     **dict(zip(HIER_COLS, nums))})
    return rows

def power(path):
    """Total, dynamic and static power and the confidence level from report_power."""
    want = {"Total On-Chip Power (W)": "total_W", "Dynamic (W)": "dynamic_W",
            "Device Static (W)": "static_W", "Confidence Level": "confidence"}
    out = {}
    for line in Path(path).read_text().splitlines():
        cells = [c.strip() for c in line.split("|")]
        if len(cells) >= 3 and cells[1] in want and want[cells[1]] not in out:
            out[want[cells[1]]] = cells[2]
    return out if {"total_W", "dynamic_W"} <= set(out) else None

def write(path, rows, cols):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)

def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--build", default=str(HLS / "build"), help="folder with the builds (default hls/build)")
    ap.add_argument("--out", default=str(ROOT / "results"), help="folder for the CSV files (default results)")
    ap.add_argument("--archive", help="also write a .tar.gz of the raw reports, configs and logs")
    a = ap.parse_args(argv)
    out, found = Path(a.out), list(builds(a.build))
    if not found:
        sys.exit(f"No implemented top_* builds in {a.build}. Run hls/run_hls.sh with IMPL=1 first.")

    key = ["build", "variant", "cfg", "nd_pipe", "clock_ns"]
    hier, pw, missing = [], [], []
    for name, f, rep in found:
        base = {"build": name, **{k: f[k] or "" for k in key[1:]}}
        hier += [{**base, **r} for r in hierarchy(next(rep.glob("*_utilization_hierarchical_routed.rpt")))]
        p = next(rep.glob("*_power_routed.rpt"), None)
        got = power(p) if p else None
        if got:
            pw.append({**base, **got})
        else:
            missing.append(name)
    write(out / "hierarchy.csv", hier, key + ["level", "instance", "module", "block", "in_parentheses"] + HIER_COLS)
    write(out / "power.csv", pw, key + ["total_W", "dynamic_W", "static_W", "confidence"])
    print(f"{len(found)} builds: {len(hier)} rows in {out / 'hierarchy.csv'}, {len(pw)} in {out / 'power.csv'}")
    if missing:
        print("No power report found or read for: " + ", ".join(missing))

    if a.archive:
        arc, build = Path(a.archive), Path(a.build)
        top = re.sub(r"\.(tar\.gz|tgz)$", "", arc.name)  # folder name inside the archive
        with tarfile.open(arc, "w:gz") as t:
            for name, _, rep in found:
                d = build / name
                files = [d / "hls_config.cfg", build / "logs" / f"{name}.log", *sorted(rep.glob("*.rpt")),
                         *sorted((d / "hls" / "syn" / "report").glob("csynth.rpt")),
                         *sorted((d / "hls" / "sim" / "report").rglob("*cosim*.rpt"))]
                for p in files:
                    if p.is_file():
                        t.add(p, arcname=f"{top}/{name}/{p.name}")
            for p in sorted(out.glob("*.csv")) + sorted(out.glob("*.md")):
                t.add(p, arcname=f"{top}/results/{p.name}")
        print(f"Archive: {arc} ({arc.stat().st_size / 1e6:.1f} MB)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
