<script setup lang="ts">
import { onActivated, onBeforeUnmount, onDeactivated, onMounted, ref, watch } from 'vue';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import landText from './assets/land.geojson?raw';
import { arcPoints, globePoint } from './globe-math';

const props = defineProps<{
  origin: { latitude: number; longitude: number };
  points: { latitude: number; longitude: number; count: number }[];
}>();
const host = ref<HTMLDivElement>();
const unavailable = ref(false);
let renderer: THREE.WebGLRenderer | undefined;
let scene: THREE.Scene;
let camera: THREE.PerspectiveCamera;
let controls: OrbitControls;
let globe: THREE.Group;
let routes: THREE.Group;
let resize: ResizeObserver;
let frame = 0;
let active = true;
let themeObserver: MutationObserver;
let ocean: THREE.MeshPhongMaterial;
let land: THREE.PointsMaterial;
let atmosphere: THREE.ShaderMaterial;
const particles: { mesh: THREE.Mesh; path: THREE.Vector3[]; offset: number }[] = [];
const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

function themeColor(variable: string) {
  return new THREE.Color(getComputedStyle(host.value!).getPropertyValue(variable).trim());
}
function applyTheme() {
  if (!ocean) return;
  ocean.color.copy(themeColor('--sp-surface-3')).lerp(themeColor('--sp-accent-2'), 0.24);
  ocean.specular.copy(themeColor('--sp-accent'));
  land.color.copy(themeColor('--sp-accent-2'));
  atmosphere.uniforms.tint!.value.copy(themeColor('--sp-accent-2'));
  updateRoutes();
}

