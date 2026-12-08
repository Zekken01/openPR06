"""Doom 3's multiplayer marine as a Prey multiplayer character.

Prey's multiplayer characters all share one skeleton (tommy.md5mesh's 61
joints), so every anim, the leg IK, the ragdoll, the damage zones and the
weapon joint work on any of them, and a player can switch between them in a
game. The marine joins them on that skeleton rather than his own:

1. Fit: Prey's skeleton is posed like the marine's bind pose (each mapped bone
   turned to point where the marine's does, as retarget.py does), and each
   mapped joint moved onto the marine joint it stands for. The fitted skeleton
   has Prey's joints and the marine's proportions.
2. Mesh: every vertex weight moves from its Doom 3 joint to the Prey joint
   that takes that joint's place, keeping the vertex where it was. The mesh
   is the marine's, unchanged, on Prey's joints.
3. Anims: an md5anim carries its skeleton's bone lengths, so each of the
   player model's anims gets a copy whose joint offsets are moved by the
   difference between the fitted skeleton and Prey's. Rotations stay as they
   are: the marine moves as Prey's characters do, at his own size.

Matrices are idTech4's row-vector form, as in retarget.py.
"""

import math
import re

import retarget as R

D3_MP_MESH = "models/md5/characters/npcs/playermoves/mpplayer.md5mesh"
D3_MP_MODEL = "model_mp_marine"
D3_MP_SKIN = "skins/characters/player/marine_mp"
MP_SLOT = 19		# player_tommy_mp's model_mp<N>: Prey's characters use 0 to 18
PREY_MESH = R.PREY_MESH
PREY_MODEL = R.PREY_MODEL
OUT_DIR = "models/player/multiplayer/d3w_marine"
OUT_MESH = OUT_DIR + "/marine.md5mesh"
MODEL = "model_multiplayer_d3w_marine"

# Prey joint <- the Doom 3 joint it is fitted onto, with the bones that line
# the two up (as retarget.JOINT_MAP). The spine, arms, hands and head come
# from retarget.py; the hips and legs are added here.
LEGS = []
for s in "LR":
    LEGS += [
        (f"{s}upleg", f"{s}upleg",  (f"{s}knee",),  (f"{s}loleg",),   None),
        (f"{s}knee",  f"{s}loleg",  (f"{s}ankle",), (f"{s}ankle_r",), None),
        (f"{s}ankle", f"{s}ankle_r", (f"{s}toe_r",), (f"{s}ball_r",),  None),
        (f"{s}toe_r", f"{s}ball_r", None,           None,             None),
    ]
FIT_MAP = [
    ("origin", "origin", None, None, None),
    ("Waist",  "Body2",  None, None, None),
    ("hip",    "Hips",   None, None, None),
] + LEGS + R.JOINT_MAP

# Doom 3 joints whose vertices follow a Prey joint other than the one their
# nearest fitted ancestor stands for
WEIGHT_OVERRIDE = {
    "Luparm_orbit": "Lshldr", "Ruparm_orbit": "Rshldr",
    "loneckcontrol": "b3", "loneckadjust": "b3", "Loneck": "b3",
    "neckcontrol": "neck", "headcontrol": "neck", "Head": "neck",
    "jawcontrol": "neck", "jawadjust": "neck", "Jaw": "neck",
}

VEC = R.VEC


