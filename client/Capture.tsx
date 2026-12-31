import { allowedWindow, loudFrames, maskClip } from "./CaptureGuard";
import { useEffect, useRef, useState } from "react";

import { Mic, Monitor, Volume2, Square, Check, Plus } from "lucide-react";
import "./editorTools.css";

type Props = {
  op: string;
  put: (key: string, value: any) => void;
  disabled: boolean;
};
type Phase = "待机" | "申请中" | "录音中" | "播报中" | "仅预览";
type StopReason = "手动结束" | "失焦" | "共享结束" | "超时" | "离开" | "失败";
type EventRow =
  | { seq: number; cause: string; ms: number }
  | { surface: "window"; consent: true; reason: string; ms: number };

export default function Capture(props: Props) {
  if (!["v512", "v513", "v514"].includes(props.op)) return null;
  return <CaptureSession key={props.op} {...props} />;
}

function CaptureSession({ op, put, disabled }: Props) {
  const [phase, state] = useState<Phase>("待机");
  const [notice, info] = useState("");
  const [elapsed, showTime] = useState(0);
  const limit = op === "v514" ? 180 : op === "v513" ? 60 : 119;
  const timerLabel = (t: number) =>
    [Math.floor(t / 60), t % 60]
      .map((v) => String(v).padStart(2, "0"))
      .join(":");
  const active = phase !== "待机" && phase !== "申请中";
  useEffect(() => {
    showTime(0);
    if (!active) return;
    const start = performance.now();
    const interval = window.setInterval(
      () =>
        showTime(
          Math.min(limit, Math.floor((performance.now() - start) / 1000)),
        ),
      250,
    );
    return () => window.clearInterval(interval);
  }, [active, limit]);
  const [voice, words] = useState(
    "先观察定位标记，再沿顺时针方向转过一个工位。现在可以打断这段播报。",
  );
  const [listen, listenTo] = useState(false);
  const [count, total] = useState(0);
  const [preview, playback] = useState("");
  const [picked, selected] = useState(false);
  const [crop, mask] = useState([15, 15]);
  const video = useRef<HTMLVideoElement>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const generation = useRef(0);
  const archive = useRef(put);
  archive.current = put;
  const recording = useRef<File | null>(null);
  const url = useRef("");
  const rows = useRef<EventRow[]>([]);
  const stop = useRef<(cause: StopReason) => void>(() => {});
  const cancelSpeech = useRef<(cause: "手动" | "声强") => void>(() => {});
  const speaking = op === "v513",
    recordingMode = op === "v512";
  const working = phase !== "待机";
  function record(event: EventRow) {
    rows.current = [...rows.current.slice(-199), event];
    archive.current("events", rows.current);
    total(rows.current.length);
  }
  function clear() {
    audio.current?.pause();
    if (url.current) URL.revokeObjectURL(url.current);
    url.current = "";
    recording.current = null;
  }
  useEffect(() => {
    function blur() {
      audio.current?.pause();
      stop.current("失焦");
    }
    function hide() {
      if (document.hidden) blur();
    }
    window.addEventListener("blur", blur);
    window.addEventListener("pagehide", blur);
    document.addEventListener("visibilitychange", hide);
    return () => {
      window.removeEventListener("blur", blur);
      window.removeEventListener("pagehide", blur);
      document.removeEventListener("visibilitychange", hide);
      generation.current++;
      stop.current("离开");
      clear();
    };
  }, []);
  useEffect(() => {
    if (disabled) stop.current("离开");
  }, [disabled]);
  async function begin() {
    if (working || disabled) return;
    const tick = ++generation.current;
    let stopped = false,
      stream: MediaStream | undefined,
      recorder: MediaRecorder | undefined;
    let monitor: AudioContext | undefined;
    let timer = 0,
      raf = 0,
      started = 0;
    let speech: SpeechSynthesisUtterance | undefined;
    const current = () => generation.current === tick && !stopped;
    function finish(why: StopReason) {
      if (stopped) return;
      stopped = true;
      window.clearTimeout(timer);
      if (raf) cancelAnimationFrame(raf);
      if (video.current) video.current.srcObject = null;
      if (speech) {
        speech.onend = null;
        speech.onerror = null;
        if (window.speechSynthesis.speaking || window.speechSynthesis.pending)
          window.speechSynthesis.cancel();
      }
      if (recorder?.state === "recording") {
        if (why !== "手动结束" && why !== "超时") recorder.onstop = null;
        recorder.stop();
      }
      stream?.getTracks().forEach((t) => t.stop());
      if (monitor) void monitor.close().catch(() => {});
      cancelSpeech.current = () => {};
      if (tick !== generation.current) return;
      state("待机");
      if (why === "离开" || why === "失败") return;
      if (op === "v514" && started)
        record({
          surface: "window",
          consent: true,
          reason: why,
          ms: Math.min(86400000, performance.now() - started),
        });
      info(
        why === "失焦"
          ? "已失焦，取消当前采集与播报。"
          : why === "超时"
            ? "达到时限，已停止。"
            : "已结束。",
      );
    }
    stop.current = finish;
    state("申请中");
    info("");
    try {
      if (op === "v514") {
        if (!navigator.mediaDevices?.getDisplayMedia)
          throw Error("当前浏览器不支持临时窗口共享。");
        stream = await navigator.mediaDevices.getDisplayMedia({
          video: { displaySurface: "window" },
          audio: false,
        });
        if (!current() || document.hidden || !document.hasFocus()) {
          stream.getTracks().forEach((t) => t.stop());
          finish("失焦");
          return;
        }
        const t = stream.getVideoTracks()[0];
        if (!allowedWindow(stream))
          throw Error(
            "只允许单个应用窗口。已拒绝整屏、标签页或无法识别的来源。",
          );
        t.onended = () => finish("共享结束");
        t.onmute = () => finish("共享结束");
        const guard = () => {
          if (!current()) return;
          if (!stream || !allowedWindow(stream)) return finish("共享结束");
          raf = requestAnimationFrame(guard);
        };
        guard();
        if (!video.current) throw Error("预览区未就绪。");
        video.current.srcObject = stream;
        started = performance.now();
        state("仅预览");
        timer = window.setTimeout(() => finish("超时"), 180000);
        info("本机临时显示，三分钟后或失焦时自动停止。");
        return;
      }
      if (speaking) {
        if (!window.speechSynthesis || !voice.trim())
          throw Error("请核对浏览器播报支持和朗读文本。");
        const local = window.speechSynthesis
          .getVoices()
          .find((v) => v.localService && /^zh/i.test(v.lang));
        if (!local)
          throw Error("未发现可用的本地中文声音，请检查系统语音后重试。");
        if (window.speechSynthesis.speaking || window.speechSynthesis.pending)
          throw Error("已有播报进行中，请稍后再试。");
        speech = new SpeechSynthesisUtterance(voice.trim());
        speech.voice = local;
        speech.lang = local.lang;
        speech.onstart = () => {
          started = performance.now();
        };
        speech.onend = () => finish("共享结束");
        speech.onerror = () => {
          if (current()) {
            finish("失败");
            info("本机播报未能启动。");
          }
        };
      } else {
        if (!window.MediaRecorder)
          throw Error("浏览器不支持录音，请手动选择音频。");
        audio.current?.pause();
      }
      if (recordingMode || listen) {
        if (!navigator.mediaDevices?.getUserMedia)
          throw Error("当前浏览器不支持麦克风。");
        if (speaking) monitor = new AudioContext();
        stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true },
          video: false,
        });
        if (!current() || document.hidden || !document.hasFocus()) {
          stream.getTracks().forEach((t) => t.stop());
          finish("失焦");
          return;
        }
        if (!stream.getAudioTracks().length) throw Error("没有麦克风音轨。");
        stream.getAudioTracks()[0].onended = () => finish("共享结束");
      }
      if (recordingMode && stream) {
        const chunks: Blob[] = [];
        recorder = new MediaRecorder(stream);
        recorder.ondataavailable = (e) => {
          if (e.data.size) chunks.push(e.data);
        };
        recorder.onerror = () => {
          if (current()) {
            finish("失败");
            info("录制失败，请重新开始。");
          }
        };
        recorder.onstop = () => {
          if (tick !== generation.current) return;
          if (!chunks.length) {
            info("未取得录音。");
            return;
          }
          const mime = chunks[0].type || recorder!.mimeType;
          clear();
          if (picked) {
            archive.current("audio", null);
            selected(false);
          }
          recording.current = new File(
            chunks,
            "本机录音." +
              (mime.includes("mp4")
                ? "m4a"
                : mime.includes("ogg")
                  ? "ogg"
                  : "webm"),
            { type: mime },
          );
          url.current = URL.createObjectURL(recording.current);
          playback(url.current);
          info("请试听并选择是否归档。文件尚未提交。");
        };
        recorder.start();
        state("录音中");
        timer = window.setTimeout(() => finish("超时"), 119000);
        info("正在收音，最长 119 秒。失焦将丢弃本次未结束录音。");
      }
      if (speech) {
        cancelSpeech.current = (cause) => {
          if (!current()) return;
          const start = performance.now();
          speech!.onend = null;
          speech!.onerror = null;
          window.speechSynthesis.cancel();
          const ms = performance.now() - start;
          const actual = started > 0;
          speech = undefined;
          finish("手动结束");
          if (actual) {
            record({ seq: tick, cause, ms });
            info("已打断播报并撤销当前提议。只记录取消请求的派发时间。");
          } else info("已撤回尚未开始的播报，不计测量。");
        };
        if (monitor && stream) {
          const analyser = monitor.createAnalyser();
          monitor.createMediaStreamSource(stream).connect(analyser);
          analyser.fftSize = 1024;
          const signal = new Float32Array(analyser.fftSize);
          let hits = 0;
          const measure = () => {
            if (!current()) return;
            analyser.getFloatTimeDomainData(signal);
            hits = loudFrames(
              hits,
              signal,
              started ? performance.now() - started : 0,
            );
            if (hits >= 3) {
              cancelSpeech.current("声强");
              return;
            }
            raf = requestAnimationFrame(measure);
          };
          await monitor.resume();
          if (!current()) return;
          measure();
        }
        state("播报中");
        info(
          listen
            ? "声强检测已开启。环境噪音可能误触，请戴耳机。"
            : "正在播报，麦克风关闭。",
        );
        timer = window.setTimeout(() => finish("超时"), 60000);
        window.speechSynthesis.speak(speech);
      }
    } catch (e) {
      if (current()) {
        finish("失败");
        info(
          e instanceof DOMException
            ? "未取得浏览器许可或设备不可用。"
            : e instanceof Error
              ? e.message
              : "设备不可用。",
        );
      }
    }
  }
  return (
    <section
      aria-label="临时设备操作"
      className="tl8-capture"
      data-working={working}
    >
      <div className="tl8-source">
        <i aria-hidden="true" />
        <b role="status">{phase}</b>
        {count > 0 && <small>已暂存 {count} 条</small>}
        <small role="timer">
          {timerLabel(elapsed)} / {timerLabel(limit)}
        </small>
      </div>
      {active && (
        <progress max={limit} value={elapsed} aria-label="本次操作已用时间" />
      )}
      {!working && (
        <small>
          {recordingMode
            ? preview
              ? "新录音完成后会替换这段试听。失焦将取消本次新录音。"
              : "仅在本机试听。失焦将丢弃未结束的录音。"
            : speaking
              ? "使用系统中文语音。失焦时自动停止播报。"
              : "仅在本机预览指定应用窗口。失焦自动结束，不采集音频。"}
        </small>
      )}
      {speaking && (
        <>
          <textarea
            aria-label="本机朗读内容"
            rows={3}
            maxLength={180}
            disabled={disabled || working}
            value={voice}
            onChange={(e) => words(e.target.value)}
          />
          <label className="tl8-interrupt">
            <input
              type="checkbox"
              checked={listen}
              disabled={disabled || working}
              onChange={(e) => listenTo(e.target.checked)}
            />
            启用麦克风声强打断（不录音）
          </label>
        </>
      )}
      {op === "v514" && (
        <>
          <small>仅遮挡本地预览。上下边缘按预览框高度裁切，源窗口不变。</small>
          {crop.map((v, i) => (
            <label key={i}>
              {i ? "下沿" : "上沿"} {v}%
              <input
                type="range"
                min="0"
                max="49"
                value={v}
                onChange={(e) =>
                  mask(
                    crop.map((x, k) => (i === k ? Number(e.target.value) : x)),
                  )
                }
              />
            </label>
          ))}
          <video
            muted
            aria-label="临时单窗口预览"
            playsInline
            autoPlay
            disablePictureInPicture
            style={{
              clipPath: maskClip(crop[0], crop[1]),
              objectFit: "cover",
              maxHeight: 270,
              width: "100%",
              display: phase === "仅预览" ? "block" : "none",
            }}
            ref={video}
          />
        </>
      )}
      {preview && !working && (
        <audio aria-label="本机录音试听" ref={audio} controls src={preview} />
      )}
      <div className="tl8-capture-actions">
        {!working ? (
          <button
            type="button"
            disabled={disabled || (speaking && !voice.trim())}
            onClick={begin}
            className="tl8-begin"
          >
            {recordingMode ? <Mic /> : speaking ? <Volume2 /> : <Monitor />}
            {recordingMode
              ? "开始录音"
              : speaking
                ? "开始本机播报"
                : "选择单个窗口"}
          </button>
        ) : (
          <button
            type="button"
            className="tl8-stop"
            onClick={() =>
              phase === "播报中"
                ? cancelSpeech.current("手动")
                : stop.current("手动结束")
            }
          >
            <Square />
            {phase === "播报中"
              ? "打断播报"
              : phase === "录音中"
                ? "停止并试听"
                : phase === "申请中"
                  ? "取消"
                  : "结束参考"}
          </button>
        )}
        {preview && !working && (
          <button
            type="button"
            disabled={picked || disabled}
            onClick={() => {
              if (recording.current) {
                put("audio", recording.current);
                selected(true);
                info("已选入当前表单。请确认许可后执行归档。");
              }
            }}
          >
            {picked ? <Check /> : <Plus />}
            {picked ? "已选入" : "选入待归档录音"}
          </button>
        )}
      </div>
      {notice && (
        <div role="status" className="tl8-device-note">
          {notice}
        </div>
      )}
    </section>
  );
}
