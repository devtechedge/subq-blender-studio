/* SubQ × Blender Studio - showcase frontend (vanilla ES modules + three.js) */
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

function esc(value) {
  return String(value === null || value === undefined ? "" : value).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

function fmtSeconds(sec) {
  sec = Number(sec || 0);
  if (sec < 60) return sec.toFixed(sec < 10 ? 1 : 0) + "s";
  const m = Math.floor(sec / 60);
  const s = Math.round(sec % 60);
  return m + "m " + String(s).padStart(2, "0") + "s";
}

function fmtBytes(bytes) {
  bytes = Number(bytes || 0);
  if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + " MB";
  if (bytes >= 1024) return Math.round(bytes / 1024) + " KB";
  return bytes + " B";
}

function fmtNum(n) {
  return Number(n || 0).toLocaleString("en-US");
}

/* ------------------------------------------------------------------ theme */

function initTheme() {
  const btn = $("#themeToggle");
  const apply = (theme) => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", theme === "light" ? "#e9edf2" : "#080a0e");
    btn.setAttribute("aria-label", theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
  };
  apply(document.documentElement.getAttribute("data-theme") || "dark");
  btn.addEventListener("click", () => {
    const next = document.documentElement.getAttribute("data-theme") === "dark" ? "light" : "dark";
    try { localStorage.setItem("subq-studio-theme", next); } catch (e) { /* ignore */ }
    apply(next);
  });
}

/* ------------------------------------------------------------------ showcase */

function mediaMarkup(scene, index) {
  const passes = scene.passes || [];
  const alt = scene.title + " - final Blender render, " + scene.width + " by " + scene.height;
  const finalLink =
    '<a class="media-link" href="' + esc(scene.downloads.png) + '" target="_blank" rel="noopener" title="Open the full-resolution PNG">' +
      '<img class="final-img" src="' + esc(scene.final.image) + '" width="' + scene.final.width + '" height="' + scene.final.height + '" ' +
      'loading="' + (index === 0 ? "eager" : "lazy") + '" decoding="async" alt="' + esc(alt) + '" />' +
    "</a>";

  let compare = "";
  let toggle = "";
  if (passes.length >= 2) {
    const first = passes[0];
    const last = passes[passes.length - 1];
    compare =
      '<div class="compare" data-compare hidden>' +
        '<img class="compare-after" src="' + esc(last.image) + '" alt="" aria-hidden="true" />' +
        '<img class="compare-before" src="' + esc(first.image) + '" alt="First concept render, pass ' + first.index + '" />' +
        '<div class="compare-divider" aria-hidden="true"></div>' +
        '<div class="compare-knob" aria-hidden="true">↔</div>' +
        '<span class="compare-label before">Pass ' + first.index + " · " + esc(first.title) + "</span>" +
        '<span class="compare-label after">Pass ' + last.index + " · " + esc(last.title) + "</span>" +
        '<input type="range" min="0" max="100" step="0.1" value="50" aria-label="Reveal the first concept pass over the art-directed render" />' +
      "</div>";
    toggle =
      '<div class="media-toggle" data-media-toggle>' +
        '<button type="button" class="active" data-mode="final">Final render</button>' +
        '<button type="button" data-mode="compare">Compare passes</button>' +
      "</div>";
  }

  return (
    '<div class="scene-media">' +
      '<span class="scene-index">' + String(index + 1).padStart(2, "0") + "</span>" +
      finalLink +
      compare +
      toggle +
      '<div class="scene-media-tags">' +
        '<span class="mtag accent">' + esc(scene.engine_label) + "</span>" +
        '<span class="mtag">' + esc(scene.width + " × " + scene.height) + "</span>" +
        '<span class="mtag">' + passes.length + (passes.length === 1 ? " pass" : " passes") + "</span>" +
      "</div>" +
    "</div>"
  );
}

function passRow(pass) {
  const attemptNote = pass.attempts > 1
    ? " · " + pass.attempts + " attempts (1 automatic repair)"
    : "";
  return (
    '<div class="pass-row">' +
      '<span class="pass-idx">PASS ' + pass.index + "</span>" +
      '<span class="pass-name">' + esc(pass.title) +
        "<small>" + esc(pass.engine_label) + " · " + esc(pass.samples) + " samples" + esc(attemptNote) + "</small>" +
      "</span>" +
      '<span class="pass-cell"><b>' + esc(pass.objects) + "</b><small>objects</small></span>" +
      '<span class="pass-cell"><b>' + esc(fmtSeconds(pass.render_s)) + "</b><small>render time</small></span>" +
      '<span class="pass-cell"><b>' + esc(fmtSeconds(pass.model_s)) + "</b><small>model time</small></span>" +
      '<span class="pass-cell"><b>' + esc(fmtNum(pass.usage.completion_tokens)) + "</b><small>output tokens</small></span>" +
    "</div>"
  );
}

function sceneCard(scene, index) {
  const usage = scene.usage || {};
  const passes = scene.passes || [];
  const chips = [
    ["Engine", scene.engine_label + " · " + scene.samples + " spp"],
    ["Final scene", scene.objects + " objects · " + scene.materials + " materials · " + scene.lights + " lights"],
    ["Final render", fmtSeconds(scene.render_s)],
    ["Wall clock", fmtSeconds(scene.elapsed_s)],
    ["Model calls", usage.calls + " · " + fmtNum(usage.completion_tokens) + " output tokens"],
    ["Savant reasoning", fmtNum(usage.reasoning_tokens) + " tokens"],
  ];

  const dl = [
    ["png", "PNG", "↓"],
    ["blend", ".blend", "◈"],
    ["glb", ".glb", "◇"],
    ["script", "scene.py", "⌘"],
    ["run", "run.json", "≡"],
  ].filter(([key]) => scene.downloads[key]);

  const downloads = dl.map(([key, label, icon], i) =>
    '<a class="dl' + (i === 0 ? " primary" : "") + '" href="' + esc(scene.downloads[key]) + '" download>' +
      '<span class="ico" aria-hidden="true">' + icon + "</span>" + label +
      " <small>" + esc(fmtBytes(scene.sizes[key])) + "</small></a>"
  ).join("");

  const repairNote = passes.some((p) => (p.note || ""))
    ? passes.filter((p) => p.note).map((p) =>
        '<p class="pass-note"><span class="pass-flag">Automatic repair in pass ' + p.index + ":</span> " +
        esc(p.note) + " Savant fixed the script and the same pass rendered successfully.</p>"
      ).join("")
    : "";

  return (
    '<article class="scene-card" id="scene-' + esc(scene.slug) + '">' +
      mediaMarkup(scene, index) +
      '<div class="scene-body">' +
        '<div class="scene-head">' +
          "<div>" +
            '<h3 class="scene-title">' + esc(scene.title) + "</h3>" +
            '<p class="scene-tagline">' + esc(scene.tagline) + "</p>" +
          "</div>" +
          '<div class="scene-wall"><strong>' + esc(fmtSeconds(scene.elapsed_s)) + "</strong><small>wall time · " + passes.length + " render" + (passes.length === 1 ? "" : "s") + "</small></div>" +
        "</div>" +
        '<blockquote class="scene-prompt"><span class="label">The brief</span>' + esc(scene.prompt) + "</blockquote>" +
        '<div class="chips">' +
          chips.map(([k, v]) => '<span class="chip">' + esc(k) + "<b>" + esc(v) + "</b></span>").join("") +
        "</div>" +
        '<div class="passes">' + passes.map(passRow).join("") + repairNote + "</div>" +
        '<div class="downloads">' + downloads + "</div>" +
      "</div>" +
    "</article>"
  );
}

function initShowcase(data) {
  const container = $("#scenes");
  container.innerHTML = data.scenes.map((scene, i) => sceneCard(scene, i)).join("");

  // before / after comparison sliders
  $$("[data-compare]", container).forEach((el) => {
    const range = $('input[type="range"]', el);
    const update = () => el.style.setProperty("--pos", range.value + "%");
    range.addEventListener("input", update);
    update();
  });

  // "Final render" / "Compare passes" toggle
  $$("[data-media-toggle]", container).forEach((toggleEl) => {
    const media = toggleEl.closest(".scene-media");
    const compare = $("[data-compare]", media);
    const finalLink = $(".media-link", media);
    $$("button", toggleEl).forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-mode");
        $$("button", toggleEl).forEach((b) => b.classList.toggle("active", b === btn));
        const comparing = mode === "compare" && !!compare;
        if (compare) compare.hidden = !comparing;
        finalLink.hidden = comparing;
        media.classList.toggle("comparing", comparing);
      });
    });
  });
}

