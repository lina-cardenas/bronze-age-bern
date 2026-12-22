"""
Create EBA, MBA and LBA subsets and preliminary maps.

The original CSV is only read. All generated files are written to outputs/chronological_maps.
"""

from pathlib import Path

import geopandas as gpd
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import pandas as pd


PROJECT_DIR = Path(__file__).resolve().parent
CSV_PATH = PROJECT_DIR / "Bern_Bronze_Age_Burials_Settlements_Cleaned_With_Coordinates.csv"
OUTPUT_DIR = PROJECT_DIR / "outputs" / "chronological_maps"

PHASES = ("EBA", "MBA", "LBA")
LV95_BOUNDS = {
    "LV95X": (2_420_000, 2_900_000),
    "LV94Y": (1_030_000, 1_350_000),
}

# Map and legend categories. Green/blue/red from previous stages are deliberately changed
# here to the colours requested for this chronological-mapping step.
CATEGORY_ORDER = (
    "Settlement",
    "Inhumation burial",
    "Cremation burial",
    "Other or unspecified burial",
)
CATEGORY_STYLE = {
    "Settlement": {"color": "green", "marker": "o"},
    "Inhumation burial": {"color": "orange", "marker": "^"},
    "Cremation burial": {"color": "purple", "marker": "D"},
    "Other or unspecified burial": {"color": "grey", "marker": "s"},
}


def classify_burial(feature1: object) -> tuple[str, str]:
    """Return a simple map category and keep the original feature text separately.

    This uses only terms observed in Feature_find category 1. It does not translate
    or invent archaeological terminology.
    """
    original = "" if pd.isna(feature1) else str(feature1).strip()

    if original == "cremation":
        return "Cremation burial", original

    if original in ("inhumation", "numerous inhumations", "burial moand with inhumation"):
        return "Inhumation burial", original

    return "Other or unspecified burial", original


def load_and_validate() -> pd.DataFrame:
    """Read the source table and validate coordinates and required columns."""
    data = pd.read_csv(CSV_PATH, dtype={"Catalogue Number": "string"})

    required = (
        "Catalogue Number",
        "Municipality",
        "Site category",
        "Feature_find category 1",
        "Feature_find category 2",
        "LV95X",
        "LV94Y",
        *PHASES,
    )
    missing = [column for column in required if column not in data.columns]
    if missing:
        raise ValueError("Missing required columns: " + ", ".join(missing))

    for column, bounds in LV95_BOUNDS.items():
        data[column] = pd.to_numeric(data[column], errors="coerce")

    data["LV95_valid"] = (
        data["LV95X"].between(*LV95_BOUNDS["LV95X"])
        & data["LV94Y"].between(*LV95_BOUNDS["LV94Y"])
    )

    return data


def prepare_phase(data: pd.DataFrame, phase: str) -> tuple[pd.DataFrame, gpd.GeoDataFrame]:
    """Create one chronological subset, including multi-period records once for this phase."""
    phase_values = data[phase].astype("string").str.strip()
    subset = data.loc[phase_values.eq(phase)].copy()

    subset["Map category"] = ""

    settlement_mask = subset["Site category"].astype("string").str.strip().eq("settlement(s)")
    subset.loc[settlement_mask, "Map category"] = "Settlement"

    burial_mask = subset["Site category"].astype("string").str.strip().eq("burial(s)")
    burial_classification = subset.loc[burial_mask, "Feature_find category 1"].apply(classify_burial)
    subset.loc[burial_mask, "Map category"] = burial_classification.apply(lambda item: item[0])
    subset.loc[burial_mask, "Burial structure or feature (original)"] = burial_classification.apply(lambda item: item[1])

    unknown_mask = ~settlement_mask & ~burial_mask
    subset.loc[unknown_mask, "Map category"] = "Other or unspecified burial"

    subset["Chronological subset"] = phase

    valid = subset["LV95_valid"]
    plot_subset = subset.loc[valid].copy()
    geo = gpd.GeoDataFrame(
        plot_subset,
        geometry=gpd.points_from_xy(plot_subset["LV95X"], plot_subset["LV94Y"]),
        crs="EPSG:2056",
    )

    return subset, geo


