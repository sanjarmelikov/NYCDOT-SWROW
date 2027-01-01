"""Stage 3: export one web-ready GeoJSON per borough."""
from pathlib import Path

import geopandas as gpd

ROOT = Path(__file__).resolve().parent.parent
PROC = ROOT / "data" / "processed"
WEB = ROOT / "web" / "data"

BORO = {1: "manhattan", 2: "bronx", 3: "brooklyn", 4: "queens", 5: "staten_island"}
COLUMNS = ["segment_id", "physicalid", "street_name", "borough", "direction",
           "total_row_ft", "roadbed_ft", "median_ft", "left_sw_ft", "right_sw_ft",
           "left_sw_assumed", "right_sw_assumed", "quality", "geometry"]


def run():
    WEB.mkdir(parents=True, exist_ok=True)
    seg = gpd.read_file(PROC / "segments.gpkg").to_crs(4326)
    seg["borough"] = seg["borocode"].astype(int).map(BORO)
    for name in BORO.values():
        sub = seg.loc[seg["borough"] == name, COLUMNS]
        if len(sub):
            # Six decimals of a degree is about 4 inches, finer than the source data.
            sub.to_file(WEB / f"lineseg_{name}.geojson", driver="GeoJSON",
                        COORDINATE_PRECISION=6)
            print(f"  {name}: {len(sub):,} transects")


if __name__ == "__main__":
    run()
