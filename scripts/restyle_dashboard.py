#!/usr/bin/env python3
"""
scripts/restyle_dashboard.py - Restyle the /dashboard web UI and generate crisp
PNG images (padded via ancillary tEXt chunk to exact original byte sizes) using
Python standard library only (struct + zlib).

Usage:
    python3 scripts/restyle_dashboard.py           # Back up originals & apply restyled UI
    python3 scripts/restyle_dashboard.py --restore # Restore original files from backup
"""

import argparse
import math
import os
import shutil
import struct
import zlib
from typing import Dict, List, Tuple

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT_DIR, "src", "server", "data")
BACKUP_DIR = os.path.join(ROOT_DIR, "backup_dashboard_original")

ORIGINAL_IMAGE_SIZES: Dict[str, int] = {
    "static/images/logo.png": 20480,
    "static/images/icons/hospital.png": 14336,
    "static/images/icons/stethoscope.png": 12288,
    "static/images/icons/pulse.png": 6144,
    "static/images/icons/ecg.png": 8192,
    "static/images/doctors/dr1.jpg": 46080,
    "static/images/doctors/dr2.jpg": 59392,
    "static/images/doctors/dr3.jpg": 73728,
    "static/images/doctors/dr4.jpg": 36864,
    "static/images/doctors/dr5.jpg": 65536,
    "static/images/doctors/dr6.jpg": 51200,
}

TEXT_FILES: List[str] = [
    "dashboard.html",
    "static/css/style.css",
    "static/css/dashboard.css",
    "static/js/app.js",
    "static/js/telemed.js",
]

ALL_MANAGED_FILES: List[str] = TEXT_FILES + list(ORIGINAL_IMAGE_SIZES.keys())


# ---------------------------------------------------------------------------
# Pure-stdlib PNG encoder & anti-aliased 2D rasterizer
# ---------------------------------------------------------------------------

def _png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def encode_exact_png(width: int, height: int, rgba: bytearray, target_size: int) -> bytes:
    """Encodes an RGBA pixel buffer as a valid PNG padded to exact target_size bytes."""
    stride = width * 4
    raw_scanlines = bytearray()
    for y in range(height):
        raw_scanlines.append(0)  # Filter type 0 (None)
        start = y * stride
        raw_scanlines.extend(rgba[start : start + stride])

    compressed = zlib.compress(bytes(raw_scanlines), level=9)
    ihdr = _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
    idat = _png_chunk(b"IDAT", compressed)
    iend = _png_chunk(b"IEND", b"")

    base_len = 8 + len(ihdr) + len(idat) + len(iend)
    if base_len > target_size:
        raise ValueError(
            f"Compressed PNG ({base_len} B) exceeds target size ({target_size} B); reduce canvas or detail."
        )

    pad_chunk = b""
    diff = target_size - base_len
    if diff > 0:
        # tEXt chunk overhead is 12 bytes + 4-byte keyword "Pad\x00" = 16 bytes min
        if diff < 16:
            raise ValueError(f"Padding gap ({diff} B) too small for ancillary tEXt chunk.")
        pad_data = b"Pad\x00" + (b"\x00" * (diff - 16))
        pad_chunk = _png_chunk(b"tEXt", pad_data)

    out = b"\x89PNG\r\n\x1a\n" + ihdr + idat + pad_chunk + iend
    if len(out) != target_size:
        raise AssertionError(f"Expected {target_size} bytes, got {len(out)}")
    return out


class Canvas:
    """Minimal anti-aliased RGBA drawing surface."""

    def __init__(self, width: int, height: int, bg: Tuple[int, int, int, int] = (255, 255, 255, 0)):
        self.w = width
        self.h = height
        self.buf = bytearray(bytes(bg) * (width * height))

    def blend_pixel(self, x: int, y: int, color: Tuple[int, int, int], alpha: float):
        if x < 0 or y < 0 or x >= self.w or y >= self.h or alpha <= 0.0:
            return
        a = min(1.0, max(0.0, alpha))
        idx = (y * self.w + x) * 4
        inv = 1.0 - a
        self.buf[idx] = int(self.buf[idx] * inv + color[0] * a)
        self.buf[idx + 1] = int(self.buf[idx + 1] * inv + color[1] * a)
        self.buf[idx + 2] = int(self.buf[idx + 2] * inv + color[2] * a)
        self.buf[idx + 3] = min(255, int(self.buf[idx + 3] * inv + 255 * a))

    def fill_circle(self, cx: float, cy: float, r: float, color: Tuple[int, int, int], alpha: float = 1.0):
        x0 = max(0, int(math.floor(cx - r - 2)))
        x1 = min(self.w - 1, int(math.ceil(cx + r + 2)))
        y0 = max(0, int(math.floor(cy - r - 2)))
        y1 = min(self.h - 1, int(math.ceil(cy + r + 2)))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = math.hypot(x + 0.5 - cx, y + 0.5 - cy) - r
                cov = max(0.0, min(1.0, 0.5 - d))
                if cov > 0.0:
                    self.blend_pixel(x, y, color, cov * alpha)

    def stroke_circle(self, cx: float, cy: float, r: float, stroke: float, color: Tuple[int, int, int], alpha: float = 1.0):
        half = stroke / 2.0
        x0 = max(0, int(math.floor(cx - r - half - 2)))
        x1 = min(self.w - 1, int(math.ceil(cx + r + half + 2)))
        y0 = max(0, int(math.floor(cy - r - half - 2)))
        y1 = min(self.h - 1, int(math.ceil(cy + r + half + 2)))
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = abs(math.hypot(x + 0.5 - cx, y + 0.5 - cy) - r) - half
                cov = max(0.0, min(1.0, 0.5 - d))
                if cov > 0.0:
                    self.blend_pixel(x, y, color, cov * alpha)

    def fill_rounded_rect(self, x0: float, y0: float, x1: float, y1: float, radius: float, color: Tuple[int, int, int], alpha: float = 1.0):
        bx0 = max(0, int(math.floor(x0 - 2)))
        bx1 = min(self.w - 1, int(math.ceil(x1 + 2)))
        by0 = max(0, int(math.floor(y0 - 2)))
        by1 = min(self.h - 1, int(math.ceil(y1 + 2)))
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        hx = (x1 - x0) / 2.0 - radius
        hy = (y1 - y0) / 2.0 - radius
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                dx = max(abs(x + 0.5 - cx) - hx, 0.0)
                dy = max(abs(y + 0.5 - cy) - hy, 0.0)
                d = math.hypot(dx, dy) - radius
                cov = max(0.0, min(1.0, 0.5 - d))
                if cov > 0.0:
                    self.blend_pixel(x, y, color, cov * alpha)

    def stroke_rounded_rect(self, x0: float, y0: float, x1: float, y1: float, radius: float, stroke: float, color: Tuple[int, int, int], alpha: float = 1.0):
        half = stroke / 2.0
        bx0 = max(0, int(math.floor(x0 - half - 2)))
        bx1 = min(self.w - 1, int(math.ceil(x1 + half + 2)))
        by0 = max(0, int(math.floor(y0 - half - 2)))
        by1 = min(self.h - 1, int(math.ceil(y1 + half + 2)))
        cx = (x0 + x1) / 2.0
        cy = (y0 + y1) / 2.0
        hx = (x1 - x0) / 2.0 - radius
        hy = (y1 - y0) / 2.0 - radius
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                dx = max(abs(x + 0.5 - cx) - hx, 0.0)
                dy = max(abs(y + 0.5 - cy) - hy, 0.0)
                sd = math.hypot(dx, dy) - radius
                d = abs(sd) - half
                cov = max(0.0, min(1.0, 0.5 - d))
                if cov > 0.0:
                    self.blend_pixel(x, y, color, cov * alpha)

    def draw_line(self, x0: float, y0: float, x1: float, y1: float, thickness: float, color: Tuple[int, int, int], alpha: float = 1.0):
        half = thickness / 2.0
        bx0 = max(0, int(math.floor(min(x0, x1) - half - 2)))
        bx1 = min(self.w - 1, int(math.ceil(max(x0, x1) + half + 2)))
        by0 = max(0, int(math.floor(min(y0, y1) - half - 2)))
        by1 = min(self.h - 1, int(math.ceil(max(y0, y1) + half + 2)))
        vx = x1 - x0
        vy = y1 - y0
        vlen2 = vx * vx + vy * vy
        for y in range(by0, by1 + 1):
            for x in range(bx0, bx1 + 1):
                px = x + 0.5 - x0
                py = y + 0.5 - y0
                t = max(0.0, min(1.0, (px * vx + py * vy) / vlen2)) if vlen2 > 0 else 0.0
                dist = math.hypot(px - t * vx, py - t * vy) - half
                cov = max(0.0, min(1.0, 0.5 - dist))
                if cov > 0.0:
                    self.blend_pixel(x, y, color, cov * alpha)


