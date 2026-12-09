"""Writes an annotated review PDF (contents page plus one page per frame)."""

from typing import List

from PySide6 import QtCore, QtGui

from reelmark.constants import APP_NAME, APP_VERSION

# Printed on white. A review PDF gets read on a laptop and marked up on paper,
# and the dark interface palette would empty a toner cartridge doing it.
PDF_INK = "#1b2126"


PDF_DIM = "#6a767f"


PDF_RULE = "#c8d0d6"


PDF_ACCENT = "#0f8f8a"


PDF_DPI = 200


def write_review_pdf(path: str, entries: List[dict], meta: dict) -> bool:
    """
    Lay out one page per annotated frame, with its note underneath.

    Written with QPdfWriter rather than a reporting library: it is already in
    Qt, it takes the same QPainter calls the viewer uses, and it means the
    export has no dependency that could be missing on a review machine.

    `entries` are dicts of frame, timecode, note, strokes and a QImage.
    """
    try:
        writer = QtGui.QPdfWriter(path)
        writer.setPageSize(QtGui.QPageSize(QtGui.QPageSize.PageSizeId.A4))
        writer.setPageOrientation(QtGui.QPageLayout.Orientation.Landscape)
        writer.setResolution(PDF_DPI)
        writer.setPageMargins(QtCore.QMarginsF(12, 12, 12, 12), QtGui.QPageLayout.Unit.Millimeter)
        writer.setTitle(f"{meta.get('name', 'Review')} - review notes")
        writer.setCreator(f"{APP_NAME} {APP_VERSION}")

        painter = QtGui.QPainter(writer)
        if not painter.isActive():
            return False
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, True)

        page_width = writer.width()
        page_height = writer.height()
        stamp = QtCore.QDateTime.currentDateTime().toString("yyyy-MM-dd HH:mm")

        try:
            _pdf_contents_page(painter, page_width, page_height, entries, meta, stamp)
            for index, entry in enumerate(entries):
                writer.newPage()
                _pdf_frame_page(
                    painter,
                    page_width,
                    page_height,
                    entry,
                    meta,
                    stamp,
                    index + 2,
                    len(entries) + 1,
                )
        finally:
            painter.end()
        return True
    except Exception:  # noqa: BLE001
        return False


def _pdf_fonts(painter: QtGui.QPainter, size: int, bold: bool = False) -> None:
    font = painter.font()
    font.setFamily("Arial")
    font.setPointSize(size)
    font.setBold(bold)
    painter.setFont(font)


def _pdf_header(painter, width, meta, stamp, page_label="") -> int:
    """Draw the running head and return the y the body may start at."""
    _pdf_fonts(painter, 11, bold=True)
    painter.setPen(QtGui.QColor(PDF_INK))
    painter.drawText(0, 30, meta.get("name", ""))

    _pdf_fonts(painter, 8)
    painter.setPen(QtGui.QColor(PDF_DIM))
    right = f"{APP_NAME}  ·  {stamp}"
    if page_label:
        right = f"{right}  ·  {page_label}"
    painter.drawText(
        QtCore.QRectF(0, 8, width, 32),
        int(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter),
        right,
    )

    painter.setPen(QtGui.QPen(QtGui.QColor(PDF_RULE), 2))
    painter.drawLine(0, 48, width, 48)
    return 78


def _pdf_column_width(painter, size, bold, samples, padding) -> int:
    """
    Widest of a set of strings in a given font, plus breathing room.

    Columns were laid out with hardcoded pixel offsets, which means nothing at
    200 dpi: "Frame 474" in 13 point is far wider than the 160 units the
    timecode was placed at, so the two printed on top of each other. Every
    column is measured now.
    """
    _pdf_fonts(painter, size, bold=bold)
    metrics = painter.fontMetrics()
    return max((metrics.horizontalAdvance(text) for text in samples), default=0) + padding


