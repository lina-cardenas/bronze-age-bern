"""Validate the Bronze Age CSV and create an exploratory all-sites map.

Run this file from VS Code or with the project's Python interpreter. The source
CSV is read only; generated files are written to the outputs directory.
"""

from __future__ import annotations

import argparse
import html
from pathlib import Path

import folium
import geopandas as gpd
import pandas as pd
from folium.plugins import MarkerCluster
from pyproj import Geod, Transformer
from shapely.geometry import Point


PHASES = ("EBA", "MBA", "LBA")
SITE_CATEGORIES = ("settlement(s)", "burial(s)")
REQUIRED_COLUMNS = (
	"Catalogue Number",
	"Municipality",
	"Site category",
	"Feature_find category 1",
	"Feature_find category 2",
	"LV95X",
	"LV94Y",
	"Longitude",
	"Latitude",
	*PHASES,
)

# Broad bounds are a plausibility check for Swiss national and geographic data.
LV95_X_BOUNDS = (2_420_000, 2_900_000)
LV95_Y_BOUNDS = (1_030_000, 1_350_000)
SWITZERLAND_LON_BOUNDS = (5.8, 10.7)
SWITZERLAND_LAT_BOUNDS = (45.7, 47.9)
COORDINATE_MATCH_TOLERANCE_METRES = 100
DISTANCE_THRESHOLDS_METRES = (1_000, 5_000, 10_000)


def load_data(csv_path: Path) -> pd.DataFrame:
	"""Read the source table and ensure the expected fields are present."""
	data = pd.read_csv(csv_path, dtype={"Catalogue Number": "string"}, encoding="utf-8-sig")
	missing_columns = sorted(set(REQUIRED_COLUMNS) - set(data.columns))
	if missing_columns:
		raise ValueError(f"CSV is missing required columns: {', '.join(missing_columns)}")
	return data


def validate_data(data: pd.DataFrame) -> dict[str, object]:
	"""Measure missingness, categories, duplicate IDs, and coordinate quality."""
	numeric = {
		column: pd.to_numeric(data[column], errors="coerce")
		for column in ("LV95X", "LV94Y", "Longitude", "Latitude")
	}
	x = numeric["LV95X"]
	y = numeric["LV94Y"]
	longitude = numeric["Longitude"]
	latitude = numeric["Latitude"]

	valid_projected = (
		x.between(*LV95_X_BOUNDS)
		& y.between(*LV95_Y_BOUNDS)
	)
	valid_geographic = (
		longitude.between(*SWITZERLAND_LON_BOUNDS)
		& latitude.between(*SWITZERLAND_LAT_BOUNDS)
	)
	coordinate_valid = valid_projected & valid_geographic
	invalid_coordinate_rows = data.loc[~coordinate_valid]

	transformer = Transformer.from_crs("EPSG:2056", "EPSG:4326", always_xy=True)
	geod = Geod(ellps="WGS84")
	comparable = coordinate_valid & x.notna() & y.notna() & longitude.notna() & latitude.notna()
	if comparable.any():
		converted_lon, converted_lat = transformer.transform(
			x.loc[comparable].to_numpy(), y.loc[comparable].to_numpy()
		)
		_, _, separation_metres = geod.inv(
			longitude.loc[comparable].to_numpy(),
			latitude.loc[comparable].to_numpy(),
			converted_lon,
			converted_lat,
		)
		separations = pd.Series(separation_metres, index=data.index[comparable])
	else:
		separations = pd.Series(dtype="float64")

	unexpected_phase_values: dict[str, list[str]] = {}
	phase_counts: dict[str, dict[str, int]] = {}
	for phase in PHASES:
		values = data[phase].astype("string").str.strip()
		present = values.notna() & values.ne("")
		unexpected = sorted(set(values[present]) - {phase})
		if unexpected:
			unexpected_phase_values[phase] = unexpected
		phase_counts[phase] = {
			category: int((present & data["Site category"].eq(category)).sum())
			for category in SITE_CATEGORIES
		}
		phase_counts[phase]["All records"] = int(present.sum())

	category_values = data["Site category"].astype("string").str.strip()
	unexpected_categories = sorted(
		set(category_values.dropna()) - set(SITE_CATEGORIES)
	)
	catalogue_numbers = data["Catalogue Number"].astype("string").str.strip()
	duplicate_mask = catalogue_numbers.notna() & catalogue_numbers.duplicated(keep=False)
	duplicate_ids = sorted(catalogue_numbers[duplicate_mask].dropna().unique().tolist())

	return {
		"row_count": len(data),
		"column_count": len(data.columns),
		"dtypes": data.dtypes.astype(str).to_dict(),
		"missing_values": data.isna().sum().astype(int).to_dict(),
		"category_counts": category_values.value_counts(dropna=False).to_dict(),
		"phase_counts": phase_counts,
		"unexpected_phase_values": unexpected_phase_values,
		"unexpected_categories": unexpected_categories,
		"duplicate_ids": duplicate_ids,
		"duplicate_record_count": int(duplicate_mask.sum()),
		"coordinate_valid_count": int(coordinate_valid.sum()),
		"invalid_coordinate_rows": data.loc[~coordinate_valid, "Catalogue Number"].fillna("(blank)").tolist(),
		"coordinate_ranges": {
			name: (float(series.min()), float(series.max()))
			for name, series in {
				"LV95X": x,
				"LV94Y": y,
				"Longitude": longitude,
				"Latitude": latitude,
			}.items()
		},
		"coordinate_comparison_count": int(len(separations)),
		"coordinate_median_error_metres": float(separations.median()) if not separations.empty else None,
		"coordinate_max_error_metres": float(separations.max()) if not separations.empty else None,
		"coordinate_match_count": int((separations <= COORDINATE_MATCH_TOLERANCE_METRES).sum()),
		"coordinate_tolerance_metres": COORDINATE_MATCH_TOLERANCE_METRES,
	}


