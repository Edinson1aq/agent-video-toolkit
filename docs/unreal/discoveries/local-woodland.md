# A wood on the Mac, driven through Epic's MCP server

12 to 13 December 2026. Unreal Engine 5.9 on an M4 MacBook Air with 24 GB, one editor open, driven by scripts through the
MCP server that ships with the engine. This is a different route from the [managed studio](../../unreal-cloud-studio.md), which
switches that server off. Each finding below was seen in one project, most of them once.

## How long it took

Movie Render Queue at 1920 by 1080, with one actor for each tree:

| Scene | Frames | Time |
|---|---:|---:|
| Bare landscape, sky and fog | 300 | 55 s |
| 870 oaks | 300 | 2 min 34 s |
| About 2,000 trees at night | 360 | 82 s |
| Oaks only | 450 | 101 s |
| The same with 672 of the trees changed to spruce | 450 | 184 s |

Swapping the trees took several minutes by itself. One actor for each tree rendered at about 2,000. More was not tried, and
instances are the better plan for a bigger wood.

For a quick look at a whole camera move, set `output_frame_step` to 30 at half size: 12 frames of a 360 frame move took under a
minute. Motion blur covers the skipped frames, so they come out smeared. The full render is clean.

## Faults that waste an hour

- **A black render of a level that looks fine in the editor.** The level had been saved from a template. Loading it from
  disk again (`unreal.EditorLoadingAndSavingUtils.load_map`) brought back the sun, sky and fog. The cause is not known.
- **A shaded wood nearly white, and a night like day.** That is auto exposure. A bias of about -2.2 on the camera fixed the
  day. The night used manual exposure (`AEM_MANUAL`) at bias 0 with a 4 lux moon.
- **Judging light in the viewport.** The captured viewport is auto exposed. Use it for framing and judge light on a rendered frame.
- **A PNG with a see-through sky.** The queue's PNG files carry alpha, which misleads in an image viewer. Use JPEG to look at them.
- **Building in the wrong map.** The editor opens an empty template unless `EditorStartupMap` is set in
  `Config/DefaultEngine.ini`. Check the world's path before changing anything.
- **A script that waits for ever.** The server's Python tool returns the value of the last expression. Anything the script
  prints is not returned, so a loop waiting for a printed word never ends.

The queue inside the editor renders what is loaded, saved or not. A winter or night dressing can be rendered and then thrown
away by closing without saving.

## Trees from Fab

- Sign in to Epic in a browser and accept each pack's licence by hand in the editor's Fab tab. After that a script can
  install the pack. It asked again for a second pack in a new session, so this can't run unattended.
- The Megaplants oak is listed for 5.7 and 5.8 on Windows. It worked in 5.9 on Apple silicon with the Procedural Vegetation
  Editor and Dynamic Wind plugins on and `r.Nanite.Foliage=1` in `Config/DefaultEngine.ini`. The wind was not set up here. See
  [Oak wood](oak-wood.md) for wind.

## The server

Start the editor with `-ModelContextProtocolStartServer`. It answered on port 8001 here because another editor had taken
8000. It has no login, so never forward the port to another machine.

## Joining a Blender shot to an Unreal pull-away

Put the last Blender frame in the Unreal scene as an unlit picture and start the camera where the picture exactly fills the
frame. For a picture 2.4 m wide, a 24 mm lens and a 23.76 mm sensor that is 242.4 cm.

A 5 frame dissolve was clean. At 12 frames the picture doubled, because the first camera was still moving. Snow drawn in 2D and a
song that ran across the join helped to hide it. Used once, in one finished film.
