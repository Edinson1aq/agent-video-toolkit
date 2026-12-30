#!/usr/bin/env python3
"""Draw a Blender film on a rented graphics card, and get the film back.

    uv run tools/cloud_render.py scene.blend --budget-usd 1            # what it would do and cost. Rents nothing
    uv run tools/cloud_render.py scene.blend --budget-usd 1 --rent     # do it
    uv run tools/cloud_render.py --running                             # is anything still costing money?

For a toolkit shot spec use `blender_render.py render spec.json --cloud runpod --budget-usd 1`, which adds the sound.
Run the same command again after a stop: finished frames are kept. The guide is docs/cloud-render.md."""

from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import io
import json
import math
import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
WORKER = ROOT / "lib/blender"
IMAGE_BLENDER = (5, 3)  # what the pinned image holds
LONGEST = 4 * 3600
PER_FRAME = {"eevee": (0.4, 3.0), "cycles": (1.3, 9.0)}  # seconds at 1080p on an RTX 4090, from docs/cloud-render.md
START = {"runpod": (45, 300), "salad": (120, 600)}       # seconds before the first frame
SALAD_CPU, SALAD_MEMORY = 4, 16384
BOOT = """import certifi,hashlib,io,os,ssl,sys,urllib.request,zipfile
c=ssl.create_default_context(cafile=certifi.where())
d=urllib.request.urlopen(os.environ['CR_CODE'],context=c,timeout=60).read()
assert hashlib.sha256(d).hexdigest()==os.environ['CR_SHA']
os.makedirs('/tmp/cloud',exist_ok=True)
zipfile.ZipFile(io.BytesIO(d)).extractall('/tmp/cloud')
sys.path.insert(0,'/tmp/cloud')
import cloud_worker
cloud_worker.run(os.environ['CR_PLAN'])"""


class Stop(Exception):
    """Something the person can act on. Printed as it is, without a traceback."""


def say(*words):
    print(*words, flush=True)


# ---------------------------------------------------------------- the scene

def pack(scene: Path, work: Path, *, size=None, samples=None, frames=None) -> dict:
    """A self-contained copy in `work`, and what is in it. The original file is never changed."""
    from blender_render import find_blender
    work.mkdir(parents=True, exist_ok=True)
    for old in work.glob("movie-*"):
        old.unlink()
    settings = work / "pack.json"
    settings.write_text(json.dumps(dict(out=str(work / "scene.blend"), size=size, samples=samples, frames=frames)))
    done = subprocess.run([find_blender(), "-b", "--factory-startup", "--disable-autoexec", str(scene),
                           "--python-exit-code", "1", "-P", str(WORKER / "cloud_frames.py"), "--", "pack", str(settings)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("CLOUD-SCENE ")), None)
    if done.returncode or not line:
        raise Stop(f"Blender could not open or pack {scene}:\n" + "\n".join((done.stdout + done.stderr).splitlines()[-6:]))
    info = json.loads(line.split(" ", 1)[1])
    if info["problems"]:
        raise Stop("This scene cannot go to a rented machine yet:\n  - " + "\n  - ".join(info["problems"]))
    if tuple(info["version"]) > IMAGE_BLENDER:
        raise Stop(f"Your Blender is {'.'.join(map(str, info['version']))} and the rented one is 5.3, which may not open "
                   "your file. Save it from Blender 5.3 or older")
    return info


def good(path: Path, size) -> bool:
    """A whole picture of the right size. A file cut short by a lost connection fails here."""
    from PIL import Image
    try:
        with Image.open(path) as image:
            image.load()
            return list(image.size) == list(size)
    except (OSError, SyntaxError, ValueError):
        return False


def keep(work: Path, info: dict, scene: Path, key: str | None = None) -> Path:
    """Where the frames go. A changed scene or setting gets a fresh folder, so old and new frames never mix."""
    mark = hashlib.sha256(json.dumps([key or hashlib.sha256(scene.read_bytes()).hexdigest(), info["size"],
                                      info["samples"], info["engine"]]).encode()).hexdigest()[:10]
    folder = work / f"frames-{mark}"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def missing(folder: Path, info: dict) -> list[int]:
    return [f for f in range(info["first"], info["last"] + 1) if not good(folder / f"{f:06d}.png", info["size"])]