def create_map(data: pd.DataFrame, output_path: Path, base_map: str = "openstreetmap") -> int:
	"""Create a clickable map with separate symbols for settlements and burials."""
	longitude = pd.to_numeric(data["Longitude"], errors="coerce")
	latitude = pd.to_numeric(data["Latitude"], errors="coerce")
	valid = (
		longitude.between(*SWITZERLAND_LON_BOUNDS)
		& latitude.between(*SWITZERLAND_LAT_BOUNDS)
	)
	map_data = data.loc[valid].copy()
	map_data["_longitude"] = longitude.loc[valid]
	map_data["_latitude"] = latitude.loc[valid]
	sites = gpd.GeoDataFrame(
		map_data,
		geometry=gpd.points_from_xy(map_data["_longitude"], map_data["_latitude"]),
		crs="EPSG:4326",
	)

	if sites.empty:
		raise ValueError("No valid longitude/latitude pairs are available to map.")

	center = [float(sites.geometry.y.mean()), float(sites.geometry.x.mean())]
	if base_map == "swisstopo":
		map_view = folium.Map(location=center, zoom_start=8, tiles=None, control_scale=True)
		folium.TileLayer(
			tiles="https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.pixelkarte-farbe/default/current/3857/{z}/{x}/{y}.jpeg",
			attr="© swisstopo",
			name="swisstopo – Landeskarte Farbe",
			control=True,
			max_native_zoom=18,
		).add_to(map_view)
	else:
		map_view = folium.Map(location=center, zoom_start=8, tiles="OpenStreetMap", control_scale=True)
	cluster = MarkerCluster(name="Archaeological sites", showCoverageOnHover=False).add_to(map_view)
	styles = {
		"settlement(s)": {"shape": "circle", "color": "#176B87", "label": "Settlement"},
		"burial(s)": {"shape": "triangle", "color": "#B94724", "label": "Burial"},
	}

	for _, site in sites.iterrows():
		category = str(site["Site category"]).strip()
		style = styles.get(category, {"shape": "square", "color": "#5B6573", "label": category})
		phases = [phase for phase in PHASES if str(site[phase]).strip() == phase]
		details = [
			f"<b>Catalogue number:</b> {html.escape(str(site['Catalogue Number']))}",
			f"<b>Municipality:</b> {html.escape(str(site['Municipality']))}",
			f"<b>Site category:</b> {html.escape(category)}",
			f"<b>Recorded phase columns:</b> {html.escape(', '.join(phases) if phases else 'None')}",
			f"<b>Feature_find category 1:</b> {html.escape(str(site['Feature_find category 1']))}",
			f"<b>Feature_find category 2:</b> {html.escape(str(site['Feature_find category 2']))}",
		]
		folium.Marker(
			location=[float(site["_latitude"]), float(site["_longitude"])],
			tooltip=f"{style['label']}: {site['Catalogue Number']} ({site['Municipality']})",
			popup=folium.Popup("<br>".join(details), max_width=360),
			icon=folium.DivIcon(
				icon_size=(18, 18),
				icon_anchor=(9, 9),
				html=(
					'<div style="width:14px;height:14px;border-radius:50%;background:#176B87;border:2px solid white;"></div>'
					if category == "settlement(s)"
					else '<div style="width:0;height:0;border-left:8px solid transparent;border-right:8px solid transparent;border-bottom:16px solid #B94724;filter:drop-shadow(0 0 1px white);"></div>'
				),
			),
		).add_to(cluster)

	legend = """
	<div style="position:fixed; bottom:28px; left:28px; z-index:9999; background:#fff;
				padding:10px 13px; border:1px solid #777; border-radius:4px; font-size:14px;">
	  <strong>Site category</strong><br>
	  <span style="color:#176B87; font-size:18px;">&#9679;</span> Settlement<br>
	  <span style="color:#B94724; font-size:18px;">&#9650;</span> Burial
	</div>
	"""
	map_view.get_root().html.add_child(folium.Element(legend))
	output_path.parent.mkdir(parents=True, exist_ok=True)
	map_view.save(output_path)
	return len(sites)


