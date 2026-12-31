#!/usr/bin/env python3
"""Put one voice on top of another: the source keeps the accent, rhythm and acting, the target gives the sound.

    PY=scratch/voice-convert/env/bin/python
    $PY tools/voice_convert.py line1.wav line2.wav --target bus-driver.wav --out-dir scratch/driver --json
    python3 tools/voice_convert.py --check line1.wav --target bus-driver.wav     # looks at the files, loads no model

Runs on this computer with Chatterbox voice conversion (MIT), in its own environment: see docs/voiceover.md,
"One voice on top of another". Nothing is uploaded. The first run downloads about 1 GB of weights unless
--model points at a folder that has them. Chatterbox marks its output with an inaudible watermark, and this tool
keeps it. Use only voices whose owners have agreed.

Each run adds to OUT_DIR/voice-convert.json what made each file: the hashes of both voices, the seed and the version.
"""
import argparse
import contextlib
import glob
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

VERSION = "0.1.7"
TARGET_SECONDS = 10  # Chatterbox reads no more than this from the start of the target
RECORD = "voice-convert.json"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def seconds(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                              "stream=codec_type:format=duration", "-of", "json", str(path)],
                             capture_output=True, text=True, check=True).stdout
        info = json.loads(out)
        return float(info["format"]["duration"]) if info.get("streams") else 0.0
    except FileNotFoundError:
        raise ValueError("ffprobe is missing: install FFmpeg")
    except (subprocess.CalledProcessError, KeyError, ValueError):
        return 0.0


def read_record(out_dir):
    path = out_dir / RECORD
    if not path.exists():
        return {"files": {}}
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        record = None
    if not isinstance(record, dict) or not isinstance(record.get("files"), dict):
        raise ValueError(f"{path} is not a record this tool can read: move it away or choose another --out-dir")
    return record


def expand(sources):
    """Windows shells hand over *.mp3 as it stands."""
    found = []
    for path in sources:
        matches = [] if path.exists() else sorted(glob.glob(str(path)))
        found += [Path(m) for m in matches] or [path]
    return found


def plan(sources, target, out_dir, overwrite=False):
    """Check every file before a model loads. Returns [(source, output)] and a list of warnings."""
    if not sources:
        raise ValueError("Give at least one recording to convert")
    for path in [*sources, target]:
        if not path.is_file():
            raise ValueError(f"No such file: {path}")
        if seconds(path) < 0.1:
            raise ValueError(f"No sound could be read from {path}. If it plays elsewhere, convert it to WAV first")
    jobs, seen = [], set()
    for path in sources:
        out = out_dir / f"{path.stem}.wav"
        key = str(out).casefold()  # Line.wav and line.wav are one file on most Macs and on Windows
        if key in seen:
            raise ValueError(f"Two recordings would both be written to {out}: rename one")
        if out.exists() and any(out.samefile(p) for p in [*sources, target]):
            raise ValueError(f"{out} would overwrite an input: choose another --out-dir")
        if out.exists() and not overwrite:
            raise ValueError(f"{out} is there already: choose another --out-dir, or add --overwrite")
        seen.add(key)
        jobs.append((path, out))
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"{out_dir} is a file, not a folder")
    read_record(out_dir)
    warnings = []
    length = seconds(target)
    if length > TARGET_SECONDS + 0.5:
        warnings.append(f"Only the first {TARGET_SECONDS} s of the target are used, and it is {length:.0f} s long: "
                        "put the best ten seconds first")
    elif length < 5:
        warnings.append(f"The target is only {length:.1f} s long: 5 to 10 s gives the voice more to copy")
    return jobs, warnings


