"""Run offline tests against explicit synthetic fixtures, never local settings."""
from pathlib import Path
import os,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
env={**os.environ,'DESK_DECK_CONFIG':str(ROOT/'tests/fixtures/config.toml')}
subprocess.run([sys.executable,'-m','unittest','discover','-s','tests','-p','test_*.py'],cwd=ROOT,env=env,check=True)
for name in ('present','density'):
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        executable=str(Path(d)/name)
        subprocess.run(['cc','-Wall','-Wextra','-Werror',f'tests/{name}_test.c','-o',executable],cwd=ROOT,check=True)
        subprocess.run([executable],check=True)
