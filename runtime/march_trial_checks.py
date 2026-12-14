from dataclasses import replace
from unittest import TestCase
from unittest.mock import Mock
from core.workflow import Workflow, WorkflowStep
from core.services import CoreServices
from core.integrity import Limits, Blocked
from core.module_registry import ModuleContext
from core.rehearsal import prepare, rehearse
from core.march_trial import MarchTrial
from integrity import classify

FOOD = ('Food',7)


class MarchTrialChecks(TestCase):
    def setUp(self):
        self.core = CoreServices()
        self.gate = self.core.integrity
        self.plan = Workflow((WorkflowStep('gathering',task_id='one',allocation=(FOOD,FOOD)),))
        self.addCleanup(lambda:self.gate.stop(self.gate.current))
        self.record = Mock()

    def execute(self, scenario='Normal', capacity=5):
        self.registry = prepare(self.plan,[],capacity,scenario)
        self.token = self.gate.begin(Limits(),self.registry.ids())
        return rehearse(self.core,self.plan,self.registry,self.token,Mock(),self.record)

    def test_intentional_repeat(self):
        self.plan = replace(self.plan,repeat=2)
        self.execute()
        self.assertEqual(self.registry.trial.confirmed,4)
        self.assertEqual(len(self.registry.trial.rows),2)

    def test_duplicate(self):
        with self.assertRaisesRegex(Blocked,'Duplicate'):
            self.execute('Duplicate request')
        self.assertEqual((self.gate.accepted,self.gate.rejected),(1,1))

    def test_verification_review(self):
        with self.assertRaises(Blocked):
            self.execute('Verification request')
        self.assertTrue(self.token.is_set())
        with self.assertRaisesRegex(Blocked,'Manual review'):
            self.gate.begin(Limits(),['one'])
        self.gate.acknowledge()
        self.assertIsNone(self.gate.current)
        self.execute()
        self.assertEqual(self.registry.trial.confirmed,2)

    def test_stale(self):
        with self.assertRaisesRegex(Blocked,'Stale'):
            self.execute('Stale roster')
        self.assertEqual(self.gate.accepted,0)

    def test_uncertain(self):
        with self.assertRaisesRegex(Blocked,'Unconfirmed'):
            self.execute('Unconfirmed march')
        trial=self.registry.trial
        self.assertEqual((len(trial.pending),trial.confirmed),(1,0))
        self.assertFalse(trial.roster.snapshot().verified)
        self.assertEqual(trial.roster.snapshot().reserved,0)

    def test_wrong_resource(self):
        with self.assertRaisesRegex(Blocked,'Resource mismatch'):
            self.execute('Resource mismatch')
        self.assertEqual(self.gate.accepted,0)

    def test_shared_slots(self):
        self.plan=Workflow((self.plan.steps[0],self.plan.steps[0].duplicate()))
        with self.assertRaisesRegex(Blocked,'capacity'):
            self.execute(capacity=3)
        self.assertEqual(self.registry.trial.confirmed,3)

    def test_disconnect(self):
        with self.assertRaisesRegex(Blocked,'Connection lost'):
            self.execute('Connection lost')
        self.assertEqual(classify('Connection lost. Reconnect?'),'Connection lost')
        self.assertEqual(classify('Network error - please verify'),'Manual review required')
        self.assertEqual(self.gate.accepted,0)

    def test_unknown(self):
        with self.assertRaisesRegex(Blocked,'Unknown screen'):
            self.execute('Unknown screen')
        self.assertTrue(self.token.is_set())

    def test_changed_identity(self):
        trial=MarchTrial(3,{'one':(FOOD,FOOD)})
        trial.begin_pass(1)
        ctx=ModuleContext(self.gate.begin(Limits(),['one']),Mock(),self.record,self.core)
        with self.core.input.claim():
            trial.submit(ctx,'one',0,FOOD,trial.sample())
            obs=trial.sample()
            obs.rows[0]['identity']='changed'
            with self.assertRaisesRegex(Blocked,'identity'):
                trial.submit(ctx,'one',1,FOOD,obs)
        self.assertEqual(trial.confirmed,1)

    def test_cancel_before_first_pass(self):
        reg = prepare(self.plan,[],5)
        token = self.gate.begin(Limits(),reg.ids())
        self.gate.stop(token)
        self.assertEqual(rehearse(self.core,self.plan,reg,token,Mock(),self.record),'Cancelled')
        self.assertEqual((reg.trial.number,len(reg.trial.rows),len(reg.trial.pending)),(0,0,0))
