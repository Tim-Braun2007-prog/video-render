import json, os, re, subprocess, sys, time, urllib.request
model, idx = sys.argv[1], int(sys.argv[2])
def api(u): return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": "x", **({"Authorization": "Bearer " + os.environ["GH_TOKEN"]} if "github" in u else {})})))
def dl(repo, pat, out):
    fs = [f["path"] for f in api(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true") if f["type"] == "file"]
    hit = [f for f in fs if re.search(pat, f, re.I)]
    print(repo, "->", hit or fs, flush=True)
    subprocess.run(["curl", "-sSL", "--retry", "3", "-o", out, f"https://huggingface.co/{repo}/resolve/main/{hit[0]}"], check=True)
    print(out, os.path.getsize(out) // 2**20, "MB", flush=True)
rel = api("https://api.github.com/repos/leejet/stable-diffusion.cpp/releases?per_page=5")
assets = [a for r in rel for a in r["assets"]]
print([a["name"] for a in rel[0]["assets"]])
a = [a for a in assets if re.search(r"linux", a["name"], re.I) and re.search(r"x86_64|x64", a["name"], re.I) and not re.search(r"vulkan|rocm|cuda|sycl|arm", a["name"], re.I)][0]
subprocess.run(["curl", "-sSL", "-o", "sd.zip", a["browser_download_url"]], check=True); subprocess.run(["unzip", "-qo", "sd.zip", "-d", "sd"], check=True)
exe = subprocess.check_output("find sd -name 'sd-cli' -o -name 'sd' -type f | head -1", shell=True, text=True).strip()
os.chmod(exe, 0o755); os.environ["LD_LIBRARY_PATH"] = os.path.dirname(os.path.abspath(exe))
t = time.time()
dl("unsloth/Qwen3-4B-GGUF", r"Q4_K_M\.gguf$", "llm.gguf")
if model == "zimage":
    dl("leejet/Z-Image-Turbo-GGUF", r"Q4_K(_M)?\.gguf$|Q4_0\.gguf$", "m.gguf"); dl("Comfy-Org/z_image_turbo", r"vae/ae\.safetensors$", "vae.st"); steps = "8"
else:
    dl("leejet/FLUX.2-klein-4B-GGUF", r"Q4_0\.gguf$|Q4_K(_M)?\.gguf$", "m.gguf"); dl("Comfy-Org/flux2-klein-4B", r"vae.*\.safetensors$", "vae.st"); steps = "4"
print("geladen", round(time.time() - t), "s", flush=True)
S = json.load(open("story.json")); STYLE = S["style"]; P = [p.replace("{hero}", S["hero"]) for p in S["images"]]
os.makedirs("bilder", exist_ok=True)
t = time.time()
r = subprocess.run([exe, "--diffusion-model", "m.gguf", "--llm", "llm.gguf", "--vae", "vae.st", "-p", (S["style_leer"] if idx in S.get("leer", []) else STYLE) + P[idx], "--cfg-scale", "1.0", "--steps", steps, "-W", "512", "-H", "912", "--diffusion-fa", "-t", "4", "-s", str(700 + idx), "-o", f"bilder/b{idx:02d}.png"], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
print(r.stdout[-2500:]); print("FERTIG", model, idx, round(time.time() - t), "s", r.returncode)
sys.exit(r.returncode)
