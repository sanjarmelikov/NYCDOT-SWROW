# NYC Street Width Viewer

How wide is a New York City street, from property line to property line? This project measures that
right-of-way (ROW) width every 20 ft along 106,466 street centerlines in all five boroughs:
1,787,022 measurements, each split into left sidewalk, roadway, median and right sidewalk.

**Live map:** [sanjarmelikov.github.io/NYCDOT-SWROW](https://sanjarmelikov.github.io/NYCDOT-SWROW/)

![Midtown Manhattan in the viewer](docs/viewer.png)

## History

I built the measurement pipeline and the first Leaflet map in April and May 2026, during my spring
internship at NYC DOT. The PostGIS database, REST API and React app in this repository are a January 2027
rebuild of the internship work, not the original code. The width calculation was also rewritten then.
All the data comes from NYC Open Data.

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

Download the planimetric **Roadbed** and **Median** layers and the **street centerlines** from
[NYC Open Data](https://opendata.cityofnewyork.us) as GeoJSON, and save them in `data/raw/` as
`NYC_Planimetric_Database__Roadbed_YYYYMMDD.geojson`, `NYC_Planimetric_Database__Median_YYYYMMDD.geojson`
and `SIDEWALK_LINE_YYYYMMDD.geojson`. Then run scripts `00` to `04` in order; `00` downloads the sidewalks.

## Results

Measured on a 4-CPU Linux machine. Each file in `results/` comes from the script named here.

| What | Before | After | Script |
| --- | --- | --- | --- |
| Map viewport query on 1.79M rows, median | 95.3 ms | 5.9 ms | `scripts/bench_queries.py` |
| Measuring 87,840 transects on a test grid | 18.1 s | 3.6 s | `scripts/bench_widths.py` |

For the query, "before" has no spatial index and no partitions. Partitioning by borough alone gives 35.1 ms.
The GiST index alone gives 5.8 ms, so once the index exists, partitioning adds no speed to this query.

## Accuracy

`scripts/audit_tiles.py` checks the published measurements. In this data:

- **24% of sidewalk widths are assumed.** Where no sidewalk polygon is found, the pipeline uses 15 ft. This
  affects about 33% of measurements. The map colors them differently.
- **Widths at intersections are unreliable.** There the measuring line runs down the cross street. At the first
  or last point of a block, 44% of roadway widths are far above the block's median, against 2% elsewhere.
- **The line reaches 60 ft each way**, so streets wider than 120 ft are cut short.
- **Some medians are counted twice** in the published tiles: about 120,000 measurements where median and
  roadbed polygons overlap. The code is fixed, but the tiles have not been regenerated since.

The widths have not been checked against field measurements.

## Tests

```bash
pip install -r requirements-dev.txt
docker compose exec db createdb -U swrow swrow_test
TEST_DATABASE_URL=postgresql://swrow:swrow@127.0.0.1:5433/swrow_test pytest
cd frontend && npm test
```

Without `TEST_DATABASE_URL`, the database and API tests are skipped.
