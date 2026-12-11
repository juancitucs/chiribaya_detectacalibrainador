extends TextureRect
class_name ARCameraFeed

signal frame_size_changed(size: Vector2i)

@export var shm_path: String = "/dev/shm/ar_frame.raw"
@export var frame_width: int = 1280
@export var frame_height: int = 720
@export var size_meta_path: String = "/dev/shm/ar_frame.size"
@export var sequence_path: String = "/dev/shm/ar_frame.seq"
@export var segmentation_path: String = "/dev/shm/ar_seg.raw"
@export var stretch_cover: bool = true
@export var mirror_horizontal: bool = false

var _expected_bytes: int = 0
var _legacy_image: Image
var _legacy_texture: ImageTexture
var _last_size_poll_ms: int = 0


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_COVERED if stretch_cover else TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	flip_h = mirror_horizontal

	SharedFramePair.initialize(frame_width, frame_height)
	texture = SharedFramePair.camera_texture
	_expected_bytes = frame_width * frame_height * 4
	_legacy_image = Image.create(frame_width, frame_height, false, Image.FORMAT_RGBA8)
	_legacy_texture = ImageTexture.create_from_image(_legacy_image)


func _process(_delta: float) -> void:
	if not FileAccess.file_exists(sequence_path):
		_update_legacy_size()
		_update_legacy_frame()
		return
	var old_size := Vector2i(SharedFramePair.frame_width, SharedFramePair.frame_height)
	SharedFramePair.update(
		shm_path,
		segmentation_path,
		sequence_path,
		size_meta_path,
		frame_width,
		frame_height
	)
	frame_width = SharedFramePair.frame_width
	frame_height = SharedFramePair.frame_height
	if Vector2i(frame_width, frame_height) != old_size:
		frame_size_changed.emit(Vector2i(frame_width, frame_height))


func _update_legacy_frame() -> void:
	if not FileAccess.file_exists(shm_path):
		return
	var bytes := FileAccess.get_file_as_bytes(shm_path)
	if bytes.size() != _expected_bytes:
		return
	_legacy_image.set_data(frame_width, frame_height, false, Image.FORMAT_RGBA8, bytes)
	_legacy_texture.update(_legacy_image)
	texture = _legacy_texture


func _update_legacy_size() -> void:
	var now := Time.get_ticks_msec()
	if now - _last_size_poll_ms < 500 or not FileAccess.file_exists(size_meta_path):
		return
	_last_size_poll_ms = now
	var parts := FileAccess.get_file_as_string(size_meta_path).strip_edges().split(" ", false)
	if parts.size() != 2:
		return
	var new_width := int(parts[0])
	var new_height := int(parts[1])
	if new_width <= 0 or new_height <= 0 or (new_width == frame_width and new_height == frame_height):
		return
	frame_width = new_width
	frame_height = new_height
	_expected_bytes = frame_width * frame_height * 4
	_legacy_image = Image.create(frame_width, frame_height, false, Image.FORMAT_RGBA8)
	_legacy_texture.set_image(_legacy_image)
	frame_size_changed.emit(Vector2i(frame_width, frame_height))
