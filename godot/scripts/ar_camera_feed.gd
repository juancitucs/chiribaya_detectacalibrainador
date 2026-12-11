extends TextureRect
class_name ARCameraFeed

signal frame_size_changed(size: Vector2i)

@export var shm_path: String = "/dev/shm/ar_frame.raw"
@export var frame_width: int = 1280
@export var frame_height: int = 720
@export var size_meta_path: String = "/dev/shm/ar_frame.size"
@export var stretch_cover: bool = true
@export var mirror_horizontal: bool = false

var _expected_bytes: int = 0
var _img: Image
var _tex: ImageTexture
var _last_size_poll_ms: int = 0


func _ready() -> void:
	set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	mouse_filter = Control.MOUSE_FILTER_IGNORE
	expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_COVERED if stretch_cover else TextureRect.STRETCH_KEEP_ASPECT_CENTERED
	flip_h = mirror_horizontal

	_expected_bytes = frame_width * frame_height * 4
	_img = Image.create(frame_width, frame_height, false, Image.FORMAT_RGBA8)
	_tex = ImageTexture.create_from_image(_img)
	texture = _tex


func _process(_delta: float) -> void:
	_update_frame_size()
	if not FileAccess.file_exists(shm_path):
		return

	var bytes := FileAccess.get_file_as_bytes(shm_path)
	if bytes.size() != _expected_bytes:
		return

	_img.set_data(frame_width, frame_height, false, Image.FORMAT_RGBA8, bytes)
	_tex.update(_img)


func _update_frame_size() -> void:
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
	_img = Image.create(frame_width, frame_height, false, Image.FORMAT_RGBA8)
	_tex.set_image(_img)
	frame_size_changed.emit(Vector2i(frame_width, frame_height))
