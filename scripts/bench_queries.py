"""Time the map's viewport query with and without partitioning and a GiST index.

Copies the loaded segments into a scratch schema in four layouts, runs the same
random viewports against each, then drops the schema.

    python scripts/bench_queries.py --out results/query_bench.json
"""
import argparse
import json
import os
import random
import statistics
import time
from pathlib import Path

import psycopg

WIDTH, HEIGHT = 4500, 3000  # feet: about one laptop screen at zoom 16
LAYOUTS = {  # name: (partitioned by borough, GiST index)
    "plain": (False, False), "partitioned": (True, False),
    "indexed": (False, True), "partitioned_indexed": (True, True),
}
QUERY = """
SELECT s.segment_id, c.street_name, s.total_row_ft, s.roadbed_ft, s.median_ft,
       s.left_sw_ft, s.right_sw_ft, s.quality, ST_AsBinary(s.geom)
FROM bench.{} s JOIN centerline c USING (physicalid)
WHERE s.borough = %s AND s.geom && ST_MakeEnvelope(%s, %s, %s, %s, 2263)"""


def build(conn, name, partitioned, indexed):
    if partitioned:
        conn.execute(f"CREATE TABLE bench.{name} (LIKE segment) PARTITION BY LIST (borough)")
        for (b,) in conn.execute("SELECT DISTINCT borough FROM segment").fetchall():
            conn.execute(f"CREATE TABLE bench.{name}_{b} PARTITION OF bench.{name} "
                         f"FOR VALUES IN ('{b}')")
        conn.execute(f"INSERT INTO bench.{name} SELECT * FROM segment")
    else:
        conn.execute(f"CREATE TABLE bench.{name} AS SELECT * FROM segment")
    if indexed:
        conn.execute(f"CREATE INDEX ON bench.{name} USING gist (geom)")
    conn.execute(f"VACUUM ANALYZE bench.{name}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--viewports", type=int, default=40)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS bench CASCADE")
        conn.execute("CREATE SCHEMA bench")
        try:
            rows = conn.execute("SELECT count(*) FROM segment").fetchone()[0]
            points = conn.execute(
                "SELECT borough, ST_X(p), ST_Y(p) FROM (SELECT borough, ST_Centroid(geom) p "
                "FROM segment TABLESAMPLE SYSTEM (1) REPEATABLE (1) ORDER BY segment_id) t"
            ).fetchall()
            boxes = [(b, x - WIDTH / 2, y - HEIGHT / 2, x + WIDTH / 2, y + HEIGHT / 2)
                     for b, x, y in random.Random(1).sample(points, args.viewports)]
            results, expected = {}, None
            for name, layout in LAYOUTS.items():
                build(conn, name, *layout)
                query = QUERY.format(name)
                counts = [len(conn.execute(query, b).fetchall()) for b in boxes]  # warm the cache
                assert expected in (None, counts), "layouts returned different rows"
                expected = counts
                times = []
                for _ in range(3):
                    for b in boxes:
                        start = time.perf_counter()
                        conn.execute(query, b).fetchall()
                        times.append((time.perf_counter() - start) * 1000)
                times.sort()
                results[name] = {"median_ms": round(statistics.median(times), 1),
                                 "p95_ms": round(times[int(.95 * len(times))], 1)}
            version = conn.execute("SELECT version()").fetchone()[0].split(" (")[0]
        finally:
            conn.execute("DROP SCHEMA bench CASCADE")
    report = {"rows": rows, "viewports": args.viewports, "runs_per_layout": 3 * args.viewports,
              "median_rows_returned": statistics.median(expected), "cpus": os.cpu_count(),
              "postgres": version, "layouts": results}
    print(json.dumps(report, indent=2))
    if args.out:
        args.out.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
