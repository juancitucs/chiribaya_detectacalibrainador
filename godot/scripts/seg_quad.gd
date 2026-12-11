extends Sprite3D
class_name SegQuad

## Quad de persona segmentada alineado al frustum de la camara.
##
## Se coloca como hijo de la Camera3D en (0, 0, -depth) y se escala para cubrir
## exactamente el alto del frustum a esa distancia. Asi su proyeccion coincide
## 1:1 con la imagen de /dev/shm/ar_seg.raw y solo la silueta escribe
## profundidad (ALPHA_CUT_OPAQUE_PREPASS): el perro queda oculto pixel a pixel
## cuando esta detras de la persona.
##
## La profundidad se calcula con feet_norm (rayo desde la camara al piso y=0).
## Con el perro a ~2.9 m, una persona en la mitad baja del encuadre (~2.2 m)
## lo tapa; si se aleja al fondo, el perro vuelve a quedar delante.

@export var shm_path: String = "/dev/shm/ar_seg.raw"
@export var frame_width: int = 1280
@export var frame_height: int = 720
@export var size_meta_path: String = "/dev/shm/ar_frame.size"
@export var sequence_path: String = "/dev/shm/ar_frame.seq"
@export var camera_frame_path: String = "/dev/shm/ar_frame.raw"

@export_group("Profundidad")
@export var depth_default: float = 2.2
@export var depth_min: float = 0.5
@export var depth_max: float = 10.0
@export var depth_smoothing: float = 8.0

@export_group("Material")
@export var alpha_threshold: float = 0.35
@export var toggle_key: Key = KEY_P

var _camera: Camera3D
var _legacy_shm: ShmTexture
var _current_depth: float = 0.0
var _target_depth: float = 0.0
var _has_target: bool = false


func _ready() -> void:
	_camera = get_parent() as Camera3D
	if _camera == null:
		push_warning("SegQuad debe ser hijo de una Camera3D")
		return

	centered = true
	billboard = BaseMaterial3D.BILLBOARD_DISABLED
	shaded = false
	double_sided = false
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	alpha_cut = SpriteBase3D.ALPHA_CUT_OPAQUE_PREPASS
	alpha_scissor_threshold = alpha_threshold
	texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR

	SharedFramePair.initialize(frame_width, frame_height)
	texture = SharedFramePair.segmentation_texture
	_legacy_shm = ShmTexture.new(shm_path, frame_width, frame_height, size_meta_path)

	_current_depth = depth_default
	_target_depth = depth_default
	_update_transform()


func _process(delta: float) -> void:
	if FileAccess.file_exists(sequence_path):
		SharedFramePair.update(
			camera_frame_path,
			shm_path,
			sequence_path,
			size_meta_path,
			frame_width,
			frame_height
		)
		frame_width = SharedFramePair.frame_width
		frame_height = SharedFramePair.frame_height
		texture = SharedFramePair.segmentation_texture
	else:
		_legacy_shm.update()
		frame_width = _legacy_shm.width
		frame_height = _legacy_shm.height
		texture = _legacy_shm.texture

	if _has_target:
		var weight := 1.0 - exp(-depth_smoothing * delta)
		_current_depth = lerpf(_current_depth, _target_depth, weight)

	_update_transform()


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo and event.keycode == toggle_key:
		visible = not visible
		get_viewport().set_input_as_handled()


## feet_norm en coordenadas normalizadas [0..1] de la imagen de camara.
func set_feet_norm(feet_norm: Vector2) -> void:
	if _camera == null:
		return

	var viewport_size := get_viewport().get_visible_rect().size
	if viewport_size.x <= 0.0 or viewport_size.y <= 0.0:
		return

	var screen_pos := Vector2(feet_norm.x * viewport_size.x, feet_norm.y * viewport_size.y)
	var ray_origin := _camera.project_ray_origin(screen_pos)
	var ray_dir := _camera.project_ray_normal(screen_pos)
	if absf(ray_dir.y) < 0.0001:
		return

	var t := -ray_origin.y / ray_dir.y
	if t <= 0.0:
		return

	var hit := ray_origin + ray_dir * t
	var depth := (hit - _camera.global_position).dot(-_camera.global_transform.basis.z)
	_target_depth = clampf(depth, depth_min, depth_max)
	_has_target = true


## Fija la profundidad a mano (debug o Acto 2 con distancia conocida).
func set_depth(depth: float) -> void:
	_target_depth = clampf(depth, depth_min, depth_max)
	_has_target = true


func _update_transform() -> void:
	if _camera == null:
		return

	var quad_height := 2.0 * _current_depth * tan(deg_to_rad(_camera.fov) * 0.5)
	pixel_size = quad_height / float(frame_height)
	position = Vector3(0.0, 0.0, -_current_depth)
