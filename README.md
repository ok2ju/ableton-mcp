# ableton-mcp

MCP server that lets an MCP client (Claude Code) drive Ableton Live 12.1+ (Lite included) through a stdlib-only Remote Script. It also builds and reads presets for the free [Vital](https://vital.audio/) synth, and has an offline `.mid` writer. Both work with Live closed. With a local [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) server it can also make new audio from a text prompt (see [Generating audio with ACE-Step](#generating-audio-with-ace-step)).

Tested on Live 12.1.10 Lite (embedded Python 3.11.6) and Vital 1.5.5, macOS. Builds in Session View; `arrange_scenes` lays scenes out on the Arrangement and `play_arrangement` plays it.

## How it works

- `remote_script/AbletonMCP/`: Live loads this as a Control Surface. It listens on `127.0.0.1` on a random port. It writes `{port, token}` to `~/.ableton-mcp/connection.json` (mode 0600) and removes the file when Live quits. On each Live timer tick (~100 ms) it handles up to 64 pending JSON-lines requests on Live's main thread. Each change is one undo step. A request that arrives after its deadline is refused, so a timed-out write never lands late.
- `src/ableton_mcp/`: the MCP server (stdio). It reads `connection.json` on every call and never retries a request.
- `src/ableton_mcp/vital.py`: Vital has no remote control, so the Vital tools write `.vital` preset files (plain JSON) to `~/Music/Vital/User/Presets/`, where Vital's browser finds them. If the Vital app is closed, the tool starts it with the new preset. Inside Live, load Vital on a track and pick the preset in its browser. Format notes: `docs/vital-mcp-research.md`.
- `src/ableton_mcp/acestep.py`: a stdlib HTTP client for a local ACE-Step 1.5 server. `generate_audio` sends a prompt, polls until the audio is done and downloads it as a WAV (via a `.part` file) to `~/Music/ableton-mcp/audio/`. See [Generating audio with ACE-Step](#generating-audio-with-ace-step).

## Install

Requires [uv](https://docs.astral.sh/uv/) and Live 12.1 or newer.

```sh
uv sync
uv run ableton-mcp install-script          # copies the script to ~/Music/Ableton/User Library/Remote Scripts/AbletonMCP
# other User Library location: uv run ableton-mcp install-script --user-library "/path/to/User Library"
```

Restart Live. Open Settings → Link, Tempo & MIDI, and pick **AbletonMCP** in a Control Surface slot (leave Input/Output as None). `Log.txt` (`~/Library/Preferences/Ableton/Live 12.x.y/Log.txt`) should then show `AbletonMCP listening on 127.0.0.1:<port> (Python 3.11.x)`.

Re-run `install-script` and restart Live after every change to `remote_script/`.

Register with Claude Code:

```sh
claude mcp add ableton -- uv --directory /path/to/ableton-mcp run ableton-mcp
```

Optional: `analyze_sample` (tempo and key from a sample's audio) needs the `hearing` extra, which installs [librosa](https://librosa.org/doc/latest/install.html) with numpy, scipy, scikit-learn, numba and soundfile. The base install stays `mcp` only.

```sh
uv sync --extra hearing
```

Optional: `generate_audio` needs a local ACE-Step 1.5 server that you install and start yourself. See [Generating audio with ACE-Step](#generating-audio-with-ace-step).

Check the whole setup:

```sh
uv run ableton-mcp doctor    # add --user-library "/path/to/User Library" if you installed elsewhere
```

It checks the Live app version, Live's `Log.txt`, the installed script against the repo, `connection.json`, a read-only `hello` to Live, and the Claude Code registration (`claude mcp get ableton`). Each line is PASS, WARN, FAIL or SKIP, and each FAIL or WARN prints its fix. Exit code 1 means at least one FAIL.

Check the bridge without an MCP client:

```sh
uv run ableton-mcp call hello
uv run ableton-mcp call browse '{"root":"drums","path":[]}'
```

## Tools

`uv run ableton-mcp` runs the stdio server with 43 tools, in this order:

| Tool | What it does | Read-only |
|------|--------------|-----------|
| `live_status` | Live version, edition, features, edition `limits` (`audio_midi_tracks`, `scenes`; `null` = no cap); error if the installed Remote Script is out of date | yes |
| `get_set_overview` | Tempo, tracks, devices, Drum Rack pads (`drum_pads`), clip slots, each track's `mix`, `scenes`, `return_tracks` | yes |
| `create_midi_track` | Add a MIDI track (refused in Lite once 8 audio+MIDI tracks exist) | no |
| `create_audio_track` | Add an audio track, for audio clips (same Lite 8-track check) | no |
| `create_midi_clip` | Empty MIDI clip in a slot (length in beats) | no |
| `delete_track` | Delete a track with its clips and devices; refuses group tracks (destructive, one undo step) | no |
| `delete_clip` | Delete the clip in a slot (destructive, one undo step) | no |
| `create_scene` | Add a scene at an index, or `copy_of` a scene with its clips (copy goes directly below; refused in Lite at 16 scenes) | no |
| `copy_clip` | Copy a clip to an empty slot; an occupied target is refused | no |
| `write_notes` | Replace all notes in a clip (beats; pitches from `drum_pads`; destructive) | no |
| `read_notes` | Clip length and notes, in the shape `write_notes` takes | yes |
| `read_clip` | A clip's markers, loop, looping; for audio also file, gain (raw + dB text), pitch, warping, warp mode and the modes it allows | yes |
| `set_clip` | Trim (start/end markers), loop, and on audio clips gain, pitch, warping and warp mode, by name; `warping` goes in its own call; all-or-nothing, one undo step | no |
| `set_scale` | Set the Set's key (root + scale) and turn on Scale Mode; the melodic generators default to it | no |
| `create_drum_pattern` | Drum beat in a style (rock, house, hip_hop, trap, reggaeton, breakbeat), plus optional Euclidean layers, on a Drum Rack track or to a `.mid` (destructive) | no |
| `create_bassline` | Bassline from scale degrees, one per bar (patterns: quarters, eighths, octaves, offbeat, arpeggio), into a slot or a `.mid` (destructive) | no |
| `create_chord_progression` | Held root-position chords from scale degrees (optional sevenths), into a slot or a `.mid` (destructive) | no |
| `browse_library` | List one level of Live's browser | yes |
| `load_from_library` | Load a browser item onto a track; returns `device_index` of the first added device | no |
| `load_instrument` | Load an instrument by kind (drift, simpler, impulse, drum_rack, ...), optionally a preset by name; refuses non-Lite kinds on Lite | no |
| `read_device` | A device's parameters (name, raw value, min/max, Live's `display` text, switch `items`) and a rack's chains; `device_path` reaches into racks | yes |
| `set_device_parameters` | Set several parameters of one device by name, in one undo step; all-or-nothing | no |
| `list_samples` | Audio files under an absolute folder, recursively (hidden and `.asd` files skipped), sorted by path and capped by `limit` (default 100; scan a subfolder for big libraries), with `total`; each with `duration_s` (PCM WAV, or any format with the `hearing` extra; else null) and filename guesses at `role`, `kind` (loop, one_shot, unknown), `bpm` and `key`; works without Live | yes |
| `analyze_sample` | Tempo (`bpm` with `bpm_half` / `bpm_double`, and `bpm_loop`: the whole-bar tempo for a loop) and key (`key` such as "A minor", `key_confidence`) estimated from an absolute `file_path`'s audio, plus `duration_s`; needs the `hearing` extra; works without Live | yes |
| `create_audio_clip` | Put a library sample (`samples` / `user_library` root + path) or an absolute `file_path` into an empty Session slot of an audio track; reports `warping` and `length_beats` (Live 12.4+) | no |
| `replace_sample` | Swap the sample of a Simpler, by `device_path` or by Drum Rack `pad_note` (destructive, one undo step; Live 12.4+) | no |
| `set_simpler` | A Simpler's playback mode (Classic, One-Shot, Slicing), slicing style, beat division, sensitivity, region count, slicing playback mode, warping and warp mode; optional `reverse` / `crop` (destructive with crop); returns `slice_count` and `slice_times_s`; by `device_path` or `pad_note`, one undo step | no |
| `insert_device` | Add a native Live device (e.g. Limiter, Channel EQ) after the existing ones, or at `index`, without replacing the instrument; `track="main"` is the Main track (Live 12.3+) | no |
| `delete_device` | Remove one device (effect or instrument) by `device_path`, also inside rack chains; `track="main"` is the Main track (destructive, one undo step) | no |
| `set_track_mix` | Set a track's volume (dB), pan (-50..50), mute, solo and sends (dB, by return letter); one undo step | no |
| `set_clip_envelope` | Automate a Session clip's own track `volume` (dB), `pan` (-50..50) or `send A`.. (dB), or with `device_path` a parameter of a device on that track by its `read_device` name (raw min..max, or an item name for a switch), from `points` `[{time, value}]` (beats, rising, inside the clip): ramps in 1/16-note steps (a switch holds each point's item), holds the last value to the clip end; replaces that envelope, `points=[]` clears it; all-or-nothing (destructive, one undo step; Live 12.4+) | no |
| `set_label` | Rename and/or colour a track, a clip (track + slot) or a scene | no |
| `set_tempo` | Set BPM (20-999) | no |
| `play_clip` | Fire a clip | no |
| `fire_scene` | Launch every clip in a scene (not an undo step) | no |
| `stop` | Stop playback | no |
| `arrange_scenes` | Lay scenes end to end on the Arrangement from bar 1 as `sections` `[{scene, bars}]` (bars 1-256, 4/4); each clip repeats to fill its section, an empty slot is silent; returns each section's `start_bar` and `total_bars`. A non-empty Arrangement is refused unless `replace=true`, which deletes its clips first (destructive, one undo step; Live 12.4+) | no |
| `play_arrangement` | Stop all Session clips and play the Arrangement from `from_bar` (default 1, 4/4); not an undo step. Needs `features.arrangement` in `live_status` (Live 12.4+) | no |
| `undo_last` | Undo the last change | no |
| `write_midi_file` | Write a `.mid` to `~/Music/ableton-mcp/midi/` without Live | no |
| `vital_create_preset` | Build a Vital synth preset (controls, modulation routes, saw/square/triangle/sine waves, a silent or white-noise sample) in `~/Music/Vital/User/Presets/` without Live; opens the Vital app with it if the app is closed | no |
| `vital_read_preset` | Controls, routes, wavetable names and sample name of a `.vital` preset, by name or path | yes |
| `generate_audio` | Make a WAV (loop, backing track or song) from a text prompt with your local ACE-Step 1.5 server, in `~/Music/ableton-mcp/audio/`; takes `seconds` (10-600), `bpm`, `key`, `lyrics` (none = instrumental) and `seed`, and returns the `path` for `create_audio_clip` with the `seconds`, `bpm`, `key` and `seed` ACE-Step used; works without Live | no |

If Live or the Remote Script is not reachable, or the script reports an error, the tool returns an `isError` result with the reason.

Tools that delete tracks or clips (`arrange_scenes` with `replace=true` deletes the Arrangement's clips), replace a clip's notes or an envelope (`set_clip_envelope`), or write a generated clip (`create_drum_pattern`, `create_bassline`, `create_chord_progression` replace any clip in the target slot) carry `destructive_hint: true`, so the client can ask before it runs them. Every other write tool carries `destructive_hint: false`.

## Generating audio with ACE-Step

**What it is.** [ACE-Step 1.5](https://github.com/ace-step/ACE-Step-1.5) is an open-source music model that runs on your own computer. It turns a text description (and optional lyrics) into audio: a loop, a backing track or a full song with vocals. It is a separate project with its own install. ableton-mcp does not install, start or stop it. ableton-mcp only talks to its local REST API.

**What it is for.** Use it when Live's library and your own samples do not have the sound you need, for example a chord loop in your Set's key and tempo, a texture, or a song sketch with a sung melody. The new audio becomes a normal WAV file that you can trim, loop, pitch and warp like any sample.

**How it fits in.** `generate_audio` sends the prompt to ACE-Step (`POST /release_task`), polls it every 2 s until the audio is done (`POST /query_result`), and downloads the WAV to `~/Music/ableton-mcp/audio/<name>.wav`. The agent then puts that file on an audio track with `create_audio_clip(file_path=...)`. `generate_audio` itself works with Live closed.

### Set up ACE-Step

1. Install and start the server in its own folder. Follow the [ACE-Step 1.5 README](https://github.com/ace-step/ACE-Step-1.5) for your hardware. The basic commands are:

   ```sh
   git clone https://github.com/ace-step/ACE-Step-1.5 && cd ACE-Step-1.5
   uv sync
   uv run acestep-api    # leave this terminal open
   ```

   The first start downloads the model weights, which takes a while. Later starts are fast.
2. Check that the server answers. Any JSON reply is good. "Connection refused" means it is not up yet.

   ```sh
   curl http://localhost:8001/health
   ```
3. In Claude Code, run `/mcp` and reconnect `ableton` if it was already running.

Each time you want to generate audio, start the server again with `uv run acestep-api` in the ACE-Step folder.

**Settings.** ableton-mcp reads two environment variables on each call. You need neither for the default local setup.

- `ABLETON_MCP_ACESTEP_URL`: the server's base URL. Default `http://localhost:8001`. Only `http` and `https` are accepted.
- `ACESTEP_API_KEY`: only if you set a key on the ACE-Step server. ableton-mcp sends it as `Authorization: Bearer <key>`.

To set them, add `-e` options when you register the server:

```sh
claude mcp add ableton -e ABLETON_MCP_ACESTEP_URL=http://192.168.1.20:8001 -- uv --directory /path/to/ableton-mcp run ableton-mcp
```

### Use it

Ask Claude Code in plain words, for example:

- "Make an 8-bar instrumental deep house loop in A minor at the Set's tempo and put it on a new audio track."
- "Generate a 30-second rock backing track with distorted guitars, no vocals."
- "Make a short pop chorus with a female vocal singing these lyrics: ..."

The agent says that generation takes a while, calls `generate_audio`, then `create_audio_track` and `create_audio_clip`. You can also call it without Claude Code:

```sh
uv run python -c "from ableton_mcp import acestep; print(acestep.generate('house loop', 'deep house loop, warm chords, 909 hats', 15.48, 124, 'A minor'))"
```

Arguments:

| Argument | Meaning |
|---|---|
| `name` | File name: letters, digits, space, `_` or `-`. An existing file is never overwritten, so pick a new name each time. |
| `prompt` | Style and sound, e.g. "dark techno loop, rolling bass, 909 hats". Name genre, instruments and mood. |
| `seconds` | Length, 10 to 600. Default 30. |
| `bpm` | Tempo, 30 to 300. Pass the Set's tempo so the audio fits. Leave it out to let the model choose. |
| `key` | For example "A minor" or "C major". Pass the Set's key. Leave it out to let the model choose. |
| `lyrics` | Leave it out for an instrumental (sends `[Instrumental]`). For vocals, give lyrics with section tags such as `[verse]` and `[chorus]`, and name the voice in the prompt. |
| `seed` | Leave it out for a random result. The result reports the seed used. Pass it again with the same arguments to get the same result. |

The result has `path` (for `create_audio_clip`) and the `seconds`, `bpm`, `key` and `seed` that ACE-Step reports it used.

**Loops that fit the Set.** A loop is clean only when it is a whole number of bars (1 bar = 4 beats in 4/4). Length in seconds = bars × 240 / BPM. The minimum is 10 s, so ask for enough bars:

| BPM | 8 bars | 16 bars |
|---|---|---|
| 120 | 16.0 s | 32.0 s |
| 124 | 15.48 s | 30.97 s |
| 128 | 15.0 s | 30.0 s |
| 140 | 13.71 s | 27.43 s |
| 174 | 11.03 s | 22.07 s |

In Live, check the clip in Clip View: **Warp** on, **Seg. BPM** at your tempo (124.03 for a 15.48 s file at 124 BPM is fine; warping removes the difference) and the loop length in bars. If a hit is late or early, move the start marker with `set_clip`.

**Speed.** A short loop takes seconds to a minute. A long song can take several minutes. `generate_audio` waits up to 10 minutes. After that it stops waiting and saves no file, but ACE-Step keeps working on the task.

### Troubleshooting

| Message or symptom | Fix |
|---|---|
| "ACE-Step is not running at ..." | Start `uv run acestep-api` in the ACE-Step folder, wait for the model to load, and check with `curl .../health`. |
| "ACE-Step needs an API key: set ACESTEP_API_KEY." | The server has a key. Add `-e ACESTEP_API_KEY=...` to `claude mcp add`. |
| "ACE-Step is busy; try again in a minute." | ACE-Step's queue is full. Wait, then try again. |
| "... already exists; pick another name" | Use a new `name`. Files are never overwritten. |
| "ACE-Step did not finish task ..." | The audio took more than 10 minutes. Ask for fewer `seconds`. |
| Vocals in an "instrumental" | Leave vocal words ("singer", "vocal", "rap") out of the prompt and leave `lyrics` out. |

**Licence.** The ACE-Step code is MIT. Read the model card on Hugging Face before you use the output commercially.

Tested 2026-12-14 with ACE-Step 1.5 on an Apple Silicon Mac (M4 Pro) and Live Lite: an 8-bar 124 BPM loop played in time and looped cleanly, the default gave no vocals, and given lyrics were sung.

## Lessons and resources

The server also sends instructions to the agent once per session (`src/ableton_mcp/lessons.py`). They tell it to check Live before changing anything, explain each change in plain words, reuse tracks under Lite's limits, offer `undo_last`, and remind you once to press Cmd+S at the end of a task that changed the Set.

Guided lessons are MCP prompts. In Claude Code, type `/` and pick one. They take no arguments: the lesson asks you instead.

| Command | What you build |
|---------|----------------|
| `/ableton:lesson-first-beat` | A one-bar drum loop: kick, snare, hi-hats, tempo |
| `/ableton:lesson-notes-and-scales` | Hear a scale, compare major and minor, pick a key |
| `/ableton:lesson-chords` | A four-chord progression in your key |
| `/ableton:lesson-bassline` | A bassline that follows the chords |
| `/ableton:lesson-melody` | A short melody over the chords |
| `/ableton:lesson-song-structure` | Song sections as scenes, played in order |
| `/ableton:explain-my-set` | A plain-words tour of your Set; changes nothing |
| `/ableton:make-track-from-samples` | A 2-4 minute arranged track from your own sample folder |

The lessons follow the chapter order of Ableton's [Learning Music](https://learningmusic.ableton.com) and link each chapter for hands-on practice. The site states no licence, so the lesson texts are our own words and only link to it.

### Full track from your samples

`/ableton:make-track-from-samples` (or asking "make a track from my samples") asks for an absolute sample folder and a genre, then:

1. Scans the folder with `list_samples`, and runs `analyze_sample` on loops whose names give no BPM or key. Without the `hearing` extra it passes on the install hint and goes on from the filename guesses.
2. Sets the tempo and key from the main loop with `set_tempo` and `set_scale`.
3. Puts the drum one-shots in one Drum Rack (`load_instrument`, `replace_sample` per pad, `create_drum_pattern`), and each loop on an audio track (`create_audio_track`, `create_audio_clip`). Loops are warped and looped with `set_clip` so their length divides each section. It stays within Lite's 8 tracks and 16 scenes.
4. Builds scenes Intro, Build, Drop, Break and Outro, and varies them with `create_scene` copies, `copy_clip`, `delete_clip` and `set_clip`.
5. Adds a build-up to the Build clips with `set_clip_envelope`: a volume rise, or an Auto Filter cutoff sweep (`insert_device`, `read_device`).
6. Lays out Intro, Build, Drop, Break, Drop, Outro with `arrange_scenes`, sized for 2-4 minutes (minutes = bars x 4 / BPM), and plays it with `play_arrangement`.

It adds no locators. Save with Cmd+S and render with File > Export Audio/Video in Live.

Two read-only resources return the same JSON as their tools. Attach one to a message with `@`:

- `@ableton:live://capabilities`: same as `live_status`.
- `@ableton:live://set/overview`: same as `get_set_overview`.

The `ableton:` prefix is the name the server was registered under (`claude mcp add ableton ...` in Install). Under another name, the commands and mentions use that name instead.

## Limits

- Live Lite allows 8 audio+MIDI tracks. `create_midi_track` and `create_audio_track` check this before they call Live; free a track with `delete_track` or reuse one.
- Live Lite allows 16 scenes. `create_scene` checks this before it calls Live; name and reuse empty scenes with `set_label`.
- Live Lite allows 2 return tracks (A and B). Return and Main track mixing is not supported; `set_track_mix` covers audio, MIDI and group tracks. `insert_device` and `delete_device` are the only tools that take `track="main"`.
- Volume and send levels are in dB. In `get_set_overview`, `null` means -inf (silent). `set_track_mix` takes numbers only; to silence a track, use `mute`.
- Solo is not exclusive: `set_track_mix(solo=true)` does not unsolo other tracks. Unsolo them yourself.
- Colours are 10 names (red, orange, yellow, lime, green, cyan, blue, purple, pink, grey). Live snaps each to the nearest colour in its chooser.
- `live_status` compares the Remote Script's protocol version with the server's. After an upgrade, run `install-script` again and restart Live.
- `read_notes` does not return mute or probability, so a `read_notes` + `write_notes` round trip resets them. Notes that start at or after the clip length never play; `write_notes` reports them as `notes_outside_clip`.
- `drum_pads` comes from the first Drum Rack on the track: top level first, then one level inside other racks (many Lite kits wrap their Drum Rack in an Instrument Rack). Deeper nesting is not searched.
- The LOM cannot save the Set. Press Cmd+S yourself.
- Devices load only through the browser (`load_from_library`, `load_instrument`), so a load replaces the current instrument and is one undo step. `insert_device` adds native Live devices by name without replacing anything; it refuses plug-ins, and Lite lacks some devices (e.g. EQ Eight: use Channel EQ). `live_status` `features` reports `insert_device`, `replace_sample`, `audio_clip`, `arrangement` (gates `arrange_scenes`) and `clip_envelopes` (gates `set_clip_envelope`); those tools refuse before calling Live when theirs is false. `play_arrangement` is not gated.
- `load_instrument` kinds: drift, simpler, impulse, drum_rack, drum_sampler and instrument_rack are in every edition. operator, wavetable, analog and meld (use drift) and sampler (use simpler) are refused on Lite before Live is called. On Standard/Suite they load by browser name; that path is untested.
- `load_instrument` presets: it searches the kind's browser folder and each folder one level below it (drum_rack: the `drums` root), one `browse` call per folder (14 for Drift on Lite). The first name match in browser order wins; the result returns the loaded `path`. Other presets: `browse_library` + `load_from_library`.
- Device parameters are raw values between `min` and `max`, not units. Read `display` (Live's own text) after a set and adjust. `display_value` (Live 12.2+) is not used. A parameter with `enabled: false` is controlled by a macro or locked; `set_device_parameters` refuses it.
- Some Core Library rack presets (e.g. "Basic Analog Bass", "808 Drifter") hide their chains: Live shows only the macros and the LOM reports `chains: []`. Use the macros. Racks with visible chains (e.g. "Ahlimba Kit") can be read inside with `device_path` [0, chain, device].
- A `.mid` from `write_midi_file` holds notes only. Drop it on a track with an instrument, or it plays silent. It never overwrites an existing file; reuse of a name returns an error.
- Vital presets are files: Vital has no remote control, so the agent cannot tweak a sound live or hear it. `vital_create_preset` opens the Vital standalone with the preset only when Vital is closed (a second launch would start a second instance). If Vital is open, or runs inside Live, pick the preset in Vital's preset browser under User. Vital's `--render` crashes on 1.5.5, so there is no offline preview. Presets never overwrite an existing file. Waves are saw, square, triangle and sine only. The sample source plays silence or 1 s of white noise (a loop you may hear as a repeat on long notes); no audio files. 94 common controls are accepted, including the comb and formant filter controls, and unknown names are refused.
- `load_from_library` with an instrument replaces the track's current instrument. `undo_last` restores it.
- Generators are 4/4 only and refuse a Set in another signature. Their `.mid` files are always 4/4 at 120 BPM.
- Scales: Major, Minor, Dorian, Phrygian, Lydian, Mixolydian, Locrian, Harmonic Minor, Melodic Minor, Major Pentatonic, Minor Pentatonic, Minor Blues. Any other name is refused before Live is called. `create_chord_progression` needs a 7-note scale.
- `create_drum_pattern` picks each voice's pad by a keyword in the pad name first (e.g. "Kick", "Snare", "Hihat Closed"), then by its General MIDI note (36 kick, 38 snare, 42 closed hat, 46 open hat, ...) if no other voice claims that pad by name. Kits with odd or empty pad names can leave voices unresolved; the result lists them in `missing_voices`.
- Generators replace the clip in the target slot as one undo step. They never create tracks or load instruments. Melodic clips need an instrument on the track, or they play silent.
- Samples: the server finds a `samples` name by exact file name in Live's Core Library, `~/Music/Ableton/Factory Packs` and the User Library (a full folder walk per call). A name found twice is refused with the paths; pass one as `file_path`. `user_library` paths are joined onto the User Library folder. Only .wav, .aif, .aiff, .flac, .mp3 and .ogg files are taken.
- Clips are made in Session slots; `arrange_scenes` copies them onto the Arrangement. It refuses, before placing anything, a clip whose length does not divide its section (Live cannot trim an Arrangement copy: loop the clip with `set_clip`), an unwarped audio clip (its length is in seconds), and an Arrangement that already has clips unless `replace=true`. Group tracks are skipped. It adds no locators: Live 12.4 placed none when `set_or_delete_cue` ran after setting the song time while stopped. Other Arrangement editing is not supported. `create_audio_clip` leaves warping to Live; `set_clip` then changes markers, loop, gain, pitch, warping and warp mode. Warp markers are not supported.
- `set_clip_envelope` refuses unwarped audio clips and writes Session clip envelopes only (Live has none for Arrangement clips) and only for the clip's own track: its volume, pan, sends and the parameters of its devices. Device parameter values are raw (`read_device` min..max), not units, and a ramp is linear in raw units, so a cutoff sweep may not sound even. Ramps are 1/16-note steps, not smooth curves. Before the first point the envelope holds the control's value at write time. `arrange_scenes` copies keep the envelope: checked 2026-11-10 on Live 12.4.16 Lite, a volume rise and an Auto Filter sweep both play in the Arrangement.
- `analyze_sample` is an estimate. Beat trackers often land on half or double the tempo, so it returns both candidates; the key often comes out as its relative major or minor (A minor vs C major). It reads the whole file, a few seconds each. Without the `hearing` extra it returns the install command instead.
- Live has no API to reverse an audio clip: load the sample into a Simpler and use `set_simpler(reverse=true)`. "Slice to Drum Rack" has no API either: `set_simpler` slices inside one Simpler instead.
- Turning `warping` off converts an audio clip's markers from beats to seconds (4 beats became 2 s at 120 BPM on 12.4.16), so `set_clip` takes `warping` in its own call; `read_clip` it before setting markers.
- `set_clip` `gain` is Live's raw 0..1; Live's dB curve is undocumented, so the result shows Live's own `gain_display` text instead of converting.
- `generate_audio` needs the ACE-Step server running and waits for it (up to 10 minutes) while it makes the audio. It never overwrites a file: pick a new `name`. `lyrics` left out sends `[Instrumental]`. The ACE-Step API documents no instrumental flag; checked 2026-12-14 on ACE-Step 1.5, a deep house loop came out with no vocals. A prompt that asks for a singer can still add vocals.
- If Live shows a modal dialog, calls time out. A timed-out change may still have run: check `get_set_overview` before retrying.

## Manual smoke checklist (real Live)

0. Upgrade only: with the old script still installed, `live_status` returns the `install-script` hint.
1. `install-script`, restart Live, select AbletonMCP. `Log.txt` shows `AbletonMCP listening` and Python 3.11. `doctor` prints no FAIL and exits 0.
2. `call hello` shows your Live version, edition (`variant`) and `protocol_version: 9`.
3. `call browse '{"root":"drums","path":[]}'` lists the drum kits.
4. In Claude Code, ask "make a 1-bar 4/4 drum beat on a new track and play it". You get a new track, a kit, a clip with notes, and sound. Cmd+S still saves.
5. `undo_last` removes only the last tool's change.
6. Lite only: with 8 tracks, asking for another returns the edition-limit error and Live shows no dialog. In Claude Code, "add a bass track" makes the agent delete or reuse a track.
7. `call get_overview` shows `drum_pads` names (e.g. "Kick", "Snare") for a kit track. `call get_notes '{"track":N,"slot":0}'` lists the drum clip's notes.
8. `call delete_track '{"track":N}'` removes the track; one `call undo` restores it with its clip and kit.
9. Quit Live. `get_set_overview` returns the Control Surface hint, and `write_midi_file` still writes a `.mid` that you can drag into Live.
10. A `uv run python -c` loop calls `LiveClient().call("set_scale", ...)` for each of the 12 scales and prints any whose returned `intervals` differ from `theory.SCALES`. It prints nothing; the MIDI editor highlights the last scale.
11. On an 808 Core Kit track, `create_drum_pattern(style="house", bars=2, track=0, slot=1)` returns no `missing_voices` and plays as house. One `undo_last` removes the clip. On an occupied slot, one `undo_last` restores the old clip and its notes.
12. Load a Lite kit with empty pad names (e.g. "Ahlimba Kit"). `create_drum_pattern(style="rock")` resolves kick, snare and closed_hat.
13. In a fresh Claude Code session, "make a hip hop beat, a bassline and chords in A minor" calls `set_scale`, `create_drum_pattern`, `create_bassline` and `create_chord_progression` (no `write_notes`). All three clips play in key.
14. With Live closed, "write me a house beat as a MIDI file" writes a `.mid` in `~/Music/ableton-mcp/midi/` that plays on a kit when dragged in.
15. `call get_overview` (read-only) shows `mix.volume_db` 0.0 and `pan` 0 for a default track, `return_tracks` A/B with their names, and 8 `scenes`. A dB parse error shows here, before any setter runs.
16. `set_track_mix(track=0, volume_db=-6, pan=25, sends={"A": -12})`: Live shows -6.0 dB, 25R and send A at -12 dB. One `undo_last` restores all three.
17. `create_scene(copy_of=0)` adds a copy below scene 0 with the same clips. `fire_scene(scene=1)` plays that row.
18. `set_label` with `color="red"` on a track, a clip and a scene shows red in Live. `copy_clip` into an empty slot plays. Cmd+S still saves.
19. Lite only: with 16 scenes, `create_scene` returns the Lite error and Live shows no dialog.
20. In Claude Code, "turn my loop into a song with intro, verse and chorus" names the scenes, copies or varies the clips, colours them by role and fires the scenes in order.
21. `call get_device '{"track":1,"device_path":[0]}'` on a rack preset (e.g. "Basic Analog Bass") lists its macro parameters and `chains: []` (its chains are hidden). On "Ahlimba Kit", `[0,0,0]` reaches the Drum Rack and `[0,0,1]` the Saturator. No `display` is blank.
22. In Claude Code, "put a Drift on track 5" calls `load_instrument(4, "drift")` and track 5 shows Drift. "load the Deep Bass preset on track 6" loads it with one `load_instrument` call and no `browse_library`.
23. `set_device_parameters` on two Drift parameters: the returned `display` matches Live's UI. One `undo_last` restores both.
24. Lite only: "use Operator for the lead" gets the refusal, and the agent loads Drift instead.
25. `uv run python -c "import asyncio; from ableton_mcp import server; print(asyncio.run(server.mcp.read_resource('live://capabilities')))"` shows your Live version, edition and `limits` (`"audio_midi_tracks": 8` on Lite).
26. In Claude Code, after `/mcp` reconnect: typing `/lesson` lists the six `/ableton:lesson-*` commands, `/ableton:explain-my-set` and `/ableton:make-track-from-samples` are there, and typing `@ableton:` offers both `live://` resources.
27. `/ableton:lesson-first-beat` builds a playing beat step by step, explains the drum roles and tempo, links the Beats chapter, and ends with one Cmd+S reminder and the next lesson's command. `/ableton:explain-my-set` makes no write tool call.
28. In a fresh session with no lesson, "add an open hi-hat on the off-beats" gets a plain-words summary of the change and one save reminder at the end, not one after each tool call.
29. With the Vital app closed, ask Claude Code for "a warm detuned supersaw pad". Vital opens with the new preset, and its values match the tool call. With Vital open, the same request starts no second instance, and the preset is in the browser under User. In Live, Vital loaded with `load_from_library` plays the preset with notes from `create_chord_progression`.
30. With the Vital app closed, ask for "a plucked string from a noise burst". The sample panel shows White Noise on, filter 1 shows a comb style, and C3 and C4 ring at different pitches and decay like a pluck. Then ask for "a vowel 'ah' to 'ee' formant pad": filter 1 shows Formant with AOIE or AIUO, and moving the vowel pad in Vital changes the vowel from where the tool set it.
31. Live 12.4+: `live_status` shows `features.audio_clip`, `insert_device` and `replace_sample` all `true`.
32. Load the Garage Kit. `read_device` on a pad's chain (via `device_path`) shows the pad device's `class_name`: `OriginalSimpler` means `replace_sample(pad_note=...)` works on that kit.
33. `insert_device(track="main", device_name="Limiter")` adds a Limiter on Main. One `undo_last` removes it. On Lite, `device_name="EQ Eight"` returns the native-devices hint. On a track that has an instrument, `device_name="Drift"` is refused ("Device chains cannot have more than one instrument each") and nothing changes.
33a. `delete_device(track="main", device_path=[0])` removes that Limiter; the result lists the devices left. One `undo_last` brings it back. `device_path=[0, 0, 1]` on a rack with visible chains removes device 1 of chain 0.
34. On an audio track, `create_audio_clip(root="samples", path=["Atmos Calm 130 bpm.wav"])` plays in time at the Set's tempo; the result shows `warping` and `length_beats`.
35. On the Garage Kit track, `replace_sample(pad_note=36, root="samples", path=["<a Kick from browse_library samples>"])` changes the kick's sound. One `undo_last` brings the old kick back.
36. `create_audio_track(name="Loops")` adds an audio track named "Loops". One `undo_last` removes it.
37. On that track, `create_audio_clip` with a drum loop from the library, then `set_clip(start_marker=4, end_marker=8, loop_start=4, loop_end=8, looping=true, pitch_coarse=-2, warp_mode="Complex")`: the clip plays bar 2 only, 2 semitones down. `read_clip` shows the same values.
38. Load a Simpler with `load_instrument(kind="simpler")`, `replace_sample` a drum loop into it, then `set_simpler(device_path=[0], playback_mode="Slicing", slicing_style="Beat", slicing_beat_division="1/8")`: `slice_count` > 1. A clip with note 36 plays the first slice, 37 the second.
39. `set_simpler(device_path=[0], reverse=true)` plays the sample backwards. One `undo_last` restores it.
40. Live 12.4 Lite: `live_status` shows `features.arrangement: true`. With a Session clip playing and material in the Arrangement, `play_arrangement(from_bar=3)` stops the Session clip, turns off Back to Arrangement and plays the Arrangement from bar 3. `undo_last` does not undo it.
41. Live 12.4 Lite: with clips in scenes 0 and 1, `arrange_scenes(sections=[{"scene":0,"bars":4},{"scene":1,"bars":8}])` shows 12 bars of clips in Arrangement View, each scene's clips repeated to fill its section. `play_arrangement` plays them. Calling it again returns the `replace=true` hint; with `replace=true` the old layout is replaced. One `undo_last` removes the whole layout.
42. With the `hearing` extra, `analyze_sample(file_path="<a loop whose name says its BPM>")` gives that BPM as `bpm_loop`, or as `bpm`, `bpm_half` or `bpm_double` (no Live needed). Checked 2026-11-10 on Live 12.4 Lite's Core Library `Samples/Loops` (170 files with a BPM in their name): `bpm_loop` matched 158, the beat tracker 83.
43. Live 12.4 Lite: `live_status` shows `features.clip_envelopes: true`. On a 16-beat Session clip, `set_clip_envelope(track=0, slot=0, parameter="volume", points=[{"time":0,"value":-24},{"time":16,"value":0}])` returns `steps: 64`; the clip's Envelopes box shows a stepped volume rise over 4 bars, and it is audible when the clip plays. One `undo_last` removes it.
44. Live 12.4 Lite: on a track with an Auto Filter after its instrument and a 16-beat Build clip in slot 0, `read_device` on the Auto Filter shows the cutoff name and range (`Frequency`). `set_clip_envelope(track=0, slot=0, device_path=[1], parameter="Frequency", points=[{"time":0,"value":<near min>},{"time":16,"value":<max>}])` returns `steps: 64`; the clip's Envelopes box shows the Auto Filter cutoff rising, and the sweep is audible when the clip plays. A misspelled name returns a "did you mean" error. One `undo_last` removes it.
45. Live 12.4 Lite: `/ableton:make-track-from-samples` on your own sample folder gives a 2-4 minute Arrangement with named sections that plays from start to end, then reminds you once of Cmd+S and File > Export Audio/Video.
46. With ACE-Step running and the Set at 124 BPM, `generate_audio(name="house loop", prompt="deep house loop, warm chords, 909 hats", seconds=15.5, bpm=124, key="A minor")` returns a path. `create_audio_clip(file_path=...)` on an audio track plays it in time with the drums, and it has no vocals. With ACE-Step stopped, the same call returns the "not running" error.

## Development

```sh
uv sync --extra hearing
uv run pytest -q
```

Without the extra, the librosa tests skip. CI (`.github/workflows/test.yml`) installs the extra and runs the suite on Python 3.11 (Live's embedded version, librosa 0.11) and 3.13 (librosa 1.0) for every push to `main` and every pull request. Keep `src/` and `remote_script/` working on 3.11.

## License

MIT, see [LICENSE](LICENSE). Some design patterns come from other MIT-licensed Live projects. They were re-implemented here, and no code was copied.
