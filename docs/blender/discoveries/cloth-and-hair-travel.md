# Hair and cloth that pass every check and still move wrong

A plait, a cloak or a wide sleeve that is placed by a script on every frame can have no crossings at all and still look
like a rope on a pulley. A crossing check compares surfaces inside one frame. It says nothing about how the cloth got
there. Look at the travel as well.

We built three stylised characters. Between them they had a plait, cloaks, wide sleeves and a painted collar. The
crossing checks passed. A viewer said that some of the clothing did not move naturally. Three independent readings
(numbers, and two AI reviewers looking at frames) all put the plait first.

## Measure in the frame of the chest

Multiply each evaluated world position by the inverse of the chest bone's world matrix. Then plot the height of one
landmark (the tie of a plait, the lowest point of a cuff, a cloak corner) against the frame. What is left is the movement
the viewer reads as sliding. Read three things:

| Read | What a fault looks like |
|---|---|
| How far a point travels along the body | The tie of a plait moved up and down the chest by 148 mm over one shot, 120 mm of it in one head turn. After the fix it was about 80 mm and 54 mm. A stiffer version reached 39 mm and threw a loop in a fast turn |
| When it starts, compared with the part that drives it | A whole cuff that starts on the same frame as the wrist looks like a shell |
| How long it stays still, and how it stops | Cloth that stops dead with the arm looks solid |

Look at the whole gesture. A cloak's front edge was right while the arm rose, climbed 18 cm at the top and came down
again while the hand was still. The first and last frames looked correct.

## What fixed each part

- **Hair laid along a drawn path.** The path from the nape over the shoulder gets longer and shorter as the head turns
  (13.5 to 23 cm on one character), and most of that change showed at the free end. Add friction where the hair lies on the
  shoulder. Take the change up as slack behind the neck and let the hair slip only when the slack runs out.
- **Let the slack follow the settled path, inside limits.** Following it too freely during the contact solve packed the
  strands into each other in 97 frames. Setting it once a frame, before the solve, threw a loop over the shoulder in a fast
  turn. What worked was following the path during the solve and limiting the slack behind the neck to between -15 mm (hair
  packed in) and +54 mm (spare length) on that character. Check the contact on slow frames and look at pictures of the
  fastest turn.
- **A loose cuff needs a rim that is later than its top.** Blend from the swing now at the top to the swing two frames ago
  at the rim (at 24 frames a second), overshoot by about a quarter and come to rest in about a second.
- **A cloak over a raised arm.** Shortening the whole front panel looks like a roller blind. Lift only the cloth
  that lies on the arm and leave the front edge its length.
- **A neckline belongs to the chest.** One fit had given the collar up to 62% of the neck's weight, so it turned with the
  head. Colour finds the cloth and misses a rolled edge or painted stitches, so choose the points by height too.
  The skin above then takes the whole turn. On that character it folded into itself under the beard in most frames (up to
  167 crossings, none before). The beard hid it. Check the throat before a low shot or on a bare neck.

## Finding the cause

- **Log one corner's height after every step of the bake.** For the climbing cloak, two guesses at the cause were wrong. The log
  named it in one run: the last clean-up step lifted the whole front when the wrist passed the shoulder.
- **Run the untouched file on the same frames first** when a change seems to break a check. Without that control we made
  four wrong guesses.
- **A repair can undo a repair.** Two steps that both write neck weights leave whatever the later one wrote. Test on the finished scene.
- **Judge cloth on a close-up that moves, or on enlarged runs of neighbouring frames.** A good single still can hide a
  fault. Crossing checks can also miss a tear, so
  zoom in on the joins at the film's own camera and look for dark islands and flipped faces.

## Where this stops

The numbers come from three characters in one style, 336 and 552 frames at 24 frames a second, in Blender 5.3. The hair and
cloth were shaped by a script on each frame. For simulated cloth see [Cloth](../cloth.md), for clearance in a head turn
[Hair drape](hair-drape.md). A small crease inside one sleeve, there before this work, remained for about five frames as a hand rose to the
face. The limits above fit those bodies: measure your own.
The toolkit has no helper for this yet. The scripts that shaped this hair and cloth are not included.
