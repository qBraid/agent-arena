// Arena Live: a broadcast view of an agent arena. Race around the outside (standings), the problem on the infield.
// Data: GET api/state (config, field scenes, events so far) + EventSource api/events (new events), or window.ARENA_EMBED.
import * as THREE from 'three';
import {OrbitControls} from 'three/addons/controls/OrbitControls.js';
import {EffectComposer} from 'three/addons/postprocessing/EffectComposer.js';
import {RenderPass} from 'three/addons/postprocessing/RenderPass.js';
import {UnrealBloomPass} from 'three/addons/postprocessing/UnrealBloomPass.js';
import {OutputPass} from 'three/addons/postprocessing/OutputPass.js';
import {CSS2DRenderer, CSS2DObject} from 'three/addons/renderers/CSS2DRenderer.js';

const $ = id => document.getElementById(id);
const PCOL = [0x3987e5, 0xd95926, 0x199e70, 0xc98500];
const PCSS = ['var(--p0)', 'var(--p1)', 'var(--p2)', 'var(--p3)'];
const RX = 62, RZ = 40, TW = 9;
const fmtX = v => v == null ? '–' : v >= 100 ? Math.round(v) + '×' : v >= 10 ? v.toFixed(1) + '×' : v.toFixed(3) + '×';
const fx2 = (a, b) => { let A = fmtX(a), B = fmtX(b); for (let d = 4; d <= 6 && A === B && a < 100; d++) { A = a.toFixed(d) + '×'; B = b.toFixed(d) + '×'; } return [A, B]; };
const hhmm = ms => { const d = new Date(ms); return `${String(d.getUTCHours()).padStart(2, '0')}:${String(d.getUTCMinutes()).padStart(2, '0')}:${String(d.getUTCSeconds()).padStart(2, '0')}Z`; };
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
const ell = (t, dr = 0) => new THREE.Vector3((RX + dr) * Math.cos(t), 0, (RZ + dr) * Math.sin(t));
let seed = 7; const rnd = () => { seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; };

/* =============================== renderer =============================== */
const canvas = $('gl');
const renderer = new THREE.WebGLRenderer({canvas, antialias: true, preserveDrawingBuffer: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 1.75));
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 0.95;
const LITE = new URLSearchParams(location.search).has('lite');
renderer.shadowMap.enabled = !LITE; if (LITE) renderer.setPixelRatio(1);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(38, 1, 0.3, 1600);
const css2 = new CSS2DRenderer(); css2.domElement.style.cssText = 'position:fixed;inset:0;pointer-events:none;z-index:4';
document.body.appendChild(css2.domElement);
const composer = new EffectComposer(renderer);
composer.addPass(new RenderPass(scene, camera));
const bloom = new UnrealBloomPass(new THREE.Vector2(1, 1), 0.7, 0.5, 0.32); composer.addPass(bloom);
composer.addPass(new OutputPass());
const controls = new OrbitControls(camera, css2.domElement); controls.enabled = false; controls.enableDamping = true;
function resize() { const w = innerWidth, h = innerHeight; renderer.setSize(w, h, false); composer.setSize(w, h); css2.setSize(w, h); camera.aspect = w / h; camera.updateProjectionMatrix(); }
addEventListener('resize', resize); resize();

/* =============================== textures =============================== */
function canvasTex(w, h, draw) { const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); draw(g, w, h); const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace; t.anisotropy = 8; t.userData.c = c; return t; }
const hex = c => '#' + c.toString(16).padStart(6, '0');
function glowTex() { return canvasTex(128, 128, (g) => { const r = g.createRadialGradient(64, 64, 0, 64, 64, 64); r.addColorStop(0, 'rgba(255,255,255,1)'); r.addColorStop(.2, 'rgba(255,240,210,.55)'); r.addColorStop(1, 'rgba(255,240,210,0)'); g.fillStyle = r; g.fillRect(0, 0, 128, 128); }); }

