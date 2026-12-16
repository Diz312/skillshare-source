# Calibrating a bulb's white by eye

Use this when a bulb's white looks tinted (greenish or pinkish) or off in warmth next to a
reference light, after colour matching. Specs can't fix it: published kelvin says nothing about
tint (Duv), and cheap tunable-white bulbs often sit well above the Planckian locus (green). The
fix is to drive the bulb in **colour mode** at a point that looks like the reference's white,
found by the user's eye. The result is stored per bulb **model**, so every bulb of that model
benefits, in every scene.

The reference is the light whose white is trusted (e.g. a Hue lamp); it stays in
colour-temperature mode throughout. The bulb under test is the one that gets corrected.

## Steps

1. **Pick the pair and the kelvin.** Test bulb and reference from the same scene, side by side,
   ideally lighting the same white wall. The kelvin is the one the scene uses. If the user
   wants several scenes covered, calibrate more kelvins later (they are interpolated, and a
   correction is used up to 300 K beyond the outermost calibrated point).
2. **Facts from HA.** `ha.py states` for both: the test bulb's `supported_color_modes`, and the
   reference's brightness in the scene. Lumens and dimming gamma come from the device files.
3. **Start** (in the run folder):

   ```bash
   uv run --script "$S/calibrate.py" start --kelvin 2237 --state "$RUN/calib-2237.json" \
     --modes color_temp hs --ref-brightness 255 --ref-lumens 1040 --test-lumens 1600
   ```

   Leave out the `--ref-brightness`/`--*-lumens` flags to calibrate colour only. With them, the
   bulb's brightness is bisected too, because a bulb in colour mode uses its RGB LEDs and puts
   out much less than its white rating: that ratio (`output`) is what brightness matching needs.
4. **Show each candidate (writes need a yes).** The first time, show the user exactly what will
   be set: the reference at `color_temp_kelvin` K and its brightness, and the test bulb at the
   candidate's `command` (e.g. `hs_color` and `brightness`). After their yes for the session,
   set each new candidate with `ha.py call light.turn_on --data '{...}' --yes` and keep the
   reference untouched. Changing live lights is reversible (the scene restores them); creating
   or editing config is not part of this.
5. **Ask the TEST bulb versus the reference**, one question with three parts:
   greener / pinker / same; warmer / cooler / same; brighter / dimmer / same. "Unsure" leaves
   an axis as it is (warmth is hard to judge while the tint is off: ask it again later). Tell the user to
   look at the light on the wall, not the bulbs, and to blink between them. Feed the answer:

   ```bash
   uv run --script "$S/calibrate.py" answer --state "$RUN/calib-2237.json" \
     --tint greener --warmth same --level brighter
   ```

   Repeat until the output says `"done": true` (usually 6-8 rounds). "Same" on an axis settles it.
6. **Store it.** Add the output's `fix` to the test bulb's device file under
   `light.white_correction.value.<kelvin>` (add `mode:` with the colour mode you set it in), with `confidence: medium` and a `source` naming the
   reference light, the date and "by eye". Show the diff before writing it.
7. **Rerun the match.** `match_color.py build/run` again: targets of that model with a white in
   range now get the corrected colour command and the measured output. Offer a new scene as in
   color-matching.md steps 8-9.

## Limits to say out loud

- It is one person's eye, under one room's light: medium confidence, not high.
- Colour mode on an RGB+white bulb mixes RGB LEDs: the white can look slightly less "full"
  (lower colour rendering) even when the tint matches. That is the trade for the right tint.
- The bulb may round hue and saturation to coarse steps (read the state back after each set).
  When the next candidate rounds to the same values, step one notch by hand instead.
- If the user can't decide between two candidates, the difference is below what matters: answer
  "same".
