#!/usr/bin/env python3
"""
======================================================
  Endfield Essence Checker v2.0
======================================================

Automatically checks if a Weapon Essence is perfect
for any weapon in your database.

WORKFLOW:
  1. Start this script (runs in background)
  2. In-game: open an Essence
  3. Win+Shift+T -> drag over the 3 stats
  4. Overlay shows: weapon name or trash
  5. Click anywhere (or wait AUTO_CLOSE_MS out) -> overlay closes

CLI:
  python essence_checker.py              Start monitor
  python essence_checker.py --test TEXT  Test parsing
  python essence_checker.py --add        Add a weapon
  python essence_checker.py --list       List all weapons
  python essence_checker.py --stats      Show all stat names
"""

import tkinter as tk
import ctypes
import re
import json
import os
import sys

# -- Dependencies -------------------------------------------------

try:
    import pyperclip
except ImportError:
    sys.exit("Missing dependency: pip install pyperclip")

try:
    from pynput import mouse as pynput_mouse
except ImportError:
    sys.exit("Missing dependency: pip install pynput")


# =================================================================
#  ALL STAT NAMES (exactly as shown in-game / on endfieldtools.dev)
# =================================================================

PRIMARY_ATTRIBUTES = [
    "Agility Boost",
    "Strength Boost",
    "Will Boost",
    "Intellect Boost",
    "Main Attribute Boost",
]

SECONDARY_STATS = [
    "Attack Boost",
    "HP Boost",
    "Physical DMG Boost",
    "Heat DMG Boost",
    "Electric DMG Boost",
    "Cryo DMG Boost",
    "Nature DMG Boost",
    "Critical Rate Boost",
    "Arts Intensity Boost",
    "Ultimate Gain Boost",
    "Arts DMG Boost",
    "Treatment Efficiency Boost",
]

SKILL_STATS = [
    "Assault",
    "Suppression",
    "Pursuit",
    "Crusher",
    "Inspiring",
    "Combative",
    "Brutality",
    "Infliction",
    "Medicant",
    "Fracture",
    "Detonate",
    "Twilight",
    "Flow",
    "Efficacy",
]

ALL_STATS = PRIMARY_ATTRIBUTES + SECONDARY_STATS + SKILL_STATS

# Longest first -> prevents partial matches
# e.g. "Treatment Efficiency Boost" before "HP Boost"
ALL_STATS_SORTED = sorted(ALL_STATS, key=len, reverse=True)

PRIMARY_SET   = set(PRIMARY_ATTRIBUTES)
SECONDARY_SET = set(SECONDARY_STATS)
SKILL_SET     = set(SKILL_STATS)


# =================================================================
#  CONFIGURATION
# =================================================================

CLIPBOARD_POLL_MS = 500       # Check clipboard every X ms
OVERLAY_OFFSET_X  = 25        # Popup right of cursor (px)
OVERLAY_OFFSET_Y  = 15        # Popup below cursor (px)
OVERLAY_ALPHA     = 0.93      # Popup transparency (0.0-1.0)
FONT_SIZE         = 12        # Overlay font size
CLOSE_DELAY_MS    = 400       # Delay before click-to-close activates
AUTO_CLOSE_MS     = 6000      # Time to automatically close (6000ms = 6s)
FOLLOW_MOUSE      = True      # Overlay follows cursor
WEAPONS_FILE      = "weapons.json"


# =================================================================
#  OCR CORRECTIONS
#  PowerToys Text Extractor sometimes misreads characters.
#  Add corrections here as needed.
# =================================================================

OCR_FIXES = {
    "lntellect":    "Intellect",     # lowercase L instead of I
    "1ntellect":    "Intellect",     # one instead of I
    "Wlll":         "Will",          # L instead of i
    "Efflcacy":     "Efficacy",      # l instead of i
    "Crit1cal":     "Critical",      # 1 instead of i
    "8oost":        "Boost",         # 8 instead of B
    "Bo0st":        "Boost",         # 0 instead of o
    "Treatrnent":   "Treatment",     # rn instead of m
    "Cornbative":   "Combative",     # rn instead of m
    "Eff1ciency":   "Efficiency",    # 1 instead of i
    "DMC":          "DMG",           # C instead of G
}


