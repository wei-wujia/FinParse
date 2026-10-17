"""Local UI fixture; temporary users and files never enter the candidate workspace."""
import json,time
from pathlib import Path
from tests.access_sandbox import Sandbox
root=Path(__file__).resolve().parents[2]/'delivery_checks'
session=root/'v1641-browser-session.json';stop=root/'v1641-browser-stop'
if stop.exists():stop.unlink()
with Sandbox() as box:
    session.write_text(json.dumps({'url':box.url,'password':box.password,'root':str(box.root)}),encoding='utf-8')
    print('Isolated browser fixture ready',flush=True)
    try:
        while not stop.exists():time.sleep(.5)
    finally:
        session.unlink(missing_ok=True);stop.unlink(missing_ok=True)
