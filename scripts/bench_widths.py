"""Compare the vectorised width calculation with the original per-transect loop.

Both measure the same streets: a random sample of the real ones in data/processed,
or a made-up grid if --grid is given. The original is read from git history.

    python scripts/bench_widths.py --out results/width_bench.json
    python scripts/bench_widths.py --grid 30
"""
import argparse
import importlib.util
import json
import subprocess
import tempfile
import time
import types
from pathlib import Path

import geopandas as gpd
from shapely.geometry import LineString, box

ROOT = Path(__file__).resolve().parent.parent
ORIGINAL = "49d05f0:scripts/02_calculate_widths.py"
BLOCK = 264  # feet
COLUMNS = ["left_sw_ft", "right_sw_ft", "median_ft", "roadbed_ft", "total_row_ft"]


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grid(n):
    """An n by n grid of blocks with 12-ft sidewalks; every 5th avenue has a median."""
    def half(k):
        return 15 + (k % 4) * 3
    lines, road, walk = [], [], []
    for k in range(n + 1):
        for j in range(n):
            a, b, c = j * BLOCK, (j + 1) * BLOCK, k * BLOCK
            lines += [LineString([(c, a), (c, b)]), LineString([(b, c), (a, c)])]
            road += [box(c - half(k), a - half(j), c + half(k), b - half(j + 1)),
                     box(a + half(j), c - half(k), b - half(j + 1), c + half(k))]
    for i in range(n):
        for j in range(n):
            block = box(i * BLOCK + half(i), j * BLOCK + half(j),
                        (i + 1) * BLOCK - half(i + 1), (j + 1) * BLOCK - half(j + 1))
            walk.append(block.difference(block.buffer(-12, join_style=2)))
    median = [box(k * BLOCK - 3, 10, k * BLOCK + 3, n * BLOCK - 10) for k in range(0, n, 5)]
    cl = gpd.GeoDataFrame({"trafdir": ["TW", "TF"] * (len(lines) // 2), "st_label": "X", "stname_label": "X",
                           "physicalid": range(len(lines)), "borocode": "1", "boroughcode": "1"},
                          geometry=lines, crs=2263)
    frame = {k: gpd.GeoDataFrame(geometry=v, crs=2263)
             for k, v in (("roadbed", road), ("sidewalk", walk), ("median", median))}
    return {"centerlines": cl, **frame}


def real(n):
    """The full polygon layers and n random street centerlines."""
    layers = {k: gpd.read_file(ROOT / "data" / "processed" / f"{k}.gpkg")
              for k in ("centerlines", "roadbed", "sidewalk", "median")}
    cl = layers["centerlines"].sample(n, random_state=1).reset_index(drop=True)
    layers["centerlines"] = cl.assign(st_label=cl["stname_label"], borocode=cl["boroughcode"])
    return layers


def run_original(layers):
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "original.py"
        path.write_text(subprocess.check_output(["git", "show", ORIGINAL], cwd=ROOT, text=True))
        module = load(path, "original")
    result = []

    class Capture(gpd.GeoDataFrame):
        def to_file(self, *_args, **_kwargs):
            result.append(self)
    module.gpd = types.SimpleNamespace(read_file=lambda p: layers[Path(p).stem],
                                       GeoDataFrame=Capture)
    start = time.perf_counter()
    module.run()
    return result[0], time.perf_counter() - start


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--streets", type=int, default=4000, help="how many real streets to sample")
    ap.add_argument("--grid", type=int, help="use a made-up grid this many blocks wide instead")
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    layers = grid(args.grid) if args.grid else real(args.streets)
    old, old_s = run_original(layers)
    current = load(ROOT / "scripts" / "02_calculate_widths.py", "current")
    start = time.perf_counter()
    new = current.calculate(*layers.values())
    new_s = time.perf_counter() - start
    differs = ((old[COLUMNS] - new[COLUMNS]).abs() > 0.11).any(axis=1)
    report = {"streets": "made-up grid" if args.grid else "real sample",
              "transects": len(new), "original_s": round(old_s, 1),
              "vectorised_s": round(new_s, 1),
              "speedup": round(old_s / new_s, 1),
              "different_where_there_is_no_median": int((differs & (new.median_ft == 0)).sum()),
              "different_on_a_median": int((differs & (new.median_ft > 0)).sum())}
    print(json.dumps(report, indent=2))
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
