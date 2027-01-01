-- PostgreSQL 16 + PostGIS schema. Safe to run more than once.
-- All geometry is EPSG:2263 (NY State Plane, US survey feet), so that lengths
-- and distances are in feet.
CREATE EXTENSION IF NOT EXISTS postgis;

-- One row per street block from the city's centerline file. geom stays NULL when
-- only the published tiles are loaded, because the tiles don't carry it.
CREATE TABLE IF NOT EXISTS centerline (
    physicalid  bigint PRIMARY KEY,
    street_name text NOT NULL,
    borough     text NOT NULL,
    direction   text NOT NULL,
    geom        geometry(LineString, 2263)
);
CREATE INDEX IF NOT EXISTS centerline_geom_idx ON centerline USING gist (geom);

CREATE INDEX IF NOT EXISTS centerline_name_idx ON centerline (street_name);

-- The three planimetric polygon layers.
CREATE TABLE IF NOT EXISTS roadbed  (id bigint PRIMARY KEY, geom geometry(Polygon, 2263) NOT NULL);
CREATE TABLE IF NOT EXISTS sidewalk (id bigint PRIMARY KEY, geom geometry(Polygon, 2263) NOT NULL);
CREATE TABLE IF NOT EXISTS median   (id bigint PRIMARY KEY, geom geometry(Polygon, 2263) NOT NULL);
CREATE INDEX IF NOT EXISTS roadbed_geom_idx  ON roadbed  USING gist (geom);
CREATE INDEX IF NOT EXISTS sidewalk_geom_idx ON sidewalk USING gist (geom);
CREATE INDEX IF NOT EXISTS median_geom_idx   ON median   USING gist (geom);

-- One row per 20-ft transect, split into one partition per borough. A query that
-- names a borough reads only that borough's table and index.
CREATE TABLE IF NOT EXISTS segment (
    segment_id   bigint NOT NULL,
    physicalid   bigint NOT NULL REFERENCES centerline,
    borough      text   NOT NULL,
    total_row_ft real   NOT NULL,
    roadbed_ft   real   NOT NULL,
    median_ft    real   NOT NULL,
    left_sw_ft   real   NOT NULL,
    right_sw_ft  real   NOT NULL,
    quality      text   NOT NULL CHECK (quality IN ('measured', 'assumed_sidewalk', 'no_edge')),
    geom         geometry(LineString, 2263) NOT NULL,
    PRIMARY KEY (borough, segment_id)
) PARTITION BY LIST (borough);
CREATE TABLE IF NOT EXISTS segment_manhattan     PARTITION OF segment FOR VALUES IN ('manhattan');
CREATE TABLE IF NOT EXISTS segment_bronx         PARTITION OF segment FOR VALUES IN ('bronx');
CREATE TABLE IF NOT EXISTS segment_brooklyn      PARTITION OF segment FOR VALUES IN ('brooklyn');
CREATE TABLE IF NOT EXISTS segment_queens        PARTITION OF segment FOR VALUES IN ('queens');
CREATE TABLE IF NOT EXISTS segment_staten_island PARTITION OF segment FOR VALUES IN ('staten_island');
CREATE INDEX IF NOT EXISTS segment_geom_idx ON segment USING gist (geom);
CREATE INDEX IF NOT EXISTS segment_physicalid_idx ON segment (physicalid);

-- One row per named street per borough, for the search box.
CREATE MATERIALIZED VIEW IF NOT EXISTS street AS
SELECT c.street_name, c.borough, count(*) AS segments,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY s.total_row_ft)
             FILTER (WHERE s.quality = 'measured')::numeric, 1) AS median_row_ft,
       ST_Transform(ST_SetSRID(ST_Extent(s.geom)::geometry, 2263), 4326) AS extent
FROM segment s JOIN centerline c USING (physicalid)
WHERE c.street_name <> ''
GROUP BY c.street_name, c.borough;
CREATE UNIQUE INDEX IF NOT EXISTS street_key ON street (borough, street_name);
