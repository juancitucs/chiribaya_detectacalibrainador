extends SkeletonModifier3D
class_name DogRigModifier

## Modificador limpio sobre las poses animadas de chiribayaDog:
## - Gira suavemente cuello/columna en el plano horizontal al doblar.
## - Aplica un cabeceo one-shot en head0 para ladrar encima de cualquier animación.
## - Física de resorte-amortiguador en cadena + meneo ondulante en la cola (pelvis..tail5).

const TAIL_BONES := ["pelvis", "tail0", "tail1", "tail2", "tail3", "tail4", "tail5"]

@export var max_turn_bend_rad: float = 0.28
@export var turn_smooth: float = 8.0
@export var bark_angle_deg: float = 20.0
@export var bark_duration: float = 0.32

@export_group("Cola (Física y Meneo)")
@export var tail_stiffness_base: float = 42.0
@export var tail_stiffness_tip: float = 20.0
@export var tail_damping_base: float = 5.2
@export var tail_damping_tip: float = 3.2
@export var tail_inertia_gain: float = 0.085
@export var tail_turn_whip: float = 0.24
@export var tail_wag_freq_idle: float = 2.4
@export var tail_wag_freq_active: float = 4.6
@export var tail_wag_amp_idle: float = 0.14
@export var tail_wag_amp_active: float = 0.30

@export_group("Dar la pata (De pie)")
@export var paw_top_deg: float = 55.0
@export var paw_bot_deg: float = 25.0
@export var paw_ankle_deg: float = -35.0
@export var paw_head_tilt_deg: float = 10.0

var turn_input: float = 0.0
var allow_turn: bool = true
var allow_paw: bool = true
var paw_held: bool = false
var actor_velocity: Vector3 = Vector3.ZERO
var tail_physics_active: bool = false
var is_running_gait: bool = false

var _actor: Node3D
var _skel: Skeleton3D
var _head0_idx: int = -1
var _neck0_idx: int = -1
var _neck1_idx: int = -1
var _body_top0_idx: int = -1
var _body_top1_idx: int = -1
var _paw_top0_idx: int = -1
var _paw_bot0_idx: int = -1
var _paw_ankle_idx: int = -1
var _tail_indices: PackedInt32Array = PackedInt32Array()

var _current_bend: float = 0.0
var _bark_timer: float = -1.0
var _bark_excite: float = 0.0
var _paw_hold_time: float = 0.0
var _paw_blend: float = 0.0

var _prev_velocity: Vector3 = Vector3.ZERO
var _has_prev_vel: bool = false
var _tail_yaw: PackedFloat32Array = PackedFloat32Array()
var _tail_yaw_vel: PackedFloat32Array = PackedFloat32Array()
var _tail_pitch: PackedFloat32Array = PackedFloat32Array()
var _tail_pitch_vel: PackedFloat32Array = PackedFloat32Array()
var _wag_phase: float = 0.0
var _wag_amp: float = 0.0
var _tail_blend: float = 0.0


func _ready() -> void:
	_skel = get_skeleton()
	_actor = _find_actor_root()
	_cache_bones()


func _find_actor_root() -> Node3D:
	var n: Node = self
	while n:
		if n is CharacterBody3D or n.is_in_group("dog_actor"):
			return n as Node3D
		n = n.get_parent()
	return get_parent() as Node3D


func _cache_bones() -> void:
	if not _skel:
		return
	_head0_idx = _skel.find_bone("head0")
	_neck0_idx = _skel.find_bone("neck0")
	_neck1_idx = _skel.find_bone("neck1")
	_body_top0_idx = _skel.find_bone("body_top0")
	_body_top1_idx = _skel.find_bone("body_top1")
	_paw_top0_idx = _skel.find_bone("leg_front_right_top0")
	_paw_bot0_idx = _skel.find_bone("leg_front_right_bot0")
	_paw_ankle_idx = _skel.find_bone("leg_front_right_ankle")
	_tail_indices.clear()
	for bone_name in TAIL_BONES:
		var idx := _skel.find_bone(bone_name)
		if idx >= 0:
			_tail_indices.append(idx)
	var n := _tail_indices.size()
	_tail_yaw.resize(n)
	_tail_yaw_vel.resize(n)
	_tail_pitch.resize(n)
	_tail_pitch_vel.resize(n)
	_tail_yaw.fill(0.0)
	_tail_yaw_vel.fill(0.0)
	_tail_pitch.fill(0.0)
	_tail_pitch_vel.fill(0.0)


