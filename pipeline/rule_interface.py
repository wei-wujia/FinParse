"""Stable rule API; versioned source providers remain historical adapters."""
from .semantic_sources import ROLE_ORDER,roles,field_candidates,inventory,issues,apply
def source_rows(doc,kind):
 from .source_business import direct_rows
 return direct_rows(doc,kind)
def extract(doc,kind,base):
 from .source_rules import apply as implementation
 return implementation(doc,kind,base)
def check(payload,doc,kind,inventory=None,source_trace=()):
 from .business_gate import check as implementation
 return implementation(payload,doc,kind,inventory,source_trace)
def normalize(payload,doc,kind):
 from .release_source_program import apply as implementation
 return implementation(payload,doc,kind)
def replay(original,doc,kind):
 from .response_replay import replay as implementation
 return implementation(original,doc,kind)

def validate_candidate(payload,doc,kind,source_trace=()):
 """Structure, field association and coverage; check() alone is the business layer."""
 from .candidate_validation import validate
 return validate(payload,doc,kind,source_trace)
