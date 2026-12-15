const PROPERTY_FLAGS = new Set(["disabled", "checked", "selected", "hidden", "required", "multiple"]);

/**
 * Build an element. Children are appended as text nodes or elements, never parsed as HTML,
 * so data from the API cannot inject markup.
 */
export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (value === undefined || value === null) continue;
    if (name === "class") node.className = value;
    else if (name.startsWith("on")) node.addEventListener(name.slice(2), value);
    else if (PROPERTY_FLAGS.has(name)) node[name] = Boolean(value);
    else node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false));
  if (props.value !== undefined && props.value !== null) node.value = props.value; // after <option>s exist
  return node;
}

export const TYPE_LABELS = {
  study_room: "Study room",
  computer_lab: "Computer lab",
  meeting_room: "Meeting room",
  equipment: "Equipment",
};

export const pad = (number) => String(number).padStart(2, "0");
export const toDateValue = (date) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
export const toTimeValue = (date) => `${pad(date.getHours())}:${pad(date.getMinutes())}`;

const dateFormat = new Intl.DateTimeFormat(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });
const timeFormat = new Intl.DateTimeFormat(undefined, { hour: "2-digit", minute: "2-digit" });

export const formatDate = (iso) => dateFormat.format(new Date(iso));
export const formatTime = (iso) => timeFormat.format(new Date(iso));

export function formatRange(startIso, endIso) {
  const start = `${formatDate(startIso)}, ${formatTime(startIso)}`;
  const sameDay = formatDate(startIso) === formatDate(endIso);
  return sameDay ? `${start}–${formatTime(endIso)}` : `${start} – ${formatDate(endIso)}, ${formatTime(endIso)}`;
}
