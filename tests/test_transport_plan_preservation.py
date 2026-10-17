import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.common import write, fingerprint
from pipeline.model_pool import record_body_plan


class TransportPlanPreservationTests(unittest.TestCase):
    def test_identical_body_preserves_original_plan_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);body={'response_format':{'type':'json_schema'},'messages':[{'role':'user','content':'source'}]}
            plan=root/'runs/transport_plans'/(fingerprint(body)+'.json')
            write(plan,{'body':body,'time':'original timestamp','metadata':{'original':True}});before=plan.read_bytes()
            record_body_plan(plan,body,{'new':True});record_body_plan(plan,body,{'new':True})
            self.assertEqual(plan.read_bytes(),before)

    def test_corrupt_existing_plan_is_rejected_before_send(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);body={'messages':[],'response_format':{'type':'json_schema'}};plan=root/'runs/transport_plans'/(fingerprint(body)+'.json')
            write(plan,{'body':{'messages':['wrong']}})
            with self.assertRaises(ValueError):record_body_plan(plan,body,{})
