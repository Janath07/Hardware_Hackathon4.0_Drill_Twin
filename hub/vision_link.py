# vision_link.py : the one place where the camera check is connected to the hub.
#
# Two ways to judge a picture of the drill bit:
#   1. YOUR trained OpenCV model, in vision_cv.py (put that file in this folder).
#      The hub calls one function from it with a picture (a BGR image, as OpenCV reads it).
#      The function may return any of these:
#           "good" / "bad"  (or ok, healthy, normal, worn, broken, damaged, defective ...)
#           True (= good bit) / False (= bad bit)
#           a dict like {"result": "good", "confidence": 0.93}
#           a tuple like ("bad", 0.81)
#      If your function wants a FILE PATH and not a picture, that is detected and handled too.
#   2. The outline check in bit_check.py: compares the bit outline with 8 saved good photos.
#      Used only when vision_cv.py is not found.
#
# Set the function name with  --vision-func NAME  or by editing FUNCTION_NAMES below.
import importlib
import os
import re
import tempfile
import time

import cv2

FUNCTION_NAMES = ["check_bit", "predict", "classify", "detect", "inspect", "analyse", "analyze", "infer", "run"]
GOOD_WORDS = ("good", "ok", "okay", "healthy", "normal", "sharp", "new", "pass", "intact")
BAD_WORDS = ("bad", "worn", "wear", "broken", "break", "damag", "defect", "fault", "chip", "fail", "blunt", "dull", "bent")


def normalise(out):
    """Turn whatever the model returned into (GOOD | BAD | UNKNOWN, detail text)."""
    detail = ""
    label = out
    if isinstance(out, dict):
        for key in ("result", "label", "class", "status", "prediction", "verdict"):
            if key in out:
                label = out[key]
                detail = ", ".join(f"{k} {v:.2f}" if isinstance(v, float) else f"{k} {v}"
                                   for k, v in out.items() if k != key)
                break
        else:
            label = next((v for v in out.values() if isinstance(v, str)), "")
    elif isinstance(out, (tuple, list)) and out:
        label = out[0]
        detail = ", ".join(f"{v:.2f}" if isinstance(v, float) else str(v) for v in out[1:])
    if isinstance(label, bool):
        return ("GOOD" if label else "BAD"), detail or "returned True/False (True = good bit)"
    text = re.sub(r"[_\-]+", " ", str(label).strip().lower())
    shown = " ".join(x for x in (str(label), detail) if x)
    negated = bool(re.search(r"\b(not|no|non|without|isn't|is not)\b|n't", text))   # "not good", "no defect"
    if any(w in text for w in BAD_WORDS):
        return ("GOOD" if negated else "BAD"), shown
    if any(w in text for w in GOOD_WORDS):
        return ("BAD" if negated else "GOOD"), shown
    return "UNKNOWN", f"could not read the answer: {label!r}"


class Vision:
    def __init__(self, module="vision_cv", func=None, size="1.2mm", refs_dir="bit_refs"):
        self.size = size
        self.folder = os.path.join(refs_dir, size)
        os.makedirs(self.folder, exist_ok=True)
        self.mode, self.fn, self.how, self.note = "none", None, None, ""
        try:
            mod = importlib.import_module(module)
            names = [func] if func else FUNCTION_NAMES
            for n in names:
                if n and callable(getattr(mod, n, None)):
                    self.fn, self.mode = getattr(mod, n), "model"
                    self.note = f"{module}.{n}"
                    break
            if self.fn is None:
                self.note = (f"{module}.py found, but none of the functions {', '.join(names)} exists. "
                             f"Use --vision-func NAME. Using the outline check.")
        except ImportError:
            self.note = f"no {module}.py in this folder: using the outline check (bit_check.py)"
        except Exception as e:                    # the model file itself has a problem: say it, do not crash
            self.note = f"{module}.py failed to load ({type(e).__name__}: {e}). Using the outline check."
        if self.fn is None:
            import bit_check
            self.bit_check = bit_check
            self.mode = "outline"

    # ---------------------------------------------------------------- the check
    def refs(self):
        import glob
        return sorted(glob.glob(self.folder + "/*.png"))

    def check(self, frame):
        t = time.strftime("%H:%M:%S")
        if frame is None:
            return dict(result="UNKNOWN", detail="no camera picture yet", at=t, source=self.mode)
        try:
            if self.mode == "model":
                out = self.call_model(frame)
                result, detail = normalise(out)
            else:
                result, detail = self.outline(frame)
        except Exception as e:
            result, detail = "UNKNOWN", f"vision check failed: {type(e).__name__}: {e}"
        return dict(result=result, detail=detail, at=t, source=self.mode)

    def call_model(self, frame):
        if self.how in (None, "image"):
            try:
                out = self.fn(frame)
                self.how = "image"
                return out
            except Exception:
                if self.how == "image":
                    raise
        with tempfile.TemporaryDirectory() as d:            # the model may want a file name instead
            path = os.path.join(d, "bit.jpg")
            cv2.imwrite(path, frame)
            out = self.fn(path)
        self.how = "path"
        return out

    def outline(self, frame):
        bc = self.bit_check
        goods = []
        for f in self.refs():
            m, _ = bc.measure(cv2.imread(f))
            if m:
                goods.append(m)
        if len(goods) < bc.NEED:
            return "UNKNOWN", f"outline check needs {bc.NEED} good photos (have {len(goods)}). Press Save good photo."
        bit, problem = bc.measure(frame)
        if bit is None:
            return "UNKNOWN", problem
        faults, detail = bc.judge(bit, goods)
        return ("BAD" if faults else "GOOD"), (", ".join(faults) + " | " if faults else "") + detail

    def save_good(self, frame):
        """Outline check only: keep this picture as a good-bit reference."""
        if self.mode != "outline":
            return False, "Saving good photos is only used by the outline check."
        if frame is None:
            return False, "No camera picture yet."
        m, problem = self.bit_check.measure(frame)
        if m is None:
            return False, "Not used: " + problem
        cv2.imwrite(f"{self.folder}/{time.time_ns()}.png", frame)
        return True, f"Saved good photo {len(self.refs())} of {self.bit_check.NEED}."