/* =============================== stadium =============================== */
const S = {};                 // static scene handles
function buildStadium() {
  scene.background = new THREE.Color(0x04050a); scene.fog = new THREE.FogExp2(0x04050a, 0.0042);
  scene.add(new THREE.HemisphereLight(0x8090c0, 0x0b0b10, 0.35));
  const moon = new THREE.DirectionalLight(0x9fb3ff, 0.5); moon.position.set(-80, 120, 40); scene.add(moon);
  const ground = new THREE.Mesh(new THREE.CircleGeometry(420, 64), new THREE.MeshStandardMaterial({color: 0x0a0c0f, roughness: .95})); ground.rotation.x = -Math.PI / 2; ground.receiveShadow = true; scene.add(ground);
  const inf = new THREE.Shape(); for (let i = 0; i <= 128; i++) { const p = ell(i / 128 * Math.PI * 2, -TW / 2 - 1.5); i ? inf.lineTo(p.x, p.z) : inf.moveTo(p.x, p.z); }
  const grass = new THREE.Mesh(new THREE.ShapeGeometry(inf, 64), new THREE.MeshStandardMaterial({color: 0x0d2416, roughness: .9})); grass.rotation.x = -Math.PI / 2; grass.position.y = .02; scene.add(grass);
  for (let k = -6; k <= 6; k++) { const s = new THREE.Mesh(new THREE.PlaneGeometry(6, 2 * RZ - 18), new THREE.MeshStandardMaterial({color: k % 2 ? 0x10301c : 0x0c2614, roughness: .9})); s.rotation.x = -Math.PI / 2; s.position.set(k * 9, .03, 0); scene.add(s); }
  const N = 256, pos = [], idx = [];
  for (let i = 0; i <= N; i++) { const t = i / N * Math.PI * 2; const a = ell(t, -TW / 2), b = ell(t, TW / 2); pos.push(a.x, .05, a.z, b.x, .05, b.z); if (i < N) { const k = i * 2; idx.push(k, k + 1, k + 2, k + 1, k + 3, k + 2); } }
  const tg = new THREE.BufferGeometry(); tg.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3)); tg.setIndex(idx); tg.computeVertexNormals();
  scene.add(new THREE.Mesh(tg, new THREE.MeshStandardMaterial({color: 0x15161a, roughness: .55, metalness: .1, side: THREE.DoubleSide})));
  const kerbGeo = new THREE.BoxGeometry(1, .12, .7);
  for (const dr of [-TW / 2, TW / 2]) {
    const pts = []; for (let i = 0; i <= N; i++) pts.push(ell(i / N * Math.PI * 2, dr).setY(.12));
    scene.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), new THREE.LineBasicMaterial({color: 0x9fb3ff})));
    const red = new THREE.InstancedMesh(kerbGeo, new THREE.MeshStandardMaterial({color: 0xd03b3b, emissive: 0x400808}), N / 2), wht = new THREE.InstancedMesh(kerbGeo, new THREE.MeshStandardMaterial({color: 0xeeeeee, emissive: 0x202020}), N / 2);
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), sc = new THREE.Vector3();
    for (let i = 0; i < N; i += 2) { const a = ell(i / N * Math.PI * 2, dr), b = ell((i + 1) / N * Math.PI * 2, dr); const mid = a.clone().add(b).multiplyScalar(.5).setY(.08);
      q.setFromUnitVectors(new THREE.Vector3(1, 0, 0), b.clone().sub(a).normalize()); sc.set(a.distanceTo(b), 1, 1); m.compose(mid, q, sc); ((i / 2) % 2 ? red : wht).setMatrixAt(Math.floor(i / 4), m); }
    scene.add(red, wht);
  }
  const chk = canvasTex(256, 64, g => { for (let i = 0; i < 16; i++) for (let j = 0; j < 4; j++) { g.fillStyle = (i + j) % 2 ? '#eee' : '#111'; g.fillRect(i * 16, j * 16, 16, 16); } });
  const sf = new THREE.Mesh(new THREE.PlaneGeometry(TW, 2.2), new THREE.MeshBasicMaterial({map: chk})); sf.rotation.x = -Math.PI / 2; sf.position.set(0, .07, RZ); scene.add(sf);
  // stands + crowd
  const tiers = 7, seg = 180; const seat = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({color: 0x1b1d24, roughness: .8}), tiers * seg);
  const cp = [], cc = []; let n = 0; const m = new THREE.Matrix4(), q = new THREE.Quaternion(), sc = new THREE.Vector3();
  for (let r = 0; r < tiers; r++) for (let i = 0; i < seg; i++) { const t = i / seg * Math.PI * 2; const p = ell(t, TW / 2 + 14 + r * 3.2); p.y = 1.2 + r * 2.2;
    q.setFromAxisAngle(new THREE.Vector3(0, 1, 0), -t); sc.set(3, 2.2, 3.4); m.compose(p, q, sc); seat.setMatrixAt(n++, m);
    for (let c = 0; c < 4; c++) { const x = ell(t + (rnd() - .5) * .03, TW / 2 + 14 + r * 3.2 + (rnd() - .5) * 2); cp.push(x.x, p.y + 1.4 + rnd() * .6, x.z); const col = new THREE.Color().setHSL(rnd(), .5, .35 + rnd() * .35); if (rnd() < .06) col.set(0xffffff); cc.push(col.r, col.g, col.b); } }
  scene.add(seat);
  const cg = new THREE.BufferGeometry(); cg.setAttribute('position', new THREE.Float32BufferAttribute(cp, 3)); cg.setAttribute('color', new THREE.Float32BufferAttribute(cc, 3));
  S.crowd = new THREE.Points(cg, new THREE.PointsMaterial({size: .55, vertexColors: true, transparent: true, opacity: .85})); scene.add(S.crowd);
  // LED ribbon
  const rimR = TW / 2 + 14 + tiers * 3.2 + 2, rimY = 1.2 + tiers * 2.2 + 3.5;
  const lp = [], luv = [], li = [];
  for (let i = 0; i <= N; i++) { const p = ell(i / N * Math.PI * 2, rimR); lp.push(p.x, rimY, p.z, p.x, rimY + 2.4, p.z); luv.push((1 - i / N) * 6, 0, (1 - i / N) * 6, 1); if (i < N) { const k = i * 2; li.push(k, k + 1, k + 2, k + 1, k + 3, k + 2); } }
  const lg = new THREE.BufferGeometry(); lg.setAttribute('position', new THREE.Float32BufferAttribute(lp, 3)); lg.setAttribute('uv', new THREE.Float32BufferAttribute(luv, 2)); lg.setIndex(li);
  S.ledTex = canvasTex(4096, 64, () => {}); S.ledTex.wrapS = THREE.RepeatWrapping;
  scene.add(new THREE.Mesh(lg, new THREE.MeshBasicMaterial({map: S.ledTex, side: THREE.DoubleSide, toneMapped: false})));
  // floodlights
  const gt = glowTex();
  for (const t of [0.6, 2.55, 3.75, 5.7]) { const p = ell(t, rimR + 6);
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(.5, .8, 46, 8), new THREE.MeshStandardMaterial({color: 0x2a2c33})); pole.position.set(p.x, 23, p.z); scene.add(pole);
    const head = new THREE.Mesh(new THREE.BoxGeometry(9, 4, 1.2), new THREE.MeshBasicMaterial({color: 0xfff6dc})); head.position.set(p.x, 47, p.z); head.lookAt(0, 0, 0); scene.add(head);
    const sl = new THREE.SpotLight(0xfff1d6, 1800, 260, .55, .6, 1.6); sl.position.set(p.x, 47, p.z); sl.target.position.set(0, 0, 0); sl.castShadow = true; sl.shadow.mapSize.set(1024, 1024); scene.add(sl, sl.target);
    const fl = new THREE.Sprite(new THREE.SpriteMaterial({map: gt, color: 0xfff1d6, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false})); fl.scale.set(30, 30, 1); fl.position.set(p.x, 47, p.z); scene.add(fl); }
  // jumbotron
  const jb = new THREE.Group(); jb.add(new THREE.Mesh(new THREE.BoxGeometry(34, 17.5, 1.2), new THREE.MeshStandardMaterial({color: 0x111216, metalness: .5, roughness: .4})));
  S.jumboTex = canvasTex(1024, 512, () => {});
  const scr = new THREE.Mesh(new THREE.PlaneGeometry(32, 16), new THREE.MeshBasicMaterial({map: S.jumboTex, toneMapped: false})); scr.position.z = .62; jb.add(scr);
  const leg = new THREE.Mesh(new THREE.BoxGeometry(1.2, 20, 1.2), new THREE.MeshStandardMaterial({color: 0x2a2c33})); leg.position.y = -18; jb.add(leg);
  jb.position.set(0, 30, -(RZ + TW / 2 + 14 + tiers * 3.2 + 4)); scene.add(jb);
  // pit lane, garages, referee booth
  const pz = RZ - TW / 2 - 5;
  const pit = new THREE.Mesh(new THREE.PlaneGeometry(70, 5), new THREE.MeshStandardMaterial({color: 0x1d1f25, roughness: .6})); pit.rotation.x = -Math.PI / 2; pit.position.set(0, .06, pz); scene.add(pit);
  const pl = new THREE.Line(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-35, .1, pz + 2.6), new THREE.Vector3(35, .1, pz + 2.6)]), new THREE.LineDashedMaterial({color: 0xfab219, dashSize: 1.5, gapSize: 1})); pl.computeLineDistances(); scene.add(pl);
  S.booth = new THREE.Mesh(new THREE.BoxGeometry(10, 5, 6), new THREE.MeshPhysicalMaterial({color: 0x88aaff, roughness: .15, transparent: true, opacity: .35, emissive: 0x1a2a55, emissiveIntensity: .6})); S.booth.position.set(34, 2.6, RZ - TW / 2 - 11); scene.add(S.booth);
  S.beam = new THREE.Mesh(new THREE.BoxGeometry(9, .12, .12), new THREE.MeshBasicMaterial({color: 0x9fd0ff, toneMapped: false})); S.beam.position.set(34, 3.4, RZ - TW / 2 - 7.9); scene.add(S.beam);
  // infield pedestal + light column
  const ped = new THREE.Mesh(new THREE.CylinderGeometry(17, 17.8, .6, 64), new THREE.MeshStandardMaterial({color: 0x101218, metalness: .6, roughness: .35})); ped.position.set(0, .3, -3); scene.add(ped);
  S.pedRing = new THREE.Mesh(new THREE.TorusGeometry(17, .12, 8, 96), new THREE.MeshBasicMaterial({color: 0xfab219, toneMapped: false})); S.pedRing.rotation.x = Math.PI / 2; S.pedRing.position.set(0, .62, -3); scene.add(S.pedRing);
  const col = new THREE.Mesh(new THREE.CylinderGeometry(15.5, 15.5, 26, 64, 1, true), new THREE.MeshBasicMaterial({color: 0x6f8cff, transparent: true, opacity: .045, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide})); col.position.set(0, 13, -3); scene.add(col);
  S.rimR = rimR;
}
function garagePos(i) { return new THREE.Vector3(-21 + i * 14, 0, RZ - TW / 2 - 10); }
function buildGarages(players) {
  players.forEach((p, i) => { const gp = garagePos(i);
    const g = new THREE.Mesh(new THREE.BoxGeometry(9, 4, 5), new THREE.MeshStandardMaterial({color: 0x14161b, emissive: PCOL[i % 4], emissiveIntensity: .18})); g.position.set(gp.x, 2, gp.z); scene.add(g);
    const strip = new THREE.Mesh(new THREE.BoxGeometry(9, .35, .2), new THREE.MeshBasicMaterial({color: PCOL[i % 4], toneMapped: false})); strip.position.set(gp.x, 4.1, gp.z + 2.6); scene.add(strip); });
}

