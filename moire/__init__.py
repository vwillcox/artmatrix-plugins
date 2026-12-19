import math
import micropython
import time
from array import array
from micropython import const

from plugin_config import plugin_config

cfg = plugin_config("moire", {
    "pattern": "rings",
})
pattern = cfg["pattern"]

# unknown names fall back so the config page ticks what's showing
if pattern not in ("rings", "stripes"):
    pattern = "rings"

PANEL = const(128)  # px
MIDDLE = (PANEL - 1) / 2
# centres move in 1/8 px so slow drifts don't hop
SUBPIXEL = const(8)

CYCLE = 65536  # phase over one light then one dark stripe

GRATING_PITCH = 4  # px
GRATING_TURN = 0.08  # radians a second
GRATING_DRIFT = 0.3  # stripes a second, each layer the opposite way
NARROWEST = 2  # degrees between the two gratings
WIDEST = 8  # degrees
GRATING_BREATH_CYCLE = 21  # seconds

RING_PITCH = 5  # px
RING_FLOW = 0.25  # rings a second, one set out and one in
RING_CENTRES = (
    # reach across and down in px. speed across and down in radians a second.
    # then where each starts, in radians
    (30, 25, 0.37, 0.29, 0.0, 1.57),
    (30, 25, 0.23, 0.41, 2.0, 2.57),
)

SOFTNESS = 0.3  # of a stripe, each edge
EASE = tween(0.0, 1.0, easing=tween.SINE_INOUT)

LEVELS = const(16)
# under ~60 a channel doesn't light, so fades start here
FLOOR = 0.2

HUES = const(128)
HUE_LIGHT = 163
HUE_CHROMA = 64
HUE_DRIFT = 0.01  # turns of the wheel a second
HUE_BANDS = 4  # bands per trip round the wheel
# HUE_BANDS * CYCLE // HUES is 1 << 11
BAND_HUE_SHIFT = const(11)

# caps the step after coming back from another plugin
LONGEST_STEP = 100  # ms

# 0-2047 colours, hue << 4 | shade. packed like the screen stores a pixel: 0xaabbggrr.
# 2048-2303 the level for each 1/256 of a stripe's phase.
# 2304-2559 the shade where both layers are clear, by first level << 4 | second level
SOFT = const(2048)
BOTH = const(2304)
TABLES = array("i", [0] * (BOTH + 256))

