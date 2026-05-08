
## v0.6 updates

### Internal/report templates

The Plot Workspace now includes a larger template library:

- Template A - PPFG Well Plan
- Template A2 - Casing Seat / Well Architecture
- Template B - PP Prediction Review
- Template C - 1D MEM / WBS Full Track
- Template D - Safe MW Window
- Template G - MPD/ECD Operational Window
- Template H - Journal/SPE Clean Figure
- Internal Dense PPFG Report
- Management Summary

These presets change track layout, pressure-track title, legend default, grid style and shaded-window behavior. They are generic style templates derived from the uploaded PP/WBS plot-style review and are not direct copies of any published figure.

### Quick Add Point in the single-channel editor

Use **Plot Workspace → Edit one curve** or **Manual Entry & Editing → Edit one curve**.

Workflow:

1. Select the curve/channel, for example `PPexp`.
2. Select the editable depth basis and value unit.
3. Use **Quick add point** to type one depth and one value.
4. Click **Add point**.
5. The point is appended as a manual import batch and the plot refreshes.

The existing row table is now for correcting or deactivating existing points. Database IDs are hidden so you do not need to type or manage them.

# WellPlot Studio

Local Python web app for building clean well-planning plots from pore pressure, fracture gradient, SHMIN, OBG, lithology, formation tops, casing and survey/trajectory data.

The app is designed to run on a locked-down work laptop using Python and a browser. It does not need Node, npm, a cloud service, or admin installation.

## Quick start

### Windows PowerShell

```powershell
cd C:\path\to\wellplot_studio
py -m pip install --user -r requirements.txt
py -m streamlit run app.py
```

### Linux / macOS

```bash
cd /path/to/wellplot_studio
python3 -m pip install --user -r requirements.txt
python3 -m streamlit run app.py
```

Then open the local address shown by Streamlit, normally:

```text
http://localhost:8501
```

## Recommended import order

1. Project & Datum
2. Survey
3. Curves
4. Formations
5. Lithology
6. Casing
7. Plot Workspace
8. Export from the plot preview

Survey import should normally come before bar-based curve imports, because bar-to-SG conversion needs TVD.


## v0.5 workflow update

The main plotting page is now **Plot Workspace**. It keeps the live plot preview on screen while you switch the left-hand dock between:

- Plot setup
- Curve manager
- Edit one curve
- Export notes

This makes it easier to change curve colours, switch channels on/off, or edit one PP/FG/SHMIN channel and immediately see the plot update.

Legend placement is now configurable. For crowded plots with many curves, use **Outside right**. For publication figures, use **Floating custom** or one of the inside-corner positions.

## Supported curve import formats

### Long format

Best format for app use:

```text
Depth, Depth_Type, Curve_Name, Value, Unit, Curve_Type, Scenario
1200, TVDRKB, PPexp, 1.32, sg, PP, Expected
1200, TVDRKB, SHMINexp, 1.58, sg, SHMIN, Expected
1200, TVDRKB, FGExp, 1.72, sg, FG, Expected
1200, TVDRKB, Custom_Bar_Curve, 210.5, bar, Custom, User
```

### Wide format

Common Excel-style format:

```text
Depth, PPexp, PPhigh, SHMINexp, FGExp, OBG
1000, 1.21, 1.35, 1.58, 1.72, 1.95
1200, 1.25, 1.39, 1.62, 1.76, 1.98
```

The import page can convert wide format into long format internally.

## Units

Initial supported pressure units:

- `sg`
- `bar`

Conversions use:

```text
SG = pressure_bar / (0.0980665 × TVDRKB_m)
pressure_bar = SG × 0.0980665 × TVDRKB_m
```

For deviated wells, import the survey first so MD-based data can be converted/interpolated to TVDRKB.

## Datum and depth types

Supported depth types:

- `MD`
- `TVDRKB`
- `TVDSS`
- `TVDMSL`

Datum settings include:

- RKB/KB elevation above MSL
- Water depth
- Seabed TVDRKB
- Default display depth

## Append behaviour

Curve imports are appended as new import batches. Old data is preserved in the SQLite database. If the same curve/depth is imported again, the latest imported point is used for plotting while the older point remains stored.

## Project files

Each project is a local SQLite file:

```text
projects/active_project.sqlite
```

You can create separate projects by changing the database path in the sidebar.

## Exports

The Plot Builder can export:

- PNG, 600 dpi
- PDF
- SVG

PDF and SVG are best for publication/report workflows because they preserve vector lines and text.

## Sample data

Sample CSV files are in the `examples/` folder.

To create a sample project and test plot from the command line:

```bash
python tools/create_sample_project.py
```

This creates:

```text
projects/sample_project.sqlite
output/sample_plot.png
output/sample_plot.pdf
```

## Current limitations

