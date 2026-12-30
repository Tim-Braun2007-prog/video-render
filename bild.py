"""Malt ein Bild der Geschichte mit FLUX.2 klein 4B (Apache 2.0) ohne Grafikkarte.
Aufruf: python bild.py film.json <nummer>
"""
import json, os, re, subprocess, sys, time, urllib.request

cfg, idx = json.load(open(sys.argv[1], encoding="utf-8")), int(sys.argv[2])
LOOK = "bold clean black outlines, flat cel shading with painted light, richly detailed background, cinematic composition, vertical frame, no watermark, "
PALETTE = str(cfg.get("palette") or "night, teal and deep blue palette with one warm orange light accent") + ". "
MIT = "Dark atmospheric 2D cartoon illustration, people are simple stick figures with big round plain white heads, small black dot eyes and thin black arms and legs, " + LOOK + PALETTE
OHNE = "Dark atmospheric 2D cartoon illustration, completely empty of people, no characters, " + LOOK + PALETTE
im = cfg["images"][idx]
im = im if isinstance(im, dict) else {"prompt": im, "people": True}
hero = str(cfg.get("hero") or "a stick figure with a big round white head, messy black hair and a bright orange hoodie")
text = str(im["prompt"])
ALLEIN = ("Dark atmospheric 2D cartoon illustration of exactly one single character, alone, nobody else in the picture, no background people. The character is a simple stick figure with a big round plain white head, "
          "thin black arms and legs and a very expressive exaggerated cartoon face, " + LOOK + PALETTE)
andere = re.search(r"stick.figure|people|crowd|neighbou?rs?|woman|\bman\b|figures|girl|boy|everyone", text.replace("{hero}", ""), re.I)
prompt = (OHNE if not im.get("people", True) else MIT if andere else ALLEIN) + text.replace("{hero}", hero, 1).replace("{hero}", "the same character")


def api(u):
    h = {"User-Agent": "film"}
    if "api.github" in u and os.environ.get("GH_TOKEN"):
        h["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
    for n in range(5):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(u, headers=h), timeout=60))
        except Exception as e:
            print("neuer Versuch", u, e, flush=True)
            time.sleep(5 * (n + 1))
    raise SystemExit("nicht erreichbar: " + u)


def dl(repo, pat, out):
    if os.path.exists(out) and os.path.getsize(out) > 2 ** 20:
        return
    fs = [f["path"] for f in api(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true") if f["type"] == "file"]
    hit = [f for f in fs if re.search(pat, f, re.I)][0]
    subprocess.run(["curl", "-sSLf", "--retry", "5", "--retry-all-errors", "-o", out, f"https://huggingface.co/{repo}/resolve/main/{hit}"], check=True)


os.makedirs("modell", exist_ok=True)
if not os.path.exists("modell/sd"):
    rel = [a for r in api("https://api.github.com/repos/leejet/stable-diffusion.cpp/releases?per_page=5") for a in r["assets"]]
    a = next(a for a in rel if re.search("linux", a["name"], re.I) and re.search("x86_64|x64", a["name"], re.I) and not re.search("vulkan|rocm|cuda|sycl|arm", a["name"], re.I))
    subprocess.run(["curl", "-sSLf", "--retry", "5", "-o", "sd.zip", a["browser_download_url"]], check=True)
    subprocess.run(["unzip", "-qo", "sd.zip", "-d", "modell/sd"], check=True)
exe = subprocess.check_output("find modell/sd -type f \\( -name sd-cli -o -name sd \\) | sort -r | head -1", shell=True, text=True).strip()
os.chmod(exe, 0o755)
os.environ["LD_LIBRARY_PATH"] = os.path.dirname(os.path.abspath(exe))
dl("unsloth/Qwen3-4B-GGUF", r"Q4_K_M\.gguf$", "modell/llm.gguf")
dl("leejet/FLUX.2-klein-4B-GGUF", r"Q4_0\.gguf$|Q4_K(_M)?\.gguf$", "modell/bild.gguf")
dl("Comfy-Org/flux2-klein-4B", r"vae.*\.safetensors$", "modell/vae.safetensors")
os.makedirs("bilder", exist_ok=True)
t = time.time()
r = subprocess.run([exe, "--diffusion-model", "modell/bild.gguf", "--llm", "modell/llm.gguf", "--vae", "modell/vae.safetensors", "-p", prompt, "--cfg-scale", "1.0", "--steps", "4",
                    "-W", "512", "-H", "912", "--diffusion-fa", "-t", "4", "-s", str(int(cfg.get("seed") or 100) + idx), "-o", f"bilder/b{idx:02d}.png"])
print("Bild", idx, round(time.time() - t), "s")
sys.exit(r.returncode)