# ---------------------------------------------------------------- plan

def guess(info, count, rate, provider, machines, per_frame=None):
    """(shortest, longest) minutes and dollars. A guess from other scenes until this one has been timed."""
    scale = max(0.3, info["size"][0] * info["size"][1] / (1920 * 1080))
    low, high = per_frame or [s * scale for s in PER_FRAME[info["engine"]]]
    if info["engine"] == "cycles" and not per_frame:
        low, high = low * max(info["samples"], 16) / 64, high * max(info["samples"], 16) / 64
    a, b = START[provider]
    work = count * low, count * high
    minutes = (a + work[0] / machines) / 60, (b + work[1] / machines) / 60
    return minutes, ((a * machines + work[0]) * rate / 3600, (b * machines + work[1]) * rate / 3600)


def split(frames: list[int], machines: int) -> list[list[int]]:
    """Each machine's own share, then everybody else's from the far end, so a slow machine is helped out.

    Two machines can draw the same frame near the end. That wastes a few seconds and changes nothing: the pictures match."""
    size = math.ceil(len(frames) / machines)
    shares = [frames[i * size:(i + 1) * size] for i in range(machines)]
    return [share + [f for k in range(1, machines) for f in reversed(shares[(i + k) % machines])]
            for i, share in enumerate(shares)]


def summary(info, todo, provider, rate, machines, budget, limit, folder):
    minutes, cost = guess(info, len(todo), rate, provider, machines)
    total = info["last"] - info["first"] + 1
    where = ("RunPod Secure, a data centre: only you can use the machine" if provider == "runpod" else
             "SaladCloud, strangers' gaming PCs: THE OWNER OF EACH ONE CAN READ YOUR FILES")
    say(f"Scene     {total} frames, {info['size'][0]}x{info['size'][1]}, {info['engine'].capitalize()}, "
        f"{info['samples']} samples, {info['fps']:g} frames a second")
    if len(todo) < total:
        say(f"Finished  {total - len(todo)} frames from before, {len(todo)} to go")
    say(f"Machine   {machines} x RTX 4090 at ${rate:.3f} an hour. {where}")
    say(f"Guess     {minutes[0]:.0f} to {minutes[1]:.0f} minutes, ${cost[0]:.2f} to ${cost[1]:.2f}, until real frames are timed")
    say(f"Limit     ${budget:.2f}: {'each' if machines > 1 else 'the'} machine is told to stop after {limit / 60:.0f} "
        "minutes, by the provider, even if this computer is off")
    say(f"Frames    {folder}")
    if info["engine"] == "cycles" and info["samples"] > 512:
        say(f"WARNING   {info['samples']} samples is a lot (4096 is Blender's default). 64 to 128 is often enough: --samples 64")
    if info.get("sound") and not info.get("spec"):
        say("WARNING   the sound in this .blend is not in the film. Give it with --audio mix.wav")
    if cost[0] > budget:
        say("WARNING   even the low guess is over the budget. It would stop part way and keep the frames")


