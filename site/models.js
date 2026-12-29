/** Draws the models. The layout of the files is described in `roofs/page.py`. */
import { Near, matrix } from './layer.js';

export const STATUS = {
  measured: { title: 'Measured', text: 'measured, close to the scan', colour: '#4c8c7d' },
  uncertain: { title: 'Uncertain', text: 'uncertain, may be wrong', colour: '#e08a2b' },
};
export const FIT = { top: 0.5, colours: ['#f3ecd2', '#f0b45f', '#d2603a', '#7c1f3a'], unknown: '#9a9a9a' };
export const HEIGHT = { top: 30, colours: ['#e9f0d8', '#8cc3ab', '#3a7f9c', '#2a3a73'] };
/** Squares of 1 km kept at a time. */
const MOST = 30;
/** Buildings in a row of the texture with their colours. */
const WIDTH = 256;

const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
function onScale({ top, colours }, v) {
  const t = Math.min(Math.max(v / top, 0), 1) * (colours.length - 1), i = Math.min(Math.floor(t), colours.length - 2);
  const a = rgb(colours[i]), b = rgb(colours[i + 1]);
  return a.map((c, k) => Math.round(c + (b[k] - c) * (t - i)));
}

const VERTEX = `#version 300 es
precision highp float;
precision highp int;
layout(location = 0) in vec3 corner;
layout(location = 1) in uint building;
uniform mat4 matrix;
uniform float closer;
out vec3 place;
flat out uint number;
void main() {
  place = corner;
  number = building;
  gl_Position = matrix * vec4(corner, 1.0);
  gl_Position.z -= closer * gl_Position.w;
}`;
const FRAGMENT = `#version 300 es
precision highp float;
precision highp int;
precision highp sampler2D;
in vec3 place;
flat in uint number;
uniform sampler2D colours;
uniform int part;       // 0 roof, 1 wall, 2 edge, 3 number for picking
uniform bool plain;
uniform float step_;
uniform int selected;
uniform int square;
out vec4 colour;
void main() {
  if (part == 3) {
    colour = vec4(float(number & 255u), float(number >> 8), float(square), 255.0) / 255.0;
    return;
  }
  vec3 base = texelFetch(colours, ivec2(int(number) % ${WIDTH}, int(number) / ${WIDTH}), 0).rgb;
  if (plain) base = part == 1 ? vec3(0.91, 0.88, 0.82) : vec3(0.74, 0.38, 0.28);
  if (int(number) == selected) base = part == 1 ? vec3(0.55, 0.70, 0.93) : vec3(0.16, 0.40, 0.80);
  if (part == 2) { colour = vec4(base * 0.45, 1.0); return; }
  // Flat faces, so their direction follows from the picture itself. x is east, y north, z up.
  vec3 n = normalize(cross(dFdx(place), dFdy(place)));
  if (part == 0 && n.z < 0.0) n = -n;
  // From the south-west, high up, as on relief maps the light never comes from below.
  float light = 0.70 + 0.34 * max(dot(n, normalize(vec3(-0.55, -0.45, 0.70))), 0.0) + 0.05 * n.x;
  if (part == 1) light *= mix(0.80, 1.0, smoothstep(0.0, 5.0, place.z * step_));
  colour = vec4(base * light, 1.0);
}`;

export class Models extends Near {
  id = 'models';

  constructor(library, index, repaint, report) {
    super(library, 'models', index.chunks.flatMap((c) => Object.entries(c.squares).map(([name, s]) => ({ name, ...s }))), MOST, repaint, report);
    this.mode = 'plain';
    this.selected = null;
  }

  onAdd(map, gl) {
    Object.assign(this, { map, gl });
    this.compile(VERTEX, FRAGMENT, ['matrix', 'closer', 'colours', 'part', 'plain', 'step_', 'selected', 'square']);
  }

