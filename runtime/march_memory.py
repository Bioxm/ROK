"""Conservative active assignments; persisted records are not trusted across sessions."""
import re,json,os,tempfile
from difflib import SequenceMatcher
from pathlib import Path

class MarchMemory:
    def __init__(self,path=None):
        self.path=Path(path) if path else None
        self.records={}
        self.observer=None
        # A new session cannot establish account or lifecycle continuity from OCR alone.
        # Keep previous snapshot for diagnostics only, never use it to authorize refill.
    @staticmethod
    def key(row):
        name=re.sub(r'\W','',(row.get('identity') or '').casefold())
        units=row.get('units')
        return (name,units) if name and isinstance(units,int) and units>0 else None
    def update(self,rows,expected):
        if len(rows)!=expected: raise RuntimeError('Incomplete memory observation')
        keys=[self.key(r) for r in rows]
        if None in keys or len(set(keys))!=len(keys): raise RuntimeError('Ambiguous march memory identity')
        next_records={}; output=[]
        # Reserve exact matches before considering OCR variants.
        reserved=set(keys)&self.records.keys()
        candidates={}
        for key in keys:
            if key in reserved: continue
            matches=[k for k in self.records if k not in reserved and k[1]==key[1]
                     and min(len(k[0]),len(key[0]))>=10
                     and SequenceMatcher(None,k[0],key[0]).ratio()>=.85]
            if len(matches)==1: candidates[key]=matches[0]
        for key,oldkey in list(candidates.items()):
            if list(candidates.values()).count(oldkey)>1: del candidates[key]
        for key,row in zip(keys,rows):
            row=dict(row); old=self.records.get(candidates.get(key,key))
            if old and old['status']=='retreating' and row['status']!='retreating': old=None
            if old and row['status']=='marching to gather' and old['status']=='gathering': old=None
            if old and row.get('visual_resource') and old.get('resource') != row['visual_resource']:
                old=None
            if (old and old['status']==row['status']=='marching to gather'
                    and key in self.records and not row.get('resource') and not row.get('level')
                    and old.get('resource') and old.get('level')
                    and old.get('completion') and row.get('completion')
                    and abs(old['completion']-row['completion'])<=5):
                row.update(resource=old['resource'],level=old['level'],destination_source='same march')
            if old and not row.get('resource') and row['status'] in ('gathering','retreating'):
                for field in ('resource','level'):
                    if field in old: row[field]=old[field]
            next_records[key]=row; output.append(row)
        if self.observer: self.observer(self.records,next_records,candidates)
        self.records=next_records
        if self.path:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            fd,tmp=tempfile.mkstemp(dir=self.path.parent)
            try:
                with os.fdopen(fd,'w',encoding='utf-8') as f: json.dump(output,f,ensure_ascii=False)
                os.replace(tmp,self.path)
            finally:
                if os.path.exists(tmp): os.unlink(tmp)
        return output


class SessionMemory:
    """Application-owned memory, isolated by selected window; never restored from disk."""
    def __init__(self,path=None):
        self.path=path
        self.window=None
        self.memory=MarchMemory(path)
    def for_window(self,window):
        if self.window!=window:
            self.invalidate()
            self.window=window
        return self.memory
    def invalidate(self):
        self.memory=MarchMemory(self.path)
        self.window=None
