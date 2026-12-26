#version 330
uniform bool body;
uniform sampler2D skin;
uniform sampler2DShadow depth;
in vec3 n, local, color, shadow;
in vec2 coords;
in vec3 stone;
flat in float label;
layout(location=0) out vec4 image;
layout(location=1) out vec4 mask;

// Softbox above camera left. Rotate the taps to avoid a square shadow edge.
float visibility() {
    float total = 0.0;
    vec2 offset = vec2(0.004, 0.0);
    for (int i = 0; i < 16; ++i) {
        offset = mat2(-0.7374, 0.6755, -0.6755, -0.7374) * offset;
        total += texture(depth, shadow + vec3(offset * sqrt(float(i)), -0.001));
    }
    return total / 16.0;
}

void main() {
    vec3 N = normalize(n);
    if (N.z > 0.0) N = -N; // The orthographic camera looks along positive clip Z.
    N.z = -N.z;
    vec3 L = normalize(vec3(-0.6, 0.85, 0.64));
    float key = max(dot(N, L), 0.0);
    float rim = pow(1.0 - N.z, 2.1);
    float edge = max(dot(N, normalize(vec3(0.9, 0.5, -0.3))), 0.0);
    float shine = max(dot(N, normalize(L + vec3(0, 0, 1))), 0.0);
    float sun = 0.38 + 0.62 * visibility();
    vec3 fill = vec3(0.23, 0.30, 0.41) * (1.0 + N.y * 0.32);
    vec3 direct = vec3(0.88, 0.80, 0.69) * key * sun;
    vec3 blue = vec3(0.42, 0.74, 1.0);
    vec3 lit;
    if (body) {
        // The UV skin carries the sculpt's fine relief and occlusion. Keep the
        // surface satin, with a warm key and a cool grazing reflection.
        float relief = texture(skin, coords).r;
        float detail = relief - texture(skin, coords, 1.7).r;
        float alabaster = clamp(0.83 * relief + 0.54 * detail, 0.12, 0.92);
        lit = alabaster * (fill + direct);
        lit += 0.22 * pow(shine, 26.0) * sun + blue * (0.43 * edge * edge + rim * 0.22);
        // Marbling in rest coordinates stretches and bends with the skin.
        float phase = dot(stone, vec3(24, 15, -12)) + 1.9 * sin(19.0 * stone.x + 7.0 * stone.y);
        phase += 0.54 * sin(46.0 * stone.y + 25.0 * stone.z) + 0.17 * sin(127.0 * stone.x);
        float vein = pow(1.0 - abs(sin(phase)), 5.0);
        mask = vec4(smoothstep(vec2(0.08), vec2(0.96), color.xy), 0.35 + 0.65 * vein, label / 255.0);
    } else {
        // Dark rubber, anodised metal and polished bars reflect the strip lights
        // differently. Brushing is anchored in each part's own coordinates.
        float steel = smoothstep(0.29, 0.68, color.g);
        float brush = sin(dot(local, vec3(2100, 1760, 2380)));
        vec3 base = mix(color * 0.96, color * vec3(0.54, 0.59, 0.66), steel);
        if (color.b - color.r > 0.18) base *= 0.38; // Matte exercise mat.
        float stripe = pow(abs(dot(N, normalize(vec3(-0.12, 0.81, 0.57)))), 36.0);
        lit = base * (fill + direct) + blue * (0.23 * edge * edge + rim * 0.15);
        lit += (stripe * (0.09 + steel * 0.53) + 0.19 * pow(shine, 38.0)) * sun;
        lit *= 1.0 + 0.055 * brush * steel;
        mask = vec4(0.0);
    }
    image = vec4(lit, 1.0);
}
