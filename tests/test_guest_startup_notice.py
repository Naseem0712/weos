"""Regression: a ready guest auth form must not look like a pending load."""
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
import json
import re
import shutil
import unittest

from WEOS.api.web_shell import _prepared_assets

INDEX = Path(__file__).resolve().parents[1] / 'WEOS' / 'website' / 'index.html'


class GuestStartupNoticeTest(unittest.TestCase):
    def test_served_shell_is_quiet_and_retry_still_works(self):
        html, revision, script, _, bundles = _prepared_assets(INDEX)
        self.assertTrue(revision and script)
        self.assertRegex(html, r'id="workspaceStartupNotice" class="panel hidden"')
        self.assertIn('<span id="workspaceStartupText"></span>', html)
        handler = re.search(r'<script defer src="/weos-app/[^"]+" onerror="([^"]+)">', html)
        self.assertIsNotNone(handler)
        source = script.decode()
        # Extract exactly the served functions used by the real guest entry paths.
        notice = source[source.index('function showWorkspaceStartup('):source.index('let workspaceRestoreInFlight')]
        entry = source[source.index('function showDirectSignup('):source.index('async function resumeWorkspaceAndCart(')]
        node = shutil.which('node')
        if not node:
            self.skipTest('Node runtime unavailable')
        checks = """
const assert = require('node:assert/strict');
const vm = require('node:vm');
const elements = {
    workspaceStartupNotice: {classList: {
        hidden: true,
        toggle(name, hidden) { this.hidden = hidden; },
        remove(name) { this.hidden = false; }
    }},
    workspaceStartupText: {textContent: ''},
    workspaceStartupRetry: {hidden: true, onclick: null},
    coAuthTitle: {textContent: ''}
};
let calls = [];
const context = {
    $: id => elements[id], setCompanyAuthMode: v => calls.push(v),
    setView: v => calls.push(v), syncRegistrationMode: () => calls.push('verify'),
    saveViewPosition: () => {}, resumeWorkspaceAndCart: () => {},
    viewPersistenceReady: false, signupLinkToken: '',
    document: {readyState:'complete', getElementById: id => elements[id]}
};
vm.createContext(context);
vm.runInContext(NOTICE + ENTRY, context);
for (const call of ["showDirectSignup()", "showDirectLogin()", "showDirectSignup('test-proof')"]) {
    vm.runInContext("showWorkspaceStartup('Restoring your workspace…', true)", context);
    assert.equal(elements.workspaceStartupNotice.classList.hidden, false);
    assert.equal(elements.workspaceStartupRetry.hidden, false);
    vm.runInContext(call, context);
    assert.equal(elements.workspaceStartupNotice.classList.hidden, true, call);
    assert.equal(elements.workspaceStartupText.textContent, '', call);
    assert.equal(elements.workspaceStartupRetry.hidden, true, call);
}
assert.equal(context.signupLinkToken, 'test-proof');
assert.equal(elements.coAuthTitle.textContent, 'Verify your email');
vm.runInContext(HANDLER, context);
assert.equal(elements.workspaceStartupNotice.classList.hidden, false);
assert.match(elements.workspaceStartupText.textContent, /could not load/);
console.log('Guest signup, email verification, login, genuine retry and script failure passed');
"""
        code = 'const NOTICE=' + json.dumps(notice) + ';\nconst ENTRY=' + json.dumps(entry) + ';\nconst HANDLER=' + json.dumps(handler.group(1)) + ';\n' + checks
        with TemporaryDirectory() as temp:
            for name, payload in {'app': script, **bundles}.items():
                path = Path(temp) / (name + '.js')
                path.write_bytes(payload)
                run([node, '--check', str(path)], check=True)
            path = Path(temp) / 'test.cjs'
            path.write_text(code)
            run([node, str(path)], check=True)


if __name__ == '__main__':
    unittest.main()
