#!/usr/bin/env python3
"""mp3.py — färdiga röstfiler för Länkorden.

Appen säger exakt:
  - r.a + ' ' + r.b           (engelska)
  - r.forkl                   (svenska)
  - 'Inte riktigt. Försök igen.'  (svenska)
  - 'Nivå N klar. Du fick K stjärnor.' (svenska, alla N=1..3, K=0..10)

Röst: Shipholms omni (svenska och engelska).
Kör: SHIPHOLM_API_KEY=… python3 mp3.py   (skriver public/ljud/*.mp3, lines.js, rosten.js)
"""
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PUB = os.path.join(HERE, "public")
LJUD = os.path.join(PUB, "ljud")
os.makedirs(LJUD, exist_ok=True)


def load_data():
    """Läs DATA ur public/data.js med node (den exporterar module.exports)."""
    out = subprocess.run(
        ["node", "-e",
         "const vm=require('vm'),fs=require('fs');const s={module:{exports:{}}};"
         "vm.createContext(s);vm.runInContext(fs.readFileSync('public/data.js','utf8'),s);"
         "process.stdout.write(JSON.stringify(s.module.exports.DATA))"],
        cwd=HERE, capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


# Shipholm's voice `omni` through the speak tool on Shipholm's MCP API. The key is read from the
# environment (SHIPHOLM_API_KEY) and never written to the repository. The app credits the voice on
# its start screen and in full in the teacher box of index.html.
SHIPHOLM_MCP = "https://api.shipholm.com/mcp"
OMNI_SPEED = 0.95  # a little slower, like the old "-4%"


def _mcp(body, sid=None):
    key = os.environ.get("SHIPHOLM_API_KEY")
    if not key:
        raise SystemExit("SHIPHOLM_API_KEY saknas (en API-nyckel till Shipholm)")
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
         "Authorization": "Bearer " + key}
    if sid:
        h["Mcp-Session-Id"] = sid
    req = urllib.request.Request(SHIPHOLM_MCP, json.dumps(body).encode("utf-8"), h)
    with urllib.request.urlopen(req, timeout=600) as r:
        t = r.read().decode("utf-8")
        sid = r.headers.get("Mcp-Session-Id") or sid
    if not t.lstrip().startswith("{"):
        t = [l[5:] for l in t.splitlines() if l.startswith("data:")][-1]
    return json.loads(t), sid


def speak_omni(rader):
    """rader: [(fid, text), …] -> {fid: url} for the lines omni read (never nst's stand-in)."""
    _, sid = _mcp({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "skolappar-mp3", "version": "1"}}})
    r, _ = _mcp({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
        "name": "speak", "arguments": {"voice": "omni", "speed": OMNI_SPEED,
                                       "lines": [{"id": i, "text": t} for i, t in rader]}}}, sid)
    res = r.get("result") or {}
    out = res.get("structuredContent")
    if out is None:
        out = json.loads((res.get("content") or [{}])[0].get("text") or "{}")
    return {f["id"]: f["url"] for f in out.get("files", [])
            if f.get("read_by", "omni") == "omni"}


def synth_alla(rader):
    """rader: [(fid, text), …]. Makes the files that are missing, 20 lines per call, one call at a
    time (omni runs on a single GPU). Returns the set of fids that have a file."""
    def finns(fid):
        p = os.path.join(LJUD, fid + ".mp3")
        return os.path.exists(p) and os.path.getsize(p) > 400
    kvar = [(f, t) for f, t in dict(rader).items() if not finns(f)]
    for forsok in range(6):
        if not kvar:
            break
        if forsok:
            time.sleep(60)  # omni away: wait, then only the lines that are left
        for n in range(0, len(kvar), 20):
            for fid, url in speak_omni(kvar[n:n + 20]).items():
                urllib.request.urlretrieve(url, os.path.join(LJUD, fid + ".mp3"))
            print(f"{min(n + 20, len(kvar))}/{len(kvar)}", flush=True)
        kvar = [(f, t) for f, t in kvar if not finns(f)]
    return {f for f, _ in rader if finns(f)}


# The voices the files were first made with (edge-tts). Only used for the file ids, so the names
# of the existing files stay the same: id = sha1(ID_VOICE + "|" + text)[:10].
ID_VOICE_EN = "en-US-AriaNeural"
ID_VOICE_SV = "sv-SE-SofieNeural"


def fid_for(text, voice):
    return hashlib.sha1((voice + "|" + text).encode("utf-8")).hexdigest()[:10]


def main():
    data = load_data()
    rader = []
    for r in data:
        rader.append((r["a"] + " " + r["b"], ID_VOICE_EN))
        rader.append((r["forkl"], ID_VOICE_SV))
    rader.append(("Inte riktigt. Försök igen.", ID_VOICE_SV))
    for n in (1, 2, 3):
        for k in range(0, 11):
            rader.append((f"Nivå {n} klar. Du fick {k} stjärnor."
                          if k != 1 else f"Nivå {n} klar. Du fick 1 stjärna.",
                          ID_VOICE_SV))

    klara = synth_alla([(fid_for(text, voice), text) for text, voice in rader])
    lines = {}
    miss = 0
    for text, voice in rader:
        fid = fid_for(text, voice)
        if fid not in klara:
            miss += 1
            print("MISS", text[:60])
            continue
        lines[text] = fid

    with open(os.path.join(LJUD, "lines.js"), "w", encoding="utf-8") as f:
        f.write("window.__ROST = " + json.dumps(lines, ensure_ascii=False) + ";\n")
    dst = os.path.join(LJUD, "rosten.js")
    src = os.path.join(HERE, "..", "tools", "rosten.js")
    open(dst, "w", encoding="utf-8").write(open(src, encoding="utf-8").read())
    print(f"lines: {len(lines)}  miss: {miss}")


if __name__ == "__main__":
    main()