/* =============================== craft =============================== */
function craftMesh(i) {
  const g = new THREE.Group(); const col = PCOL[i % 4];
  const prof = new THREE.Shape(); prof.moveTo(3.4, 0); prof.lineTo(2.2, .42); prof.quadraticCurveTo(.4, 1.15, -1.6, 1.0); prof.lineTo(-2.9, .75); prof.lineTo(-3.0, .05); prof.lineTo(3.4, 0);
  const hull = new THREE.Mesh(new THREE.ExtrudeGeometry(prof, {depth: 1.7, bevelEnabled: true, bevelThickness: .25, bevelSize: .18, bevelSegments: 4, curveSegments: 16}), new THREE.MeshStandardMaterial({color: 0x1b1e26, metalness: .85, roughness: .22}));
  hull.position.z = -.85; hull.castShadow = true; g.add(hull);
  const glass = new THREE.Mesh(new THREE.SphereGeometry(.7, 24, 12, 0, Math.PI * 2, 0, Math.PI / 2), new THREE.MeshPhysicalMaterial({color: 0x0b1226, roughness: .05, clearcoat: 1, emissive: 0x0d1a3a, emissiveIntensity: .6})); glass.scale.set(1.9, .75, .85); glass.position.set(.2, .95, 0); g.add(glass);
  for (const zz of [-1.12, 1.12]) { const st = new THREE.Mesh(new THREE.BoxGeometry(5.2, .12, .06), new THREE.MeshBasicMaterial({color: col, toneMapped: false})); st.position.set(.1, .5, zz); g.add(st); }
  const nose = new THREE.Mesh(new THREE.BoxGeometry(.08, .14, 1.6), new THREE.MeshBasicMaterial({color: col, toneMapped: false})); nose.position.set(3.3, .12, 0); g.add(nose);
  const fin = new THREE.Mesh(new THREE.BoxGeometry(1.1, .9, .08), new THREE.MeshStandardMaterial({color: 0x1b1e26, metalness: .8, roughness: .3, emissive: col, emissiveIntensity: .35})); fin.position.set(-2.3, 1.25, 0); fin.rotation.z = -.35; g.add(fin);
  const engMat = new THREE.MeshBasicMaterial({color: 0xdfefff, toneMapped: false});
  for (const zz of [-.5, .5]) { const e = new THREE.Mesh(new THREE.CircleGeometry(.26, 20), engMat); e.position.set(-3.06, .42, zz); e.rotation.y = -Math.PI / 2; g.add(e); }
  const glow = new THREE.Mesh(new THREE.CircleGeometry(1, 32), new THREE.MeshBasicMaterial({color: col, transparent: true, opacity: .5, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false})); glow.rotation.x = -Math.PI / 2; glow.position.y = -.55; glow.scale.set(3.6, 1.5, 1); g.add(glow);
  g.scale.setScalar(1.35); g.userData.engMat = engMat; g.userData.glow = glow;
  return g;
}
class Craft {
  constructor(p, i) {
    this.p = p; this.i = i; this.mesh = craftMesh(i); scene.add(this.mesh);
    this.light = new THREE.PointLight(PCOL[i % 4], 25, 14, 2); scene.add(this.light);
    this.off = -0.25 * i; this.offT = this.off; this.pit = 0; this.pitT = 0; this.boost = 0; this.lane = (i % 2 ? 1.6 : -1.6);
    // trail
    this.TN = 50; this.hist = [];
    const pos = new Float32Array((this.TN + 1) * 6), col = new Float32Array((this.TN + 1) * 6), idx = [];
    for (let k = 0; k < this.TN; k++) { const j = k * 2; idx.push(j, j + 1, j + 2, j + 1, j + 3, j + 2); }
    this.tg = new THREE.BufferGeometry(); this.tg.setAttribute('position', new THREE.BufferAttribute(pos, 3)); this.tg.setAttribute('color', new THREE.BufferAttribute(col, 3)); this.tg.setIndex(idx);
    this.trail = new THREE.Mesh(this.tg, new THREE.MeshBasicMaterial({vertexColors: true, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, side: THREE.DoubleSide, toneMapped: false})); this.trail.frustumCulled = false; scene.add(this.trail);
    // label
    const d = document.createElement('div'); d.className = 'label'; d.innerHTML = `<span style="color:${PCSS[i % 4]}">●</span> ${esc(p)}<span class="bub"></span>`;
    this.label = new CSS2DObject(d); this.label.position.set(0, 3.2, 0); this.mesh.add(this.label); this.bub = d.querySelector('.bub');
    // pit ring
    this.ring = new THREE.Mesh(new THREE.TorusGeometry(3, .22, 8, 64, 0.001), new THREE.MeshBasicMaterial({color: 0xfab219, toneMapped: false})); const gp = garagePos(i); this.ring.position.set(gp.x, 7, gp.z); this.ring.rotation.z = Math.PI / 2; this.ring.visible = false; scene.add(this.ring);
    this.ringFrac = 0; this.ringFracT = 0; this.ringFail = false;
  }
  setRing(frac, fail) { this.ringFracT = frac; this.ringFail = !!fail; this.ring.material.color.set(fail ? 0xe66767 : 0xfab219); }
  update(dt, theta) {
    this.off += (this.offT - this.off) * Math.min(1, dt * 0.9);
    this.pit += (this.pitT - this.pit) * Math.min(1, dt * 1.6);
    this.boost = Math.max(0, this.boost - dt * 0.5);
    const t = theta + this.off;
    const tp = ell(t, this.lane).setY(1.15), ah = ell(t + .01, this.lane).setY(1.15);
    const gp = garagePos(this.i).setY(1.15).add(new THREE.Vector3(0, 0, 2.5));
    const k = THREE.MathUtils.smoothstep(this.pit, 0, 1);
    const pos = tp.clone().lerp(gp, k);
    this.mesh.position.copy(pos);
    const look = k > .5 ? gp.clone().add(new THREE.Vector3(1, 0, 0)) : ah;
    this.mesh.lookAt(look.x, pos.y, look.z); this.mesh.rotateY(-Math.PI / 2);
    this.mesh.position.y = 1.15 + Math.sin(performance.now() / 300 + this.i) * .06;
    this.light.position.set(pos.x, .6, pos.z); this.light.intensity = 25 + 120 * this.boost;
    this.mesh.userData.glow.material.opacity = .5 + .5 * this.boost;
    // trail history
    this.hist.unshift(pos.clone()); if (this.hist.length > this.TN + 1) this.hist.pop();
    const P = this.tg.attributes.position.array, C = this.tg.attributes.color.array; const c = new THREE.Color(PCOL[this.i % 4]);
    for (let j = 0; j <= this.TN; j++) { const a = this.hist[Math.min(j, this.hist.length - 1)], b = this.hist[Math.min(j + 1, this.hist.length - 1)] || a;
      const dir = a.clone().sub(b); dir.y = 0; const nrm = new THREE.Vector3(-dir.z, 0, dir.x).normalize(); const w = (1.3 + 1.2 * this.boost) * (1 - j / this.TN) * (k < .5 ? 1 : 0);
      P.set([a.x + nrm.x * w, a.y - .2, a.z + nrm.z * w, a.x - nrm.x * w, a.y - .2, a.z - nrm.z * w], j * 6);
      const al = Math.pow(1 - j / this.TN, 1.5) * (0.7 + 1.3 * this.boost); C.set([c.r * al, c.g * al, c.b * al, c.r * al, c.g * al, c.b * al], j * 6); }
    this.tg.attributes.position.needsUpdate = true; this.tg.attributes.color.needsUpdate = true;
    // ring
    this.ringFrac += (this.ringFracT - this.ringFrac) * Math.min(1, dt * 4);
    this.ring.visible = this.pitT > .5 || this.ringFrac > .01;
    if (this.ring.visible) { this.ring.geometry.dispose(); this.ring.geometry = new THREE.TorusGeometry(3, .22, 8, 64, Math.max(.001, Math.PI * 2 * this.ringFrac)); }
  }
}

