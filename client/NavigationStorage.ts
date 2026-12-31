// Only navigation preferences can fall back to memory. Drafts and approvals
// require an explicit storage result so the UI can warn about a failed save.
type Preference =
  | "ftLast"
  | "ftMode"
  | "ft.density"
  | "ft.desk.layout"
  | "ft.desk.sort"
  | `ws.${string}`;
type Choice<T> = { value: T; saved: boolean };
const fallback = new Map<Preference, Choice<string>>();

export function preference(key: Preference) {
  // A denied write can leave an older tool on disk. Honour the current
  // window's selection until the next successful write.
  const current = fallback.get(key);
  if (current && !current.saved) return current.value;
  try {
    return localStorage.getItem(key);
  } catch {
    return current?.value ?? null;
  }
}

export function remember(key: Preference, value: string) {
  try {
    localStorage.setItem(key, value);
    fallback.set(key, { value, saved: true });
    return true;
  } catch {
    fallback.set(key, { value, saved: false });
    return false;
  }
}

export function forgetSession(key: string) {
  try {
    sessionStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

// Never silently open the latest result in place of a requested one.
// A failed removal masks any old pointer left on disk for this window.
const pendingRuns = new Map<string, Choice<string | null>>();

export function targetRun(pid: string, rid: string | null) {
  const key = "ft.run." + pid;
  try {
    if (rid === null) sessionStorage.removeItem(key);
    else sessionStorage.setItem(key, rid);
    if (rid === null) pendingRuns.delete(pid);
    else pendingRuns.set(pid, { value: rid, saved: true });
    return true;
  } catch {
    pendingRuns.set(pid, { value: rid, saved: false });
    return false;
  }
}

export function requestedRun(pid: string) {
  const pending = pendingRuns.get(pid);
  if (pending && !pending.saved) return { rid: pending.value, available: false };
  try {
    return { rid: sessionStorage.getItem("ft.run." + pid), available: true };
  } catch {
    return { rid: pending?.value ?? null, available: false };
  }
}
