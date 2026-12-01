# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Entries for releases before this file existed were generated from commit subjects.

## [1.3.3] - 2026-12-01

- Compute the percentile cuts from a strided subsample of about 250k pixels instead of sorting the whole frame, which blocked the GUI thread for ~0.3s per image on large frames. The "100%" preset now gives the subsample's min/max. Frames without positive pixels no longer raise.
- Removed: `QFitsWidget.sorted_data`, replaced by `QFitsWidget.cuts_sample` (unsorted).

## [1.3.2] - 2026-12-01

- Fix the centre mark of colour images given as a (3, H, W) cube: it was placed using the cube's first two axes, near the bottom edge.

## [1.3.1] - 2026-12-01

- Fix colour images showing almost black: RGB data were divided by 255 after normalizing. 8-bit RGB is now shown as it is (cuts and stretch are disabled for it anyway), other RGB data use the cuts and stretch.
- Fix the sqrt and asinh stretches, which didn't apply the function to the data. Mono images used to look linear with them; they now get the stretch, and the image is no longer autoscaled after normalizing.

## [1.3.0] - 2026-12-01

- Image overlays: `set_overlay()`, `remove_overlay()`, `clear_overlays()`, `set_overlay_visible()` and `set_overlay_alpha()` draw 2D data layers on top of the image, with their own colormap, range and opacity. NaN is transparent, the values under the mouse go into the text overlay. Hidden together with the other overlays by `show_overlay`.

## [1.2.6] - 2026-11-30

- Hide the colour bar for RGB images, it only applies to a colourmap. It's shown again for the next mono image.

## [1.2.5] - 2026-11-30

- Fix red and blue being swapped for `RGGB`, `BGGR` and `GRBG` images, introduced in 1.2.4: debayering now
  returns RGB, as matplotlib expects, instead of OpenCV's BGR. `GBRG` uses the same conversion as before 1.2.4,
  which was correct.

## [1.2.4] - 2026-11-30

- Debayer `RGGB`, `BGGR` and `GRBG` images (`BAYERPAT`/`COLORTYP`), not only `GBRG`. An unknown pattern no
  longer raises, the image is shown without debayering and a warning is logged. (Red and blue were swapped for
  the new patterns, fixed in 1.2.5.)

## [1.2.0] - 2026-10-04

- Add QImageWidget for raw images, share stretch/cuts controls with QFitsWidget

## [1.1.3] - 2026-09-15

- Responsive Cuts/Stretch/Colormap toolbar: hide labels, then overflow checkboxes

## [1.1.2] - 2026-09-07

- Catch any WCS-formatting failure, not just NaN

## [1.1.1] - 2026-09-07

- Guard hover overlay against NaN WCS coordinates

## [1.1.0] - 2026-09-03

- Remove upper bound on Python version

## [1.0.0] - 2026-06-08

- updated deps

## [0.13.2] - 2026-06-08

- added from __future__ import annotations
- removed from __future__ import annotations everywhere

## [0.13.1] - 2025-12-01

- fixed bug

## [0.13.0] - 2025-12-01

- added missing files
- signals, type hints
- fixed uic errors
- scale rgb images to [0..1]
- qtpy
- cleaning up
- cleaning up for pyside6
- initial conversion

## [0.12.2] - 2025-07-29

- type hints
- versions

## [0.12.1] - 2025-07-07

- migrated to uv

## [0.12.0] - 2025-06-20

- Maintenance release (dependency and metadata updates only).

## [0.11.0] - 2025-06-20

- bumped astropy

## [0.10.1] - 2025-01-07

- python 3.13

## [0.10.0] - 2024-09-24

- right-click menus
- callback methods for menu entries, formatted via jinja2
- configurable menu
- showing a menu works
- updated devs to latest version
- tests

## [0.9.12] - 2024-07-08

- python 3.12

## [0.9.11] - 2023-12-07

- fixed bugs when no WCS is present

## [0.9.10] - 2023-12-07

- Maintenance release (dependency and metadata updates only).

## [0.9.9] - 2023-09-12

- updating deps

## [0.9.8] - 2023-09-06

- Maintenance release (dependency and metadata updates only).

## [0.9.7] - 2023-09-06

- HPLN coordinates

## [0.9.6] - 2023-07-18

- update

## [0.9.5] - 2023-07-18

- changed opencv-python to -headless
- new position angle

## [0.9.4] - 2023-05-05

- added OpenCV dep

## [0.9.3] - 2023-05-05

- GH workflow
- Py3.11 compat and upgraded deps

## [0.9.2] - 2023-05-05

- check for AttributeError

## [0.9.1] - 2022-07-28

- work with poetry

## [0.9.0] - 2022-07-28

- use center of image if CRPIX1/2 is not available
- print rgb values
- enable zoom
- zoom
- zoom options
- working on disabling zoom
- fixed bug with disabling elements
- .
- fixed bug with not plottings caled image
- settings for overlay text
- removed widgets
- zoom image
- making everything faster with blitting
- overlay text tests
- fixed bug
- clim for zoom
- removed debug output
- button to hide overlays
- more settings
- dependencies
- use poetry
- settings
- restructuring
- customizing toolbar
- fixed some bugs
- better compass
- cleaning up
- fixed N/E cross
- draw centre with half cross
- N/E directions arrow
- zoom works
- mouse hover in thread pool
- testing qimage
- changed sorting to stable
- fixed y coord
- testing
- added opencv-python
- rgb works (?)
- mouse events
- toolbar
- working on matplotlib version

## [0.8.2] - 2021-10-15

- reduced size of cut inputs
- check colormap before setting
- added try/except block around call to _trim_image, in case images come in too fast. Need to fix this!
- flip y for RA/Dec calculation

## [0.8.1] - 2021-07-01

- fixed bug with cuts
- handling colour images with axes aligned as (x, y, 3) instead of (3, x, y)
- explicitly cast float to int
- don't scale with cuts if image is uniform
- v0.8
- process new images in a thread
- support for images with Bayer pattern
- added comment

## [0.7.1] - 2021-02-06

- correct cut for RGB images
- moved RGB axis from 2 to 0
- v0.7
- added support for RGB images, if they come as uint8 in a cube with 3 layers
- renamed qfitsview to qfitswidget
- fixed bug when mouse cursor is outside image
- v0.5
- removed debug output
- update zoomed image on new image even without mouse moving
- changed origin of image from upper left to lower left to be consistent with DS9 etc
- disable image controls until first image is displayed
- GitHub workflow for publishing to PyPI
- v0.4
- added mean/max in area
- new mode
- add credit to FA
- cursors
- working on GUI
- created GUI
- renamed QFitsView to qfitsview
- disttools -> setuptoold
- v0.2
- option for using trimsec in scaling of image
- changed default values for cuts and stretch
- fixed current value of pixel
- color of NE cross
- fixed changing cuts after every image
- only draw coordinate system, if wcs is present
- coordinate system
- flip image before displaying it
- fixed world coordinate calcualtion
- more normalization functions
- added log normalization
- added custom cuts
- added colorba
- move cursor with arrow keys, if image has focus
- accept mouse events
- added requirements
- Create .gitignore
- Create LICENSE
- initial commit
