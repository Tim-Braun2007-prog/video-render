import asyncio, json, os, subprocess, urllib.parse, urllib.request

W, H, FPS = 1080, 1920, 30
payload = json.loads(os.environ["PAYLOAD"])
os.makedirs("out", exist_ok=True)


def run(cmd):
    subprocess.run(cmd, check=True)


# 1) Sprache (Microsoft Edge TTS, kein API-Key noetig)
import edge_tts


async def tts():
    await edge_tts.Communicate(payload["narration"], payload.get("voice", "de-DE-KatjaNeural")).save("out/voice.mp3")


asyncio.run(tts())
dur = float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", "out/voice.mp3"]).decode().strip())

# 2) Szenen: Pexels-Clips (wenn Secret PEXELS_API_KEY gesetzt), sonst Farbverlauf
queries = payload.get("scene_queries") or ["background"]
seg = dur / len(queries)
key = os.environ.get("PEXELS_API_KEY")
colors = ["0x1f3b73", "0x5a189a", "0x0b6e4f", "0x9d0208", "0x1d4e89", "0x3d348b"]


def fetch_pexels(q, path):
    url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode({"query": q, "orientation": "portrait", "per_page": 5})
    req = urllib.request.Request(url, headers={"Authorization": key, "User-Agent": "n8n-render"})
    data = json.load(urllib.request.urlopen(req, timeout=30))
    for v in data.get("videos", []):
        files = [f for f in v["video_files"] if f.get("width") and f["width"] <= 1080 and f["file_type"] == "video/mp4"]
        if files:
            best = max(files, key=lambda f: f["width"])
            r = urllib.request.Request(best["link"], headers={"User-Agent": "n8n-render"})
            open(path, "wb").write(urllib.request.urlopen(r, timeout=120).read())
            return True
    return False


parts = []
for i, q in enumerate(queries):
    raw = f"out/raw{i}.mp4"
    part = f"out/part{i}.mp4"
    got = False
    if key:
        try:
            got = fetch_pexels(q, raw)
        except Exception as e:
            print("Pexels fehlgeschlagen fuer", q, e)
    if got:
        run(["ffmpeg", "-y", "-stream_loop", "-1", "-i", raw, "-t", f"{seg:.3f}", "-vf",
             f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}", "-an",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", part])
    else:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c={colors[i % len(colors)]}:s={W}x{H}:d={seg:.3f}:r={FPS}",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", part])
    parts.append(part)

with open("out/list.txt", "w") as f:
    for p in parts:
        f.write("file '" + os.path.basename(p) + "'\n")
run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "out/list.txt", "-c", "copy", "out/silent.mp4"])

# 3) Untertitel gleichmaessig ueber die Sprechdauer verteilen
raw_sub = payload.get("subtitles") or payload.get("headline") or ""
lines = [l.strip() for l in raw_sub.replace("\\n", "\n").split("\n") if l.strip()] or [payload.get("headline", "")]
step = dur / len(lines)


def ts(t):
    h, m, s = int(t // 3600), int(t % 3600 // 60), t % 60
    return f"{h:02d}:{m:02d}:{s:06.3f}".replace(".", ",")


with open("out/subs.srt", "w", encoding="utf-8") as f:
    for i, l in enumerate(lines):
        f.write(f"{i + 1}\n{ts(i * step)} --> {ts((i + 1) * step)}\n{l}\n\n")

# 4) Zusammenfuegen
run(["ffmpeg", "-y", "-i", "out/silent.mp4", "-i", "out/voice.mp3", "-vf",
     "subtitles=out/subs.srt:force_style='FontName=DejaVu Sans,FontSize=16,Alignment=2,MarginV=250,Outline=2,Bold=1'",
     "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", "out/video.mp4"])
print("Fertig:", os.path.getsize("out/video.mp4"), "Bytes")
