export type Track = {
  sha256: string;
  seconds: number;
  bpm: number;
  seed: number;
  lufs: number;
  dbtp: number;
  reused?: boolean;
};

export function isLocalACE(entry: {
  id: string;
  protocol: string;
  source?: string;
}) {
  return (
    entry.id === "ace-music-v1-flash-bf16" &&
    entry.source === "builtin" &&
    entry.protocol === "binary"
  );
}

export function scoreAccess(
  catalog: { selected: boolean; ready: boolean } | undefined,
  locked: boolean,
) {
  const existing = !!catalog?.selected && !locked;
  return { existing, generate: existing && !!catalog?.ready };
}

export function receiptLabel(track: Track) {
  return track.reused === true
    ? "复用已有"
    : track.reused === false
      ? "新生成"
      : "候选已返回";
}

type Music = {
  sha256?: string;
  origin?: string;
  bpm?: number;
  offset_frame?: number;
  duck_db?: number;
  grant?: {
    sha256?: string;
    holder?: string;
    film?: boolean;
    track?: boolean;
    stems?: boolean;
  };
};
export type ScoreInput = {
  spec: { seconds: number };
  music: Music | null;
  dialogue: { sha256: string; wav?: string; ranges: number[][] };
};
export function readInput(text: string): ScoreInput | undefined {
  try {
    const d = JSON.parse(text);
    // Never normalize duplicate keys or silently round large numeric IDs.
    const source = text.trim();
    if (JSON.stringify(d, null, 2) !== source && JSON.stringify(d) !== source)
      return;
    if (
      Number.isInteger(d?.spec?.seconds) &&
      Array.isArray(d?.dialogue?.ranges) &&
      (d.music === null ||
        (d.music && typeof d.music === "object" && !Array.isArray(d.music)))
    )
      return d;
  } catch {
    // Incomplete edits in the JSON view must never be overwritten.
  }
}

export function isTrack(t: unknown): t is Track {
  const track = t as Track;
  return (
    typeof track?.sha256 === "string" &&
    /^[0-9a-f]{64}$/.test(track.sha256) &&
    Number.isInteger(track.seconds) &&
    track.seconds >= 10 &&
    track.seconds <= 180 &&
    Number.isInteger(track.bpm) &&
    track.bpm >= 40 &&
    track.bpm <= 200 &&
    Number.isInteger(track.seed) &&
    track.seed >= 0 &&
    track.seed <= 2147483647 &&
    Number.isFinite(track.lufs) &&
    Number.isFinite(track.dbtp)
  );
}

export function authorize(
  d: ScoreInput | undefined,
  t: Track,
  holder: string,
  consent: boolean,
  duck: number,
) {
  if (
    !d ||
    !isTrack(t) ||
    d.spec.seconds !== t.seconds ||
    !consent ||
    !/^[\p{L}\p{N}_-][\p{L}\p{N}_.-]{0,47}$/u.test(holder) ||
    !Number.isInteger(duck) ||
    duck < 0 ||
    duck > 48
  )
    return;
  const { sha256, bpm } = t;
  return {
    ...d,
    music: {
      sha256,
      origin: "local",
      bpm,
      offset_frame:
        d.music?.sha256 === sha256 ? (d.music.offset_frame ?? 0) : 0,
      duck_db: duck,
      grant: { sha256, holder, film: true, track: true, stems: false },
    },
  };
}

// A changed offset may be intentional. The backend checks all source data
// and the full set of ranges and rights before rendering any mixed samples.
export function bound(
  d: ScoreInput | undefined,
  track: Track,
  holder: string,
  consent: boolean,
  duck: number,
) {
  const m = d?.music;
  return Boolean(
    authorize(d, track, holder, consent, duck) &&
    m?.origin === "local" &&
    m.sha256 === track.sha256 &&
    m.bpm === track.bpm &&
    m.duck_db === duck &&
    m.grant?.sha256 === track.sha256 &&
    m.grant.holder === holder &&
    m.grant.film === true &&
    m.grant.track === true &&
    m.grant.stems === false,
  );
}

export async function audioDigest(bytes: Uint8Array<ArrayBuffer>) {
  if (!globalThis.crypto?.subtle)
    throw Error("请使用本机安全地址以核对音频摘要。");
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (n) =>
    n.toString(16).padStart(2, "0"),
  ).join("");
}

