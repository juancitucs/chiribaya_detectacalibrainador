extends Node3D
class_name DogRunner

## Segundo perro (F5): corre en bucle alrededor del centro (0, 0, 0)
## siguiendo el tamaño de la zona de detección configurable por @export.

@export var zone_size: Vector2 = Vector2(2.0, 1.5)
@export var center_offset: Vector3 = Vector3.ZERO
@export var run_speed: float = 2.2
@export var clockwise: bool = true
@export var dog_scale: float = 0.015

@onready var visual_root: Node3D = $VisualRoot
var anim_player: AnimationPlayer
var rig_modifier: DogRigModifier

var _angle: float = 0.0


func _ready() -> void:
	add_to_group("dog_actor")
	if visual_root:
		visual_root.scale = Vector3.ONE * dog_scale
	anim_player = find_child("AnimationPlayer", true, false) as AnimationPlayer
	var skel := find_child("Skeleton3D", true, false) as Skeleton3D
	if skel:
		rig_modifier = skel.get_node_or_null("DogRigModifier") as DogRigModifier
		if not rig_modifier:
			rig_modifier = DogRigModifier.new()
			rig_modifier.name = "DogRigModifier"
			skel.add_child(rig_modifier)
	if anim_player and anim_player.has_animation("rig|run"):
		anim_player.get_animation("rig|run").loop_mode = Animation.LOOP_LINEAR
		anim_player.play("rig|run", 0.2)
	if rig_modifier:
		rig_modifier.allow_turn = true
		rig_modifier.turn_input = -0.65 if clockwise else 0.65
	_update_orbit(0.0)


func _process(delta: float) -> void:
	_update_orbit(delta)


func _update_orbit(delta: float) -> void:
	var rx := maxf(zone_size.x * 0.5, 0.25)
	var rz := maxf(zone_size.y * 0.5, 0.25)
	var dir := 1.0 if clockwise else -1.0

	# Velocidad angular proporcional a la tangente local para rapidez lineal uniforme
	var dx := -rx * sin(_angle)
	var dz := rz * cos(_angle)
	var tangent_len := maxf(sqrt(dx * dx + dz * dz), 0.1)
	_angle += dir * (run_speed / tangent_len) * delta

	var pos := Vector3(
		center_offset.x + cos(_angle) * rx,
		center_offset.y,
		center_offset.z + sin(_angle) * rz
	)
	var tangent := Vector3(
		-rx * sin(_angle) * dir,
		0.0,
		rz * cos(_angle) * dir
	).normalized()

	global_position = pos
	if tangent.length_squared() > 0.001:
		look_at(pos + tangent, Vector3.UP)
