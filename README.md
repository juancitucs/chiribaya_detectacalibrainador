# AR Unificado (`ar_unico.py`)

Unifica la calibración de zona y tracking de `body-tracking` con la salida RGBA en `/dev/shm` de `segmentarPersona`, usando un único modelo **`pose_landmarker_lite.task`** de MediaPipe (`output_segmentation_masks=True`).

## Comportamiento por Acto

1. **Acto 1 (por defecto)**:
   - Escribe la **cámara completa limpia** (sin UI ni dibujos de calibración) en `/dev/shm/ar_frame.raw` (`1280x720` RGBA, Alfa = `255`).
   - Escribe en paralelo la **silueta segmentada** (fondo transparente) en `/dev/shm/ar_seg.raw` para que Godot pueda superponerla como `Sprite3D` en el mundo 3D y permitir que el Perro Chiribaya pase por detrás y por delante de las personas.
   - Detecta personas, mapea el punto medio de sus pies al cuadrado `0–100%` mediante homografía y envía sus datos por UDP a Godot.
2. **Acto 2**:
   - **Segmenta únicamente a las personas cuyo punto medio de los pies esté dentro del trapecio calibrado** (`in_zone == True`).
   - Escribe el recorte tanto en `/dev/shm/ar_frame.raw` como en `/dev/shm/ar_seg.raw` (desactivable con `--no-seg-shm`).
   - Además compone un **canvas fijo `512x512`** con la persona recortada, escalada sin deformar, centrada en horizontal y con los pies en el borde inferior, en `/dev/shm/ar_person.raw` (desactivable con `--no-person-shm`). Godot lo usa para el `Sprite3D` que camina por la aldea.
   - Si no hay nadie dentro de la zona, escribe un frame completamente transparente.

## Interfaz de calibración (ventana OpenCV)

La UI se muestra solo en la ventana local (`AR Unificado - Calibracion`) y **nunca** se dibuja sobre el frame enviado a `/dev/shm`.

- Arrastrar las 4 esquinas del trapecio para calibrar la zona del suelo.
- `Minimapa Godot` arriba a la derecha con las posiciones proyectadas (`0–100%`).
- Botón `UI: ON/OFF` o tecla `H` para ocultar/mostrar las guías.
- Botón `ACTO 1: CAMARA COMPLETA` / `ACTO 2: RECORTE EN ZONA` (o tecla `A`) para alternar entre Acto 1 y Acto 2.
- Botón `ZONA: SOLO AREA` / `ZONA: TODOS` (o tecla `Z`) para activar o desactivar el filtro de área de activación y permitir recortar a todos los que aparezcan.
- Click izquierdo dentro del trapecio para crear persona simulada, arrastrar para mover, click derecho para borrar, teclas `1–5` para cambiar estado.
- `Q` o `ESC` para salir (también disponible `--headless` para ejecutar sin ventana).

## UDP no bloqueante

- **Recibe órdenes** en `0.0.0.0:9998`: `"1"` / `"ACTO_1"` o `"2"` / `"ACTO_2"`.
- **Envía a Godot** (`127.0.0.1:9999`) JSON compacto (o binario de 16 bytes con `--udp-format binary`):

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

`person.fill` es la altura de la persona dentro del canvas (`0–1`) y `person.aspect` su ancho/alto; Godot escala el `Sprite3D` para que la persona mida 1.7 m reales.

## Ejecución

```bash
cd ar_unificado
uv run ar_unico.py
```
