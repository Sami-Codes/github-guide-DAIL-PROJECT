// Each view receives { params, query, user, go, refresh, signIn } and returns a DOM node.
// Views only display data and collect input: every rule is enforced by the API.
import { ApiError, api } from "./api.js";
import { TYPE_LABELS, el, formatDate, formatRange, formatTime, pad, toDateValue, toTimeValue } from "./dom.js";

const PAGE_SIZE = 10;
const TIMELINE_FROM = 7; // the day timeline shows 07:00 to 22:00
const TIMELINE_TO = 22;

// Building blocks

function notice(kind, ...content) {
  return el("div", { class: `notice ${kind}`, role: kind === "error" ? "alert" : "status" }, ...content);
}

function errorNotice(error) {
  const lines = error.details?.length ? error.details.map((d) => `${d.field}: ${d.message}`) : [error.message];
  return notice("error", ...lines.map((line) => el("p", {}, line)));
}

function field(label, control, hint) {
  return el("div", {}, el("label", { for: control.id }, label), control, hint ? el("p", { class: "hint" }, hint) : null);
}

function input(name, props = {}) {
  return el("input", { id: `field-${name}`, name, ...props });
}

function select(name, options, selected) {
  const choices = options.map(([value, label]) => el("option", { value, selected: value === selected }, label));
  return el("select", { id: `field-${name}`, name }, choices);
}

function withQuery(path, params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value) search.set(key, value);
  const text = search.toString();
  return text ? `${path}?${text}` : path;
}

function pager(data, pathForPage) {
  const pages = Math.max(1, Math.ceil(data.total / data.page_size));
  if (pages === 1) return null;
  return el(
    "nav",
    { class: "pager", "aria-label": "Pagination" },
    data.page > 1 ? el("a", { class: "button secondary small", href: `#${pathForPage(data.page - 1)}` }, "Previous") : null,
    el("span", { class: "muted" }, `Page ${data.page} of ${pages}`),
    data.page < pages ? el("a", { class: "button secondary small", href: `#${pathForPage(data.page + 1)}` }, "Next") : null,
  );
}

/** Run `action` when the form is submitted; show the API's error message if it fails. */
function onSubmit(form, feedback, action) {
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button[type=submit]");
    button.disabled = true;
    feedback.replaceChildren();
    try {
      await action(new FormData(form));
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      feedback.replaceChildren(errorNotice(error));
    } finally {
      button.disabled = false;
    }
  });
}

// Pages

export async function home({ user }) {
  if (!user) {
    return el(
      "section",
      { class: "hero" },
      el("h1", {}, "Book a study room, lab or equipment."),
      el("p", { class: "lead" }, "See what is free on campus, reserve a time slot, and cancel if your plans change."),
      el(
        "div",
        { class: "actions" },
        el("a", { class: "button", href: "#/register" }, "Create account"),
        el("a", { class: "button secondary", href: "#/login" }, "Sign in"),
      ),
    );
  }

  const data = await api("/reservations", { query: { status: "confirmed", page_size: 50 } });
  const now = new Date();
  const upcoming = data.items.filter((r) => new Date(r.ends_at) > now).reverse().slice(0, 5);
  return el(
    "section",
    {},
    el("h1", {}, `Hello, ${user.full_name.split(" ")[0]}`),
    el("p", { class: "muted" }, "Find a space and pick a time."),
    el("div", { class: "actions" }, el("a", { class: "button", href: "#/resources" }, "Browse resources")),
    el("h2", {}, "Your upcoming reservations"),
    upcoming.length
      ? reservationRows(upcoming, null)
      : el("p", { class: "empty" }, "Nothing booked yet. Browse the resources to reserve something."),
    upcoming.length ? el("p", { class: "switch-link" }, el("a", { href: "#/reservations" }, "See all reservations")) : null,
  );
}

