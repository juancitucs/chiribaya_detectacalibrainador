extends RefCounted
class_name SharedFramePair

static var frame_width: int = 0
static var frame_height: int = 0
static var camera_texture: ImageTexture
static var segmentation_texture: ImageTexture
static var _camera_image: Image
static var _segmentation_image: Image
static var _sequence: int = -1


static func initialize(width: int, height: int) -> void:
	if width <= 0 or height <= 0:
		return
	if camera_texture != null and width == frame_width and height == frame_height:
		return
	frame_width = width
	frame_height = height
	_camera_image = Image.create(width, height, false, Image.FORMAT_RGBA8)
	_segmentation_image = Image.create(width, height, false, Image.FORMAT_RGBA8)
	if camera_texture == null:
		camera_texture = ImageTexture.create_from_image(_camera_image)
		segmentation_texture = ImageTexture.create_from_image(_segmentation_image)
	else:
		camera_texture.set_image(_camera_image)
		segmentation_texture.set_image(_segmentation_image)


static func update(
		frame_path: String,
		segmentation_path: String,
		sequence_path: String,
		size_path: String,
		default_width: int,
		default_height: int
	) -> bool:
	var sequence := _read_integer(sequence_path)
	if sequence < 0:
		_sequence = -1
		return false
	if sequence % 2 != 0 or sequence == _sequence:
		return false

	var size := _read_size(size_path, default_width, default_height)
	var width := size.x
	var height := size.y
	var expected_bytes := width * height * 4
	if not FileAccess.file_exists(frame_path) or not FileAccess.file_exists(segmentation_path):
		return false
	var camera_bytes := FileAccess.get_file_as_bytes(frame_path)
	var segmentation_bytes := FileAccess.get_file_as_bytes(segmentation_path)
	if camera_bytes.size() != expected_bytes or segmentation_bytes.size() != expected_bytes:
		return false
	if _read_integer(sequence_path) != sequence:
		return false

	initialize(width, height)
	_camera_image.set_data(width, height, false, Image.FORMAT_RGBA8, camera_bytes)
	_segmentation_image.set_data(width, height, false, Image.FORMAT_RGBA8, segmentation_bytes)
	camera_texture.update(_camera_image)
	segmentation_texture.update(_segmentation_image)
	_sequence = sequence
	return true


static func _read_integer(path: String) -> int:
	if not FileAccess.file_exists(path):
		return -1
	var value := FileAccess.get_file_as_string(path).strip_edges()
	if not value.is_valid_int():
		return -1
	return int(value)


static func _read_size(path: String, fallback_width: int, fallback_height: int) -> Vector2i:
	if not FileAccess.file_exists(path):
		return Vector2i(fallback_width, fallback_height)
	var parts := FileAccess.get_file_as_string(path).strip_edges().split(" ", false)
	if parts.size() != 2:
		return Vector2i(fallback_width, fallback_height)
	var width := int(parts[0])
	var height := int(parts[1])
	if width <= 0 or height <= 0:
		return Vector2i(fallback_width, fallback_height)
	return Vector2i(width, height)
