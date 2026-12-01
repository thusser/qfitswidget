import logging

import cv2  # type: ignore
import numpy as np
import pytest
from astropy.io import fits
from pytestqt.qtbot import QtBot

from qfitswidget import QFitsWidget
from qfitswidget.qfitswidget import BAYER_CODES, ProcessMouseHover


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