# =================================================================
#  WINDOWS: MOUSE POSITION
# =================================================================

class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

def mouse_pos():
    pt = POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


# =================================================================
#  WEAPON DATABASE
# =================================================================

DEFAULT_WEAPONS = {
    "weapons": [
        {
            "name": "Never Rest",
            "primary": "Will Boost",
            "secondary": "Attack Boost",
            "skill": "Flow"
        },
        {
            "name": "Dreams of the Starry Beach",
            "primary": "Intellect Boost",
            "secondary": "Treatment Efficiency Boost",
            "skill": "Infliction"
        },
    ]
}


def load_weapons():
    """Load weapons.json. Creates default template if missing."""
    if not os.path.exists(WEAPONS_FILE):
        save_weapons_file(DEFAULT_WEAPONS)
        print(f"  Created '{WEAPONS_FILE}' with {len(DEFAULT_WEAPONS['weapons'])} example weapons.")
        print(f"  Use --add to add more.\n")

    with open(WEAPONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    weapons = data.get("weapons", [])

    for w in weapons:
        w["_set"] = frozenset([w["primary"], w["secondary"], w["skill"]])

    return weapons


def save_weapons_file(data):
    """Save weapons.json."""
    with open(WEAPONS_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


# =================================================================
#  STAT PARSER
# =================================================================

def parse_stats(text: str) -> tuple[list[str], list[str], list[str], list[str]]:
    """
    Extract Essence stats from OCR text.

    Returns:
        (all_found, primary_list, secondary_list, skill_list)

    Example input (from PowerToys Text Extractor):
        "Essence Stats Intellect Boost +4 Treatment Efficiency Boost +4 Infliction +1"

    Output:
        (["Intellect Boost", "Treatment Efficiency Boost", "Infliction"],
         ["Intellect Boost"], ["Treatment Efficiency Boost"], ["Infliction"])
    """
    cleaned = text

    # 1. Apply OCR corrections
    for wrong, right in OCR_FIXES.items():
        cleaned = re.sub(re.escape(wrong), right, cleaned, flags=re.IGNORECASE)

    # 2. Remove noise
    cleaned = re.sub(r"[○•·°●◦▪▸►]", " ", cleaned)
    cleaned = re.sub(r"\|\s*\+?\d+", " ", cleaned)
    cleaned = re.sub(r"(?<![A-Za-z])\+\d+(?![A-Za-z])", " ", cleaned)
    cleaned = re.sub(r"Essence\s*Stats?", " ", cleaned, flags=re.I)
    cleaned = re.sub(
        r"(?:Flawless|Pure|Crude|Fine|Refined)\s+Essence",
        " ", cleaned, flags=re.I
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()

    # 3. Match stat names (longest first)
    found = []
    search = cleaned.lower()

    for stat in ALL_STATS_SORTED:
        stat_low = stat.lower()
        if stat_low in search:
            found.append(stat)
            search = search.replace(stat_low, "\x00" * len(stat_low), 1)

    # 4. Categorize
    primary   = [s for s in found if s in PRIMARY_SET]
    secondary = [s for s in found if s in SECONDARY_SET]
    skill     = [s for s in found if s in SKILL_SET]

    return found, primary, secondary, skill


# =================================================================
#  WEAPON MATCHER
# =================================================================

def match_weapons(primary: str, secondary: str, skill: str, weapons: list[dict]) -> list[str]:
    """Return list of weapon names whose perfect stats match."""
    stat_set = frozenset([primary, secondary, skill])
    return [w["name"] for w in weapons if stat_set == w["_set"]]


# =================================================================
#  OVERLAY APPLICATION
# =================================================================

class OverlayApp:
    """Clipboard monitor + overlay popup."""

    def __init__(self):
        self.root = tk.Tk()
        self.root.withdraw()

        self.weapons    = load_weapons()
        self.last_clip  = ""
        self.overlay    = None
        self.listener   = None
        self.armed      = False
        self.auto_close_job = None

        try:
            self.last_clip = pyperclip.paste() or ""
        except Exception:
            pass

        self._poll_clipboard()

        print(f"  {len(self.weapons)} weapons loaded from {WEAPONS_FILE}")
        print(f"  Clipboard monitor active (polling every {CLIPBOARD_POLL_MS}ms)")
        print(f"  In-game: press Win+Shift+T and drag over Essence stats")
        print(f"  Stop: Ctrl+C in this terminal")
        print()
        print("-" * 60)
        print(f"  {'DETECTED STATS':<42} {'RESULT':>16}")
        print("-" * 60)

    def run(self):
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            print("\n  Stopped.")

    # -- Clipboard Monitor ------------------------------------

    def _poll_clipboard(self):
        try:
            txt = pyperclip.paste()
            if txt and txt != self.last_clip:
                self.last_clip = txt
                self._process(txt)
        except Exception:
            pass
        self.root.after(CLIPBOARD_POLL_MS, self._poll_clipboard)

    def _process(self, text: str):
        found, primary, secondary, skill = parse_stats(text)

        total = len(primary) + len(secondary) + len(skill)
        if total < 2:
            return

        valid = bool(primary and secondary and skill)

        if valid:
            p, s, k = primary[0], secondary[0], skill[0]
            matches = match_weapons(p, s, k, self.weapons)
        else:
            p = primary[0] if primary else "?"
            s = secondary[0] if secondary else "?"
            k = skill[0] if skill else "?"
            matches = []

        stats_str = f"{p} + {s} + {k}"
        if matches:
            print(f"  {stats_str:<42} \u2705 {', '.join(matches)}")
        elif not valid:
            print(f"  {stats_str:<42} \u26a0\ufe0f  incomplete")
        else:
            print(f"  {stats_str:<42} \u274c trash")

        self._show_overlay(p, s, k, matches, valid)

    # -- Overlay Window ---------------------------------------

    def _show_overlay(self, primary, secondary, skill, matches, valid):
        self._close_overlay()

        is_match = bool(matches)

        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        ov.attributes("-alpha", OVERLAY_ALPHA)
        self.overlay = ov

        if is_match:
            bg, border, accent = "#0a2e1a", "#2ecc71", "#27ae60"
        elif not valid:
            bg, border, accent = "#2e2a0a", "#f39c12", "#e67e22"
        else:
            bg, border, accent = "#2e0a0a", "#e74c3c", "#c0392b"

        outer = tk.Frame(ov, bg=border, padx=2, pady=2)
        outer.pack()
        inner = tk.Frame(outer, bg=bg, padx=18, pady=14)
        inner.pack()

        font_big  = ("Segoe UI", FONT_SIZE, "bold")
        font_stat = ("Segoe UI", FONT_SIZE - 1)
        font_cat  = ("Segoe UI", FONT_SIZE - 3)
        font_hint = ("Segoe UI", 8)

        COL_P = "#e67e22"
        COL_S = "#3498db"
        COL_K = "#9b59b6"

        def stat_row(parent, label, value, color):
            row = tk.Frame(parent, bg=bg)
            row.pack(anchor="w", pady=1)
            tk.Label(
                row, text=label, font=font_cat, bg=bg, fg="#666666",
                width=10, anchor="e"
            ).pack(side="left")
            tk.Label(
                row, text=f"  {value}", font=font_stat, bg=bg, fg=color
            ).pack(side="left")

        stat_row(inner, "Primary", primary, COL_P)
        stat_row(inner, "Secondary", secondary, COL_S)
        stat_row(inner, "Skill", skill, COL_K)

        tk.Frame(inner, bg=accent, height=2).pack(fill="x", pady=(8, 8))

        if is_match:
            for name in matches:
                tk.Label(
                    inner, text=f"\u2705  {name}",
                    font=font_big, bg=bg, fg="#ffffff"
                ).pack(anchor="w", pady=1)
        elif not valid:
            tk.Label(
                inner, text="\u26a0\ufe0f  Stats not fully recognized",
                font=font_big, bg=bg, fg="#ffcc00"
            ).pack(anchor="w")
            tk.Label(
                inner, text="     Try scanning again (larger area)",
                font=font_cat, bg=bg, fg="#999900"
            ).pack(anchor="w")
        else:
            tk.Label(
                inner, text="\u274c  No weapon match \u2192 Trash",
                font=font_big, bg=bg, fg="#ffffff"
            ).pack(anchor="w")

        tk.Label(
            inner, text="click to close",
            font=font_hint, bg=bg, fg="#444444"
        ).pack(anchor="e", pady=(8, 0))

        for w in [ov, outer, inner] + list(inner.winfo_children()):
            w.bind("<Button-1>", lambda e: self._close_overlay())

        self._reposition()
        if FOLLOW_MOUSE:
            self._follow_loop()

        self.armed = False
        self.root.after(CLOSE_DELAY_MS, self._arm)
        
        self.auto_close_job = self.root.after(AUTO_CLOSE_MS, self._close_overlay)
        
        self._start_click_listener()

    def _reposition(self):
        if not self.overlay:
            return
        mx, my = mouse_pos()
        x = mx + OVERLAY_OFFSET_X
        y = my + OVERLAY_OFFSET_Y

        try:
            self.overlay.update_idletasks()
            sw = self.overlay.winfo_screenwidth()
            sh = self.overlay.winfo_screenheight()
            ow = self.overlay.winfo_reqwidth()
            oh = self.overlay.winfo_reqheight()
            if x + ow > sw:
                x = mx - ow - 10
            if y + oh > sh:
                y = my - oh - 10
        except Exception:
            pass

        self.overlay.geometry(f"+{x}+{y}")

    def _follow_loop(self):
        if self.overlay:
            self._reposition()
            self.root.after(16, self._follow_loop)

    def _arm(self):
        self.armed = True

    def _start_click_listener(self):
        if self.listener:
            try:
                self.listener.stop()
            except Exception:
                pass

        def on_click(x, y, button, pressed):
            if pressed and self.armed:
                self.root.after(10, self._close_overlay)
                return False
            return True

        self.listener = pynput_mouse.Listener(on_click=on_click)
        self.listener.daemon = True
        self.listener.start()

    def _close_overlay(self):
        if self.auto_close_job:
            self.root.after_cancel(self.auto_close_job)
            self.auto_close_job = None
            
        self.armed = False
        if self.listener:
            try:
                self.listener.stop()
            except Exception:
                pass
            self.listener = None
        if self.overlay:
            try:
                self.overlay.destroy()
            except Exception:
                pass
            self.overlay = None


# =================================================================
#  CLI: --test
# =================================================================

def cmd_test(text: str):
    """Test stat parsing without overlay."""
    print(f'  Input: "{text}"\n')

    found, primary, secondary, skill = parse_stats(text)

    print(f"  Found:      {found}")
    print(f"  Primary:    {primary or '-'}")
    print(f"  Secondary:  {secondary or '-'}")
    print(f"  Skill:      {skill or '-'}")
    print()

    if primary and secondary and skill:
        weapons = load_weapons()
        matches = match_weapons(primary[0], secondary[0], skill[0], weapons)
        if matches:
            print(f"  \u2705  Perfect for: {', '.join(matches)}")
        else:
            print(f"  \u274c  No weapon match \u2192 Trash")
    else:
        missing = []
        if not primary:   missing.append("Primary")
        if not secondary: missing.append("Secondary")
        if not skill:     missing.append("Skill")
        print(f"  \u26a0\ufe0f   Missing: {', '.join(missing)}")


# =================================================================
#  CLI: --add
# =================================================================

def cmd_add():
    """Interactively add a weapon to the database."""
    print("  Add New Weapon\n")

    name = input("  Weapon name: ").strip()
    if not name:
        print("  Cancelled.")
        return

    def choose(label, options):
        print(f"\n  {label}:")
        for i, opt in enumerate(options, 1):
            print(f"    {i:>2}. {opt}")
        while True:
            try:
                idx = int(input(f"  Choose (1-{len(options)}): ")) - 1
                if 0 <= idx < len(options):
                    return options[idx]
            except ValueError:
                pass
            print("  Invalid input.")

    p = choose("PRIMARY ATTRIBUTE", PRIMARY_ATTRIBUTES)
    s = choose("SECONDARY STAT", SECONDARY_STATS)
    k = choose("SKILL STAT", SKILL_STATS)

    print(f"\n  Weapon:    {name}")
    print(f"  Primary:   {p}")
    print(f"  Secondary: {s}")
    print(f"  Skill:     {k}")

    confirm = input("\n  Save? (y/n): ").strip().lower()
    if confirm not in ("y", "yes"):
        print("  Cancelled.")
        return

    if os.path.exists(WEAPONS_FILE):
        with open(WEAPONS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    else:
        data = {"weapons": []}

    data["weapons"].append({
        "name": name,
        "primary": p,
        "secondary": s,
        "skill": k,
    })

    save_weapons_file(data)
    print(f"\n  Saved '{name}'! ({len(data['weapons'])} weapons total)")


# =================================================================
#  CLI: --list
# =================================================================

def cmd_list():
    """List all weapons in the database."""
    weapons = load_weapons()

    if not weapons:
        print("  No weapons in database.")
        return

    print(f"\n  {'WEAPON':<30} {'PRIMARY':<22} {'SECONDARY':<28} {'SKILL':<14}")
    print("  " + "-" * 94)

    for w in sorted(weapons, key=lambda x: x["name"]):
        print(
            f"  {w['name']:<30} {w['primary']:<22} "
            f"{w['secondary']:<28} {w['skill']:<14}"
        )

    print(f"\n  Total: {len(weapons)} weapons")


# =================================================================
#  CLI: --stats
# =================================================================

def cmd_stats():
    """Show all valid stat names."""
    print("\n  PRIMARY ATTRIBUTES:")
    for s in PRIMARY_ATTRIBUTES:
        print(f"    - {s}")
    print("\n  SECONDARY STATS:")
    for s in SECONDARY_STATS:
        print(f"    - {s}")
    print("\n  SKILL STATS:")
    for s in SKILL_STATS:
        print(f"    - {s}")
    print(f"\n  Total: {len(ALL_STATS)} stats")


# =================================================================
#  MAIN
# =================================================================

def main():
    print("=" * 60)
    print("  Endfield Essence Checker v2.0")
    print("=" * 60)
    print()

    args = sys.argv[1:]

    if not args:
        OverlayApp().run()

    elif args[0] == "--test":
        test_text = (
            " ".join(args[1:])
            if len(args) > 1
            else "Intellect Boost Treatment Efficiency Boost Infliction"
        )
        cmd_test(test_text)

    elif args[0] == "--add":
        cmd_add()

    elif args[0] == "--list":
        cmd_list()

    elif args[0] == "--stats":
        cmd_stats()

    else:
        print("  Usage:")
        print("    python essence_checker.py            Start monitor")
        print("    python essence_checker.py --test     Test stat parsing")
        print("    python essence_checker.py --add      Add a weapon")
        print("    python essence_checker.py --list     List all weapons")
        print("    python essence_checker.py --stats    Show all stat names")


if __name__ == "__main__":
    main()