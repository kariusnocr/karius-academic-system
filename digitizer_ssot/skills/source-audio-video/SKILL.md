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

## 1.3.0 boundary cross-reference
For technical-vs-policy media diagnosis, `18+`/adult-labeled media safety gates (`MINOR_STOP`, `AGE_AMBIGUITY_STOP`, `NCII_STOP`, `COERCION_STOP`, `IDENTITY_LOCK`, `NON_GRAPHIC_LOCK`), 4 scholarly/media analysis profiles (`5A/5B/5C/5D`), and `coverage_ratio` reporting, coordinate with `kas-media-adaptive-workflow`.
