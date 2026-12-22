# Geographical maps v3 — changes and limitations

## Elevation diagnosis

The prepared local 50 m raster is EPSG:2056 but contains valid elevation in only 0.072% of its cells, so it cannot provide complete canton-wide relief. V3 computes a local hillshade from its valid cells and saves `bern_hillshade_local_50m.tif`; for a complete visible background, it also requests the official swisstopo WMS layer `ch.swisstopo.swissalti3d-reliefschattierung` for the fixed Bern map extent. No thousands-tile download or elevation statistic is performed.

## Lakes and water representation

Lake fills are rendered from the official swisstopo WMS layer `ch.swisstopo.swisstlm3d-gewaessernetz`, selecting its pale-blue lake-surface fill pixels (19,440 pixels at the requested map resolution). Pixel checks within the three lake reference extents found fill pixels for Biel (5,885), Thun (7,325), and Brienz (4,516). These current mapped surfaces are used instead of the stored swissBATHY3D point-hull approximations. The packaged `geographical/bern_lakes.gpkg` remains bathymetric-derived and is not used as a modern shoreline boundary.

## River simplification

The original 26,785-feature BAFU river GPKG is preserved unchanged. V3 displays only Aare and gross-discharge features, simplified geometrically for this map scale. The WMS water layer is color-filtered to show lake fills only, so its dense minor river strokes are excluded.

## Overlapping archaeological coordinates

Phase | LV95X | LV95Y | Record count
--- | ---: | ---: | ---:
MBA | 2606040.0 | 1197900.0 | 2
LBA | 2593350.0 | 1224225.0 | 2
LBA | 2606040.0 | 1197900.0 | 2

No archaeological coordinates were changed or offset.

## Layout

All v3 maps use identical canton extent, labels, scale, legend position, symbology and 300 dpi export settings. Scale bar is lower left, legend lower right, and source attribution is below the plotting axes.

Sources: © swisstopo (swissBOUNDARIES3D 2026-01, swissALTI3D multidirectional relief WMS, swissTLM3D water-network WMS); © FOEN/BAFU (River Typology); archaeological dataset ‘Living between Lakes and Alps’, Canton of Bern.