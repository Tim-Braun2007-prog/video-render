"""Du-Story: macht aus Erzaehltext und Bildern einen Kurzfilm mit 3D-Kamerafahrten,
Nebel, Anzeigen, Wort-Untertiteln und Geraeuschen. Alles kostenlos, ohne Bild- oder Musikrechte.
Aufruf: python film.py film.json bilder/ ausgabe.mp4
"""
import asyncio, json, math, os, re, subprocess, sys, time, wave
import cairo, cv2
import numpy as np

W, H, FPS, SR = 1080, 1920, 30, 44100
FONT = "Lato Black"
TEST = os.environ.get("TEST_VOICE") == "1"
TMP = "film_tmp"
os.makedirs(TMP, exist_ok=True)
rng = np.random.default_rng(7)
ACC, RED, DARK = (1.0, 0.62, 0.16), (1.0, 0.23, 0.22), (0.03, 0.04, 0.06)


def ease(u):
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


# ------------------------------------------------------------ Stimme
def say(text, path, mood):
    """Gibt die Wortzeiten zurueck: [(start, ende, wort)]"""
    if TEST:
        subprocess.run(["espeak-ng", "-v", "de", "-s", "150", "-p", "20", "-w", path, text], check=True)
        return []
    import edge_tts
    rate, pitch, vol = {"leise": (-14, -8, -18), "schnell": (10, 0, 10), "schock": (4, 4, 14)}.get(mood, (-3, -6, 0))
    for n in range(7):
        words = []
        voice = "de-DE-FlorianMultilingualNeural" if n < 4 else "de-DE-ChristophNeural"

        async def go():
            c = edge_tts.Communicate(text, voice, rate=f"{rate:+d}%", pitch=f"{pitch:+d}Hz", volume=f"{vol:+d}%", boundary="WordBoundary")
            with open(path, "wb") as f:
                async for ch in c.stream():
                    if ch["type"] == "audio":
                        f.write(ch["data"])
                    elif ch["type"] == "WordBoundary":
                        words.append((ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7, ch["text"]))
        try:
            asyncio.run(go())
            if os.path.getsize(path) > 1000:
                return words
        except Exception as e:
            print("Stimme, neuer Versuch:", e, flush=True)
        time.sleep(2 + 2 * n)
    raise SystemExit("Sprachausgabe nicht erreichbar")


def load(path):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"])
    a = np.frombuffer(raw, np.float32).copy()
    hot = np.where(np.abs(a) > 0.01)[0]
    lead = max(0, hot[0] - int(0.02 * SR)) if len(hot) else 0
    a = a[lead:(hot[-1] + int(0.07 * SR)) if len(hot) else None]
    return a * (0.14 / math.sqrt(float(np.mean(a ** 2)) + 1e-9)), lead / SR


# ------------------------------------------------------------ Geraeusche
def tt(d):
    return np.arange(int(d * SR)) / SR


def noise(n, k):
    x = np.convolve(rng.normal(size=n + k), np.ones(k) / k, "valid")[:n]
    return x / (np.abs(x).max() + 1e-9)


