"""Literal v1.2 section 7.1 assertions for the Temporal queue policy (F-06, F-08).

Every expected value below is written out in this file. None is read from the
module under test or from `docs/implementation/temporal-policy.json`, so a change
to the implementation that is not matched here fails, and a change here that is
not matched by the implementation fails. [V12] values are reproduced from v1.2
section 7.1; the priority key *names* are [DERIVED].
"""

from __future__ import annotations

import dataclasses
import inspect
import unittest

from temporalio.common import Priority

from services.orchestrator.temporal import worker as deployment_module
from services.orchestrator.temporal.policies import (
    DEFERRED_QUEUES,
    FAIRNESS_PLAN_WEIGHTS,
    FOUNDATION_EXTENSION_QUEUES,
    PRIORITIES,
    TASK_QUEUES,
    V12_QUEUES,
    TaskQueueSpec,
)

# (min_workers, scale_policy, scale_to_zero_forbidden, hard_maximum_required, enabled)
V12_TABLE = {
    "continuum.control": (2, "HPA / Worker Controller", False, False, True),
    "continuum.interactive": (2, "KEDA + Worker Controller", False, False, True),
    "continuum.batch": (0, "KEDA scale-to-zero", False, False, True),
    "continuum.actions": (2, "HPA; no scale-to-zero", True, False, True),
    "continuum.sandbox": (0, "KEDA with hard maximum", False, True, True),
    "continuum.gpu": (0, "Disabled until configured", False, False, False),
}


class V12QueueTests(unittest.TestCase):
    def test_the_six_v12_queues_and_their_requirements_match_literally(self) -> None:
        actual = {
            q.name: (
                q.min_workers,
                q.scale_policy,
                q.scale_to_zero_forbidden,
                q.hard_maximum_required,
                q.enabled,
            )
            for q in V12_QUEUES
        }
        self.assertEqual(actual, V12_TABLE)

    def test_actions_cannot_scale_to_zero_and_has_two_workers(self) -> None:
        actions = {q.name: q for q in V12_QUEUES}["continuum.actions"]
        self.assertTrue(actions.scale_to_zero_forbidden)
        self.assertEqual(actions.min_workers, 2)

    def test_a_queue_that_may_not_scale_to_zero_cannot_be_given_zero_workers(self) -> None:
        with self.assertRaisesRegex(ValueError, "scale-to-zero is forbidden"):
            TaskQueueSpec("continuum.actions", 0, "HPA", True, False, True)

    def test_queue_names_stay_in_the_continuum_namespace(self) -> None:
        with self.assertRaisesRegex(ValueError, "continuum"):
            TaskQueueSpec("actions", 2, "HPA", False, False, True)

    def test_no_invented_queue_survives_the_reconciliation(self) -> None:
        for removed in (
            "continuum.standard",
            "continuum.background",
            "continuum.evaluation",
            "continuum.mutation",
        ):
            self.assertNotIn(removed, TASK_QUEUES)

    def test_the_only_queue_beyond_v12_is_the_foundation_extension(self) -> None:
        self.assertEqual(FOUNDATION_EXTENSION_QUEUES, ("continuum.foundation",))
        self.assertEqual(
            set(TASK_QUEUES) - set(V12_TABLE),
            {"continuum.foundation"},
        )


