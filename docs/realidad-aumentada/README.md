# Realidad aumentada: cómo funciona

Guía técnica breve del recorrido cámara → Python → `/dev/shm` → Godot. Las páginas describen la implementación actual.

## Mapa del sistema

```mermaid
flowchart LR
    C[Webcam<br/>resolución nativa] --> P[Python + OpenCV]
    P --> I[MediaPipe Pose Landmarker<br/>inferencia reducida]
    I --> M[Máscara de confianza]
    C --> F[Frame RGBA completo]
    M --> A[Alfa + borde suavizado<br/>sobre el frame original]
    F --> SHM[(/dev/shm<br/>frame + recorte + secuencia)]
    A --> SHM
    I --> U[UDP<br/>poses y calibración]
    SHM --> G[Godot<br/>ImageTexture]
    U --> G
    G --> V[Viewport transparente 3D<br/>plano de persona + perro + sombra]
    F --> B[Fondo 2D de cámara]
    B --> O[Composición final]
    V --> O
```

## De la primera versión a la solución actual

| Antes: síntomas | Ahora: mecanismo |
|---|---|
| Inferencia sobre cada píxel de 1080p cargaba el proceso. | Captura y salida conservan resolución; MediaPipe recibe por defecto media resolución (`--inference-scale 0.5`). |
| Fondo y recorte podían pertenecer a instantes distintos. | Python publica ambos bajo una secuencia impar/par; Godot acepta solo una pareja completa y estable. |
| Bordes suaves y color del mundo 3D alteraban el recorte. | Confianza de máscara `0.58`, feather `1 px`, sangrado de color en píxeles transparentes; el quad no recibe iluminación. |
| Un recorte rectangular tapaba al perro. | El alfa del `Sprite3D` deja profundidad solo en la silueta de la persona. |

> La segmentación es una estimación de MediaPipe, no un matte perfecto. La guía de [buffers](02-buffers-y-mascara.md) muestra qué significa el alfa.

## Páginas

1. [Flujo de cada frame](01-flujo.md)
2. [Archivos compartidos y máscara](02-buffers-y-mascara.md)
3. [Composición y render 3D en Godot](03-renderizado-godot.md)
4. [Problemas y solución aplicada](04-problemas-y-solucion.md)
