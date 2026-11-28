/**
 * The Aurexis Unit — the brand's 3D figure, as it appears on aurexis.cc.
 *
 * A framework-free port of the site's react-three-fiber component
 * (AurexisUnit.tsx). Same geometry, materials, proportions and behaviour:
 * pointer tracking that lets go when the pointer rests, idle actions, blinking,
 * a greeting entrance, waving on demand and page-directed gaze (watch / away /
 * peek) for forms. The figure owns no lighting; the stage around it does.
 */
import * as THREE from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';

export type UnitGaze = 'auto' | 'watch' | 'away' | 'peek';
export type UnitIntro = 'home' | 'page';

/** Pointer direction relative to the stage centre, each axis in [-1, 1]. */
export type CursorDirection = { x: number; y: number; active: boolean };

export type UnitFrameInput = {
  cursor: CursorDirection;
  reducedMotion: boolean;
  paused: boolean;
  gaze: UnitGaze;
  interactionActive: boolean;
};

type AnimationState =
  | 'idle'
  | 'trackingPointer'
  | 'hovered'
  | 'listening'
  | 'waving'
  | 'returningToRest';

type IdleAction =
  | 'none'
  | 'glance-left'
  | 'glance-right'
  | 'head-tilt'
  | 'nod'
  | 'soft-wave'
  | 'look-around'
  | 'curious'
  | 'look-up'
  | 'shake'
  | 'double-blink'
  | 'stretch';

const BASE_ROBOT_SCALE = 0.5;
const REFERENCE_FULL_HEIGHT = 5.7;
const HEAD_YAW_LIMIT = THREE.MathUtils.degToRad(40);
const HEAD_PITCH_LIMIT = THREE.MathUtils.degToRad(22);
const HEAD_TRACKING_DAMPING = 6.5;
const IDLE_ACTION_MIN_DELAY = 4.5;
const IDLE_ACTION_MAX_DELAY = 9;
const POINTER_IDLE_RELEASE = 3.2;
const INTRO_DURATION = { home: 4.6, page: 2.8 } as const;
const RETURN_TO_REST_MAX_DURATION = 0.8;
const ARM_REST_EPSILON = 0.002;
const ARM_REST_POSE = Object.freeze({
  shoulderAnchor: Object.freeze({ x: 1.2, y: -1.32, z: 0 }),
  leftShoulder: -0.08,
  leftForearm: 0,
  rightShoulder: 0.08,
  rightForearm: 0,
});

const IDLE_ACTIONS: { action: Exclude<IdleAction, 'none'>; weight: number; duration: number }[] = [
  { action: 'look-around', weight: 3, duration: 2.6 },
  { action: 'curious', weight: 3, duration: 1.9 },
  { action: 'glance-left', weight: 2, duration: 1.6 },
  { action: 'glance-right', weight: 2, duration: 1.6 },
  { action: 'head-tilt', weight: 2, duration: 1.8 },
  { action: 'nod', weight: 2, duration: 1.4 },
  { action: 'look-up', weight: 2, duration: 1.7 },
  { action: 'double-blink', weight: 2, duration: 0.9 },
  { action: 'shake', weight: 1, duration: 1.2 },
  { action: 'stretch', weight: 1, duration: 2.0 },
  { action: 'soft-wave', weight: 1, duration: 1.8 },
];

function pickIdleAction() {
  const total = IDLE_ACTIONS.reduce((sum, item) => sum + item.weight, 0);
  let roll = Math.random() * total;
  for (const item of IDLE_ACTIONS) {
    roll -= item.weight;
    if (roll <= 0) return item;
  }
  return IDLE_ACTIONS[0];
}

/** 0 → 1 → 0 bell over a progress value. */
function bell(progress: number) {
  return Math.sin(THREE.MathUtils.clamp(progress, 0, 1) * Math.PI);
}

function damp(current: number, target: number, speed: number, delta: number) {
  return THREE.MathUtils.lerp(current, target, 1 - Math.exp(-speed * delta));
}

/* Pearl ceramic shell, dark glass visor, ice-blue optics, cobalt details. */
const ROBOT_SILVER = new THREE.Color('#D9E0EC');
const ROBOT_SILVER_HIGHLIGHT = new THREE.Color('#F1F4FA');
const ROBOT_FACE = new THREE.Color('#020409');
const ROBOT_NAVY = new THREE.Color('#132A86');
const ROBOT_WHITE = new THREE.Color('#DDE8FF');

