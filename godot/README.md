# Experiencia Godot

Proyecto Godot 4.7+ que consume poses por UDP y frames por `/dev/shm` desde `vision/`.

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
├── scripts/      # controladores, receptor UDP, puente Python y tests
├── resources/    # LabelSettings, temas día/noche y mallas
├── shaders/      # shadow_floor.gdshader, sky_ciclo.gdshader
├── assets/       # audios, fuentes, imágenes y textos de narración
└── models/       # modelos 3D y texturas (binarios, no versionados)
```

## Actos y controles

- **Acto 1**: el perro Chiribaya en escena, con controles de sentarse, dar la pata,
  caminar/correr, ladrar y física de cola; la cámara se puede calibrar desde `fov.py`.
- **Acto 2**: recorrido hacia el interior de la aldea con ciclo día/noche, un
  `Sprite3D` con la persona segmentada y narración/subtítulos desde
  `assets/texts/act2.txt`.
- `F9` alterna los controles relativos a cámara; `F10` hace respawn con desvanecimiento.

## Recursos binarios

Los `.glb`, `.fbx`, `.blend`, texturas, audios y fuentes están en disco pero **no en
Git** (ver `.gitignore`). La lista exacta de archivos y sus rutas está en
`ASSETS.md`. Al abrir el proyecto por primera vez, Godot regenera la caché de
importación (`.godot/`), que también está ignorada.
