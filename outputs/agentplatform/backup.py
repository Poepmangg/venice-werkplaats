"""Create a consistent backup while the app is running. Contains private data."""
import argparse
import sqlite3
import tarfile
import tempfile
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument('destination', type=Path)
parser.add_argument('--data', type=Path, default=Path(os.environ.get('PLATFORM_DATA',Path(__file__).parent/'data')))
args=parser.parse_args()
args.destination.parent.mkdir(parents=True,exist_ok=True)
with tempfile.TemporaryDirectory() as temp:
    snapshot=Path(temp)/'workspace.sqlite3'
    with sqlite3.connect(args.data/'workspace.sqlite3') as source, sqlite3.connect(snapshot) as dest:
        source.backup(dest)
    fd=os.open(args.destination,os.O_WRONLY|os.O_CREAT|os.O_TRUNC,0o600)
    with os.fdopen(fd,'wb') as output, tarfile.open(fileobj=output,mode='w:gz') as archive:
        archive.add(snapshot,arcname='workspace.sqlite3')
        if (args.data/'projects').exists(): archive.add(args.data/'projects',arcname='projects')
        if (args.data/'agents').exists(): archive.add(args.data/'agents',arcname='agents')
print('Backup gemaakt; API-sleutels zijn niet opgenomen.')
