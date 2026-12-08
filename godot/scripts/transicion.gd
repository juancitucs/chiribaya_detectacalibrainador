extends RefCounted
class_name Transicion

## Cambio de acto con fundido a negro y aviso a Python por UDP 9998.
## Se usa igual desde el Acto 1 (F2) y desde el Acto 2 (Esc / F1).

const ACT1 := "res://scenes/act1.tscn"
const ACT2 := "res://scenes/act2.tscn"
const DURACION := 0.7


static func cambiar(nodo: Node, acto: int, ruta: String, fade: FadeLayer) -> void:
	if fade:
		await fade.fade_out(DURACION)

	PythonBridge.send_act(acto)

	if is_instance_valid(nodo) and nodo.is_inside_tree():
		nodo.get_tree().change_scene_to_file(ruta)


static func al_acto2(nodo: Node, fade: FadeLayer) -> void:
	cambiar(nodo, 2, ACT2, fade)


static func al_acto1(nodo: Node, fade: FadeLayer) -> void:
	cambiar(nodo, 1, ACT1, fade)
