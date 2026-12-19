import math
import micropython
import random
import time
from array import array

from plugin_config import plugin_config

SCHEMES = {
    # oklch hues, 256 to a turn: electrode / arc / tip, then tip chroma
    "classic": (240, 215, 190, 255),
    "ice": (175, 160, 145, 255),
    "toxic": (95, 110, 135, 255),
    "ember": (45, 25, 10, 255),
}

cfg = plugin_config("plasma_ball", {
    "scheme": "classic",
})
scheme = cfg["scheme"]

# unknown names fall back so the config page ticks what's showing
if scheme not in SCHEMES:
    scheme = "classic"
ELECTRODE_HUE, ARC_HUE, TIP_HUE, TIP_CHROMA = SCHEMES[scheme]

WIDTH = screen.width
HEIGHT = screen.height
MIDDLE_X = WIDTH / 2
MIDDLE_Y = HEIGHT / 2

# places on the edge are px along it, clockwise from the top left
PERIMETER = 2 * (WIDTH + HEIGHT)
HALF_PERIMETER = PERIMETER / 2

ELECTRODE = 4  # px
ELECTRODE_GLOW = 10  # px

ARCS = 18
POINTS = 12
ARC_WIDTH = 1  # px
CHANNEL_WIDTH = 1.5  # px
CHANNEL_FROM = 2  # arcs
CHANNEL_GROW = 0.4  # px per arc past CHANNEL_FROM
CHANNEL_BRIGHTEN = 4  # levels per arc past CHANNEL_FROM

# sideways throws are fractions of an arc's length
WAVE = 0.1
BEND_POINTS = 4
FLOW = 0.5  # bends a second
MOVE_FLOW = 0.02  # extra bends per px moved
BOW = 0.12
BOW_CYCLE = (8.0, 16.0)  # seconds
LIFT = 0.1
TAPE = 16  # random bends, looped

MOVING_GLOW = 0.5  # of a finger's glow, on a moving arc's end

SWAP_EVERY = (12.0, 28.0)  # seconds
SWING_SPEED = 15  # px a second
ARCS_KEPT = 2
MERGE = 1.0  # seconds

# reaches past the corners even when breathed in
HAZE_REACH = 100  # px
HAZE_MIDDLE = 78
HAZE_ARC = 64
HAZE_RIM = 56
BREATH = 0.08
BREATH_CYCLE = 6.0  # seconds

BLUR = 1  # px
BLUR_STRENGTH = 0.35

LEVELS = 32
DEPTH_LEVELS = 24
DIMMEST = 0.65

TOUCHES = 6
TOUCH_SPEED = 12  # px a second
TOUCH_RETHINK = (3.0, 8.0)  # seconds
TOUCH_TURN = 0.3  # a second
TOUCH_SPREAD = 2000  # px squared a second
TOUCH_SOFTEN = 200  # px squared
PUSH_FASTEST = 10  # px a second
# depth is 0 on the edge up to DEEPEST toward you
DEEPEST = 0.8
DEPTH_PX = MIDDLE_X  # px a point moves inward at full depth
DEPTH_CYCLE = (12.0, 25.0)  # seconds

TOUCH_GLOW = 7  # px
TOUCH_SPOT = 2.5  # px
GLASS_GLOW = 18  # px
GLOW_FULL = 2  # arcs
GLOW_EDGE = 0.7
GLOW_FRONT = 1.2
PULSE = 0.15
PULSE_CYCLE = (3.0, 6.0)  # seconds

# caps the step after coming back from another plugin
LONGEST_STEP = 0.1  # seconds

OPEN_PATH = shape.ALIGN_CENTER | shape.PATH_OPEN
EASE = tween(0.0, 1.0, easing=tween.SINE_INOUT)