def sfx(name):
    if name == "schlag":
        t = tt(1.6); return (np.sin(2 * np.pi * (38 * t + 26 * (1 - np.exp(-t * 11)))) * np.exp(-t * 3.2) + noise(len(t), 30) * np.exp(-t * 26) * 0.6) * 0.95
    if name == "wisch":
        t = tt(0.32); return noise(len(t), 9) * np.sin(np.pi * t / 0.32) ** 2 * 0.5
    if name == "tonne":
        t = tt(1.5); x = np.zeros(len(t))
        for at, g in ((0, 1), (0.16, 0.7), (0.37, 0.5), (0.62, 0.35), (0.80, 0.22)):
            i = int(at * SR); u = t[:len(t) - i]
            x[i:] += g * np.exp(-u * 11) * (sum(np.sin(2 * np.pi * f * u) for f in (311, 487, 743, 1170, 1893)) / 4 + noise(len(u), 3) * 0.6)
        return x * 0.55
    if name == "knurren":
        t = tt(2.6); lfo = 1 + 0.5 * np.sin(2 * np.pi * 23 * t + 3 * np.sin(2 * np.pi * 1.3 * t))
        x = np.tanh(3 * np.sin(2 * np.pi * 46 * t + 4 * np.sin(2 * np.pi * 31 * t))) * lfo + noise(len(t), 60) * 1.3
        return x * np.sin(np.pi * t / 2.6) ** 1.2 * 0.42
    if name == "atem":
        t = tt(1.7); return noise(len(t), 14) * np.sin(np.pi * t / 1.7) ** 2 * 0.35
    if name == "handy":
        t = tt(2.1); on = ((t % 1.05) < 0.62) * 1.0; on = np.convolve(on, np.ones(300) / 300, "same")
        ring = sum(np.sin(2 * np.pi * f * t) * (((t * 8).astype(int) % 2) == k) for k, f in enumerate((1175, 1480)))
        return on * (0.28 * np.tanh(4 * np.sin(2 * np.pi * 165 * t)) + 0.16 * ring)
    if name == "herz":
        t = tt(0.42); return (np.sin(2 * np.pi * 52 * t) * np.exp(-t * 26) + 0.7 * np.where(t > 0.17, np.sin(2 * np.pi * 47 * (t - 0.17)) * np.exp(-np.maximum(0, t - 0.17) * 24), 0)) * 0.9
    if name == "anstieg":
        t = tt(2.2); return noise(len(t), 6) * (t / 2.2) ** 3 * 0.4 + np.sin(2 * np.pi * (180 * t + 130 * t * t)) * (t / 2.2) ** 3 * 0.16
    if name == "stich":
        t = tt(1.3); return sum(np.sin(2 * np.pi * f * t * (1 + 0.004 * np.sin(38 * t))) for f in (932, 988, 1397, 1480)) / 4 * np.exp(-t * 2.6) * 0.42
    return np.zeros(10)


def put(buf, x, at, g=1.0):
    i = max(0, int(at * SR)); n = min(len(x), len(buf) - i)
    if n > 0:
        buf[i:i + n] += x[:n] * g


