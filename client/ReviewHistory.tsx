import { useState } from "react";

export const historyTasks: { title: string; tasks: Record<number, string> }[] =
  [
    {
      title: "图纸与测量",
      tasks: {
        14: "失效选择",
        31: "尺寸迁移",
        35: "工程原件",
        57: "标题栏",
        58: "扫描纠偏",
        59: "引线与深度",
        60: "独立双录",
        61: "视图选取",
        62: "投影冲突",
        66: "尺寸叠加",
        70: "独立量测",
        72: "零件恢复",
        82: "仪表标定",
        93: "装配关系",
        99: "局部坐标",
      },
    },
    {
      title: "音轨与依赖",
      tasks: {
        113: "原声与替换",
        115: "声音许可",
        116: "术语与读法",
        117: "词窗与字幕",
        118: "拼接检查",
        119: "延镜与重录",
        120: "撤回讲者",
        121: "跨项目重算",
        129: "音轨质量",
        135: "解码器比对",
        174: "候选复听",
      },
    },
    {
      title: "权限与交接",
      tasks: {
        22: "下载权限",
        23: "接收与撤回",
        133: "问题与角色",
        134: "发放状态",
        136: "旧版下载",
        153: "资源域",
        154: "身份策略",
        155: "协作与冲突",
        156: "回片租约",
        157: "分层授权",
        158: "重连恢复",
        159: "角色边界",
        160: "离线交付",
        182: "历史回放",
      },
    },
  ];
export const ticket = (n: number) => "T" + String(n).padStart(3, "0");
export function HistorySelect({
  value,
  select,
}: {
  value: number;
  select: (n: number) => void;
}) {
  return (
    <label className="ft-legacy">
      历史工单演练
      <select
        aria-label="历史工单"
        value={value}
        onChange={(e) => select(+e.target.value)}
      >
        <option value={0}>按工序核对</option>
        {historyTasks.map((g) => (
          <optgroup key={g.title} label={g.title}>
            {Object.entries(g.tasks).map(([n, title]) => (
              <option value={+n} key={n}>
                {ticket(+n)} · {title}
              </option>
            ))}
          </optgroup>
        ))}
      </select>
    </label>
  );
}
type Delta = {
  id: string;
  project: string;
  kind: string;
  action: string;
  upstream: string[];
  issues: string[];
  difference: Record<string, [unknown, unknown]>;
};
export function DependencyTree({ rows }: { rows: Delta[] }) {
  const [focus, go] = useState("");
  const row = rows.find((r) => r.id === focus);
  const children = row
    ? rows.filter((r) => r.upstream.includes(row.id))
    : rows.filter((r) => !r.upstream.length);
  const byId = new Map(rows.map((r) => [r.id, r]));
  const action: Record<string, string> = {
    build: "重算",
    metadata: "记录调整",
    remove: "移除",
    blocked: "暂停",
  };
  const buttons = (items: Delta[]) =>
    items.slice(0, 150).map((x) => (
      <button key={x.id} onClick={() => go(x.id)}>
        {x.project} / {x.id} · {action[x.action]}
      </button>
    ));
  return (
    <div className="ft-deps">
      <div className="ft-lab-row">
        <button disabled={!row} onClick={() => go("")}>
          变更起点
        </button>
        <span>{rows.length} 个变更</span>
      </div>
      <select
        value={focus}
        aria-label="定位受影响节点"
        onChange={(e) => go(e.target.value)}
      >
        <option value="">查看全部路径</option>
        {rows.map((x) => (
          <option value={x.id} key={x.id}>
            {x.project} / {x.id} · {x.kind}
          </option>
        ))}
      </select>
      {row && (
        <>
          <strong>
            {row.project} / {row.id} · {action[row.action]}
          </strong>
          {row.issues.map((t) => (
            <p className="notice" key={t}>
              {t}
            </p>
          ))}
          {Object.entries(row.difference).map(([k, pair]) => (
            <div key={k}>
              <small>{k}</small>
              <pre>
                {JSON.stringify(pair[0])} → {JSON.stringify(pair[1])}
              </pre>
            </div>
          ))}
          {row.upstream.length > 0 && (
            <div>
              <p>上游变更</p>
              {buttons(row.upstream.map((id) => byId.get(id)!))}
            </div>
          )}
        </>
      )}
      <p>
        {row ? "影响下游" : "直接变更"} · {children.length}
      </p>
      {buttons(children)}
    </div>
  );
}
