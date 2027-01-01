"""Topology and spacing diagnostics from DEM events and SPH point identities."""

from itertools import groupby
from math import fsum, isclose, pi

from .cg_field import require
from .mill_3d import STIFFNESS


def groups(nodes, edges):
    graph = {n: set() for n in nodes}
    for a, b in edges:
        require(a in graph and b in graph and a != b, "Unknown edge or self contact")
        graph[a].add(b)
        graph[b].add(a)
    remaining = set(graph)
    out = []
    while remaining:
        todo = [min(remaining)]
        block = []
        while todo:
            k = todo.pop()
            if k in remaining:
                remaining.remove(k)
                block.append(k)
                todo.extend(graph[k])
        out.append(sorted(block))
    return out


def persistence(series, rate):
    """Contact episodes refer to numerical samples, not measured ore adhesion."""
    live = {}
    episodes = []
    largest = 0
    for k, r in enumerate(series, 1):
        pairs = {tuple(p) for p in r["pairs"]}
        for p in list(live):
            if p not in pairs:
                del live[p]
        for p in sorted(pairs):
            if p not in live:
                live[p] = {"pair": list(p), "first_step": k}
                episodes.append(live[p])
            live[p]["last_step"] = k
        clusters = groups({v for pair in pairs for v in pair}, pairs)
        largest = max([largest] + [len(c) for c in clusters])
    spans = [(r["last_step"] - r["first_step"] + 1) / rate for r in episodes]
    return {
        "episodes": episodes,
        "max_component": largest,
        "sampled_pair_s": fsum(spans),
        "longest_sampled_s": max(spans, default=0.0),
    }


def sizing(grains, groups):
    """Equivalent sphere of summed solid volume, mass-weighted lower median."""
    sizes = []
    for block in groups:
        mass = fsum(grains[i].mass for i in block)
        volume = fsum(grains[i].mass / grains[i].rho for i in block)
        sizes.append(((6 * volume / pi) ** (1 / 3), mass))
    total = fsum(m for _, m in sizes)
    require(total > 0, "No ore volume")
    accum = 0
    for d, m in sorted(sizes):
        accum += m
        if 2 * accum >= total - 1e-12 * total:
            return {
                "equivalent_d50_m": d,
                "ore_kg": total,
                "largest_mass_fraction": max(m for _, m in sizes) / total,
                "singletons": sum(len(b) == 1 for b in groups),
            }


def fracture(grains, bonds, events, case, start, count):
    ore = [i for i, g in enumerate(grains) if g.cluster >= 0]
    live = dict(bonds)
    initial = groups(ore, live)
    previous = initial
    times = []
    first = start * case.dem_hz // 24
    end = (start + count) * case.dem_hz // 24
    last = first - 1
    for t, rows in groupby(events, key=lambda e: e["t"]):
        tick = round(t * case.dem_hz)
        require(last < tick < end and tick / case.dem_hz == t, "Event clock drift")
        last = tick
        released = threshold = 0.0
        edges = []
        for e in rows:
            pair = tuple(e["pair"])
            require(pair in live, "Stale, invented or repeated bond")
            rest = live.pop(pair)
            strain = e["elongation"]
            energy = 0.5 * STIFFNESS * (rest * strain) ** 2
            require(
                case.strain < strain < 1
                and isclose(energy, e["released_j"], rel_tol=1e-9),
                "Inconsistent break energy",
            )
            threshold += 0.5 * STIFFNESS * (rest * case.strain) ** 2
            released += energy
            edges.append(list(pair))
        now = groups(ore, live)
        times.append(
            {
                "tick": tick,
                "edges": edges,
                "split_gain": len(now) - len(previous),
                "energy_j": released,
                "overrun_j": released - threshold,
            }
        )
        previous = now
    return {
        "initial": initial,
        "final": previous,
        "pulses": times,
        "split_count": len(previous) - len(initial),
        "released_j": fsum(t["energy_j"] for t in times),
        "overrun_j": fsum(t["overrun_j"] for t in times),
        "first_split_tick": next((t["tick"] for t in times if t["split_gain"]), None),
        **sizing(grains, previous),
    }


def topology_delta(a, b):
    def pairs(doc):
        return {(i, j) for block in doc["final"] for i in block for j in block if i < j}

    require(a["initial"] == b["initial"], "Different feed")
    x, y = pairs(a), pairs(b)
    return {
        "separated": [list(k) for k in sorted(x - y)],
        "rejoined_relative_to_reference": [list(k) for k in sorted(y - x)],
    }
