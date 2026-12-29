# AI Fight Cup · Paid a Bot

**Five AIs, four fights, one champion.** ChatGPT, Gemini, Claude, Grok and Perplexity compete in a single-elimination FightingICE tournament. Each AI picks tactics. A shared controller handles the button presses, and the game waits for both sides.

[Play a free demo](#quick-start) · [Connect the five clients](#3-connect-the-five-clients) · [Run the tournament](#5-run-the-live-tournament) · [Resume a saved cup](#7-pause-resume-or-start-again) · [Original FightingICE project](#original-fightingice-project)

## Quick start

On an Apple Silicon Mac with [Homebrew](https://brew.sh/), run these commands from the **root of your checkout**. For a fresh clone, start with [installation](#1-install-on-your-mac).

```bash
cd FightArena
bash setup.sh
bash cup.sh demo --one-round
```

The demo uses scripted fighters and needs no AI accounts. Setup downloads the official FightingICE 7.1 game and resources. Live matches use your signed-in clients and can consume paid allowances.

**Already installed?** Run `bash FightArena-Resume.sh` inside the [FightArena folder](FightArena/) to see saved tournaments without using any AI quota.

## FightArena Live v2.1

The filmed format is single elimination with **400 HP, one round and a 60-second limit**. A knockout ends the match immediately. At the bell, the fighter with more health wins. A tie means a rematch. The game pauses every **five game seconds** while both AIs pick tactics. An on-screen decision can produce many moves. A slower response costs no fighting time.

Use this guide's `--interval 5` for the filmed format. The bare command defaults to two seconds. A full event can take tens of minutes to record. The viewer stays on the champion at the end. Start OBS before live play if you want the original broadcast. A separate [offline recovery tool](#offline-recording-recovery) can reconstruct compatible logged fights.

[Install](#1-install-on-your-mac) · [Rehearse](#2-check-the-picture-for-free) · [Sign in](#3-connect-the-five-clients) · [Choose models](#4-select-models-and-check-access) · [Film](#5-run-the-live-tournament) · [Results](#6-find-your-results) · [Resume](#7-pause-resume-or-start-again) · [Troubleshooting](#9-troubleshooting) · [Repository](#10-repository-and-credits)

### Pick a starting point

| Your goal | Command inside the installed `FightArena` folder | Strategy requests |
|---|---|---|
| Play a free scripted round | `bash cup.sh demo --one-round` | None |
| Inspect the five configured slots offline | `bash cup.sh lineup --max` | None |
| Check installed clients and requested choices | `bash cup.sh check --max` | None, may contact accounts |
| Try a real prompt with every client | `bash cup.sh test --max --interval 5` | Up to five |
| Run a fresh event with the filmed settings | `caffeinate -i bash cup.sh live --max --interval 5 --intro 6 --name show1` | Five checks plus gameplay |
| See unfinished live events | `bash FightArena-Resume.sh` | None |
| Resume a saved event called `show1` | `caffeinate -i bash FightArena-Resume.sh --resume show1` | Remaining fights, no new test turns |

The longer instructions below use the default event folder `cups/live`. Substitute `show1` wherever a cup name appears if you started the named example. The name identifies a checkpoint. Reusing the name of a finished event displays its champion.

## 1. Install on your Mac

Use a native Apple Silicon Terminal and a local working folder where you can create files. The installation instructions target macOS on Apple silicon. The launcher relies on Unix tools and file locking. Windows and Intel Macs are outside this guide. A Git checkout of the original engine alone will lack the tournament launcher.

Check `git --version`. If macOS prompts for developer tools, finish that installation first. If you already cloned this fork, open its `FightArena` directory and skip the clone command. For a fresh install, run the following from the folder where you want the new checkout.

```bash
git clone --depth 1 https://github.com/oneslapchap/FightingICE.git
cd FightingICE/FightArena
```

```bash
uname -m
brew --version
```

You want `arm64` and a Homebrew version. If Homebrew is missing, use the installation command at [brew.sh](https://brew.sh/), follow its printed next steps, then open a fresh Terminal. If you have Homebrew already, continue.

```bash
bash setup.sh
```

Look for `OK`, `FightArena Live v2.1` and `Ready`. Confirm the directory if needed.

```bash
pwd
bash cup.sh --version
```

If the folder name differs, type `cd ` including the trailing space, drag the folder containing `cup.sh` from Finder onto Terminal and press Return. Run `bash setup.sh` there. For each new Terminal session, return to that same folder.

Setup installs Homebrew Java 21 and Python 3.12, creates `.venv`, installs pyftg, checks the SHA-256 hashes of both [official 7.1 downloads](https://github.com/TeamFightingICE/FightingICE/releases/tag/v7.1), compiles the separate viewer and runs the offline tests. It can reuse verified downloads from a sibling `FightArena-Live-v2` or `FightArena-Realtime-v1.1` folder and several older editions. Otherwise allow about 218 MB of game downloads and space for extraction. Keep your Mac plugged in and its lid open during play.

## 2. Check the picture for free

A full-screen matchup card shows both names, model selections, characters and player sides before each round. It holds for six extra seconds and remains visible through engine startup and the opening decisions. This adds no model requests and takes no time off the 60-second game clock. Demos label both sides as local scripts.

To customize the time, add `--intro 10` to the command that actually plays a match (`demo`, `live` or `fight.sh`). Choose a whole number from 0 to 60. `--intro 0` skips the extra hold and the large card. You can change this between rounds without changing the saved cup. With OBS, put the option on `live`, not the earlier `watch` command.

```bash
bash cup.sh demo --one-round
```

The demo uses scripted controllers and consumes no AI quota. A browser tab opens automatically on macOS. Double-click inside the display for full screen. Press Escape to leave full screen. Expect ZEN and GARNET, full legs, floor space below the fighters, and the status bar below the game. The panel names are tournament slots. **Demo** and **Local script** indicate a rehearsal.

- The main viewer fits a 16:9 rectangle inside the browser. Black space above and below it on a taller Mac display is intentional.
- To try a four-game-second equipment check in a separate cup, run `bash cup.sh demo --name camera --turns 2 --one-round`. For a fresh repeat, change the name to `camera2`.
- To finish the remaining rehearsal matches, run `bash cup.sh demo`. Demo and live progress have separate folders.
- For a free bracket and lineup preview, run the following commands. Manual bracket clicks affect only the preview.

```bash
bash cup.sh lineup --max
open previews/lineup-max/Bracket.html
open previews/lineup-max/Lineup.html
```

## 3. Connect the five clients

Skip the installer if all five programs are already installed and signed in. Otherwise run it once, follow the prompts in Terminal, and finish the browser logins one by one. Review `clients.sh` first if you manage software manually. It uses Homebrew for Codex, Antigravity and Claude Code, and downloads the Grok and Perplexity client installers from their vendor sites for missing commands.

```bash
bash clients.sh
```

| Tournament slot | Client | Sign in again if required | Inspect the account or available choices |
|---|---|---|---|
| ChatGPT | Codex | `codex login`, choose ChatGPT | `codex login status` and `bash cup.sh codex --max` |
| Gemini | Google Antigravity | `agy login`, choose your Google account | `agy login --status` and `agy models` |
| Claude | Claude Code | `claude auth login` | `claude auth status` |
| Grok | Grok Build | `grok login` | Check account and available effort inside Grok Build |
| Perplexity | Perplexity Computer | `perplexity login --account-only` | `perplexity account status` and `perplexity computer models --efforts` |

If a newly installed executable cannot be found, open a fresh Terminal, return to `FightArena` and run the following. The launcher also checks the two user-local bin directories below.

```bash
export PATH="$PATH:$HOME/.local/bin:$HOME/.grok/bin"
for client in codex agy claude grok perplexity
do
  command -v "$client" || echo "Missing $client"
done
```

The launcher uses CLI sign-ins. It clears common API-key environment variables for these clients. Do not put keys, passwords, cookies or tokens in this folder. If a Google tool asks for a Gemini API key, stop and check the folder and `agy login --status`. This build calls `agy` for Gemini. If an earlier API setup is still active, review the client’s provider settings and confirm the intended personal account before starting.

You need usable access to all five CLI features, including non-interactive turns and the selected models. A web chat login alone may be insufficient. Check your plans, terms, available limits, credit balances, cloud routing, and overage and refill settings before filming. Each provider controls billing. The launcher cannot guarantee free usage or reserve quota. It never replaces a failed live entrant with a scripted player.

## 4. Select models and check access

```bash
bash cup.sh check --max
open previews/check-max/Lineup.html
open previews/check-max/Bracket.html
```

`check` inspects client availability, sign-in details, model lists and flags where the clients expose them. It sends zero strategy requests. Fix any named client failure before continuing. For Grok in particular, an actual model turn is needed to confirm access.

`--max` selects the editable `[max]` section of `models.toml`. Without that flag the launcher selects `[standard]`. These are **requested settings**. The flag changes the preset only. It cannot change your subscription or guarantee access to a model. The entries below reproduce the original configuration. Model names, accepted efforts and entitlements can change. Replace unavailable entries before creating a cup.

| Slot | Standard | With `--max` |
|---|---|---|
| ChatGPT | GPT-6.3 Astra, Light | GPT-6.3 Astra, Medium |
| Gemini | Gemini Helium, Low | Gemini Helium, Extra High |
| Claude | Opus 5.6, Medium | Opus 5.6, Max |
| Grok | Grok 4.7, Medium | Grok 4.7, Medium |
| Perplexity | Account default | DeepSeek V4.1 Flash 1214 via Perplexity |

Open `models.toml` with `open -e models.toml` to change a selection before starting. Use the exact IDs and effort levels that your clients accept, save and repeat the check. For Codex, `bash cup.sh codex --max` lists the exposed options. Setting the ChatGPT entry to `effort="best"` requests the highest solo effort recognized by the launcher for that model. The shipped `--max` settings do not turn on Ultra. Preserve the same settings while resuming an existing cup.

Each `cup.sh live` invocation that plays real matches first asks all five clients for one real strategy each. The tournament starts only after all five return valid strategies. You can run `bash cup.sh test --max` for a separate trial, but it uses up to five additional requests and the live run will check again.

### How many requests?

A request here is one launcher call for a plan. Provider quotas and billed usage can count these differently. These are upper bounds for one uninterrupted four-match cup with five successful startup checks, no draws and no retries.

| Update interval | Plans per side per full round | Full event including checks | One play-in finalist including check | Any other finalist including check |
|---|---:|---:|---:|---:|
| `--interval 1` | 60 | 485 | 181 | 121 |
| **`--interval 2` (default)** | **30** | **245** | **91** | **61** |
| `--interval 5` | 12 | 101 | 37 | 25 |
| `--interval 10` | 6 | 53 | 19 | 13 |

Knockouts reduce usage. Ties, retries, restarts and provider-internal calls can increase it. At a five-second interval the plans arrive at 0, 5, 10 and so on through 55 game seconds if needed. That is at most 12 decisions per player for a 60-second round. The number of legal inputs between updates is limited by the game.

If one AI responds in six seconds and its opponent takes 40 seconds, the game waits for the slower answer. No extra attack, bonus turn or time penalty is awarded. A failed client halts play. Previously sent requests may count even when a round never finishes.

## 5. Run the live tournament

Choose **one** route. The examples below use the same default cup named `live`.

### Watch without recording

```bash
caffeinate -i bash cup.sh live --max --interval 5 --intro 6
```

The viewer opens, the five clients are tested, then the four matches run in order. Keep Terminal open and the browser tab visible. The last winner stays on screen. No further command is needed.

### Film the entire live session in OBS

Open the viewer first so you can set up the capture before any AI requests.

```bash
bash cup.sh watch
```

1. In the browser, double-click the arena for full screen. Keep the tab visible. If it did not open, use `open cups/live/Watch.html`.
2. In [OBS Studio](https://obsproject.com/), use a 1920 × 1080 canvas and 30 fps. Add a macOS Screen Capture source for the browser window. Allow screen recording in macOS settings if prompted. Capture only that browser window to keep Terminal, sign-ins and account details private.
3. Reset the source transform, then **Fit to Screen**. If the Mac adds black bars, crop only those bars before fitting. Keep the entire status strip at the bottom. Avoid stretching the game to fill a different aspect ratio.
4. The game is muted. Select your microphone if you want live commentary. Confirm that OBS shows the entire waiting screen and records your voice. You can rehearse this workflow with `bash cup.sh watch --name rehearsal` and `bash cup.sh demo --name rehearsal --one-round --no-window` before opening the live tab.
5. Record a 10-second test while the fighters move. **Stop and play back the saved file.** If the video shows a frozen desktop or nested OBS windows, select the browser window in the capture source properties, check the macOS screen recording permission, then repeat the test. Keep the game visible.
6. Start a new recording in OBS. In Terminal, from the project directory, run the next command and return to the existing browser tab. `--no-window` keeps the same viewer and avoids opening a duplicate.

```bash
caffeinate -i bash cup.sh live --max --interval 5 --intro 6 --no-window
```

**Keep recording through the thinking pauses.** The yellow indicator names the client still answering. The matchup card stays visible until the first game frame arrives. A result card appears between matches, and the champion card stays after the final. Stop OBS yourself. Trim long waits in your editor if desired. FightArena has no backup recording.

Always use the same name for the waiting tab and the play command. If you skip `watch`, leave off `--no-window` to open the viewer automatically. `caffeinate -i` inhibits idle system sleep while the command runs. Keep the lid open, leave the game visible and check your display and recording settings.

### How to cut a clean video

1. Capture the lineup in `previews/check-max/Lineup.html` and the empty bracket in `previews/check-max/Bracket.html`. You can do this after gameplay with the same model configuration.
2. Save the original recording through each result screen. Keep your browser toolbar, files, account data and notifications outside the frame.
3. Insert the bracket before each fight in the order shown below. Hold a bracket for about three seconds. Let viewers read both player names and characters on the matchup card.
4. Cut from the last moving frame of a decision to the first moving frame after the pause. The timer, HP and position should agree across the cut. Keep knockouts and results at normal speed.
5. For an interrupted match, replace that attempt with the full restarted match from the new recording. Check both players start with 400 HP. End with the champion card and completed bracket.

| Immediately before | Graphic to open |
|---|---|
| Play-in | `previews/check-max/Bracket.html` |
| Semifinal 1 | `cups/live/P.html` |
| Semifinal 2 | `cups/live/S1.html` |
| Grand final | `cups/live/S2.html` |
| End card | `cups/live/F.html` |

Use `check-standard` in place of `check-max` if you skipped `--max`. Saved snapshots reflect actual results. Clicking a preview to pick winners by hand is useful for rehearsal only.

### Bracket and rules

| Match | Players | Winner goes to |
|---|---|---|
| 1 · Play-in | Grok vs Perplexity | Semifinal 1 |
| 2 · Semifinal 1 | ChatGPT vs the play-in winner | Grand final |
| 3 · Semifinal 2 | Gemini vs Claude | Grand final |
| 4 · Grand final | Both semifinal winners | Champion |

Each default matchup has **one round** with 400 HP per fighter. A knockout ends it immediately. Higher remaining HP at the 60-second bell wins. Equal HP or a double KO triggers a rematch with the same sides. Three successive draws pause the cup to protect quota. There is no cumulative damage scoring.

Sides are drawn for each matchup. P1 uses ZEN and P2 uses GARNET by default. You can choose a different pair for the whole cup with `--characters LUD NEZ --name alternate`. Available fighters are ZEN, GARNET, LUD and NEZ. Bracket byes and character differences matter, so treat this as an entertainment experiment.


## 6. Find your results

From the same Terminal folder, open the bracket or the event folder.

```bash
open cups/live/Bracket.html
open cups/live
```

Use `cups/demo` for demo progress or `cups/<name>` if you chose a name. The files are updated after a completed round. Refresh a bracket tab to see the latest saved results.

| File inside your cup | What it shows |
|---|---|
| `Watch.html` | Live viewer, latest status or result card. Open it again if you closed the tab. |
| `Scoreboard.html` | Optional separate live scoreboard |
| `Bracket.html` | Standings, selectable model labels and 4K bracket export |
| `P.html`, `S1.html`, `S2.html`, `F.html` | Bracket snapshots made as each winner advances |
| `Results.txt` and `FightStats.csv` | Winners, remaining HP, times, requests, strategies, commands and observed attacks |
| `results.json` | Automatic checkpoint for resuming the cup |
| `Lineup.html` and `Overlay.html` | Live cup model selection and optional overlay graphics |
| `Models.csv` | Live requested settings, any model fields returned by the CLIs, and decision timings |
| `preflight/Models.csv` | Startup model fields and timings, kept separate from competition turns |

The side panels show **selections**. Check the CLI-reported IDs in the bracket or `Models.csv` before naming the backend in your video. Some clients omit the ID or return multiple IDs. When no ID is reported, say “I requested [model] through [client].” Use “DeepSeek via Perplexity” only when supported by the evidence. Perplexity is the entrant operating that CLI.

Local technical details live in `matches/<timestamp>/engine.log` and `decisions.jsonl`. Treat the results and logs as local files, and review them before sharing. They are excluded from Git by default.

## 7. Pause, resume or start again

### Resume the filmed format

Press **Control+C** once in Terminal to stop. Closing the tab alone does not stop the clients. Let the original process finish before you resume. Completed rounds are saved after they finish. An interrupted round restarts from 400 HP with new decisions. Already completed pairings stay in the bracket.

Run the included [FightArena-Resume.sh](FightArena/FightArena-Resume.sh) in the original installed directory. No arguments means read-only status. No client is called. Check the event name and the number of saved matches.

```bash
bash FightArena-Resume.sh
```

For example, `live   3/4 matches saved   next: Grand final` means the two semifinals are safe. Use **one** of these routes.

**Open a fresh viewer and finish the cup** with the saved name.

```bash
caffeinate -i bash FightArena-Resume.sh --resume live
```

**Keep the original OBS source** if the existing viewer is already open. If you closed it, run `open cups/live/Watch.html` first, verify the capture and start recording. Then run the following.

```bash
caffeinate -i bash FightArena-Resume.sh --resume live --no-window --intro 6
```

Replace `live` with your saved cup name. If there is exactly one unfinished live event, `--resume` without a name picks it. With several, specify the name. The helper plays all remaining matches automatically. It uses the original saved preset, interval, characters, round length and model choices. Pass only `--resume [NAME]` and optional `--intro` or `--no-window`. Keep `models.toml` unchanged.

### What changes during recovery

| Behavior | Normal `cup.sh live` | `FightArena-Resume.sh --resume` |
|---|---|---|
| Can create a tournament | Yes | Existing checkpoint only |
| Before playing | Asks all five clients for a test plan | Checks the original five-client test record, then resolves only players who can still advance |
| Claude move timeout | 300 seconds | 600 seconds with a progress message each minute |
| Five-client test turns | Five per launch that plays | None |
| If the round fails again | Stops with completed rounds saved | Stops with completed rounds saved, no automatic retry |
| Formats | Synchronized, continuous or series | Synchronized live cup, single round per matchup |

Only the Claude move timeout increases. The helper never enables paid overages, changes saved logins or awards a win for a timeout. It checks Antigravity usage when Gemini is still in contention and stops on a recognized zero-remaining quota with the stock settings. Client output can change. A successful account check cannot guarantee capacity.

### If the helper stops

- **No saved rounds yet.** If the first startup test failed before `results.json` existed, fix the account and rerun the original `cup.sh live` command.
- **Missing preflight or unsupported format.** Use the exact original `cup.sh live` command, including the original name and flags. This path repeats all five real startup checks. You may change the intro hold or whether to open the viewer.
- **Model selection changed.** Restore the original `models.toml` and client availability. Use a new cup if the old choices are gone. Avoid editing `results.json` by hand.
- **Already running.** Return to the original Terminal. A per-cup lock prevents two processes from playing the same bracket. Do not remove the lock while a process is active.
- **Old installation in Downloads.** A new clone has no access to the old cup. Run from the old v2.1 folder containing `.venv`, `cups` and `matches`. You can invoke this self-contained helper by its path, for example `bash ~/Downloads/FightingICE/FightArena/FightArena-Resume.sh` if that is where the clone lives. Add `--resume live` only after confirming the status.
- **Moving computers.** Stop play first. Back up the entire `cups` and `matches` directories together, plus your matching model configuration, outside Git. Set up a compatible installation, restore the original relative paths without overwriting another event, sign in locally and check status. Avoid copying a virtual environment or login credentials.

### Start a new event

Give each tournament a fresh name of 1–49 letters, digits, underscores or hyphens starting with a letter or digit. Keep it the same for the viewer, the launcher and any future resume. Here is a second season with a new checkpoint.

```bash
bash cup.sh watch --name season2
caffeinate -i bash cup.sh live --max --interval 5 --intro 6 --name season2 --no-window
```

### Optional controls

| Option for `cup.sh` | Effect |
|---|---|
| `--name NAME` | Separate checkpoint. Defaults to `live` or `demo` for play. |
| `--interval N` | Whole game seconds between tactics, from 1 to 60. Default 2. |
| `--turns N` | Sets the time limit in two-second units, from 1 to 30. Keep 30 for a minute. This does not cap moves. |
| `--characters LUD NEZ` | Choose two distinct characters for the cup. Default ZEN and GARNET. |
| `--intro N` | Extra hold before gameplay, 0 to 60 seconds. Default 6. |
| `--one-round` | Stop after one round, including a draw. |
| `--one-fight` | Finish one fight in a series. |
| `--one` | Stop after a completed matchup. |
| `--series` | Two round wins for a fight and two fight wins to advance. More calls and longer filming. |
| `--realtime` | After kickoff the last strategy keeps running while new answers arrive. Busy updates can be skipped. Omit for the filmed format. |
| `--port N` | Require a specific port from 1024 to 65535. Omit for automatic selection. |

Use only one stopping flag at a time. Drop the stopping flag to continue automatically. Run `bash cup.sh --help` for the full parser and `bash FightArena-Resume.sh --help` for the narrower recovery interface.

### Offline recording recovery

[Recover-FightArena.sh](FightArena/Recover-FightArena.sh) is a separate, optional tool if the original OBS video is missing or frozen. It cannot resume live play. It reconstructs a **new rendering** from completed rounds and their original local decision logs. The reconstructed movie uses a separate presentation and generated sound effects. It contains no microphone audio, browser footage or original waiting times. Label a reconstruction accurately.

From the same installation, after finishing a synchronized single-round cup named `live`, run the following.

```bash
brew install ffmpeg
bash Recover-FightArena.sh live
```

The tool needs Java 21, the installed 7.1 engine, FFmpeg and ffprobe, the original `cups/live/results.json`, matching `matches/*/decisions.jsonl` logs and at least 1.3 GB of free temporary space. It runs without sending model prompts. It checks the input, attack and HP history, elapsed frames and outcome against the saved logs. A mismatch stops the export. Look for `AI-Fight-Cup-live-*.mp4` in the working directory. Running without a cup name selects the most recently modified completed live cup. Supplying a name avoids ambiguity.

## 8. How it works

The clients receive structured state such as positions, HP, energy, recent attacks, incoming projectiles and time left. Each supplies a strategy for 14 situations using allowed choices from 27 commands. A shared controller for both fighters reads the game at 60 frames per game second, chooses the applicable response from each player's plan and executes the button sequence when the game permits. A block, dash, throw and attack can all happen under one strategy. “Last input” means a command was sent. The game decides whether it landed.

**A short explanation for viewers**

“Five AIs, four fights, one champion. Lose once and you’re out. Every five game seconds, both AIs pick new tactics while the clock stops. Knock out your opponent or have more health after a minute to win.”

`Broadcast.java` is compiled separately against the locally installed 7.1 game. It extends the in-memory rendering surface from 960 × 640 to 960 × 736, leaving 96 pixels below the original floor line. Character positions and collision rules are unchanged. The browser fits the whole image inside a 16:9 layout. The waiting indicator and controls stay outside the combat area. The game stays muted.

The launcher replaces a single current JPEG during play and removes it when the round finishes. The Java engine's automatic native output is confined to a disposable working directory and cleaned up after ordinary exits, including a handled interruption. A power loss or force quit can leave temporary files. No video encoder is required. The live launcher does not record video. Keep the viewer files together. No web server is required.

The separate `fight.sh` utility is for a single standalone duel. `bash fight.sh local local --turns 2` tries the corrected camera for free, and `bash fight.sh codex gemini --max --preview` checks those selections without requesting moves. A standalone duel uses its own 15-game-second strategy cadence. Use `cup.sh` to choose the tournament interval and run the five-client checks.

To repeat the offline regression tests, run `.venv/bin/python -m unittest -q test_arena test_cup test_resume`. These tests use local fixtures and mocks. A free demo with the installed engine provides a separate end-to-end check of the game and viewer. Real provider access, macOS permissions, and your recording setup need local verification.

### Source map for contributors

| File | Responsibility |
|---|---|
| `setup.sh`, `requirements.txt` | Install the pinned game and Python adapter, compile the camera and run tests |
| `clients.sh`, `models.toml` | Optional sign-in helper and editable lineup presets |
| `cup.sh`, `cup.py` | Tournament flags, bracket, scoring, locking and checkpoints |
| `entrants.py`, `brains.py`, `selection.py` | Provider adapters, model validation and observation prompts |
| `fighter.py`, `tactics.py`, `timing.py` | Frame decisions, legal action vocabulary and subprocess timing |
| `arena.py`, `Broadcast.java`, `broadcast.py` | Game process, camera, current frame and viewer state |
| `model_report.py` and the HTML templates | Requested and reported settings, display and saved bracket |
| `FightArena-Resume.sh` | Self-contained continuation helper for installed v2.1 copies |
| `Recover-FightArena.sh` | Optional offline reconstruction after a completed synchronized cup |
| `test_arena.py`, `test_cup.py`, `test_resume.py` | Offline checks including timeout handling and checkpoint continuity |

A strategy is data. The game adapter validates the reply against allowed fields and moves. It never evaluates model output as Python or shell commands. If you change the prompts or the controller, record that change and use a new cup name. Keep the same state and action vocabulary available to both sides.

## 9. Troubleshooting

| Symptom | Action |
|---|---|
| `cd: no such file or directory` or a flag is unrecognized | Drag the FightArena directory into Terminal after typing `cd `. Check `ls` for `cup.sh` and run `bash cup.sh --version`. It should print `FightArena Live v2.1`. |
| Old port already occupied | Leave `--port` out. The launcher tries 31415, chooses a free local port if needed, and retries an actual bind race. It never kills another process. An explicit `--port 31416` is strict. |
| Game fails to start | Read the exact `engine.log` path printed in Terminal. Rerun `bash setup.sh` if Java, the game files or the viewer build are missing. |
| Missing client or blocked model | Check the named login and client, run `bash cup.sh check --max`, and use an available model in `models.toml`. Use a fresh cup name if you change saved settings. |
| `claude timed out` | The move deadline expired. This alone does not establish a quota issue. Run `claude auth status`, check `/usage` inside Claude Code and try `claude doctor`. If access works, use the resume helper above. |
| Gemini quota or capacity | Run `agy login --status` and `agy usage`. Check the CLI account, model row, weekly and short-window allowance and reset time. The Gemini web app meter alone cannot verify the CLI allowance. The launcher requests `useG1Credits=false` in the Antigravity process. |
| Perplexity stops | Check `perplexity account status` and `perplexity computer models --efforts`. Check Computer access, top-ups and usage. Fix an interactive approval prompt in the CLI before resuming. |
| Quota or invalid response | Check account usage and the error in Terminal. Wait for a reset if necessary, then resume with the same command. A client failure does not award a win. |
| Waiting indicator or frozen clock | Expected during a live plan. The footer names the pending client. On an error check Terminal. Use Control+C to stop the process. |
| Browser stays on standby | Verify the name used with `watch` matches the live command. Open the correct `Watch.html` again. Keep the tab visible and try Chrome if your browser blocks local script updates. Do not disable browser security settings. |
| Feet still cut off in OBS | Check the actual browser tab first. Look for the full floor and the separate strip below it. Reset OBS cropping or old filters, then use Fit to Screen on the new viewer. |
| No saved movie | Only your external recorder creates footage. If using OBS, check its recording folder. |
| `Already completed` or `Different settings` | Add `--name season2` to both the watch and live commands for a fresh cup, or restore the original settings to resume. |

## 10. Repository and credits

The launcher runs the downloaded release. Edits to the Java source at the fork root do not automatically change the installed JAR under `FightArena/FightingICE7.1`. The project keeps the upstream engine tree separate.

### Contributing from the fork

From the repository root, create a branch before changing code. Run the tests after installation. Stage only the files you mean to share. When changing tournament instructions, keep the guide here and [the copy inside FightArena](FightArena/README.md) in sync. For example, to contribute documentation and resume changes, use the following.

```bash
git switch -c improve-resume
cd FightArena
.venv/bin/python -m unittest -q test_arena test_cup test_resume
cd ..
git status --short
git add README.md FightArena/README.md FightArena/FightArena-Resume.sh FightArena/test_resume.py
git diff --cached --check
git diff --cached --stat
git diff --cached
```

After reviewing the staged changes, commit and push to a remote you control. A contributor using a personal fork should ensure `origin` points to that fork.

```bash
git remote -v
git commit -m "Document and test tournament resume"
git push -u origin improve-resume
```

### Privacy and credits

The launcher is in `FightArena/`. The clients receive structured game data and text instructions. The launcher does not submit your OBS recording. Review client settings and provider terms for how each signed-in tool handles requests. It uses the [official FightingICE 7.1 release](https://github.com/TeamFightingICE/FightingICE/releases/tag/v7.1) installed by `setup.sh`. See the [original project documentation](#original-fightingice-project) for the engine. Keep the embedded font notices with the HTML templates.

Keep generated results, cloud account details, logs, recordings, downloaded engines and game resources out of commits. Inspect `git diff --cached --stat` before pushing changes. The [FightingICE competition](https://www.ice.ci.ritsumei.ac.jp/~ftgaic/) credits Dimps and The Rumble Fish 2 for the game graphics. Check any permissions required for your intended use before publishing footage.

---

## Original FightingICE project

<font color="red">For the information on the competition from 2022, please see [this page](https://github.com/TeamFightingICE/FightingICE/tree/master/DareFightingICE).</font>

This repository is a repository for the development of the 2D fighting game FightingICE, which is used in international competitions for fighting game AI performance.<br>

### About FightingICE ###
FightingICE is a 2D fighting game used in the Fighting Game AI Competition (FTGAIC), an international competition that competes for the performance of fighting game AI certified by Computational Intelligence and Games (CIG).

### Quickstart with Docker ###
```sh
docker run -it --rm -v ${PWD}/log:/app/log -p 31415:31415 ghcr.io/teamfightingice/fightingice
```

### How to start development ###
- Clone the project into your local workspace.
- Download resources required for development from [here](https://github.com/TeamFightingICE/FightingICE/releases/download/v6.3/resources-6.3.zip) and extract into the root directory.
- Add all libraries from `lib` into your project. (for LWJGL, please add only one native match with your OS)

### Important contents ###
- data: Directory containing resources used in the game
	- ai: Directory containing AI jar files used in the game (for version 6.0 and later, internal use only)
	- aiData: Directory containing data files required by AI (for version 6.0 and later, internal use only)
	- characters: Directory containing character images and action parameter files
	- graphics: Directory containing graphics such as backgrounds and hadouken
	- sounds: Directory containing background music and sound effects
- lib: Directory containing libraries required for startup
- protos: Directory containing protocal buffer codes
- src: Directory containing source code

### Java libraries in use ###
- lwjgl: Containing libraries related to LWJGL module
	- natives: Containing libraries related to LWJGL module native to many architectures.
		- linux/amd64: for Linux
		- linux/arm64: for Linux with ARM-architecture CPU
		- macos/arm64: for macOS with Apple chip
		- windows/amd64: for Windows
	- lwjgl 3.3.3
	- lwjgl-glfw 3.3.3
	- lwjgl-openal 3.3.3
	- lwjgl-opengl 3.3.3
- failureaccess 1.0.1
- guava 32.1.2-jre
- jakarta.json-api 2.1.2
- javax.annotation-api 1.3.2
- lwjgl_util 2.9.3
- perfmark-api 0.26.0
- protobuf-java 3.24.3
- protobuf-java-util 3.24.3
