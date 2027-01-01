import { BOROUGHS } from './types';
import type { Borough, Box, DataSource, Quality, Segment, Segments, SegmentProps, Street } from './types';

const CELL = 0.01; // degrees per tile side; must match scripts/04_tile_geojson.py
const DEFAULT_SIDEWALK_FT = 15;
const FT_PER_DEG_LAT = 364_567;
type Index = Record<string, string[]>; // lower-case street name -> tile keys

export function tileKeys(box: Box): string[] {
  const keys: string[] = [];
  for (let x = Math.floor(box.west / CELL); x <= Math.floor(box.east / CELL); x++)
    for (let y = Math.floor(box.south / CELL); y <= Math.floor(box.north / CELL); y++)
      keys.push(`${x}_${y}`);
  return keys;
}

/** Same rule as infer_quality in scripts/05_load_db.py, for tiles made before
 *  the pipeline recorded quality itself. */
export function inferQuality(p: Omit<SegmentProps, 'quality'>, coords: number[][]): Quality {
  const found = [p.left_sw_ft, p.right_sw_ft].filter((w) => w !== DEFAULT_SIDEWALK_FT);
  if (found.length === 2) return 'measured';
  const [[x1, y1], [x2, y2]] = [coords[0], coords[coords.length - 1]];
  const length = FT_PER_DEG_LAT *
    Math.hypot(y2 - y1, (x2 - x1) * 1.0027 * Math.cos((((y1 + y2) / 2) * Math.PI) / 180));
  const filled = p.roadbed_ft + p.median_ft + found.reduce((a, b) => a + b, 0);
  return filled >= length - 1 ? 'no_edge' : 'assumed_sidewalk';
}

export function matchStreets(index: Index, borough: Borough, text: string): Street[] {
  return Object.keys(index)
    .filter((name) => name.includes(text.trim().toLowerCase()))
    .map((name) => ({ street_name: name.toUpperCase(), borough }));
}

async function getJson<T>(url: string): Promise<T> {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`${url} returned ${response.status}`);
  return response.json();
}

/** Keep finished downloads for reuse, but forget failures so they can be retried. */
function cached<T>(load: (key: string) => Promise<T>) {
  const saved = new Map<string, Promise<T>>();
  return (key: string) => {
    let value = saved.get(key);
    if (!value) {
      value = load(key);
      value.catch(() => saved.delete(key));
      saved.set(key, value);
    }
    return value;
  };
}

export function tileSource(root = 'data/tiles'): DataSource {
  const index = cached((borough) => getJson<Index>(`${root}/${borough}/street_index.json`));
  const tile = cached(async (path) => {
    const data = await getJson<Segments>(`${root}/${path}.geojson`);
    for (const f of data.features)
      f.properties.quality ??= inferQuality(f.properties, f.geometry.coordinates);
    return data.features;
  });
  const list = (borough: Borough | null) =>
    borough ? [borough] : (Object.keys(BOROUGHS) as Borough[]);
  const collect = (parts: Segment[][]): Segments => ({ type: 'FeatureCollection', features: parts.flat() });

  return {
    async inBox(box, borough) {
      const wanted = tileKeys(box);
      const parts = await Promise.all(list(borough).map(async (b) => {
        const exists = new Set(Object.values(await index(b)).flat());
        return Promise.all(wanted.filter((k) => exists.has(k)).map((k) => tile(`${b}/${k}`)));
      }));
      return collect(parts.flat());
    },
    async searchStreets(text, borough) {
      const found = await Promise.all(list(borough).map(async (b) => matchStreets(await index(b), b, text)));
      const starts = (s: Street) => s.street_name.startsWith(text.trim().toUpperCase());
      return found.flat()
        .sort((a, b) => Number(starts(b)) - Number(starts(a)) || a.street_name.localeCompare(b.street_name))
        .slice(0, 10);
    },
    async onStreet(street) {
      const keys = (await index(street.borough))[street.street_name.toLowerCase()] ?? [];
      const parts = await Promise.all(keys.map((k) => tile(`${street.borough}/${k}`)));
      return collect(parts.map((p) => p.filter((f) => f.properties.street_name === street.street_name)));
    },
  };
}
