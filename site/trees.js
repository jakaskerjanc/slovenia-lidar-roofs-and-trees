/** Draws the trees. The layout of the files is described in docs/2026-12-29-trees-national-design.md. */
import { Near, matrix } from './layer.js';

/** Sightline publishes the same files, and lets other pages read them. */
const FOLDER = 'https://sightline.jakas.si/country/trees';
const ZOOM = 14, FORMAT = 2, STEPS = 4096, ROW = 32;
/** Map tiles, 1.7 km wide, kept at a time. */
const MOST = 12;
/** Groups along a tile. Each is drawn or skipped as a whole, and round or plain. */
const PARTS = 5;
/** From this many pixels for a metre on, trees are round and have a trunk. */
const ROUND = 1.6;
/** Bytes of a tree on the graphics card: x and y in steps, then height, radius and start of the crown as in the file. */
const BYTES = 8;

/** Reads an unpacked file into the bytes above, ordered by group, and says where each group ends. */
export function readTrees(data) {
  const bytes = new Uint8Array(data);
  if (bytes[0] !== FORMAT) throw new Error(`trees in format ${bytes[0]} instead of ${FORMAT}`);
  let at = 1;
  const next = () => {
    let v = 0, shift = 0, b;
    do { b = bytes[at++]; v |= (b & 127) << shift; shift += 7; } while (b & 128);
    return v;
  };
  const rows = Array.from({ length: STEPS / ROW }, next), count = rows.reduce((a, b) => a + b, 0);
  const column = () => { const out = new Int32Array(count); for (let i = 0; i < count; i++) out[i] = next(); return out; };
  // The ground is not used, as the map is flat, nor is how far a top may be off.
  const x = column(), y = column(), [, height, radius, start] = [column(), column(), column(), column()];
  column();
  if (at !== bytes.length) throw new Error('a damaged file of trees');
  const group = new Uint8Array(count), ends = new Array(PARTS * PARTS).fill(0);
  let i = 0;
  rows.forEach((many, row) => {
    for (let k = 0, east = 0; k < many; k++, i++) {
      x[i] = east += x[i];
      y[i] += row * ROW;
      ends[group[i] = Math.floor((y[i] * PARTS) / STEPS) * PARTS + Math.floor((x[i] * PARTS) / STEPS)]++;
    }
  });
  for (let g = 1; g < ends.length; g++) ends[g] += ends[g - 1];
  const out = new DataView(new ArrayBuffer(count * BYTES)), free = [0, ...ends];
  for (i = 0; i < count; i++) {
    const to = free[group[i]]++ * BYTES;
    out.setUint16(to, x[i], true);
    out.setUint16(to + 2, y[i], true);
    [height, radius, start].forEach((c, k) => out.setUint8(to + 4 + k, Math.min(c[i], 255)));
  }
  return { trees: out.buffer, ends };
}

/** The kinds of corner below the crown: the two ends of a trunk, and the foot of a tree without one. */
const TRUNK_TOP = -2, TRUNK_FOOT = -3, FOOT = -4;

/** The shape all trees share, as in Sightline: x and y out from the middle, `up` from -1 where the crown starts, over 0 where it is widest, to 1 at its
 * top, or one of the kinds above, and how far out the corner is as a part of the radius. */
function shape(sides, degrees, trunk) {
  const corners = [], numbers = [], turn = (2 * Math.PI) / sides;
  // Flat sides cut the corners off a circle. A little wider, the shape covers as much ground as the crown.
  const wide = Math.sqrt(turn / Math.sin(turn));
  const ring = (up, out) => Array.from({ length: sides }, (_, i) => corners.push(Math.cos(i * turn) * wide, Math.sin(i * turn) * wide, up, out) / 4 - 1);
  const tip = (up) => corners.push(0, 0, up, 0) / 4 - 1;
  const wall = (a, b) => a.forEach((_, i) => { const j = (i + 1) % sides; numbers.push(a[i], b[i], a[j], a[j], b[i], b[j]); });
  const cap = (end, a) => a.forEach((_, i) => numbers.push(end, a[i], a[(i + 1) % sides]));
  const rings = degrees.map((d) => ring(Math.sin((d * Math.PI) / 180), Math.cos((d * Math.PI) / 180)));
  cap(tip(1), rings[0]);
  for (let k = 1; k < rings.length; k++) wall(rings[k - 1], rings[k]);
  if (trunk) {
    cap(tip(-1), rings.at(-1));
    wall(ring(TRUNK_TOP, 1), ring(TRUNK_FOOT, 1));
  } else wall(rings.at(-1), ring(FOOT, 1));
  return { corners: new Float32Array(corners), numbers: new Uint16Array(numbers) };
}