/* =============================== particles =============================== */
const bursts = [];
function burst(pos, color, n = 80, speed = 9, life = 1.4) {
  const g = new THREE.BufferGeometry(); const P = new Float32Array(n * 3), V = [];
  for (let k = 0; k < n; k++) { P.set([pos.x, pos.y, pos.z], k * 3); const v = new THREE.Vector3(rnd() - .5, rnd() * .9 + .1, rnd() - .5).normalize().multiplyScalar(speed * (.4 + rnd())); V.push(v); }
  g.setAttribute('position', new THREE.BufferAttribute(P, 3));
  const pts = new THREE.Points(g, new THREE.PointsMaterial({color, size: .5, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}));
  scene.add(pts); bursts.push({pts, V, life, t: 0});
}
function tickBursts(dt) { for (let b = bursts.length - 1; b >= 0; b--) { const B = bursts[b]; B.t += dt; const P = B.pts.geometry.attributes.position.array;
  B.V.forEach((v, k) => { v.y -= 9.8 * dt * .6; P[k * 3] += v.x * dt; P[k * 3 + 1] += v.y * dt; P[k * 3 + 2] += v.z * dt; });
  B.pts.geometry.attributes.position.needsUpdate = true; B.pts.material.opacity = Math.max(0, 1 - B.t / B.life);
  if (B.t > B.life) { scene.remove(B.pts); B.pts.geometry.dispose(); B.pts.material.dispose(); bursts.splice(b, 1); } } }

/* =============================== infield board =============================== */
const layouts = {};
function layoutFor(key, spec) {
  if (layouts[key]) return layouts[key];
  const n = spec.n; seed = 99;
  const P = Array.from({length: n}, () => new THREE.Vector3((rnd() - .5) * 20, (rnd() - .5) * 20, (rnd() - .5) * 20));
  const E = spec.edges; const iters = n > 300 ? 160 : 260;
  for (let it = 0; it < iters; it++) { const F = P.map(() => new THREE.Vector3());
    for (let a = 0; a < n; a++) for (let b = a + 1; b < n; b++) { const dx = P[a].x - P[b].x, dy = P[a].y - P[b].y, dz = P[a].z - P[b].z; const L2 = Math.max(dx * dx + dy * dy + dz * dz, .09); const f = 26 / (L2 * Math.sqrt(L2)); F[a].x += dx * f; F[a].y += dy * f; F[a].z += dz * f; F[b].x -= dx * f; F[b].y -= dy * f; F[b].z -= dz * f; }
    for (const [a, b] of E) { const d = P[b].clone().sub(P[a]); const L = d.length(); const f = d.multiplyScalar(.06 * (L - 3.2) / Math.max(L, 1e-3)); F[a].add(f); F[b].sub(f); }
    P.forEach((p, i) => { F[i].add(p.clone().multiplyScalar(-.012)); p.add(F[i].clampLength(0, 1.2)); }); }
  let mx = 0; P.forEach(p => mx = Math.max(mx, Math.hypot(p.x, p.z))); return layouts[key] = {P, mx};
}
let boardGrp = null, boardKey = '';
function showBoard(evKey, player, sol, spec, pi) {
  const key = `${evKey}|${player}|${sol ? sol.length : 0}|${sol ? sol.slice(0, 64).join('') : ''}`;
  if (key === boardKey) return; boardKey = key;
  if (boardGrp) { scene.remove(boardGrp); boardGrp.traverse(o => { o.geometry?.dispose(); o.material?.dispose?.(); }); boardGrp = null; }
  const grp = new THREE.Group(); grp.position.set(0, 9, -3);
  if (!spec || spec.type !== 'graph') { boardGrp = buildSkyline(grp); scene.add(boardGrp); return; }
  const L = layoutFor(evKey, spec); const n = spec.n, plate = 8.5, gap = 6, CX = plate + gap / 2;
  const a = sol && sol.length === n ? sol : null;
  const c = new THREE.Color(pi >= 0 ? PCOL[pi % 4] : 0x888888), cB = c.clone().lerp(new THREE.Color(0xd8dce8), .42).multiplyScalar(.85);
  const side = k => a ? a[k] : 0;
  const pos = L.P.map((p, k) => new THREE.Vector3((p.x / L.mx) * plate * .9 + (a ? (side(k) ? CX : -CX) : 0), .4 + Math.abs(p.y / L.mx) * .5, (p.z / L.mx) * plate * .9));
  const plates = a ? [0, 1] : [2];
  for (const s of plates) { const cx = s === 2 ? 0 : s ? CX : -CX; const col = s ? cB : c;
    const d = new THREE.Mesh(new THREE.CylinderGeometry(plate, plate, .3, 72), new THREE.MeshStandardMaterial({color: 0x0e1016, metalness: .7, roughness: .3, emissive: col, emissiveIntensity: .06})); d.position.set(cx, 0, 0); grp.add(d);
    const r = new THREE.Mesh(new THREE.TorusGeometry(plate, .09, 8, 128), new THREE.MeshBasicMaterial({color: col, toneMapped: false})); r.rotation.x = Math.PI / 2; r.position.set(cx, .17, 0); grp.add(r); }
  const inst = new THREE.InstancedMesh(new THREE.SphereGeometry(.32, 14, 10), new THREE.MeshBasicMaterial({toneMapped: false}), n); const m = new THREE.Matrix4();
  pos.forEach((p, k) => { m.makeTranslation(p.x, p.y, p.z); inst.setMatrixAt(k, m); inst.setColorAt(k, side(k) ? cB : c); }); grp.add(inst);
  const un = [], bp = [], bc = []; const gold = new THREE.Color(0xffc24a), white = new THREE.Color(0xfff3d6); let cut = 0;
  const tb = new THREE.CylinderGeometry(.09, .09, 1, 6, 1, true), tm = new THREE.MeshBasicMaterial({color: c, toneMapped: false});
  const nCut = a ? spec.edges.filter(([x, y]) => side(x) !== side(y)).length : 0, nUn = spec.edges.length - nCut;
  const showEvery = Math.max(1, Math.ceil(nCut / 500)); const tubes = nUn <= 300; let bi = 0;
  for (const [x, y] of spec.edges) {
    if (!a || side(x) === side(y)) { un.push(pos[x].x, pos[x].y, pos[x].z, pos[y].x, pos[y].y, pos[y].z);
      if (a && tubes) { const A = pos[x], B = pos[y]; const e = new THREE.Mesh(tb, tm); e.scale.set(1, A.distanceTo(B), 1); e.position.copy(A.clone().add(B).multiplyScalar(.5)); e.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), B.clone().sub(A).normalize()); grp.add(e); } }
    else { cut++; if ((bi++) % showEvery) continue; const A = pos[x], B = pos[y]; const mid = A.clone().add(B).multiplyScalar(.5); mid.y += 2.2 + Math.abs(A.z - B.z) * .25 + (((A.x * 7.3 + B.z * 3.1) % 1) + 1) % 1 * 2.2;
      const pts = new THREE.QuadraticBezierCurve3(A, mid, B).getPoints(14);
      for (let k = 0; k < pts.length - 1; k++) { bp.push(pts[k].x, pts[k].y, pts[k].z, pts[k + 1].x, pts[k + 1].y, pts[k + 1].z); const t = Math.sin(Math.PI * k / 14); const cc = gold.clone().lerp(white, t * .25); bc.push(cc.r, cc.g, cc.b, cc.r, cc.g, cc.b); } }
  }
  const ug = new THREE.BufferGeometry(); ug.setAttribute('position', new THREE.Float32BufferAttribute(un, 3)); grp.add(new THREE.LineSegments(ug, new THREE.LineBasicMaterial({color: a ? c : 0x555a66, toneMapped: false, transparent: true, opacity: a ? 1 : .6})));
  if (bp.length) { const bg = new THREE.BufferGeometry(); bg.setAttribute('position', new THREE.Float32BufferAttribute(bp, 3)); bg.setAttribute('color', new THREE.Float32BufferAttribute(bc, 3));
    grp.add(new THREE.LineSegments(bg, new THREE.LineBasicMaterial({vertexColors: true, transparent: true, opacity: Math.min(.22, 70 / Math.max(1, bi / showEvery)), blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false}))); }
  grp.scale.setScalar(.62); grp.rotation.set(.18, 0, 0); grp.userData.pop = 0;
  scene.add(grp); boardGrp = grp; boardGrp.userData.cut = cut; boardGrp.userData.shown = showEvery > 1 ? Math.ceil(cut / showEvery) : null;
}
function buildSkyline(grp) {          // fallback field: one tower per event, height = record, colour = holder
  const evs = ST.events.filter(e => !ST.hidden.includes(e.key) || ST.leaders[e.key]); const R = 11;
  evs.forEach((e, k) => { const L = ST.leaders[e.key]; const t = k / evs.length * Math.PI * 2; const h = L ? 2 + 6 * Math.log(1 + Math.max(0, L.score)) : .4;
    const pi = L ? ST.pidx[L.player] : -1; const col = pi >= 0 ? PCOL[pi % 4] : 0x444444;
    const m = new THREE.Mesh(new THREE.BoxGeometry(2.6, h, 2.6), new THREE.MeshStandardMaterial({color: 0x15171d, emissive: col, emissiveIntensity: .55, metalness: .5, roughness: .4}));
    m.position.set(Math.cos(t) * R, h / 2 - 8, Math.sin(t) * R); grp.add(m);
    const d = document.createElement('div'); d.className = 'tower'; d.innerHTML = `${esc(e.key)}<span>${L ? fmtX(L.score) + ' · ' + esc(L.player) : '—'}</span>`;
    const lb = new CSS2DObject(d); lb.position.set(m.position.x, h - 6.5, m.position.z); grp.add(lb); });
  return grp;
}

