import { BOROUGHS } from './types';
import type { SegmentProps } from './types';

const DIRECTIONS: Record<string, string> = {
  FT: 'One-way', TF: 'One-way', TW: 'Two-way', NV: 'No vehicles',
};
const NOTES = {
  measured: null,
  assumed_sidewalk: 'No sidewalk was found on at least one side, so 15 ft was assumed there.',
  no_edge: 'No street edge was found here, usually because this line runs through an intersection. '
    + 'Don’t rely on this width.',
};

export default function Panel({ segment: s }: { segment: SegmentProps | null }) {
  if (!s) return <p className="hint">Click a line on the map to see its widths.</p>;
  const parts = [
    { name: 'Left sidewalk', ft: s.left_sw_ft, className: 'walk' },
    { name: 'Roadway', ft: s.roadbed_ft, className: 'road' },
    { name: 'Median', ft: s.median_ft, className: 'median' },
    { name: 'Right sidewalk', ft: s.right_sw_ft, className: 'walk' },
  ].filter((p) => p.ft > 0);
  return (
    <section>
      <h2>{s.street_name || 'Unnamed street'}</h2>
      <p className="hint">{BOROUGHS[s.borough]} · {DIRECTIONS[s.direction] ?? s.direction}</p>
      <p className="total">{s.total_row_ft} ft <small>total right-of-way</small></p>
      <div className="bar" aria-hidden="true">
        {parts.map((p) => <div key={p.name} className={p.className} style={{ flex: p.ft }} />)}
      </div>
      <dl>
        {parts.map((p) => <div key={p.name}><dt>{p.name}</dt><dd>{p.ft} ft</dd></div>)}
      </dl>
      {NOTES[s.quality] && <p className="note">{NOTES[s.quality]}</p>}
    </section>
  );
}
