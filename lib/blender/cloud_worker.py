"""On a SaladCloud machine, for tools/cloud_render.py: fetch the scene, keep Blender drawing, send frames as they finish.

It holds no account keys, only links to this film's own files, which stop working soon after its time limit. Drawing and sending run side by side, so
the graphics card does not wait for the network. It never exits: a finished container has been started again, and billed."""

import json
import os
from pathlib import Path
import queue
import ssl
import subprocess
import threading
import time
import urllib.error
import urllib.request

import certifi

CONTEXT = ssl.create_default_context(cafile=certifi.where())


def web(url, data=None, *, tries=5, timeout=60):
    for attempt in range(tries):
        try:
            request = urllib.request.Request(url, data=data, method="GET" if data is None else "PUT")
            with urllib.request.urlopen(request, context=CONTEXT, timeout=timeout) as reply:
                return reply.read()
        except urllib.error.HTTPError as error:
            if error.code in (400, 401, 403, 404):
                raise
        except OSError:
            pass
        time.sleep(min(2**attempt, 8))
    raise OSError("No answer from storage")


def run(plan_url):
    home, start = Path(__file__).resolve().parent, time.time()
    plan = json.loads(web(plan_url))
    frames = home / "frames"
    frames.mkdir(exist_ok=True)
    state = dict(stage="fetching", times={}, sent=0, log=[], started=start)
    lock, ready = threading.Lock(), queue.Queue()

    def tell():
        with lock:
            data = json.dumps({**state, "at": time.time()}).encode()
        try:
            web(plan["status"], data, tries=1, timeout=15)
        except OSError:
            pass

    def beat():
        while True:
            tell()
            try:  # frames the other machines have finished
                part = frames / "done.part"
                part.write_bytes(web(plan["done"], tries=1, timeout=15))
                os.replace(part, frames / "done.json")
            except OSError:
                pass
            time.sleep(4)

    def send():
        while True:
            frame = ready.get()
            try:
                web(plan["upload"][str(frame)], (frames / f"{frame:06d}.png").read_bytes())
                with lock:
                    state["sent"] += 1
            except OSError as error:
                with lock:
                    state["log"].append(f"frame {frame} not sent: {error}")
            ready.task_done()

    threading.Thread(target=beat, daemon=True).start()
    try:
        for name, url in plan["files"].items():
            (home / name).write_bytes(web(url, timeout=300))
        for _ in range(3):
            threading.Thread(target=send, daemon=True).start()
        (home / "plan.json").write_text(json.dumps(dict(frames=plan["frames"], backends=plan["backends"])))
        state["stage"] = "starting Blender"
        env = {**os.environ, "LD_LIBRARY_PATH": os.environ.get("LD_LIBRARY_PATH", "") + ":/usr/lib/wsl/lib"}
        with subprocess.Popen(["/opt/blender/blender", "-b", "--factory-startup", "--disable-autoexec",
                               str(home / "scene.blend"), "--python-exit-code", "1", "-P", str(home / "cloud_frames.py"),
                               "--", "draw", str(home / "plan.json"), str(frames)],
                              env=env, text=True, errors="replace", stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT) as blender:
            for line in blender.stdout:
                word, _, data = line.partition(" ")
                with lock:
                    if word == "CLOUD-FRAME":
                        data = json.loads(data)
                        state["times"][data["frame"]] = data["s"]
                        ready.put(data["frame"])
                    elif word == "CLOUD-READY":
                        state.update(stage="drawing", ready_s=round(time.time() - start, 1), **json.loads(data))
                    elif word != "CLOUD-END" and ("Error" in line or "No graphics card" in line or "Eevee is" in line):
                        state["log"] = [*state["log"], line.strip()[:300]][-8:]
        ready.join()
        state["stage"] = "finished" if blender.returncode == 0 else "failed"
    except Exception as error:  # noqa: BLE001 (say what happened: nobody can look at this machine)
        state["stage"], state["log"] = "failed", [*state["log"], f"{type(error).__name__}: {error}"[:300]]
    while True:
        time.sleep(5)