for hue in range(HUES):
    wheel = color.oklch(HUE_LIGHT, HUE_CHROMA, hue * 256 // HUES).fit()
    for shade in range(LEVELS):
        if shade == 0:
            lift = 0
        else:
            lift = FLOOR + (1 - FLOOR) * shade / (LEVELS - 1)
        TABLES[(hue << 4) | shade] = color.black.mix(wheel, round(255 * lift)).p

for step in range(256):
    # how far into the light half, negative in the dark half
    if step < 128:
        inside = min(step, 128 - step)
    else:
        inside = -min(step - 128, 256 - step)
    cover = min(1, max(0, 0.5 + inside / (256 * SOFTNESS)))
    TABLES[SOFT + step] = round(EASE.at(cover) * (LEVELS - 1))

for first in range(LEVELS):
    for second in range(LEVELS):
        TABLES[BOTH + ((first << 4) | second)] = round(first * second / (LEVELS - 1))

# distance in ROOT_STEPS a px, looked up by distance squared in 1/8 px >> 7
ROOT_STEPS = 16
ROOT_SHIFT = const(7)
FURTHEST = 2 * (SUBPIXEL * (PANEL - 1)) ** 2
ROOTS = array("H", [round(ROOT_STEPS / SUBPIXEL * math.sqrt((slot << ROOT_SHIFT) + (1 << ROOT_SHIFT) // 2))
                    for slot in range((FURTHEST >> ROOT_SHIFT) + 1)])

PARAMS = array("i", [0] * 8)

# whole ms. floats are 32-bit here, so a float clock stops moving after ~12 days
elapsed = 0
last = time.ticks_ms()


@micropython.viper
def gratings(pixels: ptr32, params: ptr32, tables: ptr32):  # noqa: F821
    first_start = int(params[0])
    first_across = int(params[1])
    first_down = int(params[2])
    second_start = int(params[3])
    second_across = int(params[4])
    second_down = int(params[5])
    hue_turn = int(params[6])
    i = 0
    for y in range(PANEL):
        first = first_start + y * first_down
        second = second_start + y * second_down
        for _ in range(PANEL):
            first_level = int(tables[SOFT + ((first >> 8) & 255)])
            second_level = int(tables[SOFT + ((second >> 8) & 255)])
            shade = int(tables[BOTH + ((first_level << 4) | second_level)])
            hue = (((first - second) >> BAND_HUE_SHIFT) + hue_turn) & (HUES - 1)
            pixels[i] = tables[(hue << 4) | shade]
            first += first_across
            second += second_across
            i += 1


@micropython.viper
def rings(pixels: ptr32, roots: ptr16, params: ptr32, tables: ptr32):  # noqa: F821
    first_x = int(params[0])
    first_y = int(params[1])
    second_x = int(params[2])
    second_y = int(params[3])
    phase_per_step = int(params[4])
    flow = int(params[5])
    hue_turn = int(params[6])
    i = 0
    for y in range(PANEL):
        first_down = y * SUBPIXEL - first_y
        first_down_squared = first_down * first_down
        second_down = y * SUBPIXEL - second_y
        second_down_squared = second_down * second_down
        for x in range(PANEL):
            first_across = x * SUBPIXEL - first_x
            second_across = x * SUBPIXEL - second_x
            first_distance = int(roots[(first_across * first_across + first_down_squared) >> ROOT_SHIFT])
            second_distance = int(roots[(second_across * second_across + second_down_squared) >> ROOT_SHIFT])
            first_phase = first_distance * phase_per_step - flow
            second_phase = second_distance * phase_per_step + flow
            first_level = int(tables[SOFT + ((first_phase >> 8) & 255)])
            second_level = int(tables[SOFT + ((second_phase >> 8) & 255)])
            shade = int(tables[BOTH + ((first_level << 4) | second_level)])
            hue = (((first_phase - second_phase) >> BAND_HUE_SHIFT) + hue_turn) & (HUES - 1)
            pixels[i] = tables[(hue << 4) | shade]
            i += 1


# seconds into a loop that repeats every period seconds
def looped(period):
    return elapsed % round(period * 1000) / 1000


def set_grating(slot, angle, drift):
    across = math.cos(angle) / GRATING_PITCH
    down = math.sin(angle) / GRATING_PITCH
    PARAMS[slot] = round((drift - MIDDLE * (across + down)) * CYCLE)
    PARAMS[slot + 1] = round(across * CYCLE)
    PARAMS[slot + 2] = round(down * CYCLE)


def update():
    global last, elapsed

    now = time.ticks_ms()
    elapsed += min(LONGEST_STEP, time.ticks_diff(now, last))
    last = now

    hue_turn = int(HUE_DRIFT * looped(1 / HUE_DRIFT) * HUES) % HUES

    if pattern == "stripes":
        breath = 0.5 + 0.5 * math.sin(2 * math.pi * looped(GRATING_BREATH_CYCLE) / GRATING_BREATH_CYCLE)
        spread = math.radians(NARROWEST + (WIDEST - NARROWEST) * breath)
        turn = GRATING_TURN * looped(2 * math.pi / GRATING_TURN)
        # loops at a whole hue cycle so colours don't jump
        drift = GRATING_DRIFT * looped(HUE_BANDS / GRATING_DRIFT)
        set_grating(0, turn - spread / 2, drift)
        set_grating(3, turn + spread / 2, -drift % HUE_BANDS)
        PARAMS[6] = hue_turn
        gratings(memoryview(screen), PARAMS, TABLES)

    else:
        slot = 0
        for across, down, across_speed, down_speed, across_start, down_start in RING_CENTRES:
            across_angle = across_speed * looped(2 * math.pi / across_speed) + across_start
            down_angle = down_speed * looped(2 * math.pi / down_speed) + down_start
            PARAMS[slot] = round((MIDDLE + across * math.sin(across_angle)) * SUBPIXEL)
            PARAMS[slot + 1] = round((MIDDLE + down * math.sin(down_angle)) * SUBPIXEL)
            slot += 2
        PARAMS[4] = round(CYCLE / (ROOT_STEPS * RING_PITCH))
        PARAMS[5] = round(RING_FLOW * looped(HUE_BANDS / RING_FLOW) * CYCLE)
        PARAMS[6] = hue_turn
        rings(memoryview(screen), ROOTS, PARAMS, TABLES)
