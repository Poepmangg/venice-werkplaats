"""Open South Farm in its own Linux Mint web-app window."""
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

url='http://127.0.0.1:8787/'
def ready():
    try:
        with urllib.request.urlopen(url+'health',timeout=1) as response:return response.status==200
    except OSError:return False

if not ready():
    subprocess.run(['systemctl','--user','start','south-farm.service'],check=True)
    deadline=time.monotonic()+20
    while not ready():
        if time.monotonic()>deadline:
            if shutil.which('zenity'):subprocess.run(['zenity','--error','--title=South Farm','--text=De lokale farm kon niet worden gestart.'])
            raise SystemExit('De lokale farm is niet bereikbaar')
        time.sleep(.25)

profile=Path.home()/'.local/share/ice/firefox/SouthFarm'
profile.parent.mkdir(parents=True,exist_ok=True)
if not profile.exists():shutil.copytree('/usr/share/webapp-manager/firefox/profile',profile)
env=dict(os.environ)
env['XAPP_FORCE_GTKWINDOW_ICON']=str(Path.home()/'.local/share/icons/hicolor/scalable/apps/south-farm.svg')
subprocess.Popen(['/usr/bin/firefox','--class','WebApp-SouthFarm','--name','WebApp-SouthFarm','--profile',str(profile),'--no-remote',url],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
