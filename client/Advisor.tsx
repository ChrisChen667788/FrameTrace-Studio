import { rankedMatches } from "./ToolSearch";
import { navigateSections } from "./Revision";
import MaterialForm, { Summary, formFields } from "./MaterialForm";
import { useEffect, useState, useRef } from "react";
import {
  Workflow,
  Mountain,
  Zap,
  Landmark,
  Clapperboard,
  ListChecks,
  Search,
  Upload,
  FilterX,
  CircleAlert,
  CircleCheck,
  ArrowUpRight,
  ChevronRight,
  History,
  BookOpen,
  Settings2,
  X,
  Play,
  Layers,
  Plus,
  Check,
  Undo2,
  Download,
  Eye,
  FileJson,
  ArrowLeft,
  SlidersHorizontal,
} from "lucide-react";
import { api, Project } from "./model";
import "./advisor.css";

type Action = {
  id: string;
  title: string;
  hint: string;
  domain: string;
  tags: string[];
  requires: string[];
  example: Record<string, any>;
  source: string;
  target: string;
  accept: string;
  negative: string;
  step: number;
  principle: string;
};
type Catalog = {
  actions: Action[];
  domains: Record<string, string>;
  roadmap: any[];
  digest: string;
};
const prompts = [
  ["矿业", "为萤石矿制作选矿工艺讲解"],
  ["电力", "制作购电培训课程"],
  ["金融", "制作卡中心客服培训"],
  ["大模型", "制作大模型产品发布片"],
];
const guides = [
  {
    id: "plant_sampling",
    title: "检查旋转采样",
    hint: "转速与帧率",
    icon: Mountain,
  },
  {
    id: "power_balance",
    title: "核对购电需求与净用电",
    hint: "净电量与敞口",
    icon: Zap,
  },
  {
    id: "bank_day",
    title: "核对信用卡日切",
    hint: "时区与休假日",
    icon: Landmark,
  },
  {
    id: "film_budget",
    title: "核算渲染预算",
    hint: "耗时与显存",
    icon: Clapperboard,
  },
] as const;
const checklist = [
  "核对设备证据、工艺与镜头覆盖",
  "复算用电需求、价格风险与课程节奏",
  "核对业务规则、练习与隐私边界",
  "复核资料、分镜、配音和出片",
];
const names: Record<string, string> = {
  matched: "可以运行",
  ask: "需要确认",
  blocked: "暂不执行",
  needs_input: "等待材料",
  ok: "通过",
  review: "需复核",
  invalid: "输入有误",
  skipped: "未执行",
  prefer: "首选",
  avoid: "不再推荐",
  alias: "别名",
  disable: "停用",
  enable: "启用",
};
const pretty = (x: any) => JSON.stringify(x, null, 2);
const tabs = [
  ["匹配", Workflow],
  ["能力库", BookOpen],
  ["偏好", Settings2],
  ["记录", History],
] as const;
export default function Advisor({
  p,
  launch,
  q,
  dirty,
  record,
  seed,
  reset,
  onRun,
}: {
  p: Project;
  launch: (id: string) => void;
  q: string;
  dirty: boolean;
  record: string;
  seed: string;
  reset: () => void;
  onRun: () => void;
}) {
  const dial = useRef<HTMLDialogElement>(null);
  const details = useRef<HTMLElement>(null);
  const library = useRef<HTMLElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const sequence = useRef(0);
  const [restoreAvailable, showRestore] = useState(false);
  const [guided, showGuide] = useState(false);
  const [missingOnly, showMissing] = useState(false);
  const saved = useRef<
    | {
        task: string;
        ids: string[];
        raw: string;
        advanced: boolean;
        applied: string;
        draft?: {
          id: string;
          values: Record<string, string>;
          changed?: boolean;
        };
      }
    | undefined
  >(undefined);
  const [logQuery, setLogQuery] = useState("");
  const [draftForm, setDraftForm] = useState<{
    id: string;
    values: Record<string, string>;
    changed?: boolean;
  }>();
  const [applied, setApplied] = useState("");
  const [feedback, notify] = useState("");
  const [lookup, reading] = useState("");
  const [reload, retry] = useState(0);
  const [open, setOpen] = useState(false),
    [tab, setTab] = useState(0),
    [cat, catalog] = useState<Catalog>(),
    [rules, prefs] = useState<any>(),
    [task, setTask] = useState(""),
    [manual, select] = useState<string[]>([]),
    [demo, trial] = useState(false),
    [raw, change] = useState("{}"),
    [plan, setPlan] = useState<any>(),
    [error, fail] = useState(""),
    [word, alias] = useState(""),
    [pick, pickId] = useState(""),
    [term, find] = useState(""),
    [domain, group] = useState(""),
    [busy, wait] = useState(false),
    [logs, history] = useState<any[]>([]),
    [run, result] = useState<any>(),
    [suggest, hint] = useState(""),
    [importText, setImport] = useState(""),
    [preview, view] = useState<any>(),
    [advanced, edit] = useState(false);
  const root = "advisor/" + p.pid + "/" + p.v + "/",
    studio = "studio/" + p.pid + "/" + p.v + "/";
  const actions = cat?.actions || [],
    get = (key: string) => actions.find((a) => a.id === key);
  const filtered = rankedMatches(
    actions.filter((a) => !domain || a.domain === domain),
    term,
    (a) => [
      a.id,
      a.title,
      a.hint,
      a.target,
      a.step,
      cat?.domains[a.domain],
      ...a.tags,
    ],
  );
  const active =
    tab === 2
      ? get(pick) || filtered[0] || actions[0]
      : filtered.find((a) => a.id === pick) || filtered[0];
  const foundLogs = rankedMatches(logs, logQuery, (r) => [
    "#" + r.seq,
    r.summary,
    r.saved,
  ]);
  function resetLibrary(clearDomain = false) {
    find("");
    pickId("");
    if (clearDomain) group("");
    search.current?.focus();
  }
  function moveTo(index: number) {
    const choice = filtered[index];
    const button =
      library.current?.querySelectorAll<HTMLButtonElement>(".adItem")[index];
    if (!button || !choice) return;
    pickId(choice.id);
    button.focus({ preventScroll: true });
    button.scrollIntoView({ block: "nearest" });
  }
  useEffect(() => {
    if (tab === 1 && library.current) library.current.scrollTop = 0;
  }, [tab, term, domain]);
  useEffect(() => {
    if (tab === 1 && details.current) details.current.scrollTop = 0;
  }, [tab, active?.id]);
  function revealDetails() {
    requestAnimationFrame(() => {
      const panel = details.current;
      if (!panel) return;
      panel.scrollTop = 0;
      if (matchMedia("(max-width:720px)").matches)
        panel.scrollIntoView({ block: "start" });
    });
  }
  useEffect(() => {
    notify("");
    dial.current
      ?.querySelectorAll(".adGrid, .adGrid > section")
      .forEach((el) => (el.scrollTop = 0));
    if (tab === 3 && run) revealDetails();
  }, [tab]);
  useEffect(() => {
    if (!feedback) return;
    const timer = window.setTimeout(() => notify(""), 3600);
    return () => window.clearTimeout(timer);
  }, [feedback]);
  const meta = cat?.roadmap.find((r) => r.id === active?.id);
  const stepIds = (plan?.steps || []).map((s: any) => s.id) as string[];
  const modified =
    !demo &&
    raw === applied &&
    draftForm?.changed &&
    stepIds.length === 1 &&
    draftForm?.id === stepIds[0];
  const log = () => api(studio + "history?op=x602").then(history);
  const openRun = async (rid: string) => {
    const token = ++sequence.current;
    reading(rid);
    fail("");
    try {
      const row = await api(studio + "runs/" + rid);
      if (sequence.current !== token) return;
      result(row);
      setTab(3);
      revealDetails();
    } catch (e: any) {
      if (sequence.current === token) fail(e.message);
    } finally {
      if (sequence.current === token) reading("");
    }
  };
  const openPanel = () => {
    if (!open) {
      showRestore(!!saved.current);
      showGuide(false);
      showMissing(false);
      setLogQuery("");
      setDraftForm(undefined);
      setApplied("");
      reading("");
      notify("");
      find("");
      group("");
      pickId("");
      setTask(q.trim());
      setTab(0);
      result(null);
      select([]);
      change("{}");
      edit(false);
      trial(false);
      fail("");
      setPlan(null);
      setOpen(true);
    }
  };
  useEffect(() => {
    if (seed) {
      openPanel();
      setTask(seed);
      reset();
    }
  }, [seed]);
  useEffect(() => {
    if (record) {
      openPanel();
      void openRun(record);
      reset();
    }
  }, [record]);
  useEffect(() => {
    if (!open) return;
    const el = dial.current!;
    el.showModal();
    let live = true;
    fail("");
    Promise.all([api("advisor/catalog"), api(root + "preferences"), log()])
      .then(([c, r]) => {
        if (live) {
          catalog(c);
          prefs(r);
        }
      })
      .catch((e) => live && fail(e.message));
    return () => {
      live = false;
      sequence.current++;
      el.close();
    };
  }, [open, reload]);
  useEffect(() => {
    hint("");
    if (!q.trim() || dirty || open || q.length > 700) return;
    let current = true;
    const id = setTimeout(
      () =>
        api(root + "plan", "POST", { task: q })
          .then((p) => {
            if (current && p.status === "needs_input")
              hint(
                p.steps[0].title +
                  (p.steps.length > 1 ? " 等 " + p.steps.length + " 项" : ""),
              );
          })
          .catch(() => {}),
      240,
    );
    return () => {
      current = false;
      clearTimeout(id);
    };
  }, [q, dirty, open, root]);
  const payload = () => ({
    task,
    manual,
    demo,
    inputs: demo ? {} : JSON.parse(raw),
  });
  useEffect(() => {
    // Retain selected steps while browsing the library to append a step.
    if (tab !== 0) return;
    setPlan(null);
    if (!open || !task.trim() || !cat || !rules) return;
    let live = true;
    const id = setTimeout(async () => {
      try {
        const r = await api(root + "plan", "POST", payload());
        if (live) {
          setPlan(r);
          fail("");
        }
      } catch (e: any) {
        if (live)
          fail(
            e instanceof SyntaxError
              ? "JSON 格式不完整，请修正后继续"
              : e.message,
          );
      }
    }, 200);
    return () => {
      clearTimeout(id);
      live = false;
    };
  }, [open, tab, task, manual, raw, demo, rules, cat]);
  const replace = (t: string, ids: string[] = []) => {
    if (
      (raw !== "{}" || draftForm?.changed) &&
      !window.confirm("切换任务将清空本次未运行的材料，继续吗？")
    )
      return;
    showGuide(false);
    showMissing(false);
    setTask(t);
    notify("");
    setDraftForm(undefined);
    setApplied("");
    select(ids);
    edit(false);
    change("{}");
    notify("");
    trial(demo && tab === 0);
    setTab(0);
    fail("");
    result(null);
  };
  const execute = async () => {
    if (modified || plan?.status !== "matched" || busy || dirty) return;
    wait(true);
    fail("");
    try {
      const row = await api(root + "execute", "POST", {
        body: payload(),
        token: plan.token,
      });
      saved.current = undefined;
      showRestore(false);
      result(row);
      setLogQuery("");
      setTab(3);
      await log();
      onRun();
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  };
  const update = async (changes: any[], test = false) => {
    if (dirty) {
      fail("只读或未保存时不能修改工程偏好");
      return;
    }
    wait(true);
    fail("");
    try {
      const state = await api(root + "preferences", "POST", {
        changes,
        preview: test,
        epoch: rules.epoch,
      });
      if (test) view(state);
      else {
        prefs(state);
        notify(changes[0]?.op === "undo" ? "已撤销规则" : "工程偏好已更新");
        view(null);
        setImport("");
        alias("");
      }
    } catch (e: any) {
      fail(e.message);
    } finally {
      wait(false);
    }
  };
  const transfer = (test: boolean) => {
    try {
      void update(JSON.parse(importText), test);
    } catch {
      fail("需要规则数组");
    }
  };
  const setAction = (a: Action) => replace(task || a.title, [a.id]);
  const scaffold = (target?: string) => {
    let src: Record<string, Record<string, unknown>>;
    try {
      src = JSON.parse(raw);
    } catch {
      fail("请先修正材料 JSON");
      return;
    }
    const merged = Object.fromEntries(
      stepIds.map((k) => [
        k,
        {
          ...Object.fromEntries((get(k)?.requires || []).map((f) => [f, null])),
          ...src[k],
        },
      ]),
    );
    const code = pretty(merged);
    change(code);
    notify("");
    edit(true);
    requestAnimationFrame(() => {
      const field = dial.current?.querySelector<HTMLTextAreaElement>(".adCode");
      if (!field) return;
      field.focus();
      const start = target ? code.indexOf(JSON.stringify(target)) : 0;
      const missing = code.indexOf("null", Math.max(0, start));
      const pos = missing < 0 ? Math.max(0, start) : missing;
      field.setSelectionRange(pos, missing < 0 ? pos : pos + 4);
      field.scrollTop = Math.max(
        0,
        (code.slice(0, pos).split("\n").length - 4) *
          parseFloat(getComputedStyle(field).lineHeight),
      );
      field.scrollIntoView({ block: "nearest" });
    });
  };
  const closePanel = () => {
    if (tab !== 3 && task.trim() && (draftForm?.changed || raw !== "{}")) {
      saved.current = {
        task,
        ids: manual,
        raw,
        advanced,
        applied,
        draft: draftForm,
      };
    }
    setOpen(false);
  };
  const missingSteps =
    plan?.steps.filter((s: any) => s.missing.length > 0).length ?? 0;
  const focusForm = () => {
    edit(false);
    requestAnimationFrame(() => {
      const form = dial.current?.querySelector<HTMLDetailsElement>(".adForm");
      if (!form) return;
      form.open = true;
      form
        .querySelector<HTMLInputElement>("input")
        ?.focus({ preventScroll: true });
      form.scrollIntoView({ block: "nearest" });
    });
  };
  const changeDemo = (flag: boolean) => {
    if (flag === demo) return;
    notify("");
    showMissing(false);
    edit(!flag && raw !== "{}" && raw !== applied);
    trial(flag);
    fail("");
  };
  const runData = run?.result.data;
  return (
    <>
      <button
        className="adStart"
        disabled={dirty}
        onClick={openPanel}
        title={
          dirty ? "请保存修订并切换到工作室或引导模式" : "按任务匹配制作经验"
        }
      >
        <Workflow />
        <span>
          <b>经验助手</b>
          <small>
            {dirty ? "只读或未保存" : suggest || "输入任务，匹配制作流程"}
          </small>
        </span>
        <ChevronRight />
      </button>
      {open && (
        <dialog
          className="ftAdvisor"
          ref={dial}
          aria-label="制作经验助手"
          onCancel={closePanel}
        >
          <header>
            <div className="adRow">
              <Workflow />
              <strong>制作经验助手</strong>
              <small>
                {p.data.title} · R{p.v}
              </small>
            </div>
            <button onClick={closePanel} aria-label="关闭经验助手">
              <X />
            </button>
          </header>
          <nav aria-label="助手功能" onKeyDown={navigateSections}>
            {tabs.map(([name, Icon], i) => (
              <button
                key={i}
                aria-pressed={tab === i}
                onClick={() => {
                  sequence.current++;
                  reading("");
                  setTab(i);
                  fail("");
                  if (i === 3) void log().catch((e) => fail(e.message));
                }}
              >
                <Icon />
                {name}
                {i === 1 && actions.length ? " " + actions.length : ""}
              </button>
            ))}
            <small>仅本机 · 无模型费用</small>
          </nav>
          {error && (
            <div className="adError" role="alert">
              <CircleAlert />
              <span>{error}</span>
              {(!cat || !rules) && (
                <button onClick={() => retry((n) => n + 1)}>重试</button>
              )}
            </div>
          )}
          {feedback && !error && (
            <div role="status" className="adFeedback">
              <CircleCheck />
              {feedback}
            </div>
          )}
          {!cat || !rules ? (
            <p className="adWaiting" role="status">
              {error ? "本地目录未加载" : "正在载入本地目录…"}
            </p>
          ) : tab === 0 ? (
            <div className="adGrid adMatch" key={tab}>
              <section>
                {restoreAvailable &&
                  saved.current &&
                  raw === "{}" &&
                  !draftForm?.changed && (
                    <div className="adRecovery">
                      <span>
                        本次会话的未运行材料 <b>{saved.current.task}</b>
                      </span>
                      <button
                        onClick={() => {
                          const prior = saved.current!;
                          setTask(prior.task);
                          select(prior.ids);
                          change(prior.raw);
                          setDraftForm(prior.draft);
                          setApplied(prior.applied);
                          edit(prior.advanced);
                          showGuide(!!prior.draft?.changed);
                          trial(false);
                          showRestore(false);
                        }}
                      >
                        恢复
                      </button>
                      <button
                        aria-label="丢弃上次草稿"
                        onClick={() => {
                          showRestore(false);
                          saved.current = undefined;
                        }}
                      >
                        <X />
                      </button>
                    </div>
                  )}
                <div className="adCap">
                  <span>01</span> 想完成什么{" "}
                  <small className="adEnd">{task.length} / 700</small>
                </div>
                <textarea
                  className="adPrompt"
                  aria-label="任务要求"
                  value={task}
                  maxLength={700}
                  placeholder="例如，核对电力课程的音画同步，然后逐帧比对原画"
                  onChange={(e) => {
                    setTask(e.target.value);
                    notify("");
                    showGuide(false);
                    showMissing(false);
                    select([]);
                    fail("");
                  }}
                />
                {!!task.trim() && (
                  <div className="adRow">
                    {prompts.map(([label, t]) => (
                      <button
                        key={label}
                        aria-pressed={task === t}
                        title={t}
                        onClick={() => replace(t)}
                      >
                        {label}
                      </button>
                    ))}
                  </div>
                )}
                {!task.trim() && (
                  <p className="adHint">
                    直接描述工作。需要多步检查时，用“然后”连接不同任务。
                  </p>
                )}
                <div className="adCap">
                  <span>02</span> 材料来源
                </div>
                <div className="adSwitch">
                  {["我的材料", "内置样例"].map((s, i) => (
                    <button
                      key={s}
                      onClick={() => changeDemo(!!i)}
                      aria-pressed={demo === !!i}
                    >
                      {s}
                    </button>
                  ))}
                </div>
                {demo ? (
                  <p>
                    逐项使用脱敏示例，验证流程。结果标为样例，不能用于交付签收。
                  </p>
                ) : (
                  <>
                    <p className="adHint">
                      {task.trim()
                        ? "仅在本机处理。记录保留结果与输入摘要，请勿粘贴密钥。"
                        : "选定任务后可按步骤补材料，也可载入本地 JSON 文件。"}
                    </p>
                    <div className="adRow">
                      <button
                        disabled={!!modified}
                        onClick={() => edit(!advanced)}
                      >
                        <FileJson />
                        {advanced ? "收起编辑" : "编辑 JSON"}
                      </button>
                      {stepIds.length > 0 && raw === "{}" && (
                        <button onClick={() => scaffold()}>插入空模板</button>
                      )}
                      <button
                        className="adLoad"
                        onClick={() => fileInput.current?.click()}
                      >
                        <Upload />
                        载入文件
                      </button>
                      <input
                        ref={fileInput}
                        hidden
                        type="file"
                        accept=".json,application/json"
                        onChange={async (e) => {
                          const file = e.target.files?.[0];
                          if (!file) return;
                          e.target.value = "";
                          if (
                            raw !== "{}" &&
                            !window.confirm("载入文件将覆盖当前材料，继续吗？")
                          )
                            return;
                          try {
                            if (file.size > 900000)
                              return fail("请选择 900 KB 以内的 JSON 文件");
                            const text = await file.text();
                            const data = JSON.parse(text);
                            if (
                              !data ||
                              typeof data !== "object" ||
                              Array.isArray(data)
                            )
                              return fail(
                                "文件中需要按动作名称组织的 JSON 对象",
                              );
                            change(text);
                            setDraftForm(undefined);
                            setApplied("");
                            notify("已载入 " + file.name);
                            edit(true);
                            fail("");
                          } catch {
                            fail("文件无法读取，请检查 JSON 格式");
                          }
                        }}
                      />
                      {raw !== "{}" && (
                        <button
                          onClick={() => {
                            change("{}");
                            notify("");
                            setDraftForm(undefined);
                            setApplied("");
                            edit(false);
                            fail("");
                          }}
                        >
                          清空
                        </button>
                      )}
                    </div>
                    {!task.trim() && (
                      <div className="adLocal">
                        <ListChecks />
                        <div>
                          <b>先看检查过程</b>
                          <p>
                            切换到内置样例，选择一套流程，就能用脱敏数据演练。运行前仍可查看每步依据。
                          </p>
                        </div>
                      </div>
                    )}
                    {!advanced &&
                      stepIds.length === 1 &&
                      (raw === "{}" || raw === applied) && (
                        <MaterialForm
                          key={stepIds[0]}
                          expanded={guided}
                          id={stepIds[0]}
                          seed={
                            draftForm?.id === stepIds[0]
                              ? draftForm.values
                              : undefined
                          }
                          onChange={(values) => {
                            setDraftForm({
                              id: stepIds[0],
                              values,
                              changed: true,
                            });
                            notify("");
                          }}
                          onSave={(obj) => {
                            setDraftForm(
                              (form) => form && { ...form, changed: false },
                            );
                            showGuide(false);
                            setApplied(pretty(obj));
                            change(pretty(obj));
                            notify("表单数据已应用，请核对执行顺序");
                            edit(true);
                          }}
                        />
                      )}
                    {modified && (
                      <p className="adWarn" role="status">
                        表单已修改，请先应用表单数据。
                      </p>
                    )}
                    {advanced && (
                      <textarea
                        className="adCode"
                        aria-label="动作材料"
                        value={raw}
                        onChange={(e) => change(e.target.value)}
                        spellCheck={false}
                      />
                    )}
                  </>
                )}
                {manual.length > 0 && (
                  <button onClick={() => replace(task)}>
                    <Undo2 />
                    恢复自动匹配
                  </button>
                )}
              </section>
              <section aria-live="polite">
                <div className="adRow">
                  <div className="adCap">
                    <span>03</span> 复核执行顺序
                  </div>
                  <button className="adEnd" onClick={() => setTab(1)}>
                    <Layers />
                    手动选取
                  </button>
                </div>
                {!task.trim() ? (
                  <div className="adIntro">
                    <h3>选择一套制作流程</h3>
                    <div className="adPaths">
                      {prompts.map(([label, t], i) => {
                        const Icon = guides[i].icon;
                        return (
                          <button
                            key={t}
                            onClick={() => {
                              replace(t);
                            }}
                          >
                            <Icon />
                            <span>
                              <b>{t}</b>
                              <small>{checklist[i]}</small>
                            </span>
                            <ChevronRight />
                          </button>
                        );
                      })}
                    </div>
                    <h4>只检查一个问题</h4>
                    <div className="adQuick">
                      {guides.map((g) => (
                        <button
                          key={g.id}
                          onClick={() => {
                            replace(g.title, [g.id]);
                            if (!demo) showGuide(true);
                          }}
                        >
                          <span>
                            {g.title}
                            <small>{g.hint}</small>
                          </span>
                          <ChevronRight />
                        </button>
                      ))}
                    </div>
                  </div>
                ) : !plan ? (
                  <p>
                    {error ? "修正输入后自动重新匹配" : "检查输入与匹配条件…"}
                  </p>
                ) : (
                  <>
                    <p className="adPlan" data-state={plan.status}>
                      {plan.status === "matched" ? (
                        <CircleCheck />
                      ) : (
                        <CircleAlert />
                      )}
                      <span>
                        <b>{names[plan.status]}</b> · {plan.reason}
                      </span>
                    </p>
                    {stepIds.length > 1 && (
                      <div className="adCoverage">
                        <span>
                          材料齐备{" "}
                          <b>
                            {stepIds.length - missingSteps} / {stepIds.length}
                          </b>
                        </span>
                        <progress
                          max={stepIds.length}
                          value={stepIds.length - missingSteps}
                          aria-label="材料齐备步骤"
                        />
                        {missingSteps > 0 && (
                          <button
                            aria-pressed={missingOnly}
                            onClick={() => showMissing(!missingOnly)}
                          >
                            仅看待补
                          </button>
                        )}
                      </div>
                    )}
                    {plan.steps.map((s: any, i: number) => {
                      if (
                        stepIds.length > 1 &&
                        missingOnly &&
                        missingSteps &&
                        !s.missing.length
                      )
                        return null;
                      const a = get(s.id);
                      if (!a)
                        return (
                          <p key={s.id}>目录中缺少该能力，请重新打开助手。</p>
                        );
                      const guidedFields = formFields(s.id);
                      const useForm =
                        stepIds.length === 1 &&
                        guidedFields &&
                        (raw === "{}" || raw === applied);
                      return (
                        <article key={s.id}>
                          <div className="adRow">
                            <span className="adSeq">
                              {String(i + 1).padStart(2, "0")}
                            </span>
                            <strong>{a.title}</strong>
                            <small className="adEnd">{a.target}</small>
                          </div>
                          <p>{a.hint}</p>
                          <div className="adTags">
                            {s.signals.map((t: string, i: number) => (
                              <span key={i}>{t}</span>
                            ))}
                          </div>
                          {s.missing.length > 0 && (
                            <div className="adMissing">
                              <p className="adWarn">
                                待补 ·{" "}
                                {s.missing
                                  .map(
                                    (key: string) =>
                                      guidedFields?.[key]?.split(" · ")[0] ||
                                      (key === "unit" ? "单位" : key),
                                  )
                                  .join(" / ")}
                              </p>
                              <button
                                onClick={() =>
                                  useForm ? focusForm() : scaffold(s.id)
                                }
                              >
                                {useForm ? "打开表单" : "补材料"}
                                <ChevronRight />
                              </button>
                            </div>
                          )}
                          <details>
                            <summary>查看依据、数据格式与关联工具</summary>
                            <p>
                              {a.source} · {a.principle}
                            </p>
                            <pre
                              tabIndex={0}
                              role="region"
                              aria-label="步骤样例数据"
                            >
                              {pretty({ [s.id]: a.example })}
                            </pre>
                            <div className="adRow">
                              {s.upstream.map((t: any) => (
                                <button
                                  key={t.id}
                                  onClick={() => {
                                    closePanel();
                                    launch(t.id);
                                  }}
                                >
                                  {t.title}
                                  <ArrowUpRight />
                                </button>
                              ))}
                            </div>
                            <div className="adRow">
                              {plan.steps.length === 1 && (
                                <button
                                  disabled={busy}
                                  onClick={() =>
                                    update([{ op: "prefer", id: s.id, task }])
                                  }
                                >
                                  同句首选
                                </button>
                              )}
                              <button
                                disabled={busy}
                                onClick={() =>
                                  update([{ op: "avoid", id: s.id, task }])
                                }
                              >
                                同句不再推荐
                              </button>
                              <button
                                onClick={() => {
                                  pickId(s.id);
                                  setTab(2);
                                }}
                              >
                                调整偏好
                              </button>
                            </div>
                          </details>
                        </article>
                      );
                    })}
                    {plan.options.filter((r: any) => !stepIds.includes(r.id))
                      .length > 0 && (
                      <>
                        <p>也可能是</p>
                        <div className="adRow">
                          {plan.options
                            .filter((r: any) => !stepIds.includes(r.id))
                            .slice(0, 4)
                            .map((r: any) => (
                              <button
                                key={r.id}
                                onClick={() => setAction(get(r.id)!)}
                              >
                                {get(r.id)?.title}
                              </button>
                            ))}
                        </div>
                      </>
                    )}
                  </>
                )}
              </section>
            </div>
          ) : tab === 1 ? (
            <div className="adGrid" key={tab}>
              <section ref={library} aria-label="能力列表">
                <div className="adFilters">
                  <div className="adSearch adLookup">
                    <Search />
                    <input
                      type="search"
                      placeholder="查动作、关键词或版本"
                      aria-label="检索能力"
                      ref={search}
                      value={term}
                      onKeyDown={(e) => {
                        if (e.nativeEvent.isComposing) return;
                        if (e.key === "Escape" && term) {
                          e.preventDefault();
                          e.stopPropagation();
                          resetLibrary();
                        }
                        if (!filtered.length) return;
                        if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                          e.preventDefault();
                          moveTo(
                            e.key === "ArrowDown" ? 0 : filtered.length - 1,
                          );
                        } else if (e.key === "Enter") {
                          e.preventDefault();
                          details.current?.focus({ preventScroll: true });
                          revealDetails();
                        }
                      }}
                      onChange={(e) => {
                        find(e.target.value);
                        pickId("");
                      }}
                    />
                    {term && (
                      <button
                        aria-label="清空能力搜索"
                        onClick={() => resetLibrary()}
                      >
                        <X />
                      </button>
                    )}
                  </div>
                  <div
                    className="adRow"
                    role="group"
                    aria-label="能力分类"
                    onKeyDown={navigateSections}
                  >
                    {Object.entries({ "": "全部", ...cat.domains }).map(
                      ([k, s]) => (
                        <button
                          key={k}
                          aria-pressed={domain === k}
                          onClick={() => {
                            group(k);
                            pickId("");
                          }}
                        >
                          {s}
                        </button>
                      ),
                    )}
                  </div>
                  <small role="status" className="adMatchCount">
                    匹配 {filtered.length} 项 · 已选 {stepIds.length} / 6 步
                    {!!filtered.length && (
                      <span aria-hidden="true">↑ ↓ 选择　↵ 详情</span>
                    )}
                  </small>
                </div>
                {filtered.length === 0 && (
                  <>
                    <p>未找到，试试其他设备或动作关键词。</p>
                    <button onClick={() => resetLibrary(true)}>
                      <FilterX />
                      清除筛选
                    </button>
                  </>
                )}
                {filtered.map((a, index) => (
                  <button
                    className="adItem"
                    key={a.id}
                    tabIndex={active?.id === a.id ? 0 : -1}
                    aria-pressed={active?.id === a.id}
                    onKeyDown={(e) => {
                      if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey)
                        return;
                      if (
                        ![
                          "ArrowUp",
                          "ArrowDown",
                          "Home",
                          "End",
                          "Escape",
                        ].includes(e.key)
                      )
                        return;
                      e.stopPropagation();
                      e.preventDefault();
                      if (
                        e.key === "Escape" ||
                        (e.key === "ArrowUp" && index === 0)
                      ) {
                        search.current?.focus();
                        return;
                      }
                      moveTo(
                        e.key === "Home"
                          ? 0
                          : e.key === "End"
                            ? filtered.length - 1
                            : index + (e.key === "ArrowDown" ? 1 : -1),
                      );
                    }}
                    onClick={(e) => {
                      pickId(a.id);
                      if (e.detail === 0)
                        details.current?.focus({ preventScroll: true });
                      revealDetails();
                    }}
                  >
                    <small>
                      {stepIds.includes(a.id) ? (
                        <Check />
                      ) : (
                        String(a.step).padStart(2, "0")
                      )}
                    </small>
                    {a.title}
                    <small className="adEnd">
                      {rules.disabled.includes(a.id) ? "已停用" : a.target}
                    </small>
                  </button>
                ))}
              </section>
              <section
                ref={details}
                className="adDetail adCapability"
                tabIndex={-1}
                aria-label={active ? active.title + "详情" : "能力详情"}
              >
                {active && (
                  <>
                    <div className="adCap">
                      <BookOpen />
                      {cat.domains[active.domain]} <span>{active.target}</span>
                    </div>
                    <h3>{active.title}</h3>
                    <p>{active.hint}</p>
                    <div className="adTags">
                      {active.tags.map((t) => (
                        <span key={t}>{t}</span>
                      ))}
                    </div>
                    <dl className="adChecks">
                      <dt>依据</dt>
                      <dd>{active.source}</dd>
                      <dt>验收</dt>
                      <dd>{active.accept}</dd>
                      <dt className="adWarn">限制</dt>
                      <dd className="adWarn">{active.negative}</dd>
                    </dl>
                    <div className="adRow">
                      <button
                        className="adMain"
                        disabled={rules.disabled.includes(active.id)}
                        onClick={() => setAction(active)}
                      >
                        <Play /> 单独使用
                      </button>
                      <button
                        disabled={
                          rules.disabled.includes(active.id) ||
                          stepIds.includes(active.id) ||
                          stepIds.length >= 6
                        }
                        onClick={() => {
                          select([...stepIds, active.id]);
                          if (!task.trim()) setTask(active.title);
                          setTab(0);
                          fail("");
                          result(null);
                        }}
                      >
                        <Plus /> 追加步骤
                      </button>
                      <button
                        onClick={() => {
                          pickId(active.id);
                          setTab(2);
                        }}
                      >
                        <Settings2 /> 偏好
                      </button>
                    </div>
                    {rules.disabled.includes(active.id) ? (
                      <p>此动作已停用，可在偏好中重新启用。</p>
                    ) : stepIds.includes(active.id) ? (
                      <p>
                        已选入当前流程，第 {stepIds.indexOf(active.id) + 1} 步。
                      </p>
                    ) : (
                      stepIds.length >= 6 && <p>已达到每次 6 步的上限。</p>
                    )}
                    <details key={active.id} className="adExample">
                      <summary>样例数据 · {active.id}</summary>
                      <pre tabIndex={0} role="region" aria-label="能力样例数据">
                        {pretty({ [active.id]: active.example })}
                      </pre>
                      {meta && (
                        <p>
                          {meta.tests} · {meta.rollback}
                        </p>
                      )}
                    </details>
                  </>
                )}
              </section>
            </div>
          ) : tab === 2 ? (
            <div className="adGrid" key={tab}>
              <section>
                <div className="adCap">
                  <SlidersHorizontal />
                  当前工程 · 偏好 {rules.epoch}
                </div>
                <select
                  aria-label="选择能力"
                  value={active?.id || ""}
                  onChange={(e) => pickId(e.target.value)}
                >
                  {actions.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.title}
                    </option>
                  ))}
                </select>
                {active && (
                  <>
                    <p>{active.principle}</p>
                    <button
                      disabled={busy}
                      onClick={() =>
                        update([
                          {
                            op: rules.disabled.includes(active.id)
                              ? "enable"
                              : "disable",
                            id: active.id,
                          },
                        ])
                      }
                    >
                      {rules.disabled.includes(active.id)
                        ? "启用动作"
                        : "停用动作"}
                    </button>
                    <h4>添加项目别名</h4>
                    <input
                      aria-label="项目别名"
                      placeholder="例如，复核三角面方向"
                      value={word}
                      onChange={(e) => alias(e.target.value)}
                    />
                    <button
                      disabled={!word.trim() || busy}
                      onClick={() =>
                        update([{ op: "alias", word, id: active.id }])
                      }
                    >
                      关联到此动作
                    </button>
                  </>
                )}
                <p>
                  只对本工程生效。别名以明文保存，避免包含客户名称、账号与敏感信息。
                </p>
                <details>
                  <summary>迁移规则与有效期</summary>
                  <textarea
                    className="adCode"
                    aria-label="迁移规则"
                    placeholder={
                      '[{"op":"disable","id":"film_seek","days":30}]'
                    }
                    value={importText}
                    onChange={(e) => {
                      setImport(e.target.value);
                      view(null);
                    }}
                  />
                  <button
                    disabled={!importText.trim() || busy}
                    onClick={() => transfer(true)}
                  >
                    检查冲突
                  </button>
                  {preview && (
                    <>
                      <p>预览 · 变更后有 {preview.active.length} 条规则</p>
                      <button disabled={busy} onClick={() => transfer(false)}>
                        确认导入
                      </button>
                    </>
                  )}
                </details>
              </section>
              <section>
                <h3>
                  有效规则 <small>{rules.active.length} 条</small>
                </h3>
                {!rules.active.length && (
                  <p>
                    暂无记录。首选和负反馈仅对同一句任务生效，保存指纹，不保存原句。
                  </p>
                )}
                {[...rules.active].reverse().map((e: any) => (
                  <article key={e.n}>
                    <b>{get(e.id)?.title}</b>
                    <p>
                      #{e.n} · {names[e.op]} {e.word || e.key?.slice(0, 9)} ·{" "}
                      {e.until
                        ? new Date(e.until * 1000).toLocaleDateString()
                        : "长期"}
                    </p>
                    <button
                      disabled={busy}
                      onClick={() => update([{ op: "undo", ref: e.n }])}
                    >
                      <Undo2 />
                      撤销
                    </button>
                  </article>
                ))}
              </section>
            </div>
          ) : (
            <div className="adGrid" key={tab}>
              <section>
                <div className="adFilters">
                  <div className="adCap">
                    修订 {p.v} · 最近运行{" "}
                    <small className="adEnd">{foundLogs.length} 条</small>
                  </div>
                  {!!logs.length && (
                    <div className="adSearch">
                      <Search />
                      <input
                        type="search"
                        value={logQuery}
                        onChange={(e) => setLogQuery(e.target.value)}
                        aria-label="查找运行记录"
                        placeholder="搜索摘要、序号或日期"
                      />
                    </div>
                  )}
                </div>
                {!logs.length ? (
                  <p>运行后在这里查看本修订的记录。</p>
                ) : (
                  !foundLogs.length && (
                    <button onClick={() => setLogQuery("")}>
                      <FilterX />
                      没有匹配记录，清除筛选
                    </button>
                  )
                )}
                {foundLogs.map((r) => (
                  <button
                    className="adItem adLog"
                    key={r.rid}
                    aria-pressed={run?.rid === r.rid}
                    onClick={() => openRun(r.rid)}
                  >
                    <span>
                      {lookup === r.rid ? "正在载入…" : r.summary}
                      <small>
                        #{r.seq} · {r.saved} UTC
                      </small>
                    </span>
                  </button>
                ))}
              </section>
              <section ref={details} className="adDetail" aria-busy={!!lookup}>
                {runData ? (
                  <>
                    <h3>{run.result.summary}</h3>
                    <p>
                      {runData.demo
                        ? "示例结果，不作为项目证明"
                        : "本机计算，未经独立签收"}{" "}
                      · 目录 {runData.context.catalog.slice(0, 10)}
                    </p>
                    <div className="adRow">
                      <a
                        download
                        href={
                          "/api/" +
                          studio +
                          "runs/" +
                          run.rid +
                          "/advisor.json?download=true"
                        }
                      >
                        <Download />
                        导出记录
                      </a>
                      <button
                        onClick={() =>
                          replace(
                            runData.steps.map((s: any) => s.title).join("然后"),
                            runData.steps.map((s: any) => s.id),
                          )
                        }
                      >
                        <Undo2 />
                        复用流程
                      </button>
                    </div>
                    {runData.steps.map((s: any) => (
                      <article key={s.id}>
                        <div className="adRow">
                          {s.status === "ok" ? <Check /> : <Eye />}
                          <b>{s.title}</b>
                          <small>
                            {names[s.status]} · {s.target}
                          </small>
                        </div>
                        <p>
                          {s.source} · {s.signals.join(" / ")}
                        </p>
                        {s.note && <p className="adWarn">{s.note}</p>}
                        {s.output && <Summary id={s.id} out={s.output} />}
                        {s.output && (
                          <details>
                            <summary>原始计算结果</summary>
                            <pre
                              tabIndex={0}
                              role="region"
                              aria-label="步骤执行结果"
                            >
                              {pretty(s.output)}
                            </pre>
                          </details>
                        )}
                      </article>
                    ))}
                  </>
                ) : (
                  <p>选择一条记录查看步骤与原始计算结果。</p>
                )}
              </section>
            </div>
          )}
          <footer>
            <small>
              {tab === 0
                ? (demo ? "样例模式" : "材料模式") +
                  " · " +
                  stepIds.length +
                  " 项"
                : "本工程 · " + (cat?.digest.slice(0, 10) || "")}
            </small>
            {tab === 0 ? (
              <button
                className="adMain"
                disabled={
                  !!modified || busy || plan?.status !== "matched" || dirty
                }
                onClick={execute}
              >
                <Play />
                {busy ? "运行中…" : demo ? "运行样例" : "运行本机检查"}
              </button>
            ) : (
              <button
                onClick={() => {
                  sequence.current++;
                  reading("");
                  setTab(0);
                  fail("");
                }}
              >
                <ArrowLeft />
                返回匹配
              </button>
            )}
          </footer>
        </dialog>
      )}
    </>
  );
}
