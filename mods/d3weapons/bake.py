"""Baking a Doom 3 arena into a Prey map's compiled files (hellportals.py).

Prey keeps one map loaded at a time, and its portals join places in one map.
So a hell portal's arena goes into the Prey map the portal stands in, the way
Human Head's compiler put every level's deathwalk into it. openPR06 has no
map compiler, but a compiled map is text, and two of them join cleanly:

- The Doom 3 map moves along +x past the Prey map's far side ("offset"). A
  plane x = "split" between them becomes the top of a new tree over both: the
  .proc's area tree, the .cm's world collision tree and each AAS file's area
  tree. Its +x side is the Doom 3 map's old tree, its -x side the Prey map's.
- The Prey map's areas, portals, edges, faces, clusters and the rest keep their
  numbers: savegames and the level's scripts name them. The Doom 3 map's come
  after them, numbered on, and leave out their dummy entry 0. In the .proc
  the whole Doom 3 map is one area with no portals, so the game portals,
  numbered after the map's portals, keep their numbers too.
- Every file keeps the Prey map's geometry checksum. The Doom 3 entities go
  into the Prey .map without their brushes, and that checksum is over brushes
  and patches only.

Brush models of entities are in their entity's own space, so only the world's
areas, collision and AAS move. The Doom 3 map's precomputed light shadows are
left out: the renderer makes its own.
"""
import math
import re

GAP = 4096.0          # room between the Prey map's far side and the Doom 3 map
ALIGN = 1024.0        # the offset is a multiple of this
WORLD = 120000.0      # stay this far inside the engine's 128k world

NUM = r"-?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
VEC3_RE = re.compile(rf"\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)")


def fmt(x):
    """A float as the engine's files write it: no exponent, no trailing zeros."""
    s = "%.10f" % x
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def block_end(text, start):
    """The index just past the } that closes the { at or after start."""
    i = text.index("{", start)
    depth = 0
    n = len(text)
    while i < n:
        c = text[i]
        if c == '"':
            i = text.index('"', i + 1)
        elif c == "/" and text.startswith("/*", i):
            i = text.index("*/", i + 2) + 1
        elif c == "/" and text.startswith("//", i):
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise ValueError("unclosed block")


# -- where the Doom 3 map goes -------------------------------------------------------------------
def min_max_x(text):
    """The x range of the ( x y z ) points in text."""
    lo, hi = float("inf"), float("-inf")
    for m in VEC3_RE.finditer(text):
        x = float(m.group(1))
        lo = min(lo, x)
        hi = max(hi, x)
    return lo, hi


def proc_min_max_x(text):
    """The x range of a .proc's surface vertices and portal points."""
    lo, hi = min_max_x(text)
    for m in PROC_VERT_RE.finditer(text):
        x = float(m.group(1))
        lo = min(lo, x)
        hi = max(hi, x)
    return lo, hi


def cm_min_max_x(text):
    """The x range of a .cm's world vertices (its polygons' edge lists look like points too)."""
    start = text.index("vertices", text.index('"worldMap"'))
    return min_max_x(text[start:block_end(text, start)])


def placement(prey_cm, prey_proc, d3_cm, d3_proc):
    """(offset x, split x): the Doom 3 map past the Prey map's far +x side."""
    prey_hi = max(cm_min_max_x(prey_cm)[1], proc_min_max_x(prey_proc)[1])
    d3_lo = min(cm_min_max_x(d3_cm)[0], proc_min_max_x(d3_proc)[0])
    d3_hi = max(cm_min_max_x(d3_cm)[1], proc_min_max_x(d3_proc)[1])
    off = math.ceil((prey_hi + GAP - d3_lo) / ALIGN) * ALIGN
    split = prey_hi + GAP / 2
    if d3_hi + off > WORLD:
        raise SystemExit(f"bake: the Doom 3 map would reach x {d3_hi + off:g}, past the world's edge")
    return off, split


