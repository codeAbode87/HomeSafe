#version 330
uniform mat4 model;
uniform mat4 view;
uniform mat4 light;
in vec3 position, normal, paint;
in vec2 uv;
in vec3 rest;
out vec3 stone;
out vec3 n, local, color, shadow;
out vec2 coords;
flat out float label;

void main() {
    vec4 world = model * vec4(position, 1.0);
    gl_Position = view * world;
    n = normalize(transpose(inverse(mat3(1,0,0,0,1,0,0,0,2) * mat3(view * model))) * normal);
    local = position;
    coords = uv;
    stone = rest;
    color = paint;
    shadow = (light * world).xyz * 0.5 + 0.5;
    label = paint.z;
}
