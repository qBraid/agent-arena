"""Build the self-contained showcase: python docs/build_showcase.py --replay "Title|file.html|height|flag" [...] --out showcase.html"""
import argparse, json, os
ap = argparse.ArgumentParser()
ap.add_argument("--replay", action="append", default=[], help='"Title|path.html|height_px|optional flag html"')
ap.add_argument("--out", default="showcase.html")
a = ap.parse_args()
here = os.path.dirname(os.path.abspath(__file__))
t = open(os.path.join(here, "showcase_template.html")).read()
reps = []
for r in a.replay:
    parts = r.split("|", 3) + ["", "", ""]
    reps.append({"title": parts[0], "html": open(parts[1]).read(), "height": int(parts[2] or 820), "flag": parts[3]})
assert "/*REPLAYS*/[]" in t
t = t.replace("/*REPLAYS*/[]", json.dumps(reps).replace("<", "\\u003c"))
open(a.out, "w").write(t)
print("wrote", os.path.abspath(a.out), round(os.path.getsize(a.out) / 1e6, 2), "MB")
