"use strict";
/* Сайт Kami: тот же ASCII-цветок, что в интро программы, но в холсте первого экрана.
   В конце слово «kami» остаётся и пульсирует. Клик — сразу к слову. */
(function () {
  const WORD = "kami";
  const GLYPHS = "kamikami*+:;=~";
  // seed — сердцевина собралась в жёлтое семечко; word..morph — семечко раскрывается в слово
  const T = { grow: 0.5, bloom: 2.6, spin: 3.9, seed: 5.0, word: 5.5, morph: 6.3, hold: 7.3, end: 7.9 };

  function runFlower(cv, onWord, opts = {}) {
    const box = cv.parentElement;

    const ctx = cv.getContext("2d");
    const glow = document.createElement("canvas");
    const gctx = glow.getContext("2d");
    let W, H, dpr, CW, CH, cols, rows;
    let seedCells = null, wordCells = null;   // семечко и слово (пересчитываются при смене размера)

    function resize() {
      dpr = window.devicePixelRatio || 1;
      W = box.clientWidth; H = box.clientHeight;
      for (const c of [cv, glow]) { c.width = W * dpr; c.height = H * dpr; }
      cv.style.width = W + "px"; cv.style.height = H + "px";
      CH = Math.max(6, Math.round(Math.min(H, W * 1.1) / 92));   // ячейка ≈ 1/92 экрана — плотный «пиксель»
      seedCells = wordCells = null;
      CW = Math.round(CH * 0.62);
      cols = Math.ceil(W / CW); rows = Math.ceil(H / CH);
    }
    resize();
    addEventListener("resize", resize);

    // ---------- модель розы ----------
    // слой: число лепестков, длина, ширина, раскрытие, изгиб кончика, сдвиг по кругу
    const LAYERS = [
      { n: 3, len: 0.62, w: 0.24, open: 0.10, curl: 0.10, off: 0.0 },
      { n: 4, len: 0.70, w: 0.30, open: 0.30, curl: 0.22, off: 0.7 },
      { n: 5, len: 0.80, w: 0.36, open: 0.55, curl: 0.35, off: 0.2 },
      { n: 5, len: 0.92, w: 0.42, open: 0.80, curl: 0.45, off: 0.85 },
      { n: 6, len: 1.05, w: 0.46, open: 1.00, curl: 0.55, off: 0.45 },
    ];
    const NU = 34, NV = 20;

    function petalPoint(L, phi, u, v, bloom) {
      const open = 0.06 + L.open * bloom;
      const th = open * (0.35 + 0.65 * u) + L.curl * bloom * u * u;   // угол от оси, кончик загибается наружу
      const len = L.len * (0.55 + 0.45 * bloom);
      const r = len * u * Math.sin(th) + 0.10 * (1 - u * 0.5);          // широкое основание-чашечка
      const y = len * u * Math.cos(th);
      // лепесток широкий и скруглённый на конце, как у розы
      const w = L.w * (0.45 + 0.55 * Math.sin(Math.min(1, u * 1.5) * Math.PI / 2)) * Math.sqrt(Math.max(0, 1 - Math.pow(u, 6))) * (0.6 + 0.4 * bloom);
      const cup = 0.35 * w * v * v;                                      // края лепестка отогнуты
      const c = Math.cos(phi), s = Math.sin(phi);
      return [c * (r + cup) - s * v * w, y, s * (r + cup) + c * v * w];
    }

    function buildPoints(bloom) {
      const pts = [];
      LAYERS.forEach((L, li) => {
        for (let i = 0; i < L.n; i++) {
          const phi = L.off + (i / L.n) * Math.PI * 2;
          const nu = Math.round(NU * (0.6 + L.len)), nv = Math.round(NV * (0.6 + L.w * 2.2));  // большие лепестки — гуще
          for (let a = 0; a <= nu; a++) {
            const u = a / nu;
            for (let b = 0; b <= nv; b++) {
              const v = (b / nv) * 2 - 1;
              const p = petalPoint(L, phi, u, v, bloom);
              const pu = petalPoint(L, phi, Math.min(1, u + 0.02), v, bloom);
              const pv = petalPoint(L, phi, u, Math.min(1, v + 0.04), bloom);
              const du = [pu[0] - p[0], pu[1] - p[1], pu[2] - p[2]];
              const dv = [pv[0] - p[0], pv[1] - p[1], pv[2] - p[2]];
              let n = [du[1] * dv[2] - du[2] * dv[1], du[2] * dv[0] - du[0] * dv[2], du[0] * dv[1] - du[1] * dv[0]];
              const nl = Math.hypot(n[0], n[1], n[2]) || 1;
              n = [n[0] / nl, n[1] / nl, n[2] / nl];
              // складки к основанию и к краям темнее, как на видео
              const edge = Math.max(Math.pow(Math.abs(v), 4), Math.pow(u, 5));   // светлая кромка лепестка
              const ao = (0.25 + 0.75 * Math.pow(u, 0.7)) * (0.75 + 0.25 * (li / 4));
              pts.push({ p, n, ao, edge, g: (li * 7 + i * 3 + a + b) % GLYPHS.length, core: false });
            }
          }
        }
      });
      // золотая сердцевина
      for (let i = 0; i < 260; i++) {
        const a = Math.random() * Math.PI * 2, r = Math.sqrt(Math.random()) * 0.11;
        pts.push({ p: [Math.cos(a) * r, 0.16 + 0.12 * bloom - r * 0.5, Math.sin(a) * r], n: [0, 1, 0], ao: 1, edge: 0, g: i % 4, core: true });
      }
      return pts;
    }

    // ---------- проекция в сетку символов ----------
    const LIGHT = (() => { const l = [-0.4, 0.8, -0.6]; const m = Math.hypot(...l); return l.map((x) => x / m); })();

    function rasterize(pts, spin, tilt, scale) {
      const zbuf = new Float32Array(cols * rows).fill(Infinity);
      const cell = new Array(cols * rows);
      const cs = Math.cos(spin), sn = Math.sin(spin), ct = Math.cos(tilt), st = Math.sin(tilt);
      const R = Math.min(W, H) * 0.36 * scale;
      const cx = W / 2, cy = H * 0.47;
      for (const q of pts) {
        let [x, y, z] = q.p;
        y -= 0.3;
        let x1 = x * cs + z * sn, z1 = -x * sn + z * cs;                // вращение вокруг оси Y
        let y2 = y * ct - z1 * st, z2 = y * st + z1 * ct;               // наклон к зрителю
        const f = 3.2 / (3.2 + z2);
        const sx = cx + x1 * R * f, sy = cy - y2 * R * f;
        const c = Math.floor(sx / CW), r = Math.floor(sy / CH);
        if (c < 0 || r < 0 || c >= cols || r >= rows) continue;
        const k = r * cols + c;
        if (z2 >= zbuf[k]) continue;
        zbuf[k] = z2;
        let [nx, ny, nz] = q.n;
        const nx1 = nx * cs + nz * sn, nz1 = -nx * sn + nz * cs;
        const ny2 = ny * ct - nz1 * st, nz2 = ny * st + nz1 * ct;
        const d = nx1 * LIGHT[0] + ny2 * LIGHT[1] + nz2 * LIGHT[2];
        const lam = d > 0 ? d : -d * 0.45;                                // тыльная сторона лепестка темнее
        const shade = q.core ? 0.7 + 0.3 * lam : (0.12 + 0.8 * lam) * q.ao + 0.55 * q.edge;
        cell[k] = { c, r, shade: Math.min(1, shade), g: q.g, core: q.core };
      }
      return cell.filter(Boolean);
    }

    // ---------- рисование ----------
    const LEVELS = 10;
    function color(shade, core, alpha = 1) {
      if (core) return `rgba(255,${190 + 50 * shade | 0},${70 + 60 * shade | 0},${alpha})`;
      const l = 0.10 + 0.82 * Math.pow(shade, 1.1);                     // розовый: от тёмной малины до почти белого
      return `hsla(${334 - 4 * shade},${90 - 30 * shade}%,${l * 92}%,${alpha})`;
    }

    function drawCells(cells, ox = 0) {
      ctx.font = `${CH}px "Cascadia Mono", Consolas, monospace`;
      ctx.textBaseline = "top";
      const buckets = new Map();
      for (const e of cells) {
        const key = (e.core ? "c" : "p") + Math.round(e.shade * LEVELS) + "|" + (e.a ?? 1).toFixed(2);
        if (!buckets.has(key)) buckets.set(key, []);
        buckets.get(key).push(e);
      }
      for (const [key, list] of buckets) {
        const e0 = list[0];
        ctx.fillStyle = color(Math.round(e0.shade * LEVELS) / LEVELS, e0.core, e0.a ?? 1);
        for (const e of list) {
          const ch = e.core ? WORD[e.g % 4] : GLYPHS[e.g];
          ctx.fillText(ch, (e.x ?? e.c * CW) + ox, e.y ?? e.r * CH);
        }
      }
    }

    function bloomPass(strength) {
      // свечение: размытая копия кадра поверх с аддитивным смешиванием
      gctx.setTransform(1, 0, 0, 1, 0, 0);
      gctx.clearRect(0, 0, glow.width, glow.height);
      gctx.filter = `blur(${Math.round(6 * dpr)}px)`;
      gctx.drawImage(cv, 0, 0);
      gctx.filter = "none";
      ctx.save();
      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.globalCompositeOperation = "lighter";
      ctx.globalAlpha = strength;
      ctx.drawImage(glow, 0, 0);
      ctx.drawImage(glow, 0, 0);
      ctx.restore();
    }

    function clear() {
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.fillStyle = "#000";                 // чисто чёрный: свечение складывается с фоном
      ctx.fillRect(0, 0, W, H);
    }

    // ---------- сцена ----------
    const ease = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));
    let lastBloom = -1, pts = null, particles = null, start = performance.now(), raf = 0, finished = false;
    let wordShown = false, visible = true;

    function frame(now) {
      const t = (now - start) / 1000;
      clear();
      if (t > T.morph + 0.5) particles = particles || [];   // после превращения — только слово
      if (!particles) {                              // до порыва ветра — живой цветок
        const bloom = ease((t - T.grow) / (T.bloom - T.grow));
        const q = Math.round(bloom * 40) / 40;
        if (q !== lastBloom) { pts = buildPoints(q); lastBloom = q; }
        const scale = 0.12 + 0.88 * ease(t / T.bloom);
        const spin = t * 0.9 + ease((t - T.bloom) / (T.spin - T.bloom)) * 2.2;
        const cells = rasterize(pts, spin, -0.15 - 0.3 * bloom, scale);   // камера смотрит сверху-сбоку
        if (t >= T.spin && !particles) particles = toParticles(cells);
        if (!particles) drawCells(cells);
      }
      if (particles) {
        const tw = t - T.spin;
        const live = [];
        for (const p of particles) {
          const lt = tw - p.delay;
          if (p.core) {                                                 // сердцевина стягивается в семечко
            const k = ease((t - T.spin - 0.4) / (T.seed - T.spin - 0.4));
            p.x = p.x0 + (W / 2 - p.x0) * k; p.y = p.y0 + (H / 2 - p.y0) * k;
            p.a = 1 - ease((t - T.seed + 0.15) / 0.3);
          } else if (lt > 0) {
            p.x = p.x0 + p.vx * lt + 18 * lt * lt * 60;
            p.y = p.y0 + p.vy * lt + Math.sin(lt * 6 + p.ph) * 10 * lt;
            p.a = Math.max(0, 1 - lt / p.life);
          } else { p.x = p.x0; p.y = p.y0; p.a = 1; }
          if (p.a > 0.02) live.push(p);
        }
        drawCells(live);
      }
      if (t >= T.seed - 0.2) drawSeedAndWord(t);
      bloomPass(t >= T.seed ? 1.0 : 1.15);
      if (t >= T.morph && !wordShown) { wordShown = true; onWord && onWord(); }
      raf = visible ? requestAnimationFrame(frame) : 0;
    }

    function toParticles(cells) {
      return cells.map((e) => {
        const x0 = e.c * CW, y0 = e.r * CH;
        return {
          ...e, x0, y0, core: e.core,
          delay: e.core ? 0 : 0.05 + (1 - x0 / W) * 0.55 + Math.random() * 0.25,   // правый край сдувает первым
          vx: 220 + Math.random() * 420, vy: -40 + Math.random() * 60,
          life: 0.5 + Math.random() * 0.6, ph: Math.random() * 6,
        };
      });
    }

    // ---------- семечко и слово из символов ----------

    function buildSeedAndWord() {
      const cx = Math.floor(cols / 2), cy = Math.floor(rows / 2);
      // слово: «kami» жирным шрифтом на маленьком холсте -> маска по ячейкам сетки
      const rowsTall = 13, S = 8;                      // маска рисуется в 8 раз крупнее и берётся центр ячейки
      const m = document.createElement("canvas");
      const mc = m.getContext("2d");
      const font = `700 ${rowsTall * S}px "Cascadia Mono", Consolas, monospace`;
      mc.font = font;
      m.width = Math.ceil(mc.measureText(WORD).width) + S * 2;
      m.height = Math.ceil(rowsTall * S * 1.25);
      mc.font = font;
      mc.textBaseline = "middle";
      mc.fillStyle = "#fff";
      mc.fillText(WORD, S, m.height / 2);
      const img = mc.getImageData(0, 0, m.width, m.height).data;
      wordCells = [];
      const cellW = 0.62 * S, wCols = Math.floor(m.width / cellW), hRows = Math.floor(m.height / S);
      for (let r = 0; r < hRows; r++) {
        for (let c = 0; c < wCols; c++) {
          const px = Math.floor((c + 0.5) * cellW), py = Math.floor((r + 0.5) * S);
          if (img[(py * m.width + px) * 4 + 3] > 100) {
            wordCells.push({ c: cx - Math.round(wCols / 2) + c, r: cy - Math.round(hRows / 2) + r, g: wordCells.length });
          }
        }
      }      // семечко: шар радиусом в несколько строк
      seedCells = [];
      const R = 3.2;
      for (let r = -4; r <= 4; r++) {
        for (let c = -7; c <= 7; c++) {
          const x = c * 0.62 / R, y = r / R;
          const d = x * x + y * y;
          if (d <= 1) seedCells.push({ c: cx + c, r: cy + r, nx: x, ny: y, nz: Math.sqrt(1 - d), g: seedCells.length });
        }
      }
    }

    function drawSeedAndWord(t) {
      if (!seedCells) buildSeedAndWord();
      const m = ease((t - T.word) / (T.morph - T.word));                 // 0 — семечко, 1 — слово
      const appear = ease((t - T.seed + 0.2) / 0.35);
      const pulse = 0.85 + 0.15 * Math.sin(t * 8);
      const la = t * 2.2, lx = Math.cos(la) * 0.6, ly = -0.5, lz = 0.6;  // свет вращается — шар «крутится»
      const out = [];
      if (m < 1) {
        for (const s of seedCells) {
          const lam = Math.max(0, s.nx * lx + s.ny * ly + s.nz * lz);
          out.push({ x: s.c * CW, y: s.r * CH, shade: Math.min(1, (0.35 + 0.75 * lam) * pulse), g: s.g,
                     core: true, a: appear * (1 - m) });
        }
      }
      if (m > 0) {
        // каждая буква-ячейка вылетает из случайной точки семечка и по пути меняет золото на лаванду
        for (const w of wordCells) {
          const s = seedCells[(w.g * 7) % seedCells.length];
          const k = ease((m - (w.g % 9) * 0.04) / 0.7);
          out.push({ x: (s.c + (w.c - s.c) * k) * CW, y: (s.r + (w.r - s.r) * k) * CH,
                     shade: 0.75 + 0.25 * Math.sin(t * 3 + w.c * 0.3), g: w.g, word: k, a: Math.min(1, m * 2) });
        }
      }
      drawGlyphs(out);
    }

    function drawGlyphs(list) {
      ctx.font = `${CH}px "Cascadia Mono", Consolas, monospace`;
      ctx.textBaseline = "top";
      for (const e of list) {
        if (e.a <= 0.01) continue;
        let col;
        if (e.word !== undefined) {                       // золото -> светлая лаванда
          const k = e.word;
          col = `rgba(${255 - 25 * k | 0},${200 + 25 * k | 0},${80 + 175 * k | 0},${e.a})`;
        } else {
          col = color(e.shade, true, e.a);
        }
        ctx.fillStyle = col;
        ctx.fillText(e.word !== undefined ? WORD[e.g % 4] : "kami*o@"[e.g % 7], e.x, e.y);
      }
    }
    function finish() { finished = true; cancelAnimationFrame(raf); }

    function skip() {                         // сразу к готовому слову
      if (wordShown) return;
      start = performance.now() - (T.morph + 0.6) * 1000;
      particles = [];
    }
    cv.addEventListener("click", skip);

    // пауза, когда первый экран не виден
    new IntersectionObserver(([e]) => {
      visible = e.isIntersecting;
      if (visible && !raf && !finished) raf = requestAnimationFrame(frame);
    }).observe(cv);

    if (opts.at !== undefined) {              // отладка: прокрутить до момента at и замереть
      let now = start;
      const _raf = window.requestAnimationFrame;
      window.requestAnimationFrame = () => 0;
      while ((now - start) / 1000 < opts.at) { now += 1000 / 30; frame(now); }
      window.requestAnimationFrame = _raf;
      raf = 0;
      return { replay() {} };
    }
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) skip();
    raf = requestAnimationFrame(frame);
    return {
      replay() {
        start = performance.now(); particles = null; lastBloom = -1; wordShown = false;
        if (!raf) raf = requestAnimationFrame(frame);
      },
    };
  }
  window.KamiFlower = runFlower;
})();
