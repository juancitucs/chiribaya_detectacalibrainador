# Backend de visión

Unifica en un único pipeline (`main.py` + `ar_vision/`) la calibración 3D de cámara (PnP/FOV), la homografía 2D de suelo, el tracking de poses con MediaPipe **`pose_landmarker_lite.task`** (`output_segmentation_masks=True`) y la salida RGBA por `/dev/shm` y UDP hacia Godot.

## Arquitectura modular

```text
vision/
├── main.py                    # punto de entrada principal (`uv run main.py`)
├── ar_vision/
│   ├── __main__.py            # soporte para `python -m ar_vision`
│   ├── cli.py                 # argumentos CLI y bucle principal del pipeline
│   ├── config.py              # constantes, rutas /dev/shm, puertos UDP y estados
│   ├── calibration.py         # homografía, solvePnP IPPE, persistencia JSON y envío UDP 9997
│   ├── camera.py              # detección V4L2/OpenCV, selector, modo --sim y --video
│   ├── pose.py                # descarga atómica/carga del modelo MediaPipe, gestos y tracking
│   ├── segmentation.py        # recortes RGBA con feathering, canvas 512x512 y /dev/shm
│   ├── network.py             # recepción UDP no bloqueante (9998) y envío de poses (9999)
│   └── ui.py                  # estado interactivo, picker de 4 esquinas, botones, telemetría y minimapa
├── tests/
│   └── test_vision.py         # pruebas unitarias (`uv run python -m unittest`)
└── models/
    └── pose_landmarker_lite.task
```

## Comportamiento por acto

1. **Acto 1 (por defecto)**:
   - Escribe la **cámara completa limpia** (sin UI ni guías de calibración) en
     `/dev/shm/ar_frame.raw` (native resolution negotiated with the camera),
     `/dev/shm/ar_frame.size` (dimensions), and `/dev/shm/ar_frame.seq` (frame-pair sequence).
   - Escribe la **silueta segmentada** (fondo transparente) en `/dev/shm/ar_seg.raw`
     para que Godot superponga a la persona como `Sprite3D` (`SegQuad`) y el perro
     pueda pasar por delante o por detrás. Godot solo publica ambos buffers cuando la
     secuencia confirma que pertenecen al mismo frame.
   - Detecta personas, mapea el punto medio de los tobillos al cuadrado `0–100%`
     mediante homografía y envía los datos por UDP (`9999`) a Godot.
2. **Acto 2**:
   - Segmenta solo a las personas cuyos pies estén dentro del rectángulo calibrado
     (`in_zone == True`), salvo que se desactive el filtro de zona.
   - Genera el recorte directamente desde el área de la persona, sin construir
     primero una imagen RGBA del tamaño completo de la cámara.
   - Compone un canvas fijo `512x512` con la persona recortada, escalada sin
     deformar y con los pies abajo, en `/dev/shm/ar_person.raw`
     (`--no-person-shm` lo desactiva). Godot lo usa para el `Sprite3D` (`PersonSprite`)
     que camina por la aldea.
   - Si nadie está en la zona, escribe un canvas transparente. Para conservar
     también los cutouts de tamaño completo de versiones anteriores, usa
     `--keep-act2-full-cutouts`.

Para medir el tiempo de captura, preparación, inferencia, composición, escritura
y UI, añade `--profile`; imprime FPS y percentiles p50/p95 cada 5 segundos.
`--inference-scale` reduce solo la imagen de entrada a MediaPipe, no la resolución
de captura ni del frame publicado a Godot.

## Calibración 3D/2D e interfaz (ventana OpenCV)

La UI solo aparece en la ventana local (`AR Fusionado - Calibracion y Deteccion`);
nunca se dibuja sobre los frames escritos en `/dev/shm`.

Al iniciar, elige automáticamente la mejor cámara activa e inicia con la última calibración guardada (`.ar_calibration.json`) o con el trapecio por defecto, sin bloquear la consola. Las medidas físicas (`2.0 x 1.5` m por defecto) y la cámara pueden ajustarse en vivo desde la ventana.

