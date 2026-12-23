# Timeline editing and automatic lip-sync

## Workspace presets

The **表示 → 作業スペース** menu switches the main panels without moving or
resetting the user's dock arrangement:

- **動画編集** shows the project/media bin, timeline, and clip inspector.
- **台本制作** shows the project/media bin, timeline, and script editor.
- Use **Ctrl+Alt+1** and **Ctrl+Alt+2** for the same switches. The right-side
  inspector and script editor share a tab group, so each preset activates the
  relevant tab and hides the other panel.
- The VRM preview and any other optional panels are left as they were. The
  separate **F11** viewer-focus mode remains available for preview-only work.

## Timeline editing foundation

- Clip moves and trims snap to the project frame rate by default. Beat-grid snapping replaces frame quantization when enabled; nearby playhead and visible clip edges can then magnetically override that grid only inside the on-screen capture tolerance. This keeps beat alignment predictable without sacrificing precise joins.
- Ctrl/Cmd-click toggles multi-selection; Shift-click selects a range on the same track. Ctrl/Cmd+A selects all clips.
- Drag from empty space in the timeline to draw a selection marquee across tracks. Release to select every intersecting clip; Ctrl/Cmd-drag adds the marquee result to the current selection. A simple click on empty timeline space still seeks the playhead and clears selection.
- Selected clips move together horizontally and vertically. Dragging to a different track applies the same row offset to the full selection. The target row is highlighted green when every destination is valid and red when a locked or incompatible track blocks the drop. Releasing over a red target cancels the entire drag and restores the original timing and tracks.
- A group is a persistent editing unit stored with its clips. Clicking any member selects the whole group; Ctrl/Cmd-click adds or removes the whole group. Group members can span compatible tracks and move together. At the model level, moving any member with move_clip or move_clips applies the same time delta and track-row offset to every member; conflicting explicit destinations or any locked/incompatible member reject the complete move.
- Use 複製 or Ctrl+D to duplicate the selection. Selecting one member duplicates its complete group, preserving source in-points, gain, fades, and character transforms.
- Use グループ化 or Ctrl+G to group at least two clips. Use グループ解除 or Ctrl+Shift+G to ungroup the selected group.
- Use コピー / Ctrl+C to copy the selected clips and complete groups, 切り取り / Ctrl+X to remove an unlocked selection into the same in-app clipboard, and 貼り付け / Ctrl+V to paste at the playhead. Paste keeps every clip's relative timing, track, group membership, source in-point, fades, transforms, and keyframes; a locked or invalid destination rejects the entire paste.
- Track rows can be selected from their headers and locked/unlocked from the timeline toolbar. Locked clips are preserved by multi-delete and cannot be moved, duplicated, grouped, or ungrouped.
- Ripple delete closes selected time ranges on each affected track. The ripple-edit toggle also shifts following clips when a clip's right edge is trimmed.
- Enable ロール編集 and drag the shared edge between adjacent clips to move the cut. The left clip gains or loses the same duration that the right clip loses or gains; the right clip's source out-point and the sequence end remain fixed. Frame, beat, playhead, and other clip-edge snapping continue to apply. The operation is undoable.
- Undo/redo is available from the timeline toolbar and standard keyboard shortcuts. Timeline snapshots include clip properties, group membership, track lock state, and the selected clips, so undoing a cut/delete or paste restores the appropriate selection.

## Preview and timeline synchronization

The preview and timeline transport share one time mapping. Scrubbing the timeline seeks the matching source-media position for the active clip; preview playback timestamps move the timeline playhead, audio clock, and lip-sync state together. Selecting a video clip loads its source and seeks to its source-in point.

## Autosave and recovery

Dirty saved projects are checkpointed every 10 seconds beside the project file as an atomic .autosave file. New projects that have not been manually saved yet use a stable per-user application-data recovery file, so the first editing session is protected too. On startup, the app offers to restore that scratch project; accepting restores it as an unsaved document that must be saved with Save As. Declining removes the scratch snapshot. Saved-project recovery is offered only when the autosave belongs to the same project ID and is newer than the project file. The file and its containing directory are flushed where the platform supports it, and manual saves remove the recovery snapshot after the project file is safely replaced.

## Automatic lip-sync preview

Voice WAV clips are analyzed in a background worker. During timeline playback and seeking, the active character receives mouth openness and Japanese A/I/U/E/O vowel shapes at the matching source-media time.

