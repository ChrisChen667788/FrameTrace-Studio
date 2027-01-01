<p align="center"><a href="docs/showcase.md"><img src="assets/frametrace-hero.png" alt="FrameTrace · 镜证 — a dimensioned flange, three anonymous candidates and a four-track edit" width="100%"></a></p>

<p align="center">
  <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/actions/workflows/ci.yml"><img alt="Studio checks" src="https://github.com/ChrisChen667788/FrameTrace-Studio/actions/workflows/ci.yml/badge.svg?branch=main"></a>
  <a href="LICENSE"><img alt="MIT" src="https://img.shields.io/badge/license-MIT-67dbc7?style=flat"></a>
  <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/releases"><img alt="Source preview 8.6.0 RC4" src="https://img.shields.io/badge/source_preview-8.6.0_rc.4-8dcaff"></a>
</p>

<p align="center"><a href="README.md">简体中文</a> · <strong>English</strong>　 /　<a href="#run-locally">Run locally</a> · <a href="docs/showcase.md">Screens</a> · <a href="https://github.com/ChrisChen667788/FrameTrace-Studio/releases/download/v8.6.0-rc.2/FrameTrace-heat-exchanger.mp4">24 s sample</a> · <a href="CONTRIBUTING.md">Contribute</a></p>

# FrameTrace Studio

**Inspect a part, explain a process, and revise a shot without losing its source.**

FrameTrace is a local-first technical visualization agent for engineers and technical storytellers. Review a dimensioned flange, edit a heat-exchanger explainer or compare three illustrations against the same brief. The interface and example scripts are in Chinese.

## New in RC4 · From a visible change to a reproducible check

[![Compare two frames of the same part](assets/rc4/compare.png)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html)

**Why did the flange darken while the gauge stayed bright?** [Drag the divider](https://chrischen667788.github.io/FrameTrace-Studio/rc4/inspect.html), switch to the difference map and compare the clean pair F3–4. Only the flange RGB in F2 was scaled by 0.21. Of 72,543 tracked flange pixels, 98.6% crossed the darkening threshold. This is the affected area.

| Wet mill · slow motion | STEP · first contact |
| --- | --- |
| [![A short wet grinding simulation](assets/rc4/coupling.gif)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/?lang=en) | [![A gauge moves across a bore](assets/rc4/clearance.gif)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/?lang=en) |
| 240 fluid particles, 48 ore elements and six grinding balls. The 1/6 s study logged 29 broken bonds. | A 10 mm clearance closes at 20 mm/s. The ideal solid model reaches contact at 0.500 s. |

**Check just the shots that changed.** Conform edited spans to FFV1 and PCM, verify pixels and audio samples, and use the camera list to catch [seven deliberately misplaced frames](assets/rc4/engineering-alert.png) even when duration is unchanged.

[![Frame-level review of the public study](assets/rc4/review-gear.png)](https://chrischen667788.github.io/FrameTrace-Studio/rc4/?lang=en)

**10,000 timeline clips** sharing one 320 × 180 proxy of the public mill film. Across three runs under background load, scattered RGB lookups had a median of 0.575–0.634 ms and P99 of 33.82–48.22 ms. Peak RGB cache was 7.91 MiB. Excludes full-resolution decoding and display. [Repeat the benchmark](examples/rc4/README.md) · [Raw runs](examples/rc4/timing.json)

[**Interactive gallery**](https://chrischen667788.github.io/FrameTrace-Studio/rc4/?lang=en) · [37 media assets](docs/rc4.md) · [Check the implementation](docs/cg/README.md) · [RC4 source and offline gallery](https://github.com/ChrisChen667788/FrameTrace-Studio/releases/tag/v8.6.0-rc.4)

## What happens when the grinding balls strike?

[![Watch a 30-second wet mill demonstration](assets/studio/poster.jpg)](https://chrischen667788.github.io/FrameTrace-Studio/lab/)

[Play by chapter](https://chrischen667788.github.io/FrameTrace-Studio/lab/) · [Silent 4K master](https://github.com/ChrisChen667788/FrameTrace-Studio/releases/download/v8.6.0-rc.3/FrameTrace-Mill-4K.mp4) · [Workflow](assets/studio/workflow.svg) · [16 more engineering examples](https://chrischen667788.github.io/FrameTrace-Studio/showcase/)

Follow one bonded cluster through impact in slow motion. This independent sample couples 54 particles to 400 fluid cells through drag. Breakage thresholds are illustrative. [Reproduce on macOS](examples/mill-film/README.md) from the main branch. The original RC3 archives are unchanged.

## Industrial walkthrough

[Desktop gallery](docs/gallery.md) · [Local workshop](docs/production-workshop/README.md) · [Verification scope](docs/batch-review.md)

[![Procedural wet grinding in Blender, full-resolution still](assets/studio/wet-mill-4k.jpg)](docs/gallery.md)

Try water recovery in workshop 421 or prepare a local Blender preview in 477. Explore 450 example tasks across three catalogues, with separate media, sources and review records. The mill uses planar contacts and a one-way shallow-water model. Its output is illustrative.

| Inspect the flange | Explain counterflow |
| --- | --- |
| ![CAD](assets/studio/workbench-orbit.gif) | ![Counterflow](assets/studio/counterflow.gif) |

## Run locally

Start with macOS, Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22.18+ or 24 LTS, FFmpeg and ffprobe, Chinese fonts and a WebGL 2 browser. Dependency installation needs a network connection. The built-in projects require no cloud API key.

```sh
git clone https://github.com/ChrisChen667788/FrameTrace-Studio.git
cd FrameTrace-Studio
uv sync --locked --python 3.12
(cd client && npm ci && npm run build)
.venv/bin/python -m uvicorn frametrace.app:app --host 127.0.0.1 --port 8826
```

Go to [127.0.0.1:8826](http://127.0.0.1:8826/). To defer sample builds set `FT_DEMO_BUILDS=manual` before the first launch. Use `FT_HOME` for a separate working directory. Run one process per directory and keep the server bound to loopback.

### Inspect the flange

Open 连接法兰 → 工业工程 → 孔位. Use hole 1 as the reference and pick hole 5. The expected center distance is **108 mm**. Compare it with the [drawing](examples/industrial/flange.svg) and [parameters](examples/industrial/flange.json). In the focused viewport, X/Y/Z change view and Home resets it.

![Nominal dimensions in the industrial workspace](assets/workbench.png)

### Revise one explanation

Open 逆流换热原理 → 精剪制作 → 四轨剪辑. Check shots, objects, narration and source notes at the playhead. Save a revision and review downstream changes before handing off.

![Technical film timeline](assets/timeline.png)

### Review artwork

Submit one brief to Codex Image, Seedream and MiniMax through your own approved connectors or import the three images manually. Review anonymously against geometry, material, lighting and composition. A tie or missing entry keeps the original. See [review contracts](frametrace/art_review/README.md) and [service registration](docs/pipeline-registry.md).

### Scope

This source preview supports a single local operator. Drawing import is limited to supported FrameTrace SVG and parameter JSON. Nominal geometry checks do not certify manufactured parts. External providers require separate setup, authorization and billing. No model weights, customer projects or API credits are bundled.

[Examples](docs/showcase.md) · [Release notes](CHANGELOG.md) · [Security](SECURITY.md) · [MIT](LICENSE) · [Third-party notices](THIRD_PARTY.txt)
