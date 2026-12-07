/* ARVEX face particles on the graphics chip: one WebGL draw call for thousands of small squares.

   A face design adds its particles each frame (positions and sizes in canvas pixels), then lays the
   result over its 2D canvas with "lighter", so the particles land at the same point in its drawing
   order as before. Each square is drawn with exact edge coverage, like the 2D canvas's fillRect,
   so moving particles don't shimmer. Without WebGL, `ArvexPoints.create()` returns null and the
   design keeps drawing with the 2D canvas.
*/
(function () {
  "use strict";

  const FLOATS = 7;  // x, y, size, r, g, b, alpha

  const VERTEX = `
    attribute vec2 aPos;
    attribute float aSize;
    attribute vec4 aColor;
    uniform vec2 uRes;
    varying vec4 vColor;
    varying vec2 vCenter;
    varying float vHalf;
    void main() {
      vec2 ndc = aPos / uRes * 2.0 - 1.0;
      gl_Position = vec4(ndc.x, -ndc.y, 0.0, 1.0);
      gl_PointSize = aSize + 2.0;  // room for the partly covered pixels at the edges
      vColor = aColor;
      vCenter = vec2(aPos.x, uRes.y - aPos.y);
      vHalf = aSize * 0.5;
    }`;

  const FRAGMENT = `
    precision mediump float;
    varying vec4 vColor;
    varying vec2 vCenter;
    varying float vHalf;
    float cover(float p, float c) { return clamp(min(p + 0.5, c + vHalf) - max(p - 0.5, c - vHalf), 0.0, 1.0); }
    void main() {
      float a = vColor.a * cover(gl_FragCoord.x, vCenter.x) * cover(gl_FragCoord.y, vCenter.y);
      gl_FragColor = vec4(vColor.rgb * a, a);
    }`;

  function compile(gl, type, source) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, source);
    gl.compileShader(shader);
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(shader) || "shader");
    return shader;
  }

  class ArvexPoints {
    /** A ready particle layer, or null when this browser can't draw with WebGL. */
    static create() {
      try {
        const layer = new ArvexPoints();
        return layer.gl ? layer : null;
      } catch (err) {
        console.warn("ARVEX: drawing the particles without the graphics chip", err);
        return null;
      }
    }

    constructor() {
      this.canvas = document.createElement("canvas");
      const gl = this.canvas.getContext("webgl", { alpha: true, premultipliedAlpha: true, antialias: false,
        depth: false, stencil: false, preserveDrawingBuffer: false, powerPreference: "high-performance" });
      if (!gl) return;
      const program = gl.createProgram();
      gl.attachShader(program, compile(gl, gl.VERTEX_SHADER, VERTEX));
      gl.attachShader(program, compile(gl, gl.FRAGMENT_SHADER, FRAGMENT));
      gl.linkProgram(program);
      if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program) || "link");
      gl.useProgram(program);
      this.buffer = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, this.buffer);
      const attr = (name, size, offset) => {
        const at = gl.getAttribLocation(program, name);
        gl.enableVertexAttribArray(at);
        gl.vertexAttribPointer(at, size, gl.FLOAT, false, FLOATS * 4, offset * 4);
      };
      attr("aPos", 2, 0);
      attr("aSize", 1, 2);
      attr("aColor", 4, 3);
      this.uRes = gl.getUniformLocation(program, "uRes");
      gl.disable(gl.DEPTH_TEST);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.ONE, gl.ONE);  // add up, like the 2D canvas's "lighter"
      gl.clearColor(0, 0, 0, 0);
      this.data = new Float32Array(16384 * FLOATS);
      this.count = 0;
      this.lost = false;
      this.canvas.addEventListener("webglcontextlost", (e) => {
        e.preventDefault();
        this.lost = true;
        console.warn("ARVEX: the graphics chip dropped the particle layer; drawing them with the 2D canvas from now on");
      });
      this.gl = gl;
    }

    /** Start a frame `width` × `height` canvas pixels. False when the layer can't draw any more. */
    begin(width, height) {
      if (this.lost || this.gl.isContextLost()) return false;
      if (this.canvas.width !== width || this.canvas.height !== height) {
        this.canvas.width = width;
        this.canvas.height = height;
      }
      this.count = 0;
      return true;
    }

    /** One square, centred on (x, y), `size` wide, in canvas pixels; `color` is 0..1 RGB. */
    add(x, y, size, color, alpha) {
      if (alpha <= 0) return;
      if ((this.count + 1) * FLOATS > this.data.length) {
        const bigger = new Float32Array(this.data.length * 2);
        bigger.set(this.data);
        this.data = bigger;
      }
      const d = this.data, o = this.count * FLOATS;
      d[o] = x; d[o + 1] = y; d[o + 2] = size;
      d[o + 3] = color[0]; d[o + 4] = color[1]; d[o + 5] = color[2]; d[o + 6] = alpha > 1 ? 1 : alpha;
      this.count++;
    }

    /** Draw this frame's particles and lay them over `ctx` (its canvas is the same size). */
    drawOnto(ctx) {
      const gl = this.gl;
      gl.viewport(0, 0, this.canvas.width, this.canvas.height);
      gl.clear(gl.COLOR_BUFFER_BIT);
      if (!this.count) return;
      gl.uniform2f(this.uRes, this.canvas.width, this.canvas.height);
      gl.bufferData(gl.ARRAY_BUFFER, this.data.subarray(0, this.count * FLOATS), gl.STREAM_DRAW);
      gl.drawArrays(gl.POINTS, 0, this.count);
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalAlpha = 1;
      ctx.globalCompositeOperation = "lighter";
      ctx.drawImage(this.canvas, 0, 0);
      ctx.restore();
    }
  }

  window.ArvexPoints = ArvexPoints;
})();
