import asyncio, json, os, subprocess, time, urllib.parse, urllib.request

W, H, FPS = 1080, 1920, 30
payload = json.loads(os.environ["PAYLOAD"])
os.makedirs("out", exist_ok=True)


def run(cmd):
    subprocess.run(cmd, check=True)


# 1) Sprache mit Wortzeiten (Edge TTS, kein Key noetig)
import edge_tts

VOICE = payload.get("voice", "de-DE-SeraphinaMultilingualNeural")
RATE = payload.get("rate", "+6%")
words = []


async def tts():
    try:
        com = edge_tts.Communicate(payload["narration"], VOICE, rate=RATE, boundary="WordBoundary")
    except TypeError:
        com = edge_tts.Communicate(payload["narration"], VOICE, rate=RATE)
    with open("out/voice.mp3", "wb") as f:
        async for chunk in com.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7
                words.append((start, start + chunk["duration"] / 1e7, chunk["text"]))


asyncio.run(tts())
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "out/voice.mp3"]).decode().strip())

# 2) Szenen: KI-Bild pro Szene mit langsamem Zoom
queries = payload.get("scene_queries") or ["abstract background"]
seg = dur / len(queries)
frx = int(seg * FPS) + 1
STYLE = ", cinematic photo, dramatic lighting, vertical 9:16, ultra detailed, no text, no logos, no faces"
colors = ["0x1f3b73", "0x5a189a", "0x0b6e4f", "0x9d0208", "0x1d4e89", "0x3d348b"]


def fetch_image(q, path, seed):
    prompt = urllib.parse.quote(q + ", " + payload.get("theme", "") + STYLE)
    url = f"https://image.pollinations.ai/prompt/{prompt}?width={W}&height={H}&nologo=true&seed={seed}"
    for attempt in range(6):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "n8n-render"})
            data = urllib.request.urlopen(req, timeout=180).read()
            if len(data) > 10000:
                open(path, "wb").write(data)
                return True
        except Exception as e:
            print("Bild fehlgeschlagen", q, e)
        time.sleep(8 * (attempt + 1))
    return False


parts = []
last_img = None
for i, q in enumerate(queries):
    img = f"out/img{i}.jpg"
    part = f"out/part{i}.mp4"
    if i > 0:
        time.sleep(4)
    if fetch_image(q, img, int(time.time()) + i):
        last_img = img
    elif last_img:
        print("Nehme das vorherige Bild noch einmal fuer Szene", i)
        img = last_img
    else:
        img = None
    if img:
        if i % 2 == 0:
            z = "min(zoom+0.0006,1.15)"
        else:
            z = "if(eq(on,0),1.15,max(zoom-0.0006,1.0))"
        vf = f"scale=1620:2880,zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frx}:s={W}x{H}:fps={FPS}"
        run(["ffmpeg", "-y", "-i", img, "-vf", vf, "-t", f"{seg:.3f}", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", part])
    else:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={colors[i % len(colors)]}:s={W}x{H}:d={seg:.3f}:r={FPS}",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", part])
    parts.append(part)

with open("out/list.txt", "w") as f:
    for p in parts:
        f.write("file '" + os.path.basename(p) + "'\n")
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "out/list.txt", "-c", "copy", "out/silent.mp4"])

# 3) Untertitel: je 3 Woerter, passend zur Stimme
events = []
if words:
    group = 3
    for k in range(0, len(words), group):
        chunk = words[k:k + group]
        end = words[k + group][0] if k + group < len(words) else chunk[-1][1]
        events.append((chunk[0][0], end, " ".join(w[2] for w in chunk)))
else:
    raw_sub = payload.get("subtitles") or payload.get("headline") or ""
    lines = [l.strip() for l in raw_sub.replace("\\n", "\n").split("\n") if l.strip()] or [payload.get("headline", "")]
    step = dur / len(lines)
    for i, l in enumerate(lines):
        events.append((i * step, (i + 1) * step, l))


def ass_time(t):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


with open("out/subs.ass", "w", encoding="utf-8") as f:
    f.write("[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\n\n")
    f.write("[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV\n")
    f.write("Style: Default,DejaVu Sans,84,&H00FFFFFF,&H00000000,&H00000000,1,1,7,2,5,60,60,0\n\n")
    f.write("[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    for s, e, t in events:
        f.write(f"Dialogue: 0,{ass_time(s)},{ass_time(e)},Default,,0,0,0,,{t.upper()}\n")

# 4) Zusammenfuegen
run(["ffmpeg", "-y", "-i", "out/silent.mp4", "-i", "out/voice.mp3", "-vf", "ass=out/subs.ass",
     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "out/video.mp4"])
print("Fertig:", os.path.getsize("out/video.mp4"), "Bytes")
