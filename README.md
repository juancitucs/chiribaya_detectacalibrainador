# Experiencia de Realidad Aumentada — Perro Chiribaya

Proyecto de RA con dos componentes que se comunican por UDP y memoria compartida
(`/dev/shm`): un backend de visión en Python y una experiencia interactiva en Godot 4.

```text
.
├── vision/
│   ├── main.py           # punto de entrada (calibración 3D, tracking, segmentación, UDP)
│   ├── ar_vision/        # módulos del pipeline (cli, config, calibration, camera, pose, segmentation, network, ui)
│   ├── tests/            # pruebas unitarias (unittest)
│   └── models/           # pose_landmarker_lite.task (MediaPipe)
└── godot/                # escenas, actores, narración y modelos 3D (Godot 4.7+)
```

## Arranque rápido

**1. Backend de visión** (requiere `uv`):

```bash
cd vision
uv run main
```

O con el archivo o desde la raíz del repo:

```bash
cd vision && uv run main.py
uv run --project vision main
```

Arranca directo con la mejor cámara disponible y la última calibración guardada (o el trapecio por defecto).
Opciones útiles:

```bash
uv run main.py --sim            # probar sin cámara física (clic en la zona para simular personas)
uv run main.py --video demo.mp4 # probar con un video en bucle
uv run main.py --picker         # empezar marcando las 4 esquinas desde cero
uv run main.py --list-cameras   # ver cámaras detectadas
uv run main.py --width 1920 --height 1080 --fps 30 --inference-scale 0.5
uv run main.py --profile        # medir los tiempos de cada etapa del pipeline
```

`--inference-scale` reduce solo el frame enviado a MediaPipe; la cámara y la
imagen compartida con Godot mantienen su resolución. El valor `0.5` convierte
1080p a 960×540 para inferencia; usa `1.0` si necesitas priorizar al máximo la
precisión de segmentación.

Ver [vision/README.md](vision/README.md) para la interfaz de calibración 3D/2D, los actos, el selector de cámara y el protocolo UDP.

La guía técnica visual del pipeline de realidad aumentada está en [docs/realidad-aumentada](docs/realidad-aumentada/README.md).

**2. Experiencia Godot**

```bash
godot --path godot
```

O abrir `godot/project.godot` con Godot 4.7+. Ver [godot/README.md](godot/README.md) para controles y estructura.

## Modelos y recursos binarios

Los modelos 3D, texturas, audios y fuentes **no están versionados**: se mantienen en
disco para trabajar rápido y se ignoran mediante `.gitignore`. Al clonar en otra
máquina hay que copiarlos a las mismas rutas; la lista completa está en
[godot/ASSETS.md](godot/ASSETS.md). El único modelo versionado es
`vision/models/pose_landmarker_lite.task` (5.6 MB), que además se descarga
automáticamente si falta.

## Comunicación entre componentes

- `vision` envía poses, estado y metadatos de recorte (`person`) a Godot por UDP `127.0.0.1:9999`.
- `vision` envía calibración 3D de cámara (`fov`, `pos`, `rot`, `zone_size`) a Godot por UDP `127.0.0.1:9997`.
- `vision` recibe órdenes en UDP `0.0.0.0:9998` (`"1"`/`"ACTO_1"`, `"2"`/`"ACTO_2"`, `"CALIB"`/`"SEND_CALIB"`).
- Los frames RGBA se comparten en `/dev/shm/ar_frame.raw`, `/dev/shm/ar_seg.raw`
  y `/dev/shm/ar_person.raw`.
