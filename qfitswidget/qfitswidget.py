from __future__ import annotations
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, Any, Protocol
import jinja2
import numpy as np
import numpy.typing as npt
from astropy.coordinates import SkyCoord
from astropy.io import fits
from astropy.wcs import WCS
import astropy.units as u
from qtpy import QtCore, QtWidgets, QtGui  # type: ignore
import matplotlib.pyplot as plt
from astropy.wcs.utils import pixel_to_skycoord
from matplotlib import colors
from matplotlib.artist import Artist
from matplotlib.backend_bases import MouseButton
from matplotlib.cm import ScalarMappable
from matplotlib.colors import Normalize
from matplotlib.image import AxesImage
from matplotlib.lines import Line2D
from matplotlib.patches import FancyArrow, Circle
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.text import Text
from qfitswidget.qt.fitswidget_ui import Ui_FitsWidget
from qfitswidget.navigationtoolbar import NavigationToolbar
from qfitswidget.norm import FuncNorm
from qfitswidget.stretchcontrols import StretchControls

log = logging.getLogger(__name__)

# the cuts only need percentiles: a strided subsample of about this many pixels is plenty for display
_CUTS_SAMPLE_SIZE = 250_000

plt.style.use("dark_background")


class CenterMarkStyle(Enum):
    FULL_CROSS = "Cross"
    HALF_CROSS = "Half cross"
    CIRCLE = "Circle"


@dataclass
class ImageOverlay:
    """A data layer drawn on top of the image, e.g. a cloud map. NaN pixels are transparent."""

    data: npt.NDArray[np.floating[Any]]
    cmap: str = "viridis"
    vmin: float | None = None
    vmax: float | None = None
    alpha: float = 0.5
    visible: bool = True
    label: str = ""


@dataclass
class ProcessMouseHoverResult:
    x: float
    y: float
    value: npt.NDArray[np.floating[Any]]
    mean: float
    maxi: float
    cut: np.ndarray
    overlay_values: dict[str, float] = field(default_factory=dict)


class ProcessMouseHoverSignals(QtCore.QObject):  # type: ignore
    finished = QtCore.Signal(ProcessMouseHoverResult)


class ProcessMouseHover(QtCore.QRunnable):  # type: ignore
    def __init__(self, fits_widget: QFitsWidget):
        QtCore.QRunnable.__init__(self)
        self.signals = ProcessMouseHoverSignals()
        self.fits_widget = fits_widget
        self.x = fits_widget.mouse_pos[0]
        self.y = fits_widget.mouse_pos[1]
        self.wcs = fits_widget.wcs
        self.data = fits_widget.data
        self.overlays = fits_widget.visible_overlays()

    def run(self) -> None:
        if self.data is None:
            return

        # value
        iy, ix = int(self.y), int(self.x)
        value = self.data[iy, ix, :] if len(self.data.shape) == 3 else np.array([self.data[iy, ix]])

        # values of the visible overlays
        overlay_values = {
            (o.label or name): float(o.data[iy, ix])
            for name, o in self.overlays.items()
            if 0 <= iy < o.data.shape[0] and 0 <= ix < o.data.shape[1]
        }

        # mean / max
        if len(self.data.shape) == 2:
            cut = self.data[iy - 10 : iy + 11, ix - 10 : ix + 11]
        else:
            cut = self.data[iy - 10 : iy + 11, ix - 10 : ix + 11, :]

        # calculate and show
        try:
            if any([d == 0 for d in cut.shape]):
                raise ValueError
            mean = np.mean(cut)
            maxi = np.max(cut)
        except ValueError:
            mean, maxi = 0, 0

        # zoom
        cut_normed = self.fits_widget.normalize_data(cut)

        # emit
        self.signals.finished.emit(
            ProcessMouseHoverResult(
                x=self.x,
                y=self.y,
                value=value,
                mean=mean,
                maxi=maxi,
                cut=cut_normed,
                overlay_values=overlay_values,
            )
        )

        # no idea why, but it's a good idea to sleep a little before we finish
        time.sleep(0.01)


class MenuEntry:
    pass


@dataclass
class MenuHeader(MenuEntry):
    """A header in the menu."""

    text: str


@dataclass
class MenuAction(MenuEntry):
    """A header in the menu."""

    text: str
    callback: Callable[[], tuple[tuple[float, float], WCS]]


class MenuSeparator(MenuEntry):
    pass


