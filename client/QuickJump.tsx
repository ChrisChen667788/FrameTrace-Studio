import { useEffect, useState, useRef } from "react";
import { api } from "./model";
import { rankedMatches } from "./ToolSearch";
import { navigateSections } from "./Revision";
import { Wrench, ArrowUpRight, Search, X, type LucideIcon } from "lucide-react";

export type Destination = {
  title: string;
  scope: string;
  icon: LucideIcon;
  run: () => void;
};
export const command = /Mac|iPhone|iPad/.test(navigator.platform)
  ? "⌘"
  : "Ctrl";

type Tool = { title: string; id: string; version: string; kind: string };
export function QuickJump({
  items,
  kind,
  openTool,
}: {
  items: Destination[];
  kind: string;
  openTool: (id: string) => void;
}) {
  const [tools, load] = useState<Tool[]>([]);
  const [error, fail] = useState(false);
  const [attempt, retry] = useState(0);
  const [pending, wait] = useState(true);
  const [scope, choose] = useState("全部");
  useEffect(() => {
    let live = true;
    fail(false);
    wait(true);
    api("studio/catalog")
      .then((data) => {
        if (live)
          load(
            data.tools.filter((t: Tool) => t.kind === "all" || t.kind === kind),
          );
      })
      .catch(() => {
        if (live) fail(true);
      })
      .finally(() => {
        if (live) wait(false);
      });
    return () => {
      live = false;
    };
  }, [kind, attempt]);
  const [q, filter] = useState(""),
    [idx, focus] = useState(0);
  const field = useRef<HTMLInputElement>(null);
  const pages = rankedMatches(items, q, (t) => [t.title, t.scope]);
  const toolItems = rankedMatches(tools, q, (t) => [
    t.id,
    t.title,
    t.version,
    "工具",
  ]).map((t) => ({
    title: t.title,
    scope: "工具 · " + t.id,
    icon: Wrench,
    run: () => openTool(t.id),
  }));
  const options =
    scope === "工具"
      ? toolItems
      : scope === "项目"
        ? pages.filter((t) => t.scope.startsWith("项目 ·"))
        : scope === "工作区"
          ? pages.filter((t) => !t.scope.startsWith("项目 ·"))
          : [...pages, ...toolItems];
  const active = Math.min(idx, options.length - 1);
  useEffect(() => {
    field.current?.focus();
  }, []);
  useEffect(() => {
    document
      .getElementById("jump" + active)
      ?.scrollIntoView({ block: "nearest" });
  }, [active, q, scope]);
  return (
    <div className="quick">
      <div className="quickField">
        <Search />
        <input
          ref={field}
          role="combobox"
          aria-label="查找项目和功能"
          aria-controls="jumpOptions"
          aria-expanded="true"
          aria-autocomplete="list"
          aria-activedescendant={active >= 0 ? "jump" + active : undefined}
          placeholder="查找项目、视图、工具名称或编号"
          value={q}
          onChange={(e) => {
            filter(e.target.value);
            focus(0);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || e.keyCode === 229) return;
            if (
              e.altKey &&
              /^[1-4]$/.test(e.code.slice(5)) &&
              e.code.startsWith("Digit")
            ) {
              e.preventDefault();
              choose(
                ["全部", "工作区", "项目", "工具"][Number(e.code.slice(5)) - 1],
              );
              focus(0);
              return;
            }
            if (e.key === "Escape" && q) {
              e.preventDefault();
              filter("");
              focus(0);
              return;
            }
            if (!options.length) return;
            if (e.key === "PageUp" || e.key === "PageDown") {
              e.preventDefault();
              const list = document.getElementById("jumpOptions");
              const rows = Math.max(
                1,
                Math.floor(
                  (list?.clientHeight || 1) /
                    (list?.firstElementChild?.clientHeight || 1),
                ) - 1,
              );
              focus(
                Math.min(
                  options.length - 1,
                  Math.max(0, active + rows * (e.key === "PageDown" ? 1 : -1)),
                ),
              );
              return;
            }
            if (e.key === "Enter") {
              e.preventDefault();
              options[active].run();
            }
            if (["ArrowUp", "ArrowDown"].includes(e.key)) {
              e.preventDefault();
              focus(
                (active + (e.key === "ArrowDown" ? 1 : -1) + options.length) %
                  options.length,
              );
            }
          }}
        />
        {q && (
          <button
            aria-label="清除搜索"
            onClick={() => {
              filter("");
              focus(0);
              field.current?.focus();
            }}
          >
            <X />
          </button>
        )}
      </div>
      <div
        className="searchScope"
        onKeyDown={navigateSections}
        role="group"
        aria-label="快速前往范围"
      >
        {["全部", "工作区", "项目", "工具"].map((k, i) => (
          <button
            key={k}
            title={k + " · Alt + " + (i + 1)}
            aria-keyshortcuts={"Alt+" + (i + 1)}
            aria-pressed={scope === k}
            onClick={() => {
              choose(k);
              focus(0);
              field.current?.focus();
              document.getElementById("jumpOptions")?.scrollTo(0, 0);
            }}
          >
            {k}
          </button>
        ))}
        <small role="status">{options.length} 项</small>
      </div>
      {error && (
        <p role="alert">
          工具目录未载入，仍可搜索项目和视图。
          <button
            onClick={() => {
              retry((n) => n + 1);
              field.current?.focus();
            }}
          >
            重试
          </button>
        </p>
      )}
      <div role="listbox" id="jumpOptions" aria-label="可前往的位置">
        {options.map(({ title, scope, icon: I, run }, i) => (
          <div
            key={i}
            id={"jump" + i}
            role="option"
            aria-selected={active === i}
            onMouseDown={(e) => e.preventDefault()}
            onClick={run}
          >
            <I />
            <b>{title}</b>
            <small>{scope}</small>
            <ArrowUpRight />
          </div>
        ))}
      </div>
      {!options.length && pending && <p role="status">正在读取工具目录…</p>}
      {!options.length && !pending && !error && (
        <p role="status">没有找到匹配项，试试项目名称或「检查」。</p>
      )}
      <div className="jumpTouch">轻触结果打开，切换上方分类可缩小范围。</div>
      <div className="jumpHint">
        <kbd>↑ ↓</kbd>选择{" "}
        <span className="jumpAlt">
          <kbd>Alt 1–4</kbd>范围
        </span>{" "}
        <kbd>↵</kbd>打开 <kbd>Esc</kbd>
        {q ? "清空" : "关闭"}
      </div>
    </div>
  );
}