def make_logo_png(target_size: int) -> bytes:
    """Medical cross badge in navy-to-teal gradient."""
    w = h = 128
    c = Canvas(w, h, (255, 255, 255, 0))
    # Rounded square gradient backdrop
    for y in range(4, 124):
        for x in range(4, 124):
            t = (x + y) / 256.0
            col = (
                int(11 * (1 - t) + 13 * t),
                int(37 * (1 - t) + 148 * t),
                int(69 * (1 - t) + 136 * t),
            )
            # Rounded corner distance check
            cx, cy, hx, hy, rad = 64.0, 64.0, 42.0, 42.0, 18.0
            dx = max(abs(x + 0.5 - cx) - hx, 0.0)
            dy = max(abs(y + 0.5 - cy) - hy, 0.0)
            cov = max(0.0, min(1.0, 0.5 - (math.hypot(dx, dy) - rad)))
            if cov > 0.0:
                c.blend_pixel(x, y, col, cov)

    c.stroke_rounded_rect(12, 12, 116, 116, 14, 2.0, (230, 246, 244), 0.35)
    # Crisp white medical cross
    c.fill_rounded_rect(54, 30, 74, 98, 4, (255, 255, 255))
    c.fill_rounded_rect(30, 54, 98, 74, 4, (255, 255, 255))
    return encode_exact_png(w, h, c.buf, target_size)


def make_icon_png(kind: str, target_size: int) -> bytes:
    """Simple line-style clinical icons on a light-teal rounded badge."""
    w = h = 96
    teal = (13, 148, 136)
    navy = (11, 37, 69)
    bg_badge = (230, 246, 244)

    c = Canvas(w, h, (255, 255, 255, 0))
    c.fill_rounded_rect(4, 4, 92, 92, 20, bg_badge)
    c.stroke_rounded_rect(4, 4, 92, 92, 20, 1.5, (186, 230, 224))

    if kind == "hospital":
        # Building outline + roof + cross + door
        c.stroke_rounded_rect(22, 26, 74, 74, 4, 3.2, navy)
        c.fill_rounded_rect(38, 18, 58, 30, 3, bg_badge)
        c.stroke_rounded_rect(38, 18, 58, 30, 3, 2.8, teal)
        # Small cross on upper facade
        c.draw_line(48, 33, 48, 45, 3.2, teal)
        c.draw_line(42, 39, 54, 39, 3.2, teal)
        # Doorway
        c.stroke_rounded_rect(41, 56, 55, 74, 2, 2.8, navy)
        # Side windows
        c.draw_line(29, 44, 34, 44, 3.0, teal)
        c.draw_line(62, 44, 67, 44, 3.0, teal)
        c.draw_line(29, 54, 34, 54, 3.0, teal)
        c.draw_line(62, 54, 67, 54, 3.0, teal)

    elif kind == "stethoscope":
        # Earpieces + U-tube + stem + chestpiece
        c.draw_line(30, 22, 30, 40, 3.4, navy)
        c.draw_line(54, 22, 54, 40, 3.4, navy)
        c.fill_circle(30, 22, 3.2, teal)
        c.fill_circle(54, 22, 3.2, teal)
        # U curve bottom (approximated cleanly with segments)
        pts = []
        for deg in range(0, 181, 15):
            rad = math.radians(deg)
            pts.append((42 + 12 * math.cos(rad), 40 + 14 * math.sin(rad)))
        for i in range(len(pts) - 1):
            c.draw_line(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], 3.4, navy)
        # Tube down and over to chestpiece
        c.draw_line(42, 54, 42, 66, 3.4, navy)
        c.draw_line(42, 66, 66, 66, 3.4, navy)
        c.draw_line(66, 66, 66, 50, 3.4, navy)
        c.stroke_circle(66, 44, 7.5, 3.2, teal)
        c.fill_circle(66, 44, 2.5, teal)

    elif kind == "pulse":
        # Heart/pulse ring + clean waveform
        c.stroke_circle(48, 48, 30, 3.0, navy)
        c.draw_line(22, 50, 34, 50, 3.4, teal)
        c.draw_line(34, 50, 41, 33, 3.4, teal)
        c.draw_line(41, 33, 49, 64, 3.4, teal)
        c.draw_line(49, 64, 56, 41, 3.4, teal)
        c.draw_line(56, 41, 61, 50, 3.4, teal)
        c.draw_line(61, 50, 74, 50, 3.4, teal)

    elif kind == "ecg":
        # Diagnostic monitor frame + waveform + status dot
        c.stroke_rounded_rect(18, 22, 78, 66, 6, 3.2, navy)
        c.draw_line(38, 74, 58, 74, 3.2, navy)
        c.draw_line(48, 66, 48, 74, 3.2, navy)
        c.draw_line(24, 47, 34, 47, 3.0, teal)
        c.draw_line(34, 47, 40, 31, 3.0, teal)
        c.draw_line(40, 31, 47, 58, 3.0, teal)
        c.draw_line(47, 58, 53, 39, 3.0, teal)
        c.draw_line(53, 39, 58, 47, 3.0, teal)
        c.draw_line(58, 47, 72, 47, 3.0, teal)
        c.fill_circle(69, 31, 3.0, teal)

    return encode_exact_png(w, h, c.buf, target_size)


