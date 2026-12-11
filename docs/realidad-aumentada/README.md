# Realidad aumentada: cómo funciona

Guía técnica visual del recorrido cámara → Python → `/dev/shm` → Godot. Para entenderlo de principio a fin, empieza por el [diagrama unificado](00-sistema-completo.md); luego están las páginas de detalle.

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

## Páginas

1. [Sistema completo: antes → ahora](00-sistema-completo.md)
2. [Flujo de cada frame](01-flujo.md)
3. [Archivos compartidos y máscara](02-buffers-y-mascara.md)
4. [Composición y render 3D en Godot](03-renderizado-godot.md)
5. [Problemas, límites y siguiente optimización](04-problemas-y-solucion.md)
