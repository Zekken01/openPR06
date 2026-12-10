#!/usr/bin/env python3
"""Keep the stock GUIs' list and edit scroll bars on PREY.exe's art and draw rule."""

import struct
from pathlib import Path

from async_drop_client_contract import function_body

ROOT = Path(__file__).resolve().parents[2]
ART = ROOT / "content" / "basepr" / "pak1" / "guis" / "assets"


def read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="latin-1")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def tga_size(path: Path) -> tuple[int, int]:
    width, height = struct.unpack("<HH", path.read_bytes()[12:16])
    return width, height


def main() -> None:
    # PREY.exe's idListWindow and idEditWindow::InitScroller name these; the
    # Quake 4 names (gfx/guis/scrollbar*) exist in no PREY pack.
    for window in ("ListWindow", "EditWindow"):
        body = function_body(read(f"src/ui/{window}.cpp"), f"void id{window}::InitScroller")
        for name in ("scrollbarv", "scrollbarh", "scrollbar_thumb"):
            require(f'"guis/assets/{name}.tga"' in body, f"id{window}::InitScroller must use guis/assets/{name}.tga")
    for relative in ("src/ui/ListWindow.cpp", "src/ui/EditWindow.cpp", "src/ui/DeviceContext.cpp", "src/renderer/ImageManager.cpp"):
        require("gfx/guis/scrollbar" not in read(relative), f"{relative} still names Quake 4's scroll bar art")

    # The scroller is as wide as its rail image (sizeBias); the stock GUIs put
    # 16 u caps at its ends, so wider art would need fitting in InitScroller.
    for name in ("scrollbarv", "scrollbar_thumb"):
        width, _ = tga_size(ART / f"{name}.tga")
        require(width == 16, f"guis/assets/{name}.tga is {width} texels wide; the scroller expects 16")

    # PREY.exe (idSliderWindow::Draw and DrawBackground) still draws a slider
    # with an empty range when it is at least 50 u tall: a list that fits shows
    # its rail with the thumb filling it.
    slider = read("src/ui/SliderWindow.cpp")
    require("static const float SLIDER_EMPTY_RANGE_MIN_HEIGHT = 50.0f;" in slider, "the empty-range height must be 50 u")
    for signature in ("void idSliderWindow::Draw(", "void idSliderWindow::DrawBackground("):
        body = function_body(slider, signature)
        require("drawRect.h < SLIDER_EMPTY_RANGE_MIN_HEIGHT" in body, f"{signature} must draw a tall slider with an empty range")

    # PREY ships no scrollbarh; it is a known missing retail image, not a warning.
    require('"guis/assets/scrollbarh",' in read("src/renderer/Image_load.cpp"), "guis/assets/scrollbarh must be a known missing retail image")

    print("stock scroll bar contract: PASS")


if __name__ == "__main__":
    main()
