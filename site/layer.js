/** What the layers of models and of trees share: loading the files near the middle of the map, and the way from a file to the screen. */

/** The matrix from metres or steps around a place to the screen. `down` is 1 if y goes south in the file, as on the map, and -1 if it goes north. */
export function matrix(world, { middle: { x, y }, scale }, down) {
  const out = new Float32Array(16);
  for (let i = 0; i < 4; i++) {
    out[i] = world[i] * scale;
    out[4 + i] = down * world[4 + i] * scale;
    out[8 + i] = world[8 + i] * scale;
    out[12 + i] = world[i] * x + world[4 + i] * y + world[12 + i];
  }
  return out;
}

/** A layer of MapLibre. Those built on it have `upload`, which puts the data of a file on the graphics card, `drop`, which removes it, and `render`. */
export class Near {
  type = 'custom';
  renderingMode = '3d';

  /** `files` have a name and a box: west, south, east, north. At most `most` of them are kept. */
  constructor(library, folder, files, most, repaint, report) {
    Object.assign(this, { library, folder, files, most, repaint, report });
    this.loaded = new Map();
    this.loading = new Map();
  }

  compile(vertex, fragment, uniforms) {
    const { gl } = this, p = this.program = gl.createProgram();
    for (const [type, text] of [[gl.VERTEX_SHADER, vertex], [gl.FRAGMENT_SHADER, fragment]]) {
      const s = gl.createShader(type);
      gl.shaderSource(s, text);
      gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      gl.attachShader(p, s);
    }
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    this.at = Object.fromEntries(uniforms.map((n) => [n, gl.getUniformLocation(p, n)]));
  }

  /** Loads what lies within the bounds, nearest to the middle first, and drops the rest. */
  want(bounds, middle) {
    const list = bounds ? this.files.filter(({ box: [w, s, e, n] }) => e > bounds.getWest() && w < bounds.getEast() && n > bounds.getSouth() && s < bounds.getNorth()) : [];
    const flat = Math.cos((middle.lat * Math.PI) / 180);
    const far = ({ box: [w, s, e, n] }) => Math.hypot(((w + e) / 2 - middle.lng) * flat, (s + n) / 2 - middle.lat);
    const names = list.sort((a, b) => far(a) - far(b)).slice(0, this.most).map((s) => s.name), wanted = new Set(names);
    for (const [name, m] of this.loaded) if (!wanted.has(name)) { this.drop(m); this.loaded.delete(name); }
    for (const [name, stop] of this.loading) if (!wanted.has(name)) { stop.abort(); this.loading.delete(name); }
    this.report(false);
    for (const name of names) if (!this.loaded.has(name) && !this.loading.has(name)) this.load(name);
    this.repaint();
  }

  async load(name) {
    const stop = new AbortController();
    this.loading.set(name, stop);
    try {
      const r = await fetch(`${this.folder}/${name}.bin`, { signal: stop.signal });
      if (!r.ok) throw new Error(`${r.status} ${r.url}`);
      const data = await new Response(r.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
      if (stop.signal.aborted) return;
      this.loaded.set(name, this.upload(name, data));
      this.repaint();
    } catch (e) {
      if (stop.signal.aborted) return;
      console.error(e);
      this.report(true);
    } finally {
      if (this.loading.get(name) === stop) this.loading.delete(name);
    }
  }
}
