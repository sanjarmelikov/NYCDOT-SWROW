import L from 'leaflet';
import { useCallback, useEffect, useState } from 'react';
import { GeoJSON, MapContainer, TileLayer, useMap, useMapEvents } from 'react-leaflet';
import type { Borough, DataSource, SegmentProps, Segments, Street } from './types';

const MIN_ZOOM = 16;
export const COLORS = { measured: '#ffb74d', assumed_sidewalk: '#64b5f6', no_edge: '#e57373' };
const CENTERS: Record<Borough, [number, number]> = {
  manhattan: [40.7549, -73.984], brooklyn: [40.6782, -73.9442], queens: [40.7282, -73.8448],
  bronx: [40.8448, -73.8948], staten_island: [40.6097, -74.1152],
};

interface Props {
  source: DataSource;
  borough: Borough | null;
  street: Street | null;
  onSelect: (segment: SegmentProps) => void;
  onStatus: (text: string) => void;
}

function Layer({ source, borough, street, onSelect, onStatus }: Props) {
  const map = useMap();
  // Each new load gets a new id. It is the React key below, because the GeoJSON
  // component does not redraw when only its data changes.
  const [shown, setShown] = useState<{ id: number; data: Segments } | null>(null);
  const [view, setView] = useState(0);
  const moved = useCallback(() => setView((v) => v + 1), []);
  useMapEvents({ moveend: moved });

  useEffect(() => {
    if (borough) map.setView(CENTERS[borough], MIN_ZOOM);
  }, [borough, map]);

  const show = useCallback((data: Segments, text: string) => {
    setShown((old) => ({ id: (old?.id ?? 0) + 1, data }));
    onStatus(text);
  }, [onStatus]);

  // A chosen street is drawn whole, at any zoom.
  useEffect(() => {
    if (!street) return;
    const controller = new AbortController();
    onStatus('Loading…');
    source.onStreet(street, controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      show(data, `${data.features.length.toLocaleString()} measurements on this street`);
      const bounds = L.geoJSON(data).getBounds();
      if (bounds.isValid()) map.fitBounds(bounds, { padding: [30, 30] });
    }).catch(() => { if (!controller.signal.aborted) onStatus('Could not load this street'); });
    return () => controller.abort();
  }, [street, source, map, show, onStatus]);

  // Otherwise, draw whatever is in view.
  useEffect(() => {
    if (street) return;
    if (map.getZoom() < MIN_ZOOM) {
      setShown(null);
      onStatus('Zoom in to see measurements');
      return;
    }
    const controller = new AbortController();
    const b = map.getBounds();
    const box = { west: b.getWest(), south: b.getSouth(), east: b.getEast(), north: b.getNorth() };
    source.inBox(box, borough, controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      const n = data.features.length.toLocaleString();
      show(data, data.truncated ? `Showing the first ${n} measurements. Zoom in for all.` : `${n} measurements loaded`);
    }).catch(() => { if (!controller.signal.aborted) onStatus('Could not load measurements'); });
    return () => controller.abort();
  }, [view, street, borough, source, map, show, onStatus]);

  if (!shown) return null;
  return (
    <GeoJSON key={shown.id} data={shown.data}
      style={(f) => ({ color: COLORS[(f!.properties as SegmentProps).quality], weight: 3, opacity: 0.8 })}
      onEachFeature={(f, layer) => {
        const line = layer as L.Polyline;
        line.on({
          click: () => onSelect(f.properties),
          mouseover: () => line.setStyle({ color: '#fff', weight: 6 }),
          mouseout: () => line.setStyle({ color: COLORS[(f.properties as SegmentProps).quality], weight: 3 }),
        });
      }} />
  );
}

export default function MapView(props: Props) {
  return (
    <MapContainer id="map" center={CENTERS.manhattan} zoom={MIN_ZOOM} preferCanvas>
      <TileLayer url="https://tile.openstreetmap.org/{z}/{x}/{y}.png" maxZoom={19}
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' />
      <Layer {...props} />
    </MapContainer>
  );
}