function createMaterials() {
  return {
    shell: new THREE.MeshPhysicalMaterial({
      color: ROBOT_SILVER.clone(),
      metalness: 0.32,
      roughness: 0.26,
      clearcoat: 1,
      clearcoatRoughness: 0.08,
      reflectivity: 0.6,
      sheen: 0.4,
      sheenColor: new THREE.Color('#AFC8FF'),
      sheenRoughness: 0.6,
    }),
    shellSecondary: new THREE.MeshPhysicalMaterial({
      color: ROBOT_SILVER_HIGHLIGHT.clone(),
      metalness: 0.28,
      roughness: 0.2,
      clearcoat: 1,
      clearcoatRoughness: 0.06,
      reflectivity: 0.62,
    }),
    face: new THREE.MeshPhysicalMaterial({
      color: ROBOT_FACE.clone(),
      metalness: 0,
      roughness: 0.18,
      clearcoat: 0.5,
      clearcoatRoughness: 0.12,
      envMapIntensity: 0.9,
      polygonOffset: true,
      polygonOffsetFactor: -1,
      polygonOffsetUnits: -1,
    }),
    darkMetal: new THREE.MeshPhysicalMaterial({
      color: ROBOT_NAVY.clone(),
      metalness: 0.6,
      roughness: 0.3,
      clearcoat: 0.32,
      clearcoatRoughness: 0.19,
    }),
    navyDetail: new THREE.MeshStandardMaterial({
      color: ROBOT_NAVY.clone(),
      emissive: ROBOT_NAVY.clone(),
      emissiveIntensity: 0.015,
      metalness: 0.58,
      roughness: 0.32,
    }),
    eye: new THREE.MeshBasicMaterial({
      color: ROBOT_WHITE.clone(),
      toneMapped: false,
      depthWrite: false,
      depthTest: false,
      side: THREE.DoubleSide,
    }),
    eyeGlow: new THREE.MeshBasicMaterial({
      color: ROBOT_WHITE.clone(),
      transparent: true,
      opacity: 0.13,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      depthTest: false,
      toneMapped: false,
      side: THREE.DoubleSide,
    }),
    seam: new THREE.MeshStandardMaterial({
      color: ROBOT_NAVY.clone(),
      metalness: 0.5,
      roughness: 0.34,
      transparent: true,
      opacity: 0.72,
      depthWrite: false,
    }),
    reflection: new THREE.MeshBasicMaterial({
      color: ROBOT_WHITE.clone(),
      transparent: true,
      opacity: 0.08,
      depthWrite: false,
    }),
    antenna: new THREE.MeshPhysicalMaterial({
      color: ROBOT_SILVER_HIGHLIGHT.clone(),
      metalness: 0.78,
      roughness: 0.24,
      transparent: true,
      opacity: 0.9,
      clearcoat: 0.26,
      clearcoatRoughness: 0.18,
    }),
  };
}

type Materials = ReturnType<typeof createMaterials>;

const PLAIN_VERTEX = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

// The head shell is a unit sphere scaled by HEAD_SCALE; detail sits exactly on it.
const HEAD_SCALE = new THREE.Vector3(1.36, 1.23, 1);

function onHeadSurface(point: THREE.Vector3, lift = 1) {
  const radius = Math.sqrt(
    (point.x / HEAD_SCALE.x) ** 2 + (point.y / HEAD_SCALE.y) ** 2 + (point.z / HEAD_SCALE.z) ** 2,
  );
  return point.clone().multiplyScalar(lift / radius);
}

export type AurexisUnit = {
  object: THREE.Group;
  update: (t: number, delta: number, input: UnitFrameInput) => void;
  wave: () => void;
  dispose: () => void;
};

