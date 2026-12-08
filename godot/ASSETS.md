# Recursos binarios (no versionados)

Los modelos 3D, texturas, audios y fuentes **no están en Git**: se mantienen en disco
para trabajar rápido, pero se ignoran con `.gitignore`. Esto evita subir ~800 MB al
repositorio y hace que el historial sea solo texto.

Al clonar el repo en otra máquina, copia estos archivos exactamente en estas rutas
(desde tu copia local de `godot/` o desde el proyecto original). Los nombres ya son
descriptivos; no hace falta renombrar nada al copiar.

Nota: al importar los modelos, Godot extrae algunas texturas incrustadas y crea
copias con nombres como `perro_chiribaya_rig_texture_0.png` o `aldea_chiribaya_0.png`
(contenido idéntico a las versiones `*_diffuse*` de esta lista). Esas copias se
regeneran solas; no hay que copiarlas a mano.

## `assets/audios/`

- `acto1_texto_01.mp3` (0.2 MB)
- `acto1_texto_02.mp3` (0.3 MB)
- `acto1_texto_03.mp3` (0.2 MB)
- `acto1_texto_04.mp3` (0.3 MB)
- `acto1_texto_05.mp3` (0.3 MB)

_5 archivos, 1.3 MB_

## `assets/audios/acto2/`

- `acto2_narracion_01.mp3` (0.4 MB)
- `acto2_narracion_02.mp3` (0.4 MB)

_2 archivos, 0.9 MB_

## `assets/font/amerton-outline/`

- `AMERTO_I.TTF` (0.1 MB)
- `AMERTO__.TTF` (0.1 MB)

_2 archivos, 0.2 MB_

## `assets/font/baltimore/`

- `BaltimoreTypewriterBold Beveled.otf` (0.1 MB)
- `BaltimoreTypewriterBold Beveled.ttf` (0.1 MB)
- `fuente_baltimore_muestra.png` (0.2 MB)

_3 archivos, 0.4 MB_

## `assets/font/ruler-volume/`

- `Ruler Volume Basic.ttf` (0.1 MB)
- `Ruler Volume Black.ttf` (0.1 MB)
- `Ruler Volume Drop Shadow.ttf` (0.1 MB)
- `Ruler Volume Extrude.ttf` (0.1 MB)
- `Ruler Volume Fill.ttf` (0.1 MB)
- `Ruler Volume Inline.ttf` (0.1 MB)
- `Ruler Volume Inner.ttf` (0.1 MB)
- `Ruler Volume Light.ttf` (0.1 MB)
- `Ruler Volume Line.ttf` (0.2 MB)
- `Ruler Volume Negative.ttf` (0.1 MB)
- `Ruler Volume Neon.ttf` (0.1 MB)
- `Ruler Volume Outer Deep.ttf` (0.1 MB)
- `Ruler Volume Outer.ttf` (0.1 MB)
- `Ruler Volume Outline.ttf` (0.1 MB)
- `Ruler Volume Overlay.ttf` (0.1 MB)
- `Ruler Volume Shadow.ttf` (0.0 MB)
- `fuente_ruler_muestra.png` (0.2 MB)

_17 archivos, 1.7 MB_

## `assets/imagenes/`

- `acto1_diapositiva_01.jpg` (3.4 MB)
- `acto1_diapositiva_02.jpg` (3.5 MB)
- `acto1_diapositiva_03.jpg` (3.0 MB)
- `acto1_diapositiva_04.jpg` (3.3 MB)
- `acto1_diapositiva_05.jpg` (2.9 MB)
- `acto1_referencia.png` (0.2 MB)
- `acto2_historia.jpg` (0.4 MB)

_7 archivos, 16.7 MB_

## `assets/ladridos/`

- `ladrido_01.mp3` (0.0 MB)
- `ladrido_02.mp3` (0.0 MB)
- `ladrido_03.mp3` (0.0 MB)

_3 archivos, 0.0 MB_

## `models/`

- `aldea_chiribaya.fbx` (60.0 MB)
- `aldea_chiribaya_diffuse.png` (22.7 MB)
- `aldea_chiribaya_diffuse_0.png` (23.1 MB)
- `aldea_chiribaya_diffuse_1.png` (20.9 MB)
- `aldea_chiribaya_diffuse_2.png` (3.6 MB)
- `aldea_chiribaya_diffuse_3.png` (0.3 MB)
- `aldea_chiribaya_metallic.png` (0.3 MB)
- `aldea_chiribaya_metallic_roughness.png` (7.2 MB)
- `aldea_chiribaya_normal.png` (20.8 MB)
- `aldea_chiribaya_roughness.png` (3.6 MB)
- `aldeano_rig.glb` (61.4 MB)
- `aldeano_rig_diffuse.png` (21.9 MB)
- `aldeano_rig_metallic_roughness.png` (6.1 MB)
- `aldeano_rig_normal.png` (17.1 MB)
- `llama_personaje.fbx` (52.4 MB)
- `llama_personaje_diffuse_0.png` (24.3 MB)
- `llama_personaje_diffuse_1.png` (23.9 MB)
- `llama_personaje_diffuse_2.png` (3.5 MB)
- `llama_personaje_diffuse_3.png` (0.1 MB)
- `llama_rig.fbx` (53.4 MB)
- `llama_rig_diffuse.png` (25.8 MB)
- `llama_rig_diffuse_0.png` (24.3 MB)
- `llama_rig_diffuse_1.png` (23.9 MB)
- `llama_rig_diffuse_2.png` (3.5 MB)
- `llama_rig_diffuse_3.png` (0.1 MB)
- `llama_rig_metallic.png` (0.1 MB)
- `llama_rig_normal.png` (32.7 MB)
- `llama_rig_roughness.png` (3.4 MB)
- `perro_chiribaya_origen.blend` (2.8 MB)
- `perro_chiribaya_rig.glb` (60.9 MB)
- `perro_chiribaya_rig_diffuse.png` (21.6 MB)
- `perro_chiribaya_rig_metallic_roughness.png` (10.7 MB)
- `perro_chiribaya_rig_normal.png` (22.2 MB)
- `perro_chiribaya_rig_v2.glb` (51.6 MB)
- `perro_chiribaya_rig_v2_diffuse.png` (21.3 MB)
- `perro_chiribaya_rig_v2_metallic_roughness.png` (6.1 MB)
- `perro_chiribaya_rig_v2_normal.png` (22.4 MB)
- `perro_chiribaya_textura.png` (4.5 MB)

_38 archivos, 764.1 MB_

## `models/textures/`

- `textura_0.png` (1.0 MB)
- `textura_1.png` (7.5 MB)
- `textura_2.png` (0.1 MB)

_3 archivos, 8.6 MB_
