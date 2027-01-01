"""REST API for NYC street right-of-way widths.

    DATABASE_URL=postgresql://... uvicorn api.main:app

Interactive documentation is served at /docs.
"""
import os
from contextlib import asynccontextmanager
from typing import Annotated, Literal

import numpy as np
import shapely
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from rowwidth import transects as tr

Borough = Literal["manhattan", "bronx", "brooklyn", "queens", "staten_island"]
Lat = Annotated[float, Query(ge=40.4, le=41.0, description="WGS84 latitude")]
Lon = Annotated[float, Query(ge=-74.3, le=-73.6, description="WGS84 longitude")]
MAX_BBOX_DEG = 0.1    # about 5 miles; larger requests would return most of a borough
SEARCH_RADIUS_FT = 200

pool = ConnectionPool(os.environ.get("DATABASE_URL", ""), min_size=1, max_size=8,
                      open=False, kwargs={"row_factory": dict_row})


@asynccontextmanager
async def lifespan(_app):
    pool.open()
    yield
    pool.close()


app = FastAPI(title="NYC Street ROW Width API", version="1.0.0", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(CORSMiddleware, allow_methods=["GET"],
                   allow_origins=os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(","))


def db():
    with pool.connection() as conn:
        yield conn


Db = Annotated[object, Depends(db)]

FIELDS = """s.segment_id, s.physicalid, c.street_name, s.borough, c.direction,
            s.total_row_ft, s.roadbed_ft, s.median_ft, s.left_sw_ft, s.right_sw_ft, s.quality"""



def geojson_query(where):
    """SQL returning matching segments as one GeoJSON document.

    PostgreSQL builds the document, so Python never has to create an object per
    segment only to turn it back into text. `where` is always a constant from
    this file; user input is passed separately, as parameters.
    """
    return f"""
        WITH hit AS (
            SELECT {FIELDS}, ST_AsGeoJSON(ST_Transform(s.geom, 4326), 6)::json AS geometry
            FROM segment s JOIN centerline c USING (physicalid)
            WHERE {where}
            LIMIT %(limit)s + 1
        ), kept AS (SELECT * FROM hit LIMIT %(limit)s)
        SELECT json_build_object(
            'type', 'FeatureCollection',
            'truncated', (SELECT count(*) FROM hit) > %(limit)s,
            'features', coalesce(json_agg(json_build_object(
                'type', 'Feature', 'geometry', geometry,
                'properties', to_jsonb(kept) - 'geometry')), '[]'::json))::text AS body
        FROM kept"""


IN_BOX = "s.geom && ST_Transform(ST_MakeEnvelope(%(w)s, %(s)s, %(e)s, %(n)s, 4326), 2263)"
IN_BOX_ALL_BOROUGHS = geojson_query(IN_BOX)
IN_BOX_ONE_BOROUGH = geojson_query(IN_BOX + " AND s.borough = %(borough)s")
ON_STREET = geojson_query("c.street_name = %(name)s AND s.borough = %(borough)s")


@app.get("/health")
def health(conn: Db):
    conn.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/segments")
def segments(conn: Db,
             bbox: Annotated[str, Query(examples=["-73.99,40.75,-73.98,40.76"],
                                        description="west,south,east,north in degrees")],
             borough: Borough | None = None,
             limit: Annotated[int, Query(ge=1, le=20_000)] = 10_000):
    """Every 20-ft transect in a bounding box, as GeoJSON."""
    try:
        w, s, e, n = (float(v) for v in bbox.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be four numbers: west,south,east,north") from None
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise HTTPException(422, "bbox must satisfy west < east and south < north")
    if e - w > MAX_BBOX_DEG or n - s > MAX_BBOX_DEG:
        raise HTTPException(422, f"bbox sides may be at most {MAX_BBOX_DEG} degrees")
    row = conn.execute(IN_BOX_ONE_BOROUGH if borough else IN_BOX_ALL_BOROUGHS, {
        "w": w, "s": s, "e": e, "n": n, "limit": limit, "borough": borough}).fetchone()
    return Response(row["body"], media_type="application/geo+json")


@app.get("/segments/nearest")
def nearest(conn: Db, lat: Lat, lon: Lon):
    """The stored measurement closest to a point, within 200 ft."""
    row = conn.execute(f"""
        WITH here AS (SELECT ST_Transform(ST_Point(%s, %s, 4326), 2263) AS pt)
        SELECT {FIELDS}, round(ST_Distance(s.geom, pt)::numeric, 1)::float AS distance_ft
        FROM here CROSS JOIN LATERAL (
            SELECT * FROM segment WHERE ST_DWithin(geom, pt, %s) ORDER BY geom <-> pt LIMIT 1
        ) s JOIN centerline c USING (physicalid)""", (lon, lat, SEARCH_RADIUS_FT)).fetchone()
    if row is None:
        raise HTTPException(404, f"No street within {SEARCH_RADIUS_FT} ft")
    return row


@app.get("/streets")
def streets(conn: Db, q: Annotated[str, Query(min_length=2, max_length=60)],
            borough: Borough | None = None,
            limit: Annotated[int, Query(ge=1, le=50)] = 10):
    """Find streets by name. Names that start with the text come first."""
    text = q.strip().upper()
    return conn.execute("""
        SELECT street_name, borough, segments, median_row_ft::float,
               ARRAY[ST_XMin(extent), ST_YMin(extent), ST_XMax(extent), ST_YMax(extent)] AS bbox
        FROM street
        WHERE strpos(street_name, %(q)s) > 0 AND (%(b)s::text IS NULL OR borough = %(b)s)
        ORDER BY NOT starts_with(street_name, %(q)s), segments DESC, borough, street_name
        LIMIT %(limit)s""", {"q": text, "b": borough, "limit": limit}).fetchall()


@app.get("/streets/segments")
def street_segments(conn: Db, name: str, borough: Borough):
    """Every transect on one street, as GeoJSON."""
    row = conn.execute(ON_STREET, {"name": name, "borough": borough, "limit": 20_000}).fetchone()
    return Response(row["body"], media_type="application/geo+json")


@app.get("/width")
def width(conn: Db, lat: Lat, lon: Lon):
    """Measure the ROW width at any point, live, from the four planimetric layers."""
    line = conn.execute("""
        WITH here AS (SELECT ST_Transform(ST_Point(%s, %s, 4326), 2263) AS pt)
        SELECT physicalid, street_name, borough, direction, ST_AsBinary(geom) AS geom,
               ST_LineLocatePoint(geom, pt) * ST_Length(geom) AS dist
        FROM centerline, here WHERE ST_DWithin(geom, pt, %s)
        ORDER BY geom <-> pt LIMIT 1""", (lon, lat, SEARCH_RADIUS_FT)).fetchone()
    if line is None:
        if conn.execute("SELECT 1 FROM roadbed LIMIT 1").fetchone() is None:
            raise HTTPException(503, "Planimetric layers are not loaded (05_load_db.py --layers)")
        raise HTTPException(404, f"No street within {SEARCH_RADIUS_FT} ft")
    geom, dist = shapely.from_wkb(line.pop("geom")), line.pop("dist")
    center = geom.interpolate(dist)
    layers = {"roadbed": [], "sidewalk": [], "median": []}
    for row in conn.execute("""
        WITH near AS (SELECT ST_Point(%s, %s, 2263) AS pt)
        SELECT 'roadbed' AS layer, ST_AsBinary(geom) AS geom FROM roadbed, near WHERE ST_DWithin(geom, pt, %s)
        UNION ALL SELECT 'sidewalk', ST_AsBinary(geom) FROM sidewalk, near WHERE ST_DWithin(geom, pt, %s)
        UNION ALL SELECT 'median', ST_AsBinary(geom) FROM median, near WHERE ST_DWithin(geom, pt, %s)
        """, (center.x, center.y, *[tr.HALF_TRANSECT_FT] * 3)):
        layers[row["layer"]].append(shapely.from_wkb(row["geom"]))
    m = tr.measure(np.array([geom]), np.array([line["direction"] == "TF"]), np.array([0]),
                   np.array([dist]), *(tr.Layer(p) for p in layers.values()))
    return {**line,
            **{k: round(float(m[k][0]), 1) for k in m if k.endswith("_ft")},
            "left_sw_assumed": bool(m["left_sw_assumed"][0]),
            "right_sw_assumed": bool(m["right_sw_assumed"][0]),
            "quality": m["quality"][0]}