export function createAurexisUnit(intro: UnitIntro = 'page'): AurexisUnit {
  const materials: Materials = createMaterials();
  const geometries: THREE.BufferGeometry[] = [];
  const extraMaterials: THREE.Material[] = [];

  const geo = <T extends THREE.BufferGeometry>(g: T): T => {
    geometries.push(g);
    return g;
  };

  const mesh = (
    geometry: THREE.BufferGeometry,
    material: THREE.Material,
    opts: { position?: [number, number, number]; scale?: [number, number, number]; rotation?: [number, number, number]; renderOrder?: number } = {},
  ) => {
    const m = new THREE.Mesh(geometry, material);
    if (opts.position) m.position.set(...opts.position);
    if (opts.scale) m.scale.set(...opts.scale);
    if (opts.rotation) m.rotation.set(...opts.rotation);
    if (opts.renderOrder !== undefined) m.renderOrder = opts.renderOrder;
    return m;
  };

  const roundedBox = (
    size: [number, number, number],
    radius: number,
    smoothness: number,
    material: THREE.Material,
    position: [number, number, number],
    rotation?: [number, number, number],
  ) => mesh(geo(new RoundedBoxGeometry(size[0], size[1], size[2], smoothness, radius)), material, { position, rotation });

  /* ---------- Face ---------- */

  const faceShape = new THREE.Shape();
  faceShape.moveTo(-1.04, 0.38);
  faceShape.lineTo(1.04, 0.38);
  faceShape.lineTo(0.86, -0.44);
  faceShape.lineTo(0, -0.68);
  faceShape.lineTo(-0.86, -0.44);
  faceShape.closePath();

  const eyeShape = new THREE.Shape();
  eyeShape.moveTo(-0.34, 0.11);
  eyeShape.quadraticCurveTo(-0.05, 0.2, 0.31, 0.08);
  eyeShape.lineTo(0.2, -0.17);
  eyeShape.quadraticCurveTo(-0.06, -0.22, -0.31, -0.11);
  eyeShape.closePath();
  const eyeGeometry = geo(new THREE.ShapeGeometry(eyeShape, 30));

  const makeEye = (side: -1 | 1) => {
    const group = new THREE.Group();
    group.position.set(side * 0.43, -0.08, 1.075);
    group.scale.set(side === 1 ? -1 : 1, 1, 1);
    group.add(mesh(eyeGeometry, materials.eyeGlow, { scale: [1.12, 1.18, 1], renderOrder: 10 }));
    group.add(mesh(eyeGeometry, materials.eye, { position: [0, 0, 0.012], scale: [0.9, 0.88, 1], renderOrder: 11 }));
    return group;
  };

  const eyes = new THREE.Group();
  eyes.renderOrder = 3;
  eyes.add(makeEye(-1), makeEye(1));

  const facePanel = new THREE.Group();
  facePanel.add(mesh(geo(new THREE.ShapeGeometry(faceShape, 30)), materials.face, { position: [0, -0.04, 1.018], renderOrder: 2 }));
  facePanel.add(eyes);

  /* ---------- Head ---------- */

  const seams = [
    [new THREE.Vector3(0, 1.12, 0.5), new THREE.Vector3(0, 0.83, 0.82), new THREE.Vector3(0, 0.55, 0.94)],
    [new THREE.Vector3(-0.78, 0.96, 0.73), new THREE.Vector3(-0.66, 0.48, 0.95), new THREE.Vector3(-0.77, -0.68, 0.81)],
    [new THREE.Vector3(0.78, 0.96, 0.73), new THREE.Vector3(0.66, 0.48, 0.95), new THREE.Vector3(0.77, -0.68, 0.81)],
  ].map((points) => {
    const guide = new THREE.CatmullRomCurve3(points);
    return new THREE.CatmullRomCurve3(guide.getPoints(24).map((point) => onHeadSurface(point)));
  });

  const headCore = new THREE.Group();
  headCore.add(mesh(geo(new THREE.SphereGeometry(1, 64, 48)), materials.shell, { scale: [1.36, 1.23, 1] }));
  headCore.add(mesh(geo(new THREE.SphereGeometry(1, 56, 40)), materials.shellSecondary, { position: [0, -0.58, 0.03], scale: [1.03, 0.65, 0.87] }));
  seams.forEach((curve) => headCore.add(mesh(geo(new THREE.TubeGeometry(curve, 48, 0.011, 8, false)), materials.seam)));
  const boltGeometry = geo(new THREE.SphereGeometry(1, 18, 14));
  ([-1, 1] as const).forEach((side) => {
    const bolt = mesh(boltGeometry, materials.darkMetal, { scale: [0.045, 0.045, 0.026] });
    bolt.position.copy(onHeadSurface(new THREE.Vector3(side * 0.96, 0.2, 0.91), 0.995));
    headCore.add(bolt);
  });
  headCore.add(facePanel);
  headCore.add(roundedBox([0.66, 0.05, 0.2], 0.025, 6, materials.navyDetail, [0, 1.215, 0.08]));
  headCore.add(mesh(geo(new THREE.SphereGeometry(1, 24, 16)), materials.reflection, { position: [-0.72, 0.82, 0.82], scale: [0.24, 0.08, 0.025], rotation: [0, 0, -0.35] }));

  const antennaBase = geo(new THREE.CylinderGeometry(0.16, 0.16, 0.2, 28));
  const antennaRod = geo(new THREE.CylinderGeometry(0.035, 0.045, 2.5, 20));
  const antennaRing = geo(new THREE.TorusGeometry(0.065, 0.008, 8, 24));
  const makeAntenna = (side: -1 | 1) => {
    const group = new THREE.Group();
    group.position.set(side * 1.39, 0.02, -0.02);
    group.add(mesh(antennaBase, materials.shellSecondary, { rotation: [0, 0, Math.PI / 2] }));
    group.add(mesh(antennaRod, materials.antenna, { position: [side * 0.045, 1.25, 0] }));
    [2.1, 2.25, 2.4].forEach((height, index) => {
      const bead = new THREE.Group();
      bead.position.set(side * 0.045, height, 0);
      bead.add(mesh(geo(new THREE.SphereGeometry(0.055 - index * 0.004, 20, 16)), materials.navyDetail));
      bead.add(mesh(antennaRing, materials.shellSecondary, { position: [0, 0, -0.002], rotation: [Math.PI / 2, 0, 0] }));
      group.add(bead);
    });
    return group;
  };
  const leftAntenna = makeAntenna(-1);
  const rightAntenna = makeAntenna(1);

  const head = new THREE.Group();
  head.position.set(0, 0.84, 0);
  head.add(headCore, leftAntenna, rightAntenna);

  /* ---------- Body ---------- */

  const profile = [
    new THREE.Vector2(0.42, 1.08),
    new THREE.Vector2(0.72, 1.04),
    new THREE.Vector2(0.94, 0.88),
    new THREE.Vector2(1.02, 0.5),
    new THREE.Vector2(0.97, 0.08),
    new THREE.Vector2(0.82, -0.42),
    new THREE.Vector2(0.58, -0.82),
    new THREE.Vector2(0.32, -1.05),
    new THREE.Vector2(0.12, -1.13),
  ];
  // Front arc only: the shell is slightly translucent, so a full loop would
  // show its back half and read as a hoop rather than a line.
  const lowerSeam = new THREE.CatmullRomCurve3(
    Array.from({ length: 41 }, (_, index) => {
      const angle = -0.12 + (index / 40) * (Math.PI + 0.24);
      return new THREE.Vector3(Math.cos(angle) * 0.702, -0.62, Math.sin(angle) * 0.702 * 0.78);
    }),
    false,
  );

  const body = new THREE.Group();
  body.position.set(0, -1.72, 0);
  body.add(mesh(geo(new THREE.LatheGeometry(profile, 64)), materials.shell, { scale: [1, 1, 0.78] }));
  body.add(mesh(geo(new THREE.TubeGeometry(lowerSeam, 96, 0.007, 8, false)), materials.seam));
  body.add(mesh(geo(new THREE.SphereGeometry(1, 24, 18)), materials.reflection, { position: [-0.35, 0.58, 0.72], scale: [0.28, 0.09, 0.035], rotation: [0, 0, -0.28] }));

  /* ---------- Arms ---------- */

  const pivotGeometry = geo(new THREE.SphereGeometry(1, 36, 28));
  const makeArm = (side: -1 | 1) => {
    const rest = side === -1
      ? { shoulder: ARM_REST_POSE.leftShoulder, forearm: ARM_REST_POSE.leftForearm }
      : { shoulder: ARM_REST_POSE.rightShoulder, forearm: ARM_REST_POSE.rightForearm };
    const shoulder = new THREE.Group();
    shoulder.position.set(side * ARM_REST_POSE.shoulderAnchor.x, ARM_REST_POSE.shoulderAnchor.y, ARM_REST_POSE.shoulderAnchor.z);
    shoulder.rotation.set(0, 0, rest.shoulder);
    shoulder.add(mesh(pivotGeometry, materials.darkMetal, { position: [side * -0.015, 0, 0], scale: [0.235, 0.235, 0.225] }));
    shoulder.add(roundedBox([0.44, 0.6, 0.4], 0.19, 8, materials.shell, [side * 0.055, -0.29, 0], [0, 0, side * 0.035]));
    shoulder.add(mesh(geo(new THREE.SphereGeometry(1, 18, 14)), materials.reflection, { position: [side * -0.055, -0.16, 0.19], scale: [0.1, 0.19, 0.025], rotation: [0, 0, side * -0.08] }));

    const forearm = new THREE.Group();
    forearm.position.set(side * 0.07, -0.54, 0);
    forearm.rotation.set(0, 0, rest.forearm);
    forearm.add(mesh(geo(new THREE.TorusGeometry(0.175, 0.022, 10, 36)), materials.darkMetal, { position: [0, -0.02, 0], rotation: [Math.PI / 2, 0, 0] }));
    forearm.add(roundedBox([0.34, 0.43, 0.32], 0.15, 8, materials.shellSecondary, [0, -0.22, 0]));
    forearm.add(mesh(pivotGeometry, materials.shell, { position: [0, -0.47, 0], scale: [0.22, 0.21, 0.22] }));
    shoulder.add(forearm);
    return { shoulder, forearm };
  };
  const leftArm = makeArm(-1);
  const rightArm = makeArm(1);

  /* ---------- Glows ---------- */

  const groundGlowMaterial = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    vertexShader: PLAIN_VERTEX,
    fragmentShader: /* glsl */ `
      varying vec2 vUv;
      void main() {
        vec2 p = (vUv - 0.5) * 2.0;
        float d = length(vec2(p.x, p.y * 2.15));
        float a = (1.0 - smoothstep(0.05, 1.0, d)) * 0.075;
        gl_FragColor = vec4(vec3(0.31, 0.51, 1.0), a);
      }
    `,
  });
  extraMaterials.push(groundGlowMaterial);
  const plane2 = geo(new THREE.PlaneGeometry(2, 2));
  const groundGlow = mesh(plane2, groundGlowMaterial, { position: [0, -2.92, -0.8], scale: [1.55, 0.34, 1] });

  const haloMaterial = new THREE.ShaderMaterial({
    uniforms: { uOpacity: { value: 0 } },
    transparent: true,
    depthTest: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    toneMapped: false,
    vertexShader: PLAIN_VERTEX,
    fragmentShader: /* glsl */ `
      uniform float uOpacity;
      varying vec2 vUv;
      void main() {
        vec2 p = (vUv - 0.5) * 2.0;
        float d = length(vec2(p.x * 0.9, p.y * 0.72));
        float halo = 1.0 - smoothstep(0.12, 1.0, d);
        halo *= halo;
        gl_FragColor = vec4(vec3(0.184, 0.388, 0.961), halo * uOpacity * 0.42);
      }
    `,
  });
  extraMaterials.push(haloMaterial);
  const halo = mesh(plane2, haloMaterial, { position: [0, -0.38, -1.55], scale: [2.35, 2.95, 1], renderOrder: -20 });
  halo.frustumCulled = false;

  /* ---------- Assembly ---------- */

  const fullMeasure = new THREE.Group();
  fullMeasure.add(head, body, leftArm.shoulder, rightArm.shoulder);

  const normalizedModel = new THREE.Group();
  normalizedModel.add(groundGlow, halo, fullMeasure);

  const centering = new THREE.Group();
  centering.add(normalizedModel);

  const root = new THREE.Group();
  root.scale.setScalar(BASE_ROBOT_SCALE);
  root.add(centering);

  // Normalise height and centre on head + body (antennas excluded, so their
  // height never pushes the figure down).
  {
    root.updateWorldMatrix(true, true);
    const fullBox = new THREE.Box3().setFromObject(fullMeasure);
    if (!fullBox.isEmpty()) {
      const size = fullBox.getSize(new THREE.Vector3());
      const normalizedScale = size.y > 0 ? REFERENCE_FULL_HEIGHT / size.y : 1;
      normalizedModel.scale.setScalar(THREE.MathUtils.clamp(normalizedScale, 0.82, 1.06));
      root.updateWorldMatrix(true, true);
      const primary = new THREE.Box3();
      primary.union(new THREE.Box3().setFromObject(headCore));
      primary.union(new THREE.Box3().setFromObject(body));
      const centerLocal = centering.worldToLocal(primary.getCenter(new THREE.Vector3()));
      centering.position.set(-centerLocal.x, -centerLocal.y, 0);
    }
  }

  /* ---------- Behaviour ---------- */

  let nextBlink = 2.7;
  let blinkStart = -1;
  let manualWaveUntil = 0;
  let manualWaveStart = 0;
  let manualWaveSide: -1 | 1 = -1;
  let animationState: AnimationState = 'idle';
  let returnToRestStarted = 0;
  let idleAction: IdleAction = 'none';
  let idleActionEnd = 0;
  let idleActionStart = 0;
  let nextIdleAction = IDLE_ACTION_MIN_DELAY + Math.random() * (IDLE_ACTION_MAX_DELAY - IDLE_ACTION_MIN_DELAY);
  let idleWaveSide: -1 | 1 = 1;
  let introStart: number | null = null;
  let introWaveFired = false;
  const lastPointer = { x: 0, y: 0 };
  let lastPointerMove = -100;
  let lean = 0;

  const wave = () => {
    manualWaveSide = manualWaveSide === -1 ? 1 : -1;
    manualWaveStart = performance.now();
    manualWaveUntil = performance.now() + 1800;
  };

  const update = (t: number, delta: number, input: UnitFrameInput) => {
    const { cursor, reducedMotion, paused, gaze, interactionActive } = input;
    const still = reducedMotion || paused;

    root.position.y = still ? 0 : Math.sin(t * 1.05) * 0.035;
    root.scale.setScalar(damp(root.scale.x || BASE_ROBOT_SCALE, BASE_ROBOT_SCALE, 7, delta));
    root.rotation.z = damp(root.rotation.z, still ? 0 : Math.sin(t * 0.48) * 0.01, 5, delta);
    root.rotation.y = damp(root.rotation.y, still ? 0 : Math.sin(t * 0.34) * 0.006, 4, delta);

    const haloOpacity = haloMaterial.uniforms.uOpacity.value as number;
    const haloTarget = interactionActive && !paused ? 1 : 0;
    haloMaterial.uniforms.uOpacity.value = reducedMotion ? haloTarget : damp(haloOpacity, haloTarget, 9, delta);

    // Entrance.
    if (introStart === null) introStart = t;
    const introElapsed = t - introStart;
    const introActive = !still && introElapsed < INTRO_DURATION[intro];
    const waveAt = intro === 'home' ? 2.75 : 1.25;
    if (introActive && !introWaveFired && introElapsed >= waveAt) {
      introWaveFired = true;
      manualWaveSide = 1;
      manualWaveStart = performance.now();
      manualWaveUntil = performance.now() + 1700;
    }

    // Pointer: follow while it moves, let go once it rests.
    const pointerDelta = Math.abs(cursor.x - lastPointer.x) + Math.abs(cursor.y - lastPointer.y);
    if (cursor.active && pointerDelta > 0.002) lastPointerMove = t;
    lastPointer.x = cursor.x;
    lastPointer.y = cursor.y;

    const gazeActive = gaze !== 'auto' && !still;
    const manualWave = performance.now() < manualWaveUntil;
    const pointerTracking = cursor.active && !still && !gazeActive && !introActive && t - lastPointerMove < POINTER_IDLE_RELEASE;
    const blockingIdleAction = manualWave || interactionActive || introActive || gazeActive || pointerTracking;

    if (!still && !blockingIdleAction) {
      if (idleAction !== 'none' && t >= idleActionEnd) {
        idleAction = 'none';
        nextIdleAction = t + IDLE_ACTION_MIN_DELAY + Math.random() * (IDLE_ACTION_MAX_DELAY - IDLE_ACTION_MIN_DELAY);
      }
      if (idleAction === 'none' && t >= nextIdleAction) {
        const picked = pickIdleAction();
        idleAction = picked.action;
        idleActionStart = t;
        idleActionEnd = t + picked.duration + Math.random() * 0.4;
        if (picked.action === 'double-blink') {
          blinkStart = t;
          nextBlink = t + 0.32;
        }
        if (idleAction === 'soft-wave') idleWaveSide = Math.random() > 0.5 ? 1 : -1;
      }
    } else if (blockingIdleAction) {
      idleAction = 'none';
      nextIdleAction = Math.max(nextIdleAction, t + IDLE_ACTION_MIN_DELAY);
    }

    const idleSoftWave = idleAction === 'soft-wave' && !blockingIdleAction && !still;
    const waving = !still && (manualWave || idleSoftWave);

    let desired: AnimationState = 'idle';
    if (waving) desired = 'waving';
    else if (gazeActive && (gaze === 'away' || gaze === 'peek')) desired = 'hovered';
    else if (interactionActive) desired = 'listening';
    else if (pointerTracking) desired = 'trackingPointer';

    const previous = animationState;
    const previousUsedArms = previous === 'hovered' || previous === 'waving';
    if (previous === 'returningToRest' && !manualWave) {
      animationState = 'returningToRest';
    } else if (previousUsedArms && desired !== 'waving' && desired !== 'hovered') {
      animationState = 'returningToRest';
      returnToRestStarted = t;
    } else {
      animationState = desired;
    }
    const returningToRest = animationState === 'returningToRest';

    // Head.
    let idleYaw = 0;
    let idlePitch = 0;
    let idleRoll = 0;
    if (!blockingIdleAction && !pointerTracking && !returningToRest && !still) {
      const progress = THREE.MathUtils.clamp((t - idleActionStart) / Math.max(idleActionEnd - idleActionStart, 0.001), 0, 1);
      if (idleAction === 'glance-left') idleYaw = -0.26 * bell(progress * 1.15);
      else if (idleAction === 'glance-right') idleYaw = 0.26 * bell(progress * 1.15);
      else if (idleAction === 'head-tilt') { idlePitch = -0.055; idleRoll = Math.sin(t * 1.4) * 0.06; }
      else if (idleAction === 'nod') idlePitch = Math.sin(progress * Math.PI * 2) * 0.1;
      else if (idleAction === 'look-around') { idleYaw = Math.sin(progress * Math.PI * 2) * 0.36; idlePitch = -0.04 * bell(progress); }
      else if (idleAction === 'curious') { const k = bell(progress); idleRoll = 0.15 * k; idleYaw = 0.12 * k; idlePitch = -0.05 * k; }
      else if (idleAction === 'look-up') { idlePitch = -0.2 * bell(progress); idleYaw = 0.06 * Math.sin(progress * Math.PI * 2); }
      else if (idleAction === 'shake') idleYaw = Math.sin(progress * Math.PI * 5) * 0.14 * (1 - progress);
      else if (idleAction === 'stretch') idlePitch = -0.1 * bell(progress);
    }

    let targetYaw = idleYaw;
    let targetPitch = idlePitch;
    let targetRoll = idleRoll;
    if (pointerTracking || interactionActive) {
      targetYaw = THREE.MathUtils.clamp(cursor.x * HEAD_YAW_LIMIT, -HEAD_YAW_LIMIT, HEAD_YAW_LIMIT);
      targetPitch = THREE.MathUtils.clamp(-cursor.y * HEAD_PITCH_LIMIT, -HEAD_PITCH_LIMIT, HEAD_PITCH_LIMIT);
      if (interactionActive) {
        targetPitch += 0.035;
        targetRoll = THREE.MathUtils.clamp(-cursor.x * 0.055, -0.055, 0.055);
      }
    }
    if (introActive && !gazeActive) {
      if (intro === 'home') {
        if (introElapsed < 1.05) { targetPitch = 0.3; targetYaw = 0; }
        else if (introElapsed < 1.45) targetPitch = 0;
        else if (introElapsed < 2.7) { const scan = (introElapsed - 1.45) / 1.25; targetYaw = Math.sin(scan * Math.PI * 2) * 0.34; targetPitch = -0.03; }
        else targetRoll = 0.07 * bell((introElapsed - 2.7) / 1.9);
      } else if (introElapsed < 1.2) {
        const k = bell(introElapsed / 1.2);
        targetRoll = 0.14 * k;
        targetYaw = 0.14 * k;
      } else {
        targetPitch = Math.sin(((introElapsed - 1.2) / 0.7) * Math.PI) * 0.09;
      }
    }
    if (gazeActive) {
      if (gaze === 'watch') { targetYaw = 0.4 + Math.sin(t * 1.6) * 0.03; targetPitch = 0.11; targetRoll = 0.03; }
      else if (gaze === 'away') { targetYaw = -0.32; targetPitch = -0.05; targetRoll = -0.04; }
      else if (gaze === 'peek') { targetYaw = 0.3 + Math.sin(t * 2.2) * 0.02; targetPitch = 0.07; targetRoll = 0.1; }
    }
    if (still) { targetYaw = 0; targetPitch = 0; targetRoll = 0; }

    const headSpeed = gazeActive ? 7.5 : HEAD_TRACKING_DAMPING;
    head.rotation.y = damp(head.rotation.y, targetYaw, headSpeed, delta);
    head.rotation.x = damp(head.rotation.x, targetPitch, headSpeed, delta);
    head.rotation.z = damp(head.rotation.z, targetRoll, 5.2, delta);

    lean = damp(lean, still ? 0 : head.rotation.y * 0.22, 3, delta);
    normalizedModel.rotation.y = lean;

    const breath = still ? 1 : 1 + Math.sin(t * 1.45) * 0.004;
    body.scale.set(damp(body.scale.x, breath, 4, delta), damp(body.scale.y, breath, 4, delta), damp(body.scale.z, breath, 4, delta));

    // Eyes.
    if (!still && t >= nextBlink) {
      blinkStart = t;
      nextBlink = t + 3.1 + Math.random() * 3.9;
    }
    const blinkElapsed = t - blinkStart;
    const blinkActive = !still && blinkStart >= 0 && blinkElapsed < 0.18;
    const blink = blinkActive
      ? blinkElapsed < 0.065
        ? THREE.MathUtils.lerp(1, 0.08, blinkElapsed / 0.065)
        : blinkElapsed < 0.09
          ? 0.08
          : THREE.MathUtils.lerp(0.08, 1, (blinkElapsed - 0.09) / 0.09)
      : 1;
    if (!blinkActive) blinkStart = -1;
    const tracking = pointerTracking || interactionActive;
    const eyeTrackX = tracking ? THREE.MathUtils.clamp(cursor.x * 0.046, -0.046, 0.046) : 0;
    const eyeTrackY = tracking ? THREE.MathUtils.clamp(cursor.y * 0.028, -0.028, 0.028) : 0;
    let eyeOpen = 1;
    if (introActive) {
      eyeOpen = intro === 'home'
        ? introElapsed < 1.05 ? 0.05 : THREE.MathUtils.clamp((introElapsed - 1.05) / 0.3, 0.05, 1)
        : THREE.MathUtils.clamp(introElapsed / 0.45, 0.05, 1);
    }
    if (gazeActive && gaze === 'peek') eyeOpen = Math.min(eyeOpen, 0.42);
    else if (gazeActive && gaze === 'away') eyeOpen = Math.min(eyeOpen, 0.75);
    eyes.scale.y = Math.min(blinkActive ? blink : 1, eyeOpen);
    const gazeEyeX = gazeActive ? (gaze === 'away' ? -0.046 : 0.046) : eyeTrackX;
    eyes.position.x = damp(eyes.position.x, still ? 0 : gazeEyeX, 8, delta);
    eyes.position.y = damp(eyes.position.y, still ? 0 : eyeTrackY, 8, delta);

    // Antennas.
    const sway = still ? 0 : Math.sin(t * 0.72) * 0.008;
    leftAntenna.rotation.z = damp(leftAntenna.rotation.z, sway, 4, delta);
    rightAntenna.rotation.z = damp(rightAntenna.rotation.z, -sway, 4, delta);

    // Arms.
    const armIdleSway = still || returningToRest ? 0 : Math.sin(t * 0.92) * 0.012;
    let leftShoulderTarget = ARM_REST_POSE.leftShoulder - armIdleSway;
    let leftForearmTarget = ARM_REST_POSE.leftForearm - armIdleSway * 0.45;
    let rightShoulderTarget = ARM_REST_POSE.rightShoulder + armIdleSway;
    let rightForearmTarget = ARM_REST_POSE.rightForearm + armIdleSway * 0.45;

    if (waving) {
      const waveSide = manualWave ? manualWaveSide : idleSoftWave ? idleWaveSide : -1;
      const waveElapsed = manualWave ? Math.max(0, (performance.now() - manualWaveStart) / 1000) : Math.max(0, t - idleActionStart);
      const oscillation = Math.sin(waveElapsed * Math.PI * 3.2);
      const shoulderOffset = 1.3 + oscillation * 0.08;
      const forearmOffset = 0.12 + oscillation * 0.28;
      if (waveSide === -1) {
        leftShoulderTarget = ARM_REST_POSE.leftShoulder - shoulderOffset;
        leftForearmTarget = ARM_REST_POSE.leftForearm - forearmOffset;
      } else {
        rightShoulderTarget = ARM_REST_POSE.rightShoulder + shoulderOffset;
        rightForearmTarget = ARM_REST_POSE.rightForearm + forearmOffset;
      }
    } else if (gazeActive && (gaze === 'away' || gaze === 'peek')) {
      // A raised hand shields its eyes; when peeking it lowers a little.
      rightShoulderTarget = ARM_REST_POSE.rightShoulder + (gaze === 'away' ? 1.45 : 1.05);
      rightForearmTarget = ARM_REST_POSE.rightForearm + (gaze === 'away' ? 0.85 : 0.55);
    } else if (idleAction === 'stretch' && !blockingIdleAction && !still) {
      const k = bell((t - idleActionStart) / Math.max(idleActionEnd - idleActionStart, 0.001));
      leftShoulderTarget = ARM_REST_POSE.leftShoulder - 0.75 * k;
      rightShoulderTarget = ARM_REST_POSE.rightShoulder + 0.75 * k;
      leftForearmTarget = ARM_REST_POSE.leftForearm - 0.3 * k;
      rightForearmTarget = ARM_REST_POSE.rightForearm + 0.3 * k;
    }

    leftArm.shoulder.rotation.z = damp(leftArm.shoulder.rotation.z, leftShoulderTarget, 6.2, delta);
    leftArm.forearm.rotation.z = damp(leftArm.forearm.rotation.z, leftForearmTarget, 6.8, delta);
    rightArm.shoulder.rotation.z = damp(rightArm.shoulder.rotation.z, rightShoulderTarget, 6.2, delta);
    rightArm.forearm.rotation.z = damp(rightArm.forearm.rotation.z, rightForearmTarget, 6.8, delta);

    if (returningToRest || still) {
      const atRest =
        Math.abs(leftArm.shoulder.rotation.z - ARM_REST_POSE.leftShoulder) < ARM_REST_EPSILON &&
        Math.abs(leftArm.forearm.rotation.z - ARM_REST_POSE.leftForearm) < ARM_REST_EPSILON &&
        Math.abs(rightArm.shoulder.rotation.z - ARM_REST_POSE.rightShoulder) < ARM_REST_EPSILON &&
        Math.abs(rightArm.forearm.rotation.z - ARM_REST_POSE.rightForearm) < ARM_REST_EPSILON;
      if (atRest || t - returnToRestStarted >= RETURN_TO_REST_MAX_DURATION || still) {
        leftArm.shoulder.rotation.z = ARM_REST_POSE.leftShoulder;
        leftArm.forearm.rotation.z = ARM_REST_POSE.leftForearm;
        rightArm.shoulder.rotation.z = ARM_REST_POSE.rightShoulder;
        rightArm.forearm.rotation.z = ARM_REST_POSE.rightForearm;
        animationState = interactionActive ? 'listening' : pointerTracking ? 'trackingPointer' : 'idle';
      }
    }
  };

  const dispose = () => {
    Object.values(materials).forEach((material) => material.dispose());
    extraMaterials.forEach((material) => material.dispose());
    geometries.forEach((geometry) => geometry.dispose());
  };

  return { object: root, update, wave, dispose };
}

