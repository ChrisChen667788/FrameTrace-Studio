"""Replay the matched-charge solver with an independent discrete-work observer.

This diagnoses the quadrature of the existing solver. It does not correct forces,
calibrate the mill, or use a balancing term to close the physical energy budget.
"""

from math import fsum, isclose, isfinite

from . import cg_refine as model
from .cg_fluid import RHO, SOUND, G
from .mill_3d import ZERO, _add, _dot


class _Liquid(model.MeteredLiquid):
    def __init__(self, case):
        super().__init__(case)
        self.pressure_work = self.projection = self.kick = self.visc_shift = 0.0

    def forces(self):
        # Integrate with the original operator, then reconstruct pressure alone.
        self.acc = super().forces()
        p = [SOUND**2 * max(0.0, r - RHO) / (r * r) for r in self.rho]
        ap = [[0.0, 0.0, 0.0] for _ in self.p]
        for i, j, d, w in self.pairs:
            f = self.mass * w * (p[i] + p[j]) / d
            for k in (0, 1, 2):
                pressure = f * (self.p[i][k] - self.p[j][k])
                ap[i][k] += pressure
                ap[j][k] -= pressure
        self.ap = ap
        return self.acc

    def advance(self):
        old_x, old_v = self.p.copy(), self.v.copy()
        super().advance()
        dt, m = self.dt, self.mass
        for x, v, a, ap, end in zip(
            old_x, old_v, self.acc, self.ap, self.p, strict=True
        ):
            dx = _add(end, x, -1)
            trial = _add(v, a, dt)
            correction = _add(dx, trial, -dt)
            # v* = v + dt a. Wall kinetic loss is already in the parent ledger.
            # Separate position clamping from pressure/storage quadrature.
            visc = _add(_add(a, ap, -1), (0.0, G, 0.0))
            self.pressure_work += m * _dot(ap, dx)
            self.projection += m * (G * correction[1] - _dot(ap, correction))
            self.kick -= 0.5 * m * dt**2 * _dot(a, a)
            self.visc_shift += m * dt**2 * _dot(visc, a)


class WorkMeter:
    """Keep substep sums and only one row per output interval."""

    def __init__(self):
        self.history = []
        self.elastic_work = self.kick = self.contact_shift = self.mid_shift = 0.0

    def make_liquid(self, case):
        if self.history:
            raise ValueError("Use a fresh observer for each replay")
        self.dt = 1 / case.dem_hz
        return _Liquid(case)

    def begin(self, grains, velocities):
        self.before = [g.v for g in grains]
        self.evaluated = velocities
        self.contacts = []

    def record(self, i, j, normal, elastic, force):
        spring = _add(ZERO, normal, elastic)
        self.contacts.append((i, j, spring, _add(force, spring, -1)))

    def end(self, grains):
        for g, v in zip(grains, self.before, strict=True):
            dv = _add(g.v, v, -1)
            self.kick -= 0.5 * g.mass * _dot(dv, dv)
        for i, j, spring, dissipative in self.contacts:
            v, v0, ve = grains[i].v, self.before[i], self.evaluated[i]
            if j is not None:
                v = _add(v, grains[j].v, -1)
                v0 = _add(v0, self.before[j], -1)
                ve = _add(ve, self.evaluated[j], -1)
            # A liner's prescribed velocity cancels from the velocity differences
            # and has zero work against its own normal spring.
            self.elastic_work += self.dt * _dot(spring, v)
            self.contact_shift += self.dt * _dot(dissipative, _add(v, ve, -1))
            mid = _add(_add(v, ve, -1), _add(v0, ve, -1))
            self.mid_shift += 0.5 * self.dt * _dot(dissipative, mid)

    def observe(self, liquid, rupture, contacts, drive, exchange):
        # Drag cancels when the signed lift is reconstructed from the measured
        # exchange. Do not add drag a second time.
        self.history.append(
            {
                "external_balance": fsum(
                    (
                        rupture,
                        contacts,
                        liquid.viscosity,
                        liquid.fluid_wall_loss,
                        -drive,
                        -exchange,
                    )
                ),
                "spring": self.elastic_work + rupture,
                "solid_kick": self.kick,
                "contact_rule": self.contact_shift,
                "contact_mid": self.mid_shift,
                "pressure": liquid.pressure_work,
                "wall_projection": liquid.projection,
                "fluid_kick": liquid.kick,
                "viscous_rule": liquid.visc_shift,
            }
        )

    def report(self, doc):
        rows = []
        start = doc["observations"][0]
        for obs, record in zip(doc["observations"], self.history, strict=True):
            residual = obs["stored_j"] - start["stored_j"] + record["external_balance"]
            parts = record.copy()
            del parts["external_balance"]
            contact = parts.pop("contact_mid")
            visc = 0.5 * parts["viscous_rule"]
            parts["spring"] += obs["spring_j"] - start["spring_j"]
            parts["pressure"] += obs["compression_j"] - start["compression_j"]
            mismatch = residual - fsum(parts.values())
            if not isfinite(mismatch) or abs(mismatch) > 1e-6:
                raise ArithmeticError(
                    f"Discrete work mismatch at t={obs['t']}: {mismatch} J"
                )
            rows.append(
                {
                    "t": obs["t"],
                    "cumulative_j": parts,
                    "original_j": residual,
                    "identity_error_j": mismatch,
                    "contact_midpoint_change_j": -contact,
                    "viscosity_midpoint_change_j": -visc,
                    "midpoint_estimate_j": residual - contact - visc,
                }
            )
        if not isclose(
            rows[-1]["original_j"],
            doc["energy"]["unattributed_j"],
            rel_tol=0,
            abs_tol=1e-7,
        ):
            raise ArithmeticError("Energy observer and source ledger disagree")
        return {
            "schema": "frametrace.cg.refine.work.1",
            "case": doc["case"],
            "case_digest": model.digest(doc),
            "max_abs_identity_error_j": max(abs(r["identity_error_j"]) for r in rows),
            "samples": rows,
            "closed": False,
            "calibrated": False,
            "signed_off": False,
        }


def replay(reference):
    """Recompute the full trajectory. Reject even valid results from a different run."""
    case = model.verify(reference)
    meter = WorkMeter()
    observed = model.study(case, meter=meter)
    if model.digest(observed) != model.digest(reference):
        raise ValueError("Replayed case differs from the supplied result")
    return meter.report(observed)