def pick_device(wanted, torch):
    if wanted != "auto":
        return wanted
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def load(model, device):
    """ChatterboxVC without the package's __init__, which would import the text to speech half too."""
    import importlib.util
    import types
    spec = importlib.util.find_spec("chatterbox")
    if spec is None:
        raise RuntimeError("Chatterbox is not in this Python. Set it up as in docs/voiceover.md, "
                           "'One voice on top of another', and run the tool with that environment's Python")
    if "chatterbox" not in sys.modules:
        package = types.ModuleType("chatterbox")
        package.__path__ = list(spec.submodule_search_locations)
        sys.modules["chatterbox"] = package
    import torch
    import perth
    from chatterbox.vc import ChatterboxVC
    if perth.PerthImplicitWatermarker is None:
        raise RuntimeError('The watermark package could not load. Install "setuptools<81" in this environment')
    device = pick_device(device, torch)
    return (ChatterboxVC.from_local(model, device) if model else ChatterboxVC.from_pretrained(device)), device


def write_record(out_dir, entries):
    path = out_dir / RECORD
    record = read_record(out_dir)
    record["files"].update(entries)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def convert(jobs, target, out_dir, model, device, seed):
    voice, device = load(model, device)  # first: it says what to do when the environment is wrong
    import torch
    import torchaudio
    out_dir.mkdir(parents=True, exist_ok=True)
    target_hash, results = digest(target), []
    for source, out in jobs:
        start, source_hash = time.monotonic(), digest(source)
        torch.manual_seed(seed)
        sound = voice.generate(str(source), target_voice_path=str(target))
        if not torch.isfinite(sound).all() or not sound.abs().max() > 0:
            raise RuntimeError(f"The conversion of {source.name} came back silent or broken")
        part = out.with_name(f".{out.stem}.part.wav")
        torchaudio.save(str(part), sound, voice.sr)
        part.replace(out)
        row = {"source": source.name, "source_sha256": source_hash, "target": target.name,
               "target_sha256": target_hash, "seed": seed, "tool": f"chatterbox-tts {VERSION}", "device": device,
               "duration_seconds": round(sound.shape[-1] / voice.sr, 2),
               "took_seconds": round(time.monotonic() - start, 2)}
        write_record(out_dir, {out.name: row})  # after each file, so a stopped run keeps its record
        results.append({"output": str(out), **row})
        print(f"{out}  {row['duration_seconds']} s, took {row['took_seconds']} s on {device}", file=sys.stderr)
    return results


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("sources", nargs="+", type=Path, help="recordings or cloned lines to convert")
    p.add_argument("--target", required=True, type=Path, help="5 to 10 s of the voice to put on top")
    p.add_argument("--out-dir", type=Path, default=Path("converted"))
    p.add_argument("--model", type=Path, help="folder with s3gen.safetensors, to work offline")
    p.add_argument("--device", default="auto", choices=["auto", "cuda", "mps", "cpu"])
    p.add_argument("--seed", type=int, default=47)
    p.add_argument("--overwrite", action="store_true", help="replace outputs from an earlier run")
    p.add_argument("--check", action="store_true", help="look at the files and stop before the model")
    p.add_argument("--json", action="store_true")
    a = p.parse_args(argv)
    try:
        jobs, warnings = plan(expand(a.sources), a.target, a.out_dir, a.overwrite)
        if a.model and not (a.model / "s3gen.safetensors").is_file():
            raise ValueError(f"No s3gen.safetensors in {a.model}")
        for line in warnings:
            print(f"Note: {line}", file=sys.stderr)
        if a.check:
            results = [{"source": str(s), "output": str(o)} for s, o in jobs]
        else:
            with contextlib.redirect_stdout(sys.stderr):  # the model talks on stdout: keep --json clean
                results = convert(jobs, a.target, a.out_dir, a.model, a.device, a.seed)
    except Exception as error:  # weights, disk and download failures come in many types: --json must still answer
        message = str(error) if isinstance(error, (ValueError, RuntimeError)) else f"{type(error).__name__}: {error}"
        if a.json:
            print(json.dumps({"success": False, "error": message}))
        else:
            print(f"Error: {message}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps({"success": True, "checked_only": a.check, "warnings": warnings, "files": results,
                          "cost_usd": 0}))
    elif a.check:
        print(f"Ready: {len(jobs)} file(s) to convert")
    return 0


if __name__ == "__main__":
    sys.exit(main())
