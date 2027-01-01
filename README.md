# Cinema Mastering Studio v1.10.0

## Movie defaults and edition overrides

Before restoring a film, open Classification, check the cut and select **Save movie defaults**. Save once after upgrading to enable inheritance for a previously reviewed source. Saving does not publish a copy. Verified full-length transformations can inherit the review when automatically published. For manual publication leave **Follow saved movie defaults** checked. Select an edition under Editing to override its rules or explicitly link a previously reviewed copy with **Use movie defaults**.

Studio compares the recorded source path, size and modification time, transformation history and running time (within one second). It cannot identify an undocumented edit of equal duration. Review externally edited material separately. Different sources in a project never share permissions automatically. A changed default cut detaches the earlier editions and preserves their reviews. Trailer approval requires the same trailer checksum.

Shared film details, certification and permissions follow the movie. Edition names, models and playback settings stay local. Private decisions stay in the catalogue. Refresh PreShow to see the new eligibility. Public sidecar edits leave video bytes and embedded tags alone.

## Editing a published edition

Open Metadata & publication and check the filename under Editing. Update existing edition saves supervision in the private catalogue. Public edits refresh the NFO, Cinema and PreShow sidecars without renaming or copying the movie. TMDB lookup can refresh artwork. Reload the PreShow edition list after saving. Other editions keep their permissions.

Select Movie defaults and Publish new edition for a separate library copy. Verify integrity reads the entire saved movie. Re-embed saved MKV tags checks the original, writes and checks a temporary copy, then replaces the published file and updates the checksum. Close playback first. Progress and ETA refer to the current transfer stage. Remux progress estimates the output size from the input.

## Source restoration

Open Restore & Upscale in Movie Inspector. Apply suggestion uses source dimensions. Compare frame measures blocking and blur on a short section and shows a matched SDR comparison. Check a moving sample before committing to the whole film.

For compressed SD, tune deblocking, noise reduction, deringing and sharpening. Optional two-pass upscaling uses a 1080 intermediate before 4K or 8K. Topaz requires a manual handoff. Retaining lossless FFV1 checkpoints costs disk space but allows compatible later stages to resume. Neither scaling nor synthetic HDR can recover all missing detail.

[Chapel Cinema PreShow metadata](PRESHOW.md) covers automatic playback files, existing library updates and permission-aware feature lookup.

See [Playback profiles](PLAYBACK-PROFILES.md) to select a local MPC player for Titan SDR, native HDR or external Envy processing without rendering again.

For Git-based installation, automatic deployment and releases see [DEVELOPMENT.md](DEVELOPMENT.md). The extraction instructions below apply to older archive installations.

## Titan playback and experimental HDMI tests

1. Begin with **Create 3D MKV → Titan SBS** on a short SDR clip. Use 3840 × 2160 with 23.976 fps source material and choose 23.98 Hz in Windows if available. Use 24 Hz for exact 24 fps. Unflagged Half SBS leaves two squeezed images across a single 16:9 frame. In MPC-BE use fullscreen and override the aspect ratio to 16:9 if needed. On the Titan choose Side by Side and leave Anti-RBE off if it causes the green flash. The plain layout preserves source colour, so choose SDR eyes for SDR output.
2. A verified tagged Half SBS or Half TB edition can produce a new plain 16:9 copy by remuxing. Keep the original until you have checked the copy. Standard tagged layouts remain available.
3. Open **3D tests → Windows display lab** on the dashboard PC. Choose the extended Altitude display. Select a driver mode, test it and confirm within 15 seconds. A timeout or dismissal restores the previous mode. For playback place MPC-BE on that display first, then select its executable and the MKV. Close that player instance to restore. Keep the lab running until restoration completes. A forced shutdown can prevent cleanup.
4. For experimental stacked tests start with 1920 × 2205 (two 1080 views and 45 black rows). Only try 3840 × 4410 (two 2160 views and 90 rows) if supported. Use matching custom active dimensions in NVIDIA Control Panel if available, progressive scanning and no scaling or cropping. Select Frame Packing on the projector. The odd-height test uses HEVC 4:4:4 and may require software decoding. The lab checks the Windows signal. It cannot inject HDMI 3D infoframes or guarantee passage through the processor or recognition by the projector. Sequential clips use a different format.
5. Use the lowest known link rating along the entire path. The RGB estimate counts active pixels at the nominal Windows rate. Blanking, transport overhead, bit depth and chroma affect the actual link. Record the outcome and notes for each trial. The last passing settings are preselected without switching automatically.

Launching again reopens the current dashboard. Run Stop-Dashboard.cmd or Restart-Dashboard.cmd to manage the installed server. Close the display lab first. Managed shutdown waits for active work.

## Upgrading and retrying an audio QC failure

Let active jobs finish and close the previous dashboard. Extract this release into a new folder. Check config.json for local tool paths, run Start-Dashboard.cmd and scan the same movie library. Leave _CinemaOutput, manifests and eye files in place. Keep your previous installation and its dashboard data as a backup.

For an existing verified pair, open Movie Inspector and select Create 3D MKV on that pair. Select the same layout, enable Test clip only and start with 15 seconds at the desired offset. Check the log for [Audio QC] and final verification before trying 300 seconds. This reruns packing without repeating extraction or upscaling. The new packer explicitly preserves audio language and title tags when stripping container metadata for samples. A mismatch now reports track details. HDR signalling alone does not establish playback compatibility.

## Restore & Upscale

Open Restore & Upscale in Movie Inspector for an SDR source. The bulk controls and edition planner are separate. Start with a short sample. Choose Conventional for local processing or a Topaz model for a manual handoff before final encoding. For MVC the pipeline first decodes the source into two views. A 2D movie uses one stream.

Faithful leaves cleanup off. Presets are editable starting points for deblocking, noise or grain reduction, debanding and detail enhancement. Try a scene with faces, gradients and movement. For Topaz start with Faithful to avoid applying cleanup twice. Follow TOPAZ_HANDOFF.txt, choose the model manually, export SDR FFV1 at the requested dimensions with unchanged timing and frame count, then Resume. Use identical settings for both eyes. The separate optional Topaz branch for existing masters still uses Finalise.

