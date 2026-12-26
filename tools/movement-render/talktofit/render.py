"""Bake TalktoFit clips into HomeSafe's offline sheets. See README.md."""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import moderngl as gl
import numpy as np
from PIL import Image, ImageFilter
from scipy import ndimage

from anatomy import fields

HERE = Path(__file__).resolve().parent
MODELS = ('male', 'female')
LIFTS = json.loads((HERE / 'lifts.json').read_text())
SIZE = 512
SAMPLES = SIZE * 3
# Azimuth from front, elevation and framing relative to the swept body bounds.
CAMERA = {
    'squat': (56, 13, 1.15), 'lunge': (74, 8, 1.12),
    'leg_press': (-66, 24, 1.24), 'leg_extension': (36, 17, 1.1),
    'leg_curl': (-115, 32, 1.12), 'calf_raise': (138, 10, 1.12),
    'hip_hinge': (115, 10, 1.16), 'hip_abduction': (87, 25, 1.12),
    'hip_adduction': (14, 34, 1.12), 'bench_press': (48, 32, 1.17),
    'incline_press': (19, 24, 1.26), 'chest_fly': (44, 39, 1.27),
    'dip': (57, 10, 1.12), 'overhead_press': (27, 8, 1.15),
    'lateral_raise': (18, 7, 1.18), 'front_raise': (53, 9, 1.12),
    'rear_delt_fly': (155, 31, 1.22), 'shrug': (163, 11, 1.12),
    'lat_pulldown': (151, 14, 1.29), 'pull_up': (164, 6, 1.16),
    'seated_row': (139, 18, 1.12), 'biceps_curl': (34, 9, 1.12),
    'triceps_pushdown': (128, 14, 1.12), 'crunch': (61, 31, 1.21),
}


def scene(source, lift, sex):
    from rig import Rig
    clip = LIFTS[lift]
    with tempfile.TemporaryFile() as f:
        subprocess.run(['node', '--experimental-transform-types', HERE / 'pose.mjs', source, clip, sex],
                       stdout=f, check=True)
        f.seek(0)
        info = json.loads(f.readline())
        rig = Rig(info['rig'])
        indices = np.fromfile(f, '<u2', rig.tri.size)
        objects = []
        for part in info['objects']:
            data = np.fromfile(f, '<f4', 9 * part['vertices']).reshape(3, -1, 3)
            objects.append((np.hstack(data), np.asarray(part['frames'], 'f').reshape(-1, 4, 4)))
        poses = np.fromfile(f, '<f4').reshape(25, 2, -1, 3)
    skin = Image.open(source / f'data/skins/{sex}.jpg').convert('RGB')
    return rig, indices, objects, poses, skin


def camera(lift, poses, objects):
    yaw, pitch, margin = CAMERA[lift]
    a, b = np.radians([yaw, pitch])
    right = np.array([np.cos(a), 0, -np.sin(a)])
    back = np.array([np.sin(a) * np.cos(b), np.sin(b), np.cos(a) * np.cos(b)])
    basis = np.array([right, np.cross(back, right), -back])
    points = poses[:, 0].reshape(-1, 3) @ basis.T
    low, high = points.min(0), points.max(0)
    # Keep the lifter centred where possible, but never crop a weight or machine.
    middle = (low + high) / 2
    span = max((high - low)[:2]) * margin
    for vertices, matrices in objects:
        for m in np.unique(matrices, axis=0):
            points = vertices[:, :3] @ (m[:3, :3] @ basis.T) + m[3, :3] @ basis.T
            low = np.minimum(low, points.min(0))
            high = np.maximum(high, points.max(0))
    span = max(span, max((high - low)[:2]) * 1.09)
    center = np.clip(middle, high - span * .46, low + span * .46)
    center[2] = (high[2] + low[2]) / 2
    scale = 2 / span

    def projection(axes):
        m = np.eye(4)
        m[:3, :3] = axes @ basis
        m[:3, 3] = -axes @ center
        m[:3] *= scale
        m[2] *= .5  # Leave room for equipment running towards the lens.
        return m.T.astype('f', order='C')

    light = np.array([-.6, .85, -.64])
    light /= np.linalg.norm(light)
    across = np.cross(light, [0, 1, 0])
    across /= np.linalg.norm(across)
    return projection(np.eye(3)), projection(np.array([across, np.cross(across, light), -light]) * .58)


