import unittest
from pipeline import common,equity_sources,model_protocol,model_pool
from pipeline.dependencies import dependency_graph

class ExplicitEntryTests(unittest.TestCase):
    def test_compatibility_installers_do_not_replace_formal_functions(self):
        from pipeline.release_setup import install
        import source_relations,business_relations,transport_schema
        before=(common.load_document,equity_sources.candidates,equity_sources.literal_identity,model_protocol.repair,model_pool.CapabilityClient)
        for _ in range(2):
            install();source_relations.install();business_relations.install_business();transport_schema.install()
        self.assertEqual(before,(common.load_document,equity_sources.candidates,equity_sources.literal_identity,model_protocol.repair,model_pool.CapabilityClient))
    def test_actual_from_import_edges_are_resolved(self):
        graph=dependency_graph()
        self.assertIn('pipeline.jobs',graph['edges']['app.server_release'])
        self.assertEqual([],graph['compatibility_aliases']);self.assertEqual([],graph['reachable_version_named_implementations'])
    def test_complete_anchor_contract_rejects_missing_and_duplicate_events(self):
        import jsonschema
        from pipeline.model_guidance import constrain_wire
        doc={'model_location_registry':[{'anchor':'row-a','fields':{}},{'anchor':'row-b','fields':{}}]}
        wire={'type':'object','properties':{'events':{'type':'array','items':{'type':'object','properties':{'transaction_anchor':{'type':'string'}}}}}}
        checked=constrain_wire(wire,doc,'bid',{'A':'row-a','B':'row-b'})
        validate=jsonschema.Draft202012Validator(checked).validate
        validate({'events':[{'transaction_anchor':'A'},{'transaction_anchor':'B'}]})
        for events in ([{'transaction_anchor':'A'}],[{'transaction_anchor':'A'},{'transaction_anchor':'A'}],[]):
            with self.assertRaises(jsonschema.ValidationError):validate({'events':events})