export async function login({ query, go, signIn }) {
  const feedback = el("div");
  if (query.expired) feedback.append(notice("info", el("p", {}, "Your session has ended. Sign in again to continue.")));
  const form = el(
    "form",
    { class: "form" },
    field("Email", input("email", { type: "email", autocomplete: "email", required: true })),
    field("Password", input("password", { type: "password", autocomplete: "current-password", required: true })),
    el("button", { class: "button", type: "submit" }, "Sign in"),
  );
  onSubmit(form, feedback, async (data) => {
    const token = await api("/auth/login", { method: "POST", body: { email: data.get("email"), password: data.get("password") } });
    await signIn(token.access_token);
    go(query.next?.startsWith("/") ? query.next : "/resources");
  });
  return el(
    "section",
    {},
    el("h1", {}, "Sign in"),
    feedback,
    form,
    el("p", { class: "switch-link" }, "No account yet? ", el("a", { href: "#/register" }, "Create one")),
  );
}

export async function register({ go, signIn }) {
  const feedback = el("div");
  const form = el(
    "form",
    { class: "form" },
    field("Full name", input("full_name", { autocomplete: "name", required: true, minlength: 2, maxlength: 100 })),
    field("Email", input("email", { type: "email", autocomplete: "email", required: true })),
    field("Password", input("password", { type: "password", autocomplete: "new-password", required: true, minlength: 8 }), "At least 8 characters."),
    el("button", { class: "button", type: "submit" }, "Create account"),
  );
  onSubmit(form, feedback, async (data) => {
    const credentials = { email: data.get("email"), password: data.get("password") };
    await api("/auth/register", { method: "POST", body: { ...credentials, full_name: data.get("full_name") } });
    const token = await api("/auth/login", { method: "POST", body: credentials });
    await signIn(token.access_token);
    go("/resources");
  });
  return el(
    "section",
    {},
    el("h1", {}, "Create an account"),
    feedback,
    form,
    el("p", { class: "switch-link" }, "Already registered? ", el("a", { href: "#/login" }, "Sign in")),
  );
}

export async function resourceList({ query, go }) {
  const filters = { search: query.search ?? "", type: query.type ?? "", min_capacity: query.min_capacity ?? "" };
  const page = Number(query.page) || 1;
  const data = await api("/resources", { query: { ...filters, page, page_size: PAGE_SIZE } });

  const typeOptions = [["", "All types"], ...Object.entries(TYPE_LABELS)];
  const form = el(
    "form",
    { class: "filters", role: "search" },
    field("Search", input("search", { type: "search", value: filters.search, placeholder: "Name or location" })),
    field("Type", select("type", typeOptions, filters.type)),
    field("Minimum capacity", input("min_capacity", { type: "number", min: 1, value: filters.min_capacity })),
    el("button", { class: "button", type: "submit" }, "Filter"),
  );
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const values = new FormData(form);
    go(withQuery("/resources", { search: values.get("search"), type: values.get("type"), min_capacity: values.get("min_capacity") }));
  });

  const hasFilters = Object.values(filters).some(Boolean);
  const rows = data.items.map((resource) =>
    el(
      "li",
      { class: "row" },
      el(
        "div",
        { class: "row-main" },
        el("a", { class: "row-title", href: `#/resources/${resource.id}` }, resource.name),
        resource.description ? el("p", { class: "muted small" }, resource.description) : null,
      ),
      el("p", {}, TYPE_LABELS[resource.type]),
      el("p", {}, resource.location),
      el("p", { class: "muted" }, resource.capacity ? `${resource.capacity} seats` : ""),
    ),
  );
  const empty = el(
    "p",
    { class: "empty" },
    "No resources match these filters. ",
    hasFilters ? el("a", { href: "#/resources" }, "Clear filters") : null,
  );
  const pathForPage = (target) => withQuery("/resources", { ...filters, page: target });

  return el(
    "section",
    {},
    el("h1", {}, "Resources"),
    el("p", { class: "muted" }, "Choose a space or item to see when it is free."),
    form,
    rows.length ? el("ul", { class: "rows" }, rows) : empty,
    pager(data, pathForPage),
  );
}

