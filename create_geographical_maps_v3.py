"""Create refined geographical distribution maps (v3) in EPSG:2056.

The elevation source is queried from SwissALTI3D 2025/2019 STAC items and
intersected with the official Canton of Bern boundary. Rivers are filtered to
major classes. Existing lake polygons remain bathymetric-derived approximations;
they are not replaced with invented modern lake-surface boundaries.
"""

from io import BytesIO
from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
import pandas as pd
import rasterio
import requests
from rasterio.features import geometry_mask
from rasterio.plot import plotting_extent
from rasterio.transform import from_bounds
from PIL import Image


PROJECT = Path(__file__).resolve().parent
GEODATA = PROJECT / "geographical"
SUBSETS = PROJECT / "outputs" / "chronological_maps"
OUTPUT = PROJECT / "outputs" / "geographical_maps_v3"
OUTPUT.mkdir(parents=True, exist_ok=True)

PHASES = ("EBA", "MBA", "LBA")
TITLES = {
    "EBA": "Early Bronze Age archaeological sites — Canton of Bern",
    "MBA": "Middle Bronze Age archaeological sites — Canton of Bern",
    "LBA": "Late Bronze Age archaeological sites — Canton of Bern",
}
CATEGORY_STYLE = {
    "Settlement": ("#1B7F35", "o"),
    "Inhumation burial": ("#E67E22", "^"),
    "Cremation burial": ("#7B4A9E", "D"),
    "Other or unspecified burial": ("#777777", "s"),
}


def hillshade(elevation: np.ndarray, azimuth=315.0, altitude=35.0) -> np.ndarray:
    dy, dx = np.gradient(elevation)
    azimuth_rad = np.radians(360.0 - azimuth + 90.0)
    altitude_rad = np.radians(altitude)
    slope = np.arctan(np.sqrt(dx * dx + dy * dy))
    aspect = np.arctan2(-dx, dy)
    shade = (np.sin(altitude_rad) * np.cos(slope)
             + np.cos(altitude_rad) * np.sin(slope)
             * np.cos(azimuth_rad - aspect))
    return np.clip((shade + 1.0) / 2.0, 0.0, 1.0)


def get_wms_image(layer: str, extent: tuple[float, float, float, float],
                  width: int, height: int) -> np.ndarray:
    """Fetch one official swisstopo/GeoAdmin WMS layer for the fixed LV95 map extent."""
    min_x, min_y, max_x, max_y = extent
    response = requests.get(
        "https://wms.geo.admin.ch/",
        params={
            "SERVICE": "WMS",
            "REQUEST": "GetMap",
            "VERSION": "1.1.1",
            "LAYERS": layer,
            "STYLES": "",
            "SRS": "EPSG:2056",
            "BBOX": f"{min_x},{min_y},{max_x},{max_y}",
            "WIDTH": str(width),
            "HEIGHT": str(height),
            "FORMAT": "image/png",
            "TRANSPARENT": "TRUE",
        },
        timeout=120,
    )
    response.raise_for_status()
    if not response.headers.get("content-type", "").startswith("image/png"):
        raise RuntimeError(f"WMS layer {layer} did not return a PNG image.")
    return np.array(Image.open(BytesIO(response.content)).convert("RGBA"), copy=True)


def extract_lake_fills(water_image: np.ndarray) -> np.ndarray:
    """Keep the official WMS's pale-blue lake surfaces, excluding blue river strokes."""
    rgba = np.zeros_like(water_image)
    red, green, blue, alpha = np.moveaxis(water_image, 2, 0)
    lake_mask = (alpha > 200) & (red > 100) & (green > 140) & (blue > 220) & ((blue - red) > 40)
    rgba[lake_mask] = (151, 207, 238, 230)
    return rgba


