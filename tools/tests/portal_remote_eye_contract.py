#!/usr/bin/env python3
"""Keep a portal's remote camera at the portal's origin, as retail does.

Retail PREY gives a portal's remote view from idEntity::GetRenderView: the
eye is the cameraTarget's physics origin. hhPortal has no GetRenderView of its
own in either retail game module (the Mac build's symbols list none, and the
Windows gamex86.dll's hhPortal vtable keeps idEntity's slot). The renderer's
clip plane goes through that eye, so an eye pushed forward clips whatever sits
in front of the exit. In game/salvage the Thin Thing's portal runs through a
12-unit slot whose wall is 4 units in front of it: with the eye 4 units
forward the wall lay on the clip plane and flickered in and out of the view.
"""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PORTAL_H = ROOT / "src" / "Prey" / "game_portal.h"
PORTAL_CPP = ROOT / "src" / "Prey" / "game_portal.cpp"
SUBVIEW = ROOT / "src" / "renderer" / "tr_subview.cpp"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> None:
    header = PORTAL_H.read_text(encoding="utf-8")
    source = PORTAL_CPP.read_text(encoding="utf-8")
    subview = SUBVIEW.read_text(encoding="utf-8")

    cls = header[header.index("class hhPortal"):]
    cls = cls[:cls.index("\n};")]
    require(
        "GetRenderView" not in cls,
        "hhPortal must not override GetRenderView: retail's remote eye is the portal origin",
    )
    require(
        "hhPortal::GetRenderView" not in source,
        "hhPortal::GetRenderView must not move the remote eye off the portal origin",
    )
    require(
        "parms->clipPlanes[0].FitThroughPoint( remoteRenderView->vieworg );" in subview,
        "the direct portal clip plane must go through the remote camera, as retail's does",
    )

    print("portal remote eye contract: PASS")


if __name__ == "__main__":
    main()
