#!/usr/bin/env python3
"""Build the d3weapons mod for openPR06 (Prey 2006) from your own Doom 3 install.

The mod's defs and scripts live in content/. They name Doom 3 assets with
placeholders such as @snd:player_pistol_fire@ or @model:viewmodel_pistol@.
This script resolves each placeholder against the Doom 3 pk4s, follows every
dependency (model decl -> md5 files -> materials -> images, sound shaders ->
sound files, particles -> materials, guis -> materials and fonts ...), renames anything whose name or path
Prey already uses, and writes two pk4s plus the game module into the mod folder.

Nothing from Doom 3 is stored in this project: it is read from the Doom 3
install each time you build.

Usage:
  python build_mod.py [--doom3 DIR] [--openpr06 DIR] [--dll PATH] [--no-install]
"""
import argparse
import io
import json
import pathlib
import re
import shutil
import struct
import sys
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # python -I leaves the script's folder off the path
import import_maps  # noqa: E402
import retarget  # noqa: E402
import marine as mpmarine  # noqa: E402
import monsters  # noqa: E402
import hellportals  # noqa: E402
CONTENT = HERE / "content"
OUT = HERE / "build"

DEFAULT_DOOM3 = r"C:\Program Files (x86)\Steam\steamapps\common\Doom 3"
DEFAULT_OPENPR06 = pathlib.Path.home() / "AppData/Local/Programs/openPR06"
MOD_DIR_NAME = "d3weapons"

IMAGE_EXTS = (".tga", ".jpg", ".png", ".dds", ".pcx", ".bmp")
SOUND_EXTS = (".wav", ".ogg")
MODEL_EXTS = (".lwo", ".ase", ".md5mesh", ".md5anim", ".ma", ".flt")

# ----------------------------------------------------------------------------
# pk4 sets
# ----------------------------------------------------------------------------


class PakSet:
    """Files from a list of pk4s; later pk4s override earlier ones."""

    def __init__(self, paths):
        self.index = {}
        self.zips = []
        for p in paths:
            z = zipfile.ZipFile(p)
            self.zips.append(z)
            for n in z.namelist():
                if n.endswith("/"):
                    continue
                self.index[n.lower().replace("\\", "/")] = (z, n)

    def has(self, name):
        return name.lower() in self.index

    def read(self, name):
        z, n = self.index[name.lower()]
        return z.read(n)

    def real(self, name):
        return self.index[name.lower()][1]

    def names(self):
        return self.index.keys()


def pk4_list(game_dir, pattern="pak*.pk4"):
    return sorted(pathlib.Path(game_dir).glob(pattern), key=lambda p: p.name.lower())


# ----------------------------------------------------------------------------
# id-style lexer and decl parser
# ----------------------------------------------------------------------------

TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<lc>//[^\n]*)
  | (?P<bc>/\*.*?(?:\*/|\Z))
  | (?P<str>"[^"\n]*"?)
  | (?P<punct>[{}(),\[\]])
  | (?P<word>(?:(?!//|/\*)[^\s{}(),\[\]"])+)
    """,
    re.S | re.X,
)


class Tok:
    __slots__ = ("kind", "text", "start", "end")

    def __init__(self, kind, text, start, end):
        self.kind, self.text, self.start, self.end = kind, text, start, end

    @property
    def value(self):
        if self.kind == "str":
            return self.text.strip('"')
        return self.text


def tokenize(text):
    out = []
    for m in TOKEN_RE.finditer(text):
        kind = m.lastgroup
        if kind in ("ws", "lc", "bc"):
            continue
        out.append(Tok(kind, m.group(), m.start(), m.end()))
    return out


class Decl:
    def __init__(self, dtype, name, body, src):
        self.type = dtype  # lower-case keyword
        self.name = name
        self.body = body  # text between (and including) the outer braces
        self.src = src

    def __repr__(self):
        return f"<{self.type} {self.name} from {self.src}>"


def parse_decls(text, default_type, src):
    toks = tokenize(text)
    decls = []
    i = 0
    header = []
    while i < len(toks):
        t = toks[i]
        if t.text == "{":
            depth = 0
            j = i
            while j < len(toks):
                if toks[j].text == "{":
                    depth += 1
                elif toks[j].text == "}":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            end = toks[j].end if j < len(toks) else len(text)
            words = [h.value for h in header if h.kind in ("word", "str")]
            if words:
                if len(words) >= 2:
                    dtype, name = words[-2].lower(), words[-1]
                else:
                    dtype, name = default_type, words[-1]
                decls.append(Decl(dtype, name, text[t.start:end], src))
            header = []
            i = j + 1
            continue
        header.append(t)
        # a header never spans more than a few tokens; drop stray junk
        if len(header) > 4:
            header = header[-4:]
        i += 1
    return decls


DECL_FOLDERS = {
    # folder, extension, default type
    "materials": (".mtr", "material"),
    "sound": (".sndshd", "sound"),
    "particles": (".prt", "particle"),
    "skins": (".skin", "skin"),
    "def": (".def", "entitydef"),
    "fx": (".fx", "fx"),
    "af": (".af", "articulatedfigure"),
}

TYPE_ALIASES = {"entitydef": "entitydef", "material": "material", "table": "table",
                "sound": "sound", "particle": "particle", "skin": "skin",
                "model": "model", "fx": "fx", "articulatedfigure": "articulatedfigure"}


def dkey(name):
    """Decl lookup key: the engine ignores case, treats backslashes as slashes and
    drops the extension, so a material declared as "a_pipe.tga" is a_pipe."""
    key = name.lower().replace("\\", "/")
    dot = key.rfind(".")
    if dot > key.rfind("/"):
        key = key[:dot]
    return key


def load_decls(paks, first_wins=True):
    """type -> {lowername: Decl}. Files are read in path order."""
    reg = {}
    files = sorted(n for n in paks.names())
    for n in files:
        folder = n.split("/", 1)[0]
        if folder not in DECL_FOLDERS:
            continue
        ext, default = DECL_FOLDERS[folder]
        if not n.endswith(ext):
            continue
        text = paks.read(n).decode("latin-1")
        for d in parse_decls(text, default, n):
            dtype = TYPE_ALIASES.get(d.type)
            if dtype is None:
                continue
            bucket = reg.setdefault(dtype, {})
            # the engine treats \ and / alike in decl names
            key = dkey(d.name)
            if key in bucket and first_wins:
                continue
            bucket[key] = d
    return reg


def apply_edits(text, edits):
    for start, end, new in sorted(edits, key=lambda e: e[0], reverse=True):
        text = text[:start] + new + text[end:]
    return text


def requote(tok, new):
    return f'"{new}"' if tok.kind == "str" else new


# ----------------------------------------------------------------------------
# LWO surface tags
# ----------------------------------------------------------------------------


def lwo_tags(data):
    if data[:4] != b"FORM" or data[8:12] not in (b"LWO2", b"LWOB"):
        return None, []
    pos = 12
    while pos + 8 <= len(data):
        cid = data[pos:pos + 4]
        size = struct.unpack(">I", data[pos + 4:pos + 8])[0]
        if cid in (b"TAGS", b"SRFS"):
            raw = data[pos + 8:pos + 8 + size]
            names = [s.decode("latin-1") for s in raw.split(b"\0") if s]
            return (pos, size), names
        pos += 8 + size + (size & 1)
    return None, []


def lwo_rewrite_tags(data, mapping):
    loc, names = lwo_tags(data)
    if not loc or not any(mapping.get(n, n) != n for n in names):
        return data
    pos, size = loc
    raw = b""
    for n in names:
        s = mapping.get(n, n).encode("latin-1") + b"\0"
        if len(s) & 1:
            s += b"\0"
        raw += s
    chunk = data[pos:pos + 4] + struct.pack(">I", len(raw)) + raw
    end = pos + 8 + size + (size & 1)
    out = data[:pos] + chunk + data[end:]
    return out[:4] + struct.pack(">I", len(out) - 8) + out[8:]


# ----------------------------------------------------------------------------
# resolver
# ----------------------------------------------------------------------------


class Resolver:
    def __init__(self, d3, prey):
        self.d3 = d3
        self.prey = prey
        print("indexing Doom 3 decls ...")
        self.d3decls = load_decls(d3)
        print("indexing Prey decls ...")
        self.preydecls = load_decls(prey)
        self.prey_files = set(prey.names())
        self.prey_image_stems = set()
        for n in self.prey_files:
            if n.endswith(IMAGE_EXTS):
                stem = n.rsplit(".", 1)[0]
                if stem.startswith("dds/"):
                    stem = stem[4:]
                self.prey_image_stems.add(stem)
        self.d3_images = {}
        for n in d3.names():
            if n.endswith(IMAGE_EXTS):
                stem = n.rsplit(".", 1)[0]
                if stem.startswith("dds/"):
                    stem = stem[4:]
                self.d3_images.setdefault(stem, []).append(n)
        # outputs
        self.files = {}  # out path -> bytes
        self.out_decls = {"material": {}, "table": {}, "sound": {}, "particle": {}, "skin": {}, "model": {}, "fx": {},
                          "articulatedfigure": {}}
        self.done = {}  # (kind, lowername) -> final name
        self.missing = []
        self.entitydef_hook = None  # imports an entityDef a model's frame command names (monsters.py)
        self.d3_strings = None  # Doom 3 #str_ id -> English text, read on first use

    # -- naming --------------------------------------------------------------
    def prey_has(self, dtype, name):
        return dkey(name) in self.preydecls.get(dtype, {})

    # -- files ----------------------------------------------------------------
    def file(self, path):
        """Import one Doom 3 file; returns the path it will have in the mod."""
        key = ("file", path.lower().replace("\\", "/"))
        if key in self.done:
            return self.done[key]
        src = key[1]
        final = path.replace("\\", "/")
        if not self.d3.has(src) and src.endswith(".wav") and self.d3.has(src[:-4] + ".ogg"):
            # Doom 3 ships its sounds as .ogg while the shaders still say .wav
            src = src[:-4] + ".ogg"
            final = final[:-4] + ".ogg"
        if not self.d3.has(src):
            self.missing.append(f"file {path}")
            self.done[key] = path
            return path
        if src.endswith(SOUND_EXTS):
            # the engine swaps a sound's last extension when it probes, so a
            # name with a second dot (rocket_launcher_reload.st.ogg) is never
            # found: rename it without the inner dot
            folder, _, base = final.rpartition("/")
            stem, ext = base.rsplit(".", 1)
            if "." in stem:
                final = folder + "/" + stem.replace(".", "_") + "." + ext
        if src in self.prey_files:
            final = "d3w/" + final
        self.done[key] = final
        data = self.d3.read(src)
        if src.endswith(".md5mesh"):
            data = self.md5mesh(data)
        elif src.endswith(".lwo"):
            _, names = lwo_tags(data)
            mapping = {n: self.material(n) for n in names}
            data = lwo_rewrite_tags(data, mapping)
        elif src.endswith(".ase"):
            data = self.ase(data)
        self.files[final] = data
        return final

    def ase(self, data):
        """An ASE model names each material by its diffuse bitmap's path below base/."""
        text = data.decode("latin-1")
        edits = []
        for m in re.finditer(r'\*BITMAP\s+"([^"]*)"', text):
            path = m.group(1).replace("\\", "/")
            i = path.lower().find("base/")
            rel = path[i + 5:] if i >= 0 else path.lstrip("/")
            stem = rel.rsplit(".", 1)[0] if rel.lower().endswith(IMAGE_EXTS) else rel
            new = self.material(stem)
            if new != stem:
                edits.append((m.start(1), m.end(1), "//base/" + new + ".tga"))
        return apply_edits(text, edits).encode("latin-1")

    def gui(self, path):
        """Import a Doom 3 gui with the materials, images and fonts it names.

        Returns the path it will have in the mod.
        """
        key = ("gui", path.lower().replace("\\", "/"))
        if key in self.done:
            return self.done[key]
        src = key[1]
        if not self.d3.has(src):
            self.missing.append(f"gui {path}")
            self.done[key] = path
            return path
        final = path.replace("\\", "/")
        if src in self.prey_files:
            final = "d3w/" + final
        self.done[key] = final
        text = self.d3.read(src).decode("latin-1")
        # Prey's gui expressions read a name that is also a table decl as that
        # table, so a gui variable named like one of Prey's tables gets renamed
        for var in set(re.findall(r'\b(?:float|definefloat|definevec4)\s+"?([A-Za-z_]\w*)"?', text)):
            if self.prey_has("table", var):
                text = re.sub(r"(?<![\w/.])" + re.escape(var) + r"(?![\w/.])", "d3w_" + var, text)
        materials = self.d3decls.get("material", {})
        edits = []
        # tables the gui's expressions look up: name[ ... ]
        d3tables = self.d3decls.get("table", {})
        for m in re.finditer(r"(?<![\w\"])([A-Za-z_]\w*)\s*\[", text):
            if dkey(m.group(1)) in d3tables:
                new = self.table(m.group(1))
                if new != m.group(1):
                    edits.append((m.start(1), m.end(1), new))
        for m in re.finditer(r'"([^"\n]*)"', text):
            v = m.group(1)
            low = v.lower().replace("\\", "/")
            if low.startswith("#str_"):
                # Doom 3's string ids aren't in Prey's tables: use the text
                new = self.d3_string(v)
                if new != v:
                    edits.append((m.start(1), m.end(1), new))
            elif low.startswith("fonts/"):
                self.font(low)
            elif "/" in low and (dkey(v) in materials or low in self.d3_images
                                 or (low.endswith(IMAGE_EXTS) and low.rsplit(".", 1)[0] in self.d3_images)):
                new = self.material(v)
                if new != v:
                    edits.append((m.start(1), m.end(1), new))
            else:
                # console commands the gui runs: "play <sound shader>"
                for pm in re.finditer(r"\bplay\s+([\w/]+)", v):
                    snd = self.sound(pm.group(1))
                    if snd != pm.group(1):
                        edits.append((m.start(1) + pm.start(1), m.start(1) + pm.end(1), snd))
        self.files[final] = apply_edits(text, edits).encode("latin-1")
        return final

    def d3_string(self, sid):
        """The English text of a Doom 3 #str_ id, or the id when it isn't found."""
        if self.d3_strings is None:
            self.d3_strings = {}
            if self.d3.has("strings/english.lang"):
                text = self.d3.read("strings/english.lang").decode("latin-1")
                self.d3_strings = {k.lower(): v for k, v in re.findall(r'"(#str_\d+)"\s+"([^"]*)"', text)}
        if sid.lower() not in self.d3_strings:
            self.missing.append(f"string {sid}")
            return sid
        return self.d3_strings[sid.lower()]

    def font(self, name):
        """A gui font such as fonts/bank: copy its glyph pages for every language."""
        key = ("font", name)
        if key in self.done:
            return
        self.done[key] = True
        face = name.split("/", 1)[1]
        found = False
        for n in self.d3.names():
            parts = n.split("/")
            if len(parts) == 4 and parts[0] == "fonts" and parts[2] == face:
                found = True
                if n not in self.prey_files:
                    self.files[self.d3.real(n)] = self.d3.read(n)
        if not found:
            self.missing.append(f"font {name}")

    def md5mesh(self, data):
        text = data.decode("latin-1")
        edits = []
        for m in re.finditer(r'(\bshader\s+)"([^"]*)"', text):
            new = self.material(m.group(2))
            if new != m.group(2):
                edits.append((m.start(2), m.end(2), new))
        return apply_edits(text, edits).encode("latin-1")

    def image(self, token):
        """An image reference inside a material. Returns the rewritten token or None."""
        ref = token.replace("\\", "/")
        low = ref.lower()
        stem = low.rsplit(".", 1)[0] if low.endswith(IMAGE_EXTS) else low
        if stem not in self.d3_images:
            return None
        key = ("image", stem)
        if key not in self.done:
            reloc = stem in self.prey_image_stems
            self.done[key] = reloc
            for n in self.d3_images[stem]:
                out = n
                if reloc:
                    out = ("dds/d3w/" + n[4:]) if n.startswith("dds/") else ("d3w/" + n)
                self.files[out] = self.d3.read(n)
        if self.done[key]:
            return "d3w/" + ref
        return ref

    CUBE_SUFFIXES = ("_px", "_nx", "_py", "_ny", "_pz", "_nz",
                     "_forward", "_back", "_left", "_right", "_up", "_down")

    def cubemap(self, token):
        """A cubeMap / cameraCubeMap base name: copy its six faces. Returns the rewritten token."""
        ref = token.replace("\\", "/")
        low = ref.lower()
        faces = [low + s for s in self.CUBE_SUFFIXES if low + s in self.d3_images]
        if not faces:
            return ref
        key = ("cubemap", low)
        if key not in self.done:
            reloc = any(f in self.prey_image_stems for f in faces)
            self.done[key] = reloc
            for f in faces:
                for n in self.d3_images[f]:
                    out = n
                    if reloc:
                        out = ("dds/d3w/" + n[4:]) if n.startswith("dds/") else ("d3w/" + n)
                    self.files[out] = self.d3.read(n)
        return ("d3w/" + ref) if self.done[key] else ref

    # -- decls ------------------------------------------------------------------
    def material(self, name):
        # LightWave surface tags may use backslashes (the plasma bolt does);
        # decl names use forward slashes
        name = name.replace("\\", "/")
        if name.lower().endswith(IMAGE_EXTS):
            name = name.rsplit(".", 1)[0]
        key = ("material", name.lower())
        if key in self.done:
            return self.done[key]
        if name.lower().startswith(("textures/common/", "textures/editor/")) and self.prey_has("material", name):
            # caulk, clip, nodraw and the like: Prey's own mean the same
            self.done[key] = name
            return name
        decl = self.d3decls.get("material", {}).get(dkey(name))
        if decl is None:
            # implicit material: the name is an image path
            low = name.lower().replace("\\", "/")
            if low in self.d3_images:
                img = self.image(name)
                final = img
                if final == name and self.prey_has("material", name):
                    # Prey has a material of that name: move the image aside
                    self.done[("image", low)] = True
                    for n in self.d3_images[low]:
                        out = ("dds/d3w/" + n[4:]) if n.startswith("dds/") else ("d3w/" + n)
                        self.files[out] = self.d3.read(n)
                    final = "d3w/" + name
                self.done[key] = final
                return final
            if name and not name.startswith("_"):
                self.missing.append(f"material {name}")
            self.done[key] = name
            return name
        final = "d3w/" + name if self.prey_has("material", name) else name
        self.done[key] = final
        body = self.material_body(decl.body)
        self.out_decls["material"][final] = body
        return final

    def material_body(self, body):
        toks = tokenize(body)
        tables = self.d3decls.get("table", {})
        edits = []
        for i, t in enumerate(toks):
            if t.kind not in ("word", "str"):
                continue
            v = t.value
            if t.kind == "word" and v.lower() == "ricochet":
                # Doom 3-only flag; Prey's parser defaults the whole material on it
                edits.append((t.start, t.end, ""))
                continue
            prev = toks[i - 1].value.lower() if i else ""
            if prev in ("videomap", "soundmap"):
                continue
            if prev in ("cubemap", "cameracubemap"):
                new = self.cubemap(v)
                if new != v:
                    edits.append((t.start, t.end, requote(t, new)))
                continue
            if prev in ("particle", "particle2") and i >= 2 and toks[i - 2].value.lower() == "deform":
                new = self.particle(v)
                if new != v:
                    edits.append((t.start, t.end, requote(t, new)))
                continue
            if v.lower() in tables and i + 1 < len(toks) and toks[i + 1].text == "[":
                new = self.table(v)
                if new != v:
                    edits.append((t.start, t.end, new))
                continue
            if "/" in v or "\\" in v:
                new = self.image(v)
                if new is not None and new != v:
                    edits.append((t.start, t.end, requote(t, new)))
        return apply_edits(body, edits)

    def table(self, name):
        key = ("table", name.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls["table"][dkey(name)]
        final = "d3w_" + name if (self.prey_has("table", name) or self.prey_has("material", name)) else name
        self.done[key] = final
        self.out_decls["table"][final] = decl.body
        return final

    def sound(self, name):
        key = ("sound", name.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls.get("sound", {}).get(dkey(name))
        if decl is None:
            # a bare sound file can be used as a sound shader name
            if name.lower().endswith(SOUND_EXTS):
                final = self.file(name)
                self.done[key] = final
                return final
            self.missing.append(f"sound {name}")
            self.done[key] = name
            return name
        final = "d3_" + name if self.prey_has("sound", name) else name
        self.done[key] = final
        toks = tokenize(decl.body)
        edits = []
        for t in toks:
            if t.kind in ("word", "str") and t.value.lower().endswith(SOUND_EXTS):
                new = self.file(t.value)
                if new != t.value:
                    edits.append((t.start, t.end, requote(t, new)))
        self.out_decls["sound"][final] = apply_edits(decl.body, edits)
        return final

    def particle(self, name):
        base = name[:-4] if name.lower().endswith(".prt") else name
        key = ("particle", base.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls.get("particle", {}).get(dkey(base))
        if decl is None:
            self.missing.append(f"particle {name}")
            self.done[key] = base
            return base
        final = "d3_" + base if self.prey_has("particle", base) else base
        self.done[key] = final
        toks = tokenize(decl.body)
        edits = []
        for i, t in enumerate(toks):
            if i and toks[i - 1].value.lower() == "material" and t.kind in ("word", "str"):
                new = self.material(t.value)
                if new != t.value:
                    edits.append((t.start, t.end, requote(t, new)))
        self.out_decls["particle"][final] = apply_edits(decl.body, edits)
        return final

    def fx(self, name):
        """A Doom 3 fx decl (fx/sparks or fx/sparks.fx) with what its actions name."""
        base = name.replace("\\", "/")
        ext = ""
        if base.lower().endswith(".fx"):
            base, ext = base[:-3], ".fx"
        key = ("fx", base.lower())
        if key in self.done:
            return self.done[key] + ext
        decl = self.d3decls.get("fx", {}).get(dkey(base))
        if decl is None:
            self.missing.append(f"fx {name}")
            self.done[key] = base
            return name
        final = base
        if self.prey_has("fx", base):
            folder, _, leaf = base.rpartition("/")
            final = (folder + "/" if folder else "") + "d3w_" + leaf
        self.done[key] = final
        toks = tokenize(decl.body)
        edits = []
        for i, t in enumerate(toks):
            if i == 0 or t.kind not in ("word", "str") or toks[i - 1].kind != "word":
                continue
            prev = toks[i - 1].value.lower()
            v = t.value
            if prev in ("light", "decal"):
                new = self.material(v)
            elif prev in ("model", "particle"):
                if v.lower().endswith(".prt"):
                    new = self.particle(v) + ".prt"
                elif v.lower().endswith(MODEL_EXTS):
                    new = self.file(v)
                else:
                    continue
            elif prev == "sound":
                new = self.sound(v)
            else:
                continue
            if new != v:
                edits.append((t.start, t.end, requote(t, new)))
        self.out_decls["fx"][final] = apply_edits(decl.body, edits)
        return final + ext

    def af(self, name):
        """An articulated figure (a ragdoll): its model decl comes along."""
        key = ("af", name.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls.get("articulatedfigure", {}).get(dkey(name))
        if decl is None:
            self.missing.append(f"articulatedFigure {name}")
            self.done[key] = name
            return name
        final = "d3w/" + name if self.prey_has("articulatedfigure", name) else name
        self.done[key] = final
        toks = [t for t in tokenize(decl.body) if t.kind in ("word", "str")]
        edits = []
        for i, t in enumerate(toks[:-1]):
            if t.value.lower() == "model" and toks[i + 1].kind == "str":
                # (a body's "model" is its shape: bone(...), box(...))
                n = toks[i + 1]
                edits.append((n.start, n.end, requote(n, self.model(n.value))))
            elif t.value.lower() == "skin" and toks[i + 1].value:
                n = toks[i + 1]
                edits.append((n.start, n.end, requote(n, self.skin(n.value))))
        self.out_decls["articulatedfigure"][final] = apply_edits(decl.body, edits)
        return final

    def skin(self, name):
        if name.lower().endswith(".skin"):
            name = name[:-5]
        key = ("skin", name.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls.get("skin", {}).get(dkey(name))
        if decl is None and (dkey(name) in self.d3decls.get("material", {}) or dkey(name) in self.d3_images):
            # the engine makes a skin named after a material put that material on every surface
            final = self.material(name)
            self.done[key] = final
            return final
        if decl is None:
            self.missing.append(f"skin {name}")
            self.done[key] = name
            return name
        final = "d3w/" + name if self.prey_has("skin", name) else name
        self.done[key] = final
        toks = [t for t in tokenize(decl.body) if t.kind in ("word", "str")]
        edits = []
        i = 0
        while i < len(toks):
            t = toks[i]
            if t.value.lower() == "model" and i + 1 < len(toks):
                n = toks[i + 1]
                new = self.file(n.value)
                if new != n.value:
                    edits.append((n.start, n.end, requote(n, new)))
                i += 2
                continue
            if t.value not in ("*", "_default"):
                new = self.material(t.value)
                if new != t.value:
                    edits.append((t.start, t.end, requote(t, new)))
            i += 1
        self.out_decls["skin"][final] = apply_edits(decl.body, edits)
        return final

    SOUND_CMDS = {"sound", "sound_voice", "sound_voice2", "sound_body", "sound_body2",
                  "sound_body3", "sound_weapon", "sound_global", "sound_item", "sound_chatter"}

    def model(self, name):
        key = ("model", name.lower())
        if key in self.done:
            return self.done[key]
        decl = self.d3decls.get("model", {}).get(dkey(name))
        if decl is None:
            self.missing.append(f"model decl {name}")
            self.done[key] = name
            return name
        final = "d3_" + name
        self.done[key] = final
        toks = tokenize(decl.body)
        edits = []
        i = 0
        while i < len(toks):
            t = toks[i]
            low = t.value.lower() if t.kind in ("word", "str") else ""
            if low == "mesh" and i + 1 < len(toks):
                n = toks[i + 1]
                edits.append((n.start, n.end, requote(n, self.file(n.value))))
                i += 2
                continue
            if low == "anim" and i + 2 < len(toks):
                # an anim may blend several files: "anim name a.md5anim, b.md5anim"
                j = i + 2
                while j < len(toks) and toks[j].kind in ("word", "str"):
                    p = toks[j]
                    if p.value.lower().endswith(".md5anim"):
                        edits.append((p.start, p.end, requote(p, self.file(p.value))))
                    if j + 1 < len(toks) and toks[j + 1].text == ",":
                        j += 2
                        continue
                    break
                i = j + 1
                continue
            if low == "skin" and i + 1 < len(toks):
                n = toks[i + 1]
                edits.append((n.start, n.end, requote(n, self.skin(n.value))))
                i += 2
                continue
            if low == "inherit" and i + 1 < len(toks):
                n = toks[i + 1]
                edits.append((n.start, n.end, requote(n, self.model(n.value))))
                i += 2
                continue
            if low == "frame" and i + 3 < len(toks):
                cmd = toks[i + 2].value.lower()
                arg = toks[i + 3]
                if cmd in self.SOUND_CMDS and arg.value.lower().startswith("snd_"):
                    pass  # the engine plays the entity's own sound key of that name
                elif cmd in self.SOUND_CMDS:
                    edits.append((arg.start, arg.end, requote(arg, self.sound(arg.value))))
                elif cmd == "skin":
                    edits.append((arg.start, arg.end, requote(arg, self.skin(arg.value))))
                elif cmd == "fx":
                    edits.append((arg.start, arg.end, requote(arg, self.fx(arg.value))))
                elif cmd in ("melee", "direct_damage", "attack_begin") and self.entitydef_hook:
                    # a monster's attacks name damage entityDefs
                    edits.append((arg.start, arg.end, requote(arg, self.entitydef_hook(arg.value))))
                i += 3  # a command's argument, if any, is an ordinary token next
                continue
            i += 1
        self.out_decls["model"][final] = apply_edits(decl.body, edits)
        return final

    # -- templates --------------------------------------------------------------
    PLACEHOLDER = re.compile(r"@(mtr|snd|prt|skin|model|file|gui|fx|d3):([^@\s]+)@")

    def template(self, text):
        def sub(m):
            kind, arg = m.group(1), m.group(2)
            if kind == "mtr":
                return self.material(arg)
            if kind == "snd":
                return self.sound(arg)
            if kind == "prt":
                return self.particle(arg)
            if kind == "skin":
                return self.skin(arg)
            if kind == "model":
                return self.model(arg)
            if kind == "file":
                return self.file(arg)
            if kind == "gui":
                return self.gui(arg)
            if kind == "fx":
                return self.fx(arg)
            if kind == "d3":
                # @d3:entityDef.key@ -> a value straight from a Doom 3 def
                ent, k = arg.split(".", 1)
                d = self.d3decls.get("entitydef", {}).get(dkey(ent))
                if d is None:
                    raise SystemExit(f"Doom 3 entityDef not found: {ent}")
                m2 = re.search(r'"' + re.escape(k) + r'"\s+"([^"]*)"', d.body, re.I)
                if not m2:
                    raise SystemExit(f"key {k} not found in Doom 3 entityDef {ent}")
                return m2.group(1)
            raise AssertionError(kind)

        return self.PLACEHOLDER.sub(sub, text)

    def emit_decl_files(self):
        out = {}
        hdr = "// generated by build_mod.py from your Doom 3 install. Do not edit.\n\n"

        def block(kw, items):
            return "".join(f"{kw} {name}\n{body}\n\n" for name, body in sorted(items.items()))

        out["materials/d3w_import.mtr"] = hdr + block("table", self.out_decls["table"]) + block("material", self.out_decls["material"])
        out["sound/d3w_import.sndshd"] = hdr + block("sound", self.out_decls["sound"])
        out["particles/d3w_import.prt"] = hdr + block("particle", self.out_decls["particle"])
        out["skins/d3w_import.skin"] = hdr + block("skin", self.out_decls["skin"])
        out["def/d3w_models.def"] = hdr + block("model", self.out_decls["model"])
        out["fx/d3w_import.fx"] = hdr + block("fx", self.out_decls["fx"])
        if self.out_decls["articulatedfigure"]:
            out["af/d3w_import.af"] = hdr + block("articulatedFigure", self.out_decls["articulatedfigure"])
        return {k: v.encode("latin-1") for k, v in out.items()}


# ----------------------------------------------------------------------------
# Prey file patching (player slots, ammo types, script includes)
# ----------------------------------------------------------------------------


def inject_into_entitydefs(text, match, lines):
    """Insert key/value lines at the end of every entityDef that match(decl) accepts.

    match is a decl name, or a "quoted key" that the body must hold.
    """
    decls = parse_decls(text, "entitydef", "")
    edits = []
    pos = 0
    for d in decls:
        start = text.find(d.body, pos)
        pos = start + len(d.body)
        if d.type != "entitydef":
            continue
        if match.startswith('"'):
            if match not in d.body:
                continue
        elif d.name.lower() != match.lower():
            continue
        close = start + len(d.body) - 1
        edits.append((close, close, "\n\t// d3weapons\n" + "".join(f"\t{l}\n" for l in lines)))
    if not edits:
        raise SystemExit(f"no entityDef matching {match!r}")
    return apply_edits(text, edits)


def inject_into_decl(text, dtype, name, lines):
    """Insert lines at the end of the decl dtype name (for files that hold
    several decl types, such as model decls in a .def)."""
    pos = 0
    for d in parse_decls(text, "entitydef", ""):
        start = text.find(d.body, pos)
        pos = start + len(d.body)
        if d.type == dtype and d.name.lower() == name.lower():
            close = start + len(d.body) - 1
            return apply_edits(text, [(close, close, "\n\t// d3weapons\n" + "".join(f"\t{l}\n" for l in lines))])
    raise SystemExit(f"no {dtype} {name}")


def kv(k, v):
    return f'"{k}"\t\t"{v}"'


def player_base_weapons(player_def):
    """The weapons player_base's "weapon" key lists in Prey's def/player.def."""
    for d in parse_decls(player_def, "entitydef", ""):
        if d.type == "entitydef" and d.name.lower() == "player_base":
            m = re.search(r'(?m)^[ \t]*"weapon"\s+"([^"]*)"', d.body)	# not a //-ed out one
            if m is None:
                raise SystemExit('player_base has no "weapon" key')
            return [w.strip() for w in m.group(1).split(",") if w.strip()]
    raise SystemExit("no entitydef player_base")


# ----------------------------------------------------------------------------
# items' respawning skins
# ----------------------------------------------------------------------------

PREY_RESPAWNING_SKIN = "skins/weapons/mpweapongone"	# item_default's skin_itemRespawning
ITEM_ROOTS = ("item_default", "weapon_default", "ammo_default")
LIT_STAGES = ("diffusemap", "bumpmap", "specularmap")


def model_surfaces(path, data):
    """The material names a model's surfaces use."""
    low = path.lower()
    if low.endswith(".lwo"):
        return lwo_tags(data)[1]
    text = data.decode("latin-1")
    if low.endswith(".ase"):
        out = []
        for m in re.finditer(r'\*BITMAP\s+"([^"]*)"', text):
            p = m.group(1).replace("\\", "/")
            i = p.lower().find("base/")
            rel = p[i + 5:] if i >= 0 else p.lstrip("/")
            out.append(rel.rsplit(".", 1)[0] if rel.lower().endswith(IMAGE_EXTS) else rel)
        return out
    if low.endswith(".md5mesh"):
        return re.findall(r'\bshader\s+"([^"]*)"', text)
    return []


def def_value(body, key):
    """An entityDef body's value for key (its key/value pairs, in order)."""
    words = [t.value for t in tokenize(body) if t.kind in ("word", "str")]
    for i in range(0, len(words) - 1, 2):
        if words[i].lower() == key:
            return words[i + 1]
    return None


def respawning_skins(r, code_files):
    """In multiplayer Prey doesn't hide a taken item: it puts skin_itemRespawning
    on the model until the item comes back, an electric ghost of it. On a Doom 3
    model that skin also replaces the glows, flames and sprites, which then lose
    their deform and draw as flat slabs of the effect (the powerups' flame and
    halo, the BFG ammo's glow). Each item whose model has such surfaces gets a
    skin of its own: it hides them and puts the ghost on the rest."""
    prey_skin = r.preydecls.get("skin", {}).get(dkey(PREY_RESPAWNING_SKIN))
    if prey_skin is None:
        raise SystemExit(f"Prey skin {PREY_RESPAWNING_SKIN} not found")
    words = [t.value for t in tokenize(prey_skin.body) if t.kind in ("word", "str")]
    ghost = words[words.index("*") + 1]

    # every entityDef: Prey's, then the mod's over them
    defs = {k: d.body for k, d in r.preydecls.get("entitydef", {}).items()}
    def_files = {}
    for path, data in code_files.items():
        if path.endswith(".def"):
            for d in parse_decls(data.decode("latin-1"), "entitydef", path):
                if d.type == "entitydef":
                    defs[dkey(d.name)] = d.body
                    def_files.setdefault(path, []).append(d.name)

    def is_item(name):
        seen = set()
        while name and name not in seen:
            if name in ITEM_ROOTS:
                return True
            seen.add(name)
            body = defs.get(name)
            name = dkey(def_value(body, "inherit") or "") if body else ""
        return False

    def hidden(material):
        body = r.out_decls["material"].get(material)
        if body is None:
            return False	# an image's implicit material, or Prey's own: lit
        words = {t.value.lower() for t in tokenize(body) if t.kind == "word"}
        return "deform" in words or not words & set(LIT_STAGES)

    skins = {}	# model path -> skin name, or None for a model the ghost suits
    for path, names in sorted(def_files.items()):
        text = code_files[path].decode("latin-1")
        changed = False
        for name in names:
            body = defs[dkey(name)]
            model = def_value(body, "model")
            if not model or model not in r.files or not is_item(dkey(name)):
                continue
            if model not in skins:
                fx = [m for m in model_surfaces(model, r.files[model]) if hidden(m)]
                skins[model] = None
                if fx:
                    skin = "skins/d3w/respawning/" + model.rsplit(".", 1)[0]
                    lines = "".join(f"\t{m}\ttextures/common/nodraw\n" for m in dict.fromkeys(fx))
                    r.out_decls["skin"][skin] = "{\n" + lines + f"\t*\t{ghost}\n}}"
                    skins[model] = skin
            if skins[model]:
                text = inject_into_decl(text, "entitydef", name, [kv("skin_itemRespawning", skins[model])])
                changed = True
        if changed:
            code_files[path] = text.encode("latin-1")
    print(f"respawning skins: {sum(1 for s in skins.values() if s)} item models")


# The HUD's weapon bar: guis/hud.gui and guis/mphud.gui include these
# fragments. Each gains a second row under Prey's icons for the Doom 3
# weapons. Layout inside the bar's WeaponSwitchBar window, in its 640x480
# units: (row top, slot width, slot height, first slot left).
WEAPON_BAR = {
    "guis/hud/hud_weaponswitchicons.guifragment": (60, 40, 34, 5),
    "guis/hud/hud_mpweaponswitch.guifragment": (50, 35, 30, 6),
}
BAR_OVERLAY_VISIBLE = 'visible\t\t("gui::idealweapon" >= 0)'

# Doom 3's armor (the game module sets player_armor, player_armorpercent and
# showhealth, and draws it after the HUD): a green bar right of the health
# figure, with the count beside it
ARMOR_HUD = """// d3weapons: Doom 3's armor, drawn over the HUD by the game module

windowDef Desktop {
	rect		0, 0, 640, 480
	backcolor	0, 0, 0, 0
	nocursor	1

	windowDef d3wArmor {
		rect		68, 373, 7, 90
		screenalignx	left
		screenaligny	bottom
		visible		("gui::showhealth" != 0) && ("gui::player_armor" > 0)

		windowDef d3wArmorBack {
			rect		0, 0, 7, 90
			backcolor	0, 0.12, 0.04, 0.6
		}
		windowDef d3wArmorBar {
			rect		1, 1 + 88 * (1 - "gui::player_armorpercent"), 5, 88 * "gui::player_armorpercent"
			backcolor	0.25, 0.85, 0.35, 0.9
		}
	}
	windowDef d3wArmorCount {
		rect		78, 440, 30, 16
		screenalignx	left
		screenaligny	bottom
		forecolor	0.35, 0.95, 0.45, 1
		textscale	0.25
		textalign	0
		textaligny	-3
		shadow		1
		text		"gui::player_armor"
		visible		("gui::showhealth" != 0) && ("gui::player_armor" > 0)
	}
}
"""


def weapon_bar(text, row, layout, files):
    """Prey's weapon bar fragment with a row for `row`'s weapons appended.

    A Doom 3 weapon's icon, background and ammo bar show while it is held;
    the selected one is drawn larger, with Prey's selector behind it. Prey's
    selector overlay stays on its own row (weapons 1-9)."""
    top, w, h, left = layout
    if text.count(BAR_OVERLAY_VISIBLE) != 1:
        raise SystemExit("weapon bar fragment: selector overlay not found")
    text = text.replace(BAR_OVERLAY_VISIBLE,
                        'visible\t\t("gui::idealweapon" >= 0 && "gui::idealweapon" < 10)\t// d3weapons: row 1 only')
    # The bar's window clips its children: make it tall enough for the row.
    bar = re.search(r"(windowDef WeaponSwitchBar \{\s*rect\s+[^\n]*?,\s*490,\s*)60\b", text)
    if not bar:
        raise SystemExit("weapon bar fragment: WeaponSwitchBar's rect not found")
    text = text[:bar.start()] + bar.group(1) + str(top + h + 2) + text[bar.end():]
    end = text.rstrip().rfind("}")
    if end < 0:
        raise SystemExit("weapon bar fragment: WeaponSwitchBar's end not found")

    def fit(box_w, box_h, iw, ih):
        scale = min(box_w / iw, box_h / ih)
        return round(iw * scale), round(ih * scale)

    out = ["", "\t\t// d3weapons: the Doom 3 weapons' row",
           f"\t\twindowDef D3WeaponRow {{", f"\t\t\trect\t\t0, {top}, {left * 2 + w * len(row)}, {h}"]
    for i, wpn in enumerate(row):
        s = wpn["slot"]
        icon = f"textures/interface/icons/d3w_{wpn['icon']}"
        tga = files[icon + ".tga"]
        iw, ih = int.from_bytes(tga[12:14], "little"), int.from_bytes(tga[14:16], "little")
        held = f'"gui::weapon{s}_held"'
        chosen = f'"gui::idealweapon" == {s}'
        empty = f'"gui::weapon{s}_ammoempty"*EMPTY_RED'
        fade = '"WeaponSwitchBar::fadealpha"'
        nw, nh = fit(w - 8, h - 14, iw, ih)
        sw, sh = fit(w - 2, h - 10, iw, ih)
        out += [
            f"\t\t\twindowDef D3WeaponSlot{s} {{",
            f"\t\t\t\trect\t\t{left + i * w}, 0, {w}, {h}",
            f"\t\t\t\twindowDef D3WeaponBG{s} {{",
            f"\t\t\t\t\trect\t\t0, 0, {w}, {h}",
            f'\t\t\t\t\tbackground\t"guis/assets/hud/sw_weapon_bg"',
            f"\t\t\t\t\tmatcolor\t1, 1, 1, {fade}",
            "\t\t\t\t\tshear\t\t0, -0.22",
            f"\t\t\t\t\tvisible\t\t{held}",
            "\t\t\t\t}",
            f"\t\t\t\twindowDef D3WeaponSelected{s} {{",
            f"\t\t\t\t\trect\t\t0, 0, {w}, {h}",
            f'\t\t\t\t\tbackground\t"guis/assets/hud/sw_weapon_selector"',
            f"\t\t\t\t\tmatcolor\t1, 1, 1, {fade}",
            "\t\t\t\t\tshear\t\t0, -0.22",
            f"\t\t\t\t\tvisible\t\t({held} && {chosen})",
            "\t\t\t\t}",
            f"\t\t\t\twindowDef D3WeaponGraphic{s} {{",
            f"\t\t\t\t\trect\t\t{(w - nw) / 2:g}, {(h - 6 - nh) / 2:g}, {nw}, {nh}",
            f'\t\t\t\t\tbackground\t"{icon}"',
            f"\t\t\t\t\tmatcolor\tDIM, DIM-{empty}, DIM-{empty}, {fade}",
            f'\t\t\t\t\tvisible\t\t({held} && "gui::idealweapon" != {s})',
            "\t\t\t\t}",
            f"\t\t\t\twindowDef D3SelectedWeaponGraphic{s} {{",
            f"\t\t\t\t\trect\t\t{(w - sw) / 2:g}, {(h - 6 - sh) / 2:g}, {sw}, {sh}",
            f'\t\t\t\t\tbackground\t"{icon}"',
            f"\t\t\t\t\tmatcolor\t1, 1-{empty}, 1-{empty}, {fade}",
            f"\t\t\t\t\tvisible\t\t({held} && {chosen})",
            "\t\t\t\t}",
            f"\t\t\t\twindowDef D3WeaponAmmo{s} {{",
            f'\t\t\t\t\trect\t\t4, {h - 6}, {w - 8}*"gui::weapon{s}_ammo", 2',
            f"\t\t\t\t\tbackcolor\t0.55, 0.63, 0.9, {fade}",
            f'\t\t\t\t\tvisible\t\t({held} && "gui::weapon{s}_ammolow" == 0)',
            "\t\t\t\t}",
            f"\t\t\t\twindowDef D3LowWeaponAmmo{s} {{",
            f'\t\t\t\t\trect\t\t4, {h - 6}, {w - 8}*"gui::weapon{s}_ammo", 2',
            f"\t\t\t\t\tbackcolor\t0.45, 0.1, 0.1, {fade}",
            f'\t\t\t\t\tvisible\t\t({held} && "gui::weapon{s}_ammolow")',
            "\t\t\t\t}",
            "\t\t\t}",
        ]
    out += ["\t\t}", ""]
    return text[:end] + "\n".join(out) + "\t" + text[end:]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--doom3", default=DEFAULT_DOOM3, help="Doom 3 install folder (holds base/pak000.pk4)")
    ap.add_argument("--openpr06", default=str(DEFAULT_OPENPR06), help="openPR06 install folder")
    ap.add_argument("--dll", default=str(HERE / "game" / "game_x64.dll"), help="patched game module")
    ap.add_argument("--no-install", action="store_true", help="only build into ./build")
    ap.add_argument("--no-maps", action="store_true", help="leave out the Doom 3 deathmatch maps")
    args = ap.parse_args()

    d3base = pathlib.Path(args.doom3) / "base"
    opr = pathlib.Path(args.openpr06)
    d3paks = pk4_list(d3base)
    if not d3paks:
        raise SystemExit(f"no Doom 3 pk4s in {d3base}")
    preypaks = pk4_list(opr / "base") + pk4_list(opr / "basepr")
    if not preypaks:
        raise SystemExit(f"no Prey pk4s in {opr / 'base'}")

    d3 = PakSet(d3paks)
    prey = PakSet(preypaks)
    r = Resolver(d3, prey)

    weapons = json.loads((CONTENT / "weapons.json").read_text())

    code_files = {}
    # 1. templated content
    for p in sorted(CONTENT.rglob("*")):
        if p.is_dir() or p.name in ("weapons.json", "mod.json", "hellportals.json"):
            continue
        rel = p.relative_to(CONTENT).as_posix()
        data = p.read_bytes()
        if p.suffix in (".def", ".script", ".fx", ".mtr", ".sndshd", ".prt", ".skin", ".cfg", ".lang"):
            data = r.template(data.decode("latin-1")).encode("latin-1")
        code_files[rel] = data

    # 2. player slots and ammo
    slot_lines = []
    ammo_lines = []
    for w in weapons["weapons"]:
        s = w["slot"]
        slot_lines += [kv(f"def_weapon{s}", w["weaponobj"]), kv(f"weapon{s}_best", w.get("best", 1)),
                       kv(f"weapon{s}_cycle", 1), kv(f"weapon{s}_toggle", 0),
                       kv(f"weapon{s}_allowempty", w.get("allowempty", 0)), kv(f"weapon{s}_key", w["key"])]
        if w["name"] == "soulcube":
            slot_lines.append(kv("soulcube_weapon", s))
    slot_lines.append(kv("snd_soulcube_ready", r.sound("soulcube_energize")))

    # weapon wheel: the outer ring's weapons and Doom 3's HUD icons for them
    by_name = {w["name"]: w for w in weapons["weapons"]}
    ring = [by_name[n] for n in weapons["wheel_outer"]]
    icons = []
    for w in ring:
        src = f"guis/assets/hud/icons/{w['icon']}.tga"
        dst = f"textures/interface/icons/d3w_{w['icon']}"
        r.files[dst + ".tga"] = d3.read(src)
        icons.append(dst)
    slot_lines.append(kv("weaponwheel_outer", " ".join(str(w["slot"]) for w in ring)))
    slot_lines.append(kv("weaponwheel_icons", " ".join(icons)))
    # next/prev weapon follow the weapon bar: Prey's slots, then the Doom 3 row
    order = list(range(16)) + [w["slot"] for w in ring]
    order += [w["slot"] for w in weapons["weapons"] if w["slot"] not in order]
    slot_lines.append(kv("weapon_order", " ".join(map(str, order))))
    if not (CONTENT / "guis" / "hud" / "weapon_wheel.rui").exists():
        raise SystemExit("content/guis/hud/weapon_wheel.rui is missing: run game/build_weapon_wheel.py")

    # weapon bar: a second row under the HUD's weapon switch icons, in wheel order
    for frag, layout in WEAPON_BAR.items():
        text = prey.read(frag).decode("latin-1")
        code_files[frag] = weapon_bar(text, ring, layout, r.files).encode("latin-1")

    # armor: a bar and a count beside the health figure, while there is armor.
    # A gui of its own, which the game module draws over the HUD: a save holds
    # the HUD's windows, and one more window there would stop every earlier
    # save from loading
    code_files["guis/d3w_armor.gui"] = ARMOR_HUD.encode("latin-1")

    # reload on R, as in Doom 3: openPR06's default bindings (run after Prey's
    # default.cfg on a first launch and by Options > Reset Defaults > Controls)
    # with Doom 3's reload key added. Prey's default.cfg leaves R unbound.
    binds = prey.read("openpr06_bindings.cfg")
    nl = b"\r\n" if b"\r\n" in binds else b"\n"
    binds = binds.rstrip(b"\r\n") + nl + nl + nl.join([
        b"// d3weapons: Doom 3's reload key.",
        b"bind\tr\t\t\t\t_impulse13\t\t\t\t// Reload",
    ]) + nl
    code_files["openpr06_bindings.cfg"] = binds

    for a in weapons["ammo"]:
        ammo_lines.append(kv(f"max_{a['name']}", a["max"]))

    player = prey.read("def/player.def").decode("latin-1")
    player = inject_into_entitydefs(player, '"def_weapon1"', slot_lines)
    player = inject_into_entitydefs(player, '"max_ammo_rifle"', ammo_lines)
    code_files["def/player.def"] = player.encode("latin-1")

    ammodef = prey.read("def/ammo.def").decode("latin-1")
    ammodef = inject_into_entitydefs(ammodef, "ammo_types", [kv(a["name"], a["index"]) for a in weapons["ammo"]])
    ammodef = inject_into_entitydefs(ammodef, "ammo_names", [kv(a["name"], a["label"]) for a in weapons["ammo"]])
    code_files["def/ammo.def"] = ammodef.encode("latin-1")

    # 3. script include
    main_script = prey.read("script/prey_main.script").decode("latin-1")
    anchor = '#include "script/weapon_hiderweapon.script"'
    if anchor not in main_script:
        raise SystemExit("prey_main.script: weapon include anchor not found")
    main_script = main_script.replace(anchor, anchor + '\n#include "script/d3w_weapons.script"\t// d3weapons', 1)
    code_files["script/prey_main.script"] = main_script.encode("latin-1")

    # 4. third-person anims: the marine's, retargeted onto Prey's player skeleton
    rtg = retarget.Retargeter(d3.read(retarget.D3_MESH).decode("latin-1"), prey.read(retarget.PREY_MESH).decode("latin-1"),
                              prey.read(retarget.PREY_IDLE).decode("latin-1"))
    attachers = {}
    for w in weapons["weapons"]:
        d = r.d3decls.get("entitydef", {}).get(dkey("weapon_" + w["name"]))
        m = re.search(r'"joint_attach"\s+"([^"]+)"', d.body) if d else None
        attachers[w["name"]] = m.group(1) if m else None
    marine = r.d3decls.get("model", {}).get(dkey(retarget.D3_MODEL))
    if marine is None:
        raise SystemExit(f"Doom 3 model {retarget.D3_MODEL} not found")
    read_d3 = lambda path: d3.read(path).decode("latin-1")
    anim_files, anim_lines = retarget.build(rtg, read_d3, marine.body, attachers)
    r.files.update(anim_files)
    mpmodels = prey.read("def/mpmodels.def").decode("latin-1")
    mpmodels = inject_into_decl(mpmodels, "model", retarget.PREY_MODEL, anim_lines)
    # Doom 3's marine as a multiplayer character, on Prey's multiplayer skeleton
    fit = mpmarine.Fit(read_d3(mpmarine.D3_MP_MESH), prey.read(mpmarine.PREY_MESH).decode("latin-1"))
    hidden = mpmarine.hidden_by(r.d3decls["skin"][dkey(mpmarine.D3_MP_SKIN)].body)
    r.files[mpmarine.OUT_MESH] = r.md5mesh(fit.mesh(read_d3(mpmarine.D3_MP_MESH), hidden).encode("latin-1"))
    base = next(d for d in parse_decls(mpmodels, "entitydef", "") if d.type == "model" and d.name.lower() == mpmarine.PREY_MODEL.lower())
    read_anim = lambda path: (r.files[path] if path in r.files else prey.read(path)).decode("latin-1")
    marine_body, marine_files = mpmarine.model_decl(fit, base.body, read_anim)
    r.files.update(marine_files)
    mtr, skins, more_models, marine_lines, strings, skin = mpmarine.characters(
        r.material, lambda name: r.out_decls["material"][name],
        lambda name: r.preydecls["material"][dkey(name)].body)
    code_files["materials/d3w_marine.mtr"] = mtr.encode("latin-1")
    code_files["skins/d3w_marine.skin"] = skins.encode("latin-1")
    for lang, text in strings.items():
        code_files[f"strings/{lang}_d3w_characters.lang"] = text.encode("latin-1")
    marine_body = marine_body.rstrip()[:-1].rstrip() + f"\n\tskin\t\t\t\t\t\t\t\t{skin}\n}}"
    mpmodels += f"\n\n// d3weapons: Doom 3's marine (marine.py)\nmodel {mpmarine.MODEL} {marine_body}\n\n{more_models}"
    code_files["def/mpmodels.def"] = mpmodels.encode("latin-1")
    # singleplayer Tommy has his own mesh, so his copies are built for it
    sp_rtg = retarget.Retargeter(read_d3(retarget.D3_MESH), prey.read(retarget.PREY_SP_MESH).decode("latin-1"),
                                 prey.read(retarget.PREY_SP_IDLE).decode("latin-1"))
    sp_files, sp_lines = retarget.build(sp_rtg, read_d3, marine.body, attachers, retarget.SP_ANIM_DIR)
    r.files.update(sp_files)
    player = code_files["def/player.def"].decode("latin-1")
    player = inject_into_decl(player, "model", retarget.PREY_SP_MODEL, sp_lines)
    # Doom 3's armor limits: 125 in singleplayer, 200 in multiplayer
    player = inject_into_decl(player, "entitydef", "player_tommy", [kv("maxarmor", 125)])
    # Doom 3's fists from the start of the campaign: idPlayer::RestorePersistantInfo
    # gives the def's "weapon" list on every level, so they are never lost for
    # long. The list player_tommy inherits from player_base goes on; player_tommy_mp
    # has its own.
    base_weapons = player_base_weapons(player)
    player = inject_into_decl(player, "entitydef", "player_tommy",
                              [kv("weapon", ",".join(base_weapons + ["weaponobj_d3_fists"]))])
    # Doom 3's powerups (the game module's d3w_powerups.cpp): the player's
    # sounds for them, the invisibility shimmer and the berserk view
    player = inject_into_decl(player, "entitydef", "player_tommy", [
        kv("snd_berserk_third", r.sound("player_sounds_berserk")),
        kv("snd_invisibility", r.sound("invisibility_pickup")),
        kv("snd_megahealth", r.sound("megasphere_pickup")),
        kv("mtr_d3w_invisibility", "models/d3w/invisibility"),	# content/materials/d3w.mtr
        kv("mtr_d3w_berserk", "textures/decals/d3w_berserkview"),	# content/materials/d3w.mtr
    ])
    player = inject_into_decl(player, "entitydef", "player_tommy_mp", [kv("maxarmor", 200)])
    # the marine's colors in the multiplayer character list (marine.py), with
    # portraits made from Doom 3's marine face in Prey's portrait frame
    portrait_files, portrait_lines = mpmarine.portraits(d3.read(mpmarine.D3_FACE), prey.read(mpmarine.PREY_FRAME))
    r.files.update(portrait_files)
    player = inject_into_decl(player, "entitydef", "player_tommy_mp", marine_lines + portrait_lines)
    code_files["def/player.def"] = player.encode("latin-1")

    # 5. Doom 3's monsters, on their own scripts (monsters.py)
    mi = import_maps.MapImporter(r, dkey)
    monster_code, main_script = monsters.import_monsters(r, mi, d3, main_script)
    code_files.update(monster_code)
    code_files["script/prey_main.script"] = main_script.encode("latin-1")

    # 6. hell portals: arenas in Doom 3's hell (hellportals.py)
    # The arenas' gui scripts aren't included from prey_main.script: the game
    # module compiles a trip's when its host map loads, so the program every
    # save checks stays the same.
    bosses = monsters.import_bosses(r, mi, d3)
    trip_files, trip_code, report = hellportals.import_hellportals(r, d3, mi, CONTENT / "hellportals.json", bosses)
    # the AAS sizes a map may have: the Cyberdemon's too, which only the
    # trip into hellhole bakes in (a map without that file loads quietly)
    aas_def = prey.read("def/aas.def").decode("latin-1")
    aas_types = parse_decls(aas_def, "entitydef", "")
    used = next(d for d in aas_types if d.type == "entitydef" and d.name.lower() == "aas_types")
    count = len(re.findall(r'"type\d+"', used.body))
    code_files["def/aas.def"] = inject_into_decl(aas_def, "entitydef", "aas_types",
                                                 [kv(f"type{count + 1 + i}", ext.lstrip("."))
                                                  for i, ext in enumerate(hellportals.BOSS_AAS_EXTS)]).encode("latin-1")
    r.files.update(trip_files)
    code_files.update(trip_code)
    # earlier builds' arenas were in other Doom 3 maps; saves made with them
    # compile their gui scripts again on load, so those ship on unchanged
    legacy = hellportals.legacy_gui_scripts([opr / MOD_DIR_NAME / "pak001_d3w_code.pk4",
                                             OUT / MOD_DIR_NAME / "pak001_d3w_code.pk4"], code_files)
    code_files.update(legacy)
    if legacy:
        report.append("hell portals: earlier builds' gui scripts kept for their saves: " + ", ".join(sorted(legacy)))
    for line in report:
        print(line)

    # 7. Doom 3's deathmatch maps (their entityDefs go with the monsters' and
    # the hell portal maps')
    if not args.no_maps:
        map_files, map_code, report = import_maps.import_maps(r, d3, dkey, mi)
        r.files.update(map_files)
        code_files.update(map_code)
        for line in report:
            print(line)
    else:
        code_files["def/d3w_maps.def"] = mi.emit_defs().encode("latin-1")

    # the items' respawning skins (needs every def and model in place)
    respawning_skins(r, code_files)

    # 8. imported decls
    asset_files = dict(r.files)
    asset_files.update(r.emit_decl_files())
    # and the guis of earlier builds' arenas, which saves made in them need
    legacy = hellportals.legacy_assets([opr / MOD_DIR_NAME / "pak000_d3w_assets.pk4",
                                        OUT / MOD_DIR_NAME / "pak000_d3w_assets.pk4"], asset_files, code_files)
    asset_files.update(legacy)
    if legacy:
        print(f"hell portals: earlier builds' arena guis kept for their saves: {len(legacy)} files")

    if r.missing:
        print("\nWARNING: not found in Doom 3 data (left as-is):")
        for m in sorted(set(r.missing)):
            print("  ", m)

    # 9. write
    if OUT.exists():
        shutil.rmtree(OUT)
    mod = OUT / MOD_DIR_NAME
    mod.mkdir(parents=True)

    def write_pk4(path, files, store_ext=(".ogg", ".jpg", ".dds")):
        with zipfile.ZipFile(path, "w") as z:
            for name in sorted(files):
                comp = zipfile.ZIP_STORED if name.lower().endswith(store_ext) else zipfile.ZIP_DEFLATED
                z.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), files[name], compress_type=comp)

    write_pk4(mod / "pak000_d3w_assets.pk4", asset_files)
    write_pk4(mod / "pak001_d3w_code.pk4", code_files)
    shutil.copy2(CONTENT / "mod.json", mod / "mod.json")
    dll = pathlib.Path(args.dll)
    if dll.exists():
        shutil.copy2(dll, mod / "game_x64.dll")
    else:
        print(f"WARNING: game module not found at {dll}; build it with game/build_dll.ps1")

    size = sum(len(v) for v in asset_files.values())
    print(f"\nbuilt {mod}: {len(asset_files)} asset files ({size / 1e6:.1f} MB), {len(code_files)} code files")

    if not args.no_install:
        dest = opr / MOD_DIR_NAME
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(mod, dest)
        print(f"installed to {dest}")


if __name__ == "__main__":
    main()