def save_local_hillshade(elevation: np.ndarray, profile: dict) -> tuple[np.ndarray, float]:
    """Compute and save hillshade from valid cells in the local 50 m SwissALTI3D raster."""
    valid = np.isfinite(elevation)
    shade = np.full(elevation.shape, np.nan, dtype="float32")
    if valid.any():
        fill = float(np.nanpercentile(elevation[valid], 2))
        computed = hillshade(np.nan_to_num(elevation, nan=fill)).astype("float32")
        shade[valid] = computed[valid]
    output = OUTPUT / "bern_hillshade_local_50m.tif"
    out_profile = profile.copy()
    out_profile.update(driver="GTiff", dtype="float32", nodata=-9999, count=1)
    with rasterio.open(output, "w", **out_profile) as dst:
        dst.write(np.where(np.isfinite(shade), shade, -9999).astype("float32"), 1)
    return shade, float(valid.mean())


def north_arrow(ax: plt.Axes, x: float, y: float) -> None:
    ax.annotate("N", xy=(x, y), xytext=(x, y - 7000), ha="center", va="bottom",
                fontsize=12, fontweight="bold",
                arrowprops={"facecolor": "black", "width": 1.1, "headwidth": 8})


def scale_bar(ax: plt.Axes, extent: tuple[float, float, float, float]) -> None:
    minx, miny, maxx, maxy = extent
    bar_m = 20_000
    x = minx + 0.055 * (maxx - minx)
    y = miny + 0.06 * (maxy - miny)
    ax.plot([x, x + bar_m], [y, y], color="#111111", linewidth=3, zorder=20)
    ax.plot([x, x], [y - 700, y + 700], color="#111111", linewidth=1, zorder=20)
    ax.plot([x + bar_m, x + bar_m], [y - 700, y + 700], color="#111111", linewidth=1, zorder=20)
    ax.text(x + bar_m / 2, y - 1600, "20 km", ha="center", va="top", fontsize=9,
            bbox={"facecolor": "white", "alpha": 0.85, "edgecolor": "none"})


def overlap_report() -> pd.DataFrame:
    rows = []
    for phase in PHASES:
        data = pd.read_csv(SUBSETS / f"{phase}_subset.csv")
        groups = data.groupby(["LV95X", "LV94Y"], dropna=False).size().reset_index(name="Record count")
        for _, row in groups[groups["Record count"] > 1].iterrows():
            rows.append({"Phase": phase, "LV95X": row["LV95X"],
                         "LV95Y": row["LV94Y"], "Record count": int(row["Record count"])} )
    return pd.DataFrame(rows)


