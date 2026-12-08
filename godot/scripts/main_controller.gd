extends Node3D
class_name MainController

## Pantalla de espera (Acto 0):
## - Muestra las 5 diapositivas con movimiento lento sub-pixel (Sprite2D),
##   narracion en audio y texto con la fuente BaltimoreTypewriter.
## - Escucha UDP 9999 (PoseReceiver): si alguien permanece en la zona delimitada
##   durante mas de `trigger_hold_seconds` (2 s), transiciona al Acto 1.

const BASE_VIEW_SIZE := Vector2(1280.0, 720.0)

const SLIDES: Array[Dictionary] = [
	{
		"image": "res://assets/imagenes/acto1_diapositiva_01.jpg",
		"audio": "res://assets/audios/acto1_texto_01.mp3",
		"text": "Cuando el esplendor de Tiwanaku se desvaneció en el altiplano, sus descendientes bajaron hacia el mar. En el valle del Osmore se fundieron con antiguos pescadores costeros, dando vida a una nueva identidad: la cultura Chiribaya.",
	},
	{
		"image": "res://assets/imagenes/acto1_diapositiva_02.jpg",
		"audio": "res://assets/audios/acto1_texto_02.mp3",
		"text": "Durante más de tres siglos, los Chiribaya tejieron una sociedad en perfecto equilibrio: mientras unos dominaban las olas del Pacífico con redes y arpones, otros hacían florecer el valle del Osmore y pastoreaban rebaños en las lomas verdes.",
	},
	{
		"image": "res://assets/imagenes/acto1_diapositiva_03.jpg",
		"audio": "res://assets/audios/acto1_texto_03.mp3",
		"text": "A su lado caminaba el perro pastor chiribaya, fiel guardián de sus rebaños en las lomas. Fue tan grande el vínculo que los unía, que al morir eran sepultados con ofrendas, listos para reencontrarse en la eternidad.",
	},
	{
		"image": "res://assets/imagenes/acto1_diapositiva_04.jpg",
		"audio": "res://assets/audios/acto1_texto_04.mp3",
		"text": "A mediados del siglo XIV, la furia de un devastador fenómeno de El Niño golpeó la costa sur. Las lluvias torrenciales y los huaicos arrasaron canales, cultivos y aldeas, reduciendo drásticamente a su población y obligando a los sobrevivientes a migrar.",
	},
	{
		"image": "res://assets/imagenes/acto1_diapositiva_05.jpg",
		"audio": "res://assets/audios/acto1_texto_05.mp3",
		"text": "Durante siglos, el desierto salino de Ilo guardó en silencio sus cuerpos, sus tejidos y a sus fieles compañeros caninos. Hoy, cada hallazgo nos recuerda que la historia de los Chiribaya no terminó en el pasado: sigue viva en nuestra identidad.",
	},
]

@export_group("Diapositivas")
@export var crossfade_duration: float = 1.2
@export var fallback_slide_duration: float = 12.0
@export var min_zoom: float = 1.04
@export var max_zoom: float = 1.12
@export var pan_pixels: float = 16.0

@export_group("Deteccion en Zona")
@export var trigger_hold_seconds: float = 2.0
@export var presence_grace_seconds: float = 0.25
@export var packet_timeout_seconds: float = 0.6

@onready var slides_clip: Control = $UI/SlidesClip
@onready var slide_a: Sprite2D = $UI/SlidesClip/SlideA
@onready var slide_b: Sprite2D = $UI/SlidesClip/SlideB
@onready var narrative_label: Label = $UI/BottomPanel/MarginContainer/VBoxContainer/NarrativeLabel
@onready var status_label: Label = $UI/BottomPanel/MarginContainer/VBoxContainer/FooterRow/StatusLabel
@onready var hold_progress: ProgressBar = $UI/BottomPanel/MarginContainer/VBoxContainer/FooterRow/HoldProgress
@onready var audio_player: AudioStreamPlayer = $AudioStreamPlayer
@onready var pose_receiver: PoseReceiver = $PoseReceiver
@onready var fade: FadeLayer = $Fade

var _textures: Array[Texture2D] = []
var _streams: Array[AudioStream] = []
var _slide_index: int = 0
var _use_a: bool = true