/* =============================== match state =============================== */
const ST = {players: [], pidx: {}, events: [], hidden: [], scenes: {}, leaders: {}, best: {}, recs: [], invalid: new Set(), seasonKeys: [], focus: null, focusPinned: false, sol: {}};
const crafts = {};
function geomean(xs) { xs = xs.filter(x => x > 0); return xs.length ? Math.exp(xs.reduce((a, x) => a + Math.log(x), 0) / xs.length) : null; }
function recompute() {
  ST.best = {}; ST.leaders = {}; ST.sol = {};
  for (const r of ST.recs) { if (r.status !== 'valid' || ST.invalid.has(r.attempt) || r.score == null) continue;
    const k = r.event + '|' + r.player; if (!ST.best[k] || r.score > ST.best[k].score) { ST.best[k] = r; }
    if (!ST.leaders[r.event] || r.score > ST.leaders[r.event].score) ST.leaders[r.event] = r; }
  for (const k in ST.best) { const r = ST.best[k]; if (r.solution) ST.sol[k] = r.solution; }
}
function rating(p) { const evs = ST.events.filter(e => !ST.hidden.includes(e.key)); return geomean(evs.map(e => (ST.best[e.key + '|' + p] || {}).score || 0.85)); }
function seasonScore() { const ks = ST.seasonKeys; const have = ks.filter(k => ST.leaders[k]); return {v: geomean(have.map(k => ST.leaders[k].score)), n: have.length, of: ks.length}; }

/* =============================== commentary / broadcast =============================== */
let l3T = 0, lastBanner = 0;
function banner(kind, head, sub) { const l = $('l3'); l.className = kind === 'pen' ? 'pen' : kind === 'say' ? 'say' : ''; $('l3k').textContent = {lead: 'NEW RECORD', over: 'OVERTAKE', first: 'FIRST RECORD', pen: 'PENALTY', say: 'STRATEGY', fin: 'FINAL', ann: 'OFFICIALS'}[kind] || kind;
  $('l3h').textContent = head; $('l3s').textContent = sub || ''; l.classList.add('on'); l3T = 3.4; lastBanner = performance.now(); }
function call(kind, t, head, body) { const li = document.createElement('li'); li.className = kind; li.innerHTML = `<div class="t">${hhmm(t)}</div><div class="h">${esc(head)}</div>${body ? `<div class="b">${esc(body)}</div>` : ''}`;
  const f = $('feed'); f.insertBefore(li, f.firstChild); while (f.children.length > 80) f.removeChild(f.lastChild); ledPush(head); }
let ledLines = [];
function ledPush(s) { ledLines.unshift(s); ledLines = ledLines.slice(0, 6); drawLed(); }
function drawLed() { const c = S.ledTex.userData.c, g = c.getContext('2d'); g.fillStyle = '#050505'; g.fillRect(0, 0, c.width, c.height); g.font = '800 40px system-ui'; g.fillStyle = '#fab219';
  const text = (ST.title ? ST.title.toUpperCase() + '  ·  ' : '') + ledLines.join('  ·  ') + '  ·  '; let x = 10; while (x < c.width) { g.fillText(text, x, 46); x += g.measureText(text).width + 60; } S.ledTex.needsUpdate = true; }
function drawJumbo(now) { const c = S.jumboTex.userData.c, g = c.getContext('2d'), w = c.width, h = c.height;
  g.fillStyle = '#07090c'; g.fillRect(0, 0, w, h); const gr = g.createLinearGradient(0, 0, w, 0); gr.addColorStop(0, '#1a1406'); gr.addColorStop(1, '#07090c'); g.fillStyle = gr; g.fillRect(0, 0, w, 92);
  g.fillStyle = '#fab219'; g.font = '900 44px system-ui'; g.fillText((ST.arena || 'ARENA').toUpperCase(), 36, 62); g.fillStyle = ST.mode === 'live' ? '#e66767' : '#a3a29c'; g.font = '800 26px system-ui'; g.fillText(ST.mode === 'live' ? '● LIVE' : '▶ REPLAY', w - 190, 60);
  const ss = seasonScore(); g.font = '600 26px system-ui'; g.fillStyle = '#a3a29c'; g.fillText(`season score ${ss.v ? ss.v.toFixed(3) + '×' : '—'} · ${ss.n}/${ss.of} factors`, 36, 130);
  const rows = ST.players.map(p => ({p, r: rating(p), c: ST.events.filter(e => ST.leaders[e.key] && ST.leaders[e.key].player === p).length})).sort((a, b) => b.c - a.c || b.r - a.r);
  rows.forEach((r, k) => { const y = 190 + k * 76; g.fillStyle = k === 0 ? 'rgba(250,178,25,.14)' : 'rgba(255,255,255,.04)'; g.fillRect(28, y - 48, w - 56, 64); g.fillStyle = hex(PCOL[ST.pidx[r.p] % 4]); g.beginPath(); g.arc(70, y - 16, 16, 0, 7); g.fill();
    g.fillStyle = k === 0 ? '#fab219' : '#f0efec'; g.font = '800 36px system-ui'; g.fillText(`${k + 1}  ${r.p}`, 104, y - 4); g.font = '700 32px ui-monospace,monospace'; g.textAlign = 'right'; g.fillText(`${r.c} 👑  ${r.r ? r.r.toFixed(3) + '×' : '—'}`, w - 60, y - 4); g.textAlign = 'left'; });
  S.jumboTex.needsUpdate = true; }

