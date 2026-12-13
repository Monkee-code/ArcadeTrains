"""Writes CONTROLLER-SETUP.md from launcher.json: for every game, what to drive it with and how to set that up.

    .venv\\Scripts\\python make_setup_doc.py [launcher.json] [out.md]

The launcher shows the same text (the game's details and Menu > Controller help), so the two never disagree.
"""
import json
import sys
from pathlib import Path

import mascon

HERE = Path(__file__).resolve().parent


def main(src: Path, out: Path):
    data = json.loads(src.read_text(encoding="utf-8"))
    systems = {s["id"]: s["name"] for s in data["systems"]}
    lines = ["# Controller setup, game by game", "",
             "Made from launcher.json by make_setup_doc.py. The launcher shows the same: a game's details, and "
             "Menu > Controller help for this game.", "",
             "## The controller modes", "",
             "A Densha de Go! Plug & Play with Marc Riera's ddgo-pnp-controller "
             "(https://github.com/MarcRiera/ddgo-pnp-controller) picks its mode from the buttons held while it is "
             "plugged in. Keep holding until it shakes.", "",
             "| Hold | Mode | Seen by Windows as |", "|---|---|---|"]
    ids = {"zuiki": "0F0D:00C1 (a real ZUIKI: 33DD:0001 and up)", "dgoc44u": "0AE4:0003", "generic": "1209:D500",
           "ps1": "1209:D500", "n64": "1209:D500", "saturn": "1209:D500", "dreamcast": "1209:D500"}
    for m in mascon.MODES.values():
        if m.hold:
            lines.append(f"| {m.hold} | {m.name} | {ids.get(m.id, '')} |")
    lines += ["| D, B, C | PlayStation 2 Type 2, Shinkansen, Multi Train Controller | not a joystick: the launcher "
              "can't see them |", "",
              "In the menu: a notch of power is the next game, a notch of brake the one before; emergency puts the "
              "selection back where it was before the handle left neutral. Buttons: see START-HERE.txt.", ""]
    current = None
    for g in data["games"]:
        if g["system"] != current:
            current = g["system"]
            lines += [f"## {systems.get(current, current)}", ""]
        c = g.get("control") or {}
        lines.append(f"### {g['title']} ({g.get('year', '?')})")
        lines.append("")
        modes = c.get("modes") or {}
        if modes:
            best = next(iter(modes))
            lines.append(f"- **Best:** {mascon.MODE_NAMES[best]}, {modes[best]}")
            if len(modes) > 1:
                lines.append("- **Also:** " + "; ".join(f"{mascon.MODE_NAMES[m]}, {h}" for m, h in list(modes.items())[1:]))
        else:
            lines.append("- **Best:** no train controller works here (see below)")
        lines.append(f"- **Handles:** {c.get('handles', '?')}")
        lines.append(f"- **Without a train controller:** {c.get('also', 'keyboard')}")
        if c.get("calibrate"):
            lines.append(f"- **Calibrate:** {c['calibrate']}")
        if g.get("tools"):
            lines.append("- **Its own tools (Menu):** " + ", ".join(f"{t['label']} ({t['file']})" for t in g["tools"]))
        lines.append("- **Set up:**")
        lines += [f"  - {s}" for s in c.get("setup") or []]
        if c.get("unverified"):
            lines.append("- **Not checked:** " + " ".join(c["unverified"]))
        lines.append("- **Sources:** " + ", ".join(c.get("sources") or []))
        lines.append("")
    out.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print(f"{out}: {len(data['games'])} games")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "launcher.json",
         Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "CONTROLLER-SETUP.md")
