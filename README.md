# ArcadeTrains

One fullscreen menu for train games, used entirely from a **train controller**: a ZUIKI MasCon first, but also a
Densha de Go! Plug & Play in any of its modes, the PC controllers of the time, or any joystick you teach it. It is the
sister app of ArcadeRacers, ArcadeFlight and ArcadeGuns and is made from ArcadeFlight's launcher. No games, ROMs,
emulators or game pictures are included.

Status: the controllers, the emulators' settings and Steam tracking are tested with simulated devices, not yet with
a real controller.

## Using it

| Controller | Keyboard | Does |
|---|---|---|
| power one notch | Right | next game |
| brake one notch | Left | previous game |
| emergency | | back to where the selection was before the handle left neutral |
| d-pad | arrows | browse |
| A (Y on a Plug & Play) | Enter | start |
| START, B | Esc | Menu / back |
| X or R, L | Page Down, Page Up | next / previous group |
| START + SELECT held, or HOME | hold Esc | end the game (1.5 s) |

A handle left in a notch does nothing more: move it back to neutral and on again for the next step. Buttons and
handles already held when the controller is plugged in (that's how a Plug & Play's mode is chosen) do nothing until
let go. **Menu > Learn your controls** (F2) teaches it any other controller: the start button, then the power and brake
handles (an axis, a hat or a pattern of buttons), the Menu button, the groups, and two buttons that end a game. It is
kept in `controls.json`.

Before a game starts, the launcher says so when the controller plugged in isn't one the game can read, how to switch
a Plug & Play to the right mode, and what works instead. The right half of a game's details says the best controller,
whether it works now, how many handles and what else works; **Menu > Controller help** has the whole setup with its
sources and what nobody has checked. `make_setup_doc.py` writes the same as one document.

## How each kind of game gets the controller

- **Old PC Densha de Go!**: they read the PC controllers (DGOC-44U, DGC-255) after calibration with their own tool,
  which the Menu opens. A ZUIKI goes through DenConv (https://autotraintas.hariko.com/), which wants administrator
  rights: the launcher offers to open it before the game and never closes it.
- **PlayStation (DuckStation)**: its Densha de Go! controller, read straight from a ZUIKI; other controllers' notches
  are sent as DuckStation's notch keys while the game is in front.
- **PlayStation 2 (PCSX2)**: the game's own USB train controller (Type 2, Shinkansen, Ryojou-hen, Train Mascon), read
  straight from a ZUIKI, Generic or DGOC-44U; the Train Mascon's step handle is followed by key presses.
- **Nintendo 64 (RetroArch, Mupen64Plus-Next)**: the launcher sends the train controller's button patterns to port 3 and
  a pad to port 1 through RetroArch's network pad (UDP 55400 and 55402 while that game runs; Windows Firewall
  keeps other PCs out: it adds a blocking rule for RetroArch the first time).
- **Steam games** start through Steam; the launcher follows the game by its folder to know when it runs and ends, and
  closes only what started from that folder after it.
- **Local arcade cabinet** uses an executable in the game copy. Menu lets you choose online or offline,
  one or three driving displays and an optional touch display. Offline is the default at launcher startup.
  A triple layout requires three extended screens, centre primary. Known touch display names and sizes
  belong in the local options. The launcher checks the topology before applying it temporarily.
  The cabinet expects a four-view game window. Windows mirrors its lower left view onto the right screen.
  The game handles the touch surface directly. Physical screen alignment still needs testing.
  Keep connection details, helper files, player cards, saves and profile URLs outside the repository.
- **DisplayMagician shortcuts** remain supported for other configurations.

**CRT filter** (Menu): CRT-Royale through ReShade for DuckStation and PCSX2, RetroArch's own for the Nintendo 64. For the
old PC games it puts ReShade's 32-bit DLL and its settings in the game's own folder, so it is off until
`"settings": {"crt_beside_games": true}` is in `local-games.json` (or `launcher.json`) and `ReShade32.dll` is in
`Emulators/ReShade`. Turning the filter off removes only a matching DLL with the launcher preset and shader paths. Settings and logs stay in place.

Not included, compared with the sister apps: mods, the updater, force feedback, MAME, TeknoParrot. Train games don't
need them.

## launcher.json

| Where | Key | Means |
|---|---|---|
| game | `control` | `modes` (mode: how, best first), `handles`, `also`, `calibrate`, `setup`, `sources`, `unverified` |
| game | `helper` | a program from `helpers` that must run beside it with some controllers (DenConv) |
| game | `tools` | its own programs for the Menu: `[{"label", "file"}]`, from its folder |
| game | `needs` | what it has nothing to do without: `[{"file": "a/*\|b", "what": "routes"}]` |
| game | `plugin` | a file one controller needs in its folder: `{"file", "what", "mode"}` |
| game | `link` | `steam://rungameid/<id>`; not installed: its Steam page opens |
| game | `shortcut`, `magician`, `track` | a DisplayMagician shortcut, its id there, and the folder its game runs from |
| game | `opts` | what its emulator must know, e.g. `{"usb": "shinkansen"}` |
| game | `crt` | `{"dll": "dxgi.dll", "lines": 240, "bits": 32, "beside_game": true}` |
| emulator | `input` | `duckstation`, `pcsx2` or `retroarch`: the writer in `emus.py` |

Where the games are on your PC goes in `local-games.json` beside it: entries with the id of a card add to it (an `exe`
on another drive, for example), others are new cards. Menu > Find installed Steam train games adds the ones it finds
there; `"not_trains": ["<Steam id>"]` keeps one out.

## Source

`trains_launcher.py` is the menu; `mascon.py` knows the controllers and turns them into menu steps (with the numbers of
https://github.com/MarcRiera/ddgo-pnp-controller), `steam.py` reads Steam's libraries and follows games by folder,
`emus.py` writes the emulators' settings, `crt.py` places the CRT filter, `artwork.py` and `screen.py` are the sister
apps'. `simulated.py` holds the simulated controllers of the tests. `build.cmd` builds the exe;
`python -m unittest` runs the tests. MIT licence.
