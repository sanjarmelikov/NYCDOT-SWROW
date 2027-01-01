import type { Feature, FeatureCollection, LineString } from 'geojson';

export const BOROUGHS = {
  manhattan: 'Manhattan',
  brooklyn: 'Brooklyn',
  queens: 'Queens',
  bronx: 'Bronx',
  staten_island: 'Staten Island',
} as const;
export type Borough = keyof typeof BOROUGHS;

export type Quality = 'measured' | 'assumed_sidewalk' | 'no_edge';

export interface SegmentProps {
  segment_id: number;
  street_name: string;
  borough: Borough;
  direction: string;
  total_row_ft: number;
  roadbed_ft: number;
  median_ft: number;
  left_sw_ft: number;
  right_sw_ft: number;
  quality: Quality;
}
export type Segment = Feature<LineString, SegmentProps>;
export type Segments = FeatureCollection<LineString, SegmentProps> & { truncated?: boolean };

export interface Street {
  street_name: string;
  borough: Borough;
}
export interface Box { west: number; south: number; east: number; north: number }

/** Where the map gets its data: the REST API or the static tiles. */
export interface DataSource {
  inBox(box: Box, borough: Borough | null, signal: AbortSignal): Promise<Segments>;
  searchStreets(text: string, borough: Borough | null, signal: AbortSignal): Promise<Street[]>;
  onStreet(street: Street, signal: AbortSignal): Promise<Segments>;
}