- **Picker de 4 esquinas**: arrastra las esquinas o pulsa `RECALIBRAR` (`R`) para marcar `Fondo-Izq`, `Fondo-Der`, `Frente-Der`, `Frente-Izq`.
- **Calibración 3D**: estima la distancia focal, resuelve `solvePnP` (`SOLVEPNP_IPPE`) y proyecta la caja 3D sobre el suelo. Botón `ENVIAR CALIB` o tecla `S` la envía a Godot por UDP `9997` y la guarda para próximos arranques (o automático con `--auto-send-calib`).
- **Ajuste de FOV y medidas**: `FOV -` / `FOV +` (teclas `-` / `+`), `AUTO` (`F`), edición de ancho/largo (`W` / `L` o botones `+/-` en el panel inferior).
- **Cámara en vivo**: botón `CAM` o tecla `C` para reescanear y rotar entre cámaras activas.
- **Reiniciar / defecto**: `RECALIBRAR` (`R`) limpia las 4 esquinas; `T` restaura el trapecio por defecto.
- **Modos y UI**: `UI: ON/OFF` (`H`), `ACTO 1/2` (`A`), `ZONA: SOLO AREA/TODOS` (`Z`).
- **Personas simuladas**: clic izquierdo dentro de la zona crea una persona simulada; arrastrar para mover; clic derecho o `D`/`Del` elimina; teclas `1–5` cambian su estado (`idle`, `hand_raised`, `both_hands_up`, `crouching`, `waving`).
- **Salir**: `Q` o `ESC` (o `--headless` para correr sin ventana).

## Protocolo UDP

- **Órdenes entrantes (`0.0.0.0:9998`)**: `"1"` / `"ACTO_1"` / `"ACTO1"`, `"2"` / `"ACTO_2"` / `"ACTO2"`, y `"CALIB"` / `"SEND_CALIB"`.
- **Calibración 3D saliente (`127.0.0.1:9997`)**:

```json
{
  "fov": 48.5,
  "pos": [0.0, 1.35, 2.6],
  "rot": [-20.0, 0.0, 0.0],
  "zone_size": [2.0, 1.5]
}
```

- **Poses salientes (`127.0.0.1:9999`)**: JSON compacto o binario de 16 bytes por pose en zona (`--udp-format binary`):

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
su relación ancho/alto; Godot escala el `Sprite3D` para que mida `1.7 m` reales.

## Instalación y ejecución

Python 3.12+ con `uv` (`pyproject.toml` y `uv.lock` en esta carpeta):

```bash
cd vision
uv sync
uv run main
```

También funciona con `main.py`, como script `ar-vision` o como módulo:

```bash
uv run main.py
uv run ar-vision
uv run python -m ar_vision
```

Opciones principales de CLI (`uv run main.py --help` para ver todas):

- `--camera N` / `--list-cameras`: fija índice de cámara o lista las detectadas.
- `--sim` / `--video RUTA`: ejecuta sin cámara física (personas simuladas) o con un video en bucle.
- `--zone-width W --zone-length L`: fija medidas del rectángulo en metros.
- `--picker` / `--default-calib`: fuerza el picker vacío desde cero o el trapecio por defecto ignorando la calibración guardada.
- El inicio muestra el selector de cámara; `--camera N` selecciona una directamente y
  `--auto-camera` omite la pregunta. Si la consola no es interactiva, usa la cámara activa preferida.
- La captura solicita hasta `1920x1080 @ 30 FPS` y conserva las dimensiones negociadas.
  `--width W --height H` fija el tamaño de salida y redimensiona si hace falta.
- `--ask-camera` fuerza el selector / `--ask-zone` solicita las medidas de zona por consola.
- `--auto-send-calib`: envía calibración por UDP `9997` automáticamente al modificar las esquinas.
- `--acto {1,2}` / `--headless`: inicia en Acto 1 o 2 y opcionalmente sin ventana OpenCV.

Para correr las pruebas unitarias:

```bash
uv run python -m unittest discover -s tests -v
```

El modelo `models/pose_landmarker_lite.task` está incluido; si falta, el script lo
descarga automáticamente desde Google Storage.
