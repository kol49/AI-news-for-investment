const state = {
  category: "",
};

const statusEl = document.querySelector("#status");
const articlesEl = document.querySelector("#articles");
const template = document.querySelector("#articleTemplate");
const sourcesEditor = document.querySelector("#sourcesEditor");

function setStatus(text) {
  statusEl.textContent = text;
}

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(payload.error || response.statusText);
  }
  return payload;
}

async function loadSources() {
  const payload = await requestJson("/api/sources");
  sourcesEditor.value = JSON.stringify(payload, null, 2);
}

async function saveSources() {
  const parsed = JSON.parse(sourcesEditor.value);
  await requestJson("/api/sources", {
    method: "PUT",
    body: JSON.stringify(parsed),
  });
  setStatus("Источники сохранены");
}

async function loadArticles() {
  const suffix = state.category ? `?category=${encodeURIComponent(state.category)}` : "";
  const payload = await requestJson(`/api/articles${suffix}`);
  renderArticles(payload.articles);
  setStatus(`Новостей: ${payload.articles.length}`);
}

function renderArticles(articles) {
  articlesEl.textContent = "";
  if (!articles.length) {
    const empty = document.createElement("p");
    empty.className = "muted";
    empty.textContent = "Пока нет новостей. Нажмите Refresh.";
    articlesEl.append(empty);
    return;
  }
  for (const article of articles) {
    const node = template.content.cloneNode(true);
    const root = node.querySelector(".article");
    const badge = node.querySelector(".badge");
    badge.textContent = article.category;
    badge.classList.add(article.category);
    node.querySelector(".source").textContent = `${article.source_name} · ${formatDate(article.published_at)}`;
    const title = node.querySelector(".title");
    title.textContent = article.title;
    title.href = article.url;
    node.querySelector(".summary").textContent = article.summary || "Без описания";
    node.querySelector(".impact").textContent = `Impact ${article.impact_score}/100`;
    node.querySelector(".relevance").textContent = `Relevance ${article.relevance_score}/100`;
    node.querySelector(".sentiment").textContent = `Sentiment ${Number(article.sentiment_score).toFixed(2)}`;
    node.querySelector(".assets").textContent = `Assets ${article.assets.join(", ")}`;
    node.querySelector(".thesis").textContent = article.thesis;
    node.querySelector(".forecast").textContent = article.forecast;
    renderAnalogs(node.querySelector(".analogs"), article.analogs || []);
    const form = node.querySelector(".feedback");
    form.addEventListener("submit", (event) => submitFeedback(event, article.id, root));
    articlesEl.append(node);
  }
}

function renderAnalogs(container, analogs) {
  container.textContent = "";
  if (!analogs.length) {
    return;
  }
  const title = document.createElement("h3");
  title.textContent = "Похожие события";
  container.append(title);
  for (const analog of analogs.slice(0, 3)) {
    const item = document.createElement("div");
    item.className = "analog";
    const main = analog.url
      ? `<a href="${escapeAttr(analog.url)}" target="_blank" rel="noreferrer">${escapeHtml(analog.title)}</a>`
      : escapeHtml(analog.title);
    item.innerHTML = `${main}<br><span>${escapeHtml(analog.reason || analog.market_pattern || "")}</span>`;
    container.append(item);
  }
}

async function submitFeedback(event, articleId, root) {
  event.preventDefault();
  const submitter = event.submitter;
  const form = event.currentTarget;
  const note = form.elements.note.value;
  await requestJson("/api/feedback", {
    method: "POST",
    body: JSON.stringify({
      article_id: articleId,
      vote: Number(submitter.value),
      note,
    }),
  });
  root.style.borderColor = submitter.value === "1" ? "#0f766e" : "#b91c1c";
  form.elements.note.value = "";
  setStatus("Обратная связь сохранена");
}

async function refresh() {
  setStatus("Загружаю источники и анализирую новости...");
  const result = await requestJson("/api/refresh", { method: "POST" });
  const errors = result.errors?.length ? `, ошибок источников: ${result.errors.length}` : "";
  setStatus(`Обработано: ${result.processed}${errors}`);
  await loadArticles();
}

async function showDoctor() {
  const payload = await requestJson("/api/doctor");
  setStatus(`Источников: ${payload.enabled_sources}, статей в БД: ${payload.article_count}, feedback: ${payload.feedback_count}`);
}

function formatDate(value) {
  if (!value) return "дата неизвестна";
  return new Intl.DateTimeFormat("ru", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(new Date(value));
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function escapeAttr(value) {
  return escapeHtml(value).replaceAll("'", "&#39;");
}

document.querySelector("#refreshBtn").addEventListener("click", () => refresh().catch((error) => setStatus(error.message)));
document.querySelector("#saveSourcesBtn").addEventListener("click", () => saveSources().catch((error) => setStatus(error.message)));
document.querySelector("#doctorBtn").addEventListener("click", () => showDoctor().catch((error) => setStatus(error.message)));

document.querySelectorAll(".segmented button").forEach((button) => {
  button.addEventListener("click", async () => {
    document.querySelectorAll(".segmented button").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    state.category = button.dataset.category;
    await loadArticles();
  });
});

loadSources().catch((error) => setStatus(error.message));
loadArticles().catch((error) => setStatus(error.message));
