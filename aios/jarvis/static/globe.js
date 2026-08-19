/**
 * Three.js Holographic 3D Particle Globe
 * Iron Man J.A.R.V.I.S. style holographic projection
 *
 * Features:
 * - Interactive drag rotation with momentum
 * - Particle trails that react to desktop mouse position
 * - Touch support for mobile
 * - Visual feedback on interaction
 * - Smooth auto-rotation when idle
 *
 * Loaded as an ES module. Exposes window.initThreeGlobe() and
 * window.cleanupThreeGlobe() for app.js integration.
 */

import * as THREE from 'three';

let scene, camera, renderer;
let particles, lines, ring, ring2, glowSprite;
let trailPoints = null;
let animationId;
let container;

// ─── Rotational state ─────────────────────────────────────────
let rotation = { x: 0, y: 0 };
let velocity = { x: 0, y: 0 };
const FRICTION = 0.92;
const MIN_VELOCITY = 0.0003;
const AUTO_ROTATE_SPEED_X = 0.08;
const AUTO_ROTATE_SPEED_Y = 0.15;
const AUTO_ROTATE_SPEED_RING = 0.03;

// ─── Drag state ───────────────────────────────────────────────
let isDragging = false;
let dragStart = { x: 0, y: 0 };
let dragRotStart = { x: 0, y: 0 };
let lastDragPos = { x: 0, y: 0 };
let dragTimestamps = [];
let interactionBrightness = 0;
const BRIGHTNESS_RISE = 0.08;
const BRIGHTNESS_DECAY = 0.92;

// ─── Trail system ──────────────────────────────────────────────
const TRAIL_LENGTH = 8;
let trailPositions = null;
let trailColorsArr = null;
let trailGeometry = null;
let trailMaterial = null;
let basePositions = null;
let desktopProximity = 0; // 0-1, smooth

// ─── Generate a circular glow texture ──────────────────────────
function createGlowTexture() {
  const size = 64;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');

  const gradient = ctx.createRadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size / 2);
  gradient.addColorStop(0, 'rgba(0, 240, 255, 1)');
  gradient.addColorStop(0.2, 'rgba(0, 200, 255, 0.8)');
  gradient.addColorStop(0.5, 'rgba(0, 150, 255, 0.3)');
  gradient.addColorStop(1, 'rgba(0, 100, 255, 0)');

  ctx.fillStyle = gradient;
  ctx.fillRect(0, 0, size, size);

  const texture = new THREE.CanvasTexture(canvas);
  texture.needsUpdate = true;
  return texture;
}

// ─── Create the central glow sprite ─────────────────────────────
function createGlowSprite() {
  const texture = createGlowTexture();
  const material = new THREE.SpriteMaterial({
    map: texture,
    blending: THREE.AdditiveBlending,
    transparent: true,
    opacity: 0.4,
    depthWrite: false,
  });
  const sprite = new THREE.Sprite(material);
  sprite.scale.set(8, 8, 1);
  sprite.position.set(0, 0, 0);
  return sprite;
}

// ─── Compute velocity from recent drag history ──────────────────
function computeDragVelocity() {
  const now = performance.now();
  while (dragTimestamps.length > 0 && now - dragTimestamps[0].t > 120) {
    dragTimestamps.shift();
  }
  if (dragTimestamps.length < 2) return { x: 0, y: 0 };

  const first = dragTimestamps[0];
  const last = dragTimestamps[dragTimestamps.length - 1];
  const dt = (last.t - first.t) / 1000;
  if (dt <= 0) return { x: 0, y: 0 };

  return {
    x: (last.x - first.x) / dt,
    y: (last.y - first.y) / dt,
  };
}

