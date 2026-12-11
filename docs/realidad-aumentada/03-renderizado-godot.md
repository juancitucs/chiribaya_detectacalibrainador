# 3. Qué dibuja Godot y dónde

```mermaid
flowchart TB
    subgraph Ventana[Ventana de Godot]
      BG[CanvasLayer 0<br/>CameraFeed: TextureRect 2D] --> COMP[Composición en pantalla]
      subgraph VP[CanvasLayer AR3DLayer · SubViewport transparente]
        CAM[Camera3D calibrada]
        Q[SegQuad · Sprite3D<br/>a distancia de cámara]
        DOG[Perro 3D en el mundo]
        FLOOR[Plano de suelo + shader de sombra]
        CAM --> Q
        DOG --> FLOOR
      end
      VP --> COMP
    end
    SHM[/dev/shm: ar_frame + ar_seg/] --> BG
    SHM --> Q
```

La imagen real se muestra como un `TextureRect` 2D a pantalla completa. Encima, un `SubViewport` con fondo transparente renderiza la escena 3D; sus píxeles transparentes dejan ver el video 2D.

`SegQuad` es hijo de la `Camera3D`, queda frente a ella y ajusta su tamaño al frustum y a las dimensiones del frame. Está sin sombreado y no proyecta sombras. `ALPHA_CUT_OPAQUE_PREPASS` escribe profundidad en la silueta opaca: cuando el perro está detrás de una parte visible de la persona, esa zona del quad lo ocluye.

El perro sí recibe luz y proyecta su sombra sobre el plano. El material del suelo usa la atenuación de la luz para dibujar la sombra como una capa oscura transparente sobre la cámara real. Por tanto, la sombra no procede del sprite recortado ni es una sombra física de la persona.

La cámara y la máscara se suben juntas a `ImageTexture`. La escena adapta el tamaño de imagen cuando cambia la resolución negociada por la webcam.
