<template>
  <div ref="host" :class="['aurexis-robot', { 'is-ready': ready, 'is-hovered': hovered }]" aria-hidden="true">
    <span class="aurexis-robot__halo"></span>
  </div>
</template>

<script setup lang="ts">
/**
 * The Aurexis Unit on its lit glass pedestal — the same figure and stage as the
 * Aurexis site's UnitShowcase. It follows the pointer, glows on hover, waves on
 * click, and turns away while a password or code is being typed (the forms
 * announce that with the `aurexis-password-privacy` window event).
 */
import { onBeforeUnmount, onMounted, ref } from 'vue';
import * as THREE from 'three';
import {
  addStudioLighting,
  createAurexisUnit,
  createPedestal,
  type CursorDirection,
  type UnitGaze,
} from '@/components/stage/aurexisUnit';

const props = withDefaults(defineProps<{ framing?: 'standard' | 'tall' }>(), { framing: 'standard' });

const host = ref<HTMLDivElement | null>(null);
const ready = ref(false);
const hovered = ref(false);

let teardown: (() => void) | null = null;

const supportsWebGL = () => {
  try {
    const canvas = document.createElement('canvas');
    return Boolean(canvas.getContext('webgl2') || canvas.getContext('webgl'));
  } catch {
    return false;
  }
};

