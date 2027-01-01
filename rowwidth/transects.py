"""Right-of-way (ROW) width measurement by perpendicular transects.

Every INTERVAL_FT along a street centerline we draw a line at 90 degrees to the
street (a transect) and ask how many feet of it lie on roadbed, median and
sidewalk. All coordinates are EPSG:2263, whose unit is the US survey foot, so
lengths come out directly in feet.

Each transect is two "arms" that start at the centerline and point outwards.
Once a polygon has been intersected with an arm, only the distances at which
the arm enters and leaves it matter, so the 2-D problem becomes 1-D interval
arithmetic. That lets NumPy and Shapely 2 handle whole batches of arms at once
instead of looping over transects in Python.
"""
from dataclasses import dataclass

import numpy as np
import shapely

INTERVAL_FT = 20.0
HALF_TRANSECT_FT = 60.0      # how far each arm reaches from the centerline
ENDPOINT_BUFFER_FT = 15.0    # skip points this close to the end of a centerline
DEFAULT_SIDEWALK_FT = 15.0   # assumed when an arm meets no sidewalk polygon
TANGENT_STEP_FT = 0.5
EDGE_TOLERANCE_FT = 0.5
MAX_VERTICES = 256

MEASURED = "measured"                  # a sidewalk was found on both sides
ASSUMED_SIDEWALK = "assumed_sidewalk"  # at least one side uses the default
NO_EDGE = "no_edge"                    # roadway runs past the arm's tip, so the width
                                       # is unreliable (often an intersection)


@dataclass
class Intervals:
    """Pieces [start, end] along arms, in feet from the centerline."""
    arm: np.ndarray
    start: np.ndarray
    end: np.ndarray

    def clip(self, limit):
        """Drop whatever lies beyond limit[arm]."""
        end = np.minimum(self.end, limit[self.arm])
        keep = end > self.start
        return Intervals(self.arm[keep], self.start[keep], end[keep])

    def __add__(self, other):
        return Intervals(*(np.concatenate(pair) for pair in (
            (self.arm, other.arm), (self.start, other.start), (self.end, other.end))))

    def covered(self, n_arms):
        """Feet covered on each arm, counting overlapping pieces once."""
        if not len(self.arm):
            return np.zeros(n_arms)
        order = np.lexsort((self.start, self.arm))
        arm, start, end = self.arm[order], self.start[order], self.end[order]
        # Give every arm its own stretch of number line, so that one running
        # maximum works for all arms at once.
        offset = arm * (self.end.max() + 1.0)
        start, end = start + offset, end + offset
        reached = np.maximum.accumulate(end)
        previous = np.concatenate(([-np.inf], reached[:-1]))
        new = np.maximum(0.0, end - np.maximum(start, previous))
        return np.bincount(arm, weights=new, minlength=n_arms)

    def furthest(self, n_arms):
        """Greatest end on each arm; 0 where an arm has no pieces."""
        out = np.zeros(n_arms)
        np.maximum.at(out, self.arm, self.end)
        return out


def subdivide(polygons, max_vertices=MAX_VERTICES):
    """Cut polygons in half until none has more than max_vertices.

    One sidewalk polygon in the city data has over 30,000 vertices, and all of
    them would be read for every arm that comes near it. Cutting is safe because
    the pieces of an arm are merged again in Intervals.covered.
    """
    done = []
    while len(polygons):
        large = shapely.get_num_coordinates(polygons) > max_vertices
        done.append(polygons[~large])
        polygons = polygons[large]
        x0, y0, x1, y1 = shapely.bounds(polygons).reshape(-1, 4).T
        wide = x1 - x0 > y1 - y0
        xm, ym = np.where(wide, (x0 + x1) / 2, x1), np.where(wide, y1, (y0 + y1) / 2)
        first = shapely.box(x0, y0, xm, ym)
        second = shapely.box(np.where(wide, xm, x0), np.where(wide, y0, ym), x1, y1)
        halves = np.concatenate((shapely.intersection(polygons, first),
                                 shapely.intersection(polygons, second)))
        parts = shapely.get_parts(halves)
        polygons = parts[shapely.get_type_id(parts) == 3]
    return np.concatenate(done) if done else polygons


