#!/usr/bin/env python3
"""Check that green-tinted black DXT endpoints load as black and nothing else changes."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def function(source, signature):
    begin = source.index(signature)
    depth = 0
    for end in range(source.index("{", begin), len(source)):
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
            if depth == 0:
                return source[begin:end + 1]
    raise SystemExit(signature + " has no end")


def main():
    compiler = os.environ.get("CXX") or shutil.which("clang++") or shutil.which("g++") or shutil.which("cl")
    if not compiler:
        raise SystemExit("A C++ compiler is required")
    source = (ROOT / "src/imagetools/Image_files.cpp").read_text(encoding="utf-8")
    blacken = function(source, "static void R_DXTBlackenGreenTintedBlack(")
    harness = r'''
#include <cassert>
#include <cstdint>
#include <cstring>
#include <vector>
using byte = unsigned char;
''' + blacken + r'''
struct Texel { int r, g, b, a; bool operator==(const Texel &o) const { return r == o.r && g == o.g && b == o.b && a == o.a; } };
static Texel Colour(int c) { return { (c >> 11) * 255 / 31, ((c >> 5) & 63) * 255 / 63, (c & 31) * 255 / 31, 255 }; }
static void Palette(int c0, int c1, bool fourColours, Texel out[4]) {
    Texel a = Colour(c0), b = Colour(c1);
    out[0] = a; out[1] = b;
    if (fourColours) {
        out[2] = { (2 * a.r + b.r) / 3, (2 * a.g + b.g) / 3, (2 * a.b + b.b) / 3, 255 };
        out[3] = { (a.r + 2 * b.r) / 3, (a.g + 2 * b.g) / 3, (a.b + 2 * b.b) / 3, 255 };
    } else {
        out[2] = { (a.r + b.r) / 2, (a.g + b.g) / 2, (a.b + b.b) / 2, 255 };
        out[3] = { 0, 0, 0, 0 };
    }
}
// decodes a colour block the way the GPU does: DXT1 picks its mode from the
// endpoint order, a DXT5 colour block is always four colours
static void Decode(const byte *block, bool dxt1, Texel out[16]) {
    int c0 = block[0] | block[1] << 8, c1 = block[2] | block[3] << 8;
    uint32_t indices = block[4] | block[5] << 8 | block[6] << 16 | uint32_t(block[7]) << 24;
    Texel palette[4];
    Palette(c0, c1, !dxt1 || c0 > c1, palette);
    for (int i = 0; i < 16; ++i) out[i] = palette[(indices >> (2 * i)) & 3];
}
static void Put(byte *block, int c0, int c1, uint32_t indices) {
    block[0] = byte(c0); block[1] = byte(c0 >> 8); block[2] = byte(c1); block[3] = byte(c1 >> 8);
    for (int i = 0; i < 4; ++i) block[4 + i] = byte(indices >> (8 * i));
}
int main() {
    const int colours[] = { 0x0000, 0x0020, 0x0001, 0x001f, 0x0021, 0x0040, 0x0820, 0x1234, 0xffff };
    const uint32_t patterns[] = { 0u, 0xffffffffu, 0x55555555u, 0xaaaaaaaau, 0xe4e4e4e4u, 0x1b1b1b1bu, 0x9c3a5e71u };
    int changed = 0, flipped = 0;
    for (bool dxt1 : { true, false }) {
        const int blockBytes = dxt1 ? 8 : 16, colourOffset = dxt1 ? 0 : 8;
        std::vector<byte> level;
        std::vector<int> c0s, c1s;
        std::vector<uint32_t> indexSets;
        for (int c0 : colours) for (int c1 : colours) for (uint32_t indices : patterns) {
            std::vector<byte> block(blockBytes);
            for (int i = 0; i < colourOffset; ++i) block[i] = byte(0x11 * (i + 1));	// DXT5 alpha half
            Put(block.data() + colourOffset, c0, c1, indices);
            level.insert(level.end(), block.begin(), block.end());
            c0s.push_back(c0); c1s.push_back(c1); indexSets.push_back(indices);
        }
        const std::vector<byte> original = level;
        level.resize(level.size() + 5, 0xa5);	// a partial block past the end is left alone
        R_DXTBlackenGreenTintedBlack(level.data(), int(original.size()) + 5, dxt1);
        for (int i = 0; i < 5; ++i) assert(level[original.size() + i] == 0xa5);
        for (size_t b = 0; b < c0s.size(); ++b) {
            const byte *before = original.data() + b * blockBytes, *after = level.data() + b * blockBytes;
            for (int i = 0; i < colourOffset; ++i) assert(after[i] == before[i]);
            const int c0 = c0s[b], c1 = c1s[b];
            if (c0 != 0x0020 && c1 != 0x0020) {
                assert(std::memcmp(before, after, blockBytes) == 0);
                continue;
            }
            ++changed;
            // the block keeps its mode and every texel; the green-tinted black is black
            Texel expectedPalette[4], expected[16], got[16];
            Palette(c0 == 0x0020 ? 0 : c0, c1 == 0x0020 ? 0 : c1, !dxt1 || c0 > c1, expectedPalette);
            for (int i = 0; i < 16; ++i) expected[i] = expectedPalette[(indexSets[b] >> (2 * i)) & 3];
            Decode(after + colourOffset, dxt1, got);
            for (int i = 0; i < 16; ++i) assert(got[i] == expected[i]);
            for (int e = 0; e < 2; ++e) assert((after[colourOffset + 2 * e] | after[colourOffset + 2 * e + 1] << 8) != 0x0020);
            flipped += std::memcmp(before + colourOffset + 4, after + colourOffset + 4, 4) != 0;
        }
    }
    assert(changed > 0 && flipped > 0);
    return 0;
}
'''
    (ROOT / ".tmp").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="dxt-green-black-", dir=ROOT / ".tmp") as directory:
        work = Path(directory)
        cpp = work / "blacken.cpp"
        executable = work / ("blacken.exe" if os.name == "nt" else "blacken")
        cpp.write_text(harness, encoding="utf-8")
        if Path(compiler).name.lower() in ("cl", "cl.exe"):
            command = [compiler, "/nologo", "/EHsc", "/std:c++17", str(cpp), "/Fe:" + str(executable)]
        else:
            command = [compiler, "-std=c++17", str(cpp), "-o", str(executable)]
        subprocess.run(command, cwd=work, check=True)
        subprocess.run([str(executable)], cwd=work, check=True)
    print("DXT green-tinted black: passed (DXT1 and DXT5 endpoint pairs keep their mode, texels and alpha)")


if __name__ == "__main__":
    main()
