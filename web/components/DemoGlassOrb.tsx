"use client";

import { useEffect, useRef, type RefObject } from "react";
import type { OrbMode } from "./demo-voice-state";
import styles from "./live-demo.module.css";

const vertex = `
attribute vec2 point;
void main() { gl_Position = vec4(point, 0., 1.); }
`;

// Analytic sphere with a refracted studio environment and a thin dispersive rim.
const fragment = `
precision mediump float;
uniform vec2 size;
uniform vec4 optical;
uniform vec3 signal;
uniform float phase;
uniform vec2 interaction;

vec2 glassRay(vec3 normal, float ior) {
  vec3 ray = refract(vec3(0.,0.,-1.), normal, 1./ior);
  vec3 exitNormal = normal - 2.*dot(normal,ray)*ray;
  vec3 exitRay = refract(ray, -exitNormal, ior);
  return exitRay.xy / max(.49, abs(exitRay.z));
}

float studioFold(vec2 ray, float turn) {
  return ray.y + .21*sin(ray.x*4.4 + turn) + .13*cos(ray.x*6. - ray.y*3. - turn);
}

void main() {
  vec2 p = (2. * gl_FragCoord.xy - size) / min(size.x, size.y);
  // Compress along the contact axis and let the surrounding glass spread.
  p /= vec2(1. + .012*interaction.x + .024*interaction.y,
            1. - .008*interaction.x - .028*interaction.y);
  float r = length(p);
  float angle = atan(p.y, p.x + .00001);
  float wave = sin(21.*r + signal.z*4. - phase*optical.w + .95*sin(angle*3.));
  float voice = smoothstep(0., .7, signal.x);
  float edge = .78 + voice*(.058*sin(angle*4. + phase*2.) + .019*wave)
    + signal.y*.020*sin(angle*7. - phase*2.1);
  float mask = 1. - smoothstep(edge-.006, edge+.004, r);
  vec2 xy = p / edge;
  vec3 n = normalize(vec3(xy, sqrt(max(.003, 1.-dot(xy,xy)))));
  float contact = exp(-9.*dot(xy,xy))*interaction.y;
  vec3 surface = normalize(n + voice*.15*wave*vec3(n.xy, .1)
    + vec3(-xy*contact*.14, 0.));
  vec3 reflected = reflect(vec3(0.,0.,-1.), surface);
  float t = phase*.37;
  vec2 drift = .089*vec2(sin(t), cos(t*.86));
  vec2 q = glassRay(surface, 1.495) + drift;
  vec3 dispersed = vec3(
    studioFold(glassRay(surface, 1.465)+drift, t),
    studioFold(q, t),
    studioFold(glassRay(surface, 1.533)+drift, t)
  );
  vec3 ribbon = exp(-21.*abs(dispersed-.11));
  float darkFold = exp(-15.*abs(studioFold(q, t)+.21));
  float glint = exp(-94.*abs(reflected.y-.73+.10*reflected.x*reflected.x))
    * (1.-smoothstep(-.62,-.08,reflected.x));
  float rearGlint = exp(-69.*abs(reflected.y+.66-.16*reflected.x*reflected.x))
    * smoothstep(.0,.67,reflected.x);
  float softbox = pow(max(0., dot(reflected, normalize(vec3(-.58,.74,.35)))), 19.);
  float prism = pow(1.-clamp(n.z,0.,1.), 2.35);
  vec3 color = mix(vec3(.94,.94,.97), vec3(.47,.42,.61), .65*darkFold+.28*prism);
  color = mix(color, vec3(.52,.81,.86), .39*ribbon);
  color += vec3(.16,.16,.21)*softbox + vec3(.33)*glint + vec3(.09,.15,.20)*rearGlint;
  color += .30*prism*(.61+.39*cos(angle*2.3 + t*.24 + vec3(0.,2.,4.)));
  color = mix(color, vec3(.49,.76,.80), optical.y*(.12+.23*ribbon.g));
  color = mix(color, vec3(.77,.57,.61), optical.z*.25);
  color += (.08*signal.y+.065*voice)*wave;
  float rim = exp(-219.*abs(r-edge+.004));
  float innerRim = exp(-100.*abs(r-edge+.026))*(.55+.45*sin(angle-1.1));
  color = mix(color, vec3(.99,1.,1.), rim*.9);
  color = mix(color, vec3(.63,.69,.83), innerRim*.29);
  float opacity = .18 + .51*prism + .28*rim + .28*glint + .2*rearGlint
    + .22*darkFold + .21*softbox + .16*ribbon.g + .12*voice;
  gl_FragColor = vec4(color, mask*min(.97,opacity));
}
`;

const settings: Record<OrbMode, [number, number, number, number]> = {
  loading: [1, 0, 0, 0],
  speaking: [0.45, 0, 0, 3.2],
  idle: [0.43, 0, 0, 0],
  listening: [0.35, 1, 0, -2.6],
  processing: [0.7, 0.25, 0, 0],
  completed: [0, 0, 0, 0],
  error: [0, 0, 1, 0],
};

function compile(gl: WebGLRenderingContext, type: number, source: string) {
  const shader = gl.createShader(type);
  if (!shader) return null;
  gl.shaderSource(shader, source);
  gl.compileShader(shader);
  if (gl.getShaderParameter(shader, gl.COMPILE_STATUS)) return shader;
  gl.deleteShader(shader);
  return null;
}

