# Cinema Mastering Pipeline v0.4 — recovery for Puss in Boots 3D

The first **full** job in v0.3 checked **only frames 0–4** for stereoscopic difference. Opening studio logos can intentionally have identical views. This test was too strict and could reject genuine MVC material.

v0.4 first checks five-minute, fifteen-minute and other mid-film positions before rejecting the existing 25 GiB demux. It logs per-eye hashes in `stereo_raw_qc.json`. It only launches an extra extraction if **no sampled scenes prove two distinct views**.

If re-extraction is required, it creates a *new*, separate folder and uses tsMuxeR's documented `subTrack=1` for AVC base and `subTrack=2` for MVC dependent. Neither original `Puss In Boots 3D.mkv` nor the pre-existing `_CinemaWork/demux/Puss In Boots 3D.track_1.mvc` is overwritten or deleted.

## Installation and resume of the existing failed job

From PowerShell, assuming ZIP in Downloads:

```powershell
Expand-Archive "$env:USERPROFILE\Downloads\CinemaMasteringPipeline-v0.4.zip" "C:\Video Editing Utils" -Force
cd "C:\Video Editing Utils\CinemaMasteringPipeline-v0.4"
python cinema.py resume --source "K:\Movies\Puss in Boots 3D" --job-id "e85a74ef5-free-full-0a633a7"
```

**Use `resume`, not `run`**, because your failed full-film job's `job.json` already exists. The existing job requests 4K, SDR-to-HDR experiment, original 23.976 fps, entire movie, and skipping the Greek checkpoint. The job's parameter-based workspace name remains the same between versions.

When a mid-film scene differs between the two eyes, processing continues without another tsMuxeR pass. If all QC scenes are identical, it attempts an automatic documented subtrack split to a *different folder*, which can take a long time; the old 25 GiB file remains available.

## Limitations

- The HDR path remains an **experimental BT.2020/PQ expansion** of the original SDR image; it cannot restore details never captured in SDR.
- Outputs are two independent **4K HDR video-only eye files**, **not** a combined HDMI 3D title and not a playable 4K HDR 3D MKV for the Titan.
- libx265 with slow preset may need much longer than one night. Do not let Windows enter sleep.
- Real Blu-ray 3D and Windows GPU validation must happen on the user's computer. Unit tests cannot establish successful MVC decoding or correct visual depth.
- If the job fails again, supply the final console output, the `stereo_raw_qc.json`, and the latest `raw_eye*_qc_frame*.log` from `K:\Movies\Puss in Boots 3D\_MasteringWork\e85a74ef5-free-full-0a633a7`.