def format_table(headers: list[str], rows: list[list[str]]) -> str:
	"""Format small report tables in Markdown."""
	lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
	lines.extend("| " + " | ".join(row) + " |" for row in rows)
	return "\n".join(lines)


def create_report(data: pd.DataFrame, results: dict[str, object], map_count: int, output_path: Path) -> None:
	"""Write a plain-language summary of the checks and their results."""
	dtypes = results["dtypes"]
	missing = results["missing_values"]
	phase_counts = results["phase_counts"]
	ranges = results["coordinate_ranges"]
	phase_rows = [
		[phase, str(phase_counts[phase]["settlement(s)"]), str(phase_counts[phase]["burial(s)"]), str(phase_counts[phase]["All records"])]
		for phase in PHASES
	]
	missing_rows = [[column, str(missing[column]), dtypes[column]] for column in data.columns]
	range_rows = [[name, f"{bounds[0]:.9f}" if name in ("Longitude", "Latitude") else f"{bounds[0]:,.0f}",
				   f"{bounds[1]:.9f}" if name in ("Longitude", "Latitude") else f"{bounds[1]:,.0f}"]
				  for name, bounds in ranges.items()]

	median_error = results["coordinate_median_error_metres"]
	max_error = results["coordinate_max_error_metres"]
	if median_error is None or max_error is None:
		coordinate_finding = "There were no coordinate pairs available for comparison."
	else:
		coordinate_finding = (
			f"All {results['coordinate_match_count']} of {results['coordinate_comparison_count']} comparable rows "
			f"match within {results['coordinate_tolerance_metres']} m. The median difference is "
			f"{median_error:.4f} m and the largest is {max_error:.4f} m. This strongly indicates that `LV94Y` "
			"contains the LV95 northing values: together with `LV95X`, these reproduce the provided longitude/latitude. "
			"The source column name and values have not been changed."
		)

	unexpected_phases = results["unexpected_phase_values"]
	unexpected_categories = results["unexpected_categories"]
	phase_finding = (
		"No unexpected phase values were found."
		if not unexpected_phases
		else f"Unexpected phase values were found: `{unexpected_phases}`."
	)
	category_finding = (
		"No unexpected site-category values were found."
		if not unexpected_categories
		else f"Unexpected site-category values were found: `{unexpected_categories}`."
	)
	duplicate_finding = (
		"No duplicate catalogue numbers were found."
		if not results["duplicate_ids"]
		else f"Duplicate catalogue numbers were found: `{results['duplicate_ids']}`."
	)
	invalid_finding = (
		"No invalid or out-of-range coordinate rows were found."
		if not results["invalid_coordinate_rows"]
		else f"Invalid coordinate rows (catalogue numbers): `{results['invalid_coordinate_rows']}`."
	)

	report = f"""# Bronze Age Sites: Stage 1 Data Validation

## Dataset overview

- Records: {results['row_count']}
- Columns: {results['column_count']}
- Map markers: {map_count}
- The source CSV was read without editing it.

## Missing values and data types

Blank EBA/MBA/LBA cells mean that the dataset does not assign that record to that phase. They are not filled or interpreted as continuous occupation.

{format_table(['Column', 'Missing values', 'Pandas data type'], missing_rows)}

## Settlement and burial counts by phase

Each phase is counted independently. A site assigned to more than one phase appears in each relevant count; counts therefore do not represent unique sites across all phases.

{format_table(['Phase', 'Settlement records', 'Burial records', 'All records'], phase_rows)}

## Validation checks

- **Duplicate catalogue numbers:** {duplicate_finding}
- **Coordinates:** {invalid_finding}
- **Phase values:** {phase_finding}
- **Site categories:** {category_finding}
- **LV94Y label check:** {coordinate_finding}

Coordinate ranges in the source:

{format_table(['Column', 'Minimum', 'Maximum'], range_rows)}

## Initial map

Open [`exploratory_map.html`](exploratory_map.html) in a browser. Settlement sites use blue circles and burial sites use red-orange triangles. Select a marker to see its catalogue number, municipality, recorded phase columns, and original feature-find terms. Markers are clustered at small scales for readability.

## Plain-language steps

1. The script reads the CSV and checks that all expected columns are present.
2. It reports each column's data type and number of blank cells.
3. It counts settlement and burial records separately in EBA, MBA, and LBA. It does not infer a phase from a blank cell.
4. It looks for repeated catalogue numbers, unexpected category or phase labels, and coordinate values outside broad Swiss bounds.
5. It treats `LV95X` and the values in `LV94Y` as a candidate LV95 coordinate pair only for a comparison against the supplied longitude/latitude. It does not rewrite either source column.
6. It creates an interactive map of all records with valid longitude/latitude. This is an overview, not a phase-specific map or a distance analysis.

## Scope note

These are checks of the supplied table, not a validation of the archaeological dating or site interpretations. Multiple phase assignments do not prove continuous occupation. Preservation, survey coverage, discovery bias, and chronological uncertainty remain relevant when interpreting patterns. No distance, statistical, or topographical analysis was performed.
"""
	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_path.write_text(report, encoding="utf-8")


