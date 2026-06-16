// Better Board — frontend logic
//
// Loads the user's workspace (teams -> boards), shows it as a "branches" tree
// in the sidebar, and renders the selected board's dynamic columns and cards.
// Cards can be added, edited, labelled, dragged/reordered, deleted, and
// commented on (in a detail panel).

const LABELS = window.LABELS || [];
const TEMPLATES = window.TEMPLATES || [];
const LABEL_BY_KEY = {};
LABELS.forEach((l) => (LABEL_BY_KEY[l.key] = l));

// --- App state -------------------------------------------------------------
let workspace = [];        // [{id, name, is_owner, boards:[], members:[]}]
let currentBoardId = null; // id of the board on screen
let currentBoard = null;   // {id, name, team_id, columns:[], members:[]}
let draggedEl = null;
let dropped = false;

// --- Generic fetch helper (handles auth expiry) ----------------------------
async function api(path, options) {
  const res = await fetch(path, options);
  if (res.status === 401) {
    window.location = "/login";
    throw new Error("unauthorized");
  }
  return res;
}

// --- Workspace + sidebar tree ----------------------------------------------
async function loadWorkspace() {
  const res = await api("/api/workspace");
  workspace = await res.json();
  renderTree();
}

function renderTree() {
  const tree = document.getElementById("tree");
  tree.innerHTML = "";

  workspace.forEach((team) => {
    const teamEl = document.createElement("div");
    teamEl.className = "tree-team";

    const head = document.createElement("div");
    head.className = "tree-team-head";
    const name = document.createElement("span");
    name.className = "tree-team-name";
    name.textContent = team.name;
    head.appendChild(name);
    if (team.is_owner) {
      const badge = document.createElement("span");
      badge.className = "owner-badge";
      badge.textContent = "owner";
      head.appendChild(badge);
    }
    teamEl.appendChild(head);

    // Members line.
    const members = document.createElement("div");
    members.className = "tree-members";
    members.textContent = team.members.map((m) => m.username).join(", ");
    teamEl.appendChild(members);

    // Boards = the branches.
    const boards = document.createElement("ul");
    boards.className = "tree-boards";
    team.boards.forEach((board) => {
      const li = document.createElement("li");
      li.className = "tree-board" + (board.id === currentBoardId ? " active" : "");
      li.textContent = board.name;
      li.addEventListener("click", () => selectBoard(board.id));
      boards.appendChild(li);
    });
    teamEl.appendChild(boards);

    // Per-team actions.
    const actions = document.createElement("div");
    actions.className = "tree-actions";
    const addBoard = document.createElement("button");
    addBoard.className = "ghost-btn";
    addBoard.textContent = "+ Board";
    addBoard.addEventListener("click", () => createBoard(team.id));
    const invite = document.createElement("button");
    invite.className = "ghost-btn";
    invite.textContent = "Invite";
    invite.addEventListener("click", () => inviteMember(team.id, team.name));
    actions.append(addBoard, invite);
    teamEl.appendChild(actions);

    tree.appendChild(teamEl);
  });
}

// --- Board selection + dynamic columns -------------------------------------
async function selectBoard(boardId) {
  currentBoardId = boardId;
  const res = await api("/api/boards/" + boardId);
  currentBoard = await res.json();

  const team = workspace.find((t) => t.id === currentBoard.team_id);
  document.getElementById("board-name").textContent = currentBoard.name;
  document.getElementById("board-team").textContent = team ? team.name : "";

  renderColumns();
  renderTree(); // refresh active highlight
  await loadCards();
}

function renderColumns() {
  const board = document.getElementById("board");
  board.innerHTML = "";

  currentBoard.columns.forEach((column) => {
    const section = document.createElement("section");
    section.className = "column";
    section.dataset.column = column.key;

    const title = document.createElement("h2");
    title.className = "column-title";
    const label = document.createElement("span");
    label.textContent = column.label;
    const count = document.createElement("span");
    count.className = "column-count";
    count.id = "count-" + column.key;
    count.textContent = "0";
    title.append(label, count);

    const cards = document.createElement("div");
    cards.className = "cards";
    cards.id = "col-" + column.key;

    const form = document.createElement("form");
    form.className = "quick-add";
    form.dataset.column = column.key;
    const input = document.createElement("input");
    input.type = "text";
    input.placeholder = "+ Add a card";
    input.setAttribute("aria-label", "Add a card to " + column.label);
    form.appendChild(input);

    section.append(title, cards, form);
    board.appendChild(section);
  });

  bindQuickAdd();
  bindDragAndDrop();
}

// --- Cards -----------------------------------------------------------------
async function loadCards() {
  const res = await api("/api/boards/" + currentBoardId + "/cards");
  const cards = await res.json();
  renderCards(cards);
}

function renderCards(cards) {
  document.querySelectorAll(".cards").forEach((c) => (c.innerHTML = ""));
  cards.forEach((card) => {
    const col = document.getElementById("col-" + card.column);
    if (col) col.appendChild(buildCard(card));
  });
  updateColumnsMeta();
}

