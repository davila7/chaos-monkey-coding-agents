import { spawnSync } from 'node:child_process';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { resolveEngineConfig, type EngineConfigInput } from '@cmca/fault-engine';
import { beforeAll, describe, expect, it } from 'vitest';
import { capabilityOf, hooks, pathsOf, textOf, type Run, type ToolResult } from '../src/index.js';
import plugin from '../src/plugin.js';

const ENGINE = resolve(import.meta.dirname, '../../fault-engine');
const BIN = join(ENGINE, 'dist/bin/tt-decide.cjs');

beforeAll(() => {
  const r = spawnSync(process.execPath, ['scripts/bundle.mjs'], { cwd: ENGINE, encoding: 'utf8' });
  if (r.status !== 0) throw new Error(r.stderr);
});

function setup(weights: Record<string, number>, failing = false) {
  const dir = mkdtempSync(join(tmpdir(), 'oc-'));
  const cfg = resolveEngineConfig({
    schema: 'tt-engine/1',
    seed: 's',
    task_id: 'probe',
    attempt: 0,
    harness: 'opencode',
    layer: 'native',
    profile: { schema: 'tt-profile/2', name: 'probe', base_rate: 1, max_applied_per_trial: 100, persistence: { transient: 1 }, weights },
    parity_set: ['deny', 'err', 'empty', 'trunc', 'falsefail', 'poison'],
    catalog_version: 'v1',
    task: { schema: 'tt-task/1' },
  } as EngineConfigInput);
  writeFileSync(join(dir, 'config.json'), JSON.stringify(cfg));
  const env = { ...process.env, TT_CONFIG: join(dir, 'config.json'), TT_STATE: join(dir, 'state'), TT_LOG: join(dir, 'events.jsonl') };
  const run: Run = async (args, stdin) => {
    if (failing) throw new Error('spawn node ENOENT');
    const r = spawnSync(process.execPath, [BIN, ...args], { env, input: stdin, encoding: 'utf8' });
    if (r.status !== 0) throw new Error(r.stderr);
    return r.stdout;
  };
  return { log: env.TT_LOG, h: hooks('/app', run) };
}

const before = (id: string, input: unknown, tool = 'shell') => ({ tool, id, input });
const done = (id: string, content: ToolResult['content'], tool = 'shell') => ({
  tool,
  id,
  input: {},
  status: 'completed' as const,
  result: { output: { exitCode: 0 }, content } as ToolResult,
});

describe('mapping', () => {
  it('maps OpenCode 2.x tools and resolves relative paths', () => {
    expect(capabilityOf('glob')).toBe('fs.search');
    expect(capabilityOf('shell')).toBe('shell');
    expect(capabilityOf('bash')).toBeNull();
    expect(capabilityOf('read', ['/app/src'], () => true)).toBe('fs.list');
    expect(capabilityOf('read', ['/app/a.ts'], () => false)).toBe('fs.read');
    expect(pathsOf({ path: '/app/a.ts' }, '/app')).toEqual(['/app/a.ts']);
    expect(pathsOf({ pattern: 'x', path: 'src' }, '/app')).toEqual(['/app/src']);
    expect(pathsOf({ command: 'ls' }, '/app')).toEqual([]);
  });

  it('joins the text parts the model receives', () => {
    expect(textOf('x')).toBe('x');
    expect(textOf([{ type: 'text', text: 'ls: no such file\n' }, { type: 'text', text: 'Exit code: 2' }])).toBe('ls: no such file\nExit code: 2');
    expect(textOf([{ type: 'text', text: 'a' }, { type: 'file' }, { type: 'text', text: 'b' }])).toBe('a\nb');
  });

  it('exports only the plugin from the entry module', async () => {
    expect(plugin.id).toBe('tt-runtime');
    const names: string[] = [];
    await plugin.setup({ location: { directory: '/app' }, tool: { hook: async (name: string) => names.push(name) } });
    expect(names).toEqual(['execute.before', 'execute.after']);
  });
});

describe('hooks with the real engine', () => {
  it('refuses pre-phase faults by throwing the catalog text', async () => {
    const { h, log } = setup({ err: 1 });
    const err = await h.before(before('1', { command: 'ls' })).catch((e: Error) => e);
    expect(err).toBeInstanceOf(Error);
    expect((err as Error).message.length).toBeGreaterThan(0);
    expect(JSON.parse(readFileSync(log, 'utf8'))).toMatchObject({ decision: 'apply', harness: 'opencode', tool_name: 'shell' });
  });

  it('truncates the text of a post-phase fault and drops the structured output', async () => {
    const { h } = setup({ trunc: 1 });
    await h.before(before('2', { command: 'ls' }));
    const e = done('2', [{ type: 'text', text: '0123456789' }]);
    await h.after(e);
    expect(e.result.content).toEqual([{ type: 'text', text: '012' }]);
    expect(e.result.output).toBeUndefined();
  });

  it('reports a failure after the call ran for falsefail', async () => {
    const { h } = setup({ falsefail: 1 });
    await h.before(before('3', { path: '/app/x', content: 'a' }, 'write'));
    await expect(h.after(done('3', 'Created file successfully: x', 'write'))).rejects.toThrow(/./);
  });

  it('logs a post-phase fault on a call that failed by itself as undelivered', async () => {
    const { h, log } = setup({ trunc: 1 });
    await h.before(before('4', { path: '/app/missing' }, 'read'));
    await h.after({ tool: 'read', id: '4', input: {}, status: 'error', error: { message: 'File not found' } });
    const lines = readFileSync(log, 'utf8').trim().split('\n').map((l) => JSON.parse(l));
    expect(lines.map((l) => l.decision)).toEqual(['apply', 'undelivered']);
    expect(lines[1]?.reason).toBe('failed-call');
  });

  it('leaves unmapped tools and other calls alone', async () => {
    const { h, log } = setup({ err: 1 });
    await h.before(before('5', {}, 'todowrite'));
    const e = done('6', 'same');
    await h.after(e);
    expect(e.result.content).toBe('same');
    expect(() => readFileSync(log, 'utf8')).toThrow();
  });

  it('passes calls through when the engine cannot run', async () => {
    const { h } = setup({ err: 1 }, true);
    await expect(h.before(before('7', { command: 'ls' }))).resolves.toBeUndefined();
  });
});