class PriorityTests(unittest.TestCase):
    def test_priority_scale_is_v12s_one_is_highest(self) -> None:
        self.assertEqual(
            dict(PRIORITIES),
            {
                "action_completion": 1,
                "approval": 1,
                "critical_recovery": 1,
                "interactive": 2,
                "standard": 3,
                "evaluation": 4,
                "memory": 4,
                "watcher": 4,
                "bulk": 5,
                "mutation": 5,
                "ingestion": 5,
            },
        )

    def test_interactive_outranks_bulk_work(self) -> None:
        # The pre-reconciliation scale (interactive 80, background 30) passed an
        # assertion of the same shape in the opposite direction.
        self.assertLess(PRIORITIES["interactive"], PRIORITIES["bulk"])

    def test_temporal_sdk_uses_v12s_direction_so_no_adapter_is_needed(self) -> None:
        """Canary: the manifest records 'no adapter' because the SDK agrees with v1.2.

        If the SDK ever documents the opposite direction, every Continuum priority
        would silently be sent inverted. This fails first.
        """

        doc = " ".join(
            (inspect.getdoc(Priority.__dataclass_fields__["priority_key"]) or "").split()
        )
        source = " ".join(inspect.getsource(Priority).split())
        self.assertIn("smaller integers correspond to higher priorities", doc + source)
        self.assertIn("defaults to 5", source)
        # An identity mapping really is a valid SDK value for every Continuum key.
        for key in PRIORITIES.values():
            self.assertEqual(Priority(priority_key=key).priority_key, key)


class FairnessTests(unittest.TestCase):
    def test_plan_weights_match_v12(self) -> None:
        self.assertEqual(
            dict(FAIRNESS_PLAN_WEIGHTS),
            {"internal_enterprise": 2.0, "team_builder": 1.5, "pro_personal": 1.0, "free": 0.5},
        )


class WorkerCoverageTests(unittest.TestCase):
    """F-08: coverage is asserted over the queues v1.2 requires, by literal name."""

    def setUp(self) -> None:
        self.deployment = deployment_module.build_worker_deployment(build_id="coverage-build")

    def test_every_enabled_v12_queue_is_covered(self) -> None:
        for name, (_, _, _, _, enabled) in V12_TABLE.items():
            if enabled:
                self.assertIn(name, self.deployment.task_queues)

    def test_gpu_is_deferred_with_a_reason_not_silently_absent(self) -> None:
        self.assertNotIn("continuum.gpu", self.deployment.task_queues)
        deferred = dict(self.deployment.deferred_queues)
        self.assertIn("Disabled until configured", deferred["continuum.gpu"])
        self.assertEqual(set(DEFERRED_QUEUES), {"continuum.gpu"})

    def test_every_required_queue_is_covered_or_explicitly_deferred(self) -> None:
        accounted = set(self.deployment.task_queues) | dict(self.deployment.deferred_queues).keys()
        self.assertEqual(accounted - {"continuum.foundation"}, set(V12_TABLE))

    def test_scaling_requirements_travel_with_the_deployment(self) -> None:
        scaling = {s.name: s for s in self.deployment.scaling}
        self.assertEqual(scaling["continuum.actions"].min_workers, 2)
        self.assertTrue(scaling["continuum.actions"].scale_to_zero_forbidden)
        self.assertEqual(scaling["continuum.control"].min_workers, 2)
        self.assertTrue(scaling["continuum.sandbox"].hard_maximum_required)

    def test_the_sandbox_hard_maximum_is_the_adr_0013_provisional_value(self) -> None:
        scaling = {s.name: s for s in self.deployment.scaling}
        self.assertEqual(scaling["continuum.sandbox"].hard_maximum, 2)
        self.assertEqual(deployment_module.unresolved_scaling_requirements(self.deployment), ())
        for name, spec in scaling.items():
            if name != "continuum.sandbox":
                self.assertIsNone(spec.hard_maximum, name)

    def test_a_required_maximum_without_a_value_is_still_reported(self) -> None:
        bare = TaskQueueSpec("continuum.sandbox", 0, "KEDA with hard maximum", False, True, True)
        deployment = dataclasses.replace(self.deployment, scaling=(bare,))
        self.assertEqual(
            deployment_module.unresolved_scaling_requirements(deployment),
            ("continuum.sandbox: hard maximum is required by v1.2 and has no value",),
        )

    def test_a_maximum_below_the_floor_cannot_be_constructed(self) -> None:
        with self.assertRaises(ValueError):
            TaskQueueSpec("continuum.actions", 2, "HPA; no scale-to-zero", True, False, True, 1)


if __name__ == "__main__":
    unittest.main()
