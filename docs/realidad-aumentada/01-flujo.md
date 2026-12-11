# 1. Flujo de cada frame

```mermaid
sequenceDiagram
    participant Cam as Cámara / OpenCV
    participant Py as Pipeline Python
    participant MP as MediaPipe
    participant Mem as /dev/shm
    participant Godot

    Cam->>Py: frame BGR a tamaño negociado
    Py->>Py: preparar orientación y frame de salida
    Py->>MP: RGB reducido (por defecto 0.5×)
    MP-->>Py: poses + máscaras de confianza
    Py->>Py: conservar poses válidas y combinar máscara
    Py->>Py: aplicar alfa al frame original de resolución completa
    Py->>Mem: secuencia impar (escritura en curso)
    Py->>Mem: ar_frame.raw + ar_seg.raw
    Py->>Mem: secuencia par (pareja lista)
    Py-->>Godot: poses/calibración por UDP
    Godot->>Mem: lee secuencia, dimensiones y ambos RGBA
    Godot->>Godot: valida tamaño y secuencia estable
    Godot->>Godot: actualiza ambas ImageTexture
```

La reducción se aplica a la inferencia, no a la imagen de cámara: la máscara estimada se escala de vuelta y el recorte se compone con el frame original. Así se ahorra trabajo del modelo sin reducir la resolución de presentación.

La secuencia impar/par evita leer el fondo nuevo junto con una máscara vieja. UDP se usa para datos pequeños de pose y calibración; los píxeles viajan por los archivos temporales compartidos.
