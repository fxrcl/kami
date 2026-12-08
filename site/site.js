"use strict";
(function () {
  const cfg = window.KAMI_SITE || {};
  document.querySelectorAll(".js-download").forEach((a) => { a.href = cfg.download || "#"; a.setAttribute("download", ""); });
  document.querySelectorAll(".js-version").forEach((e) => (e.textContent = "v" + (cfg.version || "")));
  document.querySelectorAll(".js-size").forEach((e) => (e.textContent = cfg.size || ""));
  document.querySelectorAll(".js-repo").forEach((a) => (a.href = cfg.repo || "#"));
  document.querySelectorAll(".js-author").forEach((a) => { a.href = cfg.author || a.href; a.target = "_blank"; a.rel = "noopener"; });

  // фон: еле заметное поле символов, как в программе
  function paintBackground() {
    const cv = document.getElementById("bg"), dpr = devicePixelRatio || 1;
    cv.width = innerWidth * dpr; cv.height = innerHeight * dpr;
    const ctx = cv.getContext("2d");
    ctx.scale(dpr, dpr);
    ctx.font = '12px "Cascadia Mono", Consolas, monospace';
    ctx.textBaseline = "top";
    const chars = ".·:;+*kami";
    let seed = 7;
    const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
    for (let y = 0; y < innerHeight; y += 16) {
      for (let x = 0; x < innerWidth; x += 9) {
        const r = rnd();
        if (r > 0.14) continue;
        ctx.fillStyle = r < 0.01 ? "rgba(179,140,255,.16)" : "rgba(226,218,240,.04)";
        ctx.fillText(chars[(rnd() * chars.length) | 0], x, y);
      }
    }
  }
  paintBackground();
  addEventListener("resize", paintBackground);

  // первый экран: цветок -> семечко -> «kami», затем подпись и кнопка
  const text = document.getElementById("hero-text");
  const params = new URLSearchParams(location.search);
  const at = params.has("at") ? +params.get("at") : undefined;     // отладка кадров: ?at=секунды
  const flower = window.KamiFlower(document.getElementById("flower"), () => text.classList.add("on"),
                                   at !== undefined ? { at } : {});
  if (at !== undefined && at >= 6.3) text.classList.add("on");
  document.getElementById("replay").addEventListener("click", () => {
    text.classList.remove("on");
    flower.replay();
  });
})();
