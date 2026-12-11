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

<img src="escena-3d.svg" alt="Diagrama espacial de cámara, plano de silueta, perro y plano de sombra" width="100%">

La ventana se compone de dos capas: el video real como `TextureRect` 2D y, delante, un `SubViewport` transparente que renderiza los objetos 3D. El `SegQuad` es un plano frente a la `Camera3D`, ajustado a su frustum; su máscara de alfa escribe profundidad para que el perro quede detrás de la persona cuando la geometría lo coloca más lejos.

El plano del suelo recibe la sombra del perro mediante el shader de atenuación de luz, dibujada como sombra semitransparente sobre la cámara. El recorte de la persona no produce esa sombra. `SegQuad` está sin sombreado y no proyecta sombras; esto evita que la luz 3D altere el color de la imagen real.

## Cuello de botella a 1080p

Frame + recorte representan unos **16.6 MB escritos por frame**: ~**498 MB/s a 30 fps**, ~**995 MB/s a 60 fps**, antes de contar la lectura por Godot y la subida a GPU. Para localizar el lag, mide primero `inferencia`, `preparacion` y `salidas_shm` con `--profile`. Si la carga está en archivos/copias, el paso de mayor impacto sería compartir buffers persistentes (por ejemplo, `mmap`/anillo) y sincronizarlos por secuencia; si está en el modelo, prueba una escala de inferencia menor. Consulta [límites y opciones](04-problemas-y-solucion.md) y el [detalle de buffers](02-buffers-y-mascara.md).