# -- .proc -----------------------------------------------------------------------------------------
SECTION_RE = re.compile(r"(?m)^(model|shadowModel|interAreaPortals|nodes)\s*\{")
NUM_SURFACES_RE = re.compile(r"/\* numSurfaces = \*/\s*(\d+)")
MODEL_NAME_RE = re.compile(r'/\* name = \*/\s*"([^"]+)"')
PROC_VERT_RE = re.compile(rf"\(\s*({NUM})\s+({NUM})\s+({NUM})((?:\s+{NUM}){{5}})\s*\)")
IAP_RE = re.compile(r"/\* iap \d+ \*/\s*(\d+)\s+(-?\d+)\s+(-?\d+)\s+((?:\([^)]*\)\s*)+)")
PROC_NODE_RE = re.compile(r"/\* node \d+ \*/\s*\(\s*([^)]*)\)\s*(-?\d+)\s+(-?\d+)")


class Proc:
    def __init__(self, text):
        self.text = text
        self.models = []        # (name, start, end)
        self.shadows = []       # (start, end)
        self.iap = self.nodes = None
        for m in SECTION_RE.finditer(text):
            end = block_end(text, m.start())
            kind = m.group(1)
            if kind == "model":
                self.models.append((MODEL_NAME_RE.search(text, m.start(), end).group(1), m.start(), end))
            elif kind == "shadowModel":
                self.shadows.append((m.start(), end))
            elif kind == "interAreaPortals":
                self.iap = (m.start(), end)
            else:
                self.nodes = (m.start(), end)
        body = text[self.iap[0]:self.iap[1]]
        self.num_areas = int(re.search(r"numAreas = \*/\s*(\d+)", body).group(1))
        self.portals = [(int(n), int(a), int(b), [tuple(map(float, p)) for p in VEC3_RE.findall(pts)])
                        for n, a, b, pts in IAP_RE.findall(body)]
        self.tree = [(tuple(map(float, plane.split())), int(f), int(b))
                     for plane, f, b in PROC_NODE_RE.findall(text[self.nodes[0]:self.nodes[1]])]


def merge_proc(prey_text, d3_text, off, split, keep_areas, inline_names):
    """The Prey .proc with the Doom 3 one joined on.

    The Doom 3 map becomes one more area, with no portals of its own: the Prey
    map keeps its portal numbers, and the game portals numbered after them
    keep theirs, so a save made before the bake still matches them. The arena
    is small, so drawing it whole costs little.

    keep_areas: the Doom 3 areas whose surfaces stay (no one sees the rest).
    inline_names: {Doom 3 brush model name (lowercase): its new name}; brush
    models not named there are left out.
    """
    prey, d3 = Proc(prey_text), Proc(d3_text)
    base = prey.num_areas

    def move(m):
        x, y, z = (float(v) for v in m.group(1, 2, 3))
        return f"( {fmt(x + off)} {fmt(y)} {fmt(z)}{m.group(4)} )"

    surfaces, count, inline = [], 0, []
    for name, start, end in d3.models:
        if name.startswith("_area"):
            if int(name[5:]) in keep_areas:
                block = d3_text[start:end]
                head = NUM_SURFACES_RE.search(block)
                count += int(head.group(1))
                surfaces.append(PROC_VERT_RE.sub(move, block[head.end():block.rindex("}")]).strip("\n"))
        elif name.lower() in inline_names:
            inline.append(d3_text[start:end].replace(f'"{name}"', f'"{inline_names[name.lower()]}"', 1))
    models = [f'model {{ /* name = */ "_area{base}" /* numSurfaces = */ {count}\n\n'
              + "\n".join(surfaces) + "\n}"] + inline

    # the portals between areas: the Prey map's
    iap = [f"interAreaPortals {{ /* numAreas = */ {base + 1} /* numIAP = */ {len(prey.portals)}\n\n"
           "/* interAreaPortal format is: numPoints positiveSideArea negativeSideArea ( point) ... */\n"]
    for k, (n, a, b, pts) in enumerate(prey.portals):
        iap.append(f"/* iap {k} */ {n} {a} {b} " + " ".join(f"( {fmt(p[0])} {fmt(p[1])} {fmt(p[2])} )" for p in pts) + " \n")
    iap.append("}")

    # the area tree: node 0 splits the maps, the Prey map's tree from node 1
    first_d3 = 1 + len(prey.tree)
    nodes = [f"nodes {{ /* numNodes = */ {first_d3 + len(d3.tree)}\n\n"
             "/* node format is: ( planeVector ) positiveChild negativeChild */\n"
             "/* a child number of 0 is an opaque, solid area */\n"
             "/* negative child numbers are areas: (-1-child) */\n",
             f"/* node 0 */ ( 1 0 0 {fmt(-split)} ) {first_d3} 1\n"]
    k = 1
    for (a, b, c, d), f, bk in prey.tree:
        f, bk = (x + 1 if x > 0 else x for x in (f, bk))
        nodes.append(f"/* node {k} */ ( {fmt(a)} {fmt(b)} {fmt(c)} {fmt(d)} ) {f} {bk}\n")
        k += 1
    for (a, b, c, d), f, bk in d3.tree:
        f, bk = (x + first_d3 if x > 0 else (-1 - base if x < 0 else 0) for x in (f, bk))
        nodes.append(f"/* node {k} */ ( {fmt(a)} {fmt(b)} {fmt(c)} {fmt(d - a * off)} ) {f} {bk}\n")
        k += 1
    nodes.append("}")

    t = prey_text
    (i0, i1), (n0, n1) = prey.iap, prey.nodes
    pieces = sorted([(i0, i1, "\n\n".join(models) + "\n\n" + "".join(iap)), (n0, n1, "".join(nodes))])
    out, pos = [], 0
    for s, e, new in pieces:
        out += [t[pos:s], new]
        pos = e
    out.append(t[pos:])
    return "".join(out)


