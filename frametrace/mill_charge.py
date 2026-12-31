"""Kinematic teaching model for a wet mill, in metres and seconds.

The original bed is a closed mesh. Here a moving skin follows prescribed
streamlines, with a ballistic drop between the end of lift and the bed.
This is not a DEM or a hydrodynamics solver.
"""

import math
import random
from dataclasses import dataclass

AXIS_Z = 3.35
LINER_RADIUS = 1.954
SLURRY_RADIUS = 1.945
SLOPE = 0.252
BED = -0.749
G = 9.81


def intercept(radius, level):
    """Return the y bounds of a sloping bed clipped to a circle in yz."""
    q = 1 + SLOPE**2
    d = math.sqrt(radius**2 * q - level**2)
    return ((-SLOPE * level - d) / q, (-SLOPE * level + d) / q)


@dataclass(frozen=True)
class Path:
    radius: float
    omega: float
    level: float
    lift_end: float
    inward: float
    toe: float
    theta: float
    lift: float
    vy: float
    vz: float
    flight: float
    roll: float

    @property
    def period(self):
        return self.lift + self.flight + self.roll

    @classmethod
    def make(cls, radius, omega, level, lift_end, inward):
        if not (
            1.79 <= radius <= 1.9
            and 0.34 < omega < 0.4
            and -0.86 <= level <= -0.66
            and -0.1 <= lift_end <= 0.34
            and 0.9 <= inward <= 1.6
        ):
            raise ValueError("超出湿磨示教模型适用范围")
        toe, _ = intercept(radius, level)
        theta = math.atan2(SLOPE * toe + level, toe)
        lift = (lift_end - theta) / omega
        y, z = radius * math.cos(lift_end), radius * math.sin(lift_end)
        vy = -inward
        vz = omega * y
        # Idealised release with an assumed inward push from the lifter face.
        b = vz - SLOPE * vy
        flight = (b + math.sqrt(b * b + 2 * G * (z - level - SLOPE * y))) / G
        roll = (y + vy * flight - toe) / inward
        return cls(
            radius,
            omega,
            level,
            lift_end,
            inward,
            toe,
            theta,
            lift,
            vy,
            vz,
            flight,
            roll,
        )

    def yz(self, t):
        t %= self.period
        if t < self.lift:
            a = self.theta + t * self.omega
            return self.radius * math.cos(a), self.radius * math.sin(a)
        t -= self.lift
        y = self.radius * math.cos(self.lift_end) + self.vy * t
        if t < self.flight:
            z = self.radius * math.sin(self.lift_end) + self.vz * t - G * t * t / 2
        else:
            z = self.level + SLOPE * y
        return y, z


def charge(rpm=3.5, seed=401):
    """Separate axial lanes keep projected particle tracks from clipping one another."""
    rnd = random.Random(seed)
    x = -2.85
    lanes = []
    while x < 2.82:
        diameter = rnd.choice((0.05, 0.06, 0.06, 0.08))
        center = x + diameter / 2
        level = BED + 0.042 * math.sin(4 * center) + rnd.uniform(-0.045, 0.046)
        # Mix short rolling cascades with a few higher trajectories.
        end = (
            rnd.uniform(-0.062, 0.02)
            if rnd.random() < 0.8
            else rnd.uniform(0.06, 0.258)
        )
        path = Path.make(
            rnd.uniform(1.805, 1.881),
            math.tau * rpm / 60,
            level,
            end,
            rnd.uniform(0.91, 1.37),
        )
        pitch = diameter / 0.403
        count = math.floor(path.period / pitch)
        phase = rnd.random() * path.period
        for i in range(count):
            ore = rnd.random() < 0.34
            style = "ore" + str(rnd.randrange(4)) if ore else "media"
            lanes.append(
                (center, path, phase + i * path.period / count, diameter, style)
            )
        x += diameter + 0.008
    return lanes


def surface_level(x, y, t):
    # Travelling waves on a prescribed mean surface. Taper near the liner.
    wave = (
        0.031 * math.sin(4.9 * y + 2.4 * t + 1.3 * x)
        + 0.017 * math.cos(7 * x - 4 * t - 3.1 * y)
        + 0.009 * math.sin(13 * y + 8 * t + 11 * x)
    )
    left, right = intercept(SLURRY_RADIUS, BED - 0.023)
    edge = max(0, min(1, (y - left) * 6, (right - y) * 6))
    return BED - 0.023 + SLOPE * y + edge * wave
