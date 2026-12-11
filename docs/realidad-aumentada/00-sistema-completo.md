# Sistema de realidad aumentada · de cámara a escena

Una vista única de qué ocurría con el recorte, qué se corrigió y cómo se dibuja la escena. La máscara es una estimación de confianza de MediaPipe; no es una imagen binaria perfecta.

## La máscara: antes y ahora

<img src="mascara-ejemplo.svg" alt="Del frame a la confianza de segmentación y al recorte RGBA" width="100%">

| Antes: lo que se veía | Ajuste actual | Efecto esperado |
|---|---|---|
| Contorno con halo, borde lavado o tembloroso. | Umbral de confianza `0.58`, feather `1 px` y color de borde extendido bajo el alfa transparente. | Menos fondo mezclado en el contorno y menos halo con filtrado lineal. |
| En algunos frames el recorte no coincidía exactamente con el fondo. | Publicación coordinada de `ar_frame.raw` + `ar_seg.raw`; contador impar/par y validación en Godot. | Evita emparejar dos imágenes escritas en instantes diferentes. |
| El rectángulo completo podía tapar objetos virtuales. | La textura alfa vive en un `Sprite3D` con prepasada de profundidad. | Solo la silueta opaca puede ocluir el perro. |

Los píxeles transparentes conservan RGB de borde vecino para que el muestreo de textura no arrastre el color del fondo. El umbral y feather están en Python; el umbral de alpha-cut de Godot controla la escritura de profundidad. Son dos filtros distintos.

## Recorrido de un frame

```mermaid
flowchart LR
    C[Cámara<br/>frame n · resolución nativa] --> P[Python / OpenCV<br/>orientación y conversión]
    P -->|RGB a 0.5× por defecto| MP[MediaPipe<br/>Pose Landmarker]
    MP --> R[Poses + máscara de confianza]
    P --> RGB[Frame original RGBA]
    R --> A[Combinar personas válidas<br/>confianza → alfa]
    RGB --> CUT[RGB original + alfa]
    A --> CUT
    RGB --> SHM[(tmpfs /dev/shm)]
    CUT --> SHM
    SHM -->|frame + máscara + secuencia| G[Godot<br/>ImageTexture]
    R -->|poses y calibración · UDP| G
    G --> COMP[Video 2D + SubViewport 3D transparente]
```

La captura conserva la resolución que negocia la webcam. En 1920×1080, `--inference-scale 0.5` manda 960×540 a MediaPipe y escala su máscara a la resolución original para componerla con el RGB nativo. La reducción ahorra inferencia, pero no elimina el trabajo de componer, escribir, leer y subir las dos imágenes completas.

## Archivos y responsabilidades

| Dato | Quién lo produce | Quién lo consume |
|---|---|---|
| `ar_frame.raw` · RGBA8 de cámara | Python | `TextureRect` de fondo 2D |
| `ar_seg.raw` · RGB de cámara + alfa de persona | Python | `SegQuad` (`Sprite3D`) |
| `ar_frame.size` · ancho y alto ASCII | Python | Reconstrucción de `Image` en Godot |
| `ar_frame.seq` · impar escribiendo / par listo | Python | Lectura coherente de la pareja por Godot |
| UDP · poses, pies y calibración | Python | Control de cámara/profundidad/actores |
| `ar_person.raw` · recorte 512×512 RGBA | Python, Acto 2 | Sprite de persona del Acto 2 |

Los `.raw` son RGBA8 sin encabezado; cada imagen a 1920×1080 ocupa 8.29 MB. El protocolo actual publica los dos frames de Acto 1 mediante archivos temporales y renombre, y usa secuencia impar/par para que Godot descarte una lectura incompleta o mezclada.

## La escena 3D: capas y oclusión

<img src="escena-3d.png" alt="Render 3D de la escena de Acto 1: Camera3D en trípode, su frustum hasta el SegQuad con la silueta de la persona, el Perro Chiribaya de pie sobre el suelo con su sombra, y un recuadro con la vista desde la cámara" width="100%">

