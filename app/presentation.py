"""Read-only file availability, separate from recorded workflow status."""
from pathlib import Path
import os,stat
from pipeline.common import ROOT,read

def artifacts(run_id,root=None):
    root=Path(root or ROOT)
    # Win32 strips trailing dots/spaces; reject aliases such as '.. ' before I/O.
    if not isinstance(run_id,str) or not run_id or run_id.endswith((' ','.')) or any(ord(c)<32 or c in '/\\:<>"|?*' for c in run_id) or run_id in ('.','..'):
        return None
    try:
        folder=root/'runs'/run_id
        names={'parsed':'parsed.json','result':'result.json','export_json':'export.json','excel':'result.xlsx'}
        try:info=folder.lstat()
        except FileNotFoundError:return dict.fromkeys(names,False)
        if stat.S_ISLNK(info.st_mode) or getattr(info,'st_file_attributes',0)&getattr(stat,'FILE_ATTRIBUTE_REPARSE_POINT',1024):return None
        found={}
        with os.scandir(folder) as entries:
            for entry in entries:
                if entry.name not in names.values():continue
                if entry.is_symlink():return None
                found[entry.name]=entry.is_file(follow_symlinks=False)
        return {key:found.get(name,False) for key,name in names.items()}
    except (OSError,ValueError):return None

def present_run(run,root=None):return dict(run,artifacts=artifacts(run.get('run_id'),root))

def present_job(job,root=None):
    from pipeline.task_origin import classify
    root=Path(root or ROOT)
    return dict(job,task_classification=classify(job,root),items=[dict(item,artifacts=artifacts(item.get('run_id'),root)) for item in job.get('items',[])])

def present_release(summary,root=None):
    root=Path(root or ROOT).resolve();groups={}
    for key,group in summary.get('groups',{}).items():
        stamp=None
        try:
            source=(root/group.get('source','')).resolve()
            if source.is_relative_to(root/'reports') and source.suffix=='.json':
                data=read(source);stamp=data.get('time') or data.get('generated_at') or data.get('finished_at') or data.get('updated_at') or data.get('started_at')
        except (OSError,ValueError,TypeError):pass
        groups[key]=dict(group,recorded_at=stamp)
    return dict(summary,groups=groups)
