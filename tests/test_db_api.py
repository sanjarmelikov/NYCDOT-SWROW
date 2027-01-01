"""Loader and API tests against a real PostGIS. They need TEST_DATABASE_URL,
which must name a database that may be wiped."""
import importlib.util
import json
import os
from pathlib import Path

import psycopg
import pyproj
import pytest

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL is not set")
ROOT = Path(__file__).resolve().parent.parent
X, Y = 987_000, 212_000  # somewhere in Midtown, EPSG:2263


def lonlat(dx, dy):
    to_degrees = pyproj.Transformer.from_crs(2263, 4326, always_xy=True)
    return list(to_degrees.transform(X + dx, Y + dy))


def feature(sid, pid, name, borough, y, half=30, **widths):
    props = {"total_row_ft": 60.0, "roadbed_ft": 36.0, "median_ft": 0.0,
             "left_sw_ft": 12.0, "right_sw_ft": 12.0, **widths}
    return {"type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [lonlat(-half, y), lonlat(half, y)]},
            "properties": {"segment_id": sid, "physicalid": str(pid), "street_name": name,
                           "borough": borough, "direction": "TW", **props}}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("load_db", ROOT / "scripts/05_load_db.py")
    load_db = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(load_db)
    tiles = tmp_path_factory.mktemp("tiles")
    data = {
        "manhattan": [feature(0, 1, "TEST AVE", "manhattan", 100),
                      feature(1, 1, "TEST AVE", "manhattan", 120),
                      # roadway fills the line on the open side: an intersection
                      feature(2, 1, "TEST AVE", "manhattan", 140, half=60, roadbed_ft=120.0,
                              left_sw_ft=15.0, right_sw_ft=15.0, total_row_ft=150.0),
                      feature(3, 2, "EAST TEST AVE", "manhattan", 900, left_sw_ft=15.0)],
        "queens": [feature(4, 3, "TEST AVE", "queens", 3000)],
    }
    for borough, features in data.items():
        (tiles / borough).mkdir()
        (tiles / borough / "0_0.geojson").write_text(json.dumps({"features": features}))
    with psycopg.connect(URL) as conn, conn.cursor() as cur:
        cur.execute((ROOT / "db/schema.sql").read_text())
        cur.execute("TRUNCATE centerline, segment, roadbed, sidewalk, median")
        load_db.load_tiles(cur, tiles)
        cur.execute("REFRESH MATERIALIZED VIEW street")

    os.environ["DATABASE_URL"] = URL
    from fastapi.testclient import TestClient

    from api.main import app
    with TestClient(app) as c:
        yield c


def box_param(y0, y1):
    (w, s), (e, n) = lonlat(-100, y0), lonlat(100, y1)
    return f"{w},{s},{e},{n}"


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_segments_in_box(client):
    r = client.get("/segments", params={"bbox": box_param(90, 150)})
    body = r.json()
    quality = {f["properties"]["segment_id"]: f["properties"]["quality"] for f in body["features"]}
    assert quality == {0: "measured", 1: "measured", 2: "no_edge"}
    assert body["truncated"] is False
    first = next(f for f in body["features"] if f["properties"]["segment_id"] == 0)
    assert first["properties"]["street_name"] == "TEST AVE"
    assert first["geometry"]["coordinates"][0] == pytest.approx(lonlat(-30, 100), abs=2e-6)


def test_segments_limit_borough_and_empty(client):
    box = box_param(90, 150)
    r = client.get("/segments", params={"bbox": box, "limit": 2}).json()
    assert len(r["features"]) == 2 and r["truncated"] is True
    r = client.get("/segments", params={"bbox": box, "borough": "queens"}).json()
    assert r["features"] == []


@pytest.mark.parametrize("bbox", ["", "1,2,3", "a,b,c,d", "-73.9,40.7,-73.95,40.8",
                                  "-74.2,40.5,-73.7,40.9", "nan,nan,nan,nan"])
def test_bad_bbox(client, bbox):
    assert client.get("/segments", params={"bbox": bbox}).status_code == 422


def test_nearest(client):
    lon, lat = lonlat(0, 102)
    r = client.get("/segments/nearest", params={"lat": lat, "lon": lon}).json()
    assert r["segment_id"] == 0 and r["distance_ft"] == pytest.approx(2, abs=0.1)
    lon, lat = lonlat(0, 1800)
    assert client.get("/segments/nearest", params={"lat": lat, "lon": lon}).status_code == 404


def test_street_search(client):
    r = client.get("/streets", params={"q": "test"}).json()
    assert [(s["street_name"], s["borough"]) for s in r] == [
        ("TEST AVE", "manhattan"), ("TEST AVE", "queens"), ("EAST TEST AVE", "manhattan")]
    assert r[0]["median_row_ft"] == 60 and len(r[0]["bbox"]) == 4
    assert client.get("/streets", params={"q": "%%"}).json() == []


def test_street_segments(client):
    r = client.get("/streets/segments", params={"name": "TEST AVE", "borough": "manhattan"}).json()
    assert sorted(f["properties"]["segment_id"] for f in r["features"]) == [0, 1, 2]


def test_live_width(client):
    lon, lat = lonlat(3, 100)
    params = {"lat": lat, "lon": lon}
    assert client.get("/width", params=params).status_code == 503
    with psycopg.connect(URL) as conn:
        conn.execute("UPDATE centerline SET geom = ST_SetSRID(ST_MakeLine(ST_Point(%s,%s),"
                     "ST_Point(%s,%s)), 2263) WHERE physicalid = 1", (X, Y, X, Y + 200))
        for i, (layer, x0, x1) in enumerate([("roadbed", -15, 15), ("sidewalk", -25, -15),
                                             ("sidewalk", 15, 27), ("median", -3, 3)]):
            conn.execute(f"INSERT INTO {layer} VALUES (%s, ST_MakeEnvelope(%s,%s,%s,%s,2263))",
                         (i, X + x0, Y, X + x1, Y + 200))
    r = client.get("/width", params=params).json()
    assert (r["roadbed_ft"], r["median_ft"], r["left_sw_ft"], r["right_sw_ft"]) == (24, 6, 10, 12)
    assert r["total_row_ft"] == 52 and r["quality"] == "measured"