# -- .cm -----------------------------------------------------------------------------------------
CM_MODEL_RE = re.compile(r'collisionModel\s+"([^"]+)"\s*\{')
CM_EDGE_RE = re.compile(r"\(\s*(\d+)\s+(\d+)\s*\)\s*(\d+)\s+(\d+)")
CM_NODE_RE = re.compile(rf"\(\s*(-?\d+)\s+({NUM})\s*\)")
CM_POLY_RE = re.compile(
    rf"(\d+)\s*\(([-\d\s]*)\)\s*\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*({NUM})\s*"
    rf"\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*(\"[^\"]*\")")
CM_BRUSH_RE = re.compile(
    rf"(\d+)\s*\{{((?:\s*\(\s*{NUM}\s+{NUM}\s+{NUM}\s*\)\s*{NUM})*)\s*\}}\s*"
    rf"\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*(\"[^\"]*\"|-?\d+)")
CM_PLANE_RE = re.compile(rf"\(\s*({NUM})\s+({NUM})\s+({NUM})\s*\)\s*({NUM})")


def cm_models(text):
    """[(name, start, end)] of a .cm's collision models."""
    out = []
    pos = 0
    while True:
        m = CM_MODEL_RE.search(text, pos)
        if not m:
            return out
        end = block_end(text, m.start())
        out.append((m.group(1), m.start(), end))
        pos = end


def cm_section(model_text, name):
    """(inner text, preamble number or None) of a section of a collision model."""
    m = re.search(rf"\b{name}\b\s*(?:/\*[^*]*\*/\s*)?(\d+)?\s*\{{", model_text)
    end = block_end(model_text, m.start())
    return model_text[m.end():end - 1], (int(m.group(1)) if m.group(1) else None)


