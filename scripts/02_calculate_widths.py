"""Stage 2: measure ROW width every 20 ft along every street centerline.

The measurement itself is in rowwidth/transects.py. This script loads the
cleaned layers, feeds them through in batches and saves the result.

Usage:
    python scripts/02_calculate_widths.py [--half-width 60]
"""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rowwidth import transects as tr  # noqa: E402

PROC = ROOT / "data" / "processed"
BATCH = 50_000  # transects per batch; bounds memory use


def calculate(cl, roadbed, sidewalk, median, half_width=tr.HALF_TRANSECT_FT):
    """Return one row per transect for a GeoDataFrame of centerlines."""
    cl = cl.reset_index(drop=True)
    lines = cl.geometry.to_numpy()
    direction = cl["trafdir"].fillna("TW").astype(str).str.strip().replace("", "TW").to_numpy()
    layers = [tr.Layer(gdf.geometry.to_numpy()) for gdf in (roadbed, sidewalk, median)]
    line_idx, dist = tr.sample_points(lines)
    if not len(line_idx):
        raise SystemExit("No centerline is long enough to measure")

    def measure(start):
        part = slice(start, start + BATCH)
        return tr.measure(lines, direction == "TF", line_idx[part], dist[part], *layers,
                          half_len=half_width)

    # Shapely releases Python's global lock during geometry work, so threads can
    # use every core while sharing one copy of the layers.
    with ThreadPoolExecutor(os.cpu_count()) as threads:
        frames = [pd.DataFrame(batch) for batch in
                  threads.map(measure, range(0, len(line_idx), BATCH))]

    out = pd.concat(frames, ignore_index=True)
    widths = [c for c in out.columns if c.endswith("_ft")]
    out[widths] = out[widths].round(1)
    out.insert(0, "segment_id", np.arange(len(out)))
    out.insert(1, "physicalid", cl["physicalid"].to_numpy()[line_idx])
    out.insert(2, "street_name", cl["stname_label"].fillna("").str.strip().to_numpy()[line_idx])
    out.insert(3, "borocode", cl["boroughcode"].to_numpy()[line_idx])
    out.insert(4, "direction", direction[line_idx])
    return gpd.GeoDataFrame(out, geometry="geometry", crs=cl.crs)


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--half-width", type=float, default=tr.HALF_TRANSECT_FT,
                    help="how far each arm reaches from the centerline, in feet")
    args = ap.parse_args()
    names = ("centerlines", "roadbed", "sidewalk", "median")
    layers = [gpd.read_file(PROC / f"{name}.gpkg") for name in names]
    print("Loaded " + ", ".join(f"{len(g):,} {n}" for n, g in zip(names, layers)))
    start = time.perf_counter()
    out = calculate(*layers, half_width=args.half_width)
    print(f"Measured {len(out):,} transects in {time.perf_counter() - start:.1f} s")
    print((out["quality"].value_counts(normalize=True) * 100).round(1).to_string())
    path = PROC / "segments.gpkg"
    out.to_file(path, driver="GPKG")
    print(f"Wrote {path}")


if __name__ == "__main__":
    main()
