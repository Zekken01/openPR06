#!/usr/bin/env python3
"""openPR06: an entity's s_volume reaches the sound engine as a linear gain.

PREY's maps author s_volume in dB, with 0 meaning the sound shader's own
volume, and PREY's engine took soundShaderParms_t::volume in dB. openPR06's
sound engine keeps a linear gain there instead: idSoundChannel::UpdateVolume
starts from parms.volume as a scale, a shader's volume token is converted from
dB when it is parsed, and the game's hhSoundShaderParmsModifier converts its dB
value with idMath::dBToScale. idGameEdit::ParseSpawnArgsToRefSound still
copied s_volume raw, so a speaker authored at -6 dB carried a gain of -6, was
clamped to silence, and never got a voice. The retail maps set a negative
s_volume on 2,570 entities (Art Bell's radio in Feeding Tower B among them) and
a positive one on 63, which played too loud.

ParseSpawnArgsToRefSound now converts a non-zero s_volume with dBToScale and
leaves 0 as 0, which OverrideParms still reads as "use the shader's volume".
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENTITY = ROOT / "src/game/Entity.cpp"
EMITTER = ROOT / "src/sound/snd_emitter.cpp"
SOUND_H = ROOT / "src/sound/sound.h"


def read(path: Path) -> str:
    return path.read_text(encoding="latin-1").replace("\r\n", "\n")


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


def code_only(body: str) -> str:
    return "\n".join(line.split("//", 1)[0] for line in body.splitlines())


def main() -> int:
    # The engine side this relies on: a linear gain in parms.volume.
    emitter = read(EMITTER)
    if not re.search(r"float\s+volumeScale\s*=\s*parms\.volume\s*;", emitter):
        raise AssertionError("snd_emitter.cpp: UpdateVolume no longer starts from parms.volume as a "
                             "linear scale; revisit the s_volume conversion")
    if not re.search(r"target\.volume\s*=\s*idMath::dBToScale\(\s*parms\.volume\s*\)", read(SOUND_H)):
        raise AssertionError("sound.h: hhSoundShaderParmsModifier no longer converts its dB volume")

    body = code_only(function_body(read(ENTITY), "void idGameEdit::ParseSpawnArgsToRefSound("))
    if re.search(r"parms\.volume\s*=\s*args->GetFloat\(\s*\"s_volume\"\s*\)", body):
        raise AssertionError("ParseSpawnArgsToRefSound: s_volume is copied raw; it is authored in dB")
    read_db = re.search(r"(\w+)\s*=\s*args->GetFloat\(\s*\"s_volume\"\s*\)", body)
    if not read_db:
        raise AssertionError("ParseSpawnArgsToRefSound: s_volume is not read")
    name = re.escape(read_db.group(1))
    if not re.search(rf"parms\.volume\s*=\s*{name}\s*!=\s*0(\.0f?)?\s*\?\s*idMath::dBToScale\(\s*{name}\s*\)\s*:\s*0(\.0f?)?\s*;",
                     body):
        raise AssertionError("ParseSpawnArgsToRefSound: s_volume must become idMath::dBToScale(dB), "
                             "with 0 kept as 0 (the shader's own volume)")

    print("speaker_volume_db_contract: ok")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as error:
        print(f"speaker_volume_db_contract: FAIL: {error}")
        sys.exit(1)