function disposeGroup(group: THREE.Group) {
  group.traverse(object => {
    const mesh = object as THREE.Mesh;
    mesh.geometry?.dispose();
    if (Array.isArray(mesh.material)) mesh.material.forEach(m => m.dispose());
    else mesh.material?.dispose();
  });
  group.clear();
}
function updateRoutes() {
  if (!routes) return;
  disposeGroup(routes);
  particles.length = 0;
  const start = globePoint(props.origin.latitude, props.origin.longitude, 1.018);
  const accent = themeColor('--sp-accent');
  const destination = themeColor('--sp-accent-2');
  const pending = themeColor('--sp-status-pending');
  const pin = (position: THREE.Vector3, color: THREE.Color, size: number) => {
    const mesh = new THREE.Mesh(new THREE.SphereGeometry(size, 12, 8), new THREE.MeshBasicMaterial({ color }));
    mesh.position.copy(position); routes.add(mesh); return mesh;
  };
  pin(start, pending, 0.025);
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.04, 0.047, 48),
    new THREE.MeshBasicMaterial({ color: pending, side: THREE.DoubleSide, transparent: true, opacity: 0.8 }));
  ring.position.copy(start); ring.lookAt(start.clone().multiplyScalar(2)); routes.add(ring);
  props.points.slice(0, 150).forEach((point, index) => {
    const end = globePoint(point.latitude, point.longitude, 1.018);
    const path = arcPoints(start, end);
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints(path),
      new THREE.LineBasicMaterial({ color: accent, transparent: true, opacity: 0.65 }));
    routes.add(line);
    pin(end, destination, Math.min(0.022, 0.009 + Math.log1p(point.count) * 0.002));
    particles.push({ mesh: pin(path[0]!, pending, 0.009), path, offset: index / 7 });
  });
}
function animate(time = 0) {
  if (!active || !renderer) return;
  frame = requestAnimationFrame(animate);
  if (document.hidden) return;
  controls.update();
  if (!reduced) particles.forEach(({ mesh, path, offset }) => {
    const t = ((time / 3000 + offset) % 1) * (path.length - 1);
    const index = Math.floor(t);
    mesh.position.copy(path[index]!).lerp(path[Math.min(index + 1, path.length - 1)]!, t - index);
  });
  renderer.render(scene, camera);
}
onMounted(() => {
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setClearColor(0x000000, 0);
    host.value!.append(renderer.domElement);
    scene = new THREE.Scene();
    camera = new THREE.PerspectiveCamera(38, 1, 0.1, 100);
    camera.position.copy(globePoint(26, 110, 4.3));
    controls = new OrbitControls(camera, renderer.domElement);
    controls.enablePan = false; controls.enableDamping = true;
    controls.minDistance = 2.2; controls.maxDistance = 5;
    controls.autoRotate = !reduced; controls.autoRotateSpeed = 0.35;
    globe = new THREE.Group(); routes = new THREE.Group();
    scene.add(globe); globe.add(routes);
    scene.add(new THREE.AmbientLight(0xffffff, 2));
    const light = new THREE.DirectionalLight(0xffffff, 2.4); light.position.set(-2, 4, 5); scene.add(light);
    ocean = new THREE.MeshPhongMaterial({ shininess: 35 });
    globe.add(new THREE.Mesh(new THREE.SphereGeometry(0.998, 80, 64), ocean));
    // 自带 Natural Earth 陆地轮廓采样为点阵，无远程纹理请求。
    const data = JSON.parse(landText);
    const positions: number[] = [];
    function inside(x: number, y: number, ring: number[][]) {
      let hit = false;
      for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
        const a = ring[i]!; const b = ring[j]!;
        if ((a[1]! > y) !== (b[1]! > y) && x < (b[0]! - a[0]!) * (y - a[1]!) / (b[1]! - a[1]!) + a[0]!) hit = !hit;
      }
      return hit;
    }
    for (const feature of data.features) {
      const polygons: number[][][][] = feature.geometry.type === 'Polygon' ? [feature.geometry.coordinates] : feature.geometry.coordinates;
      for (const polygon of polygons) {
        const ring = polygon[0]!;
        const xs = ring.map(p => p[0]!); const ys = ring.map(p => p[1]!);
        const minX = Math.min(...xs); const maxX = Math.max(...xs);
        const minY = Math.min(...ys); const maxY = Math.max(...ys);
        for (let lat = Math.ceil(minY); lat <= maxY; lat += 1) {
          const step = 1 / Math.max(0.2, Math.cos(lat * Math.PI / 180));
          for (let lon = minX; lon <= maxX; lon += step) {
            if (inside(lon, lat, ring) && !polygon.slice(1).some(hole => inside(lon, lat, hole))) {
              positions.push(...globePoint(lat, lon, 1.004).toArray());
            }
          }
        }
      }
    }
    const dots = new THREE.BufferGeometry(); dots.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
    land = new THREE.PointsMaterial({ size: 0.008, sizeAttenuation: true });
    globe.add(new THREE.Points(dots, land));
    const halo = new THREE.Mesh(new THREE.SphereGeometry(1.045, 48, 32),
      atmosphere = new THREE.ShaderMaterial({ transparent: true, side: THREE.BackSide, depthWrite: false,
        uniforms: { tint: { value: new THREE.Color() } },
        vertexShader: 'varying vec3 n; varying vec3 v; void main(){vec4 p=modelViewMatrix*vec4(position,1.);n=normalize(normalMatrix*normal);v=normalize(-p.xyz);gl_Position=projectionMatrix*p;}',
        fragmentShader: 'uniform vec3 tint; varying vec3 n; varying vec3 v; void main(){float a=pow(1.-abs(dot(normalize(n),normalize(v))),3.);gl_FragColor=vec4(tint,a*.3);}' }));
    globe.add(halo);
    applyTheme();
    themeObserver = new MutationObserver(applyTheme);
    themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] });
    resize = new ResizeObserver(() => {
      const { width, height } = host.value!.getBoundingClientRect();
      if (!width || !height) return;
      camera.aspect = width / height; camera.updateProjectionMatrix(); renderer!.setSize(width, height);
    });
    resize.observe(host.value!);
    animate();
  } catch {
    unavailable.value = true;
    cancelAnimationFrame(frame); renderer?.dispose();
  }
});
watch(() => [props.points, props.origin], updateRoutes, { deep: true });
onDeactivated(() => { active = false; cancelAnimationFrame(frame); });
onActivated(() => { if (!active) { active = true; animate(); } });
onBeforeUnmount(() => {
  active = false; cancelAnimationFrame(frame); resize?.disconnect(); controls?.dispose();
  themeObserver?.disconnect();
  if (globe) disposeGroup(globe);
  renderer?.dispose(); renderer?.domElement.remove();
});
</script>

<template>
  <div ref="host" class="globe-canvas" role="img" aria-label="三维地球，金色起点向青色目标 IP 位置发出请求连线">
    <div v-if="unavailable" class="fallback">当前设备不支持 WebGL，请在右侧查看地理请求统计。</div>
  </div>
</template>
<style scoped>
.globe-canvas { width: 100%; height: 100%; min-height: 380px; }
.fallback { display: grid; height: 100%; place-items: center; color: var(--sp-muted); padding: 32px; }
</style>