const VERTEX = `#version 300 es
precision highp float;
layout(location = 0) in vec4 corner;
layout(location = 1) in vec2 place;
layout(location = 2) in vec3 crown;
uniform mat4 matrix;
uniform float metres;   // in a step
out vec3 colour;
void main() {
  float up = corner.z, tall = crown.x * 0.5, wide = crown.y * 0.25, start = min(crown.z * 2.0, tall * 0.8), widest = (tall + start) * 0.5;
  vec3 at, n;
  if (up >= -1.0) {
    at = vec3(corner.xy * corner.w * wide, widest + up * (tall - widest));
    n = normalize(vec3(corner.xy * corner.w / wide, up / (tall - widest)));
  } else if (up == ${FOOT}.0) {
    at = vec3(corner.xy * wide, 0.0);
    n = normalize(vec3(corner.xy, -0.4));
  } else {
    at = vec3(corner.xy * clamp(tall * 0.016, 0.1, 0.4), up == ${TRUNK_TOP}.0 ? start + 0.3 : 0.0);
    n = vec3(corner.xy, 0.0);
  }
  // No two trees are quite the same green, and tall ones are darker.
  float chance = fract(sin(dot(place, vec2(12.9898, 78.233))) * 43758.5453);
  vec3 base = up == ${TRUNK_TOP}.0 || up == ${TRUNK_FOOT}.0 ? vec3(0.50, 0.44, 0.36)
    : mix(vec3(0.60, 0.72, 0.50), vec3(0.33, 0.51, 0.37), clamp((tall - 4.0) / 28.0, 0.0, 1.0)) * (0.93 + 0.14 * chance);
  // The same light as on the models, but y is south here.
  colour = base * (0.68 + 0.36 * max(dot(n, normalize(vec3(-0.55, 0.45, 0.70))), 0.0) + 0.05 * n.x) * (up < 0.0 ? 0.88 : 1.0);
  gl_Position = matrix * vec4(place * metres + at.xy, at.z, 1.0);
}`;
const FRAGMENT = `#version 300 es
precision mediump float;
in vec3 colour;
out vec4 pixel;
void main() { pixel = vec4(colour, 1.0); }`;

export class Trees extends Near {
  id = 'trees';

  constructor(library, tiles, repaint, report) {
    const along = 1 / 2 ** ZOOM;
    super(library, FOLDER, tiles.map((name) => {
      const [x, y] = name.split('-').map(Number), at = (dx, dy) => new library.MercatorCoordinate((x + dx) * along, (y + dy) * along).toLngLat(), nw = at(0, 0), se = at(1, 1);
      return { name, box: [nw.lng, se.lat, se.lng, nw.lat] };
    }), MOST, repaint, report);
  }

  onAdd(map, gl) {
    Object.assign(this, { map, gl });
    this.compile(VERTEX, FRAGMENT, ['matrix', 'metres']);
    const buffer = (kind, data) => { const b = gl.createBuffer(); gl.bindBuffer(kind, b); gl.bufferData(kind, data, gl.STATIC_DRAW); return b; };
    gl.bindVertexArray(null);
    [this.round, this.plain] = [shape(7, [50, 0, -50], true), shape(5, [0], false)].map(({ corners, numbers }) => (
      { corners: buffer(gl.ARRAY_BUFFER, corners), numbers: buffer(gl.ELEMENT_ARRAY_BUFFER, numbers), count: numbers.length }));
  }

