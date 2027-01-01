# NYC Street Width Viewer

How wide is a New York City street, from property line to property line? This project measures that
right-of-way (ROW) width every 20 ft along 107,223 street centerlines in all five boroughs:
1,784,521 measurements, each split into left sidewalk, roadway, median and right sidewalk.

**Live map:** [sanjarmelikov.github.io/NYCDOT-SWROW](https://sanjarmelikov.github.io/NYCDOT-SWROW/)

![Midtown Manhattan in the viewer](docs/viewer.png)

## History

I built the measurement pipeline and the first Leaflet map in April and May 2026, during my spring
internship at NYC DOT. The PostGIS database, REST API and React app in this repository are a January 2027
rebuild of the internship work, not the original code. The width calculation was also rewritten then.
All the data comes from NYC Open Data, last
downloaded on January 1, 2027.

## How it works

```
NYC Open Data ─> clean ─> measure ─> tiles ─┬─> React + Leaflet map (live site, no server)
                                            └─> PostGIS ─> FastAPI ─> the same map, or any client
```

1. **Clean** (`scripts/01`): repair invalid shapes and convert to EPSG:2263, a map projection measured in feet.
2. **Measure** (`scripts/02`, `rowwidth/`): every 20 ft, draw a line across the street at a right angle and
   add up the feet that fall on sidewalk, roadway and median polygons.
3. **Export** (`scripts/03`, `04`): write the results as 0.01° map tiles, so a browser loads only what is in view.
4. **Serve** (`scripts/05`, `db/`, `api/`): load the tiles into PostGIS and answer queries over HTTP.

## Run it

Map only, using the tiles in this repository (Node 22):

```bash
cd frontend && npm install && npm run dev
```

With the database and API (Docker, Python 3.13):

```bash
docker compose up -d
pip install -r requirements.txt
export DATABASE_URL=postgresql://swrow:swrow@127.0.0.1:5433/swrow
python scripts/05_load_db.py                  # about 30 s
uvicorn api.main:app                          # docs at http://localhost:8000/docs
cd frontend && VITE_API_URL=http://localhost:8000 npm run dev
```

| Endpoint | Returns |
| --- | --- |
| `GET /segments?bbox=w,s,e,n&borough=` | Every measurement in a box, as GeoJSON |
| `GET /segments/nearest?lat=&lon=` | The stored measurement nearest a point |
| `GET /streets?q=` | Streets matching a name, with their median width |
| `GET /streets/segments?name=&borough=` | Every measurement on one street |
| `GET /width?lat=&lon=` | A new measurement at any point, from the four source layers |

`/width` needs the source layers: run the pipeline below, then `scripts/05_load_db.py --layers`.

### Rebuild the data

```bash
python scripts/00_download.py           # 1.2 GB from NYC Open Data into data/raw/
python scripts/01_preprocess.py
python scripts/02_calculate_widths.py
python scripts/03_export_geojson.py
python scripts/04_tile_geojson.py
```

## Results

Measured on a 4-CPU Linux machine. Each file in `results/` comes from the script named here.

| What | Before | After | Script |
| --- | --- | --- | --- |
| Measuring the whole city, 1.78M transects | 15 min 12 s | 55 s | `scripts/bench_widths.py --streets 117250` |
| Map viewport query on 1.78M rows, median | 95.7 ms | 6.4 ms | `scripts/bench_queries.py` |

- **Measuring:** "before" is the original version, which handled one transect at a time in Python. The new one
  works on arrays, cuts very large polygons into pieces and uses every CPU core.
- **Query:** "before" has no spatial index and no partitions. Partitioning by borough alone gives 44.2 ms and the
  GiST index alone gives 6.3 ms, so once the index exists, partitioning adds no speed to this query.

## Accuracy

Every measurement has a `quality` label, and the map colors it accordingly:

| Quality | Share | Meaning |
| --- | --- | --- |
| `measured` | 68% | A sidewalk was found on both sides |
| `assumed_sidewalk` | 14% | No sidewalk polygon on at least one side, so 15 ft is used there |
| `no_edge` | 18% | The roadway runs past the end of the measuring line, so the width is unreliable |

About half of the `no_edge` cases are within 55 ft of the end of a block, where the measuring line can run down
the cross street. Streets wider
than 120 ft are another cause, because the line reaches 60 ft each way. Sidewalk polygons can also include plazas,
which makes some sidewalks look very wide.

`scripts/audit_tiles.py` checks the published tiles. The May 2026 tiles counted overlapping polygons twice in
125,507 measurements; the current ones have none.

The widths have not been checked against field measurements.

## Tests

```bash
pip install -r requirements-dev.txt
docker compose exec db createdb -U swrow swrow_test
TEST_DATABASE_URL=postgresql://swrow:swrow@127.0.0.1:5433/swrow_test pytest
cd frontend && npm test
```

Without `TEST_DATABASE_URL`, the database and API tests are skipped.