/* =============================== director camera =============================== */
const cam = {mode: 'director', shot: null, queue: [], pos: new THREE.Vector3(70, 42, 100), tgt: new THREE.Vector3(0, 4, 0), t: 0};
function wideShot(t) { const a = t * 0.05 + 0.9; return {pos: new THREE.Vector3(Math.cos(a) * 92, 44, Math.sin(a) * 74 + 12), tgt: new THREE.Vector3(0, 4, 0)}; }
function shotFor(s, t) {
  if (s.type === 'wide') return wideShot(t);
  if (s.type === 'field') return {pos: new THREE.Vector3(6 + Math.sin(t * .2) * 8, 27, 33), tgt: new THREE.Vector3(0, 7, -3)};
  if (s.type === 'pit') return {pos: new THREE.Vector3(48, 10, RZ + 4), tgt: new THREE.Vector3(-4, 2, RZ - TW / 2 - 8)};
  if (s.type === 'chase') { const c = crafts[s.p]; if (!c) return wideShot(t); const m = c.mesh; const fwd = new THREE.Vector3(1, 0, 0).applyQuaternion(m.quaternion); fwd.y = 0; fwd.normalize();
    return {pos: m.position.clone().sub(fwd.clone().multiplyScalar(22)).add(new THREE.Vector3(0, 9, 0)), tgt: m.position.clone().add(fwd.clone().multiplyScalar(10)).add(new THREE.Vector3(0, 1.5, 0))}; }
  return wideShot(t);
}
function direct(shots) { if (cam.mode !== 'director') return; cam.queue = shots.slice(); cam.shot = null; }
function updateCamera(dt, t) {
  if (cam.mode === 'free') { controls.update(); return; }
  let s;
  if (cam.mode === 'director') { if (!cam.shot || cam.shot.left <= 0) { cam.shot = cam.queue.shift() || {type: 'wide', left: 9}; } cam.shot.left -= dt; s = cam.shot; }
  else s = {type: cam.mode};
  const want = shotFor(s, t); const k = window.__snap ? 1 : s.type === 'chase' ? Math.min(1, dt * 3.2) : Math.min(1, dt * 1.4);
  cam.pos.lerp(want.pos, k); cam.tgt.lerp(want.tgt, k); camera.position.copy(cam.pos); camera.lookAt(cam.tgt);
}
document.querySelectorAll('#cams button').forEach(b => b.onclick = () => { cam.mode = b.dataset.c; document.querySelectorAll('#cams button').forEach(x => x.classList.toggle('on', x === b)); controls.enabled = cam.mode === 'free'; if (cam.mode === 'free') { controls.target.copy(cam.tgt); } cam.shot = null; });

/* =============================== HUD =============================== */
function buildHUD() {
  $('title').textContent = ST.arena; $('subtitle').textContent = ST.title || ''; $('sph').textContent = ST.arena;
  $('badge').className = 'badge' + (ST.mode === 'live' ? '' : ' replay'); $('badge').innerHTML = `<i></i>${ST.mode === 'live' ? 'LIVE' : 'REPLAY'}`;
  $('players').innerHTML = ST.players.map((p, i) => `<div class="glass pc" id="pc-${i}"><div class="row"><div class="av" style="background:${PCSS[i % 4]};color:${PCSS[i % 4]}"><span style="color:#fff">${esc(p.slice(0, 2).toUpperCase())}</span></div><div><div class="nm">${esc(p)}</div><div class="tool">${esc(ST.tools[i] || '')}</div></div><div class="cr"><b id="pcc-${i}">0</b><span>CROWNS</span></div></div>
    <div class="st" id="pcs-${i}"><span class="dot"></span><span class="tx">waiting</span></div><div class="bar"><i id="pcb-${i}" style="background:${PCSS[i % 4]}"></i></div><div class="say" id="pcy-${i}"></div></div>`).join('');
  $('pills').innerHTML = ST.events.map(e => `<button class="pill" data-k="${esc(e.key)}" title="${esc(e.name)}"><i id="pi-${esc(e.key)}"></i>${esc(e.key)} <span id="pv-${esc(e.key)}" style="color:var(--muted)">–</span></button>`).join('');
  document.querySelectorAll('#pills .pill').forEach(b => b.onclick = () => { if (ST.focus === b.dataset.k && ST.focusPinned) { ST.focusPinned = false; } else { ST.focus = b.dataset.k; ST.focusPinned = true; } refreshField(); refreshHUD(); direct([{type: 'field', left: 6}]); });
}
function refreshHUD() {
  const ss = seasonScore(); $('ssv').textContent = ss.v ? ss.v.toFixed(3) + '×' : '–'; $('ssf').textContent = `${ss.n}/${ss.of} factors · ${ST.seasonKeys.join(' ')}`;
  const ratings = ST.players.map(rating); const rmax = Math.max(...ratings.map(r => r || 0), 1.0001), rmin = Math.min(...ratings.map(r => r || 1));
  let top = null, topC = -1;
  ST.players.forEach((p, i) => { const c = ST.events.filter(e => ST.leaders[e.key] && ST.leaders[e.key].player === p).length; const el = $('pcc-' + i); if (+el.textContent < c) { const pc = $('pc-' + i); pc.classList.remove('bump'); void pc.offsetWidth; pc.classList.add('bump'); } el.textContent = c;
    if (c > topC) { topC = c; top = i; } $('pcb-' + i).style.width = ratings[i] ? (20 + 80 * (ratings[i] - rmin) / Math.max(1e-9, rmax - rmin)).toFixed(0) + '%' : '0%'; });
  ST.players.forEach((p, i) => $('pc-' + i).classList.toggle('lead', i === top && topC > 0));
  ST.events.forEach(e => { const L = ST.leaders[e.key]; const d = $('pi-' + e.key); if (d) d.style.background = L ? PCSS[ST.pidx[L.player] % 4] : '#555'; const v = $('pv-' + e.key); if (v) v.textContent = L ? fmtX(L.score) : '–'; });
  document.querySelectorAll('#pills .pill').forEach(b => b.classList.toggle('on', b.dataset.k === ST.focus));
  drawJumbo();
  // track positions from ratings
  const rs = ratings.map(r => r || 0.85); const lo = Math.min(...rs), hi = Math.max(...rs);
  ST.players.forEach((p, i) => { const c = crafts[p]; if (c) c.offT = -1.7 + 1.7 * (hi > lo ? (rs[i] - lo) / (hi - lo) : .5) - .16 * i; });
}
function setStatus(i, cls, text) { const s = $('pcs-' + i); s.className = 'st ' + (cls || ''); s.querySelector('.tx').textContent = text; }
function refreshField() {
  const k = ST.focus; if (!k) { $('field').innerHTML = '<span>Field: waiting for the first record</span>'; return; }
  const spec = ST.scenes[k]; const L = ST.leaders[k]; const who = L ? L.player : null; const sol = who ? (ST.sol[k + '|' + who] || {}).data : null;
  showBoard(k, who, sol && sol.assignment, spec, who ? ST.pidx[who] : -1);
  const ev = ST.events.find(e => e.key === k);
  if (spec && spec.type === 'graph') { const cut = boardGrp && boardGrp.userData.cut; $('field').innerHTML = `<b>Infield · ${esc(k)}</b> <span>${esc(ev ? ev.name : '')}</span><br>${who ? `<span style="color:${PCSS[ST.pidx[who] % 4]}">● ${esc(who)}</span> holds the record at <b>${fmtX(L.score)}</b> · board shows its best cut on <i>${esc(spec.instance)}</i>: ${cut} of ${spec.edges.length} edges bridge the sides${boardGrp && boardGrp.userData.shown ? ` (drawing 1 in ${Math.ceil(cut / boardGrp.userData.shown)})` : ''}` : '<span>no record yet: the bare instance</span>'}`; }
  else $('field').innerHTML = `<b>Infield · skyline</b> <span>one tower per event · height = record · colour = holder</span>`;
}

