"""Experimental persistent-contact support. No use by the production solver."""

from math import hypot, ulp

from . import cg_refine as model
from .mill_3d import ZERO, _add, _dot

SCHEMA = "frametrace.cg.refine.support.1"


def support(pos, v, a, spacing):
    """Acceleration supplied by a frictionless stationary unilateral support.

    Constrain only a point already at the wall with nonseparating velocity.
    Do not cancel inward acceleration, nor the kinetic impulse of an arrival.
    Use a few floating-point spacings, not a shell of fitted thickness.
    """
    x, y, z = pos
    radius = hypot(x, y)
    rim = 1 - 0.5 * spacing
    cap = 0.5 - 0.5 * spacing
    reply = ZERO
    if radius >= rim - 8 * ulp(rim):
        n = (x / radius, y / radius, 0.0)
        tol = 8 * ulp(max(1.0, abs(v[0]), abs(v[1])))
        if _dot(n, v) >= -tol:
            reply = _add(reply, n, -max(0.0, _dot(n, a)))
    if abs(z) >= cap - 8 * ulp(cap) and z * v[2] >= 0 and z * a[2] > 0:
        reply = (reply[0], reply[1], -a[2])
    return reply


class SupportedLiquid(model.MeteredLiquid):
    def __init__(self, case):
        super().__init__(case)
        self.count = 0
        self.support_ns = 0.0

    def forces(self):
        accelerations = super().forces()
        for i, a in enumerate(accelerations):
            reaction = support(self.p[i], self.v[i], a, self.dx)
            if reaction != ZERO:
                self.count += 1
                self.support_ns += self.mass * self.dt * hypot(*reaction)
                self.wall = _add(self.wall, reaction, self.mass * self.dt)
                accelerations[i] = _add(a, reaction)
        return accelerations


def experiment(reference):
    """Isolate one operator change and keep its output separate from film cases."""
    case = model.verify(reference)
    liquid = SupportedLiquid(case)
    trial = model._integrate(case, liquid)
    model.verify(trial)
    delta = model.deltas(reference, trial)
    # A support trial must never pass the normal film-cache verifier.
    trial["schema"] = SCHEMA
    return {
        "reference_digest": model.digest(reference),
        "reference_energy": reference["energy"],
        "support_substeps": liquid.count,
        "absolute_reaction_ns": liquid.support_ns,
        "trial": trial,
        "delta": delta,
        "signed_off": False,
        "calibrated": False,
        "convergence_proven": False,
    }


def compare(references, experiments, axis):
    """Rebuild both contrasts, with a pinned reference for every support run.

    This checks the persisted comparisons. Use the CLI's verify command to
    independently rerun the support integrator for a particular saved trial.
    """
    old = model.compare_series(references, axis)
    candidates = []
    records = []
    for source, run in zip(references, experiments, strict=True):
        trial = run["trial"]
        if (
            trial["schema"] != SCHEMA
            or trial["case"] != source["case"]
            or run["reference_digest"] != model.digest(source)
            or run["reference_energy"] != source["energy"]
            or run["signed_off"] is not False
            or run["calibrated"] is not False
            or run["convergence_proven"] is not False
        ):
            raise ValueError("Different baseline, trial or scope")
        # The ordinary validator is used only on an in-memory copy after
        # checking the solver-specific marker and control settings.
        checked = {**trial, "schema": model.SCHEMA}
        model.verify(checked)
        control_delta = model.deltas(source, trial)
        if model.digest(control_delta) != model.digest(run["delta"]):
            raise ValueError("Stored experimental delta differs")
        before = source["energy"]["unattributed_j"]
        after = trial["energy"]["unattributed_j"]
        records.append(
            {
                "level": trial["case"][axis],
                "before_j": before,
                "after_j": after,
                "abs_reduction_pct": 100 * (1 - abs(after / before))
                if before
                else None,
                "impulse_error_ns": trial["impulse_error_ns"],
                "xyz_rms_mm": control_delta["xyz_rms_mm"],
                "surface_rms_mm": control_delta["surface_rms_mm"],
                "different_pairs": control_delta["different_pairs"],
            }
        )
        candidates.append(checked)
    new = model.compare_series(candidates, axis)
    new["input_signatures"] = [model.digest(run["trial"]) for run in experiments]
    return {
        "schema": "frametrace.cg.refine.support-series.1",
        "source": old,
        "experiment": new,
        "paired": records,
        "signed_off": False,
        "calibrated": False,
        "convergence_proven": False,
    }


def _supported_loss(pos, velocity, proposed, trial, spacing, mass):
    """Amount of the normal kinetic decrement ascribed to continued support.

    The full velocity impulse still acts. Only its loss *classification* changes.
    Use the old wall for eligibility and the projection normal for kinetic work.
    """
    # The support operator is homogeneous in acceleration. Supply dt*a here
    # to obtain the corrective normal velocity without a second integration.
    reaction = support(pos, velocity, _add(trial, velocity, -1), spacing)
    if reaction == ZERO:
        return 0.0

    def component(n):
        speed = max(0.0, _dot(trial, n))
        supported = min(speed, max(0.0, -_dot(reaction, n)))
        return 0.5 * mass * supported * (2 * speed - supported)

    x, y, z = proposed
    r = hypot(x, y)
    loss = 0.0
    if r > 1 - 0.5 * spacing:
        loss += component((x / r, y / r, 0.0))
    if abs(z) > 0.5 - 0.5 * spacing:
        loss += component((0.0, 0.0, 1.0 if z > 0 else -1.0))
    return loss


class _SplitLedger(model.MeteredLiquid):
    def __init__(self, case):
        super().__init__(case)
        self.support_j = 0.0
        self.count = 0

    def advance(self):
        self.index = 0
        super().advance()
        if self.index != len(self.p):
            raise ArithmeticError("Projection order changed")

    def bound(self, pos, v):
        # Liquid.advance projects in particle order, before assigning p[i], v[i].
        i = self.index
        self.index += 1
        point, end = super().bound(pos, v)
        if v != end:
            amount = _supported_loss(self.p[i], self.v[i], pos, v, self.dx, self.mass)
            actual = 0.5 * self.mass * (_dot(v, v) - _dot(end, end))
            if amount > actual + 1e-10:
                raise ArithmeticError("Support exceeds recorded normal kinetic loss")
            if amount > 0:
                self.count += 1
                self.support_j += amount
        return point, end


def split_ledger(reference):
    """Keep every state, event, and original ledger entry bit-for-bit intact."""
    case = model.verify(reference)
    liquid = _SplitLedger(case)
    replayed = model._integrate(case, liquid)
    if model.digest(replayed) != model.digest(reference):
        raise ValueError("Source and independent support replay differ")
    energy = reference["energy"]
    wall = energy["losses_j"]["fluid_wall"]
    return {
        "schema": "frametrace.cg.refine.wall-split.1",
        "case": reference["case"],
        "reference_digest": model.digest(reference),
        "replay_digest": model.digest(replayed),
        "observed_wall_loss_j": wall,
        "support_projection_estimate_j": liquid.support_j,
        "remaining_impact_estimate_j": wall - liquid.support_j,
        "affected_particle_steps": liquid.count,
        "original_residual_j": energy["unattributed_j"],
        "adjusted_estimate_j": energy["unattributed_j"] - liquid.support_j,
        "closed": False,
        "signed_off": False,
        "calibrated": False,
    }