// ─── Read desktop mouse state from the particle system ──────────
function readDesktopMouse() {
  const dm = window._desktopParticleMouse;
  if (!dm || !dm.active) {
    desktopProximity *= 0.94; // Decay when mouse is off-screen or inactive
    return null;
  }

  // Compute distance from mouse to globe center (globe is top-right)
  const globeRect = container?.getBoundingClientRect();
  if (!globeRect) return null;

  const globeCX = globeRect.left + globeRect.width / 2;
  const globeCY = globeRect.top + globeRect.height / 2;
  const mouseX = dm.x * window.innerWidth;
  const mouseY = dm.y * window.innerHeight;
  const dist = Math.sqrt((mouseX - globeCX) ** 2 + (mouseY - globeCY) ** 2);

  // Proximity: 1 at center of globe, 0 beyond 600px
  const rawProx = Math.max(0, 1 - dist / 600);
  desktopProximity += (rawProx - desktopProximity) * 0.08;

  // Return the direction from globe center to mouse (normalized)
  if (dist < 1) return { dx: 0, dy: 0, proximity: desktopProximity };
  return {
    dx: (mouseX - globeCX) / dist,
    dy: (mouseY - globeCY) / dist,
    proximity: desktopProximity,
  };
}

// ─── Normalize angle ──────────────────────────────────────────
function normalizeAngle(a) {
  while (a > Math.PI) a -= Math.PI * 2;
  while (a < -Math.PI) a += Math.PI * 2;
  return a;
}

// ─── Drag handlers ─────────────────────────────────────────────
function onDragStart(clientX, clientY) {
  isDragging = true;
  dragStart.x = clientX;
  dragStart.y = clientY;
  dragRotStart.x = rotation.x;
  dragRotStart.y = rotation.y;
  lastDragPos.x = clientX;
  lastDragPos.y = clientY;
  dragTimestamps = [{ x: 0, y: 0, t: performance.now() }];
  velocity.x = 0;
  velocity.y = 0;
}

function onDragMove(clientX, clientY) {
  if (!isDragging) return;
  const dx = clientX - dragStart.x;
  const dy = clientY - dragStart.y;
  rotation.x = normalizeAngle(dragRotStart.x + dy * 0.008);
  rotation.y = normalizeAngle(dragRotStart.y + dx * 0.008);

  const now = performance.now();
  const lastTime = dragTimestamps.length > 0 ? dragTimestamps[dragTimestamps.length - 1].t : 0;
  if (now - lastTime > 12) {
    dragTimestamps.push({ x: clientX, y: clientY, t: now });
    if (dragTimestamps.length > 20) dragTimestamps.shift();
  }
  lastDragPos.x = clientX;
  lastDragPos.y = clientY;
  interactionBrightness = Math.min(1, interactionBrightness + BRIGHTNESS_RISE);
}

function onDragEnd() {
  if (!isDragging) return;
  isDragging = false;
  const v = computeDragVelocity();
  velocity.x = v.y * 0.002;
  velocity.y = v.x * 0.002;
  const maxV = 0.08;
  velocity.x = Math.max(-maxV, Math.min(maxV, velocity.x));
  velocity.y = Math.max(-maxV, Math.min(maxV, velocity.y));
}

// ─── Mouse handlers ─────────────────────────────────────────────
function onMouseDown(e) {
  e.preventDefault();
  onDragStart(e.clientX, e.clientY);
}

function onMouseMove(e) {
  if (isDragging) onDragMove(e.clientX, e.clientY);
}

function onMouseUp() { onDragEnd(); }

// ─── Touch handlers ─────────────────────────────────────────────
function onTouchStart(e) {
  const touch = e.touches[0];
  if (!touch) return;
  e.preventDefault();
  onDragStart(touch.clientX, touch.clientY);
}

function onTouchMove(e) {
  if (!isDragging) return;
  e.preventDefault();
  const touch = e.touches[0];
  if (!touch) return;
  onDragMove(touch.clientX, touch.clientY);
}

function onTouchEnd() { onDragEnd(); }