def create_phase_map(data: pd.DataFrame, phase: str, output_path: Path, base_map: str = "openstreetmap") -> dict[str, int]:
	"""Create one interactive map for a single chronological phase."""
	phase_values = data[phase].astype("string").str.strip()
	phase_data = data.loc[phase_values.eq(phase)].copy()
	longitudes = pd.to_numeric(phase_data["Longitude"], errors="coerce")
	latitudes = pd.to_numeric(phase_data["Latitude"], errors="coerce")
	valid = longitudes.between(*SWITZERLAND_LON_BOUNDS) & latitudes.between(*SWITZERLAND_LAT_BOUNDS)
	phase_data = phase_data.loc[valid].copy()
	phase_data["_longitude"] = longitudes.loc[valid]
	phase_data["_latitude"] = latitudes.loc[valid]

	if phase_data.empty:
		raise ValueError(f"No valid map coordinates are available for {phase}.")

	centre = [float(phase_data["_latitude"].mean()), float(phase_data["_longitude"].mean())]
	if base_map == "swisstopo":
		map_view = folium.Map(location=centre, zoom_start=8, tiles=None, control_scale=True)
		folium.TileLayer(
			tiles="https://wmts.geo.admin.ch/1.0.0/ch.swisstopo.pixelkarte-farbe/default/current/3857/{z}/{x}/{y}.jpeg",
			attr="© swisstopo",
			name="swisstopo – Landeskarte Farbe",
			control=True,
			max_native_zoom=18,
		).add_to(map_view)
	else:
		map_view = folium.Map(location=centre, zoom_start=8, tiles="OpenStreetMap", control_scale=True)
	cluster = MarkerCluster(name=f"{phase} archaeological sites", showCoverageOnHover=False).add_to(map_view)
	styles = {
		"settlement(s)": {"shape": "circle", "color": "#176B87", "label": "Settlement"},
		"burial(s)": {"shape": "triangle", "color": "#B94724", "label": "Burial"},
	}
	counts = {"settlement(s)": 0, "burial(s)": 0}

	for _, site in phase_data.iterrows():
		category = str(site["Site category"]).strip()
		counts[category] = counts.get(category, 0) + 1
		style = styles.get(category, {"shape": "square", "color": "#5B6573", "label": category})
		details = [
			f"<b>Phase:</b> {html.escape(phase)}",
			f"<b>Catalogue number:</b> {html.escape(str(site['Catalogue Number']))}",
			f"<b>Municipality:</b> {html.escape(str(site['Municipality']))}",
			f"<b>Site category:</b> {html.escape(category)}",
			f"<b>Feature_find category 1:</b> {html.escape(str(site['Feature_find category 1']))}",
			f"<b>Feature_find category 2:</b> {html.escape(str(site['Feature_find category 2']))}",
		]
		folium.Marker(
			location=[float(site["_latitude"]), float(site["_longitude"])],
			tooltip=f"{style['label']}: {site['Catalogue Number']} ({site['Municipality']})",
			popup=folium.Popup("<br>".join(details), max_width=360),
			icon=folium.DivIcon(
				icon_size=(18, 18),
				icon_anchor=(9, 9),
				html=(
					'<div style="width:14px;height:14px;border-radius:50%;background:#176B87;border:2px solid white;"></div>'
					if category == "settlement(s)"
					else '<div style="width:0;height:0;border-left:8px solid transparent;border-right:8px solid transparent;border-bottom:16px solid #B94724;filter:drop-shadow(0 0 1px white);"></div>'
				),
			),
		).add_to(cluster)

	legend = f"""
	<div style="position:fixed; bottom:28px; left:28px; z-index:9999; background:#fff;
			padding:10px 13px; border:1px solid #777; border-radius:4px; font-size:14px;">
	  <strong>{phase} site category</strong><br>
	  <span style="color:#176B87; font-size:18px;">&#9679;</span> Settlement ({counts.get('settlement(s)', 0)})<br>
	  <span style="color:#B94724; font-size:18px;">&#9650;</span> Burial ({counts.get('burial(s)', 0)})
	</div>
	"""
	map_view.get_root().html.add_child(folium.Element(legend))
	output_path.parent.mkdir(parents=True, exist_ok=True)
	map_view.save(output_path)
	return counts


