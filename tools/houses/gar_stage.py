"""GitVerse runner. A failed shard never changes the signed catalogue."""
import os,shutil,subprocess,sys,json
from pathlib import Path
from gar_fetch import latest,fetch,inflate
import history
from gar_pack import build
from gar_shards import GROUPS
repo='https://gitverse.ru/varyagnord/delivery-hub-geodata.git'
def git(*args,cwd=None,env=None):
    return subprocess.check_output(['git',*args],cwd=cwd,env=env,text=True).strip()
def push(root,branch):
    auth=root.parent.resolve()/'askpass'
    auth.write_text('#!/bin/sh\ncase "$1" in *Username*) echo varyagnord;; *Password*) printf "%s\\n" "$DH_MIRROR_TOKEN";; *) exit 1;; esac\n')
    auth.chmod(0o700)
    try:
        git('-c','credential.helper=','push',repo,'HEAD:refs/heads/'+branch,cwd=root,
            env=dict(os.environ,GIT_ASKPASS=str(auth),GIT_TERMINAL_PROMPT='0'))
    finally:auth.unlink()
def stage(i,work,step):
    codes=GROUPS[i];branch='gar-part-'+str(i)
    dest=work/'publish';out=work/'out';raw=work/'raw'
    if step=='build':
        dest.mkdir(exist_ok=True,parents=True)
        git('init','-q','-b',branch,cwd=dest)
        if git('ls-remote','--heads',repo,'refs/heads/'+branch):
            git('fetch','-q','--depth=1',repo,'refs/heads/'+branch,cwd=dest)
            git('checkout','-q','-B',branch,'FETCH_HEAD',cwd=dest)
        date=latest().split('/')[-2].replace('.','-')
        if all((dest/(c+'.ids')).is_file() and (dest/(c+'.json')).exists() and json.loads((dest/(c+'.json')).read_bytes())['date']==date for c in codes):
            if all((dest/(c+'.history')).is_file() for c in codes):
                print('Current',date);return
            fetch(raw,codes,3,['ADDR_OBJ'])
            if (raw/'gar-date').read_text()!=date:raise ValueError('Snapshot changed')
            for c in codes:
                xml=raw/(c+'.xml')
                with xml.open('wb') as f:inflate(raw/(c+'-ADDR_OBJ.deflate'),f)
                history.extract(xml,dest/(c+'.history'))
            git('add','--','*.history',cwd=dest)
            git('-c','user.name=Delivery Hub','-c','user.email=delivery-hub@users.noreply.gitverse.ru','commit','-m','ГАР · история '+date,cwd=dest)
            (work/'ready').touch()
            return
        fetch(raw,codes,4)
        build(raw,out,codes)
        for c in codes:
            for ext in ('.dhr','.cities','.json','.ids','.history'):
                shutil.copyfile(out/(c+ext),dest/(c+ext))
        git('add','--','*.dhr','*.cities','*.json','*.ids','*.history',cwd=dest)
        git('-c','user.name=Delivery Hub','-c','user.email=delivery-hub@users.noreply.gitverse.ru','commit','-m','ГАР '+date,cwd=dest)
        (work/'ready').touch()
    elif step=='publish' and (work/'ready').exists():
        push(dest,branch)
if __name__=='__main__':stage(int(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
