"""Prepare the Bern boundary and 50 m SwissALTI3D raster from verified official STAC assets.

The elevation workflow reads SwissALTI3D Cloud Optimized GeoTIFF tiles remotely,
merges only the items intersecting the Bern polygon, clips to that polygon, and
resamples to 50 m EPSG:2056. It does not download the 4.57 GB SwissTLM3D archive.
"""

from pathlib import Path
import json

import geopandas as gpd
import numpy as np
import rasterio
import requests
from rasterio.merge import merge
from rasterio.mask import mask
from rasterio.warp import reproject, Resampling
from rasterio.transform import from_origin
from shapely.geometry import box

PROJECT = Path(__file__).resolve().parent
GEODATA = PROJECT / "geographical"
TMP = GEODATA / "tmp"
GEODATA.mkdir(parents=True, exist_ok=True)
TMP.mkdir(parents=True, exist_ok=True)

STAC_COLLECTION = "https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissalti3d/items"


def bern_boundary() -> gpd.GeoDataFrame:
    path = GEODATA / "bern_boundary.gpkg"
    if not path.exists():
        raise FileNotFoundError("Run the boundary preparation step first: geographical/bern_boundary.gpkg")
    boundary = gpd.read_file(path)
    if boundary.crs is None or boundary.to_crs(2056).crs.to_epsg() != 2056:
        raise ValueError("Bern boundary must be EPSG:2056")
    return boundary.to_crs(2056)


def get_alti_items(bern: gpd.GeoDataFrame) -> list[dict]:
    """Get 2019 SwissALTI3D items intersecting the Bern boundary."""
    bb = bern.to_crs(4326).total_bounds
    url = STAC_COLLECTION
    params = {"bbox": f"{bb[0]},{bb[1]},{bb[2]},{bb[3]}", "limit": 100}
    features = []

    while url:
        response = requests.get(url, params=params if params else None, timeout=120)
        response.raise_for_status()
        payload = response.json()
        features.extend(payload.get("features", []))
        params = None
        next_links = [link.get("href") for link in payload.get("links", []) if link.get("rel") == "next"]
        url = next_links[0] if next_links else None

    bern_wgs84 = bern.to_crs(4326).geometry.iloc[0]
    selected = []
    for item in features:
        if "_2019_" not in item["id"]:
            continue
        lon1, lat1, lon2, lat2 = item["bbox"]
        if not bern_wgs84.intersects(box(lon1, lat1, lon2, lat2)):
            continue
        for name, asset in item.get("assets", {}).items():
            if name.endswith("_2_2056_5728.tif"):
                selected.append({"id": item["id"], "bbox": item["bbox"], "url": asset["href"]})
                break

    unique = {item["id"]: item for item in selected}
    manifest = list(unique.values())
    (TMP / "alti_tiles_2019_bern_verified.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def test_remote_cogs(items: list[dict]) -> list[dict]:
    """Verify a few COGs and return items that open as EPSG:2056 Rasterio datasets."""
    valid = []
    for item in items:
        try:
            with rasterio.open("/vsicurl/" + item["url"]) as source:
                if source.crs and source.crs.to_epsg() == 2056:
                    valid.append(item)
                    if len(valid) >= 20:
                        break
        except Exception:
            continue
    if not valid:
        raise RuntimeError("No SwissALTI3D COGs could be opened remotely")
    return valid


def main() -> None:
    bern = bern_boundary()
    items = get_alti_items(bern)
    print("Intersecting 2019 2 m tiles:", len(items))

    valid = test_remote_cogs(items)
    print("Verified EPSG:2056 remote COGs:", len(valid))

    # Build a small remote merge using verified tiles. Rasterio reads only needed COG windows.
    sources = []
    try:
        for item in valid:
            sources.append(rasterio.open("/vsicurl/" + item["url"]))
        mosaic, transform = merge(sources)

        profile = sources[0].profile.copy()
        profile.update(
            driver="GTiff",
            height=mosaic.shape[1],
            width=mosaic.shape[2],
            count=1,
            dtype="float32",
            transform=transform,
            crs="EPSG:2056",
            nodata=-9999,
        )

        raw = TMP / "alti_test_merged.tif"
        with rasterio.open(raw, "w", **profile) as destination:
            if mosaic.ndim == 4:
                mosaic = mosaic[:, 0, :, :]
            if mosaic.shape[0] != 1:
                mosaic = mosaic[:1, :, :]
            destination.write(mosaic.astype("float32"))

        with rasterio.open(raw) as source:
            boundary_geometry = [bern.geometry.iloc[0]]
            clipped, clip_transform = mask(source, boundary_geometry, crop=True, nodata=-9999)

            minx, miny, maxx, maxy = bern.total_bounds
            width = int(np.ceil((maxx - minx) / 50.0))
            height = int(np.ceil((maxy - miny) / 50.0))
            dst_transform = from_origin(minx, maxy, 50.0, 50.0)

            output = GEODATA / "bern_elevation.tif"
            profile = {
                "driver": "GTiff",
                "height": height,
                "width": width,
                "count": 1,
                "dtype": "float32",
                "crs": "EPSG:2056",
                "transform": dst_transform,
                "nodata": -9999,
            }
            with rasterio.open(output, "w", **profile) as destination:
                reproject(
                    source=clipped,
                    destination=rasterio.band(destination, 1),
                    src_transform=clip_transform,
                    src_crs="EPSG:2056",
                    dst_transform=dst_transform,
                    dst_crs="EPSG:2056",
                    src_nodata=-9999,
                    dst_nodata=-9999,
                    resampling=Resampling.average,
                )

        with rasterio.open(output) as result:
            print("Created:", output)
            print("CRS:", result.crs)
            print("Resolution:", result.res)
            print("Size:", result.width, "x", result.height)
            print("Bounds:", result.bounds)
    finally:
        for source in sources:
            source.close()


if __name__ == "__main__":
    main()
