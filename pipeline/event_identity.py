"""Conservative business identity, independent of display wording and prices."""
import re


def norm(value):
 return re.sub(r'\s+','',value or '').replace('（','(').replace('）',')')


def participant_names(value):
 """Ignore explicit consortium notation, never fuzzy-match legal names."""
 names=[]
 for item in re.split('[、，,；;]',norm(value)):
  item=re.sub(r'^(?:牵头方|联合方|公司子公司|公司控股子公司|由|以)+','',item)
  item=re.sub(r'(?:为牵头方的联合体|为联合方的联合体|组成的的?联合体|\(联合体\)|联合体)$','',item)
  if item:names.append(item)
 return frozenset(names)


def participant_roles(value):
 roles={}
 for item in re.split('[、，,；;]',norm(value)):
  hit=re.fullmatch(r'(牵头方|联合方)(.+(?:有限公司|有限责任公司))',item)
  if hit:roles.setdefault(hit[1],set()).add(re.sub(r'^公司(?:控股)?子公司','',hit[2]))
  hit=re.fullmatch(r'(.+(?:有限公司|有限责任公司))为(牵头方|联合方)(?:的联合体)?',item)
  if hit:roles.setdefault(hit[2],set()).add(hit[1])
 return {role:sorted(names) for role,names in roles.items()}


def project_matches(event,row):
 identifier=row.get('project_identifier')
 if identifier:
  claimed=event.get('project_identifier')
  if claimed:return norm(claimed)==norm(identifier)
  return bool(re.search(r'(?<![A-Za-z0-9_-])'+re.escape(norm(identifier))+r'(?![A-Za-z0-9_-])',norm(event.get('project_name'))))
 return not row.get('project') or norm(event.get('project_name'))==norm(row['project'])


def matches(event,row):
 subject=event.get('subject_name',event.get('winning_entity'))
 if participant_names(subject)!=participant_names(row.get('subject')):return False
 if event.get('event_type')!=row.get('event_type'):return False
 if not project_matches(event,row):return False
 source_roles=row.get('participant_roles',{})
 for role,names in participant_roles(event.get('winning_entity')).items():
  if role in source_roles and set(names)!=set(source_roles[role]):return False
 if row.get('amount') is not None and event.get('amount')!=row['amount']:return False
 return True


def source_identity(event,kind,anchor=None):
 """Exact source proof identity; equal values alone never establish a duplicate."""
 if event.get('source_semantic_key'):return ('semantic',event['source_semantic_key'])
 anchor=event.get('source_anchor') or anchor
 if anchor:return ('physical',anchor)
 owner='shareholder_name' if kind=='pledge' else 'subject_name' if kind=='equity' else 'winning_entity'
 proof=tuple(sorted((f,tuple(sorted(ev.get('block_ids',[])))) for f,ev in event.get('evidence',{}).items() if event.get(f) is not None and ev.get('block_ids')))
 if not proof:return None
 from .type_specs import fields
 values=tuple((f,event.get(f)) for f in fields(kind))
 return ('exact_cited_event',norm(event.get(owner)),values,proof)
