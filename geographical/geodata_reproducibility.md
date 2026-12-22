# Geographical data reproducibility status

## Python environment

- Separate environment: `.venv-geodata`
- Python: 3.13.18
- Rasterio: 1.4.3
- GeoPandas: 1.0.1
- PyProj: 3.7.1
- CRS: EPSG:2056 / Swiss LV95

## Prepared official data

### Canton boundary

- Product: swissBOUNDARIES3D 2026-01
- STAC collection: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissboundaries3d
- Asset: https://data.geo.admin.ch/ch.swisstopo.swissboundaries3d/swissboundaries3d_2026-01/swissboundaries3d_2026-01_2056_5728.gpkg.zip
- Prepared file: `geographical/bern_boundary.gpkg`
- Verification: EPSG:2056, one dissolved canton feature, bounds from 2556240.841 to 2677745.365 East and 1130584.965 to 1243834.790 North.

### Elevation

- Product: swissALTI3D 2019 tiles intersecting the Canton of Bern
- STAC collection: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissalti3d
- Source resolution: 2 m
- Processing: official EPSG:2056 COG items queried, Bern-intersecting tiles merged, clipped to the official canton boundary, average-resampled to 50 m.
- Prepared file: `geographical/bern_elevation.tif`
- Verification: EPSG:2056, 50 m resolution, 2431 x 2265 pixels, valid elevation values were not used for elevation statistics.

### Rivers

- Product: BAFU River Typology
- Asset: https://data.geo.admin.ch/ch.bafu.typisierung-fliessgewaesser/typisierung-fliessgewaesser/typisierung-fliessgewaesser_2056.gpkg
- Prepared file: `geographical/bern_rivers.gpkg`
- Verification: EPSG:2056, 26785 clipped river features.

### Lakes

- Product: swissBATHY3D
- STAC collection: https://data.geo.admin.ch/api/stac/v1/collections/ch.swisstopo.swissbathy3d
- Downloaded official XYZ archives: Biel, Brienz, Neuchatel, Murten, and Thun.
- Archive location: `geographical/tmp/lakes/`
- A lake-surface GPKG was not created because the downloaded data are bathymetric lakebed samples, not a reliable surface polygon export. No invented lake boundary was added.

## Generated maps

All maps are 300 dpi, use the identical Canton Bern boundary extent and the existing EBA/MBA/LBA subset classifications:

- `outputs/geographical_maps/EBA_geographical_map.png`
- `outputs/geographical_maps/MBA_geographical_map.png`
- `outputs/geographical_maps/LBA_geographical_map.png`

No elevation statistics, buffer analysis, settlement-burial distance calculations or topographic inference were performed.
