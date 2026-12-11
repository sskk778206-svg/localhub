// 로컬허브 가상 사무실: 서버 이벤트(SSE)를 받아 직원들이 움직이는 모습을 그립니다.
(() => {
  const canvas = document.getElementById("office");
  const ctx = canvas.getContext("2d");
  const W = canvas.width, H = canvas.height;
  const CORRIDOR_Y = 318;
  const FONT = '"Pretendard","Apple SD Gothic Neo","Malgun Gothic","Noto Sans KR",sans-serif';

  // ---------- 사무실 배치 ----------
  const ROOMS = {
    ceo:       { x: 16,  y: 16,  w: 300, h: 196, label: "👔 대표실",          floor: "#efe6d2", wall: "#c9b48a" },
    research:  { x: 332, y: 16,  w: 340, h: 196, label: "🔎 리서치 에이전시",   floor: "#e3ecf3", wall: "#7fa3c2", color: "#4a7fb0" },
    marketing: { x: 688, y: 16,  w: 336, h: 196, label: "📣 마케팅 에이전시",   floor: "#f6e4e4", wall: "#d08a8a", color: "#c45a5a" },
    planning:  { x: 16,  y: 428, w: 320, h: 196, label: "🗂️ 기획전략 에이전시", floor: "#efe9f6", wall: "#9c86c2", color: "#7a5fb0" },
    dev:       { x: 352, y: 428, w: 320, h: 196, label: "💻 개발 에이전시",     floor: "#e4f1e6", wall: "#79ad86", color: "#3f8a55" },
    meeting:   { x: 688, y: 428, w: 336, h: 196, label: "🤝 회의실", floor: "#f2efe6", wall: "#b5ab92" },
  };
  const AGENCY_KEYS = ["research", "marketing", "planning", "dev"];
  const CHIEF_DESK = { x: 520, y: 316 }; // 비서실장 좌석 (책상 앞면은 +12)
  const MEETING_TABLE = { x: 856, y: 534 };

  // 책상 좌석(직원이 앉는 자리). 직원 위치 = 의자, 책상은 그 위쪽에 그립니다.
  function seatsOf(room) {
    const r = ROOMS[room];
    return [
      { x: r.x + r.w * 0.30, y: r.y + 138 },
      { x: r.x + r.w * 0.70, y: r.y + 138 },
    ];
  }

  const PEOPLE = [];
  const HELPERS = new Map();
  const deptState = {};
  const STATE_LABEL = { idle: "대기", assigned: "지시 받음", working: "작업 중", done: "완료" };

  function person(opts) {
    const p = Object.assign({
      x: 0, y: 0, home: null, queue: [], bubble: null, icon: null,
      working: false, carrying: false, walkT: 0, moving: false, face: 1,
      skin: "#f2cfa5", hair: "#3b2b22", shirt: "#888", name: "",
      speed: 230, idleTimer: 2 + Math.random() * 6,
    }, opts);
    p.home = p.home || { x: p.x, y: p.y };
    PEOPLE.push(p);
    return p;
  }

  const ceo = person({ x: 166, y: 128, name: "대표", shirt: "#3a3a48", hair: "#1f1b18", role: "ceo", seated: true });
  const chief = person({ x: CHIEF_DESK.x, y: CHIEF_DESK.y, name: "비서실장", shirt: "#2f6f5e", hair: "#2a201b", role: "chief" });

  const staff = {};
  const HAIRS = ["#3b2b22", "#6b4a2f", "#1f1b18", "#8a5a3a", "#2c2c2c"];
  const STAFF_NAMES = {
    research: ["리서치팀장", "조사원"], marketing: ["마케팅팀장", "카피라이터"],
    planning: ["기획팀장", "기획자"], dev: ["개발팀장", "개발자"],
  };
  AGENCY_KEYS.forEach((key, i) => {
    staff[key] = seatsOf(key).map((s, j) => person({
      x: s.x, y: s.y, name: STAFF_NAMES[key][j], shirt: ROOMS[key].color,
      hair: HAIRS[(i * 2 + j) % HAIRS.length], role: "staff", dept: key, lead: j === 0,
    }));
    deptState[key] = "idle";
  });
  const lead = (key) => staff[key] && staff[key][0];

  // ---------- 행동 큐 ----------
  function endPos(p) {
    for (let i = p.queue.length - 1; i >= 0; i--) if (p.queue[i].t === "move") return p.queue[i];
    return p;
  }
  function moveTo(p, x, y) {
    // 다른 방으로 갈 때는 복도를 거쳐 이동합니다.
    const from = endPos(p);
    const fromRoom = roomAt(from.x, from.y), toRoom = roomAt(x, y);
    if (fromRoom !== toRoom) {
      if (fromRoom !== "hall") {
        const dx = ROOMS[fromRoom].x + ROOMS[fromRoom].w / 2;
        p.queue.push({ t: "move", x: dx, y: from.y }, { t: "move", x: dx, y: CORRIDOR_Y });
      }
      if (toRoom !== "hall") {
        const dx = ROOMS[toRoom].x + ROOMS[toRoom].w / 2;
        p.queue.push({ t: "move", x: dx, y: CORRIDOR_Y }, { t: "move", x: dx, y });
      }
    }
    p.queue.push({ t: "move", x, y });
  }
  function say(p, text, ms = 2600) { p.queue.push({ t: "say", text, ms }); }
  function wait(p, ms) { p.queue.push({ t: "wait", ms }); }
  function call(p, fn) { p.queue.push({ t: "call", fn }); }
  function goHome(p) { moveTo(p, p.home.x, p.home.y); }
  function bubble(p, text, ms = 3000) { p.bubble = { text, until: performance.now() + ms }; }

  function roomAt(x, y) {
    for (const [k, r] of Object.entries(ROOMS)) if (x >= r.x && x <= r.x + r.w && y >= r.y && y <= r.y + r.h) return k;
    return "hall";
  }

  function update(p, dt) {
    const a = p.queue[0];
    p.moving = false;
    if (a) {
      if (a.t === "move") {
        const dx = a.x - p.x, dy = a.y - p.y, d = Math.hypot(dx, dy);
        const step = p.speed * dt;
        if (d <= step) { p.x = a.x; p.y = a.y; p.queue.shift(); }
        else { p.x += dx / d * step; p.y += dy / d * step; p.moving = true; if (Math.abs(dx) > 1) p.face = dx > 0 ? 1 : -1; }
      } else if (a.t === "say") { bubble(p, a.text, a.ms); a.t = "wait"; a.ms = Math.min(a.ms, 1400); }
      else if (a.t === "wait") { a.ms -= dt * 1000; if (a.ms <= 0) p.queue.shift(); }
      else if (a.t === "call") { p.queue.shift(); a.fn(); }
    } else if (!p.working && !p.seated && !busyNow()) {
      // 한가할 때 자리 주변을 어슬렁거립니다.
      p.idleTimer -= dt;
      if (p.idleTimer <= 0) {
        p.idleTimer = 4 + Math.random() * 8;
        const r = ROOMS[roomAt(p.home.x, p.home.y)];
        const nx = clamp(p.home.x + (Math.random() - 0.5) * 90, r ? r.x + 30 : 0, r ? r.x + r.w - 30 : W);
        const ny = clamp(p.home.y + Math.random() * 40, r ? r.y + 110 : 0, r ? r.y + r.h - 20 : H);
        p.queue.push({ t: "move", x: nx, y: ny }, { t: "wait", ms: 1500 + Math.random() * 2000 }, { t: "move", x: p.home.x, y: p.home.y });
      }
    }
    if (p.moving) p.walkT += dt * 10;
  }
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  let isBusy = false;
  const busyNow = () => isBusy;

  // ---------- 그리기 ----------
  function roundRect(x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
    ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
  }

  function drawFloor() {
    ctx.fillStyle = "#e6e0d2"; ctx.fillRect(0, 0, W, H);
    // 복도 바닥 무늬
    ctx.fillStyle = "#dcd5c4";
    for (let x = 0; x < W; x += 40) for (let y = 220; y < 420; y += 40) if (((x + y) / 40) % 2 === 0) ctx.fillRect(x, y, 40, 40);
    for (const [key, r] of Object.entries(ROOMS)) {
      ctx.fillStyle = r.floor; roundRect(r.x, r.y, r.w, r.h, 12); ctx.fill();
      ctx.lineWidth = 4; ctx.strokeStyle = r.wall; ctx.stroke();
      // 문 (복도 쪽)
      const doorY = r.y < 200 ? r.y + r.h : r.y;
      ctx.fillStyle = r.floor; ctx.fillRect(r.x + r.w / 2 - 28, doorY - 3, 56, 6);
      // 이름표
      ctx.font = `600 14px ${FONT}`; ctx.fillStyle = "#3d3a33"; ctx.textAlign = "left";
      ctx.fillText(r.label, r.x + 14, r.y + 24);
      if (deptState[key]) {
        const s = deptState[key];
        const tag = STATE_LABEL[s];
        ctx.font = `12px ${FONT}`;
        const tw = ctx.measureText(tag).width + 14;
        ctx.fillStyle = s === "working" ? "#f6c46a" : s === "done" ? "#9ccfb5" : s === "assigned" ? "#f3dca9" : "#e3ddcf";
        roundRect(r.x + r.w - tw - 12, r.y + 10, tw, 20, 10); ctx.fill();
        ctx.fillStyle = "#3d3a33"; ctx.fillText(tag, r.x + r.w - tw - 5, r.y + 24);
      }
    }
    // 화분과 소품
    plant(300, 236); plant(740, 236); plant(300, 400); plant(990, 400); plant(40, 236);
  }

  function plant(x, y) {
    ctx.fillStyle = "#a0714f"; roundRect(x - 9, y, 18, 16, 3); ctx.fill();
    ctx.fillStyle = "#4f8f5a";
    for (const [dx, dy, r] of [[0, -8, 10], [-8, -2, 7], [8, -2, 7]]) { ctx.beginPath(); ctx.arc(x + dx, y + dy, r, 0, Math.PI * 2); ctx.fill(); }
  }

  // 책상: yFront는 책상 앞면. 좌석에 앉은 직원은 책상 뒤에 앉아 상반신만 보입니다.
  function desk(x, yFront, w, color, glow, label) {
    const top = yFront - 26;
    ctx.fillStyle = "rgba(0,0,0,.10)"; roundRect(x - w / 2 + 3, top + 4, w, 26, 5); ctx.fill();
    ctx.fillStyle = color; roundRect(x - w / 2, top, w, 26, 5); ctx.fill();
    ctx.fillStyle = "rgba(255,255,255,.18)"; ctx.fillRect(x - w / 2 + 4, top + 3, w - 8, 3);
    // 노트북 뒷면
    ctx.fillStyle = "#3a3d45"; roundRect(x - 15, top - 12, 30, 15, 3); ctx.fill();
    ctx.fillStyle = glow ? "#9fe0ff" : "#6d7482"; ctx.beginPath(); ctx.arc(x, top - 5, 2.5, 0, Math.PI * 2); ctx.fill();
    if (glow) { ctx.fillStyle = "rgba(159,224,255,.25)"; ctx.beginPath(); ctx.ellipse(x, top - 12, 22, 7, 0, 0, Math.PI * 2); ctx.fill(); }
    // 서류 더미
    ctx.fillStyle = "#fbfaf5"; ctx.fillRect(x + w / 2 - 20, top + 6, 12, 9); ctx.fillRect(x + w / 2 - 19, top + 4, 12, 9);
    if (label) { ctx.fillStyle = "#fff"; ctx.font = `600 11px ${FONT}`; ctx.textAlign = "center"; ctx.fillText(label, x, yFront - 6); }
  }

  function furniture() {
    const list = [
      { y: 140, draw: () => desk(166, 140, 116, "#7a5236", false, "CEO") },
      { y: CHIEF_DESK.y + 12, draw: () => desk(CHIEF_DESK.x, CHIEF_DESK.y + 12, 128, "#5d7d6f", chief.working, "비서실장") },
      { y: MEETING_TABLE.y, draw: () => {
        ctx.fillStyle = "rgba(0,0,0,.08)"; ctx.beginPath(); ctx.ellipse(MEETING_TABLE.x + 3, MEETING_TABLE.y + 4, 92, 34, 0, 0, Math.PI * 2); ctx.fill();
        ctx.fillStyle = HELPERS.size ? "#c79a62" : "#b9a27e";
        ctx.beginPath(); ctx.ellipse(MEETING_TABLE.x, MEETING_TABLE.y, 92, 34, 0, 0, Math.PI * 2); ctx.fill();
      } },
    ];
    AGENCY_KEYS.forEach((key) => seatsOf(key).forEach((st, j) => {
      list.push({ y: st.y + 12, draw: () => desk(st.x, st.y + 12, 78, "#c49a6c", staff[key][j].working) });
    }));
    return list;
  }

  function drawLabel(p, now) {
    const bob = p.moving ? Math.abs(Math.sin(p.walkT)) * 3 : 0;
    ctx.font = `600 11px ${FONT}`; ctx.textAlign = "center";
    ctx.fillStyle = "rgba(255,255,255,.88)"; const nw = ctx.measureText(p.name).width + 8;
    roundRect(p.x - nw / 2, p.y + 16, nw, 15, 7); ctx.fill();
    ctx.fillStyle = "#3d3a33"; ctx.fillText(p.name, p.x, p.y + 27);
    if (p.working && !p.moving && !p.bubble) {
      const dots = ".".repeat(1 + Math.floor(now / 400) % 3);
      ctx.font = `600 12px ${FONT}`; ctx.fillStyle = "#9a5a00"; ctx.fillText(`작업 중${dots}`, p.x, p.y - bob - 58);
    }
  }

  function drawPerson(p, now) {
    const sitting = (p.working || p.seated) && !p.moving;
    const bob = p.moving ? Math.abs(Math.sin(p.walkT)) * 3 : 0;
    const x = p.x, y = p.y - bob;
    ctx.save();
    // 그림자
    ctx.fillStyle = "rgba(0,0,0,.15)"; ctx.beginPath(); ctx.ellipse(p.x, p.y + 2, 12, 4, 0, 0, Math.PI * 2); ctx.fill();
    // 다리
    ctx.strokeStyle = "#3a3a44"; ctx.lineWidth = 4; ctx.lineCap = "round";
    if (sitting) {
      ctx.beginPath(); ctx.moveTo(x - 4, y - 6); ctx.lineTo(x - 5, y); ctx.moveTo(x + 4, y - 6); ctx.lineTo(x + 5, y); ctx.stroke();
    } else {
      const s = p.moving ? Math.sin(p.walkT) * 5 : 0;
      ctx.beginPath(); ctx.moveTo(x - 3, y - 8); ctx.lineTo(x - 3 + s, y); ctx.moveTo(x + 3, y - 8); ctx.lineTo(x + 3 - s, y); ctx.stroke();
    }
    // 몸
    ctx.fillStyle = p.shirt; roundRect(x - 10, y - 30, 20, 24, 7); ctx.fill();
    // 팔 (작업 중이면 타자 치는 동작)
    ctx.strokeStyle = p.shirt; ctx.lineWidth = 5;
    if (p.working && !p.moving) {
      const t = Math.sin(now / 90 + p.x) * 2;
      ctx.beginPath(); ctx.moveTo(x - 9, y - 24); ctx.lineTo(x - 7, y - 34 + t); ctx.moveTo(x + 9, y - 24); ctx.lineTo(x + 7, y - 34 - t); ctx.stroke();
    } else {
      const s = p.moving ? Math.sin(p.walkT) * 4 : 0;
      ctx.beginPath(); ctx.moveTo(x - 10, y - 26); ctx.lineTo(x - 12, y - 14 + s); ctx.moveTo(x + 10, y - 26); ctx.lineTo(x + 12, y - 14 - s); ctx.stroke();
    }
    // 머리
    ctx.fillStyle = p.skin; ctx.beginPath(); ctx.arc(x, y - 40, 10, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = p.hair; ctx.beginPath(); ctx.arc(x, y - 43, 10, Math.PI * 1.05, Math.PI * 1.95); ctx.fill();
    ctx.fillRect(x - 10, y - 45, 20, 4);
    // 눈
    ctx.fillStyle = "#2b2a27";
    const blink = Math.sin(now / 1700 + p.x) > 0.97;
    if (!blink) { ctx.fillRect(x - 4 + p.face, y - 40, 2, 3); ctx.fillRect(x + 2 + p.face, y - 40, 2, 3); }
    // 들고 가는 서류
    if (p.carrying) {
      const hx = x + 14 * p.face, hy = y - 22;
      ctx.fillStyle = "#fff"; ctx.strokeStyle = "#aaa"; ctx.lineWidth = 1;
      ctx.save(); ctx.translate(hx, hy); ctx.rotate(0.15 * p.face); ctx.fillRect(-7, -9, 14, 18); ctx.strokeRect(-7, -9, 14, 18);
      ctx.fillStyle = "#bbb"; for (let i = 0; i < 4; i++) ctx.fillRect(-4, -5 + i * 4, 8, 1.5); ctx.restore();
    }
    ctx.restore();
  }

  function wrapText(text, maxW) {
    const lines = []; let line = "";
    for (const ch of text) {
      if (ch === "\n") { lines.push(line); line = ""; continue; }
      if (ctx.measureText(line + ch).width > maxW) { lines.push(line); line = ch; } else line += ch;
    }
    if (line) lines.push(line);
    return lines.slice(0, 3).map((l, i, arr) => (i === 2 && lines.length > 3 ? l.slice(0, -1) + "…" : l));
  }

  function drawBubble(p, now) {
    if (!p.bubble) return;
    if (now > p.bubble.until) { p.bubble = null; return; }
    ctx.font = `13px ${FONT}`;
    const lines = wrapText(p.bubble.text, 190);
    const w = Math.max(...lines.map((l) => ctx.measureText(l).width)) + 18;
    const h = lines.length * 17 + 12;
    let bx = clamp(p.x - w / 2, 4, W - w - 4);
    const by = p.y - 62 - h;
    const fade = Math.min(1, (p.bubble.until - now) / 300);
    ctx.globalAlpha = fade;
    ctx.fillStyle = "rgba(0,0,0,.1)"; roundRect(bx + 2, by + 3, w, h, 9); ctx.fill();
    ctx.fillStyle = "#fffdf6"; roundRect(bx, by, w, h, 9); ctx.fill();
    ctx.strokeStyle = "#d6cfbd"; ctx.lineWidth = 1; ctx.stroke();
    ctx.beginPath(); ctx.moveTo(p.x - 6, by + h); ctx.lineTo(p.x, by + h + 8); ctx.lineTo(p.x + 6, by + h); ctx.fillStyle = "#fffdf6"; ctx.fill();
    ctx.fillStyle = "#2b2a27"; ctx.textAlign = "left";
    lines.forEach((l, i) => ctx.fillText(l, bx + 9, by + 19 + i * 17));
    ctx.globalAlpha = 1;
  }

  let last = performance.now();
  function frame(now) {
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    PEOPLE.forEach((p) => update(p, dt));
    HELPERS.forEach((p) => update(p, dt));
    drawFloor();
    const people = [...PEOPLE, ...HELPERS.values()];
    const scene = people.map((p) => ({ y: p.y, draw: () => drawPerson(p, now) })).concat(furniture());
    scene.sort((a, b) => a.y - b.y).forEach((o) => o.draw());
    people.forEach((p) => drawLabel(p, now));
    people.forEach((p) => drawBubble(p, now));
    requestAnimationFrame(frame);
  }
  requestAnimationFrame(frame);

  // ---------- 이벤트 → 애니메이션 ----------
  const short = (s, n = 34) => { s = (s || "").replace(/\s+/g, " ").trim(); return s.length > n ? s.slice(0, n - 1) + "…" : s; };

  function setDept(key, state) {
    if (!deptState.hasOwnProperty(key)) return;
    deptState[key] = state;
    renderDepts();
  }

  function frontOf(p) { return { x: p.home.x, y: p.home.y + 34 }; }

  const handlers = {
    mission(ev) {
      setBusy(true);
      AGENCY_KEYS.forEach((k) => { if (deptState[k] === "done") setDept(k, "idle"); });
      bubble(ceo, `임무: ${short(ev.text, 50)}`, 4500);
      chief.working = false;
      moveTo(chief, 166, 164);
      say(chief, "네, 대표님! 임무 접수했습니다.");
      call(chief, () => { chief.carrying = true; });
      goHome(chief);
      call(chief, () => { chief.carrying = false; chief.working = true; });
    },
    chief_say(ev) {
      if (!chief.queue.length) bubble(chief, short(ev.text, 80), 5000);
      else say(chief, short(ev.text, 80), 4000);
    },
    assign(ev) {
      const p = lead(ev.to);
      if (!p) return;
      if (deptState[ev.to] === "idle" || deptState[ev.to] === "done") setDept(ev.to, "assigned");
      call(chief, () => { chief.working = false; chief.carrying = true; });
      const f = frontOf(p);
      moveTo(chief, f.x, f.y);
      say(chief, `업무 지시: ${short(ev.text, 60)}`, 3200);
      call(chief, () => { chief.carrying = false; bubble(p, "알겠습니다! 바로 시작할게요.", 2400); });
      wait(chief, 600);
      goHome(chief);
      call(chief, () => { chief.working = true; });
    },
    working(ev) {
      if (!staff[ev.who]) return;
      staff[ev.who].forEach((s) => { s.working = true; s.queue = s.queue.filter((a) => a.t !== "wait"); if (!s.queue.length) moveTo(s, s.home.x, s.home.y); });
      setDept(ev.who, "working");
    },
    tool(ev) {
      if (ev.who === "chief") { bubble(chief, ev.label, 2400); return; }
      const group = staff[ev.who];
      if (!group) return;
      const p = group[Math.floor(Math.random() * group.length)];
      bubble(p, ev.label, 2600);
      if (deptState[ev.who] !== "working") { group.forEach((s) => (s.working = true)); setDept(ev.who, "working"); }
    },
    report(ev) {
      const p = lead(ev.from);
      if (!p) return;
      staff[ev.from].forEach((s) => (s.working = false));
      setDept(ev.from, "done");
      call(p, () => { p.carrying = true; });
      moveTo(p, CHIEF_DESK.x + (Math.random() - 0.5) * 60, CHIEF_DESK.y + 52);
      say(p, `보고드립니다: ${short(ev.text, 50)}`, 3200);
      call(p, () => { p.carrying = false; bubble(chief, "수고했어요, 확인할게요.", 2200); });
      wait(p, 500);
      goHome(p);
    },
    helper_spawn(ev) {
      const n = HELPERS.size;
      const ang = (n / 8) * Math.PI * 2;
      const tx = MEETING_TABLE.x + Math.cos(ang) * 112, ty = MEETING_TABLE.y + Math.sin(ang) * 52 + 10;
      const h = { x: 860, y: CORRIDOR_Y, home: { x: tx, y: ty }, queue: [], bubble: null, working: false, carrying: false,
        walkT: 0, moving: false, face: 1, skin: "#f2cfa5", hair: HAIRS[n % HAIRS.length], shirt: "#9a927f",
        name: short(ev.name || "임시 인력", 8), speed: 230, seated: true, idleTimer: 999 };
      moveTo(h, tx, ty);
      call(h, () => (h.working = true));
      HELPERS.set(ev.thread, h);
    },
    helper_leave(ev) {
      const h = HELPERS.get(ev.thread);
      if (!h) return;
      h.working = false;
      moveTo(h, W + 40, CORRIDOR_Y);
      call(h, () => HELPERS.delete(ev.thread));
    },
    workflow(ev) {
      if (ev.state && ev.state.startsWith("종료")) HELPERS.forEach((_, k) => handlers.helper_leave({ thread: k }));
    },
    done(ev) {
      call(chief, () => { chief.working = false; chief.carrying = true; });
      moveTo(chief, 166, 164);
      say(chief, ev.count ? `대표님, 최종 보고드립니다! 결과 파일 ${ev.count}개입니다.` : "대표님, 보고드립니다!", 3600);
      call(chief, () => { chief.carrying = false; bubble(ceo, "수고 많았어요! 👍", 3000); });
      wait(chief, 800);
      goHome(chief);
      renderFiles(ev.files || []);
    },
    cost(ev) { document.getElementById("cost").textContent = ev.amount; },
    idle() { setBusy(false); chief.working = false; AGENCY_KEYS.forEach((k) => staff[k].forEach((s) => (s.working = false))); },
    error(ev) { bubble(chief, `⚠️ ${short(ev.text, 60)}`, 5000); },
  };

  // ---------- 옆 패널 ----------
  const logEl = document.getElementById("log");
  const LOG_TEXT = {
    mission: (e) => [`📥 대표 → 비서실장\n${e.text}`],
    chief_say: (e) => [`🧑‍💼 비서실장: ${e.text}`, "chief"],
    assign: (e) => [`📋 비서실장 → ${e.to_name}\n${e.text}`],
    working: (e) => [`⌨️ ${e.who_name} 작업 시작`],
    tool: (e) => (e.who === "chief" ? null : [`· ${e.who_name}: ${e.label}`]),
    report: (e) => [`✅ ${e.from_name} 보고\n${e.text}`],
    workflow: (e) => [`🔀 워크플로 ${e.state} ${e.name || ""}`],
    helper_spawn: (e) => [`+ 회의실에 임시 인력 투입: ${e.name}`],
    done: (e) => [e.count ? `🎉 임무 완료 — 새 결과 파일 ${e.count}개` : "🎉 임무 완료"],
    error: (e) => [`⚠️ ${e.text}`, "error"],
    info: (e) => [`ℹ️ ${e.text}`],
  };
  function addLog(ev) {
    const f = LOG_TEXT[ev.kind];
    const r = f && f(ev);
    if (!r) return;
    const li = document.createElement("li");
    if (r[1]) li.className = r[1];
    const t = document.createElement("time");
    t.textContent = new Date(ev.ts * 1000).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    li.appendChild(t);
    li.appendChild(document.createTextNode(r[0]));
    logEl.appendChild(li);
    while (logEl.children.length > 300) logEl.removeChild(logEl.firstChild);
    logEl.scrollTop = logEl.scrollHeight;
  }

  function renderDepts() {
    const ul = document.getElementById("dept-list");
    ul.innerHTML = "";
    const rows = [["비서실장", "#2f6f5e", isBusy ? "working" : "idle"]].concat(
      AGENCY_KEYS.map((k) => [ROOMS[k].label.replace(/^\S+\s/, ""), ROOMS[k].color, deptState[k]]));
    for (const [name, color, st] of rows) {
      const li = document.createElement("li");
      li.innerHTML = `<span><span class="dot" style="background:${color}"></span>${name}</span><span class="state ${st}">${STATE_LABEL[st]}</span>`;
      ul.appendChild(li);
    }
  }

  function renderFiles(files) {
    const ul = document.getElementById("files");
    if (!files.length) return;
    ul.innerHTML = "";
    for (const f of files) {
      const li = document.createElement("li");
      const a = document.createElement("a");
      a.href = f.url; a.target = "_blank"; a.textContent = `📄 ${f.name}`;
      li.appendChild(a); ul.appendChild(li);
    }
  }

  function setBusy(b) {
    isBusy = b;
    const el = document.getElementById("busy-badge");
    el.textContent = b ? "임무 수행 중" : "대기 중";
    el.className = "badge " + (b ? "busy" : "idle");
    document.querySelector("#mission-form button[type=submit]").textContent = b ? "추가 지시 대기" : "임무 지시";
    renderDepts();
  }

  // ---------- 서버 연결 ----------
  async function start() {
    const res = await fetch("/api/info");
    if (res.status === 401) { location.reload(); return; }  // 로그인 만료 → 로그인 화면으로
    const info = await res.json();
    document.getElementById("mode-badge").textContent = info.mode === "demo" ? "🎬 데모 모드" : "🟢 CLI 모드";
    const history = await (await fetch("/api/history")).json();
    history.forEach((ev) => {
      addLog(ev);
      if (ev.kind === "cost") handlers.cost(ev);
      if (ev.kind === "done") renderFiles(ev.files || []);
    });
    setBusy(info.busy);
    const es = new EventSource(`/events?since=${history.length}`);
    es.onmessage = (m) => {
      const ev = JSON.parse(m.data);
      addLog(ev);
      const h = handlers[ev.kind];
      if (h) h(ev);
    };
  }

  document.getElementById("mission-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("mission-input");
    const text = input.value.trim();
    if (!text) return;
    const res = await fetch("/api/mission", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text }) });
    const data = await res.json();
    if (data.ok) input.value = "";
    else bubble(chief, data.error, 3000);
  });
  document.getElementById("new-session").addEventListener("click", async () => {
    const data = await (await fetch("/api/new-session", { method: "POST" })).json();
    if (!data.ok) bubble(chief, data.error, 3000);
  });

  // 핸드폰: 사무실 가운데(비서실장 자리)가 먼저 보이게
  const scroller = document.querySelector(".canvas-scroll");
  if (scroller && scroller.scrollWidth > scroller.clientWidth) {
    scroller.scrollLeft = (scroller.scrollWidth - scroller.clientWidth) / 2;
  }

  renderDepts();
  start();
  window.__office = { handlers, PEOPLE };
})();