### Movie Inspector in v1.10.0

Start a new branch with **Restore & Upscale**. Existing renders keep their historical steps. Legacy batch processing and the edition planner remain separate.

1. Choose the engine, resolution and restoration preset. For a test select **Test clip only**. Enter the start and duration in seconds or edit the end. Use 0 and 15 for a first check.
2. Finishing can use a separate same-size Topaz handoff before sharpening, grain, contrast and saturation. When using Topaz twice, complete the first handoff and select Resume job before opening the second set of instructions.
3. Choose SDR only, HDR only or both for 2D. Keep the finishing checkpoint for later grade changes.
4. Motion processing applies to 2D video or each eye. Select 30 fps per eye for Sequential 60. Repeat/drop is the simpler first playback test. Interpolation synthesises additional frames and may introduce artefacts. A matching frame rate passes through. If the sequential layout requires a different rate, packing adapts it by repeating or dropping frames.
5. Choose the MKV settings. Only stereo sources offer eye order and layout. Encoding, audio muxing and verification run in sequence. Add subtitles to a full output afterwards.

**Run through** stops at the selected picture stage and saves its FFV1 output even with retention off. Open the next stage to continue. **Keep FFV1 checkpoints for independent reruns** saves each picture stage under _CinemaOutput/Restored. Skipped stages share files. Checkpoint paths appear in the job details. Keep the source, manifests and checkpoints together. Full-length intermediates can consume terabytes of scratch and output space. New test clips default to retention and new full runs default to off.

Rerunning a stage creates a new revision. Earlier settings are locked when reusing files. A shorter test must lie within the saved range. A missing input requires a rebuild from upstream. Earlier HEVC eyes can be repacked directly but do not contain the lossless checkpoints required to rerun earlier stages.

## Managing outputs

Choose Manage on a finished branch to review its versions. Retire branch hides the listed versions in Movie Inspector without deleting or unpublishing anything. Use Output history below the graph to restore the branch. New renders appear normally. Yellow indicates a missing file still referenced by a completed job. Return the original file to its exact location to clear the warning.

Delete output permanently unlinks one confirmed generated MKV, bypassing the Recycle Bin. Hard links may keep disk space allocated. Keep the original, manifests and eye masters. Retirement history is stored in a .history-*.json file alongside the manifests in _CinemaOutput.

The Movie Inspector shows future stages in grey before processing starts. Standard and optional Topaz routes both end with Audio & mux, Verify and Subtitles. Select an available stage to configure it. Scroll horizontally to see the rest of long routes.

The legacy 2D Topaz branch shows the full path through Audio & mux, verification and Subtitles. Finalise the Topaz export before editing tracks. Select the enhanced MKV version to add donor audio or subtitles without repeating Topaz.

## Topaz is optional

Use Free processing for playback now. Keep the original source and its job manifests. For later 3D enhancement, retain both full eye masters and use the Topaz AI branch beside Create 3D MKV. Export each view separately with matching settings, then finalise and package the enhanced pair. A packed Half SBS clip cannot replace the original eye masters. For 2D, the optional handoff uses one completed full free master. Samples are excluded.

Create 3D MKV reports encoding progress in Processing queue. The ETA excludes preparation and verification. Select Log to follow the task until you close the panel.

Cyan marks completed sample work. Green marks complete work, including shared source preparation. The latest full MKV is selected by default when available. Choose a clip from MKV version to see its sample stages. Purple rerun icons remain visible on either colour.

## Reading the graph

Each retained pair starts with one Create 3D MKV action. Purple rerun icons indicate actions that can create a branch. Click a completed layout to try another one. The same layout keeps samples and full movies in its MKV version menu. Use Upscale to review resolution and HDR settings for a new render. The retained pair stays available unless you remove it through retention settings.

For full movies, Audio & mux opens the track planner with the selected MKV as its picture source. Subtitles adds a language to that version. Each remux saves a separate file on the same branch. Select the desired version before adding more tracks. The verification and playback buttons refer to that version.

## Test a Titan layout

Open Create 3D MKV on a completed eye pair. Enable Test clip only and enter whole seconds from the original movie start. The default for full eyes is 0–300 seconds. Select 1 min or 5 min, or edit Duration or End. Changing Start keeps Duration fixed. Reopening the same pair remembers the range until you switch pairs or refresh. Untick for the entire retained pair. A sample pair can only supply its retained interval. Clips include copied audio and omit subtitles and chapters. Frame and audio packet boundaries can affect exact runtime.

## Start here

1. Close the previous Studio after finishing or cancelling the old queue. Extract v1.10.0 into a fresh folder. To keep your v1.2 PIN, approvals and project groups, copy dashboard-data/catalogue.sqlite3 and dashboard-data/projects.json if present from the stopped app to the same location in the new folder. Review Configuration and rescan the same library. Browser drafts on the previous port are separate. Update any local bookmarks and kiosk proxy from 8765 to 8766.
2. Run Start-Dashboard.cmd and check the sidebar for v1.10.0 · 8766. Select the original in Movie library. Follow its green left and right eye boxes to **Verified eyes**. Click **Create 3D MKV**, select a layout and optional clip range, then choose **Queue 3D MKV**. This reuses the matched eye files. The source audio, chapters and existing subtitles are copied during full assembly. An HDR pair stays HDR. Choose an SDR pair or make a fresh SDR render if required. Each saved pair has its own layout choices. Scroll horizontally for the final steps. New source renders, retained pairs, saved drafts and finished outputs appear on the same diagram. The queue runs serially.
   - After completion, click **Subtitles** on the exact playback branch, choose a UTF-8 SRT, select a three-letter language such as ell, eng, fra or spa and queue the copy. A previous subtitle default is retained unless you choose the new track as default. The new MKV includes the existing tracks without another video encode. For SBS or top/bottom use the optional stereo ASS track if supported. The original MKV is kept. Samples have no subtitle upload.
   - For multiple changes at once, use Plan editions & tracks and select the finished MKV as the base. Choosing a source render instead will create a new render. The separate Greek quick-upload tool remains for older jobs. When transferring a previous installation, stop it before copying data. The old PIN and project data are not included in the release.