DOCTOR_SPECS = {
    "dr1.jpg": {
        "bg1": (224, 242, 241), "bg2": (204, 235, 232),
        "skin": (241, 198, 172), "hair": (38, 34, 42), "coat": (255, 255, 255),
        "scrub": (13, 148, 136), "hair_style": "bob",
    },
    "dr2.jpg": {
        "bg1": (226, 236, 248), "bg2": (208, 225, 242),
        "skin": (229, 179, 148), "hair": (72, 52, 40), "coat": (255, 255, 255),
        "scrub": (11, 37, 69), "hair_style": "short",
    },
    "dr3.jpg": {
        "bg1": (232, 245, 243), "bg2": (212, 236, 234),
        "skin": (245, 206, 184), "hair": (108, 68, 46), "coat": (255, 255, 255),
        "scrub": (15, 118, 110), "hair_style": "long",
    },
    "dr4.jpg": {
        "bg1": (228, 240, 247), "bg2": (210, 228, 240),
        "skin": (198, 146, 112), "hair": (32, 30, 34), "coat": (255, 255, 255),
        "scrub": (13, 148, 136), "hair_style": "short",
    },
    "dr5.jpg": {
        "bg1": (225, 244, 240), "bg2": (206, 234, 229),
        "skin": (206, 152, 118), "hair": (28, 26, 32), "coat": (255, 255, 255),
        "scrub": (11, 37, 69), "hair_style": "bun",
    },
    "dr6.jpg": {
        "bg1": (230, 239, 248), "bg2": (213, 227, 242),
        "skin": (236, 192, 162), "hair": (44, 42, 48), "coat": (255, 255, 255),
        "scrub": (13, 148, 136), "hair_style": "parted",
    },
}


def make_doctor_avatar_png(filename: str, target_size: int) -> bytes:
    """Clean clinical vector-style avatar illustration encoded as PNG."""
    spec = DOCTOR_SPECS[filename]
    w = h = 192
    c = Canvas(w, h, (*spec["bg1"], 255))

    # Subtle vertical clinical background gradient
    for y in range(h):
        t = y / (h - 1)
        r = int(spec["bg1"][0] * (1 - t) + spec["bg2"][0] * t)
        g = int(spec["bg1"][1] * (1 - t) + spec["bg2"][1] * t)
        b = int(spec["bg1"][2] * (1 - t) + spec["bg2"][2] * t)
        for x in range(w):
            idx = (y * w + x) * 4
            c.buf[idx : idx + 4] = bytes((r, g, b, 255))

    # Soft decorative halo circle behind bust
    c.fill_circle(96, 96, 70, (255, 255, 255), 0.55)

    # Back hair layer for longer styles
    hs = spec["hair_style"]
    if hs in ("bob", "long"):
        bottom_y = 148 if hs == "long" else 124
        c.fill_rounded_rect(60, 54, 132, bottom_y, 32, spec["hair"])
    elif hs == "bun":
        c.fill_circle(96, 42, 16, spec["hair"])

    # Shoulders / white lab coat + scrub V-neck
    c.fill_rounded_rect(38, 126, 154, 212, 42, spec["coat"])
    c.stroke_rounded_rect(38, 126, 154, 212, 42, 2.0, (203, 213, 225))
    # Scrub V-neck triangle
    for y in range(126, 162):
        half_w = max(0.0, 22.0 * (1.0 - (y - 126) / 36.0))
        c.draw_line(96 - half_w, y, 96 + half_w, y, 2.0, spec["scrub"])

    # Neck
    c.fill_rounded_rect(84, 108, 108, 134, 8, spec["skin"])

    # Head
    c.fill_circle(96, 82, 31, spec["skin"])

    # Hair cap
    if hs in ("short", "parted"):
        c.fill_circle(96, 66, 30, spec["hair"])
        # Re-carve forehead/face lower half cleanly
        c.fill_circle(96, 84, 29, spec["skin"])
        if hs == "parted":
            c.fill_rounded_rect(68, 52, 120, 68, 12, spec["hair"])
        else:
            c.fill_rounded_rect(67, 50, 125, 67, 14, spec["hair"])
    else:
        c.fill_circle(96, 64, 30, spec["hair"])
        c.fill_circle(96, 84, 29, spec["skin"])
        c.fill_rounded_rect(68, 52, 124, 65, 10, spec["hair"])

    # Eyes & friendly smile
    navy = (15, 23, 42)
    c.fill_circle(85, 83, 2.8, navy)
    c.fill_circle(107, 83, 2.8, navy)
    # Subtle smile arc
    for deg in range(25, 156, 15):
        a1 = math.radians(deg)
        a2 = math.radians(deg + 15)
        c.draw_line(
            96 + 9 * math.cos(a1), 93 + 6 * math.sin(a1),
            96 + 9 * math.cos(a2), 93 + 6 * math.sin(a2),
            2.2, (165, 92, 82),
        )

    # Stethoscope collar over white coat
    c.draw_line(72, 130, 72, 166, 3.2, (11, 37, 69))
    c.draw_line(120, 130, 120, 162, 3.2, (11, 37, 69))
    c.fill_circle(120, 165, 5.5, (13, 148, 136))
    c.fill_circle(120, 165, 2.5, (255, 255, 255))

    return encode_exact_png(w, h, c.buf, target_size)


# ---------------------------------------------------------------------------
# Restyled HTML, CSS, and Vanilla JS
# ---------------------------------------------------------------------------

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Hospital Telemedicine Portal — Rural Telemedicine Portal</title>
    <link rel="stylesheet" href="/static/css/style.css">
    <link rel="stylesheet" href="/static/css/dashboard.css">
