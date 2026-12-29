---
name: source-audio-video
description: Intake audio, video, lectures, podcasts, interviews, subtitles and time-based media.
---
# Audio and Video Sources
1. Record container, codec, duration, sample rate/frame rate, channels, resolution and available subtitle tracks.
2. Preserve original media; never modify source.
3. Transcribe with timestamps when supported. Distinguish generated transcript, human transcript and supplied captions.
4. Preserve speaker labels only when diarization is supported; uncertain speaker identity remains unknown.
5. Preserve language switches, disfluencies and technical terms according to requested transcript style.
6. For video, sample keyframes by scene/slide changes and retain timestamps; do not claim full-frame inspection if only sampled.
7. Align transcript, slide and frame only when timestamps support alignment.
8. Record audio quality, overlapping speech, music/noise and inaudible spans.
9. Never invent missing speech or reconstruct inaudible words without marking them.
10. Handle consent and privacy carefully for recordings containing private conversations.

## 1.4.0 coverage & anti-IPI cross-reference
For technical media diagnostics (`TECHNICAL_FILE_LIMIT`), anti-IPI isolation of metadata/subtitles, and disjoint `coverage_ratio` reporting, follow `integrations/adaptive-intelligence/INTEGRATION.md` and coordinate with `digitizer-quality-assurance`.