3. Half SBS remains the default. **[Experimental]** means playback on the Titan is unconfirmed. Full SBS, both top/bottom modes and all four sequential rates are selectable in Configuration, 3D tests, the planner and Create 3D MKV. For HDR eyes the sequential output retains PQ. A player or display may reject it. Choose SDR eyes for the Titan and start with a sample. 8K full and sequential modes rescale to 3840 × 2160 per eye before packing. Half layouts keep an 8K combined frame. No 16K encoding or HDMI frame-packing signalling is implied. A stereo source or existing stereo pair is needed. Protected HDR and Dolby Vision originals remain remux-only.
4. Open **Family & library** and set a 6–12 digit parent PIN before sharing the viewer. Set the age, choose a filename style and enter your installed MPC-BE or MPC-HC executable. The PIN is local to this installation. The parent session lasts one hour. Select **Watch** to lock the studio and open the chooser. Close other parent windows before handing over the computer.
5. Click a **Classification** cell. Enter the film details or look up a title with TMDB. For online lookup, set the Windows user environment variable TMDB_READ_TOKEN to your TMDB API read access token and restart Studio. Search results can include different releases. Check the actual UK classification of this cut against the BBFC before granting access. The TMDB classification is a suggestion and content notes are entered manually. This product uses the TMDB API but is not endorsed or certified by TMDB.
6. Group related releases **before** publication for a shared movie ID. Select the exact playback file and **Publish new edition**. Each publication creates a separate copy under _CinemaLibrary with a readable name, revision suffix on collision, embedded tags, matching Kodi NFO and .cinema.json with a SHA-256 checksum. Reserve at least the size of the movie plus any trailer and artwork. Install MKVToolNix with mkvpropedit beside mkvmerge for MKV publication. The library copy receives a fresh set of global tags. Keep the original with its original tags.
7. For existing titles, use the same publication command on the original or verified master. Automatic publication is opt-in in Family & library. It queues newly completed full playback files, excluding samples and eye intermediates. Automatic copies with unconfirmed lineage start blocked. Review those separately under **Family & library → Published editions**. Select a preferred edition by device there. **Check SHA-256** queues a comparison. A restored database starts with blocked editions. Keep dashboard-data private and backed up for permissions, favourites and history. Portable files contain public movie information, with private approvals stored separately.

## Family viewing

- **Genevieve** sees U films by default. PG and unknown ratings require approval unless PG is explicitly enabled. An explicit approval can allow any classification. Blocked, supervision, an age below the specified minimum or Child friendly set to No always prevent child access. Set the age manually. Family requires both eligibility and its own checkbox. Guests use a separate explicit selection. Only Genevieve can enter without the PIN once it is configured.
- **Watch** opens http://127.0.0.1:8766/watch on the cinema PC. Search, posters, playback, trailers, favourites and bookmarks use the selected profile. Recently played records launches. Set the bookmark in seconds for Continue watching. Configure preferred English audio and subtitle selection inside MPC. Test resume on your player. Player volume is a starting request only and bitstream volume may be controlled downstream. Use a separate processor volume limit. Playback profile and automation fields are metadata for integration. The app does not directly operate Home Assistant, madVR, Trinnov or the projector.
- Place poster.jpg and fanart.jpg alongside the original or use TMDB artwork. Place a reviewed MP4 beside the original named exactly like its stem plus -trailer.mp4. Trailer approval is independent. Local artwork takes priority. The family display shows only eligible titles and separately approved trailers. http://127.0.0.1:8766/family/ rotates posters every 30 seconds and attempts a muted trailer after ten minutes. The display checks the feed every five seconds. The local VLC playlist is /family/trailers.m3u and the child movie playlist is /children.m3u. Reload playlists after permissions change. /api/child-feed returns local Windows paths for integrations.
- Kodi can scan _CinemaLibrary for the full adult library. The matching NFO contains UK certification and identifiers. The child playlist is a convenience filter. Restrict other libraries, file browsing, network shares, player history and the Windows account separately. Do not give unsupervised access to the full movie directory. The Studio PIN protects the local service, not Windows, Kodi or external players. Any media already playing can continue after a permission change.
- The service binds to loopback. Your existing tablets and preview sequencer are unchanged until connected. For Caddy on the same PC, see FAMILY-KIOSK.md. Never expose the dashboard or the full movie folder through this proxy.


## Mastering workflows

### A 3D Blu-ray and a 2D UHD release

1. Run **Install-Analysis.cmd** once for automatic matching and experimental detail transfer. It installs NumPy with the Python on PATH. If pip cannot find a compatible wheel for Python 3.15, use a Python with a supported wheel for both the installer and dashboard. Standard remux and manual offsets work without NumPy.
2. Select both movies in Movie Library and choose **Group editions**. With one ungrouped movie selected, similar titles may be suggested. Review every source. To edit a project, select its complete new membership including at least one current member. This replaces the previous selection. Files stay where they are.
3. Open **Plan editions & tracks** on the 3D source. Add output sizes and choose both eyes for stereo or a single eye for 2D. To keep a separate native 2D HDR edition, tick the linked UHD copy. That independent remux retains its own tracks. For a custom 2D track list open the planner on the UHD title separately.
4. Open **Import audio or subtitles and check sync**. Pick a donor and the desired track. Compare matching dialogue mixes under Base sound and Donor sound. **Check sync** analyses seven downmixed extracts. It suggests a fixed correction only when sufficiently consistent. The score is a heuristic. The automatic option checks again before rendering and stops on uncertain timing, suspected edits or drift. Manual offsets are limited to ±2000 ms. Confirm the same cut and press **Add track** for each track. Changing controls later only affects subsequent additions. Check defaults, branch assignments and language tags. The final audio is stream copied, including any embedded object metadata. Confirm actual bitstream playback on the receiver.
5. For the Titan, first test 4K Half SBS SDR. Check eye order, depth, subtitle placement and lip sync at several points. A 3840 × 2160 Half SBS file carries 1920 × 2160 per eye. Frame sequential files require compatible playback and display equipment.