  upload(name, data) {
    const { gl } = this, { trees, ends } = readTrees(data), [x, y] = name.split('-').map(Number), along = 1 / 2 ** ZOOM;
    const centre = new this.library.MercatorCoordinate((x + 0.5) * along, (y + 0.5) * along);
    const m = { ends, trees: gl.createBuffer(), middle: { x: x * along, y: y * along }, scale: centre.meterInMercatorCoordinateUnits(), arrays: {} };
    m.metres = along / STEPS / m.scale;
    gl.bindVertexArray(null);
    gl.bindBuffer(gl.ARRAY_BUFFER, m.trees);
    gl.bufferData(gl.ARRAY_BUFFER, trees, gl.STATIC_DRAW);
    for (const kind of ['round', 'plain']) {
      gl.bindVertexArray(m.arrays[kind] = gl.createVertexArray());
      gl.bindBuffer(gl.ARRAY_BUFFER, this[kind].corners);
      gl.enableVertexAttribArray(0);
      gl.vertexAttribPointer(0, 4, gl.FLOAT, false, 0, 0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, this[kind].numbers);
      for (const i of [1, 2]) { gl.enableVertexAttribArray(i); gl.vertexAttribDivisor(i, 1); }
    }
    gl.bindVertexArray(null);
    return m;
  }

  drop(m) {
    this.gl.deleteBuffer(m.trees);
    for (const a of Object.values(m.arrays)) this.gl.deleteVertexArray(a);
  }

  render(gl, { defaultProjectionData }) {
    if (!this.loaded.size) return;
    const world = defaultProjectionData.mainMatrix, { at } = this;
    gl.useProgram(this.program);
    gl.disable(gl.BLEND);
    gl.disable(gl.CULL_FACE);
    gl.disable(gl.STENCIL_TEST);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    this.drawn = 0;
    for (const m of this.loaded.values()) {
      const to = matrix(world, m, 1), size = (STEPS * m.metres) / PARTS;
      gl.uniformMatrix4fv(at.matrix, false, to);
      gl.uniform1f(at.metres, m.metres);
      m.ends.forEach((end, g) => {
        const from = g ? m.ends[g - 1] : 0, x = (g % PARTS) * size, y = Math.floor(g / PARTS) * size;
        const near = end > from ? this.pixels(to, x, y, size, gl.drawingBufferWidth) : 0;
        if (!near) return;
        const kind = near > ROUND ? 'round' : 'plain';
        gl.bindVertexArray(m.arrays[kind]);
        gl.bindBuffer(gl.ARRAY_BUFFER, m.trees);
        gl.vertexAttribPointer(1, 2, gl.UNSIGNED_SHORT, false, BYTES, from * BYTES);
        gl.vertexAttribPointer(2, 3, gl.UNSIGNED_BYTE, false, BYTES, from * BYTES + 4);
        gl.drawElementsInstanced(gl.TRIANGLES, this[kind].count, gl.UNSIGNED_SHORT, 0, end - from);
        this.drawn += end - from;
      });
    }
    gl.bindVertexArray(null);
  }

  /** How many pixels a metre has where a group is nearest, or 0 if none of it is in the picture. A group is a box with some room for crowns. */
  pixels(m, x, y, size, width) {
    const out = [0, 0, 0, 0, 0];
    let nearest = Infinity;
    for (let i = 0; i < 8; i++) {
      const a = x + (i & 1 ? size + 20 : -20), b = y + (i & 2 ? size + 20 : -20), c = i & 4 ? 50 : 0;
      const [cx, cy, , w] = [0, 1, 2, 3].map((k) => m[k] * a + m[4 + k] * b + m[8 + k] * c + m[12 + k]);
      [cx < -w, cx > w, cy < -w, cy > w, w <= 0].forEach((beyond, k) => { out[k] += beyond; });
      nearest = Math.min(nearest, w);
    }
    if (out.includes(8)) return 0;
    // Along the picture a metre is the same everywhere at one distance.
    return nearest <= 0 ? Infinity : (Math.hypot(m[0], m[4]) * width) / 2 / nearest;
  }
}
