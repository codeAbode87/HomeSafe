package com.meticulouscreations.homesafe.weather.ui.shader

/**
 * Noise shared by every shader here. The hashes are Dave Hoskins's "hash without sine" (MIT):
 * `fract(sin(x) * big)` gives different answers on different GPUs and bands on some phones,
 * these don't. `vnoise` is value noise with a quintic fade; the fbm turns the plane between
 * octaves so its grid never lines up with itself.
 */
const val SHADER_NOISE = """
float hash11(float p) {
    p = fract(p * 0.1031);
    p *= p + 33.33;
    p *= p + p;
    return fract(p);
}

float hash12(float2 p) {
    float3 p3 = fract(float3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

float2 hash22(float2 p) {
    float3 p3 = fract(float3(p.xyx) * float3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

float vnoise(float2 p) {
    float2 i = floor(p);
    float2 f = fract(p);
    float2 u = f * f * f * (f * (f * 6.0 - 15.0) + 10.0);
    float a = hash12(i);
    float b = hash12(i + float2(1.0, 0.0));
    float c = hash12(i + float2(0.0, 1.0));
    float d = hash12(i + float2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}

float2 turn(float2 p) {
    return float2(0.8 * p.x - 0.6 * p.y, 0.6 * p.x + 0.8 * p.y);
}

float fbm2(float2 p) {
    float v = 0.5 * vnoise(p);
    p = turn(p) * 2.03 + float2(11.3, 7.1);
    v += 0.25 * vnoise(p);
    return v / 0.75;
}

float fbm3(float2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 3; i++) {
        v += a * vnoise(p);
        p = turn(p) * 2.03 + float2(11.3, 7.1);
        a *= 0.5;
    }
    return v / 0.875;
}

float fbm4(float2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 4; i++) {
        v += a * vnoise(p);
        p = turn(p) * 2.03 + float2(11.3, 7.1);
        a *= 0.5;
    }
    return v / 0.9375;
}

float fbm5(float2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 5; i++) {
        v += a * vnoise(p);
        p = turn(p) * 2.03 + float2(11.3, 7.1);
        a *= 0.5;
    }
    return v / 0.96875;
}
"""
