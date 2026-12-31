import test from "node:test";
import assert from "node:assert/strict";
import {
  changedFields,
  draftOf,
  example,
  fieldsOf,
  gridRows,
  importDraft,
  matchLab,
  parseJson,
  sameScope,
  wavField,
} from "./LabModel.ts";

const task = {
  step: 101,
  target: "12.0.0",
  title: "图纸归档",
  family: "工业资产",
  group: "图纸与物料",
  goal: "复核版次",
  fields: [
    { key: "part", label: "图号", example: "A" },
    { key: "size", label: "孔径", example: 2 },
    { key: "pages", label: "图页", example: [{ rev: 1, locked: true }] },
    { key: "meta", label: "备注", example: {} },
  ],
};
test("保留编号中的空格、长数字和布尔值，重开后参数一致", () => {
  const obj = { ...example(task), part: " 02345678901234567891 " };
  const draft = importDraft(task, JSON.stringify(obj));
  assert.deepEqual(fieldsOf(task, draft), obj);
  assert.deepEqual(draftOf(obj), draft);
});
test("拒绝转义后同名、原型键、超深和非有限数值", () => {
  for (const bad of [
    '{"k":{"ab":1,"a\\u0062":2}}',
    '{"__proto__":0}',
    '{"constructor":true}',
    "[".repeat(30) + "0" + "]".repeat(30),
    "1e400",
    "9007199254740992",
    "NaN",
  ])
    assert.throws(() => parseJson(bad));
  const valid = [{ k: '":{}[\\]' }, { k: 3 }];
  assert.deepEqual(parseJson(JSON.stringify(valid)), valid);
});
test("输入清单缺字段、错类型、越界时阻断", () => {
  for (const changes of [
    { size: "4" },
    { pages: {} },
    { meta: null },
    { extra: 4 },
    { size: undefined },
    { part: "矿".repeat(700000) },
  ])
    assert.throws(() =>
      importDraft(task, JSON.stringify({ ...example(task), ...changes })),
    );
});
test("只让字段和类型完全相同的短表进入可编辑网格", () => {
  const list = [
    { qty: 1, a: true },
    { a: false, qty: 2 },
  ];
  assert.deepEqual(gridRows(JSON.stringify(list)), {
    keys: ["qty", "a"],
    list,
  });
  for (const bad of [
    [{ x: 1 }, { x: "1" }],
    [{ a: 1 }, { b: 2 }],
    [{ a: [1] }],
    [],
    [{}],
    Array(81).fill({ x: 0 }),
  ])
    assert.equal(gridRows(JSON.stringify(bad)), undefined);
});
test("比较忽略键顺序，捕获数组顺序与字段增删", () => {
  assert.deepEqual(
    changedFields(
      { x: [{ a: 1, b: 3 }], y: [2, 3], c: 2 },
      { x: [{ b: 3, a: 1 }], y: [3, 2], d: 3 },
    ),
    ["y", "c", "d"],
  );
});
test("全角搜索与分组、收藏共同约束", () => {
  const all = [task, { ...task, step: 105, title: "热处理", group: "电力" }];
  assert.deepEqual(matchLab(all, "１０１ 孔径", "图纸与物料", new Set([101])), [
    task,
  ]);
  assert.deepEqual(matchLab(all, "12.0.0", "电力", new Set([101])), []);
});
test("仅同一工程、修订与工序可以复用", () => {
  const row = { pid: "film", v: 2, result: { step: 101 } };
  assert.ok(sameScope(row, 101, row));
  for (const p of [
    { ...row, pid: "other" },
    { ...row, v: 3 },
  ])
    assert.equal(sameScope(p, 101, row), false);
  assert.equal(sameScope(row, 111, row), false);
  assert.deepEqual(
    ["wav", "wav_a", "wav_b", "wav_path", "xwav"].filter(wavField),
    ["wav", "wav_a", "wav_b"],
  );
});

test("direct tool numbers take precedence over numeric labels across catalogues", () => {
  const tools = [
    { ...task, title: "251 mm 工件" },
    { ...task, step: 251, title: "V 形托座" },
  ];
  assert.deepEqual(matchLab(tools, "２５１", ""), [tools[1]]);
  assert.deepEqual(matchLab(tools, "251", "", new Set([101])), []);
  assert.deepEqual(matchLab(tools, "251 mm", ""), [tools[0]]);
});
