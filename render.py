"""Strichmaennchen-Geschichten als Hochkant-Video.

Zeichnet Figuren und Orte selbst (keine Bild-KI noetig), laesst jede Figur mit
eigener Stimme sprechen und legt Untertitel, Musik und Geraeusche darunter.
Eingabe: Umgebungsvariable PAYLOAD (JSON). Ausgabe: out/video.mp4
"""
import asyncio
import json
import math
import os
import random
import subprocess
import sys
import time
import wave

import cairo
import numpy as np
from PIL import Image, ImageFilter

W, H, FPS, SR = 1080, 1920, 30, 44100
OUT = "out"
INK = (0.07, 0.07, 0.09)
FONT = "Lato Black"
TEST_VOICE = os.environ.get("TEST_VOICE") == "1"  # nur zum Testen ohne Internet
os.makedirs(OUT, exist_ok=True)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


# ---------------------------------------------------------------- Eingabe

VOICES = {
    "mann_1": ("de-DE-ConradNeural", "+8%", "+0Hz"),
    "mann_2": ("de-DE-KillianNeural", "+10%", "+0Hz"),
    "mann_tief": ("de-DE-ConradNeural", "+0%", "-14Hz"),
    "frau_1": ("de-DE-KatjaNeural", "+10%", "+0Hz"),
    "frau_2": ("de-DE-AmalaNeural", "+10%", "+0Hz"),
    "kind": ("de-DE-AmalaNeural", "+12%", "+32Hz"),
    "oma": ("de-DE-KatjaNeural", "-6%", "-10Hz"),
    "erzaehler": ("de-DE-FlorianMultilingualNeural", "+10%", "+0Hz"),
}
COLORS = {
    "rot": (0.88, 0.22, 0.22), "blau": (0.20, 0.43, 0.85), "gruen": (0.20, 0.62, 0.38),
    "gelb": (0.97, 0.76, 0.18), "lila": (0.52, 0.32, 0.78), "orange": (0.95, 0.50, 0.16),
    "rosa": (0.95, 0.52, 0.68), "schwarz": (0.20, 0.21, 0.25), "weiss": (0.95, 0.95, 0.97),
    "grau": (0.55, 0.58, 0.63), "braun": (0.47, 0.30, 0.19), "blond": (0.95, 0.80, 0.42),
    "tuerkis": (0.15, 0.66, 0.68),
}
HAIR = ["kurz", "lang", "stachelig", "locken", "zopf", "dutt", "glatze"]
EXTRAS = ["keins", "brille", "sonnenbrille", "bart", "schnurrbart", "krawatte", "kappe", "krone", "schleife", "kochmuetze"]
EMOTIONS = ["neutral", "froh", "wuetend", "traurig", "schock", "genervt", "aengstlich", "frech"]
GESTURES = ["ruhig", "zeigen", "schulterzucken", "haende_hoch", "winken", "facepalm", "arme_verschraenkt", "denken"]
PLACES = ["wohnzimmer", "kueche", "restaurant", "klassenzimmer", "buero", "strasse", "wald", "labor", "supermarkt", "schlafzimmer"]
LIGHTS = {
    "normal": None, "warm": (1.0, 0.86, 0.68), "nacht": (0.72, 0.77, 1.0),
    "alarm": (1.0, 0.42, 0.40), "gruselig": (0.68, 0.86, 0.70), "gold": (1.0, 0.90, 0.55),
}
SOUNDS = ["keins", "boom", "ding", "plopp", "tusch"]


def pick(value, allowed, default):
    v = str(value or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), (" ", "_")):
        v = v.replace(a, b)
    return v if v in allowed else default


def load_story():
    raw = json.loads(os.environ["PAYLOAD"])
    chars = {}
    for i, c in enumerate((raw.get("characters") or [])[:5]):
        cid = str(c.get("id") or c.get("name") or f"f{i}").strip().lower()
        chars[cid] = {
            "id": cid,
            "hair": pick(c.get("hair"), HAIR, HAIR[i % len(HAIR)]),
            "hair_color": COLORS[pick(c.get("hair_color"), COLORS, "braun")],
            "outfit": COLORS[pick(c.get("outfit_color"), COLORS, ["blau", "rot", "gruen", "lila", "orange"][i])],
            "extra": pick(c.get("extra"), EXTRAS, "keins"),
            "size": 0.70 if pick(c.get("size"), ["kind", "erwachsen"], "erwachsen") == "kind" else 1.0,
            "voice": pick(c.get("voice"), VOICES, ["mann_1", "frau_1", "mann_2", "frau_2", "kind"][i]),
        }
    if not chars:
        raise SystemExit("Keine Figuren (characters) in den Daten")
    scenes = []
    for s in raw.get("scenes") or []:
        ids = [str(x).strip().lower() for x in s.get("characters") or []]
        ids = [x for x in dict.fromkeys(ids) if x in chars][:3]
        lines = []
        for l in s.get("lines") or []:
            text = " ".join(str(l.get("text") or "").split())
            if not text:
                continue
            sp = str(l.get("speaker") or "").strip().lower()
            sp = sp if sp in chars else "erzaehler"
            if sp != "erzaehler" and sp not in ids:
                if len(ids) >= 3:
                    drop = next((x for x in ids if x not in {k["speaker"] for k in lines}), ids[-1])
                    ids.remove(drop)
                ids.append(sp)
            lines.append({
                "speaker": sp, "text": text,
                "emotion": pick(l.get("emotion"), EMOTIONS, "neutral"),
                "gesture": pick(l.get("gesture"), GESTURES, "ruhig"),
                "sound": pick(l.get("sound"), SOUNDS, "keins"),
            })
        # Sprecher, die durch das 3er-Limit herausgefallen sind, wieder aufnehmen
        for l in lines:
            if l["speaker"] != "erzaehler" and l["speaker"] not in ids:
                ids.append(l["speaker"])
        if lines:
            scenes.append({
                "place": pick(s.get("place"), PLACES, "wohnzimmer"),
                "light": pick(s.get("light"), LIGHTS, "normal"),
                "ids": ids or [next(iter(chars))], "lines": lines,
            })
    if not scenes:
        raise SystemExit("Keine Szenen mit Text in den Daten")
    return {"headline": str(raw.get("headline") or "").strip(), "chars": chars, "scenes": scenes,
            "music": pick(raw.get("music"), ["lustig", "spannend", "gruselig", "ruhig"], "lustig")}


# ---------------------------------------------------------------- Sprache

async def edge_say(text, voice, rate, pitch, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=rate, pitch=pitch).save(path)


def synth(text, voice_key, path):
    voice, rate, pitch = VOICES[voice_key]
    if TEST_VOICE:
        p = {"kind": "80", "frau_1": "62", "frau_2": "68", "oma": "50", "mann_tief": "15"}.get(voice_key, "35")
        run(["espeak-ng", "-v", "de", "-s", "175", "-p", p, "-w", path, text])
        return
    for attempt in range(6):
        v = voice if attempt < 4 else ("de-DE-KatjaNeural" if voice_key in ("frau_1", "frau_2", "kind", "oma") else "de-DE-ConradNeural")
        try:
            asyncio.run(edge_say(text, v, rate, pitch, path))
            if os.path.getsize(path) > 1000:
                return
        except Exception as e:
            print("Stimme fehlgeschlagen, neuer Versuch:", v, e, flush=True)
        time.sleep(3 * (attempt + 1))
    raise SystemExit("Die Sprachausgabe ist gerade nicht erreichbar")


def load_audio(path):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"])
    a = np.frombuffer(raw, dtype=np.float32).copy()
    loud = np.where(np.abs(a) > 0.012)[0]
    if len(loud):
        a = a[max(0, loud[0] - int(0.03 * SR)):loud[-1] + int(0.08 * SR)]
    rms = math.sqrt(float(np.mean(a ** 2)) + 1e-9)
    return np.clip(a * (0.13 / rms), -0.98, 0.98)