/* =============================== event engine =============================== */
const anim = {on: false};
function apply(ev, live) {
  const t = Date.parse(ev.t); const pi = ev.player != null ? ST.pidx[ev.player] : -1; const c = ev.player ? crafts[ev.player] : null;
  switch (ev.kind) {
    case 'say': {
      if (pi < 0) break; const y = $('pcy-' + pi); y.textContent = '“' + ev.text + '”'; y.classList.remove('on'); void y.offsetWidth; y.classList.add('on');
      if (c) { for (const q in crafts) { crafts[q].bub.textContent = ''; crafts[q].sayT = 0; } c.bub.textContent = ev.text.length > 70 ? ev.text.slice(0, 68) + '…' : ev.text; c.sayT = 10; }
      call('say', t, `${ev.player} · ${ev.tag || 'strategy'}`, ev.text);
      if (live && performance.now() - lastBanner > 6000) banner('say', `${ev.player}: ${ev.tag || 'strategy'}`, ev.text);
      break; }
    case 'submit': {
      if (c) { c.pitT = 1; c.setRing(0); c.subEvent = ev.event; }
      if (pi >= 0) setStatus(pi, 'pit', `in the pit · ${ev.event} · ${ev.entry.split('/').pop()}`);
      call('pit', t, `${ev.player} submits ${ev.event}`, ev.entry);
      if (live && cam.queue.length === 0) direct([{type: 'pit', left: 3.2}]);
      break; }
    case 'round': {
      if (c) c.setRing(ev.round / ev.of, !ev.ok);
      if (pi >= 0) setStatus(pi, ev.ok ? 'pit' : 'fail', `scoring ${ev.event} · round ${ev.round}/${ev.of}${ev.warmup ? ' (warm-up)' : ''}${ev.ratio ? ' · ' + fmtX(ev.ratio) : ''}`);
      break; }
    case 'record': {
      const prevLeader = ST.leaders[ev.event] ? {...ST.leaders[ev.event]} : null; const prevBest = ST.best[ev.event + '|' + ev.player];
      ST.recs.push(ev); recompute();
      const L = ST.leaders[ev.event]; const isPB = ev.status === 'valid' && (!prevBest || ev.score > prevBest.score);
      if (c) { c.pitT = 0; c.setRing(0); }
      if (ev.status !== 'valid') { if (pi >= 0) setStatus(pi, 'fail', `run failed · ${ev.event}`); call('bad', t, `${ev.player}'s ${ev.event} run fails`, (ev.fails || []).join('; ').slice(0, 160));
        if (c && live) burst(c.mesh.position.clone().setY(3), 0xe66767, 60, 5, 1.6); if (live) banner('pen', `${ev.player} · ${ev.event} run fails`, (ev.fails || [])[0] || ''); break; }
      if (pi >= 0) setStatus(pi, '', `${ev.event} ${fmtX(ev.score)}${isPB ? ' · personal best' : ''}`);
      const tookLead = L && L.attempt === ev.attempt;
      if (tookLead) {
        if (!ST.focusPinned) ST.focus = ev.event;
        if (!prevLeader) { call('lead', t, `First record · ${ev.event}: ${ev.player}`, `${fmtX(ev.score)} against the bar`); if (live) banner('first', `${ev.player} sets the first ${ev.event} record`, `${fmtX(ev.score)} vs the bar`); }
        else if (prevLeader.player !== ev.player) { const g = (ev.score / prevLeader.score - 1) * 100; const [A, B] = fx2(ev.score, prevLeader.score); call('lead', t, `${ev.player} passes ${prevLeader.player} · ${ev.event}`, `${A} beats ${B} (+${g < .1 ? g.toFixed(3) : g.toFixed(2)} %)`); if (live) banner('over', `${ev.player} passes ${prevLeader.player} on ${ev.event}`, `${A} beats ${B} by ${g < .1 ? g.toFixed(3) : g.toFixed(2)} %`); }
        else { const [A, B] = fx2(ev.score, prevLeader.score); call('lead', t, `${ev.player} extends ${ev.event}`, `${B} → ${A}`); if (live) banner('lead', `${ev.player} · ${ev.event} · ${A}`, `improves its own record from ${B}`); }
        if (c && live) { c.boost = 1; burst(c.mesh.position.clone().setY(2.5), PCOL[pi % 4], 120, 11); burst(c.mesh.position.clone().setY(2.5), 0xfab219, 60, 8); crowdFlash = 1; }
        if (live) direct([{type: 'chase', p: ev.player, left: 3.6}, {type: 'field', left: 5.5}]);
      } else { call('pit', t, `${ev.player} · ${ev.event} ${fmtX(ev.score)}`, isPB ? 'a personal best, short of the record' : 'no improvement'); if (c && live && isPB) c.boost = .5; }
      refreshField(); refreshHUD(); break; }
    case 'rejected': call('bad', t, `Submission rejected${ev.player ? ' · ' + ev.player : ''}`, ev.why); break;
    case 'ruling': {
      if (ev.status === 'invalid') ST.invalid.add(ev.attempt); else ST.invalid.delete(ev.attempt); recompute();
      call('bad', t, `Ruling · attempt ${ev.attempt} ${ev.status}`, ev.why); if (live) banner('pen', `Ruling: ${ev.status}`, ev.why); refreshField(); refreshHUD(); break; }
    case 'announce': call('pit', t, 'Officials', ev.text); if (live) banner('ann', 'Officials', ev.text); break;
    case 'season_open': call('pit', t, 'Season opens', ev.text || ''); break;
  }
  ST.clock = t;
}

