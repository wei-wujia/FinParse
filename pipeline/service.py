"""Stable production API. CLI, jobs and HTTP share this entry."""
def run(*args,**kwargs):
 from .release_runner import run as implementation
 return implementation(*args,**kwargs)
def live_status():
 from .release_runner import live_status as implementation
 return implementation()
def live_preflight(aid):
 from .release_runner import live_preflight as implementation
 return implementation(aid)

def replay_candidate(source_run_id, progress=lambda _: None):
 from .program_replay import replay
 return replay(source_run_id, progress)

def repair_result(action,user,payload):
 from . import result_repairs
 return {'auto':result_repairs.automatic,'check':result_repairs.check,'commit':result_repairs.commit}[action](user,payload)