func trigger_bark() -> void:
	_bark_timer = 0.0
	_bark_excite = 1.2


func is_barking() -> bool:
	return _bark_timer >= 0.0


func is_giving_paw() -> bool:
	return _paw_blend > 0.003 or (paw_held and allow_paw)


func _process_modification() -> void:
	if not _skel:
		_skel = get_skeleton()
		_cache_bones()
	if not _skel or not _skel.is_inside_tree():
		return

	var delta := get_process_delta_time()
	var actor_basis: Basis = _actor.global_transform.basis if (_actor and _actor.is_inside_tree()) else _skel.global_transform.basis
	var skel_inv: Basis = _skel.global_transform.basis.inverse()
	var skel_up: Vector3 = (skel_inv * actor_basis.y).normalized()
	var skel_right: Vector3 = (skel_inv * actor_basis.x).normalized()
	var skel_fwd: Vector3 = (skel_inv * (-actor_basis.z)).normalized()

	# 1. Giro suave en columna/cuello sobre el eje vertical real del perro
	var target_bend: float = (turn_input * max_turn_bend_rad) if allow_turn else 0.0
	_current_bend = lerpf(_current_bend, target_bend, clampf(turn_smooth * delta, 0.0, 1.0))

	if absf(_current_bend) > 0.001:
		_rotate_bone_around_skel_axis(_body_top0_idx, skel_up, _current_bend * 0.25)
		_rotate_bone_around_skel_axis(_body_top1_idx, skel_up, _current_bend * 0.35)
		_rotate_bone_around_skel_axis(_neck0_idx, skel_up, _current_bend * 0.45)
		_rotate_bone_around_skel_axis(_neck1_idx, skel_up, _current_bend * 0.55)
		_rotate_bone_around_skel_axis(_head0_idx, skel_up, _current_bend * 0.45)

	# 2. Ladrido one-shot en head0 encima de cualquier animación
	if _bark_timer >= 0.0:
		_bark_timer += delta
		if _bark_timer >= bark_duration:
			_bark_timer = -1.0
		else:
			var t := _bark_timer / bark_duration
			# Subida rápida hasta t=0.32, bajada suave hasta t=1.0
			var envelope: float
			if t < 0.32:
				var u := t / 0.32
				envelope = sin(u * PI * 0.5)
			else:
				var u := (t - 0.32) / 0.68
				envelope = cos(u * PI * 0.5)
			var pitch_rad := deg_to_rad(bark_angle_deg) * envelope
			_rotate_bone_around_skel_axis(_head0_idx, skel_right, pitch_rad)

	# 3. Dar la pata de pie (procedural suave sobre leg_front_right_*)
	_update_paw(delta, skel_right, skel_fwd)

	# 4. Física de resorte + meneo ondulante en la cola
	_update_tail(delta, actor_basis, skel_up, skel_right)


func _update_paw(delta: float, skel_right: Vector3, skel_fwd: Vector3) -> void:
	var dt := clampf(delta, 0.001, 0.05)
	var active := paw_held and allow_paw
	var target_blend := 1.0 if active else 0.0
	var rate := 12.0 if active else 10.0
	_paw_blend = lerpf(_paw_blend, target_blend, 1.0 - exp(-rate * dt))

	if _paw_blend < 0.003 and not active:
		_paw_blend = 0.0
		_paw_hold_time = 0.0
		return

	var wave := 0.0
	if active and _paw_blend > 0.7:
		_paw_hold_time += dt
		wave = sin(_paw_hold_time * TAU * 1.2) * 4.5
	elif not active:
		_paw_hold_time = 0.0

	_rotate_bone_around_skel_axis(_paw_top0_idx, skel_right, deg_to_rad(paw_top_deg + wave * 0.35) * _paw_blend)
	_rotate_bone_around_skel_axis(_paw_bot0_idx, skel_right, deg_to_rad(paw_bot_deg + wave) * _paw_blend)
	_rotate_bone_around_skel_axis(_paw_ankle_idx, skel_right, deg_to_rad(paw_ankle_deg - wave * 0.5) * _paw_blend)
	_rotate_bone_around_skel_axis(_head0_idx, skel_fwd, deg_to_rad(paw_head_tilt_deg) * _paw_blend)