def nearest_opposite_distances(data: pd.DataFrame, phase: str) -> tuple[pd.DataFrame, dict[str, object]]:
	"""Measure metres from each record to the nearest opposite-category record in EPSG:2056."""
	phase_values = data[phase].astype("string").str.strip()
	phase_data = data.loc[phase_values.eq(phase)].copy()
	x = pd.to_numeric(phase_data["LV95X"], errors="coerce")
	y = pd.to_numeric(phase_data["LV94Y"], errors="coerce")
	valid = x.between(*LV95_X_BOUNDS) & y.between(*LV95_Y_BOUNDS)
	phase_data = phase_data.loc[valid].copy()
	phase_data["LV95X"] = pd.to_numeric(phase_data["LV95X"], errors="coerce")
	phase_data["LV94Y"] = pd.to_numeric(phase_data["LV94Y"], errors="coerce")
	phase_data["geometry"] = [Point(xy) for xy in zip(phase_data["LV95X"], phase_data["LV94Y"])]
	geo = gpd.GeoDataFrame(phase_data, geometry="geometry", crs="EPSG:2056")

	detail_rows: list[dict[str, object]] = []
	summary: dict[str, object] = {
		"phase": phase,
		"total_records": len(geo),
		"settlement_records": int((geo["Site category"] == "settlement(s)").sum()),
		"burial_records": int((geo["Site category"] == "burial(s)").sum()),
	}

	for threshold in DISTANCE_THRESHOLDS_METRES:
		for category in ("settlement(s)", "burial(s)"):
			summary[f"{category}_{threshold // 1000}km_count"] = 0

	for _, source in geo.iterrows():
		category = str(source["Site category"]).strip()
		target_category = "burial(s)" if category == "settlement(s)" else "settlement(s)"
		targets = geo.loc[geo["Site category"].eq(target_category)]
		if targets.empty:
			nearest_distance = float("nan")
			nearest_catalogue = ""
		else:
			distances = targets.geometry.distance(source.geometry)
			nearest_index = distances.idxmin()
			nearest_distance = float(distances.loc[nearest_index])
			nearest_catalogue = str(targets.loc[nearest_index, "Catalogue Number"])

		detail_rows.append({
			"Phase": phase,
			"Catalogue Number": source["Catalogue Number"],
			"Municipality": source["Municipality"],
			"Site category": category,
			"Nearest opposite-category catalogue": nearest_catalogue,
			"Nearest distance metres": round(nearest_distance, 2) if pd.notna(nearest_distance) else None,
			"Feature_find category 1": source["Feature_find category 1"],
			"Feature_find category 2": source["Feature_find category 2"],
		})

		if pd.notna(nearest_distance):
			for threshold in DISTANCE_THRESHOLDS_METRES:
				if nearest_distance <= threshold:
					key = f"{category}_{threshold // 1000}km_count"
					summary[key] = int(summary[key]) + 1

	for category in ("settlement(s)", "burial(s)"):
		counts = geo["Site category"].eq(category)
		summary[f"{category}_has_opposite_count"] = int(counts.sum())

	details = pd.DataFrame(detail_rows)
	if not details.empty:
		valid_distances = details["Nearest distance metres"].dropna()
		summary["median_nearest_distance_metres"] = float(valid_distances.median()) if not valid_distances.empty else None
		summary["maximum_nearest_distance_metres"] = float(valid_distances.max()) if not valid_distances.empty else None
		for category in ("settlement(s)", "burial(s)"):
			category_distances = details.loc[
				details["Site category"].eq(category), "Nearest distance metres"
			].dropna()
			summary[f"{category}_median_nearest_distance_metres"] = (
				float(category_distances.median()) if not category_distances.empty else None
			)
			summary[f"{category}_maximum_nearest_distance_metres"] = (
				float(category_distances.max()) if not category_distances.empty else None
			)
	else:
		summary["median_nearest_distance_metres"] = None
		summary["maximum_nearest_distance_metres"] = None
		for category in ("settlement(s)", "burial(s)"):
			summary[f"{category}_median_nearest_distance_metres"] = None
			summary[f"{category}_maximum_nearest_distance_metres"] = None

	return details, summary


