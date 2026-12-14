"""Final Razer-only defect mask, resolved from logical key names on every bind."""
DEFAULT_MASK = {
    "layout": "qwerty",
    "keys": ["Z", "U", "S", "Windows"],
    "led_name_overrides": {},
    "fallback_indices": {},
}


def resolve_mask(device, config=None):
    cfg = {**DEFAULT_MASK, **(config or {})}
    labels = {"Z": "Key: W" if cfg["layout"] == "azerty_fr" else "Key: Z",
              "U": "Key: U", "S": "Key: S", "Windows": "Key: Left Windows"}
    labels.update(cfg["led_name_overrides"])
    indices, missing = set(), []
    for key in cfg["keys"]:
        matches = [i for i, led in enumerate(device.leds)
                   if led.name.casefold() == labels.get(key, "Key: " + key).casefold()]
        if matches:
            indices.update(matches)
        elif key in cfg["fallback_indices"]:
            index = int(cfg["fallback_indices"][key])
            if 0 <= index < len(device.leds):
                indices.add(index)
            else:
                missing.append(key)
        else:
            missing.append(key)
    return frozenset(indices), missing


def mask_is_active(mode, fire_active=False):
    return mode == 5 or (mode == 6 and not fire_active)


def apply_mask(frame, indices, enabled):
    if not enabled:
        return frame
    return [(0, 0, 0) if i in indices else color for i, color in enumerate(frame)]


def enhance_arctic(frame, gain=1.0, blue_floor=0):
    """Soft highlight compression keeps contrast; no change to the source frame."""
    gain = max(0.1, min(4.0, float(gain)))
    if gain == 1.0 and not blue_floor:
        return list(frame)
    output = []
    for color in frame:
        r, g, b = (round(255*(1-(1-c/255)**gain)) for c in color)
        # Preserve blue/ice/white even after motherboard FastLED correction.
        g = max(g, r)
        b = max(b, g, min(255, int(blue_floor)))
        output.append((r, g, b))
    return output