</head>
<body>
    <header class="topbar">
        <div class="container topbar-inner">
            <a href="#top" class="brand">
                <img src="/static/images/logo.png" alt="Hospital Telemedicine Portal logo" class="logo">
                <div class="brand-text">
                    <span class="brand-title">Hospital Telemedicine Portal</span>
                    <span class="brand-sub">Rural Clinic Network &middot; Rural Telemedicine Portal</span>
                </div>
            </a>
            <nav class="main-nav" aria-label="Primary navigation">
                <a href="#services" class="nav-link">Services</a>
                <a href="#specialists" class="nav-link">Specialists</a>
                <a href="#updates" class="nav-link">Clinic Info</a>
                <a href="#guides" class="nav-link">Guides</a>
                <a href="#booking" class="nav-link nav-cta">Book &amp; Report</a>
            </nav>
        </div>
    </header>

    <main id="top">
        <section class="hero">
            <div class="container hero-inner">
                <span class="eyebrow">Rural Clinic Network &middot; Subnet A Edge Cache</span>
                <h1>Specialist care, even on a slow connection.</h1>
                <p class="hero-lead">
                    Connect rural patients with hospital specialists over low-bandwidth links using
                    persistent HTTP/1.1 connections and clinic-edge caching.
                </p>
                <div class="hero-actions">
                    <a href="#booking" class="btn btn-primary">Book an appointment</a>
                    <a href="#report-panel" class="btn btn-outline-light">View my report</a>
                </div>
                <div class="synthetic-notice" role="note">
                    <strong>Demo environment:</strong> all patient data is synthetic and intended strictly for CS3001 network evaluation.
                </div>
            </div>
        </section>

        <section id="services" class="section">
            <div class="container">
                <div class="section-head">
                    <h2>Clinic services</h2>
                    <p>Essential outpatient triage and diagnostics supported across the regional telemedicine link.</p>
                </div>
                <div class="grid grid-4">
                    <article class="card service-card">
                        <img src="/static/images/icons/hospital.png" alt="Clinic triage service icon" class="service-icon">
                        <h3>Remote Triage Desk</h3>
                        <p>Live slot coordination between rural clinics and central hospital departments.</p>
                    </article>
                    <article class="card service-card">
                        <img src="/static/images/icons/stethoscope.png" alt="Specialist consult icon" class="service-icon">
                        <h3>Specialist Consults</h3>
                        <p>Cardiology, internal medicine, neurology, and pediatric follow-up visits.</p>
                    </article>
                    <article class="card service-card">
                        <img src="/static/images/icons/pulse.png" alt="Vital signs monitoring icon" class="service-icon">
                        <h3>Vitals &amp; Hypertension</h3>
                        <p>Structured blood pressure, heart rate, and SpO2 review from clinic stations.</p>
                    </article>
                    <article class="card service-card">
                        <img src="/static/images/icons/ecg.png" alt="Diagnostic review icon" class="service-icon">
                        <h3>Diagnostic Review</h3>
                        <p>Cached clinical protocols paired with fresh uncached patient report lookups.</p>
                    </article>
                </div>
            </div>
        </section>

        <section id="specialists" class="section section-alt">
            <div class="container">
                <div class="section-head">
                    <h2>Our specialists</h2>
                    <p>Select a hospital consultant below to pre-fill your clinic appointment request.</p>
                </div>
                <div class="grid grid-3">
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr1.jpg" alt="Portrait illustration of Dr. Sarah Chen" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. Sarah Chen</h3>
                            <p class="doctor-specialty">Cardiology Specialist</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr1">09:00 AM &middot; Consult-1</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr1" data-slot="09:00 AM">Book</button>
                        </div>
                    </article>
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr2.jpg" alt="Portrait illustration of Dr. Marcus Vance" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. Marcus Vance</h3>
                            <p class="doctor-specialty">Internal Medicine</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr2">10:30 AM &middot; Cardio-A</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr2" data-slot="10:30 AM">Book</button>
                        </div>
                    </article>
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr3.jpg" alt="Portrait illustration of Dr. Elena Rostova" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. Elena Rostova</h3>
                            <p class="doctor-specialty">Neurology Consultant</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr3">11:30 AM &middot; Neuro-1</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr3" data-slot="11:30 AM">Book</button>
                        </div>
                    </article>
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr4.jpg" alt="Portrait illustration of Dr. Tariq Al-Mansoor" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. Tariq Al-Mansoor</h3>
                            <p class="doctor-specialty">Emergency Tele-Triage</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr4">01:00 PM &middot; Triage-B</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr4" data-slot="01:00 PM">Book</button>
                        </div>
                    </article>
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr5.jpg" alt="Portrait illustration of Dr. Priya Patel" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. Priya Patel</h3>
                            <p class="doctor-specialty">Pediatric Care</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr5">02:00 PM &middot; Pediatrics-2</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr5" data-slot="02:00 PM">Book</button>
                        </div>
                    </article>
                    <article class="card doctor-card">
                        <img src="/static/images/doctors/dr6.jpg" alt="Portrait illustration of Dr. David Kim" class="doctor-avatar">
                        <div class="doctor-body">
                            <h3>Dr. David Kim</h3>
                            <p class="doctor-specialty">Radiology &amp; Diagnostics</p>
                            <p class="doctor-slot">Next slot: <span data-slot-for="dr6">03:30 PM &middot; Imaging-1</span></p>
                            <button type="button" class="btn btn-secondary book-btn" data-doctor-id="dr6" data-slot="03:30 PM">Book</button>
                        </div>
                    </article>
                </div>
            </div>
        </section>

        <section id="updates" class="section">
            <div class="container">
                <div class="section-head">
                    <h2>Clinic updates &amp; network status</h2>
                    <p>Live clinic announcements and local station routing parameters.</p>
                </div>
                <div class="grid grid-2">
                    <article class="card info-card">
                        <div class="card-header-row">
                            <h3>Announcements</h3>
                            <span id="announcements-cache-badge" class="badge badge-teal">max-age=30</span>
                        </div>
                        <ul id="announcements-list" class="announcements-list">
                            <li>Loading clinic announcements...</li>
                        </ul>
                    </article>
                    <article class="card info-card">
                        <div class="card-header-row">
                            <h3>Clinic information</h3>
                            <span id="clinic-cache-badge" class="badge badge-teal">max-age=30</span>
                        </div>
                        <dl id="clinic-info-list" class="clinic-dl">
                            <dt>Clinic</dt><dd>Loading...</dd>
                            <dt>Region</dt><dd>Loading...</dd>
                            <dt>Link Tier</dt><dd>Loading...</dd>
                            <dt>Network Path</dt><dd>Loading...</dd>
                        </dl>
                    </article>
                </div>
            </div>
        </section>

        <section id="guides" class="section section-alt">
            <div class="container">
                <div class="section-head">
                    <h2>Patient health guides</h2>
                    <p>Downloadable protocols cached locally at the clinic proxy for rapid access.</p>
                </div>
                <div class="grid grid-2">
                    <article class="card guide-card">
                        <div class="card-header-row">
                            <h3>Emergency Tele-Consult Protocol</h3>
                            <span class="badge badge-navy">PDF</span>
                        </div>
                        <p>Standard escalation workflow for rural clinic nurses during acute consults (340 KB).</p>
                        <a href="/static/docs/protocol.pdf" class="btn btn-secondary">Open protocol PDF</a>
                    </article>
                    <article class="card guide-card">
                        <div class="card-header-row">
                            <h3>Clinical Guidelines 2026</h3>
                            <span class="badge badge-navy">PDF</span>
                        </div>
                        <p>Updated hypertension, cardiology, and remote vitals triage handbook (460 KB).</p>
                        <a href="/static/docs/clinical_guidelines.pdf" class="btn btn-secondary">Open guidelines PDF</a>
                    </article>
                </div>
            </div>
        </section>

        <section id="booking" class="section">
            <div class="container">
                <div class="section-head">
                    <h2>Book an appointment &amp; view private report</h2>
                    <p>Observe live HTTP/1.1 caching behavior: <code>POST /appointment</code> bypasses cache, and private medical records are never stored.</p>
                </div>
                <div class="grid grid-2">
                    <article class="card panel-card">
                        <div class="card-header-row">
                            <h3>Book an appointment</h3>
                            <span class="badge badge-teal">POST /appointment</span>
                        </div>
                        <form id="booking-form" class="portal-form">
                            <div class="form-field">
                                <label for="patient-id-input">Patient ID (synthetic)</label>
                                <input id="patient-id-input" name="patient_id" type="text" value="123" required>
                            </div>
                            <div class="form-field">
                                <label for="doctor-select">Specialist</label>
                                <select id="doctor-select" name="doctor_id">
                                    <option value="dr1">Dr. Sarah Chen — Cardiology Specialist</option>
                                    <option value="dr2">Dr. Marcus Vance — Internal Medicine</option>
                                    <option value="dr3">Dr. Elena Rostova — Neurology Consultant</option>
                                    <option value="dr4">Dr. Tariq Al-Mansoor — Emergency Tele-Triage</option>
                                    <option value="dr5">Dr. Priya Patel — Pediatric Care</option>
                                    <option value="dr6">Dr. David Kim — Radiology &amp; Diagnostics</option>
                                </select>
                            </div>
                            <div class="form-field">
                                <label for="slot-select">Preferred time slot</label>
                                <select id="slot-select" name="slot">
                                    <option value="09:00 AM">09:00 AM (Consult-1)</option>
                                    <option value="10:30 AM">10:30 AM (Cardio-A)</option>
                                    <option value="11:30 AM">11:30 AM (Neuro-1)</option>
                                    <option value="01:00 PM">01:00 PM (Triage-B)</option>
                                    <option value="02:00 PM">02:00 PM (Pediatrics-2)</option>
                                    <option value="03:30 PM">03:30 PM (Imaging-1)</option>
                                </select>
                            </div>
                            <button type="submit" id="confirm-booking-btn" class="btn btn-primary btn-full">Confirm booking</button>
                        </form>
                        <div id="booking-result" class="result-box" aria-live="polite">
                            Submit the form to receive a confirmation ID and inspect the <code>X-Cache</code> response header.
                        </div>
                    </article>

                    <article id="report-panel" class="card panel-card">
                        <div class="card-header-row">
                            <h3>My medical report</h3>
                            <span class="badge badge-private">PRIVATE</span>
                        </div>
                        <div class="amber-note" role="note">
                            Demo environment: all patient data is synthetic. Served with <code>Cache-Control: private, no-store</code> so the clinic proxy returns <code>PRIVATE-NOBYPASS</code> and never caches records.
                        </div>
                        <p class="panel-desc">
                            Fetch synthetic patient record <code>#123</code> directly from the hospital origin server.
                        </p>
                        <button type="button" id="view-report-btn" class="btn btn-primary btn-full">View my report</button>
                        <div id="report-result" class="result-box" aria-live="polite">
                            Click <strong>View my report</strong> to load patient vitals and verify <code>Cache-Control</code> and <code>X-Cache</code> headers.
                        </div>
                    </article>
                </div>
            </div>
        </section>
    </main>

    <footer class="site-footer">
        <div class="container footer-inner">
            <p>CS3001 Computer Networks, Project 20 - HTTP/1.1 server and caching proxy built from raw sockets</p>
        </div>
    </footer>

    <script>
        window.TELEMED_FEEDS = [
            "/api/slots.json",
            "/api/clinic.json",
            "/api/announcements.json"
        ];
    </script>
    <script src="/static/js/app.js"></script>
    <script src="/static/js/telemed.js"></script>