This is an MVP build. Main known limitations:

- Formation, lithology and casing intervals are assumed to be vertical-depth based, not MD-based.
- MD-to-TVD conversion for curve points requires an imported survey.
- Survey interpolation is simple linear interpolation between survey stations.
- Styling is functional but should be refined after comparing against your real plotting examples.
- There is no formal multi-user database; this is intentionally local/single-user.

## Importing exported engineering Excel sheets with title/header/unit rows

Version 0.2 adds an advanced import reader for curves, surveys, formations, lithology and casing.

For files like:

- Row 1 = well/title text
- Row 2 = column headers / curve names
- Row 3 = units such as `m`, `sg`, `bar`
- Row 4 onward = data
- Missing values such as `-999.25`

Use these settings in the importer:

```text
Header row: 2
Units row: 3
Data starts on row: 4
Treat these values as missing/null: -999.25, -999.0, -999, NaN, nan
```

Then choose **Mapped wide format** and map every curve column individually. Each column can be assigned:

- Import yes/no
- Curve name
- Unit: sg or bar
- Depth type: MD / TVDRKB / TVDSS / TVDMSL
- Curve type: PP / SHMIN / FG / OBG / SFG / Inclination / Custom
- Scenario: Expected / High / Low / Base / User / Other
- Track: pressure / inclination / custom

This is the recommended importer for current PP / FG / SHMIN / OBG workbooks where each curve is a separate column.

## Version 0.3 additions

### Start from fresh

Use the **Project tools** expander in the sidebar to either:

- create a new blank `.sqlite` project file, or
- clear imported data from the current project while keeping project details and datum settings.

### Plot templates

The Plot Builder includes several starting templates:

- Research pressure window
- Mud-weight window shaded
- Wellbore-stability window
- Classic dense well-planning
- Curve comparison only

The shaded mud-weight/WBS templates use visible PP and FG curves to shade the approximate usable window. They are intentionally conservative visual templates, not a replacement for engineering interpretation.

### Company logo

Upload a PNG/JPG logo in Plot Builder. It is placed in the upper-right of the exported figure.

### Curve colours

Curve colours can be edited in **Curve Manager**. Use either:

- direct hex values such as `#B22222`, or
- the colour helper picker.

### Manual entry and copy/paste import

Use **Manual Entry & Editing** to paste tables copied from Excel. Current paste options include:

- pasted curve data, long or wide format
- pasted survey data
- direct editing of formation, lithology and casing tables
- targeted correction of existing curve points

For major curve revisions, re-importing is still the safest route because SG/bar equivalents are recalculated during import.

## v0.4 manual channel editor

Use **Manual Entry & Editing → Edit one curve** when you want a Predict-style channel table.

Workflow:

1. Select a curve/channel, for example `PPexp`.
2. Choose the depth basis, normally `TVDRKB`.
3. Choose the editable value unit, `sg` or `bar`.
4. Edit the depth/value table directly.
5. Add new rows at the bottom for new interpretation points.
6. Tick **Delete / deactivate** to remove a point from plotting while preserving import history.
7. Click **Save this curve**.

The table also shows calculated SG and bar columns for reference.


## v0.7 notes

This version adds the missing editing workflow for non-curve data. In **Plot Builder / Plot Workspace**, use the left-side dock options:

- **Edit intervals**: edit formations, formation groups, lithology intervals and casing/hole sections while the plot remains visible.
- **Draw lithology**: manually add lithology intervals by top/base depth, lithology name, colour and pattern. This is intended as a quick manual drawing workflow when lithology has not been imported.
- **Edit survey**: edit survey headers, select the active survey and modify survey station rows.

The lithology track now stays clean by default: interval names are not printed in the narrow lithology column. A separate lithology legend is added to the figure so lithology type, colour and hatch/pattern can be read without cluttering the track. Optional lithology text labels can still be enabled in Plot setup.

### v0.8 mouse-drag lithology drawing

Go to **Plot Builder → Plot Workspace → Draw lithology**. Choose **Mouse drag on chart**, drag a vertical box over the interval on the lithology strip, then click **Add dragged interval**.

If the drag selection does not register, update requirements and restart:

```powershell
py -m pip install --user --upgrade -r requirements.txt
py -m streamlit run app.py
```

The older numeric top/base entry is still available under **Manual top/base entry**.

## v0.9 notes

This build adds a first merge of the previous lithology editor behaviour into the Streamlit version:

- Predict-style lithology overwrite/trim/merge behaviour when drawing new intervals.
- NPD lithology style presets.
- Formation-boundary snapping for drawn lithology intervals.
- Lithology editing tools: split at depth, delete at depth, normalise/merge, and session undo.
- Predict-style lithology CSV export.

This remains a Streamlit/web-interface MVP rather than the full PySide6 desktop lithology editor.
