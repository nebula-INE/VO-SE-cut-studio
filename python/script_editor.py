"""Axral Cut Studio - チャット型台本エディタ

話者を選んでセリフを入力すると、チャット風のトランスクリプト表示と、
下部のタイムライン(尺の目安つき)に自動で反映される。

各セリフの「尺」は、音声合成前は文字数からの概算値、合成後は実際のWAVの
長さ(ScriptLine.actual_duration_sec)を使う。タイムライン・テロップ・再生位置の
計算はすべてScriptLine.duration_secを参照するので、合成が終わった行から順に
実測値へ置き換わる。

ScriptEditorPanel は他のウィンドウに埋め込んで使う再利用可能なQWidget。
このファイル単体では、ScriptEditorPanelをQMainWindowでラップしただけの
簡易エディタとして動作する(動作確認・単体デバッグ用)。

使い方(単体実行):
    python3 script_editor.py
"""

from __future__ import annotations

import hashlib
import json
import sys
import uuid
import wave
from dataclasses import dataclass, field, asdict
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize, QTimer, QUrl
from PySide6.QtGui import QColor, QPainter, QFont, QBrush, QPen
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from axral_theme import apply_axral_theme

try:
    from vose_worker import SynthesisLine, start_synthesis, DEFAULT_VOICEBANK_ROOT
    from voicebank_manager import VoicebankManager
    _VOSE_AVAILABLE = True
except ImportError:
    _VOSE_AVAILABLE = False

# lipsync(numpyのみ依存)はVO-SE連携とは独立してimportする。
try:
    from lipsync import extract_lipsync_frames, extract_mouth_envelope, mouth_openness_at, vowels_at
except ImportError:
    extract_lipsync_frames = extract_mouth_envelope = mouth_openness_at = vowels_at = None


# --- 話者読み上げ速度の概算値(日本語, 文字/秒) ---
# TODO(VO-SE統合後): この定数は廃止し、実際に合成した音声の長さを使う。
ESTIMATED_CHARS_PER_SECOND = 7.0
MIN_ESTIMATED_DURATION_SEC = 0.8


# --- データモデル ---

@dataclass
class Speaker:
    name: str
    color: str  # "#RRGGBB"
    # "openjtalk": 素の読み上げ(pyopenjtalk.tts()を直接使う、VO-SE非経由)。
    # それ以外の値: UTAU形式ボイスバンクの識別子として扱い、VO-SE(vose_core)
    # 経由で合成する。歌声合成(旧ロードマップの「[歌唱]タグ連携」相当)は
    # VO-SE自体の機能と重複するため、専用タグとしては別立てせず、話者に
    # UTAU音源を割り当てるだけで自然に扱えるようにしている。
    voice_source: str = "openjtalk"


@dataclass
class ScriptLine:
    speaker_name: str
    text: str
    line_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    # 音声合成後に、実際のWAVの長さ(秒)で埋まる。保存はしない(合成のたびに
    # 取り直す。ボイスバンクや話者を変えると長さが変わるため)。
    actual_duration_sec: float | None = field(default=None, compare=False)

    @property
    def estimated_duration_sec(self) -> float:
        """文字数からの概算の尺(合成前の目安)。"""
        return max(MIN_ESTIMATED_DURATION_SEC, len(self.text) / ESTIMATED_CHARS_PER_SECOND)

    @property
    def is_estimated(self) -> bool:
        return self.actual_duration_sec is None

    @property
    def duration_sec(self) -> float:
        """タイムライン・テロップ・再生位置の計算に使う尺。
        合成済みなら実際の音声の長さ、未合成なら概算値。
        """
        if self.actual_duration_sec is not None:
            return max(0.05, self.actual_duration_sec)
        return self.estimated_duration_sec


