# Timeline editing and automatic lip-sync

## Timeline editing foundation

- Clip moves and trims snap to the project frame rate by default.
- Beat-grid snapping takes priority when enabled.
- Nearby playhead and visible clip edges act as magnetic alignment targets.
- Ctrl/Cmd-click toggles multi-selection; Shift-click selects a range on the same track.
- Selected clips move together horizontally and can be deleted together. Locked clips are preserved.
- Track rows can be selected from their headers and locked/unlocked from the timeline toolbar.
- Ripple delete closes selected time ranges on each affected track. The ripple-edit toggle also shifts following clips when a clip's right edge is trimmed.
- Undo/redo is available from the timeline toolbar and standard keyboard shortcuts. Timeline snapshots include clip positions and track lock state.

## Automatic lip-sync preview

Voice WAV clips are analyzed in a background worker. During timeline playback and seeking, the active character receives mouth openness and Japanese A/I/U/E/O vowel shapes at the matching source-media time.

The preview respects voice clip source-in offsets, clip boundaries, gain and fades, and muted audio tracks. The result drives both the built-in 2D character preview and the VRM expression channel. Existing script-preview lip-sync state is kept separate.

MP4 export retains its existing offline frame-based lip-sync path. Preview analysis is cached by source path, size, modification time, and timeline frame rate.