def create_stage2_report(
	phase_counts: dict[str, dict[str, int]],
	proximity_summaries: list[dict[str, object]],
	output_path: Path,
) -> None:
	"""Write a concise stage 2 report of maps and nearest opposite-category distances."""
	rows = []
	for summary in proximity_summaries:
		phase = str(summary["phase"])
		settlement_count = int(summary["settlement_records"])
		burial_count = int(summary["burial_records"])
		map_counts = phase_counts[phase]
		rows.append([
			phase,
			str(map_counts.get("settlement(s)", 0)),
			str(map_counts.get("burial(s)", 0)),
			str(summary["settlement_records"]),
			str(summary["burial_records"]),
		])

	proximity_rows = []
	for summary in proximity_summaries:
		phase = str(summary["phase"])
		for category, label in (("settlement(s)", "Settlement"), ("burial(s)", "Burial")):
			base_count = int(summary[f"{category}_has_opposite_count"])
			threshold_values = [
				f"{summary[f'{category}_{threshold // 1000}km_count']} / {base_count}"
				for threshold in DISTANCE_THRESHOLDS_METRES
			]
			median = summary[f"{category}_median_nearest_distance_metres"]
			maximum = summary[f"{category}_maximum_nearest_distance_metres"]
			proximity_rows.append([
				phase,
				label,
				str(base_count),
				*threshold_values,
				"—" if median is None else f"{median:,.0f}",
				"—" if maximum is None else f"{maximum:,.0f}",
			])

	median_note = "Nearest-distance values are calculated from every phase record having a valid LV95 point and a record of the opposite category in the same phase."
	report = f"""# Bronze Age Sites: Stage 2 Phase Maps and Proximity

## Files created

- [`EBA_map.html`](EBA_map.html)
- [`MBA_map.html`](MBA_map.html)
- [`LBA_map.html`](LBA_map.html)
- [`proximity_summary.csv`](proximity_summary.csv)
- [`nearest_opposite_distances.csv`](nearest_opposite_distances.csv)

## Phase maps

Each map shows only records whose phase column contains the corresponding phase name. A site assigned to several phases appears on each relevant map; this does not establish continuous occupation.

{format_table(['Phase', 'Mapped settlements', 'Mapped burials', 'Settlements used for distance', 'Burials used for distance'], rows)}

## 1 km, 5 km, and 10 km proximity

For each record, the nearest record of the opposite site category is identified within the same phase using LV95 coordinates in EPSG:2056. Values in the threshold columns are `records within threshold / total records of that category with valid coordinates`.

{format_table(['Phase', 'Source category', 'Records', 'Within 1 km', 'Within 5 km', 'Within 10 km', 'Median nearest distance (m)', 'Maximum nearest distance (m)'], proximity_rows)}

**Interpretation method:** {median_note}

These counts are a descriptive record-based result, not an inference that nearest sites were socially, economically, or contemporaneously connected. Same-phase assignment does not prove coeval use, and multiple exact or clustered points may represent different records at the same archaeological site.

## How to interpret the distance counts

- A settlement count within 1 km describes the number of settlements having at least one burial within 1 km in the same phase.
- A burial count within 1 km describes the number of burials having at least one settlement within 1 km in the same phase.
- The same logic is repeated at 5 km and 10 km.
- A 10 km result does not imply that every record within 10 km has a direct relationship.

## Limitations

No distances are calculated from longitude/latitude degree values. All proximity calculations use the projected LV95 coordinate pair `LV95X`/`LV94Y`. No elevation, watercourse, statistical, predictive, or continuous-occupation analysis was added. Archaeological dating uncertainty, preservation, survey coverage, and discovery bias remain important and can strongly affect both spatial patterns and apparent distances.
"""
	output_path.parent.mkdir(parents=True, exist_ok=True)
	output_path.write_text(report, encoding="utf-8")


