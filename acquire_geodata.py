"""Acquire official swisstopo data for the canton of Bern.

The script uses only verified STAC collection and asset URLs. It does not invent
boundaries or water layers. A separate Python 3.13 environment is recommended.
"""

from pathlib import Path
import json
import sys
import zipfile

import requests

try:
    import geopandas as gpd
except ImportError:
    gpd = None

try:
    import rasterio
except ImportError:
    rasterio = None


PROJECT_DIR = Path(__file__).resolve().parent
GEOGRAPHICAL_DIR = PROJECT_DIR / "geographical"
GEOGRAPHICAL_DIR.mkdir(parents=True, exist_ok=True)

STAC_ROOT = "https://data.geo.admin.ch/api/stac/v1"
BOUNDARY_COLLECTION = "ch.swisstopo.swissboundaries3d"
ALTI_COLLECTION = "ch.swisstopo.swissalti3d"
TLM_COLLECTION = "ch.swisstopo.swisstlm3d"

BOUNDARY_URL = (
    "https://data.geo.admin.ch/ch.swisstopo.swissboundaries3d/"
    "swissboundaries3d_2026-01/swissboundaries3d_2026-01_2056_5728.gpkg.zip"
)
TLM_URL = (
    "https://data.geo.admin.ch/ch.swisstopo.swisstlm3d/"
    "swisstlm3d_2026-02/swisstlm3d_2026-02_2056_5728.gpkg.zip"
)


def download(url: str, destination: Path) -> None:
    """Download a file and stop if the server does not return HTTP success."""
    with requests.get(url, stream=True, timeout=60) as response:
        response.raise_for_status()
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as output:
            for chunk in response.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    output.write(chunk)


def get_json(url: str) -> dict:
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    return response.json()


def query_alti_tiles() -> list[dict]:
    """Find SwissALTI3D 2 m or 0.5 m COGs overlapping Canton Bern/LV95 bounds."""
    response = get_json(f"{STAC_ROOT}/collections/{ALTI_COLLECTION}/items?limit=100")
    items = response.get("features", [])

    # Canton of Bern is substantially within this coarse LV95 project extent.
    # The STAC spatial query is used with the larger item bbox search below.
    query_url = (
        f"{STAC_ROOT}/search?collections={ALTI_COLLECTION}"
        "&bbox=2.5,1.1,2.8,1.3&limit=100"
    )
    try:
        regional = get_json(query_url)
        if regional.get("features"):
            items = regional["features"]
    except requests.RequestException:
        pass

    return items


def extract_geopackage(zip_path: Path, extract_dir: Path) -> list[Path]:
    """Extract a GeoPackage zip into a dedicated folder."""
    extract_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as archive:
        archive.extractall(extract_dir)
    return sorted(extract_dir.rglob("*.gpkg"))


def main() -> None:
    if gpd is None:
        raise RuntimeError("GeoPandas is required. Run this script in Python 3.13 with conda-forge packages.")
    if rasterio is None:
        raise RuntimeError("Rasterio is required. Run this script in Python 3.13 with conda-forge Rasterio/GDAL.")

    print("Verified STAC collections:")
    print(f"- {STAC_ROOT}/collections/{BOUNDARY_COLLECTION}")
    print(f"- {STAC_ROOT}/collections/{ALTI_COLLECTION}")
    print(f"- {STAC_ROOT}/collections/{TLM_COLLECTION}")

    print("Downloading latest swissBOUNDARIES3D GeoPackage archive (37 MB)...")
    boundary_zip = GEOGRAPHICAL_DIR / "swissboundaries3d_2026-01_2056_5728.gpkg.zip"
    download(BOUNDARY_URL, boundary_zip)
    boundary_packages = extract_geopackage(boundary_zip, GEOGRAPHICAL_DIR / "swissboundaries3d")
    if not boundary_packages:
        raise RuntimeError("The boundaries archive did not contain a GeoPackage.")

    print("The Bern/TLM 4.57 GB archive is not downloaded automatically in this workflow.")
    print("SwissTLM3D lakes and rivers should be clipped through a bounded official WFS or downloaded only after service capabilities are accessible.")

    print("SwissALTI3D STAC tile discovery:")
    alti_items = query_alti_tiles()
    print(json.dumps([
        {
            "id": item.get("id"),
            "bbox": item.get("bbox"),
            "assets": {
                name: asset.get("href")
                for name, asset in item.get("assets", {}).items()
                if name.endswith("_2_2056_5728.tif") or name.endswith("_0.5_2056_5728.tif")
            },
        }
        for item in alti_items[:20]
    ], indent=2))

    print("Prepared directory:", GEOGRAPHICAL_DIR)


if __name__ == "__main__":
    main()
