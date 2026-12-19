import math
import random
import time
from array import array

import micropython
from micropython import const

from plugin_config import plugin_config

COLOURS = {
    # in wheel turns. spread round the lamp, random spread, turned a second
    "single": (0, 0, 0),
    "wheel": (0, 0.047, 0.055),
    "sweep": (1, 0, 0.082),
}

cfg = plugin_config("fibre_optics", {
    "colours": "wheel",
    "colour": (60, 120, 255),
})
colours = cfg["colours"]

# unknown names fall back so the config page ticks what's showing
if colours not in COLOURS:
    colours = "wheel"
SPREAD, SCATTER, TURN_SPEED = COLOURS[colours]

TIP_LIGHT = 180
WHEEL_STEPS = const(512)

STRAND_COUNT = const(300)
REACH = 92  # px
REACH_SHORTEST = 0.88
# 0.5 spreads tips evenly. higher packs them toward the middle
CROWD_MIDDLE = 0.75
CURL = 0.25  # radians either way
GOLDEN_ANGLE = math.pi * (3 - math.sqrt(5))  # radians
HEADING_JITTER = 0.05  # radians either way

DIMMEST = 0.45
GLOW_RADIUS = 1.4  # px
GLOW_GROW = 1.8  # px
TAIL_FROM = const(179)  # /256 of the way out
TAIL_FADE_RATE = const(2)  # over the tail's first half
TAIL_GLOW = const(192)  # /256 of the tip's brightness
# fibres bend from the middle, so the tail start moves about TAIL_FROM squared
TAIL_BEND = const(TAIL_FROM * TAIL_FROM >> 8)
CORE_FROM = const(200)  # /256
CORE_WHITE = const(150)
CORE_SCALE = const(CORE_WHITE * 256 // (256 - CORE_FROM))
TRAIL_KEEP = 0.5
TRAIL_BLUR = 1  # px
TRAIL_BLUR_STRENGTH = 0.5

BREATHE = const(164)  # 4096ths of a strand's length
BREATHE_CYCLE = 15.7  # seconds
BREATHE_WAVES = 2
WOBBLE = const(2)  # px
WOBBLE_CYCLE = (5.7, 10.5)  # seconds
WOBBLE_DOWN_PACE = 0.8

# each tip is a boid on a spring home
SPRING = 3.0  # a second squared
DAMPING = 1.2  # a second
ALIGNMENT = 4.0  # a second
SPACING = 30.0  # a second squared
CROWDED = 0.85  # of the resting gap
NEIGHBOURS = const(8)
NEIGHBOURS_SHIFT = const(3)
FIBONACCI = (1, 2, 3, 5, 8, 13, 21, 34, 55, 89, 144)
FURTHEST = const(16 << 8)  # 256ths of a px from home

GUST_STRENGTH = 100  # px a second squared
GUST_EVERY = 3.0  # seconds
GUST_EVERY_SPREAD = 0.4  # of GUST_EVERY, either way
GUST_SPEED = (40, 70)  # px a second
GUST_RADIUS = (28, 45)  # px
GUST_BOX = const(50 << 8)  # 256ths of a px, just past the biggest GUST_RADIUS
GUST_START = 110  # px
GUST_SWERVE = 0.4  # radians either way
GUST_LIFE = 6.0  # seconds
MOST_GUSTS = const(4)
GUST_INTS = const(5)

# caps the step after coming back from another plugin
LONGEST_STEP = 100  # ms

TURN = const(1024)  # sine table steps
PHASE_TURN = const(1 << 20)  # wobble phase steps
PHASE_TO_TURN = const(10)
FIXED = const(12)  # fraction bits
ONE = const(1 << FIXED)
CENTRE = const(64 << 8)  # in 256ths of a px
OPAQUE = const(-16777216)

STRAND_INTS = const(20)

SINE = array("i", [round(256 * math.sin(2 * math.pi * step / TURN)) for step in range(TURN)])

# packed 0xBBGGRR colours, WHEEL_STEPS round the wheel. "single" fills it with one colour
WHEEL = array("i", bytes(4 * WHEEL_STEPS))
red, green, blue = cfg["colour"]
for place in range(WHEEL_STEPS):
    if colours == "single":
        WHEEL[place] = blue << 16 | green << 8 | red
    else:
        shade = color.oklch(TIP_LIGHT, 255, place * 256 // WHEEL_STEPS).fit()
        WHEEL[place] = shade.b << 16 | shade.g << 8 | shade.r

# per strand, STRAND_INTS ints:
#   tip x, tip y, tail start x, tail start y. all from the middle (256ths of a px)
#   breathe offset (sine steps)
#   wobble phases across and down, then their steps a ms
#   wheel offset (WHEEL_STEPS), brightness /256, glow radius (256ths of a px)
#   share of its boid's move /256
#   boid move x, y (256ths of a px), its speed x, y (256ths of a px a second)
#   where the tip was drawn last frame, x, y (256ths of a px)
#   its length squared (px squared)
STRANDS = array("i", bytes(4 * STRAND_INTS * STRAND_COUNT))
# per strand, NEIGHBOURS pairs: the neighbour, and how close it can come
# (256ths of a px squared)
CLOSE = array("i", bytes(4 * 2 * NEIGHBOURS * STRAND_COUNT))
# per strand, its boid's push x, y (256ths of a px a second squared)
PUSHES = array("i", bytes(4 * 2 * STRAND_COUNT))
# how many gusts. then per gust x, y (256ths of a px), heading x, y /256 and
# radius squared (256ths of a px squared)
GUSTS = array("i", bytes(4 * (1 + GUST_INTS * MOST_GUSTS)))
# 65536ths of a second this step. then SPRING, DAMPING, ALIGNMENT, SPACING and
# GUST_STRENGTH, all x256
PHYSICS = array("i", bytes(4 * 6))

for strand in range(STRAND_COUNT):
    # fibonacci spread, so tips never clump or leave gaps
    reach = REACH * ((strand + 0.5) / STRAND_COUNT) ** CROWD_MIDDLE * random.uniform(REACH_SHORTEST, 1)
    heading = strand * GOLDEN_ANGLE + random.uniform(-HEADING_JITTER, HEADING_JITTER)
    curl = random.uniform(-CURL, CURL)
    depth = random.uniform(DIMMEST, 1)
    wobble_cycle = random.uniform(*WOBBLE_CYCLE)
    round_the_lamp = heading / (2 * math.pi)
    tail_from = TAIL_FROM / 256
    tail_angle = heading + curl * tail_from * tail_from

    record = strand * STRAND_INTS
    STRANDS[record] = round(math.cos(heading + curl) * reach * 256)
    STRANDS[record + 1] = round(math.sin(heading + curl) * reach * 256)
    STRANDS[record + 2] = round(math.cos(tail_angle) * reach * tail_from * 256)
    STRANDS[record + 3] = round(math.sin(tail_angle) * reach * tail_from * 256)
    STRANDS[record + 4] = round(round_the_lamp * BREATHE_WAVES * TURN) & (TURN - 1)
    STRANDS[record + 5] = random.randrange(PHASE_TURN)
    STRANDS[record + 6] = random.randrange(PHASE_TURN)
    STRANDS[record + 7] = round(PHASE_TURN / (wobble_cycle * 1000))
    STRANDS[record + 8] = round(PHASE_TURN * WOBBLE_DOWN_PACE / (wobble_cycle * 1000))
    wheel_turns = round_the_lamp * SPREAD + random.random() * SCATTER
    STRANDS[record + 9] = round(wheel_turns * WHEEL_STEPS) & (WHEEL_STEPS - 1)
    # trails pile up 1 / (1 - TRAIL_KEEP) frames of light, so each frame draws that much dimmer
    STRANDS[record + 10] = round(depth * (1 - TRAIL_KEEP) * 256)
    STRANDS[record + 11] = round((GLOW_RADIUS + GLOW_GROW * depth) * 256)
    STRANDS[record + 12] = round(reach / REACH * 256)
    STRANDS[record + 17] = CENTRE + STRANDS[record]
    STRANDS[record + 18] = CENTRE + STRANDS[record + 1]
    STRANDS[record + 19] = max(1, round(reach * reach))

# in a fibonacci spread, near neighbours sit a fibonacci number of places apart
for strand in range(STRAND_COUNT):
    tip_x = STRANDS[strand * STRAND_INTS]
    tip_y = STRANDS[strand * STRAND_INTS + 1]
    nearby = []
    for apart in FIBONACCI:
        for other in (strand - apart, strand + apart):
            if 0 <= other < STRAND_COUNT:
                gap_x = (STRANDS[other * STRAND_INTS] - tip_x) / 256
                gap_y = (STRANDS[other * STRAND_INTS + 1] - tip_y) / 256
                nearby.append((gap_x * gap_x + gap_y * gap_y, other))
    nearby.sort()
    slot = strand * 2 * NEIGHBOURS
    for gap, other in nearby[:NEIGHBOURS]:
        CLOSE[slot] = other
        CLOSE[slot + 1] = round(gap * CROWDED * CROWDED * 256)
        slot += 2

TRAIL_DIM = color.rgb(0, 0, 0, round(255 * (1 - TRAIL_KEEP)))

# elapsed ms, breathe (sine steps), wheel turn (WHEEL_STEPS)
FRAME = array("i", bytes(4 * 3))


# moves every boid a step. all pushes come first, so speeds are read from one moment
@micropython.viper
def flock(strands: ptr32, close: ptr32, pushes: ptr32,  # noqa: F821
          gusts: ptr32, physics: ptr32):  # noqa: F821
    step = physics[0]
    spring = physics[1]
    damping = physics[2]
    alignment = physics[3]
    spacing = physics[4]
    gust_strength = physics[5]
    gust_count = gusts[0]

    strand = 0
    while strand < STRAND_COUNT:
        record = strand * STRAND_INTS
        move_x = strands[record + 13]
        move_y = strands[record + 14]
        speed_x = strands[record + 15]
        speed_y = strands[record + 16]
        tip_x = strands[record + 17]
        tip_y = strands[record + 18]
        push_x = -((spring * move_x + damping * speed_x) >> 8)
        push_y = -((spring * move_y + damping * speed_y) >> 8)

        total_x = 0
        total_y = 0
        slot = strand * 2 * NEIGHBOURS
        last_slot = slot + 2 * NEIGHBOURS
        while slot < last_slot:
            other = close[slot] * STRAND_INTS
            closest = close[slot + 1]
            total_x += strands[other + 15]
            total_y += strands[other + 16]
            apart_x = tip_x - strands[other + 17]
            apart_y = tip_y - strands[other + 18]
            apart = (apart_x * apart_x + apart_y * apart_y) >> 8
            if apart < closest:
                # /256, 0 at the limit up to 128 touching. no square root needed
                crowding = ((closest - apart) << 8) // (closest << 1)
                push_x += (((spacing * crowding) >> 8) * apart_x) >> 8
                push_y += (((spacing * crowding) >> 8) * apart_y) >> 8
            slot += 2
        push_x += (alignment * ((total_x >> NEIGHBOURS_SHIFT) - speed_x)) >> 8
        push_y += (alignment * ((total_y >> NEIGHBOURS_SHIFT) - speed_y)) >> 8

        gust = 0
        while gust < gust_count:
            slot = 1 + gust * GUST_INTS
            away_x = tip_x - gusts[slot]
            away_y = tip_y - gusts[slot + 1]
            reach = gusts[slot + 4]
            # a box test first keeps the squares below from overflowing
            if uint(away_x + GUST_BOX) < uint(GUST_BOX * 2):  # noqa: F821
                if uint(away_y + GUST_BOX) < uint(GUST_BOX * 2):  # noqa: F821
                    away = (away_x * away_x + away_y * away_y) >> 8
                    if away < reach:
                        # to the 4th, pushing about as hard as (1 - distance / radius) squared
                        fall = 256 - (away << 8) // reach
                        fall = (fall * fall) >> 8
                        strength = (((fall * fall) >> 8) * gust_strength) >> 8
                        push_x += (strength * gusts[slot + 2]) >> 8
                        push_y += (strength * gusts[slot + 3]) >> 8
            gust += 1

        pushes[strand * 2] = push_x
        pushes[strand * 2 + 1] = push_y
        strand += 1

    strand = 0
    while strand < STRAND_COUNT:
        record = strand * STRAND_INTS
        speed_x = strands[record + 15] + ((pushes[strand * 2] * step) >> 16)
        speed_y = strands[record + 16] + ((pushes[strand * 2 + 1] * step) >> 16)
        move_x = strands[record + 13] + ((speed_x * step) >> 16)
        move_y = strands[record + 14] + ((speed_y * step) >> 16)
        move_x = move_x if move_x < FURTHEST else FURTHEST
        move_x = move_x if move_x > -FURTHEST else -FURTHEST
        move_y = move_y if move_y < FURTHEST else FURTHEST
        move_y = move_y if move_y > -FURTHEST else -FURTHEST
        strands[record + 13] = move_x
        strands[record + 14] = move_y
        strands[record + 15] = speed_x
        strands[record + 16] = speed_y
        strand += 1


# adds each strand's tail and tip onto pixels
@micropython.viper
def draw(pixels: ptr32, strands: ptr32, wheel: ptr32, sine: ptr32, frame: ptr32):  # noqa: F821
    elapsed = frame[0]
    breathe = frame[1]
    turn = frame[2]
    strand = 0
    while strand < STRAND_COUNT:
        record = strand * STRAND_INTS
        wobble_across = (strands[record + 5] + strands[record + 7] * elapsed) & (PHASE_TURN - 1)
        wobble_down = (strands[record + 6] + strands[record + 8] * elapsed) & (PHASE_TURN - 1)
        strands[record + 5] = wobble_across
        strands[record + 6] = wobble_down

        stretch = ONE + ((BREATHE * sine[(breathe + strands[record + 4]) & (TURN - 1)]) >> 8)

        colour = wheel[(turn + strands[record + 9]) & (WHEEL_STEPS - 1)]
        red = colour & 255
        green = (colour >> 8) & 255
        blue = (colour >> 16) & 255
        brightness = strands[record + 10]

        rest_x = strands[record]
        rest_y = strands[record + 1]
        stretched_x = (rest_x * stretch) >> FIXED
        stretched_y = (rest_y * stretch) >> FIXED
        # in 256ths of a px. longer strands move further
        share = strands[record + 12]
        push_x = (strands[record + 13] * share) >> 8
        push_y = (strands[record + 14] * share) >> 8
        # fibres can't stretch, so the push along the strand goes. outward in 65536ths
        outward = (push_x * stretched_x + push_y * stretched_y) // strands[record + 19]
        push_x -= (outward * stretched_x) >> 16
        push_y -= (outward * stretched_y) >> 16
        move_x = WOBBLE * sine[wobble_across >> PHASE_TO_TURN] + push_x
        move_y = WOBBLE * sine[wobble_down >> PHASE_TO_TURN] + push_y
        tip_x = CENTRE + stretched_x + move_x
        tip_y = CENTRE + stretched_y + move_y
        strands[record + 17] = tip_x
        strands[record + 18] = tip_y
        tail_rest_x = strands[record + 2]
        tail_rest_y = strands[record + 3]
        tail_x = CENTRE + ((tail_rest_x * stretch) >> FIXED) + ((move_x * TAIL_BEND) >> 8)
        tail_y = CENTRE + ((tail_rest_y * stretch) >> FIXED) + ((move_y * TAIL_BEND) >> 8)

        # the tail is a line to the tip. it steps a px at a time along its
        # longer way and lights the two px across
        run_x = tip_x - tail_x
        run_y = tip_y - tail_y
        length_x = run_x if run_x > 0 else -run_x
        length_y = run_y if run_y > 0 else -run_y
        if length_x >= length_y:
            long_from = tail_x
            long_run = run_x
            long_length = length_x
            short_from = tail_y
            short_run = run_y
            short_length = length_y
            long_step = 1
            short_step = 128
        else:
            long_from = tail_y
            long_run = run_y
            long_length = length_y
            short_from = tail_x
            short_run = run_x
            short_length = length_x
            long_step = 128
            short_step = 1
        if long_length > 0:
            # 256ths of a px across per px along, and the way along /256 per 256th of a px
            slope = (short_length << 8) // long_length
            if (long_run ^ short_run) < 0:
                slope = -slope
            pace = (1 << 16) // long_length
            tail_brightness = (brightness * TAIL_GLOW) >> 8

            # px middles on the tail, cut to the panel
            low = long_from if long_run > 0 else long_from + long_run
            place = (low + 127) >> 8
            last_place = (low + long_length - 128) >> 8
            place = place if place > 0 else 0
            last_place = last_place if last_place < 127 else 127
            while place <= last_place:
                offset = (place << 8) + 128 - long_from
                gone = offset if long_run > 0 else -offset
                along = (gone * pace) >> 8
                glow = along * TAIL_FADE_RATE
                glow = glow if glow < 256 else 256
                glow = (glow * tail_brightness) >> 8
                across = short_from + ((offset * slope) >> 8) - 128
                beside = across >> 8
                second_share = across & 255
                side = 0
                while side < 2:
                    if uint(beside + side) < uint(128):  # noqa: F821
                        weight = (glow * (second_share if side == 1 else 256 - second_share)) >> 8
                        i = place * long_step + (beside + side) * short_step
                        under = pixels[i]
                        lit_red = (under & 255) + ((red * weight) >> 8)
                        lit_green = ((under >> 8) & 255) + ((green * weight) >> 8)
                        lit_blue = ((under >> 16) & 255) + ((blue * weight) >> 8)
                        lit_red = lit_red if lit_red < 256 else 255
                        lit_green = lit_green if lit_green < 256 else 255
                        lit_blue = lit_blue if lit_blue < 256 else 255
                        pixels[i] = OPAQUE | (lit_blue << 16) | (lit_green << 8) | lit_red
                    side += 1
                place += 1

        radius = strands[record + 11]
        # 256ths of a px squared
        reach = (radius * radius) >> 8
        # 2^24ths, so each px multiplies rather than divides
        nearness = (1 << 24) // reach
        span = (radius >> 8) + 1
        # the glow's box, cut to the panel
        first_x = (tip_x >> 8) - span
        last_x = (tip_x >> 8) + span
        pixel_y = (tip_y >> 8) - span
        last_y = (tip_y >> 8) + span
        first_x = first_x if first_x > 0 else 0
        last_x = last_x if last_x < 127 else 127
        pixel_y = pixel_y if pixel_y > 0 else 0
        last_y = last_y if last_y < 127 else 127
        while pixel_y <= last_y:
            distance_y = (pixel_y << 8) + 128 - tip_y
            pixel_x = first_x
            while pixel_x <= last_x:
                distance_x = (pixel_x << 8) + 128 - tip_x
                distance = (distance_x * distance_x + distance_y * distance_y) >> 8
                if distance < reach:
                    # 256 in the middle down to 0 at the edge
                    fall = 256 - ((distance * nearness) >> 16)
                    weight = (((fall * fall) >> 8) * brightness) >> 8
                    white = 0
                    if fall > CORE_FROM:
                        white = ((((fall - CORE_FROM) * CORE_SCALE) >> 8) * brightness) >> 8
                    i = pixel_y * 128 + pixel_x
                    under = pixels[i]
                    lit_red = (under & 255) + ((red * weight) >> 8) + white
                    lit_green = ((under >> 8) & 255) + ((green * weight) >> 8) + white
                    lit_blue = ((under >> 16) & 255) + ((blue * weight) >> 8) + white
                    lit_red = lit_red if lit_red < 256 else 255
                    lit_green = lit_green if lit_green < 256 else 255
                    lit_blue = lit_blue if lit_blue < 256 else 255
                    pixels[i] = OPAQUE | (lit_blue << 16) | (lit_green << 8) | lit_red
                pixel_x += 1
            pixel_y += 1
        strand += 1


PHYSICS[1] = round(SPRING * 256)
PHYSICS[2] = round(DAMPING * 256)
PHYSICS[3] = round(ALIGNMENT * 256)
PHYSICS[4] = round(SPACING * 256)
PHYSICS[5] = round(GUST_STRENGTH * 256)

breathe = 0.0  # turns
turn = 0.0  # turns
# each [x, y, heading x, heading y, speed, radius, age], in px and seconds
gusts = []
next_gust = 1.0  # seconds
last = time.ticks_ms()


def update():
    global last, breathe, turn, gusts, next_gust

    now = time.ticks_ms()
    elapsed = min(LONGEST_STEP, time.ticks_diff(now, last))
    last = now
    seconds = elapsed / 1000
    breathe = (breathe + seconds / BREATHE_CYCLE) % 1
    turn = (turn + TURN_SPEED * seconds) % 1

    # a gust starts off the panel and blows across it
    next_gust -= seconds
    if next_gust <= 0 and len(gusts) < MOST_GUSTS:
        towards = random.uniform(0, 2 * math.pi)
        heading = towards + random.uniform(-GUST_SWERVE, GUST_SWERVE)
        gusts.append([64 - math.cos(towards) * GUST_START, 64 - math.sin(towards) * GUST_START,
                      math.cos(heading), math.sin(heading), random.uniform(*GUST_SPEED),
                      random.uniform(*GUST_RADIUS), 0.0])
        next_gust = GUST_EVERY * random.uniform(1 - GUST_EVERY_SPREAD, 1 + GUST_EVERY_SPREAD)
    gusts = [gust for gust in gusts if gust[6] < GUST_LIFE]
    GUSTS[0] = len(gusts)
    slot = 1
    for gust in gusts:
        gust[0] += gust[2] * gust[4] * seconds
        gust[1] += gust[3] * gust[4] * seconds
        gust[6] += seconds
        GUSTS[slot] = round(gust[0] * 256)
        GUSTS[slot + 1] = round(gust[1] * 256)
        GUSTS[slot + 2] = round(gust[2] * 256)
        GUSTS[slot + 3] = round(gust[3] * 256)
        GUSTS[slot + 4] = round(gust[5] * gust[5] * 256)
        slot += GUST_INTS

    PHYSICS[0] = elapsed * 65536 // 1000
    flock(STRANDS, CLOSE, PUSHES, GUSTS, PHYSICS)

    FRAME[0] = elapsed
    FRAME[1] = int(breathe * TURN)
    FRAME[2] = int(turn * WHEEL_STEPS)

    screen.pen = TRAIL_DIM
    screen.rectangle(0, 0, 128, 128)
    screen.blur(TRAIL_BLUR, TRAIL_BLUR_STRENGTH)
    draw(memoryview(screen), STRANDS, WHEEL, SINE, FRAME)
