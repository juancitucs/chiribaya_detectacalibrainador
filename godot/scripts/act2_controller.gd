extends Node3D
class_name Act2Controller

## Acto 2: recorrido cinematografico por la aldea Chiribaya.
##
## - Una sola persona: Sprite3D con el recorte que prepara Python
##   (/dev/shm/ar_person.raw) sobre la ruta de la calle.
## - La camara va 4 m por delante sobre la misma ruta, a 1.55 m del piso,
##   mirando siempre hacia atras: la persona camina hacia nosotros.
## - Sin colisiones: la aldea es decorado; la persona solo sigue la curva.
## - Esc / F1 vuelve al Acto 1 avisando a Python.

@export_group("Recorrido")
@export var velocidad: float = 0.8
@export var cam_ahead: float = 4.0
@export var cam_height: float = 1.55
@export var altura_mirada: float = 1.0

## Puntos de la calle, en metros, sobre el piso de la aldea (y = 0).
@export var ruta_puntos: Array[Vector3] = [
	Vector3(-3.9, 0.0, -0.6),
	Vector3(-4.0, 0.0, 1.0),
	Vector3(-3.9, 0.0, 2.6),
	Vector3(-2.6, 0.0, 3.2),
	Vector3(-0.6, 0.0, 3.1),
	Vector3(1.8, 0.0, 3.0),
	Vector3(4.4, 0.0, 3.2),
	Vector3(4.8, 0.0, 1.6),
	Vector3(4.9, 0.0, -0.4),
	Vector3(4.5, 0.0, -2.4),
	Vector3(2.2, 0.0, -3.1),
	Vector3(-0.6, 0.0, -3.1),
	Vector3(-2.6, 0.0, -2.9),
]

@export_group("Fundido")
@export var fade_in_time: float = 1.0

@export_group("Narración y Subtítulos")
@export var subtitle_font_size_override: int = 17
@export_file("*.txt") var subtitle_text_path: String = "res://assets/texts/act2.txt"

@export_group("Ciclo Día y Noche")
@export var ciclo_activo: bool = true
@export var ciclo_duracion_seg: float = 28.0
@export_range(0.0, 1.0) var ciclo_fase_inicial: float = 0.14

const NARRATION_AUDIOS: Array[AudioStream] = [
	preload("res://assets/audios/acto2/acto2_narracion_01.mp3"),
	preload("res://assets/audios/acto2/acto2_narracion_02.mp3"),
]

@onready var ruta: Path3D = $Ruta
@onready var persona: PathFollow3D = $Ruta/Persona
@onready var camara: PathFollow3D = $Ruta/Camara
@onready var cam: Camera3D = $Ruta/Camara/Camera3D
@onready var sprite: PersonSprite = $Ruta/Persona/PersonaSprite
@onready var pose_receiver: PoseReceiver = $PoseReceiver
@onready var fade: FadeLayer = $Fade
@onready var narracion_player: AudioStreamPlayer = $NarracionPlayer
@onready var subtitle_panel: PanelContainer = $SubtitulosUI/SubtitlePanel
@onready var subtitle_label: Label = $SubtitulosUI/SubtitlePanel/SubtitleLabel
@onready var world_env: WorldEnvironment = $WorldEnvironment
@onready var sol: DirectionalLight3D = $Sol

var _u: float = 0.0
var _largo: float = 0.0
var _persona_max: float = 0.0
var _caminando: bool = true
var _transitioning: bool = false
var _parrafos: Array[String] = []
var _narration_idx: int = 0
var _ciclo_t: float = 0.0
var _sky_mat: ShaderMaterial


func _ready() -> void:
	_construir_ruta()

	if pose_receiver:
		pose_receiver.person_received.connect(_on_person_received)

	if fade:
		fade.set_black()
		fade.fade_in(fade_in_time)

	# Aseguramos que Python mande el recorte recortado de la persona.
	PythonBridge.send_act(2)

	if cam:
		cam.position = Vector3(0.0, cam_height, 0.0)
		cam.make_current()
		_mirar()

	_iniciar_narracion()
	_iniciar_ciclo_dia_noche()