La figura es un render 3D hecho en Blender con el modelo rigged real del Perro Chiribaya (`godot/models/perro_chiribaya_rig.glb`) y una textura sintética de persona equivalente a un frame de `ar_seg.raw`. Puedes regenerarla con los scripts de [`tools/`](tools/render_escena_blender.py). Las posiciones siguen a `godot/scenes/act1.tscn`:

1. **Camera3D**: está en `(0, 1.35, 2.6)` con FOV vertical de 55° e inclinación de 20° hacia abajo. Es la lente virtual calibrada: de ella salen las líneas del frustum y, como hijo suyo, el SegQuad.
2. **SegQuad** (`Sprite3D`, `godot/scripts/seg_quad.gd`): va pegado a la cámara en `(0, 0, -profundidad)` y se escala para cubrir exactamente el alto del frustum a esa distancia: `alto = 2 · profundidad · tan(FOV/2)`. La profundidad no es fija: parte de `depth_default = 2.2` (recortada entre 0.5 y 10 m) y se ajusta siguiendo el rayo que pasa por los pies de la persona (`feet_norm`) hasta cortar el suelo `y=0`; con eso, el quad queda a la profundidad axial de ese punto del suelo. En la figura se usa una profundidad de trabajo de 1,35 m y el tamaño no está a escala. Solo la silueta opaca escribe profundidad (`ALPHA_CUT_OPAQUE_PREPASS`, umbral de alfa 0.35 en Godot), porque el resto del quad es transparente: por eso el perro desaparece detrás de la persona si está más lejos que el quad, y pasa por delante si está más cerca.
3. **Perro 3D**: la entidad del Acto 1 instanciada en el origen, de pie sobre el suelo. Recibe luz, proyecta sombra y respeta la profundidad que escribe el SegQuad.
4. **Suelo y sombra**: `ShadowFloor` es un plano de 40×40 m en `y=0` con el shader `shadow_floor.gdshader`. No dibuja suelo visible: solo acumula en alfa la atenuación de la luz direccional (`shadow_opacity 0.48`, máximo `0.78`), así la sombra del perro se dibuja semitransparente sobre el video real. La sombra nunca es de la persona: el SegQuad no proyecta sombras y está sin sombreado, para que la luz 3D tampoco altere el color de la foto recortada.
5. **Composición final** (recuadro): lo que ve el jugador son dos capas: el video real como `TextureRect` 2D (`CanvasLayer 0`) y encima un `SubViewport` 3D transparente. Todo píxel transparente del viewport deja ver el video; la silueta del SegQuad y el perro se dibujan delante, con la oclusión por profundidad explicada en el punto 2.

## Calibración y transformación, en la práctica

Calibra la webcam una vez por instalación. Si mueves la cámara, repite el proceso:

1. Marca las 4 esquinas de la zona en la imagen. La zona mide 2,0 × 1,5 m por defecto y las esquinas se guardan en `vision/.ar_calibration.json`.
2. Python calcula la homografía del suelo con OpenCV. Con esa matriz conviertes los píxeles de los pies a `zone_pct`, la posición de 0 a 100 % dentro de la zona. La focal sale de la misma homografía, salvo que la ajustes a mano.
3. Con `solvePnP`, Python obtiene la rotación y la posición de la cámara en metros, y convierte el eje de OpenCV al de Godot. El resultado viaja por UDP (puerto 9997) como `fov`, `pos` y `rot`. Godot aplica esos tres valores a la `Camera3D` del Acto 1.

La transformación se usa en dos sitios: la homografía ubica a la persona en la zona, y el rayo de la `Camera3D` por sus pies corta el suelo `y=0` para dar la profundidad del SegQuad.

## Cuello de botella a 1080p

Frame + recorte representan unos **16.6 MB escritos por frame**: ~**498 MB/s a 30 fps**, ~**995 MB/s a 60 fps**, antes de contar la lectura por Godot y la subida a GPU. Para localizar el lag, mide primero `inferencia`, `preparacion` y `salidas_shm` con `--profile`. Si la carga está en archivos/copias, el paso de mayor impacto sería compartir buffers persistentes (por ejemplo, `mmap`/anillo) y sincronizarlos por secuencia; si está en el modelo, prueba una escala de inferencia menor. Consulta [límites y opciones](04-problemas-y-solucion.md) y el [detalle de buffers](02-buffers-y-mascara.md).
