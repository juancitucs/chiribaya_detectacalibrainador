extends CanvasLayer
class_name FadeLayer

## Capa de fundido a negro reutilizable por los dos actos.
## Crea su propio ColorRect a pantalla completa para no depender del .tscn.

var rect: ColorRect
var _tween: Tween


func _ready() -> void:
	layer = 100
	rect = ColorRect.new()
	rect.color = Color(0.0, 0.0, 0.0, 1.0)
	rect.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(rect)
	rect.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)


func set_black() -> void:
	if _tween and _tween.is_valid():
		_tween.kill()
	rect.color.a = 1.0


func fade_out(duration: float) -> void:
	await _animate_to(1.0, duration)
	rect.mouse_filter = Control.MOUSE_FILTER_STOP


func fade_in(duration: float) -> void:
	await _animate_to(0.0, duration)
	rect.mouse_filter = Control.MOUSE_FILTER_IGNORE


func _animate_to(alpha: float, duration: float) -> void:
	if _tween and _tween.is_valid():
		_tween.kill()
	_tween = create_tween()
	_tween.tween_property(rect, "color:a", alpha, maxf(duration, 0.01))
	await _tween.finished
