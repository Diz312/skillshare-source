#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.12"
# dependencies = ["pydantic>=2.9", "pyyaml>=6.0"]
# ///
"""Calibrate a bulb's white by eye against a reference light (e.g. a Hue lamp).

The reference stays in colour-temperature mode at K. The bulb under test shows candidate
colours near K in colour mode (and, if asked, candidate brightnesses). The user says whether
the TEST bulb looks greener or pinker, warmer or cooler (and brighter or dimmer) than the
reference; each answer halves the search range on that axis (tint = Duv, warmth = kelvin,
level = brightness). The result is the test bulb's `white_correction` entry for K.

  calibrate.py start --kelvin K --state STATE.json --modes hs [--duv-lo -0.02] [--duv-hi 0.006]
                     [--span 300] [--ref-brightness B --ref-lumens LM --test-lumens LM
                      [--ref-gamma 1.0] [--test-gamma 1.0]]
  calibrate.py answer --state STATE.json --tint greener|pinker|same|unsure
                      --warmth warmer|cooler|same|unsure
                      [--level brighter|dimmer|same|unsure]

Brightness is calibrated only when --ref-brightness is given (then --level is required).
Every command prints the next candidate: {"command": {attr: value}, "xy", "kelvin", "duv",
"brightness", "step", "done"}; when done it adds "fix": {"xy", "output"} for the device file.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from match_color import MODE_ATTR, ha_to_native, planck_offset  # noqa: E402

DUV_DONE, K_DONE, B_DONE = 0.0015, 25.0, 3.0


def _mid(st: dict[str, Any], axis: str) -> float:
    return float((st[f"{axis}_lo"] + st[f"{axis}_hi"]) / 2)


def candidate(st: dict[str, Any]) -> dict[str, Any]:
    d, k = _mid(st, "duv"), _mid(st, "k")
    x, y = planck_offset(k, d)
    xy = (round(x, 4), round(y, 4))
    mode, value, _ = ha_to_native("xy", xy, st["modes"])
    if isinstance(value, tuple):
        value = [round(c, 4 if mode == "xy" else 2) for c in value]
    cmd: dict[str, Any] = {MODE_ATTR[mode]: value}
    done = st["duv_hi"] - st["duv_lo"] <= DUV_DONE and st["k_hi"] - st["k_lo"] <= K_DONE
    out: dict[str, Any] = {
        "command": cmd,
        "xy": list(xy),
        "kelvin": round(k),
        "duv": round(d, 4),
        "reference_kelvin": st["kelvin"],
        "step": len(st["history"]) + 1,
    }
    level = st.get("level")
    if level:
        b = round(_mid(st, "b"))
        cmd["brightness"] = b
        out["brightness"] = b
        done = done and st["b_hi"] - st["b_lo"] <= B_DONE
    out["done"] = done
    if done:
        fix: dict[str, Any] = {"xy": list(xy)}
        if level:
            ref_lm = level["ref_lumens"] * (level["ref_brightness"] / 255) ** level["ref_gamma"]
            test_full = level["test_lumens"] * (out["brightness"] / 255) ** level["test_gamma"]
            fix["output"] = round(ref_lm / test_full, 3)
        out["fix"] = fix
    return out


def start(
    kelvin: float,
    modes: list[str],
    duv_lo: float = -0.02,
    duv_hi: float = 0.006,
    span: float = 300,
    level: dict[str, float] | None = None,
) -> dict[str, Any]:
    if not duv_lo < duv_hi or span < 0:
        raise ValueError("need duv_lo < duv_hi and span >= 0")
    ha_to_native("xy", (0.45, 0.41), modes)  # fails early on a bulb without a colour mode
    st: dict[str, Any] = {
        "kelvin": kelvin,
        "modes": modes,
        "duv_lo": duv_lo,
        "duv_hi": duv_hi,
        "k_lo": kelvin - span,
        "k_hi": kelvin + span,
        "history": [],
    }
    if level:
        st.update(level=level, b_lo=1, b_hi=255)
    st["bounds"] = {a: [st[f"{a}_lo"], st[f"{a}_hi"]] for a in ("duv", "k", "b") if f"{a}_lo" in st}
    return st


def _narrow(st: dict[str, Any], axis: str, ans: str, low: str, high: str, name: str) -> None:
    """`low`: the test bulb needs a lower value on this axis; `high`: a higher one.
    `unsure` leaves the axis as it is. An axis already settled at one value reopens when a
    later answer disagrees (colour changes how warm or bright it looks), back to the closest
    value an earlier answer ruled out on that side, else the starting bound."""
    lo, hi = f"{axis}_lo", f"{axis}_hi"
    bounds = st.setdefault("bounds", {}).setdefault(axis, [st[lo], st[hi]])
    known = st.setdefault("known", {}).setdefault(axis, list(bounds))
    cur = _mid(st, axis)
    settled = st[lo] == st[hi]
    if ans == low:
        st[hi] = known[1] = cur
        if settled:
            st[lo] = known[0]
    elif ans == high:
        st[lo] = known[0] = cur
        if settled:
            st[hi] = known[1]
    elif ans == "same":
        st[lo] = st[hi] = cur
    elif ans != "unsure":
        raise ValueError(f"{name} must be {low}, {high}, same or unsure, not {ans!r}")


def answer(st: dict[str, Any], tint: str, warmth: str, level: str | None = None) -> dict[str, Any]:
    """Answers describe the TEST bulb compared with the reference."""
    if st.get("level") and level is None:
        raise ValueError("this calibration includes brightness: give --level")
    cur = candidate(st)
    _narrow(st, "duv", tint, "greener", "pinker", "tint")  # greener: needs lower Duv
    _narrow(st, "k", warmth, "cooler", "warmer", "warmth")  # warmer: needs higher kelvin
    if st.get("level"):
        assert level is not None
        _narrow(st, "b", level, "brighter", "dimmer", "level")
    st["history"].append({"candidate": cur, "tint": tint, "warmth": warmth, "level": level})
    return st


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start")
    s.add_argument("--kelvin", type=float, required=True)
    s.add_argument("--state", required=True)
    s.add_argument("--modes", nargs="+", required=True, help="test bulb's supported_color_modes")
    s.add_argument("--duv-lo", type=float, default=-0.02)
    s.add_argument("--duv-hi", type=float, default=0.006)
    s.add_argument("--span", type=float, default=300)
    s.add_argument("--ref-brightness", type=float)
    s.add_argument("--ref-lumens", type=float)
    s.add_argument("--test-lumens", type=float)
    s.add_argument("--ref-gamma", type=float, default=1.0)
    s.add_argument("--test-gamma", type=float, default=1.0)
    a = sub.add_parser("answer")
    a.add_argument("--state", required=True)
    a.add_argument("--tint", required=True)
    a.add_argument("--warmth", required=True)
    a.add_argument("--level")
    args = p.parse_args(argv)
    try:
        if args.cmd == "start":
            level = None
            if args.ref_brightness is not None:
                if args.ref_lumens is None or args.test_lumens is None:
                    raise ValueError("brightness calibration needs --ref-lumens and --test-lumens")
                level = {
                    "ref_brightness": args.ref_brightness,
                    "ref_lumens": args.ref_lumens,
                    "test_lumens": args.test_lumens,
                    "ref_gamma": args.ref_gamma,
                    "test_gamma": args.test_gamma,
                }
            st = start(args.kelvin, args.modes, args.duv_lo, args.duv_hi, args.span, level)
        else:
            st = json.loads(Path(args.state).read_text())
            st = answer(st, args.tint, args.warmth, args.level)
        out = candidate(st)
    except Exception as e:  # noqa: BLE001 - report any failure as a CLI error
        print(f"error: {e}", file=sys.stderr)
        return 1
    Path(args.state).write_text(json.dumps(st, indent=2))
    print(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
