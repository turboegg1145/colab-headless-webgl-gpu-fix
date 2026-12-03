# colab-headless-webgl-gpu-fix

[English](README.md) | [简体中文](README.zh-CN.md)

解决在 Google Colab NVIDIA GPU 运行时中使用 Headless Chromium、Playwright、Puppeteer 或 Three.js 渲染时，静默回退到 CPU 软件渲染（`llvmpipe` / `SwiftShader`）的问题。

---

## 问题现象

在 Google Colab GPU 实例上（实测环境：Ubuntu 24.04 + NVIDIA Tesla T4，驱动 `580.82.07`）：

- `nvidia-smi` 可以正常识别 GPU。
- `ffmpeg` 可以正常调用 `h264_nvenc` 硬件编码。
- **但是**，使用 `--enable-webgl`、`--use-gl=egl` 或 `--use-angle=gl-egl` 启动 Headless Chromium / Playwright 时，WebGL 会**静默回退到 CPU 软件渲染**（`Mesa llvmpipe` 或 `Google SwiftShader`），GPU 利用率为 0%，白白消耗 Colab Compute Units。

### 根本原因

Colab 容器已经把宿主机的 NVIDIA 图形库挂载到了 `/usr/lib64-nvidia/`：

- `/usr/lib64-nvidia/libEGL_nvidia.so.0`
- `/usr/lib64-nvidia/libGLX_nvidia.so.0`

但容器默认缺少三项配置：

1. 未将 `/usr/lib64-nvidia` 加入 `ldconfig` 动态库搜索路径；
2. `/usr/share/glvnd/egl_vendor.d/` 下只有 `50_mesa.json`，缺少 `10_nvidia.json`；
3. `/usr/share/vulkan/icd.d/` 下缺少 `nvidia_icd.json`。

因此 `libglvnd` 只能发现 Mesa（`50_mesa.json`），导致 Chromium ANGLE 直接回退到 CPU 软渲染。

---

## 实测对比（1080×1920 Three.js 整页渲染 + JPEG 截屏）

同一台 Google Colab **Tesla T4** 实例，同一套 Three.js 1080×1920 场景（含阴影、450 个实例化网格与 DOM 叠加层）：

| 配置方案 | WebGL `UNMASKED_RENDERER_WEBGL` | 单帧平均耗时 | 单进程帧率 |
|---|---|---:|---:|
| 本地 2 核 CPU（无 GPU，SwiftShader） | `SwiftShader Device` | `4162.0 ms` | `0.24 fps` |
| Colab T4 **修复前**（`--use-angle=vulkan`） | `SwiftShader Device`（CPU） | `1625.4 ms` | `0.6 fps` |
| Colab T4 **修复前**（`--use-gl=egl`） | `SwiftShader Device`（CPU） | `1103.5 ms` | `0.9 fps` |
| Colab T4 **修复前**（`--use-angle=gl-egl`） | `Mesa llvmpipe`（CPU） | `405.0 ms` | `2.5 fps` |
| **Colab T4 修复后（`--use-angle=gl-egl`）** | **`ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)`** | **`60.8 ms`** | **`16.4 fps`** |

配合 3 路 Playwright 并发渲染与 `ffmpeg -c:v h264_nvenc` 硬件编码，渲染两段完整 88.4 秒 1080p@30fps 视频（共 5,308 帧）总耗时不到 6 分钟，全程仅消耗 `0.29` CU（单进程较 SwiftShader 提速约 68 倍）。

---

## 一键修复

在 Colab GPU 实例上运行一次注册脚本即可：

```bash
python3 enable_colab_nvidia_webgl.py
```

也可以直接把核心代码复制到你的 Notebook 或脚本中执行：

```python
import json, os, subprocess

# 1. 将 /usr/lib64-nvidia 注册到 ldconfig
with open("/etc/ld.so.conf.d/nvidia-colab.conf", "w") as f:
    f.write("/usr/lib64-nvidia\n")
subprocess.run(["ldconfig"], check=True)

# 2. 注册 NVIDIA EGL ICD（优先级 10 高于 50_mesa.json）
os.makedirs("/usr/share/glvnd/egl_vendor.d", exist_ok=True)
with open("/usr/share/glvnd/egl_vendor.d/10_nvidia.json", "w") as f:
    json.dump(
        {"file_format_version": "1.0.0", "ICD": {"library_path": "/usr/lib64-nvidia/libEGL_nvidia.so.0"}},
        f,
        indent=2,
    )

# 3. 注册 NVIDIA Vulkan ICD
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

### Playwright / Chromium 启动参数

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

> **Colab / Jupyter 单元格提示**：IPython 内核自带正在运行的 asyncio 事件循环，直接调用 `sync_playwright()` 会报错。请通过独立子进程运行渲染脚本（`subprocess.Popen([sys.executable, "-u", "render.py"])`），或改用 `async_playwright()`。

---

## 渲染前强制校验（防止白烧 CU）

在批量渲染前运行探针脚本：

```bash
python3 probe_colab_webgl.py
```

只有 `UNMASKED_RENDERER_WEBGL` 明确返回 NVIDIA 硬件 GPU 时才会退出码 `0`；如果检测到回退至 `llvmpipe` 或 `SwiftShader`，会直接以退出码 `2` 终止。

```text
Vendor:   Google Inc. (NVIDIA Corporation)
Renderer: ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)
[OK] Hardware GPU active: ANGLE (NVIDIA Corporation, Tesla T4/PCIe/SSE2, OpenGL ES 3.2)
```

## 开源协议

MIT