export async function resourceDetail({ params }) {
  const [id] = params;
  const [resource, slots] = await Promise.all([api(`/resources/${id}`), api(`/resources/${id}/schedule`)]);

  const facts = el(
    "dl",
    { class: "facts" },
    ...[
      ["Type", TYPE_LABELS[resource.type]],
      ["Location", resource.location],
      ["Capacity", resource.capacity ? `${resource.capacity} seats` : "Not applicable"],
    ].map(([term, value]) => el("div", {}, el("dt", {}, term), el("dd", {}, value))),
  );
  const header = [
    el("p", {}, el("a", { href: "#/resources" }, "All resources")),
    el("h1", {}, resource.name),
    resource.description ? el("p", { class: "muted" }, resource.description) : null,
    facts,
  ];

  if (resource.status !== "available") {
    return el("section", {}, ...header, el("h2", {}, "Book a time"), notice("info", el("p", {}, "This resource is not open for booking at the moment.")));
  }

  // Default to the next full hour, for one hour.
  const start = new Date();
  start.setMinutes(0, 0, 0);
  start.setHours(start.getHours() + 1);
  const end = new Date(start.getTime() + 60 * 60 * 1000);

  const dateInput = input("date", { type: "date", required: true, value: toDateValue(start), min: toDateValue(new Date()) });
  const startInput = input("start", { type: "time", required: true, step: 900, value: toTimeValue(start) });
  const endInput = input("end", { type: "time", required: true, step: 900, value: toTimeValue(end) });
  const day = dayTimeline(slots);
  const feedback = el("div");
  const form = el(
    "form",
    { class: "booking-form" },
    el("div", { class: "booking-fields" }, field("Date", dateInput), field("From", startInput), field("To", endInput)),
    day.element,
    feedback,
    el("button", { class: "button", type: "submit" }, "Reserve"),
  );

  const redraw = () => day.show(dateInput.value, startInput.value, endInput.value);
  for (const control of [dateInput, startInput, endInput]) control.addEventListener("input", redraw);
  redraw();

  onSubmit(form, feedback, async (data) => {
    const startsAt = new Date(`${data.get("date")}T${data.get("start")}`);
    const endsAt = new Date(`${data.get("date")}T${data.get("end")}`);
    try {
      await api("/reservations", {
        method: "POST",
        body: { resource_id: resource.id, starts_at: startsAt.toISOString(), ends_at: endsAt.toISOString() },
      });
    } catch (error) {
      if (error.code === "time_slot_taken") {
        day.setSlots(await api(`/resources/${id}/schedule`)); // show the booking that won
        redraw();
      }
      throw error;
    }
    feedback.replaceChildren(
      notice("success", el("p", {}, "Reservation confirmed. ", el("a", { href: "#/reservations" }, "View my reservations"))),
    );
    day.setSlots(await api(`/resources/${id}/schedule`));
    redraw();
  });

  return el("section", {}, ...header, el("h2", {}, "Book a time"), form);
}

