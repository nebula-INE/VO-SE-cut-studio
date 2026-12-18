"""Axral Cut Studio - 映像プレビューパネル

C++で実装したVideoDecoder(pybind11経由)からRGBフレームをnumpy配列として
受け取り、QImageに変換してQLabelに描画する最小構成のプレビュー。

PreviewPanel は他のウィンドウに埋め込んで使う再利用可能なQWidget。
このファイル単体では、PreviewPanelをQMainWindowでラップしただけの
簡易プレイヤーとして動作する(動作確認・単体デバッグ用)。

使い方(単体実行):
    python3 preview.py <video_file>
"""

from __future__ import annotations

import math
import sys
import time

import numpy as np
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    import aural_engine
except ImportError:  # Preview overlays and editing remain usable without the native decoder.
    aural_engine = None
from axral_theme import apply_axral_theme

try:
    from character_renderer import render_character_frame
    _CHARACTER_RENDERER_AVAILABLE = True
except ImportError:
    _CHARACTER_RENDERER_AVAILABLE = False


class VideoPreviewWidget(QLabel):
    """デコードしたフレームを表示し、テロップ(字幕)をオーバーレイするウィジェット。

    テロップのテキストは台本エディタ側(ScriptEditorPanel)の推定タイミングから
    渡される想定(MainWindow経由)。VO-SE統合前のため実際の音声とは連動しない、
    タイミング確認用のプレビュー。
    """

    visual_transform_changed = Signal(dict, bool)

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("videoPreviewSurface")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.setText("動画が読み込まれていません")

        self._last_frame: np.ndarray | None = None
        self._telop_text: str = ""

        # --- リップシンクキャラクターまわりの状態 ---
        self._mouth_openness: float = 0.0
        self._character_enabled: bool = False  # キャラクター描画全体の有効状態
        self._script_character_enabled: bool = False
        self._character_start_time: float = time.monotonic()  # 微動アニメーションの基準時刻

        # --- モーションキャプチャ(頭部トラッキング)の状態 ---
        self._head_offset_x: float = 0.0
        self._head_offset_y: float = 0.0
        self._head_tilt_deg: float = 0.0

        # --- 表情・母音・全身ボーンの状態 ---
        self._blend_shapes: dict[str, float] = {}
        self._vowels: dict[str, float] = {}
        # Timeline lip-sync temporarily overrides script-preview mouth data.
        self._timeline_lipsync_state: dict | None = None
        self._bones: dict[str, tuple[float, float, float, float]] = {}
        self._character_visible: bool = True  # 3Dモードでは2Dキャラを隠す
        self._blank_frame: np.ndarray | None = None  # 動画未読込時の下地
        self._visual_transform: dict | None = None
        self._visual_image = QImage()
        self._visual_image_path: str | None = None
        self._drag_mode: str | None = None
        self._drag_start = QPointF()
        self._drag_start_state: dict = {}
        self._drag_start_distance = 1.0
        self._drag_start_angle = 0.0

    def show_frame(self, frame: np.ndarray) -> None:
        # frame: (H, W, 3) uint8, RGB順。
        # numpy配列のメモリをQImageが直接参照するため、C-contiguousで
        # なければならない(VideoDecoder側は常にtightly packedで返すため
        # 通常は問題ないが、念のため保証しておく)。
        self._last_frame = np.ascontiguousarray(frame)
        self._redraw()

    def clear_frame(self) -> None:
        """Clear the previous video frame while retaining an active image overlay."""
        self._last_frame = None
        self._redraw()

    def set_visual_transform(
        self, state: dict | None, image_path: str | None = None
    ) -> None:
        """Show a selected video/image clip with editable transform handles."""
        self._drag_mode = None
        if not isinstance(state, dict) or state.get("kind") not in {"video", "image"}:
            self._visual_transform = None
            self._visual_image = QImage()
            self._visual_image_path = None
            self._redraw()
            return
        normalized = dict(state)
        try:
            values = {
                "position_x": float(normalized.get("position_x", 0.5)),
                "position_y": float(normalized.get("position_y", 0.5)),
                "scale": float(normalized.get("scale", 1.0)),
                "rotation_deg": float(normalized.get("rotation_deg", 0.0)),
                "opacity": float(normalized.get("opacity", 1.0)),
            }
        except (TypeError, ValueError, OverflowError):
            self._visual_transform = None
            self._visual_image = QImage()
            self._visual_image_path = None
            self._redraw()
            return
        if not all(math.isfinite(value) for value in values.values()):
            self._visual_transform = None
            self._visual_image = QImage()
            self._visual_image_path = None
            self._redraw()
            return
        normalized.update(values)
        normalized["scale"] = min(2.5, max(0.1, normalized["scale"]))
        normalized["position_x"] = min(1.0, max(0.0, normalized["position_x"]))
        normalized["position_y"] = min(1.0, max(0.0, normalized["position_y"]))
        normalized["rotation_deg"] = min(180.0, max(-180.0, normalized["rotation_deg"]))
        normalized["opacity"] = min(1.0, max(0.0, normalized["opacity"]))
        self._visual_transform = normalized
        if image_path != self._visual_image_path:
            self._visual_image = QImage(image_path) if image_path else QImage()
            self._visual_image_path = image_path
        self._redraw()

    def set_telop(self, text: str) -> None:
        """現在表示すべきテロップのテキストを設定する。空文字列で非表示。"""
        if text == self._telop_text:
            return
        self._telop_text = text
        # 動画が一時停止中でもテロップの更新だけは画面に反映させる
        self._redraw()

    def set_mouth_openness(self, value: float) -> None:
        """台本エディタ側の音声再生位置から算出された、現在の口の開き具合
        (0.0〜1.0)を受け取る。初回呼び出し時にキャラクターオーバーレイを
        有効化する(それまでは動画に何も重ねない)。
        """
        self._character_enabled = True
        self._script_character_enabled = True
        self._mouth_openness = max(0.0, min(1.0, value))
        # 動画が一時停止中でも口の動きだけは画面に反映させる
        self._redraw()

    def set_head_transform(self, offset_x: float, offset_y: float, tilt_deg: float) -> None:
        """OSC(VMCプロトコル)経由で受信した頭の位置・傾きを反映する。
        set_mouth_opennessと同様、初回呼び出し時にキャラクターオーバーレイを
        有効化する(モーションキャプチャだけを先に繋いだ場合にも動作する)。
        """
        self._character_enabled = True
        self._script_character_enabled = True
        self._head_offset_x = offset_x
        self._head_offset_y = offset_y
        self._head_tilt_deg = tilt_deg
        self._redraw()

    def set_blend_shapes(self, blend_shapes: dict) -> None:
        """VMC由来のブレンドシェイプ(表情・まばたき・母音)を反映する。"""
        self._character_enabled = True
        self._script_character_enabled = True
        self._blend_shapes = dict(blend_shapes)
        self._redraw()

    def set_vowels(self, vowels: dict) -> None:
        """音声解析(lipsync.py)由来の母音の重みを反映する。空dictで解除。"""
        self._vowels = dict(vowels)
        if self._character_enabled:
            self._script_character_enabled = True
            self._redraw()

    def set_timeline_lipsync_state(self, state: dict | None) -> None:
        """Apply timeline mouth data without overwriting script-preview state."""
        if state is None:
            if self._timeline_lipsync_state is None:
                return
            self._timeline_lipsync_state = None
            self._character_enabled = self._script_character_enabled
            if self._last_frame is None and not self._character_enabled:
                self.setPixmap(QPixmap())
                self.setText("動画が読み込まれていません")
            else:
                self._redraw()
            return
        try:
            openness = float(state.get("mouth_openness", 0.0))
            raw_vowels = state.get("vowels", {})
            if not np.isfinite(openness) or not isinstance(raw_vowels, dict):
                return
            vowels = {}
            for name, weight in raw_vowels.items():
                value = float(weight)
                if np.isfinite(value):
                    vowels[str(name)] = min(1.0, max(0.0, value))
        except (TypeError, ValueError, OverflowError):
            return
        normalized = {
            "mouth_openness": min(1.0, max(0.0, openness)),
            "vowels": vowels,
        }
        if normalized == self._timeline_lipsync_state:
            return
        self._timeline_lipsync_state = normalized
        self._character_enabled = True
        self._redraw()

    def set_bone_transform(self, name: str, qx: float, qy: float, qz: float, qw: float) -> None:
        """Head以外のボーン(腕など)の回転を反映する。"""
        self._character_enabled = True
        self._script_character_enabled = True
        self._bones[name] = (qx, qy, qz, qw)
        self._redraw()

    def set_character_visible(self, visible: bool) -> None:
        """2Dキャラクターの表示/非表示(モード切り替え用)。"""
        self._character_visible = visible
        self._redraw()

    def _base_frame(self) -> np.ndarray | None:
        """描画の下地。動画があればそのフレーム、無ければキャラ表示中のみ暗い
        単色のキャンバス(モーキャプだけ先に繋いだときにキャラが見えるように)。
        """
        if self._last_frame is not None:
            return self._last_frame
        if (
            self._visual_transform is not None
            and self._visual_transform.get("kind") == "image"
            and not self._visual_image.isNull()
        ) or (
            self._character_enabled and self._character_visible
            and _CHARACTER_RENDERER_AVAILABLE
        ):
            if self._blank_frame is None:
                self._blank_frame = np.full((720, 1280, 3), 32, dtype=np.uint8)
            return self._blank_frame
        return None

    def _redraw(self) -> None:
        base_frame = self._base_frame()
        if base_frame is None:
            self.setPixmap(QPixmap())
            self.setText("動画が読み込まれていません")
            return

        height, width, _ = base_frame.shape
        bytes_per_line = width * 3

        image = QImage(
            base_frame.tobytes(),  # QImageに独立したコピーを持たせる
            width,
            height,
            bytes_per_line,
            QImage.Format.Format_RGB888,
        )
        pixmap = QPixmap.fromImage(image)
        if self._visual_transform is not None:
            if self._visual_transform.get("kind") == "video":
                source = pixmap.copy()
                pixmap.fill(QColor("#101318"))
                self._draw_visual_source(pixmap, source)
            elif self._visual_transform.get("kind") == "image" and not self._visual_image.isNull():
                self._draw_visual_source(pixmap, QPixmap.fromImage(self._visual_image))

        if self._character_enabled and self._character_visible and _CHARACTER_RENDERER_AVAILABLE:
            self._draw_character(pixmap)

        if self._telop_text:
            self._draw_telop(pixmap)
        if self._visual_transform is not None and self._visual_transform.get("editable", False):
            self._draw_transform_handles(pixmap)

        # ウィジェットサイズに合わせてアスペクト比を保ったまま縮小表示
        scaled = pixmap.scaled(
            self.size(),
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setPixmap(scaled)

    def _transform_source_size(self) -> tuple[int, int] | None:
        if self._visual_transform is None:
            return None
        if self._visual_transform.get("kind") == "image":
            if self._visual_image.isNull():
                return None
            return self._visual_image.width(), self._visual_image.height()
        if self._last_frame is None:
            return None
        return int(self._last_frame.shape[1]), int(self._last_frame.shape[0])

    def _transform_geometry(self, width: int, height: int) -> dict | None:
        source_size = self._transform_source_size()
        if source_size is None or width <= 0 or height <= 0:
            return None
        source_width, source_height = source_size
        fit = min(width / source_width, height / source_height)
        transform = self._visual_transform or {}
        scale = float(transform.get("scale", 1.0))
        draw_width = max(1.0, source_width * fit * scale)
        draw_height = max(1.0, source_height * fit * scale)
        left = (width - draw_width) * float(transform.get("position_x", 0.5))
        top = (height - draw_height) * float(transform.get("position_y", 0.5))
        return {
            "width": draw_width,
            "height": draw_height,
            "center_x": left + draw_width / 2.0,
            "center_y": top + draw_height / 2.0,
            "rotation": float(transform.get("rotation_deg", 0.0)),
        }

    def _draw_visual_source(self, canvas: QPixmap, source: QPixmap) -> None:
        geometry = self._transform_geometry(canvas.width(), canvas.height())
        if geometry is None or source.isNull():
            return
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(float((self._visual_transform or {}).get("opacity", 1.0)))
        painter.translate(geometry["center_x"], geometry["center_y"])
        painter.rotate(geometry["rotation"])
        target = QRectF(
            -geometry["width"] / 2.0,
            -geometry["height"] / 2.0,
            geometry["width"],
            geometry["height"],
        )
        painter.drawPixmap(target, source, QRectF(source.rect()))
        painter.end()

    def _draw_transform_handles(self, canvas: QPixmap) -> None:
        geometry = self._transform_geometry(canvas.width(), canvas.height())
        if geometry is None:
            return
        half_width = geometry["width"] / 2.0
        half_height = geometry["height"] / 2.0
        handle_size = max(18.0, canvas.width() * 0.015)
        radius = handle_size / 2.0
        rotation_offset = max(28.0, canvas.width() * 0.035)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor("#38bdf8"), max(2.0, canvas.width() / 720.0)))
        painter.translate(geometry["center_x"], geometry["center_y"])
        painter.rotate(geometry["rotation"])
        painter.drawRect(QRectF(-half_width, -half_height, geometry["width"], geometry["height"]))
        painter.drawLine(QPointF(0.0, -half_height), QPointF(0.0, -half_height - rotation_offset))
        painter.setBrush(QColor("#f8fafc"))
        for x, y in (
            (-half_width, -half_height), (half_width, -half_height),
            (-half_width, half_height), (half_width, half_height),
        ):
            painter.drawRect(QRectF(x - radius, y - radius, handle_size, handle_size))
        painter.setBrush(QColor("#38bdf8"))
        painter.drawEllipse(
            QPointF(0.0, -half_height - rotation_offset), radius * 0.9, radius * 0.9
        )
        painter.end()

    def _frame_point(self, widget_point: QPointF) -> QPointF | None:
        pixmap = self.pixmap()
        base_frame = self._base_frame()
        if pixmap is None or pixmap.isNull() or base_frame is None:
            return None
        frame_height, frame_width, _channels = base_frame.shape
        if pixmap.width() <= 0 or pixmap.height() <= 0:
            return None
        offset_x = (self.width() - pixmap.width()) / 2.0
        offset_y = (self.height() - pixmap.height()) / 2.0
        return QPointF(
            (widget_point.x() - offset_x) * frame_width / pixmap.width(),
            (widget_point.y() - offset_y) * frame_height / pixmap.height(),
        )

    def _hit_test_transform(self, point: QPointF) -> str | None:
        if self._visual_transform is None:
            return None
        base_frame = self._base_frame()
        if base_frame is None:
            return None
        height, width, _channels = base_frame.shape
        geometry = self._transform_geometry(width, height)
        if geometry is None:
            return None
        dx = point.x() - geometry["center_x"]
        dy = point.y() - geometry["center_y"]
        radians = math.radians(-geometry["rotation"])
        cosine, sine = math.cos(radians), math.sin(radians)
        local_x = dx * cosine - dy * sine
        local_y = dx * sine + dy * cosine
        half_width = geometry["width"] / 2.0
        half_height = geometry["height"] / 2.0
        radius = max(18.0, width * 0.015) * 0.9
        rotation_offset = max(28.0, width * 0.035)
        if math.hypot(local_x, local_y + half_height + rotation_offset) <= radius * 1.6:
            return "rotate"
        if any(
            math.hypot(local_x - corner_x, local_y - corner_y) <= radius * 1.8
            for corner_x in (-half_width, half_width)
            for corner_y in (-half_height, half_height)
        ):
            return "scale"
        if abs(local_x) <= half_width and abs(local_y) <= half_height:
            return "move"
        return None

    def _drag_transform(self, point: QPointF) -> None:
        if self._drag_mode is None or self._visual_transform is None:
            return
        base_frame = self._base_frame()
        if base_frame is None:
            return
        frame_height, frame_width, _channels = base_frame.shape
        initial = self._drag_start_state
        dx = point.x() - self._drag_start.x()
        dy = point.y() - self._drag_start.y()
        changes: dict[str, float] = {}
        geometry = self._transform_geometry(frame_width, frame_height)
        if geometry is None:
            return
        if self._drag_mode == "move":
            free_width = frame_width - geometry["width"]
            free_height = frame_height - geometry["height"]
            if abs(free_width) > 1.0:
                changes["position_x"] = min(1.0, max(0.0, initial["position_x"] + dx / free_width))
            if abs(free_height) > 1.0:
                changes["position_y"] = min(1.0, max(0.0, initial["position_y"] + dy / free_height))
        elif self._drag_mode == "scale":
            center_x = initial["center_x"]
            center_y = initial["center_y"]
            distance = max(
                1.0, math.hypot(point.x() - center_x, point.y() - center_y)
            )
            changes["scale"] = min(
                2.5, max(0.1, initial["scale"] * distance / self._drag_start_distance)
            )
        elif self._drag_mode == "rotate":
            center_x = initial["center_x"]
            center_y = initial["center_y"]
            current_angle = math.degrees(
                math.atan2(point.y() - center_y, point.x() - center_x)
            )
            delta_angle = (current_angle - self._drag_start_angle + 180.0) % 360.0 - 180.0
            rotation = initial["rotation_deg"] + delta_angle
            changes["rotation_deg"] = (rotation + 180.0) % 360.0 - 180.0

        if not changes:
            return
        self._visual_transform.update(changes)
        self._redraw()
        self.visual_transform_changed.emit(changes, False)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._visual_transform is not None
            and self._visual_transform.get("editable", False)
        ):
            point = self._frame_point(event.position())
            mode = self._hit_test_transform(point) if point is not None else None
            if mode is not None and point is not None:
                base_frame = self._base_frame()
                geometry = self._transform_geometry(base_frame.shape[1], base_frame.shape[0])
                if geometry is not None:
                    self._drag_mode = mode
                    self._drag_start = point
                    self._drag_start_state = {
                        name: float(self._visual_transform.get(name, default))
                        for name, default in (
                            ("position_x", 0.5), ("position_y", 0.5),
                            ("scale", 1.0), ("rotation_deg", 0.0),
                        )
                    }
                    self._drag_start_state["center_x"] = geometry["center_x"]
                    self._drag_start_state["center_y"] = geometry["center_y"]
                    self._drag_start_distance = max(
                        1.0,
                        math.hypot(
                            point.x() - geometry["center_x"],
                            point.y() - geometry["center_y"],
                        ),
                    )
                    self._drag_start_angle = math.degrees(
                        math.atan2(
                            point.y() - geometry["center_y"],
                            point.x() - geometry["center_x"],
                        )
                    )
                    self.setCursor(
                        Qt.CursorShape.SizeFDiagCursor if mode == "scale"
                        else Qt.CursorShape.CrossCursor if mode == "rotate"
                        else Qt.CursorShape.ClosedHandCursor
                    )
                    event.accept()
                    return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_mode is not None:
            point = self._frame_point(event.position())
            if point is not None:
                self._drag_transform(point)
            event.accept()
            return
        if self._visual_transform is not None and self._visual_transform.get("editable", False):
            point = self._frame_point(event.position())
            mode = self._hit_test_transform(point) if point is not None else None
            self.setCursor(
                Qt.CursorShape.SizeFDiagCursor if mode == "scale"
                else Qt.CursorShape.CrossCursor if mode == "rotate"
                else Qt.CursorShape.OpenHandCursor if mode == "move"
                else Qt.CursorShape.ArrowCursor
            )
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._drag_mode is not None:
            self._drag_mode = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.visual_transform_changed.emit({}, True)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._redraw()

    def _draw_character(self, pixmap: QPixmap) -> None:
        """リップシンクキャラクターを、フレーム画像(元解像度)の左下に重ねる。"""
        time_sec = time.monotonic() - self._character_start_time
        lipsync_state = self._timeline_lipsync_state
        mouth_openness = (
            lipsync_state["mouth_openness"]
            if lipsync_state is not None else self._mouth_openness
        )
        vowels = lipsync_state["vowels"] if lipsync_state is not None else self._vowels
        character_img = render_character_frame(
            mouth_openness=mouth_openness,
            time_sec=time_sec,
            head_offset_x=self._head_offset_x,
            head_offset_y=self._head_offset_y,
            head_tilt_deg=self._head_tilt_deg,
            blend_shapes=self._blend_shapes,
            vowels=vowels,
            bones=self._bones,
        )

        # PIL(RGBA, tobytes)からQImageへ変換。PILの行の並びはQImageの
        # Format_RGBA8888と一致するため、追加の変換無しでそのまま渡せる。
        char_qimage = QImage(
            character_img.tobytes("raw", "RGBA"),
            character_img.width,
            character_img.height,
            QImage.Format.Format_RGBA8888,
        )
        char_pixmap = QPixmap.fromImage(char_qimage)

        # フレーム高さの40%程度になるようスケールし、左下に配置する
        target_height = int(pixmap.height() * 0.4)
        scaled_char = char_pixmap.scaledToHeight(
            target_height, Qt.TransformationMode.SmoothTransformation
        )

        painter = QPainter(pixmap)
        margin = int(pixmap.height() * 0.03)
        x = margin
        y = pixmap.height() - scaled_char.height() - margin
        painter.drawPixmap(x, y, scaled_char)
        painter.end()

    def _draw_telop(self, pixmap: QPixmap) -> None:
        """フレーム画像(元解像度)の下部に半透明バー+テキストを描画する。"""
        painter = QPainter(pixmap)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        bar_height = max(28, int(pixmap.height() * 0.12))
        bar_rect = QRectF(0, pixmap.height() - bar_height, pixmap.width(), bar_height)

        painter.fillRect(bar_rect, QColor(0, 0, 0, 160))

        font = painter.font()
        font.setPointSize(max(10, int(bar_height * 0.4)))
        painter.setFont(font)
        painter.setPen(QColor("#ffffff"))
        painter.drawText(bar_rect, Qt.AlignmentFlag.AlignCenter, self._telop_text)

        painter.end()


