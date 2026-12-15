import test from 'node:test';
import assert from 'node:assert/strict';

import {
  CHAT_MODEL_OPTIONS,
  CLOUDFLARE_MODEL_ID,
  CLOUDFLARE_MODEL_KEY,
  LOCAL_DEFAULT_MODEL_ID,
  isHostedDeployment,
  getDefaultModelId,
  resolveInitialSelectedModel,
  findChatModelOption,
  resolveBackendModelIdentifier,
} from '../src/utils/modelOptions.js';

test('Cloudflare Qwen 3.8 option is configured with exact metadata', () => {
  const cf = CHAT_MODEL_OPTIONS.find((m) => m.id === CLOUDFLARE_MODEL_ID);
  assert.ok(cf, 'Cloudflare option must exist');
  assert.equal(cf.id, 'Atlas Cloud (Qwen 3.8)');
  assert.equal(cf.modelKey, '@cf/qwen/qwen3.8-27b');
  assert.equal(cf.provider, 'Cloudflare Workers AI');
  assert.equal(cf.badge, 'CLOUD');
  assert.equal(cf.desc, 'General-purpose reasoning, coding, research, and writing.');
  assert.equal(cf.isLocal, false);
});

test('Local Gen-4 Qwen model option is preserved', () => {
  const local = CHAT_MODEL_OPTIONS.find((m) => m.id === LOCAL_DEFAULT_MODEL_ID);
  assert.ok(local, 'Local Qwen option must remain available');
  assert.equal(local.modelKey, 'qwen3-1.7b-gen4');
  assert.equal(local.isLocal, true);
  assert.equal(local.badge, 'LOCAL');
});

test('isHostedDeployment distinguishes Vercel/public domains from localhost', () => {
  assert.equal(isHostedDeployment('atlas-scientist.vercel.app'), true);
  assert.equal(isHostedDeployment('atlas-preview.vercel.app'), true);
  assert.equal(isHostedDeployment('localhost'), false);
  assert.equal(isHostedDeployment('127.0.0.1'), false);
  assert.equal(isHostedDeployment('[::1]'), false);
  assert.equal(isHostedDeployment('dev.localhost'), false);
  assert.equal(isHostedDeployment(''), false);
});

test('default model is Cloudflare on hosted sites and local Qwen on localhost', () => {
  assert.equal(getDefaultModelId('atlas-scientist.vercel.app'), CLOUDFLARE_MODEL_ID);
  assert.equal(getDefaultModelId('atlas-preview.vercel.app'), CLOUDFLARE_MODEL_ID);
  assert.equal(getDefaultModelId('localhost'), LOCAL_DEFAULT_MODEL_ID);
  assert.equal(getDefaultModelId('127.0.0.1'), LOCAL_DEFAULT_MODEL_ID);
});

test('saved local-only atlas-model migrates to Cloudflare on hosted deployments', () => {
  for (const oldLocal of [
    'Atlas Research (Gen-4 Local)',
    'Atlas Research (Gen-4)',
    'Qwen 3 (Local)',
    'qwen3-1.7b-gen4',
  ]) {
    assert.equal(
      resolveInitialSelectedModel(oldLocal, 'atlas-scientist.vercel.app'),
      CLOUDFLARE_MODEL_ID,
      `Expected ${oldLocal} to migrate to Cloudflare on hosted site`
    );
    assert.equal(
      resolveInitialSelectedModel(oldLocal, 'localhost'),
      oldLocal,
      `Expected ${oldLocal} to stay preserved on localhost`
    );
  }
});

test('explicit cloud model selections are preserved on hosted deployments', () => {
  assert.equal(
    resolveInitialSelectedModel('Atlas Large', 'atlas-scientist.vercel.app'),
    'Atlas Large'
  );
  assert.equal(
    resolveInitialSelectedModel('Atlas Fast', 'atlas-scientist.vercel.app'),
    'Atlas Fast'
  );
  assert.equal(
    resolveInitialSelectedModel(CLOUDFLARE_MODEL_ID, 'atlas-scientist.vercel.app'),
    CLOUDFLARE_MODEL_ID
  );
});

test('resolveBackendModelIdentifier sends canonical Cloudflare model key directly', () => {
  assert.equal(
    resolveBackendModelIdentifier(CLOUDFLARE_MODEL_ID, 'atlas-scientist.vercel.app'),
    CLOUDFLARE_MODEL_KEY
  );
  assert.equal(
    resolveBackendModelIdentifier('Atlas Research (Gen-4 Local)', 'localhost'),
    'qwen3-1.7b-gen4'
  );
  const opt = findChatModelOption(CLOUDFLARE_MODEL_KEY, 'atlas-scientist.vercel.app');
  assert.equal(opt.id, CLOUDFLARE_MODEL_ID);
  assert.equal(opt.provider, 'Cloudflare Workers AI');
});
