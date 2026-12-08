# Experiencia Godot

Proyecto Godot 4.7+ que consume poses por UDP (`9999`), calibración 3D de cámara por UDP (`9997`) y frames RGBA por `/dev/shm` desde `vision/ar_fusionado.py`, enviando cambios de acto por UDP (`9998`).

## Abrir

```bash
godot --path godot
```

(o abrir `godot/project.godot` desde el editor).

## Estructura

```text
godot/
├── project.godot
├── scenes/       # main.tscn, act1.tscn, act2.tscn y escenas de prueba
├── entities/     # perro_chiribaya.tscn, perro_corredor.tscn, llama.tscn, poblador.tscn
├── scripts/      # controladores, PoseReceiver, PythonBridge, SegQuad, PersonSprite y tests
├── resources/    # LabelSettings, temas día/noche y mallas
├── shaders/      # shadow_floor.gdshader, sky_ciclo.gdshader
├── assets/       # audios, fuentes, imágenes y textos de narración
└── models/       # modelos 3D y texturas (binarios, no versionados)
```

## Escenas, actos y controles

- **Espera (`main.tscn`)**: diapositivas de contexto con narración; inicia la transición al Acto 1 cuando detecta presencia en la zona calibrada durante `trigger_hold_seconds` (o manualmente con `Enter` / `Espacio`).
- **Acto 1 (`act1.tscn`)**: el perro Chiribaya en escena con `SegQuad` (`/dev/shm/ar_seg.raw`) y fondo de cámara (`/dev/shm/ar_frame.raw`).
  - Perro: `WASD`/flechas para caminar (`Shift` correr), `Espacio` saltar, `1–4` posturas/trucos (sentarse, dar la pata, echarse, dormir), `B`/`L` ladrar, `F9` alternar controles relativos a cámara, `F10` respawn con desvanecimiento.
  - Escena y calibración: `C` muestra/oculta el panel para escuchar calibración 3D desde `ar_fusionado.py` en UDP `9997` (`fov`, `pos`, `rot`, `zone_size`), `F5` activa/oculta el segundo perro corredor, `P` alterna `SegQuad`, `F2` pasa al Acto 2.
- **Acto 2 (`act2.tscn`)**: recorrido hacia el interior de la aldea con ciclo día/noche, `PersonSprite` (`/dev/shm/ar_person.raw`) escalado con los metadatos `person` del JSON y narración/subtítulos desde `assets/texts/act2.txt`.
  - `Espacio` pausa/reanuda el avance; `Esc` o `F1` vuelve al Acto 1.

## Recursos binarios

Los `.glb`, `.fbx`, `.blend`, texturas, audios y fuentes están en disco pero **no en
Git** (ver `.gitignore`). La lista exacta de archivos y sus rutas está en
[ASSETS.md](ASSETS.md). Al abrir el proyecto por primera vez, Godot regenera la caché de
importación (`.godot/`), que también está ignorada.