class ScriptModel:
    """台本全体(話者一覧+セリフ一覧)を保持するデータモデル。"""

    def __init__(self) -> None:
        self.speakers: list[Speaker] = [
            Speaker(name="ナレーター", color="#4A90D9", voice_source="openjtalk"),
            Speaker(name="キャラA", color="#D94A4A", voice_source="openjtalk"),
            Speaker(name="キャラB(UTAU音源)", color="#4AD97A", voice_source="sample_utau"),
        ]
        self.lines: list[ScriptLine] = []

    def add_speaker(self, name: str, color: str, voice_source: str = "openjtalk") -> None:
        self.speakers.append(Speaker(name=name, color=color, voice_source=voice_source))

    def speaker_by_name(self, name: str) -> Speaker | None:
        for s in self.speakers:
            if s.name == name:
                return s
        return None

    def add_line(self, speaker_name: str, text: str) -> ScriptLine:
        line = ScriptLine(speaker_name=speaker_name, text=text)
        self.lines.append(line)
        return line

    def remove_line(self, line_id: str) -> None:
        self.lines = [l for l in self.lines if l.line_id != line_id]

    def total_duration_sec(self) -> float:
        return sum(l.duration_sec for l in self.lines)

    def line_at_time(self, t: float) -> ScriptLine | None:
        """累積尺(各セリフのduration_sec=実測または概算の積み上げ)から、
        経過時間tの時点で読み上げられているはずのセリフを返す。
        該当が無ければNone。テロップのプレビュー表示用。
        """
        if t < 0:
            return None
        elapsed = 0.0
        for line in self.lines:
            duration = line.duration_sec
            if elapsed <= t < elapsed + duration:
                return line
            elapsed += duration
        return None

    def to_dict(self) -> dict:
        return {
            "speakers": [asdict(s) for s in self.speakers],
            "lines": [
                {"speaker_name": l.speaker_name, "text": l.text, "line_id": l.line_id}
                for l in self.lines
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ScriptModel":
        model = cls()
        model.speakers = [Speaker(**s) for s in data.get("speakers", [])]
        model.lines = [
            ScriptLine(speaker_name=l["speaker_name"], text=l["text"], line_id=l.get("line_id", uuid.uuid4().hex[:8]))
            for l in data.get("lines", [])
        ]
        return model


# --- UI: チャット風の入力欄 ---

class ChatInputWidget(QWidget):
    """話者選択 + テキスト入力 + 送信ボタン。Enterキーでも送信できる。"""

    line_submitted = Signal(str, str)  # (speaker_name, text)

    def __init__(self, model: ScriptModel) -> None:
        super().__init__()
        self.model = model

        self.speaker_combo = QComboBox()
        self._refresh_speakers()

        self.text_input = QLineEdit()
        self.text_input.setPlaceholderText("セリフを入力してEnter...")
        self.text_input.returnPressed.connect(self._submit)

        self.send_button = QPushButton("追加")
        self.send_button.setProperty("primary", True)
        self.send_button.clicked.connect(self._submit)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(8)
        layout.addWidget(self.speaker_combo)
        layout.addWidget(self.text_input, stretch=1)
        layout.addWidget(self.send_button)

    def _refresh_speakers(self) -> None:
        self.speaker_combo.clear()
        for speaker in self.model.speakers:
            self.speaker_combo.addItem(speaker.name)

    def _submit(self) -> None:
        text = self.text_input.text().strip()
        if not text:
            return
        speaker_name = self.speaker_combo.currentText()
        self.line_submitted.emit(speaker_name, text)
        self.text_input.clear()


# --- UI: チャット風トランスクリプト表示 ---

class TranscriptWidget(QListWidget):
    """セリフを話者ごとに色分けした吹き出し風リストで表示する。"""

    def __init__(self, model: ScriptModel) -> None:
        super().__init__()
        self.model = model
        self.setObjectName("transcriptList")
        self.setSpacing(8)

    def add_line_item(self, line: ScriptLine) -> None:
        speaker = self.model.speaker_by_name(line.speaker_name)
        color = speaker.color if speaker else "#888888"

        item = QListWidgetItem()
        label = QLabel(f"<b style='color:{color}'>{line.speaker_name}</b><br>{line.text}")
        label.setObjectName("transcriptBubble")
        label.setWordWrap(True)
        label.setMargin(2)
        item.setSizeHint(label.sizeHint())
        self.addItem(item)
        self.setItemWidget(item, label)
        self.scrollToBottom()


# --- UI: タイムライン(尺の目安を横並びブロックで表示) ---

class TimelineWidget(QWidget):
    """セリフを尺の目安に応じた横幅のブロックとして時系列に並べる。

    現時点ではVO-SEが無いため、ブロック幅は文字数からの概算値(estimated)。
    実際の音声合成が入った際は、ScriptLine.estimated_duration_secの参照元を
    差し替えるだけでこのウィジェットはそのまま動く設計にしている。
    """

    PIXELS_PER_SECOND = 40
    BLOCK_HEIGHT = 56

    def __init__(self, model: ScriptModel) -> None:
        super().__init__()
        self.model = model
        self.playhead_sec: float | None = None  # Noneなら再生カーソルを描画しない
        self.setObjectName("scriptTimelineCanvas")
        self.setMinimumHeight(self.BLOCK_HEIGHT + 20)

    def set_playhead(self, t: float | None) -> None:
        self.playhead_sec = t
        self.update()

    def sizeHint(self) -> QSize:
        total_width = int(self.model.total_duration_sec() * self.PIXELS_PER_SECOND) + 40
        return QSize(max(total_width, 400), self.BLOCK_HEIGHT + 20)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qtの命名規則に合わせる)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor("#0d1726"))

        x = 10
        y = 10
        font = QFont()
        font.setPointSize(9)
        painter.setFont(font)

        for line in self.model.lines:
            speaker = self.model.speaker_by_name(line.speaker_name)
            color = QColor(speaker.color if speaker else "#888888")
            width = max(20, int(line.duration_sec * self.PIXELS_PER_SECOND))

            painter.setBrush(QBrush(color.darker(145)))
            painter.setPen(QPen(color.lighter(125), 1))
            painter.drawRoundedRect(x, y, width, self.BLOCK_HEIGHT, 6, 6)

            painter.setPen(QPen(QColor("#f4f8fd")))
            text_rect_width = width - 8
            elided = painter.fontMetrics().elidedText(
                line.text, Qt.TextElideMode.ElideRight, max(text_rect_width, 0)
            )
            painter.drawText(x + 4, y + self.BLOCK_HEIGHT // 2 + 4, elided)

            x += width + 6

        if self.playhead_sec is not None:
            playhead_x = 10 + int(self.playhead_sec * self.PIXELS_PER_SECOND)
            painter.setPen(QPen(QColor("#ff997f"), 2))
            painter.drawLine(playhead_x, 0, playhead_x, self.BLOCK_HEIGHT + 20)

        painter.end()


# --- 埋め込み可能なパネル本体 ---

class ScriptEditorPanel(QWidget):
    """台本編集(チャット入力+トランスクリプト+タイムライン)一式をまとめたパネル。

    他のウィンドウ(main_window.py等)から:
        panel = ScriptEditorPanel()
    のように埋め込んで使う。

    「▶ 台本プレビュー再生」を押すと、各セリフの推定尺(estimated_duration_sec)
    に従って内部クロックが進み、現在読み上げられているはずのセリフのテキストを
    telop_changed シグナルで発信する。VO-SEが無い現時点では実際の音声とは
    連動していない、あくまで「タイミングの確認用」のプレビュー。
    """

    telop_changed = Signal(str)  # 現在アクティブなセリフのテキスト(無ければ空文字列)
    mouth_openness_changed = Signal(float)  # 現在の再生位置での口の開き具合(0.0〜1.0)
    vowels_changed = Signal(dict)  # 現在の再生位置での母音の重み({"A":..})。無音なら空dict
    content_changed = Signal()  # プロジェクト保存対象の台本内容が変更された
    asset_imported = Signal(str, str)  # (path, kind) -- プロジェクト素材として登録する
    synth_audio_ready = Signal(str, str)  # (line_id, generated WAV path)
    synth_audio_batch_finished = Signal()

    PLAYBACK_TICK_MS = 50

    def __init__(self, vose_lib_path: str | None = None) -> None:
        super().__init__()

        self.model = ScriptModel()
        self._playback_elapsed_sec = 0.0
        self._is_previewing = False

        # --- VO-SE音声合成まわりの状態 ---
        self._vose_lib_path = vose_lib_path
        self._synth_thread = None
        self._synthesis_generation = 0
        self._retired_synth_threads = []
        self._synth_wav_paths: dict[str, str] = {}   # line_id -> wavファイルパス
        self._synth_input_fingerprints: dict[str, str] = {}
        self._synth_envelopes: dict[str, list] = {}  # line_id -> LipSyncFrameのリスト
        self._playback_queue: list[str] = []          # 再生待ちのline_idキュー
        self._synth_pending_count = 0
        self._current_playing_line_id: str | None = None

        # --- ボイスバンク管理 ---
        # GUIからのインポート・話者への割り当てに使う。vose_worker.py側の
        # VoseSynthesisThreadも別途自前のVoicebankManagerを持つが(スレッド
        # 分離のため)、discover_voicebanks()の対象フォルダ(DEFAULT_
        # VOICEBANK_ROOT)は共通なので、こちらでインポートしたボイスバンクは
        # 次回の合成実行時にvose_worker側でも自動的に見つかる。
        self._voicebank_manager = VoicebankManager() if _VOSE_AVAILABLE else None
        if self._voicebank_manager is not None:
            self._voicebank_manager.discover_voicebanks(DEFAULT_VOICEBANK_ROOT)

        self.audio_output = QAudioOutput()
        self.media_player = QMediaPlayer()
        self.media_player.setAudioOutput(self.audio_output)
        self.media_player.mediaStatusChanged.connect(self._on_media_status_changed)
        self.media_player.positionChanged.connect(self._on_media_position_changed)

        self.transcript = TranscriptWidget(self.model)
        self.chat_input = ChatInputWidget(self.model)
        self.setObjectName("scriptEditorPanel")
        self.chat_input.line_submitted.connect(self.on_line_submitted)

        self.timeline_scroll = QScrollArea()
        self.timeline_scroll.setObjectName("timelineScrollArea")
        self.timeline = TimelineWidget(self.model)
        self.timeline_scroll.setWidget(self.timeline)
        self.timeline_scroll.setWidgetResizable(False)
        self.timeline_scroll.setFixedHeight(self.timeline.BLOCK_HEIGHT + 40)
        self.timeline_scroll.setFrameShape(QFrame.Shape.NoFrame)

        chat_panel = QWidget()
        chat_panel.setObjectName("scriptChatPanel")
        chat_layout = QVBoxLayout(chat_panel)
        chat_layout.setContentsMargins(10, 10, 10, 10)
        chat_layout.setSpacing(10)
        chat_layout.addWidget(self.transcript, stretch=1)
        chat_layout.addWidget(self.chat_input)
        splitter = QSplitter(Qt.Orientation.Vertical)
        splitter.addWidget(chat_panel)
        splitter.addWidget(self.timeline_scroll)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)

        self.duration_label = QLabel()
        self._update_duration_label()

        self.preview_button = QPushButton("▶ 台本プレビュー再生")
        self.preview_button.clicked.connect(self.toggle_preview_playback)

        self.synth_button = QPushButton("🔊 音声合成して再生")
        self.synth_button.setProperty("primary", True)
        self.synth_button.clicked.connect(self.start_voice_synthesis)
        self.synth_button.setEnabled(_VOSE_AVAILABLE)
        if not _VOSE_AVAILABLE:
            self.synth_button.setToolTip("vose_worker(VO-SEエンジン連携)が利用できません")

        self.synth_status_label = QLabel("")

        self.import_voicebank_button = QPushButton("🎤 ボイスバンクを追加...")
        self.import_voicebank_button.clicked.connect(self.import_voicebank)
        self.import_voicebank_button.setEnabled(_VOSE_AVAILABLE)
        if not _VOSE_AVAILABLE:
            self.import_voicebank_button.setToolTip("voicebank_manager(VO-SEエンジン連携)が利用できません")

        self.playback_timer = QTimer(self)
        self.playback_timer.setInterval(self.PLAYBACK_TICK_MS)
        self.playback_timer.timeout.connect(self._advance_playback)

        toolbar = QHBoxLayout()
        save_button = QPushButton("台本を保存")
        save_button.clicked.connect(self.save_script)
        load_button = QPushButton("台本を開く")
        load_button.clicked.connect(self.load_script)
        toolbar.addWidget(save_button)
        toolbar.addWidget(load_button)
        toolbar.addWidget(self.preview_button)
        toolbar.addWidget(self.synth_button)
        toolbar.addWidget(self.import_voicebank_button)
        toolbar.addWidget(self.synth_status_label)
        toolbar.addStretch(1)
        toolbar.addWidget(self.duration_label)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)
        toolbar.setContentsMargins(0, 0, 0, 2)
        toolbar.setSpacing(7)
        layout.addLayout(toolbar)
        layout.addWidget(splitter, stretch=1)

    def on_line_submitted(self, speaker_name: str, text: str) -> None:
        line = self.model.add_line(speaker_name, text)
        self.transcript.add_line_item(line)
        self.timeline.updateGeometry()
        self.timeline.update()
        self._update_duration_label()
        if not _VOSE_AVAILABLE:
            self.synth_button.setEnabled(False)
        self.content_changed.emit()

    def toggle_preview_playback(self) -> None:
        if self._is_previewing:
            self.stop_preview_playback()
        else:
            self.start_preview_playback()

    # --- VO-SE音声合成 + 順次再生 ---

    def import_voicebank(self) -> None:
        """フォルダまたはZIPファイルからボイスバンクを取り込み、
        それを使う新しい話者を追加する。
        """
        if self._voicebank_manager is None:
            QMessageBox.warning(self, "ボイスバンク追加", "voicebank_managerが利用できません。")
            return

        choice_dialog = QMessageBox(self)
        choice_dialog.setWindowTitle("ボイスバンクを追加")
        choice_dialog.setText("ボイスバンクの取り込み元を選んでください。")
        folder_button = choice_dialog.addButton("フォルダから...", QMessageBox.ButtonRole.ActionRole)
        zip_button = choice_dialog.addButton("ZIPファイルから...", QMessageBox.ButtonRole.ActionRole)
        choice_dialog.addButton("キャンセル", QMessageBox.ButtonRole.RejectRole)
        choice_dialog.exec()

        clicked = choice_dialog.clickedButton()
        if clicked is folder_button:
            source_path = QFileDialog.getExistingDirectory(self, "ボイスバンクのフォルダを選択")
        elif clicked is zip_button:
            source_path, _ = QFileDialog.getOpenFileName(self, "ボイスバンクのZIPファイルを選択", "", "ZIPファイル (*.zip)")
        else:
            return  # キャンセル

        if not source_path:
            return

        display_name, ok = QInputDialog.getText(self, "ボイスバンクを追加", "このボイスバンクの表示名:")
        if not ok or not display_name.strip():
            return

        try:
            voicebank = self._voicebank_manager.import_voicebank(
                source_path, DEFAULT_VOICEBANK_ROOT, display_name=display_name.strip(),
            )
        except (FileNotFoundError, ValueError) as e:
            QMessageBox.critical(self, "ボイスバンクの取り込みに失敗", str(e))
            return

        self.asset_imported.emit(voicebank.path, "voicebank")

        speaker_name, ok = QInputDialog.getText(
            self, "話者を追加", f"「{voicebank.name}」を使う話者の名前:",
            text=voicebank.name,
        )
        if not ok or not speaker_name.strip():
            QMessageBox.information(
                self, "ボイスバンクを追加",
                f"ボイスバンク「{voicebank.name}」を取り込みました。\n"
                "話者は追加していません(必要な話者に voice_source として"
                f" '{voicebank.id}' を設定してください)。",
            )
            return

        # 話者一覧で見分けやすいよう、既存の色と重複しない適当な色を割り当てる
        palette = ["#4A90D9", "#D94A4A", "#4AD97A", "#D9A64A", "#9A4AD9", "#4AD9D0"]
        used_colors = {s.color for s in self.model.speakers}
        color = next((c for c in palette if c not in used_colors), palette[0])

        self.model.add_speaker(speaker_name.strip(), color, voice_source=voicebank.id)
        self.chat_input._refresh_speakers()
        self.content_changed.emit()
        QMessageBox.information(
            self, "ボイスバンクを追加",
            f"話者「{speaker_name.strip()}」を追加しました(ボイスバンク: {voicebank.name})。",
        )

    def synthesis_fingerprint(self, line_id: str) -> str:
        """Return a stable cache key for a line's text and assigned voice source."""
        line = next((item for item in self.model.lines if item.line_id == line_id), None)
        if line is None:
            return ""
        speaker = self.model.speaker_by_name(line.speaker_name)
        voice_source = speaker.voice_source if speaker else "openjtalk"
        payload = f"{voice_source}\0{line.text}".encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def has_complete_synth_audio_cache(self) -> bool:
        """Whether every current script line has a matching, existing WAV."""
        return bool(self.model.lines) and all(
            line.line_id in self._synth_wav_paths
            and Path(self._synth_wav_paths[line.line_id]).is_file()
            and self._synth_input_fingerprints.get(line.line_id)
            == self.synthesis_fingerprint(line.line_id)
            for line in self.model.lines
        )

    def set_persisted_synth_audio(
        self, line_id: str, wav_path: str, fingerprint: str
    ) -> bool:
        """Restore a project-owned WAV only when its text/voice cache key matches."""
        if not fingerprint or self.synthesis_fingerprint(line_id) != fingerprint:
            return False
        path = Path(wav_path).expanduser()
        if not path.is_file():
            return False
        line = next((item for item in self.model.lines if item.line_id == line_id), None)
        if line is None:
            return False
        try:
            with wave.open(str(path), "rb") as audio:
                line.actual_duration_sec = audio.getnframes() / float(audio.getframerate())
        except (OSError, wave.Error, ZeroDivisionError):
            return False
        self._synth_wav_paths[line_id] = str(path.resolve())
        self._synth_input_fingerprints[line_id] = fingerprint
        try:
            if extract_lipsync_frames is not None:
                self._synth_envelopes[line_id] = extract_lipsync_frames(str(path))
            elif extract_mouth_envelope is not None:
                self._synth_envelopes[line_id] = extract_mouth_envelope(str(path))
            else:
                self._synth_envelopes[line_id] = []
        except Exception:  # noqa: BLE001 - audio playback remains available without lip-sync data
            self._synth_envelopes[line_id] = []
        self.timeline.updateGeometry()
        self.timeline.update()
        self._update_duration_label()
        self.synth_button.setEnabled(_VOSE_AVAILABLE or self.has_complete_synth_audio_cache())
        if self.has_complete_synth_audio_cache():
            self.synth_button.setToolTip("プロジェクトに保存済みの音声を再生します")
        elif not _VOSE_AVAILABLE:
            self.synth_button.setToolTip("vose_worker(VO-SEエンジン連携)が利用できません")
        return True

    def start_voice_synthesis(self) -> None:
        if not self.model.lines:
            return
        if self._synth_thread is not None:
            return  # 既に合成中

        # When every line has a matching project-owned WAV, replay it without
        # requiring the synthesis engine or regenerating the audio.
        cached = self.has_complete_synth_audio_cache()
        if cached:
            self.media_player.stop()
            self._current_playing_line_id = None
            self._playback_queue = [line.line_id for line in self.model.lines]
            self._synth_pending_count = 0
            self.synth_status_label.setText("保存済み音声を再生中")
            self._play_next_in_queue()
            return

        if not _VOSE_AVAILABLE:
            self.synth_button.setEnabled(False)
            QMessageBox.warning(self, "音声合成", "vose_worker(VO-SEエンジン連携)が利用できません。")
            return

        self._synthesis_generation += 1
        generation = self._synthesis_generation
        self.synth_button.setEnabled(False)
        self.synth_status_label.setText("合成中... (0/{})".format(len(self.model.lines)))

        self._synth_wav_paths.clear()
        self._synth_input_fingerprints.clear()
        self._synth_envelopes.clear()
        self._playback_queue.clear()
        self._synth_pending_count = len(self.model.lines)
        for line in self.model.lines:
            line.actual_duration_sec = None  # 取り直す(失敗した行は概算に戻る)

        lines = []
        for line in self.model.lines:
            speaker = self.model.speaker_by_name(line.speaker_name)
            voice_source = speaker.voice_source if speaker else "openjtalk"
            lines.append(SynthesisLine(line.line_id, line.text, voice_source))
        self._synth_thread = start_synthesis(
            self._vose_lib_path,
            lines,
            on_line_ready=lambda line_id, path: self._on_synth_line_ready_for_generation(
                generation, line_id, path
            ),
            on_line_failed=lambda line_id, error: self._on_synth_line_failed_for_generation(
                generation, line_id, error
            ),
            on_all_finished=lambda: self._on_synth_all_finished_for_generation(generation),
        )

    def _on_synth_line_ready_for_generation(
        self, generation: int, line_id: str, wav_path: str
    ) -> None:
        if generation != self._synthesis_generation:
            return
        self._on_synth_line_ready(line_id, wav_path)

    def _on_synth_line_failed_for_generation(
        self, generation: int, line_id: str, error_message: str
    ) -> None:
        if generation != self._synthesis_generation:
            return
        self._on_synth_line_failed(line_id, error_message)

    def _on_synth_all_finished_for_generation(self, generation: int) -> None:
        if generation != self._synthesis_generation:
            return
        self._on_synth_all_finished()

    def _release_retired_synth_thread(self, thread) -> None:
        if thread in self._retired_synth_threads:
            self._retired_synth_threads.remove(thread)
            thread.deleteLater()

    def cancel_synthesis(self) -> None:
        """Invalidate callbacks and request cancellation of the current worker.

        Synthesis functions are not forcibly interrupted mid-WAV. The worker is
        retained until its QThread.finished signal so replacing a project never
        destroys a running QThread or allows stale callbacks into the new script.
        """
        self._synthesis_generation += 1
        thread = self._synth_thread
        if thread is not None:
            self._synth_thread = None
            thread.cancel()
            self._retired_synth_threads.append(thread)
            thread.finished.connect(
                lambda worker=thread: self._release_retired_synth_thread(worker)
            )

        self.media_player.stop()
        self._synth_wav_paths.clear()
        self._synth_input_fingerprints.clear()
        self._synth_envelopes.clear()
        self._playback_queue.clear()
        self._synth_pending_count = 0
        self._current_playing_line_id = None
        self.synth_status_label.setText("")
        self.synth_button.setEnabled(_VOSE_AVAILABLE)
        self.telop_changed.emit("")
        self.mouth_openness_changed.emit(0.0)
        self.vowels_changed.emit({})

    def _on_synth_line_ready(self, line_id: str, wav_path: str) -> None:
        self._synth_wav_paths[line_id] = wav_path

        # 実際の音声の長さをタイムラインへ反映する(概算値からの置き換え)
        line = next((l for l in self.model.lines if l.line_id == line_id), None)
        if line is not None:
            try:
                with wave.open(wav_path, "rb") as w:
                    line.actual_duration_sec = w.getnframes() / float(w.getframerate())
            except Exception as e:  # noqa: BLE001 (読めなければ概算値のまま続行)
                print(f"[尺] WAVの長さを取得できません line_id={line_id}: {e}")
            self._synth_input_fingerprints[line_id] = self.synthesis_fingerprint(line_id)
            self.timeline.updateGeometry()
            self.timeline.update()
            self._update_duration_label()
            self.content_changed.emit()

        try:
            # 音量+母音(フォルマント)。母音解析に失敗しても音量だけで続行する。
            try:
                self._synth_envelopes[line_id] = extract_lipsync_frames(wav_path)
            except Exception as e:  # noqa: BLE001
                print(f"[リップシンク] 母音解析に失敗(音量のみで続行) line_id={line_id}: {e}")
                self._synth_envelopes[line_id] = extract_mouth_envelope(wav_path)
        except Exception as e:  # noqa: BLE001 (エンベロープが無くてもテロップ/音声再生は継続する)
            print(f"[リップシンク] エンベロープ抽出に失敗 line_id={line_id}: {e}")
            self._synth_envelopes[line_id] = []
        if line is not None:
            self.synth_audio_ready.emit(line_id, wav_path)
        self._playback_queue.append(line_id)
        self._synth_pending_count -= 1
        self.synth_status_label.setText(
            "合成中... ({}/{})".format(len(self.model.lines) - self._synth_pending_count, len(self.model.lines))
        )
        # 再生キューが空(=何も再生していない)状態なら、この行から再生を始める
        if self.media_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            self._play_next_in_queue()

    def _on_synth_line_failed(self, line_id: str, error_message: str) -> None:
        self._synth_pending_count -= 1
        print(f"[音声合成エラー] line_id={line_id}: {error_message}")

    def _on_synth_all_finished(self) -> None:
        self.synth_button.setEnabled(True)
        self.synth_status_label.setText("")
        if self._synth_thread is not None:
            # run()は既に返っているはずだが、QThreadオブジェクトを破棄する前に
            # 必ずwait()でOSスレッドの終了を確定させる(Qtの既定動作)。
            self._synth_thread.wait()
        self._synth_thread = None
        self.synth_audio_batch_finished.emit()

    def _play_next_in_queue(self) -> None:
        if not self._playback_queue:
            return
        line_id = self._playback_queue.pop(0)
        wav_path = self._synth_wav_paths.get(line_id)
        if not wav_path:
            self._play_next_in_queue()
            return

        self._current_playing_line_id = line_id

        line = next((l for l in self.model.lines if l.line_id == line_id), None)
        if line:
            self.telop_changed.emit(line.text)

        self.media_player.setSource(QUrl.fromLocalFile(wav_path))
        self.media_player.play()

    def _on_media_position_changed(self, position_ms: int) -> None:
        """再生位置(ms)から、現在再生中の行のリップシンク用エンベロープを引いて
        口の開き具合をmouth_openness_changedとして発信する。
        """
        if self._current_playing_line_id is None:
            return
        frames = self._synth_envelopes.get(self._current_playing_line_id)
        if not frames:
            return
        openness = mouth_openness_at(frames, position_ms / 1000.0)
        self.mouth_openness_changed.emit(openness)
        self.vowels_changed.emit(vowels_at(frames, position_ms / 1000.0))

    def _on_media_status_changed(self, status: QMediaPlayer.MediaStatus) -> None:
        if status == QMediaPlayer.MediaStatus.EndOfMedia:
            if self._playback_queue:
                self._play_next_in_queue()
            else:
                self._current_playing_line_id = None
                self.synth_status_label.setText("")
                self.telop_changed.emit("")  # 再生キューを使い切ったらテロップを消す
                self.mouth_openness_changed.emit(0.0)  # 口を閉じる
                self.vowels_changed.emit({})

    def start_preview_playback(self) -> None:
        if not self.model.lines:
            return
        self._is_previewing = True
        self._playback_elapsed_sec = 0.0
        self.preview_button.setText("■ 再生停止")
        self.playback_timer.start()
        self._advance_playback()  # 最初のセリフを即座に反映する

    def stop_preview_playback(self) -> None:
        self._is_previewing = False
        self.playback_timer.stop()
        self.preview_button.setText("▶ 台本プレビュー再生")
        self.timeline.set_playhead(None)
        self.telop_changed.emit("")

    def _advance_playback(self) -> None:
        total = self.model.total_duration_sec()
        if total <= 0:
            self.stop_preview_playback()
            return

        # 台本全体を尺分ループ再生する(動画側のループ再生と発想を合わせている)
        self._playback_elapsed_sec = (self._playback_elapsed_sec + self.PLAYBACK_TICK_MS / 1000.0) % total

        self.timeline.set_playhead(self._playback_elapsed_sec)

        active_line = self.model.line_at_time(self._playback_elapsed_sec)
        self.telop_changed.emit(active_line.text if active_line else "")

    def _update_duration_label(self) -> None:
        total = self.model.total_duration_sec()
        n = len(self.model.lines)
        measured = sum(1 for l in self.model.lines if not l.is_estimated)
        if n == 0 or measured == 0:
            self.duration_label.setText(f"尺(概算): {total:.1f}秒 ※音声合成で実測値に更新")
        elif measured == n:
            self.duration_label.setText(f"尺(実測): {total:.1f}秒")
        else:
            self.duration_label.setText(f"尺: {total:.1f}秒 (実測{measured}/{n}行、残りは概算)")

    def save_script(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "台本を保存", "", "JSON (*.json)")
        if not path:
            return
        Path(path).write_text(
            json.dumps(self.model.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def load_script(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "台本を開く", "", "JSON (*.json)")
        if not path:
            return
        self.load_script_from_path(path)

    def load_script_from_path(self, path: str) -> bool:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001 (UIへのエラー表示が目的)
            QMessageBox.critical(self, "読み込みエラー", str(e))
            return False
        if not self.load_script_data(data):
            return False
        self.content_changed.emit()
        return True

    def load_script_data(self, data: dict) -> bool:
        """既存UIを再構築しながら台本データをロードする。

        プロジェクトファイルからの読み込みにも使うため、ファイル選択UIは
        呼び出し元に任せる。読込自体ではcontent_changedを発火しない。
        """
        try:
            if not isinstance(data, dict):
                raise ValueError("台本データはJSONオブジェクトである必要があります")
            new_model = ScriptModel.from_dict(data)
        except Exception as e:  # noqa: BLE001 (UIへのエラー表示が目的)
            QMessageBox.critical(self, "読み込みエラー", str(e))
            return False

        self.stop_preview_playback()
        self.cancel_synthesis()
        self.media_player.stop()
        self.model = new_model
        self.transcript.clear()
        self.transcript.model = self.model
        for line in self.model.lines:
            self.transcript.add_line_item(line)

        self.chat_input.model = self.model
        self.chat_input._refresh_speakers()

        self.timeline.model = self.model
        self.timeline.updateGeometry()
        self.timeline.update()
        self._update_duration_label()
        self._synth_wav_paths.clear()
        self._synth_input_fingerprints.clear()
        self._synth_envelopes.clear()
        self._playback_queue.clear()
        self._current_playing_line_id = None
        self.synth_button.setEnabled(_VOSE_AVAILABLE)
        self.telop_changed.emit("")
        self.mouth_openness_changed.emit(0.0)
        self.vowels_changed.emit({})
        return True

    def cleanup(self) -> None:
        """ウィンドウが閉じられる際に呼び出す。"""
        self.playback_timer.stop()
        self.media_player.stop()
        self.cancel_synthesis()
        for thread in list(self._retired_synth_threads):
            thread.wait()
        self._retired_synth_threads.clear()


class ScriptEditorWindow(QMainWindow):
    """ScriptEditorPanelを単体で動かすための簡易ウィンドウ(動作確認用)。"""

    def __init__(self, vose_lib_path: str | None = None) -> None:
        super().__init__()
        self.setWindowTitle("Axral Cut Studio — 台本エディタ")
        self.resize(900, 600)

        self.panel = ScriptEditorPanel(vose_lib_path)
        self.setCentralWidget(self.panel)

    # ScriptEditorWindow.model / on_line_submitted 等への既存アクセス(テスト等)
    # との後方互換のため、panel側へ委譲するプロパティを用意しておく。
    @property
    def model(self) -> ScriptModel:
        return self.panel.model

    def on_line_submitted(self, speaker_name: str, text: str) -> None:
        self.panel.on_line_submitted(speaker_name, text)


def main() -> int:
    app = QApplication(sys.argv)
    apply_axral_theme(app)
    window = ScriptEditorWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
