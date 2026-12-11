extends Node3D
class_name Act1Controller

## Controlador principal del Acto 1 (Espejo AR):
## - Aplica calibración de Camera3D por @export o escuchando UDP de vision/main.py.
## - Mantiene la UI completamente oculta (toggle con tecla C) para transmisión limpia.
## - Tecla F5: aparece/desaparece el segundo perro corriendo alrededor de (0, 0, 0).

@export_group("Calibración Cámara (vision/main.py)")
@export var cam_fov: float = 55.0
@export var cam_position: Vector3 = Vector3(0.0, 1.35, 2.6)
@export var cam_rotation_deg: Vector3 = Vector3(-20.0, 0.0, 0.0)
@export var udp_listen_port: int = 9997

@export_group("Segundo Perro - Zona de Detección (F5)")
@export var runner_scene: PackedScene = preload("res://entities/perro_corredor.tscn")
@export var runner_zone_size: Vector2 = Vector2(2.0, 1.5)
@export var runner_center: Vector3 = Vector3.ZERO
@export var runner_speed: float = 2.2
@export var runner_clockwise: bool = true
@export var runner_dog_scale: float = 0.015

@onready var ar_viewport: SubViewport = $AR3DLayer/SubViewportContainer/ARViewport
@onready var camera_feed: ARCameraFeed = $BackgroundLayer/CameraFeed
@onready var world_3d: Node3D = $AR3DLayer/SubViewportContainer/ARViewport/World3D
@onready var cam: Camera3D = $AR3DLayer/SubViewportContainer/ARViewport/World3D/Camera3D
@onready var seg_quad: SegQuad = $AR3DLayer/SubViewportContainer/ARViewport/World3D/Camera3D/SegQuad
@onready var pose_receiver: PoseReceiver = $PoseReceiver
@onready var calib_ui_layer: CanvasLayer = $CalibrationUILayer
@onready var listen_button: Button = $CalibrationUILayer/PanelContainer/VBoxContainer/ListenButton
@onready var status_label: Label = $CalibrationUILayer/PanelContainer/VBoxContainer/StatusLabel
@onready var reset_button: Button = $CalibrationUILayer/PanelContainer/VBoxContainer/ResetButton
@onready var fade: FadeLayer = $Fade

var _udp: PacketPeerUDP
var _listening: bool = false
var _runner_instance: DogRunner = null
var _transitioning: bool = false
var current_acto: int = 1


func _ready() -> void:
	if ar_viewport:
		ar_viewport.transparent_bg = true
	if camera_feed:
		camera_feed.frame_size_changed.connect(_on_frame_size_changed)
		_on_frame_size_changed(Vector2i(camera_feed.frame_width, camera_feed.frame_height))
	if calib_ui_layer:
		calib_ui_layer.visible = false
	if listen_button:
		listen_button.toggled.connect(_on_listen_toggled)
	if reset_button:
		reset_button.pressed.connect(_on_reset_pressed)
	if pose_receiver:
		pose_receiver.poses_received.connect(_on_poses_received)

	_apply_camera_values(cam_fov, cam_position, cam_rotation_deg)
	_update_status_label("Listo (@export aplicado)")

	if fade:
		fade.set_black()
		fade.fade_in(1.0)

	# Sincroniza a Python: el Acto 1 muestra la camara completa.
	PythonBridge.send_act(1)


func _exit_tree() -> void:
	_stop_udp_listener()


func _on_frame_size_changed(size: Vector2i) -> void:
	if ar_viewport and size.x > 0 and size.y > 0:
		ar_viewport.size = size


func _process(_delta: float) -> void:
	if _listening:
		_poll_udp()


func _unhandled_input(event: InputEvent) -> void:
	if not (event is InputEventKey and event.pressed and not event.echo):
		return
	match event.keycode:
		KEY_C:
			if calib_ui_layer:
				calib_ui_layer.visible = not calib_ui_layer.visible
				get_viewport().set_input_as_handled()
		KEY_F5:
			_toggle_runner_dog()
			get_viewport().set_input_as_handled()
		KEY_F2:
			if not _transitioning:
				_transitioning = true
				Transicion.al_acto2(self, fade)
			get_viewport().set_input_as_handled()


func _apply_camera_values(fov_val: float, pos_val: Vector3, rot_deg_val: Vector3) -> void:
	cam_fov = fov_val
	cam_position = pos_val
	cam_rotation_deg = rot_deg_val
	if not cam:
		return
	cam.keep_aspect = Camera3D.KEEP_HEIGHT
	cam.fov = clampf(cam_fov, 15.0, 120.0)
	cam.position = cam_position
	cam.rotation_degrees = cam_rotation_deg
	cam.make_current()