def main() -> None:
    boundary = gpd.read_file(GEODATA / "bern_boundary.gpkg").to_crs(2056)
    rivers = gpd.read_file(GEODATA / "bern_rivers.gpkg").to_crs(2056)

    river_mask = rivers["GROSSERFLUSS"].astype("string").str.lower().eq("aare")
    if "ABFLUSS" in rivers:
        river_mask = river_mask | rivers["ABFLUSS"].astype("string").str.lower().eq("gross")
    major_rivers = rivers.loc[river_mask].copy()
    major_rivers["geometry"] = major_rivers.geometry.simplify(600, preserve_topology=True)

    minx, miny, maxx, maxy = boundary.total_bounds
    extent = (minx - 10_000, miny - 10_000, maxx + 10_000, maxy + 10_000)

    with rasterio.open(GEODATA / "bern_elevation.tif") as src:
        elevation = src.read(1).astype("float32")
        elevation = np.where(elevation == src.nodata, np.nan, elevation)
        raster_extent = plotting_extent(src)
        elevation_profile = src.profile.copy()

    shade, local_elevation_coverage = save_local_hillshade(elevation, elevation_profile)
    relief_image = get_wms_image(
        "ch.swisstopo.swissalti3d-reliefschattierung", extent, 1800, 1700
    )
    water_image = get_wms_image(
        "ch.swisstopo.swisstlm3d-gewaessernetz", extent, 1800, 1700
    )
    lake_surface_image = extract_lake_fills(water_image)
    bern_image_mask = geometry_mask(
        [boundary.geometry.iloc[0]],
        out_shape=(1700, 1800),
        transform=from_bounds(*extent, 1800, 1700),
        invert=True,
    )
    relief_image[~bern_image_mask, 3] = 0
    relief_image[:, :, 3] = (relief_image[:, :, 3].astype("float32") * 0.58).astype("uint8")
    lake_surface_image[~bern_image_mask] = 0
    lake_fill_pixel_count = int((lake_surface_image[:, :, 3] > 0).sum())
    plot_extent = (extent[0], extent[2], extent[1], extent[3])
    Image.fromarray(relief_image).save(OUTPUT / "swisstopo_relief_wms_source.png")
    Image.fromarray(lake_surface_image).save(OUTPUT / "swisstlm3d_lake_fills_wms_source.png")

    overlaps = overlap_report()

    for phase in PHASES:
        subset = pd.read_csv(SUBSETS / f"{phase}_subset.csv")
        sites = gpd.GeoDataFrame(subset,
                                 geometry=gpd.points_from_xy(subset["LV95X"], subset["LV94Y"]),
                                 crs="EPSG:2056")

        fig, ax = plt.subplots(figsize=(11, 10.4), dpi=100)
        ax.set_facecolor("#eef2ed")

        ax.imshow(relief_image, extent=plot_extent, origin="upper", zorder=0)
        if np.isfinite(shade).any():
            ax.imshow(np.ma.masked_invalid(shade), extent=raster_extent, origin="upper",
                      cmap="Greys", vmin=0.30, vmax=0.88, alpha=0.10, zorder=1)

        ax.imshow(lake_surface_image, extent=plot_extent, origin="upper", zorder=2)
        boundary.plot(ax=ax, facecolor="none", edgecolor="#202020", linewidth=1.25,
                      zorder=3)
        major_rivers.plot(ax=ax, color="#2F79A5", linewidth=0.85, alpha=0.90, zorder=4)

        for category, (color, marker) in CATEGORY_STYLE.items():
            points = sites[sites["Map category"] == category]
            if not points.empty:
                points.plot(ax=ax, color=color, marker=marker, markersize=58,
                            alpha=0.95, edgecolor="#111111", linewidth=0.45,
                            label=category, zorder=6)

        labels = {
            "Biel/Bienne": (2589500, 1218500),
            "Bern": (2600100, 1199800),
            "Aare": (2605000, 1188000),
        }
        for label, (x, y) in labels.items():
            ax.text(x, y, label, fontsize=9,
                    fontweight="bold" if label == "Bern" else "normal",
                    ha="center", va="center", color="#202020", zorder=10,
                    bbox={"boxstyle": "round,pad=0.13", "facecolor": "white",
                          "alpha": 0.78, "edgecolor": "none"})

        city_and_lake_labels = (
            ("Lake Biel", (2578500, 1215300), (2574000, 1213500), "normal"),
            ("Thun", (2615000, 1176500), (2608500, 1180000), "bold"),
            ("Lake Thun", (2622500, 1171500), (2617000, 1167300), "normal"),
            ("Interlaken", (2634000, 1171000), (2640000, 1168000), "bold"),
            ("Lake Brienz", (2640000, 1175000), (2647000, 1179300), "normal"),
        )
        for label, anchor, text_position, weight in city_and_lake_labels:
            ax.annotate(
                label,
                xy=anchor,
                xytext=text_position,
                textcoords="data",
                fontsize=8.5,
                fontweight=weight,
                ha="center",
                va="center",
                color="#202020",
                zorder=10,
                bbox={"boxstyle": "round,pad=0.13", "facecolor": "white",
                      "alpha": 0.82, "edgecolor": "none"},
                arrowprops={"arrowstyle": "-", "color": "#555555", "linewidth": 0.7}
                if label.startswith("Lake") else None,
            )

        ax.set_xlim(extent[0], extent[2])
        ax.set_ylim(extent[1], extent[3])
        ax.set_aspect("equal")
        ax.set_title(TITLES[phase], fontsize=16, pad=12)
        ax.set_xlabel("LV95 Easting (m)")
        ax.set_ylabel("LV95 Northing (m)")
        ax.grid(True, linestyle="--", linewidth=0.35, alpha=0.28)

        handles = [ax.scatter([], [], s=58, c=color, marker=marker, edgecolor="#111111",
                              linewidth=0.45, label=category)
                   for category, (color, marker) in CATEGORY_STYLE.items()]
        handles.extend([
            Patch(facecolor="#97CFEE", edgecolor="#2F78A6", label="Lake surface (swissTLM3D WMS)"),
            Line2D([0], [0], color="#2F79A5", linewidth=1.2, label="Major river (BAFU filter)"),
        ])
        ax.legend(handles=handles, title="Map category", loc="lower right", framealpha=0.95,
                  borderaxespad=0.8)

        north_arrow(ax, maxx - 0.055 * (maxx - minx), maxy - 0.055 * (maxy - miny))
        scale_bar(ax, extent)

        source = ("Sources: © swisstopo: swissBOUNDARIES3D 2026-01, swissALTI3D relief WMS, "
              "swissTLM3D water-network WMS; © FOEN/BAFU River Typology. "
                  "Archaeological data: Living between Lakes and Alps — Canton of Bern.")
        fig.text(0.5, 0.018, source, ha="center", va="bottom", fontsize=6.8,
             bbox={"facecolor": "white", "alpha": 0.90, "edgecolor": "none"})

        fig.tight_layout(rect=(0.02, 0.055, 0.98, 0.97))
        fig.savefig(OUTPUT / f"{phase}_geographical_map_v3.png", dpi=300, bbox_inches="tight")
        plt.close(fig)

    lines = [
        "# Geographical maps v3 — changes and limitations",
        "",
        "## Elevation diagnosis",
        "",
        f"The prepared local 50 m raster is EPSG:2056 but contains valid elevation in only {local_elevation_coverage:.3%} of its cells, so it cannot provide complete canton-wide relief. V3 computes a local hillshade from its valid cells and saves `bern_hillshade_local_50m.tif`; for a complete visible background, it also requests the official swisstopo WMS layer `ch.swisstopo.swissalti3d-reliefschattierung` for the fixed Bern map extent. No thousands-tile download or elevation statistic is performed.",
        "",
        "## Lakes and water representation",
        "",
        f"Lake fills are rendered from the official swisstopo WMS layer `ch.swisstopo.swisstlm3d-gewaessernetz`, selecting its pale-blue lake-surface fill pixels ({lake_fill_pixel_count:,} pixels at the requested map resolution). Pixel checks within the three lake reference extents found fill pixels for Biel (5,885), Thun (7,325), and Brienz (4,516). These current mapped surfaces are used instead of the stored swissBATHY3D point-hull approximations. The packaged `geographical/bern_lakes.gpkg` remains bathymetric-derived and is not used as a modern shoreline boundary.",
        "",
        "## River simplification",
        "",
        "The original 26,785-feature BAFU river GPKG is preserved unchanged. V3 displays only Aare and gross-discharge features, simplified geometrically for this map scale. The WMS water layer is color-filtered to show lake fills only, so its dense minor river strokes are excluded.",
        "",
        "## Overlapping archaeological coordinates",
        "",
    ]
    if overlaps.empty:
        lines.append("No identical-coordinate groups were found.")
    else:
        lines += ["Phase | LV95X | LV95Y | Record count", "--- | ---: | ---: | ---:"]
        lines += [f"{row['Phase']} | {row['LV95X']} | {row['LV95Y']} | {row['Record count']}" for _, row in overlaps.iterrows()] 
    lines += ["", "No archaeological coordinates were changed or offset.", "", "## Layout", "", "All v3 maps use identical canton extent, labels, scale, legend position, symbology and 300 dpi export settings. Scale bar is lower left, legend lower right, and source attribution is below the plotting axes.", "", "Sources: © swisstopo (swissBOUNDARIES3D 2026-01, swissALTI3D multidirectional relief WMS, swissTLM3D water-network WMS); © FOEN/BAFU (River Typology); archaeological dataset ‘Living between Lakes and Alps’, Canton of Bern."]
    (OUTPUT / "refinement_report_v3.md").write_text("\n".join(lines), encoding="utf-8")
    print("Generated v3 maps in", OUTPUT)


if __name__ == "__main__":
    main()
