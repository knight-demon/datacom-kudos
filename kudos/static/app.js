import { setupComposer } from "./composer.js";

const $ = (selector) => document.querySelector(selector);
const avatar = (person) => `/static/avatars/${encodeURIComponent(person.avatar)}.svg`;
let user = null;
let demo = false;
let scope = "all";
let nextPage = null;
let feedRequest = 0;
let noticeTimer;

async function api(path, method = "GET", data) {
  const headers = { "X-Kudos-Request": "1" };
  if (data !== undefined) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(path, { method, headers, body: JSON.stringify(data) });
  } catch {
    throw new Error("Could not reach the server. Check your connection and retry.");
  }
  if (response.status === 204) return;
  const result = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && user) {
      showSession({ user: null, demo });
      $("#login-error").textContent = "Your session ended. Please sign in again.";
    }
    throw new Error(typeof result.detail === "string" ? result.detail : "Request failed. Please try again.");
  }
  return result;
}

function notify(text) {
  clearTimeout(noticeTimer);
  $("#notice").textContent = text;
  $("#notice").hidden = false;
  noticeTimer = setTimeout(() => { $("#notice").hidden = true; }, 3600);
}

function showSession(session) {
  user = session.user;
  demo = session.demo;
  $("#startup").hidden = true;
  $("#user-tools").hidden = $("#dashboard").hidden = !user;
  $("#signin").hidden = Boolean(user);
  $("#demo").hidden = !demo;
  $("#login").hidden = demo;
  $("#login-error").textContent = "";
  $("#login").reset();
  if (!user) {
    feedRequest++;
    document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
    resetComposer();
    $("#feed").replaceChildren();
    $("#reason").value = "";
    $("#notice").hidden = true;
    return;
  }
  $("#profile-photo").src = avatar(user);
  $("#profile-name").textContent = user.name;
  $(".account summary").setAttribute("aria-label", "Account menu for " + user.name);
  $("#profile-role").textContent = user.role === "admin" ? "Administrator" : user.team;
  $("#moderation-link").hidden = user.role !== "admin";
  loadFeed("all");
}

async function signIn(endpoint, payload) {
  const buttons = $("#signin").querySelectorAll("button");
  buttons.forEach(button => button.disabled = true);
  $("#login-error").textContent = "";
  try {
    showSession(await api(endpoint, "POST", payload));
  } catch (error) {
    $("#login-error").textContent = error.message;
  } finally {
    buttons.forEach(button => button.disabled = false);
  }
}

$("#login").onsubmit = event => {
  event.preventDefault();
  signIn("/api/login", { email: $("#email").value.trim(), password: $("#password").value });
};
document.querySelectorAll("[data-role]").forEach(button => {
  button.onclick = () => signIn("/api/demo", { role: button.dataset.role });
});
$("#logout").onclick = async () => {
  try {
    await api("/api/logout", "POST");
    $(".account").open = false;
    showSession({ user: null, demo });
  } catch (error) {
    notify(error.message);
  }
};