class Layer:
    """Polygons plus a spatial index (an R-tree)."""

    def __init__(self, polygons):
        self.polygons = subdivide(np.asarray(polygons, dtype=object))
        self.tree = shapely.STRtree(self.polygons)

    def crossings(self, arms, centers):
        if not len(self.polygons):
            empty = np.array([])
            return Intervals(empty.astype(int), empty, empty)
        arm_idx, poly_idx = self.tree.query(arms, predicate="intersects")
        pieces = shapely.intersection(arms[arm_idx], self.polygons[poly_idx])
        parts, source = shapely.get_parts(pieces, return_index=True)
        is_line = shapely.get_type_id(parts) == 1  # a tangent touch gives a point
        parts, arm_idx = parts[is_line], arm_idx[source[is_line]]
        origin = centers[arm_idx]
        a = shapely.distance(shapely.get_point(parts, 0), origin)
        b = shapely.distance(shapely.get_point(parts, -1), origin)
        return Intervals(arm_idx, np.minimum(a, b), np.maximum(a, b))


def sample_points(lines, interval=INTERVAL_FT, buffer=ENDPOINT_BUFFER_FT):
    """Return (line index, distance along that line) for every transect."""
    length = shapely.length(lines)
    usable = np.where(length >= interval, length - 2 * buffer, -1.0)
    counts = np.where(usable >= 0, np.floor(usable / interval) + 1, 0).astype(int)
    line_idx = np.repeat(np.arange(len(lines)), counts)
    first = np.repeat(np.cumsum(counts) - counts, counts)
    return line_idx, buffer + (np.arange(len(line_idx)) - first) * interval


def measure(lines, against_traffic, line_idx, dist, roadbed, sidewalk, median,
            half_len=HALF_TRANSECT_FT):
    """Measure one transect per (line_idx, dist) pair.

    against_traffic[i] is True when traffic on line i runs against the direction
    in which the line was drawn (trafdir "TF"); left and right are then swapped.
    Returns a dict of equal-length arrays.
    """
    n = len(line_idx)
    line = lines[line_idx]
    ahead = np.minimum(dist + TANGENT_STEP_FT, shapely.length(line))
    p1 = shapely.get_coordinates(shapely.line_interpolate_point(line, ahead - TANGENT_STEP_FT))
    p2 = shapely.get_coordinates(shapely.line_interpolate_point(line, ahead))
    tangent = p2 - p1
    norm = np.hypot(tangent[:, 0], tangent[:, 1])
    norm[norm == 0] = 1.0
    left_unit = np.column_stack((-tangent[:, 1], tangent[:, 0])) / norm[:, None]

    # Arms 0..n-1 point left and arms n..2n-1 point right.
    center = shapely.get_coordinates(shapely.line_interpolate_point(line, dist))
    origin = np.concatenate((center, center))
    unit = np.concatenate((left_unit, -left_unit))
    arms = shapely.linestrings(np.stack((origin, origin + unit * half_len), axis=1))
    centers = shapely.points(origin)

    walk = sidewalk.crossings(arms, centers)
    road = roadbed.crossings(arms, centers)
    med = median.crossings(arms, centers)

    # The outer edge of the outermost sidewalk is the edge of the right-of-way.
    edge = walk.furthest(2 * n)
    found = edge > 0
    limit = np.where(found, edge, half_len)
    road, med = road.clip(limit), med.clip(limit)

    # Polygons in different layers can overlap. Count each foot once, as sidewalk
    # first, then median, then roadbed.
    walk_only = walk.covered(2 * n)
    walk_and_median = (walk + med).covered(2 * n)
    walk_ft = np.where(found, walk_only, DEFAULT_SIDEWALK_FT)
    median_ft = walk_and_median - walk_only
    roadbed_ft = (walk + med + road).covered(2 * n) - walk_and_median
    open_end = ~found & (road.furthest(2 * n) >= half_len - EDGE_TOLERANCE_FT)

    swap = against_traffic[line_idx]

    def side(values):
        """Split per-arm values into driver's left and driver's right."""
        a, b = values[:n], values[n:]
        return np.where(swap, b, a), np.where(swap, a, b)

    left_sw, right_sw = side(walk_ft)
    left_found, right_found = side(found)
    quality = np.full(n, MEASURED, dtype=object)
    quality[~(left_found & right_found)] = ASSUMED_SIDEWALK
    quality[open_end[:n] | open_end[n:]] = NO_EDGE

    parts = {
        "roadbed_ft": roadbed_ft[:n] + roadbed_ft[n:],
        "median_ft": median_ft[:n] + median_ft[n:],
        "left_sw_ft": left_sw,
        "right_sw_ft": right_sw,
    }
    tips = origin + unit * limit[:, None]
    return {
        "total_row_ft": sum(parts.values()),
        **parts,
        "left_sw_assumed": ~left_found,
        "right_sw_assumed": ~right_found,
        "quality": quality,
        "geometry": shapely.linestrings(np.stack((tips[:n], tips[n:]), axis=1)),
    }
