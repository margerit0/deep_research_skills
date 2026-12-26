import * as THREE from './node_modules/three/build/three.module.js';

function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function smoothstep(edge0, edge1, x) {
  const t = clamp((x - edge0) / (edge1 - edge0), 0, 1);
  return t * t * (3 - 2 * t);
}

function sceneWeight(t, start, end, fade = 0.65) {
  const fin = smoothstep(start - fade * 0.4, start + fade * 0.6, t);
  const fout = 1 - smoothstep(end - fade * 0.6, end + fade * 0.4, t);
  return clamp(fin * fout, 0, 1);
}

// Soft circular radial dot texture for NormalBlending on light porcelain background
function createSoftDotTexture(coreHex = '#0068d6', midHex = '#60a5fa', size = 64) {
  const c = document.createElement('canvas');
  c.width = size;
  c.height = size;
  const ctx = c.getContext('2d');
  const h = size / 2;
  const g = ctx.createRadialGradient(h, h, 0, h, h, h);
  g.addColorStop(0.0, coreHex);
  g.addColorStop(0.38, midHex);
  g.addColorStop(0.7, midHex + '44');
  g.addColorStop(1.0, 'rgba(255,255,255,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, size, size);
  const tex = new THREE.CanvasTexture(c);
  tex.needsUpdate = true;
  return tex;
}

// Delicate soft studio aura halo on light background
function createHaloSprite(hex, scale, opacity = 0.28) {
  const tex = createSoftDotTexture(hex, hex, 128);
  const mat = new THREE.SpriteMaterial({
    map: tex,
    transparent: true,
    opacity,
    depthWrite: false,
  });
  const sp = new THREE.Sprite(mat);
  sp.scale.set(scale, scale, 1);
  return sp;
}

export function createAtlas3D(canvas) {
  const width = 1920;
  const height = 1080;

  const renderer = new THREE.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: false,
    powerPreference: 'high-performance',
    preserveDrawingBuffer: true,
  });
  renderer.setSize(width, height, false);
  renderer.setPixelRatio(1);
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.06;

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0xf6f8fc);
  scene.fog = new THREE.FogExp2(0xf5f7fb, 0.016);

  const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 200);
  camera.position.set(0, 0.4, 12.5);

  // Apple Industrial Design Studio Three-Point Softbox Lighting
  const hemiLight = new THREE.HemisphereLight(0xffffff, 0xc7d7ee, 1.55);
  scene.add(hemiLight);

  const keyLight = new THREE.DirectionalLight(0xffffff, 2.2);
  keyLight.position.set(7, 10, 12);
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight(0xb8d8ff, 1.15);
  fillLight.position.set(-10, 4, 8);
  scene.add(fillLight);

  const rimLight = new THREE.PointLight(0x8b7cff, 16, 40, 1.4);
  rimLight.position.set(-8, -6, 6);
  scene.add(rimLight);

  const softDotBlue = createSoftDotTexture('#005cc5', '#3b82f6', 64);
  const softDotWhite = createSoftDotTexture('#ffffff', '#93c5fd', 64);

  // =========================================================
  // 0. Porcelain White Studio Optical Backdrop (GLSL Shader)
  // =========================================================
  const skyGeo = new THREE.PlaneGeometry(118, 72);
  const skyMat = new THREE.ShaderMaterial({
    depthWrite: false,
    uniforms: {
      uTime: { value: 0 },
      uTintA: { value: new THREE.Color('#dbeafe') },
      uTintB: { value: new THREE.Color('#ede9fe') },
      uTintC: { value: new THREE.Color('#d1fae5') },
    },
    vertexShader: `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: `
      uniform float uTime;
      uniform vec3 uTintA;
      uniform vec3 uTintB;
      uniform vec3 uTintC;
      varying vec2 vUv;

      float hash(vec2 p) {
        return fract(sin(dot(p, vec2(127.1, 311.7))) * 43758.5453123);
      }
      float noise(vec2 p) {
        vec2 i = floor(p);
        vec2 f = fract(p);
        vec2 u = f * f * (3.0 - 2.0 * f);
        return mix(
          mix(hash(i + vec2(0.0, 0.0)), hash(i + vec2(1.0, 0.0)), u.x),
          mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x),
          u.y
        );
      }

      void main() {
        vec2 uv = vUv;
        // Pure Apple porcelain white base with gentle pearlescent vertical sheen
        vec3 base = mix(vec3(0.955, 0.968, 0.988), vec3(0.992, 0.994, 0.998), smoothstep(0.0, 0.72, uv.y));

        float n = noise(uv * vec2(3.2, 2.4) + vec2(uTime * 0.03, -uTime * 0.02));

        // Ultra-subtle atmospheric studio pastel light washes
        float w1 = exp(-length((uv - vec2(0.18, 0.78)) * vec2(1.15, 1.45)) * 1.9) * (0.48 + 0.25 * n);
        float w2 = exp(-length((uv - vec2(0.84, 0.22)) * vec2(1.15, 1.45)) * 1.9) * (0.42 + 0.22 * n);
        float w3 = exp(-length((uv - vec2(0.52, 0.14)) * vec2(1.3, 1.8)) * 2.2) * 0.34;

        vec3 col = base;
        col = mix(col, uTintA, w1 * 0.42);
        col = mix(col, uTintB, w2 * 0.34);
        col = mix(col, uTintC, w3 * 0.32);

        gl_FragColor = vec4(col, 1.0);
      }
    `,
  });
  const skyMesh = new THREE.Mesh(skyGeo, skyMat);
  skyMesh.position.set(0, 0, -32);
  scene.add(skyMesh);

  // =========================================================
  // 1. Delicate Floating Studio Micro-Particles (Cobalt / Slate / Mint)
  // =========================================================
  const rand = mulberry32(20261211);
  const starCount = 1600;
  const starPos = new Float32Array(starCount * 3);
  const starCol = new Float32Array(starCount * 3);
  const starSize = new Float32Array(starCount);
  const starPhase = new Float32Array(starCount);

  const palette = [
    new THREE.Color('#2563eb'),
    new THREE.Color('#64748b'),
    new THREE.Color('#6366f1'),
    new THREE.Color('#10b981'),
    new THREE.Color('#3b82f6'),
  ];

  for (let i = 0; i < starCount; i++) {
    const r = 7 + rand() * 34;
    const theta = rand() * Math.PI * 2;
    const phi = Math.acos(2 * rand() - 1);
    starPos[i * 3] = r * Math.sin(phi) * Math.cos(theta) * 1.35;
    starPos[i * 3 + 1] = r * Math.sin(phi) * Math.sin(theta) * 0.9;
    starPos[i * 3 + 2] = -24 + rand() * 30;

    const c = palette[Math.floor(rand() * palette.length)];
    starCol[i * 3] = c.r;
    starCol[i * 3 + 1] = c.g;
    starCol[i * 3 + 2] = c.b;

    starSize[i] = 1.6 + Math.pow(rand(), 2.4) * 4.4;
    starPhase[i] = rand() * Math.PI * 2;
  }

  const starGeo = new THREE.BufferGeometry();
  starGeo.setAttribute('position', new THREE.BufferAttribute(starPos, 3));
  starGeo.setAttribute('color', new THREE.BufferAttribute(starCol, 3));
  starGeo.setAttribute('aSize', new THREE.BufferAttribute(starSize, 1));
  starGeo.setAttribute('aPhase', new THREE.BufferAttribute(starPhase, 1));

  const starMat = new THREE.ShaderMaterial({
    transparent: true,
    depthWrite: false,
    vertexColors: true,
    uniforms: { uTime: { value: 0 } },
    vertexShader: `
      attribute float aSize;
      attribute float aPhase;
      uniform float uTime;
      varying vec3 vColor;
      varying float vAlpha;
      void main() {
        vColor = color;
        vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
        float twinkle = 0.55 + 0.45 * sin(uTime * 1.6 + aPhase);
        vAlpha = twinkle * smoothstep(-38.0, -3.0, mvPosition.z) * 0.36;
        gl_PointSize = aSize * (15.0 / max(1.0, -mvPosition.z));
        gl_Position = projectionMatrix * mvPosition;
      }
    `,
    fragmentShader: `
      varying vec3 vColor;
      varying float vAlpha;
      void main() {
        float d = length(gl_PointCoord - vec2(0.5));
        if (d > 0.5) discard;
        float soft = smoothstep(0.5, 0.08, d);
        gl_FragColor = vec4(vColor, soft * vAlpha);
      }
    `,
  });
  const starField = new THREE.Points(starGeo, starMat);
  scene.add(starField);

  // =========================================================
  // Helper: Precision Ceramic-Sapphire Atlas '*' Emblem (S1 & S8)
  // =========================================================
  function createAtlasEmblem() {
    const g = new THREE.Group();

    // Soft pastel blue studio ambient halo
    g.add(createHaloSprite('#60a5fa', 6.2, 0.24));
    g.add(createHaloSprite('#a78bfa', 3.8, 0.16));

    // Precision dark-obsidian / sapphire core sphere
    const heart = new THREE.Mesh(
      new THREE.IcosahedronGeometry(0.42, 3),
      new THREE.MeshPhysicalMaterial({
        color: 0x0f172a,
        emissive: 0x0052cc,
        emissiveIntensity: 0.42,
        roughness: 0.08,
        metalness: 0.55,
        clearcoat: 1.0,
        clearcoatRoughness: 0.05,
      })
    );
    g.add(heart);

    // Sculpted sapphire-blue 6-ray '*' brand asterisk bars with glossy ceramic finish
    const rayMat = new THREE.MeshPhysicalMaterial({
      color: 0x0068d6,
      emissive: 0x0a4db8,
      emissiveIntensity: 0.25,
      roughness: 0.1,
      metalness: 0.35,
      clearcoat: 1.0,
      clearcoatRoughness: 0.06,
    });
    const rayGeo = new THREE.CylinderGeometry(0.048, 0.048, 2.05, 16);
    for (let i = 0; i < 3; i++) {
      const ray = new THREE.Mesh(rayGeo, rayMat);
      ray.rotation.z = (i * Math.PI) / 3;
      g.add(ray);
      const tipGeo = new THREE.ConeGeometry(0.095, 0.34, 8);
      const tipA = new THREE.Mesh(tipGeo, rayMat);
      tipA.position.y = 1.18;
      ray.add(tipA);
      const tipB = new THREE.Mesh(tipGeo, rayMat);
      tipB.position.y = -1.18;
      tipB.rotation.z = Math.PI;
      ray.add(tipB);
    }

    // Fine brushed-silver geodesic wireframe cage
    const cage = new THREE.Mesh(
      new THREE.IcosahedronGeometry(1.56, 1),
      new THREE.MeshBasicMaterial({
        color: 0x2563eb,
        wireframe: true,
        transparent: true,
        opacity: 0.22,
      })
    );
    g.add(cage);

    // Sleek metallic cobalt & indigo gyro rings
    const ring1 = new THREE.Mesh(
      new THREE.TorusGeometry(2.02, 0.024, 16, 140),
      new THREE.MeshPhysicalMaterial({
        color: 0x0068d6,
        roughness: 0.15,
        metalness: 0.6,
        clearcoat: 1.0,
      })
    );
    ring1.rotation.x = Math.PI * 0.36;
    ring1.rotation.y = Math.PI * 0.14;
    g.add(ring1);

    const ring2 = new THREE.Mesh(
      new THREE.TorusGeometry(2.58, 0.018, 16, 140),
      new THREE.MeshPhysicalMaterial({
        color: 0x6366f1,
        roughness: 0.2,
        metalness: 0.5,
        transparent: true,
        opacity: 0.72,
      })
    );
    ring2.rotation.x = Math.PI * 0.58;
    ring2.rotation.y = -Math.PI * 0.24;
    g.add(ring2);

    // Crisp orbital sapphire/emerald micro-dots around emblem
    const pCount = 200;
    const pPos = new Float32Array(pCount * 3);
    const pCol = new Float32Array(pCount * 3);
    for (let i = 0; i < pCount; i++) {
      const angle = (i / pCount) * Math.PI * 2 * 4.5;
      const rad = 1.55 + (i / pCount) * 3.0;
      pPos[i * 3] = Math.cos(angle) * rad;
      pPos[i * 3 + 1] = Math.sin(angle) * rad * 0.55 + (rand() - 0.5) * 0.75;
      pPos[i * 3 + 2] = Math.sin(angle * 0.7) * 1.05;
      const c = i % 3 === 0 ? new THREE.Color('#059669') : i % 2 === 0 ? new THREE.Color('#0068d6') : new THREE.Color('#6366f1');
      pCol[i * 3] = c.r;
      pCol[i * 3 + 1] = c.g;
      pCol[i * 3 + 2] = c.b;
    }
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute('position', new THREE.BufferAttribute(pPos, 3));
    pGeo.setAttribute('color', new THREE.BufferAttribute(pCol, 3));
    const haloPts = new THREE.Points(
      pGeo,
      new THREE.PointsMaterial({
        map: softDotWhite,
        size: 0.17,
        vertexColors: true,
        transparent: true,
        opacity: 0.65,
        depthWrite: false,
      })
    );
    g.add(haloPts);

    return { group: g, cage, ring1, ring2, haloPts };
  }

  // =========================================================
  // SCENE 01 & 08: Atlas Awakening / Outro Emblem
  // =========================================================
  const emblemS1 = createAtlasEmblem();
  emblemS1.group.position.set(0, 1.55, 0);
  scene.add(emblemS1.group);

  const polarGroup = new THREE.Group();
  for (let r = 1.9; r <= 7.9; r += 1.5) {
    const circle = new THREE.Mesh(
      new THREE.RingGeometry(r - 0.008, r + 0.008, 120),
      new THREE.MeshBasicMaterial({
        color: 0x0068d6,
        transparent: true,
        opacity: 0.11,
        side: THREE.DoubleSide,
      })
    );
    polarGroup.add(circle);
  }
  polarGroup.position.set(0, 1.55, -2.5);
  scene.add(polarGroup);

  // =========================================================
  // SCENE 02: Architectural Porcelain Grid & Subtle Glass Pillars
  // =========================================================
  const groupS2 = new THREE.Group();
  const gridHelper = new THREE.GridHelper(34, 34, 0x93c5fd, 0xdbeafe);
  gridHelper.position.set(0, -3.4, -2);
  gridHelper.material.transparent = true;
  gridHelper.material.opacity = 0.72;
  groupS2.add(gridHelper);

  const s2Beams = [];
  for (let i = 0; i < 12; i++) {
    const h = 1.8 + rand() * 3.8;
    const beam = new THREE.Mesh(
      new THREE.CylinderGeometry(0.02, 0.02, h, 10),
      new THREE.MeshBasicMaterial({
        color: i % 3 === 0 ? 0x10b981 : 0x3b82f6,
        transparent: true,
        opacity: 0.25,
      })
    );
    beam.position.set(-9 + rand() * 18, -3.4 + h / 2, -9 + rand() * 8);
    groupS2.add(beam);
    s2Beams.push(beam);
  }
  scene.add(groupS2);

  // =========================================================
  // SCENE 03: Sapphire Optical Prism & Color Refraction Ribbons
  // =========================================================
  const groupS3 = new THREE.Group();
  const prismAnchor = new THREE.Vector3(0, 0.85, 0);

  const s3Halo = createHaloSprite('#60a5fa', 4.6, 0.26);
  s3Halo.position.copy(prismAnchor);
  groupS3.add(s3Halo);

  const prismInner = new THREE.Mesh(
    new THREE.IcosahedronGeometry(0.42, 2),
    new THREE.MeshPhysicalMaterial({
      color: 0x0f172a,
      emissive: 0x0052cc,
      emissiveIntensity: 0.5,
      roughness: 0.1,
      metalness: 0.6,
    })
  );
  prismInner.position.copy(prismAnchor);
  groupS3.add(prismInner);

  const prism = new THREE.Mesh(
    new THREE.OctahedronGeometry(1.08, 0),
    new THREE.MeshPhysicalMaterial({
      color: 0x3b82f6,
      emissive: 0x1d4ed8,
      emissiveIntensity: 0.22,
      roughness: 0.08,
      metalness: 0.2,
      transparent: true,
      opacity: 0.72,
      clearcoat: 1.0,
      flatShading: true,
    })
  );
  prism.position.copy(prismAnchor);
  groupS3.add(prism);

  const prismWire = new THREE.Mesh(
    new THREE.OctahedronGeometry(1.38, 0),
    new THREE.MeshBasicMaterial({
      color: 0x1d4ed8,
      wireframe: true,
      transparent: true,
      opacity: 0.35,
    })
  );
  prismWire.position.copy(prismAnchor);
  groupS3.add(prismWire);

  const prismRing = new THREE.Mesh(
    new THREE.TorusGeometry(1.58, 0.02, 12, 96),
    new THREE.MeshPhysicalMaterial({
      color: 0x10b981,
      roughness: 0.18,
      metalness: 0.55,
      transparent: true,
      opacity: 0.7,
    })
  );
  prismRing.position.copy(prismAnchor);
  prismRing.rotation.x = Math.PI * 0.42;
  groupS3.add(prismRing);

  const beamColors = [0x0068d6, 0x0ea5e9, 0x6366f1, 0x059669];
  // Precisely aligned with left role rows & right 4 Skill cards' vertical centers; endpoints tucked inside cards
  const leftTargetsY = [1.18, 0.36, -0.46, -1.78];
  const rightTargetsY = [0.96, 0.16, -0.64, -1.46];
  const s3Packets = [];
  for (let i = 0; i < 4; i++) {
    const yL = leftTargetsY[i];
    const yR = rightTargetsY[i];
    const curveL = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(-3.45, yL, 0.0),
      new THREE.Vector3(-1.75, prismAnchor.y + (yL - prismAnchor.y) * 0.65, 0.3),
      prismAnchor
    );
    const curveR = new THREE.QuadraticBezierCurve3(
      prismAnchor,
      new THREE.Vector3(1.55, prismAnchor.y + (yR - prismAnchor.y) * (i === 3 ? 0.88 : 0.55), 0.3),
      new THREE.Vector3(3.3, yR, 0.0)
    );
    const active = i === 0 || i === 3;
    groupS3.add(
      new THREE.Mesh(
        new THREE.TubeGeometry(curveL, 36, 0.022, 8, false),
        new THREE.MeshBasicMaterial({ color: beamColors[i], transparent: true, opacity: 0.48 })
      )
    );
    groupS3.add(
      new THREE.Mesh(
        new THREE.TubeGeometry(curveR, 36, active ? 0.036 : 0.018, 8, false),
        new THREE.MeshBasicMaterial({ color: beamColors[i], transparent: true, opacity: active ? 0.85 : 0.3 })
      )
    );
    if (active) {
      const pkt = new THREE.Mesh(
        new THREE.SphereGeometry(0.085, 16, 16),
        new THREE.MeshPhysicalMaterial({ color: beamColors[i], emissive: beamColors[i], emissiveIntensity: 0.4, roughness: 0.1 })
      );
      groupS3.add(pkt);
      s3Packets.push({ sp: pkt, curve: curveR, offset: i * 0.3 });
    }
  }
  scene.add(groupS3);

  // =========================================================
  // SCENE 04: 3D Multi-Agent Parallel Constellation (Studio Ceramic & Glass!)
  // =========================================================
  const groupS4 = new THREE.Group();
  const supPos = new THREE.Vector3(-4.95, 0.15, 0.6);

  const supGlow = createHaloSprite('#3b82f6', 3.4, 0.26);
  supGlow.position.copy(supPos);
  groupS4.add(supGlow);

  const supCore = new THREE.Mesh(
    new THREE.IcosahedronGeometry(0.56, 3),
    new THREE.MeshPhysicalMaterial({
      color: 0x0068d6,
      emissive: 0x0044a8,
      emissiveIntensity: 0.35,
      roughness: 0.08,
      metalness: 0.4,
      clearcoat: 1.0,
      clearcoatRoughness: 0.05,
    })
  );
  supCore.position.copy(supPos);
  groupS4.add(supCore);

  const supRing1 = new THREE.Mesh(
    new THREE.TorusGeometry(0.95, 0.024, 16, 96),
    new THREE.MeshPhysicalMaterial({ color: 0x2563eb, roughness: 0.18, metalness: 0.6 })
  );
  supRing1.position.copy(supPos);
  supRing1.rotation.x = 1.1;
  groupS4.add(supRing1);

  const supRing2 = new THREE.Mesh(
    new THREE.TorusGeometry(1.28, 0.016, 16, 96),
    new THREE.MeshPhysicalMaterial({ color: 0x6366f1, roughness: 0.2, metalness: 0.5, transparent: true, opacity: 0.65 })
  );
  supRing2.position.copy(supPos);
  supRing2.rotation.y = 0.8;
  groupS4.add(supRing2);

  const researcherDefs = [
    { pos: new THREE.Vector3(-1.7, 2.0, 0.35), color: 0x059669, hex: '#10b981', emissive: 0x047857 },
    { pos: new THREE.Vector3(-1.05, -0.05, 1.35), color: 0x0068d6, hex: '#3b82f6', emissive: 0x004eb0 },
    { pos: new THREE.Vector3(-1.8, -2.1, 0.15), color: 0x6366f1, hex: '#8b5cf6', emissive: 0x4f46e5 },
  ];

  const s4Packets = [];
  const s4NodeRings = [];
  const s4SourceDots = [];

  researcherDefs.forEach((rd, idx) => {
    const sp = createHaloSprite(rd.hex, 2.4, 0.24);
    sp.position.copy(rd.pos);
    groupS4.add(sp);

    const node = new THREE.Mesh(
      new THREE.SphereGeometry(0.38, 36, 36),
      new THREE.MeshPhysicalMaterial({
        color: rd.color,
        emissive: rd.emissive,
        emissiveIntensity: 0.28,
        roughness: 0.08,
        metalness: 0.32,
        clearcoat: 1.0,
        clearcoatRoughness: 0.06,
      })
    );
    node.position.copy(rd.pos);
    groupS4.add(node);

    const haloRing = new THREE.Mesh(
      new THREE.TorusGeometry(0.64, 0.022, 14, 64),
      new THREE.MeshPhysicalMaterial({ color: rd.color, roughness: 0.2, metalness: 0.55, transparent: true, opacity: 0.82 })
    );
    haloRing.position.copy(rd.pos);
    haloRing.rotation.x = 0.9 + idx * 0.4;
    groupS4.add(haloRing);
    s4NodeRings.push(haloRing);

    const mid = new THREE.Vector3().lerpVectors(supPos, rd.pos, 0.5);
    mid.y += (idx - 1) * 0.45;
    mid.z += 0.9;
    const curve = new THREE.QuadraticBezierCurve3(supPos, mid, rd.pos);

    groupS4.add(
      new THREE.Mesh(
        new THREE.TubeGeometry(curve, 48, 0.032, 10, false),
        new THREE.MeshBasicMaterial({ color: rd.color, transparent: true, opacity: 0.72 })
      )
    );
    groupS4.add(
      new THREE.Mesh(
        new THREE.TubeGeometry(curve, 48, 0.09, 10, false),
        new THREE.MeshBasicMaterial({ color: rd.color, transparent: true, opacity: 0.14 })
      )
    );

    for (let k = 0; k < 5; k++) {
      const pkt = new THREE.Mesh(
        new THREE.SphereGeometry(0.078, 16, 16),
        new THREE.MeshPhysicalMaterial({ color: 0xffffff, emissive: rd.color, emissiveIntensity: 0.5, roughness: 0.05 })
      );
      groupS4.add(pkt);
      s4Packets.push({ mesh: pkt, curve, offset: k / 5, speed: 0.45 + idx * 0.06, dir: k % 2 === 0 ? 1 : -1 });
    }

    for (let s = 0; s < 8; s++) {
      const a = (s / 8) * Math.PI * 2 + idx * 0.5;
      const dist = 1.0 + (s % 3) * 0.28;
      const sPos = new THREE.Vector3(
        rd.pos.x + Math.cos(a) * dist * 0.72 + 0.45,
        rd.pos.y + Math.sin(a) * dist * 0.62,
        rd.pos.z + Math.sin(a * 2) * 0.42 - 0.3
      );
      const sat = new THREE.Mesh(
        new THREE.SphereGeometry(0.068, 14, 14),
        new THREE.MeshPhysicalMaterial({ color: rd.color, roughness: 0.15, metalness: 0.3, clearcoat: 1.0 })
      );
      sat.position.copy(sPos);
      groupS4.add(sat);
      s4SourceDots.push({ mesh: sat, basePos: sPos, phase: s + idx * 2 });

      const lineGeo = new THREE.BufferGeometry().setFromPoints([rd.pos, sPos]);
      groupS4.add(
        new THREE.Line(
          lineGeo,
          new THREE.LineBasicMaterial({ color: rd.color, transparent: true, opacity: 0.38 })
        )
      );
    }
  });
  scene.add(groupS4);

  // =========================================================
  // SCENE 05: Precision Emerald & Amber Ceramic Cores + Checkpoint Shield
  // =========================================================
  const groupS5 = new THREE.Group();
  const s5GreenPos = new THREE.Vector3(-5.05, 0.45, 0.6);
  const s5AmberPos = new THREE.Vector3(-3.05, -0.25, 1.25);

  function buildStudioCore(pos, colorHex, emissiveHex, hexStr, radius) {
    const g = new THREE.Group();
    g.position.copy(pos);
    g.add(createHaloSprite(hexStr, radius * 5.6, 0.25));
    const shell = new THREE.Mesh(
      new THREE.SphereGeometry(radius, 36, 36),
      new THREE.MeshPhysicalMaterial({
        color: colorHex,
        emissive: emissiveHex,
        emissiveIntensity: 0.25,
        roughness: 0.08,
        metalness: 0.28,
        clearcoat: 1.0,
        clearcoatRoughness: 0.06,
      })
    );
    g.add(shell);
    const wire = new THREE.Mesh(
      new THREE.IcosahedronGeometry(radius * 1.48, 1),
      new THREE.MeshBasicMaterial({
        color: colorHex,
        wireframe: true,
        transparent: true,
        opacity: 0.32,
      })
    );
    g.add(wire);
    const ring = new THREE.Mesh(
      new THREE.TorusGeometry(radius * 1.75, 0.02, 14, 96),
      new THREE.MeshPhysicalMaterial({
        color: colorHex,
        roughness: 0.16,
        metalness: 0.6,
        transparent: true,
        opacity: 0.85,
      })
    );
    ring.rotation.x = 1.1;
    g.add(ring);
    return { g, wire, ring };
  }

  const s5GreenCore = buildStudioCore(s5GreenPos, 0x059669, 0x047857, '#10b981', 0.42);
  const s5AmberCore = buildStudioCore(s5AmberPos, 0xd97706, 0xb45309, '#f59e0b', 0.46);
  groupS5.add(s5GreenCore.g);
  groupS5.add(s5AmberCore.g);

  const s5Link = new THREE.QuadraticBezierCurve3(
    s5GreenPos,
    new THREE.Vector3(-4.0, 0.65, 1.4),
    s5AmberPos
  );
  groupS5.add(
    new THREE.Mesh(
      new THREE.TubeGeometry(s5Link, 32, 0.022, 8, false),
      new THREE.MeshBasicMaterial({ color: 0x059669, transparent: true, opacity: 0.55 })
    )
  );

  const s5Shields = [];
  for (let i = 0; i < 4; i++) {
    const sh = new THREE.Mesh(
      new THREE.TorusGeometry(1.15 + i * 0.62, 0.014, 12, 120),
      new THREE.MeshBasicMaterial({
        color: i % 2 === 0 ? 0x059669 : 0xd97706,
        transparent: true,
        opacity: 0.28 - i * 0.04,
      })
    );
    sh.position.set(-4.05, 0.1, 0.85);
    sh.rotation.x = 0.85;
    sh.rotation.y = 0.3;
    groupS5.add(sh);
    s5Shields.push(sh);
  }
  scene.add(groupS5);

  // =========================================================
  // SCENE 06: Converging Emerald & Amber Evidence Ribbons
  // =========================================================
  const groupS6 = new THREE.Group();
  const s6Pkts = [];
  for (let i = 0; i < 6; i++) {
    const c = new THREE.QuadraticBezierCurve3(
      new THREE.Vector3(7.2, -2.6 + i * 1.05, -1.5),
      new THREE.Vector3(2.8, -1.6 + i * 0.72, 1.5),
      new THREE.Vector3(-1.4, -1.4 + i * 0.58, 0.2)
    );
    const isSupp = i === 5;
    const col = isSupp ? 0xd97706 : 0x059669;
    groupS6.add(
      new THREE.Mesh(
        new THREE.TubeGeometry(c, 40, isSupp ? 0.028 : 0.018, 8, false),
        new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: isSupp ? 0.62 : 0.32 })
      )
    );
    const sp = new THREE.Mesh(
      new THREE.SphereGeometry(0.08, 14, 14),
      new THREE.MeshPhysicalMaterial({ color: col, roughness: 0.1, clearcoat: 1.0 })
    );
    groupS6.add(sp);
    s6Pkts.push({ sp, curve: c, offset: i / 6 });
  }
  scene.add(groupS6);

  // =========================================================
  // SCENE 07: Sculpted Metallic-Sapphire Evolution Torus Ring
  // =========================================================
  const groupS7 = new THREE.Group();
  groupS7.position.set(0, -0.35, 0);

  const evoPlane = new THREE.Group();
  evoPlane.rotation.x = Math.PI * 0.34;
  groupS7.add(evoPlane);

  const evoRingMain = new THREE.Mesh(
    new THREE.TorusGeometry(2.7, 0.085, 28, 180),
    new THREE.MeshPhysicalMaterial({
      color: 0x0068d6,
      emissive: 0x0a4bb8,
      emissiveIntensity: 0.22,
      roughness: 0.1,
      metalness: 0.55,
      clearcoat: 1.0,
      clearcoatRoughness: 0.05,
    })
  );
  evoPlane.add(evoRingMain);

  const evoRingOuter = new THREE.Mesh(
    new THREE.TorusGeometry(3.22, 0.02, 16, 180),
    new THREE.MeshBasicMaterial({ color: 0x059669, transparent: true, opacity: 0.52 })
  );
  evoPlane.add(evoRingOuter);

  const evoRingInner = new THREE.Mesh(
    new THREE.TorusGeometry(2.15, 0.018, 16, 180),
    new THREE.MeshBasicMaterial({ color: 0x6366f1, transparent: true, opacity: 0.44 })
  );
  evoPlane.add(evoRingInner);

  const evoPCount = 130;
  const evoPPos = new Float32Array(evoPCount * 3);
  const evoPCol = new Float32Array(evoPCount * 3);
  for (let i = 0; i < evoPCount; i++) {
    const a = (i / evoPCount) * Math.PI * 2;
    const r = 2.7 + (rand() - 0.5) * 0.72;
    evoPPos[i * 3] = Math.cos(a) * r;
    evoPPos[i * 3 + 1] = Math.sin(a) * r;
    evoPPos[i * 3 + 2] = (rand() - 0.5) * 0.24;
    const c = i % 3 === 0 ? new THREE.Color('#059669') : i % 2 === 0 ? new THREE.Color('#0068d6') : new THREE.Color('#6366f1');
    evoPCol[i * 3] = c.r;
    evoPCol[i * 3 + 1] = c.g;
    evoPCol[i * 3 + 2] = c.b;
  }
  const evoPGeo = new THREE.BufferGeometry();
  evoPGeo.setAttribute('position', new THREE.BufferAttribute(evoPPos, 3));
  evoPGeo.setAttribute('color', new THREE.BufferAttribute(evoPCol, 3));
  const evoPts = new THREE.Points(
    evoPGeo,
    new THREE.PointsMaterial({
      map: softDotBlue,
      size: 0.2,
      vertexColors: true,
      transparent: true,
      opacity: 0.72,
      depthWrite: false,
    })
  );
  evoPlane.add(evoPts);

  const gateColors = [0x0068d6, 0x6366f1, 0x0284c7, 0x059669];
  const gateHexs = ['#3b82f6', '#8b5cf6', '#0ea5e9', '#10b981'];
  const gateAngles = [Math.PI * 0.78, Math.PI * 0.22, Math.PI * 1.22, Math.PI * 1.78];
  const s7Gates = [];
  for (let i = 0; i < 4; i++) {
    const a = gateAngles[i];
    const gWrap = new THREE.Group();
    gWrap.position.set(Math.cos(a) * 2.7, Math.sin(a) * 2.7, 0);
    gWrap.add(createHaloSprite(gateHexs[i], 1.6, 0.28));
    const crystal = new THREE.Mesh(
      new THREE.OctahedronGeometry(0.25, 0),
      new THREE.MeshPhysicalMaterial({
        color: gateColors[i],
        emissive: gateColors[i],
        emissiveIntensity: 0.28,
        roughness: 0.08,
        metalness: 0.45,
        clearcoat: 1.0,
      })
    );
    gWrap.add(crystal);
    evoPlane.add(gWrap);
    s7Gates.push(crystal);
  }
  scene.add(groupS7);

  // =========================================================
  // Deterministic Master 3D Update(t)
  // =========================================================
  function setGroupVisibility(group, w) {
    group.visible = w > 0.005;
    const s = 0.84 + 0.16 * w;
    group.scale.setScalar(s);
  }

  function update(t) {
    skyMat.uniforms.uTime.value = t;
    starMat.uniforms.uTime.value = t;

    starField.rotation.y = t * 0.014;
    starField.rotation.x = Math.sin(t * 0.08) * 0.04;

    const w1 = sceneWeight(t, 0, 7, 0.7);
    const w2 = sceneWeight(t, 7, 15, 0.7);
    const w3 = sceneWeight(t, 15, 22, 0.7);
    const w4 = sceneWeight(t, 22, 31, 0.7);
    const w5 = sceneWeight(t, 31, 39, 0.7);
    const w6 = sceneWeight(t, 39, 47, 0.7);
    const w7 = sceneWeight(t, 47, 55, 0.7);
    const w8 = sceneWeight(t, 55, 62, 0.8);

    const tA = new THREE.Color('#dbeafe');
    const tB = new THREE.Color('#ede9fe');
    const tC = new THREE.Color('#d1fae5');
    if (w5 > 0.3) tB.lerp(new THREE.Color('#fef3c7'), w5 * 0.8);
    if (w6 > 0.3) tC.lerp(new THREE.Color('#bbf7d0'), w6 * 0.7);
    if (w7 > 0.3) tB.lerp(new THREE.Color('#e0e7ff'), w7 * 0.8);
    skyMat.uniforms.uTintA.value.copy(tA);
    skyMat.uniforms.uTintB.value.copy(tB);
    skyMat.uniforms.uTintC.value.copy(tC);

    const camPos = new THREE.Vector3(0, 0.3, 12.2);
    const lookAt = new THREE.Vector3(0, 0.2, 0);

    if (w1 > 0.01) {
      camPos.z = 14.4 - smoothstep(0, 5.2, t) * 3.0;
      camPos.y = 0.65 + Math.sin(t * 0.5) * 0.14;
      lookAt.y = 0.55;
    }
    if (w2 > 0.01) {
      const p = clamp((t - 7) / 8, 0, 1);
      camPos.lerp(new THREE.Vector3(-1.4 + p * 1.1, 1.35, 11.4), w2);
      lookAt.lerp(new THREE.Vector3(0.4, -0.1, 0), w2);
    }
    if (w3 > 0.01) {
      const p = clamp((t - 15) / 7, 0, 1);
      camPos.lerp(new THREE.Vector3(Math.sin(p * 1.4) * 0.55, 0.5, 10.9), w3);
      lookAt.lerp(new THREE.Vector3(0, 0.55, 0), w3);
    }
    if (w4 > 0.01) {
      const p = clamp((t - 22) / 9, 0, 1);
      camPos.lerp(new THREE.Vector3(-0.35 + Math.sin(p * 2.2) * 0.5, 0.25 + Math.cos(p * 1.6) * 0.22, 10.6), w4);
      lookAt.lerp(new THREE.Vector3(-0.85, 0.05, 0.4), w4);
    }
    if (w5 > 0.01) {
      const p = clamp((t - 31) / 8, 0, 1);
      camPos.lerp(new THREE.Vector3(-0.9 + p * 0.45, 0.2, 10.5), w5);
      lookAt.lerp(new THREE.Vector3(-1.35, 0.05, 0.5), w5);
    }
    if (w6 > 0.01) {
      const p = clamp((t - 39) / 8, 0, 1);
      camPos.lerp(new THREE.Vector3(0.3, 0.25 - p * 0.2, 11.0), w6);
      lookAt.lerp(new THREE.Vector3(0, 0, 0), w6);
    }
    if (w7 > 0.01) {
      const p = clamp((t - 47) / 8, 0, 1);
      camPos.lerp(new THREE.Vector3(Math.sin(p * 1.6) * 0.55, 1.1, 10.8), w7);
      lookAt.lerp(new THREE.Vector3(0, -0.35, 0), w7);
    }
    if (w8 > 0.01) {
      const p = clamp((t - 55) / 5, 0, 1);
      camPos.lerp(new THREE.Vector3(0, 0.65, 11.5 + p * 0.7), w8);
      lookAt.lerp(new THREE.Vector3(0, 0.5, 0), w8);
    }

    camera.position.copy(camPos);
    camera.lookAt(lookAt);

    // Scene 01 & 08 Emblem
    const wEmblem = Math.max(w1, w8);
    setGroupVisibility(emblemS1.group, wEmblem);
    setGroupVisibility(polarGroup, wEmblem);
    if (wEmblem > 0.005) {
      emblemS1.group.position.y = w8 > w1 ? 1.85 : 1.72;
      polarGroup.position.y = emblemS1.group.position.y;
      emblemS1.group.rotation.y = t * 0.42;
      emblemS1.cage.rotation.x = t * 0.28;
      emblemS1.cage.rotation.z = -t * 0.2;
      emblemS1.ring1.rotation.z = t * 0.58;
      emblemS1.ring2.rotation.z = -t * 0.4;
      emblemS1.haloPts.rotation.z = t * 0.24;
      polarGroup.rotation.z = t * 0.05;
    }

    // Scene 02 Grid
    setGroupVisibility(groupS2, w2);
    if (w2 > 0.005) {
      gridHelper.position.z = -2 + ((t * 0.7) % 1);
      s2Beams.forEach((b, i) => {
        b.material.opacity = (0.14 + 0.14 * Math.sin(t * 2 + i)) * w2;
      });
    }

    // Scene 03 Optical Prism
    setGroupVisibility(groupS3, w3);
    if (w3 > 0.005) {
      prism.rotation.y = t * 0.65;
      prism.rotation.x = Math.sin(t * 0.8) * 0.25;
      prismWire.rotation.y = -t * 0.42;
      prismRing.rotation.z = t * 0.55;
      s3Packets.forEach((p) => {
        const u = (t * 0.55 + p.offset) % 1;
        p.sp.position.copy(p.curve.getPoint(u));
      });
    }

    // Scene 04 Multi-Agent Network
    setGroupVisibility(groupS4, w4);
    if (w4 > 0.005) {
      supCore.rotation.y = t * 0.7;
      supRing1.rotation.z = t * 0.85;
      supRing2.rotation.x = t * 0.6;
      s4NodeRings.forEach((r, idx) => {
        r.rotation.z = t * (0.9 + idx * 0.25) * (idx % 2 === 0 ? 1 : -1);
      });
      s4Packets.forEach((p) => {
        let u = (t * p.speed + p.offset) % 1;
        if (p.dir < 0) u = 1 - u;
        p.mesh.position.copy(p.curve.getPoint(u));
      });
      s4SourceDots.forEach((sd) => {
        sd.mesh.position.y = sd.basePos.y + Math.sin(t * 1.9 + sd.phase) * 0.08;
      });
    }

    // Scene 05 Resilience & Checkpoint Shield
    setGroupVisibility(groupS5, w5);
    if (w5 > 0.005) {
      s5GreenCore.wire.rotation.y = t * 0.45;
      s5GreenCore.ring.rotation.z = t * 0.6;
      s5AmberCore.wire.rotation.y = -t * 0.75;
      s5AmberCore.ring.rotation.z = -t * 0.9;
      s5AmberCore.g.scale.setScalar(1 + 0.05 * Math.sin(t * 4.5));
      s5Shields.forEach((sh, i) => {
        sh.rotation.z = t * (0.35 + i * 0.12) * (i % 2 === 0 ? 1 : -1);
      });
    }

    // Scene 06 Verification Streams
    setGroupVisibility(groupS6, w6);
    if (w6 > 0.005) {
      s6Pkts.forEach((p) => {
        const u = (t * 0.42 + p.offset) % 1;
        p.sp.position.copy(p.curve.getPoint(u));
      });
    }

    // Scene 07 Evolution Torus Ring
    setGroupVisibility(groupS7, w7);
    if (w7 > 0.005) {
      evoPts.rotation.z = t * 0.35;
      evoRingOuter.rotation.z = -t * 0.25;
      evoRingInner.rotation.z = t * 0.45;
      s7Gates.forEach((g, idx) => {
        g.rotation.y = t * 1.3 + idx;
        g.rotation.z = t * 0.8;
      });
    }

    renderer.render(scene, camera);
  }

  return { update, renderer };
}
