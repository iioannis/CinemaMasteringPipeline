# MPC-BE playback integration — profile policy, not automatic configuration

For this pipeline's `.manifest.json`, renderer recommendations are **descriptive**. The application does not yet modify MPC-BE, madVR or driver settings.

| Source/master | Recommended first experiment | Verification |
|---|---|---|
| SDR (DVD, 1080p, 4K) | MPC-BE + madVR; display 3840x2160 as appropriate | Native source vs offline upscaled image side-by-side |
| HDR10 UHD | MPC-BE + madVR dynamic HDR-to-SDR tone mapping, or HDR passthrough to Titan | Measure/calibrate image brightness on 220-inch screen; verify no double tone mapping |
| Dolby Vision UHD P7 | Keep original and compare madVR's HDR10 base presentation against DV-capable playback | Confirm **actual** DV metadata use and FEL support separately; don't assume from the movie label |
| 1080p MVC Blu-ray 3D | Confirmed working frame-packed 3D source path | 3D HDMI signalling, original eye order, DLP-Link glasses sync, 3D SDR projector mode |
| Enhanced left/right 4K eye MKVs | **Archive**, not direct 3D playback | A future stereo packager/player is required |

**Audio**: Trinnov Altitude 32 receives the original lossless bitstreams only if LAV Audio/player is configured for HDMI bitstream passthrough. A Dolby Atmos track in the MKV does not guarantee bitstream passthrough.

**HDR metadata caveat**: Remux does not process source pixels. Once source pixels are modified by an AI model, original Dolby Vision metadata may be invalid; simply carrying it over is prohibited in this design. HDR AI processing will be a separate, explicitly colour-managed engine in a later release.
