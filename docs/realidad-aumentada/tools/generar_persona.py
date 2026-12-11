"""Genera la textura RGBA de la persona segmentada (silueta sobre transparente),
como la que llega en ar_seg.raw: RGB de la persona, alfa 0 fuera de la silueta.

Uso:  python3 generar_persona.py [salida.png]   (por defecto: persona.png)
Requiere Pillow. Es la textura sintetica del SegQuad en el render de la figura.
"""
import sys
from PIL import Image, ImageDraw, ImageFilter

W, H = 1024, 576
S = 3  # supersampling
img = Image.new("RGBA", (W*S, H*S), (0,0,0,0))
d = ImageDraw.Draw(img)
def sc(*vals):
    return tuple(v*S for v in vals)
def ebox(x0,y0,x1,y1):
    return sc(min(x0,x1), min(y0,y1), max(x0,x1), max(y0,y1))

skin   = (198, 136, 99, 255)
skin_s = (178, 116, 82, 255)
hair   = (46, 36, 32, 255)
shirt  = (176, 96, 70, 255)
shirt_s= (150, 78, 56, 255)
pants  = (43, 52, 63, 255)
pants_s= (32, 40, 48, 255)
shoe   = (28, 26, 26, 255)

cx = 512
# piernas (pantalon)
d.polygon(sc(cx-78,300, cx-14,300, cx-20,522, cx-72,522), fill=pants)
d.polygon(sc(cx+14,300, cx+78,300, cx+72,522, cx+20,522), fill=pants)
# sombreado interior de piernas
d.polygon(sc(cx-20,300, cx-14,300, cx-20,522, cx-28,522), fill=pants_s)
d.polygon(sc(cx+14,300, cx+20,300, cx+28,522, cx+20,522), fill=pants_s)
# zapatos
d.rounded_rectangle(sc(cx-84,516,cx-12,540), radius=8*S, fill=shoe)
d.rounded_rectangle(sc(cx+12,516,cx+84,540), radius=8*S, fill=shoe)
# brazos: manga + antebrazo + mano (detras del torso en los extremos)
for sgn in (-1, 1):
    # manga (camisa)
    d.polygon(sc(cx+sgn*92,168, cx+sgn*140,182, cx+sgn*128,252, cx+sgn*88,238), fill=shirt)
    # antebrazo (piel)
    d.polygon(sc(cx+sgn*88,238, cx+sgn*128,252, cx+sgn*116,330, cx+sgn*82,322), fill=skin)
    # mano
    d.ellipse(ebox(cx+sgn*78,318,cx+sgn*118,362), fill=skin)
# torso (camisa polar)
d.rounded_rectangle(sc(cx-96,150,cx+96,312), radius=26*S, fill=shirt)
d.polygon(sc(cx+72,160,cx+96,170,cx+96,312,cx+72,312), fill=shirt_s)
# cuello y cabeza
d.rectangle(sc(cx-16,128,cx+16,162), fill=skin_s)
d.ellipse(sc(cx-46,40,cx+46,112), fill=hair)
d.ellipse(sc(cx-42,58,cx+42,140), fill=skin)
d.ellipse(ebox(cx-50,84,cx-38,106), fill=skin)   # oreja izq
d.ellipse(ebox(cx+38,84,cx+50,106), fill=skin)   # oreja der
# sombra suave bajo barbilla
d.ellipse(sc(cx-20,132,cx+20,148), fill=skin_s)

img = img.resize((W,H), Image.LANCZOS).filter(ImageFilter.GaussianBlur(0.6))
out = sys.argv[1] if len(sys.argv) > 1 else "persona.png"
img.save(out)
print("OK", out, img.size)
