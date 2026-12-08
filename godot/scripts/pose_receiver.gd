extends Node
class_name PoseReceiver

## Escucha el JSON de poses que ar_fusionado.py envia a UDP 9999.
##
## Formato actual:
##   {"acto": 1, "poses": [{"id", "state", "hand_raised", "in_zone",
##                          "feet_px", "feet_norm", "zone_pct"}, ...]}
##
## Acto 2 agrega el recorte de la persona:
##   {"acto": 2, "person": {"visible": true, "fill": 0.82, "aspect": 0.42}, ...}

signal poses_received(poses: Array, acto: int)
signal person_received(visible: bool, fill: float, aspect: float)

@export var udp_port: int = 9999
@export var bind_address: String = "127.0.0.1"

var _udp: PacketPeerUDP


func _ready() -> void:
	_udp = PacketPeerUDP.new()
	var err := _udp.bind(udp_port, bind_address)
	if err != OK:
		push_warning("PoseReceiver: no se pudo abrir UDP %d (%d)" % [udp_port, err])
		_udp = null


func _exit_tree() -> void:
	if _udp:
		_udp.close()
		_udp = null


func _process(_delta: float) -> void:
	if _udp == null:
		return

	# Nos quedamos con el paquete mas reciente para no acumular latencia.
	var latest := ""
	while _udp.get_available_packet_count() > 0:
		latest = _udp.get_packet().get_string_from_utf8()

	if latest == "":
		return

	var parsed: Variant = JSON.parse_string(latest)
	if not (parsed is Dictionary):
		return

	var data := parsed as Dictionary
	var poses: Array = data.get("poses", [])
	var acto := int(data.get("acto", 1))
	poses_received.emit(poses, acto)

	var person: Variant = data.get("person", null)
	if person is Dictionary:
		var p := person as Dictionary
		person_received.emit(
			bool(p.get("visible", false)),
			float(p.get("fill", 1.0)),
			float(p.get("aspect", 0.45))
		)
