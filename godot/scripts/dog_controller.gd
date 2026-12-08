extends CharacterBody3D
class_name DogController

## Controlador del Perro Chiribaya para Acto 1:
## - Usa únicamente las animaciones de perro_chiribaya_origen.blend con transiciones suaves.
## - Integra DogRigModifier para doblado de cuello/espina al girar y ladrido one-shot en head0.

@export_group("Escala y Movimiento (metros)")
@export var dog_scale: float = 0.015
@export var walk_speed: float = 1.3
@export var run_speed: float = 2.8
@export var rotation_speed: float = 3.0
@export var jump_velocity: float = 3.6
@export var jump_forward_push: float = 0.45
@export var accel: float = 10.0
@export var decel: float = 14.0
@export var anim_blend: float = 0.22
@export var camera_relative_controls: bool = false
@export var respawn_fade_duration: float = 0.35

const LOOPING_ANIMS := [
	"rig|idle",
	"rig|walk",
	"rig|run",
	"rig|sitting_idle",
	"rig|lying_down_idle",
	"rig|sleep",
]

const ANIM_IDLE := "rig|idle"
const ANIM_WALK := "rig|walk"
const ANIM_RUN := "rig|run"
const ANIM_JUMP_START := "rig|jump_start"
const ANIM_JUMP_FALL := "rig|jump_fall"
const ANIM_JUMP_END := "rig|jump_end"
const ANIM_SIT := "rig|sit"
const ANIM_SIT_IDLE := "rig|sitting_idle"
const ANIM_LIE := "rig|lie_down"
const ANIM_LIE_IDLE := "rig|lying_down_idle"
const ANIM_GET_UP_SIT := "rig|get_up_from_sitting"
const ANIM_GET_UP_LIE := "rig|get_up_from_lying_down"
const ANIM_GIVE_PAW := "rig|give_paw"
const ANIM_SLEEP := "rig|sleep"

const BARK_SOUNDS: Array[AudioStream] = [
	preload("res://assets/ladridos/ladrido_01.mp3"),
	preload("res://assets/ladridos/ladrido_02.mp3"),
	preload("res://assets/ladridos/ladrido_03.mp3"),
]

enum JumpState { NONE, RISING, FALLING, LANDED }
enum PoseState { STAND, SITTING, LYING, SLEEPING, GETTING_UP_SIT, GETTING_UP_LIE }

@onready var visual_root: Node3D = $VisualRoot
var anim_player: AnimationPlayer
var rig_modifier: DogRigModifier

var jump_state: JumpState = JumpState.NONE
var jump_end_timer: float = 0.0
var pose_state: PoseState = PoseState.STAND
var pose_timer: float = 0.0
var emote_name: String = ""
var emote_timer: float = 0.0

var current_speed: float = 0.0
var current_turn: float = 0.0
var _is_moving_backward: bool = false
var _last_anim_name: String = ""
var _last_anim_speed: float = 1.0
var _bark_player: AudioStreamPlayer
var _last_bark_idx: int = -1
var _initial_transform: Transform3D
var _mesh_nodes: Array[GeometryInstance3D] = []
var _is_respawning: bool = false


func _ready() -> void:
	add_to_group("dog_actor")
	_initial_transform = global_transform
	if visual_root:
		visual_root.scale = Vector3.ONE * dog_scale
		_collect_geometry_nodes(visual_root)
	anim_player = find_child("AnimationPlayer", true, false) as AnimationPlayer
	var skel := find_child("Skeleton3D", true, false) as Skeleton3D
	if skel:
		rig_modifier = skel.get_node_or_null("DogRigModifier") as DogRigModifier
		if not rig_modifier:
			rig_modifier = DogRigModifier.new()
			rig_modifier.name = "DogRigModifier"
			skel.add_child(rig_modifier)
	_setup_looping_animations()
	_bark_player = AudioStreamPlayer.new()
	add_child(_bark_player)
	_play_animation(ANIM_IDLE, 0.3)


func _setup_looping_animations() -> void:
	if not anim_player:
		return
	for anim_name in LOOPING_ANIMS:
		if anim_player.has_animation(anim_name):
			anim_player.get_animation(anim_name).loop_mode = Animation.LOOP_LINEAR
	for anim_name in [
		ANIM_GIVE_PAW,
		ANIM_SIT,
		ANIM_LIE,
		ANIM_GET_UP_SIT,
		ANIM_GET_UP_LIE,
		ANIM_JUMP_START,
		ANIM_JUMP_FALL,
		ANIM_JUMP_END,
	]:
		if anim_player.has_animation(anim_name):
			anim_player.get_animation(anim_name).loop_mode = Animation.LOOP_NONE


