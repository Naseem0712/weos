from pathlib import Path
from subprocess import run
import shutil
import pytest
from WEOS.api.web_shell import _prepared_assets

def test_served_app_bundles_parse(tmp_path):
    index=Path(__file__).resolve().parents[1]/'WEOS'/'website'/'index.html'
    html,revision,script,_,bundles=_prepared_assets(index)
    assert revision and script and '/weos-app/'+revision+'.js' in html
    assert html.count('window-design-gallery.js')==1
    assert b'window-design-gallery.js' not in script
    node=shutil.which('node')
    if not node:pytest.skip('Node runtime unavailable')
    for name,payload in {'app':script,**bundles,'gallery':index.with_name('window-design-gallery.js').read_bytes()}.items():
        p=tmp_path/(name+'.js');p.write_bytes(payload);run([node,'--check',str(p)],check=True,capture_output=True)
