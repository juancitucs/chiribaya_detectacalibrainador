# Experiencia de Realidad Aumentada — Perro Chiribaya

Proyecto de RA con dos componentes que se comunican por UDP y memoria compartida
(`/dev/shm`): un backend de visión en Python y una experiencia interactiva en Godot 4.

```text
.
├── vision/    # tracking, calibración y segmentación (Python 3.12 + MediaPipe)
└── godot/     # escenas, actores, narración y modelos 3D (Godot 4.7+)
```

## Arranque rápido

**1. Backend de visión**

```bash
cd vision
uv sync
uv run ar_unico.py          # tracking + segmentación
# o: uv run ar_fusionado.py  # con calibración 3D de cámara
```

Ver `vision/README.md` para la interfaz de calibración, los actos y el protocolo UDP.

**2. Experiencia Godot**

```bash
godot --path godot
```

O abrir `godot/project.godot` con Godot 4.7+. Ver `godot/README.md` para controles y estructura.

## Modelos y recursos binarios

Los modelos 3D, texturas, audios y fuentes **no están versionados**: se mantienen en
disco para trabajar rápido y se ignoran mediante `.gitignore`. Al clonar en otra
máquina hay que copiarlos a las mismas rutas; la lista completa está en
`godot/ASSETS.md`. El único modelo versionado es
`vision/models/pose_landmarker_lite.task` (5.6 MB), que además se descarga
automáticamente si falta.

## Comunicación entre componentes

- `vision` envía poses y estado a Godot por UDP `127.0.0.1:9999`.
- `vision` recibe órdenes de acto por UDP `0.0.0.0:9998`.
- Los frames RGBA se comparten en `/dev/shm/ar_frame.raw`, `/dev/shm/ar_seg.raw`
  y `/dev/shm/ar_person.raw`.
