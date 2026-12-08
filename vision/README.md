# Backend de visión

Unifica la calibración de zona y el tracking de `body-tracking` con la salida RGBA
en `/dev/shm` de `segmentarPersona`, usando un único modelo **`pose_landmarker_lite.task`**
de MediaPipe (`output_segmentation_masks=True`).

## Comportamiento por acto

1. **Acto 1 (por defecto)**:
   - Escribe la **cámara completa limpia** (sin UI ni guías de calibración) en
     `/dev/shm/ar_frame.raw` (`1280x720` RGBA, alfa `255`).
   - Escribe la **silueta segmentada** (fondo transparente) en `/dev/shm/ar_seg.raw`
     para que Godot superponga a la persona como `Sprite3D` y el perro pueda pasar
     por delante o por detrás.
   - Detecta personas, mapea el punto medio de los pies al cuadrado `0–100%` mediante
     homografía y envía los datos por UDP a Godot.
2. **Acto 2**:
   - Segmenta solo a las personas cuyos pies estén dentro del trapecio calibrado
     (`in_zone == True`).
   - Escribe el recorte en `/dev/shm/ar_frame.raw` y `/dev/shm/ar_seg.raw`
     (`--no-seg-shm` lo desactiva).
   - Compone un canvas fijo `512x512` con la persona recortada, escalada sin
     deformar y con los pies abajo, en `/dev/shm/ar_person.raw`
     (`--no-person-shm` lo desactiva). Godot lo usa para el `Sprite3D` que camina
     por la aldea.
   - Si nadie está en la zona, escribe un frame transparente.

## Interfaz de calibración (ventana OpenCV)

La UI solo aparece en la ventana local (`AR Unificado - Calibracion`); nunca se
dibuja sobre el frame enviado a `/dev/shm`.

- Arrastrar las 4 esquinas del trapecio para calibrar la zona del suelo.
- Minimapa de Godot arriba a la derecha con posiciones proyectadas (`0–100%`).
- `UI: ON/OFF` o tecla `H` para ocultar/mostrar guías.
- `ACTO 1: CAMARA COMPLETA` / `ACTO 2: RECORTE EN ZONA` (o tecla `A`).
- `ZONA: SOLO AREA` / `ZONA: TODOS` (o tecla `Z`).
- Click izquierdo dentro del trapecio: crear persona simulada; arrastrar para
  moverla; click derecho: borrar; teclas `1–5`: cambiar estado.
- `Q` o `ESC` para salir (también `--headless`).

## UDP no bloqueante

- Recibe órdenes en `0.0.0.0:9998`: `"1"` / `"ACTO_1"` o `"2"` / `"ACTO_2"`.
- Envía a Godot (`127.0.0.1:9999`) JSON compacto o binario de 16 bytes
  (`--udp-format binary`):

```json
{
  "acto": 2,
  "person": { "visible": true, "fill": 0.9609, "aspect": 0.374 },
  "poses": [
    {
      "id": 0,
      "state": "hand_raised",
      "hand_raised": true,
      "in_zone": true,
      "feet_px": [655, 605],
      "feet_norm": [0.5117, 0.8403],
      "zone_pct": [51.4, 52.3]
    }
  ]
}
```

`person.fill` es la altura de la persona dentro del canvas (`0–1`) y `person.aspect`
su relación ancho/alto; Godot escala el `Sprite3D` para que mida 1.7 m reales.

## Instalación y ejecución

Python 3.12 con `uv` (hay `pyproject.toml`, `uv.lock` y `.python-version` en esta
misma carpeta):

```bash
cd vision
uv sync
uv run ar_unico.py
# o con calibración 3D:
uv run ar_fusionado.py
```

El modelo `models/pose_landmarker_lite.task` está incluido; si falta, el script lo
descarga automáticamente desde Google Storage.

## Archivos

- `ar_unico.py`: tracking + segmentación en `/dev/shm` + UDP.
- `ar_fusionado.py`: calibración 3D de cámara (FOV/Pos/Rot) + tracking + segmentación + UDP.
- `fov.py`: utilidades de FOV y proyección para Godot.
- `models/pose_landmarker_lite.task`: modelo MediaPipe PoseLandmarker.
