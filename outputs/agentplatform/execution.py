"""Short-lived Docker computers. No provider secrets or host socket in children."""
import io
import json
import os
import selectors
import shutil
import subprocess
import tarfile
import time
import uuid
from pathlib import Path

IMAGES={'python':'python:3.12-slim','javascript':'node:22-alpine'}

class Computer:
    def __init__(self, enabled=None):
        self.enabled=(os.environ.get('PLATFORM_EXECUTION_ENABLED')=='1') if enabled is None else enabled
    def availability(self):
        if not self.enabled:return {'enabled':False,'languages':[],'reason':'Uitvoeringsomgeving nog niet ingeschakeld'}
        if not shutil.which('docker'):return {'enabled':False,'languages':[],'reason':'Docker ontbreekt op deze server'}
        available=[]
        for language,image in IMAGES.items():
            try:
                r=subprocess.run(['docker','image','inspect',image],capture_output=True,timeout=3)
                if r.returncode==0:available.append(language)
            except (OSError,subprocess.TimeoutExpired):pass
        return {'enabled':bool(available),'languages':available,'reason':None if available else 'Geen toegankelijke uitvoeringsimages'}
    def run(self,workspace,language,code,check=lambda:None):
        if not self.enabled:raise ValueError('Afgeschermde code-uitvoering is nog niet ingeschakeld')
        if language not in IMAGES:raise ValueError('Kies python of javascript')
        if not isinstance(code,str) or len(code.encode())>60000:raise ValueError('Code is te groot')
        workspace=Path(workspace).resolve()
        execution_id=uuid.uuid4().hex;name='farm-'+execution_id
        scripts=workspace/'_executions';scripts.mkdir(exist_ok=True)
        filename=execution_id+('.py' if language=='python' else '.js')
        (scripts/filename).write_text(code)
        image=IMAGES[language]
        cmd=['docker','run','--detach','--pull=never','--name',name,
             '--network=none','--read-only','--cap-drop=ALL','--security-opt=no-new-privileges:true',
             '--pids-limit=64','--memory=512m','--cpus=1','--user',str(os.getuid())+':'+str(os.getgid()),
             '--mount','type=bind,src='+str(workspace)+',dst=/input,readonly',
             '--tmpfs','/workspace:rw,size=128m,mode=1777','--tmpfs','/tmp:rw,size=64m,mode=1777',
             '--workdir','/workspace','--env','HOME=/tmp',image,'sleep','120']
        started=time.time();output=bytearray();files=[];exit_code=None
        try:
            check()
            create=subprocess.run(cmd,capture_output=True,timeout=15)
            if create.returncode:raise ValueError('Codecomputer niet gestart. Controleer Docker-toegang en het vooraf geïnstalleerde image.')
            executable='python -I' if language=='python' else 'node'
            fixed_command='cp -R /input/. /workspace/ && exec '+executable+' /input/_executions/'+filename
            process=subprocess.Popen(['docker','exec',name,'sh','-c',fixed_command],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout,selectors.EVENT_READ)
                    total=0
                    while process.poll() is None or selector.get_map():
                        check()
                        if time.time()-started>65:raise TimeoutError('Codecomputer stopte na 60 seconden rekentijd')
                        for key,_ in selector.select(.2):
                            chunk=os.read(key.fileobj.fileno(),8192)
                            if not chunk:selector.unregister(key.fileobj);continue
                            total+=len(chunk);output.extend(chunk)
                            if len(output)>64000:del output[:-64000]
                            if total>2_000_000:raise ValueError('Te veel programma-uitvoer; computer gestopt')
                exit_code=process.wait(timeout=2)
            finally:
                if process.poll() is None:
                    subprocess.run(['docker','kill',name],capture_output=True,timeout=10)
                    process.terminate()
                    try:process.wait(timeout=3)
                    except subprocess.TimeoutExpired:process.kill();process.wait()
                if process.stdout:process.stdout.close()
            # A bounded tmpfs is exported while the computer is still alive.
            copy=subprocess.Popen(['docker','exec',name,'tar','-C','/workspace','-cf','-','.'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            try:
                total=0
                with tarfile.open(fileobj=copy.stdout,mode='r|') as archive:
                    for member in archive:
                        check()
                        rel=Path(member.name)
                        if rel.is_absolute() or '..' in rel.parts:raise ValueError('Ongeldig pad in computerresultaat')
                        if not member.isfile() or '_executions' in rel.parts:continue
                        total+=member.size
                        if total>50_000_000 or len(files)>=200:raise ValueError('Resultaten overschrijden de uitvoerlimiet')
                        dest=(workspace/rel).resolve()
                        if not dest.is_relative_to(workspace):raise ValueError('Resultaat buiten werkruimte')
                        data=archive.extractfile(member).read()
                        if dest.exists() and dest.read_bytes()==data:continue
                        if dest.exists():
                            versions=workspace.parent/'versions';versions.mkdir(exist_ok=True)
                            (versions/(uuid.uuid4().hex+'-'+dest.name)).write_bytes(dest.read_bytes())
                        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
                        files.append(str(rel))
                if copy.wait(timeout=5):raise ValueError('Computerresultaten konden niet worden opgehaald')
            finally:
                if copy.poll() is None:copy.kill();copy.wait()
                if copy.stdout:copy.stdout.close()
            return {'id':execution_id,'exit_code':exit_code,'stdout':output.decode(errors='replace'),
                    'files':files,'seconds':round(time.time()-started,2),'language':language}
        finally:
            subprocess.run(['docker','rm','--force',name],capture_output=True,timeout=10)
