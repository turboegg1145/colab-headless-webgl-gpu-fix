#!/usr/bin/env python3
"""Register missing NVIDIA EGL & Vulkan ICDs on Google Colab GPU runtimes.

Prevents Headless Chromium / Playwright / Puppeteer from silently falling back
to Mesa llvmpipe or SwiftShader CPU software rendering while burning GPU CUs.
"""

import glob
import json
import os
import subprocess
import sys


def find_lib(pattern: str) -> str:
    search_dirs = [
        "/usr/lib64-nvidia",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/local/nvidia/lib64",
    ]
    for d in search_dirs:
        matches = sorted(glob.glob(os.path.join(d, pattern)))
        if matches:
            return matches[0]
    raise FileNotFoundError(f"Could not locate {pattern} in {search_dirs}")


def main() -> None:
    egl_lib = find_lib("libEGL_nvidia.so.0")
    glx_lib = find_lib("libGLX_nvidia.so.0")
    lib_dir = os.path.dirname(egl_lib)

    conf_path = "/etc/ld.so.conf.d/nvidia-colab.conf"
    with open(conf_path, "w", encoding="utf-8") as f:
        f.write(lib_dir + "\n")
    subprocess.run(["ldconfig"], check=True)

    egl_icd_dir = "/usr/share/glvnd/egl_vendor.d"
    os.makedirs(egl_icd_dir, exist_ok=True)
    egl_icd_path = os.path.join(egl_icd_dir, "10_nvidia.json")
    with open(egl_icd_path, "w", encoding="utf-8") as f:
        json.dump(
            {"file_format_version": "1.0.0", "ICD": {"library_path": egl_lib}},
            f,
            indent=2,
        )

    vk_icd_dir = "/usr/share/vulkan/icd.d"
    os.makedirs(vk_icd_dir, exist_ok=True)
    vk_icd_path = os.path.join(vk_icd_dir, "nvidia_icd.json")
    with open(vk_icd_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "file_format_version": "1.0.0",
                "ICD": {"library_path": glx_lib, "api_version": "1.3.0"},
            },
            f,
            indent=2,
        )

    print(f"[OK] Added {lib_dir} to {conf_path} and ran ldconfig")
    print(f"[OK] Wrote NVIDIA EGL ICD    -> {egl_icd_path} ({egl_lib})")
    print(f"[OK] Wrote NVIDIA Vulkan ICD -> {vk_icd_path} ({glx_lib})")
    print("\nLaunch Chromium / Playwright with:")
    print('  export __EGL_VENDOR_LIBRARY_FILENAMES="/usr/share/glvnd/egl_vendor.d/10_nvidia.json"')
    print("  args = ['--no-sandbox', '--ignore-gpu-blocklist', '--enable-webgl', '--use-gl=angle', '--use-angle=gl-egl', '--enable-gpu-rasterization']")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        sys.exit(1)
