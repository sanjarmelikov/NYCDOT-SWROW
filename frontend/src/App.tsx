import { useEffect, useState } from 'react';
import { apiSource } from './api';
import MapView, { COLORS } from './MapView';
import Panel from './Panel';
import { tileSource } from './tiles';
import { BOROUGHS } from './types';
import type { Borough, SegmentProps, Street } from './types';

const apiUrl = import.meta.env.VITE_API_URL as string | undefined;
const source = apiUrl ? apiSource(apiUrl) : tileSource();

export default function App() {
  const [borough, setBorough] = useState<Borough | null>(null);
  const [text, setText] = useState('');
  const [matches, setMatches] = useState<Street[]>([]);
  const [street, setStreet] = useState<Street | null>(null);
  const [selected, setSelected] = useState<SegmentProps | null>(null);
  const [status, setStatus] = useState('');
  const query = text.trim();

  useEffect(() => {
    if (query.length < 2 || street?.street_name === query) {
      setMatches([]);
      return;
    }
    // Wait for a pause in typing, and ignore answers to an older query.
    const controller = new AbortController();
    const timer = setTimeout(() => {
      source.searchStreets(query, borough, controller.signal)
        .then((found) => {
          if (controller.signal.aborted) return;
          setMatches(found);
          setStatus(found.length ? '' : 'No matching streets');
        })
        .catch(() => { if (!controller.signal.aborted) setStatus('Search failed'); });
    }, 200);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [query, borough, street]);

  function choose(s: Street) {
    setStreet(s);
    setText(s.street_name);
  }

  return (
    <div id="app">
      <header>
        <h1>NYC Street Width Viewer</h1>
        <span>Right-of-way width every 20 ft, from NYC Open Data</span>
      </header>
      <main>
        <aside>
          <label htmlFor="borough">Borough</label>
          <select id="borough" value={borough ?? ''}
            onChange={(e) => {
              setBorough((e.target.value || null) as Borough | null);
              setStreet(null);
            }}>
            <option value="">All boroughs</option>
            {Object.entries(BOROUGHS).map(([id, name]) => <option key={id} value={id}>{name}</option>)}
          </select>
          <label htmlFor="search">Street</label>
          <input id="search" type="search" placeholder="Try Broadway" autoComplete="off" value={text}
            onChange={(e) => { setText(e.target.value); setStreet(null); }} />
          {matches.length > 0 && (
            <ul className="matches">
              {matches.map((s) => (
                <li key={`${s.borough}/${s.street_name}`}>
                  <button onClick={() => choose(s)}>
                    {s.street_name} <small>{BOROUGHS[s.borough]}</small>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <p className="status" role="status">{status}</p>
          <Panel segment={selected} />
          <ul className="legend">
            <li style={{ borderColor: COLORS.measured }}>Measured on both sides</li>
            <li style={{ borderColor: COLORS.assumed_sidewalk }}>A sidewalk width is assumed</li>
            <li style={{ borderColor: COLORS.no_edge }}>No street edge found; unreliable</li>
          </ul>
        </aside>
        <MapView source={source} borough={borough} street={street}
          onSelect={setSelected} onStatus={setStatus} />
      </main>
    </div>
  );
}