class CanNormalize(Protocol):
    def __call__(
        self, value: npt.NDArray[np.floating[Any]], clip: bool | None = None
    ) -> npt.NDArray[np.floating[Any]]: ...


class QFitsWidget(QtWidgets.QWidget, Ui_FitsWidget):  # type: ignore
    """PyQt Widget for displaying FITS images."""

    """Signal emitted when new cuts have been calculated."""
    calculatedCuts = QtCore.Signal(int, int)

    def __init__(self, parent: QtWidgets.QWidget | None = None):
        """Init new widget."""
        QtWidgets.QWidget.__init__(self, parent)
        self.setupUi(self)  # type: ignore

        # store hdu and (scaled) data
        self.hdu: fits.PrimaryHDU | None = None
        self.data: npt.NDArray[np.floating[Any]] | None = None
        self.trimmed_data: npt.NDArray[np.floating[Any]] | None = None
        self.cuts_sample: npt.NDArray[np.floating[Any]] | None = None
        self.scaled_data: npt.NDArray[np.floating[Any]] | None = None
        self.pixmap = None
        self.cuts = None
        self.wcs = None
        self.position_angle = None
        self.mirrored = None
        self.mouse_pos = (0.0, 0.0)
        self.mouse_pos_wcs: SkyCoord | None = None
        self.cmap: str | None = None
        self.norm: Normalize | None = None
        self._image_plot: AxesImage | None = None
        self._image_text: Text | None = None
        self._image_cache = None
        self._center_artists: list[Artist] = []
        self._directions_artists: list[Artist] = []
        self._zoom_artist: Artist | None = None
        self._overlays: dict[str, ImageOverlay] = {}

        # options
        self._show_overlay = True
        self._text_overlay_visible = True
        self._text_overlay_color = "white"
        self._center_mark_visible = True
        self._center_mark_color = "red"
        self._center_mark_style = CenterMarkStyle.HALF_CROSS
        self._center_mark_size = 30
        self._directions_visible = True
        self._directions_color = "white"
        self._zoom_visible = True
        self._menu_entries: list[MenuEntry] = []

        # Qt canvas
        self.figure, self.ax = plt.subplots()
        self.ax.axis("off")
        self.canvas = FigureCanvas(self.figure)
        self.tools = NavigationToolbar(self, self.canvas, self.widgetTools, coordinates=False)
        self.widgetCanvas.layout().addWidget(self.canvas)
        self.widgetTools.layout().addWidget(self.tools)

        # mouse
        self.canvas.mpl_connect("motion_notify_event", self._mouse_moved)
        self.canvas.mpl_connect("button_press_event", self._mouse_clicked)
        self.canvas.mpl_connect("draw_event", self._draw_handler)

        # zoom
        self.ax_zoom = self.figure.add_axes((0.8, 0.8, 0.15, 0.15))
        self.ax_zoom.set_aspect("equal")
        self.ax_zoom.patch.set_alpha(0.01)
        self.ax_zoom.axis("off")

        # display controls, trimsec is ours and goes into the controls' overflow menu first
        self.checkTrimSec = QtWidgets.QCheckBox("trimsec", self)
        self.checkTrimSec.setEnabled(False)
        self.checkTrimSec.setChecked(True)
        self.controls = StretchControls(
            ["100.0%", "99.9%", "99.0%", "95.0%", "Custom"],
            ["linear", "log", "sqrt", "squared", "asinh"],
            spin_modes=["Custom"],
            extra_checks=[self.checkTrimSec],
            parent=self,
        )
        self.controls.cuts_mode = "99.9%"
        self.controls.stretch = "sqrt"
        self.controls.colormap = "gray"
        self.verticalLayout.addWidget(self.controls)

        # mouse over update thread pool
        self.mouse_over_thread_pool = QtCore.QThreadPool()
        self.mouse_over_thread_pool.setMaxThreadCount(1)

        # signals
        self.checkTrimSec.stateChanged.connect(self._trim_image)
        self.controls.changed.connect(self._draw_image)

    def display(self, hdu: fits.PrimaryHDU) -> None:
        """Display image from given HDU.

        Args:
            hdu: HDU to show image from.
        """

        # store HDU and create WCS
        self.hdu = hdu
        self.wcs = WCS(hdu.header)

        # check
        if self.hdu is None or self.wcs is None:
            return

        # get position angle and check whether image was mirrored
        if (
            "CRPIX1" in self.hdu.header
            and "CRPIX2" in self.hdu.header
            and "CTYPE1" in self.hdu.header
            and self.hdu.header["CTYPE1"]
            and "CTYPE2" in self.hdu.header
            and self.hdu.header["CTYPE2"]
        ):
            cx, cy = self.hdu.header["CRPIX1"], self.hdu.header["CRPIX2"]
            coord = self.wcs.pixel_to_world(cx, cy)
            coord_up = self.wcs.pixel_to_world(cx, cy + 10)
            coord_left = self.wcs.pixel_to_world(cx - 10, cy)
            pa_up = coord.position_angle(coord_up).wrap_at(360 * u.deg)
            pa_left = coord.position_angle(coord_left).wrap_at(360 * u.deg)
            self.position_angle = -pa_up.to(u.deg).value
            self.mirrored = pa_up - pa_left > 0

        # do we have a bayer matrix given?
        if "BAYERPAT" in self.hdu.header or "COLORTYP" in self.hdu.header:
            # check layers
            if len(self.hdu.data.shape) != 2:
                raise ValueError("Invalid data format.")

            # got a bayer pattern
            pattern = self.hdu.header["BAYERPAT" if "BAYERPAT" in self.hdu.header else "COLORTYP"]

            # debayer iamge
            self.data = self._debayer(self.hdu.data, pattern)

        else:
            self.data = self.hdu.data

        # 3D, i.e. color, image?
        if len(self.data.shape) == 3:
            # we need three images of uint8 format
            if self.data.shape[0] != 3 and self.data.shape[2] != 3:
                raise ValueError("Data cubes only supported with three layers, which are interpreted as RGB.")
            if self.data.shape[0] == 3:
                # move axis
                self.data = np.moveaxis(self.data, 0, 2)

        # for INT8 images, we don't need cuts
        is_int8 = self.data.dtype == np.uint8

        # colour image?
        is_color = len(self.data.shape) == 3 and self.data.shape[2] == 3

        # enable GUI elements, only important for first image after start
        self.controls.set_cuts_enabled(not is_int8)
        self.controls.set_stretch_enabled(not is_int8)
        self.controls.set_colormap_enabled(not is_color)

        # a colour bar only makes sense for a colourmap, not for RGB
        self.labelColorbar.setVisible(not is_color)
        self.checkTrimSec.setEnabled(True)

        # draw image
        self._trim_image()

    def _draw_handler(self, draw_event: Any) -> None:
        self._image_cache = self.canvas.copy_from_bbox(self.figure.bbox)

    @QtCore.Slot(int)  # type: ignore
    def _trim_image(self) -> None:
        # cut trimsec
        self.trimmed_data = self._trimsec(self.hdu, self.data) if self.checkTrimSec.isChecked() else self.data

        # positive pixels of a strided subsample, for the cuts; sorting the full frame took ~0.3s per image
        if self.trimmed_data is None:
            self.cuts_sample = None
        else:
            ny, nx = self.trimmed_data.shape[:2]
            step = max(1, int(np.sqrt(ny * nx / _CUTS_SAMPLE_SIZE)))
            sample = self.trimmed_data[::step, ::step]
            self.cuts_sample = sample[sample > 0]

        # draw it
        self._draw_image()

    @QtCore.Slot(str)  # type: ignore
    @QtCore.Slot(int)  # type: ignore
    @QtCore.Slot(float)  # type: ignore
    def _draw_image(self) -> None:
        if self.trimmed_data is None:
            return

        # cuts
        self._evaluate_cuts_preset()
        vmin = self.controls.cut_lo
        vmax = self.controls.cut_hi

        # get normalization
        stretch = self.controls.stretch
        if stretch == "linear":
            self.norm = colors.Normalize(vmin=vmin, vmax=vmax, clip=True)
        elif stretch == "log":
            self.norm = colors.LogNorm(vmin=vmin, vmax=vmax, clip=True)
        elif stretch == "sqrt":
            self.norm = FuncNorm(np.sqrt, vmin=vmin, vmax=vmax, clip=True)
        elif stretch == "squared":
            self.norm = colors.PowerNorm(2, vmin=vmin, vmax=vmax, clip=True)
        elif stretch == "asinh":
            self.norm = FuncNorm(np.arcsinh, vmin=vmin, vmax=vmax, clip=True)
        else:
            raise ValueError("Invalid stretch")

        # normalize data
        self.scaled_data = self.normalize_data(self.trimmed_data) if self.trimmed_data is not None else None

        # get name of colormap
        self.cmap = self.controls.colormap

        # get colormap
        cm = ScalarMappable(norm=self.norm, cmap=plt.get_cmap(self.cmap))

        # create colorbar image
        colorbar = QtGui.QImage(1, 256, QtGui.QImage.Format.Format_ARGB32)
        for i, f in enumerate(np.linspace(vmin, vmax, 256)):
            rgba = cm.to_rgba(f, bytes=True)
            c = QtGui.QColor(*rgba)
            colorbar.setPixelColor(0, i, c)

        # set colorbar
        self.labelColorbar.setPixmap(QtGui.QPixmap(colorbar))

        # clear axis
        self.ax.cla()
        while len(self.ax.artists) > 0:
            self.ax.artists[0].remove()
        while len(self.figure.artists) > 0:
            self.figure.artists[0].remove()
        while len(self.figure.texts) > 0:
            self.figure.texts[0].remove()
        if self._zoom_artist:
            self._zoom_artist.remove()
            self._zoom_artist = None
            self.ax_zoom.cla()
            self.ax_zoom.axis("off")

        # RGB?
        rgb = len(self.scaled_data.shape) == 3

        # no empty axis?
        if not any([d == 0 for d in self.scaled_data.shape]):
            # plot
            with plt.style.context("dark_background"):
                # the data are normalized already, so no autoscaling
                self._image_plot = self.ax.imshow(
                    self.scaled_data,
                    cmap=None if rgb else self.cmap,
                    vmin=None if rgb else 0.0,
                    vmax=None if rgb else 1.0,
                    interpolation="nearest",
                    origin="lower",
                )
            self.ax.axis("off")
            self.figure.subplots_adjust(0, 0.005, 1, 1)

            # image overlays, drawn with the image, so they are part of the cached background for blitting
            if self._show_overlay:
                self._draw_image_overlays()

        # draw
        self.canvas.draw()

        # overlay
        if self._show_overlay:
            if self._center_mark_visible:
                self._draw_center(True)
            if self._directions_visible:
                self._draw_directions(True)
            if self._text_overlay_visible:
                self._draw_text_overlay("", True)
            if self._zoom_visible:
                self._draw_zoom(None, True)

        # blit image
        self.canvas.blit(self.figure.bbox)

    def _draw_image_overlays(self) -> None:
        if self.scaled_data is None:
            return
        shape = self.scaled_data.shape[:2]
        for name, overlay in self.visible_overlays().items():
            if overlay.data.shape != shape:
                log.warning("Overlay %r has shape %s, image has %s, not drawing it.", name, overlay.data.shape, shape)
                continue
            self.ax.imshow(
                np.ma.masked_invalid(overlay.data),
                cmap=overlay.cmap,
                norm=colors.Normalize(vmin=overlay.vmin, vmax=overlay.vmax),
                alpha=overlay.alpha,
                interpolation="nearest",
                origin="lower",
            )

    def _draw_text_overlay(self, text: str, initial: bool = False) -> None:
        if initial:
            self._image_text = self.figure.text(
                0.01, 0.98, "", fontsize=10, c=self._text_overlay_color, va="top", animated=True
            )

        # draw text
        if self._image_text is not None:
            self._image_text.set_text(text)
            self.ax.draw_artist(self._image_text)

    def _draw_center(self, initial: bool = False) -> None:
        if initial and self.hdu is not None and self.hdu.header is not None and self.data is not None:
            # get center position, from the displayed data: the HDU's may be a (3, H, W) colour cube
            if "CRPIX1" in self.hdu.header and "CRPIX2" in self.hdu.header:
                x, y = self.hdu.header["CRPIX1"], self.hdu.header["CRPIX2"]
            else:
                x, y = self.data.shape[1] // 2, self.data.shape[0] // 2

            # size
            ms = self._center_mark_size
            ms2 = ms * 2

            # init
            self._center_artists = []

            # (half) cross?
            if self._center_mark_style in [CenterMarkStyle.HALF_CROSS, CenterMarkStyle.FULL_CROSS]:
                # first two lines for half cross
                self._center_artists.append(
                    Line2D([x + ms, x + ms2], [y, y], color=self._center_mark_color, transform=self.ax.transData)
                )
                self._center_artists.append(
                    Line2D([x, x], [y + ms, y + ms2], color=self._center_mark_color, transform=self.ax.transData)
                )

                # full cross?
                if self._center_mark_style == CenterMarkStyle.FULL_CROSS:
                    self._center_artists.append(
                        Line2D([x - ms, x - ms2], [y, y], color=self._center_mark_color, transform=self.ax.transData)
                    )
                    self._center_artists.append(
                        Line2D([x, x], [y - ms, y - ms2], color=self._center_mark_color, transform=self.ax.transData)
                    )

            elif self._center_mark_style == CenterMarkStyle.CIRCLE:
                self._center_artists.append(
                    Circle((x, y), ms, fill=False, color=self._center_mark_color, transform=self.ax.transData)
                )

            # add them
            for a in self._center_artists:
                self.ax.add_artist(a)

        # draw them
        for a in self._center_artists:
            self.ax.draw_artist(a)

    def _draw_directions(self, initial: bool = False) -> None:
        if self.position_angle is None:
            return

        if initial:
            # size and stuff
            length = 20
            text = 35
            x, y = 50, 50
            angle_n = np.radians(self.position_angle)
            self._directions_artists = []

            # N line
            w, h = length * np.sin(angle_n), length * np.cos(angle_n)
            self._directions_artists.append(
                FancyArrow(x, y, w, h, width=0.2, head_width=5, transform=None, color=self._directions_color)
            )

            # draw N text
            w, h = -text * np.sin(angle_n), -text * np.cos(angle_n)
            self._directions_artists.append(
                Text(x - w, y - h, "N", ha="center", va="center", transform=None, c=self._directions_color)
            )

            # E line
            angle_e = angle_n - (np.pi / 2 if self.mirrored else -np.pi / 2)
            w, h = -length * np.sin(angle_e), -length * np.cos(angle_e)
            self._directions_artists.append(
                FancyArrow(x, y, w, h, width=0.2, head_width=5, transform=None, color=self._directions_color)
            )

            # draw E text
            w, h = -text * np.sin(angle_e), -text * np.cos(angle_e)
            self._directions_artists.append(
                Text(x + w, y + h, "E", ha="center", va="center", transform=None, c=self._directions_color)
            )

            # add them
            for a in self._directions_artists:
                self.figure.add_artist(a)

        # draw them
        for a in self._directions_artists:
            self.figure.draw_artist(a)

    def _draw_zoom(self, data: npt.NDArray[np.floating[Any]] | None = None, initial: bool = False) -> None:
        if not self.ax_zoom:
            return

        # no data
        if data is None:
            data = np.zeros((11, 11))

        # RGB?
        rgb = len(data.shape) == 3

        # no empty axis?
        if not any([d == 0 for d in data.shape]):
            # clim?
            vmin, vmax = self._image_plot.get_clim() if self._image_plot is not None else (0, 1)

            # plot
            with plt.style.context("dark_background"):
                self._zoom_artist = self.ax_zoom.imshow(
                    data,
                    cmap=None if rgb else self.cmap,
                    interpolation="nearest",
                    origin="lower",
                    vmin=vmin,
                    vmax=vmax,
                    animated=True,
                )
                self.ax_zoom.draw_artist(self._zoom_artist)

    def normalize_data(self, data: npt.NDArray[np.floating[Any]]) -> npt.NDArray[np.floating[Any]]:
        if self.norm is None:
            raise ValueError("No normalization available")
        # for RGB data, we need to normalize manually, since it's not done by imshow; imshow wants 0..1 and has no
        # use for masked pixels there. 8-bit RGB is already made for display (cuts and stretch are disabled for it)
        if len(data.shape) == 3:
            if data.dtype == np.uint8:
                return data / 255.0
            return np.ma.filled(self.norm(data), 0.0)
        else:
            return self.norm(data)

    def _evaluate_cuts_preset(self) -> None:
        """When the cuts preset has changed, calculate the new cuts"""

        # get preset
        preset = self.controls.cuts_mode
        if preset == "Custom":
            # the user enters the cuts, the controls show the spin boxes
            return

        # get percentage
        percent = float(preset[:-1])

        # discard (100 - percent)% of the pixels at both ends
        if self.cuts_sample is None or self.cuts_sample.size == 0:
            return
        lo, hi = np.percentile(self.cuts_sample, [100.0 - percent, percent])
        self.controls.set_cut_values(float(lo), float(hi))

    def _mouse_moved(self, event: Any) -> None:
        """Called, whenever the mouse is moved.

        Args:
            event: MPL event
        """

        # get x/y
        x, y = event.xdata, event.ydata

        # only main axes!
        if event.inaxes != self.ax or x is None or y is None:
            return

        # store position
        self.mouse_pos = (float(x), float(y))

        # convert to RA/Dec and store it
        try:
            self.mouse_pos_wcs = pixel_to_skycoord(x, y, self.wcs)
        except (ValueError, AttributeError):
            self.mouse_pos_wcs = None

        # start in thread
        t = ProcessMouseHover(self)
        t.signals.finished.connect(self._update_mouse_over)
        self.mouse_over_thread_pool.tryStart(t)

    def _format_template(self, template: str) -> str:
        environment = jinja2.Environment()
        environment.filters["hms"] = lambda value: value.to_string(unit=u.hourangle, sep=":", pad=True, precision=1)
        environment.filters["dms"] = lambda value: value.to_string(
            unit=u.degree, sep=":", pad=True, alwayssign=True, precision=1
        )
        tpl = environment.from_string(template)
        return tpl.render(pixel=self.mouse_pos, wcs=self.mouse_pos_wcs)

    def _mouse_clicked(self, event: Any) -> None:
        if event.button is MouseButton.RIGHT:
            # if no menu is set, quit here
            if len(self._menu_entries) == 0:
                return

            # create menu
            menu = QtWidgets.QMenu(self)

            # loop entries
            for entry in self._menu_entries:
                # format text
                text = ""
                if isinstance(entry, MenuHeader) or isinstance(entry, MenuAction):
                    text = self._format_template(entry.text)

                # add entry
                if isinstance(entry, MenuSeparator):
                    menu.addSeparator()
                elif isinstance(entry, MenuHeader):
                    menu.addSection(text)
                elif isinstance(entry, MenuAction):
                    action = QtWidgets.QAction(text, self)
                    action.setData((entry.callback, self.mouse_pos, self.mouse_pos_wcs))
                    menu.addAction(action)

            # connect slot and show menu
            menu.triggered.connect(self._menu_action_clicked)
            menu.exec_(QtGui.QCursor.pos())

    @QtCore.Slot(QtGui.QAction)  # type: ignore
    def _menu_action_clicked(self, action: QtGui.QAction) -> None:
        """Run callback for menu click."""
        callback, pixel, wcs = action.data()
        callback(pixel, wcs)

    @QtCore.Slot(ProcessMouseHoverResult)  # type: ignore
    @QtCore.Slot(float, float, np.ndarray, float, float, np.ndarray)  # type: ignore
    def _update_mouse_over(
        self,
        result: ProcessMouseHoverResult,
    ) -> None:
        # if cached image exists, show it
        if self._image_cache is not None:
            self.canvas.restore_region(self._image_cache)

        if self._show_overlay:
            if self._text_overlay_visible and self.hdu is not None:
                # update text overlay
                text = f"X/Y: {result.x:.1f} / {result.y:.1f}\n"

                # WCS? -- Angle.to_string() can hit astropy's own "invalid value encountered in
                # do_format" RuntimeWarning even for perfectly ordinary, finite coordinates (e.g.
                # exactly 180.0 deg, or values right at a 24h/60m/60s sexagesimal rollover boundary
                # -- reproducible with plain SkyCoord(ra=180*u.deg, ...).ra.to_string(u.hour)).
                # Under pyobs-core's global warnings.filterwarnings("error", category=RuntimeWarning)
                # that becomes a real exception, which would otherwise abort this whole method
                # before the overlay is ever drawn or blitted -- so just drop the WCS line on any
                # formatting failure instead of guessing which coordinate values are "safe"
                if "CTYPE1" in self.hdu.header and self.mouse_pos_wcs is not None:
                    try:
                        if "RA---TAN" in self.hdu.header["CTYPE1"]:
                            text += (
                                f"RA/Dec: {self.mouse_pos_wcs.ra.to_string(u.hour, precision=1)} / "
                                f"{self.mouse_pos_wcs.dec.to_string(precision=1)}\n"
                            )
                        elif "HPLN-TAN" in self.hdu.header["CTYPE1"]:
                            text += (
                                f"Tx/Ty: {self.mouse_pos_wcs.Tx.to_string(precision=1)} / "
                                f"{self.mouse_pos_wcs.Ty.to_string(precision=1)}\n"
                            )
                    except Exception:
                        pass

                # more
                val = ", ".join([f"{v:.1f}" for v in result.value])
                text += f"Pixel value: {val}\n"
                text += f"Area mean/max: {result.mean:.1f} / {result.maxi:.1f}\n"
                for label, v in result.overlay_values.items():
                    text += f"{label}: {v:.2f}\n"
                self._draw_text_overlay(text)

            if self._center_mark_visible:
                self._draw_center()

            if self._directions_visible:
                self._draw_directions()

            if self._zoom_visible:
                self._draw_zoom(result.cut)

        # draw it
        self.canvas.blit(self.figure.bbox)
        self.canvas.flush_events()

        # draw
        # self.canvas_zoom.draw()

    def _trimsec(
        self, hdu: fits.ImageHDU, data: npt.NDArray[np.floating[Any]] | None = None
    ) -> npt.NDArray[np.floating[Any]]:
        """Trim an image to TRIMSEC.

        Args:
            hdu: HDU to take data from.
            data: If given, take this instead of data from HDU.

        Returns:
            Numpy array with image data.
        """

        # no data?
        if data is None:
            if self.hdu is not None and self.hdu.data is not None:
                data = self.hdu.data.copy()
            else:
                raise ValueError("No data.")

        # keyword not given?
        if "TRIMSEC" not in hdu.header:
            # return whole data
            return data

        # get value of section
        sec = hdu.header["TRIMSEC"]

        # split values
        s = sec[1:-1].split(",")
        x = s[0].split(":")
        y = s[1].split(":")

        # set everything else to NaN
        x0 = int(x[0]) - 1
        x1 = int(x[1])
        y0 = int(y[0]) - 1
        y1 = int(y[1])
        data[:, :x0] = 0
        data[:, x1:] = 0
        data[:y0, :] = 0
        data[y1:, :] = 0

        # return data
        return data

    def _debayer(self, arr: npt.NDArray[Any], pattern: str) -> npt.NDArray[Any]:
        """Interpolate a Bayer mosaic into RGB, preserving the original integer precision."""
        pattern = str(pattern).strip().upper()
        if pattern not in ("RGGB", "BGGR", "GRBG", "GBRG"):
            log.warning("Unknown Bayer pattern %r, showing image without debayering.", pattern)
            return arr
        if arr.dtype.kind != "u" or arr.dtype.itemsize not in (1, 2):
            raise TypeError("Bayer images must have uint8 or uint16 samples.")

        rgb = np.zeros((*arr.shape, 3), dtype=arr.dtype)
        if min(arr.shape) < 3:
            return rgb

        # Widen before averaging up to four samples. Each window is centred one pixel inside the image.
        windows = np.lib.stride_tricks.sliding_window_view(arr.astype(np.uint32), (3, 3))
        for index, colour in enumerate(pattern):
            row, col = divmod(index, 2)
            sites = np.s_[1 - row :: 2, 1 - col :: 2]
            pixels = windows[sites]
            out = rgb[1:-1, 1:-1][sites]
            horizontal = pixels[..., 1, 0] + pixels[..., 1, 2]
            vertical = pixels[..., 0, 1] + pixels[..., 2, 1]
            if colour == "G":
                # At a green site the other colour on this row determines the horizontal channel.
                channel = 0 if pattern[2 * row + 1 - col] == "R" else 2
                out[..., 1] = pixels[..., 1, 1]
                out[..., channel] = (horizontal + 1) // 2
                out[..., 2 - channel] = (vertical + 1) // 2
            else:
                channel = 0 if colour == "R" else 2
                diagonal = pixels[..., 0, 0] + pixels[..., 0, 2] + pixels[..., 2, 0] + pixels[..., 2, 2]
                out[..., channel] = pixels[..., 1, 1]
                out[..., 1] = (horizontal + vertical + 2) // 4
                out[..., 2 - channel] = (diagonal + 2) // 4

        # OpenCV replicated the nearest complete RGB pixel around the border.
        rgb[[0, -1]] = rgb[[1, -2]]
        rgb[:, [0, -1]] = rgb[:, [1, -2]]
        return rgb

    @property
    def show_overlay(self) -> bool:
        return self._show_overlay

    @show_overlay.setter
    def show_overlay(self, show: bool) -> None:
        self._show_overlay = show
        self._draw_image()

    @property
    def center_mark_visible(self) -> bool:
        return self._center_mark_visible

    @center_mark_visible.setter
    def center_mark_visible(self, visible: bool) -> None:
        self._center_mark_visible = visible
        self._draw_image()

    @property
    def center_mark_color(self) -> str:
        return self._center_mark_color

    @center_mark_color.setter
    def center_mark_color(self, color: str) -> None:
        self._center_mark_color = color
        self._draw_image()

    @property
    def center_mark_style(self) -> CenterMarkStyle:
        return self._center_mark_style

    @center_mark_style.setter
    def center_mark_style(self, style: CenterMarkStyle) -> None:
        self._center_mark_style = style
        self._draw_image()

    @property
    def center_mark_size(self) -> int:
        return self._center_mark_size

    @center_mark_size.setter
    def center_mark_size(self, size: int) -> None:
        self._center_mark_size = size
        self._draw_image()

    @property
    def directions_visible(self) -> bool:
        return self._directions_visible

    @directions_visible.setter
    def directions_visible(self, visible: bool) -> None:
        self._directions_visible = visible
        self._draw_image()

    @property
    def directions_color(self) -> str:
        return self._directions_color

    @directions_color.setter
    def directions_color(self, color: str) -> None:
        self._directions_color = color
        self._draw_image()

    @property
    def text_overlay_visible(self) -> bool:
        return self._text_overlay_visible

    @text_overlay_visible.setter
    def text_overlay_visible(self, visible: bool) -> None:
        self._text_overlay_visible = visible
        self._draw_image()

    @property
    def text_overlay_color(self) -> str:
        return self._text_overlay_color

    @text_overlay_color.setter
    def text_overlay_color(self, color: str) -> None:
        self._text_overlay_color = color
        self._draw_image()

    @property
    def zoom_visible(self) -> bool:
        return self._zoom_visible

    @zoom_visible.setter
    def zoom_visible(self, visible: bool) -> None:
        self._zoom_visible = visible
        self._draw_image()

    def set_overlay(
        self,
        name: str,
        data: npt.NDArray[np.floating[Any]],
        cmap: str = "viridis",
        vmin: float | None = None,
        vmax: float | None = None,
        alpha: float = 0.5,
        visible: bool = True,
        label: str = "",
        redraw: bool = True,
    ) -> None:
        """Add or replace an image overlay, a data layer drawn on top of the image.

        Args:
            name: Name of the overlay.
            data: 2D array in the orientation of the HDU's data, same height and width. NaN is transparent.
            cmap: Name of the matplotlib colormap.
            vmin: Value mapped to the lower end of the colormap, minimum of the data if None.
            vmax: Value mapped to the upper end of the colormap, maximum of the data if None.
            alpha: Opacity, 0 to 1.
            visible: Whether the overlay is drawn.
            label: Shown in front of the overlay's value under the mouse, name if empty.
            redraw: Redraw now. Set it to False when setting several overlays before calling display().
        """
        if data.ndim != 2:
            raise ValueError("Overlays must be 2D.")
        self._overlays[name] = ImageOverlay(
            data=data, cmap=cmap, vmin=vmin, vmax=vmax, alpha=alpha, visible=visible, label=label
        )
        if redraw:
            self._draw_image()

    def remove_overlay(self, name: str, redraw: bool = True) -> None:
        """Remove an image overlay, if it exists."""
        if self._overlays.pop(name, None) is not None and redraw:
            self._draw_image()

    def clear_overlays(self, redraw: bool = True) -> None:
        """Remove all image overlays."""
        self._overlays.clear()
        if redraw:
            self._draw_image()

    def set_overlay_visible(self, name: str, visible: bool) -> None:
        """Show or hide an image overlay."""
        self._overlays[name].visible = visible
        self._draw_image()

    def set_overlay_alpha(self, name: str, alpha: float) -> None:
        """Change the opacity of an image overlay."""
        self._overlays[name].alpha = alpha
        self._draw_image()

    @property
    def overlays(self) -> dict[str, ImageOverlay]:
        """The image overlays by name. Change them with the set_overlay* methods, so the image is redrawn."""
        return dict(self._overlays)

    def visible_overlays(self) -> dict[str, ImageOverlay]:
        return {name: o for name, o in self._overlays.items() if o.visible}

    def set_menu(self, entries: list[MenuEntry]) -> None:
        self._menu_entries = entries

    def clear_menu(self) -> None:
        self._menu_entries.clear()


__all__ = ["QFitsWidget", "MenuAction", "MenuHeader", "MenuSeparator", "ImageOverlay"]