func _physics_process(delta: float) -> void:
	_apply_gravity(delta)
	_handle_jump(delta)
	_update_pose(delta)
	_handle_movement(delta)
	move_and_slide()
	_update_animations()
	_sync_modifier()


func _unhandled_input(event: InputEvent) -> void:
	if not (event is InputEventKey and event.pressed and not event.echo):
		return
	match event.keycode:
		KEY_1:
			_toggle_sit()
		KEY_2:
			_trigger_give_paw()
		KEY_3:
			_toggle_lie()
		KEY_4:
			_toggle_sleep()
		KEY_B, KEY_L:
			_trigger_bark()
		KEY_F9:
			camera_relative_controls = not camera_relative_controls
			print("[DogController] Controles: ", "cámara" if camera_relative_controls else "perro")
		KEY_F10:
			_respawn_with_fade()
		KEY_0, KEY_ESCAPE:
			_cancel_emote()


func _get_move_axes() -> Dictionary:
	var fwd := 1.0 if (Input.is_key_pressed(KEY_W) or Input.is_key_pressed(KEY_UP)) else 0.0
	var back := 1.0 if (Input.is_key_pressed(KEY_S) or Input.is_key_pressed(KEY_DOWN)) else 0.0
	var left := 1.0 if (Input.is_key_pressed(KEY_A) or Input.is_key_pressed(KEY_LEFT)) else 0.0
	var right := 1.0 if (Input.is_key_pressed(KEY_D) or Input.is_key_pressed(KEY_RIGHT)) else 0.0
	return {
		"forward": fwd,
		"back": back,
		"turn": left - right,
		"running": Input.is_key_pressed(KEY_SHIFT),
	}


func _trigger_emote(anim: String) -> void:
	if pose_state != PoseState.STAND or emote_name != "":
		return
	if not anim_player or not anim_player.has_animation(anim):
		return
	emote_name = anim
	emote_timer = maxf(anim_player.get_animation(anim).length, 1.0)


func _trigger_give_paw() -> void:
	if emote_name != "":
		return
	if pose_state == PoseState.SITTING:
		if anim_player and anim_player.has_animation(ANIM_GIVE_PAW):
			emote_name = ANIM_GIVE_PAW
			emote_timer = maxf(anim_player.get_animation(ANIM_GIVE_PAW).length, 1.0)


func _toggle_sit() -> void:
	match pose_state:
		PoseState.STAND:
			if jump_state != JumpState.NONE:
				return
			pose_state = PoseState.SITTING
			pose_timer = 0.0
			_play_animation(ANIM_SIT, anim_blend)
		PoseState.SITTING:
			pose_state = PoseState.GETTING_UP_SIT
			pose_timer = 0.0
			_play_animation(ANIM_GET_UP_SIT, 0.18)
		PoseState.LYING, PoseState.SLEEPING:
			_do_get_up_from_lie()


func _toggle_lie() -> void:
	match pose_state:
		PoseState.STAND:
			if jump_state != JumpState.NONE:
				return
			pose_state = PoseState.LYING
			pose_timer = 0.0
			_play_animation(ANIM_LIE, anim_blend)
		PoseState.LYING, PoseState.SLEEPING:
			_do_get_up_from_lie()
		PoseState.SITTING:
			pose_state = PoseState.GETTING_UP_SIT
			pose_timer = 0.0
			_play_animation(ANIM_GET_UP_SIT, 0.18)


func _toggle_sleep() -> void:
	match pose_state:
		PoseState.STAND, PoseState.SITTING, PoseState.LYING:
			if jump_state != JumpState.NONE:
				return
			pose_state = PoseState.SLEEPING
			pose_timer = 0.0
			if anim_player and anim_player.has_animation(ANIM_SLEEP):
				_play_animation(ANIM_SLEEP, 0.3)
			else:
				_play_animation(ANIM_LIE_IDLE, 0.3)
		PoseState.SLEEPING:
			_do_get_up_from_lie()


func _do_get_up_from_lie() -> void:
	pose_state = PoseState.GETTING_UP_LIE
	pose_timer = 0.0
	_play_animation(ANIM_LIE, 0.18, -1.1, true)


