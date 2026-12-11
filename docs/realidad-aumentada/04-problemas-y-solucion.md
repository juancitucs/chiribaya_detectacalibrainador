# 4. Problemas observados y solución aplicada

```mermaid
flowchart LR
    P[1080p + trabajo por píxel] --> S[Inferencia a media resolución]
    J[Fondo y máscara desfasados] --> Q[Publicación impar/par + lectura en pareja]
    H[Halo / borde descolorido] --> M[Umbral de confianza + feather fino + color de borde]
    C[Color distinto en plano 3D] --> N[Sprite sin sombreado + tonemapping lineal en Acto 1]
    O[Perro atraviesa la silueta] --> D[Alfa escribe profundidad en prepasada]
```

| Síntoma | Causa probable | Qué hace la solución actual |
|---|---|---|
| Caídas al usar 1080p | El tamaño de captura amplifica inferencia, copias y composición. | MediaPipe recibe 960×540 por defecto si la fuente es 1920×1080; el output sigue siendo 1080p. |
| Estelas / recorte que “nada” | Fondo y alfa de instantes distintos, o máscara que cambia entre inferencias. | Lectura coherente del par evita el desfase de publicación. La predicción de segmentación sigue teniendo variación propia del modelo. |
| Borde gris/descolorido | Confianza incierta y mezcla del color de fondo en píxeles de borde; filtrado y tonemapping también influyen. | Umbral `0.58`, feather `1 px`, sangrado de color y pipeline de color lineal en Acto 1. |
| Recorte parece cuadrado o el perro tapa a la persona | Material transparente sin escritura de profundidad correcta. | Prepasada opaca basada en alfa. No usar para generar sombra del sprite. |

## Qué medir si aún hay lag

1. Ejecutar Python con `--profile`: comparar `inferencia`, `preparacion` y `salidas_shm` a 1280×720 y 1920×1080.
2. Si domina inferencia, probar `--inference-scale 0.4` o 0.35 y comprobar calidad de contorno; no cambiar captura.
3. Si domina `salidas_shm`, medir conversión BGR→RGBA, creación de alfa, escrituras y `build_cutout_rgba` por separado. A 1080p, los dos RGBA de Acto 1 implican ~498 MB/s de escritura a 30 fps, además de copias/lecturas.
4. Si domina Godot, perfilar el coste de lectura de archivos y subida de texturas. El protocolo actual hace lectura de archivos por frame; una región `mmap` o buffer de anillo puede reducir copias, pero implica un contrato binario y sincronización más complejos.

La prioridad de la siguiente optimización debería salir de esas mediciones. Las opciones con mayor potencial son escribir el frame de cámara desde un buffer compartido sin copias y separar la frecuencia de inferencia de la de presentación, manteniendo cada máscara asociada a su frame. Bajar la resolución de salida acelera todo, pero reduce nitidez; no es el primer ajuste si se requiere 1080p.