export default function DemoGlassOrb({ mode, active, analyser }: {
  mode: OrbMode;
  active: boolean;
  analyser: RefObject<AnalyserNode | null>;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const current = useRef({ mode, active });
  const wake = useRef<(() => void) | null>(null);
  useEffect(() => {
    current.current = { mode, active };
    wake.current?.();
  }, [mode, active]);

  useEffect(() => {
    const el = canvas.current;
    const gl = el?.getContext("webgl", { alpha: true, premultipliedAlpha: false, antialias: false });
    if (!el || !gl) return;
    const vs = compile(gl, gl.VERTEX_SHADER, vertex);
    const fs = compile(gl, gl.FRAGMENT_SHADER, fragment);
    const program = gl.createProgram();
    const buffer = gl.createBuffer();
    const release = () => {
      gl.deleteBuffer(buffer);
      gl.deleteProgram(program);
      gl.deleteShader(vs);
      gl.deleteShader(fs);
    };
    if (!vs || !fs || !program || !buffer) return release;
    gl.attachShader(program, vs);
    gl.attachShader(program, fs);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return release;
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1,-1, 3,-1, -1,3]), gl.STATIC_DRAW);
    const point = gl.getAttribLocation(program, "point");
    gl.enableVertexAttribArray(point);
    gl.vertexAttribPointer(point, 2, gl.FLOAT, false, 0, 0);
    const uniforms = Object.fromEntries(["size", "optical", "signal", "phase", "interaction"].map((name) => [name, gl.getUniformLocation(program, name)]));
    const surface = el.parentElement?.parentElement;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const optical = new Float32Array(4);
    const wave = new Uint8Array(512);
    const bins = new Uint8Array(256);
    let frame = 0;
    let phase = 0;
    let last = 0;
    let amplitude = 0;
    let bass = 0;
    let brightness = 0;
    let lost = false;
    let hover = 0;
    let pressure = 0;
    const resize = () => {
      const scale = Math.min(window.devicePixelRatio || 1, 1.5);
      el.width = Math.max(1, Math.round(el.clientWidth * scale));
      el.height = Math.max(1, Math.round(el.clientHeight * scale));
      gl.viewport(0, 0, el.width, el.height);
      gl.uniform2f(uniforms.size, el.width, el.height);
    };
    const observer = new ResizeObserver(resize);
    observer.observe(el);
    resize();
    const onLost = () => {
      lost = true;
      delete el.dataset.rendered;
      delete el.dataset.level;
      cancelAnimationFrame(frame);
    };
    el.addEventListener("webglcontextlost", onLost);
    const draw = (now: number) => {
      frame = 0;
      if (lost || !current.current.active || document.hidden) {
        last = 0;
        return;
      }
      const dt = last ? Math.min((now-last)/1000, .05) : 0;
      last = now;
      const target = settings[current.current.mode];
      target.forEach((value, i) => { optical[i] += (value-optical[i])*(1-Math.exp(-dt*7)); });
      const input = ["speaking", "listening"].includes(current.current.mode) ? analyser.current : null;
      let rms = 0, low = 0, high = 0;
      if (input) {
        input.getByteTimeDomainData(wave);
        input.getByteFrequencyData(bins);
        rms = Math.sqrt(wave.reduce((sum, sample) => sum + ((sample-128)/128)**2, 0) / wave.length);
        for (let bin = 1; bin <= 30; bin++) {
          if (bin <= 5) low += bins[bin] / (255*5);
          else high += bins[bin] / (255*25);
        }
      }
      const smoothing = 1-Math.exp(-dt*(rms > amplitude ? 14 : 7));
      amplitude += (Math.min(1, rms*3)-amplitude)*smoothing;
      bass += (low-bass)*smoothing;
      brightness += (high-brightness)*smoothing;
      if (!reduced.matches) phase += dt * (optical[0]+amplitude*1.7);
      const hovered = !reduced.matches && surface?.matches(":has(button:hover)");
      const pressed = !reduced.matches && surface?.matches(":has(button:active)");
      hover += (Number(Boolean(hovered))-hover)*(1-Math.exp(-dt*10));
      pressure += (Number(Boolean(pressed))-pressure)*(1-Math.exp(-dt*17));
      gl.uniform2f(uniforms.interaction, hover, pressure);
      gl.uniform1f(uniforms.phase, phase);
      gl.uniform4fv(uniforms.optical, optical);
      gl.uniform3f(uniforms.signal, reduced.matches ? 0 : amplitude, reduced.matches ? 0 : bass, brightness);
      gl.drawArrays(gl.TRIANGLES, 0, 3);
      el.dataset.rendered = "true";
      el.dataset.level = amplitude.toFixed(3);
      frame = requestAnimationFrame(draw);
    };
    const resume = () => {
      if (!frame && current.current.active && !document.hidden && !lost) frame = requestAnimationFrame(draw);
    };
    const onVisibility = () => { last = 0; resume(); };
    wake.current = resume;
    document.addEventListener("visibilitychange", onVisibility);
    resume();
    return () => {
      wake.current = null;
      cancelAnimationFrame(frame);
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
      el.removeEventListener("webglcontextlost", onLost);
      delete el.dataset.rendered;
      release();
    };
  }, [analyser]);

  return (
    <div className={styles.orb} data-voice-orb={mode} aria-hidden="true">
      <div className={styles.orbFallback} />
      <canvas ref={canvas} />
    </div>
  );
}
