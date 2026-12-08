extends Sprite3D

const SHM_PATH := "/dev/shm/ar_frame.raw"
const ANCHO := 1280
const ALTO := 720
const BYTES_ESPERADOS := ANCHO * ALTO * 4

var img: Image
var tex: ImageTexture
var conectado := false


func _ready() -> void:
	# 1. Tamaño real en metros (720 px * 0.0025 = 1.80 m de alto)
	pixel_size = 0.0025
	position = Vector3(0.0, (ALTO * pixel_size) / 2.0, 0.0)

	# 2. Visibilidad y sombras sin necesidad de luces extra
	transparent = true
	double_sided = true
	shaded = false
	alpha_cut = SpriteBase3D.ALPHA_CUT_OPAQUE_PREPASS
	alpha_scissor_threshold = 0.5
	cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_DOUBLE_SIDED

	# 3. Textura inicial
	img = Image.create(ANCHO, ALTO, false, Image.FORMAT_RGBA8)
	tex = ImageTexture.create_from_image(img)
	texture = tex

	# 4. Si no pusiste una Camera3D en la escena, crea una frente al sprite
	if get_viewport().get_camera_3d() == null:
		var cam := Camera3D.new()
		cam.position = Vector3(0.0, 1.0, 2.5)
		get_parent().add_child.call_deferred(cam)
		cam.make_current()
		print("Camera3D creada automáticamente en (0, 1.0, 2.5)")


func _process(_delta: float) -> void:
	print(Engine.get_frames_per_second())
	if not FileAccess.file_exists(SHM_PATH):
		return

	var bytes := FileAccess.get_file_as_bytes(SHM_PATH)
	if bytes.size() != BYTES_ESPERADOS:
		return

	img.set_data(ANCHO, ALTO, false, Image.FORMAT_RGBA8, bytes)
	tex.update(img)

	if not conectado:
		print("¡OK! Sprite3D recibiendo video desde /dev/shm.")
		conectado = true
