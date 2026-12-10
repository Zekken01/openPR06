#!/usr/bin/env python3
"""openPR06: the classic GUIs pick their cursor as retail PREY.exe 1.4 does.

PREY loads three cursors (guis/assets/guicursor_*.tga): the arrow (0), the
hand (1) and the organic menu cursor (2). Two rules in idWindow decide which
one shows:

- On each event a desktop window sets the cursor for its background. Retail
  sets the menu cursor only on a menu GUI (`menugui 1`, WIN_MENUGUI) and the
  arrow on any other GUI. openPR06 set the menu cursor everywhere, so world
  GUIs showed the menu cursor where retail showed the arrow.
- SetupFromState gives the hand, and WIN_CANFOCUS, to a window that acts on a press
  (onAction) or on a release (onActionRelease). openPR06 checked only
  onAction, so 37 stock buttons that have only onActionRelease (the message
  box's, the multiplayer menu's, the shuttle console's and some of the stock
  menus') could not take focus, and the shuttle console's showed the arrow.

The window under the pointer then sets its own cursor (RouteMouseCoords),
which this check also pins, with the three cursor images' slots. A menu is
back on the menu cursor before each frame is drawn, since the session sends
it an empty event every frame, so the retained menus draw the menu cursor
everywhere, as the stock menus' box: top-left corner on the pointer, 32
texels at the caller's unit (UI_DrawStockMenuCursor).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")


def strip_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.S)
    return re.sub(r"//[^\n]*", "", source)


def body(source: str, signature: str) -> str | None:
    start = source.find(signature)
    if start < 0:
        return None
    open_brace = source.find("{", start)
    depth = 0
    for i in range(open_brace, len(source)):
        if source[i] == "{":
            depth += 1
        elif source[i] == "}":
            depth -= 1
            if depth == 0:
                return source[open_brace:i + 1]
    return None


def main() -> int:
    failures = []

    window = strip_comments(read("src/ui/Window.cpp"))
    dc = strip_comments(read("src/ui/DeviceContext.cpp"))
    dc_header = strip_comments(read("src/ui/DeviceContext.h"))

    order = re.search(r"CURSOR_ARROW\s*,\s*CURSOR_HAND\s*,\s*CURSOR_MENU\s*,\s*CURSOR_COUNT", dc_header)
    if order is None:
        failures.append("idDeviceContext's cursors are no longer arrow 0, hand 1, menu 2")
    for slot, name in (("CURSOR_ARROW", "arrow"), ("CURSOR_HAND", "hand"), ("CURSOR_MENU", "menu")):
        if not re.search(rf'cursorImages\[\s*{slot}\s*\]\s*=\s*declManager->FindMaterial\(\s*"guis/assets/guicursor_{name}\.tga"', dc):
            failures.append(f"cursorImages[{slot}] is not guis/assets/guicursor_{name}.tga")

    handle = body(window, "const char *idWindow::HandleEvent(")
    if handle is None:
        failures.append("Window.cpp has no idWindow::HandleEvent")
    else:
        desktop = re.search(r"if\s*\(\s*flags\s*&\s*WIN_DESKTOP\s*\)\s*\{(.*?)\n\t\}", handle, flags=re.S)
        sets = re.findall(r"dc->SetCursor\(([^;]*)\);", desktop.group(1)) if desktop else []
        if not sets:
            failures.append("idWindow::HandleEvent's desktop branch no longer sets the cursor")
        else:
            arg = re.sub(r"\s+", "", sets[0])
            menu_first = "(flags&WIN_MENUGUI)?idDeviceContext::CURSOR_MENU:idDeviceContext::CURSOR_ARROW"
            if arg not in (menu_first, "(" + menu_first + ")"):
                failures.append("the desktop sets " + sets[0].strip()
                                + "; retail sets the menu cursor only on a menugui GUI and the arrow otherwise")

    setup = body(window, "void idWindow::SetupFromState(")
    if setup is None:
        failures.append("Window.cpp has no idWindow::SetupFromState")
    else:
        hand = re.search(r"if\s*\(([^{]*)\)\s*\{[^}]*cursor\s*=\s*idDeviceContext::CURSOR_HAND\s*;[^}]*flags\s*\|=\s*WIN_CANFOCUS\s*;", setup)
        if hand is None:
            failures.append("idWindow::SetupFromState no longer gives the hand and WIN_CANFOCUS to action windows")
        else:
            cond = hand.group(1)
            if not re.search(r"scripts\[\s*ON_ACTION\s*\]", cond) or not re.search(r"scripts\[\s*ON_ACTIONRELEASE\s*\]", cond):
                failures.append("idWindow::SetupFromState gives the hand on '" + cond.strip()
                                + "'; retail gives it on onAction or onActionRelease")

    route = body(window, "const char *idWindow::RouteMouseCoords(")
    if route is None:
        failures.append("Window.cpp has no idWindow::RouteMouseCoords")
    elif not re.search(r"dc->SetCursor\(\s*child->cursor\s*\)", route):
        failures.append("idWindow::RouteMouseCoords no longer shows the hovered window's cursor")

    retained = strip_comments(read("src/ui/UserInterfaceRetained.cpp"))
    draw = body(retained, "void idUserInterfaceRetained::DrawCursor(")
    if draw is None or "UI_DrawStockMenuCursor(" not in draw or "UI_DrawPointerCursor(" in draw:
        failures.append("the retained menus no longer draw the stock menu cursor (UI_DrawStockMenuCursor)")
    pointer = strip_comments(read("src/ui/PointerCursor.cpp"))
    stock = body(pointer, "void UI_DrawStockMenuCursor(")
    if stock is None:
        failures.append("PointerCursor.cpp has no UI_DrawStockMenuCursor")
    else:
        if 'FindMaterial( "guis/assets/guicursor_menu.tga" )' not in stock:
            failures.append("UI_DrawStockMenuCursor no longer draws guis/assets/guicursor_menu.tga")
        if not re.search(r"DrawStretchPic\(\s*x\*sx,\s*y\*sy,\s*32\*unit\*sx,\s*32\*unit\*sy,", stock):
            failures.append("UI_DrawStockMenuCursor no longer puts a 32-texel box's top-left corner on the pointer")

    if failures:
        for failure in failures:
            print(f"FAILED: {failure}")
        return 1
    print("gui_cursor_retail: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
