# Render a Blender film on a rented graphics card

Optional and experimental. For when a render is slow on your computer, or it has no graphics card. You need Blender and
ffmpeg here, a RunPod account with a few dollars in it, and `RUNPOD_API_KEY` in `.env` ([where to get one](runpod-setup.md)).

```bash
# A shot spec: the film comes back with its sound, in the spec's out/ folder
uv run tools/blender_render.py render spec.json --cloud runpod --budget-usd 1

# Any .blend: the film is written beside it
uv run tools/cloud_render.py scene.blend --budget-usd 1
```

**That rents nothing.** It builds and checks the scene here, asks today's price, and says what it would do. Add `--rent` to
do it. `--clips` and `--alpha` work with a spec as they do on your own machine.

## What are you doing?

| | Use |
|---|---|
| Trying a pose, a face or the light | Your own machine, small: `check`, or `render --res 640x360`. If that is too slow, keep one rented machine open with a [live session](blender-cloud-studio.md) |
| Making the finished film | This page |

Judge the movement in a small draft first. A rented card draws a mistake just as fast.

## Which service

| | RunPod (`--cloud runpod`) | Salad (`--cloud salad --public`) |
|---|---|---|
| Eevee, the toolkit's default | **Yes** | **No.** It draws on the processor, at 18 to 25 s a frame, so the tool refuses |
| Cycles | Yes | Yes |
| Who can read your files | Nobody else rents the machine | The owner of each PC, a stranger |
| Machines at once | One | Up to 10 |
| Also needs | Nothing | A [Salad key](projects/cloud-rendering/research/setup.md#saladcloud) and an R2 bucket (`R2_*` in `.env`) |
| Price of an RTX 4090 on 30 December 2026 | USD 0.89 an hour | USD 0.347 an hour |

Start with RunPod. Salad is worth the extra setup for a long Cycles film that anybody may see.

## What we measured

One public scene, `examples/blender-disk-panic`: 540 frames at 1920x1080, on 30 December 2026.

MEASURED

One scene and one evening, so read it as a guide. A heavier scene takes longer everywhere.

* **Eevee looks the same.** Frames from the rented card and from a Mac differed by at most a few levels of 255 in the frames
  compared, so part of a film can be drawn in each place.
* **Remove grain on the card.** The same Cycles frame took 1.5 s with the denoiser on the graphics card and 4.5 s with it on
  the processor. With two processor cores it took 23 s. The tool turns this on in the copy it sends.
* **Cards sell out.** RunPod had no RTX 4090 several times that evening, for minutes at a time. `--rent` waits 15 minutes for
  one at no cost (`--wait 60` for longer).
* **A Salad machine took between 40 seconds and 7 minutes to start.** Large ones (12 cores) were the slowest, so the tool asks for 4.
* **Your internet connection matters.** A 1080p frame is about 2 MB. At half a second a frame, the pictures come home about as
  fast as they are drawn.

## Money

* `--budget-usd` covers starting up as well as drawing. It becomes a time limit for each machine, and the service is given that
  stop time when the machine is created, so it holds even if your computer is off. It limits what the tool asks for. The bill
  comes from the service.
* After eight frames the tool knows how long yours take. If the rest will not fit, it stops, keeps the frames and says what
  budget would.
* Ctrl-C deletes the machines. Wait for the line that says so.
* Unsure? `uv run tools/cloud_render.py --running` lists anything that may still cost money.

## If it stops

Run the same command again. Finished frames are kept and only the missing ones are drawn. Changing the scene starts afresh.

| It says | Do |
|---|---|
| `... is not baked` | Bake that cloth, particle or physics simulation in Blender, save, and run it again |
| `the picture ... is missing` | Fix the path in Blender (File, External Data, Find Missing Files) |
| `... samples is a lot` | Blender's default is 4096. Add `--samples 64` and look at one frame first |
| `Your Blender is ...` | The rented Blender is 5.3. Save the file from 5.3 or older |
| `CHECK THIS NOW` | Open the service's website and delete the machine it names |

A `.blend` you made yourself comes back silent: add the sound with `--audio mix.wav`.

## How it works, and what else is here

Blender on the rented machine draws one frame after another and never waits. Finished pictures travel home beside it. On Salad
each machine has its own part of the film, and helps the others when it is done.

[Live sessions and leases](blender-cloud-studio.md), [Salad in more detail](salad.md) and the
[resumable batch system](projects/cloud-rendering/QUICKSTART.md) are for special cases and for people working on the toolkit.
