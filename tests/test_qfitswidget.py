import logging
import warnings
from typing import Any

import cv2  # type: ignore
import numpy as np
import pytest
import astropy.units as u
from astropy.coordinates import SkyCoord
from astropy.io import fits
from pytestqt.qtbot import QtBot

from qfitswidget import MenuAction, MenuHeader, QFitsWidget
from qfitswidget.norm import FuncNorm
from qfitswidget.qfitswidget import BAYER_CODES, CenterMarkStyle, ProcessMouseHover, ProcessMouseHoverResult


def _hdu(dtype: str = "uint16") -> fits.PrimaryHDU:
    rng = np.random.default_rng(1)
    return fits.PrimaryHDU(rng.integers(100, 4000, (120, 160)).astype(dtype))


def test_display_and_presets(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    assert widget.scaled_data is not None
    lo99, hi99 = widget.controls.cut_lo, widget.controls.cut_hi
    assert lo99 < hi99
    assert widget.controls.spinLoCut.isHidden()

    widget.controls.cuts_mode = "95.0%"
    assert widget.controls.cut_lo >= lo99 and widget.controls.cut_hi <= hi99
    assert widget.controls.spinLoCut.isHidden()


def test_cuts_from_subsample_of_large_frame(qtbot: QtBot) -> None:
    # large frames are subsampled for the cuts, which must still match the full frame's percentiles
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    data = np.random.default_rng(2).normal(1000.0, 100.0, (2000, 2000)).astype("float32")
    widget.display(fits.PrimaryHDU(data))
    assert widget.cuts_sample is not None and widget.cuts_sample.size < data.size

    widget.controls.cuts_mode = "95.0%"
    lo, hi = np.percentile(data, [5.0, 95.0])
    assert widget.controls.cut_lo == pytest.approx(lo, abs=5.0)
    assert widget.controls.cut_hi == pytest.approx(hi, abs=5.0)


def test_cuts_without_positive_pixels(qtbot: QtBot) -> None:
    # no positive pixel to compute cuts from: keep drawing instead of failing
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(fits.PrimaryHDU(np.full((50, 50), -1.0, dtype="float32")))
    assert widget.cuts_sample is not None and widget.cuts_sample.size == 0
    assert widget.scaled_data is not None


def test_custom_cuts_redraw(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.show()
    widget.display(_hdu())
    widget.controls.cuts_mode = "Custom"
    assert not widget.controls.spinLoCut.isHidden()

    # editing the boxes by hand has to redraw with the new cuts
    widget.controls.spinLoCut.setValue(500)
    widget.controls.spinHiCut.setValue(1000)
    assert widget.norm is not None
    assert (widget.norm.vmin, widget.norm.vmax) == (500, 1000)


def test_stretch_and_colormap(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    for stretch in ["linear", "log", "sqrt", "squared", "asinh"]:
        widget.controls.stretch = stretch
        assert widget.scaled_data is not None
    widget.controls.checkColormapReverse.setChecked(True)
    assert widget.cmap == "gray_r"


def test_uint8_disables_cuts_and_stretch(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu("uint8"))
    assert not widget.controls.comboCuts.isEnabled()
    assert not widget.controls.comboStretch.isEnabled()
    assert widget.controls.comboColormap.isEnabled()


def _mosaic(pattern: str, r: int = 1000, g: int = 2000, b: int = 3000) -> np.ndarray:
    """Bayer mosaic with constant colours, pattern given as the first two rows' first two pixels."""
    values = {"R": r, "G": g, "B": b}
    arr = np.zeros((120, 160), dtype=np.uint16)
    arr[0::2, 0::2] = values[pattern[0]]
    arr[0::2, 1::2] = values[pattern[1]]
    arr[1::2, 0::2] = values[pattern[2]]
    arr[1::2, 1::2] = values[pattern[3]]
    return arr


@pytest.mark.parametrize("pattern", ["RGGB", "BGGR", "GRBG", "GBRG", "rggb "])
def test_debayer_patterns(pattern: str) -> None:
    widget = QFitsWidget.__new__(QFitsWidget)
    rgb = widget._debayer(_mosaic(pattern.strip().upper()), pattern)
    # away from the borders, every pixel must have the mosaic's colours, in RGB order for matplotlib
    centre = rgb[10:-10, 10:-10]
    assert centre.shape[2] == 3
    assert (centre[..., 0] == 1000).all()
    assert (centre[..., 1] == 2000).all()
    assert (centre[..., 2] == 3000).all()


def test_debayer_gbrg_unchanged() -> None:
    # GBRG cameras looked right before 1.2.4 with COLOR_BayerGB2BGR, which is the same code
    assert BAYER_CODES["GBRG"] == cv2.COLOR_BayerGB2BGR


def test_debayer_unknown_pattern_shows_raw(caplog: pytest.LogCaptureFixture) -> None:
    widget = QFitsWidget.__new__(QFitsWidget)
    arr = _mosaic("RGGB")
    with caplog.at_level(logging.WARNING):
        out = widget._debayer(arr, "XYZW")
    assert out is arr
    assert "Unknown Bayer pattern" in caplog.text


def test_display_rggb(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    hdu = fits.PrimaryHDU(_mosaic("RGGB"))
    hdu.header["BAYERPAT"] = "RGGB"
    widget.display(hdu)
    assert widget.data is not None
    assert widget.data.ndim == 3


def test_colorbar_hidden_for_rgb_only(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.show()

    # RGB: no colour bar
    hdu = fits.PrimaryHDU(_mosaic("RGGB"))
    hdu.header["BAYERPAT"] = "RGGB"
    widget.display(hdu)
    assert widget.labelColorbar.isHidden()

    # mono again: colour bar is back
    widget.display(_hdu())
    assert not widget.labelColorbar.isHidden()


def _cloud_map() -> np.ndarray:
    clouds = np.zeros((120, 160))
    clouds[:, 80:] = 1.0
    clouds[:10, :] = np.nan
    return clouds


def test_overlay_drawn_on_top(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    widget.set_overlay("clouds", _cloud_map(), cmap="gray", vmin=0, vmax=1, alpha=0.4)

    # image first, then the overlay, NaN masked so it's transparent
    images = widget.ax.get_images()
    assert len(images) == 2
    assert images[1].get_alpha() == 0.4
    assert np.ma.is_masked(images[1].get_array())
    assert images[1].get_clim() == (0, 1)


def test_overlay_visibility_alpha_and_removal(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    widget.set_overlay("clouds", _cloud_map())
    widget.set_overlay("extinction", _cloud_map() * 2)
    assert len(widget.ax.get_images()) == 3

    widget.set_overlay_visible("extinction", False)
    assert len(widget.ax.get_images()) == 2
    assert list(widget.visible_overlays()) == ["clouds"]

    widget.set_overlay_alpha("clouds", 0.8)
    assert widget.ax.get_images()[1].get_alpha() == 0.8

    widget.remove_overlay("clouds")
    widget.remove_overlay("unknown")
    assert len(widget.ax.get_images()) == 1

    widget.clear_overlays()
    assert widget.overlays == {}


def test_overlay_hidden_with_show_overlay(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    widget.set_overlay("clouds", _cloud_map())
    widget.show_overlay = False
    assert len(widget.ax.get_images()) == 1


def test_overlay_kept_for_next_image_and_rgb(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)

    # set before the first image, without redraw, then display a colour image
    widget.set_overlay("clouds", _cloud_map(), redraw=False)
    hdu = fits.PrimaryHDU(_mosaic("RGGB"))
    hdu.header["BAYERPAT"] = "RGGB"
    widget.display(hdu)
    assert len(widget.ax.get_images()) == 2


def test_overlay_wrong_shape_skipped(qtbot: QtBot, caplog: pytest.LogCaptureFixture) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    with caplog.at_level(logging.WARNING):
        widget.set_overlay("clouds", np.zeros((10, 10)))
    assert len(widget.ax.get_images()) == 1
    assert "not drawing it" in caplog.text

    with pytest.raises(ValueError):
        widget.set_overlay("cube", np.zeros((3, 10, 10)))


def test_overlay_value_under_mouse(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    widget.set_overlay("clouds", _cloud_map(), label="Clouds")
    widget.set_overlay("hidden", _cloud_map(), visible=False)
    widget.mouse_pos = (100.0, 50.0)

    results = []
    task = ProcessMouseHover(widget)
    task.signals.finished.connect(results.append)
    task.run()
    assert results[0].overlay_values == {"Clouds": 1.0}

    # and it's in the text overlay
    widget._update_mouse_over(results[0])
    assert widget._image_text is not None
    assert "Clouds: 1.00" in widget._image_text.get_text()


@pytest.mark.parametrize("func", [np.sqrt, np.arcsinh])
def test_funcnorm_applies_function(func: Any) -> None:
    norm = FuncNorm(func, vmin=1.0, vmax=100.0, clip=True)
    values = np.asarray(norm(np.array([1.0, 25.0, 100.0, 400.0])))
    expected = (func(np.array([1.0, 25.0, 100.0, 100.0])) - func(1.0)) / (func(100.0) - func(1.0))
    np.testing.assert_allclose(values, expected)


def test_rgb_uint8_shown_as_is(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    data = np.zeros((3, 120, 160), dtype=np.uint8)
    data[0] = 200
    data[1, :60] = 255
    widget.display(fits.PrimaryHDU(data))
    assert widget.scaled_data is not None
    assert widget.scaled_data.shape == (120, 160, 3)
    np.testing.assert_allclose(widget.scaled_data[0, 0], [200 / 255, 1.0, 0.0])


def test_rgb_stretched_to_full_range(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    hdu = fits.PrimaryHDU(_mosaic("RGGB"))
    hdu.header["BAYERPAT"] = "RGGB"
    widget.display(hdu)
    widget.controls.cuts_mode = "100.0%"
    scaled = widget.scaled_data
    assert scaled is not None and not np.ma.isMaskedArray(scaled)
    # cuts are 1000 to 3000: red at the bottom, blue at the top, green between
    centre = scaled[10:-10, 10:-10]
    assert centre[..., 0].max() == pytest.approx(0.0)
    assert centre[..., 2].min() == pytest.approx(1.0)
    assert 0.2 < centre[..., 1].mean() < 0.8


def test_mono_not_autoscaled(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu())
    assert widget._image_plot is not None
    assert widget._image_plot.get_clim() == (0.0, 1.0)

    # sqrt: the middle of the cut range is brighter than linear
    widget.controls.cuts_mode = "Custom"
    widget.controls.spinLoCut.setValue(0)
    widget.controls.spinHiCut.setValue(4000)
    widget.controls.stretch = "sqrt"
    assert widget.normalize_data(np.array([1000.0]))[0] == pytest.approx(0.5)


@pytest.mark.parametrize(
    "data",
    [
        np.full((120, 160), 10, dtype=np.uint16),
        np.full((3, 120, 160), 10, dtype=np.uint8),
        np.full((120, 160, 3), 10, dtype=np.uint8),
    ],
    ids=["mono", "rgb-cube", "rgb-last"],
)
def test_center_mark_in_image_centre(qtbot: QtBot, data: np.ndarray) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.center_mark_style = CenterMarkStyle.CIRCLE
    widget.display(fits.PrimaryHDU(data))
    (circle,) = widget._center_artists
    assert circle.center == (80, 60)


def _hdu_with_wcs() -> fits.PrimaryHDU:
    # SIN projection with a 1.5 deg pixel: pixel (100, 50) maps inside the image, pixel (159, 119)
    # maps outside the valid projection domain and gives NaN coordinates
    hdu = _hdu()
    hdu.header["CTYPE1"] = "RA---SIN"
    hdu.header["CTYPE2"] = "DEC--SIN"
    hdu.header["CRPIX1"] = 80.0
    hdu.header["CRPIX2"] = 60.0
    hdu.header["CRVAL1"] = 180.0
    hdu.header["CRVAL2"] = 0.0
    hdu.header["CDELT1"] = -1.5
    hdu.header["CDELT2"] = 1.5
    return hdu


def test_mouse_moved_drops_non_finite_wcs(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu_with_wcs())

    class Event:
        def __init__(self, x: float, y: float) -> None:
            self.xdata = x
            self.ydata = y
            self.inaxes = widget.ax

    widget._mouse_moved(Event(100.0, 50.0))
    widget.mouse_over_thread_pool.waitForDone(2000)
    assert widget.mouse_pos_wcs is not None
    assert np.isfinite(widget.mouse_pos_wcs.ra.deg)

    widget._mouse_moved(Event(159.0, 119.0))
    widget.mouse_over_thread_pool.waitForDone(2000)
    assert widget.mouse_pos_wcs is None


def test_format_template_handles_missing_or_non_finite_wcs(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)

    def callback(pixel: Any, wcs: Any) -> None:
        pass

    widget.set_menu([MenuHeader("RA: {{wcs.ra|hms}}, Dec: {{wcs.dec|dms}}"), MenuAction("go", callback)])  # type: ignore[arg-type]
    entry = widget._menu_entries[0]
    assert isinstance(entry, MenuHeader)
    template = entry.text

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        widget.mouse_pos_wcs = None
        assert widget._format_template(template) == "RA: --, Dec: --"
        widget.mouse_pos_wcs = SkyCoord(ra=np.nan * u.deg, dec=np.nan * u.deg)
        assert widget._format_template(template) == "RA: --, Dec: --"
        # a finite value can still trip astropy's sexagesimal formatter under warnings-as-errors
        widget.mouse_pos_wcs = SkyCoord(ra=180.0 * u.deg, dec=0.0 * u.deg)
        assert widget._format_template(template) == "RA: --, Dec: +00:00:00.0"

    # with normal warning filters an ordinary position still formats
    widget.mouse_pos_wcs = SkyCoord(ra=10.0 * u.deg, dec=20.0 * u.deg)
    assert widget._format_template(template) == "RA: 00:40:00.0, Dec: +20:00:00.0"


def test_mouse_over_without_finite_wcs_omits_wcs_line(qtbot: QtBot) -> None:
    widget = QFitsWidget()
    qtbot.addWidget(widget)
    widget.display(_hdu_with_wcs())
    widget.mouse_pos = (100.0, 50.0)
    widget.mouse_pos_wcs = SkyCoord(ra=np.nan * u.deg, dec=np.nan * u.deg)

    results: list[ProcessMouseHoverResult] = []
    task = ProcessMouseHover(widget)
    task.signals.finished.connect(results.append)
    task.run()

    with warnings.catch_warnings():
        warnings.simplefilter("error", RuntimeWarning)
        widget._update_mouse_over(results[0])
    assert widget._image_text is not None
    text = widget._image_text.get_text()
    assert "X/Y: 100.0 / 50.0" in text
    assert "RA/Dec" not in text