### Optional UHD detail experiment

Start with an existing 3840 × 2160 SDR eye pair and select a matching 2D UHD file under **UHD detail**. Confirm matching cuts. Set the reference delay manually, positive to delay the UHD image. The alignment rounds to whole frames. Audio sync can guide this value but cannot establish picture alignment. Tick **10s test** and choose a start time. The preview uses original audio and omits the planned track changes. Untick it for a full run. Full processing can also start from MVC. HDR expansion, if selected, follows detail transfer.

Both eyes and the reference must match frame rate and framing. The CPU prototype compares local shifts in the three views, limits luma detail transfer to matching regions and keeps uncertain areas from the stereo source. It checks match coverage, output counts and stereo integrity. It uses temporary x265 intermediates and can be very slow and disk intensive. PQ references are tone mapped for analysis. Dolby Vision enhancement data is not transferred. This cannot guarantee native UHD detail, temporal stability or accurate depth. Look for halos, shimmer, double edges and visual discomfort. Leave it off for inconsistent releases.

### From two finished eyes to one movie

1. Select the original MVC movie. Keep the original file available for audio, existing subtitles, attachments and chapters.
2. Open **Plan editions & tracks**. Keep the original as source. In the 4K branch, select the completed pair under **Picture input**. Match the size of the eyes. Selecting From original starts source processing unless a compatible v1.1 cache already exists.
3. For an older HDR pair leave Expand to HDR off. The planner checks for PQ and BT.2020. A PQ pair produces HDR playback. For an SDR display choose an SDR pair or start a fresh SDR render. Check compatibility before committing to a full film.
4. Choose Half SBS or another supported layout. Under Prepare subtitles choose your translated SRT, leave ell for Greek, optionally load your English SRT as timing reference, then **Validate & add**. Repeat for other languages. The subtitle stays optional unless you tick Default.
5. Check the original tracks, donor tracks and edition numbers in Final assembly. Queue the editions. Each branch assembles its selected tracks directly into a new MKV. The eye intermediates remain silent.
6. In Processing queue, inspect the log, play a verified result or cancel one active task. Inspect the new files under _CinemaOutput. Check eye order, lip sync, depth and subtitle position with the glasses.

### Selecting branches

The planner defaults to one full 4K SDR branch, or a remux for a protected original. Choose + 1080p, + 4K, + 8K or + Original to add a parallel path on the diagram. Execution is serial to limit GPU, memory and disk contention. For separate SDR and HDR editions add the same size twice and enable expansion on just one. Each branch has its own encoder, optional Topaz step, colour and applicable stereo settings. At 8K full and sequential profiles use 4K per eye. Sequential output is experimental and cannot guarantee glasses sync. The planner repeats or drops frames for the requested sequential rate. Use the earlier Create 3D MKV tool for motion interpolation.

Choose a finished movie from the source dropdown for a track-only remux. This loads its own track inventory. Uncheck tracks to exclude them, change names or default and forced flags, or replace a subtitle by excluding the old track and adding a new one. Numbered checkboxes control inclusion per edition. Source tracks are stream copied. Changing the source resets the current selections. A remux still needs room for a full new file. Original MVC, HDR and Dolby Vision remuxing needs MKVToolNix. Protected originals cannot be upscaled by the planner. Packed SBS or top/bottom originals can be remuxed. Use MVC or retained views to generate new stereo layouts.

### Shared resources and verification

* **Languages** — Use three-letter ISO 639-2 codes such as ell, eng, fra and deu. Text extraction supports SRT, ASS, SSA, WebVTT and MOV text. PGS conversion requires Tesseract and the selected language pack. SRT imports accept any language and check format and duration. An optional reference adds exact timing and cue-count checks. Review spelling, translation and readability yourself.
* **Stereo subtitles** — Stereo on an uploaded SRT keeps the ordinary track and adds a selectable ASS version with the same line in each eye for left-right or top-bottom layouts. The text is at screen depth. Test in a player that honours embedded ASS positions, with player-side subtitle doubling disabled. No depth analysis or automatic foreground adjustment is applied. For sequential or original MVC playback use the ordinary track and a compatible player.
* **Audio** — Select a donor from the library, then add tracks individually. Only use matching cuts. The worker checks frame rate and duration, and accepts a fixed offset up to two seconds either way. This cannot resolve different edits, clock drift or altered logos.
* **Topaz** — A waiting row displays input and output paths. Export FFV1 in SDR at the requested dimensions, original timing and identical settings per eye. Click Check exports. The application does not operate the Topaz GUI. Compatible branches can reuse the same export.
* **Progress** — Queue rows show stage, average output throughput and estimated remaining stage time when FFmpeg, VSPipe or growing files provide measurements. Remux percentages based on file size are estimates. Inspection and final packet checks can take time without reporting a percentage. A green check validates container structure, track inventory, flags and timing. It cannot confirm the projector will display a file correctly.
* **Storage** — The planner retains shared MVC extraction, eye files, Topaz handoffs and a validation record in _MasteringWork/shared-* or the selected scratch folder. This is separate from quick-run cleanup. Plan ample disk space for each output, especially FFV1 and 8K. Use the same scratch configuration for retries and later reuse. A completed 4K branch is never the input to an 8K upscale.
* **Drafts** — Save draft stores choices in this browser on this dashboard origin. The local server retains uploaded SRT copies in dashboard-data/plans/assets to support later branches and retries. Reset draft clears the browser selection only. Keep the application folder private. Back up your original SRT files. Queued plans use fixed paths. Finish pending tasks before moving the folder.
* **Recovery** — Cancel pauses the queue. Retry branch requeues that task using the same selected inputs. Resume queue restarts processing. Failed validation or a changed source can require a new plan. Verified prior versions remain available. Eye-only jobs are labelled as intermediates.