</body>
</html>
"""

STYLE_CSS = """/* Global Design Tokens & Base Typography (CS3001 Project 20) */
:root {
    --navy: #0b2545;
    --navy-light: #133863;
    --teal: #0d9488;
    --teal-dark: #0f766e;
    --teal-light: #e6f6f4;
    --bg: #f4f8fb;
    --surface: #ffffff;
    --text: #1f2937;
    --muted: #5b6b7a;
    --border: #e2e8f0;
    --amber-bg: #fffbeb;
    --amber-border: #fcd34d;
    --amber-text: #92400e;
    --danger-bg: #fef2f2;
    --danger-border: #fecaca;
    --danger-text: #991b1b;

    --space-1: 8px;
    --space-2: 16px;
    --space-3: 24px;
    --space-4: 32px;
    --space-5: 48px;
    --space-6: 68px;

    --radius-sm: 8px;
    --radius-card: 14px;
    --shadow-card: 0 4px 18px rgba(11, 37, 69, 0.06);
    --shadow-hover: 0 10px 26px rgba(11, 37, 69, 0.11);
    --font-sans: "Segoe UI", Inter, system-ui, Roboto, Arial, sans-serif;
}

*, *::before, *::after {
    box-sizing: border-box;
}

html {
    scroll-behavior: smooth;
    font-size: 16px;
}

body {
    margin: 0;
    font-family: var(--font-sans);
    font-size: 16px;
    line-height: 1.6;
    color: var(--text);
    background-color: var(--bg);
    -webkit-font-smoothing: antialiased;
}

h1, h2, h3 {
    margin: 0 0 var(--space-1);
    color: var(--navy);
    line-height: 1.25;
    font-weight: 700;
}

h1 { font-size: 44px; letter-spacing: -0.02em; }
h2 { font-size: 30px; letter-spacing: -0.01em; }
h3 { font-size: 18px; }

p {
    margin: 0 0 var(--space-2);
}

a {
    color: var(--teal-dark);
}

code {
    font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    font-size: 0.9em;
    background: var(--teal-light);
    color: var(--navy);
    padding: 2px 6px;
    border-radius: 5px;
}

:focus-visible {
    outline: 3px solid var(--teal);
    outline-offset: 2px;
}

.container {
    width: 100%;
    max-width: 1120px;
    margin: 0 auto;
    padding: 0 var(--space-3);
}
"""

DASHBOARD_CSS = """/* Portal Layout & Components */
.topbar {
    position: sticky;
    top: 0;
    z-index: 50;
    background: rgba(255, 255, 255, 0.96);
    border-bottom: 1px solid var(--border);
    backdrop-filter: blur(8px);
}

.topbar-inner {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
    min-height: 72px;
    padding-top: var(--space-1);
    padding-bottom: var(--space-1);
}