# ------------------------------------------------------------ Bild: Tiefe und Kamera
class Pic:
    def __init__(self, path):
        im = cv2.imread(path)
        h, w = im.shape[:2]
        s = max(1300 / w, 2310 / h)
        im = cv2.resize(im, None, fx=s, fy=s, interpolation=cv2.INTER_LANCZOS4)
        im = cv2.addWeighted(im, 1.35, cv2.GaussianBlur(im, (0, 0), 2.2), -0.35, 0)
        self.im, (self.h, self.w) = im, im.shape[:2]
        dp = os.path.splitext(path)[0] + "_tiefe.png"
        if os.path.exists(dp):
            d = cv2.imread(dp, 0).astype(np.float32) / 255
        else:  # Ersatz: unten und Mitte naeher
            y, x = np.mgrid[0:64, 0:36].astype(np.float32)
            d = 0.35 * y / 64 + 0.65 * np.exp(-(((x - 18) / 11) ** 2 + ((y - 36) / 20) ** 2))
        d = cv2.resize(d, (W // 4, H // 4), interpolation=cv2.INTER_AREA)
        d = cv2.dilate(d, np.ones((5, 5), np.uint8))
        self.d = cv2.GaussianBlur(d, (0, 0), 3.0)
        # Blickpunkt: hell, bunt und nah gewinnt
        hsv = cv2.cvtColor(cv2.resize(im, (36, 64), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV).astype(np.float32) / 255
        wgt = (hsv[:, :, 2] * (0.4 + hsv[:, :, 1])) * (0.4 + cv2.resize(self.d, (36, 64)))
        wgt = wgt ** 4
        yy, xx = np.mgrid[0:64, 0:36]
        self.focus = (float((wgt * xx).sum() / wgt.sum() / 36), float(min(0.62, max(0.3, (wgt * yy).sum() / wgt.sum() / 64))))

    def view(self, cx, cy, zoom, px, py):
        """cx, cy: Bildmitte (0..1), zoom >= 1, px/py: seitliche Kamerafahrt fuer den 3D-Effekt"""
        gw, gh = W // 4, H // 4
        x, y = np.meshgrid(np.linspace(-0.5, 0.5, gw, dtype=np.float32), np.linspace(-0.5, 0.5, gh, dtype=np.float32))
        base = min(self.w / W, self.h / H)
        vw, vh = W * base / zoom, H * base / zoom
        mx, my = vw / 2 + 40, vh / 2 + 50
        ox = min(max(cx * self.w, mx), self.w - mx); oy = min(max(cy * self.h, my), self.h - my)
        k = self.d - 0.45
        depthzoom = 1 - k * 0.05 * (zoom - 1) * 3
        sx = ox + x * vw * depthzoom - k * px
        sy = oy + y * vh * depthzoom - k * py
        sx = cv2.resize(sx.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
        sy = cv2.resize(sy.astype(np.float32), (W, H), interpolation=cv2.INTER_LINEAR)
        return cv2.remap(self.im, sx, sy, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


def fog_layer(seed):
    r = np.random.default_rng(seed); f = np.zeros((H // 4, W // 2), np.float32)
    for k, a in ((4, 1.0), (8, 0.6), (17, 0.35), (36, 0.18)):
        f += a * cv2.resize(r.random((k, k)).astype(np.float32), (W // 2, H // 4), interpolation=cv2.INTER_CUBIC)
    f = (f - f.min()) / (f.max() - f.min())
    f = np.clip((f - 0.42) * 2.1, 0, 1)
    return np.concatenate([f, f[:, ::-1]], 1)


FOG = [fog_layer(1), fog_layer(2)]
yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
VIG = np.clip(1.12 - 0.62 * (((xx / W - 0.5) * 1.25) ** 2 + ((yy / H - 0.47) * 1.25) ** 2) * 1.9, 0.25, 1)[:, :, None].astype(np.float32)
GRAIN = [np.repeat(cv2.resize(rng.normal(0, 3.5, (H // 2, W // 2)).astype(np.float32), (W, H))[:, :, None], 3, 2) for _ in range(5)]


def wob(t, s):
    return math.sin(t * 1.3 + s) * 0.6 + math.sin(t * 2.9 + s * 2.1) * 0.3 + math.sin(t * 6.1 + s * 3.7) * 0.1


# ------------------------------------------------------------ Texte
def text(ctx, s, x, y, size, col, anchor=0.5, outline=0, scale=1.0, alpha=1.0):
    ctx.save()
    ctx.select_font_face(FONT); ctx.set_font_size(size)
    e = ctx.text_extents(s)
    ctx.translate(x, y); ctx.scale(scale, scale)
    ctx.move_to(-e.x_advance * anchor, size * 0.35)
    ctx.text_path(s)
    if outline:
        ctx.set_source_rgba(0, 0, 0, 0.92 * alpha); ctx.set_line_width(outline); ctx.stroke_preserve()
    ctx.set_source_rgba(*col, alpha); ctx.fill()
    ctx.restore()
    return e.x_advance


def panel(ctx, x, y, w, h, col, a=1.0, r=16):
    ctx.new_sub_path()
    for cx, cy, s in ((x + w - r, y + r, -0.5), (x + w - r, y + h - r, 0), (x + r, y + h - r, 0.5), (x + r, y + r, 1)):
        ctx.arc(cx, cy, r, s * math.pi, (s + 0.5) * math.pi)
    ctx.close_path(); ctx.set_source_rgba(*col, a); ctx.fill()


def hud(ctx, t, items):
    """items: [(Name, Wert, warnen)]"""
    x = 64
    for name, val, warn in items:
        ctx.select_font_face(FONT); ctx.set_font_size(58); w1 = ctx.text_extents(val).x_advance
        ctx.set_font_size(26); w2 = ctx.text_extents(name).x_advance
        w = max(w1, w2) + 44
        pulse = 0.5 + 0.5 * math.sin(t * 9) if warn else 0
        panel(ctx, x, 170, w, 124, (0.03 + 0.40 * pulse, 0.03, 0.05), 0.80)
        text(ctx, name, x + 22, 200, 26, (0.72, 0.75, 0.80), 0)
        text(ctx, val, x + 22, 250, 58, RED if warn else (1, 1, 1), 0)
        x += w + 14


def caption(ctx, words, t, hot):
    """Zwei bis drei Woerter gross in der Mitte, das gesprochene springt auf."""
    group = next((g for g in words if g[0][0] - 0.04 <= t < g[-1][1] + 0.10), None)
    if not group:
        return
    ctx.select_font_face(FONT); size = 104
    ctx.set_font_size(size)
    full = [w[2].upper() for w in group]
    width = sum(ctx.text_extents(w).x_advance for w in full) + 40 * (len(full) - 1)
    if width > 940:
        size *= 940 / width; ctx.set_font_size(size); width = 940
    x = W / 2 - width / 2
    for (a, b, raw), w in zip(group, full):
        adv = ctx.text_extents(w).x_advance
        if t >= a - 0.04:
            pop = 1 + 0.10 * (1 - ease((t - a + 0.04) / 0.13))
            key = re.sub(r"\W", "", raw).lower() in hot
            text(ctx, w, x + adv / 2, 1275, size, ACC if key else (1, 1, 1), 0.5, 22, pop)
        x += adv + 40 * size / 104


SOUNDS = {"schlag", "wisch", "tonne", "knurren", "atem", "handy", "anstieg", "stich"}
FX = {"beben", "zittern", "flackern", "glitch", "stille"}


def sound(x):
    """Versteht 'schlag@0', '@0 schlag' und 'schlag (@ende)' gleichermassen."""
    x = str(x).lower()
    name = next((w for w in re.findall(r"[a-z]+", x) if w in SOUNDS), None)
    at = re.search(r"@\s*(ende|\d+(?:\.\d+)?)", x)
    return name + ("@" + at.group(1) if at else "") if name else None


def clean(c, folder):
    """Macht aus dem, was die KI liefert, immer eine gueltige Bauanleitung."""
    have = sorted(int(m.group(1)) for m in (re.match(r"b(\d+)\.png$", f) for f in os.listdir(folder)) if m)
    if not have:
        raise SystemExit("Keine Bilder vorhanden")
    num = lambda v, d, a, b: min(b, max(a, float(v))) if isinstance(v, (int, float)) else d
    out, last = [], have[0]
    for l in c.get("lines") or []:
        txt = " ".join(str(l.get("text") or "").split())
        if not txt:
            continue
        want = [int(i) for i in l.get("images") or [] if str(i).isdigit()]
        imgs = [i for i in want if i in have] or [min(have, key=lambda h: abs(h - want[0])) if want else last]
        last = imgs[-1]
        d = l.get("abstand")
        d = [num(d[0], 0, 0, 999), num(d[1], 0, 0, 999)] if isinstance(d, list) and len(d) == 2 and any(d) else None
        out.append({"text": txt, "images": imgs[:4], "puls": num(l.get("puls"), 80, 55, 185), "mood": str(l.get("mood") or ""), "pause": num(l.get("pause"), 0.22, 0, 0.9),
                    "nebel": num(l.get("nebel"), 0.16, 0, 0.4), "fx": [f for f in l.get("fx") or [] if f in FX], "abstand": d,
                    "sounds": [x for x in map(sound, l.get("sounds") or []) if x][:3], "uhr": str(l.get("uhr") or "")[:5]})
    if not out:
        raise SystemExit("Kein Text vorhanden")
    ch = [str(x).upper()[:26] for x in c.get("choice") or [] if str(x).strip()][:2]
    return {"lines": out, "hot": [str(h) for h in c.get("hot") or []], "choice": ch if len(ch) == 2 else None, "uhr": str(c.get("uhr") or "")[:6]}


def main(cfg_path, folder, out):
    cfg = clean(json.load(open(cfg_path, encoding="utf-8")), folder)
    hot = {w.lower() for w in cfg.get("hot", [])}
    t, lines, voice = 0.15, [], []
    for i, l in enumerate(cfg["lines"]):
        p = f"{TMP}/{i}." + ("wav" if TEST else "mp3")
        wt = say(l["text"], p, l.get("mood", ""))
        a, lead = load(p); d = len(a) / SR
        ws = l["text"].split()
        if len(wt) == len(ws):
            tm = [(max(0, s - lead), e - lead, w) for (s, e, _), w in zip(wt, ws)]
        else:
            c = np.cumsum([0] + [len(w) + 2 + (4 if w[-1] in ".!?" else 0) for w in ws]) / sum(len(w) + 2 + (4 if w[-1] in ".!?" else 0) for w in ws) * d
            tm = [(c[k], c[k + 1] - 0.03, w) for k, w in enumerate(ws)]
        tm = [(s + t, e + t, w) for s, e, w in tm]
        groups, cur = [], []
        for w in tm:
            cur.append(w)
            if w[2][-1] in ".!?,:" or len(cur) == 3 or sum(len(q[2]) for q in cur) > 12:
                groups.append(cur); cur = []
        if cur: groups.append(cur)
        end = t + d + l.get("pause", 0.22)
        lines.append(dict(l, t0=t - (0.15 if i == 0 else 0), voice=t, vend=t + d, t1=end, groups=groups))
        voice.append((t, a)); t = end
    outro = cfg.get("choice")
    tail = 3.0 if outro else 1.0
    lines[-1]["t1"] += tail; total = lines[-1]["t1"]
    # Einstellungen: jedes Bild hoechstens rund 2 Sekunden, sonst Sprung naeher heran
    pics, shots = {}, []
    for l in lines:
        n = len(l["images"]); per = (l["t1"] - l["t0"]) / n
        for k, im in enumerate(l["images"]):
            if im not in pics:
                pics[im] = Pic(f"{folder}/b{im:02d}.png")
            a, b = l["t0"] + k * per, l["t0"] + (k + 1) * per
            cuts = 1 if per < 2.5 or l is lines[-1] else (2 if per < 4.4 else 3)
            for c in range(cuts):
                shots.append(dict(a=a + (b - a) * c / cuts, b=a + (b - a) * (c + 1) / cuts, im=im, lvl=c, fx=l.get("fx", []) if c == 0 else [], line=l))
    print(f"{total:.1f}s, {len(shots)} Einstellungen", flush=True)
    # ---- Ton
    n = int(total * SR); v = np.zeros(n + SR); fx = np.zeros(n + SR)
    for at, a in voice: put(v, a, at)
    for q, s in enumerate(shots):
        if q: put(fx, sfx("wisch"), s["a"] - 0.12, 0.30 if s["lvl"] else 0.5)
    for l in lines:
        for s in l.get("sounds", []):
            name, _, off = s.partition("@"); put(fx, sfx(name), (l["vend"] if off == "ende" else l["t0"] + float(off or 0)), 0.9)
    bpm = np.interp(np.arange(n) / SR, [l["voice"] for l in lines], [l.get("puls", 62) for l in lines])
    beat = 0.3
    while beat < total - 0.5:
        b = float(bpm[int(beat * SR)]); put(fx, sfx("herz"), beat, min(0.95, 0.10 + (b - 60) / 110)); beat += 60 / b
    T = np.arange(n) / SR
    drone = 0.5 * np.sin(2 * np.pi * 41.2 * T + 0.8 * np.sin(2 * np.pi * 0.13 * T)) + 0.3 * np.sin(2 * np.pi * 61.9 * T + np.sin(2 * np.pi * 0.09 * T)) + 0.16 * np.sin(2 * np.pi * 82.9 * T) + 0.30 * noise(n, 220) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.17 * T))
    tension = np.clip((bpm - 60) / 90, 0, 1)
    drone = drone * (0.09 + 0.10 * tension) + 0.028 * tension * np.sin(2 * np.pi * 466 * T + 2 * np.sin(2 * np.pi * 5.1 * T)) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.21 * T))
    for l in lines:  # bedrohliche Stille
        if "stille" in l.get("fx", []):
            a, b = int(l["t0"] * SR), int(l["t1"] * SR); drone[a:b] *= 0.12
    mix = np.tanh((v[:n] + fx[:n] * 0.62 + drone) * 1.15) * 0.92
    with wave.open(f"{TMP}/mix.wav", "wb") as f:
        f.setnchannels(1); f.setsampwidth(2); f.setframerate(SR); f.writeframes((np.clip(mix, -1, 1) * 32767).astype("<i2").tobytes())
    ff = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", f"{TMP}/mix.wav",
                           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "44100", "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-maxrate", "4600k", "-bufsize", "9M", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                           "-movflags", "+faststart", "-shortest", out], stdin=subprocess.PIPE)
    ov = np.zeros((H, W, 4), np.uint8); surf = cairo.ImageSurface.create_for_data(ov, cairo.FORMAT_ARGB32, W, H); ctx = cairo.Context(surf); ctx.set_line_join(cairo.LINE_JOIN_ROUND)
    phase, q = 0.0, 0
    for fr in range(int(total * FPS)):
        t = fr / FPS
        while q < len(shots) - 1 and t >= shots[q]["b"]: q += 1
        s, l = shots[q], shots[q]["line"]; p = pics[s["im"]]
        u, since = (t - s["a"]) / (s["b"] - s["a"]), t - s["a"]
        puls = float(np.interp(t, [z["voice"] for z in lines], [z.get("puls", 62) for z in lines]))
        phase += puls / 60 / FPS; thump = math.exp(-(phase % 1) * 9) * max(0, (puls - 85) / 70)
        rnd = (s["im"] * 7 + s["lvl"] * 3) % 4; sx, sy = (1, -1, 1, -1)[rnd], (-1, 0.4, 1, -0.5)[rnd]
        zoom0 = (1.05, 1.42, 1.85)[s["lvl"]]
        out_ = (s["im"] + s["lvl"]) % 3 == 2
        zoom = zoom0 + (0.16 * (1 - ease(u)) if out_ else 0.16 * ease(u) ** 0.9) + 0.030 * thump
        zoom += 0.30 * max(0, 1 - since / 0.16) ** 2  # Schnitt springt ins Bild
        fxx, fyy = p.focus; mixf = (0.35, 0.9, 1.0)[s["lvl"]]
        cx, cy = 0.5 + (fxx - 0.5) * mixf, 0.5 + (fyy - 0.5) * mixf
        shake = 0.0025
        for name in s["fx"]:
            if name == "beben": shake += 0.020 * math.exp(-since * 2.4)
            if name == "zittern": shake += 0.006
        if "beben" in s["fx"] or "zittern" in s["fx"]:
            cx += shake * math.sin(t * 71); cy += shake * math.cos(t * 63)
        cx += 0.004 * wob(t, 1); cy += 0.004 * wob(t, 5)
        amp = 62 * (1.0 if s["lvl"] == 0 else 0.7)
        img = p.view(cx, cy, zoom, sx * amp * (ease(u) * 2 - 1), sy * amp * 0.55 * (ease(u) * 2 - 1)).astype(np.float32)
        # Nebel in zwei Tiefen
        for k, F in enumerate(FOG):
            off = int(t * (34, -58)[k]) % (W // 2)
            f = cv2.resize(np.roll(F, off, 1)[:, :W // 2], (W, H), interpolation=cv2.INTER_LINEAR)
            f *= np.clip((yy / H - 0.25) * 1.3, 0, 1) * l.get("nebel", 0.20) * (1.0, 0.7)[k]
            img += f[:, :, None] * np.array((150, 138, 112), np.float32)
        light = 1.0
        if "flackern" in s["fx"]: light = 0.72 + 0.34 * (math.sin(t * 37) * math.sin(t * 13.7) > -0.25)
        img *= VIG * light
        img[:, :, 2] += 26 * thump
        if since < 0.07 and s["lvl"] == 0 and q: img += 70 * (1 - since / 0.07)
        img += GRAIN[fr % 5]
        if "glitch" in s["fx"] and since < 0.32:
            for _ in range(7):
                y0 = int(rng.integers(0, H - 90)); hh = int(rng.integers(14, 90)); img[y0:y0 + hh] = np.roll(img[y0:y0 + hh], int(rng.integers(-130, 130)), 1)
            img[:, :, 2] = np.roll(img[:, :, 2], 14, 1); img[:, :, 0] = np.roll(img[:, :, 0], -14, 1)
        # Texte
        ctx.set_operator(cairo.OPERATOR_CLEAR); ctx.paint(); ctx.set_operator(cairo.OPERATOR_OVER)
        items = ([("UHRZEIT", l["uhr"] or cfg["uhr"], False)] if l["uhr"] or cfg["uhr"] else []) + [ ("PULS", str(int(puls + 2 * math.sin(t * 1.7))), puls > 105)]
        if l.get("abstand"):
            a0, a1 = l["abstand"]; val = a0 + (a1 - a0) * ease((t - l["t0"]) / (l["t1"] - l["t0"])); items.append(("ABSTAND", f"{val:.0f} m" if val >= 1 else "0 m", val < 30))
        if t > 0.5: hud(ctx, t, items)
        if t < l["vend"] + 0.15 or l is not lines[-1]: caption(ctx, l["groups"], t, hot)
        if outro and t > lines[-1]["vend"] + 0.10:
            a = t - lines[-1]["vend"] - 0.10
            for k, (txt, col) in enumerate(((outro[0], ACC), (outro[1], (0.36, 0.86, 0.95)))):
                e = ease((a - k * 0.22) / 0.25); w = 860
                if e > 0:
                    x = W / 2 - w / 2 + (1 - e) * (-900 if k == 0 else 900)
                    panel(ctx, x, 1010 + k * 210, w, 170, (0.03, 0.03, 0.05), 0.90, 26); panel(ctx, x, 1010 + k * 210, 150, 170, col, 1, 26)
                    text(ctx, "AB"[k], x + 75, 1095 + k * 210, 104, DARK); ctx.select_font_face(FONT); ctx.set_font_size(68); text(ctx, txt, x + 184, 1095 + k * 210, 68 * min(1, 650 / ctx.text_extents(txt).x_advance), (1, 1, 1), 0)
            if a > 0.7: text(ctx, "A oder B? Schreib's in die Kommentare", W / 2, 1475, 44, (1, 1, 1), 0.5, 12)
        surf.flush()
        al = ov[:, :, 3:4].astype(np.float32) / 255
        img = np.clip(img, 0, 255) * (1 - al) + ov[:, :, :3]
        ff.stdin.write(img.astype(np.uint8).tobytes())
        if fr % 300 == 0: print("Bild", fr, flush=True)
    ff.stdin.close(); ff.wait()
    print("Fertig", out, os.path.getsize(out) // 1024, "KB")


if __name__ == "__main__":
    main(*sys.argv[1:4])
