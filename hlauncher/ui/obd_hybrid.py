"""Render live hybrid readings with the shared OBD theme and temperature unit."""

from sdk.hlauncher_sdk.fonts import font


VIEW_BOUNDS = (555, 6, 645, 46)


def button(draw, active, panel, edge, text):
    draw.rounded_rectangle(VIEW_BOUNDS, radius=5, fill=panel, outline=edge, width=1)
    draw.text((600, 26), "Gauges" if active else "Hybrid",
              font=font(18, 700), fill=text, anchor="mm")


def render(draw, hybrid, gauges, *, unit, panel, edge, text, muted):
    def tile(x, y, width, height, label, value, suffix, *, signed=False, digits=1):
        draw.rounded_rectangle((x, y, x + width, y + height), radius=9, fill=panel, outline=edge)
        cx = x + width / 2
        draw.text((cx, y + 18), label, font=font(19, 700), fill=text, anchor="mm")
        presentation = "—" if value is None else format(value, f"{'+' if signed and value else ''}.{digits}f")
        draw.text((cx, y + height * .56), presentation, font=font(34, 700),
                  fill=muted if value is None else text, anchor="mm")
        draw.text((cx, y + height - 14), suffix, font=font(16), fill=muted, anchor="mm")

    for index, (key, label, suffix, signed) in enumerate((
        ("power_kw", "IMA power", "kW", True),
        ("current_a", "Battery current", "A", True),
        ("voltage_v", "Pack voltage", "V", False),
    )):
        tile(24 + 230 * index, 85, 212, 138, label, hybrid.get(key), suffix, signed=signed)

    engine = (gauges[1], gauges[3])
    temps = (hybrid.get("cvt_c"), *(
        (value - 32) * 5 / 9 if value is not None else None for value in engine
    ))
    labels = ("CVT fluid temp", "Engine coolant", "Intake air temp")
    for index, (label, value) in enumerate(zip(labels, temps)):
        if value is not None and unit == "F":
            value = value * 9 / 5 + 32
        tile(24 + 230 * index, 242, 212, 138, label, value, f"°{unit}", digits=0)
