"""Compone la figura final de documentacion: render 3D principal + recuadro POV
+ etiquetas numeradas. Entrada: escena_main.png / escena_pov.png (Blender).

Uso:  python3 componer_escena.py [main.png] [pov.png] [salida.png]
"""
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import os, sys

MAIN_PNG = sys.argv[1] if len(sys.argv) > 1 else "/tmp/escena_main.png"
POV_PNG = sys.argv[2] if len(sys.argv) > 2 else "/tmp/escena_pov.png"
OUT_PNG = sys.argv[3] if len(sys.argv) > 3 else "/tmp/escena_final.png"

W, H = 1800, 1150
def font(sz, bold=True):
    cands = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/TTF/DejaVuSans.ttf",
        "/usr/share/fonts/noto/NotoSans-Bold.ttf" if bold else "/usr/share/fonts/noto/NotoSans-Regular.ttf",
    ]
    for c in cands:
        if os.path.exists(c):
            return ImageFont.truetype(c, sz)
    return ImageFont.load_default()

# fondo degradado
bg = Image.new("RGB", (W,H))
bd = ImageDraw.Draw(bg)
for y in range(H):
    t = y/H
    bd.line([(0,y),(W,y)], fill=(int(11+9*t), int(22+14*t), int(32+12*t)))

# render principal (1600x1000 -> 1800x1125, recortado abajo)
main = Image.open(MAIN_PNG).convert("RGBA").resize((1800,1125), Image.LANCZOS)
bg.paste(main, (0,25), main)
img = bg.convert("RGBA")

# velo oscuro superior para que el titulo se lea sobre el suelo del render
veil = Image.new("RGBA", (W,180), (0,0,0,0))
vd = ImageDraw.Draw(veil)
for y in range(180):
    vd.line([(0,y),(W,y)], fill=(6,12,18,int(185*(1-y/180))))
img.paste(veil, (0,0), veil)
d = ImageDraw.Draw(img, "RGBA")

# ---------- recuadro POV (composicion final) ----------
pov_bg = Image.new("RGBA", (960,540))
pd = ImageDraw.Draw(pov_bg)
for y in range(540):
    if y < 185:
        t = y/185
        pd.line([(0,y),(960,y)], fill=(int(178-30*t), int(192-32*t), int(194-30*t),255))
    else:
        t = (y-185)/355
        pd.line([(0,y),(960,y)], fill=(int(126-14*t), int(143-16*t), int(148-16*t),255))
pd.line([(0,185),(960,185)], fill=(90,104,108,255), width=3)
pov = Image.open(POV_PNG).convert("RGBA")
pov_bg.paste(pov, (0,0), pov)
inset_w = 520
inset = pov_bg.resize((inset_w, int(inset_w*540/960)), Image.LANCZOS)
ix, iy = 1246, 86
# marco + sombra
d.rounded_rectangle([ix-6,iy-6,ix+inset_w+6,iy+inset.height+6], radius=18, fill=(6,14,20,255), outline=(94,224,194,255), width=3)
mask = Image.new("L", inset.size, 0)
ImageDraw.Draw(mask).rounded_rectangle([0,0,inset.size[0],inset.size[1]], radius=14, fill=255)
img.paste(inset, (ix,iy), mask)

# ---------- textos ----------
WHITE=(238,246,248,255); MUTED=(168,189,198,255); TEAL=(94,224,194,255)
d.text((36,26), "La escena 3D: capas alineadas con la cámara", font=font(40), fill=WHITE)
d.text((36,80), "Render 3D en Blender con el modelo real — posiciones de act1.tscn, no una captura de Godot",
       font=font(20, bold=False), fill=MUTED)

def pill(x, y, num, color, lines, leader_to=None):
    f1, f2 = font(24), font(20, bold=False)
    w = max(d.textlength(l, font=f1) for l in lines[:1])
    w2 = max(d.textlength(l, font=f2) for l in lines[1:]) if len(lines)>1 else 0
    bw = int(max(w,w2)) + 92
    bh = 34 + 28*len(lines)
    if leader_to:
        d.line([(x+bw//2, y+bh//2), leader_to], fill=color+(255,), width=3)
        d.ellipse([leader_to[0]-6,leader_to[1]-6,leader_to[0]+6,leader_to[1]+6], fill=color+(255,))
    d.rounded_rectangle([x,y,x+bw,y+bh], radius=14, fill=(8,18,26,225), outline=color+(255,), width=2)
    d.ellipse([x+14,y+14,x+50,y+50], fill=color+(255,))
    d.text((x+32,y+32), str(num), font=font(24), fill=(8,18,26,255), anchor="mm")
    d.text((x+62,y+12), lines[0], font=f1, fill=WHITE)
    for i,l in enumerate(lines[1:]):
        d.text((x+62,y+44+i*28), l, font=f2, fill=MUTED)
    return bw

# Puntos estimados sobre el render principal (escala 1.125, desplazamiento y=25)
pill(36, 250, 1, (140,180,220), ["Camera3D de Godot", "webcam calibrada · FOV 55° · a 1,35 m"], leader_to=(205,470))
pill(455, 140, 2, (94,224,194), ["SegQuad (Sprite3D)", "hijo de la cámara · solo la silueta escribe profundidad"], leader_to=(690,420))
pill(1330, 560, 3, (240,196,120), ["Perro 3D", "de pie sobre el suelo (y=0)"], leader_to=(1210,700))
pill(1180, 830, 4, (190,160,230), ["Suelo + luz direccional", "la sombra sale del shader del piso, no del sprite"], leader_to=(1085,825))
# leyenda del recuadro POV
d.text((ix, iy+inset.height+16), "5 · Desde la cámara: video 2D + viewport 3D", font=font(21), fill=TEAL)
d.text((ix, iy+inset.height+46), "el perro asoma junto a la persona recortada", font=font(18, bold=False), fill=MUTED)

# banda inferior
d.rounded_rectangle([36,H-64,W-36,H-18], radius=12, fill=(8,18,26,220), outline=(70,100,112,255), width=2)
txt = "SegQuad:  alto = 2 · profundidad · tan(FOV/2)      profundidad según los pies (feet_norm)      ·      diagrama no a escala"
d.text((W//2, H-41), txt, font=font(22), fill=WHITE, anchor="mm")

img.convert("RGB").save(OUT_PNG, optimize=True)
print("OK escena_final.png")
