#!/usr/bin/env python3
"""Verify that Headless Chromium WebGL is truly running on an NVIDIA GPU (not llvmpipe/SwiftShader)."""

import os
import sys
from playwright.sync_api import sync_playwright

CHROME_ARGS = [
    "--no-sandbox",
    "--ignore-gpu-blocklist",
    "--enable-webgl",
    "--use-gl=angle",
    "--use-angle=gl-egl",
    "--enable-gpu-rasterization",
]


def main() -> None:
    if os.path.exists("/usr/share/glvnd/egl_vendor.d/10_nvidia.json"):
        os.environ["__EGL_VENDOR_LIBRARY_FILENAMES"] = "/usr/share/glvnd/egl_vendor.d/10_nvidia.json"

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=CHROME_ARGS)
        page = browser.new_page(viewport={"width": 640, "height": 360})
        page.set_content("<canvas id='c' width='640' height='360'></canvas>")
        info = page.evaluate(
            """() => {
                const gl = document.getElementById('c').getContext('webgl2') || document.getElementById('c').getContext('webgl');
                if (!gl) return { vendor: 'NONE', renderer: 'NO_WEBGL' };
                const ext = gl.getExtension('WEBGL_debug_renderer_info');
                return {
                    vendor: ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : gl.getParameter(gl.VENDOR),
                    renderer: ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER),
                };
            }"""
        )
        browser.close()

    renderer = str(info.get("renderer", ""))
    print(f"Vendor:   {info.get('vendor')}")
    print(f"Renderer: {renderer}")

    bad = any(k in renderer.lower() for k in ("llvmpipe", "swiftshader", "software", "no_webgl"))
    good = any(k in renderer.upper() for k in ("NVIDIA", "TESLA", "RTX", "A100", "L4", "H100", "T4"))
    if good and not bad:
        print(f"[OK] Hardware GPU active: {renderer}")
        sys.exit(0)
    else:
        print(f"[FAIL] CPU software fallback detected ({renderer}). Run enable_colab_nvidia_webgl.py first!", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