PENS = []
for level in range(LEVELS):
    light = DIMMEST + (1 - DIMMEST) * level / (LEVELS - 1)
    PENS.append(brush.gradient(brush.LINEAR, 0, 0, 1, 0, [
        (0, color.oklch(round(235 * light), 150, ELECTRODE_HUE).fit()),
        (1, color.oklch(round(200 * light), 255, ARC_HUE).fit()),
    ]))

HAZE_SHAPE = shape.circle(0, 0, HAZE_REACH)
HAZE_PEN = brush.gradient(brush.RADIAL, 0, 0, HAZE_REACH, 0, [
    (0, color.oklch(HAZE_MIDDLE, 255, ELECTRODE_HUE).fit()),
    (0.45, color.oklch(HAZE_ARC, 255, ARC_HUE).fit()),
    (1, color.oklch(HAZE_RIM, TIP_CHROMA, TIP_HUE).fit()),
])

# baked at a few sizes so a frame just copies one in
HAZE_SIZES = 6
HAZES = []
for size in range(HAZE_SIZES):
    haze = image(WIDTH, HEIGHT)
    haze.pen = color.black
    haze.clear()
    swell = 1 - BREATH + 2 * BREATH * size / (HAZE_SIZES - 1)
    HAZE_SHAPE.transform = mat3().translate(MIDDLE_X, MIDDLE_Y).scale(swell)
    haze.pen = HAZE_PEN
    haze.shape(HAZE_SHAPE)
    HAZES.append(memoryview(haze))

# flat x, y pairs, reused for every arc
ARC_POINTS = array("f", [0.0] * (2 * (POINTS + 1)))

# pinned to 0 at both ends so arcs always meet the electrode and finger
PARTS = [step / POINTS for step in range(POINTS + 1)]
PINNED = [math.sin(math.pi * part) for part in PARTS]
LIFTS = [LIFT * pinned for pinned in PINNED]

ELECTRODE_SHAPE = shape.circle(MIDDLE_X, MIDDLE_Y, ELECTRODE_GLOW)
ELECTRODE_PEN = brush.gradient(brush.RADIAL, MIDDLE_X, MIDDLE_Y, MIDDLE_X + ELECTRODE_GLOW, MIDDLE_Y, [
    (0, color.oklch(255, 0, ELECTRODE_HUE).fit()),
    (0.25, color.oklch(245, 60, ELECTRODE_HUE).fit()),
    (0.55, color.oklch(205, 255, ELECTRODE_HUE, 200).fit()),
    (1, color.oklch(120, 255, ELECTRODE_HUE, 0).fit()),
])

TOUCH_SHAPE = shape.circle(0, 0, TOUCH_GLOW)
TOUCH_PEN = brush.gradient(brush.RADIAL, 0, 0, TOUCH_GLOW, 0, [
    (0, color.oklch(250, 60, TIP_HUE).fit()),
    (TOUCH_SPOT / TOUCH_GLOW, color.oklch(210, TIP_CHROMA, TIP_HUE).fit()),
    (1, color.oklch(120, TIP_CHROMA, TIP_HUE, 0).fit()),
])

GLASS_SHAPE = shape.circle(0, 0, GLASS_GLOW)
GLASS_PEN = brush.gradient(brush.RADIAL, 0, 0, GLASS_GLOW, 0, [
    (0, color.oklch(150, TIP_CHROMA, TIP_HUE, 170).fit()),
    (1, color.oklch(HAZE_RIM, TIP_CHROMA, TIP_HUE, 0).fit()),
])


def edge_point(place):
    place %= PERIMETER
    if place < WIDTH:
        return place, 0
    place -= WIDTH
    if place < HEIGHT:
        return WIDTH, place
    place -= HEIGHT
    if place < WIDTH:
        return WIDTH - place, HEIGHT
    place -= WIDTH
    return 0, HEIGHT - place


# deeper points sit nearer the middle
def glass_point(place, depth):
    edge_x, edge_y = edge_point(place)
    reach = math.sqrt(1 - depth * depth)
    return MIDDLE_X + (edge_x - MIDDLE_X) * reach, MIDDLE_Y + (edge_y - MIDDLE_Y) * reach