function buildCard(card) {
  const el = document.createElement("div");
  el.className = "card";
  el.dataset.id = card.id;
  el.draggable = true;

  el.addEventListener("dragstart", () => {
    draggedEl = el;
    dropped = false;
    el.classList.add("dragging");
  });
  el.addEventListener("dragend", () => {
    el.classList.remove("dragging");
    draggedEl = null;
    document.querySelectorAll(".column.drag-over").forEach((c) => c.classList.remove("drag-over"));
    if (!dropped) loadCards();
  });
  el.addEventListener("dblclick", () => openDetail(card));

  if (card.labels && card.labels.length) {
    const chips = document.createElement("div");
    chips.className = "card-labels";
    card.labels.forEach((key) => {
      const label = LABEL_BY_KEY[key];
      if (!label) return;
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.style.background = label.color;
      chip.textContent = label.name;
      chips.appendChild(chip);
    });
    el.appendChild(chips);
  }

  const title = document.createElement("div");
  title.className = "card-title";
  title.textContent = card.title;
  el.appendChild(title);

  if (card.description) {
    const desc = document.createElement("div");
    desc.className = "card-desc";
    desc.textContent = card.description;
    el.appendChild(desc);
  }

  const del = document.createElement("button");
  del.className = "card-delete";
  del.textContent = "✕";
  del.title = "Delete card";
  del.addEventListener("click", (e) => {
    e.stopPropagation();
    deleteCard(card.id);
  });
  el.appendChild(del);

  return el;
}

function updateColumnsMeta() {
  currentBoard.columns.forEach((column) => {
    const cardsEl = document.getElementById("col-" + column.key);
    if (!cardsEl) return;
    const count = cardsEl.querySelectorAll(".card").length;
    const countEl = document.getElementById("count-" + column.key);
    if (countEl) countEl.textContent = count;
    if (count === 0) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "No cards yet";
      cardsEl.appendChild(empty);
    }
  });
}

// --- Card detail panel (edit + comments) -----------------------------------
async function openDetail(card) {
  const overlay = document.getElementById("overlay");
  const detail = document.getElementById("detail");
  detail.innerHTML = "";

  const close = document.createElement("button");
  close.className = "detail-close";
  close.textContent = "✕";
  close.addEventListener("click", closeDetail);

  const titleInput = document.createElement("input");
  titleInput.className = "detail-title";
  titleInput.value = card.title;

  const descInput = document.createElement("textarea");
  descInput.className = "detail-desc";
  descInput.value = card.description || "";
  descInput.placeholder = "Add a description…";

  // Move-to-column selector (uses this board's columns).
  const colSelect = document.createElement("select");
  colSelect.className = "detail-col";
  currentBoard.columns.forEach((c) => {
    const opt = document.createElement("option");
    opt.value = c.key;
    opt.textContent = c.label;
    if (c.key === card.column) opt.selected = true;
    colSelect.appendChild(opt);
  });

  const labelBox = document.createElement("div");
  labelBox.className = "edit-labels";
  LABELS.forEach((label) => {
    const wrap = document.createElement("label");
    wrap.className = "label-option";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.value = label.key;
    cb.checked = (card.labels || []).includes(label.key);
    const swatch = document.createElement("span");
    swatch.className = "chip";
    swatch.style.background = label.color;
    swatch.textContent = label.name;
    wrap.append(cb, swatch);
    labelBox.appendChild(wrap);
  });

  const actions = document.createElement("div");
  actions.className = "detail-actions";
  const save = document.createElement("button");
  save.className = "edit-save";
  save.textContent = "Save";
  save.addEventListener("click", () => {
    const title = titleInput.value.trim();
    if (!title) {
      titleInput.focus();
      return;
    }
    const labels = [...labelBox.querySelectorAll("input:checked")].map((c) => c.value);
    saveCard(card.id, {
      title,
      description: descInput.value,
      column: colSelect.value,
      labels,
    });
  });
  const del = document.createElement("button");
  del.className = "edit-cancel";
  del.textContent = "Delete";
  del.addEventListener("click", () => deleteCard(card.id, true));
  actions.append(save, del);

  // Comments section.
  const commentsWrap = document.createElement("div");
  commentsWrap.className = "comments";
  const cHead = document.createElement("h3");
  cHead.textContent = "Comments";
  const cList = document.createElement("div");
  cList.className = "comment-list";
  cList.id = "comment-list";
  const cForm = document.createElement("form");
  cForm.className = "comment-form";
  const cInput = document.createElement("input");
  cInput.type = "text";
  cInput.placeholder = "Write a comment…";
  cForm.appendChild(cInput);
  cForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const body = cInput.value.trim();
    if (!body) return;
    addComment(card.id, body, cInput);
  });
  commentsWrap.append(cHead, cList, cForm);

  detail.append(close, titleInput, colSelect, descInput, labelBox, actions, commentsWrap);
  overlay.classList.remove("hidden");
  titleInput.focus();

  loadComments(card.id);
}