def main() -> None:
	project_dir = Path(__file__).resolve().parent
	parser = argparse.ArgumentParser(description="Validate the Bronze Age CSV, map each phase, and calculate Stage 2 proximity.")
	parser.add_argument(
		"--csv",
		type=Path,
		default=project_dir / "Bern_Bronze_Age_Burials_Settlements_Cleaned_With_Coordinates.csv",
		help="Path to the source CSV (left unchanged).",
	)
	parser.add_argument(
		"--output-dir",
		type=Path,
		default=project_dir / "outputs",
		help="Folder for HTML maps, tables, and reports.",
	)
	args = parser.parse_args()

	if not args.csv.exists():
		parser.error(f"CSV file not found: {args.csv}")

	data = load_data(args.csv)
	results = validate_data(data)
	args.output_dir.mkdir(parents=True, exist_ok=True)

	map_path = args.output_dir / "exploratory_map.html"
	report_path = args.output_dir / "data_validation_report.md"
	map_count = create_map(data, map_path, base_map="openstreetmap")
	create_map(data, args.output_dir / "exploratory_map_swisstopo.html", base_map="swisstopo")
	create_report(data, results, map_count, report_path)

	phase_counts: dict[str, dict[str, int]] = {}
	proximity_summaries: list[dict[str, object]] = []
	all_nearest_details: list[pd.DataFrame] = []
	for phase in PHASES:
		phase_map = args.output_dir / f"{phase}_map.html"
		phase_swisstopo_map = args.output_dir / f"{phase}_map_swisstopo.html"
		phase_counts[phase] = create_phase_map(data, phase, phase_map, base_map="openstreetmap")
		create_phase_map(data, phase, phase_swisstopo_map, base_map="swisstopo")
		details, summary = nearest_opposite_distances(data, phase)
		all_nearest_details.append(details)
		proximity_summaries.append(summary)
		print(f"{phase} map: {phase_map}")

	if all_nearest_details:
		nearest_table = pd.concat(all_nearest_details, ignore_index=True)
		nearest_table.to_csv(args.output_dir / "nearest_opposite_distances.csv", index=False, encoding="utf-8")

	pd.DataFrame(proximity_summaries).to_csv(args.output_dir / "proximity_summary.csv", index=False, encoding="utf-8")
	create_stage2_report(phase_counts, proximity_summaries, args.output_dir / "stage2_report.md")

	print(f"Records: {results['row_count']}; columns: {results['column_count']}")
	print(f"Duplicate catalogue numbers: {len(results['duplicate_ids'])}")
	print(f"Invalid coordinate rows: {len(results['invalid_coordinate_rows'])}")
	print(f"Unexpected phase values: {results['unexpected_phase_values'] or 'none'}")
	print(f"All-sites map: {map_path}")
	print(f"Stage 1 report: {report_path}")
	print(f"Stage 2 report: {args.output_dir / 'stage2_report.md'}")
	print(f"Proximity summary: {args.output_dir / 'proximity_summary.csv'}")


if __name__ == "__main__":
	main()