def merge_cm(prey_text, d3_text, off, split, inline_names):
    """The Prey .cm with the Doom 3 one's world joined to its world, and its kept brush models."""
    prey_models, d3_models = cm_models(prey_text), cm_models(d3_text)
    pw = next(m for m in prey_models if m[0] == "worldMap")
    dw = next(m for m in d3_models if m[0] == "worldMap")
    pt, dt = prey_text[pw[1]:pw[2]], d3_text[dw[1]:dw[2]]

    pverts = VEC3_RE.findall(cm_section(pt, "vertices")[0])
    dverts = VEC3_RE.findall(cm_section(dt, "vertices")[0])
    pedges = CM_EDGE_RE.findall(cm_section(pt, "edges")[0])
    dedges = CM_EDGE_RE.findall(cm_section(dt, "edges")[0])
    vbase, ebase = len(pverts), len(pedges)

    def edge(e):
        e = int(e)
        return (1 if e > 0 else -1) * (ebase + abs(e) - 1)

    out = ['collisionModel "worldMap" {\n', f"\tvertices {{ /* numVertices = */ {vbase + len(dverts)}\n"]
    out += [f"\t/* {i} */ ( {x} {y} {z} )\n" for i, (x, y, z) in enumerate(pverts)]
    out += [f"\t/* {vbase + i} */ ( {fmt(float(x) + off)} {y} {z} )\n" for i, (x, y, z) in enumerate(dverts)]
    out.append("\t}\n")
    out.append(f"\tedges {{ /* numEdges = */ {ebase + len(dedges) - 1}\n")
    out += [f"\t/* {i} */ ( {a} {b} ) {c} {d}\n" for i, (a, b, c, d) in enumerate(pedges)]
    out += [f"\t/* {ebase + i - 1} */ ( {int(a) + vbase} {int(b) + vbase} ) {c} {d}\n"
            for i, (a, b, c, d) in enumerate(dedges) if i > 0]
    out.append("\t}\n")

    # nodes, depth first: the split, its +x side (the Doom 3 tree), its -x side
    out.append("\tnodes {\n")
    out.append(f"\t( 0 {fmt(split)} )\n")
    for t, d in CM_NODE_RE.findall(cm_section(dt, "nodes")[0]):
        t = int(t)
        out.append(f"\t( {t} {fmt(float(d) + (off if t == 0 else 0.0))} )\n")
    out += [f"\t( {t} {d} )\n" for t, d in CM_NODE_RE.findall(cm_section(pt, "nodes")[0])]
    out.append("\t}\n")

    ppoly, pmem = cm_section(pt, "polygons")
    dpoly, dmem = cm_section(dt, "polygons")
    out.append(f"\tpolygons /* polygonMemory = */ {(pmem or 0) + (dmem or 0)} {{\n")
    out += [l + "\n" for l in ppoly.strip("\n").split("\n") if l.strip()]
    for m in CM_POLY_RE.finditer(dpoly):
        n, edges, nx, ny, nz, dist, x0, y0, z0, x1, y1, z1, mat = m.groups()
        nx_f = float(nx)
        out.append(f"\t{n} ( " + " ".join(str(edge(e)) for e in edges.split()) + f" ) ( {nx} {ny} {nz} ) "
                   f"{fmt(float(dist) + nx_f * off)} ( {fmt(float(x0) + off)} {y0} {z0} ) "
                   f"( {fmt(float(x1) + off)} {y1} {z1} ) {mat}\n")
    out.append("\t}\n")

    pbr, pbm = cm_section(pt, "brushes")
    dbr, dbm = cm_section(dt, "brushes")
    out.append(f"\tbrushes /* brushMemory = */ {(pbm or 0) + (dbm or 0)} {{\n")
    out.append(pbr.strip("\n") + "\n" if pbr.strip() else "")
    for m in CM_BRUSH_RE.finditer(dbr):
        n, planes, x0, y0, z0, x1, y1, z1, contents = m.groups()
        out.append(f"\t{n} {{\n")
        for nx, ny, nz, dist in CM_PLANE_RE.findall(planes):
            out.append(f"\t\t( {nx} {ny} {nz} ) {fmt(float(dist) + float(nx) * off)}\n")
        out.append(f"\t}} ( {fmt(float(x0) + off)} {y0} {z0} ) ( {fmt(float(x1) + off)} {y1} {z1} ) {contents}\n")
    out.append("\t}\n}\n")

    # the world first, as the compiler writes it; the Prey map's brush models; the Doom 3 map's kept ones
    rest = []
    for name, s, e in d3_models:
        new = inline_names.get(name.lower())
        if name != "worldMap" and new:
            rest.append(d3_text[s:e].replace(f'"{name}"', f'"{new}"', 1) + "\n")
    return prey_text[:pw[1]] + "".join(out) + prey_text[pw[2]:].rstrip("\n") + "\n" + "".join(rest)


# -- AAS -------------------------------------------------------------------------------------------
AAS_SECTIONS = ("planes", "vertices", "edges", "edgeIndex", "faces", "faceIndex", "areas", "nodes",
                "portals", "portalIndex", "clusters")
AAS_ENTRY_RE = re.compile(r"^\t(\d+) \(([^)]*)\)\s*$")
AAS_AREA_RE = re.compile(r"^\t(\d+) \(([^)]*)\) (\d+) \{\s*$")
REACH_RE = re.compile(rf"^\t\t(-?\d+) (-?\d+) \(({NUM}) ({NUM}) ({NUM})\) \(({NUM}) ({NUM}) ({NUM})\) (-?\d+) (-?\d+)\s*$")


