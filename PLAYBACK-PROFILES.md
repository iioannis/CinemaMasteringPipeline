# Playback profiles

Open **Playback profiles** in Studio. The active selection applies to Studio output previews and Watch, including trailers and resumed playback. Display Lab remains a separate manual timing test. No profile edits an MKV, queues a render or changes a publication. The local catalogue stores the selection across managed upgrades.

## Choose a route

| System | HDR10 movie | HDR10 stereo edition |
|---|---|---|
| Existing players (default) | Windows association in Studio, Family player in Watch | Same |
| Titan · 3D SDR | PC tone mapping | PC tone mapping |
| Titan · madVR PC | PC tone mapping | PC tone mapping |
| Titan · Native HDR | HDR passthrough | PC tone mapping |
| Titan · Envy | HDR passthrough to Envy | HDR passthrough to Envy |
| Custom projector | Your selected route | Your selected route |

The two PC tone mapping presets use the same player. They send different profile names to automation. The native preset uses the edition layout or Matroska stereo flag to protect 3D playback. For an untagged import without a recorded layout, select Titan 3D SDR explicitly. A filename alone is insufficient. SDR should stay SDR in either player. Check HLG, Dolby Vision and unknown transfer functions manually. The launcher reads the file with FFprobe and reports the requested route. It cannot measure the HDMI output.

## Set up MPC once

1. Start with **Titan · 3D SDR**. Enter the full path to your installed mpc-be64.exe. In madVR on the active display use pixel shader tone mapping with HDR output unchecked and Windows HDR off. Leave SDR input unchanged. Check fullscreen framing before selecting Side by Side on the Titan.
2. For passthrough use another independently configured player, for example MPC-HC with an independent renderer configured for HDR passthrough. Separate installations can share madVR settings. Check each route with the same short HDR clip. The dashboard launches the selected executable and leaves driver, Windows HDR, projector and renderer preferences alone.
3. With Envy in the path, verify that HDR10 reaches Envy as PQ and that its output matches the projector calibration. Check stereo geometry with the diagnostic pattern. Confirm the projector permits 3D before rendering a full title.
4. Select **Existing players** to revert. Watch keeps its existing access restrictions, resume position and requested child volume. Confirm audio bitstream and volume settings in each player independently.

## Mastering

Keep SDR sources in SDR by default. Select experimental SDR to HDR only for an alternate creative grade. Compare the same time range with the same upscale, layout and cadence. For a native HDR source retain the original or a compatible remux. A playback profile does not add Dolby Vision support or restore missing metadata.

## Optional matrix automation

Place a private Home Assistant webhook URL in dashboard-data/playback-webhook.txt beside the installed application. Use a local-only webhook with a long random ID. Enable events in Playback profiles. No external requests are made by default.

The launcher sends JSON via POST before launch and when the new player exits. An example start event follows.

    {"event":"start","profile":"stereo","route":"tone","stereo":true,"layout":"Titan SBS","colour":"PQ","hue":"mirror","message":"Titan · 3D SDR · PQ · PC → SDR"}

Use trigger.json.event and trigger.json.profile in Home Assistant. Profiles are native, stereo, pc, envy and future. For the proposed matrix, a start action can select the PC audio input on the Altitude and route NVIDIA input 2 to both outputs. When hue is disable (raster or sequential), route only to the Titan. On stop restore your usual Trinnov input 1 route. These are requests to your automation. No matrix driver or device address is assumed. A webhook response acknowledges receipt and cannot confirm the switch has locked.

Automated sessions request /new and /close. Leave Studio running and allow the player to exit. Managed updates wait for the session to end. A rejected start request aborts launch and attempts a stop event. Make stop actions safe to repeat. A crash or lost network can prevent restoration. Keep manual input selection available.
