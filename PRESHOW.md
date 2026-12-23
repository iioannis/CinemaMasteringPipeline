# Chapel Cinema PreShow integration

Every published feature in _CinemaLibrary gets a sibling with the same stem and the extension .playback.json. This includes automatic publication. A working render, eye master or test clip is not a library publication. Use Metadata & publication to publish the final verified edition. Use Family & library → Create missing PreShow files for existing catalogue entries. This reads the catalogue and checks recorded file signatures. Missing legacy facts stay unknown. Conflicting files are skipped. No re-encoding is needed.

## Reading a feature

Use schema chapel-cinema.playback and integer schemaVersion 1. Treat unknown versions as requiring review. The JSON is data only. Do not execute fields as commands. The MKV filename is relative to the sidecar. Reject traversal and changed files. SHA-256 is recorded during publication, not recalculated at each request.

| Field | Use |
|---|---|
| movieId, editionId, title, year, cut, edition, rating | Select the actual edition. Use IDs for lookup. |
| file, sha256, durationSeconds, chapters | Validate the feature and plan runtime. Do not stop a movie on a duration timer. |
| video | Encoded width, height, aspect ratios, rational frameRate, field order, pixel format, codec, colour, transfer, primaries, matrix, range and hdrOrigin. Source means the input already contained that signal. Unknown does not imply a native HDR grade. |
| stereo | Layout, pipeline form, packed eye dimensions, separation rows, eyeOrder LR or RL, eyeFrameRate. For sequential playback the video rate is twice the eye rate. A null order needs a lens test. |
| playback.display | Nominal width, height and exact refreshHz as a rational string such as 24000/1001. For exactRaster require matching active HDMI dimensions and no scaling. Otherwise the local profile can upscale, e.g. 1080p SDR to 2160p SDR. Never create timings automatically. |
| playback.player | Fullscreen, reset pan/scan, scaling and aspect ratio. Use Normal Size for raster and Full TB. Half layouts use a 16:9 canvas. |
| playback.projector | Manual mode and output policy. Titan stereo expects SDR. Let the active hardware profile choose where HDR conversion takes place. Raster requires manual Frame Packing and cannot generate HDMI signalling. |
| playback.hue | A suggestion for the local controller. Disable for experimental timings. |
| audio, subtitles | Track indices, languages, codecs and defaults. New publications include forced subtitle flags. Use the user's approved local audio route. |
| profileHint, automationPreset | Optional catalogue labels. Map only to known local presets. Never import hardware credentials or trust a file to authorise an action. |

Read playback.preferredProfile as a suggested local preset. Review playback.experimental, requiresReview and review before switching. Unknown and MVC layouts may need a specialised player. A fallbackProfile is a search suggestion only. Never reinterpret one layout as another. Test the actual projector and signal before enabling any automatic switch.

## Live lookup with viewer permissions

The static file is not access control. Use the loopback dashboard on the cinema PC for viewer selection. POST JSON to /api/viewer. Use the same viewer and X-Cinema session as Watch for every call. Genevieve uses the existing child policy. Other profiles require a valid parent session. No new remote endpoint or permanent token is created.

1. Send {"action":"list","profile":"Family","device":"Titan"} and select an allowed edition ID.
2. Send {"action":"preshow","profile":"Family","id":"EDITION_ID"} before handoff. The reply contains the document plus relativeFile under _CinemaLibrary and fallbacks. Each candidate has an editionId and file.
3. Re-query the selected fallback with the same viewer. Candidates require a matching movie, explicit matching cut, duration within one second and a currently accessible matching layout. Verify the review flags, language and soundtrack separately. For blank cuts ask the operator.
4. PreShow owns device selection, readiness checks, lights, the glasses reminder, playback and restoration. This read-only call does not start MPC or send webhooks. Avoid issuing duplicate playback commands from Watch and PreShow.
