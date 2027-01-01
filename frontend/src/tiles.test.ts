import { expect, test, vi } from 'vitest';
import { inferQuality, matchStreets, tileKeys, tileSource } from './tiles';
import type { SegmentProps } from './types';

const props = (over: Partial<SegmentProps>) => ({
  segment_id: 1, street_name: 'A ST', borough: 'queens', direction: 'TW', total_row_ft: 60,
  roadbed_ft: 30, median_ft: 0, left_sw_ft: 12, right_sw_ft: 12, ...over }) as SegmentProps;
const feet = (ft: number) => [[-73.9, 40.7], [-73.9, 40.7 + ft / 364_567]];

test('a viewport covers every tile it touches', () => {
  expect(tileKeys({ west: -73.995, east: -73.981, south: 40.751, north: 40.765 }).sort())
    .toEqual(['-7399_4075', '-7399_4076', '-7400_4075', '-7400_4076']);
});

test('quality', () => {
  expect(inferQuality(props({}), feet(54))).toBe('measured');
  expect(inferQuality(props({ left_sw_ft: 15 }), feet(90))).toBe('assumed_sidewalk');
  expect(inferQuality(props({ left_sw_ft: 15, right_sw_ft: 15, roadbed_ft: 120 }), feet(120))).toBe('no_edge');
});

test('street search ignores case', () => {
  const index = { broadway: ['1_1'], 'w 192 st': ['1_2'] };
  expect(matchStreets(index, 'bronx', ' Broad ')).toEqual([{ street_name: 'BROADWAY', borough: 'bronx' }]);
});

test('only tiles that exist are requested, and Staten Island uses its folder name', async () => {
  const urls: string[] = [];
  vi.stubGlobal('fetch', async (url: string) => {
    urls.push(url);
    return Response.json(url.endsWith('index.json') ? { 'a st': ['-7411_4060'] } : { features: [] });
  });
  const box = { west: -74.115, east: -74.095, south: 40.601, north: 40.609 };
  await tileSource().inBox(box, 'staten_island', new AbortController().signal);
  expect(urls).toEqual(['data/tiles/staten_island/street_index.json',
    'data/tiles/staten_island/-7411_4060.geojson']);
});
