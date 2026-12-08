extends Node3D

@onready var walking_player = $walking
@onready var movement_player = $movement
# Called when the node enters the scene tree for the first time.
func _ready() -> void:
	walking_player.play("Walking")
	movement_player.play("move")


# Called every frame. 'delta' is the elapsed time since the previous frame.
func _process(delta: float) -> void:
	pass
	
#func _physics_process(delta: float) -> void:
	#self.position.x += 0.1