func _cancel_emote() -> void:
	if emote_name != "":
		emote_name = ""
		emote_timer = 0.0
		_last_anim_name = ""
	if rig_modifier:
		rig_modifier.paw_held = false


func _update_pose(delta: float) -> void:
	if emote_name == ANIM_GIVE_PAW and pose_state == PoseState.SITTING and anim_player:
		if Input.is_key_pressed(KEY_2):
			if anim_player.current_animation == ANIM_GIVE_PAW and anim_player.current_animation_position >= 0.8:
				anim_player.pause()
			emote_timer = maxf(emote_timer, 0.85)
		elif anim_player.current_animation == ANIM_GIVE_PAW and not anim_player.is_playing():
			anim_player.play()

	if emote_timer > 0.0:
		emote_timer -= delta
		if emote_timer <= 0.0:
			emote_name = ""
			_last_anim_name = ""

	if pose_state in [PoseState.SITTING, PoseState.LYING, PoseState.SLEEPING]:
		var axes := _get_move_axes()
		if axes["forward"] > 0.1 or axes["back"] > 0.1 or absf(axes["turn"]) > 0.05:
			if pose_state == PoseState.SITTING:
				pose_state = PoseState.GETTING_UP_SIT
				pose_timer = 0.0
				_play_animation(ANIM_GET_UP_SIT, 0.15)
			else:
				_do_get_up_from_lie()

	if pose_state in [PoseState.GETTING_UP_SIT, PoseState.GETTING_UP_LIE]:
		pose_timer += delta
		var anim_len := 0.8
		if anim_player:
			var cur := anim_player.current_animation
			if anim_player.has_animation(cur):
				var rate := 1.1 if pose_state == PoseState.GETTING_UP_LIE else 1.0
				anim_len = anim_player.get_animation(cur).length / rate
		if pose_timer >= anim_len or (anim_player and not anim_player.is_playing()):
			pose_state = PoseState.STAND
			pose_timer = 0.0
			_last_anim_name = ""


func _apply_gravity(delta: float) -> void:
	if not is_on_floor():
		velocity += get_gravity() * delta


func _handle_jump(delta: float) -> void:
	match jump_state:
		JumpState.NONE:
			if Input.is_key_pressed(KEY_SPACE) and is_on_floor() and pose_state == PoseState.STAND and emote_name == "":
				velocity.y = jump_velocity
				if Vector2(velocity.x, velocity.z).length() > 0.2:
					var fwd := -transform.basis.z.normalized()
					velocity.x += fwd.x * jump_forward_push
					velocity.z += fwd.z * jump_forward_push
				jump_state = JumpState.RISING
		JumpState.RISING:
			if velocity.y < 0.0:
				jump_state = JumpState.FALLING
		JumpState.FALLING:
			if is_on_floor():
				jump_state = JumpState.LANDED
				jump_end_timer = 0.35
		JumpState.LANDED:
			jump_end_timer -= delta
			if jump_end_timer <= 0.0:
				jump_state = JumpState.NONE


func _smooth_vel(target: Vector3, rate: float, delta: float) -> Vector3:
	var factor := 1.0 - exp(-rate * delta)
	var result := velocity.lerp(target, factor)
	result.y = velocity.y
	return result


func _handle_movement(delta: float) -> void:
	if pose_state != PoseState.STAND:
		current_turn = lerpf(current_turn, 0.0, 1.0 - exp(-10.0 * delta))
		velocity = _smooth_vel(Vector3.ZERO, decel, delta)
		current_speed = Vector2(velocity.x, velocity.z).length()
		_is_moving_backward = false
		_update_turn_lean(delta)
		return

	if jump_state in [JumpState.RISING, JumpState.FALLING]:
		# En el aire conserva la velocidad horizontal por inercia.
		current_turn = lerpf(current_turn, 0.0, 1.0 - exp(-6.0 * delta))
		current_speed = Vector2(velocity.x, velocity.z).length()
		_update_turn_lean(delta)
		return

	var axes := _get_move_axes()
	var fwd_in: float = axes["forward"]
	var back_in: float = axes["back"]
	var turn_in: float = axes["turn"]
	var is_running: bool = axes["running"]
	var target_speed := run_speed if is_running else walk_speed

	if camera_relative_controls:
		_handle_camera_relative_movement(fwd_in, back_in, turn_in, target_speed, delta)
		return

	current_turn = lerpf(current_turn, turn_in, 1.0 - exp(-10.0 * delta))
	if absf(current_turn) > 0.01:
		var pivot_factor := 0.78 if (fwd_in < 0.1 and back_in < 0.1) else 1.0
		rotation.y += current_turn * rotation_speed * pivot_factor * delta
	_update_turn_lean(delta)

	var fwd := -transform.basis.z.normalized()
	if fwd_in > 0.1:
		velocity = _smooth_vel(Vector3(fwd.x * target_speed, velocity.y, fwd.z * target_speed), accel, delta)
	elif back_in > 0.1:
		velocity = _smooth_vel(Vector3(-fwd.x * target_speed * 0.6, velocity.y, -fwd.z * target_speed * 0.6), accel, delta)
	else:
		velocity = _smooth_vel(Vector3.ZERO, decel, delta)

	var horiz := Vector2(velocity.x, velocity.z)
	current_speed = horiz.length()
	var fwd_2d := Vector2(fwd.x, fwd.z).normalized()
	_is_moving_backward = current_speed > 0.15 and horiz.dot(fwd_2d) < -0.05