.brand {
    display: flex;
    align-items: center;
    gap: 12px;
    text-decoration: none;
    color: var(--navy);
}

.logo {
    width: 44px;
    height: 44px;
    display: block;
    flex-shrink: 0;
}

.brand-text {
    display: flex;
    flex-direction: column;
}

.brand-title {
    font-size: 17px;
    font-weight: 700;
    color: var(--navy);
    line-height: 1.2;
}

.brand-sub {
    font-size: 13px;
    color: var(--muted);
}

.main-nav {
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: var(--space-1);
}

.nav-link {
    text-decoration: none;
    color: var(--text);
    font-size: 14px;
    font-weight: 600;
    padding: 8px 12px;
    border-radius: var(--radius-sm);
    transition: background-color 0.15s ease, color 0.15s ease;
}

.nav-link:hover {
    background: var(--teal-light);
    color: var(--teal-dark);
}

.nav-cta {
    background: var(--teal);
    color: #ffffff;
}

.nav-cta:hover {
    background: var(--teal-dark);
    color: #ffffff;
}

/* Hero */
.hero {
    background: linear-gradient(135deg, var(--navy) 0%, #0d4b6e 55%, var(--teal) 100%);
    color: #ffffff;
    padding: var(--space-6) 0 var(--space-5);
}

.hero-inner {
    max-width: 820px;
    margin: 0 auto;
    text-align: left;
}

.eyebrow {
    display: inline-block;
    font-size: 13px;
    font-weight: 600;
    letter-spacing: 0.04em;
    text-transform: uppercase;
    background: rgba(255, 255, 255, 0.14);
    color: #e6f6f4;
    padding: 4px 12px;
    border-radius: 999px;
    margin-bottom: var(--space-2);
}

.hero h1 {
    color: #ffffff;
    margin-bottom: var(--space-2);
}

.hero-lead {
    font-size: 18px;
    color: #e2eef7;
    max-width: 660px;
    margin-bottom: var(--space-3);
}

.hero-actions {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-bottom: var(--space-3);
}

.synthetic-notice {
    background: var(--amber-bg);
    border: 1px solid var(--amber-border);
    color: var(--amber-text);
    padding: 12px 16px;
    border-radius: var(--radius-sm);
    font-size: 14px;
    max-width: 660px;
}

/* Sections & Grids */
.section {
    padding: var(--space-5) 0;
}

.section-alt {
    background: #edf3f8;
    border-top: 1px solid var(--border);
    border-bottom: 1px solid var(--border);
}

.section-head {
    margin-bottom: var(--space-4);
}

.section-head p {
    color: var(--muted);
    margin: 0;
}

.grid {
    display: grid;
    gap: var(--space-3);
}

.grid-4 { grid-template-columns: repeat(4, minmax(0, 1fr)); }
.grid-3 { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.grid-2 { grid-template-columns: repeat(2, minmax(0, 1fr)); }

.card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius-card);
    box-shadow: var(--shadow-card);
    padding: var(--space-3);
    transition: transform 0.15s ease, box-shadow 0.15s ease;
}

.card:hover {
    transform: translateY(-2px);
    box-shadow: var(--shadow-hover);
}

/* Services */
.service-card p {
    color: var(--muted);
    font-size: 15px;
    margin: 0;
}

.service-icon {
    width: 48px;
    height: 48px;
    display: block;
    margin-bottom: var(--space-2);
}

/* Doctors */
.doctor-card {
    display: flex;
    flex-direction: column;
    padding: 0;
    overflow: hidden;
}

.doctor-avatar {
    width: 100%;
    height: 196px;
    object-fit: cover;
    display: block;
    background: var(--teal-light);
    border-bottom: 1px solid var(--border);
}

.doctor-body {
    padding: var(--space-3);
    display: flex;
    flex-direction: column;
    flex: 1;
}

.doctor-specialty {
    color: var(--teal-dark);
    font-weight: 600;
    font-size: 14px;
    margin-bottom: var(--space-1);
}

.doctor-slot {
    color: var(--muted);
    font-size: 14px;
    margin-bottom: var(--space-2);
    flex: 1;
}

/* Badges & Info Cards */
.card-header-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-1);
    margin-bottom: var(--space-2);
}

.card-header-row h3 {
    margin: 0;
}

.badge {
    display: inline-block;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.03em;
    padding: 3px 10px;
    border-radius: 999px;
    white-space: nowrap;
}

.badge-teal {
    background: var(--teal-light);
    color: var(--teal-dark);
}

.badge-navy {
    background: #e2e8f0;
    color: var(--navy);
}

.badge-private {
    background: #fef3c7;
    color: var(--amber-text);
    border: 1px solid var(--amber-border);
}

.announcements-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 12px;
}

.announcements-list li {
    padding: 12px 14px;
    border-radius: var(--radius-sm);
    background: var(--bg);
    border: 1px solid var(--border);
    font-size: 15px;
}

.announcement-priority {
    display: inline-block;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    padding: 2px 7px;
    border-radius: 4px;
    margin-right: 8px;
    background: var(--teal-light);
    color: var(--teal-dark);
}

.announcement-priority.high {
    background: var(--amber-bg);
    color: var(--amber-text);
    border: 1px solid var(--amber-border);
}

.clinic-dl {
    margin: 0;
    display: grid;
    grid-template-columns: 120px 1fr;
    gap: 10px 12px;
    font-size: 15px;
}

.clinic-dl dt {
    color: var(--muted);
    font-weight: 600;
}

.clinic-dl dd {
    margin: 0;
    color: var(--text);
    word-break: break-word;
}

/* Guides */
.guide-card p {
    color: var(--muted);
    font-size: 15px;
}

/* Forms & Interactive Panels */
.portal-form {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
}

.form-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
}

.form-field label {
    font-size: 14px;
    font-weight: 600;
    color: var(--navy);
}

.form-field input,
.form-field select {
    font-family: inherit;
    font-size: 15px;
    padding: 10px 12px;
    border: 1px solid #cbd5e1;
    border-radius: var(--radius-sm);
    background: #ffffff;
    color: var(--text);
}

.amber-note {
    background: var(--amber-bg);
    border: 1px solid var(--amber-border);
    color: var(--amber-text);
    padding: 12px 14px;
    border-radius: var(--radius-sm);
    font-size: 14px;
    margin-bottom: var(--space-2);
}

.panel-desc {
    color: var(--muted);
    font-size: 15px;
    margin-bottom: var(--space-2);
}

.result-box {
    margin-top: var(--space-2);
    padding: 14px 16px;
    border-radius: var(--radius-sm);
    background: var(--bg);
    border: 1px solid var(--border);
    font-size: 14px;
    color: var(--text);
}

.result-box.is-success {
    background: var(--teal-light);
    border-color: #99f6e4;
}

.result-box.is-error {
    background: var(--danger-bg);
    border-color: var(--danger-border);
    color: var(--danger-text);
}

