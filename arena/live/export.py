"""Export a recorded match as ONE self-contained HTML file (no server, no CDN): the 3D view, the vendored three.js
modules it needs, and the match data. Used for sharing a replay (`qbraid artifacts publish`) and for the showcase.

    python -m arena live --export match.html

How: every ES module (three, the addons app.js imports, and app.js) is inlined as text. Relative imports are
rewritten to bare names, a bootstrap turns each module into a blob: URL, installs an import map for those names,
then loads app.js. window.ARENA_EMBED carries the state, so app.js never calls the server.
"""
from __future__ import annotations
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.join(HERE, "vendor")
IMPORT_RE = re.compile(r"""(\bfrom\s*|\bimport\s*\(?\s*)(['"])([^'"]+)\2""")


def _bare(spec: str, base: str) -> str:
    """Map an import specifier, seen from module `base` (a bare name), to a bare name."""
    if spec == "three" or spec.startswith("three/"):
        return spec
    if spec.startswith("."):
        if base == "three":
            return "three/" + os.path.normpath(spec).lstrip("./")          # three.module.js -> ./three.core.js
        if base.startswith("three/addons/"):
            d = os.path.dirname(base[len("three/addons/"):])
            return "three/addons/" + os.path.normpath(os.path.join(d, spec))
    return spec


def _path(name: str) -> str:
    if name == "three":
        return os.path.join(VENDOR, "three.module.js")
    if name.startswith("three/addons/"):
        return os.path.join(VENDOR, "addons", name[len("three/addons/"):])
    if name.startswith("three/"):
        return os.path.join(VENDOR, name[len("three/"):])
    raise ValueError(name)


def _collect(entry_src: str) -> dict:
    mods, todo = {}, []
    for m in IMPORT_RE.finditer(entry_src):
        todo.append(_bare(m.group(3), "app"))
    while todo:
        name = todo.pop()
        if name in mods:
            continue
        src = open(_path(name)).read()
        src = IMPORT_RE.sub(lambda m: m.group(1) + m.group(2) + _bare(m.group(3), name) + m.group(2), src)
        mods[name] = src
        for m in IMPORT_RE.finditer(src):
            dep = m.group(3)
            if dep not in mods:
                todo.append(dep)
    return mods


def export_town(state: dict, out_path: str, page: str = "town.html") -> str:
    """The 2D views (Agent Town, Boss Raid) are one file each already: embed the state and write it."""
    html = open(os.path.join(HERE, page)).read()
    enc = json.dumps(dict(state, mode="replay")).replace("<", "\\u003c")
    marker = "window.ARENA_EMBED = null;/*__EMBED__*/"
    assert marker in html
    open(out_path, "w").write(html.replace(marker, "window.ARENA_EMBED = " + enc + ";"))
    return os.path.abspath(out_path)


def export(state: dict, out_path: str) -> str:
    app = open(os.path.join(HERE, "app.js")).read()
    mods = _collect(app)
    html = open(os.path.join(HERE, "index.html")).read()
    html = html.replace('<script type="importmap">{"imports":{"three":"./vendor/three.module.js","three/addons/":"./vendor/addons/"}}</script>', "")
    enc = lambda o: json.dumps(o).replace("<", "\\u003c")
    boot = ("<script>\n"
            f"window.ARENA_EMBED = {enc(dict(state, mode='replay'))};\n"
            f"const __MODS = {enc(mods)};\nconst __APP = {enc(app)};\n"
            "(function(){const order=Object.keys(__MODS);const urls={};\n"
            # dependency order: a module's blob must exist before anything that imports it is created, so resolve lazily
            "const done={},busy={};function make(n){if(done[n])return done[n];busy[n]=1;let src=__MODS[n];\n"
            # a self-reference or a cycle can only be a usage example in a doc comment (three.js addons have them): leave it\n
            "src=src.replace(/(\\bfrom\\s*|\\bimport\\s*\\(?\\s*)(['\"])([^'\"]+)\\2/g,(m,a,q,s)=>a+q+(__MODS[s]!==undefined&&!busy[s]?make(s):s)+q);\n"
            "delete busy[n];return done[n]=URL.createObjectURL(new Blob([src],{type:'text/javascript'}));}\n"
            "order.forEach(make);let app=__APP.replace(/(\\bfrom\\s*|\\bimport\\s*\\(?\\s*)(['\"])([^'\"]+)\\2/g,(m,a,q,s)=>a+q+(done[s]||s)+q);\n"
            "const s=document.createElement('script');s.type='module';s.src=URL.createObjectURL(new Blob([app],{type:'text/javascript'}));document.body.appendChild(s);})();\n"
            "</script>")
    html = html.replace('<script type="module" src="./app.js"></script>', boot)
    open(out_path, "w").write(html)
    return os.path.abspath(out_path)


def export_raid(state: dict, out_path: str) -> str:
    return export_town(state, out_path, page="raid.html")
