#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Convert the OSM extract of Kyoto Sangyo University (KSU) campus
(data/ksu_map/ksu_osm_raw.json) into WKT map files usable by The ONE
simulator's MapBasedMovement / WKTMapReader, mirroring the structure of
data/Helsinki/*.wkt (roads.wkt, main_roads.wkt, pedestrian_paths.wkt) plus
a POI file of named campus buildings.

Source data: OpenStreetMap (https://www.openstreetmap.org/copyright),
extracted via the official OSM API 0.6 /api/0.6/map endpoint for bbox
135.7530,35.0675,135.7625,35.0760 (KSU main "Kamiyama" campus, Kyoto).
(c) OpenStreetMap contributors, ODbL 1.0.

Projection: local equirectangular (tangent-plane) projection in meters,
centered on the bounding box's south-west corner, which keeps the whole
map in the positive quadrant close to (0,0) -- unlike the existing
data/ksu/*.wkt files, which reused Helsinki's raw coordinate *values*
(2.55e6 / 6.67e6) without reprojecting them, which is geographically
meaningless for Kyoto and is >1000x larger than the declared
MovementModel.worldSize = 2000,2000 in the earlier settings.
"""
import json
import math
import os

SRC = "/tmp/ksu_map/ksu_osm_raw.json"
OUT_DIR = "/tmp/ksu_map/out"

# Bounding box used for the OSM extraction (west, south, east, north)
BBOX = (135.7530, 35.0675, 135.7625, 35.0760)
LON0, LAT0 = BBOX[0], BBOX[1]  # projection origin: SW corner of bbox

# Meters-per-degree at this latitude (WGS84 ellipsoid, standard series
# expansion), evaluated at the bbox's mean latitude for good local
# accuracy across the whole campus extent (~1km, so the variation of
# these coefficients across the bbox is negligible, sub-mm).
LAT_MEAN = (BBOX[1] + BBOX[3]) / 2.0
_lat_rad = math.radians(LAT_MEAN)
M_PER_DEG_LAT = (111132.92 - 559.82 * math.cos(2 * _lat_rad)
                 + 1.175 * math.cos(4 * _lat_rad) - 0.0023 * math.cos(6 * _lat_rad))
M_PER_DEG_LON = (111412.84 * math.cos(_lat_rad) - 93.5 * math.cos(3 * _lat_rad)
                 + 0.118 * math.cos(5 * _lat_rad))


# Extra shift applied after the raw equirectangular projection, so that
# every coordinate (including ways that poke slightly outside BBOX, which
# the OSM API includes in full so ways aren't cut mid-segment) ends up
# comfortably inside [0, worldSize]. Computed in main() from the actual
# data, then applied by project(); starts at 0 so a first pass can measure
# the raw extent.
SHIFT_X = 0.0
SHIFT_Y = 0.0
MARGIN_M = 25.0  # keep geometry off the world edges


def project(lon, lat):
    x = (lon - LON0) * M_PER_DEG_LON + SHIFT_X
    y = (lat - LAT0) * M_PER_DEG_LAT + SHIFT_Y
    return x, y


def fmt(v):
    return f"{v:.3f}"


def linestring(coords_ll):
    pts = [project(lon, lat) for lon, lat in coords_ll]
    return "LINESTRING (" + ", ".join(f"{fmt(x)} {fmt(y)}" for x, y in pts) + ")"


def point(lon, lat):
    x, y = project(lon, lat)
    return f"POINT ({fmt(x)} {fmt(y)})"


# highway=* tag -> output file bucket, mirroring Helsinki's split
# (main_roads / roads / pedestrian_paths)
BUCKET_OF = {
    "primary": "main_roads",
    "tertiary": "main_roads",
    "unclassified": "main_roads",
    "residential": "roads",
    "service": "roads",
    "track": "roads",
    "footway": "pedestrian_paths",
    "path": "pedestrian_paths",
    "pedestrian": "pedestrian_paths",
    "steps": "pedestrian_paths",
    "cycleway": "pedestrian_paths",
    "bus_stop": None,  # not a routable way segment (point-like), skipped
}


def main():
    global SHIFT_X, SHIFT_Y
    os.makedirs(OUT_DIR, exist_ok=True)
    data = json.load(open(SRC, encoding="utf-8"))

    # --- Pass 1: project with SHIFT=0 to find the raw extent, including
    # the parts of boundary-crossing ways that fall outside BBOX. ---
    raw_min_x = raw_min_y = math.inf
    raw_max_x = raw_max_y = -math.inf
    for way in data["highwayWays"]:
        if BUCKET_OF.get(way["hw"]) is None or len(way["coords"]) < 2:
            continue
        for lon, lat in way["coords"]:
            x, y = project(lon, lat)
            raw_min_x, raw_max_x = min(raw_min_x, x), max(raw_max_x, x)
            raw_min_y, raw_max_y = min(raw_min_y, y), max(raw_max_y, y)
    for b in data["buildings"]:
        for lon, lat in b["coords"]:
            x, y = project(lon, lat)
            raw_min_x, raw_max_x = min(raw_min_x, x), max(raw_max_x, x)
            raw_min_y, raw_max_y = min(raw_min_y, y), max(raw_max_y, y)

    # Shift so the minimum sits MARGIN_M inside the world edge, keeping
    # every coordinate positive and off the boundary.
    SHIFT_X = -raw_min_x + MARGIN_M
    SHIFT_Y = -raw_min_y + MARGIN_M

    # --- Pass 2: real conversion, now with the normalizing shift applied ---
    buckets = {"main_roads": [], "roads": [], "pedestrian_paths": []}
    skipped = []
    min_x = min_y = math.inf
    max_x = max_y = -math.inf
    total_len_m = {"main_roads": 0.0, "roads": 0.0, "pedestrian_paths": 0.0}

    for way in data["highwayWays"]:
        hw = way["hw"]
        bucket = BUCKET_OF.get(hw)
        coords = way["coords"]
        if bucket is None or len(coords) < 2:
            skipped.append((way["id"], hw, len(coords)))
            continue
        wkt = linestring(coords)
        buckets[bucket].append(wkt)
        pts = [project(lon, lat) for lon, lat in coords]
        for x, y in pts:
            min_x, max_x = min(min_x, x), max(max_x, x)
            min_y, max_y = min(min_y, y), max(max_y, y)
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            total_len_m[bucket] += math.hypot(x2 - x1, y2 - y1)

    for name, lines in buckets.items():
        with open(os.path.join(OUT_DIR, f"{name}.wkt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    # Named campus buildings -> POI points (usable as
    # PointsOfInterest.poiFileN and/or MapBasedMovement stop points)
    poi_lines = []
    poi_index = []
    for b in data["buildings"]:
        coords = b["coords"]
        if not coords:
            continue
        # use centroid of the building footprint
        cx = sum(c[0] for c in coords) / len(coords)
        cy = sum(c[1] for c in coords) / len(coords)
        poi_lines.append(point(cx, cy))
        x, y = project(cx, cy)
        poi_index.append({"name": b["name"], "x": round(x, 2), "y": round(y, 2),
                           "lon": round(cx, 5), "lat": round(cy, 5)})

    with open(os.path.join(OUT_DIR, "buildings_poi.wkt"), "w", encoding="utf-8") as f:
        f.write("\n".join(poi_lines) + "\n")

    with open(os.path.join(OUT_DIR, "buildings_index.json"), "w", encoding="utf-8") as f:
        json.dump(sorted(poi_index, key=lambda r: r["name"]), f, ensure_ascii=False, indent=1)

    extent_w = max_x - min_x
    extent_h = max_y - min_y
    summary = {
        "origin_lonlat": [LON0, LAT0],
        "projection": "local equirectangular (meters), origin at bbox SW corner, "
                       "then shifted by [SHIFT_X, SHIFT_Y] so all coords are positive",
        "shift_m": [round(SHIFT_X, 2), round(SHIFT_Y, 2)],
        "m_per_deg_lon": round(M_PER_DEG_LON, 3),
        "m_per_deg_lat": round(M_PER_DEG_LAT, 3),
        "extent_meters": {"min_x": round(min_x, 2), "min_y": round(min_y, 2),
                           "max_x": round(max_x, 2), "max_y": round(max_y, 2),
                           "width": round(extent_w, 2), "height": round(extent_h, 2)},
        "suggested_worldSize": [math.ceil((max_x + MARGIN_M) / 50.0) * 50,
                                 math.ceil((max_y + MARGIN_M) / 50.0) * 50],
        "way_counts": {k: len(v) for k, v in buckets.items()},
        "total_length_m": {k: round(v, 1) for k, v in total_len_m.items()},
        "skipped_ways": skipped,
        "building_poi_count": len(poi_lines),
    }
    with open(os.path.join(OUT_DIR, "conversion_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