The preview respects voice clip source-in offsets, clip boundaries, gain and fades, and muted audio tracks. The result drives both the built-in 2D character preview and the VRM expression channel. Existing script-preview lip-sync state is kept separate.

MP4 export retains its existing offline frame-based lip-sync path. Preview analysis is cached by source path, size, modification time, and timeline frame rate.

### Bake lip-sync into a reusable Motion take

- Select one Voice clip and choose **タイムライン → 選択したVoiceからリップシンクMotionを生成**.
- The analyzed A/I/U/E/O and mouth-openness curves are sampled at the project frame rate and saved as a normal `.motion.json` asset on the Motion track paired with the selected character.
- Baking follows the Voice clip's source-in offset, clip volume automation, fade-in, and fade-out. The generated take is clip-local and retains an exact final keyframe at the Voice clip's duration.
- The project stores the generated motion as a managed asset. It can continue driving the character after the source Voice clip is muted or removed; regenerating after changing the Voice clip requires deleting or replacing the previous take.
- With independent Voice tracks, each character receives a matching Motion track. Motion tracks keep their position in the pairing order, including empty earlier tracks, so placing actor 2's take first still targets actor 2. For backward compatibility, a single take on the first Motion track remains shared with all characters even when later Motion tracks are empty.

### Edit baked Motion curves

- Select a Motion clip to show **リップシンクMotionカーブ** in the clip inspector.
- Choose 口の開き or 母音 A/I/U/E/O. The list shows the stored points for that curve; select a point to edit its Motion-local time and 0–1 value, then choose キー追加 / 更新. The selected point moves when its time is changed. キー削除 removes only the selected channel value and preserves other animation data on that frame.
- Edited times snap to the project frame rate. The saved Motion file is revalidated and replaced atomically, so malformed values and duplicate frame times are rejected.
- An externally linked Motion asset is copied into the project's managed assets before its first edit; the original source file remains unchanged. Save the project to persist the managed asset reference. Curve edits update the Motion asset directly and are not part of timeline clip Undo/Redo in this first editor pass.

## Audio volume automation

- Select one unlocked audio or voice clip and place the playhead inside it.
- Set the 音量キーフレーム value, choose 直線, 保持, or イーズ interpolation, then use ＋ キー追加. Keyframe times snap to the project frame rate and are stored relative to the clip start.
- A keyframe at the same frame is updated rather than duplicated. キー削除 removes the nearest keyframe within half a frame; Undo/Redo restores keyframe edits.
- Gold markers inside audio clips show stored volume keyframes. Mixdown export evaluates the curve sample-by-sample and then applies the clip's existing fade-in/fade-out envelope.

## Slip editing

- Hold Alt and drag inside a selected clip to change its source in-point without moving the clip on the timeline or changing its duration.
- When a grouped or multi-selected set is slipped, every selected clip receives the same source-time offset. The whole operation is validated before any clip changes.
- Source in-points are clamped at zero; locked tracks cannot be slipped. Undo/redo restores the previous source offsets.

## Visual transform keyframes

- Select a video, image, or character clip, move the playhead inside it, and choose X位置, Y位置, サイズ, 不透明度, or 回転 in the キーフレーム property selector.
- Enter the value and add a keyframe. Position and opacity use percentages, size uses 10–250%, and rotation uses degrees. Values are frame-snapped and stored relative to the clip start.
- Each property has its own key at a given frame, so position, size, opacity, and rotation can all be animated independently. Linear, hold, and ease-in-out interpolation are available.
- Keyframe markers are shown on the clip. Removing a keyframe affects only the selected property; Undo/Redo, project save/load, duplication, trimming, and splitting preserve the animation.
- MP4 export evaluates animated scale, rotation, alpha, and stage position per frame. Clips without animated transforms retain their existing default composition and character auto-layout.


## Direct preview transform editing

- Select one unlocked video or image clip and pause playback. A transform outline appears in the preview.
- Drag inside the outline to move the clip. Drag any corner square to resize proportionally, or drag the round handle above the top edge to rotate.
- The X/Y, size, rotation, and opacity controls in the clip inspector remain available for precise numeric edits. Dragging updates the matching visual keyframe when that property already has keyframes; otherwise it updates the clip's base transform.
- One drag is stored as a single Undo/Redo operation. Playback and locked tracks disable direct manipulation to prevent accidental edits.