# shortest way round, either direction
def edge_gap(start, end):
    return (end - start + HALF_PERIMETER) % PERIMETER - HALF_PERIMETER


class Wave:
    def __init__(self):
        self.tape = [random.uniform(-1, 1) for _ in range(TAPE)]
        self.flow = 0.0
        self.bow = random.uniform(0, 2 * math.pi)
        self.bow_speed = 2 * math.pi / random.uniform(*BOW_CYCLE)
        self.sways = [0.0] * (POINTS + 1)

    @micropython.native
    def advance(self, seconds, moved):
        streamed = math.floor(self.flow)
        self.flow += FLOW * seconds + MOVE_FLOW * moved
        # new bends load behind the electrode, out of sight
        for loaded in range(streamed + 1, math.floor(self.flow) + 1):
            self.tape[(-loaded - 3) % TAPE] = random.uniform(-1, 1)
        self.flow %= TAPE
        self.bow = (self.bow + self.bow_speed * seconds) % (2 * math.pi)

        # catmull-rom through the bends. weights repeat every BEND_POINTS
        # points, so they're worked out once each
        bowed = BOW * math.sin(self.bow)
        tape = self.tape
        for offset in range(BEND_POINTS):
            on_tape = offset / BEND_POINTS - self.flow
            first_behind = math.floor(on_tape)
            part = on_tape - first_behind
            squared = part * part
            cubed = squared * part
            before_weight = 0.5 * WAVE * (2 * squared - part - cubed)
            start_weight = 0.5 * WAVE * (2 - 5 * squared + 3 * cubed)
            end_weight = 0.5 * WAVE * (part + 4 * squared - 3 * cubed)
            after_weight = 0.5 * WAVE * (cubed - squared)

            behind = first_behind
            for step in range(offset, POINTS + 1, BEND_POINTS):
                self.sways[step] = (before_weight * tape[(behind - 1) % TAPE]
                                    + start_weight * tape[behind % TAPE]
                                    + end_weight * tape[(behind + 1) % TAPE]
                                    + after_weight * tape[(behind + 2) % TAPE]
                                    + bowed)
                behind += 1


class Touch:
    def __init__(self, place):
        self.place = place
        self.slide = 0.0
        self.slide_aim = random.uniform(-TOUCH_SPEED, TOUCH_SPEED)
        self.rethink = random.uniform(*TOUCH_RETHINK)
        self.depth_wave = random.uniform(0, 2 * math.pi)
        self.depth_speed = 2 * math.pi / random.uniform(*DEPTH_CYCLE)
        self.depth = 0.0
        self.wave = Wave()
        self.pulse = random.uniform(0, 2 * math.pi)
        self.pulse_speed = 2 * math.pi / random.uniform(*PULSE_CYCLE)
        self.glow = 0.0
        self.x = 0.0
        self.y = 0.0


class Arc:
    def __init__(self, touch):
        self.touch = touch
        self.from_place = touch.place
        self.from_depth = touch.depth
        self.hold = 1.0  # 0 to 1 through a move
        self.swing_for = 1.0
        self.swap_in = random.uniform(*SWAP_EVERY)
        self.channel = touch
        self.merge = 1.0
        self.shown_place = touch.place
        self.shown_depth = touch.depth
        self.wave = Wave()


touches = [Touch(PERIMETER * number / TOUCHES) for number in range(TOUCHES)]
arcs = [Arc(touches[number % TOUCHES]) for number in range(ARCS)]

# floats are 32-bit here, so anything that keeps counting wraps at its own period.
# a growing count loses its small steps after a few weeks and the ball freezes
breath_clock = 0.0
last = time.ticks_ms()


