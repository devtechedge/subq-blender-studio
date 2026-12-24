# SubQ × Blender Studio

**One sentence in. A rendered 3D world out.**

SubQ Savant at max reasoning effort writes a complete procedural Blender Python scene. Blender builds it headless, saves the `.blend`, exports a `.glb` and renders the still. Then Savant looks at its own render, critiques it like an art director, rewrites the scene, and Blender renders the next pass.

[![Live Demo](https://img.shields.io/badge/Live_Demo-subq--blender--studio.vercel.app-ff8a3d)](https://subq-blender-studio.vercel.app/)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Blender](https://img.shields.io/badge/Blender-5.3.1-E87D0D?logo=blender&logoColor=white)](https://www.blender.org/)
[![three.js](https://img.shields.io/badge/three.js-0.188-111111)](https://threejs.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-22c55e)](LICENSE)

## Live Demo

### https://subq-blender-studio.vercel.app/

> **What is live:** the Vercel deployment is the static showcase frontend in `web/`. It presents the generated renders, lets you compare the concept and art-directed passes, and orbits flattened-colour glTF exports of the scenes with three.js. It does not run Blender and does not call the SubQ API, because Blender cannot run on a static host and your `SUBQ_API_KEY` stays on your machine. The generator runs locally: `python -m studio serve` opens the full studio at `http://127.0.0.1:8777`, and `python -m studio generate` renders from the command line.

![SubQ × Blender Studio showcase frontend on Vercel](docs/screenshots/site-hero.png)

## Showcase

Every image below is a real Blender render produced by a studio run.

![The Astronomer's Orrery - final 1920x1080 Cycles render](docs/screenshots/orrery-hero.png)

*The Astronomer's Orrery. 1920 × 1080, Cycles on CPU, 48 samples, 195 objects, one art-direction pass, 22m 50s wall time.*

![Bioluminescent Grove - final 1280x720 EEVEE render](docs/screenshots/mushroom-grove.png)

*Bioluminescent Grove. 1280 × 720, EEVEE, 48 samples, 126 objects, one art-direction pass, 21m 34s wall time.*

![The local studio interface showing a finished hero render](docs/screenshots/ui-result.png)

*The local studio at `http://127.0.0.1:8777`: live log, final hero render with stats and downloads, and per-pass cards.*

![The interactive three.js viewer on the Vercel frontend](docs/screenshots/site-viewer.png)

*The Vercel frontend's interactive viewer, loading the exported scene GLBs with three.js.*

## Features

- **Text to rendered 3D**: a brief becomes a runnable Blender Python scene, a PNG render, a `.blend`, a `.glb` and the script itself.
- **Art-direction loop**: after each render the PNG goes back to Savant as an image. It critiques composition, lighting, materials and detail, then rewrites the whole scene for the next pass.
- **Automatic repair**: Blender tracebacks are fed back to the model (up to 2 repair attempts per round). A static validator rejects forbidden imports, file writes, `eval`, and render or save calls before Blender is launched.
- **One model, any look**: the orrery runs chose Cycles on CPU. The mushroom grove chose EEVEE on its own.
- **Local studio UI**: live log, pass-by-pass gallery, token usage, download buttons and run history.
- **Vercel showcase frontend**: concept vs art-directed compare slider, interactive three.js viewer of the exported models, light and dark themes, responsive down to 390px.
- **No secrets on the web**: the API key is only read locally and is never written to run files or logs.

## Stack

| Layer | Technology |
| --- | --- |
| Model | SubQ `subq-savant-latest`, `reasoning_effort: max`, `max_tokens: 128000`, SSE streaming |
| Generator | Python 3.12, `requests`, `Pillow` |
| 3D and rendering | Blender 5.3.1 (Windows ARM64), Cycles CPU or EEVEE, glTF 2.0 export |
| Local UI | Python stdlib `ThreadingHTTPServer`, vanilla HTML, CSS and JS |
| Showcase frontend | Static HTML, CSS and JS, three.js 0.188 (vendored), deployed on Vercel |
| Tests | `unittest`, 31 tests |

## Quick start

Requirements: Blender 4.3 or newer (tested on 5.3.1), Python 3.11+ with `requests` and `Pillow`, and a `SUBQ_API_KEY`.

```powershell
# 1. Install Blender (winget resolves the ARM64 MSI on Windows on Arm)
winget install BlenderFoundation.Blender

# 2. Install the two Python dependencies
python -m pip install -r requirements.txt

# 3. Check the key, the API and Blender
python -m studio doctor

# 4. Start the local studio UI on http://127.0.0.1:8777
python -m studio serve --open

# 5. Or generate straight from the command line
python -m studio generate "A brass clockwork orrery on an astronomer's desk by candlelight" --rounds 1 --quality hero
```

On Windows you can also double-click `start_studio.cmd` instead of step 4.

Options for `generate`:

| Option | Values | Default |
| --- | --- | --- |
| `--rounds` | `0` to `4` art-direction refinements after the first render | `1` |
| `--quality` | `draft` 960×540, `standard` 1280×720, `hero` 1920×1080 | `standard` |
| `--effort` | `low`, `high`, `max` | `max` |
| `--model` | any SubQ model id | `subq-savant-latest` |

The API key is read from `SUBQ_API_KEY` in the process environment, then the Windows user environment, then `~/.dsh/.credentials.yaml` under `refs`. It is only sent in the `Authorization` header.

## How it works

1. **Author.** The brief goes to `https://api.subq.ai/v1/chat/completions` with `model: subq-savant-latest`, `reasoning_effort: max`, `max_tokens: 128000` and `stream: true`. A system prompt pins down the Blender 5.3 API facts and the hard rules: procedural only, no external assets, no rendering or saving inside the script, fixed seed.
2. **Validate.** The reply is extracted (fenced or bare code), parsed as Python, and checked for forbidden operations (filesystem writes, network, subprocess, `eval`, rendering calls). Violations go straight back to the model as a repair request.
3. **Build and render.** `studio/render_harness.py` runs inside Blender (`-b --factory-startup --python-exit-code 1`), executes the scene script with `runpy`, saves `scene.blend`, exports `scene.glb`, then renders `render.png` at the chosen resolution. Blender errors are fed back to Savant for up to 2 repair attempts per round.
4. **Art-direct.** The PNG is sent back to Savant as an image. It critiques the render and rewrites the script. This repeats for the number of passes chosen.
5. **Finalize.** The last successful round becomes `final/`. A failed round never overwrites a good render.

## Measured results (21 Dec 2026)

All runs used `subq-savant-latest` with `reasoning_effort: max` on an ASUS Vivobook 16 (Snapdragon X X1-26-100, Windows ARM64) with native ARM64 Blender 5.3.1 and CPU-only Cycles.

| Run | Size and passes | Model calls | Blender render | Scene | Wall time |
| --- | --- | --- | --- | --- | --- |
| Brass orrery, quick pass | 1280×720, 0 refinements | 2 (first script crashed on a `TypeError` in its own helper, the automatic repair fixed it in 83.5s) | 27.24s | Cycles, 48 samples, 159 objects | 653.7s (10m 54s) |
| Brass orrery, hero | 1920×1080, 1 refinement | 2 (concept 505s, art-direction pass 572s) | 81.24s then 204.13s | Cycles, 48 samples, 149 objects then 195 objects | 1369.7s (22m 50s) |
| Bioluminescent mushroom grove | 1280×720, 1 refinement | 2 (concept 521s, art-direction pass 614s) | 90.19s then 60.57s | EEVEE, 48 samples, 86 objects then 126 objects | 1293.7s (21m 34s) |

At max effort the model spends most of its time reasoning before it writes anything. The hero concept call used 102,738 output tokens of which 84,550 were reasoning tokens, and its art-direction call used 115,426 output tokens of which 89,081 were reasoning. The mushroom grove used 95,561 tokens (76,553 reasoning) for the concept and 120,900 (94,549 reasoning) for the art-direction pass.

Two API facts that shaped the client:

- Requests are streamed with SSE. A non-streaming request sat silent past 30 minutes in testing, while the streaming path delivers the reply.
- `max_tokens` has to cover reasoning plus the script. With `max_tokens: 64000` a complex brief spent the whole budget on reasoning and returned `finish_reason: length` with no code.

## What a run produces

Every run gets its own folder under `outputs/<run-id>/`:

| File | What it is |
| --- | --- |
| `final/hero.png` | Final render (PNG) |
| `final/scene.blend` | Blender project you can open and edit |
| `final/scene.glb` | glTF binary for three.js, model-viewer or a game engine |
| `final/scene.py` | The generated Blender Python script |
| `rounds/round-NN/…` | Per-pass script, render, `.blend`, `.glb`, `blender.log`, raw model responses and reasoning |
| `run.json` | Status, stage timeline, token usage, timings, errors |

## The showcase frontend (`web/`)

The Vercel project `subq-blender-studio` (team `devtechedge1`) deploys the static site in `web/`:

- `web/index.html`, `web/styles.css`, `web/app.js`: the showcase. Scene data comes from `web/assets/scenes.json`, which is generated from the real `outputs/*/run.json` files.
- `web/assets/scenes/<slug>/`: optimized WebP previews (`final.webp`, `pass-01.webp`, `pass-02.webp`), the downloadable originals (`downloads/hero.png`, `scene.blend`, `scene.glb`, `scene.py`, `run.json`), and `viewer.glb`.
- `web/assets/scenes/<slug>/viewer.glb`: a viewer-only export of the finished `.blend` made by `tools/web/export_viewer_glb.py`. glTF cannot carry Blender's procedural shaders, so the exporter resolves each material's representative base colour and emission colour from its node tree, drops volumetric and sky cards, and clamps emission strength. The original `scene.blend` and `scene.glb` are only read, never modified. The download buttons serve Blender's original `scene.glb`.
- `web/vendor/`: three.js 0.188 (`three.module.js`, `three.core.js`, `GLTFLoader`, `OrbitControls`, `RoomEnvironment`, `BufferGeometryUtils`, `SkeletonUtils`) vendored locally, no CDN at runtime.
- `web/vercel.json`: CSP and security headers (no inline scripts except the hashed import map), `nosniff`, frame deny, referrer policy, permissions policy and HSTS.

Rebuild the showcase assets after adding or changing runs:

```powershell
python tools/web/build_assets.py          # images, downloads, viewer.glb, scenes.json
python tools/web/build_social_preview.py # 1280x640 social preview
```

The frontend is verified with headless Edge over CDP: all scenes load, the viewer loads and switches models, the theme toggle works, the layout fits 390px, and there are no console errors or exceptions.

## Project layout

```
subq-blender-studio/
  start_studio.cmd              double-click launcher for the local studio
  requirements.txt
  studio/
    __main__.py                 python -m studio entry
    cli.py                        doctor / generate / serve
    config.py                     paths, key lookup, Blender discovery, presets
    subq.py                       OpenAI-compatible SubQ client (SSE streaming, retries)
    prompts.py                   system, repair and art-direction prompts
    blender_runner.py           static validator, code extraction, headless Blender runner
    render_harness.py           runs inside Blender: build, save .blend, export .glb, render
    pipeline.py                 generate -> repair -> render -> critique -> refine
    server.py                    local web studio (stdlib ThreadingHTTPServer)
    static/                       index.html, styles.css, app.js
  web/                            Vercel showcase frontend
    index.html, styles.css, app.js, theme-boot.js, vercel.json
    assets/                       generated images, downloads and scenes.json
    vendor/                       three.js 0.188
  tools/web/
    build_assets.py              builds web assets from outputs/*/run.json
    export_viewer_glb.py        Blender-side viewer GLB exporter
    build_social_preview.py     composes the 1280x640 social preview
  tests/test_core.py             31 unit tests (no network or Blender needed)
  outputs/                        generated runs
```

## Configuration

- **API key**: `SUBQ_API_KEY` from the process environment, the Windows user environment, or `~/.dsh/.credentials.yaml` (`refs.SUBQ_API_KEY`). Never written to run files or logs.
- **Base URL / model / effort**: `https://api.subq.ai/v1`, `subq-savant-latest`, `max`.
- **Blender**: `BLENDER_PATH` environment variable, else `blender` on `PATH`, else the newest `C:\Program Files\Blender Foundation\Blender *\blender.exe`.
- **Outputs**: `outputs/` next to the code, or `SUBQ_STUDIO_OUTPUTS`.
- **Transport**: SSE streaming, `max_tokens: 128000`, 1800 s read timeout per model call, 1200 s per Blender run.
- **Cost**: whatever the SubQ API bills for the calls. One call per round normally, plus one per repair. Usage per round is stored in `run.json`.

## Rendering on this machine

- Blender 5.3.1, native Windows ARM64 build. Cycles has no usable GPU compute device here, so the model is instructed to use Cycles on CPU (32 to 96 samples with denoising) or EEVEE.
- The engine id in Blender 5.3 is `BLENDER_EEVEE`; `BLENDER_EEVEE_NEXT` no longer exists.

## Tests

```powershell
python -m unittest discover -s tests
```

Covers code extraction, the static safety validator, key handling and masking, run persistence, usage accounting, SSE parsing, CLI parsing, and the web server routes including path-traversal protection.

## License

[MIT](LICENSE) © 2026 devtechedge
