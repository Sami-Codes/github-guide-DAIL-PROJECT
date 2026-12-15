import { ApiError, api, session } from "./api.js";
import { el } from "./dom.js";
import * as views from "./views.js";

const UUID = "[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}";
const routes = [
  { pattern: /^\/$/, view: views.home, title: "Home" },
  { pattern: /^\/login$/, view: views.login, title: "Sign in", guestOnly: true },
  { pattern: /^\/register$/, view: views.register, title: "Create account", guestOnly: true },
  { pattern: /^\/resources$/, view: views.resourceList, title: "Resources", needsLogin: true },
  { pattern: new RegExp(`^/resources/(${UUID})$`), view: views.resourceDetail, title: "Resource", needsLogin: true },
  { pattern: /^\/reservations$/, view: views.myReservations, title: "My reservations", needsLogin: true },
];

const main = document.querySelector("#main");
const nav = document.querySelector("#nav");
const state = { user: null };
let latestRender = 0;

function go(path) {
  if (window.location.hash === `#${path}`) render();
  else window.location.hash = path;
}

async function signIn(token) {
  session.token = token;
  state.user = await api("/users/me");
}

function signOut() {
  session.clear();
  state.user = null;
  go("/");
}

function renderNav(path) {
  const links = state.user
    ? [["/resources", "Resources"], ["/reservations", "My reservations"]]
    : [];
  const account = state.user
    ? [el("span", {}, state.user.full_name), el("button", { class: "button secondary small", type: "button", onclick: signOut }, "Sign out")]
    : [el("a", { href: "#/login" }, "Sign in"), el("a", { class: "button small", href: "#/register" }, "Create account")];
  nav.replaceChildren(
    ...links.map(([to, label]) => el("a", { href: `#${to}`, "aria-current": path.startsWith(to) ? "page" : null }, label)),
    el("div", { class: "nav-user" }, ...account),
  );
}

async function render() {
  const current = ++latestRender;
  const [path, queryString = ""] = (window.location.hash.slice(1) || "/").split("?");
  const query = Object.fromEntries(new URLSearchParams(queryString));
  let route = null;
  let params = [];
  for (const candidate of routes) {
    const found = path.match(candidate.pattern);
    if (found) {
      route = candidate;
      params = found.slice(1);
      break;
    }
  }

  try {
    if (session.token && !state.user) state.user = await api("/users/me");
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) return showError(error);
    session.clear();
  }
  if (current !== latestRender) return;

  if (route?.needsLogin && !state.user) return go(`/login?next=${encodeURIComponent(path)}`);
  if (route?.guestOnly && state.user) return go("/resources");

  renderNav(path);
  main.replaceChildren(el("p", { class: "muted", role: "status" }, "Loading…"));
  try {
    const view = route?.view ?? views.notFound;
    const content = await view({ params, query, user: state.user, go, refresh: render, signIn });
    if (current !== latestRender) return;
    main.replaceChildren(content);
    document.title = `${route?.title ?? "Not found"} · CampusBook`;
    main.focus({ preventScroll: true });
  } catch (error) {
    if (current !== latestRender) return;
    if (error instanceof ApiError && error.status === 401 && state.user) {
      session.clear();
      state.user = null;
      return go(`/login?expired=1&next=${encodeURIComponent(path)}`);
    }
    showError(error);
  }
}

function showError(error) {
  const message = error instanceof ApiError ? error.message : "Something went wrong. Please try again.";
  main.replaceChildren(el("div", { class: "notice error", role: "alert" }, el("p", {}, message)));
}

window.addEventListener("hashchange", render);
render();