/* ------------------------------------------------------------------ 3D viewer */

function initViewer(data) {
  const canvas = $("#viewerCanvas");
  const stage = $("#viewerStage");
  const loading = $("#viewerLoading");
  const loadingText = $("#viewerLoadingText");
  const fallback = $("#viewerFallback");
  const fallbackText = $("#viewerFallbackText");
  const titleEl = $("#viewerTitle");
  const blurbEl = $("#viewerBlurb");
  const statsEl = $("#viewerStats");
  const tabsEl = $("#viewerTabs");
  const autoRotateEl = $("#autoRotate");
  const resetBtn = $("#resetView");
  const downloadEl = $("#viewerDownload");

  const items = (data.scenes || []).filter((s) => s.has_glb);
  if (!items.length) {
    stage.hidden = true;
    return;
  }

  const fail = (message) => {
    loading.hidden = true;
    fallback.hidden = false;
    fallbackText.textContent = message;
  };

  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: false, powerPreference: "high-performance" });
  } catch (err) {
    console.error("WebGL init failed", err);
    fail("WebGL could not start in this browser, so the live 3D viewer is unavailable. The rendered PNGs and the downloadable .glb files above show the same scenes.");
    return;
  }
  if (!renderer.capabilities.isWebGL2) {
    fail("This browser does not provide WebGL 2, so the live 3D viewer is unavailable. The rendered PNGs and the downloadable .glb files above show the same scenes.");
    return;
  }

  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.92;
  renderer.setClearColor(0x070a0f, 1);

  const threeScene = new THREE.Scene();
  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    threeScene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    threeScene.environmentIntensity = 0.38;
    pmrem.dispose();
  } catch (err) {
    console.warn("Environment map skipped", err);
  }

  const camera = new THREE.PerspectiveCamera(38, 16 / 9, 0.01, 2000);
  camera.position.set(3.2, 2.1, 4.2);

  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.07;
  controls.rotateSpeed = 0.8;
  controls.zoomSpeed = 0.9;
  controls.autoRotateSpeed = 0.9;
  controls.target.set(0, 0, 0);

  threeScene.add(new THREE.HemisphereLight(0xbfd8ff, 0x1a1410, 0.5));
  const keyLight = new THREE.DirectionalLight(0xffe6c7, 2.4);
  keyLight.position.set(3.5, 5.5, 4.5);
  threeScene.add(keyLight);
  const rimLight = new THREE.DirectionalLight(0x7fd8ff, 1.3);
  rimLight.position.set(-4.5, 2.5, -4.0);
  threeScene.add(rimLight);
  const fillLight = new THREE.DirectionalLight(0xffffff, 0.55);
  fillLight.position.set(-2.0, 1.0, 4.0);
  threeScene.add(fillLight);

  const reduceMotion = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduceMotion) autoRotateEl.checked = false;
  controls.autoRotate = !reduceMotion && autoRotateEl.checked;

  autoRotateEl.addEventListener("change", () => { controls.autoRotate = autoRotateEl.checked; });
  controls.addEventListener("start", () => {
    if (autoRotateEl.checked) {
      autoRotateEl.checked = false;
      controls.autoRotate = false;
    }
  });

  let currentModel = null;
  let currentFit = null;
  let currentSlug = null;
  let currentItem = null;
  const loader = new GLTFLoader();

  function disposeObject(root) {
    root.traverse((node) => {
      if (node.isMesh) {
        if (node.geometry) node.geometry.dispose();
        const mats = Array.isArray(node.material) ? node.material : [node.material];
        mats.forEach((m) => { if (m && typeof m.dispose === "function") m.dispose(); });
      }
    });
  }

  function fitCamera(object, focus) {
    object.updateMatrixWorld(true);
    let box;
    if (focus && Array.isArray(focus.min) && Array.isArray(focus.max)) {
      // Focus box computed by the exporter in glTF coordinates (walls/windows excluded)
      box = new THREE.Box3(
        new THREE.Vector3(focus.min[0], focus.min[1], focus.min[2]),
        new THREE.Vector3(focus.max[0], focus.max[1], focus.max[2])
      );
    } else {
      box = new THREE.Box3().setFromObject(object);
    }
    const size = box.getSize(new THREE.Vector3());
    const center = box.getCenter(new THREE.Vector3());
    const maxDim = Math.max(size.x, size.y, size.z) || 1;
    const fov = (camera.fov * Math.PI) / 180;
    const fitHeight = maxDim / (2 * Math.tan(fov / 2));
    const fitWidth = fitHeight / Math.max(camera.aspect, 0.01);
    const distance = 1.28 * Math.max(fitHeight, fitWidth);
    const direction = new THREE.Vector3(0.66, 0.4, 0.95).normalize();
    camera.position.copy(center).add(direction.multiplyScalar(distance));
    camera.near = distance / 200;
    camera.far = distance * 200;
    camera.updateProjectionMatrix();
    controls.target.copy(center);
    controls.minDistance = distance * 0.2;
    controls.maxDistance = distance * 3.2;
    controls.update();
    return { center: center.clone(), distance };
  }

  function resize() {
    const w = stage.clientWidth;
    const h = stage.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(resize).observe(stage);
  window.addEventListener("resize", resize);
  resize();

  function setActiveTab(slug) {
    $$(".viewer-tab", tabsEl).forEach((tab) => {
      const on = tab.getAttribute("data-slug") === slug;
      tab.classList.toggle("active", on);
      tab.setAttribute("aria-selected", on ? "true" : "false");
    });
  }

  function describe(item) {
    titleEl.textContent = item.title;
    blurbEl.textContent = item.tagline;
    downloadEl.setAttribute("href", item.downloads.glb);
    downloadEl.setAttribute("download", item.slug + "-scene.glb");
    const stats = [
      ["Objects", fmtNum(item.objects)],
      ["Meshes", fmtNum(item.meshes)],
      ["Materials", fmtNum(item.materials)],
      ["GLB size", fmtBytes(item.sizes.glb)],
    ];
    statsEl.innerHTML = stats.map(([k, v]) => "<div><dt>" + esc(k) + "</dt><dd>" + esc(v) + "</dd></div>").join("");
  }

  function loadItem(item) {
    currentSlug = item.slug;
    currentItem = item;
    setActiveTab(item.slug);
    describe(item);
    fallback.hidden = true;
    loading.hidden = false;
    loadingText.textContent = "Loading " + item.title + "…";
    // viewer_glb is the flattened-colour export of the same scene (glTF cannot
    // carry procedural Blender shaders); the download button stays the original.
    const modelUrl = item.viewer_glb || item.downloads.glb;
    loader.load(
      modelUrl,
      (gltf) => {
        if (currentSlug !== item.slug) return;
        if (currentModel) {
          threeScene.remove(currentModel);
          disposeObject(currentModel);
        }
        currentModel = gltf.scene;
        threeScene.add(currentModel);
        currentFit = fitCamera(currentModel, item.viewer_focus);
        loading.hidden = true;
      },
      (ev) => {
        if (currentSlug !== item.slug) return;
        if (ev && ev.total) {
          loadingText.textContent = "Loading " + item.title + " … " + Math.round((ev.loaded / ev.total) * 100) + "%";
        }
      },
      (err) => {
        console.error("GLB load failed", err);
        if (currentSlug === item.slug) {
          fail("The 3D model could not be loaded in this browser. The rendered PNG above shows the same scene, and the .glb is available to download.");
        }
      }
    );
  }

  // tabs
  tabsEl.innerHTML = items.map((item, i) =>
    '<button type="button" class="viewer-tab' + (i === 0 ? " active" : "") + '" role="tab" data-slug="' + esc(item.slug) + '" aria-selected="' + (i === 0 ? "true" : "false") + '">' + esc(item.title) + "</button>"
  ).join("");
  $$(".viewer-tab", tabsEl).forEach((tab) => {
    tab.addEventListener("click", () => {
      const item = items.find((x) => x.slug === tab.getAttribute("data-slug"));
      if (item && item.slug !== currentSlug) loadItem(item);
    });
  });

  resetBtn.addEventListener("click", () => {
    if (currentModel) currentFit = fitCamera(currentModel, currentItem ? currentItem.viewer_focus : null);
  });

  renderer.setAnimationLoop(() => {
    controls.update();
    renderer.render(threeScene, camera);
  });

  loadItem(items[0]);

  // expose a tiny read-only hook for verification tools
  window.__STUDIO_VIEWER__ = {
    get ready() { return !!currentModel; },
    get slug() { return currentSlug; },
    get objects() { return currentModel ? currentModel.children.length : 0; },
    get info() {
      return {
        slug: currentSlug,
        renderer: renderer.info.render,
        memory: renderer.info.memory,
        camera: camera.position.toArray().map((n) => Number(n.toFixed(3))),
        target: controls.target.toArray().map((n) => Number(n.toFixed(3))),
        distance: currentFit ? Number(currentFit.distance.toFixed(3)) : null,
        autoRotate: controls.autoRotate,
      };
    },
  };
}

/* ------------------------------------------------------------------ boot */

async function boot() {
  initTheme();
  try {
    const res = await fetch("assets/scenes.json", { cache: "no-cache" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    initShowcase(data);
    initViewer(data);
  } catch (err) {
    console.error("Could not load scenes.json", err);
    const container = $("#scenes");
    if (container) container.innerHTML = '<div class="error-card">The scene data could not be loaded. Please refresh the page.</div>';
  }
}

boot();