@micropython.native
def update():
    global last, breath_clock

    now = time.ticks_ms()
    seconds = min(LONGEST_STEP, time.ticks_diff(now, last) / 1000)
    last = now
    breath_clock = (breath_clock + seconds) % BREATH_CYCLE

    for touch in touches:
        touch.rethink -= seconds
        if touch.rethink <= 0:
            touch.slide_aim = random.uniform(-TOUCH_SPEED, TOUCH_SPEED)
            touch.rethink = random.uniform(*TOUCH_RETHINK)
        touch.slide += (touch.slide_aim - touch.slide) * min(1.0, TOUCH_TURN * seconds)

        was_depth = touch.depth
        touch.depth_wave = (touch.depth_wave + touch.depth_speed * seconds) % (2 * math.pi)
        touch.depth = DEEPEST * (0.5 - 0.5 * math.cos(touch.depth_wave))
        touch.pulse = (touch.pulse + touch.pulse_speed * seconds) % (2 * math.pi)

        # edge_gap() written out, it runs for every pair
        push = 0.0
        for other in touches:
            if other is touch:
                continue
            apart = (touch.place - other.place + HALF_PERIMETER) % PERIMETER - HALF_PERIMETER
            push += TOUCH_SPREAD * apart / (apart * apart + TOUCH_SOFTEN)
        # soft cap, so speed never jolts
        push = push / (1 + abs(push) / PUSH_FASTEST)
        touch.place = (touch.place + (touch.slide + push) * seconds) % PERIMETER

        moved = abs(touch.slide + push) * seconds + abs(touch.depth - was_depth) * DEPTH_PX
        touch.wave.advance(seconds, moved)

    holding = {}
    for arc in arcs:
        holding[arc.touch] = holding.get(arc.touch, 0) + 1

    for arc in arcs:
        arc.swap_in -= seconds
        if arc.swap_in <= 0 and arc.hold >= 1:
            arc.swap_in = random.uniform(*SWAP_EVERY)
            if holding[arc.touch] > ARCS_KEPT:
                others = [touch for touch in touches if touch is not arc.touch]
                arc_x, arc_y = glass_point(arc.shown_place, arc.shown_depth)
                gaps = []
                for touch in others:
                    touch_x, touch_y = glass_point(touch.place, touch.depth)
                    gaps.append(math.sqrt((touch_x - arc_x) ** 2 + (touch_y - arc_y) ** 2))
                distance = min(gaps)
                nearest = others[gaps.index(distance)]
                holding[arc.touch] -= 1
                holding[nearest] += 1
                arc.from_place = arc.shown_place
                arc.from_depth = arc.shown_depth
                arc.touch = nearest
                arc.hold = 0.0
                arc.swing_for = max(1.0, distance / SWING_SPEED)

        if arc.hold >= 1 and arc.merge >= 1:
            arc.shown_place = arc.touch.place
            arc.shown_depth = arc.touch.depth
            continue

        was_place = arc.shown_place
        was_depth = arc.shown_depth
        arc.hold = min(1.0, arc.hold + seconds / arc.swing_for)
        held = EASE.at(arc.hold)
        arc.shown_place = arc.from_place + edge_gap(arc.from_place, arc.touch.place) * held
        arc.shown_depth = arc.from_depth + (arc.touch.depth - arc.from_depth) * held

        # leaves the old channel before merging into the new one
        if arc.channel is arc.touch and arc.hold >= 1:
            arc.merge = min(1.0, arc.merge + seconds / MERGE)
        else:
            arc.merge -= seconds / MERGE
            if arc.merge <= 0:
                arc.merge = 0.0
                arc.channel = arc.touch

        if arc.merge < 1:
            moved = abs(edge_gap(was_place, arc.shown_place)) + abs(arc.shown_depth - was_depth) * DEPTH_PX
            arc.wave.advance(seconds, moved)

    # copying into the screen's memory is quicker than blit()
    swell = 0.5 + 0.5 * math.sin(2 * math.pi * breath_clock / BREATH_CYCLE)
    memoryview(screen)[:] = HAZES[round(swell * (HAZE_SIZES - 1))]

    merged_at = {}
    for arc in arcs:
        merged_at[arc.channel] = merged_at.get(arc.channel, 0) + EASE.at(arc.merge)

    screen.pen = GLASS_PEN
    for touch in touches:
        strength = min(1.0, merged_at.get(touch, 0) / GLOW_FULL)
        touch.glow = (strength * (GLOW_EDGE + (GLOW_FRONT - GLOW_EDGE) * touch.depth / DEEPEST)
                      * (1 + PULSE * math.sin(touch.pulse)))
        touch.x, touch.y = glass_point(touch.place, touch.depth)
        if touch.glow <= 0:
            continue
        GLASS_SHAPE.transform = mat3().translate(touch.x, touch.y).scale(touch.glow)
        screen.shape(GLASS_SHAPE)

    # fully merged arcs overlap, so each channel is drawn once
    drawn_channels = []

    # antialiased, or slow arcs shimmer and glows step a pixel at a time
    screen.antialias = image.X4
    for arc in arcs:
        merged = EASE.at(arc.merge)
        if arc.merge >= 1:
            if arc.channel in drawn_channels:
                continue
            drawn_channels.append(arc.channel)

        end_x, end_y = edge_point(arc.shown_place)
        out_x = end_x - MIDDLE_X
        out_y = end_y - MIDDLE_Y
        distance = math.sqrt(out_x * out_x + out_y * out_y)
        along_x = out_x / distance
        along_y = out_y / distance
        start_x = MIDDLE_X + along_x * ELECTRODE
        start_y = MIDDLE_Y + along_y * ELECTRODE

        reach = math.sqrt(1 - arc.shown_depth * arc.shown_depth)
        span = distance * reach - ELECTRODE
        run_x = along_x * span
        run_y = along_y * span

        sways = arc.channel.wave.sways
        if merged < 1:
            own = arc.wave.sways
            sways = [own[step] + (sways[step] - own[step]) * merged for step in range(POINTS + 1)]

        for step in range(POINTS + 1):
            sway = span * PINNED[step] * sways[step]
            x = start_x + run_x * PARTS[step] - along_y * sway
            y = start_y + run_y * PARTS[step] + along_x * sway - span * LIFTS[step]
            ARC_POINTS[2 * step] = x
            ARC_POINTS[2 * step + 1] = y

        extra = max(0.0, merged_at[arc.channel] - CHANNEL_FROM) * merged
        level = min(LEVELS - 1, round(arc.shown_depth / DEEPEST * (DEPTH_LEVELS - 1) + CHANNEL_BRIGHTEN * extra))
        width = ARC_WIDTH + (CHANNEL_WIDTH - ARC_WIDTH) * merged + CHANNEL_GROW * extra

        pen = PENS[level]
        pen.geometry(start_x, start_y, x, y)
        screen.pen = pen
        screen.shape(shape.custom(ARC_POINTS).stroke(width, OPEN_PATH))

        # grows as it leaves a finger, shrinks into the next one's glow
        if merged < 1:
            screen.pen = TOUCH_PEN
            size = (MOVING_GLOW * (1 - merged)
                    * (GLOW_EDGE + (GLOW_FRONT - GLOW_EDGE) * arc.shown_depth / DEEPEST))
            TOUCH_SHAPE.transform = mat3().translate(x, y).scale(size)
            screen.shape(TOUCH_SHAPE)

    screen.pen = TOUCH_PEN
    for touch in touches:
        if touch.glow <= 0:
            continue
        TOUCH_SHAPE.transform = mat3().translate(touch.x, touch.y).scale(touch.glow)
        screen.shape(TOUCH_SHAPE)

    screen.antialias = image.OFF

    # electrode after the blur so it stays crisp
    screen.blur(BLUR, BLUR_STRENGTH)
    screen.pen = ELECTRODE_PEN
    screen.shape(ELECTRODE_SHAPE)
