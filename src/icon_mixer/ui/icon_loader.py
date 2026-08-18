"""Off-thread icon rendering with an in-memory pixmap cache.

The browser shows tens of thousands of icons, so rendering must never happen
inside ``QAbstractItemModel.data()``. Requests return whatever is already
cached and otherwise schedule a background render; the model repaints the row
when :attr:`IconLoader.rendered` fires.

``QPixmap`` may only be touched on the GUI thread, so workers produce
``QImage`` and the conversion happens back in the main thread.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

from PySide6.QtCore import QObject, QRectF, QRunnable, QSize, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

VECTOR_SUFFIXES = frozenset({".svg", ".svgz"})

#: Roughly 3000 pixmaps at 48px — a few tens of MB, plenty for fast scrolling.
DEFAULT_CACHE_SIZE = 3000


def cache_key(path: Path | str, size: int) -> str:
    return f"{path}\0{size}"


class _RenderSignals(QObject):
    done = Signal(str, QImage)
    failed = Signal(str)


class _RenderTask(QRunnable):
    """Rasterise one icon file at one size."""

    def __init__(self, key: str, path: Path, size: int, signals: _RenderSignals) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self._key = key
        self._path = path
        self._size = size
        self._signals = signals

    def run(self) -> None:  # pragma: no cover - exercised via the GUI
        try:
            image = render_image(self._path, self._size)
        except Exception:  # noqa: BLE001 - a bad icon must not kill the pool
            image = None
        if image is None or image.isNull():
            self._signals.failed.emit(self._key)
        else:
            self._signals.done.emit(self._key, image)


def render_image(path: Path, size: int) -> QImage | None:
    """Render an icon file to a square ``QImage`` of *size* logical pixels."""
    suffix = path.suffix.lower()

    if suffix in VECTOR_SUFFIXES:
        renderer = QSvgRenderer(str(path))
        if not renderer.isValid():
            return None
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        # Preserve the aspect ratio of non-square artwork inside the square box.
        bounds = renderer.viewBoxF()
        if bounds.width() > 0 and bounds.height() > 0:
            scale = min(size / bounds.width(), size / bounds.height())
            width, height = bounds.width() * scale, bounds.height() * scale
            target = QRectF((size - width) / 2, (size - height) / 2, width, height)
            renderer.render(painter, target)
        else:
            renderer.render(painter)
        painter.end()
        return image

    image = QImage(str(path))
    if image.isNull():
        return None
    if image.width() != size or image.height() != size:
        image = image.scaled(
            QSize(size, size),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
    return image


class IconLoader(QObject):
    """Renders icons in a thread pool and caches the results."""

    #: Emitted with the cache key once a requested icon is ready to paint.
    rendered = Signal(str)

    def __init__(self, parent: QObject | None = None, cache_size: int = DEFAULT_CACHE_SIZE):
        super().__init__(parent)
        self._cache: OrderedDict[str, QPixmap] = OrderedDict()
        self._cache_size = cache_size
        self._pending: set[str] = set()
        self._broken: set[str] = set()
        self._placeholders: dict[int, QPixmap] = {}

        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(2, min(8, QThreadPool.globalInstance().maxThreadCount())))

        self._signals = _RenderSignals()
        self._signals.done.connect(self._on_rendered)
        self._signals.failed.connect(self._on_failed)

    # -- lookup -------------------------------------------------------------

    def cached(self, path: Path, size: int) -> QPixmap | None:
        key = cache_key(path, size)
        pixmap = self._cache.get(key)
        if pixmap is not None:
            self._cache.move_to_end(key)
        return pixmap

    def request(self, path: Path, size: int) -> QPixmap | None:
        """Return the pixmap if cached, otherwise schedule a render and return ``None``."""
        key = cache_key(path, size)
        pixmap = self._cache.get(key)
        if pixmap is not None:
            self._cache.move_to_end(key)
            return pixmap
        if key in self._broken:
            return self.placeholder(size)
        if key not in self._pending:
            self._pending.add(key)
            self._pool.start(_RenderTask(key, path, size, self._signals))
        return None

    def blocking(self, path: Path, size: int) -> QPixmap | None:
        """Render right now, on this thread. Only for a handful of icons at a time."""
        cached = self.cached(path, size)
        if cached is not None:
            return cached
        image = render_image(path, size)
        if image is None or image.isNull():
            return None
        pixmap = QPixmap.fromImage(image)
        self._store(cache_key(path, size), pixmap)
        return pixmap

    def placeholder(self, size: int) -> QPixmap:
        """A faint square drawn while a render is in flight or after a failure."""
        pixmap = self._placeholders.get(size)
        if pixmap is None:
            pixmap = QPixmap(size, size)
            pixmap.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pixmap)
            painter.setPen(QColor(128, 128, 128, 70))
            inset = max(1, size // 8)
            painter.drawRect(inset, inset, size - 2 * inset - 1, size - 2 * inset - 1)
            painter.end()
            self._placeholders[size] = pixmap
        return pixmap

    # -- housekeeping -------------------------------------------------------

    def _store(self, key: str, pixmap: QPixmap) -> None:
        self._cache[key] = pixmap
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_size:
            self._cache.popitem(last=False)

    def _on_rendered(self, key: str, image: QImage) -> None:
        self._pending.discard(key)
        self._store(key, QPixmap.fromImage(image))
        self.rendered.emit(key)

    def _on_failed(self, key: str) -> None:
        self._pending.discard(key)
        self._broken.add(key)
        self.rendered.emit(key)

    def clear(self) -> None:
        self._cache.clear()
        self._broken.clear()

    def shutdown(self) -> None:
        """Stop accepting work and wait for in-flight renders — call before quitting."""
        self._pool.clear()
        self._pool.waitForDone(3000)
