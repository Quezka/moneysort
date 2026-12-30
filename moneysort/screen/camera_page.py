"""The page Fotocamera as ready-made text. The list comes from what the camera reports; the drawing is CameraPanel.qml."""
from moneysort.screen.text import number

PAGES = (("exposure", "gain", "white_balance", "sharpness", "contrast"),        # the important ones first
         ("brightness", "saturation", "gamma", "backlight_compensation", "power_line_frequency"))
TITLES = {"exposure": "Exposure", "gain": "Gain", "white_balance": "White balance", "sharpness": "Sharpness",
          "contrast": "Contrast", "brightness": "Brightness", "saturation": "Saturation", "gamma": "Gamma",
          "backlight_compensation": "Backlight compensation", "power_line_frequency": "Mains frequency"}
MODES = {"exposure": "auto_exposure", "white_balance": "auto_white_balance"}    # rows with Auto and Manual keys
CHOICES = {"backlight_compensation": {0: "Off", 1: "Yes"}, "power_line_frequency": {0: "Off", 1: "50 Hz", 2: "60 Hz", 3: "Auto"}}


def shown(name, v, lang):
    if name == "exposure":
        return f"{number(f'{v / 10:.1f}', lang)} ms"
    text = str(int(v)) if v == int(v) else number(v, lang)     # kelvin without a thousands mark
    return f"{text} K" if name == "white_balance" else text


def sensor_view(s, idle, tr, lang):
    sensor = (s or {}).get("sensor") or {}
    ranges, auto, values = sensor.get("ranges", {}), sensor.get("auto", {}), sensor.get("values", {})
    can = bool(idle and s and s["camera"]["ok"] and ranges)

    def row(name):
        low, high = ranges[name][:2]
        flag = MODES.get(name)
        mode = flag if flag in auto else None
        by_itself = auto.get("auto_exposure" if name in ("exposure", "gain") else flag, False)
        v = values.get(name)
        text = "–" if v is None else shown(name, v, lang)
        if by_itself:
            text = tr("By itself")
        choices = []
        if name in CHOICES:
            choices = [{"value": k, "name": tr(t), "chosen": v == k} for k, t in CHOICES[name].items() if low <= k <= high]
        may = can and not by_itself
        return {"name": name, "title": tr(TITLES[name]), "text": text, "mode": mode or "", "auto": bool(by_itself),
                "choices": choices, "on": may, "less": may and v is not None and v > low,
                "more": may and v is not None and v < high}

    problem, fps, e = sensor.get("problem"), sensor.get("fps"), values.get("exposure")
    notes = []
    if problem:
        title = TITLES.get(problem) or {"auto_exposure": "Exposure mode", "auto_white_balance": "White balance mode"}[problem]
        notes.append({"text": tr("The camera refused: {0}. The earlier value stays.").format(tr(title)), "bad": True})
    if sensor.get("matching"):
        notes.append({"text": tr("Matching the automatic picture: a few seconds."), "bad": False})
    if auto.get("auto_exposure") is False and e and fps and e * fps > 10000:
        notes.append({"text": tr("Long exposure: the picture is slower."), "bad": True})
    if auto.get("auto_exposure") and "gain" in ranges:
        notes.append({"text": tr("To change the gain, set the exposure to Manual."), "bad": False})
    rows = [[row(n) for n in page if n in ranges] for page in PAGES]
    return {"pages": rows, "can": can, "modesOn": can, "canCopy": can and any(auto.values()), "notes": notes,
            "words": {k: tr(v) for k, v in {"main": "Main", "other": "Other", "auto": "Automatic", "manual": "Manual",
                                            "copy": "Copy from automatic", "defaults": "Defaults"}.items()}}