onMounted(() => {
  const element = host.value;
  if (!element || !supportsWebGL()) return;

  const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'high-performance' });
  renderer.setClearColor(0x000000, 0);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.08;
  renderer.domElement.style.touchAction = 'pan-y';
  element.appendChild(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 40);
  camera.position.set(0, 0.35, 8.6);
  const releaseLighting = addStudioLighting(scene, renderer);

  const underLight = new THREE.PointLight('#4f82ff', 5, 5);
  underLight.position.set(0, -0.9, 0.8);
  scene.add(underLight);

  const pedestal = createPedestal();
  scene.add(pedestal.object);

  const unit = createAurexisUnit('page');
  const unitGroup = new THREE.Group();
  unitGroup.position.set(0, 1.2, 0);
  unitGroup.add(unit.object);
  scene.add(unitGroup);

  // Invisible hit volume for hover and click.
  const hitGeometry = new THREE.CapsuleGeometry(0.95, 1.1, 4, 12);
  const hitMaterial = new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false, colorWrite: false });
  const hitVolume = new THREE.Mesh(hitGeometry, hitMaterial);
  unitGroup.add(hitVolume);

  const cursor: CursorDirection = { x: 0, y: 0, active: false };
  let gaze: UnitGaze = 'auto';
  let pulseAt = -10;
  let energy = 0;

  const resize = () => {
    const width = Math.max(1, element.clientWidth);
    const height = Math.max(1, element.clientHeight);
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.updateProjectionMatrix();
  };
  resize();
  const resizeObserver = new ResizeObserver(resize);
  resizeObserver.observe(element);

  let visible = true;
  const intersection = new IntersectionObserver(([entry]) => { visible = entry.isIntersecting; }, { rootMargin: '100px 0px' });
  intersection.observe(element);

  const raycaster = new THREE.Raycaster();
  const ndc = new THREE.Vector2();
  const coarse = window.matchMedia('(hover: none), (pointer: coarse)').matches;

  const onPointerMove = (event: PointerEvent) => {
    if (coarse) return;
    const rect = element.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height * 0.42;
    cursor.x = THREE.MathUtils.clamp((event.clientX - cx) / Math.max(220, rect.width * 0.8), -1, 1);
    cursor.y = THREE.MathUtils.clamp((cy - event.clientY) / Math.max(200, rect.height * 0.8), -1, 1);
    cursor.active = true;

    const inside = event.clientX >= rect.left && event.clientX <= rect.right && event.clientY >= rect.top && event.clientY <= rect.bottom;
    if (!inside) {
      hovered.value = false;
      return;
    }
    ndc.set(((event.clientX - rect.left) / rect.width) * 2 - 1, -((event.clientY - rect.top) / rect.height) * 2 + 1);
    raycaster.setFromCamera(ndc, camera);
    hovered.value = raycaster.intersectObject(hitVolume, false).length > 0;
  };

  // Scene time in seconds since mount, and the step since the last frame.
  const startedAt = performance.now();
  let lastFrameAt = startedAt;
  const elapsed = () => (performance.now() - startedAt) / 1000;
  const onClick = () => {
    if (!hovered.value && !coarse) return;
    unit.wave();
    pulseAt = elapsed();
  };

  const onPrivacy = (event: Event) => {
    const mode = (event as CustomEvent<{ mode?: string }>).detail?.mode;
    gaze = mode === 'away' ? 'away' : mode === 'peek' ? 'peek' : mode === 'watch' ? 'watch' : 'auto';
  };

  window.addEventListener('pointermove', onPointerMove, { passive: true });
  element.addEventListener('click', onClick);
  window.addEventListener('aurexis-password-privacy', onPrivacy);

  let frame = 0;
  const render = () => {
    frame = requestAnimationFrame(render);
    const now = performance.now();
    const delta = Math.min((now - lastFrameAt) / 1000, 0.05);
    lastFrameAt = now;
    if (!visible || document.visibilityState !== 'visible') return;
    const t = elapsed();

    const since = t - pulseAt;
    const burst = since >= 0 && since < 1.3 ? 1 - since / 1.3 : 0;
    energy = Math.min(1, (hovered.value ? 0.55 : 0) + burst);

    const intro = reducedMotion ? 1 : 1 - Math.pow(2, -10 * Math.min(1, t / 1.8));
    const gazeActive = gaze !== 'auto';
    const yaw = gaze === 'away' ? -0.12 : gazeActive ? 0.22 : cursor.active && !reducedMotion ? cursor.x * 0.35 : 0;
    unitGroup.position.y = THREE.MathUtils.damp(unitGroup.position.y, 0.18 + (1 - intro) * 0.9 + (hovered.value ? 0.07 : 0), 6, delta);
    unitGroup.rotation.y = THREE.MathUtils.damp(unitGroup.rotation.y, yaw, 4, delta);
    unitGroup.scale.setScalar(0.9 + intro * 0.1);

    underLight.intensity = THREE.MathUtils.damp(underLight.intensity, 5 + energy * 22, 6, delta);
    pedestal.update(energy, delta);
    unit.update(t, delta, { cursor, reducedMotion, paused: false, gaze, interactionActive: hovered.value });

    const camY = props.framing === 'tall' ? 0.15 : 0.35;
    camera.position.y = THREE.MathUtils.damp(camera.position.y, camY + (cursor.active ? cursor.y * 0.25 : 0), 3, delta);
    camera.lookAt(0, -0.25, 0);

    renderer.render(scene, camera);
    if (!ready.value) ready.value = true;
  };
  render();

  teardown = () => {
    cancelAnimationFrame(frame);
    resizeObserver.disconnect();
    intersection.disconnect();
    window.removeEventListener('pointermove', onPointerMove);
    element.removeEventListener('click', onClick);
    window.removeEventListener('aurexis-password-privacy', onPrivacy);
    unit.dispose();
    pedestal.dispose();
    hitGeometry.dispose();
    hitMaterial.dispose();
    releaseLighting();
    renderer.dispose();
    renderer.domElement.remove();
  };
});

onBeforeUnmount(() => {
  teardown?.();
  teardown = null;
});
</script>

<style scoped>
.aurexis-robot {
  position: relative;
  width: 100%;
  height: 100%;
}

.aurexis-robot :deep(canvas) {
  position: relative;
  z-index: 1;
  display: block;
  width: 100% !important;
  height: 100% !important;
  opacity: 0;
  transition: opacity 900ms cubic-bezier(0.16, 1, 0.3, 1);
}

.aurexis-robot.is-ready :deep(canvas) {
  opacity: 1;
}

.aurexis-robot.is-hovered :deep(canvas) {
  cursor: pointer;
}

/* Poster light shown while the GPU warms up, and behind the figure after. */
.aurexis-robot__halo {
  position: absolute;
  inset: 10% 6% 6%;
  border-radius: 50%;
  background: radial-gradient(circle at 50% 62%, rgba(47, 99, 245, 0.38), transparent 62%);
  filter: blur(24px);
  pointer-events: none;
}
</style>