## Cancelling a job in v1.2

On Overview or Processing queue, choose **Cancel job** and confirm the film title. Leave the dashboard running until the row says Cancelled. The queue stays paused until you choose Resume queue. Remove a queued item to skip it before it starts. Pause after current lets the active item finish.

**Cancel workflow** stops active, pending, interrupted and waiting jobs for the same project, or the same movie if ungrouped. This includes other batches for that project. Unrelated jobs remain queued. **Cancel all** also stops independent operations and requests a library scan stop. Use the individual controls for OCR, sync analysis, diagnostic generation or scanning. Scans stop between files. Short metadata probes and final publication can finish first. The dashboard cannot control standalone commands, another version or an external Topaz window.

The worker stops its active tools and removes job-owned partial files when possible. Original films, completed outputs and existing work are retained. Completed stages may still be visible in the inspector. Large copies and final publication can finish before cancellation takes effect. Check the queue result and log. You can requeue the movie or resume an available checkpoint. A cancelled encode may need to restart its current step.

## Library and stereo tests

Scan the library again. The Subtitles column groups source tracks by language. Greek includes gre, ell and el. Forced-only tracks are labelled. Unknown tracks may contain any language. Greek · output describes a separate subtitled edition recorded by the pipeline. Hover for filenames. No Greek tag on source includes films with a separate Greek edition.

For English Blu-ray PGS select a full English track, convert, download, check OCR and translate only the dialogue. Keep the UTF-8 SRT cue numbers and times. Load the saved English reference if the manager was closed. To add Greek to an existing packed movie choose Combined 3D and check the target description says playback MKVs. Greek stays selectable. A plain SRT needs stereo-aware rendering in SBS or top/bottom mode. If text is split or duplicated, check the player's stereo subtitle mode.

### 3D tests

Two ready-made four-second SDR files are in Examples. Loop Half SBS with side-by-side enabled. Check one lens at a time for LEFT or RIGHT and clean text. The Greek sentence is drawn into each view. It tests geometry and does not test the player's SRT renderer. The sequential clip alternates whole 3840 × 2160 frames at 60 fps. It requires compatible display timing and glasses sync. Stop if flicker is uncomfortable. Fine lines can reveal scaling artifacts but cannot establish panel resolution. The clips have no audio.

Use **3D tests** for other layouts or reversed eye order. The generator needs FFmpeg with drawtext, libx264 and libx265 plus Windows Arial. Generated tests stay in dashboard-data/3D-Tests across managed updates.

For real movies, open a completed SDR pair and choose **Create 3D MKV**. Sequential 47.952/48/59.94/60 uses 23.976/24/29.97/30 fps per eye. Match the refresh rate exactly. Try samples first. Repetition preserves original pictures at matching rates. Motion interpolation uses FFmpeg independently on each view. Manual Topaz exports must use the names shown in the dialog and preserve duration. Check depth and motion for mismatches. Sequential MKVs carry alternating frames without HDMI frame-packing signalling. The projector may display them as 2D. Full SBS archiving in Configuration is optional and creates another file from 4K eyes.


**Full movie and 4K remain the defaults.** Extract alongside your previous version. Let the old queue finish and close its dashboard console. Review paths in Configuration before starting new work. Rescan the library to pick up the new labels.

### Automatic 3D playback files

For an existing render from an earlier version, select the completed job with both eyes and choose **Create 3D MKV**. Keep the original movie available for sound. Queue Half SBS to combine the two views without repeating MVC extraction or upscaling.

New MVC renders automatically create a playable HEVC MKV in _CinemaOutput. The individual eyes are silent by design. Full playback files include the original soundtracks, subtitles and chapters. Combined 3D samples include audio for a sync check. Choose Half SBS and SDR first, enable side-by-side mode on the display and check depth, eye order and proportions.

At 4K the default Half SBS stores 1920 × 2160 per eye in a 3840 × 2160 frame. Half top/bottom stores 3840 × 1080 per eye. Full SBS uses 7680 × 2160 and full top/bottom uses 3840 × 4320. For 8K eyes choose a half layout. Verify decoder and display compatibility before processing a full film.

Topaz is optional. For Topaz-first runs, export both native views at 4K with identical settings and unchanged frame rate. For later enhancement, use the retained SDR eyes. After the manual exports, finalise the job to rebuild playback automatically. Experimental HDR adds a separate PQ version during assembly. Disabling automatic assembly leaves silent eyes and skips this conversion. Keep the source MVC for conventional Blu-ray playback.

The default keeps previous versions and SDR eyes. The optional current-file link requires a filesystem with hard links. Check available space before a batch. To include a donor soundtrack, run Add audio first and select the added track option for the render.

### Library labels and soundtracks

Source and output tags are separate. Search for 5.1, Atmos or DTS, or filter by 3D. A filename hint is explicitly marked. MVC detection can use tsMuxeR when FFprobe and MKVToolNix miss the dependent view. MediaInfo CLI is optional. Configure the command-line executable under Advanced executable paths for additional object-audio detection, save and rescan. Do not select the graphical MediaInfo application. FFprobe alone can miss Atmos or DTS:X. A title hint is marked as such. A channel layout describes the reported audio bed, not a count of Atmos objects.

Select two MKV sources, target picture first and audio donor second. Choose **Add audio**, confirm the order and choose one soundtrack by language and codec. Verify both releases use the same cut. Enter a fixed offset if needed. The tool rejects unequal frame rates and runtimes differing by more than two seconds. It cannot detect edits, drift or different logos. Check sync near the start, middle and end. Use MKVToolNix for MVC and HDR targets. The new MKV in _CinemaOutput preserves existing tracks. The original files remain untouched.

Drag across text to copy it. Automatic refresh pauses while a selection is active. Click elsewhere to resume. **Copy details** copies the title, path, source information, audio tracks and output paths.