def rot_z(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return [[c, s, 0.0], [-s, c, 0.0], [0.0, 0.0, 1.0]]	# row-vector: v * m turns v by deg


class Fit:
    def __init__(self, d3_mesh_text, prey_mesh_text):
        self.src = s = R.Skeleton(d3_mesh_text)
        self.dst = d = R.Skeleton(prey_mesh_text)
        # face the marine the way Prey's skeleton faces: his left along +y
        left = R.vsub(s.pos[s.index["Lupleg"]], s.pos[s.index["Rupleg"]])
        self.turn = rot_z(90.0 - math.degrees(math.atan2(left[1], left[0])))
        s.pos = [R.vmul(p, self.turn) for p in s.pos]
        s.rot = [R.mul(r, self.turn) for r in s.rot]
        self._align()
        self._fit()
        self._weights()

    def _align(self):
        """Prey's skeleton bent into the marine's bind pose (Prey's bone lengths)."""
        d, s = self.dst, self.src
        pos = [p[:] for p in d.pos]
        rot = [[r[:] for r in m] for m in d.rot]
        children = {i: d.subtree(d.names[i]) for i in range(len(d.names))}

        def point(skel_pos, index, names):
            pts = [skel_pos[index[n]] for n in names]
            return [sum(p[k] for p in pts) / len(pts) for k in range(3)]

        def turn(j, r):
            pivot = pos[j]
            for k in children[j]:
                pos[k] = R.vadd(pivot, R.vmul(R.vsub(pos[k], pivot), r))
                rot[k] = R.mul(rot[k], r)

        for dname, sname, dend, send, across in FIT_MAP:
            j = d.index[dname]
            if dend is None:
                continue
            want = R.vsub(point(s.pos, s.index, send), s.pos[s.index[sname]])
            turn(j, R.rot_between(R.vsub(point(pos, d.index, dend), pos[j]), want))
            if across:
                (da, db), (sa, sb) = across
                have = R.vsub(point(pos, d.index, db), point(pos, d.index, da))
                goal = R.vsub(point(s.pos, s.index, sb), point(s.pos, s.index, sa))
                turn(j, R.twist_onto(R.norm(want), have, goal))
        self.al_pos, self.al_rot = pos, rot

    def _fit(self):
        """Mapped joints onto their marine joints; the rest keep their offsets."""
        d, s = self.dst, self.src
        anchor = {}
        for dname, sname, *_ in FIT_MAP:
            anchor.setdefault(d.index[dname], s.index[sname])
        self.anchor = anchor
        pos = []
        for i, p in enumerate(d.parents):
            if i in anchor:
                pos.append(s.pos[anchor[i]][:])
            else:
                pos.append(R.vadd(pos[p], R.vsub(self.al_pos[i], self.al_pos[p])))
        self.pos, self.rot = pos, self.al_rot
        # joint offsets, local to the parent: fitted and Prey's own
        self.delta = []
        for i, p in enumerate(d.parents):
            if p < 0:
                self.delta.append([0.0, 0.0, 0.0])
                continue
            fit = R.vmul(R.vsub(pos[i], pos[p]), R.tr(self.rot[p]))
            prey = R.vmul(R.vsub(self.al_pos[i], self.al_pos[p]), R.tr(self.al_rot[p]))
            self.delta.append(R.vsub(fit, prey))

    def _weights(self):
        """Each Doom 3 joint -> the Prey joint its vertices follow."""
        d, s = self.dst, self.src
        by_src = {}
        for dname, sname, *_ in FIT_MAP:
            by_src.setdefault(sname, dname)
        self.wmap = []
        for i, name in enumerate(s.names):
            j = i
            while s.names[j] not in by_src and s.parents[j] >= 0:
                j = s.parents[j]
            target = WEIGHT_OVERRIDE.get(name, by_src.get(s.names[j], "origin"))
            self.wmap.append(d.index[target])

    # -- mesh -------------------------------------------------------------------
    def mesh(self, text, drop=()):
        """The marine's md5mesh on the fitted Prey skeleton, without the meshes
        whose shader is in drop (lower case)."""
        d, s = self.dst, self.src
        out = ["MD5Version 10", 'commandline "d3weapons marine.py"', "",
               f"numJoints {len(d.names)}"]
        meshes = [m for m in re.findall(r"\bmesh\s*\{(.*?)\n\s*\}", text, re.S)
                  if re.search(r'shader\s+"([^"]*)"', m).group(1).lower() not in drop]
        out += [f"numMeshes {len(meshes)}", "", "joints {"]
        for i, name in enumerate(d.names):
            q = R.m2q(self.rot[i])
            out.append('\t"%s"\t%d ( %.6f %.6f %.6f ) ( %.6f %.6f %.6f )' % (name, d.parents[i], *self.pos[i], *q[:3]))
        out.append("}")
        for body in meshes:
            out.append("")
            out += self._mesh_block(body)
        return "\n".join(out) + "\n"

    def _mesh_block(self, body):
        s = self.src
        shader = re.search(r'shader\s+"([^"]*)"', body).group(1)
        verts = [(int(a), b, c, int(e), int(f)) for a, b, c, e, f in
                 re.findall(r"vert\s+(\d+)\s+\(\s*(\S+)\s+(\S+)\s*\)\s+(\d+)\s+(\d+)", body)]
        tris = re.findall(r"tri\s+\d+\s+(\d+)\s+(\d+)\s+(\d+)", body)
        weights = [(int(j), float(b), [float(x) for x in (px, py, pz)]) for j, b, px, py, pz in
                   re.findall(r"weight\s+\d+\s+(\d+)\s+(\S+)\s+\(\s*(\S+)\s+(\S+)\s+(\S+)\s*\)", body)]
        out_w = []
        out_v = []
        for idx, u, v, start, count in verts:
            groups = {}
            for j, bias, off in weights[start:start + count]:
                world = R.vadd(s.pos[j], R.vmul(off, s.rot[j]))
                k = self.wmap[j]
                g = groups.setdefault(k, [0.0, [0.0, 0.0, 0.0]])
                g[0] += bias
                g[1] = R.vadd(g[1], [x * bias for x in world])
            first = len(out_w)
            for k, (bias, acc) in groups.items():
                world = [x / bias for x in acc] if bias else acc
                off = R.vmul(R.vsub(world, self.pos[k]), R.tr(self.rot[k]))
                out_w.append((k, bias, off))
            out_v.append((idx, u, v, first, len(groups)))
        lines = ["mesh {", f'\tshader "{shader}"', "", f"\tnumverts {len(out_v)}"]
        lines += [f"\tvert {i} ( {u} {v} ) {a} {b}" for i, u, v, a, b in out_v]
        lines += ["", f"\tnumtris {len(tris)}"]
        lines += [f"\ttri {n} {a} {b} {c}" for n, (a, b, c) in enumerate(tris)]
        lines += ["", f"\tnumweights {len(out_w)}"]
        lines += ["\tweight %d %d %.6f ( %.6f %.6f %.6f )" % (n, k, b, *o) for n, (k, b, o) in enumerate(out_w)]
        lines.append("}")
        return lines

    # -- anims ------------------------------------------------------------------
    def anim(self, text):
        """A copy of one of Prey's player anims with the marine's bone lengths."""
        a = R.Anim(text)
        if a.names != self.dst.names:
            raise SystemExit("a player anim's joints differ from Prey's multiplayer skeleton")
        base = [row[:] for row in a.base]
        frames = [row[:] for row in a.frames]
        for i, (_, _, flags, start) in enumerate(a.hier):
            dlt = self.delta[i]
            if not any(dlt):
                continue
            for c in range(3):
                base[i][c] += dlt[c]
            k = start
            for bit in range(6):
                if flags & (1 << bit):
                    if bit < 3:
                        for f in frames:
                            f[k] += dlt[bit]
                    k += 1
        # the text around the numbers stays as it was
        text = re.sub(r"baseframe\s*\{.*?\}", lambda m: "baseframe {\n" + "".join(
            "\t( %.6f %.6f %.6f ) ( %.6f %.6f %.6f )\n" % tuple(b) for b in base) + "}", text, count=1, flags=re.S)
        it = iter(frames)
        text = re.sub(r"(frame\s+\d+\s*\{).*?\}", lambda m: m.group(1) + "\n\t" + " ".join(
            "%.6f" % x for x in next(it)) + "\n}", text, flags=re.S)
        return text


def hidden_by(skin_body):
    """The surfaces a Doom 3 skin hides (maps to nodraw), lower case. The
    marine's mesh also holds his powerup glows, a skeleton and a neck stump,
    which his skins switch on and off; Prey's death and spirit skins draw every
    surface, so the ones his default skin hides are left out of the mesh."""
    body = re.sub(r"//[^\n]*", "", skin_body)
    return {a.lower() for a, b in re.findall(r"(\S+)\s+(\S+)", body.strip("{} \t\r\n"))
            if b.lower() == "textures/common/nodraw"}


def anim_paths(model_body):
    """The md5anim paths a model decl names."""
    body = re.sub(r"//[^\n]*", "", model_body)
    paths = []
    for m in re.finditer(r"\banim\s+\w+\s+([^\n{]+)", body):
        for p in m.group(1).split(","):
            p = p.strip()
            if p.lower().endswith(".md5anim") and p not in paths:
                paths.append(p)
    return paths


def model_decl(fit, prey_body, read):
    """The marine's model decl and its files: Prey's multiplayer model, every
    anim copied for the marine's proportions. read(path) -> md5anim text."""
    files = {}
    rename = {}
    for p in anim_paths(prey_body):
        new = OUT_DIR + "/anim/" + p.split("/anim/", 1)[-1] if "/anim/" in p else OUT_DIR + "/anim/" + p.rsplit("/", 1)[-1]
        rename[p] = new
        files[new] = fit.anim(read(p)).encode("latin-1")
    body = prey_body
    for old in sorted(rename, key=len, reverse=True):
        body = body.replace(old, rename[old])
    body = re.sub(r"(\bmesh\s+)\S+", lambda m: m.group(1) + OUT_MESH, body, count=1)
    return body, files


# ---------------------------------------------------------------------------
# characters: Doom 3's five marine colors, each a character of its own
# ---------------------------------------------------------------------------

D3_BODY = "models/characters/male_npc/marine/marine"
D3_HELMET = "models/characters/sarge2/helmet"
# (name suffix, menu name, body material, helmet material): Doom 3's
# marine_mp skins and their colored marine_mp_<color> versions
VARIANTS = [
    ("",       "Doom Marine",          D3_BODY,                                D3_HELMET),
    ("red",    "Doom Marine (Red)",    "models/characters/male_npc/marine/mp1", "models/characters/male_npc/marine/h_mp1"),
    ("green",  "Doom Marine (Green)",  "models/characters/male_npc/marine/mp4", "models/characters/male_npc/marine/h_mp4"),
    ("blue",   "Doom Marine (Blue)",   "models/characters/male_npc/marine/mp2", "models/characters/male_npc/marine/h_mp2"),
    ("yellow", "Doom Marine (Yellow)", "models/characters/male_npc/marine/mp3", "models/characters/male_npc/marine/h_mp3"),
]
STR_BASE = 79150	# the menu names' string ids
# Prey's multiplayer player material (its rifle-scope and damage stages) and
# the spirit-walk body's (wisps and deathwalk flashes): the marine's are
# made from these with his own textures
PREY_MP_MATERIAL = "models/player/tommy_liquid/tommy_liquid_body/tommy_liquid_body_mp"
PREY_PROXY_MATERIAL = "models/player/tommybody_proxy"
LANGUAGES = ("english", "french", "german", "italian", "spanish")


def _uncomment(text):
    return re.sub(r"//[^\n]*", "", re.sub(r"/\*.*?\*/", "", text, flags=re.S))


def _stages(body):
    """(start, end) of each top-level stage in a material body (outer braces included)."""
    out, depth, start = [], 0, None
    for i, c in enumerate(body):
        if c == "{":
            depth += 1
            if depth == 2:
                start = i
        elif c == "}":
            if depth == 2:
                out.append((start, i + 1))
            depth -= 1
    return out


def _maps(body):
    """A material's diffuse, bump and specular map expressions."""
    body = _uncomment(body)
    found = {}
    for kind in ("diffusemap", "bumpmap", "specularmap"):
        m = re.search(r"(?im)^\s*" + kind + r"\s+(.+?)\s*$", body)
        if m:
            found[kind] = m.group(1)
    for s, e in _stages(body):
        st = body[s:e]
        b = re.search(r"(?i)\bblend\s+(diffusemap|bumpmap|specularmap)\b", st)
        m = re.search(r"(?im)^\s*map\s+(.+?)\s*$", st)
        if b and m:
            found.setdefault(b.group(1).lower(), m.group(1))
    return found


def mp_material(d3_body, prey_mp_body):
    """A Doom 3 marine material with Prey's multiplayer stages: the glow in the
    rifle's scope and the damage flash. Doom 3's burning-corpse stage (on parm7,
    which Prey uses for other things) is left out."""
    body = d3_body
    for s, e in reversed(_stages(body)):
        if "parm7" in body[s:e]:
            body = body[:s] + body[e:]
    prey = prey_mp_body
    extra = [prey[s:e] for s, e in _stages(prey) if "scopeView" in prey[s:e] or "mp_damageoverlay" in prey[s:e]]
    if len(extra) != 2:
        raise SystemExit(f"{PREY_MP_MATERIAL}: its scope and damage stages not found")
    close = body.rstrip().rfind("}")
    return body[:close] + "\t" + "\n\t".join(extra) + "\n}"


def proxy_material(d3_body, prey_proxy_body):
    """Prey's spirit-walk body material with a Doom 3 marine material's textures."""
    maps = _maps(d3_body)
    body = re.sub(r"(?im)^\s*renderbump\b[^\n]*\n", "", prey_proxy_body)
    edits = []
    for s, e in _stages(body):
        st = body[s:e]
        b = re.search(r"(?i)\bblend\s+(diffusemap|bumpmap)\b", st)
        m = re.search(r"(?im)^(\s*map\s+)(.+?)\s*$", st)
        if b and m and b.group(1).lower() in maps:
            edits.append((s + m.start(2), s + m.end(2), maps[b.group(1).lower()]))
    m = re.search(r"(?im)^(\s*specularmap\s+)(.+?)\s*$", body)
    if m and "specularmap" in maps:
        edits.append((m.start(2), m.end(2), maps["specularmap"]))
    for s, e, new in sorted(edits, reverse=True):
        body = body[:s] + new + body[e:]
    return body


def characters(material, material_body, prey_material_body):
    """The marine's colors as Prey multiplayer characters.

    material(d3 name) imports a Doom 3 material and returns its name in the mod;
    material_body(name in the mod) and prey_material_body(prey name) give
    bodies. Returns the material file, the skin file, the model decls after the
    first (which model_decl builds), player_tommy_mp's lines and the string
    tables ({language: text})."""
    prey_mp = prey_material_body(PREY_MP_MATERIAL)
    prey_proxy = prey_material_body(PREY_PROXY_MATERIAL)
    body_surface, helmet_surface = material(D3_BODY), material(D3_HELMET)
    mtr, skins, models, lines, strings = [], [], [], [], []
    for i, (suffix, label, d3_body, d3_helmet) in enumerate(VARIANTS):
        tag = "marine" + ("_" + suffix if suffix else "")
        names = {}
        for part, d3_name in (("body", d3_body), ("helmet", d3_helmet)):
            src = material_body(material(d3_name))
            names[part] = f"models/d3w/mp/{tag}_{part}"
            mtr.append(f"{names[part]}\n{mp_material(src, prey_mp)}\n")
            mtr.append(f"{names[part]}_proxy\n{proxy_material(src, prey_proxy)}\n")
        skin = f"skins/d3w/{tag}_mp"
        skins.append(f"{skin}\n{{\n\t{body_surface}\t{names['body']}\n\t{helmet_surface}\t{names['helmet']}\n}}\n")
        skins.append(f"{skin}_spirit\n{{\n\t{body_surface}\t{names['body']}_proxy\n\t{helmet_surface}\t{names['helmet']}_proxy\n}}\n")
        model = MODEL + ("_" + suffix if suffix else "")
        if suffix:
            models.append(f"model {model}\n{{\n\tinherit\t\t{MODEL}\n\tskin\t\t{skin}\n}}\n")
        n = MP_SLOT + i
        lines += [f'"model_mp{n}"\t\t"{model}"', f'"skin_mpspirit{n}"\t\t"{skin}_spirit"',
                  f'"text_modelName{n}"\t\t"#str_{STR_BASE + i}"']
        strings.append(f'\t"#str_{STR_BASE + i}"\t"{label}"')
    hdr = "// generated by build_mod.py (marine.py) from your Doom 3 and Prey installs. Do not edit.\n\n"
    table = "// string table\n// d3weapons: the Doom 3 multiplayer characters (marine.py)\n\n{\n" + "\n".join(strings) + "\n}\n"
    return (hdr + "\n".join(mtr), hdr + "\n".join(skins), "\n".join(models), lines,
            {lang: table for lang in LANGUAGES}, f"skins/d3w/marine_mp")


# ---------------------------------------------------------------------------
# menu portraits: Doom 3's marine face in the frame of Prey's portraits
# ---------------------------------------------------------------------------

D3_FACE = "guis/assets/marscity/marine2a.tga"
PREY_FRAME = "guis/assets/menu/players/tommy.tga"
PORTRAIT_DIR = "guis/assets/menu/players"
TEAM_COLORS = {"red": (230, 60, 50), "green": (70, 200, 70), "blue": (70, 120, 240), "yellow": (240, 210, 60)}


def read_tga(data):
    """(width, height, [[(r, g, b, a)] rows, top row first]) of a true-color TGA."""
    idlen, cmtype, itype = data[0], data[1], data[2]
    w, h = int.from_bytes(data[12:14], "little"), int.from_bytes(data[14:16], "little")
    bpp, desc = data[16], data[17]
    if cmtype or itype not in (2, 10) or bpp not in (24, 32):
        raise SystemExit("unsupported TGA")
    n = bpp // 8
    pos = 18 + idlen
    px = []
    if itype == 2:
        raw = data[pos:pos + w * h * n]
        px = [raw[i:i + n] for i in range(0, len(raw), n)]
    else:
        while len(px) < w * h:
            c = data[pos]
            pos += 1
            count = (c & 0x7F) + 1
            if c & 0x80:
                px += [data[pos:pos + n]] * count
                pos += n
            else:
                px += [data[pos + i * n:pos + (i + 1) * n] for i in range(count)]
                pos += count * n
    rgba = [(p[2], p[1], p[0], p[3] if n == 4 else 255) for p in px[:w * h]]
    rows = [rgba[y * w:(y + 1) * w] for y in range(h)]
    if not desc & 0x20:		# bottom row first
        rows.reverse()
    return w, h, rows


def write_tga(w, h, rows):
    out = bytearray([0, 0, 2] + [0] * 9) + w.to_bytes(2, "little") + h.to_bytes(2, "little") + bytes([32, 0x28])
    for row in rows:
        for r, g, b, a in row:
            out += bytes((b, g, r, a))
    return bytes(out)


def _sample(w, h, rows, x, y):
    """Bilinear sample at a pixel position."""
    x, y = min(max(x, 0.0), w - 1.0), min(max(y, 0.0), h - 1.0)
    x0, y0 = int(x), int(y)
    x1, y1 = min(x0 + 1, w - 1), min(y0 + 1, h - 1)
    fx, fy = x - x0, y - y0
    out = []
    for c in range(3):
        top = rows[y0][x0][c] * (1 - fx) + rows[y0][x1][c] * fx
        bot = rows[y1][x0][c] * (1 - fx) + rows[y1][x1][c] * fx
        out.append(int(round(top * (1 - fy) + bot * fy)))
    return out


def portrait(face_tga, frame_tga, color=None):
    """Prey's portrait frame (its outer border, and its shape) around Doom 3's
    marine face; color tints the border."""
    fw, fh, face = read_tga(face_tga)
    w, h, frame = read_tga(frame_tga)
    border = 3
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            near_edge = any(frame[yy][xx][3] < 255
                            for yy in range(max(0, y - border), min(h, y + border + 1))
                            for xx in range(max(0, x - border), min(w, x + border + 1)))
            fr = frame[y][x]
            if near_edge or x < border or y < border or x >= w - border or y >= h - border:
                r, g, b, a = fr
                if color and a:
                    lum = (r + g + b) / (3 * 255)
                    r, g, b = (int(c * lum) for c in color)
                row.append((r, g, b, a))
            else:
                row.append((*_sample(fw, fh, face, (x + 0.5) * fw / w - 0.5, (y + 0.5) * fh / h - 0.5), 255))
        rows.append(row)
    return write_tga(w, h, rows)


def portraits(face_tga, frame_tga):
    """{image path: TGA bytes} and player_tommy_mp's portrait lines, one per color."""
    files, lines = {}, []
    for i, (suffix, *_rest) in enumerate(VARIANTS):
        path = f"{PORTRAIT_DIR}/d3w_marine" + ("_" + suffix if suffix else "")
        files[path + ".tga"] = portrait(face_tga, frame_tga, TEAM_COLORS.get(suffix))
        n = MP_SLOT + i
        lines += [f'"mtr_modelPortrait{n}"\t\t"{path}"', f'"mtr_modelPortraitThumb{n}"\t\t"{path}"']
    return files, lines
