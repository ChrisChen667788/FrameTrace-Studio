void (async () => {
  // This script is copied only into a local, short-lived test build.
  const log = {
    kind: "native-script",
    time: new Date().toISOString(),
    ua: navigator.userAgent,
    screen: [screen.width, screen.height],
    viewport: [innerWidth, innerHeight],
    dpr: devicePixelRatio,
    touch: navigator.maxTouchPoints,
    steps: [],
    errors: [],
  };
  const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const one = (q) => document.querySelector(q);
  window.addEventListener("error", (e) => {
    if (e.message) log.errors.push(e.message.slice(0, 120));
  });
  const check = async (name, fn) => {
    let begin = performance.now();
    while (!fn()) {
      if (performance.now() - begin > 25000) throw Error(name);
      await delay(100);
    }
    log.steps.push({ name, ms: Math.round(performance.now() - begin) });
  };
  const nav = async (name) => {
    const node = [
      ...document.querySelectorAll(
        "aside .studio-switch button,.compactNav button",
      ),
    ].find(
      (b) => b.getBoundingClientRect().width && b.textContent.includes(name),
    );
    if (!node) throw Error(name);
    node.click();
    await delay(200);
  };
  try {
    await check("加载目录", () => one(".prodTask"));
    await check(
      "三维加载完成或明确回退",
      () =>
        one(".viewport") &&
        !one(".viewportLoading") &&
        (one(".viewport canvas") || one(".fallback")),
    );
    log.model = one(".viewport canvas") ? "canvas" : "fallback";
    if (log.model === "canvas") {
      one(".cameraSelect>button").click();
      await check("机位菜单", () => one(".poses"));
      one(".poses button:nth-child(3)").click();
      await check("切换侧视", () =>
        one(".cameraSelect>button")?.textContent.includes("侧视"),
      );
    }
    if (one(".dockLauncher")) {
      one(".dockLauncher").click();
      await check("面板菜单焦点", () => one(".dockPicker button:focus"));
      if (inspectionTitle) {
        document.title = inspectionTitle;
        await delay(650);
        log.ax = await (
          await fetch(location.pathname.replace(/\.html$/, "") + "/ax", {
            method: "POST",
            headers: { "x-frametrace": "local" },
          })
        ).json();
      }
      one(".dockPicker button:nth-of-type(3)").click();
      await check("浮动制作面板", () => one(".dockGrip")?.offsetWidth);
      one(".dockBar button:last-child").click();
      await check("右侧归位", () =>
        one(".dockSlot[data-position=right] .prodTask"),
      );
    }
    await nav("工业工程");
    await check("工程分析", () => one(".ie nav"));
    one(".ie nav button:nth-child(4)").click();
    await check("回读孔位", () => one(".ieReadback tbody tr"));
    await nav("项目台");
    await check("项目台", () => one(".desk-body"));
    one(".crumb").click();
    await check("项目选择", () => one("dialog .item"));
    const item = [...document.querySelectorAll("dialog .item")].find((b) =>
      b.textContent.includes("逆流"),
    );
    if (!item) throw Error("缺少教学样片");
    item.click();
    await check(
      "成片可解码",
      () => one(".masterMonitor video")?.readyState >= 2,
    );
    one(".prodCuts button:nth-child(3)").click();
    await check(
      "第三镜定位",
      () =>
        Number(one(".masterSeek input")?.value) > 0 &&
        !one(".masterMonitor video")?.seeking,
    );
    await nav("精剪");
    await check("精剪", () => one(".ft6-nav"));
    one(".ft6-nav button:nth-child(4)").click();
    await check("四轨或建立草剪入口", () => one(".tl8-grid,.tl8-chipset"));
    await check(
      "草剪与媒体",
      () => one(".tl8-grid") && one(".tl8-detail video")?.readyState >= 2,
    );
    const track = one(".tl8");
    document.querySelectorAll(".tl8-heads button")[1].click();
    const slider = one(".tl8-scrub input");
    const jump = (key) => {
      track.focus();
      track.dispatchEvent(
        new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }),
      );
    };
    const settled = () => {
      const streams = [...track.querySelectorAll("video")];
      log.videoTimes = streams.map((x) => x.currentTime);
      log.request = +slider.value;
      return (
        streams.length === 2 &&
        streams.every(
          (x) =>
            x.readyState >= 2 &&
            !x.seeking &&
            x.paused &&
            Math.floor(x.currentTime * 24) === +slider.value,
        )
      );
    };
    await check("双预览时钟同步", settled);
    jump("End");
    await check(
      "双预览尾帧时码",
      () => +slider.value === +slider.max && settled(),
    );
    jump("j");
    await check("反向巡帧", () => +slider.value < +slider.max - 4);
    jump("k");
    await check("暂停后双预览归位", settled);
    jump("Home");
    await check("双预览回到首帧", () => +slider.value === 0 && settled());
    log.complete = true;
  } catch (e) {
    log.error = String(e.message).slice(0, 120);
  }
  try {
    const address = location.pathname.replace(/\.html$/, "") + "/result";
    const ack = await fetch(address, {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-frametrace": "local" },
      body: JSON.stringify(log),
    });
    if (!ack.ok) throw Error("report");
    document.title = "镜证 · 本机检查完成";
    const main = document.createElement("main");
    main.style.cssText =
      "max-width:650px;margin:10vh auto;padding:32px;border-radius:14px;background:#191c22;";
    const title = document.createElement("h1");
    title.textContent = log.complete
      ? "镜证 · 浏览器检查结束"
      : "镜证 · 浏览器检查中断";
    const status = document.createElement("p");
    status.textContent =
      "已记录 " + log.steps.length + " 项。此页为临时测试，可关闭。";
    main.append(title, status);
    document.body.replaceChildren(main);
  } catch {
    document.title = "镜证 · 未写入结果";
  }
})();