### 8K

Free processing supports 7680 × 4320 for SDR and experimental SDR-to-HDR renders. Original HDR and Dolby Vision safeguards remain. Topaz-first processing handoff stays at 4K. Check a short sample first, especially for 8K NVENC or paired renders. 8K contains four times the pixels per frame of 4K. Allow extra processing time, GPU memory and storage.

## Subtitle manager

Install in a separate directory after the old queue finishes. Close the previous dashboard console. Review the library and utility paths in Configuration. Full movie remains the default. The dashboard reads prior film manifests from their existing folders.

1. Select the movie row, then **Subtitles** in Movie inspector. You can also click a grey Greek stage on a completed film or an amber stage waiting for translation.
2. Check **Embed into**. Choose the original source or an eligible full-film job. When using two discs, join them first and work from the joined title.
3. Pick the English dialogue track. Forced tracks often contain only signs or foreign dialogue. Use **Extract English SRT** for text or **Convert PGS to SRT** for bitmap subtitles. Text conversion can discard styling. For PGS you need local Tesseract with English data. Set its path under Configuration → Advanced executable paths, usually `C:\Program Files\Tesseract-OCR\tesseract.exe`. No OCR subscription or cloud credentials are used.
4. Choose **Download English SRT**. Review OCR results for spelling, placement, missing words and timing. Blank OCR results are marked [OCR REVIEW]. An unclosed last cue is limited to four seconds or the film end. Translate the dialogue into Greek outside the dashboard while retaining cue numbers, timings and blank lines. Save as UTF-8.
5. If you reopened the manager, use **Use an English SRT you already have** to reload the reference. Choose the translated SRT and press **Validate translation**. With the English reference loaded, the cue count and each start and end time must match. Without a reference, validation checks the Greek characters, format, order and available movie duration. It cannot judge translation quality or dialogue sync.
6. **Set Greek as default** starts unchecked. Leaving it off preserves existing subtitle defaults and adds a selectable Greek track. Ticking it makes Greek the only default subtitle in the new copy. Player language preferences and forced subtitle policies can override container defaults.
7. Press **Embed Greek subtitles** or **Upload and resume**. For an original or completed film this remuxes into a new MKV in _CinemaOutput without encoding the picture or audio. A paused job continues its remaining processing. SDR/HDR pairs produce two files. MVC uses the original 3D container. Allow disk space for the copies.

Each completed file is self-contained. The manager reads back the new stream and verifies language, default flags, cue count and timestamps. The temporary Greek copy in dashboard-data/subtitle-uploads is deleted after successful verification by default. Untick cleanup to keep it. Failed jobs retain the temporary upload for inspection. Downloaded files and the file selected in the browser are never removed. Temporary OCR images are discarded at the end of extraction. Your original movie and its old job history are preserved.

### Other stage actions

Grey means skipped. Hover a stage for the reason. An arrow marks a supported action. Topaz prepares a manual handoff and HDR opens new render settings. 2D samples are video only.

### Join a two-disc edition

Select two compatible MKV sources, click **Join two parts**, check the full paths and use **Swap order** if needed. **Queue join** appends the parts without encoding and saves a new MKV beside part 1. Once the library rescans, select the joined title for mastering. Only select a whole-film SRT timed to that cut.

Use MKVToolNix for Blu-ray tracks and chapters. Basic SDR audio/video MKVs can use FFmpeg if mkvmerge is unavailable. The join checks track layouts, languages, audio and subtitle titles, picture properties, timing and chapter counts. Mismatches and MKVToolNix warnings stop the job. Review the queue log. No automatic track matching, trimming, removal of credits or external SRT stitching is performed. Play across the disc change and check sync, chapters, HDR and 3D on your equipment before archiving.

## Quick preview

In Movie library click **Test 30s** on an SDR title. This queues just that row using Free processing with the current resolution, encoder, cadence and HDR selections. It starts at 10% of the film or five minutes, whichever is earlier, moving back if necessary. For sources of 30 seconds or less, use a shorter custom sample. Wait for the metadata scan before starting.

In Queue click the completed clip’s SDR or HDR play button to open the default Windows MKV player. Set MPC-BE as the default MKV app if desired. Combined 3D previews include sound. The movie inspector also lists the clips. Each run creates new files in _CinemaOutput.

For a specific scene select the movie checkbox and choose Sample. Set the start in HH:MM:SS and the duration in seconds. Multiple samples schedules three separate clips centred near 15%, 50% and 85% of each movie. These positions are time-based. Both modes skip the Greek subtitle checkpoint. Full movie hides the clip controls. Passthrough and legacy Topaz use full movie mode.

## Compare SDR and HDR in v1.1

Install alongside v0.10. Wait for any old queue to finish and close its dashboard console before starting this one. Check your movie folder, scratch path, tool locations and encoder settings. This package has its own config and queue.

1. Select one SDR rip in Movie library. Choose Free processing, native, 4K or 8K, and a 30-second sample. Pick a start time within the film. Choose Full movie explicitly for a complete render.
2. Select both 2D editions. Start with Conservative. Run selected. Under _CinemaOutput compare the SDR and HDR-PQ files on the same display. Inspect skin tones, white shirts, bright windows and shadows. Confirm your player recognises PQ.
3. For a full 2D film both files get original audio and subtitles via MKVToolNix. 2D samples are video only. Allow room for both video encodes and both muxes plus extra space when using scratch on another drive. Post-Topaz takes the SDR member of a pair. The dashboard can still request HDR acknowledgement for the title.

2D uses one FFmpeg graph with two 10-bit HEVC outputs from shared frames. Requires zscale, lutrgb and either libx265 or two concurrent HEVC NVENC sessions. The colour conversion runs on CPU even with NVENC. If the driver rejects concurrent sessions, use x265. MVC applies matching PQ filters to both views during assembly.

