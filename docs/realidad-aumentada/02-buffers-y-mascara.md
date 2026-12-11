# 2. Buffers compartidos y máscara

Los `.raw` son bytes RGBA8 consecutivos en memoria compartida (`/dev/shm`, normalmente tmpfs en Linux). No tienen encabezado: Godot calcula el tamaño esperado como `ancho × alto × 4` usando `ar_frame.size`.

| Archivo | Contenido | Dimensiones / uso |
|---|---|---|
| `/dev/shm/ar_frame.raw` | Imagen completa de cámara, RGBA8. | Ancho y alto reales de la cámara. Fondo 2D en Godot. |
| `/dev/shm/ar_seg.raw` | Mismo RGB, alfa derivado de segmentación. | Mismo tamaño. Textura del plano de persona en Acto 1. |
| `/dev/shm/ar_person.raw` | Persona recortada y ajustada a canvas transparente. | 512×512 RGBA8 para Acto 2. |
| `/dev/shm/ar_frame.size` | Texto ASCII: `ancho alto`. | Permite adaptar texturas al dispositivo conectado. |
| `/dev/shm/ar_frame.seq` | Contador ASCII impar/par. | Impar = Python escribe; par estable = pareja lista. |

Los frames se escriben primero a un archivo temporal y se renombran. En Acto 1, el contador impar/par cubre la publicación de las dos imágenes; Godot vuelve a comprobar el contador después de leerlas y descarta la pareja si cambió.

## Del frame a la silueta

<img src="mascara-ejemplo.svg" alt="Ejemplo esquemático de frame, confianza de máscara y recorte RGBA" width="100%">

Esquema ilustrativo, no una captura de cámara. La máscara de MediaPipe contiene confianza por píxel. Python combina las máscaras de personas admitidas, convierte la confianza en alfa (umbral predeterminado `0.58`, borde suavizado `1 px`) y conserva los colores del frame original. El área transparente recibe color de borde cercano para reducir halos al filtrar la textura.

En Godot, el fondo es la textura original y la textura segmentada se proyecta en un `Sprite3D`. Su alfa descarta los píxeles del fondo; los píxeles de la persona escriben profundidad y pueden ocultar el perro si queda detrás.

## Coste de transferencia a 1080p

Una imagen RGBA de 1920×1080 ocupa **8.29 MB** (7.91 MiB). Frame + recorte escriben unos **16.6 MB por frame**, cerca de **498 MB/s a 30 fps** o **995 MB/s a 60 fps**, sin contar lecturas/copias de Godot. `ar_person.raw` añade ~1 MB por frame en Acto 2. Esto explica por qué reducir solo la inferencia no elimina todo el coste de memoria; mide `salidas_shm` y la carga de Godot antes de cambiar la resolución de la máscara o el protocolo.
