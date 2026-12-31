import { useEffect, useLayoutEffect, useRef } from "react";
import { readTracks, saveTrack, type Tracks } from "./EditingPlace";

// Navigation metadata only. Cut lists, text and file handles never enter this cache.
export function useTrackPlace(
  scope: string,
  frame: number,
  lane: number,
  total: number,
  zoom: number,
  snap: boolean,
  left: number,
  restore: (x: Tracks) => void,
  step: (fwd: boolean) => void,
  dirty: boolean,
  notify: (s: string) => void,
) {
  const pos = useRef<number[]>([]),
    skip = useRef(false);
  useLayoutEffect(() => {
    pos.current = [];
    if (!scope || !total) return;
    let prior: Tracks | undefined;
    try {
      prior = readTracks(sessionStorage.getItem(scope), total);
    } catch {}
    if (prior) {
      skip.current = true;
      pos.current = prior.positions;
      restore(prior);
    }
  }, [scope]);

  const pending = useRef<() => void>(() => {});
  useLayoutEffect(
    () => () => {
      pending.current();
      pending.current = () => {};
    },
    [scope],
  );
  const warned = useRef(false);
  useLayoutEffect(() => {
    if (!scope || !total) return;
    if (skip.current) {
      skip.current = false;
      return;
    }
    const positions = saveTrack(pos.current, lane, frame, total);
    pos.current = positions;
    pending.current = () => {
      try {
        sessionStorage.setItem(
          scope,
          JSON.stringify({ lane, positions, zoom, snap, left }),
        );
      } catch {
        if (!warned.current) {
          notify("无法暂存轨道位置，本次会话内仍可剪辑。");
          warned.current = true;
        }
      }
    };
    const timer = setTimeout(() => pending.current(), 300);
    return () => clearTimeout(timer);
  }, [scope, frame, lane, total, zoom, snap, left]);
  const back = useRef(step);
  useLayoutEffect(() => {
    back.current = step;
  });
  useEffect(() => {
    if (!scope) return;
    function handle(e: Event) {
      const direction = (e as CustomEvent).detail;
      if (e.defaultPrevented || !(direction === 1 || direction === -1)) return;
      e.preventDefault();
      back.current(direction === 1);
    }
    function leave(e: BeforeUnloadEvent) {
      pending.current();
      if (dirty) {
        e.preventDefault();
        e.returnValue = true;
      }
    }
    const save = () => pending.current();
    window.addEventListener("ft-history-step", handle);
    window.addEventListener("beforeunload", leave);
    window.addEventListener("pagehide", save);
    return () => {
      window.removeEventListener("ft-history-step", handle);
      window.removeEventListener("beforeunload", leave);
      window.removeEventListener("pagehide", save);
    };
  }, [scope, dirty]);
  return (i: number) => pos.current[i] ?? 0;
}
