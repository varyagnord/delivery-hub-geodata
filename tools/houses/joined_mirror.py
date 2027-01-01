"""Publish only a fully verified joined tree. Transfer in independently retryable Git batches."""
from pathlib import Path
from gar_stage import git,repo,push
from joined import validate
import shutil,tempfile
origin='https://github.com/varyagnord/delivery-hub-geodata.git'
def mirror_sources():
    ref='refs/heads/evidence'
    head=git('ls-remote','--heads',origin,ref)
    if not head:raise ValueError('Missing source metadata')
    if git('ls-remote','--heads',repo,ref)==head:return
    with tempfile.TemporaryDirectory() as tmp:
        stage=Path(tmp)/'sources'
        git('clone','-q','--single-branch','--branch','evidence',origin,str(stage))
        if git('rev-parse','HEAD',cwd=stage)!=head.split()[0]:raise ValueError('Source changed')
        push(stage,'evidence')
    if git('ls-remote','--heads',repo,ref)!=head:raise ValueError('Evidence mismatch')

def mirror():
    mirror_sources()
    head=git('ls-remote','--heads',origin,'refs/heads/joined')
    if not head:raise ValueError('Waiting for signed catalogue')
    current=git('ls-remote','--heads',repo,'refs/heads/joined')
    if head==current:
        print('Signed mirror current');return
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)/'tree';stage=Path(tmp)/'stage'
        git('init','-q','-b','joined',str(root))
        args=['--no-tags']
        if current:
            git('fetch','-q','--no-tags','--depth=1',repo,'refs/heads/joined:refs/remotes/previous/joined',cwd=root)
        git('fetch','-q',*args,origin,'refs/heads/joined',cwd=root)
        git('checkout','-q','-B','joined','FETCH_HEAD',cwd=root)
        if git('rev-parse','HEAD',cwd=root)!=head.split()[0]:raise ValueError('Publication changed')
        m=validate(root)
        # GitVerse limits each upload. Populate a transfer branch in chunks without changing the installed ref.
        git('init','-q','-b','joined-transfer',str(stage))
        if git('ls-remote','--heads',repo,'refs/heads/joined-transfer'):
            git('fetch','-q','--depth=1',repo,'refs/heads/joined-transfer',cwd=stage)
            git('checkout','-q','-B','joined-transfer','FETCH_HEAD',cwd=stage)
        def upload():
            git('add','--','*.dhr',cwd=stage)
            if git('diff','--cached','--name-only',cwd=stage):
                git('-c','user.name=Delivery Hub','-c','user.email=delivery-hub@users.noreply.gitverse.ru','commit','-m','Stage verified address blocks',cwd=stage)
                push(stage,'joined-transfer')
        batch=0
        for code,(size,digest) in m['files'].items():
            if batch+size>48*1024*1024:upload();batch=0
            name=code+'.dhr';shutil.copyfile(root/name,stage/name);batch+=size
        upload()
        # Copy the local transfer ref so send-pack can negotiate against existing objects.
        git('fetch','-q','--no-tags','--depth=1',str(stage),'refs/heads/joined-transfer:refs/remotes/stage/joined-transfer',cwd=root)
        push(root,'joined')
        if git('ls-remote','--heads',repo,'refs/heads/joined')!=head:raise ValueError('Different mirrors')
        print('Joined mirror verified',head.split()[0])
if __name__=='__main__':mirror()
