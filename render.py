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
from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, SR = 1080, 1920, 30, 44100
OUT = "out"
INK = (0.16, 0.10, 0.17)
FONT = "Lato Black"
TEST_VOICE = os.environ.get("TEST_VOICE") == "1"  # nur zum Testen ohne Internet
os.makedirs(OUT, exist_ok=True)


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)


# ---------------------------------------------------------------- Eingabe

# Stimme: (Name, Tempo in %, Tonhoehe in Hz, Ersatz). Die "Multilingual"-Stimmen klingen am natuerlichsten.
VOICES = {
    "mann_1": ("de-DE-FlorianMultilingualNeural", 8, 0, "de-DE-ChristophNeural"),
    "mann_2": ("de-DE-ChristophNeural", 8, 0, "de-DE-KillianNeural"),
    "mann_3": ("de-DE-KillianNeural", 8, 0, "de-DE-ChristophNeural"),
    "mann_tief": ("en-US-BrianMultilingualNeural", 4, -14, "de-DE-ChristophNeural"),
    "frau_1": ("de-DE-SeraphinaMultilingualNeural", 8, 0, "de-DE-TanjaNeural"),
    "frau_2": ("en-US-AvaMultilingualNeural", 8, 0, "de-DE-TanjaNeural"),
    "frau_3": ("de-DE-TanjaNeural", 8, 0, "de-DE-TanjaNeural"),
    "kind": ("en-US-AvaMultilingualNeural", 10, 48, "de-DE-TanjaNeural"),
    "oma": ("de-DE-KatjaNeural", -6, -12, "de-DE-TanjaNeural"),
    "erzaehler": ("de-DE-ConradNeural", 10, 0, "de-DE-ChristophNeural"),
}
# Betonung je Gefuehl: Tempo, Tonhoehe, Lautstaerke
MOOD = {"neutral": (0, 0, 0), "froh": (4, 10, 5), "wuetend": (8, 6, 25), "traurig": (-12, -8, -8), "schock": (8, 18, 20),
        "genervt": (-6, -6, 0), "aengstlich": (8, 12, -5), "frech": (-2, 4, 0)}
SWAP = {"mann": ["mann_1", "mann_2", "mann_3", "mann_tief"], "frau": ["frau_1", "frau_2", "frau_3"]}
COLORS = {
    "rot": (0.88, 0.22, 0.22), "blau": (0.20, 0.43, 0.85), "gruen": (0.20, 0.62, 0.38),
    "gelb": (0.97, 0.76, 0.18), "lila": (0.52, 0.32, 0.78), "orange": (0.95, 0.50, 0.16),
    "rosa": (0.95, 0.52, 0.68), "schwarz": (0.20, 0.21, 0.25), "weiss": (0.95, 0.95, 0.97),
    "grau": (0.55, 0.58, 0.63), "braun": (0.47, 0.30, 0.19), "blond": (0.95, 0.80, 0.42),
    "tuerkis": (0.15, 0.66, 0.68),
}
HAIR = ["kurz", "lang", "stachelig", "locken", "zopf", "dutt", "glatze", "bob", "afro", "iro", "scheitel", "pony"]
KINDS = ["mensch", "hund", "katze", "alien", "roboter", "zombie"]
SKINS = {"mensch": (1, 1, 1), "hund": (0.80, 0.58, 0.38), "katze": (0.98, 0.72, 0.38), "alien": (0.62, 0.90, 0.52),
         "roboter": (0.78, 0.83, 0.88), "zombie": (0.72, 0.84, 0.66)}
TONES = [(1.0, 0.90, 0.80), (0.98, 0.84, 0.72), (0.93, 0.75, 0.60), (0.80, 0.60, 0.45), (0.60, 0.42, 0.31)]
PATTERNS = ["uni", "uni", "streifen", "punkte", "kapuze", "hemd", "jacke", "ringel"]
EXTRAS = ["keins", "brille", "sonnenbrille", "bart", "schnurrbart", "krawatte", "kappe", "krone", "schleife", "kochmuetze"]
EMOTIONS = ["neutral", "froh", "wuetend", "traurig", "schock", "genervt", "aengstlich", "frech"]
GESTURES = ["ruhig", "zeigen", "schulterzucken", "haende_hoch", "winken", "facepalm", "arme_verschraenkt", "denken"]
PLACES = ["wohnzimmer", "kueche", "restaurant", "klassenzimmer", "buero", "strasse", "wald", "labor", "supermarkt", "schlafzimmer",
          "strand", "weltraum", "keller", "krankenhaus"]
LIGHTS = {
    "normal": None, "warm": (1.0, 0.86, 0.68), "nacht": (0.72, 0.77, 1.0),
    "alarm": (1.0, 0.42, 0.40), "gruselig": (0.68, 0.86, 0.70), "gold": (1.0, 0.90, 0.55),
}
ACTIONS = ["huepfen", "naeherkommen", "zurueckweichen", "auf_und_ab", "umfallen", "tanzen", "schuetteln", "werfen", "geben",
           "halten", "essen", "telefonieren", "zittern", "drehen", "stampfen", "wegrennen", "ducken", "stehen"]
SOUNDS = ["keins", "boom", "ding", "plopp", "tusch"]


def pick(value, allowed, default):
    v = str(value or "").strip().lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"), (" ", "_")):
        v = v.replace(a, b)
    return v if v in allowed else default


# Feste Serienfiguren: sehen in jedem Video gleich aus und klingen gleich
CAST = {
    "jonas": dict(hair="stachelig", hair_color="braun", outfit_color="gelb", extra="keins", size="erwachsen", voice="mann_1", kind="mensch"),
    "mila": dict(hair="dutt", hair_color="schwarz", outfit_color="tuerkis", extra="brille", size="erwachsen", voice="frau_1", kind="mensch"),
    "tarek": dict(hair="scheitel", hair_color="schwarz", outfit_color="gruen", extra="bart", size="erwachsen", voice="mann_2", kind="mensch"),
    "oma gerda": dict(hair="locken", hair_color="grau", outfit_color="lila", extra="brille", size="erwachsen", voice="oma", kind="mensch"),
    "herr pohl": dict(hair="glatze", hair_color="grau", outfit_color="braun", extra="krawatte", size="erwachsen", voice="mann_tief", kind="mensch"),
}


def clean_id(v):
    """Gleicht Schreibweisen an: herrpohl, Herr_Pohl und "herr pohl" sind dieselbe Figur."""
    v = " ".join(str(v or "").replace("_", " ").replace("-", " ").split()).lower()
    return next((k for k in CAST if k.replace(" ", "") == v.replace(" ", "")), v)


def variety(seed, c, kind):
    """Gibt jeder Figur feste eigene Merkmale, damit keine zwei gleich aussehen."""
    rnd = random.Random(seed)
    if c["hair"] == "kurz":
        c["hair"] = rnd.choice(["kurz", "scheitel", "pony"])
    elif c["hair"] == "lang":
        c["hair"] = rnd.choice(["lang", "bob"])
    elif c["hair"] == "locken":
        c["hair"] = rnd.choice(["locken", "afro"])
    c["head"] = rnd.choice([(1, 1), (1.09, 0.94), (0.92, 1.08), (1.04, 1.03), (0.95, 0.97), (0.88, 1.02)])
    c["build"] = rnd.choice([0.84, 0.92, 1.0, 1.08, 1.22])
    c["size"] *= rnd.uniform(0.92, 1.06)
    c["pattern"] = "uni" if c["extra"] in ("krawatte", "kochmuetze") else rnd.choice(PATTERNS)
    c["accent"] = rnd.choice([(1, 1, 1), shade(c["outfit"], 0.62), shade(c["outfit"], 1.35), COLORS["gelb"], COLORS["schwarz"]])
    c["pants"] = rnd.choice([(0.24, 0.26, 0.34), (0.22, 0.32, 0.52), (0.40, 0.31, 0.24), (0.34, 0.36, 0.38), (0.30, 0.22, 0.36)])
    c["shoes"] = rnd.choice([(0.22, 0.22, 0.27), (0.85, 0.25, 0.25), (0.95, 0.95, 0.97), (0.45, 0.30, 0.20)])
    if kind == "mensch":
        c["skin"] = rnd.choice(TONES)
    c["freckles"] = kind == "mensch" and rnd.random() < 0.25
    c["brow"] = rnd.choice([8, 11, 15])