def render(source, lift, sex, frames):
    rig, indices, objects, poses, skin = scene(source, lift, sex)
    paint, labels = fields(rig, lift)
    view, light = camera(lift, poses, objects)
    ctx = gl.create_standalone_context()
    ctx.enable(gl.DEPTH_TEST)
    prog = ctx.program(vertex_shader=(HERE / 'studio.vert').read_text(), fragment_shader=(HERE / 'studio.frag').read_text())
    sun = ctx.program(vertex_shader="""#version 330
        uniform mat4 model, light;
        in vec3 position;
        void main() { gl_Position = light * model * vec4(position, 1.0); }
        """, fragment_shader='#version 330\nvoid main() {}')
    for shader in [prog, sun]:
        shader['light'].write(light)
    prog['view'].write(view)
    tex = ctx.texture(skin.size, 3, skin.tobytes())
    tex.build_mipmaps()
    tex.anisotropy = 8
    depth = ctx.depth_texture((2048, 2048))
    shadows = ctx.framebuffer(depth_attachment=depth)
    prog['depth'] = 1
    size = (SAMPLES, SAMPLES)
    fb = ctx.framebuffer([ctx.renderbuffer(size, 4), ctx.renderbuffer(size, 4)], ctx.depth_renderbuffer(size))

    def mesh(buf, ibo=None):
        fmt = '3f 3f 3f 2f 3f' if ibo else '3f 3f 3f'
        attrs = ['position', 'normal', 'paint'] + (['uv', 'rest'] if ibo else [])
        return (ctx.vertex_array(sun, [(buf, '3f 44x' if ibo else '3f 24x', 'position')], ibo, index_element_size=2),
                ctx.vertex_array(prog, [(buf, fmt, *attrs)], ibo, index_element_size=2))

    data = np.empty((len(rig.weld), 14), 'f')
    data[:, 6:9] = paint[rig.weld]
    data[:, 9:11] = rig.uv
    data[:, 11:] = rig.rest[rig.weld]
    body = ctx.buffer(reserve=data.nbytes)
    meshes = [(mesh(body, ctx.buffer(indices)), [np.eye(4, dtype='f')] * 25)]
    meshes.extend((mesh(ctx.buffer(vertices)), matrices) for vertices, matrices in objects)
    for frame in frames:
        data[:, :6] = np.hstack(poses[frame])[rig.weld]
        body.write(data)
        for i, (shader, target) in enumerate([(sun, shadows), (prog, fb)]):
            target.use()
            target.clear()
            if i:
                tex.use(0)
                depth.use(1)
            for j, (pair, matrices) in enumerate(meshes):
                shader['model'].write(matrices[frame])
                if i:
                    shader['body'] = j == 0
                pair[i].render()
        image = Image.frombytes('RGBA', size, fb.read(components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        image = image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
        mask = Image.frombytes('RGBA', size, fb.read(attachment=1, components=4)).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        yield image, mask, labels
    ctx.release()


def anchors(mask, tile, labels):
    # The depth-tested ID buffer excludes hidden skin. Choose a point inside
    # each patch, away from occluders and near its projected centre.
    ids = np.asarray(mask)[1::3, 1::3, 3]
    strength = np.asarray(tile).repeat(2, axis=0).repeat(2, axis=1)
    result = []
    for i, bounds in enumerate(ndimage.find_objects(ids), 1):
        if bounds is None:
            continue
        channel = 0 if labels[i - 1]['role'] == 'prime' else 1
        # A sliver between a limb and a pad can disappear when downsampled.
        region = (ids[bounds] == i) & (strength[bounds][:, :, channel] >= 64)
        if region.sum() < 36:
            continue
        inner = ndimage.distance_transform_edt(np.pad(region, 1))[1:-1, 1:-1]
        y, x = np.nonzero(region)
        cost = np.hypot(x - x.mean(), y - y.mean()) - inner[y, x] * 1.6
        best = cost.argmin()
        u = (bounds[1].start + x[best] + .5) / SIZE
        v = (bounds[0].start + y[best] + .5) / SIZE
        result.append(dict(labels[i - 1], x=round(u, 5), y=round(v, 5)))
    return result


def badge(body, mask):
    heat = np.asarray(mask.resize(body.size), dtype='f')[:, :, :2] @ np.array([1., .6]) / 255
    tint = np.stack([heat, heat ** 1.7 * .52, heat * .06], 2)
    pixels = np.asarray(body, dtype='f') / 255
    rgb = pixels[:, :, :3]
    rgb *= (1 - .77 * heat[:, :, None])
    rgb += tint * .79
    return Image.fromarray((np.clip(pixels, 0, 1) * 255).astype('uint8'))


def save_badge(folder):
    # List badges are just 52dp. Centre the contracted pose and let long rails
    # and cable towers run off the edges instead of shrinking the lifter.
    with Image.open(folder / 'body.webp') as sheet:
        image = sheet.crop((4 * SIZE, 4 * SIZE, 5 * SIZE, 5 * SIZE))
    with Image.open(folder / 'muscle.webp') as sheet:
        tile = sheet.crop((2 * SIZE, 2 * SIZE, 5 * SIZE // 2, 5 * SIZE // 2))
    picture = badge(image, tile)
    y, x = np.where(np.asarray(tile)[:, :, 2] > 64)
    side = min(SIZE, max(256, round(max(np.ptp(y), np.ptp(x)) * 2.92)))
    left = min(SIZE - side, max(0, int(x.max() + x.min()) - side // 2))
    top = min(SIZE - side, max(0, int(y.max() + y.min()) - side // 2))
    picture = picture.crop((left, top, left + side, top + side))
    picture.resize((192, 192), Image.Resampling.LANCZOS).save(folder / 'badge.webp', quality=94)


def bake(source, target, lift, sex, draft):
    folder = target / lift / sex
    folder.mkdir(parents=True, exist_ok=True)
    bodies = Image.new('RGBA', (SIZE * 5,) * 2)
    masks = Image.new('RGB', (SIZE // 2 * 5,) * 2)
    targets = []
    frames = [0, 12, 24] if draft else range(25)
    for frame, (image, mask, labels) in zip(frames, render(source, lift, sex, frames), strict=True):
        heat = mask.convert('RGB')
        tile = heat.resize((SIZE // 2,) * 2, Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(.65))
        x, y = frame % 5 * SIZE, frame // 5 * SIZE
        bodies.paste(image, (x, y))
        # Reduce the palette before lossless compression. WebP's lossy chroma
        # subsampling would leak marble texture into small muscle highlights.
        tile = tile.point(lambda n: round(n / 8) * 8)
        targets.append(anchors(mask, tile, labels))
        masks.paste(tile, (x // 2, y // 2))
        if draft:
            badge(image, tile).save(folder / f'{frame}.png')
    if not draft:
        if not all(targets):
            raise ValueError(f'{lift}: a frame has no visible working muscle')
        bodies.save(folder / 'body.webp', quality=91, method=5)
        masks.save(folder / 'muscle.webp', lossless=True, method=4)
        save_badge(folder)
        (folder / 'anchors.json').write_text(json.dumps(targets, separators=(',', ':')) + '\n')
    print(lift, sex, len(set(p['head'] for row in targets for p in row)), 'visible heads', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('lifts', nargs='*')
    parser.add_argument('--draft', action='store_true')
    args = parser.parse_args()
    sys.path.insert(0, str(args.source.resolve() / 'motions'))
    if not args.draft:
        args.output.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(args.source / 'LICENSE', args.output / 'TalktoFit-LICENSE.txt')
        shutil.copyfile(args.source / 'data/equipment/gym3d-LICENSE.txt', args.output / 'gym3d-LICENSE.txt')
    for kind in args.lifts or LIFTS:
        for sex in MODELS:
            bake(args.source.resolve(), args.output, kind, sex, args.draft)
