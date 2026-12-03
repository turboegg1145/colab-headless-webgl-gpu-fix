# colab-headless-webgl-gpu-fix

**Fix silent CPU fallback (`llvmpipe` / `SwiftShader`) when running Headless Chromium / Playwright / Puppeteer / Three.js on Google Colab NVIDIA GPUs.**

在 Google Colab GPU 实例（T4 / L4 / A100）上跑 Headless Chromium / Playwright / Three.js 渲染视频时，99% 的人以为自己用上了 GPU，其实在**白烧 Compute Units 跑 CPU 软渲染**。本仓库记录这个隐蔽大坑的根因、一键修复脚本与校验探针。

---

## The Trap / 踩坑现象

On Google Colab GPU runtimes (tested on Ubuntu 24.04 + NVIDIA Tesla T4, driver `580.82.07`):
- `nvidia-smi` sees the GPU normally (`Tesla T4 15360 MiB`).
- `ffmpeg` sees `h264_nvenc` normally.
- **HOWEVER**, when you launch Headless Chromium / Playwright with `--enable-webgl` / `--use-gl=egl` / `--use-angle=gl-egl`, WebGL **silently falls back to CPU software rendering** (`Mesa llvmpipe` or `Google SwiftShader`)!

### Root Cause / 根本原因

Colab mounts the host NVIDIA graphics libraries at `/usr/lib64-nvidia/`:
- `/usr/lib64-nvidia/libEGL_nvidia.so.0`
- `/usr/lib64-nvidia/libGLX_nvidia.so.0`

**But the container ships WITHOUT:**
1. `/usr/lib64-nvidia` registered in `ldconfig`,
2. `/usr/share/glvnd/egl_vendor.d/10_nvidia.json` (only `50_mesa.json` exists!),
3. `/usr/share/vulkan/icd.d/nvidia_icd.json`.

As a result, `libglvnd` only discovers Mesa (`50_mesa.json`), so Chromium ANGLE picks `llvmpipe` or `SwiftShader` on the 2-core CPU while the Tesla T4 sits at **0% utilization** burning your Colab Compute Units!

---

## Real Benchmark (1080×1920 Three.js Full-Page Render + JPEG Screenshot)

Tested on the exact same Google Colab **Tesla T4** runtime (`1080×1920` Three.js scene with shadows + 450 instanced meshes + DOM HUD):

| Configuration | WebGL `UNMASKED_RENDERER_WEBGL` | Avg Frame Time | FPS (1 worker) |
|---|---|---:|---:|
| Local 2-vCPU (no GPU, SwiftShader) | `SwiftShader Device` | `4162.0 ms` | `0.24 fps` |
| Colab T4 **BEFORE fix** (`--use-angle=vulkan`) | `SwiftShader Device` (CPU!) | `1625.4 ms` | `0.6 fps` |
| Colab T4 **BEFORE fix** (`--use-gl=egl`) | `SwiftShader Device` (CPU!) | `1103.5 ms` | `0.9 fps` |
| Colab T4 **BEFORE fix** (`--use-angle=gl-egl`) | `Mesa llvmpipe` (CPU!) | `405.0 ms` | `2.5 fps` |
| **Colab T4 AFTER fix (`--use-angle=gl-egl`)** | **`ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)`** | **`60.8 ms`** | **`16.4 fps`** |

> Combined with 3 parallel Playwright workers + `ffmpeg -c:v h264_nvenc`, a full 88s 1080p30 animation drops from **~3 hours on CPU** to **~1 minute on T4** (~68× single-worker speedup vs SwiftShader).

---

## One-Click Fix / 一键修复

Run `enable_colab_nvidia_webgl.py` once on your Colab GPU runtime:

```bash
python3 enable_colab_nvidia_webgl.py
```

Or copy-paste the core fix directly into your Colab script/notebook:

```python
import json, os, subprocess

# 1. Register /usr/lib64-nvidia in ldconfig
with open("/etc/ld.so.conf.d/nvidia-colab.conf", "w") as f:
    f.write("/usr/lib64-nvidia\n")
subprocess.run("ldconfig", shell=True, check=True)

# 2. Register NVIDIA EGL vendor ICD (priority 10 beats 50_mesa.json)
os.makedirs("/usr/share/glvnd/egl_vendor.d", exist_ok=True)
with open("/usr/share/glvnd/egl_vendor.d/10_nvidia.json", "w") as f:
    json.dump(
        {"file_format_version": "1.0.0", "ICD": {"library_path": "/usr/lib64-nvidia/libEGL_nvidia.so.0"}},
        f,
        indent=2,
    )

# 3. Register NVIDIA Vulkan ICD
os.makedirs("/usr/share/vulkan/icd.d", exist_ok=True)
with open("/usr/share/vulkan/icd.d/nvidia_icd.json", "w") as f:
    json.dump(
        {
            "file_format_version": "1.0.0",
            "ICD": {"library_path": "/usr/lib64-nvidia/libGLX_nvidia.so.0", "api_version": "1.3.0"},
        },
        f,
        indent=2,
    )
```

### Required Playwright / Chromium Launch Flags

```python
import os
from playwright.sync_api import sync_playwright

os.environ["__EGL_VENDOR_LIBRARY_FILENAMES"] = "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"

CHROME_ARGS = [
    "--no-sandbox",
    "--ignore-gpu-blocklist",
    "--enable-webgl",
    "--use-gl=angle",
    "--use-angle=gl-egl",
    "--enable-gpu-rasterization",
]

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, args=CHROME_ARGS)
    ...
```

> **Note for Colab notebooks / IPython kernels:** `sync_playwright()` raises `Sync API inside the asyncio loop` if called directly inside a Jupyter/IPython cell. Always spawn your Playwright render script as a clean subprocess (`subprocess.Popen([sys.executable, "-u", "render.py"], ...)`), or use `async_playwright()`.

---

## Verify Before Burning CU / 渲染前强制校验

Run `probe_colab_webgl.py` before any batch render job. It inspects `WEBGL_debug_renderer_info` and exits non-zero if Chromium silently fell back to `SwiftShader` or `llvmpipe`:

```bash
python3 probe_colab_webgl.py
```

Expected output:
```text
[OK] Hardware GPU active: ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)
```