func _process(delta: float) -> void:
	if ciclo_activo:
		_actualizar_ciclo_dia_noche(delta)

	if _largo <= 0.0:
		return

	if _caminando:
		var rem := _persona_max - _u
		var ease_end := clampf(rem / 1.8, 0.0, 1.0)
		if rem > 0.005:
			_u = minf(_u + velocidad * maxf(ease_end, 0.12) * delta, _persona_max)
		else:
			_u = _persona_max

	persona.progress = _u
	camara.progress = minf(_u + cam_ahead, _largo)
	_mirar()


func _unhandled_input(event: InputEvent) -> void:
	if not (event is InputEventKey and event.pressed and not event.echo):
		return

	match event.keycode:
		KEY_ESCAPE, KEY_F1:
			if not _transitioning:
				_transitioning = true
				if narracion_player and narracion_player.playing:
					narracion_player.stop()
				Transicion.al_acto1(self, fade)
			get_viewport().set_input_as_handled()
		KEY_SPACE:
			_caminando = not _caminando
			get_viewport().set_input_as_handled()


func _construir_ruta() -> void:
	if ruta == null:
		return

	var curva := Curve3D.new()
	curva.bake_interval = 0.05
	var n := ruta_puntos.size()
	for i in range(n):
		var handle_in := Vector3.ZERO
		var handle_out := Vector3.ZERO
		if i > 0 and i < n - 1:
			var tangent := (ruta_puntos[i + 1] - ruta_puntos[i - 1]) * 0.22
			handle_in = -tangent
			handle_out = tangent
		curva.add_point(ruta_puntos[i], handle_in, handle_out)
	ruta.curve = curva

	_largo = curva.get_baked_length()
	_persona_max = maxf(_largo - cam_ahead, 0.0)

	persona.progress = 0.0
	camara.progress = minf(cam_ahead, _largo)


func _mirar() -> void:
	if cam == null or persona == null:
		return
	var objetivo := persona.global_position + Vector3(0.0, altura_mirada, 0.0)
	if cam.global_position.distance_to(objetivo) < 0.01:
		return
	cam.look_at(objetivo, Vector3.UP)


func _on_person_received(is_visible: bool, fill: float, aspect: float) -> void:
	if sprite:
		sprite.set_person(is_visible, fill, aspect)


func _iniciar_narracion() -> void:
	if subtitle_label and subtitle_label.label_settings:
		var ls := subtitle_label.label_settings.duplicate() as LabelSettings
		ls.font_size = subtitle_font_size_override
		subtitle_label.label_settings = ls

	_parrafos = _cargar_parrafos(subtitle_text_path)
	if narracion_player:
		narracion_player.finished.connect(_on_narracion_finished)
	_reproducir_parte(0)


func _cargar_parrafos(path: String) -> Array[String]:
	var result: Array[String] = []
	if not FileAccess.file_exists(path):
		return result
	var raw := FileAccess.get_file_as_string(path).replace("\r\n", "\n").strip_edges()
	for block in raw.split("\n\n", false):
		var lines: PackedStringArray = []
		for line in block.split("\n", false):
			var clean := line.strip_edges()
			if not clean.is_empty():
				lines.append(clean)
		if not lines.is_empty():
			result.append(" ".join(lines))
	return result


func _reproducir_parte(idx: int) -> void:
	_narration_idx = idx
	if idx >= NARRATION_AUDIOS.size():
		if subtitle_panel:
			subtitle_panel.visible = false
		return

	if subtitle_panel:
		subtitle_panel.visible = idx < _parrafos.size()
	if subtitle_label:
		subtitle_label.text = _parrafos[idx] if idx < _parrafos.size() else ""

	if narracion_player:
		narracion_player.stream = NARRATION_AUDIOS[idx]
		narracion_player.play()


func _on_narracion_finished() -> void:
	_reproducir_parte(_narration_idx + 1)


