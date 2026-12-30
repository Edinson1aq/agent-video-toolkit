# Hair and cloth that pass every check and still move wrong

A plait, a cloak or a wide sleeve that is placed by a script on every frame can have no crossings at all and still look
like a rope on a pulley. A crossing check compares surfaces inside one frame. It says nothing about how the cloth got
there. Look at the travel as well.

We built three stylised characters with a plait, a closed cloak, wide sleeves and a painted collar. The
crossing checks passed. A viewer said that some of the clothing did not move naturally. Three independent readings
(numbers, and two AI reviewers looking at frames) all put the plait first.

## Measure in the frame of the chest

Take the evaluated points of the hair or cloth on every frame and move them into the frame of the chest bone. What is
left is the movement the viewer reads as sliding. Read three things:

| Read | What a fault looks like |
|---|---|
| How far a point travels along the body | The end of a plait ran 148 mm down the chest in one head turn. After the fix it ran 39 mm |
| When it starts, compared with the part that drives it | A whole cuff that starts on the same frame as the wrist looks like a shell |
| How long it stays still, and how it stops | Cloth that stops dead with the arm looks solid |

Look at the whole gesture. A cloak's front edge was right while the arm rose, climbed 18 cm at the top and came down
again while the hand was still. The first and last frames looked correct.

## What fixed each part

- **Hair laid along a drawn path.** The path from the nape over the shoulder gets longer and shorter as the head turns
  (13.5 to 23 cm on one character), and all of that change ran out at the free end. Add friction where the hair lies on the
  shoulder. Take the change up as slack behind the neck and let the hair slip only when the slack runs out.
- **Set that slack from the settled path, inside limits.** Changing it during the contact solve packed the strands into each
  other in 97 frames. Fixing it once a frame threw a loop over the shoulder in a fast turn. Following the settled path,
  held between 15 mm short and 54 mm long on that character, passed both. Check the contact on slow frames and look at pictures of the fastest turn.
- **A loose cuff needs a rim that is later than its top.** Blend from the swing now at the top to the swing two frames ago
  at the rim (at 24 frames a second), overshoot by about a quarter and come to rest in about a second.
- **A cloak over a raised arm.** Shortening the whole front panel looks like a roller blind. Lift only the cloth
  that lies on the arm and leave the front edge its length.
- **A neckline belongs to the chest.** One fit had given the collar up to 62% of the neck's weight, so it turned with the
  head. Colour finds the cloth and misses a rolled edge or painted stitches, so choose the points by height too.

## Finding the cause

- **Log one corner's height after every step of the bake.** For the climbing cloak, three guesses at the cause were wrong. The log
  named it in one run: the last clean-up step lifted the whole front when the wrist passed the shoulder.
- **Run the untouched file on the same frames first** when a change seems to break a check. Without that control we made
  four wrong guesses.
- **A repair can undo a repair.** Two steps that both write neck weights leave whatever the later one wrote. Test on the finished scene.
- **Judge cloth on a close-up that moves.** Stills and a wide shot both hid these faults. Crossing checks also miss a tear, so
  zoom in on the joins at the film's own camera and look for dark islands and flipped faces.

## Where this stops

The numbers come from three characters in one style, 336 and 552 frames at 24 frames a second, in Blender 5.3. The hair and
cloth were shaped by a script on each frame. For simulated cloth see [Cloth](../cloth.md), for clearance in a head turn
[Hair drape](hair-drape.md). A small crease inside one sleeve remained for about five frames as a hand rose to the
face. The limits above fit those bodies: measure your own.