export async function attachDialogue(d: ScoreInput, file: File) {
  if (file.size > 18_000_000) throw Error("旁白超过 18 MB，请分段导入。");
  const bytes = new Uint8Array(await file.arrayBuffer());
  const view = new DataView(bytes.buffer);
  if (
    bytes.length < 44 ||
    view.getUint32(0) !== 0x52494646 ||
    view.getUint32(4, true) !== bytes.length - 8 ||
    view.getUint32(8) !== 0x57415645
  )
    throw Error("请选择未压缩的 WAV 旁白。");
  let rate = 0,
    size = 0;
  for (let i = 12; i + 8 <= bytes.length;) {
    const length = view.getUint32(i + 4, true);
    const id = view.getUint32(i);
    i += 8;
    if (i + length > bytes.length) throw Error("旁白文件不完整。");
    if (id === 0x666d7420) {
      if (
        length < 16 ||
        view.getUint16(i, true) !== 1 ||
        view.getUint16(i + 2, true) !== 1 ||
        view.getUint16(i + 12, true) !== 2 ||
        view.getUint32(i + 8, true) !== view.getUint32(i + 4, true) * 2 ||
        view.getUint16(i + 14, true) !== 16
      )
        throw Error("请使用单声道 PCM16 格式的 WAV。");
      rate = view.getUint32(i + 4, true);
    }
    if (id === 0x64617461) {
      size = length;
      break;
    }
    i += length + (length % 2);
  }
  if (rate < 8000 || rate > 48000) throw Error("旁白支持 8–48 kHz。");
  if (size !== d.spec.seconds * rate * 2)
    throw Error(
      "旁白时长应与分镜完全一致，当前分镜为 " + d.spec.seconds + " 秒。",
    );
  const sha256 = await audioDigest(bytes);
  let raw = "";
  for (let i = 0; i < bytes.length; i += 16384)
    raw += String.fromCharCode(...bytes.subarray(i, i + 16384));
  return { ...d, dialogue: { ...d.dialogue, sha256, wav: btoa(raw) } };
}
export function dialogueIssue(input: ScoreInput): string {
  const { seconds } = input.spec;
  const { ranges } = input.dialogue;
  if (seconds < 10 || seconds > 180) return "混音支持 10–180 秒。";
  if (ranges.length > 500) return "对白区间最多 500 段。";
  const end = seconds * 24;
  let previous = 0;
  for (const [index, span] of ranges.entries()) {
    const label = "第 " + (index + 1) + " 段对白";
    if (
      !Array.isArray(span) ||
      span.length !== 2 ||
      !span.every(Number.isInteger)
    )
      return label + "需要两个整数帧号。";
    const [a, b] = span;
    if (a < 0 || a >= end || b > end || b <= 0)
      return (
        label +
        " [" +
        a +
        ", " +
        b +
        ") 越界，" +
        seconds +
        " 秒可用帧为 [0, " +
        end +
        ")，终点不计入。"
      );
    if (a >= b) return label + "终点帧 " + b + " 须晚于起点帧 " + a + "。";
    if (a < previous)
      return (
        label +
        "起点帧 " +
        a +
        " 早于上一段终点帧 " +
        previous +
        "，请检查重叠或顺序。"
      );
    previous = b;
  }
  return "";
}

// Build local, deliberately incomplete worksheets from the verified preview.
// The final master digest must come from #69, never from the preview itself.
export function scoreWorksheets(receipt: string, pcm: string | undefined) {
  let proof;
  try {
    proof = JSON.parse(receipt);
  } catch {
    return;
  }
  if (
    proof?.schema !== "frametrace.score.preview/1" ||
    proof.model !== "ace-music-v1-flash-bf16" ||
    proof.independent_acceptance !== false ||
    proof.mix_pcm_sha256 !== pcm ||
    ![
      proof.music_sha256,
      proof.dialogue_sha256,
      proof.mix_pcm_sha256,
      proof.mix_sha256,
    ].every((s) => typeof s === "string" && /^[0-9a-f]{64}$/.test(s))
  )
    return;
  const sources = [
    { id: "M", kind: "music", sha256: proof.music_sha256 },
    { id: "V", kind: "voice", sha256: proof.dialogue_sha256 },
  ];
  const rights = {
    score_receipt: proof,
    permits: sources.map((row) => ({
      ...row,
      regions: ["待核"],
      revoked: true,
      export: false,
      track: false,
      from: "",
      days: 0,
    })),
    assets: sources.map(({ id, kind }) => ({
      id: kind,
      kind,
      license: id,
      region: "待核",
      queue: "",
      review: "",
      export: "",
      outputs: ["mix"],
    })),
  };
  return { 89: rights, 97: { score_rights: rights, mix_pcm_sha256: "" } };
}
