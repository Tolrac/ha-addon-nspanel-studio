"""Génère le projet nxwright « tuiles arrondies » à partir du projet HAUI extrait, et les images de plaques.

Usage : python -I build_tiles.py SRC_APP DST_APP PLATES_JSON   (voir display/README.md)
"""
import json
import re
import shutil
import sys
from pathlib import Path

from PIL import Image, ImageDraw

STUDIO_APP = Path(__file__).resolve().parents[1] / "nspanel_studio" / "app"
sys.path.insert(0, str(STUDIO_APP))
from haui.mapping.color import BUILTIN_THEMES, active_tile_color  # noqa: E402
from haui.utils.color import mix_rgb565  # noqa: E402
from studio.styles import STUDIO_THEMES  # noqa: E402

SRC, DST, PLATES_JSON = map(Path, sys.argv[1:4])
TILE_W, TILE_H, RADIUS, SS = 140, 123, 16, 4
THEMES = ["dark", "light", "aqua_pro"]
AQUA_ON, AQUA_OFF = 0xC4ECEC, 0x2B4345  # style de tuiles « aqua_pro » (studio/styles.py)
OFF_MIX = 0.07  # même formule que off_tile_color() de haui/page/grid.py


def rgb565(r, g, b):
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def hex565(v):
    return rgb565(v >> 16 & 255, v >> 8 & 255, v & 255)


def to888(v):
    r, g, b = v >> 11 & 31, v >> 5 & 63, v & 31
    return (r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2)


themes = {**BUILTIN_THEMES, **STUDIO_THEMES}
combos = []  # (bg565, tile565)
for t in THEMES:
    c = themes[t]["colors"]
    bg = c["background"]
    for tile in (
        mix_rgb565(bg, c["text"], OFF_MIX),
        active_tile_color(bg, c["entity_on"]),
        hex565(AQUA_ON),
        hex565(AQUA_OFF),
    ):
        if (bg, tile) not in combos:
            combos.append((bg, tile))


def draw_plate(bg, tile, path):
    img = Image.new("RGB", (TILE_W * SS, TILE_H * SS), to888(bg))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, TILE_W * SS - 1, TILE_H * SS - 1], radius=RADIUS * SS, fill=to888(tile))
    img = img.resize((TILE_W, TILE_H), Image.LANCZOS)
    img.save(path)


if DST.exists():
    raise SystemExit(f"{DST} existe déjà")
shutil.copytree(SRC, DST)
app_toml = (DST / "app.toml").read_text(encoding="utf-8")
m = re.search(r"pictures = \[\n(.*?)\n\]", app_toml, re.S)
names = re.findall(r'"([^"]+)"', m.group(1))
first_id = len(names)
plates = []
for i, (bg, tile) in enumerate(combos):
    name = f"plate-{i:02d}"
    draw_plate(bg, tile, DST / "pictures" / f"{name}.png")
    names.append(name)
    plates.append({"bg": bg, "tile": tile, "pic": first_id + i, "name": name})
new_list = "pictures = [\n" + "\n".join(f'    "{n}",' for n in names) + "\n]"
app_toml = app_toml[: m.start()] + new_list + app_toml[m.end():]
(DST / "app.toml").write_text(app_toml, encoding="utf-8")
PLATES_JSON.write_text(json.dumps(plates, indent=1), encoding="utf-8")

# ---- page grille
page = DST / "pages" / "grid.page.toml"
text = page.read_text(encoding="utf-8")
blocks = re.split(r"\n(?=\[\[component\]\]|\[page\])", text)
default_plate = plates[0]["name"]


def patch(block, fields, drop=()):
    lines = block.split("\n")
    out = []
    seen = set()
    for ln in lines:
        key = ln.split(" = ")[0].strip() if " = " in ln else None
        if key in fields:
            out.append(f"{key} = {fields[key]}")
            seen.add(key)
        elif key in drop:
            continue
        else:
            out.append(ln)
    while out and out[-1] == "":
        out.pop()
    for k, v in fields.items():
        if k not in seen:
            out.append(f"{k} = {v}")
    return "\n".join(out) + "\n"


new = []
for b in blocks:
    mname = re.search(r'^name = "(g(\d)(Btn|Icon|Name))"', b, re.M)
    if not mname:
        new.append(b if b.endswith("\n") else b + "\n")
        continue
    full, n, kind = mname.group(1), int(mname.group(2)), mname.group(3)
    x = 11 + 144 * ((n - 1) % 3)
    y = 56 + 127 * ((n - 1) // 3)
    if kind == "Btn":
        new.append(patch(b, {"sta": 2, "pic": f'"{default_plate}"', "pic2": f'"{default_plate}"'}))
    elif kind == "Icon":
        new.append(patch(b, {"x": x + 8, "y": y + 8, "w": 56, "h": 48, "xcen": 0}))
    else:
        new.append(patch(b, {"x": x + 8, "y": y + 66, "w": 124, "h": 24, "xcen": 0, "font": '"Roboto-Regular"'}))
text = "\n".join(new)

extra = ""
for n in range(1, 7):
    x = 11 + 144 * ((n - 1) % 3)
    y = 56 + 127 * ((n - 1) // 3)
    extra += f'''
[[component]]
name = "g{n}State"
type = "text"
sendkey = 3
x = {x + 8}
y = {y + 92}
w = 124
h = 24
lockobj = 1
font = "Roboto-Regular"
bco = "#101010"
pco = "#ffffff"
xcen = 0
txt = ""
txt_maxl = 24

[[component]]
name = "g{n}Pct"
type = "text"
sendkey = 3
x = {x + 140 - 8 - 64}
y = {y + 12}
w = 64
h = 28
lockobj = 1
font = "font-01"
bco = "#101010"
pco = "#ffffff"
xcen = 2
txt = ""
txt_maxl = 8
'''
page.write_text(text.rstrip("\n") + "\n" + extra, encoding="utf-8")

# ---- code de la page : thème des nouveaux composants
nx = DST / "pages" / "grid.nx"
code = nx.read_text(encoding="utf-8")
add = "".join(f"  g{n}State.bco=thmBg\n  g{n}Pct.bco=thmBg\n" for n in range(1, 7))
code = re.sub(r"  g\dBtn\.bco2?=[^\n]*\n", "", code)
# plus de teinte « appuyé » sur la tuile (la plaque est une image) : les textes gardent le fond de la plaque
code = re.sub(r"  g\d(?:Icon|Name|Power)\.bco=g\dBtn\.bco2?\n", "", code)
code = code.replace("  vis pGrid,0\n", add + "  vis pGrid,0\n", 1)
nx.write_text(code, encoding="utf-8")
print("plaques :", len(plates), "premier id image :", first_id)