/** A bar for one day showing booked time and the slot being chosen. */
function dayTimeline(initialSlots) {
  let slots = initialSlots;
  const track = el("div", { class: "timeline-track" });
  const scale = el("div", { class: "timeline-scale", "aria-hidden": "true" });
  const selection = el("div", { class: "selection", hidden: true });
  const summary = el("p", { class: "day-summary" });
  const percent = (hour) => ((hour - TIMELINE_FROM) / (TIMELINE_TO - TIMELINE_FROM)) * 100;

  for (const hour of [8, 12, 16, 20]) {
    track.append(el("span", { class: "tick", style: `left:${percent(hour)}%` }));
    scale.append(el("span", { style: `left:${percent(hour)}%` }, `${pad(hour)}:00`));
  }
  track.append(selection);

  // Convert a time range into left/width percentages of the visible window.
  function place(node, dateValue, from, to) {
    const windowStart = new Date(`${dateValue}T${pad(TIMELINE_FROM)}:00`).getTime();
    const windowEnd = new Date(`${dateValue}T${pad(TIMELINE_TO)}:00`).getTime();
    const clippedFrom = Math.max(from, windowStart);
    const clippedTo = Math.min(to, windowEnd);
    if (!(clippedTo > clippedFrom)) return false;
    node.style.left = `${((clippedFrom - windowStart) / (windowEnd - windowStart)) * 100}%`;
    node.style.width = `${((clippedTo - clippedFrom) / (windowEnd - windowStart)) * 100}%`;
    return true;
  }

  const element = el(
    "figure",
    { class: "timeline" },
    el("figcaption", { class: "legend" }, el("span", { class: "key-busy" }, "Booked"), el("span", { class: "key-selection" }, "Your selection")),
    track,
    scale,
    summary,
  );

  return {
    element,
    setSlots(next) {
      slots = next;
    },
    show(dateValue, startValue, endValue) {
      for (const block of track.querySelectorAll(".busy")) block.remove();
      if (!dateValue) return;
      const booked = [];
      for (const slot of slots) {
        const block = el("div", { class: "busy", title: `${formatTime(slot.starts_at)}–${formatTime(slot.ends_at)}` });
        if (place(block, dateValue, new Date(slot.starts_at).getTime(), new Date(slot.ends_at).getTime())) {
          track.insertBefore(block, selection);
          booked.push(`${formatTime(slot.starts_at)}–${formatTime(slot.ends_at)}`);
        }
      }
      summary.textContent = booked.length ? `Booked on ${formatDate(`${dateValue}T12:00`)}: ${booked.join(", ")}` : "No bookings on this day.";
      const from = new Date(`${dateValue}T${startValue}`).getTime();
      const to = new Date(`${dateValue}T${endValue}`).getTime();
      selection.hidden = !(startValue && endValue && place(selection, dateValue, from, to));
    },
  };
}

export async function myReservations({ query, go, refresh }) {
  const status = query.status ?? "";
  const page = Number(query.page) || 1;
  const data = await api("/reservations", { query: { status, page, page_size: PAGE_SIZE } });

  const filter = select("status", [["", "All"], ["confirmed", "Confirmed"], ["cancelled", "Cancelled"]], status);
  filter.addEventListener("change", () => go(withQuery("/reservations", { status: filter.value })));

  const feedback = el("div");
  async function cancel(reservation) {
    if (!window.confirm(`Cancel your reservation of ${reservation.resource.name}?`)) return;
    try {
      await api(`/reservations/${reservation.id}/cancel`, { method: "POST" });
    } catch (error) {
      if (!(error instanceof ApiError)) throw error;
      feedback.replaceChildren(errorNotice(error));
      return;
    }
    refresh();
  }

  return el(
    "section",
    {},
    el("h1", {}, "My reservations"),
    el("div", { class: "filters" }, field("Show", filter)),
    feedback,
    data.items.length
      ? reservationRows(data.items, cancel)
      : el("p", { class: "empty" }, "No reservations here yet. ", el("a", { href: "#/resources" }, "Browse resources")),
    pager(data, (target) => withQuery("/reservations", { status, page: target })),
  );
}

function reservationRows(reservations, cancel) {
  return el(
    "ul",
    { class: "rows" },
    reservations.map((reservation) =>
      el(
        "li",
        { class: "row reservation" },
        el("a", { class: "row-title", href: `#/resources/${reservation.resource.id}` }, reservation.resource.name),
        el("p", {}, formatRange(reservation.starts_at, reservation.ends_at)),
        el("p", { class: `status ${reservation.status}` }, reservation.status === "confirmed" ? "Confirmed" : "Cancelled"),
        el(
          "div",
          { class: "row-action" },
          cancel && reservation.is_cancellable
            ? el("button", { class: "button danger small", type: "button", onclick: () => cancel(reservation) }, "Cancel")
            : null,
        ),
      ),
    ),
  );
}

export async function notFound() {
  return el("section", {}, el("h1", {}, "Page not found"), el("p", {}, el("a", { href: "#/" }, "Go to the home page")));
}
