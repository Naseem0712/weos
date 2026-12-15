'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const test = require('node:test');

test('new dimensions replace only that editor request; identical reads join', async () => {
  const source = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
  const code = source.slice(source.indexOf('const editorDrawingReads'), source.indexOf('function paintRestoredCartPreview'));
  let session = 'company1';
  const requests = [];
  const ctx = vm.createContext({
    AbortController, savedCompanyGst: () => session, savedSessionToken: () => session,
    api: (path, opts) => new Promise(resolve => requests.push({path, ...opts, resolve})),
  });
  vm.runInContext(code,ctx);
  const preview = '/api/preview', gate = '/api/gate/quote';
  const first = ctx.readLatestEditorDrawing(preview,{width:1500},5000);
  assert.equal(ctx.readLatestEditorDrawing(preview,{width:1500},5000),first);
  const gatePending = ctx.readLatestEditorDrawing(gate,{width:1400},5000);
  const last = ctx.readLatestEditorDrawing(preview,{width:1800},5000);
  assert.equal(requests[0].signal.aborted,true);
  assert.equal(requests[1].signal.aborted,false);
  requests[0].resolve('stale');
  await first;
  assert.equal(ctx.readLatestEditorDrawing(preview,{width:1800},5000), last);
  session = 'company2';
  const nextWorkspace = ctx.readLatestEditorDrawing(preview,{width:1800},5000);
  assert.notEqual(nextWorkspace,last);
  assert.equal(requests[2].signal.aborted,true);
  ctx.cancelEditorDrawing(gate);
  assert.equal(requests[1].signal.aborted,true);
  requests.slice(1).forEach(r => r.resolve(r.body.width));
  assert.equal(await nextWorkspace,1800);
  await Promise.all([last,gatePending]);
});