func _on_listen_toggled(pressed: bool) -> void:
	if pressed:
		_start_udp_listener()
	else:
		_stop_udp_listener()


func _on_reset_pressed() -> void:
	_apply_camera_values(cam_fov, cam_position, cam_rotation_deg)
	_update_status_label("Aplicado @export actual")


func _start_udp_listener() -> void:
	_stop_udp_listener()
	_udp = PacketPeerUDP.new()
	var err := _udp.bind(udp_listen_port, "127.0.0.1")
	if err != OK:
		_listening = false
		if listen_button:
			listen_button.set_pressed_no_signal(false)
		_update_status_label("Error UDP puerto %d (%d)" % [udp_listen_port, err])
		return
	_listening = true
	if listen_button:
		listen_button.text = "Escuchando vision/main.py (ON)"
	_update_status_label("Esperando datos de vision/main.py en UDP:%d..." % udp_listen_port)


func _stop_udp_listener() -> void:
	_listening = false
	if _udp:
		_udp.close()
		_udp = null
	if listen_button:
		listen_button.text = "Escuchar vision/main.py (UDP %d)" % udp_listen_port
	_update_status_label("Escucha detenida")


func _poll_udp() -> void:
	if not _udp:
		return
	var latest_packet: String = ""
	while _udp.get_available_packet_count() > 0:
		latest_packet = _udp.get_packet().get_string_from_utf8()

	if latest_packet == "":
		return

	var parsed: Variant = JSON.parse_string(latest_packet)
	if not (parsed is Dictionary):
		return
	var data := parsed as Dictionary
	if not (data.has("fov") and data.has("pos") and data.has("rot")):
		return

	var pos_arr: Array = data["pos"]
	var rot_arr: Array = data["rot"]
	if pos_arr.size() < 3 or rot_arr.size() < 3:
		return

	var new_fov := float(data["fov"])
	var new_pos := Vector3(float(pos_arr[0]), float(pos_arr[1]), float(pos_arr[2]))
	var new_rot := Vector3(float(rot_arr[0]), float(rot_arr[1]), float(rot_arr[2]))
	_apply_camera_values(new_fov, new_pos, new_rot)

	if data.has("zone_size"):
		var zs: Array = data["zone_size"]
		if zs.size() >= 2:
			runner_zone_size = Vector2(float(zs[0]), float(zs[1]))
			if _runner_instance:
				_runner_instance.zone_size = runner_zone_size

	_update_status_label("Recibido vision/main.py")
	print(
		"[Act1 vision/main.py] cam_fov=%.3f | cam_position=Vector3(%.4f, %.4f, %.4f) | cam_rotation_deg=Vector3(%.3f, %.3f, %.3f)"
		% [new_fov, new_pos.x, new_pos.y, new_pos.z, new_rot.x, new_rot.y, new_rot.z]
	)


func _on_poses_received(poses: Array, acto: int) -> void:
	current_acto = acto
	if seg_quad == null:
		return

	# La persona mas cercana es la que tiene los pies mas abajo en la imagen.
	var best_feet := Vector2.ZERO
	var best_y := -1.0
	var found := false

	for pose in poses:
		if not (pose is Dictionary):
			continue
		var data := pose as Dictionary
		if not bool(data.get("in_zone", false)):
			continue
		if not data.has("feet_norm"):
			continue
		var feet: Array = data["feet_norm"]
		if feet.size() < 2:
			continue
		var y := float(feet[1])
		if y > best_y:
			best_y = y
			best_feet = Vector2(float(feet[0]), y)
			found = true

	if found:
		seg_quad.set_feet_norm(best_feet)


func _update_status_label(prefix: String) -> void:
	if not status_label:
		return
	status_label.text = "%s\nFOV: %.2f\nPos: (%.2f, %.2f, %.2f)\nRot: (%.1f, %.1f, %.1f)" % [
		prefix,
		cam_fov,
		cam_position.x, cam_position.y, cam_position.z,
		cam_rotation_deg.x, cam_rotation_deg.y, cam_rotation_deg.z,
	]


func _toggle_runner_dog() -> void:
	if _runner_instance and is_instance_valid(_runner_instance):
		_runner_instance.queue_free()
		_runner_instance = null
		return

	if not runner_scene or not world_3d:
		return

	var inst := runner_scene.instantiate() as DogRunner
	if not inst:
		return
	inst.zone_size = runner_zone_size
	inst.center_offset = runner_center
	inst.run_speed = runner_speed
	inst.clockwise = runner_clockwise
	inst.dog_scale = runner_dog_scale
	world_3d.add_child(inst)
	_runner_instance = inst