/* =============================== replay transport =============================== */
const RP = {on: false, evs: [], i: 0, t0: 0, t1: 0, now: 0, speed: 1, playing: false, rate: 1};
function setupReplay(evs) {
  RP.on = true; RP.evs = evs; RP.t0 = Date.parse(evs[0].t) - 3000; RP.t1 = Date.parse(evs[evs.length - 1].t) + 4000; RP.now = RP.t0; RP.i = 0;
  // compress: target ~3 min at 1x regardless of season length, quiet gaps shortened
  RP.rate = Math.max(1, (RP.t1 - RP.t0) / 180000);
  $('tp').style.display = 'flex';
  const ticks = $('ticks'); ticks.innerHTML = '';
  evs.forEach(e => { if (e.kind === 'record' || e.kind === 'ruling') { const d = document.createElement('div'); d.className = 'tick'; d.style.left = ((Date.parse(e.t) - RP.t0) / (RP.t1 - RP.t0) * 100) + '%'; d.style.background = e.kind === 'ruling' || e.status !== 'valid' ? 'var(--crit)' : 'var(--gold)'; ticks.appendChild(d); } });
  const sc = $('scrub'); let drag = false;
  const go = e => { const r = sc.getBoundingClientRect(); seekReplay(RP.t0 + Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (RP.t1 - RP.t0)); };
  sc.onmousedown = e => { drag = true; go(e); }; addEventListener('mousemove', e => drag && go(e)); addEventListener('mouseup', () => drag = false);
  $('play').onclick = () => { RP.playing = !RP.playing; playIcon(); if (RP.now >= RP.t1) seekReplay(RP.t0); };
  document.querySelectorAll('#sp button').forEach(b => b.onclick = () => { RP.speed = +b.dataset.v; document.querySelectorAll('#sp button').forEach(x => x.classList.toggle('on', x === b)); });
  playIcon();
}
function playIcon() { $('play').innerHTML = RP.playing ? '<svg viewBox="0 0 18 18"><rect x="3" y="2" width="4" height="14" rx="1" fill="currentColor"/><rect x="11" y="2" width="4" height="14" rx="1" fill="currentColor"/></svg>' : '<svg viewBox="0 0 18 18"><path d="M4 2 L16 9 L4 16 Z" fill="currentColor"/></svg>'; }
function resetMatch() { ST.recs = []; ST.invalid = new Set(); recompute(); $('feed').innerHTML = ''; ledLines = []; ST.players.forEach((p, i) => { setStatus(i, '', 'waiting'); $('pcy-' + i).classList.remove('on'); const c = crafts[p]; c.pitT = 0; c.pit = 0; c.setRing(0); c.bub.textContent = ''; }); if (!ST.focusPinned) ST.focus = null; boardKey = ''; }
function seekReplay(t) { if (t < RP.now) { resetMatch(); RP.i = 0; } RP.now = t; while (RP.i < RP.evs.length && Date.parse(RP.evs[RP.i].t) <= RP.now) apply(RP.evs[RP.i++], false); refreshField(); refreshHUD(); }
function tickReplay(dt) {
  if (!RP.playing) return; let step = dt * 1000 * RP.rate * RP.speed;
  const nx = RP.i < RP.evs.length ? Date.parse(RP.evs[RP.i].t) : RP.t1; if (nx - RP.now > 25000 * RP.rate) step = Math.max(step, (nx - RP.now) - 1500 * RP.rate); // skip quiet stretches
  RP.now = Math.min(RP.t1, RP.now + step);
  while (RP.i < RP.evs.length && Date.parse(RP.evs[RP.i].t) <= RP.now) apply(RP.evs[RP.i++], true);
  if (RP.now >= RP.t1) { RP.playing = false; playIcon(); finale(); }
  const f = (RP.now - RP.t0) / (RP.t1 - RP.t0) * 100; $('prog').style.width = f + '%'; $('knob').style.left = f + '%';
  $('tpm').textContent = `${RP.i}/${RP.evs.length} events`;
}
function finale() { const ss = seasonScore(); const rows = ST.players.map(p => [p, ST.events.filter(e => ST.leaders[e.key] && ST.leaders[e.key].player === p).length]).sort((a, b) => b[1] - a[1]);
  banner('fin', `${rows[0][0]} wins the most crowns (${rows[0][1]})`, `season score ${ss.v ? ss.v.toFixed(3) + '×' : '—'} · ` + rows.map(r => `${r[0]} ${r[1]}`).join(' · ')); l3T = 9; direct([{type: 'wide', left: 30}]); }

/* =============================== main loop =============================== */
let crowdFlash = 0, last = performance.now(), theta = 0;
function frame(now) {
  const dt = Math.min(.05, (now - last) / 1000); last = now; const t = now / 1000;
  if (RP.on) tickReplay(dt);
  theta += dt * 0.13;
  for (const p in crafts) { const c = crafts[p]; c.update(dt, theta); if (c.sayT > 0) { c.sayT -= dt; if (c.sayT <= 0) c.bub.textContent = ''; } }
  tickBursts(dt);
  if (boardGrp) { boardGrp.rotation.y += dt * 0.12; }
  S.beam.material.color.setHSL(.58, .8, .6 + .3 * Math.sin(t * 6));
  crowdFlash = Math.max(0, crowdFlash - dt * .6); S.crowd.material.size = .55 + crowdFlash * .5; S.crowd.material.opacity = .85 + crowdFlash * .15;
  S.ledTex.offset.x = (t * .02) % 1;
  if (l3T > 0) { l3T -= dt; if (l3T <= 0) $('l3').classList.remove('on'); }
  const d = new Date(RP.on ? RP.now : Date.now()); $('clk').textContent = hhmm(d.getTime()); $('clkd').textContent = d.toUTCString().slice(0, 16);
  updateCamera(dt, t);
  composer.render(); css2.render(scene, camera);
  requestAnimationFrame(frame);
}

/* =============================== boot =============================== */
async function boot() {
  let st = window.ARENA_EMBED;
  if (!st) { const r = await fetch('api/state'); st = await r.json(); }
  const replay = new URLSearchParams(location.search).has('replay') || st.mode === 'replay';
  ST.mode = replay ? 'replay' : 'live'; ST.arena = st.arena; ST.title = st.title; ST.players = st.players.map(p => p.name); ST.tools = st.players.map(p => p.tool + (p.model ? ' · ' + p.model : ''));
  ST.players.forEach((p, i) => ST.pidx[p] = i); ST.events = st.events; ST.hidden = st.hidden || []; ST.scenes = st.scenes || {}; ST.seasonKeys = st.season_score || [];
  buildStadium(); buildGarages(ST.players); ST.players.forEach((p, i) => crafts[p] = new Craft(p, i));
  buildHUD(); drawLed();
  // precompute layouts (the heavy part) before the curtain rises
  $('spp').textContent = 'Laying out the problem boards…'; await new Promise(r => setTimeout(r, 30));
  for (const e of ST.events) { const sp = ST.scenes[e.key]; if (sp && sp.type === 'graph') layoutFor(e.key, sp); }
  const hist = st.history || [];
  if (replay) { setupReplay(hist.length ? hist : [{t: new Date().toISOString(), kind: 'announce', text: 'no events yet'}]); }
  else { $('tp').style.display = 'none'; hist.forEach(e => apply(e, false));
    const es = new EventSource(`api/events?from=${hist.length}`); es.onmessage = m => { try { apply(JSON.parse(m.data), true); } catch (err) { console.error(err); } }; }
  refreshField(); refreshHUD();
  $('spp').textContent = ST.mode === 'live' ? 'The match is live.' : `${hist.length} events recorded.`; $('go').style.display = 'inline-block';
  const start = () => { $('splash').classList.add('off'); if (RP.on) { RP.playing = true; playIcon(); } };
  $('go').onclick = start; if (new URLSearchParams(location.search).has('autostart')) start();
  requestAnimationFrame(frame);
}
addEventListener('keydown', e => { if (e.code === 'Space' && RP.on) { e.preventDefault(); $('play').click(); } });
window.__arena = {ST, RP, seekReplay, direct, cam, apply, refreshHUD, refreshField};
boot().catch(e => { $('spp').textContent = 'Could not load the match: ' + e; console.error(e); });
