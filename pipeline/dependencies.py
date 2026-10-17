"""One explicit dependency declaration for inference and read-only gate caches."""
import json,hashlib
from pathlib import Path
def declaration(root=None):
 root=Path(root or Path(__file__).resolve().parents[1])
 return json.loads((root/'config/runtime-dependencies.json').read_text(encoding='utf-8'))
def hashes(root=None,domain=None):
 root=Path(root or Path(__file__).resolve().parents[1]);out={};d=declaration(root)
 names=d['source_files'] if domain is None else d.get('cache_domains',{}).get(domain,d['source_files'])
 from .verified_files import sha
 for rel in names:out[rel]=sha(root/rel)
 if domain is None:out['config/runtime-dependencies.json']=sha(root/'config/runtime-dependencies.json')
 else:
  from .common import fingerprint
  out['dependency_domain:'+domain]=fingerprint(names)
 return out
def validate(root=None):
 root=Path(root or Path(__file__).resolve().parents[1]);d=declaration(root)
 actual={p.relative_to(root).as_posix() for p in (root/'pipeline').glob('*.py')}
 assert actual<=set(d['source_files']),sorted(actual-set(d['source_files']))
 hashes(root)
 from .report_catalog import profile
 profile(root)
 graph=dependency_graph(root)
 assert not graph['compatibility_aliases'], 'Formal imports must use stable modules: '+str(graph['compatibility_aliases'])
 if d.get('reject_versioned_formal_modules'):
  assert not graph.get('reachable_version_named_implementations',[]), 'Formal modules must have stable responsibility names'
 return {'complete':True,'source_files':len(d['source_files']),'rule_interface':d['rule_interface'],'formal_entry':d['formal_entry']}

def dependency_graph(root=None, entries=('pipeline.service','app.server_release','cli','launch')):
 """Conservative local import closure, including lazy and literal dynamic imports."""
 import ast,importlib.util,re
 root=Path(root or Path(__file__).resolve().parents[1])
 modules={p.relative_to(root).with_suffix('').as_posix().replace('/','.'):p
          for folder in ('pipeline','app') for p in (root/folder).glob('*.py')}
 modules.update({p.stem:p for p in root.glob('*.py')})
 edges={}
 for name,path in modules.items():
  tree=ast.parse(path.read_text(encoding='utf-8-sig'));targets=set()
  for node in ast.walk(tree):
   if isinstance(node,ast.Import):targets.update(a.name for a in node.names)
   elif isinstance(node,ast.ImportFrom):
    package=name.rpartition('.')[0]
    base=importlib.util.resolve_name('.'*node.level+(node.module or ''),package) if node.level and package else node.module or ''
    if node.module:
     targets.add(base);targets.update(base+"."+a.name for a in node.names)
    else:targets.update(base+'.'+a.name for a in node.names)
   elif isinstance(node,ast.Call) and node.args and isinstance(node.args[0],ast.Constant) and isinstance(node.args[0].value,str):
    function=node.func.id if isinstance(node.func,ast.Name) else node.func.attr if isinstance(node.func,ast.Attribute) else ''
    if function in ('__import__','import_module'):targets.add(node.args[0].value)
  edges[name]=sorted(t for t in targets if t in modules)
 reached=set();pending=list(entries)
 while pending:
  name=pending.pop()
  if name in reached or name not in modules:continue
  reached.add(name);pending+=edges[name]
 compatibility=[n for n in reached if (ast.get_docstring(ast.parse(modules[n].read_text(encoding='utf-8-sig'))) or '').startswith('Compatibility alias;')]
 return {'entries':list(entries),'reachable_modules':sorted(reached),'edges':{n:edges[n] for n in sorted(reached)},
         'reachable_version_named_implementations':[n for n in sorted(reached) if re.search(r'_v\d+',n) and n not in compatibility],
         'compatibility_aliases':sorted(compatibility),'scope':'static/lazy/literal-dynamic import superset; no model or OCR execution'}
