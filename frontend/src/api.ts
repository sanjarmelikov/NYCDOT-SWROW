import type { DataSource } from './types';

export function apiSource(baseUrl: string): DataSource {
  async function get(path: string, params: Record<string, string | null>, signal: AbortSignal) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
    const response = await fetch(`${baseUrl}${path}?${query}`, { signal });
    if (!response.ok) throw new Error(`${path} returned ${response.status}`);
    return response.json();
  }
  return {
    inBox: (b, borough, signal) =>
      get('/segments', { bbox: [b.west, b.south, b.east, b.north].join(','), borough }, signal),
    searchStreets: (q, borough, signal) => get('/streets', { q, borough }, signal),
    onStreet: (s, signal) =>
      get('/streets/segments', { name: s.street_name, borough: s.borough }, signal),
  };
}
