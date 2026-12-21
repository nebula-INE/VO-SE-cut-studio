"""Qt timeline editor with non-destructive move, trim, split and delete operations."""
from __future__ import annotations

import json
import math

from PySide6.QtCore import Qt, QSize, QRectF, Signal, QSignalBlocker
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from timeline_model import (
    MIN_CLIP_DURATION_SEC,
    TRACK_CLIP_KINDS,
    TimelineClip,
    TimelineError,
    TimelineModel,
)


class TimelineCanvas(QWidget):
    """Scrollable multi-track canvas. Drag clip bodies to move and edges to trim."""

    changed = Signal()
    playhead_changed = Signal(float)
    selection_changed = Signal(str)
    track_selection_changed = Signal(str)

    LABEL_WIDTH = 154
    RULER_HEIGHT = 30
    ROW_HEIGHT = 70
    CLIP_INSET = 8
    CLIP_HEIGHT = 54
    HANDLE_WIDTH = 7

    _CLIP_COLORS = {
        "video": QColor("#315f81"),
        "audio": QColor("#286c62"),
        "voice": QColor("#3b668f"),
        "image": QColor("#876a44"),
        "text": QColor("#675a93"),
        "character": QColor("#76558d"),
        "motion": QColor("#8a5c51"),
        "other": QColor("#536b83"),
    }

    def __init__(self, model: TimelineModel) -> None:
        super().__init__()
        self.setObjectName("timelineCanvas")
        self.model = model
        self.pixels_per_second = 72
        self.playhead_seconds = 0.0
        self.selected_clip_id: str | None = None
        self.selected_clip_ids: set[str] = set()
        self._selection_anchor_clip_id: str | None = None
        self.selected_track_id: str | None = None
        self._drag_originals: dict[str, dict] = {}
        self._ripple_originals: dict[str, float] = {}
        self.ripple_edit_enabled = False
        self.roll_edit_enabled = False
        self._roll_right_clip_id: str | None = None
        self._roll_applied_delta = 0.0
        self._drag_mode: str | None = None
        self._drag_clip_id: str | None = None
        self._drag_origin_x = 0.0
        self._original_start = 0.0
        self._original_duration = 0.0
        self._original_source_in = 0.0
        self._drag_changed = False
        self._drop_target_track_id: str | None = None
        self._drop_target_valid = True
        self._marquee_origin: tuple[float, float] | None = None
        self._marquee_rect: QRectF | None = None
        self._marquee_base_selection: set[str] = set()
        self._marquee_additive = False
        self._marquee_moved = False
        self.beat_grid: dict[str, float | int] | None = None
        self.snap_to_beats = False
        self.frame_snap_enabled = True
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumSize(self.sizeHint())

    def sizeHint(self) -> QSize:
        visible_duration = max(30.0, self.model.duration_sec + 5.0)
        width = self.LABEL_WIDTH + int(visible_duration * self.pixels_per_second)
        width = min(max(width, 1100), 180_000)
        height = self.RULER_HEIGHT + max(1, len(self.model.tracks)) * self.ROW_HEIGHT
        return QSize(width, height)

    def refresh(self) -> None:
        self.setMinimumSize(self.sizeHint())
        self.updateGeometry()
        self.update()

    def set_model(self, model: TimelineModel) -> None:
        self.model = model
        self._set_selection(set(), None)
        self.selected_track_id = None
        self._selection_anchor_clip_id = None
        self._drag_mode = None
        self._drag_clip_id = None
        self._drag_originals.clear()
        self._ripple_originals.clear()
        self._roll_right_clip_id = None
        self._roll_applied_delta = 0.0
        self._drop_target_track_id = None
        self._drop_target_valid = True
        self._marquee_origin = None
        self._marquee_rect = None
        self._marquee_base_selection.clear()
        self._marquee_additive = False
        self._marquee_moved = False
        self.playhead_seconds = 0.0
        self.refresh()

    def set_playhead(self, seconds: float) -> None:
        self.playhead_seconds = max(0.0, float(seconds))
        self.update()

    def _track_at_y(self, y: float):
        if y < self.RULER_HEIGHT:
            return None
        index = int((y - self.RULER_HEIGHT) // self.ROW_HEIGHT)
        if 0 <= index < len(self.model.tracks):
            return self.model.tracks[index]
        return None

    def _clip_rect(self, clip: TimelineClip) -> QRectF | None:
        try:
            row = next(i for i, track in enumerate(self.model.tracks) if track.id == clip.track_id)
        except StopIteration:
            return None
        x = self.LABEL_WIDTH + clip.start * self.pixels_per_second
        width = max(10.0, clip.duration * self.pixels_per_second)
        y = self.RULER_HEIGHT + row * self.ROW_HEIGHT + self.CLIP_INSET
        return QRectF(x, y, width, self.CLIP_HEIGHT)

    def _clip_at(self, x: float, y: float):
        for clip in reversed(self.model.clips):
            rect = self._clip_rect(clip)
            if rect is not None and rect.contains(x, y):
                return clip, rect
        return None, None

    def set_beat_grid(self, config: dict[str, float | int] | None) -> None:
        self.beat_grid = dict(config) if config is not None else None
        self.snap_to_beats = bool(
            self.beat_grid is not None and self.beat_grid.get("snap_to_beats", False)
        )
        self.update()

    def _snap_time(
        self,
        seconds: float,
        *,
        exclude_clip_id: str | None = None,
        exclude_clip_ids: set[str] | None = None,
    ) -> float:
        """Snap to beat/frame boundaries, then magnetically align nearby edges."""
        value = float(seconds)
        if self.snap_to_beats and self.beat_grid is not None:
            bpm = float(self.beat_grid["bpm"])
            interval = 60.0 / bpm
            offset = float(self.beat_grid["offset_seconds"])
            value = offset + round((value - offset) / interval) * interval
        elif self.frame_snap_enabled:
            frame_rate = max(1.0, float(self.model.frame_rate))
            value = round(value * frame_rate) / frame_rate

        targets = [self.playhead_seconds]
        for candidate in self.model.clips:
            candidate_track = self.model.get_track(candidate.track_id)
            if (
                candidate.id != exclude_clip_id
                and (exclude_clip_ids is None or candidate.id not in exclude_clip_ids)
                and candidate.enabled
                and candidate_track is not None
                and candidate_track.visible
            ):
                targets.extend((candidate.start, candidate.end))
        nearest = min(targets, key=lambda target: abs(target - value))
        tolerance = min(
            0.15,
            max(
                0.5 / max(1.0, self.model.frame_rate),
                8.0 / max(1, self.pixels_per_second),
            ),
        )
        if abs(nearest - value) <= tolerance:
            value = nearest
        return max(0.0, value)

    def set_frame_snap_enabled(self, enabled: bool) -> None:
        self.frame_snap_enabled = bool(enabled)
        self.update()

    def set_ripple_edit_enabled(self, enabled: bool) -> None:
        self.ripple_edit_enabled = bool(enabled)

    def set_roll_edit_enabled(self, enabled: bool) -> None:
        self.roll_edit_enabled = bool(enabled)
        self.update()

    def _roll_pair_at_edge(
        self, clip: TimelineClip, x: float, rect: QRectF
    ) -> tuple[TimelineClip, TimelineClip] | None:
        """Find the adjacent same-track pair when the shared cut is targeted."""
        track = self.model.get_track(clip.track_id)
        if track is None or track.locked:
            return None
        edge_tolerance_px = max(2 * self.HANDLE_WIDTH, 10.0)
        time_tolerance = max(1e-6, 0.5 / max(1.0, self.model.frame_rate))
        neighbors = [
            item for item in self.model.clips
            if item.id != clip.id and item.track_id == clip.track_id
        ]

        if abs(x - rect.right()) <= edge_tolerance_px:
            following = min(
                neighbors,
                key=lambda item: abs(item.start - clip.end),
                default=None,
            )
            if following is not None and abs(following.start - clip.end) <= time_tolerance:
                return clip, following

        if abs(x - rect.left()) <= edge_tolerance_px:
            preceding = min(
                neighbors,
                key=lambda item: abs(item.end - clip.start),
                default=None,
            )
            if preceding is not None and abs(preceding.end - clip.start) <= time_tolerance:
                return preceding, clip
        return None

    def _apply_ripple_trim(self, clip_id: str, new_duration: float) -> None:
        clip = self.model.get_clip(clip_id)
        if clip is None:
            raise TimelineError("Trimmed clip no longer exists")
        original_duration = self._drag_originals.get(
            clip_id, {"duration": self._original_duration}
        )["duration"]
        new_duration = max(MIN_CLIP_DURATION_SEC, float(new_duration))
        delta = new_duration - float(original_duration)
        for following_id, original_start in self._ripple_originals.items():
            if original_start + delta < 0.0:
                raise TimelineError("Ripple trim would move a clip before zero")
            following = self.model.get_clip(following_id)
            if following is None:
                raise TimelineError("A following clip no longer exists")
        original = self._drag_originals.get(clip_id, {})
        if "fade_in" in original:
            clip.fade_in = original["fade_in"]
            clip.fade_out = original["fade_out"]
        self.model.trim_clip(clip_id, duration=max(MIN_CLIP_DURATION_SEC, new_duration))
        for following_id, original_start in self._ripple_originals.items():
            following = self.model.get_clip(following_id)
            if following is not None:
                following.start = original_start + delta
                following.auto_generated = False

    def _originals_track_id(self) -> str | None:
        original = self._drag_originals.get(self._drag_clip_id or "")
        return original.get("track_id") if original else None

    def _can_drop_on_track(self, target_track) -> bool:
        """Validate a vertical drop for every selected clip before moving any."""
        if target_track is None:
            return True
        origin_track_id = self._originals_track_id()
        origin_track = self.model.get_track(origin_track_id or "")
        if origin_track is None:
            return False
        row_delta = self.model.tracks.index(target_track) - self.model.tracks.index(origin_track)
        for clip_id, original in self._drag_originals.items():
            clip = self.model.get_clip(clip_id)
            source_track = self.model.get_track(original["track_id"])
            if clip is None or source_track is None:
                return False
            source_index = self.model.tracks.index(source_track)
            destination_index = source_index + row_delta
            if not 0 <= destination_index < len(self.model.tracks):
                return False
            destination = self.model.tracks[destination_index]
            if destination.locked or clip.kind not in TRACK_CLIP_KINDS[destination.kind]:
                return False
        return True

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0d1726"))

        # Ruler and track label header.
        painter.fillRect(0, 0, self.width(), self.RULER_HEIGHT, QColor("#1b2a3d"))
        painter.fillRect(
            0, self.RULER_HEIGHT, self.LABEL_WIDTH, self.height(),
            QColor("#142236"),
        )
        painter.setPen(QPen(QColor("#c3d4e6")))
        painter.setFont(QFont("Sans Serif", 9, QFont.Weight.DemiBold))
        painter.drawText(14, 20, "TRACK  /  TIME")

        visible_end = max(0, (self.width() - self.LABEL_WIDTH) // self.pixels_per_second)
        for second in range(visible_end + 1):
            x = self.LABEL_WIDTH + second * self.pixels_per_second
            color = QColor("#47627d") if second % 5 == 0 else QColor("#25384d")
            painter.setPen(QPen(color, 1))
            painter.drawLine(x, self.RULER_HEIGHT - (10 if second % 5 == 0 else 5), x, self.height())
            if second % 5 == 0:
                painter.setPen(QPen(QColor("#bdcde0")))
                painter.setFont(QFont("Sans Serif", 8))
                painter.drawText(x + 4, 19, f"{second // 60:02d}:{second % 60:02d}")

        for index, track in enumerate(self.model.tracks):
            y = self.RULER_HEIGHT + index * self.ROW_HEIGHT
            row_color = QColor("#111e2e") if index % 2 == 0 else QColor("#101a29")
            painter.fillRect(self.LABEL_WIDTH, y, self.width() - self.LABEL_WIDTH, self.ROW_HEIGHT, row_color)
            if track.id == self._drop_target_track_id:
                target_color = QColor("#174b45") if self._drop_target_valid else QColor("#542d36")
                painter.fillRect(
                    self.LABEL_WIDTH, y, self.width() - self.LABEL_WIDTH,
                    self.ROW_HEIGHT, target_color,
                )
                painter.setPen(QPen(QColor("#70d9bd") if self._drop_target_valid else QColor("#ef8b91"), 2))
                painter.drawRect(
                    self.LABEL_WIDTH + 1, y + 1,
                    max(0, self.width() - self.LABEL_WIDTH - 2), self.ROW_HEIGHT - 2,
                )
            painter.setPen(QPen(QColor("#26394f")))
            painter.drawLine(0, y + self.ROW_HEIGHT - 1, self.width(), y + self.ROW_HEIGHT - 1)
            painter.setPen(QPen(QColor("#e1edf8") if not track.locked else QColor("#8293a8")))
            painter.setFont(QFont("Sans Serif", 9, QFont.Weight.DemiBold))
            if track.id == self.selected_track_id:
                painter.fillRect(0, y, self.LABEL_WIDTH, self.ROW_HEIGHT, QColor("#20415b"))
            painter.drawText(10, y + 25, track.name)
            painter.setPen(QPen(QColor("#8ba0b8")))
            painter.setFont(QFont("Sans Serif", 8))
            state = "LOCKED" if track.locked else track.kind.upper()
            if track.muted:
                state += " · MUTED"
            painter.drawText(10, y + 43, state)

        if self.beat_grid is not None:
            bpm = float(self.beat_grid["bpm"])
            interval = 60.0 / bpm
            offset = float(self.beat_grid["offset_seconds"])
            beats_per_bar = int(self.beat_grid.get("beats_per_bar", 4))
            first_beat = math.floor((0.0 - offset) / interval)
            last_beat = math.ceil((visible_end - offset) / interval)
            for beat_index in range(first_beat, last_beat + 1):
                beat_seconds = offset + beat_index * interval
                if beat_seconds < 0.0:
                    continue
                x = self.LABEL_WIDTH + beat_seconds * self.pixels_per_second
                is_bar = beat_index % beats_per_bar == 0
                color = QColor("#537da1") if is_bar else QColor("#2d425b")
                painter.setPen(QPen(
                    color,
                    2 if is_bar else 1,
                    Qt.PenStyle.SolidLine if is_bar else Qt.PenStyle.DotLine,
                ))
                painter.drawLine(int(round(x)), self.RULER_HEIGHT, int(round(x)), self.height())
                if is_bar:
                    bar_number = beat_index // beats_per_bar + 1
                    painter.setPen(QPen(QColor("#9bbbd6")))
                    painter.setFont(QFont("Sans Serif", 7))
                    painter.drawText(int(round(x)) + 3, self.RULER_HEIGHT + 11, f"{bar_number}")

        for clip in self.model.clips:
            rect = self._clip_rect(clip)
            if rect is None or rect.right() < self.LABEL_WIDTH or rect.left() > self.width():
                continue
            color = self._CLIP_COLORS[clip.kind]
            painter.setBrush(color if clip.enabled else color.darker(250))
            painter.setPen(QPen(color.lighter(145), 1))
            painter.drawRoundedRect(rect, 5, 5)
            if clip.id in self.selected_clip_ids:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor("#83d6ff"), 2))
                painter.drawRoundedRect(rect.adjusted(1, 1, -1, -1), 5, 5)
            painter.setPen(QPen(QColor("#ffffff")))
            painter.setFont(QFont("Sans Serif", 8, QFont.Weight.DemiBold))
            text_width = max(0, int(rect.width()) - 12)
            label = painter.fontMetrics().elidedText(
                clip.name, Qt.TextElideMode.ElideRight, text_width
            )
            painter.drawText(
                rect.adjusted(7, 4, -7, -4),
                int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                label,
            )
            if clip.group_id is not None:
                painter.setPen(QPen(QColor("#d8eaff")))
                painter.setFont(QFont("Sans Serif", 7, QFont.Weight.Bold))
                painter.drawText(
                    rect.adjusted(0, 3, -7, 0),
                    int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop),
                    "G",
                )
            painter.setPen(QPen(color.lighter(175), 2))
            painter.drawLine(rect.left() + 4, rect.top() + 8, rect.left() + 4, rect.bottom() - 8)
            painter.drawLine(rect.right() - 4, rect.top() + 8, rect.right() - 4, rect.bottom() - 8)
            for keyframe in clip.keyframes:
                marker_x = self.LABEL_WIDTH + (
                    clip.start + float(keyframe["time"])
                ) * self.pixels_per_second
                marker_y = rect.bottom() - 11
                painter.setBrush(QColor("#ffd166"))
                painter.setPen(QPen(QColor("#302b1d"), 1))
                painter.drawEllipse(
                    int(round(marker_x)) - 4, int(round(marker_y)) - 4, 8, 8
                )

        if self._marquee_rect is not None:
            painter.setBrush(QColor(54, 145, 205, 55))
            painter.setPen(QPen(QColor(131, 214, 255, 220), 1, Qt.PenStyle.DashLine))
            painter.drawRect(self._marquee_rect)
            painter.setBrush(Qt.BrushStyle.NoBrush)

        playhead_x = self.LABEL_WIDTH + self.playhead_seconds * self.pixels_per_second
        painter.setPen(QPen(QColor("#ff997f"), 2))
        painter.drawLine(playhead_x, 0, playhead_x, self.height())
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        x = float(event.position().x())
        y = float(event.position().y())
        if x < self.LABEL_WIDTH:
            track = self._track_at_y(y)
            if track is not None:
                self.selected_track_id = track.id
                self.track_selection_changed.emit(track.id)
                self.update()
            self._drag_mode = None
            return

        clip, rect = self._clip_at(x, y)
        if clip is None or rect is None:
            if y >= self.RULER_HEIGHT:
                # An empty-track press is only a potential marquee gesture.
                # Defer seeking until release confirms it was a click, so a
                # drag cannot disturb preview playback or timeline audio.
                modifiers = event.modifiers()
                self._marquee_additive = bool(
                    modifiers & (
                        Qt.KeyboardModifier.ControlModifier
                        | Qt.KeyboardModifier.MetaModifier
                    )
                )
                self._marquee_base_selection = (
                    set(self.selected_clip_ids) if self._marquee_additive else set()
                )
                self._marquee_origin = (x, y)
                self._marquee_rect = QRectF(x, y, 0.0, 0.0)
                self._marquee_moved = False
                self._drag_mode = "marquee"
            else:
                self.playhead_seconds = max(
                    0.0,
                    self._snap_time((x - self.LABEL_WIDTH) / self.pixels_per_second),
                )
                self.playhead_changed.emit(self.playhead_seconds)
                self._set_selection(set(), None)
                self._drag_mode = None
            self.update()
            return

        self._drop_target_track_id = None
        self._drop_target_valid = True
        self._select_clip_with_modifiers(clip, event.modifiers())
        # Ctrl-click on an already selected clip toggles it off; do not start a drag.
        if clip.id not in self.selected_clip_ids:
            return
        track = self.model.get_track(clip.track_id)
        if (
            self.roll_edit_enabled
            and not (event.modifiers() & Qt.KeyboardModifier.AltModifier)
            and track is not None
            and not track.locked
        ):
            pair = self._roll_pair_at_edge(clip, x, rect)
            if pair is not None:
                left, right = pair
                self.selected_track_id = track.id
                self.track_selection_changed.emit(track.id)
                self._drag_clip_id = left.id
                self._roll_right_clip_id = right.id
                self._drag_origin_x = x
                self._original_start = left.start
                self._original_duration = left.duration
                self._original_source_in = left.source_in
                self._drag_originals = {
                    item.id: {
                        "start": item.start,
                        "duration": item.duration,
                        "source_in": item.source_in,
                        "fade_in": item.fade_in,
                        "fade_out": item.fade_out,
                        "track_id": item.track_id,
                    }
                    for item in (left, right)
                }
                self._roll_applied_delta = 0.0
                self._drag_mode = "roll"
                self._drag_changed = False
                return
        if track is None or track.locked:
            return
        self.selected_track_id = track.id
        self.track_selection_changed.emit(track.id)
        self._drag_clip_id = clip.id
        self._drag_origin_x = x
        self._original_start = clip.start
        self._original_duration = clip.duration
        self._original_source_in = clip.source_in
        self._drag_originals = {}
        for selected_id in self.selected_clip_ids:
            selected = self.model.get_clip(selected_id)
            selected_track = self.model.get_track(selected.track_id) if selected is not None else None
            if selected is None or selected_track is None or selected_track.locked:
                self._drag_originals = {}
                self._drag_clip_id = None
                return
            self._drag_originals[selected.id] = {
                "start": selected.start,
                "duration": selected.duration,
                "source_in": selected.source_in,
                "fade_in": selected.fade_in,
                "fade_out": selected.fade_out,
                "track_id": selected.track_id,
                "auto_generated": selected.auto_generated,
            }
        if event.modifiers() & Qt.KeyboardModifier.AltModifier:
            # Alt-drag is a slip edit: preserve timeline placement and duration.
            self._drag_mode = "slip"
        elif x - rect.left() <= self.HANDLE_WIDTH:
            self._drag_mode = "trim_left"
        elif rect.right() - x <= self.HANDLE_WIDTH:
            self._drag_mode = "trim_right"
            self._ripple_originals = {}
            if self.ripple_edit_enabled:
                original_end = clip.end
                self._ripple_originals = {
                    item.id: item.start
                    for item in self.model.clips
                    if item.id != clip.id
                    and item.track_id == clip.track_id
                    and item.start >= original_end - 1e-9
                }
        else:
            self._drag_mode = "move"
        self._drag_changed = False

    def _update_move_drag(self, x: float, y: float) -> None:
        """Apply the latest move-drag position, including its drop target."""
        if self._drag_clip_id is None:
            return
        delta = (x - self._drag_origin_x) / self.pixels_per_second
        target_track = self._track_at_y(y)
        self._drop_target_track_id = target_track.id if target_track is not None else None
        self._drop_target_valid = self._can_drop_on_track(target_track)
        self.update()
        if not self._drop_target_valid:
            raise TimelineError("移動先トラックがロックされているか、クリップの種類に対応していません")

        snapped_start = self._snap_time(
            self._original_start + delta,
            exclude_clip_ids=set(self._drag_originals),
        )
        snapped_delta = snapped_start - self._original_start
        row_delta = 0
        if target_track is not None:
            origin_track_id = self._originals_track_id()
            origin_track = self.model.get_track(origin_track_id or "")
            if origin_track is not None:
                row_delta = (
                    self.model.tracks.index(target_track)
                    - self.model.tracks.index(origin_track)
                )
        moves = {}
        for selected_id, original in self._drag_originals.items():
            destination_track_id = original["track_id"]
            if row_delta:
                origin = self.model.get_track(destination_track_id)
                if origin is None:
                    raise TimelineError("Source track no longer exists")
                destination_index = self.model.tracks.index(origin) + row_delta
                if not 0 <= destination_index < len(self.model.tracks):
                    raise TimelineError("移動先に対応するトラックがありません")
                destination_track_id = self.model.tracks[destination_index].id
            moves[selected_id] = (
                max(0.0, original["start"] + snapped_delta),
                destination_track_id,
            )
        self.model.move_clips(moves)
        active_clip = self.model.get_clip(self._drag_clip_id)
        if active_clip is not None:
            self.selected_track_id = active_clip.track_id

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        if self._drag_mode == "marquee":
            if self._marquee_origin is None:
                return
            origin_x, origin_y = self._marquee_origin
            current_x = float(event.position().x())
            current_y = float(event.position().y())
            self._marquee_rect = QRectF(
                origin_x,
                origin_y,
                current_x - origin_x,
                current_y - origin_y,
            ).normalized()
            if (
                self._marquee_rect.width() >= 3.0
                or self._marquee_rect.height() >= 3.0
            ):
                self._marquee_moved = True
            if self._marquee_moved:
                selected_ids = set(self._marquee_base_selection)
                for candidate in self.model.clips:
                    candidate_rect = self._clip_rect(candidate)
                    if (
                        candidate_rect is not None
                        and self._marquee_rect.intersects(candidate_rect)
                    ):
                        selected_ids.add(candidate.id)
                active_id = next(
                    (
                        candidate.id
                        for candidate in reversed(self.model.clips)
                        if candidate.id in selected_ids
                    ),
                    None,
                )
                self._set_selection(selected_ids, active_id)
                self._selection_anchor_clip_id = active_id
            self.update()
            return
        if self._drag_mode is None or self._drag_clip_id is None:
            return
        clip = self.model.get_clip(self._drag_clip_id)
        if clip is None:
            return
        delta = (
            float(event.position().x()) - self._drag_origin_x
        ) / self.pixels_per_second
        try:
            if self._drag_mode == "roll":
                right_id = self._roll_right_clip_id
                if right_id is None:
                    raise TimelineError("Roll edit partner is missing")
                original_cut = self._original_start + self._original_duration
                snapped_cut = self._snap_time(
                    original_cut + delta,
                    exclude_clip_ids={self._drag_clip_id, right_id},
                )
                requested_delta = snapped_cut - original_cut
                incremental_delta = requested_delta - self._roll_applied_delta
                if abs(incremental_delta) > 1e-12:
                    self.model.roll_edit(
                        self._drag_clip_id, right_id, incremental_delta
                    )
                    self._roll_applied_delta = requested_delta
            elif self._drag_mode == "slip":
                # Apply one shared source-time offset to the current selection.
                # Clamp at zero so the gesture never creates a negative source in-point.
                source_in_values = [
                    float(original["source_in"])
                    for original in self._drag_originals.values()
                ]
                minimum_delta = -min(source_in_values, default=0.0)
                slip_delta = max(delta, minimum_delta)
                self.model.slip_clips({
                    selected_id: float(original["source_in"]) + slip_delta
                    for selected_id, original in self._drag_originals.items()
                })
            elif self._drag_mode == "move":
                self._update_move_drag(
                    float(event.position().x()), float(event.position().y())
                )
            elif self._drag_mode == "trim_right":
                snapped_end = self._snap_time(
                    self._original_start + self._original_duration + delta,
                    exclude_clip_id=clip.id,
                )
                new_duration = max(
                    MIN_CLIP_DURATION_SEC, snapped_end - self._original_start
                )
                self._apply_ripple_trim(clip.id, new_duration)
            elif self._drag_mode == "trim_left":
                snapped_start = self._snap_time(self._original_start + delta, exclude_clip_id=clip.id)
                adjusted_delta = snapped_start - self._original_start
                minimum_delta = max(-self._original_source_in, -self._original_start)
                maximum_delta = self._original_duration - MIN_CLIP_DURATION_SEC
                adjusted_delta = min(max(adjusted_delta, minimum_delta), maximum_delta)
                new_start = self._original_start + adjusted_delta
                new_source_in = self._original_source_in + adjusted_delta
                new_duration = self._original_duration - adjusted_delta
                clip.start = new_start
                self.model.trim_clip(
                    clip.id,
                    source_in=new_source_in,
                    duration=new_duration,
                )
        except (TimelineError, ValueError):
            self.update()
            return
        if self._drag_mode != "roll" or abs(self._roll_applied_delta) > 1e-12:
            self._drag_changed = True
        self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._drag_mode == "marquee":
            if not self._marquee_moved and self._marquee_origin is not None:
                origin_x, _ = self._marquee_origin
                self.playhead_seconds = max(
                    0.0,
                    self._snap_time((origin_x - self.LABEL_WIDTH) / self.pixels_per_second),
                )
                self.playhead_changed.emit(self.playhead_seconds)
                if not self._marquee_additive:
                    self._set_selection(set(), None)
                    self._selection_anchor_clip_id = None
            self._marquee_origin = None
            self._marquee_rect = None
            self._marquee_base_selection.clear()
            self._marquee_additive = False
            self._marquee_moved = False
            self._drag_mode = None
            self._drag_clip_id = None
            self.update()
            return
        if self._drag_mode == "move":
            # Mouse releases may carry a newer position than the last move
            # event. Apply it when the gesture actually changed the drag target;
            # a plain click must not turn an auto-generated clip into an edit.
            release_x = float(event.position().x())
            release_y = float(event.position().y())
            release_track = self._track_at_y(release_y)
            origin_track_id = self._originals_track_id()
            release_delta = (
                release_x - self._drag_origin_x
            ) / self.pixels_per_second
            has_release_movement = (
                self._drag_changed
                or abs(release_delta) > 1e-9
                or (
                    release_track is not None
                    and release_track.id != origin_track_id
                )
            )
            if has_release_movement:
                try:
                    self._update_move_drag(release_x, release_y)
                except (TimelineError, ValueError):
                    pass
        if (
            self._drag_mode == "move"
            and self._drop_target_track_id is not None
            and not self._drop_target_valid
        ):
            # A red destination is a rejected drop, not a request to keep the
            # last valid preview position. Restore the complete drag snapshot.
            for selected_id, original in self._drag_originals.items():
                original_clip = self.model.get_clip(selected_id)
                if original_clip is None:
                    continue
                original_clip.start = float(original["start"])
                original_clip.track_id = str(original["track_id"])
                if "auto_generated" in original:
                    original_clip.auto_generated = bool(original["auto_generated"])
            origin_track_id = self._originals_track_id()
            if origin_track_id is not None:
                self.selected_track_id = origin_track_id
                self.track_selection_changed.emit(origin_track_id)
            self._drag_changed = False
        if self._drag_changed:
            self.changed.emit()
        self._drag_mode = None
        self._drag_clip_id = None
        self._roll_right_clip_id = None
        self._roll_applied_delta = 0.0
        self._drag_changed = False
        self._drag_originals.clear()
        self._ripple_originals.clear()
        self._drop_target_track_id = None
        self._drop_target_valid = True
        self.update()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        modifiers = event.modifiers()
        if event.key() == Qt.Key.Key_A and (
            modifiers & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.MetaModifier
            )
        ):
            self._set_selection(
                {clip.id for clip in self.model.clips},
                self.model.clips[0].id if self.model.clips else None,
            )
            return
        if event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            selected_ids = self.selected_clip_ids or (
                {self.selected_clip_id} if self.selected_clip_id else set()
            )
            removable = []
            for clip_id in selected_ids:
                clip = self.model.get_clip(clip_id)
                track = self.model.get_track(clip.track_id) if clip is not None else None
                if clip is not None and track is not None and not track.locked:
                    removable.append(clip_id)
            if removable:
                for clip_id in removable:
                    self.model.remove_clip(clip_id)
                self._set_selection(set(), None)
                self.refresh()
                self.changed.emit()
                return
        elif event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            selected_ids = self.selected_clip_ids or (
                {self.selected_clip_id} if self.selected_clip_id else set()
            )
            clips = [self.model.get_clip(clip_id) for clip_id in selected_ids]
            clips = [clip for clip in clips if clip is not None]
            if clips and all(
                (track := self.model.get_track(clip.track_id)) is not None
                and not track.locked for clip in clips
            ):
                primary = self.model.get_clip(self.selected_clip_id or "")
                if primary is not None:
                    direction = -1.0 if event.key() == Qt.Key.Key_Left else 1.0
                    if self.snap_to_beats and self.beat_grid is not None:
                        interval = 60.0 / float(self.beat_grid["bpm"])
                        offset = float(self.beat_grid["offset_seconds"])
                        beat_position = (primary.start - offset) / interval
                        beat_index = (
                            math.floor(beat_position + 1e-9) + 1
                            if direction > 0 else math.ceil(beat_position - 1e-9) - 1
                        )
                        target_start = offset + beat_index * interval
                    else:
                        target_start = primary.start + direction / self.model.frame_rate
                    delta = target_start - primary.start
                    try:
                        self.model.move_clips({
                            clip.id: (clip.start + delta, clip.track_id)
                            for clip in clips
                        })
                        self.refresh()
                        self.changed.emit()
                    except TimelineError:
                        pass
                return
        super().keyPressEvent(event)

    def _set_selection(self, clip_ids: set[str], active_clip_id: str | None) -> None:
        valid_ids = {clip.id for clip in self.model.clips}
        normalized = set(clip_ids) & valid_ids
        # A group is one editing unit, even when selected through a range or
        # modifier-assisted click on only one of its members.
        selected_group_ids = {
            clip.group_id for clip in self.model.clips
            if clip.id in normalized and clip.group_id is not None
        }
        normalized.update(
            clip.id for clip in self.model.clips
            if clip.group_id is not None and clip.group_id in selected_group_ids
        )
        if active_clip_id not in normalized:
            active_clip_id = next(
                (clip.id for clip in self.model.clips if clip.id in normalized),
                None,
            )
        changed = normalized != self.selected_clip_ids or active_clip_id != self.selected_clip_id
        self.selected_clip_ids = normalized
        self.selected_clip_id = active_clip_id
        active = self.model.get_clip(active_clip_id or "")
        if active is not None:
            self.selected_track_id = active.track_id
        if changed:
            self.selection_changed.emit(active_clip_id or "")
        self.update()

    def _select_clip_with_modifiers(self, clip: TimelineClip, modifiers) -> None:
        control = bool(
            modifiers & (
                Qt.KeyboardModifier.ControlModifier
                | Qt.KeyboardModifier.MetaModifier
            )
        )
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if control:
            selected = set(self.selected_clip_ids)
            clicked_group = (
                {
                    item.id for item in self.model.clips
                    if item.group_id == clip.group_id
                }
                if clip.group_id is not None else {clip.id}
            )
            if clip.id in selected:
                selected.difference_update(clicked_group)
                active = next(
                    (item.id for item in reversed(self.model.clips) if item.id in selected),
                    None,
                )
                self._set_selection(selected, active)
            else:
                selected.update(clicked_group)
                self._set_selection(selected, clip.id)
            return
        if shift and self._selection_anchor_clip_id is not None:
            anchor = self.model.get_clip(self._selection_anchor_clip_id)
            if anchor is not None and anchor.track_id == clip.track_id:
                ordered = sorted(
                    (item for item in self.model.clips if item.track_id == clip.track_id),
                    key=lambda item: (item.start, item.id),
                )
                indexes = {item.id: index for index, item in enumerate(ordered)}
                left, right = sorted((indexes[anchor.id], indexes[clip.id]))
                self._set_selection({item.id for item in ordered[left:right + 1]}, clip.id)
                return
        if clip.id not in self.selected_clip_ids or len(self.selected_clip_ids) <= 1:
            if clip.group_id is not None:
                group_ids = {
                    item.id for item in self.model.clips
                    if item.group_id == clip.group_id
                }
                self._set_selection(group_ids, clip.id)
            else:
                self._set_selection({clip.id}, clip.id)
        self._selection_anchor_clip_id = clip.id

    def _set_selected_clip(self, clip_id: str | None) -> None:
        self._set_selection({clip_id} if clip_id else set(), clip_id)
        self._selection_anchor_clip_id = clip_id