func _update_tail(delta: float, actor_basis: Basis, skel_up: Vector3, skel_right: Vector3) -> void:
	var count := _tail_indices.size()
	if count == 0:
		return

	var dt := clampf(delta, 0.001, 0.05)
	var accel_world := Vector3.ZERO
	if _has_prev_vel:
		accel_world = (actor_velocity - _prev_velocity) / dt
	_prev_velocity = actor_velocity
	_has_prev_vel = true

	# Mezcla suave del peso de física (evita saltos bruscos al despegar o aterrizar).
	var target_blend := 1.0 if tail_physics_active else 0.0
	var blend_rate := 8.0 if tail_physics_active else 12.0
	_tail_blend = lerpf(_tail_blend, target_blend, 1.0 - exp(-blend_rate * dt))

	if _tail_blend < 0.005 and not tail_physics_active:
		_tail_yaw.fill(0.0)
		_tail_yaw_vel.fill(0.0)
		_tail_pitch.fill(0.0)
		_tail_pitch_vel.fill(0.0)
		_wag_amp = 0.0
		return

	var actor_right := actor_basis.x.normalized()
	var actor_up := actor_basis.y.normalized()
	var actor_fwd := (-actor_basis.z).normalized()

	var lat_accel := accel_world.dot(actor_right)
	var vert_accel := accel_world.dot(actor_up)
	var fwd_accel := accel_world.dot(actor_fwd)

	# Solo inyectar impulso inercial y meneo mientras camina/corre en el suelo.
	var base_target_yaw := 0.0
	var base_target_pitch := 0.0
	if tail_physics_active:
		base_target_yaw = clampf(-lat_accel * tail_inertia_gain - turn_input * tail_turn_whip, -0.5, 0.5)
		base_target_pitch = clampf((-vert_accel - fwd_accel * 0.55) * tail_inertia_gain, -0.5, 0.5)

	if _bark_excite > 0.0:
		_bark_excite = maxf(_bark_excite - dt, 0.0)

	var target_amp := 0.0
	if tail_physics_active:
		target_amp = tail_wag_amp_active if is_running_gait else tail_wag_amp_idle
	var wag_freq := tail_wag_freq_active if is_running_gait else tail_wag_freq_idle
	_wag_amp = lerpf(_wag_amp, target_amp, 1.0 - exp(-8.0 * dt))
	_wag_phase = fmod(_wag_phase + dt * wag_freq * TAU, TAU)

	for i in range(count):
		var frac := float(i) / float(maxi(count - 1, 1))
		var stiff := lerpf(tail_stiffness_base, tail_stiffness_tip, frac)
		var damp := lerpf(tail_damping_base, tail_damping_tip, frac)

		var target_yaw := base_target_yaw * (0.28 + 0.72 * frac)
		var target_pitch := base_target_pitch * (0.28 + 0.72 * frac)
		if i > 0:
			target_yaw = lerpf(target_yaw, _tail_yaw[i - 1] * 0.92, 0.55)
			target_pitch = lerpf(target_pitch, _tail_pitch[i - 1] * 0.92, 0.55)

		var yaw_force := (target_yaw - _tail_yaw[i]) * stiff - _tail_yaw_vel[i] * damp
		_tail_yaw_vel[i] += yaw_force * dt
		_tail_yaw[i] = clampf(_tail_yaw[i] + _tail_yaw_vel[i] * dt, -0.55, 0.55)

		var pitch_force := (target_pitch - _tail_pitch[i]) * stiff - _tail_pitch_vel[i] * damp
		_tail_pitch_vel[i] += pitch_force * dt
		_tail_pitch[i] = clampf(_tail_pitch[i] + _tail_pitch_vel[i] * dt, -0.55, 0.55)

		var wag_weight := 0.22 + 0.78 * frac
		var wag := sin(_wag_phase - float(i) * 0.65) * _wag_amp * wag_weight

		var bone_idx := _tail_indices[i]
		_rotate_bone_around_skel_axis(bone_idx, skel_up, (_tail_yaw[i] + wag) * _tail_blend)
		_rotate_bone_around_skel_axis(bone_idx, skel_right, _tail_pitch[i] * _tail_blend)


func _rotate_bone_around_skel_axis(bone_idx: int, skel_axis: Vector3, angle: float) -> void:
	if bone_idx < 0 or absf(angle) < 0.0001:
		return
	var g_pose: Transform3D = _skel.get_bone_global_pose(bone_idx)
	var local_axis: Vector3 = (g_pose.basis.inverse() * skel_axis).normalized()
	var current_rot: Quaternion = _skel.get_bone_pose_rotation(bone_idx)
	_skel.set_bone_pose_rotation(bone_idx, current_rot * Quaternion(local_axis, angle))