.result-meta {
    margin-top: 8px;
    padding-top: 8px;
    border-top: 1px solid rgba(11, 37, 69, 0.12);
    font-size: 13px;
    color: var(--navy);
}

/* Buttons */
.btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-family: inherit;
    font-size: 15px;
    font-weight: 600;
    text-decoration: none;
    padding: 11px 18px;
    border-radius: var(--radius-sm);
    border: 1px solid transparent;
    cursor: pointer;
    transition: background-color 0.15s ease, border-color 0.15s ease, color 0.15s ease;
}

.btn-primary {
    background: var(--teal);
    color: #ffffff;
}

.btn-primary:hover {
    background: var(--teal-dark);
}

.btn-secondary {
    background: var(--teal-light);
    color: var(--teal-dark);
    border-color: #b2e8e1;
}

.btn-secondary:hover {
    background: #ccf0eb;
}

.btn-outline-light {
    background: transparent;
    color: #ffffff;
    border-color: rgba(255, 255, 255, 0.6);
}

.btn-outline-light:hover {
    background: rgba(255, 255, 255, 0.12);
}

.btn-full {
    width: 100%;
}

/* Footer */
.site-footer {
    background: var(--navy);
    color: #cbd5e1;
    padding: var(--space-4) 0;
    font-size: 14px;
}

.footer-inner {
    text-align: center;
}

.footer-inner p {
    margin: 0;
}

/* Responsive collapse */
@media (max-width: 960px) {
    .grid-4 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .grid-3 { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    h1 { font-size: 36px; }
}

@media (max-width: 640px) {
    .topbar-inner {
        flex-direction: column;
        align-items: flex-start;
    }
    .grid-4,
    .grid-3,
    .grid-2 {
        grid-template-columns: 1fr;
    }
    .clinic-dl {
        grid-template-columns: 1fr;
        gap: 4px 0;
    }
    .clinic-dl dt {
        margin-top: 6px;
    }
    h1 { font-size: 30px; }
    h2 { font-size: 24px; }
    .container { padding: 0 var(--space-2); }
}
"""

TELEMED_JS = """// Telemedicine Portal Network Helpers (raw HTTP/1.1 relative endpoints)
async function scheduleAppointment(patientId, doctorId, slot) {
    const res = await fetch("/appointment", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ patient_id: patientId, doctor_id: doctorId, slot: slot })
    });
    if (!res.ok) {
        throw new Error("Server returned HTTP " + res.status);
    }
    const data = await res.json();
    return {
        data: data,
        xCache: res.headers.get("X-Cache") || "DIRECT (no proxy)",
        cacheControl: res.headers.get("Cache-Control") || "n/a"
    };
}

