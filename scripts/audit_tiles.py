"""Audit the published tiles and report how trustworthy the measurements are.

Reads only web/data/tiles, so it needs no raw data and no third-party packages.

Usage:
    python scripts/audit_tiles.py                # print the report
    python scripts/audit_tiles.py --out results/audit.json
"""
import argparse
import json
import math
from collections import Counter, defaultdict
from multiprocessing import Pool
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent.parent
TILES = ROOT / "web" / "data" / "tiles"
DEFAULT_SIDEWALK_FT = 15.0
FT_PER_DEG_LAT = 364_567.0  # at NYC's latitude; good to well under 1%


def transect_length_ft(coords):
    """Approximate length in feet of a short WGS84 line."""
    (x1, y1), (x2, y2) = coords[0], coords[-1]
    dy = (y2 - y1) * FT_PER_DEG_LAT
    dx = (x2 - x1) * FT_PER_DEG_LAT * 1.0027 * math.cos(math.radians((y1 + y2) / 2))
    return math.hypot(dx, dy)


def read_tile(path):
    rows = []
    for f in json.loads(path.read_text())["features"]:
        p = f["properties"]
        rows.append((p["borough"], p["physicalid"], p["segment_id"], p["roadbed_ft"],
                     p["median_ft"], p["left_sw_ft"], p["right_sw_ft"], p["total_row_ft"],
                     transect_length_ft(f["geometry"]["coordinates"]), p["direction"]))
    return rows


def audit(rows):
    rows = list(rows)
    n = len(rows)
    count = Counter()
    streets = defaultdict(list)
    for r in rows:
        boro, pid, sid, road, med, left, right, _total, length, _ = r
        assumed = (left == DEFAULT_SIDEWALK_FT) + (right == DEFAULT_SIDEWALK_FT)
        count["assumed_sides"] += assumed
        count["transects_with_assumed_side"] += assumed > 0
        count["zero_roadbed"] += road == 0
        if med > 0:
            count["with_median"] += 1
            # pieces longer than the line they were measured on => double counting
            measured = road + med + sum(s for s in (left, right) if s != DEFAULT_SIDEWALK_FT)
            count["median_overlaps_roadbed"] += measured > length + 2
        streets[(boro, pid)].append((sid, road, assumed))

    for v in streets.values():
        v.sort()
        if len(v) < 5:
            continue
        mid = median(x[1] for x in v[1:-1])
        for i, (_, road, _a) in enumerate(v):
            where = "end" if i in (0, len(v) - 1) else "middle"
            count[where] += 1
            count[where + "_inflated"] += road > 1.5 * mid and road > mid + 15

    totals = sorted(r[7] for r in rows)
    return {
        "transects": n,
        "duplicate_segment_ids": n - len({r[2] for r in rows}),
        "street_centerlines": len({r[1] for r in rows}),
        "transects_by_borough": dict(sorted(Counter(r[0] for r in rows).items())),
        "directions": dict(sorted(Counter(r[9] for r in rows).items())),
        "total_row_ft": {"p5": totals[int(.05 * n)], "median": totals[n // 2],
                         "p95": totals[int(.95 * n)], "max": totals[-1]},
        "assumed_sidewalk_pct_of_sides": round(100 * count["assumed_sides"] / (2 * n), 1),
        "transects_with_assumed_sidewalk_pct":
            round(100 * count["transects_with_assumed_side"] / n, 1),
        "zero_roadbed": count["zero_roadbed"],
        "transects_with_median": count["with_median"],
        "median_overlaps_roadbed": count["median_overlaps_roadbed"],
        "inflated_roadbed_pct_at_street_ends":
            round(100 * count["end_inflated"] / max(count["end"], 1), 1),
        "inflated_roadbed_pct_mid_street":
            round(100 * count["middle_inflated"] / max(count["middle"], 1), 1),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    paths = sorted(TILES.glob("*/*.geojson"))
    with Pool() as pool:
        rows = [r for part in pool.imap_unordered(read_tile, paths, chunksize=8) for r in part]
    text = json.dumps(audit(rows), indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text + "\n")


if __name__ == "__main__":
    main()
