extends TextureRect
class_name ARCameraFeed

@export var shm_path: String = "/dev/shm/ar_frame.raw"
@export var frame_width: int = 1280
@export var frame_height: int = 720
@export var stretch_cover: bool = true
@export var mirror_horizontal: bool = false

var _expected_bytes: int = 0
var _img: Image
var _tex: ImageTexture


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
	if not FileAccess.file_exists(shm_path):
		return

	var bytes := FileAccess.get_file_as_bytes(shm_path)
	if bytes.size() != _expected_bytes:
		return

	_img.set_data(frame_width, frame_height, false, Image.FORMAT_RGBA8, bytes)
	_tex.update(_img)
