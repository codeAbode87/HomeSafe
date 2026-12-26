// Drive the upstream player without a browser. Output a JSON scene description
// followed by packed Float32 positions, normals and equipment triangles.
import { readFileSync, writeFileSync } from 'node:fs'
import { pathToFileURL } from 'node:url'

const [folder, id, sex] = process.argv.slice(2)
const root = pathToFileURL(folder + '/')
const { readClip, Asset } = await import(new URL('web/src/player/asset.ts', root))
const { Skin } = await import(new URL('web/src/player/skin.ts', root))
const THREE = await import(new URL("node_modules/three/build/three.module.js", root))
function bytes(name) {
  const b = readFileSync(new URL('data/' + name + '.bin', root))
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength)
}
function asset(name) {
  return new Asset(JSON.parse(readFileSync(new URL('data/' + name + '.json', root))), bytes(name))
}
const clip = readClip(bytes('clips/' + id + '-' + sex))
const h = clip.header
const rig = asset('rigs/' + h.rig)
const skin = new Skin(clip, rig)

// HomeSafe supplies its own easing and return stroke. Sample the outward
// stroke at equal distances travelled by the mesh to avoid easing twice.
const depth = clip.floats('depth')
const distance = [0]
let previous
for (let i = 0; i <= 60; i++) {
  depth[0] = i / 120
  skin.pose(0)
  if (previous) {
    let sum = 0
    for (let j = 0; j < previous.length; j++) sum += (skin.points[j] - previous[j]) ** 2
    distance.push(distance[i - 1] + Math.sqrt(sum))
  }
  previous = skin.points.slice()
}

const objects = []
const buffers = [rig.array('indices', Uint16Array)]
function add(geometry, colors, counts, pose) {
  const mesh = geometry.toNonIndexed()
  const vertices = mesh.attributes.position.count
  const rgb = new Float32Array(vertices * 3)
  let offset = 0
  colors.forEach((color, i) => {
    const end = offset + counts[i] * 3
    while (offset < end) {
      for (const shift of [16, 8, 0]) rgb[offset++] = ((color >> shift) & 255) / 255
    }
  })
  buffers.push(mesh.attributes.position.array, mesh.attributes.normal.array, rgb)
  objects.push({ vertices, pose, frames: [] })
}
function equipment(name, pose) {
  // On the hip machines the freestanding tower behind the chair obscures
  // the pads. Keep the seat, handles, footplates and articulated levers.
  if (id.startsWith('machine-hip-') && name.startsWith('gym-cable-column')) return
  const part = asset('equipment/' + name)
  const geometry = new THREE.BufferGeometry()
  geometry.setAttribute('position', new THREE.BufferAttribute(part.floats('positions'), 3))
  geometry.setAttribute('normal', new THREE.BufferAttribute(part.floats('normals'), 3))
  geometry.setIndex(new THREE.BufferAttribute(part.array('indices', Uint16Array), 1))
  add(geometry, part.header.colors, part.header.counts, pose)
}
function place(obj, values, offset = 0) {
  obj.position.fromArray(values, offset)
  obj.quaternion.fromArray(values, offset + 3).normalize()
}
if (h.stationary) equipment(h.stationary, () => {})
for (const [name, ...transform] of h.pieces ?? []) equipment(name, obj => place(obj, transform))
h.rigid?.forEach((name, i) => equipment(name, obj => place(obj, skin.places, i * 7)))
if (h.prop) {
  if (!skin.propJoints.length) equipment(h.prop, obj => obj.position.copy(skin.bar))
  for (const joint of skin.propJoints) equipment(h.prop, obj => skin.hold(joint, obj.position, obj.quaternion))
}
let moving = 0
for (const [shape, width, depth, color, ...fixed] of h.parts ?? []) {
  const geometry = shape === 0 ? new THREE.CylinderGeometry(0.5, 0.5, 1, 32)
    : shape === 1 ? new THREE.BoxGeometry() : new THREE.SphereGeometry(0.5, 24, 16)
  const offset = fixed.length ? 0 : 6 * moving++
  add(geometry, [color], [geometry.index.count], obj => {
    const ends = fixed.length ? fixed : skin.ends
    const a = new THREE.Vector3().fromArray(ends, offset)
    const b = new THREE.Vector3().fromArray(ends, offset + 3)
    obj.position.lerpVectors(a, b, 0.5)
    obj.scale.set(width, a.distanceTo(b), depth)
    obj.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.sub(a).normalize())
  })
}
for (let frame = 0; frame < 25; frame++) {
  const target = distance[60] * (frame / 24)
  const i = Math.max(1, distance.findIndex(d => d >= target))
  depth[0] = (i - 1 + (target - distance[i - 1]) / Math.max(1e-9, distance[i] - distance[i - 1])) / 120
  skin.pose(0)
  buffers.push(skin.points.slice(), skin.normals.slice())
  for (const item of objects) {
    const obj = new THREE.Object3D()
    item.pose(obj)
    obj.updateMatrix()
    item.frames.push(obj.matrix.toArray())
  }
}
writeFileSync(1, JSON.stringify({ rig: h.rig, objects }) + '\n')
for (const b of buffers) writeFileSync(1, b)
