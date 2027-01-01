"""Stage 0: download the four source layers from NYC Open Data into data/raw/.

    python scripts/00_download.py
"""
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

RAW = Path(__file__).resolve().parent.parent / "data" / "raw"
API = "https://data.cityofnewyork.us/resource"
PAGE = 25_000

LAYERS = {  # name: (dataset id, columns to keep)
    "roadbed": ("i36f-5ih7", "the_geom,status"),
    "sidewalk": ("52n9-sdep", "the_geom,status"),
    "median": ("ees7-4ufv", "the_geom,status"),
    "centerlines": ("inkn-q76z", "the_geom,physicalid,stname_label,boroughcode,trafdir,rw_type"),
}


def get(url, attempts=4):
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return json.loads(r.read())
        except OSError:  # URLError and timeouts
            if attempt == attempts - 1:
                raise
            time.sleep(2 ** attempt)


def download(name):
    dataset, columns = LAYERS[name]
    total = int(get(f"{API}/{dataset}.json?" + urlencode({"$select": "count(*)"}))[0]["count"])
    features = []
    for offset in range(0, total, PAGE):
        # Without a fixed $order, Socrata may return rows in a different order on
        # each request, so paging could repeat some rows and miss others.
        query = urlencode({"$select": columns, "$order": ":id", "$limit": PAGE, "$offset": offset})
        features += get(f"{API}/{dataset}.geojson?{query}")["features"]
    if len(features) != total:
        raise RuntimeError(f"{name}: expected {total} rows, got {len(features)}")
    path = RAW / f"{name}_{date.today():%Y%m%d}.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": features}))
    print(f"{name}: {total:,} rows -> {path.name}")


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor() as threads:
        list(threads.map(download, LAYERS))


if __name__ == "__main__":
    main()
