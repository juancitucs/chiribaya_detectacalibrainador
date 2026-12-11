extends RefCounted
class_name ShmTexture

## Actualiza una ImageTexture desde un buffer RGBA compartido.

var path: String
var width: int
var height: int
var image: Image
var texture: ImageTexture

var _expected_bytes: int
var _size_path: String = "/dev/shm/ar_frame.size"
var _last_size_poll_ms: int = 0


func _init(shm_path: String, frame_width: int, frame_height: int, size_path: String = "/dev/shm/ar_frame.size") -> void:
	path = shm_path
	width = frame_width
	height = frame_height
	_size_path = size_path
	_expected_bytes = width * height * 4
	image = Image.create(width, height, false, Image.FORMAT_RGBA8)
	texture = ImageTexture.create_from_image(image)


func update() -> bool:
	_update_size()
	if not FileAccess.file_exists(path):
		return false

	var bytes := FileAccess.get_file_as_bytes(path)
	if bytes.size() != _expected_bytes:
		return false

	image.set_data(width, height, false, Image.FORMAT_RGBA8, bytes)
	texture.update(image)
	return true


func _update_size() -> void:
	var now := Time.get_ticks_msec()
	if now - _last_size_poll_ms < 500 or not FileAccess.file_exists(_size_path):
		return
	_last_size_poll_ms = now
	var parts := FileAccess.get_file_as_string(_size_path).strip_edges().split(" ", false)
	if parts.size() != 2:
		return
	var new_width := int(parts[0])
	var new_height := int(parts[1])
	if new_width <= 0 or new_height <= 0 or (new_width == width and new_height == height):
		return
	width = new_width
	height = new_height
	_expected_bytes = width * height * 4
	image = Image.create(width, height, false, Image.FORMAT_RGBA8)
	texture.set_image(image)
