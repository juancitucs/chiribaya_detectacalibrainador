extends Sprite3D
class_name PersonSprite

## Persona del Acto 2: un unico Sprite3D que muestra el recorte ya preparado
## por Python en /dev/shm/ar_person.raw (canvas cuadrado de 512x512, persona
## centrada y con los pies en el borde inferior).
##
## Python envia en el JSON `person = {visible, fill, aspect}`:
##   fill   = alto de la persona / 512  -> alto del canvas = 1.7 / fill
##   aspect = ancho / alto de la persona
##
## El sprite se ancla en los pies (position.y = alto/2), se orienta solo en Y
## (billboard) y proyecta sombra de silueta con ALPHA_CUT_DISCARD. No tiene
## colision: la aldea es puro decorado.

const CANVAS := 512

@export var shm_path: String = "/dev/shm/ar_person.raw"
@export var person_height: float = 1.7
@export var alpha_threshold: float = 0.5
## Si la persona viene muy recortada por el borde, no la agrandamos sin limite.
@export_range(0.05, 1.0) var fill_min: float = 0.35

var _shm: ShmTexture
var _fill: float = 0.0


func _ready() -> void:
	centered = true
	billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	shaded = false
	double_sided = false
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_DOUBLE_SIDED
	alpha_cut = SpriteBase3D.ALPHA_CUT_DISCARD
	alpha_scissor_threshold = alpha_threshold
	texture_filter = BaseMaterial3D.TEXTURE_FILTER_LINEAR
	no_depth_test = false

	_shm = ShmTexture.new(shm_path, CANVAS, CANVAS)
	texture = _shm.texture
	visible = false


func _process(_delta: float) -> void:
	if _shm != null:
		_shm.update()


## Llamado por Act2Controller con los metadatos del JSON de poses.
func set_person(is_visible: bool, fill: float, _aspect: float) -> void:
	_fill = clampf(fill, fill_min, 1.0)
	if not is_visible or fill <= 0.001:
		visible = false
		return

	visible = true
	_apply_size()


func _apply_size() -> void:
	var canvas_h := person_height / _fill
	pixel_size = canvas_h / float(CANVAS)
	# Subimos medio canvas para que los pies queden en el origen del PathFollow3D.
	position = Vector3(0.0, canvas_h * 0.5, 0.0)