# ---------------------------------------------------------------- Zeichnen: Grundformen

def rgb(ctx, c, a=1.0):
    ctx.set_source_rgba(c[0], c[1], c[2], a)


def shade(c, f):
    return tuple(max(0.0, min(1.0, v * f)) for v in c)


def rrect(ctx, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    ctx.close_path()


def paint(ctx, fill, lw=6, ink=INK):
    if fill is not None:
        rgb(ctx, fill)
        ctx.fill_preserve() if lw else ctx.fill()
    if lw:
        rgb(ctx, ink)
        ctx.set_line_width(lw)
        ctx.stroke()


def box(ctx, x, y, w, h, fill, r=8, lw=6):
    rrect(ctx, x, y, w, h, r)
    paint(ctx, fill, lw)


def circ(ctx, x, y, rx, fill, lw=6, ry=None):
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(1, (ry or rx) / rx)
    ctx.new_sub_path()
    ctx.arc(0, 0, rx, 0, 2 * math.pi)
    ctx.restore()
    paint(ctx, fill, lw)


def poly(ctx, pts, fill, lw=6):
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    ctx.close_path()
    paint(ctx, fill, lw)


def line(ctx, pts, lw=6, c=INK):
    ctx.move_to(*pts[0])
    for p in pts[1:]:
        ctx.line_to(*p)
    rgb(ctx, c)
    ctx.set_line_width(lw)
    ctx.stroke()


def glow(ctx, x, y, r, c, a=0.55):
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    g.add_color_stop_rgba(0, *c, a)
    g.add_color_stop_rgba(1, *c, 0)
    ctx.set_source(g)
    ctx.arc(x, y, r, 0, 2 * math.pi)
    ctx.fill()


# ---------------------------------------------------------------- Zeichnen: Orte

FLOOR = 1230  # Hoehe der Bodenkante


def room(ctx, wall, floor, planks=False, tiles=False):
    g = cairo.LinearGradient(0, 0, 0, FLOOR)
    g.add_color_stop_rgb(0, *shade(wall, 0.80))
    g.add_color_stop_rgb(1, *wall)
    ctx.set_source(g)
    ctx.rectangle(-200, -200, W + 400, FLOOR + 200)
    ctx.fill()
    g = cairo.LinearGradient(0, FLOOR, 0, H)
    g.add_color_stop_rgb(0, *floor)
    g.add_color_stop_rgb(1, *shade(floor, 0.72))
    ctx.set_source(g)
    ctx.rectangle(-200, FLOOR, W + 400, H)
    ctx.fill()
    dark = shade(floor, 0.78)
    if planks or tiles:
        for i in range(-8, 17):
            line(ctx, [(540 + (i * 135 - 540) * 1.0, FLOOR), (540 + (i * 135 - 540) * 2.1, H + 100)], 4, dark)
    if tiles:
        for y in (1300, 1400, 1540, 1730):
            line(ctx, [(-200, y), (W + 200, y)], 4, dark)
    box(ctx, -220, FLOOR - 26, W + 440, 26, shade(wall, 0.62), 0, 5)


def window(ctx, x, y, w, h, sky=(0.62, 0.84, 0.97), night=False):
    night = night or NIGHT
    box(ctx, x - 16, y - 16, w + 32, h + 32, (0.93, 0.90, 0.84), 10)
    box(ctx, x, y, w, h, (0.10, 0.14, 0.32) if night else sky, 4)
    ctx.save()
    ctx.rectangle(x, y, w, h)
    ctx.clip()
    if night:
        rnd = random.Random(3)
        for i in range(7):
            bw, bh = w / 6, h * rnd.uniform(0.3, 0.7)
            box(ctx, x + i * bw - 10, y + h - bh, bw, bh + 20, (0.06, 0.08, 0.18), 0, 0)
            for _ in range(7):
                box(ctx, x + i * bw + rnd.uniform(0, bw - 24), y + h - bh + rnd.uniform(10, bh), 10, 12, (1, 0.85, 0.45), 0, 0)
    else:
        circ(ctx, x + w * 0.75, y + h * 0.25, 34, (1, 0.90, 0.45), 0)
        for cx, cy in ((0.25, 0.45), (0.6, 0.65)):
            for dx in (-34, 0, 34):
                circ(ctx, x + w * cx + dx, y + h * cy - (12 if dx == 0 else 0), 30, (1, 1, 1), 0)
    ctx.restore()
    line(ctx, [(x + w / 2, y), (x + w / 2, y + h)], 9, (0.93, 0.90, 0.84))
    line(ctx, [(x, y + h / 2), (x + w, y + h / 2)], 9, (0.93, 0.90, 0.84))


def lamp(ctx, x, y, c=(0.95, 0.72, 0.30)):
    line(ctx, [(x, -200), (x, y)], 7)
    glow(ctx, x, y + 60, 330, (1, 0.9, 0.6), 0.42)
    poly(ctx, [(x - 34, y), (x + 34, y), (x + 92, y + 84), (x - 92, y + 84)], c)


def frame(ctx, x, y, w, h, c):
    box(ctx, x, y, w, h, (0.55, 0.38, 0.22), 6)
    box(ctx, x + 18, y + 18, w - 36, h - 36, c, 2, 4)


def plant(ctx, x, y, s=1.0):
    for a in (-0.9, -0.45, 0, 0.45, 0.9):
        ctx.save()
        ctx.translate(x, y - 90 * s)
        ctx.rotate(a)
        circ(ctx, 0, -95 * s, 27 * s, (0.24, 0.60, 0.36), 5, 95 * s)
        ctx.restore()
    poly(ctx, [(x - 58 * s, y - 100 * s), (x + 58 * s, y - 100 * s), (x + 42 * s, y), (x - 42 * s, y)], (0.80, 0.42, 0.28))


def p_wohnzimmer(ctx):
    room(ctx, (0.96, 0.80, 0.62), (0.72, 0.48, 0.30), planks=True)
    window(ctx, 90, 420, 330, 400)
    frame(ctx, 640, 440, 200, 250, (0.40, 0.66, 0.72))
    frame(ctx, 880, 500, 140, 170, (0.92, 0.50, 0.42))
    lamp(ctx, 540, 250)
    box(ctx, 250, 880, 640, 230, (0.27, 0.52, 0.56), 50)
    box(ctx, 200, 1000, 740, 200, (0.32, 0.60, 0.64), 40)
    box(ctx, 170, 950, 110, 260, (0.25, 0.49, 0.53), 40)
    box(ctx, 860, 950, 110, 260, (0.25, 0.49, 0.53), 40)
    plant(ctx, 60, 1260, 1.25)
    circ(ctx, 540, 1500, 520, (0.86, 0.40, 0.34), 6, 120)
    circ(ctx, 540, 1500, 420, (0.95, 0.72, 0.50), 4, 90)


def p_kueche(ctx):
    room(ctx, (0.80, 0.91, 0.86), (0.90, 0.86, 0.78), tiles=True)
    for x in (40, 290, 790):
        box(ctx, x, 380, 230, 270, (0.98, 0.95, 0.88), 10)
        circ(ctx, x + 200, 610, 10, (0.4, 0.4, 0.4), 4)
    window(ctx, 555, 430, 200, 230)
    box(ctx, -40, 900, 1160, 310, (0.35, 0.60, 0.62), 0)
    for x in (30, 280, 530, 780):
        box(ctx, x, 960, 225, 220, (0.42, 0.68, 0.70), 10)
        line(ctx, [(x + 80, 990), (x + 145, 990)], 9)
    box(ctx, -60, 860, 1200, 52, (0.80, 0.62, 0.44), 6)
    box(ctx, 90, 740, 170, 120, (0.86, 0.26, 0.24), 26)
    line(ctx, [(60, 775), (290, 775)], 12)
    box(ctx, 860, 720, 130, 140, (0.85, 0.87, 0.90), 16)
    lamp(ctx, 420, 220, (0.86, 0.30, 0.28))


def p_restaurant(ctx):
    room(ctx, (0.55, 0.20, 0.24), (0.40, 0.24, 0.18), planks=True)
    window(ctx, 100, 420, 360, 400, night=True)
    window(ctx, 620, 420, 360, 400, night=True)
    lamp(ctx, 270, 200, (0.98, 0.80, 0.42))
    lamp(ctx, 810, 200, (0.98, 0.80, 0.42))
    for x in (30, 1050):
        box(ctx, x - 70, 890, 140, 330, (0.72, 0.28, 0.30), 40)
    poly(ctx, [(300, 1010), (780, 1010), (830, 1260), (250, 1260)], (0.97, 0.96, 0.93))
    circ(ctx, 540, 1010, 260, (1, 1, 0.98), 6, 46)
    box(ctx, 524, 920, 32, 80, (0.96, 0.92, 0.80), 6)
    glow(ctx, 540, 895, 150, (1, 0.8, 0.4), 0.7)
    circ(ctx, 540, 900, 12, (1, 0.72, 0.2), 4, 22)


def p_klassenzimmer(ctx):
    room(ctx, (0.95, 0.90, 0.72), (0.74, 0.60, 0.44), planks=True)
    box(ctx, 150, 400, 780, 440, (0.62, 0.42, 0.26), 10)
    box(ctx, 176, 426, 728, 388, (0.16, 0.38, 0.30), 4)
    white = (0.90, 0.95, 0.92)
    ctx.select_font_face(FONT)
    ctx.set_font_size(88)
    rgb(ctx, white, 0.85)
    ctx.move_to(230, 560)
    ctx.show_text("2 + 2 = 5")
    line(ctx, [(230, 610), (610, 610)], 6, white)
    circ(ctx, 780, 650, 70, None, 6, None)
    line(ctx, [(240, 700), (420, 660), (560, 740)], 6, white)
    circ(ctx, 540, 290, 58, (1, 1, 1))
    line(ctx, [(540, 252), (540, 290), (568, 304)], 6)
    for x in (30, 760):
        box(ctx, x, 1010, 290, 40, (0.86, 0.64, 0.38), 6)
        line(ctx, [(x + 30, 1050), (x + 30, 1240)], 12)
        line(ctx, [(x + 260, 1050), (x + 260, 1240)], 12)
    box(ctx, 810, 965, 130, 24, (0.86, 0.28, 0.28), 4)
    box(ctx, 820, 987, 130, 24, (0.24, 0.46, 0.82), 4)


def p_buero(ctx):
    room(ctx, (0.80, 0.85, 0.92), (0.50, 0.55, 0.64), tiles=True)
    window(ctx, 80, 400, 420, 360)
    box(ctx, 620, 380, 390, 26, (0.60, 0.44, 0.30), 4)
    box(ctx, 620, 600, 390, 26, (0.60, 0.44, 0.30), 4)
    rnd = random.Random(5)
    cs = [COLORS[k] for k in ("rot", "blau", "gelb", "gruen", "lila", "orange")]
    x = 636
    while x < 970:
        w = rnd.choice((26, 32, 40))
        h = rnd.randint(110, 170)
        box(ctx, x, 600 - h, w, h, rnd.choice(cs), 3, 5)
        x += w + 3
    box(ctx, 330, 950, 640, 42, (0.72, 0.52, 0.34), 6)
    box(ctx, 370, 992, 170, 230, (0.64, 0.45, 0.29), 4)
    line(ctx, [(930, 992), (930, 1235)], 16)
    box(ctx, 600, 740, 260, 170, (0.16, 0.18, 0.24), 12)
    box(ctx, 618, 758, 224, 134, (0.45, 0.78, 0.95), 4, 4)
    line(ctx, [(730, 910), (730, 948)], 22)
    plant(ctx, 110, 1260, 1.1)


def night_sky(ctx):
    ctx.set_source_rgb(0.13, 0.17, 0.38)
    ctx.rectangle(-200, -200, W + 400, FLOOR + 200)
    ctx.fill()
    rnd = random.Random(2)
    for _ in range(60):
        circ(ctx, rnd.uniform(0, W), rnd.uniform(0, 800), rnd.uniform(2, 5), (1, 1, 0.9), 0)
    glow(ctx, 850, 300, 260, (1, 1, 0.85), 0.45)
    circ(ctx, 850, 300, 78, (1, 0.98, 0.84), 0)
    circ(ctx, 822, 285, 14, (0.90, 0.87, 0.72), 0)
    circ(ctx, 872, 328, 19, (0.90, 0.87, 0.72), 0)


def p_strasse(ctx):
    g = cairo.LinearGradient(0, 0, 0, FLOOR)
    g.add_color_stop_rgb(0, 0.36, 0.66, 0.92)
    g.add_color_stop_rgb(1, 0.82, 0.93, 0.98)
    ctx.set_source(g)
    ctx.rectangle(-200, -200, W + 400, FLOOR + 200)
    ctx.fill()
    if NIGHT:
        night_sky(ctx)
    else:
        circ(ctx, 880, 300, 72, (1, 0.90, 0.45), 0)
    for cx, cy in () if NIGHT else ((220, 260), (640, 380)):
        for dx, r in ((-70, 44), (0, 62), (70, 44)):
            circ(ctx, cx + dx, cy, r, (1, 1, 1), 0)
    hs = [(-60, 560, 290, (0.92, 0.58, 0.42)), (230, 430, 270, (0.96, 0.82, 0.50)), (500, 600, 300, (0.55, 0.72, 0.80)), (800, 480, 340, (0.86, 0.50, 0.54))]
    for i, (x, y, w, c) in enumerate(hs):
        box(ctx, x, y, w, FLOOR - y, c, 0)
        poly(ctx, [(x - 18, y), (x + w + 18, y), (x + w - 34, y - 90), (x + 34, y - 90)], shade(c, 0.6))
        for wy in range(int(y) + 60, FLOOR - 260, 170):
            for wx in (x + w * 0.16, x + w * 0.58):
                box(ctx, wx, wy, w * 0.26, 100, (1.0, 0.92, 0.45) if NIGHT else (0.80, 0.93, 0.98), 4, 5)
        box(ctx, x + w * 0.36, FLOOR - 170, w * 0.28, 170, shade(c, 0.5), 6)
    box(ctx, -200, FLOOR, W + 400, 330, (0.74, 0.74, 0.76), 0)
    for x in range(-100, 1300, 200):
        line(ctx, [(x, FLOOR), (x - 60, FLOOR + 330)], 4, (0.6, 0.6, 0.63))
    box(ctx, -200, FLOOR + 330, W + 400, 500, (0.32, 0.33, 0.38), 0)
    for x in range(-60, 1200, 260):
        box(ctx, x, 1730, 150, 22, (0.95, 0.95, 0.9), 2, 0)
    line(ctx, [(985, FLOOR + 40), (985, 640)], 18)
    if NIGHT:
        glow(ctx, 985, 620, 330, (1, 0.92, 0.6), 0.65)
    circ(ctx, 985, 620, 44, (1, 0.93, 0.65))


def p_wald(ctx):
    g = cairo.LinearGradient(0, 0, 0, FLOOR)
    g.add_color_stop_rgb(0, 0.42, 0.72, 0.74)
    g.add_color_stop_rgb(1, 0.86, 0.94, 0.78)
    ctx.set_source(g)
    ctx.rectangle(-200, -200, W + 400, FLOOR + 200)
    ctx.fill()
    if NIGHT:
        night_sky(ctx)
    rnd = random.Random(8)
    for layer, (c, base, n) in enumerate((((0.52, 0.74, 0.60), 1130, 9), ((0.28, 0.56, 0.42), 1230, 6))):
        for i in range(n):
            x = -60 + i * (1200 / (n - 1)) + rnd.uniform(-40, 40)
            s = rnd.uniform(0.8, 1.15) * (1 + layer * 0.45)
            box(ctx, x - 16 * s, base - 170 * s, 32 * s, 180 * s, (0.42, 0.28, 0.20), 4, 5)
            for k in range(3):
                w, y = (150 - k * 34) * s, base - (130 + k * 125) * s
                poly(ctx, [(x - w, y), (x + w, y), (x, y - 200 * s)], shade(c, 1 + k * 0.07), 5)
    box(ctx, -200, FLOOR - 20, W + 400, 900, (0.40, 0.64, 0.34), 0)
    for _ in range(44):
        x, y = rnd.uniform(0, W), rnd.uniform(FLOOR + 30, 1850)
        line(ctx, [(x - 12, y), (x - 6, y - 26), (x, y), (x + 7, y - 30), (x + 13, y)], 5, (0.24, 0.45, 0.22))
    for x, y in ((130, 1400), (930, 1330)):
        box(ctx, x - 13, y - 34, 26, 44, (0.96, 0.92, 0.84), 8, 5)
        ctx.new_sub_path()
        ctx.arc(x, y - 30, 42, math.pi, 0)
        ctx.close_path()
        paint(ctx, (0.88, 0.24, 0.22), 5)


def p_labor(ctx):
    room(ctx, (0.62, 0.72, 0.80), (0.56, 0.62, 0.68), tiles=True)
    for x in (60, 780):
        box(ctx, x, 440, 240, 40, (0.40, 0.45, 0.52), 8)
        box(ctx, x + 15, 480, 210, 560, (0.52, 0.92, 0.72), 14)
        rnd = random.Random(x)
        for _ in range(12):
            circ(ctx, x + rnd.uniform(45, 195), rnd.uniform(520, 1000), rnd.uniform(7, 18), (0.78, 1, 0.88), 3)
        box(ctx, x, 1040, 240, 180, (0.40, 0.45, 0.52), 8)
    box(ctx, 370, 470, 340, 230, (0.14, 0.18, 0.26), 14)
    line(ctx, [(395, 600), (470, 600), (500, 520), (540, 660), (575, 580), (685, 580)], 7, (0.40, 0.95, 0.60))
    box(ctx, 340, 960, 400, 40, (0.90, 0.92, 0.95), 6)
    line(ctx, [(370, 1000), (370, 1235)], 14)
    line(ctx, [(710, 1000), (710, 1235)], 14)
    for x, c in ((420, COLORS["rosa"]), (530, COLORS["blau"]), (640, COLORS["gelb"])):
        poly(ctx, [(x - 14, 860), (x + 14, 860), (x + 14, 895), (x + 46, 958), (x - 46, 958), (x - 14, 895)], c, 5)
    lamp(ctx, 540, 230, (0.85, 0.88, 0.92))


def p_supermarkt(ctx):
    room(ctx, (0.93, 0.94, 0.88), (0.82, 0.84, 0.86), tiles=True)
    box(ctx, 260, 260, 560, 110, (0.86, 0.24, 0.24), 16)
    ctx.select_font_face(FONT)
    ctx.set_font_size(70)
    rgb(ctx, (1, 1, 1))
    ctx.move_to(345, 340)
    ctx.show_text("ANGEBOTE")
    rnd = random.Random(11)
    cs = [COLORS[k] for k in ("rot", "blau", "gelb", "gruen", "lila", "orange", "tuerkis", "rosa")]
    box(ctx, 30, 430, 1020, 790, (0.66, 0.70, 0.76), 8)
    for y in (610, 790, 970, 1150):
        x = 60
        while x < 990:
            w, h = rnd.choice((44, 56, 70)), rnd.randint(80, 135)
            c = rnd.choice(cs)
            for _ in range(rnd.randint(1, 3)):
                if x + w > 1030:
                    break
                box(ctx, x, y - h, w, h, c, 8, 5)
                box(ctx, x + 8, y - h * 0.65, w - 16, h * 0.28, (1, 1, 0.95), 3, 0)
                x += w + 5
            x += 8
        box(ctx, 30, y, 1020, 26, (0.86, 0.88, 0.92), 4)


def p_schlafzimmer(ctx):
    room(ctx, (0.60, 0.62, 0.86), (0.56, 0.42, 0.40), planks=True)
    window(ctx, 390, 390, 300, 360, night=True)
    frame(ctx, 90, 470, 190, 230, (0.95, 0.76, 0.45))
    box(ctx, 120, 840, 840, 330, (0.52, 0.34, 0.24), 30)
    box(ctx, 160, 960, 760, 170, (0.96, 0.95, 0.98), 30)
    box(ctx, 210, 900, 260, 110, (1, 1, 1), 40)
    box(ctx, 610, 900, 260, 110, (1, 1, 1), 40)
    box(ctx, 130, 1050, 820, 180, (0.90, 0.46, 0.52), 30)
    box(ctx, 960, 1000, 150, 230, (0.62, 0.42, 0.30), 8)
    glow(ctx, 1030, 900, 260, (1, 0.85, 0.5), 0.5)
    poly(ctx, [(1000, 850), (1060, 850), (1090, 940), (970, 940)], (1, 0.86, 0.52))
    line(ctx, [(1030, 940), (1030, 1000)], 10)


BG_SCALE = 1.35
NIGHT = False
_bg = {}


def background(place, light, blurred):
    key = (place, light, blurred)
    if key in _bg:
        return _bg[key]
    sw, sh = int(W * BG_SCALE), int(H * BG_SCALE)
    s = cairo.ImageSurface(cairo.FORMAT_RGB24, sw, sh)
    ctx = cairo.Context(s)
    ctx.scale(BG_SCALE, BG_SCALE)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    global NIGHT
    NIGHT = light in ("nacht", "gruselig")
    globals()["p_" + place](ctx)
    if LIGHTS[light]:
        ctx.set_operator(cairo.OPERATOR_MULTIPLY)
        ctx.set_source_rgb(*LIGHTS[light])
        ctx.paint()
        ctx.set_operator(cairo.OPERATOR_OVER)
    s.flush()
    if blurred:
        a = np.ndarray((sh, sw, 4), np.uint8, s.get_data())
        a[:, :, :3] = np.asarray(Image.fromarray(a[:, :, :3].copy()).filter(ImageFilter.GaussianBlur(11)))
        s.mark_dirty()
    _bg[key] = s
    return s


# ---------------------------------------------------------------- Zeichnen: Figuren

def smooth(pts, ctx):
    ctx.move_to(*pts[0])
    if len(pts) == 3:
        (x0, y0), (x1, y1), (x2, y2) = pts
        ctx.curve_to(x0 + (x1 - x0) * 0.8, y0 + (y1 - y0) * 0.8, x1 + (x2 - x1) * 0.2, y1 + (y2 - y1) * 0.2, x2, y2)
    else:
        for p in pts[1:]:
            ctx.line_to(*p)


def limb(ctx, pts, lw, c):
    smooth(pts, ctx)
    rgb(ctx, INK)
    ctx.set_line_width(lw + 14)
    ctx.stroke()
    smooth(pts, ctx)
    rgb(ctx, c)
    ctx.set_line_width(lw)
    ctx.stroke()


def draw_hair_back(ctx, c, R):
    h, col = c["hair"], c["hair_color"]
    if h == "lang":
        box(ctx, -R * 1.10, -R * 0.70, R * 2.20, R * 2.05, col, R * 0.7, 9)
    elif h == "locken":
        for a in range(-215, 36, 25):
            circ(ctx, math.cos(math.radians(a)) * R * 1.02, math.sin(math.radians(a)) * R * 1.0, R * 0.36, col, 9)
    elif h == "zopf":
        circ(ctx, -R * 1.12, R * 0.15, R * 0.26, col, 9, R * 0.66)
    elif h == "dutt":
        circ(ctx, 0, -R * 1.22, R * 0.40, col, 9)


def draw_hair_front(ctx, c, R):
    h, col = c["hair"], c["hair_color"]
    if h == "glatze":
        line(ctx, [(-8, -R * 1.02), (-20, -R * 1.22)], 7)
        line(ctx, [(10, -R * 1.02), (20, -R * 1.20)], 7)
        return
    if h == "stachelig":
        pts = [(-R * 0.98, -R * 0.28)]
        for i in range(7):
            a = math.radians(-168 + i * 26)
            pts.append((math.cos(a) * R * 1.36, math.sin(a) * R * 1.32))
            a += math.radians(13)
            pts.append((math.cos(a) * R * 1.0, math.sin(a) * R * 1.0))
        pts += [(R * 0.98, -R * 0.28), (R * 0.45, -R * 0.56), (0, -R * 0.44), (-R * 0.45, -R * 0.60)]
        poly(ctx, pts, col, 9)
        return
    ctx.new_sub_path()
    ctx.arc(0, 0, R * 1.04, math.radians(196), math.radians(344))
    if h == "kurz":
        ctx.curve_to(R * 0.7, -R * 0.62, R * 0.1, -R * 0.40, -R * 0.30, -R * 0.62)
        ctx.curve_to(-R * 0.55, -R * 0.60, -R * 0.8, -R * 0.45, -R * 1.0, -R * 0.29)
    else:
        ctx.curve_to(R * 0.75, -R * 0.42, R * 0.35, -R * 0.62, R * 0.15, -R * 0.78)
        ctx.curve_to(-R * 0.1, -R * 0.52, -R * 0.6, -R * 0.42, -R * 1.0, -R * 0.29)
    ctx.close_path()
    paint(ctx, col, 9)


def draw_face(ctx, c, R, emo, mouth, blink, t, look):
    ex, ey = R * 0.36, -R * 0.06
    lx = look * R * 0.10
    big = {"schock": 1.45, "aengstlich": 1.25, "froh": 1.05}.get(emo, 1.0)
    if c["extra"] == "sonnenbrille":
        for s in (-1, 1):
            box(ctx, s * ex - R * 0.27 + lx, ey - R * 0.18, R * 0.54, R * 0.36, (0.12, 0.12, 0.16), 14, 7)
        line(ctx, [(-R * 0.98, ey - 6), (R * 0.98, ey - 6)], 8)
    else:
        for s in (-1, 1):
            x = s * ex + lx
            if blink and emo != "schock":
                line(ctx, [(x - R * 0.13, ey), (x + R * 0.13, ey)], 8)
                continue
            circ(ctx, x, ey, R * 0.18 * big, (1, 1, 1), 7, R * 0.22 * big)
            pr = R * (0.065 if emo in ("schock", "aengstlich") else 0.10)
            circ(ctx, x + look * R * 0.06, ey + (R * 0.05 if emo == "traurig" else 0), pr, INK, 0)
            if emo in ("genervt", "frech"):
                ctx.save()
                ctx.rectangle(x - R * 0.24, ey - R * 0.30, R * 0.48, R * 0.24)
                ctx.clip()
                circ(ctx, x, ey, R * 0.19, (0.93, 0.90, 0.88), 7, R * 0.23)
                ctx.restore()
                line(ctx, [(x - R * 0.19, ey - R * 0.06), (x + R * 0.19, ey - R * 0.06)], 7)
        if c["extra"] == "brille":
            for s in (-1, 1):
                circ(ctx, s * ex + lx, ey, R * 0.29, None, 8)
            line(ctx, [(lx - R * 0.08, ey), (lx + R * 0.08, ey)], 8)
    # Augenbrauen: (innen, aussen) in Anteilen von R
    inner, outer = {"wuetend": (0.12, -0.10), "traurig": (-0.14, 0.06), "aengstlich": (-0.16, 0.02), "schock": (-0.16, -0.10),
                    "froh": (-0.06, 0.0), "genervt": (0.03, 0.0), "frech": (0.08, -0.08)}.get(emo, (0.0, 0.02))
    by = ey - R * 0.38
    for s in (-1, 1):
        o = outer - (0.16 if emo == "frech" and s == 1 else 0)
        line(ctx, [(s * ex - s * R * 0.20 + lx, by + inner * R), (s * ex + s * R * 0.20 + lx, by + o * R)], 11)
    # Mund
    mx, my = lx * 1.2, R * 0.50
    if c["extra"] in ("bart",):
        ctx.new_sub_path()
        ctx.arc(0, 0, R * 1.02, math.radians(12), math.radians(168))
        ctx.curve_to(-R * 0.5, R * 0.18, R * 0.5, R * 0.18, R * 1.0, R * 0.21)
        ctx.close_path()
        paint(ctx, c["hair_color"], 8)
    if mouth > 0.10:
        w = R * (0.20 + 0.10 * (emo in ("froh", "wuetend")))
        h = R * (0.06 + 0.24 * mouth)
        ctx.save()
        circ(ctx, mx, my, w, (0.36, 0.08, 0.10), 8, h)
        ctx.restore()
        if h > R * 0.14:
            ctx.save()
            ctx.translate(mx, my)
            ctx.scale(1, h / w)
            ctx.arc(0, 0, w - 5, 0, 2 * math.pi)
            ctx.restore()
            ctx.save()
            ctx.clip()
            circ(ctx, mx, my + h * 0.75, w * 0.7, (0.90, 0.38, 0.40), 0, h * 0.5)
            box(ctx, mx - w, my - h - 4, w * 2, h * 0.42 + 4, (1, 1, 1), 0, 0)
            ctx.restore()
    elif emo == "schock":
        circ(ctx, mx, my, R * 0.11, (0.36, 0.08, 0.10), 8, R * 0.15)
    else:
        bend = {"froh": 0.20, "frech": 0.12, "traurig": -0.16, "wuetend": -0.12, "aengstlich": -0.08, "genervt": -0.03}.get(emo, 0.05)
        ww = R * 0.27
        tilt = R * 0.07 if emo == "frech" else 0
        ctx.move_to(mx - ww, my + tilt - bend * R * 0.3)
        ctx.curve_to(mx - ww * 0.4, my + bend * R, mx + ww * 0.4, my + bend * R, mx + ww, my - tilt - bend * R * 0.3)
        rgb(ctx, INK)
        ctx.set_line_width(9)
        ctx.stroke()
    if c["extra"] == "schnurrbart":
        for s in (-1, 1):
            ctx.move_to(mx, my - R * 0.20)
            ctx.curve_to(mx + s * R * 0.2, my - R * 0.36, mx + s * R * 0.4, my - R * 0.20, mx + s * R * 0.48, my - R * 0.28)
            ctx.curve_to(mx + s * R * 0.4, my - R * 0.02, mx + s * R * 0.15, my - R * 0.06, mx, my - R * 0.14)
            ctx.close_path()
            paint(ctx, c["hair_color"], 6)
    if emo == "froh":
        for s in (-1, 1):
            circ(ctx, s * R * 0.64 + lx, R * 0.28, R * 0.12, (1.0, 0.72, 0.70), 0, R * 0.08)
    if emo == "traurig":
        y = R * 0.15 + (t * 120) % (R * 0.55)
        circ(ctx, -ex + lx - R * 0.08, y, R * 0.055, (0.45, 0.75, 0.98), 5, R * 0.085)
    if emo == "aengstlich":
        circ(ctx, R * 0.80, -R * 0.42 + (t * 60) % 40, R * 0.07, (0.55, 0.82, 1.0), 5, R * 0.11)
    if emo == "wuetend":
        for a, b in (((0, 0), (16, 14)), ((40, 0), (24, 14)), ((0, 40), (16, 26)), ((40, 40), (24, 26))):
            line(ctx, [(R * 0.52 + a[0], -R * 0.86 + a[1]), (R * 0.52 + b[0], -R * 0.86 + b[1])], 8, (0.88, 0.16, 0.16))


def draw_extra_top(ctx, c, R):
    e = c["extra"]
    if e == "kappe":
        ctx.new_sub_path()
        ctx.arc(0, -R * 0.12, R * 1.07, math.radians(192), math.radians(348))
        ctx.close_path()
        paint(ctx, c["outfit"], 9)
        box(ctx, R * 0.30, -R * 0.44, R * 1.05, R * 0.17, shade(c["outfit"], 0.75), 14, 8)
    elif e == "krone":
        y = -R * 0.78
        poly(ctx, [(-R * 0.62, y), (-R * 0.72, y - R * 0.62), (-R * 0.32, y - R * 0.30), (0, y - R * 0.74), (R * 0.32, y - R * 0.30), (R * 0.72, y - R * 0.62), (R * 0.62, y)], (1, 0.80, 0.22), 9)
        for x, col in ((-0.35, "rot"), (0, "blau"), (0.35, "rot")):
            circ(ctx, x * R, y - R * 0.13, R * 0.07, COLORS[col], 4)
    elif e == "schleife":
        x, y = R * 0.55, -R * 0.92
        poly(ctx, [(x, y), (x - 50, y - 36), (x - 50, y + 36)], COLORS["rosa"], 7)
        poly(ctx, [(x, y), (x + 50, y - 36), (x + 50, y + 36)], COLORS["rosa"], 7)
        circ(ctx, x, y, 14, COLORS["rosa"], 6)
    elif e == "kochmuetze":
        for x, y in ((-0.42, -1.45), (0.42, -1.45), (0, -1.62)):
            circ(ctx, x * R, y * R, R * 0.42, (1, 1, 1), 8)
        box(ctx, -R * 0.66, -R * 1.42, R * 1.32, R * 0.62, (1, 1, 1), 8, 8)
        box(ctx, -R * 0.60, -R * 1.50, R * 1.20, R * 0.30, (1, 1, 1), 0, 0)


def arm_points(g, side, face, t, talking):
    """Schulter, Ellbogen, Hand relativ zur Koerpermitte. side: -1 links, 1 rechts."""
    sh = (side * 78, -500)
    sway = math.sin(t * 2.2 + side) * 6
    beat = math.sin(t * 9) * (14 if talking else 3)
    lead = side == face
    if g == "zeigen" and lead:
        return [sh, (side * 190, -455 + beat * 0.4), (side * 320, -500 + beat)]
    if g == "schulterzucken":
        return [(side * 78, -515), (side * 175, -400), (side * 250, -505 + beat)]
    if g == "haende_hoch":
        return [sh, (side * 205, -570), (side * 235, -760 + math.sin(t * 13 + side) * 20)]
    if g == "winken" and lead:
        return [sh, (side * 190, -540), (side * (235 + math.sin(t * 12) * 42), -720)]
    if g == "facepalm" and lead:
        return [sh, (side * 190, -520), (side * 40, -690)]
    if g == "arme_verschraenkt":
        return [sh, (side * 140, -390), (-side * 48, -400 + side * 14)]
    if g == "denken" and lead:
        return [sh, (side * 165, -430), (side * 60, -585 + math.sin(t * 3) * 6)]
    if talking and lead:
        return [sh, (side * 150, -395), (side * 210, -470 + beat * 1.6)]
    return [sh, (side * 128, -385), (side * (112 + sway * 0.4), -262 + sway)]


def draw_character(ctx, c, x, y, face, t, emo, gesture, mouth, talking, seed):
    R = 142
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(c["size"], c["size"])
    ctx.save()
    ctx.scale(1, 0.16)
    glow(ctx, 0, 0, 230, (0, 0, 0), 0.5)
    ctx.restore()
    breath = math.sin(t * 2.4 + seed) * 5
    hop = abs(math.sin(t * 9)) * (9 if talking else 0)
    shake = math.sin(t * 45) * (4 if emo in ("aengstlich", "wuetend") else 0)
    # Beine
    for s in (-1, 1):
        limb(ctx, [(s * 42, -250), (s * 52, -125), (s * 56, -14)], 13, (0.24, 0.26, 0.34))
        circ(ctx, s * 56 + face * 16, -12, 44, (0.22, 0.22, 0.27), 7, 20)
    ctx.translate(shake, breath * 0.6 - hop)
    arms = [(s, arm_points(gesture, s, face, t + seed, talking)) for s in (-1, 1)]
    over = gesture in ("arme_verschraenkt", "facepalm", "denken")
    sleeve = shade(c["outfit"], 0.88)

    def draw_arm(p):
        limb(ctx, p, 20, sleeve)
        circ(ctx, p[2][0], p[2][1], 25, (1, 1, 1), 8)

    if not over:
        for s, p in arms:
            if s != face:
                draw_arm(p)
    # Koerper
    ctx.move_to(-84, -520)
    ctx.curve_to(-60, -556, 60, -556, 84, -520)
    ctx.curve_to(110, -430, 112, -320, 106, -236)
    ctx.curve_to(60, -216, -60, -216, -106, -236)
    ctx.curve_to(-112, -320, -110, -430, -84, -520)
    ctx.close_path()
    paint(ctx, c["outfit"], 10)
    if c["extra"] == "krawatte":
        poly(ctx, [(-34, -545), (34, -545), (0, -500)], (1, 1, 1), 6)
        poly(ctx, [(-14, -512), (14, -512), (24, -370), (0, -335), (-24, -370)], COLORS["rot"] if c["outfit"] != COLORS["rot"] else COLORS["schwarz"], 6)
    elif c["extra"] == "kochmuetze":
        for yy in (-470, -410, -350):
            circ(ctx, 0, yy, 9, INK, 0)
    else:
        ctx.arc(0, -548, 40, 0.15 * math.pi, 0.85 * math.pi)
        rgb(ctx, shade(c["outfit"], 0.7))
        ctx.set_line_width(9)
        ctx.stroke()
    if not over:
        for s, p in arms:
            if s == face:
                draw_arm(p)
    # Kopf
    ctx.save()
    ctx.translate(0, -538 - R * 0.86 + breath * 0.5)
    tilt = {"traurig": 0.07, "frech": -0.07, "genervt": 0.04}.get(emo, 0) * face
    ctx.rotate(tilt + math.sin(t * 6 + seed) * (0.028 if talking else 0.008))
    draw_hair_back(ctx, c, R)
    circ(ctx, 0, 0, R, (1, 1, 1), 11, R * 0.98)
    draw_face(ctx, c, R, emo, mouth, ((t + seed * 1.7) % 3.4) < 0.12, t, face)
    if c["extra"] not in ("kappe",):
        draw_hair_front(ctx, c, R)
    draw_extra_top(ctx, c, R)
    ctx.restore()
    if over:
        for s, p in arms:
            draw_arm(p)
    ctx.restore()


# ---------------------------------------------------------------- Untertitel

def split_text(text, limit=38):
    """Teilt erst an Satzzeichen, lange Teile dann in gleich grosse Haeppchen."""
    clauses, cur = [], []
    for w in text.split():
        cur.append(w)
        n = len(" ".join(cur))
        if w[-1] in ".!?…:" or (w[-1] in ",;–" and n > 14):
            clauses.append(cur)
            cur = []
    if cur:
        clauses.append(cur)
    parts = []
    for c in clauses:
        full = len(" ".join(c))
        k = math.ceil(full / limit)
        chunk = []
        for w in c:
            if chunk and k > 1 and len(" ".join(chunk + [w])) > full / k + 5:
                parts.append(" ".join(chunk))
                chunk = []
            chunk.append(w)
        parts.append(" ".join(chunk))
    return parts


def wrap(ctx, text, maxw):
    lines, cur = [], ""
    for w in text.split():
        test = (cur + " " + w).strip()
        if cur and ctx.text_extents(test).width > maxw:
            lines.append(cur)
            cur = w
        else:
            cur = test
    return lines + [cur]


def text_block(ctx, text, cy, size, fill, maxw=880, outline=20):
    ctx.select_font_face(FONT)
    ctx.set_font_size(size)
    lines = wrap(ctx, text, maxw)
    y = cy - (len(lines) - 1) * size * 0.58 + size * 0.35
    for l in lines:
        e = ctx.text_extents(l)
        ctx.move_to(W / 2 - e.width / 2 - e.x_bearing, y)
        ctx.text_path(l)
        rgb(ctx, (0, 0, 0))
        ctx.set_line_width(outline)
        ctx.stroke_preserve()
        rgb(ctx, fill)
        ctx.fill()
        y += size * 1.16


# ---------------------------------------------------------------- Musik und Geraeusche

def tone(f, d, decay, kind="sin"):
    t = np.arange(int(d * SR)) / SR
    x = np.sin(2 * np.pi * f * t)
    if kind == "zupf":
        x = x + 0.5 * np.sin(4 * np.pi * f * t) * np.exp(-t * 14) + 0.25 * np.sin(6 * np.pi * f * t) * np.exp(-t * 22)
    return x * np.exp(-t * decay) * np.minimum(1, t * 250)


def add(buf, x, at, g):
    i = int(at * SR)
    n = min(len(x), len(buf) - i)
    if n > 0 and i >= 0:
        buf[i:i + n] += x[:n] * g


def make_music(mood, total):
    buf = np.zeros(int(total * SR) + SR)
    midi = lambda n: 440 * 2 ** ((n - 69) / 12)
    rnd = random.Random(4)
    if mood in ("lustig", "ruhig"):
        beat = 60 / (118 if mood == "lustig" else 84)
        chords = [(48, 52, 55), (57, 60, 64), (53, 57, 60), (55, 59, 62)]
        i, t = 0, 0.0
        while t < total:
            ch = chords[(i // 4) % 4]
            add(buf, tone(midi(ch[0] - 12), 0.6, 6, "zupf"), t, 0.55 if i % 2 == 0 else 0.0)
            if i % 2 == 1:
                for n in ch:
                    add(buf, tone(midi(n + 12), 0.35, 12, "zupf"), t, 0.20)
            if rnd.random() < 0.55:
                add(buf, tone(midi(rnd.choice(ch) + 24), 0.4, 9, "zupf"), t + beat / 2, 0.16)
            i += 1
            t += beat
    else:
        low = 36 if mood == "spannend" else 33
        n = len(buf)
        tt = np.arange(n) / SR
        for f, g in ((midi(low), 0.35), (midi(low + 7), 0.16), (midi(low + (12 if mood == "spannend" else 13)), 0.12)):
            buf += np.sin(2 * np.pi * f * tt + 0.6 * np.sin(2 * np.pi * 0.2 * tt)) * g * (0.75 + 0.25 * np.sin(2 * np.pi * 0.11 * tt))
        step, t, i = (0.5 if mood == "spannend" else 1.0), 0.0, 0
        while t < total:
            add(buf, tone(midi(low + 12 + (0, 0, 3, 0, 0, 0, 1, 0)[i % 8]), 0.4, 9, "zupf"), t, 0.40)
            if i % 8 == 5:
                add(buf, tone(midi(low + 36 + rnd.choice((0, 1, 3, 7))), 1.4, 3), t, 0.10)
            i += 1
            t += step
    return buf / (np.max(np.abs(buf)) + 1e-9)


def make_sound(name):
    if name == "boom":
        t = np.arange(int(1.1 * SR)) / SR
        return np.sin(2 * np.pi * (42 * t + 22 * (1 - np.exp(-t * 9)))) * np.exp(-t * 4) * 0.9
    if name == "ding":
        return tone(1318, 1.0, 5) * 0.35 + tone(2637, 1.0, 8) * 0.15
    if name == "plopp":
        t = np.arange(int(0.12 * SR)) / SR
        return np.sin(2 * np.pi * (380 * t + 2600 * t * t)) * np.exp(-t * 28) * 0.5
    if name == "tusch":
        b = np.zeros(int(1.2 * SR))
        for at, ns in ((0, (60, 64)), (0.16, (60, 64)), (0.32, (67, 72, 76))):
            for n in ns:
                add(b, tone(440 * 2 ** ((n - 69) / 12), 0.8, 4, "zupf"), at, 0.22)
        return b
    t = np.arange(int(0.28 * SR)) / SR  # Wischer beim Ortswechsel
    noise = np.random.default_rng(1).normal(size=len(t))
    noise = np.convolve(noise, np.ones(14) / 14, "same")
    return noise * np.sin(np.pi * t / 0.28) ** 2 * 0.5


# ---------------------------------------------------------------- Ablauf

def positions(ids, chars):
    n = len(ids)
    xs = {1: [540], 2: [310, 770], 3: [215, 540, 865]}.get(n) or [130 + i * 820 / (n - 1) for i in range(n)]
    return {cid: (xs[i], 1450 - (30 if n >= 3 and i == 1 else 0)) for i, cid in enumerate(ids)}


def build_timeline(story):
    """Vertont alle Zeilen und legt Kameraeinstellungen fest."""
    t, shots, voice_parts, sounds = 0.25, [], [], []
    n = 0
    for si, sc in enumerate(story["scenes"]):
        if si > 0:
            sounds.append((t - 0.12, "wisch"))
        for li, l in enumerate(sc["lines"]):
            vk = "erzaehler" if l["speaker"] == "erzaehler" else story["chars"][l["speaker"]]["voice"]
            path = f"{OUT}/v{n}." + ("wav" if TEST_VOICE else "mp3")
            synth(l["text"], vk, path)
            a = load_audio(path)
            d = len(a) / SR
            gap = 0.42 if li == len(sc["lines"]) - 1 else 0.16
            voice_parts.append((t, a))
            if l["sound"] != "keins":
                sounds.append((t + d if l["sound"] in ("boom", "tusch") else t, l["sound"]))
                gap = max(gap, 0.55)
            hop = SR // FPS
            env = np.array([math.sqrt(float(np.mean(a[i:i + hop] ** 2))) for i in range(0, len(a), hop)])
            env = np.clip(env / (np.percentile(env, 92) + 1e-6), 0, 1)
            parts = split_text(l["text"])
            weights = np.array([len(p) + 4 for p in parts], float)
            edges = np.concatenate([[0], np.cumsum(weights) / weights.sum()]) * d
            start = shots[-1]["end"] if shots else 0.0
            end = t + d + gap
            wide = li == 0 or l["speaker"] == "erzaehler"
            base = {"scene": si, "line": l, "env": env, "voice_at": t,
                    "subs": [(t + edges[k], t + edges[k + 1] + (0.12 if k == len(parts) - 1 else 0), parts[k]) for k in range(len(parts))]}
            # Lange Zeilen in zwei Einstellungen teilen, damit oefter geschnitten wird
            if end - start > 3.6 and len(parts) > 1:
                k = min(range(1, len(parts)), key=lambda q: abs(edges[q] - d / 2))
                cut = t + edges[k]
                shots.append(dict(base, start=start, end=cut, view="wide" if wide else "close"))
                other = "close" if wide and l["speaker"] != "erzaehler" else ("wide" if not wide else "group")
                shots.append(dict(base, start=cut, end=end, view=other))
            else:
                shots.append(dict(base, start=start, end=end, view="wide" if wide else "close"))
            t = end
            n += 1
            print(f"Zeile {n}: {d:.1f}s", flush=True)
    shots[-1]["end"] += 0.7
    return shots, voice_parts, sounds, shots[-1]["end"]


def make_audio(story, voice_parts, sounds, total):
    n = int(total * SR)
    voice = np.zeros(n + SR)
    for at, a in voice_parts:
        add(voice, a, at, 1.0)
    fx = np.zeros(n + SR)
    for at, name in sounds:
        add(fx, make_sound(name), max(0, at), 0.55)
    music = make_music(story["music"], total)[:n]
    # Musik leiser machen, solange jemand spricht
    env = np.abs(voice[:n])
    k = int(0.25 * SR)
    c = np.cumsum(np.concatenate([np.zeros(k), env, np.zeros(k)]))
    level = (c[2 * k:] - c[:-2 * k])[:n] / (2 * k)
    duck = 1 - 0.55 * np.clip(level / 0.05, 0, 1)
    fade = np.minimum(1, (total - np.arange(n) / SR) / 0.8).clip(0, 1)
    mix = voice[:n] + fx[:n] + music * duck * 0.13 * fade
    mix = np.tanh(mix * 1.1) * 0.9
    with wave.open(f"{OUT}/mix.wav", "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(SR)
        f.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())


def ease(u):
    return u * u * (3 - 2 * u)


def draw_frame(ctx, story, shot, t):
    sc = story["scenes"][shot["scene"]]
    line_, sp = shot["line"], shot["line"]["speaker"]
    pos = positions(sc["ids"], story["chars"])
    u = (t - shot["start"]) / max(0.01, shot["end"] - shot["start"])
    if shot["view"] == "close" and sp in pos:
        px, py = pos[sp]
        s = story["chars"][sp]["size"]
        zoom = (1.62 if s == 1 else 1.95) + 0.08 * ease(u)
        fx, fy = px, py - 560 * s
        ty = 860
    elif shot["view"] == "group":
        zoom, fx, fy, ty = 1.16 + 0.04 * u, 540, 1010, 960
    else:
        zoom, fx, fy, ty = (1.16 if len(sc["ids"]) < 3 else 1.05) + 0.05 * u, 540, 1040, 985
    if t - shot["start"] < 0.14:  # kleiner Schnitt-Impuls
        zoom *= 1 + 0.035 * (1 - (t - shot["start"]) / 0.14)
    if line_["sound"] == "boom" and 0 < t - shot["subs"][-1][1] + 0.12 < 0.35:
        fx += math.sin(t * 90) * 12
    # Hintergrund bewegt sich etwas weniger als die Figuren (Tiefe)
    bz = 1 + (zoom - 1) * 0.62
    bg = background(sc["place"], sc["light"], shot["view"] == "close")
    ctx.save()
    bx = min(max(W / 2 - fx * bz, W - W * bz), 0)
    by = min(max(ty - fy * bz, H - H * bz), 0)
    ctx.translate(bx, by)
    ctx.scale(bz / BG_SCALE, bz / BG_SCALE)
    ctx.set_source_surface(bg, 0, 0)
    ctx.get_source().set_filter(cairo.FILTER_BILINEAR)
    ctx.paint()
    ctx.restore()
    ctx.save()
    ctx.translate(W / 2, ty)
    ctx.scale(zoom, zoom)
    ctx.translate(-fx, -fy)
    fi = int((t - shot["voice_at"]) * FPS)
    talk = 0 <= fi < len(shot["env"])
    react = {"wuetend": "aengstlich", "schock": "schock", "traurig": "traurig", "froh": "froh", "aengstlich": "aengstlich", "frech": "genervt"}.get(line_["emotion"], "neutral")
    order = sorted(sc["ids"], key=lambda i: (i == sp, pos[i][1]))
    for cid in order:
        x, y = pos[cid]
        i = sc["ids"].index(cid)
        if cid == sp:
            others = [pos[o][0] for o in sc["ids"] if o != cid]
            face = 1 if not others or sum(others) / len(others) > x else -1
            m = float(shot["env"][fi]) if talk else 0.0
            draw_character(ctx, story["chars"][cid], x, y, face, t, line_["emotion"], line_["gesture"], m, talk, i * 2.1)
        else:
            face = 1 if (pos[sp][0] if sp in pos else 540.1) > x else -1
            draw_character(ctx, story["chars"][cid], x, y, face, t, react, "ruhig", 0, False, i * 2.1)
    ctx.restore()
    tint = LIGHTS[sc["light"]]
    if tint:  # Figuren nur leicht einfaerben, der Hintergrund ist es schon
        tint = tuple(1 - (1 - v) * 0.30 for v in tint)
        pulse = 0.12 * math.sin(t * 6) if sc["light"] == "alarm" else 0
        ctx.save()
        ctx.set_operator(cairo.OPERATOR_MULTIPLY)
        ctx.set_source_rgb(tint[0], min(1, tint[1] + pulse), min(1, tint[2] + pulse))
        ctx.paint()
        ctx.restore()
    g = cairo.RadialGradient(W / 2, H * 0.45, 620, W / 2, H * 0.45, 1250)
    g.add_color_stop_rgba(0, 0, 0, 0, 0)
    g.add_color_stop_rgba(1, 0, 0, 0, 0.42)
    ctx.set_source(g)
    ctx.paint()
    # Titel in den ersten Sekunden
    if story["headline"] and t < 2.8:
        a = min(1, t / 0.18) if t < 2.5 else (2.8 - t) / 0.3
        ctx.push_group()
        ctx.select_font_face(FONT)
        ctx.set_font_size(78)
        ls = wrap(ctx, story["headline"], 780)
        hh = len(ls) * 92 + 56
        box(ctx, 110, 205, 860, hh, (1.0, 0.85, 0.20), 30, 10)
        for k, l in enumerate(ls):
            e = ctx.text_extents(l)
            ctx.move_to(540 - e.width / 2 - e.x_bearing, 205 + 28 + 72 + k * 92)
            rgb(ctx, INK)
            ctx.show_text(l)
        ctx.pop_group_to_source()
        ctx.paint_with_alpha(max(0, a))
    for a, b, txt in shot["subs"]:
        if a <= t < b:
            col = (1, 1, 1) if sp == "erzaehler" else (1.0, 0.92, 0.35)
            grow = 0.90 + 0.10 * min(1, (t - a) / 0.09)
            text_block(ctx, txt, 1545, 74 * grow, col)


def main():
    story = load_story()
    shots, voice_parts, sounds, total = build_timeline(story)
    make_audio(story, voice_parts, sounds, total)
    print(f"Laenge {total:.1f}s, {len(shots)} Einstellungen", flush=True)
    ff = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
         "-i", f"{OUT}/mix.wav", "-af", "loudnorm=I=-14:TP=-1.5:LRA=9", "-ar", "44100", "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
         "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", "-shortest", f"{OUT}/video.mp4"],
        stdin=subprocess.PIPE)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H)
    ctx = cairo.Context(surf)
    ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    k, frames, t0 = 0, int(total * FPS), time.time()
    for f in range(frames):
        t = f / FPS
        while k < len(shots) - 1 and t >= shots[k]["end"]:
            k += 1
        draw_frame(ctx, story, shots[k], t)
        surf.flush()
        ff.stdin.write(surf.get_data())
        if f % 300 == 0:
            print(f"Bild {f}/{frames}", flush=True)
    ff.stdin.close()
    if ff.wait() != 0:
        sys.exit("ffmpeg ist fehlgeschlagen")
    print(f"Fertig in {time.time() - t0:.0f}s:", os.path.getsize(f"{OUT}/video.mp4"), "Bytes")


if __name__ == "__main__":
    main()
