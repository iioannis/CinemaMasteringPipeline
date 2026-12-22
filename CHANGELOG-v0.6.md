# v0.6 changes

- New Python-standard-library browser GUI on 127.0.0.1:8765.
- CI-like stage flow with completed/current/skipped/waiting/failed state.
- 3D VSPipe progress and estimated remaining time; 2D FFmpeg `-progress` in new jobs.
- Read-only observation of older externally running v0.4/v0.5 job folders.
- Movie library scanner, FFprobe cache, filters by processing/4K/HDR/DV/Topaz state.
- Serial job queue with persistent state, confirmation for repeat jobs, pause on errors.
- New `--revision` allows safe repeat mastering without overwriting existing results.
- Topaz post-master batch handoff using previously completed files; Topaz GUI remains manual.
- 2D post-Topaz outputs remux original audio and subtitles; 3D remains separate eyes.
- Config UI: path, quality, encoder, cadence, GPU index, cleanup, tool executables.
- Default encoder in `config.json` changed to **x265 Slow CRF16** for quality-first operation; NVENC remains optional.
- No modifications to running jobs in prior installation directories.

## Deliberate limitations

No real-time FPS guarantee; no actual Windows movie full-encode smoke test; no arbitrary stage-click rerun; no free AI enhancement; no unattended Topaz GUI automation; no Dolby Vision re-encoding; no verified 4K HDR 3D frame packing; no automatic madVR profile changes.