class TimelineEditorWidget(QWidget):
    """Toolbar + scrollable timeline canvas used as a MainWindow dock."""

    changed = Signal()
    playhead_changed = Signal(float)
    add_clip_requested = Signal()
    add_track_requested = Signal()
    playback_toggle_requested = Signal()
    playback_stop_requested = Signal()

    def __init__(
        self,
        model: TimelineModel | None = None,
        *,
        external_toolbar: bool = False,
    ) -> None:
        super().__init__()
        self.model = model or TimelineModel.create_default()
        self.external_toolbar = bool(external_toolbar)
        self._clip_clipboard: list[dict] = []
        self._clip_asset_validator = None
        self.beat_grid_config: dict[str, float | int | bool] | None = None
        self._undo_history: list[dict] = []
        self._redo_history: list[dict] = []
        self._undo_history_sizes: list[int] = []
        self._redo_history_sizes: list[int] = []
        self._undo_history_bytes = 0
        self._redo_history_bytes = 0
        self._history_restoring = False
        self._history_current_state = self._history_snapshot()
        self._history_current_size = self._history_snapshot_size(
            self._history_current_state
        )
        self._history_limit = 100
        self._history_byte_limit = 64 * 1024 * 1024

        self.playback_button = QPushButton("▶ 再生")
        self.playback_button.setProperty("primary", True)
        self.stop_playback_button = QPushButton("■ 停止")
        self.add_clip_button = QPushButton("＋ クリップ")
        self.add_clip_button.setProperty("primary", True)
        self.add_track_button = QPushButton("＋ トラック")
        self.split_button = QPushButton("分割")
        self.cut_button = QPushButton("切り取り")
        self.copy_button = QPushButton("コピー")
        self.paste_button = QPushButton("貼り付け")
        self.duplicate_button = QPushButton("複製")
        self.group_button = QPushButton("グループ化")
        self.ungroup_button = QPushButton("グループ解除")
        for control in (
            self.cut_button, self.copy_button, self.paste_button,
            self.duplicate_button, self.group_button, self.ungroup_button,
        ):
            control.setEnabled(False)
        self.cut_button.setToolTip("選択クリップ（グループは全体）を切り取り、貼り付け用に保持します")
        self.copy_button.setToolTip("選択クリップ（グループは全体）をコピーします")
        self.paste_button.setToolTip("コピーしたクリップを再生ヘッド位置に貼り付けます")
        self.duplicate_button.setToolTip("選択クリップ（グループは全体）を直後に複製します")
        self.group_button.setToolTip("複数選択したクリップを1つのグループとして扱います")
        self.ungroup_button.setToolTip("選択したグループを解除します")
        self.delete_button = QPushButton("削除")
        self.delete_button.setProperty("variant", "danger")
        self.zoom_out_button = QPushButton("−")
        self.zoom_in_button = QPushButton("＋")
        self.beat_snap_checkbox = QCheckBox("拍スナップ")
        self.beat_snap_checkbox.setEnabled(False)
        self.frame_snap_checkbox = QCheckBox("フレーム吸着")
        self.frame_snap_checkbox.setChecked(True)
        self.frame_snap_checkbox.setToolTip("移動・トリミングをタイムラインのフレーム単位に合わせます")
        self.undo_button = QPushButton("↶ 元に戻す")
        self.redo_button = QPushButton("↷ やり直す")
        self.undo_button.setEnabled(False)
        self.redo_button.setEnabled(False)
        self.track_lock_button = QPushButton("トラックをロック")
        self.track_lock_button.setEnabled(False)
        self.ripple_edit_checkbox = QCheckBox("リップル編集")
        self.ripple_edit_checkbox.setToolTip("右端をトリミングすると、後続クリップを同じ量だけ移動します")
        self.roll_edit_checkbox = QCheckBox("ロール編集")
        self.roll_edit_checkbox.setToolTip("隣接クリップの境界をドラッグして、片側を伸ばした分だけ反対側を短くします")
        self.ripple_delete_button = QPushButton("リップル削除")
        self.ripple_delete_button.setEnabled(False)
        self.selection_label = QLabel("クリップ未選択")
        self.selection_label.setObjectName("timelineMeta")
        self.status_label = QLabel("ドラッグ: 移動／左右端: トリム")
        self.status_label.setObjectName("mutedLabel")

        self.volume_spinbox = QDoubleSpinBox()
        self.volume_spinbox.setRange(0.0, 100.0)
        self.volume_spinbox.setDecimals(0)
        self.volume_spinbox.setSingleStep(5.0)
        self.volume_spinbox.setSuffix("%")
        self.volume_spinbox.setFixedWidth(76)
        self.fade_in_spinbox = QDoubleSpinBox()
        self.fade_in_spinbox.setRange(0.0, 600.0)
        self.fade_in_spinbox.setDecimals(2)
        self.fade_in_spinbox.setSingleStep(0.05)
        self.fade_in_spinbox.setSuffix(" s")
        self.fade_in_spinbox.setFixedWidth(82)
        self.fade_out_spinbox = QDoubleSpinBox()
        self.fade_out_spinbox.setRange(0.0, 600.0)
        self.fade_out_spinbox.setDecimals(2)
        self.fade_out_spinbox.setSingleStep(0.05)
        self.fade_out_spinbox.setSuffix(" s")
        self.fade_out_spinbox.setFixedWidth(82)

        self.keyframe_property_combo = QComboBox()
        for label, property_name in (
            ("音量", "volume"),
            ("X位置", "position_x"),
            ("Y位置", "position_y"),
            ("サイズ", "scale"),
            ("不透明度", "opacity"),
            ("回転", "rotation_deg"),
        ):
            self.keyframe_property_combo.addItem(label, property_name)
        self.keyframe_value_spinbox = QDoubleSpinBox()
        self.keyframe_value_spinbox.setRange(0.0, 100.0)
        self.keyframe_value_spinbox.setDecimals(0)
        self.keyframe_value_spinbox.setSingleStep(5.0)
        self.keyframe_value_spinbox.setSuffix("%")
        self.keyframe_value_spinbox.setFixedWidth(76)
        self.keyframe_interpolation_combo = QComboBox()
        self.keyframe_interpolation_combo.addItem("直線", "linear")
        self.keyframe_interpolation_combo.addItem("保持", "hold")
        self.keyframe_interpolation_combo.addItem("イーズ", "ease_in_out")
        self.add_keyframe_button = QPushButton("＋ キー追加")
        self.remove_keyframe_button = QPushButton("キー削除")
        self.keyframe_count_label = QLabel("キー: 0")
        for control in (
            self.keyframe_property_combo,
            self.keyframe_value_spinbox,
            self.keyframe_interpolation_combo,
            self.add_keyframe_button,
            self.remove_keyframe_button,
        ):
            control.setEnabled(False)

        self.auto_character_position_checkbox = QCheckBox("自動配置")
        self.position_x_spinbox = QDoubleSpinBox()
        self.position_x_spinbox.setRange(0.0, 100.0)
        self.position_x_spinbox.setDecimals(1)
        self.position_x_spinbox.setSuffix("%")
        self.position_x_spinbox.setFixedWidth(76)
        self.position_y_spinbox = QDoubleSpinBox()
        self.position_y_spinbox.setRange(0.0, 100.0)
        self.position_y_spinbox.setDecimals(1)
        self.position_y_spinbox.setSuffix("%")
        self.position_y_spinbox.setFixedWidth(76)
        self.character_scale_spinbox = QDoubleSpinBox()
        self.character_scale_spinbox.setRange(10.0, 250.0)
        self.character_scale_spinbox.setDecimals(0)
        self.character_scale_spinbox.setSingleStep(5.0)
        self.character_scale_spinbox.setSuffix("%")
        self.character_scale_spinbox.setFixedWidth(76)
        self.character_rotation_spinbox = QDoubleSpinBox()
        self.character_rotation_spinbox.setRange(-180.0, 180.0)
        self.character_rotation_spinbox.setDecimals(1)
        self.character_rotation_spinbox.setSuffix("°")
        self.character_rotation_spinbox.setFixedWidth(76)
        self.auto_character_position_checkbox.setChecked(True)
        for control in (
            self.auto_character_position_checkbox,
            self.position_x_spinbox,
            self.position_y_spinbox,
            self.character_scale_spinbox,
            self.character_rotation_spinbox,
        ):
            control.setEnabled(False)
        for control in (self.volume_spinbox, self.fade_in_spinbox, self.fade_out_spinbox):
            control.setEnabled(False)
            control.setKeyboardTracking(False)

        self.canvas = TimelineCanvas(self.model)
        self.scroll = QScrollArea()
        self.scroll.setObjectName("timelineScrollArea")
        self.scroll.setWidget(self.canvas)
        self.scroll.setWidgetResizable(False)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.setObjectName("timelineEditorPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 7, 8, 8)
        layout.setSpacing(6)

        if not self.external_toolbar:
            toolbar = QHBoxLayout()
            toolbar.setSpacing(5)
            for group in self.workspace_toolbar_groups():
                if toolbar.count():
                    toolbar.addSpacing(6)
                for control in group:
                    toolbar.addWidget(control)
            toolbar.addStretch(1)
            toolbar.addWidget(self.selection_label)
            toolbar.addWidget(self.status_label)
            layout.addLayout(toolbar)

        self.audio_controls_widget = QWidget()
        self.audio_controls_widget.setObjectName("timelineAudioControls")
        audio_controls = QHBoxLayout(self.audio_controls_widget)
        audio_controls.setContentsMargins(0, 0, 0, 0)
        audio_controls.setSpacing(6)
        audio_controls.addWidget(QLabel("選択音声クリップ"))
        audio_controls.addWidget(QLabel("音量"))
        audio_controls.addWidget(self.volume_spinbox)
        audio_controls.addWidget(QLabel("フェードイン"))
        audio_controls.addWidget(self.fade_in_spinbox)
        audio_controls.addWidget(QLabel("フェードアウト"))
        audio_controls.addWidget(self.fade_out_spinbox)
        audio_controls.addStretch(1)

        self.keyframe_controls_widget = QWidget()
        self.keyframe_controls_widget.setObjectName("timelineKeyframeControls")
        keyframe_controls = QHBoxLayout(self.keyframe_controls_widget)
        keyframe_controls.setContentsMargins(0, 0, 0, 0)
        keyframe_controls.setSpacing(6)
        keyframe_controls.addWidget(QLabel("キーフレーム"))
        keyframe_controls.addWidget(self.keyframe_property_combo)
        keyframe_controls.addWidget(QLabel("値"))
        keyframe_controls.addWidget(self.keyframe_value_spinbox)
        keyframe_controls.addWidget(QLabel("補間"))
        keyframe_controls.addWidget(self.keyframe_interpolation_combo)
        keyframe_controls.addWidget(self.add_keyframe_button)
        keyframe_controls.addWidget(self.remove_keyframe_button)
        keyframe_controls.addWidget(self.keyframe_count_label)
        keyframe_controls.addStretch(1)

        self.character_controls_widget = QWidget()
        self.character_controls_widget.setObjectName("timelineCharacterControls")
        character_controls = QHBoxLayout(self.character_controls_widget)
        character_controls.setContentsMargins(0, 0, 0, 0)
        character_controls.setSpacing(6)
        character_controls.addWidget(QLabel("選択キャラクター"))
        character_controls.addWidget(self.auto_character_position_checkbox)
        character_controls.addWidget(QLabel("X"))
        character_controls.addWidget(self.position_x_spinbox)
        character_controls.addWidget(QLabel("Y"))
        character_controls.addWidget(self.position_y_spinbox)
        character_controls.addWidget(QLabel("サイズ"))
        character_controls.addWidget(self.character_scale_spinbox)
        character_controls.addWidget(QLabel("回転"))
        character_controls.addWidget(self.character_rotation_spinbox)
        character_controls.addStretch(1)

        layout.addWidget(self.audio_controls_widget)
        layout.addWidget(self.keyframe_controls_widget)
        layout.addWidget(self.character_controls_widget)
        layout.addWidget(self.scroll, stretch=1)

        self.canvas.changed.connect(self._on_canvas_changed)
        self.canvas.playhead_changed.connect(self._on_playhead_changed)
        self.canvas.selection_changed.connect(self._on_selection_changed)
        self.canvas.track_selection_changed.connect(self._on_track_selection_changed)
        self.playback_button.clicked.connect(self.playback_toggle_requested.emit)
        self.stop_playback_button.clicked.connect(self.playback_stop_requested.emit)
        self.add_clip_button.clicked.connect(self.add_clip_requested.emit)
        self.add_track_button.clicked.connect(self.add_track_requested.emit)
        self.split_button.clicked.connect(self.split_selected_at_playhead)
        self.delete_button.clicked.connect(self.delete_selected)
        self.zoom_out_button.clicked.connect(lambda: self._zoom(-12))
        self.zoom_in_button.clicked.connect(lambda: self._zoom(12))
        self.beat_snap_checkbox.toggled.connect(self._on_beat_snap_toggled)
        self.frame_snap_checkbox.toggled.connect(self.canvas.set_frame_snap_enabled)
        self.undo_button.clicked.connect(self.undo)
        self.redo_button.clicked.connect(self.redo)
        self.undo_shortcut = QShortcut(QKeySequence.StandardKey.Undo, self)
        self.redo_shortcut = QShortcut(QKeySequence.StandardKey.Redo, self)
        self.redo_alternate_shortcut = QShortcut(QKeySequence("Ctrl+Shift+Z"), self)
        # Keep standard clipboard shortcuts scoped to the timeline canvas so
        # Ctrl/Cmd+C/X/V continue to work normally inside inspector text fields.
        self.cut_shortcut = QShortcut(QKeySequence.StandardKey.Cut, self.canvas)
        self.copy_shortcut = QShortcut(QKeySequence.StandardKey.Copy, self.canvas)
        self.paste_shortcut = QShortcut(QKeySequence.StandardKey.Paste, self.canvas)
        self.duplicate_shortcut = QShortcut(QKeySequence("Ctrl+D"), self)
        self.group_shortcut = QShortcut(QKeySequence("Ctrl+G"), self)
        self.ungroup_shortcut = QShortcut(QKeySequence("Ctrl+Shift+G"), self)
        for shortcut in (
            self.undo_shortcut, self.redo_shortcut, self.redo_alternate_shortcut,
            self.duplicate_shortcut, self.group_shortcut, self.ungroup_shortcut,
        ):
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        for shortcut in (self.cut_shortcut, self.copy_shortcut, self.paste_shortcut):
            shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self.undo_shortcut.activated.connect(self.undo)
        self.redo_shortcut.activated.connect(self.redo)
        self.redo_alternate_shortcut.activated.connect(self.redo)
        self.cut_shortcut.activated.connect(self.cut_selected)
        self.copy_shortcut.activated.connect(self.copy_selected)
        self.paste_shortcut.activated.connect(self.paste_selected)
        self.cut_button.clicked.connect(self.cut_selected)
        self.copy_button.clicked.connect(self.copy_selected)
        self.paste_button.clicked.connect(self.paste_selected)
        self.duplicate_shortcut.activated.connect(self.duplicate_selected)
        self.group_shortcut.activated.connect(self.group_selected)
        self.ungroup_shortcut.activated.connect(self.ungroup_selected)
        self.duplicate_button.clicked.connect(self.duplicate_selected)
        self.group_button.clicked.connect(self.group_selected)
        self.ungroup_button.clicked.connect(self.ungroup_selected)
        self.canvas.set_frame_snap_enabled(self.frame_snap_checkbox.isChecked())
        self.ripple_edit_checkbox.toggled.connect(self.canvas.set_ripple_edit_enabled)
        self.roll_edit_checkbox.toggled.connect(self.canvas.set_roll_edit_enabled)
        self.ripple_delete_button.clicked.connect(self.ripple_delete_selected)
        self.track_lock_button.clicked.connect(self.toggle_selected_track_lock)
        self.changed.connect(self._capture_history)
        self.add_keyframe_button.clicked.connect(self.add_keyframe_at_playhead)
        self.remove_keyframe_button.clicked.connect(self.remove_keyframe_at_playhead)
        self.keyframe_property_combo.currentIndexChanged.connect(
            self._on_keyframe_property_changed
        )
        self.volume_spinbox.valueChanged.connect(self._apply_audio_controls)
        self.fade_in_spinbox.valueChanged.connect(self._apply_audio_controls)
        self.fade_out_spinbox.valueChanged.connect(self._apply_audio_controls)
        self.auto_character_position_checkbox.toggled.connect(self._apply_character_controls)
        self.position_x_spinbox.valueChanged.connect(self._apply_character_controls)
        self.position_y_spinbox.valueChanged.connect(self._apply_character_controls)
        self.character_scale_spinbox.valueChanged.connect(self._apply_character_controls)
        self.character_rotation_spinbox.valueChanged.connect(self._apply_character_controls)
        self._on_selection_changed("")

    def workspace_toolbar_groups(self) -> tuple[tuple[QWidget, ...], ...]:
        """Return editing controls grouped for a main-window toolbar.

        The same controls remain available in a standalone TimelineEditorWidget;
        the main application can relocate them without duplicating behavior.
        """
        return (
            (self.playback_button, self.stop_playback_button),
            (self.add_clip_button, self.add_track_button),
            (
                self.split_button,
                self.cut_button,
                self.copy_button,
                self.paste_button,
                self.duplicate_button,
                self.group_button,
                self.ungroup_button,
                self.delete_button,
            ),
            (
                self.zoom_out_button,
                self.zoom_in_button,
                self.beat_snap_checkbox,
                self.frame_snap_checkbox,
            ),
            (self.undo_button, self.redo_button),
            (
                self.ripple_edit_checkbox,
                self.roll_edit_checkbox,
                self.ripple_delete_button,
                self.track_lock_button,
            ),
        )

    def _history_snapshot(self) -> dict:
        """Capture timeline content and the selection needed to resume editing."""
        canvas = getattr(self, "canvas", None)
        return {
            "model": self.model.to_dict(),
            "selected_clip_ids": sorted(canvas.selected_clip_ids) if canvas else [],
            "selected_clip_id": canvas.selected_clip_id if canvas else None,
            "selected_track_id": canvas.selected_track_id if canvas else None,
        }

    def _sync_current_history_selection(self) -> None:
        """Keep the current snapshot's selection fresh without creating an undo step."""
        if self._history_restoring or not hasattr(self, "canvas"):
            return
        try:
            current_model = self.model.to_dict()
        except TimelineError:
            return
        if current_model != self._history_current_state.get("model"):
            # A model edit is awaiting _capture_history; preserve its pre-edit
            # selection in the snapshot that will become the undo target.
            return
        snapshot = dict(self._history_current_state)
        snapshot["selected_clip_ids"] = sorted(self.canvas.selected_clip_ids)
        snapshot["selected_clip_id"] = self.canvas.selected_clip_id
        snapshot["selected_track_id"] = self.canvas.selected_track_id
        self._history_current_state = snapshot
        self._history_current_size = self._history_snapshot_size(snapshot)

    @staticmethod
    def _history_snapshot_size(snapshot: dict) -> int:
        """Estimate the retained JSON snapshot size for bounded undo memory."""
        try:
            # Default JSON escaping produces ASCII text, so character count
            # is also an exact encoded-byte count without a second large buffer.
            return 4 * len(
                json.dumps(snapshot, separators=(",", ":"), allow_nan=False)
            )
        except (TypeError, ValueError):
            return len(repr(snapshot).encode("utf-8", errors="replace"))

    def _trim_undo_history(self) -> None:
        while (
            self._undo_history
            and (
                len(self._undo_history) > self._history_limit
                or self._undo_history_bytes > self._history_byte_limit
            )
        ):
            self._undo_history.pop(0)
            self._undo_history_bytes -= self._undo_history_sizes.pop(0)

    def _trim_redo_history(self) -> None:
        while (
            self._redo_history
            and (
                len(self._redo_history) > self._history_limit
                or self._redo_history_bytes > self._history_byte_limit
            )
        ):
            # The redo target is at the end of the list. Drop the farthest
            # future snapshot first so the next redo operation remains valid.
            self._redo_history.pop(0)
            self._redo_history_bytes -= self._redo_history_sizes.pop(0)

    def _clear_redo_history(self) -> None:
        self._redo_history.clear()
        self._redo_history_sizes.clear()
        self._redo_history_bytes = 0

    def _sync_history_controls(self) -> None:
        self.undo_button.setEnabled(bool(self._undo_history))
        self.redo_button.setEnabled(bool(self._redo_history))

    def _capture_history(self) -> None:
        if self._history_restoring:
            return
        try:
            snapshot = self._history_snapshot()
        except TimelineError:
            return
        if snapshot == self._history_current_state:
            return
        self._undo_history.append(self._history_current_state)
        self._undo_history_sizes.append(self._history_current_size)
        self._undo_history_bytes += self._history_current_size
        self._trim_undo_history()
        self._history_current_state = snapshot
        self._history_current_size = self._history_snapshot_size(snapshot)
        self._clear_redo_history()
        self._sync_history_controls()

    def _restore_history(self, snapshot: dict) -> None:
        restored = TimelineModel.from_dict(snapshot["model"])
        self._history_restoring = True
        try:
            self.model.tracks = restored.tracks
            self.model.clips = restored.clips
            self.model.frame_rate = restored.frame_rate
            self.canvas.model = self.model
            valid_clip_ids = {clip.id for clip in self.model.clips}
            selected_ids = set(snapshot.get("selected_clip_ids", [])) & valid_clip_ids
            active_id = snapshot.get("selected_clip_id")
            if active_id not in selected_ids:
                active_id = None
            self.canvas._set_selection(selected_ids, active_id)
            track_id = snapshot.get("selected_track_id")
            if track_id and self.model.get_track(track_id) is not None:
                self.canvas.selected_track_id = track_id
            else:
                self.canvas.selected_track_id = None
            self._sync_track_lock_button()
            self.refresh()
            self.changed.emit()
        finally:
            self._history_restoring = False
        self._history_current_state = self._history_snapshot()
        self._history_current_size = self._history_snapshot_size(
            self._history_current_state
        )
        self._sync_history_controls()

    def undo(self) -> None:
        if not self._undo_history:
            return
        target = self._undo_history.pop()
        self._undo_history_bytes -= self._undo_history_sizes.pop()
        self._redo_history.append(self._history_current_state)
        self._redo_history_sizes.append(self._history_current_size)
        self._redo_history_bytes += self._history_current_size
        self._trim_redo_history()
        self._restore_history(target)

    def redo(self) -> None:
        if not self._redo_history:
            return
        target = self._redo_history.pop()
        self._redo_history_bytes -= self._redo_history_sizes.pop()
        self._undo_history.append(self._history_current_state)
        self._undo_history_sizes.append(self._history_current_size)
        self._undo_history_bytes += self._history_current_size
        self._trim_undo_history()
        self._restore_history(target)

    def set_beat_grid_config(self, config: dict | None) -> None:
        normalized = None
        if isinstance(config, dict):
            try:
                bpm = float(config["bpm"])
                offset = float(config["offset_seconds"])
                beats_per_bar = int(config.get("beats_per_bar", 4))
                snap_enabled = config.get("snap_to_beats", False)
                if (
                    math.isfinite(bpm)
                    and 40.0 <= bpm <= 240.0
                    and math.isfinite(offset)
                    and abs(offset) <= 3_600.0
                    and 1 <= beats_per_bar <= 12
                    and isinstance(snap_enabled, bool)
                ):
                    normalized = {
                        "bpm": bpm,
                        "offset_seconds": offset,
                        "beats_per_bar": beats_per_bar,
                        "snap_to_beats": snap_enabled,
                    }
            except (KeyError, TypeError, ValueError, OverflowError):
                normalized = None
        self.beat_grid_config = normalized
        self.canvas.set_beat_grid(normalized)
        blocker = QSignalBlocker(self.beat_snap_checkbox)
        self.beat_snap_checkbox.setEnabled(normalized is not None)
        self.beat_snap_checkbox.setChecked(
            bool(normalized and normalized["snap_to_beats"])
        )
        del blocker

    def _on_beat_snap_toggled(self, enabled: bool) -> None:
        if self.beat_grid_config is None:
            return
        self.beat_grid_config["snap_to_beats"] = bool(enabled)
        self.canvas.set_beat_grid(self.beat_grid_config)
        self.changed.emit()

    @property
    def selected_clip_id(self) -> str | None:
        return self.canvas.selected_clip_id

    @property
    def playhead_seconds(self) -> float:
        return self.canvas.playhead_seconds

    def _on_playhead_changed(self, seconds: float) -> None:
        self._sync_keyframe_controls(
            self.model.get_clip(self.selected_clip_id or ""),
            self.volume_spinbox.isEnabled(),
        )
        self.playhead_changed.emit(seconds)

    def _on_track_selection_changed(self, track_id: str) -> None:
        self.canvas.selected_track_id = track_id or None
        self._sync_track_lock_button()
        self.canvas.update()

    def _sync_track_lock_button(self) -> None:
        track = self.model.get_track(self.canvas.selected_track_id or "")
        self.track_lock_button.setEnabled(track is not None)
        self.track_lock_button.setText(
            "トラックをロック解除"
            if track is not None and track.locked else "トラックをロック"
        )

    def toggle_selected_track_lock(self) -> None:
        track = self.model.get_track(self.canvas.selected_track_id or "")
        if track is None:
            self.status_label.setText("ロックするトラックを選択してください")
            return
        track.locked = not track.locked
        self._sync_track_lock_button()
        self._on_selection_changed(self.selected_clip_id or "")
        self.canvas.update()
        self.changed.emit()
        self.status_label.setText(
            f"トラック「{track.name}」を"
            + ("ロックしました" if track.locked else "ロック解除しました")
        )

    def _on_selection_changed(self, clip_id: str) -> None:
        self._sync_current_history_selection()
        selected = [
            self.model.get_clip(item_id)
            for item_id in self.canvas.selected_clip_ids
        ]
        selected = [clip for clip in selected if clip is not None]
        clip = self.model.get_clip(clip_id) if clip_id else None
        self._sync_track_lock_button()
        if not selected or clip is None:
            self.cut_button.setEnabled(False)
            self.copy_button.setEnabled(False)
            self.paste_button.setEnabled(bool(self._clip_clipboard))
            self.duplicate_button.setEnabled(False)
            self.group_button.setEnabled(False)
            self.ungroup_button.setEnabled(False)
            self.selection_label.setText("クリップ未選択")
            self.split_button.setEnabled(False)
            self.delete_button.setEnabled(False)
            self.ripple_delete_button.setEnabled(False)
            self._sync_audio_controls(None, False)
            self._sync_character_controls(None, False)
            self._sync_keyframe_controls(None, False)
            return

        unlocked = [
            item for item in selected
            if (track := self.model.get_track(item.track_id)) is not None
            and not track.locked
        ]
        editable_selection = len(unlocked) == len(selected)
        self.cut_button.setEnabled(editable_selection)
        self.copy_button.setEnabled(True)
        self.paste_button.setEnabled(bool(self._clip_clipboard))
        self.duplicate_button.setEnabled(editable_selection)
        self.group_button.setEnabled(editable_selection and len(selected) >= 2)
        self.ungroup_button.setEnabled(
            editable_selection and any(item.group_id is not None for item in selected)
        )
        if len(selected) > 1:
            self.selection_label.setText(f"{len(selected)}個のクリップを選択")
            self.split_button.setEnabled(False)
            self.delete_button.setEnabled(bool(unlocked))
            self.ripple_delete_button.setEnabled(bool(unlocked))
            self._sync_audio_controls(None, False)
            self._sync_character_controls(None, False)
            self._sync_keyframe_controls(None, False)
            return

        track = self.model.get_track(clip.track_id)
        locked = track is None or track.locked
        suffix = "  [LOCKED]" if locked else ""
        self.selection_label.setText(f"{clip.name}  {clip.start:.2f}s–{clip.end:.2f}s{suffix}")
        self.split_button.setEnabled(not locked)
        self.delete_button.setEnabled(not locked)
        self.ripple_delete_button.setEnabled(not locked)
        self._sync_audio_controls(
            clip,
            not locked and track is not None and track.kind == "audio"
            and clip.kind in {"audio", "voice"},
        )
        self._sync_character_controls(
            clip, not locked and clip.kind in {"video", "image", "character"}
        )
        keyframe_enabled = not locked and track is not None and (
            (track.kind == "audio" and clip.kind in {"audio", "voice"})
            or (
                track.kind in {"video", "overlay", "other"}
                and clip.kind in {"video", "image", "character"}
            )
        )
        self._sync_keyframe_controls(clip, keyframe_enabled)

    def _sync_audio_controls(self, clip: TimelineClip | None, enabled: bool) -> None:
        controls = (self.volume_spinbox, self.fade_in_spinbox, self.fade_out_spinbox)
        blockers = [QSignalBlocker(control) for control in controls]
        for control in controls:
            control.setEnabled(enabled)
        self.audio_controls_widget.setVisible(bool(enabled))
        if clip is None:
            self.volume_spinbox.setValue(100.0)
            self.fade_in_spinbox.setMaximum(600.0)
            self.fade_out_spinbox.setMaximum(600.0)
            self.fade_in_spinbox.setValue(0.0)
            self.fade_out_spinbox.setValue(0.0)
        else:
            self.volume_spinbox.setValue(clip.volume * 100.0)
            self.fade_in_spinbox.setMaximum(clip.duration)
            self.fade_out_spinbox.setMaximum(clip.duration)
            self.fade_in_spinbox.setValue(clip.fade_in)
            self.fade_out_spinbox.setValue(clip.fade_out)
        del blockers

    def _sync_character_controls(
        self, clip: TimelineClip | None, enabled: bool
    ) -> None:
        controls = (
            self.auto_character_position_checkbox,
            self.position_x_spinbox,
            self.position_y_spinbox,
            self.character_scale_spinbox,
            self.character_rotation_spinbox,
        )
        blockers = [QSignalBlocker(control) for control in controls]
        for control in controls:
            control.setEnabled(enabled)
        self.character_controls_widget.setVisible(bool(enabled))
        if clip is None:
            self.auto_character_position_checkbox.setChecked(True)
            self.position_x_spinbox.setValue(50.0)
            self.position_y_spinbox.setValue(50.0)
            self.character_scale_spinbox.setValue(100.0)
            self.character_rotation_spinbox.setValue(0.0)
        else:
            automatic = clip.position_x is None
            self.auto_character_position_checkbox.setChecked(automatic)
            self.position_x_spinbox.setValue(
                50.0 if automatic else float(clip.position_x) * 100.0
            )
            self.position_y_spinbox.setValue(
                50.0 if automatic else float(clip.position_y) * 100.0
            )
            self.character_scale_spinbox.setValue(clip.scale * 100.0)
            self.character_rotation_spinbox.setValue(clip.rotation_deg)
        self.position_x_spinbox.setEnabled(enabled and not self.auto_character_position_checkbox.isChecked())
        self.position_y_spinbox.setEnabled(enabled and not self.auto_character_position_checkbox.isChecked())
        del blockers

    def _apply_character_controls(self, _value=None) -> None:
        clip = self.model.get_clip(self.selected_clip_id or "")
        if clip is None or clip.kind not in {"video", "image", "character"} or not self.character_scale_spinbox.isEnabled():
            return
        automatic = self.auto_character_position_checkbox.isChecked()
        try:
            self.model.set_visual_transform(
                clip.id,
                position_x=None if automatic else self.position_x_spinbox.value() / 100.0,
                position_y=None if automatic else self.position_y_spinbox.value() / 100.0,
                scale=self.character_scale_spinbox.value() / 100.0,
                rotation_deg=self.character_rotation_spinbox.value(),
            )
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            self._on_selection_changed(clip.id)
            return
        self.position_x_spinbox.setEnabled(not automatic)
        self.position_y_spinbox.setEnabled(not automatic)
        self.canvas.update()
        self.changed.emit()

    def _sync_keyframe_controls(
        self, clip: TimelineClip | None, enabled: bool
    ) -> None:
        local_time = self.playhead_seconds - clip.start if clip is not None else -1.0
        in_clip = clip is not None and -1e-9 <= local_time <= clip.duration + 1e-9
        if clip is None:
            properties = [("音量", "volume")]
        elif clip.kind in {"audio", "voice"}:
            properties = [("音量", "volume")]
        elif clip.kind in {"video", "image", "character"}:
            properties = [
                ("X位置", "position_x"),
                ("Y位置", "position_y"),
                ("サイズ", "scale"),
                ("不透明度", "opacity"),
                ("回転", "rotation_deg"),
            ]
        else:
            properties = []

        requested_property = self.keyframe_property_combo.currentData()
        combo_blocker = QSignalBlocker(self.keyframe_property_combo)
        self.keyframe_property_combo.clear()
        for label, property_name in properties:
            self.keyframe_property_combo.addItem(label, property_name)
        selected_index = self.keyframe_property_combo.findData(requested_property)
        if selected_index < 0 and properties:
            selected_index = 0
        if selected_index >= 0:
            self.keyframe_property_combo.setCurrentIndex(selected_index)
        del combo_blocker

        property_name = self.keyframe_property_combo.currentData() or "volume"
        editable = bool(enabled and in_clip and properties)
        self.keyframe_controls_widget.setVisible(bool(enabled and properties))
        blockers = [
            QSignalBlocker(self.keyframe_value_spinbox),
            QSignalBlocker(self.keyframe_interpolation_combo),
        ]
        self.keyframe_property_combo.setEnabled(bool(enabled and properties))
        self.keyframe_value_spinbox.setEnabled(editable)
        self.keyframe_interpolation_combo.setEnabled(editable)
        self.add_keyframe_button.setEnabled(editable)

        if property_name == "rotation_deg":
            self.keyframe_value_spinbox.setRange(-180.0, 180.0)
            self.keyframe_value_spinbox.setDecimals(1)
            self.keyframe_value_spinbox.setSingleStep(5.0)
            self.keyframe_value_spinbox.setSuffix("°")
        elif property_name == "scale":
            self.keyframe_value_spinbox.setRange(10.0, 250.0)
            self.keyframe_value_spinbox.setDecimals(0)
            self.keyframe_value_spinbox.setSingleStep(5.0)
            self.keyframe_value_spinbox.setSuffix("%")
        else:
            self.keyframe_value_spinbox.setRange(0.0, 100.0)
            self.keyframe_value_spinbox.setDecimals(0)
            self.keyframe_value_spinbox.setSingleStep(5.0)
            self.keyframe_value_spinbox.setSuffix("%")

        if clip is None:
            self.keyframe_value_spinbox.setValue(100.0)
            self.keyframe_count_label.setText("キー: 0")
            self.remove_keyframe_button.setEnabled(False)
        else:
            sample_time = min(max(0.0, local_time), clip.duration)
            current_value = clip.keyframed_value(property_name, sample_time)
            display_value = (
                current_value if property_name == "rotation_deg"
                else current_value * 100.0
            )
            self.keyframe_value_spinbox.setValue(display_value)
            property_keys = [
                item for item in clip.keyframes
                if item.get("property", "volume") == property_name
            ]
            self.keyframe_count_label.setText(f"キー: {len(property_keys)}")
            tolerance = max(1e-6, 0.5 / self.model.frame_rate)
            has_nearby = any(
                abs(item["time"] - sample_time) <= tolerance
                for item in property_keys
            )
            self.remove_keyframe_button.setEnabled(editable and has_nearby)
        del blockers

    def _on_keyframe_property_changed(self, _index: int = 0) -> None:
        clip = self.model.get_clip(self.selected_clip_id or "")
        self._sync_keyframe_controls(
            clip, self.keyframe_property_combo.isEnabled()
        )

    def add_keyframe_at_playhead(self) -> None:
        clip = self.model.get_clip(self.selected_clip_id or "")
        track = self.model.get_track(clip.track_id) if clip is not None else None
        property_name = self.keyframe_property_combo.currentData()
        audio_property = property_name == "volume"
        visual_property = property_name in {
            "position_x", "position_y", "scale", "opacity", "rotation_deg"
        }
        if (
            clip is None or track is None or track.locked
            or not (
                audio_property and track.kind == "audio" and clip.kind in {"audio", "voice"}
                or visual_property
                and track.kind in {"video", "overlay", "other"}
                and clip.kind in {"video", "image", "character"}
            )
        ):
            self.status_label.setText("キーフレームを設定できる映像・音声クリップを1つ選択してください")
            return
        local_time = self.playhead_seconds - clip.start
        if not -1e-9 <= local_time <= clip.duration:
            self.status_label.setText("再生ヘッドを選択クリップの範囲内に移動してください")
            return
        raw_value = self.keyframe_value_spinbox.value()
        key_value = raw_value if property_name == "rotation_deg" else raw_value / 100.0
        try:
            self.model.set_keyframe(
                clip.id,
                min(max(0.0, local_time), clip.duration),
                key_value,
                interpolation=str(self.keyframe_interpolation_combo.currentData()),
                property_name=str(property_name),
            )
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        self.canvas.update()
        self.commit_external_edit()
        self.status_label.setText(f"{self.keyframe_property_combo.currentText()}キーフレームを追加・更新しました")

    def remove_keyframe_at_playhead(self) -> None:
        clip = self.model.get_clip(self.selected_clip_id or "")
        property_name = self.keyframe_property_combo.currentData()
        if clip is None or not property_name:
            return
        local_time = self.playhead_seconds - clip.start
        if not self.model.remove_keyframe(
            clip.id, local_time, property_name=str(property_name)
        ):
            self.status_label.setText("再生ヘッド付近に選択プロパティのキーフレームがありません")
            return
        self.canvas.update()
        self.commit_external_edit()
        self.status_label.setText(f"{self.keyframe_property_combo.currentText()}キーフレームを削除しました")

    def _apply_audio_controls(self, _value: float = 0.0) -> None:
        clip = self.model.get_clip(self.selected_clip_id or "")
        if clip is None or not self.volume_spinbox.isEnabled():
            return
        try:
            self.model.set_audio_properties(
                clip.id,
                volume=self.volume_spinbox.value() / 100.0,
                fade_in=self.fade_in_spinbox.value(),
                fade_out=self.fade_out_spinbox.value(),
            )
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            self._on_selection_changed(clip.id)
            return
        self.canvas.update()
        self.changed.emit()

    def _on_canvas_changed(self) -> None:
        self._on_selection_changed(self.selected_clip_id or "")
        self.changed.emit()

    def commit_external_edit(self) -> None:
        """Record and refresh a model edit made by a docked property editor."""
        self._capture_history()
        self.refresh()
        self.changed.emit()

    def _zoom(self, delta: int) -> None:
        self.canvas.pixels_per_second = min(180, max(30, self.canvas.pixels_per_second + delta))
        self.canvas.refresh()

    def set_model(self, model: TimelineModel) -> None:
        self._clip_clipboard.clear()
        self.model = model
        self.canvas.set_model(model)
        self._sync_track_lock_button()
        self._undo_history.clear()
        self._redo_history.clear()
        self._undo_history_sizes.clear()
        self._redo_history_sizes.clear()
        self._undo_history_bytes = 0
        self._redo_history_bytes = 0
        self._history_current_state = self._history_snapshot()
        self._history_current_size = self._history_snapshot_size(
            self._history_current_state
        )
        self._sync_history_controls()
        self._on_selection_changed("")

    def refresh(self) -> None:
        self.canvas.refresh()
        self._on_selection_changed(self.selected_clip_id or "")

    def set_playhead(self, seconds: float) -> None:
        self.canvas.set_playhead(seconds)
        self._on_selection_changed(self.selected_clip_id or "")

    def set_playback_state(self, playing: bool) -> None:
        self.playback_button.setText("Ⅱ 一時停止" if playing else "▶ 再生")

    def split_selected_at_playhead(self) -> None:
        clip_id = self.selected_clip_id
        if len(self.canvas.selected_clip_ids) > 1:
            self.status_label.setText("分割するクリップを1つだけ選択してください")
            return
        if clip_id is None:
            self.status_label.setText("分割するクリップを選択してください")
            return
        selected_clip = self.model.get_clip(clip_id)
        selected_track = self.model.get_track(selected_clip.track_id) if selected_clip else None
        if selected_track is None or selected_track.locked:
            self.status_label.setText("ロックされたトラックのクリップは分割できません")
            return
        try:
            left, right = self.model.split_clip(clip_id, self.playhead_seconds)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        self.canvas._set_selected_clip(right.id)
        self.refresh()
        self.changed.emit()
        self.status_label.setText("クリップを分割しました")

    def delete_selected(self) -> None:
        selected_ids = set(self.canvas.selected_clip_ids)
        if not selected_ids and self.selected_clip_id:
            selected_ids.add(self.selected_clip_id)
        removable = []
        skipped = 0
        for clip_id in selected_ids:
            clip = self.model.get_clip(clip_id)
            track = self.model.get_track(clip.track_id) if clip is not None else None
            if clip is None:
                continue
            if track is None or track.locked:
                skipped += 1
            else:
                removable.append(clip_id)
        if not removable:
            self.status_label.setText("選択クリップはロックされているか、存在しません")
            return
        for clip_id in removable:
            self.model.remove_clip(clip_id)
        self.canvas._set_selection(set(), None)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(
            f"{len(removable)}個のクリップを削除しました"
            + (f"（ロック中の{skipped}個は保持）" if skipped else "")
        )

    def _selected_clip_ids(self) -> set[str]:
        selected_ids = set(self.canvas.selected_clip_ids)
        if not selected_ids and self.selected_clip_id:
            selected_ids.add(self.selected_clip_id)
        return selected_ids

    def copy_selected(self) -> None:
        selected_ids = self._selected_clip_ids()
        if not selected_ids:
            self.status_label.setText("コピーするクリップを選択してください")
            return
        try:
            selected_ids = self.model._expand_grouped_clip_ids(selected_ids)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        self._clip_clipboard = [
            clip.to_dict() for clip in self.model.clips if clip.id in selected_ids
        ]
        self.paste_button.setEnabled(bool(self._clip_clipboard))
        self.status_label.setText(f"{len(self._clip_clipboard)}個のクリップをコピーしました")

    def cut_selected(self) -> None:
        selected_ids = self._selected_clip_ids()
        if not selected_ids:
            self.status_label.setText("切り取るクリップを選択してください")
            return
        try:
            selected_ids = self.model._expand_grouped_clip_ids(selected_ids)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        selected = [clip for clip in self.model.clips if clip.id in selected_ids]
        if not selected:
            self.status_label.setText("切り取るクリップがありません")
            return
        for clip in selected:
            track = self.model.get_track(clip.track_id)
            if track is None or track.locked:
                self.status_label.setText(
                    "ロックされたトラックを含むため、切り取りを中止しました"
                )
                return

        self._clip_clipboard = [clip.to_dict() for clip in selected]
        for clip in selected:
            self.model.remove_clip(clip.id)
        self.canvas._set_selection(set(), None)
        self.refresh()
        self.changed.emit()
        self.paste_button.setEnabled(bool(self._clip_clipboard))
        self.status_label.setText(f"{len(selected)}個のクリップを切り取りました")

    def set_clip_asset_validator(self, validator) -> None:
        """Set a project-aware check for asset references retained by the clipboard."""
        self._clip_asset_validator = validator

    def paste_selected(self) -> None:
        if not self._clip_clipboard:
            self.status_label.setText("貼り付けるクリップがありません")
            return
        if self._clip_asset_validator is not None:
            missing_ids = sorted({
                str(snapshot["asset_id"])
                for snapshot in self._clip_clipboard
                if snapshot.get("asset_id") is not None
                and not self._clip_asset_validator(str(snapshot["asset_id"]))
            })
            if missing_ids:
                self.status_label.setText(
                    "素材がプロジェクトから削除されているため、貼り付けを中止しました"
                )
                return
        try:
            pasted = self.model.paste_clips(
                self._clip_clipboard, self.canvas.playhead_seconds
            )
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        if not pasted:
            return
        pasted_ids = {clip.id for clip in pasted}
        self.canvas._set_selection(pasted_ids, pasted[0].id)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(
            f"{len(pasted)}個のクリップを再生ヘッド位置に貼り付けました"
        )

    def duplicate_selected(self) -> None:
        selected_ids = self._selected_clip_ids()
        if not selected_ids:
            self.status_label.setText("複製するクリップを選択してください")
            return
        try:
            duplicated = self.model.duplicate_clips(selected_ids)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        if not duplicated:
            return
        duplicate_ids = {clip.id for clip in duplicated}
        self.canvas._set_selection(duplicate_ids, duplicated[0].id)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(f"{len(duplicated)}個のクリップを複製しました")

    def group_selected(self) -> None:
        selected_ids = self._selected_clip_ids()
        if len(selected_ids) < 2:
            self.status_label.setText("グループ化するクリップを2つ以上選択してください")
            return
        try:
            grouped = self.model.group_clips(selected_ids)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        self.canvas._set_selection({clip.id for clip in grouped}, grouped[0].id)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(f"{len(grouped)}個のクリップをグループ化しました")

    def ungroup_selected(self) -> None:
        selected_ids = self._selected_clip_ids()
        if not selected_ids:
            self.status_label.setText("グループを選択してください")
            return
        try:
            ungrouped = self.model.ungroup_clips(selected_ids)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        if not ungrouped:
            self.status_label.setText("選択範囲にグループはありません")
            return
        self.canvas._set_selection({clip.id for clip in ungrouped}, ungrouped[0].id)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(f"{len(ungrouped)}個のクリップのグループを解除しました")

    def ripple_delete_selected(self) -> None:
        selected_ids = set(self.canvas.selected_clip_ids)
        if not selected_ids and self.selected_clip_id:
            selected_ids.add(self.selected_clip_id)
        removable = []
        skipped = 0
        for clip_id in selected_ids:
            clip = self.model.get_clip(clip_id)
            track = self.model.get_track(clip.track_id) if clip is not None else None
            if clip is None:
                continue
            if track is None or track.locked:
                skipped += 1
            else:
                removable.append(clip_id)
        if not removable:
            self.status_label.setText("リップル削除できるクリップがありません")
            return
        try:
            removed = self.model.ripple_delete_clips(removable)
        except TimelineError as exc:
            self.status_label.setText(str(exc))
            return
        self.canvas._set_selection(set(), None)
        self.refresh()
        self.changed.emit()
        self.status_label.setText(
            f"{len(removed)}個をリップル削除しました"
            + (f"（ロック中の{skipped}個は保持）" if skipped else "")
        )

    def add_clip(
        self,
        track_id: str,
        kind: str,
        name: str,
        duration: float,
        *,
        start: float | None = None,
        source_in: float = 0.0,
        asset_id: str | None = None,
        script_line_id: str | None = None,
    ) -> TimelineClip:
        clip = self.model.add_clip(
            track_id,
            kind,
            name,
            duration,
            start=self.playhead_seconds if start is None else start,
            source_in=source_in,
            asset_id=asset_id,
            script_line_id=script_line_id,
        )
        self.canvas._set_selected_clip(clip.id)
        self.refresh()
        self.changed.emit()
        return clip