def _pdf_contents_page(painter, width, height, entries, meta, stamp) -> None:
    """Cover: what was reviewed, by whom, and every note in one list."""
    top = _pdf_header(painter, width, meta, stamp, "contents")

    _pdf_fonts(painter, 22, bold=True)
    painter.setPen(QtGui.QColor(PDF_INK))
    y = top + painter.fontMetrics().ascent()
    painter.drawText(0, y, "Review notes")
    y += painter.fontMetrics().descent() + 22

    reviewer = meta.get("reviewer", "")
    if reviewer:
        _pdf_fonts(painter, 11, bold=True)
        painter.setPen(QtGui.QColor(PDF_ACCENT))
        y += painter.fontMetrics().ascent()
        painter.drawText(0, y, f"Reviewed by {reviewer}")
        y += painter.fontMetrics().descent() + 14

    _pdf_fonts(painter, 9)
    painter.setPen(QtGui.QColor(PDF_DIM))
    metrics = painter.fontMetrics()
    details = "   ·   ".join(
        value
        for value in (
            meta.get("resolution", ""),
            meta.get("fps", ""),
            meta.get("depth", ""),
            f"{len(entries)} annotated frames",
        )
        if value
    )
    y += metrics.ascent()
    painter.drawText(0, y, details)
    y += metrics.height()
    painter.drawText(
        0,
        y,
        metrics.elidedText(meta.get("path", ""), QtCore.Qt.TextElideMode.ElideMiddle, int(width)),
    )
    y += metrics.descent() + 34

    painter.setPen(QtGui.QPen(QtGui.QColor(PDF_RULE), 1))
    painter.drawLine(0, y, width, y)
    y += 30

    # Columns sized to their widest entry, so nothing can collide.
    frame_column = _pdf_column_width(painter, 9, True, [f"Frame {e['frame']}" for e in entries], 34)
    timecode_column = _pdf_column_width(painter, 9, False, [e["timecode"] for e in entries], 34)
    author_texts = [e.get("author", "") for e in entries if e.get("author")]
    author_column = _pdf_column_width(painter, 9, False, author_texts, 34) if author_texts else 0
    note_left = frame_column + timecode_column + author_column

    _pdf_fonts(painter, 9)
    row_height = painter.fontMetrics().height() + 14

    for entry in entries:
        if y > height - row_height:
            return  # the per frame pages carry the rest

        _pdf_fonts(painter, 9, bold=True)
        painter.setPen(QtGui.QColor(PDF_ACCENT))
        painter.drawText(0, y, f"Frame {entry['frame']}")

        _pdf_fonts(painter, 9)
        painter.setPen(QtGui.QColor(PDF_DIM))
        painter.drawText(frame_column, y, entry["timecode"])
        if author_column:
            painter.drawText(frame_column + timecode_column, y, entry.get("author", ""))

        painter.setPen(QtGui.QColor(PDF_INK))
        note = " ".join((entry["note"] or "").split()) or "(drawing only)"
        painter.drawText(
            note_left,
            y,
            painter.fontMetrics().elidedText(
                note,
                QtCore.Qt.TextElideMode.ElideRight,
                max(80, int(width - note_left)),
            ),
        )
        y += row_height


def _pdf_frame_page(painter, width, height, entry, meta, stamp, page, total) -> None:
    """One annotated frame, as large as the page allows, with its note."""
    top = _pdf_header(painter, width, meta, stamp, f"page {page} of {total}")

    note = (entry["note"] or "").strip()
    _pdf_fonts(painter, 10)
    line_height = painter.fontMetrics().height()
    note_lines = max(1, min(6, note.count("\n") + 2)) if note else 0
    # Room for the caption line and the rule under it. The old 46 assumed a
    # measurement that was never taken and the note ran into the image.
    note_block = (note_lines * line_height + 40) if note else 0
    caption_block = 90

    available = QtCore.QRectF(0, top, width, height - top - caption_block - note_block - 10)

    image = entry["image"]
    scaled = image.scaled(
        available.size().toSize(),
        QtCore.Qt.AspectRatioMode.KeepAspectRatio,
        QtCore.Qt.TransformationMode.SmoothTransformation,
    )
    x = (width - scaled.width()) / 2.0
    painter.drawImage(QtCore.QPointF(x, available.top()), scaled)
    painter.setPen(QtGui.QPen(QtGui.QColor(PDF_RULE), 1))
    painter.drawRect(QtCore.QRectF(x, available.top(), scaled.width(), scaled.height()))

    y = available.top() + scaled.height() + 30

    # Laid out by measuring, not by guessing: the frame label and the timecode
    # used to print on top of each other because 160 units is narrower than
    # "Frame 474" at this resolution.
    _pdf_fonts(painter, 13, bold=True)
    painter.setPen(QtGui.QColor(PDF_ACCENT))
    label = f"Frame {entry['frame']}"
    y += painter.fontMetrics().ascent()
    painter.drawText(0, y, label)
    caption_x = painter.fontMetrics().horizontalAdvance(label) + 28

    _pdf_fonts(painter, 9)
    painter.setPen(QtGui.QColor(PDF_DIM))
    strokes = entry.get("strokes", 0)
    parts = [entry["timecode"]]
    if strokes:
        parts.append(f"{strokes} stroke{'s' if strokes != 1 else ''}")
    if entry.get("author"):
        parts.append(entry["author"])
    if entry.get("written"):
        parts.append(entry["written"])
    painter.drawText(caption_x, y, "   ·   ".join(parts))
    y += painter.fontMetrics().descent() + 16

    if note:
        painter.setPen(QtGui.QPen(QtGui.QColor(PDF_RULE), 1))
        painter.drawLine(0, y, width, y)
        y += 12
        _pdf_fonts(painter, 11)
        painter.setPen(QtGui.QColor(PDF_INK))
        painter.drawText(
            QtCore.QRectF(0, y, width, height - y),
            int(
                QtCore.Qt.AlignmentFlag.AlignLeft
                | QtCore.Qt.AlignmentFlag.AlignTop
                | QtCore.Qt.TextFlag.TextWordWrap
            ),
            note,
        )
