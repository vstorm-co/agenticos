(() => {
  const stage = document.getElementById('stage');
  const params = new URLSearchParams(location.search);
  const NOTES = window.NOTES || null;
  if (params.has('presenter')) {
    // The presenter window shows notes for the step on screen and drives the deck in the opener.
    document.body.className = 'presenter';
    document.body.innerHTML = `<header><span id="pc"></span><span id="pt">00:00</span></header>
      <main><div id="pn" class="pnum"></div><h1 id="ph"></h1><div id="pnote"></div></main>
      <footer><button data-d="-1">← Back</button><div><small>Next</small><b id="px"></b></div><button data-d="1">Next →</button></footer>`;
    // Messages go to, and are taken from, the opening deck on this origin only ('/' = this page's origin).
    const send = delta => opener && opener.postMessage({deck: 'go', delta}, '/');
    document.querySelectorAll('button[data-d]').forEach(b => b.onclick = () => send(+b.dataset.d));
    addEventListener('keydown', e => {
      if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'].includes(e.key)) { e.preventDefault(); send(1); }
      if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(e.key)) { e.preventDefault(); send(-1); }
    });
    addEventListener('message', e => {
      if (e.source !== opener || e.origin !== location.origin) return;
      const m = e.data || {}; if (m.deck !== 'state') return;
      document.getElementById('pc').textContent = `${m.chapter || 'Start'} · slide ${m.slide} · step ${m.step}`;
      document.getElementById('pn').textContent = `${m.at + 1} / ${m.total}`;
      document.getElementById('ph').textContent = m.title;
      document.getElementById('pnote').replaceChildren(...String(m.note || 'No notes for this step.').split('\n').map(l => { const p = document.createElement('p'); p.textContent = l; return p; }));
      document.getElementById('px').textContent = m.next;
    });
    const t0 = Date.now();
    setInterval(() => { const s2 = Math.floor((Date.now() - t0) / 1000); document.getElementById('pt').textContent = `${String(Math.floor(s2 / 60)).padStart(2, '0')}:${String(s2 % 60).padStart(2, '0')}`; }, 1000);
    opener && opener.postMessage({deck: 'hello'}, '/');
    return;
  }
  const slides = [...stage.querySelectorAll('.slide')];
  const GAP = 56;
  let W, H, portrait;

  if (params.has('static')) document.documentElement.classList.add('static');
  // Clean frames for stills taken outside the deck: no chapter chip, counter, progress or controls.
  if (params.has('clean')) document.documentElement.classList.add('clean');
  // Bare frames drop the slide's own eyebrow and title, for a graphic placed under a heading elsewhere.
  if (params.has('bare')) document.documentElement.classList.add('bare');
  // Film frames: the recorder drives the deck, so the sound control and keyboard hints are not shown.
  if (params.has('film')) document.documentElement.classList.add('film');

  function fit() {
    portrait = innerHeight > innerWidth && !['static', 'clean', 'film', 'bare'].some(key => params.has(key));
    stage.classList.toggle('portrait', portrait);
    W = portrait ? 760 : 1920;
    H = portrait ? Math.max(1160, W * innerHeight / innerWidth) : 1080;
    stage.style.width = W + 'px';
    stage.style.height = H + 'px';
    const s = Math.min(innerWidth / W, innerHeight / H);
    // Centre the stage on the window's middle, then scale: a grid would pin an oversized stage to the left edge.
    stage.style.transform = `translate(-50%, -50%) scale(${s})`;
  }
  fit();

  // `@builder.instructions` is an area capture.mjs measured on that screen (media/areas.js), so a
  // recaptured screen moves its outlines and the camera with it.
  const resolve = text => text.replace(/@([\w-]+)\.(\w+)/g, (_, shot, key) => {
    const area = window.AREAS && window.AREAS[shot] && window.AREAS[shot][key];
    if (!area) { console.warn(`no area ${shot}.${key}`); return '0 0 1 1'; }
    return area.join(' ');
  });
  const parseMarks = text => resolve(text).split(';').map(m => m.trim()).filter(Boolean).map(m => m.split(/\s+/));

  // A shot slide's steps are its .step children; other slides step through their data-at reveals.
  const steps = [];
  slides.forEach((slide, si) => {
    const cards = [...slide.querySelectorAll(':scope > .step')];
    const reveals = [...slide.querySelectorAll('[data-at]')].filter(e => !e.classList.contains('step'));
    const max = Math.max(0, ...reveals.map(e => +e.dataset.at));
    const n = slide.classList.contains('shot') ? cards.length : max;
    for (let k = 0; k < Math.max(1, n); k++) steps.push([si, k]);
    const layers = [...slide.querySelectorAll('.layer')];
    if (slide.dataset.video) {
      const v = slide.querySelector('video');
      v.src = slide.dataset.video; v.poster = slide.dataset.poster || '';
    }
    if (!slide.classList.contains('shot')) return;
    // Numbered outlines for each overview step, drawn on the picture so they move with the camera.
    cards.forEach(step => {
      if (!step.dataset.marks) return;
      const box = document.createElement('div'); box.className = 'marks';
      parseMarks(step.dataset.marks).forEach(([num, x, y, w, h], i) => {
        const d = document.createElement('div'); d.className = 'mk';
        d.style.cssText = `left:${x * 100}%;top:${y * 100}%;width:${w * 100}%;height:${h * 100}%;--i:${i}`;
        d.innerHTML = `<b>${num}</b>`;
        box.append(d);
      });
      layers[+(step.dataset.img || 0)].querySelector('.cam').append(box);
      step._marks = box;
    });
    const mini = document.createElement('div'); mini.className = 'mini';
    mini.innerHTML = '<img alt=""><i></i>';
    slide.append(mini);
  });

  function freeArea(step) {
    if (portrait) {
      const y0 = step.offsetTop + step.offsetHeight + GAP;
      return {x0: 44, y0, w: W - 88, h: H - y0 - 82};
    }
    const card = step.querySelector('.card');
    const cw = card ? card.offsetWidth : 0;
    let x0 = 80, x1 = W - 80;
    const y0 = 110, y1 = H - 70;
    if (step.classList.contains('left')) x0 = 64 + cw + GAP;
    if (step.classList.contains('right')) x1 = W - 64 - cw - GAP;
    return {x0, y0, w: x1 - x0, h: y1 - y0};
  }

  function camera(slide, k) {
    const cards = [...slide.querySelectorAll(':scope > .step')];
    const step = cards[k]; if (!step) return;
    const layers = [...slide.querySelectorAll('.layer')];
    const li = +(step.dataset.img || 0);
    layers.forEach((l, i) => { l.classList.toggle('on', i === li); l.inert = i !== li; });
    cards.forEach(c => c._marks && c._marks.classList.toggle('on', c === step));
    const layer = layers[li], img = layer.querySelector('img');
    const mini = slide.querySelector('.mini');
    const place = () => {
      if (!slide.classList.contains('active') || !step.classList.contains('on')) return;
      const iw = img.naturalWidth, ih = img.naturalHeight; if (!iw) return;
      const s0 = Math.min(W / iw, H / ih), w0 = iw * s0, h0 = ih * s0;
      const ox = (W - w0) / 2, oy = (H - h0) / 2;
      Object.assign(layer.style, {left: ox + 'px', top: oy + 'px', width: w0 + 'px', height: h0 + 'px'});
      const cam = layer.querySelector('.cam'); cam.style.width = w0 + 'px'; cam.style.height = h0 + 'px';
      const spot = layer.querySelector('.spot');
      const f = resolve(step.dataset.focus || 'full');
      mini.classList.remove('on');
      if (f === 'full') {
        cam.style.transform = 'none'; cam.style.setProperty('--z', 1); spot.classList.remove('on'); return;
      }
      const overview = f === 'overview';
      const [fx, fy, fw, fh] = overview ? [0, 0, 1, 1] : f.split(/\s+/).map(Number);
      const a = freeArea(step);
      let z = Math.min(a.w / (fw * w0), a.h / (fh * h0));
      z = overview ? Math.min(z, 1) : Math.min(z, 2.6);
      const cx = (fx + fw / 2) * w0, cy = (fy + fh / 2) * h0;
      const Tx = (a.x0 + a.w / 2) - ox - z * cx, Ty = (a.y0 + a.h / 2) - oy - z * cy;
      cam.style.transform = `translate(${Tx}px,${Ty}px) scale(${z})`;
      cam.style.setProperty('--z', z);
      if (overview) { spot.classList.remove('on'); return; }
      Object.assign(spot.style, {left: fx * w0 - 8 / z + 'px', top: fy * h0 - 8 / z + 'px', width: fw * w0 + 16 / z + 'px', height: fh * h0 + 16 / z + 'px'});
      spot.dataset.n = step.dataset.n || '';
      spot.classList.add('on');
      if (portrait) return;
      // The minimap keeps the whole screen in view while the camera is close.
      mini.querySelector('img').src = img.src;
      Object.assign(mini.querySelector('i').style, {left: fx * 100 + '%', top: fy * 100 + '%', width: fw * 100 + '%', height: fh * 100 + '%'});
      // The minimap sits beside the card (below it, or above when there is no room), never over the zoomed screen.
      const width = Math.min(300, step.offsetWidth);
      const height = width * ih / iw;
      // Use layout coordinates to avoid measuring the card part-way through a transition.
      const top = step.classList.contains('mid') ? (H - step.offsetHeight) / 2 : step.offsetTop;
      let y = top + step.offsetHeight + 20;
      if (y + height > H - 50) y = top - height - 20;
      if (y < 96) return;
      Object.assign(mini.style, {left: step.offsetLeft + 'px', top: y + 'px', width: width + 'px'});
      mini.classList.add('on');
    };
    if (img.complete && img.naturalWidth) place(); else img.addEventListener('load', place, {once: true});
  }

  // A recording's "follow along" list highlights the stage the video is showing.
  stage.querySelectorAll('.watch[data-cues]').forEach(list => {
    const cues = list.dataset.cues.split(/\s+/).map(Number);
    const items = [...list.children];
    const video = list.closest('.slide').querySelector('video');
    const mark = () => {
      let n = 0; cues.forEach((t, i) => { if (video.currentTime >= t) n = i; });
      items.forEach((li, i) => { li.classList.toggle('on', i === n); li.classList.toggle('past', i < n); });
    };
    video.addEventListener('timeupdate', mark); video.addEventListener('seeked', mark); mark();
  });

  const sound = document.getElementById('sound');
  let muted = true;
  function setSound() {
    stage.querySelectorAll('video').forEach(v => v.muted = muted);
    sound.querySelector('span').textContent = muted ? 'Sound off · M' : 'Sound on · M';
    sound.querySelector('svg').outerHTML = muted ? '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4.702a.7.7 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.7.7 0 0 0 11 19.298z"/><path d="m16.5 14.5 5-5"/><path d="m16.5 9.5 5 5"/></svg>' : '<svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M11 4.702a.705.705 0 0 0-1.203-.498L6.413 7.587A1.4 1.4 0 0 1 5.416 8H3a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h2.416a1.4 1.4 0 0 1 .997.413l3.383 3.384A.705.705 0 0 0 11 19.298z"/><path d="M16 9a5 5 0 0 1 0 6"/><path d="M19.364 18.364a9 9 0 0 0 0-12.728"/></svg>';
  }
  sound.addEventListener('click', () => { muted = !muted; setSound(); });

  let at = -1, current = -1;
  function go(i) {
    i = Math.max(0, Math.min(steps.length - 1, i));
    const [si, k] = steps[i];
    const changedSlide = si !== current;
    if (changedSlide) {
      slides.forEach((s, j) => {
        s.inert = j !== si;
        s.classList.toggle('active', j === si);
        s.classList.toggle('before', j < si);
        const v = s.querySelector('video');
        if (v) { if (j === si) { v.currentTime = 0; v.muted = muted; v.play().catch(() => {}); } else v.pause(); }
      });
      const slide = slides[si];
      document.getElementById('chip-chapter').textContent = slide.dataset.chapter || '';
      stage.classList.toggle('hide-chrome', slide.dataset.chrome === 'off');
      document.getElementById('chip-chapter').hidden = slide.dataset.chrome === 'off';
      sound.classList.toggle('on', !!slide.dataset.video);
      current = si;
    }
    const slide = slides[si];
    slide.querySelectorAll('[data-at]').forEach(e => e.classList.toggle('shown', +e.dataset.at <= k + 1));
    slide.querySelectorAll(':scope > .step').forEach((e, j) => {
      const on = slide.classList.contains('shot') ? j === k : +(e.dataset.at || 0) <= k + 1;
      e.classList.toggle('on', on);
      e.inert = !on;
    });
    if (slide.classList.contains('shot')) camera(slide, k);
    else if (portrait) {
      const reveal = slide.querySelector('[data-at="' + (k + 1) + '"]');
      if (changedSlide || !k) slide.scrollTop = 0;
      else if (reveal) {
        const offset = reveal.getBoundingClientRect().top - slide.getBoundingClientRect().top;
        slide.scrollTop += offset * W / stage.getBoundingClientRect().width - 26;
      }
    }
    document.getElementById('chip-count').textContent = `${String(si + 1).padStart(2, '0')} / ${slides.length}`;
    segs.forEach(seg => {
      const done = Math.max(0, Math.min(seg.count, i + 1 - seg.start));
      seg.fill.style.width = `${done / seg.count * 100}%`;
      seg.el.classList.toggle('cur', i >= seg.start && i < seg.start + seg.count);
    });
    stage.querySelectorAll('.dots').forEach(d => d.remove());
    if (slide.classList.contains('shot')) {
      const n = slide.querySelectorAll(':scope > .step').length;
      if (n > 1) {
        const dots = document.createElement('div'); dots.className = 'dots';
        dots.innerHTML = Array.from({length: n}, (_, j) => `<i class="${j === k ? 'on' : j < k ? 'past' : ''}"></i>`).join('');
        slide.append(dots);
      }
    }
    if (presenter && !presenter.closed) presenter.postMessage({deck: 'state', at: i, ...describe(i)}, '/');
    at = i;
    // Keeping the step in the address is a convenience: a page shown through a previewer (another origin in its
    // <base>, a rewritten location) may refuse it, and the deck must go on without it.
    try { history.replaceState(null, '', `${location.href.split('#')[0]}#${si + 1}.${k + 1}`); } catch { /* address stays */ }
  }

  function fromHash() {
    const m = location.hash.match(/^#(\d+)(?:\.(\d+))?/);
    if (!m) return 0;
    const si = +m[1] - 1, k = (+m[2] || 1) - 1;
    const i = steps.findIndex(([a, b]) => a === si && b === k);
    return i < 0 ? 0 : i;
  }

  const segs = [];
  (() => {
    const bar = document.getElementById('bar'); bar.innerHTML = '';
    let key = null, seg = null;
    steps.forEach(([si], i) => {
      const ch = (slides[si].dataset.chapter || '').slice(0, 2);
      const k2 = /^\d\d$/.test(ch) ? ch : 'intro';
      if (k2 !== key) {
        key = k2;
        const el = document.createElement('div'); el.className = 'seg';
        el.innerHTML = '<i></i>'; bar.append(el);
        seg = {el, fill: el.firstChild, start: i, count: 0}; segs.push(seg);
      }
      seg.count++;
    });
    segs.forEach(sg => sg.el.style.flex = sg.count);
  })();

  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  function titleOf(slide) {
    if (slide.dataset.title) return slide.dataset.title;
    const h = slide.querySelector('h1, .pad h2, .step h3');
    if (h) return clean(h.textContent);
    if (slide.classList.contains('divider')) return clean(slide.querySelector('.ag.cur .t')?.textContent);
    return clean(slide.querySelector('.eyebrow')?.textContent);
  }
  function describe(i) {
    const [si, k] = steps[i];
    const slide = slides[si];
    const stepTitle = (s, kk) => {
      const st = s.classList.contains('shot') ? s.querySelectorAll(':scope > .step')[kk] : null;
      return clean(st?.querySelector('h3')?.textContent) || titleOf(s);
    };
    const id = titleOf(slide);
    const note = NOTES ? (NOTES[id] && (NOTES[id][k + 1] || NOTES[id]['*'])) || '' : '';
    const next = steps[i + 1];
    return {slide: si + 1, step: k + 1, total: steps.length, chapter: slide.dataset.chapter || '',
            title: stepTitle(slide, k), note, next: next ? stepTitle(slides[next[0]], next[1]) : 'End'};
  }
  const jump = document.createElement('dialog');
  jump.id = 'jump';
  jump.setAttribute('aria-label', 'All slides');
  (() => {
    const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
    const jw = el('div', 'jw'), jh = el('div', 'jh'), jc = el('div', 'jc');
    const close = el('button', null, 'Close ×');
    close.type = 'button';
    close.addEventListener('click', () => jump.close());
    jh.append(el('span', null, 'All slides'), close);
    jw.append(jh, jc);
    let lastCh = null, list = null;
    slides.forEach((slide, si) => {
      const ch = slide.dataset.chapter || (slide.classList.contains('closing') ? 'Close' : 'Start');
      if (ch !== lastCh) { jc.append(el('h4', null, ch)); list = el('ol'); jc.append(list); lastCh = ch; }
      const li = el('li');
      const link = el('button'); link.type = 'button'; link.dataset.slide = String(si);
      link.append(el('span', null, String(si + 1).padStart(2, '0')), document.createTextNode(titleOf(slide) || '—'));
      li.append(link); list.append(li);
    });
    jump.append(jw);
    document.body.append(jump);
    jump.addEventListener('click', e => {
      const li = e.target.closest('button[data-slide]');
      if (li) { go(steps.findIndex(([a]) => a === +li.dataset.slide)); toggleJump(false); }
      else if (e.target === jump) toggleJump(false);
      e.stopPropagation();
    });
  })();
  function toggleJump(on = !jump.open) {
    if (!on) { jump.close(); return; }
    jump.showModal();
    jump.querySelector('[data-slide="' + current + '"]').focus();
  }
  stage.querySelector('.start').addEventListener('click', () => go(1));
  stage.querySelectorAll('.open-index').forEach(button => button.addEventListener('click', () => toggleJump(true)));
  stage.querySelectorAll('.ag[data-goto]').forEach(row => row.addEventListener('click', e => {
    e.stopPropagation();
    const si = slides.findIndex(s => s.classList.contains('divider') && (s.dataset.chapter || '').startsWith('0' + row.dataset.goto));
    if (si >= 0) go(steps.findIndex(([a]) => a === si));
  }));

  let presenter = null;
  addEventListener('message', e => {
    if (!presenter || e.source !== presenter || e.origin !== location.origin) return;
    const m = e.data || {};
    if (m.deck === 'go') go(at + (+m.delta || 0));
    if (m.deck === 'hello') presenter.postMessage({deck: 'state', at, ...describe(at)}, '/');
  });

  addEventListener('keydown', e => {
    if (e.key === 'o' || e.key === 'O' || e.key === 'g' || e.key === 'G') { toggleJump(); return; }
    if (e.key === 'Escape') { toggleJump(false); return; }
    if ((e.key === 'p' || e.key === 'P') && NOTES) { presenter = open(location.href.split('#')[0].split('?')[0] + '?presenter', 'guided-presenter', 'width=900,height=700'); return; }
    if (jump.open || e.altKey || e.ctrlKey || e.metaKey) return;
    if ([' ', 'Enter'].includes(e.key) && e.target.closest('button, a')) return;
    const next = ['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'], prev = ['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'];
    if (next.includes(e.key)) { e.preventDefault(); go(at + 1); }
    else if (prev.includes(e.key)) { e.preventDefault(); go(at - 1); }
    else if (e.key === 'Home') go(0);
    else if (e.key === 'End') go(steps.length - 1);
    else if (e.key === 'f' || e.key === 'F') { document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen(); }
    else if (e.key === 'm' || e.key === 'M') { muted = !muted; setSound(); }
  });
  stage.addEventListener('click', e => { if (e.target.closest('button, a') || window.getSelection()?.isCollapsed === false) return; const r = stage.getBoundingClientRect(); go(at + (e.clientX - r.left < r.width / 3 ? -1 : 1)); });
  let tx = null, ty = 0;
  addEventListener('touchstart', e => { tx = !jump.open && e.touches.length === 1 ? e.touches[0].clientX : null; ty = e.touches[0].clientY; }, {passive: true});
  addEventListener('touchend', e => { if (tx === null) return; const d = e.changedTouches[0].clientX - tx; if (Math.abs(d) > Math.max(40, Math.abs(e.changedTouches[0].clientY - ty))) go(at + (d < 0 ? 1 : -1)); tx = null; });
  addEventListener('hashchange', () => { const i = fromHash(); if (i !== at) go(i); });

  document.body.dataset.steps = steps.map(([a, b]) => `${a + 1}.${b + 1}`).join(' ');
  go(fromHash());
  function refit() {
    fit();
    const slide = slides[current];
    if (slide.classList.contains('shot')) camera(slide, steps[at][1]);
  }
  addEventListener('resize', refit);
  document.fonts.ready.then(refit);
})();