func _handle_camera_relative_movement(fwd_in: float, back_in: float, turn_in: float, target_speed: float, delta: float) -> void:
	var cam := get_viewport().get_camera_3d()
	var cam_fwd := Vector3(0.0, 0.0, -1.0)
	var cam_right := Vector3(1.0, 0.0, 0.0)
	if cam:
		var f := -cam.global_transform.basis.z
		f.y = 0.0
		if f.length_squared() > 0.0001:
			cam_fwd = f.normalized()
		var r := cam.global_transform.basis.x
		r.y = 0.0
		if r.length_squared() > 0.0001:
			cam_right = r.normalized()

	var move_dir := cam_fwd * (fwd_in - back_in) + cam_right * (-turn_in)
	if move_dir.length_squared() > 0.001:
		move_dir = move_dir.normalized()
		var target_yaw := atan2(-move_dir.x, -move_dir.z)
		var angle_diff := wrapf(target_yaw - rotation.y, -PI, PI)
		var turn_cmd := clampf(angle_diff * 2.5, -1.0, 1.0)
		current_turn = lerpf(current_turn, turn_cmd, 1.0 - exp(-10.0 * delta))
		var max_step := rotation_speed * 2.2 * delta
		rotation.y += clampf(angle_diff, -max_step, max_step)
		velocity = _smooth_vel(Vector3(move_dir.x * target_speed, velocity.y, move_dir.z * target_speed), accel, delta)
	else:
		current_turn = lerpf(current_turn, 0.0, 1.0 - exp(-10.0 * delta))
		velocity = _smooth_vel(Vector3.ZERO, decel, delta)

	_update_turn_lean(delta)
	current_speed = Vector2(velocity.x, velocity.z).length()
	_is_moving_backward = false


func _update_turn_lean(delta: float) -> void:
	if not visual_root:
		return
	var target_roll := 0.0
	if pose_state == PoseState.STAND and jump_state == JumpState.NONE:
		target_roll = -current_turn * 0.08
	visual_root.rotation.z = lerpf(visual_root.rotation.z, target_roll, 1.0 - exp(-10.0 * delta))


func _update_animations() -> void:
	var desired := _get_desired_animation()
	var speed := _get_desired_anim_speed(desired)
	if desired != _last_anim_name or not is_equal_approx(speed, _last_anim_speed):
		var from_end := (desired != _last_anim_name) and (speed < 0.0)
		_play_animation(desired, anim_blend, speed, from_end)


func _get_desired_anim_speed(anim_name: String) -> float:
	if pose_state == PoseState.GETTING_UP_LIE and anim_name == ANIM_LIE:
		return -1.1
	if anim_name in [ANIM_JUMP_START, ANIM_JUMP_FALL, ANIM_JUMP_END]:
		return 1.25
	if anim_name == ANIM_WALK:
		if _is_moving_backward:
			return -0.85
		if current_speed <= 0.15 and absf(current_turn) > 0.08:
			return 0.65
	return 1.0


