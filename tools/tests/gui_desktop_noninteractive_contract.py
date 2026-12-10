#!/usr/bin/env python3
"""openPR06: a GUI that sets desktop::noninteractive stops taking input, as in PREY.

PREY's GUIs lock a one-shot control once it has acted. guis/nodraw_script1.gui
runs its script and then, unless the entity's gui_parm25 is 0, does
`set "desktop::noninteractive" "1"`; eighteen other retail GUIs set or clear
the same variable. PREY's windows have a noninteractive window variable, and
idUserInterfaceLocal::IsInteractive refuses input while the desktop's is set
(PREY.exe 1.4, sub_5633D0). openQ4's windows had no such variable: the set
found nothing, and the Roadhouse washroom's loose tile (rhBathTileGui) turned
at every press where PREY turns it once.

The fix keeps two save records exactly as they were, so saves written before
it still load:

- A GUI script saves the parameters it owns. The set keeps the target it
  parsed as its own parameter; the lock it names is held beside the parameters
  (idGuiScript::desktopLock), is not saved, and Execute sets it.
- A window saves a fixed list of variables and its defined variables. The
  desktop's lock is not a window variable: it lives in the GUI's state under
  desktop_noninteractive, which every save already carries, so a lock also
  survives a save. A desktop that parsed a noninteractive property
  (guis/roadhouse/jukeboxouter.gui) keeps it as the defined variable it was,
  and IsNonInteractive reads that too.

This script checks those pieces in the source.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
UI = ROOT / "src" / "ui"


def read(name: str) -> str:
    return (UI / name).read_text(encoding="utf-8").replace("\r\n", "\n")


def function_body(text: str, signature: str) -> str:
    start = text.find(signature)
    if start < 0:
        raise AssertionError(f"missing function {signature!r}")
    brace = text.find("{", start)
    depth = 0
    for index in range(brace, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return text[brace:index + 1]
    raise AssertionError(f"unterminated function {signature!r}")


def require(body: str, token: str, label: str) -> None:
    if token not in body:
        raise AssertionError(f"missing {label}: {token!r}")


def main() -> int:
    window = read("Window.cpp")
    lock = function_body(window, "idWinVar *idWindow::DesktopNonInteractiveVar()")
    require(lock, "gui->GetDesktop() != this", "the lock belongs to the desktop only")
    require(lock, "SetGuiInfo( gui->GetStateDict(), WINDOW_DESKTOP_NONINTERACTIVE_KEY )",
            "the lock bound to the GUI's state")
    require(lock, "new idWinBool()", "a boolean lock")
    if "AddUpdateVar" in lock or "definedVars" in lock:
        raise AssertionError("the desktop lock must stay out of the window's variable lists")
    if re.search(r'WINDOW_DESKTOP_NONINTERACTIVE_KEY\s*=\s*"desktop_noninteractive"', window) is None:
        raise AssertionError("the lock's state key must be desktop_noninteractive")

    query = function_body(window, "bool idWindow::IsNonInteractive()")
    require(query, 'FindDefinedVarByNameNoCreate( "noninteractive" )', "a parsed noninteractive property")
    require(query, "GetBool( WINDOW_DESKTOP_NONINTERACTIVE_KEY )", "the lock read from the GUI's state")

    for record in ("void idWindow::WriteToSaveGame( idFile *savefile )",
                   "void idWindow::ReadFromSaveGame( idFile *savefile )"):
        if "desktopNonInteractive" in function_body(window, record):
            raise AssertionError(f"{record} must not carry the desktop lock")

    cleanup = function_body(window, "void idWindow::CleanUp()")
    if cleanup.find("delete desktopNonInteractive;") < 0 or not \
            cleanup.find("delete desktopNonInteractive;") < cleanup.rfind("CommonInit();"):
        raise AssertionError("CleanUp must free the desktop lock before CommonInit clears it")
    require(function_body(window, "void idWindow::CommonInit()"), "desktopNonInteractive = NULL;",
            "the lock cleared by CommonInit")

    gui = read("UserInterface.cpp")
    interactive = function_body(gui, "bool idUserInterfaceLocal::IsInteractive() const")
    check = interactive.find("desktop->IsNonInteractive()")
    if check < 0 or not check < interactive.find("return interactive;"):
        raise AssertionError("IsInteractive must refuse input while the desktop is locked")

    script = read("GuiScript.cpp")
    header = read("GuiScript.h")
    resolve = function_body(script, "static idWinVar *GuiScript_DesktopNonInteractive(")
    require(resolve, 'idStr::Icmp( target, "noninteractive" )', "the noninteractive target")
    require(resolve, "desktop->DesktopNonInteractiveVar()", "the desktop's lock")

    fixup = function_body(script, "void idGuiScript::FixupParms(idWindow *win)")
    if re.search(r"if \( dest == NULL && handler == &Script_Set \) \{\s*"
                 r"desktopLock = GuiScript_DesktopNonInteractive\( win, str->c_str\(\) \);\s*\}", fixup) is None:
        raise AssertionError("FixupParms must hold the lock a set names beside its parameters")
    if re.search(r"parms\[0\]\.var\s*=\s*GuiScript_DesktopNonInteractive", fixup) or \
            re.search(r"dest\s*=\s*GuiScript_DesktopNonInteractive", fixup):
        raise AssertionError("the set's parsed target must stay its own parameter, or older saves shift")

    for record in ("void idGuiScript::WriteToSaveGame(", "void idGuiScript::ReadFromSaveGame("):
        if "desktopLock" in function_body(script, record):
            raise AssertionError(f"{record} must not carry the desktop lock")

    execute = function_body(header, "void Execute(idWindow *win)")
    lock_call = execute.find("ExecuteDesktopLock( win );")
    if lock_call < 0 or not lock_call < execute.find("handler(win, &parms);"):
        raise AssertionError("Execute must set the desktop lock in place of the set handler")
    require(function_body(script, "void idGuiScript::ExecuteDesktopLock( idWindow *win )"),
            "desktopLock->Set( parms[1].var->c_str() );", "the lock set to the script's value")
    require(function_body(script, "idGuiScript::idGuiScript()"), "desktopLock = NULL;",
            "a script without a lock")

    print("gui_desktop_noninteractive_contract: ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"gui_desktop_noninteractive_contract: FAIL: {error}")
        sys.exit(1)
