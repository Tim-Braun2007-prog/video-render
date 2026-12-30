import asyncio, os, subprocess, sys, time
os.makedirs("proben", exist_ok=True)
A = "Warte mal, du hast den Chef angeschrien, obwohl da gar keiner saß?"
B = "Ich schwöre, der Pudding hat zuerst geguckt!"
mode = sys.argv[1]
if mode == "edge":
    import edge_tts
    async def go():
        have = {v["ShortName"] for v in await edge_tts.list_voices()}
        multi = sorted(v for v in have if "Multilingual" in v or v.startswith("de-"))
        print("Stimmen:", multi)
        for v in multi:
            t = time.time()
            try:
                await edge_tts.Communicate(A + " " + B, v, rate="+6%").save(f"proben/edge_{v}.mp3")
                print("ok", v, round(time.time() - t, 1))
            except Exception as e:
                print("fehler", v, e)
    asyncio.run(go())
elif mode == "piper":
    for v in ("de_DE-thorsten-high", "de_DE-thorsten_emotional-medium"):
        subprocess.run([sys.executable, "-m", "piper.download_voices", v], check=False)
        subprocess.run([sys.executable, "-m", "piper", "-m", v, "-f", f"proben/piper_{v}.wav", "--", A + " " + B], check=False)
else:
    import torch, torchaudio as ta
    _l = torch.load
    torch.load = lambda *a, **k: _l(*a, **{**k, "map_location": "cpu"})
    from chatterbox.mtl_tts import ChatterboxMultilingualTTS
    t = time.time()
    m = ChatterboxMultilingualTTS.from_pretrained(device="cpu")
    print("geladen", round(time.time() - t))
    for name, ex in (("normal", 0.5), ("lebhaft", 0.8)):
        t = time.time()
        w = m.generate(A + " " + B, language_id="de", exaggeration=ex, cfg_weight=0.4)
        d = w.shape[-1] / m.sr
        ta.save(f"proben/chatterbox_{name}.wav", w, m.sr)
        print(name, "Audio", round(d, 1), "s, Rechenzeit", round(time.time() - t, 1), "s", flush=True)