func _iniciar_ciclo_dia_noche() -> void:
	_ciclo_t = ciclo_fase_inicial
	if world_env and world_env.environment and world_env.environment.sky:
		_sky_mat = world_env.environment.sky.sky_material as ShaderMaterial
	_aplicar_ciclo(_ciclo_t)


func _actualizar_ciclo_dia_noche(delta: float) -> void:
	if ciclo_duracion_seg <= 0.01:
		return
	var ciclo_fin := 1.0 + maxf(ciclo_fase_inicial, 0.18)
	_ciclo_t = minf(_ciclo_t + delta / ciclo_duracion_seg, ciclo_fin)
	_aplicar_ciclo(_ciclo_t)
	if _ciclo_t >= ciclo_fin:
		ciclo_activo = false


func _aplicar_ciclo(t: float) -> void:
	var angle := t * TAU
	var sun_elev := sin(angle) # +1 mediodía, 0 horizonte, -1 medianoche
	var day_w := smoothstep(-0.20, 0.40, sun_elev)
	var sunset_w := clampf(1.0 - absf(sun_elev) / 0.35, 0.0, 1.0)
	sunset_w = sunset_w * sunset_w * (3.0 - 2.0 * sunset_w)
	var star_w := smoothstep(0.08, -0.26, sun_elev)

	var pitch := lerpf(-16.0, -72.0, clampf(sun_elev, 0.0, 1.0))
	var yaw := rad_to_deg(cos(angle)) * 0.65 - 35.0
	var sun_dir := Basis.from_euler(Vector3(deg_to_rad(pitch), deg_to_rad(yaw), 0.0)).z

	if sol:
		if sun_elev >= -0.05:
			sol.rotation_degrees = Vector3(pitch, yaw, 0.0)
			sol.light_color = Color(1.0, 0.58, 0.36).lerp(Color(1.0, 0.92, 0.78), smoothstep(-0.02, 0.45, sun_elev))
			sol.light_energy = 1.65 * smoothstep(-0.05, 0.25, sun_elev)
		else:
			# Luz suave de luna; el cruce ocurre en energy = 0.0 para evitar saltos de sombra.
			sol.rotation_degrees = Vector3(-42.0, 130.0, 0.0)
			sol.light_color = Color(0.55, 0.68, 0.98)
			sol.light_energy = 0.42 * smoothstep(-0.05, -0.35, sun_elev)

	var sky_top := Color(0.03, 0.05, 0.12).lerp(Color(0.24, 0.44, 0.68), day_w)
	sky_top = sky_top.lerp(Color(0.18, 0.22, 0.40), sunset_w * 0.45)

	var sky_horizon := Color(0.06, 0.08, 0.16).lerp(Color(0.88, 0.76, 0.62), day_w)
	sky_horizon = sky_horizon.lerp(Color(0.96, 0.52, 0.30), sunset_w * 0.75)

	var ground_col := Color(0.05, 0.05, 0.09).lerp(Color(0.45, 0.36, 0.28), day_w)
	var ground_hor := Color(0.07, 0.08, 0.14).lerp(Color(0.84, 0.68, 0.52), day_w)
	ground_hor = ground_hor.lerp(Color(0.82, 0.48, 0.32), sunset_w * 0.55)

	if _sky_mat:
		_sky_mat.set_shader_parameter("sky_top_color", sky_top)
		_sky_mat.set_shader_parameter("sky_horizon_color", sky_horizon)
		_sky_mat.set_shader_parameter("ground_bottom_color", ground_col)
		_sky_mat.set_shader_parameter("ground_horizon_color", ground_hor)
		_sky_mat.set_shader_parameter("star_intensity", star_w)
		_sky_mat.set_shader_parameter("sun_glow", clampf((sun_elev + 0.1) / 0.25, 0.0, 1.0))
		_sky_mat.set_shader_parameter("sun_dir", sun_dir)

	if world_env and world_env.environment:
		var env := world_env.environment
		env.ambient_light_energy = lerpf(0.28, 0.65, day_w)
		env.fog_light_color = sky_horizon
		env.fog_density = lerpf(0.022, 0.016, day_w)