class Progress:
    """Counts frames, times them, and stops early when the rest clearly will not fit."""

    def __init__(self, info, todo, rate, limit, machines):
        self.info, self.todo, self.rate, self.limit, self.machines = info, todo, rate, limit, machines
        self.start, self.said, self.first = time.monotonic(), 0, None

    def update(self, got: int, times: list[float]):
        now = time.monotonic() - self.start
        if got and self.first is None:
            self.first = now
            say(f"First frame home after {now:.0f} s")
        if len(times) >= 8:
            warm = sorted(times)[len(times) // 2]
            left = (len(self.todo) - got) * warm / self.machines
            if now + left > self.limit * 1.1 and got < len(self.todo):
                need = (now + left) * 1.2 * self.rate * self.machines / 3600
                raise Stop(f"Frames take {warm:.1f} s, so the rest will not fit the budget. Stopped with {got} new frames "
                           f"kept. Run it again with --budget-usd {math.ceil(need * 10) / 10:.2f} to finish")
            if now - self.said > 20:
                self.said = now
                say(f"  {got}/{len(self.todo)} frames, {warm:.2f} s each on a machine, about {left / 60:.1f} minutes left")


# ---------------------------------------------------------------- RunPod: one private machine, over SSH

def runpod_rate(gpu="4090"):
    import blender_pod
    return blender_pod.inspect_cloud(SimpleNamespace(op="quote", gpu=gpu, max_seconds=600))


def runpod(info, work: Path, folder: Path, todo, budget, limit, rate):
    import blender_channel
    import blender_pod
    sessions = ROOT / "scratch/blender-sessions"
    ledger = sessions / "pod-receipts.json"
    earlier = json.loads(ledger.read_text()) if ledger.exists() else []
    spent = sum(max(e["reserved_usd"], e.get("billed_usd") or 0) for e in earlier)
    place = sessions / ("film-" + uuid.uuid4().hex[:8])
    place.mkdir(parents=True)
    args = SimpleNamespace(op="start", quiet=True, gpu="4090", max_seconds=limit, temporary_key=True, image=blender_channel.IMAGE,
                           authorize_spend=True, provision_timeout=min(420, limit), budget_usd=budget + 0.01,
                           project_budget_usd=spent + budget + 0.01, max_hourly_usd=rate)
    progress, end, times = Progress(info, todo, rate, limit, 1), time.monotonic() + limit, {}
    try:
        with blender_pod.lease(args, place, {}, end, progress=lambda d: say(f"  {d['stage'].replace('_', ' ')}, {d['elapsed_s']:.0f} s")) as pod:
            ssh = lambda command, **kw: subprocess.run(pod.ssh + [command], capture_output=True, timeout=max(  # noqa: E731
                20, min(600, end - time.monotonic())), **({"stdin": subprocess.DEVNULL} | kw if "input" not in kw else kw))
            (work / "plan.json").write_text(json.dumps(dict(frames=todo, backends=["OPTIX", "CUDA"])))
            buffer = io.BytesIO()
            import tarfile
            with tarfile.open(fileobj=buffer, mode="w") as tar:
                for path in [work / "scene.blend", work / "plan.json", WORKER / "cloud_frames.py",
                             *(work / n for n in info["files"])]:
                    tar.add(path, path.name)
            sent = time.monotonic()
            if ssh("mkdir -p /tmp/film/frames && tar -xf - -C /tmp/film", input=buffer.getvalue()).returncode:
                raise Stop("The scene could not be sent to the machine")
            say(f"Scene sent, {len(buffer.getvalue()) / 1e6:.1f} MB in {time.monotonic() - sent:.0f} s")
            # Every stream is closed, or SSH waits for the whole film before it returns
            ssh("(cd /tmp/film; blender -b --factory-startup --disable-autoexec scene.blend --python-exit-code 1 "
                "-P cloud_frames.py -- draw plan.json frames > log 2>&1; echo CLOUD-EXIT $? >> log) "
                "< /dev/null > /dev/null 2>&1 &")
            got = 0
            while True:
                # The names already sent are remembered on the machine, so each frame crosses once
                reply = ssh("cd /tmp/film/frames && touch ../sent && ls | grep -E '^[0-9]+\\.png$' | grep -vxFf ../sent "
                            "| head -60 > ../now; tar -cf - -T ../now")
                if reply.returncode == 0 and reply.stdout:
                    fresh = []
                    with tarfile.open(fileobj=io.BytesIO(reply.stdout)) as tar:
                        for member in tar.getmembers():
                            if member.isfile() and member.name in {f"{f:06d}.png" for f in todo}:
                                part = folder / ("part-" + member.name)
                                part.write_bytes(tar.extractfile(member).read())
                                if good(part, info["size"]):
                                    os.replace(part, folder / member.name)
                                    fresh.append(member.name)
                    if fresh:
                        ssh("cat >> /tmp/film/sent", input=("\n".join(fresh) + "\n").encode())
                    got += len(fresh)
                log = ssh("grep -a -E '^CLOUD-|Error|No graphics|Eevee is' /tmp/film/log").stdout.decode(errors="replace")
                for line in log.splitlines():
                    if line.startswith("CLOUD-FRAME "):
                        item = json.loads(line[12:])
                        times[item["frame"]] = item["s"]
                progress.update(got, list(times.values()))
                if got >= len(todo):
                    break
                if "CLOUD-EXIT" in log and not (reply.returncode == 0 and got < len(times)):
                    raise Stop("Blender stopped on the rented machine:\n" + "\n".join(log.splitlines()[-6:]))
                if time.monotonic() > end - 45:
                    raise Stop(f"Time is up. {got} new frames kept: run it again to finish")
                time.sleep(2)
    finally:
        after = json.loads(ledger.read_text()) if ledger.exists() else []
        mine = after[len(earlier):]
        for entry in mine:
            if entry["status"] == "terminated":
                say(f"Machine deleted, confirmed by RunPod. About ${entry.get('estimated_usd', 0):.3f} "
                    f"for {entry.get('elapsed_s', 0):.0f} s. The bill can take a day")
            elif entry["status"] != "rejected":
                say(f"CHECK THIS NOW: machine {entry['name']} may still be running. Look at the RunPod console")
    return times


# ---------------------------------------------------------------- SaladCloud: several public machines, through R2

def stop_times(at: float) -> list[dict]:
    """Zero machines at the end time, asked for more than once in case one request is late."""
    found = []
    for offset in (0, 1, 3, 5, 10, 20, 30):
        when = datetime.fromtimestamp(at + 60 * offset, timezone.utc)
        found.append(dict(schedule=f"{when.minute} {when.hour} * * *", replicas=0))
    return found


def salad_rate(api, priority):
    from blender_preflight import _salad
    gpu, tiers, _ = _salad(api.session, *api.args, details=True)
    return gpu, tiers[priority]["usd_h"], tiers[priority]["available"]


def salad_delete(api, names) -> list[str]:
    """Delete by exact name and look again. Returns the ones that could not be confirmed gone."""
    left = list(names)
    for attempt in range(8):
        for name in list(left):
            try:
                if api.find(name) is None:
                    left.remove(name)
                else:
                    api._call("DELETE", "/" + name, missing=True)
            except Exception:  # noqa: BLE001 (one refused call must not leave the others running)
                pass
        if not left:
            break
        time.sleep(3)
    return left


def salad(info, work: Path, folder: Path, todo, budget, limit, machines, priority):
    import blender_channel
    from blender_market import connect
    from file_transfer import get_r2_client
    client, config = get_r2_client()
    if client is None:
        raise Stop("Salad needs a Cloudflare R2 bucket to pass files through: set R2_* in .env (docs/cloud-render.md)")
    bucket, run = config["bucket_name"], "film-" + uuid.uuid4().hex[:10]
    prefix = f"cloud-render/{run}/"
    link = lambda op, key: client.generate_presigned_url(op, Params=dict(Bucket=bucket, Key=prefix + key),  # noqa: E731
                                                         ExpiresIn=limit + 900)
    put = lambda key, data: client.put_object(Bucket=bucket, Key=prefix + key, Body=data)  # noqa: E731

    def read(key):
        try:
            return client.get_object(Bucket=bucket, Key=prefix + key)["Body"].read()
        except client.exceptions.NoSuchKey:
            return None

    def arrived():
        pages = client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix + "frames/")
        return {int(Path(item["Key"]).stem) for page in pages for item in page.get("Contents", [])}

    def fetch(frame) -> bool:
        part = folder / f"part-{frame:06d}.png"
        client.download_file(bucket, f"{prefix}frames/{frame:06d}.png", str(part))
        if good(part, info["size"]):
            os.replace(part, folder / f"{frame:06d}.png")
            return True
        return False

    names, states, times, record = {}, {}, {}, work / f"{run}.json"
    pool = ThreadPoolExecutor(8)
    with connect("salad") as api:
        gpu, rate, _ = salad_rate(api, priority)
        progress = Progress(info, todo, rate, limit, machines)
        clock, end, begun = time.time(), time.time() + limit, {}
        try:
            code = io.BytesIO()
            with zipfile.ZipFile(code, "w") as archive:
                for script in ("cloud_worker.py", "cloud_frames.py"):
                    archive.write(WORKER / script, script)
            put("code", code.getvalue())
            put("done", b"[]")
            for name in ["scene.blend", *info["files"]]:
                client.upload_file(str(work / name), bucket, prefix + name)
            uploads = {str(f): link("put_object", f"frames/{f:06d}.png") for f in todo}
            files = {n: link("get_object", n) for n in ["scene.blend", *info["files"]]}
            for n, order in enumerate(split(todo, machines)):
                put(f"plan-{n}", json.dumps(dict(frames=order, files=files, upload=uploads, backends=["CUDA"],
                                                 done=link("get_object", "done"), status=link("put_object", f"status-{n}"))).encode())
            boot = base64.b64encode(BOOT.encode()).decode()
            for n in range(machines):
                name = f"{run}-{n}"
                names[n] = name
                record.write_text(json.dumps(dict(provider="salad", names=list(names.values()), ends=end)))
                api._call("POST", "", body={
                    "name": name, "replicas": 1, "autostart_policy": True, "restart_policy": "never",
                    "scheduled-scaling-enabled": True, "scaling-actions": stop_times(end),
                    "container": {
                        "image": blender_channel.IMAGE, "priority": priority,
                        "resources": {"cpu": SALAD_CPU, "memory": SALAD_MEMORY, "gpu_classes": [gpu]},
                        "command": ["/opt/blender/5.3/python/bin/python3.13", "-c",
                                    f"import base64;exec(base64.b64decode('{boot}'))"],
                        "environment_variables": {"CR_CODE": link("get_object", "code"), "CR_PLAN": link("get_object", f"plan-{n}"),
                                                  "CR_SHA": hashlib.sha256(code.getvalue()).hexdigest()}}})
                back = api._call("GET", "/" + name)
                if not back.get("scheduled-scaling-enabled") or len(back.get("scaling-actions") or []) < 7:
                    raise Stop("Salad did not confirm the stop time, so the machine was deleted. Nothing was drawn")
            say(f"{machines} machines asked for. Salad has confirmed that each stops by itself")
            # A frame counts as done once it is in storage: the machines are deleted then, not after the slower trip home
            stored, coming = set(), {}
            while len(stored) < len(todo):
                stored = arrived()
                for frame in stored - coming.keys():
                    coming[frame] = pool.submit(fetch, frame)
                for frame, job in list(coming.items()):
                    if job.done() and not job.result():  # cut short on the way up: forget it, and it is drawn again
                        client.delete_object(Bucket=bucket, Key=f"{prefix}frames/{frame:06d}.png")
                        stored.discard(frame)
                        del coming[frame]
                put("done", json.dumps(sorted(stored)).encode())
                for n in list(names):
                    state = json.loads(read(f"status-{n}") or b"{}")
                    if state and n not in begun:
                        begun[n] = state["started"]
                        say(f"  machine {n + 1} running after {time.time() - clock:.0f} s")
                    if state.get("stage") == "failed":
                        say(f"  machine {n + 1} failed: " + " | ".join(state["log"][-3:]))
                    states[n] = state
                    times.update({int(f): s for f, s in state.get("times", {}).items()})
                    if state.get("stage") in ("finished", "failed") and not salad_delete(api, [names[n]]):
                        states[n]["ended"] = time.time()
                        del names[n]
                progress.update(len(stored), list(times.values()))
                if not names and len(stored) < len(todo) and len(stored := arrived()) < len(todo):
                    raise Stop(f"Every machine stopped. {len(stored)} new frames kept: run it again to finish")
                if time.time() > end - 20:
                    raise Stop(f"Time is up. {len(stored)} new frames kept: run it again to finish")
                time.sleep(2)
        finally:
            left = salad_delete(api, names.values())
            over = time.time()
            ran = sum(states.get(n, {}).get("ended", over) - at for n, at in begun.items())
            if left:
                say("CHECK THIS NOW: could not confirm these are gone: " + ", ".join(left)
                    + f". Salad was told to stop them at {datetime.fromtimestamp(end):%H:%M}. Look at the Salad portal")
            else:
                record.unlink(missing_ok=True)
                say(f"All machines deleted, confirmed by Salad. They ran {ran:.0f} s in all, about ${ran * rate / 3600:.3f}. "
                    "The bill can take a day")
            for frame in arrived() - {f for f in todo if good(folder / f"{f:06d}.png", info["size"])}:
                pool.submit(fetch, frame)  # nothing is rented any more: bring home what was paid for
            pool.shutdown(wait=True)
            (work / f"{run}-machines.json").write_text(json.dumps({str(n): s for n, s in states.items()}, indent=1))
            for page in client.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
                for item in page.get("Contents", []):
                    client.delete_object(Bucket=bucket, Key=item["Key"])
    return times


