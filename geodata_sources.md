# Official geographic data sources and status

## STAC API

The official swisstopo STAC API is available at:

- https://data.geo.admin.ch/api/stac/v1/

Verified core collection URLs:

- swissBOUNDARIES3D: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissboundaries3d
- swissALTI3D: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissalti3d
- swissTLM3D: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swisstlm3d

## Verified boundary download

The latest boundary item identified in STAC is `swissboundaries3d_2026-01`.
Verified EPSG:2056 GeoPackage ZIP asset:

- https://data.geo.admin.ch/ch.swisstopo.swissboundaries3d/swissboundaries3d_2026-01/swissboundaries3d_2026-01_2056_5728.gpkg.zip
- HTTP status: 200
- Content length: approximately 35.6 MB
- Media type: `application/x.geopackage+zip`

## Verified SwissALTI3D tile assets

SwissALTI3D STAC items expose EPSG:2056 Cloud Optimized GeoTIFF assets at 0.5 m and 2 m resolutions. Examples:

- https://data.geo.admin.ch/ch.swisstopo.swissalti3d/swissalti3d_2019_2485-1109/swissalti3d_2019_2485-1109_2_2056_5728.tif
- https://data.geo.admin.ch/ch.swisstopo.swissalti3d/swissalti3d_2019_2485-1109/swissalti3d_2019_2485-1109_0.5_2056_5728.tif

The acquisition script queries STAC by the Bern region instead of assuming one tile. Only relevant 2 m tiles should be downloaded for later resampling to 50 m. The Canton of Bern SWISSALT merged raster landing page was also reachable:

- https://www.agi.dij.be.ch/de/start/geoportal/geodaten/geodaten-zum-download/geoprodukte-zum-download.html

No exact direct raster URL was exposed in the page HTML, so it was not guessed or fabricated.

## SwissTLM3D status

The latest TLM3D item identified in STAC is `swisstlm3d_2026-02`. Its only whole-product vector assets are large national archives. The EPSG:2056 GeoPackage asset is approximately 4.57 GB:

- https://data.geo.admin.ch/ch.swisstopo.swisstlm3d/swisstlm3d_2026-02/swisstlm3d_2026-02_2056_5728.gpkg.zip

This project does not download that national archive automatically. Lakes and rivers should come from bounded official WFS queries or a separately extracted canton/region subset.

## Required prepared outputs

- `geographical/bern_boundary.gpkg`
- `geographical/bern_elevation.tif`
- `geographical/bern_lakes.gpkg`
- `geographical/bern_rivers.gpkg`

All prepared vector and raster layers must be EPSG:2056.

## Python environment

The existing project environment is Python 3.14 and cannot install Rasterio from a prebuilt wheel on this system.
The isolated environment command is:

```bash
/opt/anaconda3/bin/conda create -p .venv-geodata python=3.13 rasterio geopandas pandas matplotlib pyproj shapely requests -c conda-forge -y
```

The Conda environment solver was started but did not finish in this workspace. No existing environment was modified or uninstalled.
