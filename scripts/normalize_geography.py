#!/usr/bin/env python3
"""
Normalizes Chicago official boundary datasets into shared/geography/ assets.
Preserves full coordinate precision, rings, and holes.
Vendors only allowlisted public fields and content-derived stable versions.
"""

import hashlib
import json
import os
import sys

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
POLICE_BOUNDARIES = os.path.join(PROJECT_ROOT, "data", "geo-police-boundaries-_ixmdntg", "boundaries.json")
POLICE_METADATA = os.path.join(PROJECT_ROOT, "data", "geo-police-metadata-n4s95wu7", "metadata.json")
COMMUNITY_BOUNDARIES = os.path.join(PROJECT_ROOT, "data", "geo-community-boundaries-z93cupno", "boundaries.json")
COMMUNITY_METADATA = os.path.join(PROJECT_ROOT, "data", "geo-community-metadata-o30qobgc", "metadata.json")

OUT_DIR = os.path.join(PROJECT_ROOT, "shared", "geography")

# snapshotDate is when the public response was acquired (Chicago calendar date);
# geometryUpdatedAt is the publisher's rowsUpdatedAt. They are never interchangeable.
# Police dist_num 31 (dist_label 31ST) has three source polygons; they are merged,
# never dropped, and are NOT interpreted (no airport or other meaning is asserted).


def compute_bbox(coordinates):
    """Computes [west, south, east, north] from MultiPolygon coordinates."""
    min_lon = float("inf")
    min_lat = float("inf")
    max_lon = float("-inf")
    max_lat = float("-inf")

    for poly in coordinates:
        for ring in poly:
            for lon, lat in ring:
                if lon < min_lon:
                    min_lon = lon
                if lon > max_lon:
                    max_lon = lon
                if lat < min_lat:
                    min_lat = lat
                if lat > max_lat:
                    max_lat = lat

    return [min_lon, min_lat, max_lon, max_lat]


def build_police_catalog():
    with open(POLICE_BOUNDARIES, "r", encoding="utf-8") as f:
        raw_boundaries = json.load(f)

    # Group features by dist_num
    by_num = {}
    for feat in raw_boundaries["features"]:
        dist_num = str(feat["properties"]["dist_num"]).strip()
        dist_label = str(feat["properties"]["dist_label"]).strip()
        coords = feat["geometry"]["coordinates"]
        if dist_num not in by_num:
            by_num[dist_num] = {
                "dist_num": dist_num,
                "dist_label": dist_label,
                "polys": [],
            }
        by_num[dist_num]["polys"].extend(coords)

    # Sort numerically: 1..25, 31
    sorted_keys = sorted(by_num.keys(), key=lambda x: int(x))
    features = []
    for dist_num in sorted_keys:
        item = by_num[dist_num]
        if dist_num == "31":
            name = "Source area 31"
            source_label = item["dist_label"]  # '31ST'
        else:
            name = f"District {dist_num}"
            source_label = item["dist_label"]  # e.g. '1ST'

        coords = item["polys"]
        bbox = compute_bbox(coords)
        features.append({
            "id": dist_num,
            "name": name,
            "sourceLabel": source_label,
            "bbox": bbox,
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": coords,
            },
        })

    # Catalog without version for stable hash
    payload = {
        "scheme": "police",
        "snapshotDate": "2026-10-11",
        "geometryUpdatedAt": "2013-02-13T05:50:39Z",
        "source": {
            "name": "PoliceDistrictDec2012",
            "url": "https://data.cityofchicago.org/Public-Safety/Boundaries-Police-Districts-current-/fthy-xz3r",
            "dataUrl": "https://data.cityofchicago.org/resource/24zt-jpfn.geojson?$limit=100",
            "attribution": "City of Chicago",
            "note": "Current police district boundaries (portal fthy-xz3r, underlying dataset 24zt-jpfn); the publisher states they are updated as boundaries are revised and implemented. Publisher geometry update 2013-02-13; snapshotDate is the acquisition date, not a boundary revision. 22 numbered districts plus Source area 31, merged from three original 31ST source components whose administrative meaning is not verified (not a numbered district).",
        },
        "features": features,
    }

    # Derive stable version from canonical JSON of features
    feature_bytes = json.dumps(features, sort_keys=True, separators=(",", ":")).encode("utf-8")
    version = hashlib.sha256(feature_bytes).hexdigest()[:16]

    return {
        "scheme": payload["scheme"],
        "version": version,
        "snapshotDate": payload["snapshotDate"],
        "geometryUpdatedAt": payload["geometryUpdatedAt"],
        "source": payload["source"],
        "features": payload["features"],
    }


def build_community_catalog():
    with open(COMMUNITY_BOUNDARIES, "r", encoding="utf-8") as f:
        raw_boundaries = json.load(f)

    # Sort features by area_numbe numeric
    sorted_features = sorted(
        raw_boundaries["features"],
        key=lambda x: int(x["properties"]["area_numbe"]),
    )

    features = []
    for feat in sorted_features:
        area_num = str(feat["properties"]["area_numbe"]).strip()
        comm_name = str(feat["properties"]["community"]).strip()
        coords = feat["geometry"]["coordinates"]
        bbox = compute_bbox(coords)
        features.append({
            "id": area_num,
            "name": comm_name,
            "sourceLabel": comm_name,
            "bbox": bbox,
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": coords,
            },
        })

    payload = {
        "scheme": "community",
        "snapshotDate": "2026-10-11",
        "geometryUpdatedAt": "2025-04-22T23:06:37Z",
        "source": {
            "name": "Boundaries - Community Areas",
            "url": "https://data.cityofchicago.org/Facilities-Geographic-Boundaries/Boundaries-Community-Areas-current-/igwz-8jzy",
            "dataUrl": "https://data.cityofchicago.org/resource/igwz-8jzy.geojson?$limit=100",
            "attribution": "City of Chicago",
            "note": "Community area boundaries in Chicago (77 stable planning and statistical areas, not electoral wards). Publisher geometry update 2025-04-22; snapshotDate is the acquisition date, not a boundary revision.",
        },
        "features": features,
    }

    feature_bytes = json.dumps(features, sort_keys=True, separators=(",", ":")).encode("utf-8")
    version = hashlib.sha256(feature_bytes).hexdigest()[:16]

    return {
        "scheme": payload["scheme"],
        "version": version,
        "snapshotDate": payload["snapshotDate"],
        "geometryUpdatedAt": payload["geometryUpdatedAt"],
        "source": payload["source"],
        "features": payload["features"],
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)

    police = build_police_catalog()
    police_path = os.path.join(OUT_DIR, "police.json")
    with open(police_path, "w", encoding="utf-8") as f:
        json.dump(police, f, separators=(",", ":"))
    print(f"Wrote police catalog to {police_path}: {len(police['features'])} features, version {police['version']}")

    community = build_community_catalog()
    community_path = os.path.join(OUT_DIR, "community.json")
    with open(community_path, "w", encoding="utf-8") as f:
        json.dump(community, f, separators=(",", ":"))
    print(f"Wrote community catalog to {community_path}: {len(community['features'])} features, version {community['version']}")


if __name__ == "__main__":
    main()
