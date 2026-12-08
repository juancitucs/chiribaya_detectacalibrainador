extends RefCounted
class_name ShmTexture

## Carga un archivo .raw RGBA desde /dev/shm en una ImageTexture reutilizable.
## Reutiliza Image/ImageTexture para no asignar memoria en cada frame.

var path: String
var width: int
var height: int
var image: Image
var texture: ImageTexture

var _expected_bytes: int


func _init(shm_path: String, frame_width: int, frame_height: int) -> void:
	path = shm_path
	width = frame_width
	height = frame_height
	_expected_bytes = width * height * 4
	image = Image.create(width, height, false, Image.FORMAT_RGBA8)
	texture = ImageTexture.create_from_image(image)


func update() -> bool:
	if not FileAccess.file_exists(path):
		return false

	var bytes := FileAccess.get_file_as_bytes(path)
	if bytes.size() != _expected_bytes:
		return false

	image.set_data(width, height, false, Image.FORMAT_RGBA8, bytes)
	texture.update(image)
	return true
