shader_type sky;

uniform vec3 sky_top_color : source_color = vec3(0.28, 0.42, 0.62);
uniform vec3 sky_horizon_color : source_color = vec3(0.95, 0.72, 0.52);
uniform vec3 ground_bottom_color : source_color = vec3(0.42, 0.34, 0.28);
uniform vec3 ground_horizon_color : source_color = vec3(0.88, 0.68, 0.50);
uniform float star_intensity : hint_range(0.0, 1.0) = 0.0;
uniform float sun_glow : hint_range(0.0, 1.0) = 1.0;
uniform vec3 sun_dir = vec3(0.0, 0.7, -0.7);

float hash31(vec3 p) {
	p = fract(p * vec3(443.897, 441.423, 437.195));
	p += dot(p, p.yzx + 19.19);
	return fract((p.x + p.y) * p.z);
}

float star_layer(vec3 dir, float scale, float threshold) {
	vec3 grid = floor(dir * scale);
	vec3 f = fract(dir * scale) - 0.5;
	float h = hash31(grid);
	if (h < threshold) {
		return 0.0;
	}
	vec3 offset = vec3(
		hash31(grid + 1.1) - 0.5,
		hash31(grid + 2.3) - 0.5,
		hash31(grid + 3.7) - 0.5
	) * 0.45;
	float d = length(f - offset);
	float twinkle = 0.75 + 0.25 * sin(TIME * (1.8 + h * 3.0) + h * 40.0);
	float brightness = smoothstep(0.18, 0.01, d) * twinkle;
	return brightness * ((h - threshold) / (1.0 - threshold));
}

void sky() {
	vec3 dir = normalize(EYEDIR);
	float h = dir.y;

	vec3 col;
	if (h >= 0.0) {
		float t = pow(clamp(h, 0.0, 1.0), 0.55);
		col = mix(sky_horizon_color, sky_top_color, t);
	} else {
		float t = pow(clamp(-h, 0.0, 1.0), 0.65);
		col = mix(ground_horizon_color, ground_bottom_color, t);
	}

	// Disco y halo solar
	if (sun_glow > 0.01) {
		float sun_dot = max(dot(dir, normalize(sun_dir)), 0.0);
		float disc = smoothstep(0.9985, 0.9995, sun_dot);
		float halo = pow(sun_dot, 24.0) * 0.35 + pow(sun_dot, 4.0) * 0.12;
		col += LIGHT0_COLOR * (disc * 2.2 + halo) * sun_glow;
	}

	// Estrellas en el hemisferio superior durante atardecer y noche
	if (star_intensity > 0.005 && h > 0.01) {
		float horizon_fade = smoothstep(0.01, 0.22, h);
		float s1 = star_layer(dir, 140.0, 0.965);
		float s2 = star_layer(dir + vec3(0.37, 0.19, 0.71), 230.0, 0.978) * 0.7;
		vec3 star_col = vec3(0.92, 0.95, 1.0) * (s1 + s2) * 1.45;
		col += star_col * star_intensity * horizon_fade;
	}

	COLOR = col;
}
