extends Control

const SHM_PATH := "/dev/shm/ar_frame.raw"
const ANCHO := 1280
const ALTO := 720
const BYTES_ESPERADOS := ANCHO * ALTO * 4

var camara_rect: TextureRect
var img: Image
var tex: ImageTexture


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)

	# Solo creamos el visor de la cámara; todo lo que esté detrás en el árbol se verá en la zona transparente
	camara_rect = TextureRect.new()
	camara_rect.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	camara_rect.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	camara_rect.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	add_child(camara_rect)

	img = Image.create(ANCHO, ALTO, false, Image.FORMAT_RGBA8)
	tex = ImageTexture.create_from_image(img)
	camara_rect.texture = tex


func _process(_delta: float) -> void:
	if not FileAccess.file_exists(SHM_PATH):
		return

	var bytes := FileAccess.get_file_as_bytes(SHM_PATH)
	if bytes.size() != BYTES_ESPERADOS:
		return

	img.set_data(ANCHO, ALTO, false, Image.FORMAT_RGBA8, bytes)
	tex.update(img)
