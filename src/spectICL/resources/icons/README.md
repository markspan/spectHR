# spectHR icons

Line icons on a 24×24 grid, drawn in one stroke colour (`#4a7fc9`, the theme's
`PALETTE.icon`) with the occasional red accent (`#d0454a`, `PALETTE.icon_accent`).
Faded strokes (opacity 0.4 to 0.65) give depth; filled dots mark the point of
interest. These are the only colours an icon may use: `spectICL/icons.py`
recolours them by substitution (the grey disabled state, for one), and
`tests/test_icons_qt.py` rejects any other colour.

Load an icon through `spectICL.icons`, never by path:

```python
from spectICL.icons import Icon, load_icon
button.setIcon(load_icon(Icon.SETTINGS_SAVE))
```

Adding an icon: draw the SVG in the style above, save it here as
`<name>.svg` and add a matching member to `spectICL.icons.Icon`.

## Credits

The style, and the icons below, come from the sister project
[Alakazam](https://github.com/markspan/alakazam) (`src/Icons/`, commit
`3c431dc`), by the same author, who licenses them to spectHR under
GPL-2.0-only, spectHR's own licence (Alakazam itself is GPL-2.0-only too).
They are copied unchanged under a spectHR name:

| spectHR icon | Alakazam original |
|---|---|
| `settings_load.svg` | `OpenWorkspace.svg` |
| `settings_save.svg` | `SaveWorkspace.svg` |
| `settings_edit.svg` | `Settings.svg` |
| `directories.svg` | `ViewTabs.svg` |
| `help.svg` | `Help.svg` |
| `releases.svg` | `Update.svg` |
| `export_results.svg` | `ExportGrandAverages.svg` |
| `export_plots.svg` | `ExportSpectral.svg` |
| `psd.svg` | `SpectralMeasure.svg` |
| `spectrogram.svg` | `TimeFrequency.svg` |
| `layout.svg` | `ViewGrid.svg` |
| `epochs.svg` | `DefineBins.svg` |
| `retrigger.svg` | `ArtefactDetect.svg` |

All other icons were drawn for spectHR in the same style.
