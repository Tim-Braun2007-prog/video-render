"""Berechnet zu jedem Bild eine Tiefenkarte fuer die 3D-Kamerafahrt (Depth Anything V2 Small, Apache 2.0)."""
import glob, json, os, re, subprocess, urllib.request
import cv2, numpy as np, onnxruntime as ort
repo = "onnx-community/depth-anything-v2-small"
fs = [f["path"] for f in json.load(urllib.request.urlopen(f"https://huggingface.co/api/models/{repo}/tree/main?recursive=true"))]
f = next(x for x in fs if x.endswith("onnx/model.onnx"))
subprocess.run(["curl", "-sSL", "-o", "tiefe.onnx", f"https://huggingface.co/{repo}/resolve/main/{f}"], check=True)
s = ort.InferenceSession("tiefe.onnx", providers=["CPUExecutionProvider"])
for p in sorted(glob.glob("bilder/b*.png")):
    im = cv2.cvtColor(cv2.imread(p), cv2.COLOR_BGR2RGB)
    x = cv2.resize(im, (392, 700), interpolation=cv2.INTER_CUBIC).astype(np.float32) / 255
    x = ((x - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]).transpose(2, 0, 1)[None].astype(np.float32)
    d = s.run(None, {s.get_inputs()[0].name: x})[0].squeeze()
    d = (d - d.min()) / (d.max() - d.min() + 1e-6)
    cv2.imwrite(p.replace(".png", "_tiefe.png"), (d * 255).astype(np.uint8))
print("Tiefe fertig")