function closeDetail() {
  document.getElementById("overlay").classList.add("hidden");
}

// Close when clicking the dimmed background (but not the panel itself).
document.getElementById("overlay").addEventListener("click", (e) => {
  if (e.target.id === "overlay") closeDetail();
});

async function loadComments(cardId) {
  const res = await api("/api/cards/" + cardId + "/comments");
  const comments = await res.json();
  const list = document.getElementById("comment-list");
  if (!list) return;
  list.innerHTML = "";
  if (!comments.length) {
    const empty = document.createElement("p");
    empty.className = "comment-empty";
    empty.textContent = "No comments yet.";
    list.appendChild(empty);
    return;
  }
  comments.forEach((c) => {
    const item = document.createElement("div");
    item.className = "comment";
    const meta = document.createElement("div");
    meta.className = "comment-meta";
    meta.textContent = `${c.username} · ${c.created_at}`;
    const body = document.createElement("div");
    body.className = "comment-body";
    body.textContent = c.body;
    item.append(meta, body);
    list.appendChild(item);
  });
}

// --- API actions -----------------------------------------------------------
async function addCard(title, column) {
  await api("/api/boards/" + currentBoardId + "/cards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, column }),
  });
  await loadCards();
}

async function saveCard(id, changes) {
  await api("/api/cards/" + id, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(changes),
  });
  closeDetail();
  await loadCards();
}

async function deleteCard(id, fromDetail) {
  await api("/api/cards/" + id, { method: "DELETE" });
  if (fromDetail) closeDetail();
  await loadCards();
}

async function reorderColumn(column, ids) {
  await api("/api/cards/reorder", {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ board_id: currentBoardId, column, ids }),
  });
  await loadCards();
}

async function addComment(cardId, body, input) {
  await api("/api/cards/" + cardId + "/comments", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ body }),
  });
  input.value = "";
  loadComments(cardId);
}

// --- Team / board creation + invites ---------------------------------------
async function createTeam() {
  const name = prompt("Name your new team:");
  if (!name || !name.trim()) return;
  await api("/api/teams", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: name.trim() }),
  });
  await loadWorkspace();
}

async function createBoard(teamId) {
  const name = prompt("Name your new board:");
  if (!name || !name.trim()) return;
  const options = TEMPLATES.map((t) => `${t.key} (${t.name})`).join(", ");
  const template = prompt("Workflow template — choose one:\n" + options, TEMPLATES[0] ? TEMPLATES[0].key : "basic");
  if (template === null) return;
  const res = await api("/api/boards", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ team_id: teamId, name: name.trim(), template: template.trim() }),
  });
  const board = await res.json();
  await loadWorkspace();
  selectBoard(board.id);
}

async function inviteMember(teamId, teamName) {
  const username = prompt(`Invite a user to "${teamName}" by username:`);
  if (!username || !username.trim()) return;
  const res = await api("/api/teams/" + teamId + "/members", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username: username.trim() }),
  });
  if (res.status === 404) alert("No user with that username.");
  else if (res.status === 409) alert("That user is already on the team.");
  await loadWorkspace();
}

document.getElementById("new-team").addEventListener("click", createTeam);

// --- Quick-add + drag & drop (rebound on each board render) -----------------
function bindQuickAdd() {
  document.querySelectorAll(".quick-add").forEach((form) => {
    const column = form.dataset.column;
    const input = form.querySelector("input");
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      const title = input.value.trim();
      if (!title) return;
      addCard(title, column);
      input.value = "";
    });
  });
}

function getDragAfterElement(container, y) {
  const cards = [...container.querySelectorAll(".card:not(.dragging)")];
  let closest = { offset: -Infinity, element: null };
  cards.forEach((child) => {
    const box = child.getBoundingClientRect();
    const offset = y - box.top - box.height / 2;
    if (offset < 0 && offset > closest.offset) closest = { offset, element: child };
  });
  return closest.element;
}

function bindDragAndDrop() {
  document.querySelectorAll(".cards").forEach((container) => {
    const columnEl = container.closest(".column");
    const column = columnEl.dataset.column;

    container.addEventListener("dragover", (e) => {
      e.preventDefault();
      if (!draggedEl) return;
      columnEl.classList.add("drag-over");
      const after = getDragAfterElement(container, e.clientY);
      if (after == null) container.appendChild(draggedEl);
      else container.insertBefore(draggedEl, after);
    });

    container.addEventListener("drop", (e) => {
      e.preventDefault();
      dropped = true;
      columnEl.classList.remove("drag-over");
      const ids = [...container.querySelectorAll(".card")].map((el) => Number(el.dataset.id));
      reorderColumn(column, ids);
    });
  });
}

// --- Start -----------------------------------------------------------------
async function init() {
  await loadWorkspace();
  // Open the first board we can find.
  for (const team of workspace) {
    if (team.boards.length) {
      selectBoard(team.boards[0].id);
      break;
    }
  }
}

init();
