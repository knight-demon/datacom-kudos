const stickers = ["star", "heart", "flower", "bolt", "trophy", "rocket"];
const limit = 500;

export function setupComposer({ api, avatar, onSent }) {
  const byId = id => document.getElementById(id);
  const dialog = byId("composer");
  const form = byId("post-form");
  const search = byId("search");
  const searchWrap = search.closest(".search-wrap");
  const list = byId("people");
  const chosen = byId("chosen");
  const message = byId("message");
  const counter = byId("counter");
  const error = byId("post-error");
  const submit = byId("submit-post");
  let directory = null;
  let recipient = null;
  let active = -1;
  let version = 0;

  for (const badge of stickers) {
    const label = document.createElement("label");
    label.className = "badge-choice";
    label.title = badge[0].toUpperCase() + badge.slice(1);
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "badge";
    radio.value = badge;
    radio.defaultChecked = badge === "star";
    const image = new Image();
    image.alt = label.title;
    image.src = `/static/art/${badge}.svg`;
    label.append(radio, image);
    byId("badges").append(label);
  }

  function closeList() {
    active = -1;
    list.hidden = true;
    list.replaceChildren();
    search.setAttribute("aria-expanded", "false");
    search.removeAttribute("aria-activedescendant");
  }

  function choose(person) {
    closeList();
    recipient = person;
    chosen.hidden = !person;
    searchWrap.hidden = !!person;
    chosen.querySelector("span").textContent = person?.name ?? "";
    const image = chosen.querySelector("img");
    if (person) image.src = avatar(person);
    else image.removeAttribute("src");
    search.value = "";
    search.removeAttribute("aria-invalid");
    error.replaceChildren();
  }

  function showList() {
    closeList();
    if (recipient || search.disabled) return;
    const query = search.value.trim().toLowerCase();
    const matches = directory?.filter(person =>
      `${person.name} ${person.team}`.toLowerCase().includes(query)
    );
    list.hidden = false;
    search.setAttribute("aria-expanded", "true");
    if (!matches?.length) {
      const note = document.createElement("div");
      note.className = "list-note";
      note.setAttribute("role", "option");
      note.setAttribute("aria-disabled", "true");
      note.textContent = !directory ? "Loading colleagues…" :
        directory.length ? "No names or teams match." : "No colleagues available.";
      list.append(note);
      return;
    }
    for (const person of matches) {
      const option = document.createElement("div");
      option.id = `colleague-${person.id}`;
      option.className = "person";
      option.setAttribute("role", "option");
      option.setAttribute("aria-selected", "false");
      const image = new Image();
      image.className = "avatar";
      image.alt = "";
      image.src = avatar(person);
      const info = document.createElement("span");
      const name = document.createElement("strong");
      name.textContent = person.name;
      const team = document.createElement("small");
      team.textContent = person.team;
      info.append(name, team);
      option.append(image, info);
      option.addEventListener("click", () => {
        choose(person);
        message.focus();
      });
      list.append(option);
    }
    list.scrollTop = 0;
  }

  search.addEventListener("click", showList);
  search.addEventListener("input", showList);
  search.addEventListener("blur", closeList);
  // Keep focus on the combobox until the option click has been handled.
  list.addEventListener("mousedown", event => event.preventDefault());
  search.addEventListener("keydown", event => {
    if (event.isComposing) return;
    if (event.key === "Escape" && !list.hidden) {
      event.preventDefault();
      closeList();
    } else if (event.key === "Enter") {
      event.preventDefault();
      if (list.hidden) showList();
      else list.querySelectorAll(".person")[Math.max(active, 0)]?.click();
    } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (list.hidden) showList();
      const options = list.querySelectorAll(".person");
      if (!options.length) return;
      options[active]?.setAttribute("aria-selected", "false");
      const down = event.key === "ArrowDown";
      if (active < 0) active = down ? 0 : options.length - 1;
      else active = (active + (down ? 1 : -1) + options.length) % options.length;
      const current = options[active];
      current.setAttribute("aria-selected", "true");
      search.setAttribute("aria-activedescendant", current.id);
      current.scrollIntoView({ block: "nearest" });
    }
  });

  byId("remove").addEventListener("click", () => {
    choose(null);
    search.focus();
    showList();
  });

  async function loadDirectory() {
    const request = ++version;
    error.replaceChildren();
    search.disabled = false;
    search.focus();
    try {
      const { items } = await api("/api/colleagues");
      if (version !== request || !dialog.open) return;
      directory = items;
      if (!list.hidden) showList();
    } catch (err) {
      if (version !== request || !dialog.open) return;
      closeList();
      search.disabled = true;
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "btn plain";
      retry.textContent = "Retry";
      retry.addEventListener("click", loadDirectory);
      error.replaceChildren(err.message + " ", retry);
    }
  }

  function countMessage() {
    // String.length counts UTF-16 units. The API counts Unicode code points.
    const length = Array.from(message.value.trim()).length;
    counter.textContent = `${length} / ${limit}`;
    counter.classList.toggle("over", length > limit);
    message.setAttribute("aria-invalid", String(length > limit));
    return length;
  }
  message.addEventListener("input", () => {
    countMessage();
    if (recipient) error.replaceChildren();
  });

  function setSaving(saving) {
    submit.disabled = byId("remove").disabled = saving;
    form.querySelector("fieldset").disabled = saving;
    message.readOnly = saving;
    form.setAttribute("aria-busy", String(saving));
    submit.firstChild.textContent = saving ? "Sending… " : "Send kudos ";
  }

  form.noValidate = true;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (submit.disabled || search.disabled) return;
    if (!recipient) {
      error.textContent = "Choose a colleague to thank.";
      search.setAttribute("aria-invalid", "true");
      search.focus();
      showList();
      return;
    }
    const length = countMessage();
    if (!length || length > limit) {
      error.textContent = length ? "Please shorten your message to 500 characters." :
        "Write a message to your colleague.";
      message.setAttribute("aria-invalid", "true");
      message.focus();
      return;
    }
    error.replaceChildren();
    setSaving(true);
    const request = version;
    try {
      await api("/api/kudos", "POST", {
        recipient_id: recipient.id,
        message: message.value.trim(),
        badge: form.elements.badge.value,
      });
    } catch (err) {
      if (request === version) {
        setSaving(false);
        error.textContent = err.message;
      }
      return;
    }
    if (request !== version) return;
    dialog.close();
    onSent();
  });

  function reset() {
    ++version; // Ignore responses belonging to a previous dialog or session.
    if (dialog.open) dialog.close();
    directory = null;
    search.disabled = false;
    setSaving(false);
    form.reset();
    choose(null);
    countMessage();
  }

  byId("compose").addEventListener("click", () => {
    dialog.showModal();
    loadDirectory();
  });
  dialog.addEventListener("close", () => {
    if (!dialog.open) reset();
  });
  return reset;
}