def create_summary(subsets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Count settlements and the four requested map categories per phase."""
    rows = []

    for phase in PHASES:
        counts = subsets[phase]["Map category"].value_counts()
        row = {"Phase": phase}
        for category in CATEGORY_ORDER:
            row[category] = int(counts.get(category, 0))
        row["Total records"] = int(len(subsets[phase]))
        rows.append(row)

    return pd.DataFrame(rows)


def find_identical_extent(all_geo: dict[str, gpd.GeoDataFrame]) -> tuple[float, float, float, float]:
    """Calculate one bounding box from all three chronological maps."""
    bounds = [geo.total_bounds for geo in all_geo.values() if not geo.empty]
    if not bounds:
        raise ValueError("No valid LV95 coordinates are available for plotting.")

    min_x = min(item[0] for item in bounds)
    min_y = min(item[1] for item in bounds)
    max_x = max(item[2] for item in bounds)
    max_y = max(item[3] for item in bounds)

    width = max_x - min_x
    height = max_y - min_y
    padding = 0.05 * max(width, height)

    return min_x - padding, max_x + padding, min_y - padding, max_y + padding


def make_maps(all_geo: dict[str, gpd.GeoDataFrame], output_dir: Path) -> None:
    """Plot all phases with the same extent, marker style, colours and legend."""
    min_x, max_x, min_y, max_y = find_identical_extent(all_geo)

    legend_handles = [
        mpatches.Patch(
            facecolor=CATEGORY_STYLE[category]["color"],
            label=category,
        )
        for category in CATEGORY_ORDER
    ]

    for phase in PHASES:
        geo = all_geo[phase]
        fig, ax = plt.subplots(figsize=(10, 10))

        for category in CATEGORY_ORDER:
            points = geo.loc[geo["Map category"].eq(category)]
            if points.empty:
                continue

            style = CATEGORY_STYLE[category]
            points.plot(
                ax=ax,
                color=style["color"],
                marker=style["marker"],
                markersize=55,
                alpha=0.85,
                edgecolor="black",
                linewidth=0.4,
                label=category,
            )

        ax.set_xlim(min_x, max_x)
        ax.set_ylim(min_y, max_y)
        ax.set_aspect("equal")
        ax.set_title(f"Bronze Age archaeological sites — {phase}", fontsize=14)
        ax.set_xlabel("LV95 Easting (m)")
        ax.set_ylabel("LV95 Northing (m)")
        ax.grid(True, linestyle="--", linewidth=0.4, alpha=0.5)

        legend_markers = []
        for category in CATEGORY_ORDER:
            style = CATEGORY_STYLE[category]
            legend_markers.append(
                ax.scatter([], [],
                           s=55,
                           c=style["color"],
                           marker=style["marker"],
                           edgecolor="black",
                           linewidth=0.4,
                           label=category)
            )
        ax.legend(handles=legend_markers, title="Map category", loc="lower left")

        fig.tight_layout()
        fig.savefig(output_dir / f"{phase}_archaeological_sites.png", dpi=300, bbox_inches="tight")
        plt.close(fig)


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    data = load_and_validate()
    subsets = {}
    all_geo = {}

    for phase in PHASES:
        subset, geo = prepare_phase(data, phase)
        subsets[phase] = subset
        all_geo[phase] = geo

        subset.to_csv(OUTPUT_DIR / f"{phase}_subset.csv", index=False)

    summary = create_summary(subsets)
    summary.to_csv(OUTPUT_DIR / "phase_category_summary.csv", index=False)

    make_maps(all_geo, OUTPUT_DIR)

    invalid_coordinates = int((~data["LV95_valid"]).sum())
    burial_feature1 = data.loc[data["Site category"].astype("string").str.strip().eq("burial(s)"), "Feature_find category 1"]
    burial_feature1_counts = burial_feature1.value_counts(dropna=False).sort_index()

    report_lines = [
        "# Chronological map data inspection",
        "",
        "## Classification used",
        "",
        "- Chronology: `EBA`, `MBA`, and `LBA` columns in the original CSV.",
        "- Settlements: exact `Site category` value `settlement(s)`.",
        "- Cremation burials: exact `Feature_find category 1` value `cremation`.",
        "- Inhumation burials: exact values `inhumation`, `numerous inhumations`, and `burial moand with inhumation`.",
        "- Other or unspecified burials: all remaining burial rows whose practice could not be classified as cremation or inhumation.",
        "- Burial structure or feature: original `Feature_find category 1` text retained unchanged for burial rows.",
        "",
        "## Summary",
        "",
    ]
    phases = summary["Phase"].tolist()
    max_phase_length = max(len(phase) for phase in phases)
    report_lines.append(
        " | ".join(["Phase"] + list(CATEGORY_ORDER) + ["Total records"]) + "\n" +
        " | ".join(["---"] + ["---"] * len(CATEGORY_ORDER) + ["---"]) + "\n"
    )
    for _, row in summary.iterrows():
        report_lines.append(
            " | ".join(
                [f"{str(row['Phase']):>{max_phase_length}}"] +
                [str(row[category]) for category in CATEGORY_ORDER] +
                [str(row["Total records"])]
            )
        )

    report_lines += [
        "",
        "## Coordinate verification",
        "",
        f"- All {int(data['LV95_valid'].sum())} valid rows fall within the broad LV95 bounds used in this script.",
        f"- Invalid or out-of-range LV95 rows: {invalid_coordinates}.",
        "- Plotting uses `LV95X` and `LV94Y` with CRS EPSG:2056.",
        "- Longitude and latitude are not used for plotting in this step.",
        "",
        "## Burial `Feature_find category 1` values",
        "",
    ]
    for value, count in burial_feature1_counts.items():
        report_lines.append(f"- `{value}`: {count}")

    report_lines += [
        "",
        "## Inconsistencies and limitations",
        "",
        "- The original feature column combines burial practice and feature/structure terminology; it was not split beyond the requested map categories.",
        "- `burial moand` appears to refer to a mound-like burial structure, but the original spelling is retained and it is not translated as ‘tumulus’.",
        "- `numerous inhumations` was included with inhumation burials because it explicitly describes inhumation.",
        "- `burial moand with inhumation` was included with inhumation burials while retaining the original feature text.",
        "- No tumulus or flat-grave category was created because neither term is explicit in the dataset.",
        "- No missing phase values were inferred or filled.",
        "- Multi-phase records are repeated in every relevant CSV subset and map.",
    ]

    (OUTPUT_DIR / "inspection_report.md").write_text("\n".join(report_lines), encoding="utf-8")

    print(summary.to_string(index=False))
    print(f"Generated files in: {OUTPUT_DIR}")


if __name__ == "__main__":
    main()