func _get_desired_animation() -> String:
	if emote_name != "" and pose_state in [PoseState.STAND, PoseState.SITTING]:
		return emote_name

	match pose_state:
		PoseState.SITTING:
			if anim_player and anim_player.current_animation == ANIM_SIT and anim_player.is_playing():
				return ANIM_SIT
			return ANIM_SIT_IDLE
		PoseState.LYING:
			if anim_player and anim_player.current_animation == ANIM_LIE and anim_player.is_playing():
				return ANIM_LIE
			return ANIM_LIE_IDLE
		PoseState.SLEEPING:
			return ANIM_SLEEP if (anim_player and anim_player.has_animation(ANIM_SLEEP)) else ANIM_LIE_IDLE
		PoseState.GETTING_UP_SIT:
			return ANIM_GET_UP_SIT
		PoseState.GETTING_UP_LIE:
			return ANIM_LIE

	match jump_state:
		JumpState.RISING:
			return ANIM_JUMP_START
		JumpState.FALLING:
			return ANIM_JUMP_FALL
		JumpState.LANDED:
			return ANIM_JUMP_END

	if current_speed > 0.15:
		if _is_moving_backward:
			return ANIM_WALK
		return ANIM_RUN if (Input.is_key_pressed(KEY_SHIFT) or current_speed > (walk_speed + run_speed) * 0.5) else ANIM_WALK
	if absf(current_turn) > 0.08 and is_on_floor():
		return ANIM_WALK
	return ANIM_IDLE


func _play_animation(anim_name: String, blend: float, speed: float = 1.0, from_end: bool = false) -> void:
	if anim_player and anim_player.has_animation(anim_name):
		if anim_player.current_animation != anim_name or not is_equal_approx(_last_anim_speed, speed):
			anim_player.play(anim_name, blend, speed, from_end)
		_last_anim_name = anim_name
		_last_anim_speed = speed


func _trigger_bark() -> void:
	if rig_modifier:
		rig_modifier.trigger_bark()
	if _bark_player and not BARK_SOUNDS.is_empty():
		var idx := randi() % BARK_SOUNDS.size()
		if BARK_SOUNDS.size() > 1 and idx == _last_bark_idx:
			idx = (idx + 1 + (randi() % (BARK_SOUNDS.size() - 1))) % BARK_SOUNDS.size()
		_last_bark_idx = idx
		_bark_player.stream = BARK_SOUNDS[idx]
		_bark_player.play()


func _sync_modifier() -> void:
	if not rig_modifier:
		return
	var on_ground_move := pose_state == PoseState.STAND and jump_state == JumpState.NONE and emote_name == "" and is_on_floor() and (current_speed > 0.15 or absf(current_turn) > 0.08)
	var standing_idle := pose_state == PoseState.STAND and jump_state == JumpState.NONE and emote_name == "" and is_on_floor() and current_speed <= 0.15 and absf(current_turn) <= 0.08
	rig_modifier.turn_input = current_turn
	rig_modifier.allow_turn = pose_state == PoseState.STAND and jump_state == JumpState.NONE
	rig_modifier.allow_paw = standing_idle
	rig_modifier.paw_held = standing_idle and Input.is_key_pressed(KEY_2)
	rig_modifier.actor_velocity = velocity
	rig_modifier.tail_physics_active = on_ground_move
	rig_modifier.is_running_gait = on_ground_move and (Input.is_key_pressed(KEY_SHIFT) or current_speed > (walk_speed + run_speed) * 0.5)


func _collect_geometry_nodes(node: Node) -> void:
	if node is GeometryInstance3D:
		_mesh_nodes.append(node as GeometryInstance3D)
	for child in node.get_children():
		_collect_geometry_nodes(child)


func _set_visual_transparency(alpha: float) -> void:
	for m in _mesh_nodes:
		if is_instance_valid(m):
			m.transparency = alpha


func _respawn_with_fade() -> void:
	if _is_respawning:
		return
	_is_respawning = true
	var tween := create_tween()
	tween.tween_method(_set_visual_transparency, 0.0, 1.0, respawn_fade_duration).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_IN_OUT)
	tween.tween_callback(func() -> void:
		global_transform = _initial_transform
		velocity = Vector3.ZERO
		current_speed = 0.0
		current_turn = 0.0
		_is_moving_backward = false
		pose_state = PoseState.STAND
		jump_state = JumpState.NONE
		emote_name = ""
		emote_timer = 0.0
		_last_anim_name = ""
		if rig_modifier:
			rig_modifier.paw_held = false
		_play_animation(ANIM_IDLE, 0.0)
	)
	tween.tween_method(_set_visual_transparency, 1.0, 0.0, respawn_fade_duration).set_trans(Tween.TRANS_SINE).set_ease(Tween.EASE_OUT)
	tween.tween_callback(func() -> void:
		_is_respawning = false
	)