/* ---------- Stage: studio lighting and the lit glass pedestal ---------- */

/**
 * The site's StudioLighting: key, cool rim and a small light-formed
 * environment (rect softboxes and a ring) baked into a PMREM map, which is
 * what gives the pearl shell its studio reflections.
 */
export function addStudioLighting(scene: THREE.Scene, renderer: THREE.WebGLRenderer) {
  scene.add(new THREE.AmbientLight('#c9d6f0', 0.35));
  const key = new THREE.DirectionalLight('#ffffff', 2.4);
  key.position.set(-4, 6, 5);
  const rim = new THREE.DirectionalLight('#7fa6ff', 1.6);
  rim.position.set(5, 2, -4);
  scene.add(key, rim);

  const envScene = new THREE.Scene();
  const formers: THREE.Material[] = [];
  const geometries: THREE.BufferGeometry[] = [];
  const lightformer = (
    form: 'rect' | 'ring',
    intensity: number,
    color: string,
    position: [number, number, number],
    scale: [number, number, number],
    rotation: [number, number, number] = [0, 0, 0],
  ) => {
    const material = new THREE.MeshBasicMaterial({ color: new THREE.Color(color).multiplyScalar(intensity), side: THREE.DoubleSide, toneMapped: false });
    const geometry = form === 'rect' ? new THREE.PlaneGeometry(1, 1) : new THREE.RingGeometry(0.5, 1, 64);
    formers.push(material);
    geometries.push(geometry);
    const m = new THREE.Mesh(geometry, material);
    m.position.set(...position);
    m.scale.set(...scale);
    m.rotation.set(...rotation);
    envScene.add(m);
  };
  lightformer('rect', 2.2, '#ffffff', [0, 5, -2], [10, 3, 1], [Math.PI / 2, 0, 0]);
  lightformer('rect', 1.4, '#afc8ff', [-5, 1, 1], [3, 6, 1], [0, Math.PI / 2, 0]);
  lightformer('rect', 1.8, '#4f82ff', [5, -1, 1], [3, 6, 1], [0, -Math.PI / 2, 0]);
  lightformer('ring', 1, '#d6e4ff', [0, 0, 6], [4, 4, 4]);

  const pmrem = new THREE.PMREMGenerator(renderer);
  const envTarget = pmrem.fromScene(envScene, 0, 0.1, 100);
  scene.environment = envTarget.texture;
  pmrem.dispose();
  formers.forEach((material) => material.dispose());
  geometries.forEach((geometry) => geometry.dispose());

  return () => {
    envTarget.dispose();
    scene.environment = null;
  };
}