class Aas:
    def __init__(self, text):
        lines = text.replace("\r\n", "\n").split("\n")
        self.head = []            # the id, the checksum and the settings, as they are
        self.sections = {}        # name -> [[numbers]] or, for areas, [([numbers], [reach lines])]
        i = 0
        while i < len(lines) and not re.match(r"^planes \d+ \{", lines[i]):
            self.head.append(lines[i])
            i += 1
        while i < len(lines):
            m = re.match(r"^(\w+) (\d+) \{", lines[i])
            if not m:
                i += 1
                continue
            name, entries = m.group(1), []
            i += 1
            if name == "areas":
                while not lines[i].startswith("}"):
                    a = AAS_AREA_RE.match(lines[i])
                    nums = [int(x) for x in a.group(2).split()]
                    reach = []
                    i += 1
                    # a special reachability's keys close with "\t\t}", the area with "\t}"
                    while lines[i].rstrip() != "\t}":
                        if lines[i].strip():
                            reach.append(lines[i])
                        i += 1
                    entries.append((nums, reach))
                    i += 1
            else:
                while not lines[i].startswith("}"):
                    e = AAS_ENTRY_RE.match(lines[i])
                    entries.append(e.group(2).split())
                    i += 1
            self.sections[name] = entries
            i += 1


def write_aas(head, out):
    """An AAS file's text: its head lines as they are, then its sections."""
    text = list(head)
    for name in AAS_SECTIONS:
        entries = out[name]
        text.append(f"{name} {len(entries)} {{")
        if name == "areas":
            for i, (nums, reach) in enumerate(entries):
                text.append(f"\t{i} ( " + " ".join(str(x) for x in nums) + f" ) {sum(1 for l in reach if REACH_RE.match(l))} {{")
                text += reach
                text.append("\t}")
        else:
            text += [f"\t{i} ( " + " ".join(e) + " )" for i, e in enumerate(entries)]
        text.append("}")
    return "\n".join(text) + "\n"


def offset_aas(prey_head_text, d3_text, off, split):
    """A Doom 3 AAS file moved into a Prey map that has no AAS of its size (the Cyberdemon's).

    prey_head_text: another AAS file of the Prey map, for the map's checksum,
    which the game checks against the map's. Past the split is the Doom 3 tree;
    on the Prey side there is no area.
    """
    d = Aas(d3_text)
    D = d.sections
    head = list(d.head)
    head[2] = Aas(prey_head_text).head[2]
    out = {k: [list(map(str, e)) if k != "areas" else e for e in v] for k, v in D.items()}
    out["planes"] = [[nx, ny, nz, fmt(float(dist) + float(nx) * off)] for nx, ny, nz, dist in D["planes"]]
    if len(out["planes"]) % 2:
        out["planes"].append(["1", "0", "0", "0"])    # planes go in pairs, a plane then its flip
    split_plane = len(out["planes"])
    out["planes"] += [["1", "0", "0", fmt(split)], ["-1", "0", "0", fmt(-split)]]
    out["vertices"] = [[fmt(float(x) + off), y, z] for x, y, z in D["vertices"]]
    areas = [D["areas"][0]]
    for nums, reach in D["areas"][1:]:
        new_reach = []
        for line in reach:
            r = REACH_RE.match(line)
            if not r:
                new_reach.append(line)   # a special reachability's keys
                continue
            tt, to, sx, sy, sz, ex, ey, ez, en, tm = r.groups()
            new_reach.append(f"\t\t{tt} {to} ({fmt(float(sx) + off)} {sy} {sz}) "
                             f"({fmt(float(ex) + off)} {ey} {ez}) {en} {tm}")
        areas.append((nums, new_reach))
    out["areas"] = areas

    # nodes: 0 the dummy, 1 the split, the Doom 3 tree from 2 on its front; behind it no area
    def child(c):
        c = int(c)
        return str(c + 1) if c > 0 else str(c)

    out["nodes"] = [D["nodes"][0], [str(split_plane), "2", "0"]] + [[pl, child(a), child(b)] for pl, a, b in D["nodes"][1:]]
    return write_aas(head, out)