function relativeTime(seconds) {
  const minutes = Math.floor((Date.now() / 1000 - seconds) / 60);
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes}m ago`;
  if (minutes < 1440) return `${Math.floor(minutes / 60)}h ago`;
  if (minutes < 10080) return `${Math.floor(minutes / 1440)}d ago`;
  return new Date(seconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function configureHeart(button, post) {
  function update({ liked, like_count }) {
    button.setAttribute("aria-pressed", String(liked));
    button.setAttribute("aria-label", `${liked ? "Remove heart" : "Give a heart"} · ${like_count} hearts`);
    button.querySelector("span").textContent = like_count;
  }
  update(post);
  button.onclick = async () => {
    button.disabled = true;
    try {
      const liked = button.getAttribute("aria-pressed") !== "true";
      update(await api(`/api/kudos/${post.id}/heart`, "PUT", { liked }));
    } catch (error) {
      notify(error.message);
    } finally {
      button.disabled = false;
    }
  };
}

function cardFor(post) {
  const card = $("#card-template").content.firstElementChild.cloneNode(true);
  const find = selector => card.querySelector(selector);
  const hidden = scope === "hidden";
  find(".recipient").src = avatar(post.recipient);
  find("h3").textContent = post.recipient.name;
  find(".who p").textContent = post.recipient.team;
  find(".sticker").src = `/static/art/${post.badge}.svg`;
  find(".sticker").alt = post.badge + " sticker";
  find(".message").textContent = post.message;
  find(".sender").src = avatar(post.sender);
  find(".from span").textContent = "From " + post.sender.name;
  const time = find("time");
  const date = new Date(post.created_at * 1000);
  time.dateTime = date.toISOString();
  time.title = date.toLocaleString();
  time.textContent = relativeTime(post.created_at);

  if (hidden) {
    find(".reason").hidden = false;
    find(".reason").textContent = "Private reason · " + post.reason_for_moderation;
    find(".like").hidden = true;
  } else {
    configureHeart(find(".like"), post);
  }
  if (user.role === "admin") {
    const menu = find(".options");
    menu.hidden = false;
    find('[data-action="hide"]').hidden = hidden;
    find('[data-action="restore"]').hidden = !hidden;
    menu.querySelectorAll("button").forEach(button => {
      button.onclick = () => {
        menu.open = false;
        menu.querySelector("summary").focus();
        openModeration(post.id, button.dataset.action);
      };
    });
  }
  return card;
}

const emptyMessages = {
  all: "Be the first to give a teammate kudos.",
  sent: "Your thank-you messages will appear here once you send them.",
  received: "Kudos from your teammates will appear here.",
  hidden: "There are no hidden posts.",
};

async function loadFeed(filter = scope, append = false) {
  // Ignore a slow response when a newer filter or session has taken its place.
  const request = ++feedRequest;
  scope = filter;
  const hidden = filter === "hidden";
  const feed = $("#feed");
  const status = $("#feed-status");
  $("#filters").hidden = hidden;
  $("#back-wall").hidden = !hidden;
  $("#wall-title").textContent = hidden ? "Hidden posts" : "Kudos wall";
  document.querySelectorAll("[data-scope]").forEach(button => {
    button.setAttribute("aria-pressed", String(button.dataset.scope === scope));
  });
  if (!append) {
    feed.replaceChildren();
    nextPage = null;
  }
  $("#more").hidden = true;
  status.textContent = "Loading kudos…";
  const params = new URLSearchParams({ scope });
  if (append && nextPage) params.set("before", nextPage);
  try {
    const result = await api("/api/kudos?" + params);
    if (request !== feedRequest) return;
    nextPage = result.next_before;
    feed.append(...result.items.map(cardFor));
    status.textContent = feed.childElementCount ? "" : emptyMessages[scope];
  } catch (error) {
    if (request !== feedRequest) return;
    status.textContent = error.message + " ";
    const retry = document.createElement("button");
    retry.className = "retry";
    retry.textContent = "Retry";
    retry.onclick = () => loadFeed(filter, append);
    status.append(retry);
  }
  $("#more").hidden = !nextPage;
}

document.querySelectorAll("[data-scope]").forEach(button => {
  button.onclick = () => loadFeed(button.dataset.scope);
});
$("#more").onclick = () => loadFeed(scope, true);
$("#refresh").onclick = () => loadFeed();
$("#moderation-link").onclick = () => loadFeed("hidden");
$("#back-wall").onclick = () => loadFeed("all");

const resetComposer = setupComposer({
  api, avatar,
  onSent() {
    loadFeed("all");
    notify("Your kudos is on the wall!");
    window.scrollTo({ top: 0 });
  },
});

const actions = {
  hide: ["Hide post", "Only administrators will be able to see this post and your reason.", "Post hidden."],
  restore: ["Restore post", "The post will return to its original place on the wall.", "Post restored."],
  delete: ["Delete permanently", "This will remove the message and all its hearts. This action cannot be undone.", "Post deleted."],
};

function openModeration(id, action) {
  const dialog = $("#moderator");
  const [label, explanation, success] = actions[action];
  $("#moderator-title").textContent = label + "?";
  $("#action-explanation").textContent = explanation;
  $("#reason-field").hidden = action !== "hide";
  $("#reason").value = $("#moderation-error").textContent = "";
  $("#confirm").textContent = label;
  $("#confirm").classList.toggle("danger", action === "delete");
  dialog.showModal();
  if (action === "hide") $("#reason").focus();
  $("#moderate-form").onsubmit = async event => {
    event.preventDefault();
    const reason = $("#reason").value.trim();
    if (action === "hide" && (!reason || [...reason].length > 200)) {
      $("#moderation-error").textContent = "Enter a reason of 1 to 200 characters.";
      return;
    }
    $("#confirm").disabled = true;
    try {
      const path = `/api/kudos/${id}`;
      if (action === "delete") await api(path, "DELETE");
      else await api(path, "PATCH", { is_visible: action === "restore", reason });
      dialog.close();
      notify(success);
      await loadFeed();
      $("#refresh").focus({ preventScroll: true });
    } catch (error) {
      $("#moderation-error").textContent = error.message;
    } finally {
      $("#confirm").disabled = false;
    }
  };
}

document.querySelectorAll("[data-close]").forEach(button => {
  button.onclick = () => button.closest("dialog").close();
});
document.addEventListener("click", event => {
  for (const menu of document.querySelectorAll("details[open]")) {
    if (!menu.contains(event.target)) menu.open = false;
  }
});
document.addEventListener("keydown", event => {
  if (event.key === "Escape") {
    document.querySelectorAll("details[open]").forEach(menu => {
      menu.open = false;
      menu.querySelector("summary").focus();
    });
  }
});

async function start() {
  try {
    showSession(await api("/api/session"));
  } catch (error) {
    const retry = document.createElement("button");
    retry.textContent = "Retry";
    retry.className = "retry";
    retry.onclick = start;
    $("#startup").replaceChildren(error.message + " ", retry);
  }
}
start();