Conservative, Balanced and Aggressive map reference white to nominal 250, 400 and 600 nits respectively. A fixed per-channel curve in linear BT.2020 lifts highlights above half of the 100-nit reference scale. It can change saturation. There is no scene analysis, recovered clipped detail, measured mastering metadata or Dolby Vision generation. Untagged video defaults to limited range and BT.709 transfer, with SD matrix and primaries inferred from line count (SMPTE 170M or BT.470BG), otherwise BT.709. Check older transfers visually. Existing detected PQ, HLG and Dolby Vision sources remain protected.

CLI example for a 2D sample

```powershell
python cinema.py run --source "K:\Movies\Film.mkv" --mode free --resolution 4k --encoder nvenc --sample 30 --sample-at 300 --hdr-experiment --hdr-profile conservative --skip-greek
```

## Start in Windows

1. Unzip the package into `C:\Video Editing Utils`. You should have `C:\Video Editing Utils\CinemaMasteringPipeline-v1.1\dashboard.py`.
2. Double-click **`Start-Dashboard.cmd`**, or run:

   ```powershell
   cd "C:\Video Editing Utils\CinemaMasteringPipeline-v1.1"
   python dashboard.py
   ```

3. The web interface opens automatically at **http://127.0.0.1:8766**. If it does not, enter this address manually in your browser.
4. Open **Movie library** to select films; use **Run selected**, or select completed films and use **Prepare Topaz batch**.
5. Keep the **dashboard's Python console running** while its queue executes. Closing the browser tab is fine; killing the Python dashboard process during its own subprocess execution is not recommended.

This binds **localhost only** to avoid exposing potentially destructive job-start actions to the home network. For tablet access, add authenticated reverse-proxy access in a future release; do not casually expose port 8766 without authentication.

## Protect your current running Puss in Boots job

**Do not stop it and do not delete the original MKV, extracted 25 GiB MVC file, or any ongoing `_MasteringWork` folder.** The GUI reads existing v0.4/v0.5 `job.json`, `.manifest.json`, `stereo_eye0.log` and `stereo_eye1.log` files. It **does not attach to or control** jobs already started in PowerShell. It displays the recent frame counter and estimates for those jobs from their logs. These are observational, not a guarantee of how long a job will take.

Only start a new job on a movie when you are certain another one isn't running. **Resume** warns when recent log activity suggests a job may still be active.

## The interface

| Requested capability | v1.1 implementation |
|---|---|
| Flowchart and stage ticks | Green: completed; blue: current; amber: awaiting manual action; grey: skipped/not yet run; red: failed. Stages show actual tools used. |
| Current logs / verbosity | Log panel with Normal, Warnings, Errors, and Verbose frame entries, plus Show/Hide and autoscroll. Handles CLI stdout, FFmpeg and per-eye VSPipe logs. |
| Overall progress / ETA | Uses **real VSPipe frames** for 3D; adds FFmpeg `-progress` measurements for new v1.1 2D encodes. If no trustworthy telemetry exists, displays unknown rather than inventing a percentage. ETA extrapolates current speed and may be inaccurate. |
| Run/resume parts | Resume existing unfinished jobs, rerun a film with a new non-destructive revision, or **run Topaz later from a finished master** without repeating earlier stages. Arbitrary individual-node reruns are **not implemented yet**. |
| Metadata inventory | Scans original files under `K:\Movies` recursively (or configured path); caches FFprobe metadata. Finds old and new job manifests, output variants, 4K/HDR, Dolby Vision *source*, MVC 3D, Topaz completion. |
| Change movie folder | Configuration → Movies folder. |
| Select several films | Checkboxes → Run selected, executed one film at a time. |
| Batch Topaz | Checkbox selection → Prepare Topaz batch, which creates one file-based handoff after another. **Topaz GUI rendering remains manual**. |
| Duplicate-work warnings | Warns for previously completed titles, existing Topaz processing, unfinished jobs and HDR transfer concerns. Reruns get a new revision ID, never replace outputs. |
| Quality settings | Encoder, CPU x265 preset/CRF, NVENC preset/CQ, cadence, sample duration, resolution, source folder, scratch path, cleanup and tool paths. |

### Filenames and labels

Outputs are marked by **immutable provenance**:
- Original pipeline creates `<job-id>.manifest.json` under each movie's `_CinemaOutput`.
- Optional post-Topaz additionally creates `<output-name>.cinema.json` sidecar and a `topazpost-*.manifest.json`.
- Post-Topaz output filenames also contain `__Topaz-Post_`.

A file is marked as a *verified Topaz result* **only when a completed manifest and an actual nonempty output file both exist**, not because its filename happens to contain “Topaz”. HDR/Dolby Vision labels distinguish source metadata and generated **experimental** HDR outputs. A Dolby Vision original is **not** turned into Dolby Vision by changing encoder flags.

## Run options

- **Processing:** `free` (conventional scaling/filtering, **not AI**), `passthrough` (preserves original streams), or legacy `topaz` (pre-enhancement GUI handoff).
- **Quality-first defaults:** CPU x265 `slow`, CRF 16. NVIDIA NVENC P6/CQ16 remains selectable for speed; CRF and CQ values are **not comparable**.
- **Resolution:** native, 4K or 8K. Free MVC renders 4K eyes by default or 8K eyes when selected.
- **Cadence:** auto, progressive, IVTC, deinterlace. DVD cadence may require visually checking a sample.
- **CLI sample length:** `0` for full film, positive seconds for a test sample.
- **Experimental HDR:** available for 2D SDR and MVC SDR with full-film confirmation.
- **Greek checkpoint:** unchecked “Skip Greek checkpoint” pauses for manually translating an English SRT via ChatGPT where needed.

The dashboard does not configure MPC-BE or madVR. Check 3D support on your display.

## Post-master Topaz — no earlier processing repeated

The new `topaz_post.py` adapter works with a **completed free-mode full-film output**, rather than starting the Blu-ray extraction/upscaling again.