def load_story():
    raw = json.loads(os.environ["PAYLOAD"])
    chars = {}
    listed = [c for c in raw.get("characters") or [] if str(c.get("id") or "").strip().lower() not in ("erzaehler", "erzähler")]
    used = set()
    listed.sort(key=lambda c: clean_id(c.get("id")) not in CAST)  # Serienfiguren zuerst
    for i, c in enumerate(listed[:5]):
        cid = clean_id(c.get("id") or c.get("name") or f"f{i}")
        c = {**c, **CAST.get(cid, {})}
        col = pick(c.get("outfit_color"), COLORS, ["blau", "rot", "gruen", "lila", "orange"][i])
        if col in used and cid not in CAST:
            col = next(k for k in ("blau", "rot", "gruen", "gelb", "lila", "orange", "tuerkis") if k not in used)
        used.add(col)
        kind = pick(c.get("kind"), KINDS, "mensch")
        chars[cid] = {
            "id": cid, "kind": kind, "skin": SKINS[kind],
            "hair": pick(c.get("hair"), HAIR, HAIR[i % len(HAIR)]),
            "hair_color": COLORS[pick(c.get("hair_color"), COLORS, "braun")],
            "outfit": COLORS[col],
            "extra": pick(c.get("extra"), EXTRAS, "keins"),
            "size": 0.70 if pick(c.get("size"), ["kind", "erwachsen"], "erwachsen") == "kind" else 1.0,
            "voice": pick(c.get("voice"), VOICES, ["mann_1", "frau_1", "mann_2", "frau_2", "kind"][i]),
        }
        variety(cid if cid in CAST else f"{raw.get('headline')}-{cid}", chars[cid], kind)
    taken = set()
    for c in chars.values():  # jede Figur bekommt eine eigene Stimme
        if c["voice"] in taken:
            pool = SWAP.get(c["voice"].split("_")[0], [])
            c["voice"] = next((v for v in pool if v not in taken), c["voice"])
        taken.add(c["voice"])
    if not chars:
        raise SystemExit("Keine Figuren (characters) in den Daten")
    scenes = []
    for s in raw.get("scenes") or []:
        ids = [clean_id(x) for x in s.get("characters") or []]
        ids = [x for x in dict.fromkeys(ids) if x in chars][:3]
        lines = []
        for l in s.get("lines") or []:
            text = " ".join(str(l.get("text") or "").split())
            if not text:
                continue
            sp = clean_id(l.get("speaker"))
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
                "emoji": str(l.get("emoji") or "").strip(),
                "action": pick(l.get("action"), ACTIONS, ""),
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
    if scenes[-1]["lines"][-1]["sound"] == "keins":
        scenes[-1]["lines"][-1]["sound"] = "tusch"
    return {"headline": str(raw.get("headline") or "").strip(), "chars": chars, "scenes": scenes,
            "accent": random.Random(str(raw.get("headline"))).choice([(1.0, 0.84, 0.16), (0.36, 0.92, 0.62), (0.30, 0.86, 1.0), (1.0, 0.56, 0.36), (1.0, 0.52, 0.76)]),
            "music": pick(raw.get("music"), ["lustig", "spannend", "gruselig", "ruhig"], "lustig")}


# ---------------------------------------------------------------- Sprache

_dead = set()


async def edge_say(text, voice, rate, pitch, vol, path):
    import edge_tts
    await edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz", volume=f"{vol:+d}%").save(path)


def synth(text, voice_key, path, emotion="neutral"):
    voice, rate, pitch, spare = VOICES[voice_key]
    dr, dp, dv = MOOD[emotion]
    if TEST_VOICE:
        p = {"kind": "80", "frau_1": "62", "frau_2": "68", "oma": "50", "mann_tief": "15"}.get(voice_key, "35")
        run(["espeak-ng", "-v", "de", "-s", "175", "-p", p, "-w", path, text])
        return
    for attempt in range(8):
        v = spare if voice in _dead else voice
        try:
            asyncio.run(edge_say(text, v, rate + dr, pitch + dp, dv, path))
            if os.path.getsize(path) > 1000:
                return
        except Exception as e:
            print("Stimme fehlgeschlagen, neuer Versuch:", v, e, flush=True)
        if attempt == 2:
            _dead.add(voice)
        time.sleep(2 * (attempt + 1))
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


def p_strand(ctx):
    p_himmel(ctx, (0.30, 0.68, 0.92), (0.96, 0.90, 0.74))
    box(ctx, -200, 900, W + 400, 330, (0.16, 0.56, 0.74), 0)
    for y in (960, 1030, 1110):
        for x in range(-40, 1150, 170):
            ctx.arc(x + (y % 90), y, 34, 0.15 * math.pi, 0.85 * math.pi)
            rgb(ctx, (0.75, 0.92, 0.97))
            ctx.set_line_width(7)
            ctx.stroke()
    box(ctx, -200, 1190, W + 400, 900, (0.96, 0.84, 0.58), 0)
    line(ctx, [(170, 1300), (205, 640)], 26, (0.55, 0.38, 0.24))
    for a in (-2.7, -2.1, -1.2, -0.5, 0.1):
        ctx.save()
        ctx.translate(205, 640)
        ctx.rotate(a)
        circ(ctx, 120, 0, 125, (0.22, 0.62, 0.36), 6, 30)
        ctx.restore()
    line(ctx, [(900, 1290), (900, 760)], 14)
    ctx.new_sub_path()
    ctx.arc(900, 860, 190, math.pi, 0)
    ctx.close_path()
    paint(ctx, COLORS["rot"], 8)
    poly(ctx, [(840, 860), (960, 860), (900, 672)], (1, 1, 1), 6)


def p_himmel(ctx, top, bottom):
    g = cairo.LinearGradient(0, 0, 0, FLOOR)
    g.add_color_stop_rgb(0, *top)
    g.add_color_stop_rgb(1, *bottom)
    ctx.set_source(g)
    ctx.rectangle(-200, -200, W + 400, FLOOR + 200)
    ctx.fill()
    if NIGHT:
        night_sky(ctx)
    else:
        circ(ctx, 760, 330, 80, (1, 0.92, 0.50), 0)


def p_weltraum(ctx):
    room(ctx, (0.34, 0.38, 0.54), (0.42, 0.46, 0.58), tiles=True)
    box(ctx, 90, 330, 900, 560, (0.70, 0.74, 0.84), 90, 9)
    ctx.save()
    rrect(ctx, 130, 370, 820, 480, 60)
    rgb(ctx, (0.05, 0.05, 0.14))
    ctx.fill_preserve()
    ctx.clip()
    rnd = random.Random(6)
    for _ in range(90):
        circ(ctx, rnd.uniform(130, 950), rnd.uniform(370, 850), rnd.uniform(2, 5), (1, 1, 0.92), 0)
    circ(ctx, 720, 760, 210, (0.24, 0.52, 0.86), 6)
    circ(ctx, 660, 700, 74, (0.36, 0.72, 0.44), 0, 48)
    circ(ctx, 800, 780, 60, (0.36, 0.72, 0.44), 0, 40)
    circ(ctx, 300, 500, 58, (0.92, 0.60, 0.36), 6)
    line(ctx, [(205, 520), (395, 480)], 12, (0.98, 0.84, 0.60))
    ctx.restore()
    rrect(ctx, 130, 370, 820, 480, 60)
    paint(ctx, None, 8)
    box(ctx, 60, 980, 960, 210, (0.56, 0.60, 0.72), 30)
    cs = [COLORS[k] for k in ("rot", "gelb", "gruen", "tuerkis")]
    for i in range(9):
        circ(ctx, 130 + i * 102, 1040, 22, cs[i % 4], 5)
        box(ctx, 104 + i * 102, 1096, 54, 40, cs[(i + 2) % 4], 8, 5)