async function fetchMedicalReport(patientId) {
    const res = await fetch("/patient/report/" + encodeURIComponent(patientId));
    if (!res.ok) {
        throw new Error("Server returned HTTP " + res.status);
    }
    const data = await res.json();
    return {
        data: data,
        xCache: res.headers.get("X-Cache") || "DIRECT (no proxy)",
        cacheControl: res.headers.get("Cache-Control") || "n/a"
    };
}
"""

APP_JS = """// Telemedicine Portal UI Controller
(function () {
    function escapeHtml(str) {
        return String(str)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;");
    }

    async function loadFeeds() {
        const feeds = Array.isArray(window.TELEMED_FEEDS) ? window.TELEMED_FEEDS : [];
        const slotsUrl = feeds[0] || "/api/slots.json";
        const clinicUrl = feeds[1] || "/api/clinic.json";
        const annUrl = feeds[2] || "/api/announcements.json";

        // 1. Available slots
        try {
            const res = await fetch(slotsUrl);
            if (res.ok) {
                const slotsData = await res.json();
                const list = slotsData.available_slots || [];
                const slotSelect = document.getElementById("slot-select");
                list.forEach((entry) => {
                    const span = document.querySelector('[data-slot-for="' + entry.doctor_id + '"]');
                    if (span) {
                        span.textContent = entry.time + " \u00b7 " + entry.room;
                    }
                    const btn = document.querySelector('.book-btn[data-doctor-id="' + entry.doctor_id + '"]');
                    if (btn) {
                        btn.setAttribute("data-slot", entry.time);
                    }
                    if (slotSelect && !Array.from(slotSelect.options).some((o) => o.value === entry.time)) {
                        const opt = document.createElement("option");
                        opt.value = entry.time;
                        opt.textContent = entry.time + " (" + entry.room + ")";
                        slotSelect.appendChild(opt);
                    }
                });
            }
        } catch (err) {
            console.error("[Telemed] Failed loading slots:", err);
        }

        // 2. Clinic info
        try {
            const res = await fetch(clinicUrl);
            const clinicDl = document.getElementById("clinic-info-list");
            const badge = document.getElementById("clinic-cache-badge");
            if (res.ok && clinicDl) {
                const c = await res.json();
                const xc = res.headers.get("X-Cache");
                if (badge && xc) {
                    badge.textContent = xc;
                }
                clinicDl.innerHTML =
                    "<dt>Clinic</dt><dd>" + escapeHtml(c.clinic_name) + "</dd>" +
                    "<dt>Region</dt><dd>" + escapeHtml(c.region) + "</dd>" +
                    "<dt>Link Tier</dt><dd>" + escapeHtml(c.bandwidth_tier) + "</dd>" +
                    "<dt>Network Path</dt><dd>" + escapeHtml(c.active_station_ip) + " &rarr; " +
                    escapeHtml(c.proxy_ip) + " &rarr; " + escapeHtml(c.upstream_server) + "</dd>";
            }
        } catch (err) {
            const clinicDl = document.getElementById("clinic-info-list");
            if (clinicDl) {
                clinicDl.innerHTML = "<dt>Status</dt><dd>Clinic network metadata unavailable (server unreachable).</dd>";
            }
        }

        // 3. Announcements
        try {
            const res = await fetch(annUrl);
            const ul = document.getElementById("announcements-list");
            const badge = document.getElementById("announcements-cache-badge");
            if (res.ok && ul) {
                const data = await res.json();
                const xc = res.headers.get("X-Cache");
                if (badge && xc) {
                    badge.textContent = xc;
                }
                const items = data.announcements || [];
                ul.innerHTML = items.map((a) => {
                    const cls = a.priority === "high" ? "announcement-priority high" : "announcement-priority";
                    return '<li><span class="' + cls + '">' + escapeHtml(a.priority || "info") + "</span>" +
                        escapeHtml(a.title) + "</li>";
                }).join("");
            }
        } catch (err) {
            const ul = document.getElementById("announcements-list");
            if (ul) {
                ul.innerHTML = "<li>Unable to load clinic announcements (server unreachable).</li>";
            }
        }
    }

    function wireInteractions() {
        // Doctor card "Book" buttons -> preselect doctor & scroll to booking form
        document.querySelectorAll(".book-btn").forEach((btn) => {
            btn.addEventListener("click", () => {
                const docId = btn.getAttribute("data-doctor-id");
                const slot = btn.getAttribute("data-slot");
                const docSelect = document.getElementById("doctor-select");
                const slotSelect = document.getElementById("slot-select");
                if (docSelect && docId) {
                    docSelect.value = docId;
                }
                if (slotSelect && slot) {
                    slotSelect.value = slot;
                }
                const bookingSection = document.getElementById("booking");
                if (bookingSection) {
                    bookingSection.scrollIntoView({ behavior: "smooth" });
                }
                if (docSelect) {
                    docSelect.focus({ preventScroll: true });
                }
            });
        });

        // Booking form submission -> POST /appointment
        const form = document.getElementById("booking-form");
        const bookingBox = document.getElementById("booking-result");
        if (form && bookingBox) {
            form.addEventListener("submit", async (ev) => {
                ev.preventDefault();
                const patientId = (document.getElementById("patient-id-input").value || "123").trim();
                const doctorId = document.getElementById("doctor-select").value;
                const slot = document.getElementById("slot-select").value;

                bookingBox.className = "result-box";
                bookingBox.textContent = "Submitting appointment request...";
                try {
                    const res = await scheduleAppointment(patientId, doctorId, slot);
                    const d = res.data;
                    bookingBox.className = "result-box is-success";
                    bookingBox.innerHTML =
                        "<strong>Status:</strong> " + escapeHtml(d.status) + "<br>" +
                        "<strong>Appointment ID:</strong> <code>" + escapeHtml(d.appointment_id) + "</code><br>" +
                        "<strong>Slot:</strong> " + escapeHtml(d.slot) + " (" + escapeHtml(d.doctor_id) + ")" +
                        '<div class="result-meta"><strong>X-Cache:</strong> <code>' + escapeHtml(res.xCache) + "</code></div>";
                } catch (err) {
                    bookingBox.className = "result-box is-error";
                    bookingBox.textContent = "Could not confirm booking: hospital server is unreachable (" + err.message + ").";
                }
            });
        }

        // Medical report lookup -> GET /patient/report/123
        const reportBtn = document.getElementById("view-report-btn");
        const reportBox = document.getElementById("report-result");
        if (reportBtn && reportBox) {
            reportBtn.addEventListener("click", async () => {
                reportBox.className = "result-box";
                reportBox.textContent = "Fetching private medical record from origin...";
                try {
                    const res = await fetchMedicalReport("123");
                    const r = res.data;
                    const v = r.vital_signs || {};
                    reportBox.className = "result-box is-success";
                    reportBox.innerHTML =
                        "<strong>Patient:</strong> " + escapeHtml(r.name) + " (ID " + escapeHtml(r.patient_id) + ")<br>" +
                        "<strong>Diagnosis:</strong> " + escapeHtml(r.diagnosis) + "<br>" +
                        "<strong>Vitals:</strong> BP " + escapeHtml(v.blood_pressure || "n/a") +
                        " &middot; HR " + escapeHtml(v.heart_rate || "n/a") +
                        " &middot; SpO2 " + escapeHtml(v.spo2 || "n/a") + "<br>" +
                        "<strong>Doctor:</strong> " + escapeHtml(r.consulting_doctor || "n/a") +
                        '<div class="result-meta"><strong>Cache-Control:</strong> <code>' + escapeHtml(res.cacheControl) +
                        '</code> &nbsp; <strong>X-Cache:</strong> <code>' + escapeHtml(res.xCache) + "</code></div>";
                } catch (err) {
                    reportBox.className = "result-box is-error";
                    reportBox.textContent = "Could not load medical report: hospital server is unreachable (" + err.message + ").";
                }
            });
        }
    }

    window.addEventListener("DOMContentLoaded", () => {
        wireInteractions();
        loadFeeds();
    });
})();
"""


def backup_originals():
    os.makedirs(BACKUP_DIR, exist_ok=True)
    for rel_path in ALL_MANAGED_FILES:
        src = os.path.join(DATA_DIR, rel_path)
        dst = os.path.join(BACKUP_DIR, rel_path)
        if os.path.exists(src) and not os.path.exists(dst):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)


def restore_originals():
    if not os.path.isdir(BACKUP_DIR):
        raise SystemExit(f"Backup directory not found: {BACKUP_DIR}")
    restored = 0
    for rel_path in ALL_MANAGED_FILES:
        src = os.path.join(BACKUP_DIR, rel_path)
        dst = os.path.join(DATA_DIR, rel_path)
        if os.path.exists(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            restored += 1
    print(f"[OK] Restored {restored} files from {BACKUP_DIR} to {DATA_DIR}.")


def apply_restyle():
    backup_originals()

    # Write HTML, CSS, JS
    files_to_write = {
        "dashboard.html": DASHBOARD_HTML,
        "static/css/style.css": STYLE_CSS,
        "static/css/dashboard.css": DASHBOARD_CSS,
        "static/js/telemed.js": TELEMED_JS,
        "static/js/app.js": APP_JS,
    }
    for rel_path, content in files_to_write.items():
        dst = os.path.join(DATA_DIR, rel_path)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "w", encoding="utf-8", newline="\n") as f:
            f.write(content)

    # Generate exact-byte-size PNGs
    logo_bytes = make_logo_png(ORIGINAL_IMAGE_SIZES["static/images/logo.png"])
    with open(os.path.join(DATA_DIR, "static/images/logo.png"), "wb") as f:
        f.write(logo_bytes)

    for icon_name in ("hospital", "stethoscope", "pulse", "ecg"):
        rel = f"static/images/icons/{icon_name}.png"
        png_bytes = make_icon_png(icon_name, ORIGINAL_IMAGE_SIZES[rel])
        with open(os.path.join(DATA_DIR, rel), "wb") as f:
            f.write(png_bytes)

    for doc_file in ("dr1.jpg", "dr2.jpg", "dr3.jpg", "dr4.jpg", "dr5.jpg", "dr6.jpg"):
        rel = f"static/images/doctors/{doc_file}"
        png_bytes = make_doctor_avatar_png(doc_file, ORIGINAL_IMAGE_SIZES[rel])
        with open(os.path.join(DATA_DIR, rel), "wb") as f:
            f.write(png_bytes)

    print(f"[OK] Backed up originals to {BACKUP_DIR}")
    print(f"[OK] Restyled dashboard HTML, CSS, JS, and 11 exact-size PNG images in {DATA_DIR}")


def main():
    parser = argparse.ArgumentParser(description="Restyle CS3001 Telemedicine /dashboard UI")
    parser.add_argument("--restore", action="store_true", help="Restore original files from backup_dashboard_original/")
    args = parser.parse_args()
    if args.restore:
        restore_originals()
    else:
        apply_restyle()


if __name__ == "__main__":
    main()
