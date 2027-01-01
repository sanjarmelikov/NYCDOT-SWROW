"""Stage 5: load PostGIS from the published tiles and, if present, the raw layers.

    python scripts/05_load_db.py                 # transects from web/data/tiles
    python scripts/05_load_db.py --layers        # also the 4 layers in data/processed

Connects to $DATABASE_URL. Replaces whatever the tables held before, in one
transaction, so a failed load leaves the old data in place.
"""
import argparse
import json
import os
import sys
import time
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import psycopg
import pyproj
import shapely

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from rowwidth import transects as tr  # noqa: E402

TILES = ROOT / "web" / "data" / "tiles"
PROC = ROOT / "data" / "processed"
WIDTHS = ("total_row_ft", "roadbed_ft", "median_ft", "left_sw_ft", "right_sw_ft")
BORO = {1: "manhattan", 2: "bronx", 3: "brooklyn", 4: "queens", 5: "staten_island"}


def infer_quality(props, length_ft):
    """Quality of a transect from a tile made before the pipeline recorded it.

    Exactly 15.0 ft means the default was used (about 1 real width in 75 is also
    15.0 by chance). If everything measured fills the whole transect, the roadway
    ran to the tip of the open arm, so no street edge was found.
    """
    sides = (props["left_sw_ft"], props["right_sw_ft"])
    found = [s for s in sides if s != tr.DEFAULT_SIDEWALK_FT]
    if len(found) == 2:
        return tr.MEASURED
    filled = props["roadbed_ft"] + props["median_ft"] + sum(found)
    return tr.NO_EDGE if filled >= length_ft - 1.0 else tr.ASSUMED_SIDEWALK


def read_tile(path):
    """Parse one tile into (centerline rows, segment rows)."""
    features = json.loads(path.read_text())["features"]
    coords = np.array([f["geometry"]["coordinates"] for f in features], dtype=float)
    to_feet = pyproj.Transformer.from_crs(4326, 2263, always_xy=True)
    x, y = to_feet.transform(coords[:, :, 0], coords[:, :, 1])
    lines = shapely.set_srid(shapely.linestrings(np.stack((x, y), axis=2)), 2263)
    wkb = shapely.to_wkb(lines, hex=True, include_srid=True)
    streets, segments = {}, []
    for f, geom, length in zip(features, wkb, shapely.length(lines)):
        p = f["properties"]
        pid = int(p["physicalid"])
        streets[pid] = (pid, p["street_name"] or "", p["borough"], p["direction"])
        quality = p.get("quality") or infer_quality(p, length)
        segments.append((p["segment_id"], pid, p["borough"], *(p[w] for w in WIDTHS),
                         quality, geom))
    return list(streets.values()), segments


def copy(cur, target, rows):
    with cur.copy(f"COPY {target} FROM STDIN") as out:
        for row in rows:
            out.write_row(row)


def load_tiles(cur, tiles=TILES):
    paths = sorted(tiles.glob("*/*.geojson"))
    if not paths:
        raise SystemExit(f"No tiles in {tiles}")
    columns = f"(segment_id, physicalid, borough, {', '.join(WIDTHS)}, quality, geom)"
    cur.execute("CREATE TEMP TABLE staging (LIKE segment) ON COMMIT DROP")
    streets = {}
    with Pool() as pool:
        # A handful of tiles isn't worth sending to worker processes.
        parsed = (map(read_tile, paths) if len(paths) < 8
                  else pool.imap_unordered(read_tile, paths, chunksize=4))
        for tile_streets, segments in parsed:
            streets.update((s[0], s) for s in tile_streets)
            copy(cur, f"staging {columns}", segments)
    copy(cur, "centerline (physicalid, street_name, borough, direction)", streets.values())
    cur.execute("INSERT INTO segment SELECT * FROM staging")


def load_layers(cur):
    import geopandas as gpd
    for name in ("roadbed", "sidewalk", "median"):
        gdf = gpd.read_file(PROC / f"{name}.gpkg")
        gdf = gdf[gdf.geometry.geom_type == "Polygon"]  # make_valid can leave stray lines
        copy(cur, f"{name} (id, geom)",
             enumerate(shapely.to_wkb(shapely.set_srid(gdf.geometry.to_numpy(), 2263), hex=True,
                                      include_srid=True)))
        print(f"  {name}: {len(gdf):,}")
    cl = gpd.read_file(PROC / "centerlines.gpkg")
    cur.execute("CREATE TEMP TABLE cl (LIKE centerline) ON COMMIT DROP")
    copy(cur, "cl", zip(
        cl["physicalid"].astype(int), cl["stname_label"].fillna("").str.strip(),
        cl["boroughcode"].astype(int).map(BORO), cl["trafdir"].fillna("TW"),
        shapely.to_wkb(shapely.set_srid(cl.geometry.to_numpy(), 2263), hex=True,
                       include_srid=True)))
    # A multi-part street becomes several rows upstream; keep its longest part.
    cur.execute("""
        INSERT INTO centerline
        SELECT DISTINCT ON (physicalid) * FROM cl ORDER BY physicalid, ST_Length(geom) DESC
        ON CONFLICT (physicalid) DO UPDATE SET geom = EXCLUDED.geom""")
    print(f"  centerline: {len(cl):,}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--layers", action="store_true", help="also load data/processed/*.gpkg")
    args = ap.parse_args()
    start = time.perf_counter()
    with psycopg.connect(os.environ["DATABASE_URL"]) as conn, conn.cursor() as cur:
        cur.execute((ROOT / "db" / "schema.sql").read_text())
        cur.execute("TRUNCATE centerline, segment, roadbed, sidewalk, median")
        load_tiles(cur)
        if args.layers:
            load_layers(cur)
        cur.execute("REFRESH MATERIALIZED VIEW street")
        cur.execute("SELECT count(*), count(DISTINCT physicalid) FROM segment")
        segments, streets = cur.fetchone()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute("VACUUM ANALYZE")
    print(f"Loaded {segments:,} transects on {streets:,} centerlines "
          f"in {time.perf_counter() - start:.0f} s")


if __name__ == "__main__":
    main()
