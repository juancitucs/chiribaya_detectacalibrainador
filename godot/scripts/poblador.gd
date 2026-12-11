extends Node3D

@onready var walking_player = $walking
@onready var movement_player = $movement
func _ready() -> void:
	walking_player.play("Walking")
	movement_player.play("move")
