from threading import Event, Thread
import unittest
from unittest.mock import Mock
from core.services import CoreServices
from core.integrity import Limits, Blocked
from core.module_registry import ModuleContext
from core.cooperative import CooperativeScheduler, Complete
from core.rehearsal import rehearse, prepare
from core.workflow import Workflow, WorkflowStep


class FoundationChecks(unittest.TestCase):
    def setUp(self):
        self.core = CoreServices()
        self.owner = self.core.input
        self.aie = self.core.integrity
        self.now = 0
        self.aie.clock = lambda: self.now
        self.workflow = Workflow((WorkflowStep('gathering', task_id='task'),))
        self.addCleanup(lambda: self.aie.stop(self.aie.current))

    def begin(self, **values):
        return self.aie.begin(Limits(**values), ['task'])

    def test_limit_validation(self):
        for value in (False, 0, -1, 1.5, 100000):
            with self.assertRaises(ValueError):
                Limits(actions=value)

    def test_running_conflict(self):
        token = self.begin()
        with self.assertRaises(Blocked):
            self.begin()
        with self.owner.claim():
            with self.owner.try_claim() as acquired:
                self.assertFalse(acquired)
            self.aie.check(token,'task','turn')
        self.assertFalse(self.owner.held_here())

    def test_cross_thread(self):
        token = self.begin()
        result = []
        def wrong():
            try:
                self.aie.check(token,'task','turn')
            except Blocked:
                result.append(True)
        with self.owner.claim():
            t = Thread(target=wrong)
            t.start()
            t.join()
        self.assertEqual(result,[True])
        self.assertTrue(token.is_set())

    def test_old_callback(self):
        first = self.begin()
        self.aie.stop(first)
        second = self.begin()
        self.aie.stop(first)
        with self.assertRaises(Blocked):
            self.aie.check(first,'task','turn')
        self.assertFalse(second.is_set())

    def test_no_live_request(self):
        token = self.begin()
        with self.owner.claim(), self.assertRaises(Blocked):
            self.aie.check(token,'task','click')
        self.assertTrue(token.is_set())


    def test_rate_window(self):
        token = self.begin(per_minute=1)
        with self.owner.claim():
            self.aie.check(token,'task','simulate_march')
            self.now = 60
            self.aie.check(token,'task','simulate_march')
            with self.assertRaises(Blocked):
                self.aie.check(token,'task','simulate_march')
        self.assertEqual((self.aie.accepted,self.aie.rejected),(2,1))

    def test_deadline(self):
        token = self.begin(seconds=10)
        self.now = 10
        with self.owner.claim(), self.assertRaises(Blocked):
            self.aie.check(token,'task','turn')
        self.assertTrue(token.is_set())

    def test_cooperative(self):
        token = self.begin()
        module = Mock(module_id='task')
        module.step.return_value = Complete('ok')
        ctx = ModuleContext(token,Mock(),Mock(),self.core)
        scheduler = CooperativeScheduler(self.owner)
        self.assertEqual(scheduler.run([module],ctx),{'task':'ok'})
        module.module_id = 'unregistered'
        with self.assertRaises(Blocked):
            scheduler.run([module],ctx)
        module.step.assert_called_once()

    def test_repeat_budget(self):
        plan = Workflow(self.workflow.steps, repeat=2)
        reg = prepare(plan,[('Food',7)],5)
        token = self.begin(actions=1)
        with self.assertRaises(Blocked):
            rehearse(self.core,plan,reg,token,Mock(),Mock())
        self.assertEqual(self.aie.accepted,1)
        self.assertFalse(self.owner._lock.locked())

    def test_cancel_during_workflow(self):
        reg = prepare(self.workflow,[('Food',7),('Gold',6)],5)
        token = self.begin()
        result = rehearse(self.core,self.workflow,reg,token,lambda msg:self.aie.stop(token),Mock())
        self.assertEqual(result,'Cancelled')
        self.assertEqual(self.aie.accepted,1)

    def test_allocation(self):
        for queue in ([], [('Food',7)]*6, [('unknown',6)]):
            with self.assertRaises(ValueError):
                prepare(self.workflow,queue,5)



    def test_registry_requires_active_session(self):
        reg = prepare(self.workflow,[('Food',7)],5)
        ctx = ModuleContext(Event(),Mock(),Mock(),self.core)
        with self.owner.claim(), self.assertRaises(Blocked):
            reg.execute_turn('task',ctx)

