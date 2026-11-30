# Timeline editing and automatic lip-sync

## Timeline editing foundation

- Clip moves and trims snap to the project frame rate by default.
- Beat-grid snapping takes priority when enabled.
- Nearby playhead and clip edges act as magnetic alignment targets.
- Undo/redo is available from the timeline toolbar and standard keyboard shortcuts.
- Undo history stores bounded, non-destructive timeline snapshots and resets when another project is loaded.

## Automatic lip-sync preview

Voice WAV clips are analyzed in a background worker. During timeline playback and seeking, the active character receives mouth openness and Japanese A/I/U/E/O vowel shapes at the matching source-media time.

The preview respects voice clip source-in offsets, clip boundaries, gain and fades, and muted audio tracks. The result drives both the built-in 2D character preview and the VRM expression channel. Existing script-preview lip-sync state is kept separate.

MP4 export retains its existing offline frame-based lip-sync path. Preview analysis is cached by source path, size, modification time, and timeline frame rate.