/** Lit glass pedestal the unit hovers above; `energy` 0..1 brightens it. */
export function createPedestal() {
  const glass = new THREE.MeshPhysicalMaterial({
    color: new THREE.Color('#aec6ff'),
    transparent: true,
    opacity: 0.42,
    roughness: 0.12,
    metalness: 0.05,
    clearcoat: 1,
    clearcoatRoughness: 0.06,
    envMapIntensity: 1.6,
    depthWrite: false,
  });
  const rim = new THREE.MeshBasicMaterial({
    color: new THREE.Color('#7fa6ff'),
    transparent: true,
    opacity: 0.55,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
    toneMapped: false,
  });
  const glow = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    uniforms: { uEnergy: { value: 0 } },
    vertexShader: PLAIN_VERTEX,
    fragmentShader: /* glsl */ `
      uniform float uEnergy;
      varying vec2 vUv;
      void main() {
        float d = length(vUv - 0.5) * 2.0;
        float a = pow(1.0 - smoothstep(0.0, 1.0, d), 2.2) * (0.28 + uEnergy * 0.5);
        gl_FragColor = vec4(vec3(0.24, 0.42, 1.0), a);
      }
    `,
  });
  const geometries = [
    new THREE.CylinderGeometry(1.25, 1.32, 0.09, 96),
    new THREE.TorusGeometry(1.31, 0.012, 8, 128),
    new THREE.RingGeometry(0.92, 0.935, 96),
    new THREE.PlaneGeometry(5, 5),
  ];

  const group = new THREE.Group();
  group.position.set(0, -1.32, 0);
  group.add(new THREE.Mesh(geometries[0], glass));
  const torus = new THREE.Mesh(geometries[1], rim);
  torus.position.set(0, -0.05, 0);
  torus.rotation.set(Math.PI / 2, 0, 0);
  const ring = new THREE.Mesh(geometries[2], rim);
  ring.position.set(0, 0.047, 0);
  ring.rotation.set(Math.PI / 2, 0, 0);
  const floor = new THREE.Mesh(geometries[3], glow);
  floor.position.set(0, -0.08, 0);
  floor.rotation.set(-Math.PI / 2, 0, 0);
  group.add(torus, ring, floor);

  const update = (energy: number, delta: number) => {
    rim.opacity = THREE.MathUtils.damp(rim.opacity, 0.45 + energy * 0.55, 6, delta);
    glow.uniforms.uEnergy.value = THREE.MathUtils.damp(glow.uniforms.uEnergy.value as number, energy, 6, delta);
  };
  const dispose = () => {
    glass.dispose();
    rim.dispose();
    glow.dispose();
    geometries.forEach((geometry) => geometry.dispose());
  };
  return { object: group, update, dispose };
}