1. Select one or more previously processed films with **Topaz not done**.
2. Click **Prepare Topaz batch**. This creates a separate handoff for each selected title. It does **not** create huge duplicate FFV1 inputs—the finished masters remain in place and serve as the Topaz input files.
3. For each film, open its handoff text file shown under the movie's `_CinemaDashboard\Topaz\topazpost-...\TOPAZ_HANDOFF.txt`. Import listed inputs in Topaz. For MVC, apply identical settings to **both eyes**. Export FFV1/MKV to the **exact expected paths** in the handoff, preserving duration, FPS, resolution and, if relevant, HDR transfer.
4. Return to the movie inspector, select the `topaz_post` job, and click **Finalise Topaz**. This checks exported files, encodes new independent outputs and records their provenance. For **2D full films** it additionally remuxes original audio/subtitles/chapters. For 3D it retains independent eye files.
5. The existing original and previous free-mode master are **never overwritten or deleted**. FFV1 Topaz exports are deliberately kept for manual review/cleanup.

### Important quality and colour limitations

- This *fast handoff* starts from your **previously compressed HEVC output**, rather than a lossless pre-enhancement source. That is a quality trade-off in exchange for not repeating any earlier processing. For the best possible result, use the original pipeline's `--mode topaz` to generate lossless inputs instead; it does require decoding again.
- An **HDR10-experiment** master requires explicit acknowledgement before preparing Topaz; output with missing PQ/BT.2020 metadata will be rejected. Even correct metadata **does not guarantee** correct HDR tone/colour preservation. Review in madVR.
- True Dolby Vision input/enhancement is **not supported** in this adapter. Original Dolby Vision remains unchanged in the archive.
- Topaz is **not** programmatically controlled. Batch *preparation* is automated and sequential; batch *AI rendering* is performed in the Topaz GUI. This avoids undocumented automation dependencies.

## Where state lives

```
C:\Video Editing Utils\CinemaMasteringPipeline-v1.1\
  cinema.py                  Existing CLI pipeline, with explicit revision support
  subtitle_manager.py        English extraction, local OCR and embedded track checks
  film_tools.py              Two-part joins and Greek subtitle remuxing
  dashboard.py               Local dashboard server and sequential job worker
  topaz_post.py              Independent Topaz after-a-completed-master adapter
  config.json                Shared CLI + GUI settings (default quality-first)
  Start-Dashboard.cmd        Launches web interface
  ui\                        HTML / JavaScript / CSS
  dashboard-data\            Dashboard queue, cached library metadata, process logs

K:\Movies\Some Movie\
  Some Movie.mkv             Original never overwritten
  _MasteringWork\...         Existing pipeline job and live stereo logs
  _CinemaOutput\...         Finished variants + manifests
  _CinemaDashboard\Topaz\... Optional handoffs, manifests, FFV1 exports
```

All queue items are processed serially. Queue state is stored in `dashboard-data\queue.json` and survives dashboard restart; a job that was `running` during an unexpected restart is marked **interrupted**, not automatically restarted or assumed safely stopped. Inspect the old process and files before manually resuming.

If you update the GUI in a later release, carry `dashboard-data` over if you want to preserve queue history and media-probe cache. Original pipeline manifests stay with each film.

## Troubleshooting

- **Dashboard doesn't open:** run `python dashboard.py` in PowerShell; check that port 8766 is free. Alternatively `python dashboard.py --port 8766` and browse to `http://127.0.0.1:8766`.
- **Movie folder unavailable:** Settings → Movies folder and ensure the `K:` drive is mounted for the Windows user launching Python.
- **No new log lines:** the current stage may be demuxing, MVC indexing, or blocked. Use Verbose mode, file timestamps and Task Manager. The UI flags no eye log updates for ten minutes, which is **only a warning**, not proof of failure.
- **Awaiting Greek SRT:** open the amber stage, validate your Greek SRT and press Upload and resume.
- **Awaiting Topaz:** make sure **all** expected export files exist and have finished writing before clicking Finalise.
- **Queue paused after failure:** inspect its log, fix the issue, then click Resume queue. Failed jobs are not automatically restarted.
- **Current v0.4 job:** it was started in another shell and cannot be forcibly stopped, accelerated, or resumed by this GUI without your intervention. The dashboard only observes its output files.

## Test the code

```powershell
cd "C:\Video Editing Utils\CinemaMasteringPipeline-v1.1"
python -m unittest discover -s tests -v
```

The included tests cover source classification, MVC recovery logic, encoder selection, log-based ETA calculations, non-destructive reruns, output manifests and Topaz post-handoff preparation. **This package has not been run with your actual Windows drivers, full film library or Topaz GUI.** Test the dashboard with a 10-second sample before starting another expensive full conversion.

For the additional synthetic 4K test run `python tests/check_4k_eyes.py` from the application folder. It uses FFmpeg and libx265 with temporary test movies.

### Storage & Performance

In Settings, configure dedicated local folders ending in CinemaScratch. The standard Windows installation automatically uses E:\CinemaScratch and C:\CinemaScratch when both drives are present and there are no saved storage settings. Save settings to override these defaults. Reserves default to 300 and 400 GiB respectively. Existing jobs keep their original paths. Keep the dashboard-data folder with the installation as it holds the ownership records.

New managed jobs use private Jobs subdirectories. Staged picture work prefers the other volume from its input when estimated space permits. Estimates vary with compression. Free space checks every half second stop managed tools near a reserve. Allow additional headroom for other applications and external Topaz exports. Originals, requested permanent checkpoints and _CinemaOutput stay on the movie drive. Publishing, reading originals and some edition assembly still use that drive.

Successful verification and a completed permanent manifest allow automatic cleanup. Keep temporary files overrides it. Failed and cancelled jobs remain by default. A positive expiry applies to failed jobs at the start of a new managed allocation. Discard scratch removes resume data for that job. Clean verified jobs retries pending cleanup after checking the permanent files. Waiting handoffs and active jobs are protected. Unregistered folders are never swept. Previously created shared caches, remux jobs and legacy jobs keep their previous storage rules.