def merge_aas(prey_text, d3_text, off, split):
    """A Prey AAS file with a Doom 3 one of the same size joined on."""
    p, d = Aas(prey_text), Aas(d3_text)
    P, D = p.sections, d.sections
    if len(P["planes"]) % 2:
        P["planes"].append(["1", "0", "0", "0"])    # planes go in pairs, a plane then its flip
    plane0 = len(P["planes"])
    vert0, edge0, eidx0 = len(P["vertices"]), len(P["edges"]) - 1, len(P["edgeIndex"])
    face0, fidx0, area0 = len(P["faces"]) - 1, len(P["faceIndex"]), len(P["areas"]) - 1
    portal0, pidx0, cluster0 = len(P["portals"]) - 1, len(P["portalIndex"]), len(P["clusters"]) - 1

    def signed(n, base):
        n = int(n)
        return 0 if n == 0 else (1 if n > 0 else -1) * (abs(n) + base)

    def area(n):
        n = int(n)
        return n + area0 if n > 0 else n

    out = {k: [list(map(str, e)) if k != "areas" else e for e in v] for k, v in P.items()}
    for nx, ny, nz, dist in D["planes"]:
        out["planes"].append([nx, ny, nz, fmt(float(dist) + float(nx) * off)])
    split_plane = len(out["planes"])
    out["planes"] += [["1", "0", "0", fmt(split)], ["-1", "0", "0", fmt(-split)]]
    for x, y, z in D["vertices"]:
        out["vertices"].append([fmt(float(x) + off), y, z])
    for a, b in D["edges"][1:]:
        out["edges"].append([str(int(a) + vert0), str(int(b) + vert0)])
    for (e,) in D["edgeIndex"]:
        out["edgeIndex"].append([str(signed(e, edge0))])
    for pl, flags, a0, a1, first, num in D["faces"][1:]:
        out["faces"].append([str(int(pl) + plane0), flags, str(area(a0)), str(area(a1)), str(int(first) + eidx0), num])
    for (f,) in D["faceIndex"]:
        out["faceIndex"].append([str(signed(f, face0))])
    for nums, reach in D["areas"][1:]:
        flags, contents, first, num, cluster, cnum = nums
        cluster = cluster + cluster0 if cluster > 0 else (cluster - portal0 if cluster < 0 else 0)
        new_reach = []
        for line in reach:
            r = REACH_RE.match(line)
            if not r:
                new_reach.append(line)   # a special reachability's keys
                continue
            tt, to, sx, sy, sz, ex, ey, ez, en, tm = r.groups()
            new_reach.append(f"\t\t{tt} {area(to)} ({fmt(float(sx) + off)} {sy} {sz}) "
                             f"({fmt(float(ex) + off)} {ey} {ez}) {signed(en, edge0)} {tm}")
        out["areas"].append(([flags, contents, first + fidx0, num, cluster, cnum], new_reach))
    # nodes: 0 the dummy, 1 the split, the Prey tree from 2, the Doom 3 one after it
    pn = P["nodes"]
    d3_first = len(pn) + 1

    def child(c, node_base):
        c = int(c)
        if c > 0:
            return str(c + node_base)
        return str(-area(-c)) if c < 0 and node_base != 1 else str(c)

    nodes = [pn[0], [str(split_plane), str(d3_first), "2"]]
    nodes += [[pl, child(a, 1), child(b, 1)] for pl, a, b in pn[1:]]
    nodes += [[str(int(pl) + plane0), child(a, d3_first - 1), child(b, d3_first - 1)] for pl, a, b in D["nodes"][1:]]
    out["nodes"] = nodes
    for a, c0, c1, n0, n1 in D["portals"][1:]:
        out["portals"].append([str(area(a)), str(int(c0) + cluster0 if int(c0) else 0),
                               str(int(c1) + cluster0 if int(c1) else 0), n0, n1])
    for (pn_,) in D["portalIndex"]:
        out["portalIndex"].append([str(signed(pn_, portal0))])
    for na, nr, first, num in D["clusters"][1:]:
        out["clusters"].append([na, nr, str(int(first) + pidx0), num])

    return write_aas(p.head, out)
