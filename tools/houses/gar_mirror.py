"""Publish the complete, signed branch to the secondary origin without touching OSM releases."""
from pathlib import Path
import tempfile
from gar_stage import git,repo,push
from gar_combine import verify
url='https://github.com/varyagnord/delivery-hub-geodata.git'
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)/'gar'
    upstream=git('ls-remote','--heads',url,'refs/heads/gar')
    if not upstream:raise RuntimeError('No signed catalogue yet')
    current=git('ls-remote','--heads',repo,'refs/heads/gar')
    if current==upstream:
        print('Signed GAR mirror current')
    else:
        git('init','-q','-b','gar',str(root))
        # Fetch the signed branch only. A non-fast-forward push fails closed.
        git('fetch','-q','--no-tags',url,'refs/heads/gar',cwd=root)
        git('checkout','-q','-B','gar','FETCH_HEAD',cwd=root)
        verify(root)
        # Populate the local object graph with the advertised GitVerse heads.
        # The server already has 89 identical blobs from its staging jobs. This
        # keeps send-pack below the HTTP request limit without partial releases.
        git('fetch','-q','--no-tags','--depth=1',repo,
            '+refs/heads/gar-part-*:refs/remotes/stage/gar-part-*',cwd=root)
        push(root,'gar')