var _kb_tween_a: Tween
var _kb_tween_b: Tween
var _slide_idx_a: int = 0
var _slide_idx_b: int = 0
var _kb_progress_a: float = 0.0
var _kb_progress_b: float = 0.0
var _fade_tween: Tween
var _text_tween: Tween
var _fallback_timer: float = 0.0
var _using_fallback_timer: bool = false

var _someone_in_zone: bool = false
var _last_packet_age: float = 999.0
var _missing_grace: float = 0.0
var _zone_hold_time: float = 0.0
var _transitioning: bool = false


func _ready() -> void:
	_preload_slides()

	if audio_player:
		audio_player.finished.connect(_on_audio_finished)
	if slides_clip:
		slides_clip.resized.connect(_on_slides_clip_resized)
	if pose_receiver:
		pose_receiver.poses_received.connect(_on_poses_received)
	if hold_progress:
		hold_progress.max_value = trigger_hold_seconds
		hold_progress.value = 0.0

	if fade:
		fade.set_black()
		fade.fade_in(1.0)

	PythonBridge.send_act(1)
	_show_slide(0, true)


func _exit_tree() -> void:
	for t in [_kb_tween_a, _kb_tween_b, _fade_tween, _text_tween]:
		if t and t.is_valid():
			t.kill()
	if audio_player:
		audio_player.stop()
		audio_player.stream = null
	_textures.clear()
	_streams.clear()


func _process(delta: float) -> void:
	if _transitioning:
		return

	if _using_fallback_timer:
		_fallback_timer -= delta
		if _fallback_timer <= 0.0:
			_advance_slide()

	_last_packet_age += delta
	if _last_packet_age > packet_timeout_seconds:
		_someone_in_zone = false

	if _someone_in_zone:
		_missing_grace = 0.0
		_zone_hold_time += delta
	else:
		_missing_grace += delta
		if _missing_grace >= presence_grace_seconds:
			_zone_hold_time = 0.0

	_update_presence_ui()

	if _zone_hold_time >= trigger_hold_seconds:
		_go_to_act1()


func _unhandled_input(event: InputEvent) -> void:
	if _transitioning:
		return
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode in [KEY_ENTER, KEY_KP_ENTER, KEY_SPACE]:
			_go_to_act1()
			get_viewport().set_input_as_handled()


func _preload_slides() -> void:
	for slide in SLIDES:
		var tex := load(slide["image"]) as Texture2D
		var stream := load(slide["audio"]) as AudioStream
		_textures.append(tex)
		_streams.append(stream)


func _show_slide(index: int, immediate: bool) -> void:
	if SLIDES.is_empty():
		return

	_slide_index = wrapi(index, 0, SLIDES.size())
	var tex := _textures[_slide_index]
	var stream := _streams[_slide_index]
	var text: String = SLIDES[_slide_index]["text"]

	var duration := fallback_slide_duration
	if stream != null:
		var len_sec := stream.get_length()
		if len_sec > 0.5:
			duration = len_sec
		audio_player.stream = stream
		audio_player.play()
		_using_fallback_timer = false
	else:
		_using_fallback_timer = true
		_fallback_timer = fallback_slide_duration

	var incoming := slide_a if _use_a else slide_b
	var outgoing := slide_b if _use_a else slide_a
	_use_a = not _use_a

	incoming.texture = tex
	incoming.move_to_front()
	_start_ken_burns(incoming, _slide_index, duration + crossfade_duration)

	if immediate:
		incoming.modulate.a = 1.0
		outgoing.modulate.a = 0.0
		if narrative_label:
			narrative_label.text = text
			narrative_label.modulate.a = 1.0
		return

	if _fade_tween and _fade_tween.is_valid():
		_fade_tween.kill()
	incoming.modulate.a = 0.0
	_fade_tween = create_tween().set_parallel(true)
	_fade_tween.tween_property(incoming, "modulate:a", 1.0, crossfade_duration).set_trans(Tween.TRANS_SINE)
	_fade_tween.tween_property(outgoing, "modulate:a", 0.0, crossfade_duration).set_trans(Tween.TRANS_SINE)

	if narrative_label:
		if _text_tween and _text_tween.is_valid():
			_text_tween.kill()
		_text_tween = create_tween()
		_text_tween.tween_property(narrative_label, "modulate:a", 0.0, 0.35)
		_text_tween.tween_callback(func() -> void: narrative_label.text = text)
		_text_tween.tween_property(narrative_label, "modulate:a", 1.0, 0.45)


