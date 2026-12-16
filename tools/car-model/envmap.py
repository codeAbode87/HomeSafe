#!/usr/bin/env python3
# Authors the studio the car is lit by and prefilters it into the cube map the app's shaders read:
# one mip per roughness, GGX-filtered, plus spherical harmonics for diffuse.
#
#   envmap.py <out.env> <face size>
#
# The format (little-endian), read by CarEnvironment.kt:
#   "HSCE" u32 version, u32 face size, u32 mips, 27 f32 spherical harmonics (L2, RGB, Z up)
#   then for each mip, largest first, each face (+X -X +Y -Y +Z -Z): RGB9E5 texels, u32 each.
import argparse
import struct

import numpy as np


def downsample(img, width):
    """Box-filtered to width x width/2."""
    h, w = img.shape[:2]
    factor = w // width
    if factor <= 1:
        return img
    return img[: h // factor * factor, : w // factor * factor].reshape(h // factor, factor, w // factor, factor, 3).mean(axis=(1, 3))


def sample_equirect(img, directions):
    """Bilinear lookup, with Z up and the panorama's middle towards +Y."""
    h, w = img.shape[:2]
    x, y, z = directions[..., 0], directions[..., 1], directions[..., 2]
    u = (np.arctan2(x, y) / (2 * np.pi) + 0.5) * w - 0.5
    v = (np.arccos(np.clip(z, -1, 1)) / np.pi) * h - 0.5
    u0 = np.floor(u).astype(np.int64)
    v0 = np.clip(np.floor(v).astype(np.int64), 0, h - 1)
    v1 = np.clip(v0 + 1, 0, h - 1)
    fu, fv = (u - u0)[..., None], (v - np.floor(v))[..., None]
    u1 = (u0 + 1) % w
    u0 = u0 % w
    return (img[v0, u0] * (1 - fu) + img[v0, u1] * fu) * (1 - fv) + (img[v1, u0] * (1 - fu) + img[v1, u1] * fu) * fv


def face_directions(face, size):
    """GL cube face order, for a cube sampled with direction (x, z, -y): Z up in the world is +Y in GL."""
    t = (np.arange(size) + 0.5) / size * 2 - 1
    s, tt = np.meshgrid(t, t)
    one = np.ones_like(s)
    d = [
        np.stack([one, -tt, -s], axis=-1),
        np.stack([-one, -tt, s], axis=-1),
        np.stack([s, one, tt], axis=-1),
        np.stack([s, -one, -tt], axis=-1),
        np.stack([s, -tt, one], axis=-1),
        np.stack([-s, -tt, -one], axis=-1),
    ][face]
    d = d / np.linalg.norm(d, axis=-1, keepdims=True)
    # GL's +Y is the world's up; GL's +Z is the world's -Y.
    return np.stack([d[..., 0], -d[..., 2], d[..., 1]], axis=-1)


def rgb9e5(rgb):
    rgb = np.clip(rgb, 0.0, 65408.0)
    biggest = rgb.max(axis=-1)
    exponent = np.maximum(-16, np.floor(np.log2(np.maximum(biggest, 1e-30)))) + 16
    denominator = np.power(2.0, exponent - 16 - 8)
    top = np.floor(biggest / denominator + 0.5)
    exponent = np.where(top >= 512, exponent + 1, exponent)
    denominator = np.power(2.0, exponent - 16 - 8)
    r, g, b = [np.floor(rgb[..., i] / denominator + 0.5).astype(np.uint32) for i in range(3)]
    return (r & 511) | ((g & 511) << 9) | ((b & 511) << 18) | (exponent.astype(np.uint32) << 27)


def hammersley(count):
    bits = np.arange(count, dtype=np.uint32)
    bits = (bits << 16) | (bits >> 16)
    bits = ((bits & 0x55555555) << 1) | ((bits & 0xAAAAAAAA) >> 1)
    bits = ((bits & 0x33333333) << 2) | ((bits & 0xCCCCCCCC) >> 2)
    bits = ((bits & 0x0F0F0F0F) << 4) | ((bits & 0xF0F0F0F0) >> 4)
    bits = ((bits & 0x00FF00FF) << 8) | ((bits & 0xFF00FF00) >> 8)
    return np.arange(count) / count, bits.astype(np.float64) * 2.3283064365386963e-10


def prefilter(img, normals, roughness, samples=512):
    """GGX split-sum filtering with N=V=R."""
    if roughness <= 0.0:
        return sample_equirect(img, normals)
    xi1, xi2 = hammersley(samples)
    a = roughness * roughness
    phi = 2 * np.pi * xi1
    cos_t = np.sqrt((1 - xi2) / (1 + (a * a - 1) * xi2))
    sin_t = np.sqrt(1 - cos_t * cos_t)
    h_local = np.stack([sin_t * np.cos(phi), sin_t * np.sin(phi), cos_t], axis=-1)

    up = np.where(np.abs(normals[..., 2:3]) < 0.999, np.array([0.0, 0.0, 1.0]), np.array([1.0, 0.0, 0.0]))
    tangent = np.cross(up, normals)
    tangent /= np.linalg.norm(tangent, axis=-1, keepdims=True)
    bitangent = np.cross(normals, tangent)
    total = np.zeros_like(normals, dtype=np.float32)
    weight = np.zeros(normals.shape[:2] + (1,), dtype=np.float32)
    for h_l in h_local:
        h = tangent * h_l[0] + bitangent * h_l[1] + normals * h_l[2]
        n_dot_h = np.sum(normals * h, axis=-1, keepdims=True)
        l = 2 * n_dot_h * h - normals
        n_dot_l = np.sum(normals * l, axis=-1, keepdims=True)
        lit = n_dot_l > 0
        colour = sample_equirect(img, l)
        total += colour * (n_dot_l * lit)
        weight += n_dot_l * lit
    return total / np.maximum(weight, 1e-4)


def spherical_harmonics(img):
    h, w = img.shape[:2]
    theta = (np.arange(h) + 0.5) / h * np.pi
    phi = (np.arange(w) + 0.5) / w * 2 * np.pi - np.pi
    pp, tt = np.meshgrid(phi, theta)
    d = np.stack([np.sin(tt) * np.sin(pp), np.sin(tt) * np.cos(pp), np.cos(tt)], axis=-1)
    x, y, z = d[..., 0], d[..., 1], d[..., 2]
    basis = np.stack(
        [
            0.282095 * np.ones_like(x), 0.488603 * y, 0.488603 * z, 0.488603 * x,
            1.092548 * x * y, 1.092548 * y * z, 0.315392 * (3 * z * z - 1), 1.092548 * x * z, 0.546274 * (x * x - y * y),
        ],
        axis=-1,
    )
    d_omega = (2 * np.pi / w) * (np.pi / h) * np.sin(tt)
    return np.einsum("hwc,hwb,hw->bc", img, basis, d_omega)


def smooth(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0, 1)
    return t * t * (3 - 2 * t)


def studio(width):
    """A warm key at camera left, cool skylights and a bank of strip lights at camera right.
    In the viewer's frame the camera is on -Y. Soft edges survive the phones' smaller cubes.
    """
    height = width // 2
    theta = (np.arange(height) + 0.5) / height * np.pi
    phi = ((np.arange(width) + 0.5) / width - 0.5) * 2 * np.pi
    pp, tt = np.meshgrid(phi, theta)
    x, y, z = np.sin(tt) * np.sin(pp), np.sin(tt) * np.cos(pp), np.cos(tt)
    elevation = np.degrees(np.arcsin(np.clip(z, -1, 1)))
    az = np.degrees(np.arctan2(x, -y))
    warm = np.array([1.0, 0.948, 0.89])
    cool = np.array([0.795, 0.875, 1.0])

    def panel(centre, half_width, bottom, top, feather):
        # Distance wraps around the seam of the equirectangular map.
        d = np.abs((az - centre + 180) % 360 - 180)
        return (smooth(half_width + feather, half_width - feather, d)
                * smooth(bottom - feather, bottom + feather, elevation)
                * smooth(top + feather, top - feather, elevation))[..., None]

    # Dark ceiling flags keep the centre of the hood saturated. The narrow
    # key behind the car glances along the bonnet and the roof rails.
    room = (0.04 + .11 * smooth(12, 70, elevation))[..., None] * cool
    room += .64 * panel(-21, 64, 14, 64, 18) * warm
    room += .36 * panel(-96, 10, 11, 42, 15) * warm
    room += .067 * panel(-126, 22, 7, 35, 12) * cool
    # A low bounce card picks out the painted lip beneath the headlamps.
    room += 3.44 * panel(-54, 18, 6, 31, 14)
    room += 1.52 * panel(-74, 19, 29, 46, 14)
    room += 1.12 * panel(-85, 9, 0, 20, 11) * cool
    room += 1.75 * panel(-79, 15, 2, 5, 3) * (1 - smooth(0, 18, np.abs(az + 80)))[..., None]
    # One neutral strip across the back wall. Its arch follows the ceiling
    # return so the reflection rolls from the nose to the cowl.
    strip = 13.25 - .014 * (az + 133) ** 2
    room += 7.35 * panel(-134, 10, 0, 25, 15) * (1 - smooth(0, 4.5, np.abs(elevation - strip)))[..., None]
    # A small angled panel brings out the return around the badge.
    kicker = 26 - .027 * (az + 123) ** 2
    room += 1.04 * panel(-105, 8, 14, 32, 14) * (1 - smooth(0, 10, np.abs(elevation - kicker)))[..., None]
    room += .11 * panel(178, 46, 6, 58, 14) * cool
    room += 4.7 * panel(34, 51, 71, 84, 7) * warm

    # A long side softbox and a narrow bright end panel wrap from the front
    # wheel arch across the beltline and break up over the rear quarter.
    room += 3.85 * panel(-10, 23, -9, 34, 14) * warm
    room += 3.75 * panel(37, 29, -10, 61, 9) * warm
    room += 1.41 * panel(87, 39, 7, 52, 8) * cool
    room += 1.0 * panel(73, 22, 16, 42, 9) * cool
    room += 8.3 * panel(104, 4, 1, 29, 5) * cool
    room += 0.54 * panel(135, 24, 22, 53, 11) * warm

    floor = (0.032 + 0.064 * smooth(-22, -63, elevation))[..., None] * cool
    floor += 1.28 * panel(97, 18, -41, -25, 6) * warm
    floor += 1.2 * panel(22, 38, -34, -8, 7)
    floor += 1.8 * panel(47, 24, -19, 3, 8) * cool
    floor += 2.8 * panel(105, 4, -4, 1, 3) * cool
    floor += 2.5 * panel(-11, 22, -22, 4, 8) * warm
    floor += .68 * panel(-63, 22, -27, -15, 6) * warm
    floor += .55 * panel(-88, 10, -16, 2, 9) * cool
    floor += .27 * panel(-69, 33, -54, -22, 9) * warm
    floor += 1.39 * panel(-85, 8, -21, 1, 15) * warm
    floor += .75 * panel(-47, 16, -13, 3, 12) * cool
    studio_light = floor + (room - floor) * smooth(-4, 2, elevation)[..., None]
    # The end of the strip wraps down to the floor at the edge of the sweep.
    studio_light += 1.70 * panel(-108, 13, -12, 7, 14)
    return studio_light.astype(np.float32)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out")
    parser.add_argument("size", type=int)
    args = parser.parse_args()

    img = studio(2048)
    harmonics = spherical_harmonics(img)
    blurred = downsample(img, 512)  # filtered mips don't need the fine room
    mips = int(np.log2(args.size)) - 1  # down to 4x4... enough for roughness 1
    with open(args.out, "wb") as f:
        f.write(b"HSCE")
        f.write(struct.pack("<III", 1, args.size, mips))
        f.write(struct.pack("<27f", *harmonics.ravel().tolist()))
        for mip in range(mips):
            size = args.size >> mip
            roughness = mip / (mips - 1)
            source = img if mip == 0 else blurred
            for face in range(6):
                normals = face_directions(face, size)
                colour = prefilter(source, normals, roughness)
                f.write(rgb9e5(colour).astype("<u4").tobytes())
            print("mip", mip, "size", size, "roughness", round(roughness, 2), flush=True)


if __name__ == "__main__":
    main()