// ─── Init ───────────────────────────────────────────────────────
export function initThreeGlobe(elementId = 'hologram-globe') {
  container = document.getElementById(elementId);
  if (!container) {
    console.warn('Three.js globe: container not found');
    return;
  }

  // ─── Scene ────────────────────────────────────────────────
  scene = new THREE.Scene();

  const aspect = container.clientWidth / container.clientHeight || 1;
  camera = new THREE.PerspectiveCamera(45, aspect, 0.1, 1000);
  camera.position.set(0, 0.5, 5);
  camera.lookAt(0, 0, 0);

  renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true });
  renderer.setSize(container.clientWidth, container.clientHeight);
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
  renderer.setClearColor(0x000000, 0);
  container.appendChild(renderer.domElement);

  // ─── Particles ──────────────────────────────────────────
  const PARTICLE_COUNT = 800;
  const positions = new Float32Array(PARTICLE_COUNT * 3);
  const colors = new Float32Array(PARTICLE_COUNT * 3);
  const radius = 2.2;

  // Save base positions for trail computation
  basePositions = new Float32Array(PARTICLE_COUNT * 3);

  for (let i = 0; i < PARTICLE_COUNT; i++) {
    const theta = Math.random() * Math.PI * 2;
    const phi = Math.acos(2 * Math.random() - 1);
    const r = radius + (Math.random() - 0.5) * 0.3;

    const x = r * Math.sin(phi) * Math.cos(theta);
    const y = r * Math.cos(phi);
    const z = r * Math.sin(phi) * Math.sin(theta);

    positions[i * 3]     = x;
    positions[i * 3 + 1] = y;
    positions[i * 3 + 2] = z;

    basePositions[i * 3]     = x;
    basePositions[i * 3 + 1] = y;
    basePositions[i * 3 + 2] = z;

    const brightness = 0.5 + Math.random() * 0.5;
    colors[i * 3]     = 0.3 * brightness;
    colors[i * 3 + 1] = 0.8 * brightness;
    colors[i * 3 + 2] = 1.0 * brightness;
  }

  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 3));

  const glowTexture = createGlowTexture();
  const material = new THREE.PointsMaterial({
    size: 0.15,
    map: glowTexture,
    blending: THREE.AdditiveBlending,
    transparent: true,
    opacity: 0.85,
    depthWrite: false,
    vertexColors: true,
    sizeAttenuation: true,
  });

  particles = new THREE.Points(geometry, material);
  scene.add(particles);

  // ─── Particle Trails ─────────────────────────────────────
  const TRAIL_PARTICLE_COUNT = PARTICLE_COUNT * TRAIL_LENGTH;
  trailPositions = new Float32Array(TRAIL_PARTICLE_COUNT * 3);
  trailColorsArr = new Float32Array(TRAIL_PARTICLE_COUNT * 3);
  const trailSizesArr = new Float32Array(TRAIL_PARTICLE_COUNT);

  // Initialize: trail points start at the particle's base position
  // with fading color (older = dimmer)
  for (let i = 0; i < PARTICLE_COUNT; i++) {
    const bx = basePositions[i * 3];
    const by = basePositions[i * 3 + 1];
    const bz = basePositions[i * 3 + 2];

    for (let t = 0; t < TRAIL_LENGTH; t++) {
      const idx = (i * TRAIL_LENGTH + t) * 3;
      trailPositions[idx]     = bx;
      trailPositions[idx + 1] = by;
      trailPositions[idx + 2] = bz;

      // Fade from bright (newest, t = TRAIL_LENGTH-1) to dim (oldest, t = 0)
      const fade = (t + 1) / TRAIL_LENGTH;
      trailColorsArr[idx]     = 0.3 * fade * 0.6;
      trailColorsArr[idx + 1] = 0.8 * fade * 0.6;
      trailColorsArr[idx + 2] = 1.0 * fade * 0.6;

      trailSizesArr[i * TRAIL_LENGTH + t] = 0.02 + 0.05 * fade;
    }
  }

  trailGeometry = new THREE.BufferGeometry();
  trailGeometry.setAttribute('position', new THREE.BufferAttribute(trailPositions, 3));
  trailGeometry.setAttribute('color', new THREE.BufferAttribute(trailColorsArr, 3));

  trailMaterial = new THREE.PointsMaterial({
    size: 0.07,
    map: glowTexture,
    blending: THREE.AdditiveBlending,
    transparent: true,
    opacity: 0.0, // Hidden initially, fades in with mouse proximity
    depthWrite: false,
    vertexColors: true,
    sizeAttenuation: true,
  });

  trailPoints = new THREE.Points(trailGeometry, trailMaterial);
  scene.add(trailPoints);

  // ─── Connection Lines ────────────────────────────────────
  const connectionPairs = [];
  const pos = geometry.attributes.position.array;
  const CONNECT_DIST = 0.8;
  const CONNECT_DIST_SQ = CONNECT_DIST * CONNECT_DIST;

  for (let i = 0; i < PARTICLE_COUNT; i++) {
    for (let j = i + 1; j < PARTICLE_COUNT; j++) {
      const dx = pos[i * 3]     - pos[j * 3];
      const dy = pos[i * 3 + 1] - pos[j * 3 + 1];
      const dz = pos[i * 3 + 2] - pos[j * 3 + 2];
      const distSq = dx * dx + dy * dy + dz * dz;

      if (distSq < CONNECT_DIST_SQ) {
        connectionPairs.push(pos[i * 3], pos[i * 3 + 1], pos[i * 3 + 2]);
        connectionPairs.push(pos[j * 3], pos[j * 3 + 1], pos[j * 3 + 2]);
      }
    }
  }

  const lineGeo = new THREE.BufferGeometry();
  lineGeo.setAttribute('position', new THREE.Float32BufferAttribute(connectionPairs, 3));

  const lineMat = new THREE.LineBasicMaterial({
    color: 0x00f0ff,
    transparent: true,
    opacity: 0.08,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });

  lines = new THREE.LineSegments(lineGeo, lineMat);
  scene.add(lines);

  // ─── Holographic rings ────────────────────────────────────
  const ringGeo = new THREE.RingGeometry(1.9, 2.1, 64);
  const ringMat = new THREE.MeshBasicMaterial({
    color: 0x00f0ff,
    transparent: true,
    opacity: 0.08,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  ring = new THREE.Mesh(ringGeo, ringMat);
  ring.rotation.x = Math.PI / 1.8;
  ring.position.y = -0.2;
  scene.add(ring);

  const ringGeo2 = new THREE.RingGeometry(1.6, 1.7, 48);
  const ringMat2 = new THREE.MeshBasicMaterial({
    color: 0x0088ff,
    transparent: true,
    opacity: 0.05,
    side: THREE.DoubleSide,
    blending: THREE.AdditiveBlending,
    depthWrite: false,
  });
  ring2 = new THREE.Mesh(ringGeo2, ringMat2);
  ring2.rotation.x = Math.PI / 2.5;
  ring2.position.y = -0.1;
  scene.add(ring2);

  // ─── Central glow sprite ───────────────────────────────────
  glowSprite = createGlowSprite();
  scene.add(glowSprite);

  // ─── Scene fog ────────────────────────────────────────────
  scene.fog = new THREE.FogExp2(0x06060d, 0.08);

  // ─── Event handlers ───────────────────────────────────────
  container.addEventListener('mousedown', onMouseDown);
  window.addEventListener('mousemove', onMouseMove);
  window.addEventListener('mouseup', onMouseUp);

  container.addEventListener('touchstart', onTouchStart, { passive: false });
  window.addEventListener('touchmove', onTouchMove, { passive: false });
  window.addEventListener('touchend', onTouchEnd);

  const preventContextMenu = (e) => e.preventDefault();
  container.addEventListener('contextmenu', preventContextMenu);

  const onResize = () => {
    if (!container) return;
    const w = container.clientWidth;
    const h = container.clientHeight;
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderer.setSize(w, h);
  };
  window.addEventListener('resize', onResize);

  // ─── Animate ───────────────────────────────────────────────
  const clock = new THREE.Clock();

  function animate() {
    animationId = requestAnimationFrame(animate);

    const elapsed = clock.getElapsedTime();

    // ─── Apply momentum ───────────────────────────────────
    if (!isDragging) {
      if (Math.abs(velocity.x) > MIN_VELOCITY || Math.abs(velocity.y) > MIN_VELOCITY) {
        rotation.x = normalizeAngle(rotation.x + velocity.x);
        rotation.y = normalizeAngle(rotation.y + velocity.y);
        velocity.x *= FRICTION;
        velocity.y *= FRICTION;
      } else {
        velocity.x = 0;
        velocity.y = 0;
        rotation.y += AUTO_ROTATE_SPEED_Y * 0.005;
        rotation.x += AUTO_ROTATE_SPEED_X * 0.003;
      }
    }

    // ─── Apply rotation to objects ──────────────────────────
    particles.rotation.x = rotation.x;
    particles.rotation.y = rotation.y;
    lines.rotation.x = rotation.x;
    lines.rotation.y = rotation.y;
    trailPoints.rotation.x = rotation.x;
    trailPoints.rotation.y = rotation.y;

    // Rings rotate independently
    ring.rotation.z = elapsed * AUTO_ROTATE_SPEED_RING;
    ring2.rotation.z = -elapsed * AUTO_ROTATE_SPEED_RING * 0.7;
    ring2.rotation.y = elapsed * AUTO_ROTATE_SPEED_RING * 0.2;

    // ─── Update particle trails ─────────────────────────────
    // Read desktop mouse state for trail reactivity
    const mouseData = readDesktopMouse();

    // Update trail positions in local space (shift old, write new)
    const posAttr = trailPoints.geometry.attributes.position;
    const tPosArr = posAttr.array;
    const colAttr = trailPoints.geometry.attributes.color;
    const tColArr = colAttr.array;

    for (let i = 0; i < PARTICLE_COUNT; i++) {
      const bx = basePositions[i * 3];
      const by = basePositions[i * 3 + 1];
      const bz = basePositions[i * 3 + 2];

      // Add subtle per-particle wobble for organic trail movement
      const wobble = Math.sin(elapsed * 0.5 + i * 0.1) * 0.015;
      const wobble2 = Math.cos(elapsed * 0.3 + i * 0.13) * 0.01;

      // Mouse-directed offset: if mouse is near globe, particles are pulled slightly
      let mousePullX = 0, mousePullY = 0, mousePullZ = 0;
      if (mouseData && mouseData.proximity > 0.05) {
        // Project desktop mouse direction onto 3D space near the particle
        const pullStrength = mouseData.proximity * 0.12;
        // Convert 2D screen direction to approximate 3D direction
        // Use particle's position to determine which axes to pull
        const nx = bx / radius;
        const ny = by / radius;
        const nz = bz / radius;
        // The pull is strongest on the axes aligned with the screen plane
        mousePullX = mouseData.dx * pullStrength * (0.5 + Math.abs(nz) * 0.5);
        mousePullY = -mouseData.dy * pullStrength * (0.5 + Math.abs(nx) * 0.5);
        mousePullZ = mouseData.dx * pullStrength * nx * 0.3;
      }

      // Current particle position = base + wobble + mouse pull
      const cx = bx + wobble + mousePullX;
      const cy = by + wobble2 + mousePullY;
      const cz = bz + Math.sin(elapsed * 0.4 + i * 0.07) * 0.01 + mousePullZ;

      // Shift trail positions back (oldest first, newest last)
      for (let t = 0; t < TRAIL_LENGTH - 1; t++) {
        const src = (i * TRAIL_LENGTH + t + 1) * 3;
        const dst = (i * TRAIL_LENGTH + t) * 3;
        tPosArr[dst]     = tPosArr[src];
        tPosArr[dst + 1] = tPosArr[src + 1];
        tPosArr[dst + 2] = tPosArr[src + 2];
      }

      // Write new position at the end (newest slot)
      const newIdx = (i * TRAIL_LENGTH + TRAIL_LENGTH - 1) * 3;
      tPosArr[newIdx]     = cx;
      tPosArr[newIdx + 1] = cy;
      tPosArr[newIdx + 2] = cz;

      // Update trail colors (graduated fade + mouse proximity boost)
      for (let t = 0; t < TRAIL_LENGTH; t++) {
        const baseFade = (t + 1) / TRAIL_LENGTH;
        // Mouse proximity boosts the brightness of all trail segments
        const boost = mouseData ? mouseData.proximity * 0.5 : 0;
        const fade = Math.min(1, baseFade + boost * (1 - baseFade));
        const ci = (i * TRAIL_LENGTH + t) * 3;
        tColArr[ci]     = 0.3 * fade * 0.7;
        tColArr[ci + 1] = 0.8 * fade * 0.7;
        tColArr[ci + 2] = 1.0 * fade * 0.7;
      }
    }

    posAttr.needsUpdate = true;
    colAttr.needsUpdate = true;

    // ─── Desktop mouse proximity effect on trail opacity ────
    const trailBase = mouseData ? mouseData.proximity * 0.5 : 0;
    trailMaterial.opacity = Math.max(0, trailBase);

    // ─── Interaction brightness feedback ────────────────────
    interactionBrightness *= BRIGHTNESS_DECAY;

    // Glow sprite pulses and brightens on interaction + desktop mouse
    const glowBase = 0.3 + Math.sin(elapsed * 0.5) * 0.1;
    const glowMouse = mouseData ? mouseData.proximity * 0.25 : 0;
    glowSprite.material.opacity = Math.min(0.9, glowBase + interactionBrightness * 0.4 + glowMouse);

    // Line opacity
    const lineBase = 0.06 + Math.sin(elapsed * 0.3) * 0.03;
    const lineMouse = mouseData ? mouseData.proximity * 0.15 : 0;
    lineMat.opacity = Math.min(0.35, lineBase + interactionBrightness * 0.2 + lineMouse);

    // Particle size
    const sizeBase = 0.12 + Math.sin(elapsed * 0.5) * 0.04;
    const sizeMouse = mouseData ? mouseData.proximity * 0.08 : 0;
    particles.material.size = sizeBase + interactionBrightness * 0.12 + sizeMouse;

    // Ring opacity
    const ringMouse = mouseData ? mouseData.proximity * 0.08 : 0;
    ringMat.opacity = Math.min(0.3, 0.08 + interactionBrightness * 0.2 + ringMouse);
    ringMat2.opacity = Math.min(0.2, 0.05 + interactionBrightness * 0.12 + ringMouse * 0.6);

    renderer.render(scene, camera);
  }

  animate();

  // ─── Store cleanup ──────────────────────────────────────────
  window.__threeGlobeCleanup = () => {
    if (animationId) cancelAnimationFrame(animationId);
    window.removeEventListener('resize', onResize);
    window.removeEventListener('mousemove', onMouseMove);
    window.removeEventListener('mouseup', onMouseUp);
    window.removeEventListener('touchmove', onTouchMove);
    window.removeEventListener('touchend', onTouchEnd);
    container?.removeEventListener('mousedown', onMouseDown);
    container?.removeEventListener('touchstart', onTouchStart);
    container?.removeEventListener('contextmenu', preventContextMenu);
    // Dispose geometries and materials first (while GL context is alive)
    if (trailGeometry) trailGeometry.dispose();
    if (trailMaterial) trailMaterial.dispose();
    scene?.traverse((obj) => {
      if (obj.geometry && obj.geometry !== trailGeometry) obj.geometry.dispose();
      if (obj.material && obj.material !== trailMaterial) obj.material.dispose();
    });
    // Then dispose renderer (releases WebGL context)
    renderer?.dispose();
    // Finally remove canvas from DOM
    if (renderer && container && renderer.domElement.parentNode === container) {
      container.removeChild(renderer.domElement);
    }
    basePositions = null;
    trailPositions = null;
    trailColorsArr = null;
  };
}

// ─── Cleanup ────────────────────────────────────────────────────
export function cleanupThreeGlobe() {
  if (window.__threeGlobeCleanup) {
    window.__threeGlobeCleanup();
    window.__threeGlobeCleanup = null;
  }
}

window.initThreeGlobe = initThreeGlobe;
window.cleanupThreeGlobe = cleanupThreeGlobe;
