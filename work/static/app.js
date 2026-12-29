/* 로컬허브 워크 — 화면 */
"use strict";
const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const S = { me: null, teams: [], tab: "chat", users: [], badges: {}, room: null, timers: [], settings: {}, lastNotify: 0, working: false };
const NATIVE = window.LHWNative || null; // 안드로이드 앱 안에서 실행될 때만 존재

async function api(path, opt = {}) {
  const o = { method: opt.method || (opt.body ? "POST" : "GET"), headers: {}, credentials: "same-origin" };
  if (opt.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opt.body); }
  const r = await fetch(path, o);
  let j = {};
  try { j = await r.json(); } catch (e) {}
  if (r.status === 401 && !path.includes("/login") && S.me) { S.me = null; render(); }
  if (!r.ok || j.ok === false) throw new Error(j.error || `오류 (${r.status})`);
  return j;
}
async function upload(file) {
  if (file.size > 30 * 1024 * 1024) throw new Error("파일은 30MB까지 올릴 수 있습니다.");
  const r = await fetch("/api/files", { method: "POST", headers: { "x-filename": encodeURIComponent(file.name) }, body: file });
  const j = await r.json();
  if (!j.ok) throw new Error(j.error);
  return j.file;
}
function toast(m, ms = 2600) { const t = $("#toast"); t.textContent = m; t.classList.remove("hidden"); clearTimeout(t._h); t._h = setTimeout(() => t.classList.add("hidden"), ms); }
function modal(html, onMount) { $("#modal-body").innerHTML = html; $("#modal").classList.remove("hidden"); onMount && onMount($("#modal-body")); }
function closeModal() { $("#modal").classList.add("hidden"); $("#modal-body").innerHTML = ""; }
$("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
const run = (fn) => async (...a) => { try { await fn(...a); } catch (e) { toast(e.message); } };
const fmtT = (s) => (s || "").slice(11, 16);
const fmtD = (s) => (s || "").slice(5, 10).replace("-", "/");
const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
const roleName = { admin: "대표", leader: "팀장", staff: "직원" };
const fileHtml = (f) => !f ? "" : f.mime.startsWith("image/") ? `<a href="/files/${f.id}" target="_blank"><img src="/files/${f.id}" loading="lazy" alt=""></a>` : `<a href="/files/${f.id}?dl=1">📎 ${esc(f.name)} (${Math.ceil(f.size / 1024)}KB)</a>`;
function clearTimers() { S.timers.forEach(clearInterval); S.timers = []; }

/* ---------- 시작 ---------- */
async function boot() {
  try {
    const st = await api("/api/status");
    S.teams = st.teams;
    S.me = st.user;
    if (st.setup_needed) return renderSetup();
  } catch (e) { $("#app").innerHTML = `<div class="boot">서버에 연결하지 못했습니다.<br>${esc(e.message)}</div>`; return; }
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  render();
}
function render() {
  clearTimers();
  if (!S.me) return renderLogin();
  if (S.me.must_change) return renderChangePw(true);
  shell();
  loadCommon();
  S.timers.push(setInterval(pollNotify, 15000));
  pollNotify();
  go(S.tab);
}
async function loadCommon() {
  try { S.users = (await api("/api/users")).users; S.settings = (await api("/api/settings")).settings; } catch (e) {}
}

function renderSetup() {
  $("#app").innerHTML = `<div class="login"><div class="logo">LH</div><h2 style="text-align:center">로컬허브 워크 처음 설정</h2>
  <p class="muted">대표(관리자) 계정을 만듭니다. 이 화면은 처음 한 번만 나옵니다.</p>
  <label>이름</label><input id="n" placeholder="예: 박은희">
  <label>아이디 (영문 소문자·숫자)</label><input id="l" autocapitalize="off" placeholder="예: ceo">
  <label>비밀번호 (영문+숫자 8자 이상)</label><input id="p" type="password" autocomplete="new-password">
  <label>비밀번호 확인</label><input id="p2" type="password" autocomplete="new-password">
  <button class="btn big" id="go" style="margin-top:14px">대표 계정 만들기</button></div>`;
  $("#go").onclick = run(async () => {
    if ($("#p").value !== $("#p2").value) throw new Error("비밀번호 확인이 다릅니다.");
    await api("/api/setup", { body: { name: $("#n").value, login: $("#l").value, password: $("#p").value } });
    toast("대표 계정이 만들어졌습니다."); boot();
  });
}
function renderLogin() {
  $("#app").innerHTML = `<div class="login"><div class="logo">LH</div><h2 style="text-align:center">로컬허브 워크</h2>
  <label>아이디</label><input id="l" autocapitalize="off" autocomplete="username">
  <label>비밀번호</label><input id="p" type="password" autocomplete="current-password">
  <button class="btn big" id="go" style="margin-top:14px">로그인</button>
  <p class="muted small" style="text-align:center;margin-top:16px">계정은 대표님이 [더보기 → 직원 관리]에서 만들어 줍니다.</p></div>`;
  const go = run(async () => {
    const j = await api("/api/login", { body: { login: $("#l").value, password: $("#p").value, want_token: !!NATIVE } });
    if (NATIVE && j.token && NATIVE.setToken) NATIVE.setToken(j.token);
    S.me = j.user; render();
  });
  $("#go").onclick = go;
  $("#p").onkeydown = (e) => e.key === "Enter" && go();
}
function renderChangePw(forced) {
  const html = `<div class="${forced ? "login" : ""}"><h2>비밀번호 변경</h2>${forced ? '<p class="muted">처음 로그인하셨습니다. 임시 비밀번호를 본인만 아는 비밀번호로 바꿔 주세요.</p>' : ""}
  <label>현재(임시) 비밀번호</label><input id="o" type="password">
  <label>새 비밀번호 (영문+숫자 8자 이상)</label><input id="n" type="password" autocomplete="new-password">
  <label>새 비밀번호 확인</label><input id="n2" type="password" autocomplete="new-password">
  <button class="btn big" id="go" style="margin-top:14px">변경</button></div>`;
  const handler = run(async () => {
    if ($("#n").value !== $("#n2").value) throw new Error("새 비밀번호 확인이 다릅니다.");
    await api("/api/me/password", { body: { old: $("#o").value, new: $("#n").value } });
    toast("비밀번호를 바꿨습니다."); S.me.must_change = 0; closeModal(); if (forced) render();
  });
  if (forced) { $("#app").innerHTML = html; $("#go").onclick = handler; } else modal(html, () => ($("#go").onclick = handler));
}

/* ---------- 틀 ---------- */
const TABS = [["chat", "💬", "대화"], ["tasks", "✅", "업무"], ["cal", "📅", "일정"], ["map", "🗺", "관제"], ["more", "☰", "더보기"]];
function shell() {
  $("#app").innerHTML = `<header><h1 id="title">로컬허브 워크</h1><span id="hbtn"></span></header><main id="main"></main>
  <nav class="tabs">${TABS.map(([k, i, n]) => `<button data-t="${k}"><b>${i}</b>${n}<span class="badge hidden" id="bd-${k}"></span></button>`).join("")}</nav>`;
  document.querySelectorAll("nav.tabs button").forEach((b) => (b.onclick = () => go(b.dataset.t)));
}
function setHeader(title, btns = "") { $("#title").textContent = title; $("#hbtn").innerHTML = btns; }
function go(tab) {
  S.tab = tab; S.room = null;
  S.timers.slice(1).forEach(clearInterval); S.timers = S.timers.slice(0, 1);
  document.querySelectorAll("nav.tabs button").forEach((b) => b.classList.toggle("on", b.dataset.t === tab));
  const m = $("#main"); m.style.padding = ""; m.innerHTML = "";
  ({ chat: viewRooms, tasks: viewTasks, cal: viewCal, map: viewMap, more: viewMore })[tab]();
}
function setBadge(id, n) { const b = $("#bd-" + id); if (!b) return; b.textContent = n > 99 ? "99+" : n; b.classList.toggle("hidden", !n); }
async function pollNotify() {
  try {
    const j = await api("/api/notify?after=" + S.lastNotify);
    S.badges = j.badges; S.working = j.working;
    setBadge("chat", j.badges.chat); setBadge("tasks", j.badges.task); setBadge("more", j.badges.notice + j.badges.approval);
    if (S.lastNotify && j.items.length && !NATIVE && "Notification" in window && Notification.permission === "granted" && document.hidden) {
      j.items.slice(0, 3).forEach((n) => new Notification("로컬허브 워크", { body: n.text, icon: "/static/icon-192.png" }));
    }
    if (j.items.length) S.lastNotify = Math.max(S.lastNotify, ...j.items.map((x) => x.id));
    else if (!S.lastNotify) S.lastNotify = 1;
    syncTracking(j);
  } catch (e) {}
}

/* ---------- 대화 ---------- */
async function viewRooms() {
  setHeader("대화", `<button id="srch">🔍</button> <button id="newr">＋</button>`);
  $("#srch").onclick = openSearch; $("#newr").onclick = newRoom;
  const draw = async () => {
    const { rooms } = await api("/api/rooms");
    if (S.tab !== "chat" || S.room) return;
    $("#main").innerHTML = `<div class="list">${rooms.map((r) => `<div data-id="${r.id}"><div class="avatar">${esc(r.name.match(/\p{Extended_Pictographic}/u)?.[0] || r.name[0] || "?")}</div>
      <div class="grow"><div class="row"><b class="grow">${esc(r.name.replace(/^\p{Extended_Pictographic}\s*/u, ""))}</b><span class="muted small">${r.last ? fmtT(r.last.created) : ""}</span></div>
      <div class="row"><span class="muted small grow" style="overflow:hidden;white-space:nowrap;text-overflow:ellipsis">${r.last ? esc((r.last.user ? r.last.user + ": " : "") + r.last.body) : "대화를 시작해 보세요"}</span>${r.unread ? `<span class="cnt">${r.unread}</span>` : ""}</div></div></div>`).join("")}</div>`;
    $("#main").querySelectorAll(".list>div").forEach((d) => (d.onclick = () => openRoom(+d.dataset.id)));
  };
  await run(draw)();
  S.timers.push(setInterval(run(draw), 8000));
}
function userOptions(sel, withEmpty = true) {
  return (withEmpty ? `<option value="">(지정 안 함)</option>` : "") + S.users.filter((u) => u.active).map((u) => `<option value="${u.id}" ${u.id == sel ? "selected" : ""}>${esc(u.name)} · ${esc(u.team)}</option>`).join("");
}
function newRoom() {
  modal(`<h2>새 대화</h2><p class="muted">한 명을 고르면 1:1 대화, 여러 명이면 그룹방이 됩니다.</p>
  <div class="col">${S.users.filter((u) => u.active && u.id !== S.me.id).map((u) => `<label class="row" style="color:var(--t)"><input type="checkbox" value="${u.id}" style="width:auto"> ${esc(u.name)} <span class="muted">${esc(u.team)}</span></label>`).join("") || '<p class="muted">아직 다른 직원이 없습니다. [더보기 → 직원 관리]에서 등록하세요.</p>'}</div>
  <label>그룹방 이름 (선택)</label><input id="rn"><button class="btn big" id="mk" style="margin-top:12px">만들기</button>`, () => {
    $("#mk").onclick = run(async () => {
      const ids = [...document.querySelectorAll("#modal-body input[type=checkbox]:checked")].map((x) => +x.value);
      const j = await api("/api/rooms", { body: { members: ids, name: $("#rn").value } });
      closeModal(); openRoom(j.room_id);
    });
  });
}
function renderBody(text) {
  let h = esc(text);
  S.users.forEach((u) => { h = h.split("@" + esc(u.name)).join(`<span class="mention">@${esc(u.name)}</span>`); });
  return h.replace(/(https?:\/\/[^\s<]+)/g, '<a href="$1" target="_blank" rel="noopener">$1</a>');
}
async function openRoom(rid) {
  S.room = rid;
  S.timers.slice(1).forEach(clearInterval); S.timers = S.timers.slice(0, 1);
  const m = $("#main"); m.style.padding = "0";
  m.innerHTML = `<div class="chat"><div class="msgs" id="msgs"></div><div class="composer"><button class="btn sec" id="att">📎</button><input type="file" id="fi" class="hidden">
  <textarea id="tx" placeholder="메시지 입력 (@이름 으로 언급)"></textarea><button class="btn" id="send">전송</button></div></div>`;
  m.querySelector(".chat").style.height = "calc(100vh - 60px - 64px - env(safe-area-inset-bottom))";
  let last = 0, lastDay = "", canPost = true;
  const box = $("#msgs");
  const add = (ms) => {
    const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
    ms.forEach((x) => {
      const d = x.created.slice(0, 10);
      if (d !== lastDay) { box.insertAdjacentHTML("beforeend", `<div class="daysep">${d}</div>`); lastDay = d; }
      const mine = x.user_id === S.me.id;
      box.insertAdjacentHTML("beforeend", `<div class="msg ${mine ? "me" : ""}" data-id="${x.id}">${mine ? "" : `<div class="avatar" style="width:32px;height:32px">${esc(x.user_name[0])}</div>`}
        <div>${mine ? "" : `<div class="who">${esc(x.user_name)}</div>`}<div class="bubble">${x.body ? renderBody(x.body) : ""}${fileHtml(x.file)}</div></div>
        <div class="meta">${x.unread_count ? `<span class="unread">${x.unread_count}</span><br>` : ""}${fmtT(x.created)}</div></div>`);
      last = Math.max(last, x.id);
    });
    if (atBottom || ms.length) box.scrollTop = box.scrollHeight;
  };
  const first = await api(`/api/rooms/${rid}/messages`);
  canPost = first.room.can_post;
  let title = first.room.name;
  if (first.room.kind === "dm") title = first.room.member_ids.filter((x) => x !== S.me.id).map((x) => (S.users.find((u) => u.id === x) || {}).name).join(", ");
  setHeader(title, `<button id="back">←</button>`);
  $("#back").onclick = () => go("chat");
  add(first.messages);
  if (!canPost) { $(".composer").innerHTML = '<p class="muted" style="margin:6px">공지방은 대표·팀장만 글을 쓸 수 있습니다.</p>'; }
  else {
    const send = run(async () => {
      const t = $("#tx").value.trim(); if (!t) return;
      $("#tx").value = ""; await api(`/api/rooms/${rid}/messages`, { body: { body: t } }); await poll();
    });
    $("#send").onclick = send;
    $("#tx").onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !/Android|iPhone/.test(navigator.userAgent)) { e.preventDefault(); send(); } };
    $("#att").onclick = () => $("#fi").click();
    $("#fi").onchange = run(async () => {
      const f = $("#fi").files[0]; if (!f) return; toast("올리는 중…");
      const up = await upload(f); await api(`/api/rooms/${rid}/messages`, { body: { file_id: up.id } }); $("#fi").value = ""; await poll();
    });
  }
  box.onclick = run(async (e) => {
    const msg = e.target.closest(".msg.me"); if (!msg || e.target.closest("a")) return;
    if (confirmBox("이 메시지를 삭제할까요?")) { await api(`/api/messages/${msg.dataset.id}`, { method: "DELETE" }); msg.querySelector(".bubble").textContent = "(삭제된 메시지)"; }
  });
  const poll = async () => { if (S.room !== rid) return; const j = await api(`/api/rooms/${rid}/messages?after=${last}`); add(j.messages); };
  S.timers.push(setInterval(run(poll), 2500));
}
function confirmBox(q) { return window.confirm(q); }
function openSearch() {
  modal(`<h2>검색</h2><input id="q" placeholder="대화·업무·공지 검색" autofocus><div id="sr" style="margin-top:10px"></div>`, () => {
    let h;
    $("#q").oninput = () => { clearTimeout(h); h = setTimeout(run(async () => {
      const q = $("#q").value.trim(); if (!q) return ($("#sr").innerHTML = "");
      const j = await api("/api/search?q=" + encodeURIComponent(q));
      $("#sr").innerHTML = `<h2>대화 ${j.messages.length}</h2>${j.messages.map((m) => `<div class="card" data-room="${m.room_id}"><div class="muted small">${esc(m.room)} · ${esc(m.user_name)} · ${m.created.slice(0, 16)}</div>${esc(m.body)}</div>`).join("")}
        <h2>업무 ${j.tasks.length}</h2>${j.tasks.map((t) => `<div class="card" data-task="${t.id}">${esc(t.title)} <span class="chip ${t.status}">${statusName[t.status]}</span></div>`).join("")}
        <h2>공지 ${j.notices.length}</h2>${j.notices.map((n) => `<div class="card" data-notice="${n.id}">${esc(n.title)}</div>`).join("")}`;
      $("#sr").querySelectorAll("[data-room]").forEach((d) => (d.onclick = () => { closeModal(); go("chat"); openRoom(+d.dataset.room); }));
      $("#sr").querySelectorAll("[data-task]").forEach((d) => (d.onclick = () => { closeModal(); go("tasks"); setTimeout(() => openTask(+d.dataset.task), 300); }));
      $("#sr").querySelectorAll("[data-notice]").forEach((d) => (d.onclick = () => { closeModal(); viewNotices(); }));
    }), 300); };
  });
}

