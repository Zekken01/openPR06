#!/usr/bin/env python3
"""openPR06: idMultiplayerGame::Reset does not touch the chat history list
before freeing it.

idMultiplayerGame keeps chatHistoryList, a list GUI configured on
guis/mpmain.gui. Going back to the main menu runs
idSessionLocal::ReleaseLevelResources, whose UI_PurgeLevelGuis() frees the
gameplay-scoped GUIs, guis/mpmain.gui among them, while the list still points
at it. Loading a save from the menu then reaches mpGame.Reset() through
idGameLocal::InitFromSaveGame. Reset() began with chatHistoryList->Clear(),
which calls StateChanged() on the freed GUI: a pure virtual call or an access
violation in idListGUILocal::StateChanged.

Clear() frees the list itself (FreeListGUI deletes it without touching the
GUI), so Reset() now goes straight to Clear().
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

    mp = strip_comments(read("src/game/MultiplayerGame.cpp"))

    reset = body(mp, "void idMultiplayerGame::Reset()")
    if reset is None:
        failures.append("MultiplayerGame.cpp has no idMultiplayerGame::Reset")
    else:
        own_clear = re.search(r"(?<![\w>.:])Clear\s*\(\s*\)\s*;", reset)
        if own_clear is None:
            failures.append("idMultiplayerGame::Reset no longer calls Clear()")
        elif "chatHistoryList" in reset[:own_clear.start()]:
            failures.append("idMultiplayerGame::Reset uses chatHistoryList before Clear(); "
                            "its GUI may already be purged")

    clear = body(mp, "void idMultiplayerGame::Clear()")
    if clear is None:
        failures.append("MultiplayerGame.cpp has no idMultiplayerGame::Clear")
    else:
        if not re.search(r"uiManager->FreeListGUI\(\s*chatHistoryList\s*\)", clear):
            failures.append("idMultiplayerGame::Clear does not free chatHistoryList")
        if not re.search(r"chatHistoryList\s*=\s*NULL\s*;", clear):
            failures.append("idMultiplayerGame::Clear does not reset chatHistoryList")

    if failures:
        for failure in failures:
            print(f"FAILED: {failure}")
        return 1
    print("mp_reset_freed_chat_list: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