def p_keller(ctx):
    room(ctx, (0.50, 0.46, 0.46), (0.40, 0.38, 0.38))
    for y in range(20, 1200, 90):
        for x in range(-100 + (y // 90 % 2) * 80, 1100, 160):
            box(ctx, x, y, 152, 82, (0.56, 0.44, 0.40) if (x * 7 + y) % 5 else (0.62, 0.48, 0.42), 6, 4)
    box(ctx, -40, 150, 1160, 46, (0.60, 0.64, 0.68), 20)
    line(ctx, [(540, -100), (540, 330)], 6)
    glow(ctx, 540, 380, 420, (1, 0.88, 0.5), 0.6)
    circ(ctx, 540, 370, 36, (1, 0.94, 0.6))
    box(ctx, 60, 900, 240, 330, (0.62, 0.44, 0.28), 4)
    line(ctx, [(60, 900), (300, 1230)], 7)
    line(ctx, [(300, 900), (60, 1230)], 7)
    box(ctx, 90, 720, 190, 180, (0.76, 0.58, 0.38), 4)
    box(ctx, 800, 640, 230, 590, (0.36, 0.26, 0.22), 6)
    circ(ctx, 840, 950, 14, (0.9, 0.75, 0.3))


def p_krankenhaus(ctx):
    room(ctx, (0.82, 0.93, 0.93), (0.78, 0.84, 0.86), tiles=True)
    window(ctx, 90, 410, 280, 340)
    box(ctx, 470, 380, 150, 150, (1, 1, 1), 16)
    box(ctx, 526, 402, 38, 106, COLORS["rot"], 4, 0)
    box(ctx, 492, 436, 106, 38, COLORS["rot"], 4, 0)
    box(ctx, 760, 460, 250, 190, (0.12, 0.18, 0.24), 14)
    line(ctx, [(780, 560), (840, 560), (862, 500), (892, 610), (916, 560), (990, 560)], 7, (0.40, 0.95, 0.60))
    line(ctx, [(885, 650), (885, 1230)], 14)
    box(ctx, 90, 960, 620, 110, (1, 1, 1), 26)
    box(ctx, 80, 1030, 640, 90, (0.42, 0.72, 0.84), 16)
    box(ctx, 110, 900, 180, 90, (0.97, 0.97, 1), 30)
    for x in (120, 680):
        line(ctx, [(x, 1120), (x, 1220)], 14)
        circ(ctx, x, 1222, 18, (0.3, 0.3, 0.35))
    box(ctx, 56, 860, 30, 330, (0.7, 0.75, 0.8), 8)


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
    ctx.set_line_width(lw + 11)
    ctx.stroke()
    smooth(pts, ctx)
    rgb(ctx, c)
    ctx.set_line_width(lw)
    ctx.stroke()


def draw_hair_back(ctx, c, R):
    h, col, k = c["hair"], c["hair_color"], c["kind"]
    if k == "katze":
        for s in (-1, 1):
            poly(ctx, [(s * R * 0.92, -R * 0.35), (s * R * 0.86, -R * 1.42), (s * R * 0.18, -R * 0.92)], c["skin"], 10)
            poly(ctx, [(s * R * 0.80, -R * 0.62), (s * R * 0.78, -R * 1.18), (s * R * 0.42, -R * 0.90)], COLORS["rosa"], 0)
    if k == "alien":
        for s in (-1, 1):
            line(ctx, [(s * R * 0.35, -R * 0.9), (s * R * 0.62, -R * 1.5)], 10)
            circ(ctx, s * R * 0.62, -R * 1.52, R * 0.14, COLORS["rosa"], 8)
    if k == "roboter":
        line(ctx, [(0, -R * 0.9), (0, -R * 1.42)], 10)
        circ(ctx, 0, -R * 1.45, R * 0.15, COLORS["rot"], 8)
        for s in (-1, 1):
            box(ctx, s * R * 1.08 - R * 0.13, -R * 0.25, R * 0.26, R * 0.5, shade(c["skin"], 0.7), 8, 8)
    if k not in ("mensch", "zombie"):
        return
    if h == "lang":
        box(ctx, -R * 1.10, -R * 0.70, R * 2.20, R * 2.05, col, R * 0.7, 9)
    elif h == "locken":
        for a in range(-215, 36, 25):
            circ(ctx, math.cos(math.radians(a)) * R * 1.02, math.sin(math.radians(a)) * R * 1.0, R * 0.36, col, 9)
    elif h == "zopf":
        circ(ctx, -R * 1.12, R * 0.15, R * 0.26, col, 9, R * 0.66)
    elif h == "dutt":
        circ(ctx, 0, -R * 1.22, R * 0.40, col, 9)
    elif h == "bob":
        box(ctx, -R * 1.16, -R * 0.80, R * 2.32, R * 1.52, col, R * 0.6, 9)
    elif h == "afro":
        circ(ctx, 0, -R * 0.42, R * 1.38, col, 10, R * 1.22)


def draw_hair_front(ctx, c, R):
    h, col, k = c["hair"], c["hair_color"], c["kind"]
    if k == "hund":
        for s in (-1, 1):
            ctx.move_to(s * R * 0.52, -R * 0.90)
            ctx.curve_to(s * R * 1.35, -R * 1.05, s * R * 1.42, R * 0.30, s * R * 1.10, R * 0.42)
            ctx.curve_to(s * R * 0.86, R * 0.36, s * R * 0.98, -R * 0.45, s * R * 0.52, -R * 0.90)
            ctx.close_path()
            paint(ctx, shade(c["skin"], 0.62), 9)
    if k not in ("mensch", "zombie"):
        return
    if h == "iro":
        pts = [(-R * 0.30, -R * 0.90)]
        for i in range(5):
            pts += [(-R * 0.42 + i * R * 0.21, -R * 1.62 + abs(i - 2) * R * 0.10), (-R * 0.30 + i * R * 0.19, -R * 1.12)]
        poly(ctx, pts + [(R * 0.32, -R * 0.90)], col, 9)
        return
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
    if h in ("pony", "bob"):
        ctx.curve_to(R * 0.8, -R * 0.34, R * 0.4, -R * 0.40, 0, -R * 0.42)
        ctx.curve_to(-R * 0.4, -R * 0.40, -R * 0.8, -R * 0.34, -R * 1.0, -R * 0.29)
    elif h == "scheitel":
        ctx.curve_to(R * 0.98, -R * 0.50, R * 0.72, -R * 0.62, R * 0.52, -R * 0.86)
        ctx.curve_to(R * 0.20, -R * 0.42, -R * 0.5, -R * 0.38, -R * 1.0, -R * 0.29)
    elif h == "kurz":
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
            circ(ctx, x + look * R * 0.06 - pr * 0.35, ey - pr * 0.40, max(3, pr * 0.34), (1, 1, 1), 0)
            if emo in ("genervt", "frech"):
                ctx.save()
                ctx.rectangle(x - R * 0.24, ey - R * 0.30, R * 0.48, R * 0.24)
                ctx.clip()
                circ(ctx, x, ey, R * 0.19, shade(c["skin"], 0.90), 7, R * 0.23)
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
        line(ctx, [(s * ex - s * R * 0.20 + lx, by + inner * R), (s * ex + s * R * 0.20 + lx, by + o * R)], c["brow"])
    k = c["kind"]
    if k == "hund":
        circ(ctx, lx, R * 0.42, R * 0.44, (0.97, 0.90, 0.80), 7, R * 0.36)
        circ(ctx, lx * 1.4, R * 0.20, R * 0.15, INK, 0, R * 0.11)
    elif k == "katze":
        poly(ctx, [(lx - R * 0.09, R * 0.20), (lx + R * 0.09, R * 0.20), (lx, R * 0.31)], COLORS["rosa"], 6)
        for s in (-1, 1):
            for dy in (-0.05, 0.08):
                line(ctx, [(s * R * 0.48 + lx, R * (0.32 + dy)), (s * R * 1.18, R * (0.24 + dy * 2.4))], 6)
    elif k == "zombie":
        line(ctx, [(R * 0.30, R * 0.30), (R * 0.72, R * 0.18)], 7, (0.30, 0.42, 0.30))
        for i in range(4):
            x = R * (0.36 + i * 0.10)
            line(ctx, [(x, R * 0.20 - i * 3), (x + 4, R * 0.36 - i * 3)], 5, (0.30, 0.42, 0.30))
    if c["freckles"]:
        for s in (-1, 1):
            for dx, dy in ((0.50, 0.22), (0.62, 0.28), (0.55, 0.34)):
                circ(ctx, s * R * dx + lx, R * dy, 5, (0.86, 0.60, 0.42), 0)
    # Mund
    mx, my = lx * 1.2, R * 0.50
    if c["extra"] in ("bart",):
        ctx.new_sub_path()
        ctx.arc(0, 0, R * 1.02, math.radians(20), math.radians(160))
        ctx.curve_to(-R * 0.7, R * 0.40, -R * 0.4, R * 0.26, 0, R * 0.28)
        ctx.curve_to(R * 0.4, R * 0.26, R * 0.7, R * 0.40, R * 0.96, R * 0.35)
        ctx.close_path()
        paint(ctx, c["hair_color"], 7)
        circ(ctx, mx, my - R * 0.02, R * 0.36, c["skin"], 0, R * 0.25)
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
        return [sh, (side * 178, -590), (side * 196, -790 + math.sin(t * 13 + side) * 20)]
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


def shading(ctx, x, y, r_, dark):
    """Weiches Licht von links oben, Schatten rechts unten (nutzt den aktuellen Clip)."""
    g = cairo.RadialGradient(x - r_ * 0.35, y - r_ * 0.40, r_ * 0.35, x - r_ * 0.10, y - r_ * 0.10, r_ * 1.25)
    g.add_color_stop_rgba(0, 1, 1, 1, 0.20)
    g.add_color_stop_rgba(0.45, 1, 1, 1, 0)
    g.add_color_stop_rgba(0.62, 0.15, 0.05, 0.10, 0)
    g.add_color_stop_rgba(1, 0.15, 0.05, 0.10, dark)
    ctx.set_source(g)
    ctx.paint()


def mix(a, b, w):
    return [(p[0] + (q[0] - p[0]) * w, p[1] + (q[1] - p[1]) * w) for p, q in zip(a, b)]


def draw_character(ctx, c, x, y, face, t, emo, gesture, mouth, talking, seed, a=None):
    """a: aktuelle Bewegung, siehe pose()"""
    R = 142
    a = a or {}
    walk, speed = a.get("walk", 0.0), a.get("speed", 0.0)
    ctx.save()
    ctx.translate(x, y)
    ctx.scale(c["size"], c["size"])
    ctx.save()
    ctx.scale(1, 0.16)
    glow(ctx, a.get("rot", 0) * 330, 0, 230 * (1 - min(0.5, a.get("up", 0) / 400)), (0, 0, 0), 0.5)
    ctx.restore()
    ctx.translate(0, -a.get("up", 0))
    ctx.rotate(a.get("rot", 0) + a.get("lean", 0))
    sq = a.get("squash", 0)
    ctx.scale((1 + sq * 0.6) * a.get("spin", 1), 1 - sq)
    breath = math.sin(t * 2.4 + seed) * 5
    hop = abs(math.sin(t * 9)) * (9 if talking else 0)
    shake = math.sin(t * 45) * (4 if emo in ("aengstlich", "wuetend") else 0)
    # Beine
    for s in (-1, 1):
        ph = walk + (0 if s > 0 else math.pi)
        dx = math.sin(ph) * 88 * speed * a.get("dir", 1)
        lift = max(0, math.cos(ph)) * 66 * speed + (a.get("stomp", 0) if s == face else 0)
        foot = (s * 56 * (1 - 0.55 * speed) + dx, -14 - lift)
        knee = (s * 52 * (1 - 0.4 * speed) + dx * 0.45 + a.get("dir", 1) * 34 * speed * (lift > 6), -128 - lift * 0.55)
        limb(ctx, [(s * 42, -250), knee, foot], 13, c["pants"])
        circ(ctx, foot[0] + face * 16, foot[1] + 2, 44, c["shoes"], 7, 20)
    hop += abs(math.sin(walk)) * 20 * speed
    ctx.translate(shake, breath * 0.6 - hop)
    arms = []
    w = a.get("w", 1.0)
    for s in (-1, 1):
        rest = arm_points("ruhig", s, face, t + seed, False)
        if speed > 0.05:  # Arme schwingen beim Gehen gegengleich
            sw = math.sin(walk + (math.pi if s > 0 else 0)) * 95 * speed
            rest = mix(rest, [(s * 78, -500), (s * 105 + sw * 0.5, -395), (s * 88 + sw + face * 20, -300 - abs(sw) * 0.35)], min(1, speed))
        pts = mix(rest, arm_points(gesture, s, face, t + seed, talking), w)
        if s in a.get("hands", {}):
            hand, k = a["hands"][s]
            goal = [(s * 78, -500), ((s * 78 + hand[0]) / 2 + s * 46, (-500 + hand[1]) / 2 + 34), hand]
            pts = mix(pts, goal, k)
        arms.append((s, pts))
    over = (gesture in ("arme_verschraenkt", "facepalm", "denken") and w > 0.5) or a.get("front")
    sleeve = shade(c["outfit"], 0.88)

    def draw_arm(p):
        limb(ctx, p, 20, sleeve)
        if a.get("prop") and p is arms[0 if face < 0 else 1][1]:
            draw_prop(ctx, a["prop"], p[2][0] + face * 34, p[2][1] - 44, a.get("prop_size", 128), a.get("prop_rot", 0))
        circ(ctx, p[2][0], p[2][1], 25, c["skin"], 8)

    if not over:
        for s, p in arms:
            if s != face:
                draw_arm(p)
    # Koerper
    ctx.save()
    ctx.scale(c["build"], 1)

    def torso():
        ctx.move_to(-84, -520)
        ctx.curve_to(-60, -556, 60, -556, 84, -520)
        ctx.curve_to(110, -430, 112, -320, 106, -236)
        ctx.curve_to(60, -216, -60, -216, -106, -236)
        ctx.curve_to(-112, -320, -110, -430, -84, -520)
        ctx.close_path()

    torso()
    rgb(ctx, c["outfit"])
    ctx.fill_preserve()
    ctx.save()
    ctx.clip()
    pat, acc = c["pattern"], c["accent"]
    if pat == "streifen":
        for x in (-78, -26, 26, 78):
            box(ctx, x - 9, -570, 18, 370, acc, 0, 0)
    elif pat == "ringel":
        for y in range(-510, -210, 64):
            box(ctx, -130, y, 260, 28, acc, 0, 0)
    elif pat == "punkte":
        for iy, y in enumerate(range(-500, -210, 52)):
            for x in range(-110, 130, 56):
                circ(ctx, x + (28 if iy % 2 else 0), y, 10, acc, 0)
    elif pat == "jacke":
        poly(ctx, [(-34, -570), (34, -570), (46, -200), (-46, -200)], (0.97, 0.97, 0.97), 7)
    shading(ctx, 0, -390, 175, 0.40)
    ctx.restore()
    torso()
    paint(ctx, None, 7)
    if pat == "hemd":
        line(ctx, [(0, -500), (0, -226)], 6)
        for y in (-470, -400, -330, -265):
            circ(ctx, 12, y, 7, (1, 1, 1), 4)
        poly(ctx, [(-44, -545), (0, -500), (-52, -478)], (1, 1, 1), 6)
        poly(ctx, [(44, -545), (0, -500), (52, -478)], (1, 1, 1), 6)
    elif pat == "kapuze":
        rrect(ctx, -58, -350, 116, 74, 22)
        paint(ctx, shade(c["outfit"], 0.88), 7)
        for x in (-22, 22):
            line(ctx, [(x, -520), (x, -440)], 7, (0.96, 0.96, 0.96))
    ctx.restore()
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
    ctx.rotate(tilt + math.sin(t * 6 + seed) * (0.045 if talking else 0.008) + a.get("head", 0))
    ctx.translate(0, a.get("nod", 0))
    ctx.scale(*c["head"])
    draw_hair_back(ctx, c, R)
    if c["kind"] == "roboter":
        box(ctx, -R, -R * 0.92, R * 2, R * 1.86, c["skin"], 34, 11)
    else:
        circ(ctx, 0, 0, R, c["skin"], 8, R * 0.98)
        ctx.save()
        ctx.arc(0, 0, R - 6, 0, 2 * math.pi)
        ctx.clip()
        shading(ctx, 0, 0, R, 0.30)
        ctx.restore()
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

GLUE = set("""der die das den dem des ein eine einen einem einer eines mein meine meinen meinem meiner dein deine deinen
sein seine seinen ihr ihre ihren unser unsere kein keine keinen und oder aber dass weil wenn als wie ob zu zum zur im in am an auf
aus bei mit von vom für ohne um nach vor über unter durch gegen seit nur ganz sehr so nicht noch sich ich du er sie es wir man
wirklich völlig einfach gerade der's""".split())


def split_text(text, limit=36):
    """Teilt an Satzzeichen, lange Teile an der Stelle, an der es sich am natuerlichsten liest."""
    clauses, cur = [], []
    for w in text.split():
        cur.append(w)
        if w[-1] in ".!?…:" or (w[-1] in ",;–" and len(" ".join(cur)) > 14):
            clauses.append(cur)
            cur = []
    if cur:
        clauses.append(cur)
    parts = []

    def cut_clause(c):
        full = " ".join(c)
        if len(full) <= limit or len(c) < 4:
            parts.append(full)
            return
        best = min(range(2, len(c) - 1), key=lambda k: abs(len(" ".join(c[:k])) - len(full) / 2)
                   + (14 if c[k - 1].lower() in GLUE else 0) - (5 if c[k - 1][-1] == "," else 0)
                   - (4 if c[k].lower() in ("und", "oder", "dass", "weil", "wenn", "als", "wie", "mit", "in", "auf", "für", "von") else 0))
        cut_clause(c[:best])
        cut_clause(c[best:])

    for c in clauses:
        cut_clause(c)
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


def text_block(ctx, text, cy, size, accent, progress, maxw=900):
    """Untertitel: weisse Schrift mit weichem Schatten, das gesprochene Wort leuchtet farbig."""
    ctx.select_font_face(FONT)
    ctx.set_font_size(size)
    lines = wrap(ctx, text, maxw)
    total = sum(len(w) + 2 for w in text.split())
    pos, y = 0, cy - (len(lines) - 1) * size * 0.58 + size * 0.35
    space = size * 0.32
    for l in lines:
        ws = l.split()
        adv = [ctx.text_extents(w).x_advance for w in ws]
        x = W / 2 - (sum(adv) + space * (len(ws) - 1)) / 2
        spots = []
        for w, a in zip(ws, adv):
            active = pos / total <= progress < (pos + len(w) + 2) / total
            spots.append((w, x, a, active))
            pos += len(w) + 2
            x += a + space
        for layer in range(3):
            for w, wx, a, active in spots:
                ctx.save()
                if active:
                    ctx.translate(wx + a / 2, y - size * 0.35)
                    ctx.scale(1.08, 1.08)
                    ctx.translate(-wx - a / 2, -y + size * 0.35)
                ctx.move_to(wx, y + (7 if layer == 0 else 0))
                ctx.text_path(w)
                if layer == 0:
                    ctx.set_source_rgba(0, 0, 0, 0.45)
                    ctx.set_line_width(24)
                    ctx.stroke()
                elif layer == 1:
                    rgb(ctx, (0.08, 0.05, 0.10))
                    ctx.set_line_width(17)
                    ctx.stroke()
                else:
                    rgb(ctx, accent if active else (1, 1, 1))
                    ctx.fill()
                ctx.restore()
        y += size * 1.18


def title_card(ctx, text, t, accent):
    """Titel: schraege Farbbalken pro Zeile, fliegen nacheinander herein."""
    ctx.select_font_face(FONT)
    size = 92 if len(text) <= 24 else 78
    ctx.set_font_size(size)
    ls = wrap(ctx, text.upper(), 800)
    out = max(0, (t - 2.3) / 0.25)
    for k, l in enumerate(ls):
        u = min(1, max(0, (t - 0.05 - k * 0.08) / 0.22))
        e = ctx.text_extents(l)
        dx = (1 - u) ** 3 * -1100 + out ** 2 * 1200
        ctx.save()
        ctx.translate(W / 2 + dx, 190 + k * (size + 34))
        ctx.rotate(-0.028)
        w, h = e.x_advance + 64, size + 24
        ctx.set_source_rgba(0, 0, 0, 0.35)
        ctx.rectangle(-w / 2 + 10, -h / 2 + 12, w, h)
        ctx.fill()
        rgb(ctx, accent if k % 2 == 0 else (1, 1, 1))
        ctx.rectangle(-w / 2, -h / 2, w, h)
        ctx.fill()
        rgb(ctx, (0.10, 0.06, 0.12))
        ctx.move_to(-e.x_advance / 2, size * 0.35)
        ctx.show_text(l)
        ctx.restore()


_emoji = {}


def emoji_surface(txt):
    """Farbiges Emoji als Bild, None wenn es nicht darstellbar ist."""
    if txt in _emoji:
        return _emoji[txt]
    surf = None
    try:
        path = subprocess.check_output(["fc-match", "-f", "%{file}", "Noto Color Emoji"]).decode()
        im = Image.new("RGBA", (160, 160), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((80, 80), txt, font=ImageFont.truetype(path, 109), embedded_color=True, anchor="mm")
        bb = im.getbbox()
        if bb and bb[2] - bb[0] < 156 and bb[2] - bb[0] > 30:
            im = im.crop(bb)
            a = np.asarray(im).astype(np.float32)
            a[:, :, :3] *= a[:, :, 3:4] / 255
            a = a[:, :, [2, 1, 0, 3]].astype(np.uint8)
            surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, im.width, im.height)
            np.ndarray((im.height, surf.get_stride() // 4, 4), np.uint8, surf.get_data())[:, :im.width] = a
            surf.mark_dirty()
    except Exception as e:
        print("Emoji nicht darstellbar:", repr(txt), e)
    _emoji[txt] = surf
    return surf


def draw_prop(ctx, txt, x, y, size, rot=0.0):
    """Gegenstand, den eine Figur in der Hand haelt oder wirft."""
    surf = emoji_surface(txt)
    if surf is None:
        return
    ctx.save()
    ctx.translate(x, y)
    ctx.rotate(rot)
    z = size / max(surf.get_width(), surf.get_height())
    ctx.scale(z, z)
    ctx.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
    ctx.get_source().set_filter(cairo.FILTER_GOOD)
    ctx.paint()
    ctx.restore()


def draw_sticker(ctx, txt, x, y, age):
    surf = emoji_surface(txt)
    if surf is None or age < 0:
        return
    k = min(1, age / 0.22)
    pop = 1 + 2.2 * (k - 1) ** 3 + 1.2 * (k - 1) ** 2  # federt kurz ueber
    ctx.save()
    ctx.translate(x, y + math.sin(age * 3) * 7)
    ctx.rotate(math.sin(age * 2.3) * 0.06)
    ctx.scale(max(0.01, pop), max(0.01, pop))
    circ(ctx, 0, 0, 128, (1, 1, 1), 11)
    z = 158 / max(surf.get_width(), surf.get_height())
    ctx.scale(z, z)
    ctx.set_source_surface(surf, -surf.get_width() / 2, -surf.get_height() / 2)
    ctx.get_source().set_filter(cairo.FILTER_BEST)
    ctx.paint()
    ctx.restore()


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
    if name == "bums":
        t = np.arange(int(0.3 * SR)) / SR
        return (np.sin(2 * np.pi * (70 * t + 14 * (1 - np.exp(-t * 30)))) + 0.25 * np.random.default_rng(2).normal(size=len(t)) * np.exp(-t * 60)) * np.exp(-t * 16) * 0.8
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


AUTO = {
    "wuetend": ["naeherkommen", "stampfen", "auf_und_ab", "schuetteln"], "froh": ["huepfen", "tanzen", "naeherkommen"],
    "schock": ["huepfen", "zurueckweichen", "umfallen"], "traurig": ["zurueckweichen", "auf_und_ab"],
    "genervt": ["auf_und_ab", "zurueckweichen", "stampfen"], "aengstlich": ["zittern", "zurueckweichen", "ducken"],
    "frech": ["naeherkommen", "auf_und_ab", "drehen"], "neutral": ["auf_und_ab", "naeherkommen", "stehen"],
}
MARGIN = 150


class Stage:
    """Merkt sich, wo jede Figur einer Szene steht, und plant ihre Wege."""

    def __init__(self, sc, chars, start, rnd, first):
        lead = next((l["speaker"] for l in sc["lines"] if l["speaker"] in sc["ids"]), sc["ids"][0])
        self.ids, self.rnd, self.moves = sc["ids"], rnd, {i: [] for i in sc["ids"]}
        spots = positions(sc["ids"], chars)
        self.x = {i: spots[i][0] for i in sc["ids"]}
        self.y = {i: spots[i][1] for i in sc["ids"]}
        for k, i in enumerate(sc["ids"]):  # Auftritt von der Seite
            if first and i == lead:
                continue
            off = -260 if self.x[i] < 540 else W + 260
            late = 0 if i == lead else 0.2 + k * 0.12
            self.moves[i].append((start - 0.35 + late, start + 0.45 + late, off, self.x[i]))

    def go(self, i, t0, t1, x):
        x = min(max(x, MARGIN), W - MARGIN)
        if abs(x - self.x[i]) > 25 and t1 - t0 > 0.15:
            self.moves[i].append((t0, t1, self.x[i], x))
            self.x[i] = x

    def target(self, i):
        rest = [o for o in self.ids if o != i]
        return min(rest, key=lambda o: abs(self.x[o] - self.x[i])) if rest else None

    def act(self, l, t, d):
        """Plant die Bewegung zu einer gesprochenen Zeile und gibt die Aktion zurueck."""
        i = l["speaker"]
        if i not in self.x:
            return "stehen"
        action = l["action"] or self.rnd.choice(AUTO[l["emotion"]])
        if l["emoji"] and not l["action"] and self.rnd.random() < 0.6:
            action = "halten"
        if action == "wegrennen" and d < 1.0:
            action = "huepfen"
        o = self.target(i)
        side = 1 if o is None or self.x[o] > self.x[i] else -1
        dist = abs(self.x[o] - self.x[i]) if o else 999
        if action in ("schuetteln", "geben", "naeherkommen") and o:
            near = 235 if action != "naeherkommen" else 290
            if dist > near:
                self.go(i, t, t + min(0.7, d * 0.6), self.x[o] - side * near)
            if action == "naeherkommen" and self.x[o] * side < (W if side > 0 else 0) * side - 170:
                self.go(o, t + 0.35, t + 0.95, self.x[o] + side * 110)
        elif action == "zurueckweichen":
            self.go(i, t + 0.05, t + 0.75, self.x[i] - side * 210)
        elif action == "auf_und_ab":
            away = self.x[i] - side * 230
            if MARGIN < away < W - MARGIN and d > 1.7:
                back = self.x[i]
                self.go(i, t, t + d * 0.45, away)
                self.go(i, t + d * 0.52, t + d, back)
            else:
                self.go(i, t, t + min(1.3, d), self.x[i] + side * max(0, dist - 300) * 0.8 if dist > 380 else away)
        elif action == "wegrennen":
            home = self.x[i]
            off = -300 if side > 0 else W + 300
            self.moves[i].append((t + d * 0.55, t + d + 0.1, home, off))
            self.moves[i].append((t + d + 0.7, t + d + 1.5, off, home))
        elif dist < 260 and o:  # wieder etwas Abstand
            self.go(i, t, t + 0.6, self.x[i] - side * 170)
        return action

    def where(self, i, t):
        """Position, Tempo, Schrittphase und Laufrichtung einer Figur zum Zeitpunkt t"""
        x, walked = None, 0.0
        for t0, t1, a, b in self.moves[i]:
            if t < t0:
                if x is None:
                    x = a
                break
            u = min(1.0, (t - t0) / (t1 - t0))
            e = u * u * (3 - 2 * u)
            x = a + (b - a) * e
            walked += abs(b - a) * e
            if u < 1:
                pace = abs(b - a) / (t1 - t0)
                k = min(1.0, min(u, 1 - u) * 7) * min(1.25, 0.55 + pace / 900)
                return x, k, walked / 62.0, 1 if b > a else -1
        return (self.x[i] if x is None else x), 0.0, walked / 62.0, 1


def pose(action, l, u, left, face, talking, t):
    """Koerperhaltung waehrend einer Aktion. u: Sekunden seit Beginn, left: Sekunden bis zum Ende."""
    a = {"w": min(ease(min(1, max(0, u + 0.05) / 0.20)), ease(min(1, max(0, left + 0.15) / 0.20)))}
    inn = ease(min(1, max(0, u) / 0.22)) * ease(min(1, max(0, left + 0.1) / 0.22))
    a["lean"] = {"wuetend": 0.09, "schock": -0.10, "froh": 0.0, "traurig": 0.05, "genervt": -0.05, "aengstlich": -0.09, "frech": 0.06}.get(l["emotion"], 0.02) * face * inn
    if talking:
        a["lean"] += math.sin(t * 4.3) * 0.025
    prop = l["emoji"] or ""
    lead = face
    if action == "huepfen":
        k = max(0, 1.5 - u) / 1.5
        j = abs(math.sin(u * 6.4))
        a["up"], a["squash"] = j * 150 * (k > 0) * min(1, k * 2), (0.16 * (1 - j) if u < 1.4 else 0)
    elif action == "tanzen":
        a["lean"] += math.sin(u * 7) * 0.16 * inn
        a["up"] = abs(math.sin(u * 7)) * 46 * inn
        a["hands"] = {q: ((q * (170 + 40 * math.sin(u * 7)), -640 - 130 * math.sin(u * 7 + q * 1.6)), inn) for q in (-1, 1)}
        a["head"] = math.sin(u * 7 + 0.6) * 0.14 * inn
    elif action == "umfallen":
        fall = min(1, max(0, u - 0.15) / 0.38)
        rise = ease(min(1, max(0, 0.35 - left) / 0.35))
        bounce = 0.07 * math.sin(max(0, u - 0.53) * 16) * math.exp(-max(0, u - 0.53) * 6) if u > 0.53 else 0
        a["rot"] = -face * (1.40 * fall * fall * (1 - rise) - bounce)
        a["hands"] = {q: ((q * 210, -650 + 40 * math.sin(t * 15)), min(1, u * 4) * (1 - rise)) for q in (-1, 1)}
        a["up"] = 40 * fall * (1 - rise)
    elif action == "zittern":
        a["rot"] = math.sin(t * 55) * 0.022 * inn
        a["squash"] = 0.05 * inn
        a["hands"] = {q: ((q * 62 + math.sin(t * 48) * 6, -560), inn) for q in (-1, 1)}
        a["front"] = True
    elif action == "ducken":
        a["squash"] = 0.26 * inn
        a["hands"] = {q: ((q * 95, -800), inn) for q in (-1, 1)}
        a["front"] = True
    elif action == "drehen":
        k = min(1, max(0, u) / 0.7)
        a["spin"] = math.cos(2 * math.pi * ease(k)) if k < 1 else 1
        if abs(a["spin"]) < 0.08:
            a["spin"] = 0.08
        a["up"] = math.sin(math.pi * k) * 60
    elif action == "stampfen":
        k = (u * 2.6) % 1
        a["stomp"] = max(0, math.sin(k * math.pi)) * 95 * inn
        a["squash"] = 0.07 * (k > 0.85) * inn
        a["hands"] = {q: ((q * 150, -330 - 60 * math.sin(u * 16)), inn) for q in (-1, 1)}
    elif action == "schuetteln":
        k = inn * (u > 0.45)
        a["hands"] = {lead: ((lead * 235 + math.sin(t * 26) * 26, -470), k), -lead: ((lead * 190 + math.sin(t * 26) * 26, -430), k)}
        a["lean"] += (0.10 + math.sin(t * 26) * 0.03) * face * k
        a["front"] = k > 0.5
    elif action == "werfen":
        wind = ease(min(1, u / 0.35)) if u < 0.35 else max(0, 1 - (u - 0.35) / 0.12)
        done = u > 0.42
        a["hands"] = {lead: ((lead * (70 - 230 * wind) if not done else lead * 290, -690 if not done else -470), 1 if u < 0.9 else max(0, 1 - (u - 0.9) / 0.2))}
        a["lean"] += (-0.13 * wind + (0.17 if 0.42 < u < 0.8 else 0)) * face
        a["prop"] = prop or "📦"
        if done:
            a["prop"] = ""
    elif action == "essen":
        k = 0.5 + 0.5 * math.sin(u * 6)
        a["hands"] = {lead: ((lead * (70 + 80 * (1 - k)), -590 + 120 * (1 - k)), inn)}
        a["prop"], a["front"], a["head"] = prop or "🍔", True, 0.05 * k * face
    elif action == "telefonieren":
        a["hands"] = {lead: ((lead * 128, -655), inn)}
        a["prop"], a["front"], a["prop_size"] = "📱", True, 96
    elif action in ("halten", "geben"):
        sway = math.sin(u * 5) * 26
        a["hands"] = {lead: ((lead * (225 + sway * 0.4), -500 + sway), inn)}
        a["prop"], a["prop_rot"] = prop, math.sin(u * 5) * 0.16
        a["prop_size"] = 150
    if prop and not a.get("prop") and action not in ("werfen", "zittern", "ducken", "schuetteln", "tanzen", "umfallen", "stampfen"):
        a.setdefault("hands", {})[-lead if action == "xx" else lead] = ((lead * (205 + 12 * math.sin(u * 5)), -480 + 20 * math.sin(u * 5)), inn)
        a["prop"] = prop
    if left < -0.12 or u < 0:
        a["prop"] = ""
    return a


def reaction(action, l, u, left, face, t, seed):
    """Wie die zuhoerende Figur auf das Gesagte reagiert (face: Richtung zum Sprecher)."""
    a = {"w": 1.0, "head": 0.0}
    if action == "schuetteln" and u > 0.45 and left > 0:
        a["lean"], a["head"] = math.sin(t * 26) * 0.13, math.sin(t * 26 + 1) * 0.22
        a["hands"] = {q: ((q * 175, -600 + 45 * math.sin(t * 26 + q)), 1.0) for q in (-1, 1)}
    elif action == "werfen" and 0.72 < u < 1.35:
        k = math.sin((u - 0.72) / 0.63 * math.pi)
        a["lean"], a["head"] = -0.20 * face * k, -0.25 * face * k
        a["hands"] = {q: ((q * 150, -700), k) for q in (-1, 1)}
    elif action == "geben" and u > 0.6:
        k = ease(min(1, (u - 0.6) / 0.25))
        a["hands"] = {face: ((face * 215, -480), k)}
    elif l["emotion"] == "wuetend":
        a["lean"] = -0.08 * face
        a["hands"] = {q: ((q * 135, -560), 0.8) for q in (-1, 1)} if (seed * 10 + int(t / 3)) % 2 < 1 else {}
    elif l["emotion"] == "froh":
        a["up"] = abs(math.sin(t * 6 + seed)) * 20
    elif action in ("umfallen", "huepfen") and 0.5 < u < 1.1:
        a["up"] = math.sin((u - 0.5) / 0.6 * math.pi) * 55
    else:  # nicken oder den Kopf schuetteln
        beat = math.sin(t * 1.3 + seed * 2)
        if beat > 0.35:
            a["nod"] = math.sin(t * 11) * 9
        elif beat < -0.55:
            a["head"] = math.sin(t * 13) * 0.09
        a["lean"] = 0.03 * face * math.sin(t * 0.9 + seed)
    return a


def build_timeline(story):
    """Vertont alle Zeilen und legt Kameraeinstellungen fest."""
    t, shots, voice_parts, sounds = 0.12, [], [], [(0.0, "wisch"), (0.0, "boom")]
    n = 0
    rnd = random.Random(story["headline"])
    for si, sc in enumerate(story["scenes"]):
        stage = Stage(sc, story["chars"], t, rnd, si == 0)
        if si > 0:
            sounds.append((t - 0.12, "wisch"))
        for li, l in enumerate(sc["lines"]):
            vk = "erzaehler" if l["speaker"] == "erzaehler" else story["chars"][l["speaker"]]["voice"]
            path = f"{OUT}/v{n}." + ("wav" if TEST_VOICE else "mp3")
            synth(l["text"], vk, path, l["emotion"])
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
            if n == 0:  # Einstieg: sofort gross auf die erste Figur
                wide = l["speaker"] == "erzaehler"
            else:
                wide = li == 0 or l["speaker"] == "erzaehler"
            action = stage.act(l, t, d)
            for at, name in {"huepfen": [(0.45, "plopp"), (0.95, "plopp")], "umfallen": [(0.55, "bums")], "werfen": [(0.42, "wisch"), (0.78, "bums")],
                             "stampfen": [(0.36, "bums"), (0.75, "bums"), (1.13, "bums")], "wegrennen": [(d * 0.6, "wisch")], "drehen": [(0.1, "wisch")]}.get(action, []):
                if at < d + 0.2:
                    sounds.append((t + at, name))
            if action == "umfallen":
                gap = max(gap, 1.9 - d)
                end = t + d + gap
            if action == "wegrennen":
                gap = max(gap, 0.35)
                end = t + d + gap
            moving = action in ("auf_und_ab", "zurueckweichen", "naeherkommen", "umfallen", "wegrennen", "werfen", "geben", "schuetteln", "tanzen", "huepfen")
            base = {"stage": stage, "action": action, "until": t + (max(d, 1.7) if action == "umfallen" else d), "scene": si, "line": l, "env": env, "voice_at": t,
                    "subs": [(t + edges[k], t + edges[k + 1] + (0.12 if k == len(parts) - 1 else 0), parts[k]) for k in range(len(parts))]}
            # Lange Zeilen in zwei Einstellungen teilen, damit oefter geschnitten wird
            if action in ("umfallen", "werfen", "wegrennen"):  # grosse Bewegungen ganz zeigen
                shots.append(dict(base, start=start, end=end, view="wide"))
            elif end - start > 3.6 and len(parts) > 1:
                k = min(range(1, len(parts)), key=lambda q: abs(edges[q] - d / 2))
                cut = t + edges[k]
                shots.append(dict(base, start=start, end=cut, view="wide" if wide else ("mid" if moving else "close")))
                other = "close" if (wide or moving) and l["speaker"] != "erzaehler" else ("mid" if not wide else "group")
                shots.append(dict(base, start=cut, end=end, view=other))
            else:
                shots.append(dict(base, start=start, end=end, view="wide" if wide or action in ("wegrennen", "umfallen", "werfen") else ("mid" if moving else "close")))
            t = end
            n += 1
            print(f"Zeile {n}: {d:.1f}s", flush=True)
    shots[-1]["end"] += 0.7
    if shots[-1]["action"] == "umfallen":  # am Schluss liegen bleiben
        shots[-1]["until"] = shots[-1]["end"] + 1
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


def crowd(c, ids):
    """Zu dritt stehen die Figuren etwas kleiner, damit sie sich nicht verdecken."""
    return dict(c, size=c["size"] * 0.88, build=min(c["build"], 1.08)) if len(ids) >= 3 else c


def draw_frame(ctx, story, shot, t):
    sc = story["scenes"][shot["scene"]]
    line_, sp, stage, action = shot["line"], shot["line"]["speaker"], shot["stage"], shot["action"]
    now = {i: stage.where(i, t) for i in sc["ids"]}
    pos = {i: (now[i][0], stage.y[i]) for i in sc["ids"]}
    u = (t - shot["start"]) / max(0.01, shot["end"] - shot["start"])
    since, left = t - shot["voice_at"], shot["until"] - t
    if shot["view"] in ("close", "mid") and sp in pos:
        px, py = pos[sp]
        s = crowd(story["chars"][sp], sc["ids"])["size"]
        px = min(max(px, 60), W - 60)
        if shot["view"] == "close":
            zoom, ty = (1.60 if s > 0.8 else 1.92) + 0.08 * ease(u), 860
            fx, fy = px, py - 560 * s
        else:
            zoom, ty = 1.26 + 0.05 * ease(u), 930
            fx, fy = px * 0.72 + 540 * 0.28, py - 430 * s
    elif shot["view"] == "group":
        zoom, fx, fy, ty = 1.12 + 0.04 * u, 540, 1010, 960
    else:
        zoom, fx, fy, ty = (1.12 if len(sc["ids"]) < 3 else 1.04) + 0.05 * u, 540, 1040, 985
    if action == "stampfen" and 0 < since < 1.6 and (since * 2.6) % 1 > 0.88:
        fy += 10
    if t < 0.45:  # Knall-Zoom ganz am Anfang
        zoom *= 1 + 0.45 * (1 - t / 0.45) ** 3
        fx += math.sin(t * 80) * 14 * (1 - t / 0.45)
    elif t - shot["start"] < 0.14:  # kleiner Schnitt-Impuls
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
    near = min((o for o in sc["ids"] if o != sp), key=lambda o: abs(pos[o][0] - pos[sp][0]), default=None) if sp in pos else None
    for cid in order:
        x, y = pos[cid]
        _, speed, walk, direction = now[cid]
        i = sc["ids"].index(cid)
        body = crowd(story["chars"][cid], sc["ids"])
        if cid == sp:
            face = 1 if near is None or pos[near][0] > x else -1
            a = pose(action, line_, since, left, face, talk, t)
            emo, gest, m = line_["emotion"], line_["gesture"], float(shot["env"][fi]) if talk else 0.0
            if action == "umfallen":  # immer zur Bildmitte hin fallen
                a["rot"] = abs(a["rot"]) * (-1 if x > W / 2 else 1)
            if gest == "ruhig" and since > 1.3:
                gest = ("schulterzucken", "zeigen", "ruhig")[int(since / 1.3) % 3]
        else:
            face = 1 if (pos[sp][0] if sp in pos else 540.1) > x else -1
            a = reaction(action, line_, since, left, face, t, i) if cid == near or action not in ("schuetteln", "werfen", "geben") else {"w": 1.0}
            emo, gest, m = react, "ruhig", 0.0
        if speed > 0.05:
            if speed > 0.35 and action != "zurueckweichen" and not (cid != sp and action == "naeherkommen"):
                face = direction
            a.update(walk=walk, speed=speed, dir=direction, lean=a.get("lean", 0) * 0.4 + direction * 0.10 * speed)
            if a.get("prop") == "" or not a.get("prop"):
                a["w"] = a.get("w", 1) * 0.35
        draw_character(ctx, body, x, y, face, t, emo, gest, m, cid == sp and talk, i * 2.1, a)
    if near and action == "werfen" and 0.42 <= since < 1.5:  # Flugbahn
        (x0, y0), (x1, y1) = pos[sp], pos[near]
        k = min(1, (since - 0.42) / 0.34)
        d_ = 1 if x1 > x0 else -1
        if since < 0.76:
            draw_prop(ctx, line_["emoji"] or "📦", x0 + d_ * 250 + (x1 - d_ * 60 - x0 - d_ * 250) * k, y0 - 560 - 170 * math.sin(k * math.pi) - 90 * k, 150, since * 14)
        else:
            q = since - 0.76
            draw_prop(ctx, line_["emoji"] or "📦", x1 - d_ * (60 + 190 * q), min(y1 - 20, y1 - 650 - 330 * q + 1900 * q * q), 150, since * 9)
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
    # Lichtstimmung: warmes Licht von oben, kuehlere Tiefe unten, schwebender Staub
    ctx.save()
    ctx.set_operator(cairo.OPERATOR_SOFT_LIGHT)
    g = cairo.LinearGradient(0, 0, W * 0.4, H)
    g.add_color_stop_rgba(0, 1.0, 0.88, 0.62, 0.55)
    g.add_color_stop_rgba(0.5, 0.6, 0.5, 0.5, 0.0)
    g.add_color_stop_rgba(1, 0.16, 0.10, 0.38, 0.60)
    ctx.set_source(g)
    ctx.paint()
    ctx.restore()
    for i in range(22):
        px = (i * 197.3 + t * (9 + i % 5 * 5)) % W
        py = (i * 331.7 - t * (14 + i % 4 * 7)) % 1500
        glow(ctx, px, py, 5 + i % 4 * 3, (1, 0.97, 0.85), 0.22 + 0.16 * math.sin(t * 1.7 + i))
    accent = story["accent"]
    if story["headline"] and t < 2.6:
        title_card(ctx, story["headline"], t, accent)
    if line_["emoji"] and sp not in pos and t > 2.9:
        draw_sticker(ctx, line_["emoji"], 540, 360, since - 0.2)
    for a, b, txt in shot["subs"]:
        if a <= t < b:
            text_block(ctx, txt, 1530, 82 * (0.90 + 0.10 * min(1, (t - a) / 0.09)), accent, (t - a) / max(0.01, b - a))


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