  upload(name, data) {
    const { gl } = this, length = new DataView(data).getUint32(0, true), head = JSON.parse(new TextDecoder().decode(new Uint8Array(data, 4, length)));
    const from = 4 + length, middle = this.library.MercatorCoordinate.fromLngLat(head.origin), metre = middle.meterInMercatorCoordinateUnits();
    const m = { name, head, middle, scale: metre * head.step, array: gl.createVertexArray(), corners: gl.createBuffer(), numbers: gl.createBuffer(), colours: gl.createTexture() };
    gl.bindVertexArray(m.array);
    gl.bindBuffer(gl.ARRAY_BUFFER, m.corners);
    gl.bufferData(gl.ARRAY_BUFFER, new Uint8Array(data, from, head.corners * 8), gl.STATIC_DRAW);
    gl.enableVertexAttribArray(0);
    gl.vertexAttribPointer(0, 3, gl.SHORT, false, 8, 0);
    gl.enableVertexAttribArray(1);
    gl.vertexAttribIPointer(1, 1, gl.UNSIGNED_SHORT, 8, 6);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER, m.numbers);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER, new Uint8Array(data, from + head.corners * 8), gl.STATIC_DRAW);
    gl.bindVertexArray(null);
    this.paint(m);
    return m;
  }

  /** Puts the colour of each building in the square's texture. */
  paint(m) {
    const { gl } = this, { status, fit, height } = m.head.buildings, rows = Math.ceil(status.length / WIDTH), pixels = new Uint8Array(WIDTH * rows * 4);
    status.forEach((s, i) => {
      const c = this.mode === 'fit' ? (fit[i] === null ? rgb(FIT.unknown) : onScale(FIT, fit[i])) : this.mode === 'height' ? onScale(HEIGHT, height[i]) : rgb(STATUS[s].colour);
      pixels.set(c, i * 4);
    });
    // MapLibre keeps its own settings for pictures, which would change these numbers.
    gl.pixelStorei(gl.UNPACK_FLIP_Y_WEBGL, false);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, false);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D, m.colours);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, WIDTH, rows, 0, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.NEAREST);
  }

  drop(m) {
    const { gl } = this;
    gl.deleteVertexArray(m.array);
    gl.deleteBuffer(m.corners);
    gl.deleteBuffer(m.numbers);
    gl.deleteTexture(m.colours);
  }

  colourBy(mode) {
    this.mode = mode;
    for (const m of this.loaded.values()) this.paint(m);
    this.repaint();
  }

  select(building) {
    this.selected = building;
    this.repaint();
  }

  render(gl, { defaultProjectionData }) {
    const world = defaultProjectionData.mainMatrix;
    if (this.picking) this.draw(gl, world, this.picking);
    this.draw(gl, world, null);
  }

  draw(gl, world, pick) {
    // From afar the edges would cover the roofs.
    const { at } = this, lines = this.map.getZoom() >= 15.5, { drawingBufferWidth: w, drawingBufferHeight: h } = gl;
    let before, targets;
    if (pick) {
      before = gl.getParameter(gl.FRAMEBUFFER_BINDING);
      targets = [gl.createFramebuffer(), gl.createRenderbuffer(), gl.createRenderbuffer()];
      gl.bindFramebuffer(gl.FRAMEBUFFER, targets[0]);
      [[gl.RGBA8, gl.COLOR_ATTACHMENT0], [gl.DEPTH_COMPONENT24, gl.DEPTH_ATTACHMENT]].forEach(([kind, place], i) => {
        gl.bindRenderbuffer(gl.RENDERBUFFER, targets[i + 1]);
        gl.renderbufferStorage(gl.RENDERBUFFER, kind, w, h);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, place, gl.RENDERBUFFER, targets[i + 1]);
      });
      gl.depthMask(true);
      gl.colorMask(true, true, true, true);
      gl.disable(gl.SCISSOR_TEST);
      gl.clearColor(0, 0, 0, 0);
      gl.clearDepth(1);
      gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    }
    gl.useProgram(this.program);
    gl.disable(gl.BLEND);
    gl.disable(gl.CULL_FACE);
    gl.disable(gl.STENCIL_TEST);
    gl.enable(gl.DEPTH_TEST);
    gl.depthFunc(gl.LEQUAL);
    gl.depthMask(true);
    gl.activeTexture(gl.TEXTURE0);
    gl.uniform1i(at.colours, 0);
    gl.uniform1i(at.plain, this.mode === 'plain' ? 1 : 0);
    const list = [...this.loaded.values()];
    list.forEach((m, i) => {
      const { roof, wall, edges, step } = m.head;
      gl.bindVertexArray(m.array);
      gl.bindTexture(gl.TEXTURE_2D, m.colours);
      gl.uniformMatrix4fv(at.matrix, false, matrix(world, m, -1));
      gl.uniform1f(at.step_, step);
      gl.uniform1i(at.square, i);
      gl.uniform1i(at.selected, this.selected?.square === m.name ? this.selected.number : -1);
      gl.uniform1f(at.closer, 0);
      if (pick) {
        gl.uniform1i(at.part, 3);
        gl.drawElements(gl.TRIANGLES, roof + wall, gl.UNSIGNED_INT, 0);
        return;
      }
      gl.uniform1i(at.part, 0);
      gl.drawElements(gl.TRIANGLES, roof, gl.UNSIGNED_INT, 0);
      gl.uniform1i(at.part, 1);
      gl.drawElements(gl.TRIANGLES, wall, gl.UNSIGNED_INT, roof * 4);
      if (lines) {
        gl.uniform1i(at.part, 2);
        gl.uniform1f(at.closer, 0.00002);
        gl.drawElements(gl.LINES, edges, gl.UNSIGNED_INT, (roof + wall) * 4);
      }
    });
    gl.bindVertexArray(null);
    if (!pick) return;
    const [r, g, b, a] = this.read(gl, pick, h);
    gl.bindFramebuffer(gl.FRAMEBUFFER, before);
    gl.deleteFramebuffer(targets[0]);
    targets.slice(1).forEach((t) => gl.deleteRenderbuffer(t));
    this.picking = null;
    const m = a ? list[b] : null, number = r + g * 256;
    pick.done(m && { square: m.name, number, ...Object.fromEntries(Object.entries(m.head.buildings).map(([k, v]) => [k, v[number]])) });
  }

  read(gl, { x, y }, height) {
    const pixel = new Uint8Array(4);
    gl.readPixels(Math.floor(x), height - 1 - Math.floor(y), 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
    return pixel;
  }

  /** The building at a point of the map's canvas, or null. */
  pick(point, map) {
    const ratio = map.getCanvas().width / map.getCanvas().clientWidth;
    return new Promise((done) => {
      this.picking?.done(null);
      this.picking = { x: point.x * ratio, y: point.y * ratio, done };
      this.repaint();
    });
  }
}
