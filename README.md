# colab-headless-webgl-gpu-fix

[English](README.md) | [简体中文](README.zh-CN.md)

Fix silent CPU software fallback (`llvmpipe` / `SwiftShader`) when running Headless Chromium, Playwright, Puppeteer, or Three.js on Google Colab NVIDIA GPU runtimes.

---

## The Problem

On Google Colab GPU runtimes (tested on Ubuntu 24.04 with NVIDIA Tesla T4, driver `580.82.07`):

- `nvidia-smi` detects the GPU normally.
- `ffmpeg` detects `h264_nvenc` normally.
- **However**, Headless Chromium / Playwright launched with `--enable-webgl`, `--use-gl=egl`, or `--use-angle=gl-egl` **silently falls back to CPU software rendering** (`Mesa llvmpipe` or `Google SwiftShader`), burning your Colab Compute Units while the GPU sits idle at 0%.

### Root Cause

Colab mounts the host NVIDIA graphics libraries under `/usr/lib64-nvidia/`:

- `/usr/lib64-nvidia/libEGL_nvidia.so.0`
- `/usr/lib64-nvidia/libGLX_nvidia.so.0`

But the container omits:

1. `/usr/lib64-nvidia` in `ldconfig`,
2. `/usr/share/glvnd/egl_vendor.d/10_nvidia.json` (only `50_mesa.json` is present),
3. `/usr/share/vulkan/icd.d/nvidia_icd.json`.

Because `libglvnd` only sees `50_mesa.json`, Chromium ANGLE initializes Mesa `llvmpipe` or `SwiftShader` on the CPU instead of the attached NVIDIA GPU.

---

## Benchmark (1080×1920 Three.js Render + JPEG Capture)

Measured on the same Google Colab **Tesla T4** runtime (full 1080×1920 Three.js scene with shadows, 450 instanced meshes, and DOM overlays):

| Setup | `UNMASKED_RENDERER_WEBGL` | Avg Frame Time | Throughput (1 worker) |
|---|---|---:|---:|
| Local 2-vCPU (no GPU, SwiftShader) | `SwiftShader Device` | `4162.0 ms` | `0.24 fps` |
| Colab T4 **before fix** (`--use-angle=vulkan`) | `SwiftShader Device` (CPU) | `1625.4 ms` | `0.6 fps` |
| Colab T4 **before fix** (`--use-gl=egl`) | `SwiftShader Device` (CPU) | `1103.5 ms` | `0.9 fps` |
| Colab T4 **before fix** (`--use-angle=gl-egl`) | `Mesa llvmpipe` (CPU) | `405.0 ms` | `2.5 fps` |
| **Colab T4 after fix (`--use-angle=gl-egl`)** | **`ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)`** | **`60.8 ms`** | **`16.4 fps`** |

With 3 parallel Playwright workers and `ffmpeg -c:v h264_nvenc`, rendering two full 88.4s 1080p@30fps videos (5,308 frames total) completed in under 6 minutes using only `0.29` Colab Compute Units (~68× faster per worker than SwiftShader).

---

## Quick Fix

Run the registration script once on your Colab GPU runtime:

```bash
python3 enable_colab_nvidia_webgl.py
```

Or run the snippet directly inside a notebook/script:

```python
import json, os, subprocess

# 1. Register /usr/lib64-nvidia in ldconfig
with open("/etc/ld.so.conf.d/nvidia-colab.conf", "w") as f:
    f.write("/usr/lib64-nvidia\n")
subprocess.run(["ldconfig"], check=True)

# 2. Register NVIDIA EGL ICD (priority 10 overrides 50_mesa.json)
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

### Playwright / Chromium Launch Flags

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

> **Tip for Jupyter / Colab cells:** `sync_playwright()` fails inside an active IPython asyncio loop. Run your rendering script in a clean subprocess (`subprocess.Popen([sys.executable, "-u", "render.py"])`) or use `async_playwright()`.

---

## Verify Before Rendering

Always verify hardware acceleration before starting long batch renders so you never waste Compute Units:

```bash
python3 probe_colab_webgl.py
```

The script exits with code `0` only if `UNMASKED_RENDERER_WEBGL` reports a real NVIDIA GPU, and exits with code `2` if it detects `llvmpipe` or `SwiftShader`.

```text
Vendor:   Google Inc. (NVIDIA Corporation)
Renderer: ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)
[OK] Hardware GPU active: ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)
```

## License

[MIT + NO CLAUDE License (MITNC-1.0)](LICENSE)
