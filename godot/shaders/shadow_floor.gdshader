shader_type spatial;

uniform vec3 shadow_color : source_color = vec3(0.0, 0.0, 0.0);
uniform float shadow_opacity : hint_range(0.0, 1.0) = 0.48;
uniform float shadow_max_opacity : hint_range(0.0, 1.0) = 0.78;

void fragment() {
	ALBEDO = shadow_color;
	ALPHA = 0.0;
}

void light() {
	DIFFUSE_LIGHT = ALBEDO;
	ALPHA = min(ALPHA + shadow_opacity * (1.0 - ATTENUATION), shadow_max_opacity);
}
