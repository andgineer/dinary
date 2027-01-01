// Pure functions of a catalog snapshot.

const MS_PER_DAY = 24 * 60 * 60 * 1000;

export function isActive(item) {
  // Lenient: treat missing is_active as active so older cached snapshots
  // (pre-Phase-2 columns) don't silently empty the picker on upgrade.
  return item != null && item.is_active !== false;
}

// Doesn't repeat !c.is_retired: category_seed._retire_vanished always
// pairs is_retired=1 with is_active=0, so isActive(c) alone excludes
// retired rows too.
function isVisible(category) {
  return isActive(category) && !category.is_hidden;
}

export function visibleCategories({ category_groups: groups, categories }) {
  const groupsById = new Map(groups.map((g) => [g.id, g]));
  return categories
    .filter(isVisible)
    .map((c) => {
      const g = groupsById.get(c.group_id);
      return {
        id: c.id,
        code: c.code,
        name: c.name,
        group_id: c.group_id,
        group_name: c.group,
        group_code: g?.code ?? "",
        group_sort_order: g?.sort_order ?? 0,
      };
    })
    .sort((a, b) => a.group_sort_order - b.group_sort_order || a.name.localeCompare(b.name));
}

export function searchCategories({ categories }, query) {
  const needle = query.trim().toLowerCase();
  if (!needle) return [];
  return categories
    .filter((c) => !c.is_retired && c.name.toLowerCase().includes(needle))
    .map(({ id, code, name, is_active, is_hidden }) => ({ id, code, name, is_active, is_hidden }))
    .sort((a, b) => Number(b.is_active) - Number(a.is_active) || a.name.localeCompare(b.name));
}

export function findCategoryById({ categories }, id) {
  const cid = Number(id);
  return categories.find((c) => c.id === cid) ?? null;
}

/** The category when it can still be picked for a new expense. */
export function findVisibleCategory(snapshot, id) {
  const category = findCategoryById(snapshot, id);
  return isVisible(category) ? category : null;
}

export function frequentCategories(snapshot) {
  return snapshot.frequent_categories
    .map(({ id }) => findVisibleCategory(snapshot, id))
    .filter(Boolean)
    .map(({ id, name }) => ({ id, name }));
}

export function findEventById({ events }, id) {
  if (id == null) return null;
  return events.find((e) => e.id === Number(id)) ?? null;
}

function eventsEndingSince(events, days, today) {
  const cutoff =
    Date.UTC(today.getFullYear(), today.getMonth(), today.getDate()) - days * MS_PER_DAY;
  return events.filter((e) => Date.parse(e.date_to) >= cutoff);
}

export function activeEventsLast({ events }, days = 365, today = new Date()) {
  return eventsEndingSince(events, days, today)
    .filter(isActive)
    .sort((a, b) => b.date_to.localeCompare(a.date_to));
}

export function inactiveEventsLast({ events }, days = 365, today = new Date()) {
  return eventsEndingSince(events, days, today).filter((e) => !isActive(e));
}

/** Events to attach to an expense of that ISO day by themselves, the shortest first. */
export function autoAttachEventsOn({ events }, day) {
  const duration = (e) => Date.parse(e.date_to) - Date.parse(e.date_from);
  return events
    .filter(
      (e) => isActive(e) && e.auto_attach_enabled && e.date_from <= day && day <= e.date_to,
    )
    .sort((a, b) => duration(a) - duration(b));
}