/* ---------- 업무 (칸반) ---------- */
const statusName = { todo: "할일", doing: "진행중", done: "완료" };
let taskCache = [];
async function viewTasks(filter = { team: "", mine: 0 }) {
  setHeader("업무", `<button id="nt">＋ 업무</button>`);
  $("#nt").onclick = () => openTask(0);
  const { tasks } = await api(`/api/tasks?team=${encodeURIComponent(filter.team)}&mine=${filter.mine}`);
  taskCache = tasks;
  const chips = `<div class="maptools"><span class="chip ${!filter.team && !filter.mine ? "on" : ""}" data-f="">전체</span><span class="chip ${filter.mine ? "on" : ""}" data-f="mine">내 업무</span>${S.teams.map((t) => `<span class="chip ${filter.team === t ? "on" : ""}" data-f="team:${esc(t)}">${esc(t)}</span>`).join("")}</div>`;
  const today_ = today();
  const card = (t) => `<div class="task" data-id="${t.id}" draggable="true"><div class="t">${t.priority === "high" ? '<span class="chip high">긴급</span> ' : ""}${esc(t.title)}</div>
    <div class="muted small">${t.assignee ? "👤 " + esc(t.assignee) : "담당 미정"} ${t.due ? `· <span style="${t.due < today_ && t.status !== "done" ? "color:var(--r);font-weight:700" : ""}">~${fmtD(t.due)}</span>` : ""} ${t.comments ? "· 💬" + t.comments : ""} ${t.team ? "· " + esc(t.team) : ""}</div></div>`;
  $("#main").innerHTML = chips + `<div class="kanban">${["todo", "doing", "done"].map((s) => `<div class="kcol" data-s="${s}"><h3>${statusName[s]} <span class="muted">${tasks.filter((t) => t.status === s).length}</span></h3>${tasks.filter((t) => t.status === s).map(card).join("")}</div>`).join("")}</div>
  <p class="muted small">카드를 누르면 상세·댓글, 길게 끌어서 다른 칸에 놓으면 상태가 바뀝니다(PC).</p>`;
  $("#main").querySelectorAll(".maptools .chip").forEach((c) => (c.onclick = () => { const f = c.dataset.f; viewTasks({ team: f.startsWith("team:") ? f.slice(5) : "", mine: f === "mine" ? 1 : 0 }); }));
  $("#main").querySelectorAll(".task").forEach((d) => { d.onclick = () => openTask(+d.dataset.id); d.ondragstart = (e) => e.dataTransfer.setData("id", d.dataset.id); });
  $("#main").querySelectorAll(".kcol").forEach((col) => {
    col.ondragover = (e) => e.preventDefault();
    col.ondrop = run(async (e) => { const t = taskCache.find((x) => x.id == e.dataTransfer.getData("id")); if (!t || t.status === col.dataset.s) return; await api("/api/tasks", { body: { ...t, status: col.dataset.s } }); viewTasks(filter); });
  });
}
async function openTask(id) {
  const t = taskCache.find((x) => x.id === id) || { title: "", body: "", team: S.me.team, assignee_id: "", due: "", status: "todo", priority: "normal" };
  modal(`<h2>${id ? "업무 상세" : "새 업무"}</h2>
  <label>제목</label><input id="tt" value="${esc(t.title)}">
  <label>내용</label><textarea id="tb">${esc(t.body)}</textarea>
  <div class="grid2"><div><label>담당자</label><select id="ta">${userOptions(t.assignee_id)}</select></div>
  <div><label>마감일</label><input id="td" type="date" value="${esc(t.due || "")}"></div>
  <div><label>상태</label><select id="ts">${Object.entries(statusName).map(([k, v]) => `<option value="${k}" ${t.status === k ? "selected" : ""}>${v}</option>`).join("")}</select></div>
  <div><label>팀</label><select id="tm"><option value="">전체</option>${S.teams.map((x) => `<option ${t.team === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
  <div><label>중요도</label><select id="tp"><option value="normal">보통</option><option value="high" ${t.priority === "high" ? "selected" : ""}>긴급</option><option value="low" ${t.priority === "low" ? "selected" : ""}>낮음</option></select></div></div>
  <div class="row" style="margin-top:12px"><button class="btn grow" id="sv">저장</button>${id ? '<button class="btn red" id="dl">삭제</button>' : ""}</div>
  ${id ? `<h2 style="margin-top:16px">댓글</h2><div id="cm" class="muted">불러오는 중…</div><div class="row"><input id="ci" placeholder="댓글 입력"><button class="btn" id="cs">등록</button></div>
  <p class="muted small">만든 사람: ${esc(t.creator)} · ${esc(t.created || "")}</p>` : ""}`, async () => {
    $("#sv").onclick = run(async () => {
      await api("/api/tasks", { body: { id: id || undefined, title: $("#tt").value, body: $("#tb").value, assignee_id: $("#ta").value, due: $("#td").value, status: $("#ts").value, team: $("#tm").value, priority: $("#tp").value } });
      closeModal(); toast("저장했습니다."); if (S.tab === "tasks") viewTasks();
    });
    if (!id) return;
    $("#dl").onclick = run(async () => { if (!confirmBox("이 업무를 삭제할까요?")) return; await api(`/api/tasks/${id}`, { method: "DELETE" }); closeModal(); viewTasks(); });
    const loadC = async () => { const { comments } = await api(`/api/tasks/${id}/comments`); $("#cm").innerHTML = comments.map((c) => `<div class="card"><b>${esc(c.user_name)}</b> <span class="muted small">${c.created.slice(5, 16)}</span><div>${renderBody(c.body)}</div></div>`).join("") || "<p>아직 댓글이 없습니다.</p>"; };
    $("#cs").onclick = run(async () => { if (!$("#ci").value.trim()) return; await api(`/api/tasks/${id}/comments`, { body: { body: $("#ci").value } }); $("#ci").value = ""; loadC(); });
    run(loadC)();
  });
}

/* ---------- 일정 ---------- */
let calMonth = null;
async function viewCal() {
  const d0 = calMonth || new Date(Date.now() + 9 * 3600e3);
  calMonth = new Date(Date.UTC(d0.getUTCFullYear(), d0.getUTCMonth(), 1));
  const y = calMonth.getUTCFullYear(), mo = calMonth.getUTCMonth();
  setHeader(`${y}년 ${mo + 1}월`, `<button id="pm">◀</button> <button id="nm">▶</button> <button id="ne">＋</button>`);
  $("#pm").onclick = () => { calMonth = new Date(Date.UTC(y, mo - 1, 1)); viewCal(); };
  $("#nm").onclick = () => { calMonth = new Date(Date.UTC(y, mo + 1, 1)); viewCal(); };
  $("#ne").onclick = () => openEvent(null, today());
  const start = new Date(Date.UTC(y, mo, 1 - new Date(Date.UTC(y, mo, 1)).getUTCDay()));
  const days = [...Array(42)].map((_, i) => new Date(start.getTime() + i * 864e5).toISOString().slice(0, 10));
  const { events } = await api(`/api/events?start=${days[0]}&end=${days[41]} 23:59`);
  const td = today();
  $("#main").innerHTML = `<div class="cal">${"일월화수목금토".split("").map((w) => `<div class="h">${w}</div>`).join("")}
  ${days.map((d) => `<div data-d="${d}" class="${+d.slice(5, 7) !== mo + 1 ? "o" : ""} ${d === td ? "today" : ""}">${+d.slice(8)}${events.filter((e) => e.start.slice(0, 10) <= d && e.end.slice(0, 10) >= d).slice(0, 3).map((e) => `<span class="ev" data-e="${e.id}">${esc(e.title)}</span>`).join("")}</div>`).join("")}</div>
  <h2 style="margin-top:14px">이번 달 일정</h2>${events.filter((e) => e.start.slice(5, 7) == String(mo + 1).padStart(2, "0") || e.end.slice(5, 7) == String(mo + 1).padStart(2, "0")).map((e) => `<div class="card" data-e="${e.id}"><b>${esc(e.title)}</b> ${e.team ? `<span class="chip">${esc(e.team)}</span>` : ""}<div class="muted small">${e.start.slice(0, 16)}${e.end !== e.start ? " ~ " + e.end.slice(0, 16) : ""} ${e.place ? "· 📍" + esc(e.place) : ""} · ${esc(e.owner || "")}</div></div>`).join("") || '<p class="muted">일정이 없습니다. 날짜를 누르면 추가합니다.</p>'}`;
  $("#main").querySelectorAll("[data-d]").forEach((c) => (c.onclick = (e) => { const ev = e.target.closest("[data-e]"); ev ? openEvent(events.find((x) => x.id == ev.dataset.e)) : openEvent(null, c.dataset.d); }));
  $("#main").querySelectorAll(".card[data-e]").forEach((c) => (c.onclick = () => openEvent(events.find((x) => x.id == c.dataset.e))));
}
function openEvent(e, day) {
  e = e || { title: "", start: day + " 09:00", end: day + " 10:00", team: "", place: "", memo: "", allday: 0 };
  const toLocal = (s) => s.length > 10 ? s.slice(0, 16).replace(" ", "T") : s + "T09:00";
  modal(`<h2>${e.id ? "일정 수정" : "새 일정"}</h2><label>제목</label><input id="et" value="${esc(e.title)}">
  <div class="grid2"><div><label>시작</label><input id="es" type="datetime-local" value="${toLocal(e.start)}"></div><div><label>끝</label><input id="ee" type="datetime-local" value="${toLocal(e.end)}"></div></div>
  <label class="row" style="color:var(--t)"><input type="checkbox" id="ea" style="width:auto" ${e.allday ? "checked" : ""}> 하루 종일</label>
  <div class="grid2"><div><label>팀 (알림 대상)</label><select id="em"><option value="">전체</option>${S.teams.map((x) => `<option ${e.team === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div><div><label>장소</label><input id="ep" value="${esc(e.place)}"></div></div>
  <label>메모</label><textarea id="eo">${esc(e.memo)}</textarea>
  <div class="row" style="margin-top:12px"><button class="btn grow" id="sv">저장</button>${e.id ? '<button class="btn red" id="dl">삭제</button>' : ""}</div>`, () => {
    $("#sv").onclick = run(async () => { await api("/api/events", { body: { id: e.id, title: $("#et").value, start: $("#es").value.replace("T", " "), end: $("#ee").value.replace("T", " "), allday: $("#ea").checked, team: $("#em").value, place: $("#ep").value, memo: $("#eo").value } }); closeModal(); viewCal(); });
    if (e.id) $("#dl").onclick = run(async () => { if (!confirmBox("일정을 삭제할까요?")) return; await api(`/api/events/${e.id}`, { method: "DELETE" }); closeModal(); viewCal(); });
  });
}

/* ---------- 출퇴근 · 위치 ---------- */
let webWatch = null, lastSent = 0;
function getPos() {
  return new Promise((res) => { if (!navigator.geolocation) return res(null); navigator.geolocation.getCurrentPosition((p) => res({ lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy }), () => res(null), { enableHighAccuracy: true, timeout: 12000 }); });
}
function syncTracking(j) {
  const want = j.working && j.work_hours && S.me.loc_consent_at;
  if (NATIVE) { // 안드로이드 앱: 화면이 꺼져도 위치 전송 (상단 알림 표시)
    try { want ? NATIVE.startTracking(j.loc_interval_sec) : NATIVE.stopTracking(); } catch (e) {}
    return;
  }
  if (want && !webWatch && navigator.geolocation) {
    webWatch = navigator.geolocation.watchPosition((p) => {
      if (Date.now() - lastSent < (j.loc_interval_sec || 120) * 1000) return;
      lastSent = Date.now();
      api("/api/loc", { body: { lat: p.coords.latitude, lng: p.coords.longitude, acc: p.coords.accuracy, source: "web" } }).catch(() => {});
    }, () => {}, { enableHighAccuracy: true, maximumAge: 60000 });
  } else if (!want && webWatch) { navigator.geolocation.clearWatch(webWatch); webWatch = null; }
}
function consentScreen(after) {
  modal(`<h2>위치정보 수집·이용 동의</h2><div class="card small">
  <b>수집 목적</b> 현장 업무 배치, 안전 확인, 출퇴근 기록<br>
  <b>수집 항목</b> 휴대폰 위치(위도·경도·정확도), 출퇴근 시각<br>
  <b>수집 시간</b> [출근]을 누른 뒤부터 [퇴근]을 누를 때까지, 회사가 정한 근무시간(${esc(S.settings.work_start || "07:00")}~${esc(S.settings.work_end || "20:00")}) 안에서만<br>
  <b>보관 기간</b> ${esc(S.settings.loc_keep_days || "30")}일 후 자동 삭제<br>
  <b>열람자</b> 대표, 소속 팀장 (열람 기록이 남습니다)<br>
  <b>거부 권리</b> 동의하지 않아도 대화·업무 기능은 그대로 쓸 수 있습니다. 동의는 [더보기 → 내 정보]에서 언제든 철회할 수 있습니다.</div>
  <p class="muted small">※ 이 동의서는 초안입니다. 정식 사용 전 노무사·변호사 검토를 권합니다.</p>
  <div class="row"><button class="btn sec grow" id="no">동의 안 함</button><button class="btn grow" id="yes">동의합니다</button></div>`, () => {
    $("#no").onclick = closeModal;
    $("#yes").onclick = run(async () => { await api("/api/me/consent", { body: { agree: true } }); S.me.loc_consent_at = "y"; closeModal(); toast("동의했습니다."); after && after(); });
  });
}
async function checkIn() {
  if (!S.me.loc_consent_at) return consentScreen(checkIn);
  if (NATIVE && NATIVE.requestPermissions) NATIVE.requestPermissions();
  const p = await getPos();
  await api("/api/attendance/in", { body: p || {} });
  toast("출근했습니다. 위치 공유를 시작합니다."); await pollNotify(); if (S.tab === "map") viewMap();
}
async function checkOut() {
  const p = await getPos();
  await api("/api/attendance/out", { body: p || {} });
  if (NATIVE) try { NATIVE.stopTracking(); } catch (e) {}
  toast("퇴근했습니다. 위치 공유를 멈췄습니다."); await pollNotify(); if (S.tab === "map") viewMap();
}
function workbar() {
  const on = S.working;
  return `<div class="workbar ${on ? "on" : ""}"><span class="dot"></span><div class="grow"><b>${on ? "근무 중 · 위치 공유 중" : "출근 전 · 위치 공유 꺼짐"}</b><div class="muted small">${on ? "퇴근을 누르면 즉시 멈춥니다." : "출근을 누르면 근무시간 동안만 위치가 공유됩니다."}</div></div>
  <button class="btn ${on ? "red" : ""}" id="wb">${on ? "퇴근" : "출근"}</button></div>`;
}

/* ---------- 관제 지도 ---------- */
let kakaoLoading = null;
function loadKakao(key) {
  if (window.kakao && window.kakao.maps && window.kakao.maps.LatLng) return Promise.resolve();
  if (kakaoLoading) return kakaoLoading;
  kakaoLoading = new Promise((res, rej) => {
    const s = document.createElement("script");
    s.src = `https://dapi.kakao.com/v2/maps/sdk.js?appkey=${encodeURIComponent(key)}&autoload=false`;
    s.onload = () => window.kakao.maps.load(res);
    s.onerror = () => { kakaoLoading = null; rej(new Error("카카오맵을 불러오지 못했습니다. 키와 사이트 도메인 등록을 확인하세요.")); };
    document.head.appendChild(s);
  });
  return kakaoLoading;
}
let mapLayers = { staff: true, traffic: true, company: true };
async function viewMap() {
  setHeader("현장 관제", `<button id="rf">↻</button>`);
  $("#rf").onclick = () => viewMap();
  await pollNotify();
  const leader = S.me.role !== "staff";
  $("#main").innerHTML = workbar() + `<div class="maptools">${leader ? `<span class="chip ${mapLayers.staff ? "on" : ""}" data-l="staff">👤 직원</span>` : ""}<span class="chip ${mapLayers.traffic ? "on" : ""}" data-l="traffic">🎥 교통 CCTV</span><span class="chip ${mapLayers.company ? "on" : ""}" data-l="company">🏢 회사·방범 CCTV</span><span class="chip" id="myloc">📍 내 위치</span></div>
  <div id="map"></div><div id="maplist"></div>`;
  $("#wb").onclick = run(S.working ? checkOut : checkIn);
  $("#main").querySelectorAll("[data-l]").forEach((c) => (c.onclick = () => { mapLayers[c.dataset.l] = !mapLayers[c.dataset.l]; viewMap(); }));
  if (!S.settings.kakao_js_key) {
    $("#map").innerHTML = `<div style="padding:20px" class="muted">카카오맵 키가 아직 없습니다.<br>${S.me.role === "admin" ? "[더보기 → 설정]에서 카카오 JavaScript 키를 넣어 주세요." : "대표님께 지도 설정을 요청하세요."}</div>`;
    return drawLists(leader);
  }
  try { await loadKakao(S.settings.kakao_js_key); } catch (e) { $("#map").innerHTML = `<div style="padding:20px" class="muted">${esc(e.message)}</div>`; return drawLists(leader); }
  const K = kakao.maps;
  const [clat, clng] = (S.settings.map_center || "38.1063,127.7082").split(",").map(Number);
  const map = new K.Map($("#map"), { center: new K.LatLng(clat, clng), level: 8 });
  map.addControl(new K.ZoomControl(), K.ControlPosition.RIGHT);
  const iw = new K.InfoWindow({ removable: true });
  const bounds = new K.LatLngBounds(); let any = false;
  const label = (pos, html) => new K.CustomOverlay({ position: pos, content: `<div style="background:#fff;border:2px solid #1f6f4a;border-radius:12px;padding:2px 8px;font-size:12px;font-weight:700;white-space:nowrap;transform:translateY(-34px)">${html}</div>`, map });
  if (leader && mapLayers.staff) {
    const { staff } = await api("/api/map/staff");
    staff.forEach((s, i) => {
      if (!s.last) return;
      const pos = new K.LatLng(s.last.lat, s.last.lng); any = true; bounds.extend(pos);
      new K.Marker({ position: pos, map });
      label(pos, `${esc(s.name)} <span style="color:#6b7671;font-weight:400">${fmtT(s.last.created)}</span>`);
      if (s.path.length > 1) new K.Polyline({ map, path: s.path.map((p) => new K.LatLng(p[0], p[1])), strokeWeight: 4, strokeColor: ["#1f6f4a", "#2f6fd6", "#d64545", "#9a6a00", "#7b3fbf"][i % 5], strokeOpacity: 0.7 });
    });
  }
  const { cctvs, message } = await api("/api/cctv");
  const cctvImg = (c) => new K.MarkerImage("data:image/svg+xml;utf8," + encodeURIComponent(`<svg xmlns='http://www.w3.org/2000/svg' width='28' height='28'><circle cx='14' cy='14' r='12' fill='${c}' stroke='white' stroke-width='3'/><text x='14' y='19' font-size='13' text-anchor='middle'>🎥</text></svg>`), new K.Size(28, 28));
  cctvs.forEach((c) => {
    if ((c.kind === "traffic" && !mapLayers.traffic) || (c.kind !== "traffic" && !mapLayers.company)) return;
    const mk = new K.Marker({ position: new K.LatLng(c.lat, c.lng), map, image: cctvImg(c.kind === "traffic" ? "#2f6fd6" : "#9a6a00"), title: c.name });
    K.event.addListener(mk, "click", () => openCctv(c));
  });
  if (any) map.setBounds(bounds);
  $("#myloc").onclick = run(async () => { const p = await getPos(); if (!p) throw new Error("위치를 가져오지 못했습니다. 휴대폰 위치 권한을 확인하세요."); const pos = new K.LatLng(p.lat, p.lng); new K.Marker({ position: pos, map }); map.setCenter(pos); map.setLevel(4); });
  if (message !== "ok") $("#maplist").innerHTML = `<p class="muted small">교통 CCTV: ${esc(message)}</p>`;
  drawLists(leader, true);
}
async function drawLists(leader, mapShown) {
  if (!leader) return;
  const { records } = await api("/api/attendance");
  $("#maplist").insertAdjacentHTML("beforeend", `<h2 style="margin-top:12px">오늘 출퇴근</h2><div class="card"><table><tr><th>이름</th><th>팀</th><th>출근</th><th>퇴근</th></tr>${records.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.team)}</td><td>${fmtT(r.in_at)}</td><td>${r.out_at ? fmtT(r.out_at) : '<span class="chip doing">근무중</span>'}</td></tr>`).join("") || '<tr><td colspan=4 class="muted">아직 출근 기록이 없습니다.</td></tr>'}</table></div>`);
}
function openCctv(c) {
  modal(`<h2>🎥 ${esc(c.name)}</h2>${c.url ? `<video id="cv" controls autoplay muted playsinline style="width:100%;border-radius:12px;background:#000"></video><p class="muted small">영상이 안 나오면 <a href="${esc(c.url)}" target="_blank" rel="noopener">새 창에서 열기</a></p>` : '<p class="muted">이 CCTV는 위치만 등록되어 있고 영상 주소가 없습니다.</p>'}
  <p class="muted small">출처: ${c.source === "manual" ? "직접 등록" : "국가교통정보센터(ITS)"} · ${esc(c.updated || "")}</p>${S.me.role === "admin" && c.source === "manual" ? '<button class="btn red" id="dc">이 CCTV 삭제</button>' : ""}`, () => {
    const v = $("#cv");
    if (v) {
      if (v.canPlayType("application/vnd.apple.mpegurl") || !/\.m3u8/.test(c.url)) v.src = c.url;
      else {
        const s = document.createElement("script"); s.src = "https://cdn.jsdelivr.net/npm/hls.js@1/dist/hls.min.js";
        s.onload = () => { if (window.Hls && Hls.isSupported()) { const h = new Hls(); h.loadSource(c.url); h.attachMedia(v); } else v.src = c.url; };
        document.head.appendChild(s);
      }
    }
    const dc = $("#dc"); if (dc) dc.onclick = run(async () => { await api(`/api/cctv/${c.id}`, { method: "DELETE" }); closeModal(); viewMap(); });
  });
}

/* ---------- 더보기 ---------- */
function viewMore() {
  setHeader("더보기");
  const b = S.badges || {};
  const admin = S.me.role === "admin";
  $("#main").innerHTML = `<div class="card row"><div class="avatar">${esc(S.me.name[0])}</div><div class="grow"><b>${esc(S.me.name)}</b> <span class="chip">${roleName[S.me.role]}</span><div class="muted small">${esc(S.me.team)} · ${esc(S.me.login)}</div></div></div>
  ${workbar()}
  <div class="menu">
   <button data-m="notices"><b>📢</b>공지사항${b.notice ? `<span class="badge">${b.notice}</span>` : ""}</button>
   <button data-m="reports"><b>📸</b>현장보고</button>
   <button data-m="approvals"><b>📝</b>전자결재${b.approval ? `<span class="badge">${b.approval}</span>` : ""}</button>
   <button data-m="notify"><b>🔔</b>알림</button>
   <button data-m="me"><b>🙂</b>내 정보</button>
   <button data-m="app"><b>📲</b>앱 설치</button>
   ${admin ? '<button data-m="staff"><b>👥</b>직원 관리</button><button data-m="settings"><b>⚙️</b>설정</button><button data-m="views"><b>🧾</b>위치 열람기록</button>' : ""}
  </div>`;
  $("#wb").onclick = run(S.working ? checkOut : checkIn);
  $("#main").querySelectorAll("[data-m]").forEach((x) => (x.onclick = () => ({ notices: viewNotices, reports: viewReports, approvals: viewApprovals, notify: viewNotifyList, me: viewMe, app: viewApp, staff: viewStaff, settings: viewSettings, views: viewViews })[x.dataset.m]()));
}
function backTo(title, btns = "") { setHeader(title, `<button id="back">←</button> ${btns}`); $("#back").onclick = () => go("more"); }

async function viewNotices() {
  if (S.tab !== "more") go("more");
  const { notices, can_post } = await api("/api/notices");
  backTo("공지사항", can_post ? '<button id="nn">＋</button>' : "");
  if (can_post) $("#nn").onclick = newNotice;
  $("#main").innerHTML = notices.map((n) => `<div class="card" data-id="${n.id}"><div class="row"><b class="grow">${n.must_read ? '<span class="chip high">필독</span> ' : ""}${esc(n.title)}</b>${n.i_read ? '<span class="chip done">확인</span>' : '<span class="chip pending">미확인</span>'}</div>
   <div class="muted small">${esc(n.author)} · ${n.created.slice(0, 16)} · 확인 ${n.read_count}/${n.total}</div></div>`).join("") || '<p class="muted">공지가 없습니다.</p>';
  $("#main").querySelectorAll(".card").forEach((c) => (c.onclick = () => openNotice(notices.find((n) => n.id == c.dataset.id))));
}
function openNotice(n) {
  modal(`<h2>${esc(n.title)}</h2><div class="muted small">${esc(n.author)} · ${n.created}</div><div style="white-space:pre-wrap;margin:12px 0">${renderBody(n.body)}</div>${fileHtml(n.file)}
  ${!n.i_read ? '<button class="btn big" id="ok">✔ 확인했습니다</button>' : '<p class="muted">✔ 확인했습니다</p>'}
  ${S.me.role !== "staff" ? '<button class="btn sec" id="who" style="margin-top:8px">확인한 사람 보기</button> <button class="btn red" id="del" style="margin-top:8px">삭제</button><div id="wl"></div>' : ""}`, () => {
    const ok = $("#ok"); if (ok) ok.onclick = run(async () => { await api(`/api/notices/${n.id}/read`, { method: "POST" }); closeModal(); pollNotify(); viewNotices(); });
    const who = $("#who"); if (who) who.onclick = run(async () => { const { reads } = await api(`/api/notices/${n.id}/reads`); $("#wl").innerHTML = `<table>${reads.map((r) => `<tr><td>${esc(r.name)}</td><td>${esc(r.team)}</td><td>${r.read_at ? r.read_at.slice(5, 16) : '<span class="chip pending">미확인</span>'}</td></tr>`).join("")}</table>`; });
    const del = $("#del"); if (del) del.onclick = run(async () => { if (!confirmBox("공지를 삭제할까요?")) return; await api(`/api/notices/${n.id}`, { method: "DELETE" }); closeModal(); viewNotices(); });
  });
}
function newNotice() {
  modal(`<h2>공지 작성</h2><label>제목</label><input id="t"><label>내용</label><textarea id="b" style="min-height:150px"></textarea>
  <label>첨부 (선택)</label><input type="file" id="f"><label class="row" style="color:var(--t)"><input type="checkbox" id="m" checked style="width:auto"> 필독 (확인 여부를 집계합니다)</label>
  <button class="btn big" id="sv" style="margin-top:10px">올리기</button>`, () => {
    $("#sv").onclick = run(async () => { let fid = null; if ($("#f").files[0]) fid = (await upload($("#f").files[0])).id; await api("/api/notices", { body: { title: $("#t").value, body: $("#b").value, must_read: $("#m").checked, file_id: fid } }); closeModal(); viewNotices(); });
  });
}
async function viewReports() {
  if (S.tab !== "more") go("more");
  backTo("현장보고", '<button id="nr">＋</button>');
  $("#nr").onclick = () => modal(`<h2>현장보고</h2><label>사진</label><input type="file" id="f" accept="image/*" capture="environment"><label>내용</label><textarea id="b" placeholder="예: 화천 행사장 부스 설치 완료"></textarea>
    <label class="row" style="color:var(--t)"><input type="checkbox" id="g" checked style="width:auto"> 현재 위치 함께 보내기</label><button class="btn big" id="sv" style="margin-top:10px">보고하기</button>`, () => {
    $("#sv").onclick = run(async () => { let fid = null; if ($("#f").files[0]) { toast("사진 올리는 중…"); fid = (await upload($("#f").files[0])).id; } const p = $("#g").checked ? await getPos() : null; await api("/api/reports", { body: { body: $("#b").value, file_id: fid, ...(p || {}) } }); closeModal(); viewReports(); });
  });
  const { reports } = await api("/api/reports");
  $("#main").innerHTML = reports.map((r) => `<div class="card"><b>${esc(r.user_name)}</b> <span class="muted small">${esc(r.team)} · ${r.created.slice(5, 16)}</span>${r.lat ? ` · <a href="https://map.kakao.com/link/map/${encodeURIComponent(r.user_name)},${r.lat},${r.lng}" target="_blank">📍지도</a>` : ""}<div style="white-space:pre-wrap;margin:6px 0">${esc(r.body)}</div>${fileHtml(r.file)}</div>`).join("") || '<p class="muted">보고가 없습니다.</p>';
}
const kindName = { expense: "지출", leave: "휴가", etc: "기타" }, apName = { pending: "대기", approved: "승인", rejected: "반려" };
async function viewApprovals() {
  if (S.tab !== "more") go("more");
  backTo("전자결재", '<button id="na">＋ 신청</button>');
  $("#na").onclick = () => modal(`<h2>결재 신청</h2><label>종류</label><select id="k"><option value="expense">지출</option><option value="leave">휴가</option><option value="etc">기타</option></select>
    <label>제목</label><input id="t"><div class="grid2"><div><label>금액(원, 지출)</label><input id="a" inputmode="numeric"></div><div></div><div><label>시작일(휴가)</label><input id="s" type="date"></div><div><label>종료일(휴가)</label><input id="e" type="date"></div></div>
    <label>사유</label><textarea id="r"></textarea><label>증빙 (영수증 사진 등)</label><input type="file" id="f"><button class="btn big" id="sv" style="margin-top:10px">신청</button>`, () => {
    $("#sv").onclick = run(async () => { let fid = null; if ($("#f").files[0]) fid = (await upload($("#f").files[0])).id; await api("/api/approvals", { body: { kind: $("#k").value, title: $("#t").value, amount: $("#a").value.replace(/\D/g, ""), start: $("#s").value, end: $("#e").value, reason: $("#r").value, file_id: fid } }); closeModal(); viewApprovals(); });
  });
  const { approvals, is_admin } = await api("/api/approvals");
  $("#main").innerHTML = approvals.map((a) => `<div class="card" data-id="${a.id}"><div class="row"><b class="grow"><span class="chip">${kindName[a.kind]}</span> ${esc(a.title)}</b><span class="chip ${a.status}">${apName[a.status]}</span></div>
    <div class="muted small">${esc(a.user_name)} · ${a.created.slice(5, 16)}${a.amount ? " · " + Number(a.amount).toLocaleString() + "원" : ""}${a.start ? ` · ${a.start}~${a.end || ""}` : ""}</div></div>`).join("") || '<p class="muted">결재 내역이 없습니다.</p>';
  $("#main").querySelectorAll(".card").forEach((c) => (c.onclick = () => {
    const a = approvals.find((x) => x.id == c.dataset.id);
    modal(`<h2>${esc(a.title)}</h2><p><span class="chip">${kindName[a.kind]}</span> <span class="chip ${a.status}">${apName[a.status]}</span></p>
      <p class="muted">신청: ${esc(a.user_name)} · ${a.created}</p>${a.amount ? `<p>금액: <b>${Number(a.amount).toLocaleString()}원</b></p>` : ""}${a.start ? `<p>기간: ${a.start} ~ ${a.end || ""}</p>` : ""}
      <div style="white-space:pre-wrap">${esc(a.reason)}</div>${fileHtml(a.file)}${a.decided_at ? `<p class="muted">처리: ${esc(a.decider)} · ${a.decided_at} ${a.comment ? "<br>" + esc(a.comment) : ""}</p>` : ""}
      ${is_admin && a.status === "pending" ? '<label>의견 (선택)</label><input id="cm"><div class="row" style="margin-top:10px"><button class="btn red grow" id="rj">반려</button><button class="btn grow" id="ap">승인</button></div>' : ""}`, () => {
      const dec = (st) => run(async () => { await api(`/api/approvals/${a.id}/decide`, { body: { status: st, comment: $("#cm").value } }); closeModal(); pollNotify(); viewApprovals(); });
      if ($("#ap")) { $("#ap").onclick = dec("approved"); $("#rj").onclick = dec("rejected"); }
    });
  }));
}
async function viewNotifyList() {
  if (S.tab !== "more") go("more");
  backTo("알림", '<button id="ra">모두 읽음</button>');
  const j = await api("/api/notify");
  $("#ra").onclick = run(async () => { await api("/api/notify/read", { body: { all: true } }); viewNotifyList(); });
  $("#main").innerHTML = (!NATIVE && "Notification" in window && Notification.permission !== "granted" ? '<button class="btn sec big" id="np" style="margin-bottom:10px">🔔 이 기기에서 알림 받기</button>' : "") +
    (j.items.map((n) => `<div class="card" data-link="${esc(n.link)}" style="${n.read ? "opacity:.6" : ""}">${esc(n.text)}<div class="muted small">${n.created.slice(5, 16)}</div></div>`).join("") || '<p class="muted">알림이 없습니다.</p>');
  const np = $("#np"); if (np) np.onclick = () => Notification.requestPermission().then(() => viewNotifyList());
  $("#main").querySelectorAll("[data-link]").forEach((c) => (c.onclick = () => {
    const [k, v] = c.dataset.link.split(":");
    if (k === "room") { go("chat"); openRoom(+v); } else if (k === "task") { go("tasks"); setTimeout(() => openTask(+v), 400); }
    else if (k === "notice") viewNotices(); else if (k === "approvals") viewApprovals(); else if (k === "reports") viewReports(); else if (k === "events") go("cal");
  }));
}
function viewMe() {
  if (S.tab !== "more") go("more");
  backTo("내 정보");
  $("#main").innerHTML = `<div class="card"><b>${esc(S.me.name)}</b> · ${esc(S.me.team)} · ${roleName[S.me.role]}<div class="muted small">아이디: ${esc(S.me.login)}</div></div>
  <div class="card"><b>위치정보 동의</b><div class="muted small">${S.me.loc_consent_at ? "동의함 (" + esc(S.me.loc_consent_at) + ")" : "동의하지 않음 — 출근 버튼을 누르면 동의 화면이 나옵니다."}</div>
  ${S.me.loc_consent_at ? '<button class="btn sec" id="wd" style="margin-top:8px">동의 철회</button>' : ""}</div>
  <button class="btn sec big" id="pw">비밀번호 변경</button><button class="btn red big" id="lo" style="margin-top:8px">로그아웃</button>
  <p class="muted small" style="text-align:center">로컬허브 워크 ${NATIVE ? "안드로이드 앱" : "웹"} </p>`;
  $("#pw").onclick = () => renderChangePw(false);
  $("#lo").onclick = run(async () => { await api("/api/logout", { method: "POST" }); if (NATIVE) try { NATIVE.stopTracking(); NATIVE.setToken(""); } catch (e) {} S.me = null; render(); });
  const wd = $("#wd"); if (wd) wd.onclick = run(async () => { if (S.working) await checkOut(); await api("/api/me/consent", { body: { agree: false } }); S.me.loc_consent_at = null; toast("동의를 철회했습니다."); viewMe(); });
}
function viewApp() {
  if (S.tab !== "more") go("more");
  backTo("앱 설치");
  $("#main").innerHTML = `<div class="card"><h2>📲 안드로이드 앱 (추천)</h2><p>화면을 꺼도 근무시간 동안 위치가 공유되고, 새 메시지 알림이 옵니다.</p>
  <a class="btn big" style="display:block;text-align:center;text-decoration:none" href="/download/app.apk">앱 내려받기 (APK)</a>
  <ol class="small"><li>위 버튼을 눌러 내려받기 → [열기]</li><li>"출처를 알 수 없는 앱" 경고가 나오면 [설정] → [이 출처 허용]을 켜고 뒤로 가기</li><li>[설치] → [열기] → 로그인</li><li>위치 권한은 <b>[항상 허용]</b>, 알림 권한은 <b>[허용]</b>을 눌러 주세요.</li></ol></div>
  <div class="card"><h2>🌐 아이폰·PC</h2><p class="small">사파리(아이폰)나 크롬에서 이 주소를 열고 [공유] → [홈 화면에 추가]를 누르면 앱처럼 쓸 수 있습니다. 위치는 앱을 열어 둔 동안만 공유됩니다.</p></div>`;
}
async function viewStaff() {
  if (S.tab !== "more") go("more");
  backTo("직원 관리", '<button id="nu">＋ 등록</button>');
  await loadCommon();
  $("#nu").onclick = () => modal(`<h2>직원 등록</h2><label>이름</label><input id="n"><label>아이디 (영문 소문자·숫자)</label><input id="l" autocapitalize="off"><label>휴대폰 (선택)</label><input id="ph" inputmode="tel">
    <div class="grid2"><div><label>팀</label><select id="t">${S.teams.map((x) => `<option>${esc(x)}</option>`).join("")}</select></div><div><label>권한</label><select id="r"><option value="staff">직원</option><option value="leader">팀장</option><option value="admin">대표(관리자)</option></select></div></div>
    <button class="btn big" id="sv" style="margin-top:12px">등록</button>`, () => {
    $("#sv").onclick = run(async () => {
      const j = await api("/api/users", { body: { name: $("#n").value, login: $("#l").value, phone: $("#ph").value, team: $("#t").value, role: $("#r").value } });
      modal(`<h2>등록 완료</h2><p>직원에게 아래 내용을 전달하세요. 첫 로그인 때 비밀번호를 바꾸게 됩니다.</p><div class="card">주소: ${location.origin}<br>아이디: <b>${esc($("#l").value)}</b><br>임시 비밀번호: <b>${esc(j.temp_password)}</b></div><button class="btn big" id="ok">확인</button>`, () => ($("#ok").onclick = () => { closeModal(); viewStaff(); }));
    });
  });
  $("#main").innerHTML = `<div class="list">${S.users.map((u) => `<div data-id="${u.id}" style="${u.active ? "" : "opacity:.5"}"><div class="avatar">${esc(u.name[0])}</div><div class="grow"><b>${esc(u.name)}</b> <span class="chip">${roleName[u.role]}</span>${u.active ? "" : ' <span class="chip">퇴사</span>'}<div class="muted small">${esc(u.team)} · ${esc(u.login)} · 위치동의 ${u.loc_consent_at ? "O" : "X"} · 최근 ${esc((u.last_seen || "-").slice(5, 16))}</div></div></div>`).join("")}</div>`;
  $("#main").querySelectorAll("[data-id]").forEach((d) => (d.onclick = () => {
    const u = S.users.find((x) => x.id == d.dataset.id);
    modal(`<h2>${esc(u.name)}</h2><label>이름</label><input id="n" value="${esc(u.name)}"><label>휴대폰</label><input id="ph" value="${esc(u.phone)}">
      <div class="grid2"><div><label>팀</label><select id="t">${S.teams.map((x) => `<option ${u.team === x ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div><div><label>권한</label><select id="r">${Object.entries(roleName).map(([k, v]) => `<option value="${k}" ${u.role === k ? "selected" : ""}>${v}</option>`).join("")}</select></div></div>
      <label class="row" style="color:var(--t)"><input type="checkbox" id="a" style="width:auto" ${u.active ? "checked" : ""}> 재직 중 (끄면 로그인 차단)</label>
      <div class="row" style="margin-top:12px"><button class="btn grow" id="sv">저장</button><button class="btn sec" id="rp">비밀번호 초기화</button></div>`, () => {
      $("#sv").onclick = run(async () => { await api(`/api/users/${u.id}`, { body: { name: $("#n").value, phone: $("#ph").value, team: $("#t").value, role: $("#r").value, active: $("#a").checked } }); closeModal(); viewStaff(); });
      $("#rp").onclick = run(async () => { const j = await api(`/api/users/${u.id}`, { body: { reset_password: true } }); modal(`<h2>임시 비밀번호</h2><div class="card">아이디: <b>${esc(u.login)}</b><br>임시 비밀번호: <b>${esc(j.temp_password)}</b></div><button class="btn big" id="ok">확인</button>`, () => ($("#ok").onclick = closeModal)); });
    });
  }));
}
async function viewSettings() {
  if (S.tab !== "more") go("more");
  backTo("설정");
  const { settings: s } = await api("/api/settings");
  const teamsTxt = (() => { try { return JSON.parse(s.teams).join(", "); } catch (e) { return s.teams; } })();
  $("#main").innerHTML = `<div class="card"><h2>회사·팀</h2><label>회사 이름</label><input id="company" value="${esc(s.company)}"><label>팀 (쉼표로 구분)</label><input id="teams" value="${esc(teamsTxt)}"></div>
  <div class="card"><h2>근무시간 · 위치</h2><div class="grid2"><div><label>시작</label><input id="work_start" type="time" value="${esc(s.work_start)}"></div><div><label>끝</label><input id="work_end" type="time" value="${esc(s.work_end)}"></div>
  <div><label>위치 보관 일수</label><input id="loc_keep_days" inputmode="numeric" value="${esc(s.loc_keep_days)}"></div><div><label>위치 전송 간격(초)</label><input id="loc_interval_sec" inputmode="numeric" value="${esc(s.loc_interval_sec)}"></div></div></div>
  <div class="card"><h2>지도 (카카오맵)</h2><label>카카오 JavaScript 키</label><input id="kakao_js_key" value="${esc(s.kakao_js_key)}" autocapitalize="off">
  <p class="muted small">developers.kakao.com → 내 애플리케이션 → 앱 키의 [JavaScript 키]. 같은 앱의 [플랫폼 → Web]에 ${esc(location.origin)} 을 등록해야 지도가 뜹니다.</p>
  <label>지도 중심 (위도,경도)</label><input id="map_center" value="${esc(s.map_center)}"></div>
  <div class="card"><h2>교통 CCTV (국가교통정보센터)</h2><label>ITS 인증키 ${s.its_api_key_set ? '<span class="chip done">등록됨</span>' : '<span class="chip pending">미등록</span>'}</label><input id="its_api_key" placeholder="${s.its_api_key_set ? "바꿀 때만 입력" : "its.go.kr 마이페이지의 인증키"}" autocapitalize="off">
  <label>CCTV 표시 범위 (경도최소,위도최소,경도최대,위도최대)</label><input id="cctv_bbox" value="${esc(s.cctv_bbox)}"><button class="btn sec" id="rc" style="margin-top:8px">CCTV 목록 새로 받기</button></div>
  <div class="card"><h2>회사·방범 CCTV 직접 등록</h2><div class="grid2"><div><label>이름</label><input id="cn" placeholder="예: 사내면 창고"></div><div><label>영상 주소 (선택)</label><input id="cu" placeholder="https://..."></div><div><label>위도</label><input id="clat" inputmode="decimal"></div><div><label>경도</label><input id="clng" inputmode="decimal"></div></div>
  <button class="btn sec" id="here" style="margin-top:8px">📍 지금 위치로 채우기</button> <button class="btn" id="ac" style="margin-top:8px">등록</button></div>
  <button class="btn big" id="sv">설정 저장</button>`;
  $("#sv").onclick = run(async () => {
    const b = {}; ["company", "work_start", "work_end", "loc_keep_days", "loc_interval_sec", "kakao_js_key", "map_center", "cctv_bbox"].forEach((k) => (b[k] = $("#" + k).value));
    b.teams = JSON.stringify($("#teams").value.split(",").map((x) => x.trim()).filter(Boolean));
    if ($("#its_api_key").value.trim()) b.its_api_key = $("#its_api_key").value.trim();
    await api("/api/settings", { body: b }); toast("저장했습니다."); const st = await api("/api/status"); S.teams = st.teams; await loadCommon(); kakaoLoading = null; viewSettings();
  });
  $("#rc").onclick = run(async () => { const j = await api("/api/cctv?refresh=1"); toast(j.message === "ok" ? `CCTV ${j.cctvs.length}곳을 받았습니다.` : j.message, 5000); });
  $("#here").onclick = run(async () => { const p = await getPos(); if (!p) throw new Error("위치를 가져오지 못했습니다."); $("#clat").value = p.lat.toFixed(6); $("#clng").value = p.lng.toFixed(6); });
  $("#ac").onclick = run(async () => { await api("/api/cctv", { body: { name: $("#cn").value, url: $("#cu").value, lat: $("#clat").value, lng: $("#clng").value } }); toast("등록했습니다."); ["cn", "cu", "clat", "clng"].forEach((k) => ($("#" + k).value = "")); });
}
async function viewViews() {
  if (S.tab !== "more") go("more");
  backTo("위치 열람기록");
  const { views } = await api("/api/map/views");
  $("#main").innerHTML = `<p class="muted small">누가 언제 직원 위치 지도를 열었는지 기록합니다.</p><div class="card"><table><tr><th>열람자</th><th>시각</th></tr>${views.map((v) => `<tr><td>${esc(v.name)}</td><td>${v.created}</td></tr>`).join("")}</table></div>`;
}

window.LHW = { refresh: () => pollNotify(), openRoom: (id) => { go("chat"); openRoom(id); } }; // 안드로이드 앱에서 호출
boot();