class PreviewPanel(QWidget):
    """動画を開いて再生プレビューする、埋め込み可能なパネル。

    他のウィンドウ(main_window.py等)から:
        panel = PreviewPanel()
        panel.open_video("bg.mp4")
    のように使う。video_pathを指定せずに構築した場合は、
    open_video()を呼ぶまでプレースホルダー表示のまま待機する。
    """

    current_time_changed = Signal(float)
    playback_finished = Signal()
    playback_state_changed = Signal(bool)
    visual_transform_changed = Signal(dict, bool)

    def __init__(self, video_path: str | None = None) -> None:
        super().__init__()
        self.setObjectName("previewPanel")

        self.decoder: aural_engine.VideoDecoder | None = None
        self.is_playing = False
        # Standalone preview keeps its historical loop behavior. Timeline
        # playback disables looping and advances between timeline clips.
        self.loop_playback = True

        self.preview = VideoPreviewWidget()
        self.preview.visual_transform_changed.connect(self.visual_transform_changed.emit)
        self.play_button = QPushButton("再生")
        self.play_button.setProperty("primary", True)
        self.play_button.clicked.connect(self.toggle_playback)
        self.play_button.setEnabled(False)

        controls = QHBoxLayout()
        controls.setContentsMargins(2, 2, 2, 2)
        controls.setSpacing(10)
        controls.addWidget(self.play_button)
        controls.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 10)
        layout.setSpacing(10)
        layout.addWidget(self.preview, stretch=1)
        layout.addLayout(controls)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.advance_frame)

        if video_path:
            self.open_video(video_path)

    def open_video(self, video_path: str) -> bool:
        """動画ファイルを開いて再生を開始する。失敗時はFalseを返す。"""
        self.close_video()
        if aural_engine is None:
            self.preview.setText("動画エンジンが利用できません。アプリを再インストールしてください。")
            return False

        decoder = aural_engine.VideoDecoder()
        if not decoder.open(video_path):
            self.preview.setText(f"動画を開けませんでした: {video_path}")
            return False

        self.decoder = decoder
        self.play_button.setEnabled(True)

        interval_ms = int(1000.0 / decoder.fps) if decoder.fps > 0 else 33
        self.timer.setInterval(interval_ms)
        self.timer.start()
        self.is_playing = True
        self.play_button.setText("一時停止")
        self.playback_state_changed.emit(True)
        return True

    def close_video(self) -> None:
        """再生中の動画があれば停止してリソースを解放する。"""
        self.timer.stop()
        if self.decoder is not None:
            self.decoder.close()
            self.decoder = None
        self.is_playing = False
        self.play_button.setEnabled(False)
        self.play_button.setText("再生")
        self.playback_state_changed.emit(False)
        self.current_time_changed.emit(0.0)

    def seek_to(self, seconds: float) -> bool:
        """Seek the active video preview to an absolute timeline time in seconds."""
        if self.decoder is None:
            return False
        try:
            target = max(0.0, float(seconds))
        except (TypeError, ValueError):
            return False
        frame_interval = 1.0 / self.decoder.fps if self.decoder.fps > 0 else 0.0
        duration = self.decoder.duration_seconds
        if duration > 0:
            target = min(target, max(0.0, duration - frame_interval))
        if not self.decoder.seek(target):
            return False

        result = self.decoder.decode_next_frame()
        # av_seek_frame with BACKWARD may land on an earlier keyframe. Decode
        # forward until the first frame at or just after the requested time.
        while result is not None and result[1] + frame_interval < target:
            result = self.decoder.decode_next_frame()
        if result is None:
            return False
        frame, pts_seconds = result
        self.preview.show_frame(frame)
        self.current_time_changed.emit(float(pts_seconds))
        return True

    def advance_frame(self) -> None:
        if self.decoder is None:
            return

        result = self.decoder.decode_next_frame()
        if result is None:
            if not self.loop_playback:
                self.timer.stop()
                self.is_playing = False
                self.play_button.setText("再生")
                self.playback_finished.emit()
                return
            # Standalone preview retains its historical loop behavior.
            self.decoder.seek(0.0)
            result = self.decoder.decode_next_frame()
            if result is None:
                return

        frame, pts_seconds = result
        self.preview.show_frame(frame)
        self.current_time_changed.emit(float(pts_seconds))

    def pause_playback(self) -> None:
        if self.decoder is None or not self.is_playing:
            return
        self.timer.stop()
        self.is_playing = False
        self.play_button.setText("再生")
        self.playback_state_changed.emit(False)

    def resume_playback(self) -> None:
        if self.decoder is None or self.is_playing:
            return
        self.timer.start()
        self.is_playing = True
        self.play_button.setText("一時停止")
        self.playback_state_changed.emit(True)

    def toggle_playback(self) -> None:
        if self.decoder is None:
            return
        if self.is_playing:
            self.pause_playback()
        else:
            self.resume_playback()

    def clear_frame(self) -> None:
        """Clear the stale source frame when the playhead leaves all video clips."""
        self.preview.clear_frame()

    def set_transform_selection(self, state: dict | None, image_path: str | None = None) -> None:
        """Show an editable timeline video/image clip in the preview."""
        self.preview.set_visual_transform(state, image_path)

    def set_telop(self, text: str) -> None:
        """台本エディタ側から現在のセリフのテキストを受け取り、
        映像上にオーバーレイ表示する。空文字列で非表示になる。
        """
        self.preview.set_telop(text)

    def set_mouth_openness(self, value: float) -> None:
        """台本エディタ側の音声再生位置から算出された、現在の口の開き具合
        (0.0〜1.0)を受け取り、映像上のキャラクターに反映する。
        """
        self.preview.set_mouth_openness(value)

    def set_head_transform(self, offset_x: float, offset_y: float, tilt_deg: float) -> None:
        """OSC(VMCプロトコル)経由で受信した頭の位置・傾きを、
        映像上のキャラクターに反映する。
        """
        self.preview.set_head_transform(offset_x, offset_y, tilt_deg)

    def set_blend_shapes(self, blend_shapes: dict) -> None:
        """VMC由来のブレンドシェイプを映像上のキャラクターに反映する。"""
        self.preview.set_blend_shapes(blend_shapes)

    def set_vowels(self, vowels: dict) -> None:
        """音声解析由来の母音の重みを映像上のキャラクターに反映する。"""
        self.preview.set_vowels(vowels)

    def set_timeline_lipsync_state(self, state: dict | None) -> None:
        self.preview.set_timeline_lipsync_state(state)

    def set_bone_transform(self, name: str, qx: float, qy: float, qz: float, qw: float) -> None:
        """Head以外のボーン(腕など)の回転を映像上のキャラクターに反映する。"""
        self.preview.set_bone_transform(name, qx, qy, qz, qw)

    def set_character_visible(self, visible: bool) -> None:
        self.preview.set_character_visible(visible)

    def cleanup(self) -> None:
        """ウィンドウが閉じられる際に呼び出す。"""
        self.close_video()


class PreviewWindow(QMainWindow):
    """PreviewPanelを単体で動かすための簡易ウィンドウ(動作確認用)。"""

    def __init__(self, video_path: str) -> None:
        super().__init__()
        self.setWindowTitle(f"Axral Cut Studio — プレビュー: {video_path}")

        self.panel = PreviewPanel(video_path)
        self.setCentralWidget(self.panel)
        self.resize(640, 520)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qtの命名規則に合わせる)
        self.panel.cleanup()
        super().closeEvent(event)


def main() -> int:
    if len(sys.argv) < 2:
        print(f"Usage: python3 {sys.argv[0]} <video_file>", file=sys.stderr)
        return 1

    app = QApplication(sys.argv)
    apply_axral_theme(app)
    window = PreviewWindow(sys.argv[1])
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