# ---------------------------------------------------------------- the whole job

def wait_for_card(attempt, minutes: float, *, sleep=time.sleep, clock=time.monotonic):
    """Cards sell out for minutes at a time, and one seen free can go before the request arrives. Nothing is paid here."""
    import blender_pod
    end, said = clock() + minutes * 60, False
    while True:
        try:
            return attempt()
        except (blender_pod.ProviderError, ValueError) as error:
            sold_out = getattr(error, "status", None) == 400 or "Insufficient stock" in str(error)
            if not sold_out:
                raise
            if clock() >= end:
                raise Stop(f"RunPod had no RTX 4090 to rent for {minutes:g} minutes. Nothing was rented. Try later, or "
                           "allow longer with --wait 60") from None
            if not said:
                say(f"RunPod has no RTX 4090 free. Asking again for up to {minutes:g} minutes, at no cost")
                said = True
            sleep(20)


def draw(scene: Path, work: Path, *, provider="runpod", budget=None, rent=False, machines=None, public=False, size=None,
         samples=None, frames=None, priority="medium", key=None, wait=15):
    """Frames on this computer, or None when it was only asked what it would do."""
    if not budget or not math.isfinite(budget) or budget <= 0:
        raise Stop("Say the most it may cost: --budget-usd 1")
    info = pack(scene, work, size=size, samples=samples, frames=frames)
    info["spec"] = bool(key)
    folder = keep(work, info, scene, key)
    todo = missing(folder, info)
    if not todo:
        say(f"All {info['last'] - info['first'] + 1} frames are already here")
        return info, folder
    if provider == "runpod":
        if machines not in (None, 1):
            raise Stop("RunPod gives one machine here. Several at once are for --provider salad")
        quote = runpod_rate()
        machines, rate = 1, quote["gpu_usd_h"] + quote["disk_allowance_usd_h"]
        free = quote["stock"] != "NONE"
    else:
        if info["engine"] == "eevee":
            raise Stop("Eevee does not draw on Salad's machines (docs/cloud-render.md). Use --provider runpod")
        from blender_market import connect
        with connect("salad") as api:
            _, rate, stock = salad_rate(api, priority)
        machines = machines or max(1, min(10, len(todo) // 30))
        free = stock >= machines
    limit = int(min(LONGEST, budget / machines / rate * 3600))
    summary(info, todo, provider, rate, machines, budget, limit, folder)
    if limit < 300:
        raise Stop(f"${budget:.2f} buys {limit} s on {machines} machine(s), too little to start and draw")
    if not free:
        say(f"Stock     no RTX 4090 is free right now{', but with --rent it waits for one' if provider == 'runpod' else ''}")
    if not rent:
        say("\nNothing was rented. To start, run it again with --rent")
        return None
    if provider == "salad" and not public:
        raise Stop("Salad's machines belong to strangers who can read your files. Add --public if anybody may see this scene")
    start = time.monotonic()
    if provider == "runpod":
        times = wait_for_card(lambda: runpod(info, work, folder, todo, budget, limit, quote["gpu_usd_h"]), wait)
    else:
        times = salad(info, work, folder, todo, budget, limit, machines, priority)
    if times:
        say(f"{len(todo)} frames in {(time.monotonic() - start) / 60:.1f} minutes, "
            f"{sorted(times.values())[len(times) // 2]:.2f} s each on a machine")
    if left := missing(folder, info):
        raise Stop(f"{len(left)} frames are missing, first {left[0]}. Run it again to finish")
    return info, folder


def film(folder: Path, info: dict, out: Path, audio: Path | None = None):
    """PNG frames into an MP4 that keeps its colours in browsers and editors."""
    from blender_render import ffmpeg, need_ffmpeg
    need_ffmpeg()
    sound = ("-i", audio) if audio else ()
    ffmpeg("-framerate", f"{info['fps']:g}", "-start_number", info["first"], "-i", folder / "%06d.png", *sound,
           "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", 16,
           "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-movflags", "+faststart",
           *(("-c:a", "aac", "-b:a", "192k") if audio else ()), out)


def running() -> int:
    """Machines that may still cost money. Looks, and changes nothing."""
    import blender_pod
    found = 0
    for title, look in (("RunPod", lambda: [(p["name"], p["status"]) for p in blender_pod.pods()]), ("Salad", _salad_names)):
        try:
            rows = look()
        except Exception as error:  # noqa: BLE001 (one provider without a key must not hide the other)
            say(f"{title}: could not look ({error or type(error).__name__})")
            continue
        found += len(rows)
        say(f"{title}: " + (", ".join(f"{a} ({b})" for a, b in rows) if rows else "nothing running"))
    return 1 if found else 0


def _salad_names():
    from blender_market import connect
    with connect("salad") as api:
        return [(row["name"], "listed") for row in api.audit_inventory()]


def add_options(parser):
    parser.add_argument("--budget-usd", type=float, help="the most this run may cost, start-up included")
    parser.add_argument("--rent", action="store_true", help="really rent. Without it, only say what it would do")
    parser.add_argument("--wait", type=float, default=15, help="with runpod: minutes to wait for a free card (default 15)")
    parser.add_argument("--machines", type=int, help="with salad: how many at once (default: by length, up to 10)")
    parser.add_argument("--public", action="store_true", help="with salad: anybody may see this scene")
    parser.add_argument("--priority", choices=["low", "medium", "high"], default="medium", help="with salad: price tier")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("scene", nargs="?", help="a .blend file")
    p.add_argument("--provider", choices=["runpod", "salad"], default="runpod")
    p.add_argument("--frames", help="FIRST-LAST (default: the scene's own range)")
    p.add_argument("--size", help="WIDTHxHEIGHT (default: the scene's own)")
    p.add_argument("--samples", type=int)
    p.add_argument("--audio", help="a sound file to put in the film")
    p.add_argument("--out", help="the film (default: beside the scene)")
    p.add_argument("--running", action="store_true", help="list rented machines that may still cost money")
    add_options(p)
    a = p.parse_args()
    if a.running:
        return running()
    if not a.scene:
        p.error("name a .blend file")
    scene = Path(a.scene).resolve()
    for number in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if number is not None:
            signal.signal(number, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        if scene.suffix != ".blend" or not scene.is_file():
            raise Stop("Expected a .blend file. For a shot spec: blender_render.py render spec.json --cloud runpod")
        frames = [int(v) for v in a.frames.split("-")] if a.frames else None
        size = [int(v) for v in a.size.lower().split("x")] if a.size else None
        if (frames and (len(frames) != 2 or frames[0] > frames[1])) or (size and (len(size) != 2 or min(size) < 16)):
            raise Stop("--frames is FIRST-LAST and --size is WIDTHxHEIGHT")
        if a.audio and not Path(a.audio).is_file():
            raise Stop(f"No sound file {a.audio}")
        found = draw(scene, scene.parent / f"{scene.stem}-cloud", provider=a.provider, budget=a.budget_usd, rent=a.rent,
                     machines=a.machines, public=a.public, size=size, samples=a.samples, frames=frames, priority=a.priority, wait=a.wait)
        if found:
            info, folder = found
            out = Path(a.out).resolve() if a.out else scene.with_name(f"{scene.stem}.mp4")
            film(folder, info, out, Path(a.audio).resolve() if a.audio else None)
            say(f"Film      {out}, {(info['last'] - info['first'] + 1) / info['fps']:.1f} s"
                + ("" if a.audio else ", no sound"))
        return 0
    except KeyboardInterrupt:
        say("Stopped. Finished frames are kept")
        return 130
    except (Stop, ValueError, RuntimeError, OSError) as error:
        say(f"STOPPED: {error}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