func _start_ken_burns(sprite: Sprite2D, slide_idx: int, duration: float) -> void:
	var is_a := (sprite == slide_a)
	var prev_tween := _kb_tween_a if is_a else _kb_tween_b
	if prev_tween and prev_tween.is_valid():
		prev_tween.kill()

	if is_a:
		_slide_idx_a = slide_idx
		_kb_progress_a = 0.0
	else:
		_slide_idx_b = slide_idx
		_kb_progress_b = 0.0

	_apply_ken_burns_pose(sprite, slide_idx, 0.0)

	var tween := create_tween()
	tween.tween_method(
		func(t: float) -> void:
			if is_a:
				_kb_progress_a = t
			else:
				_kb_progress_b = t
			_apply_ken_burns_pose(sprite, slide_idx, t),
		0.0,
		1.0,
		duration
	).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN_OUT)

	if is_a:
		_kb_tween_a = tween
	else:
		_kb_tween_b = tween


func _get_view_size() -> Vector2:
	if slides_clip and slides_clip.size.x > 1.0 and slides_clip.size.y > 1.0:
		return slides_clip.size
	var vp_size := get_viewport().get_visible_rect().size
	if vp_size.x > 1.0 and vp_size.y > 1.0:
		return vp_size
	return BASE_VIEW_SIZE


func _apply_ken_burns_pose(sprite: Sprite2D, slide_idx: int, progress: float) -> void:
	if sprite == null:
		return

	var view_size := _get_view_size()
	var base_scale := 1.0
	if sprite.texture != null:
		var tex_size := sprite.texture.get_size()
		if tex_size.x > 0.0 and tex_size.y > 0.0:
			base_scale = maxf(view_size.x / tex_size.x, view_size.y / tex_size.y)

	var zoom_in := (slide_idx % 2 == 0)
	var start_zoom := min_zoom if zoom_in else max_zoom
	var end_zoom := max_zoom if zoom_in else min_zoom
	var zoom := lerpf(start_zoom, end_zoom, progress)

	var pan_scale := view_size.y / BASE_VIEW_SIZE.y
	var dir_x := 1.0 if (slide_idx % 2 == 0) else -1.0
	var dir_y := 1.0 if ((slide_idx / 2) % 2 == 0) else -1.0
	var pan_offset := Vector2(pan_pixels * dir_x, pan_pixels * 0.5 * dir_y) * pan_scale
	var center := view_size * 0.5

	sprite.scale = Vector2.ONE * base_scale * zoom
	sprite.position = center + (-pan_offset).lerp(pan_offset, progress)


func _on_slides_clip_resized() -> void:
	if slide_a and slide_a.texture != null:
		_apply_ken_burns_pose(slide_a, _slide_idx_a, _kb_progress_a)
	if slide_b and slide_b.texture != null:
		_apply_ken_burns_pose(slide_b, _slide_idx_b, _kb_progress_b)


func _on_audio_finished() -> void:
	if not _transitioning:
		_advance_slide()


func _advance_slide() -> void:
	_show_slide(_slide_index + 1, false)


func _on_poses_received(poses: Array, _acto: int) -> void:
	_last_packet_age = 0.0
	var detected := false
	for pose in poses:
		if pose is Dictionary and bool((pose as Dictionary).get("in_zone", false)):
			detected = true
			break
	_someone_in_zone = detected


func _update_presence_ui() -> void:
	if hold_progress:
		hold_progress.value = clampf(_zone_hold_time, 0.0, trigger_hold_seconds)
		hold_progress.visible = _zone_hold_time > 0.02

	if status_label:
		if _zone_hold_time > 0.05:
			status_label.text = "Persona detectada en el área — iniciando experiencia..."
		else:
			status_label.text = "Acércate al área para iniciar la experiencia"


func _go_to_act1() -> void:
	if _transitioning:
		return
	_transitioning = true

	if audio_player and audio_player.playing:
		var vol_tween := create_tween()
		vol_tween.tween_property(audio_player, "volume_db", -40.0, 0.6)

	Transicion.al_acto1(self, fade)
