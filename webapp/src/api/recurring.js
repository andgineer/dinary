import { apiRequest } from "./_request.js";

const RULES = "/api/recurring/rules";

export function fetchRecurring() {
  return apiRequest("/api/recurring");
}

/** `source` holds exactly one of expense_id, client_expense_id and suggestion_id. */
export function fetchPrefill(source) {
  return apiRequest(`/api/recurring/prefill?${new URLSearchParams(source)}`);
}

export function postRule(body) {
  return apiRequest(RULES, { method: "POST", body });
}

export function putRule(id, body) {
  return apiRequest(`${RULES}/${id}`, { method: "PUT", body });
}

export function pauseRule(id) {
  return apiRequest(`${RULES}/${id}/pause`, { method: "POST" });
}

export function resumeRule(id) {
  return apiRequest(`${RULES}/${id}/resume`, { method: "POST" });
}

export function deleteRule(id) {
  return apiRequest(`${RULES}/${id}`, { method: "DELETE" });
}

/** Never suggest the product of a suggestion again. Repeating it changes nothing. */
export function hideProduct(suggestionId) {
  return apiRequest("/api/recurring/hidden", { method: "POST", body: { suggestion_id: suggestionId } });
}

export function showProduct(id) {
  return apiRequest(`/api/recurring/hidden/${id}`, { method: "DELETE" });
}

/** Mark one past cycle of a payment reminder as paid without an entry. Repeating it changes nothing. */
export function settleCycle(id, dueDate) {
  return apiRequest(`${RULES}/${id}/settled/${dueDate}`, { method: "PUT" });
}

export function unsettleCycle(id, dueDate) {
  return apiRequest(`${RULES}/${id}/settled/${dueDate}`, { method: "DELETE" });
}
