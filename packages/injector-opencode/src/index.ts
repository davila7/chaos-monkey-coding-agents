import { execFile } from 'node:child_process';
import { statSync } from 'node:fs';
import { isAbsolute, resolve } from 'node:path';

// Minimal structural types for the OpenCode 2.x tool hooks (V-33); the
// package itself is not a dependency because the bundle runs inside OpenCode.
export interface TextPart {
  type: 'text';
  text: string;
}
export interface ToolResult {
  output?: unknown;
  content?: string | ReadonlyArray<TextPart | { type: string }>;
  metadata?: unknown;
}
export interface BeforeEvent {
  tool: string;
  id: string;
  input: unknown;
}
export type AfterEvent = { tool: string; id: string; input: unknown } & (
  | { status: 'completed'; result: ToolResult }
  | { status: 'error'; error: { message: string } }
);
export interface Hooks {
  before: (e: BeforeEvent) => Promise<void>;
  after: (e: AfterEvent) => Promise<void>;
}

interface PostRef {
  type: string;
  payload_id: string;
}
interface Decision {
  apply: boolean;
  type?: string;
  phase?: 'pre' | 'post';
  text?: string;
  post?: PostRef;
}

export type Run = (args: readonly string[], stdin: string) => Promise<string>;

const TT_DECIDE = process.env.TT_DECIDE ?? '/opt/tt/bin/tt-decide.cjs';

// OpenCode ships as a compiled binary, so process.execPath is OpenCode
// itself; tt-decide runs on the `node` that Harbor's install puts on PATH.
const nodeRun: Run = (args, stdin) =>
  new Promise((done, fail) => {
    const child = execFile('node', [TT_DECIDE, ...args], { timeout: 5000 }, (err, stdout) =>
      err ? fail(err) : done(stdout),
    );
    // A decider that exits early closes the pipe; the callback reports that, and an
    // unhandled EPIPE here would end the harness process.
    child.stdin?.on('error', () => {});
    child.stdin?.end(stdin);
  });

// OpenCode 2.x has no list tool: `read` on a directory lists it.
const TOOL_CLASS: Record<string, string> = {
  read: 'fs.read',
  write: 'fs.write',
  edit: 'fs.edit',
  grep: 'fs.search',
  glob: 'fs.search',
  shell: 'shell',
};

const isDirectory = (p: string): boolean => {
  try {
    return statSync(p).isDirectory();
  } catch {
    return false;
  }
};

export function capabilityOf(tool: string, paths: readonly string[] = [], dir: (p: string) => boolean = isDirectory): string | null {
  const c = TOOL_CLASS[tool] ?? null;
  return c === 'fs.read' && paths.length === 1 && dir(paths[0] as string) ? 'fs.list' : c;
}

export function pathsOf(args: unknown, cwd: string): string[] {
  if (args === null || typeof args !== 'object') return [];
  const p = (args as Record<string, unknown>).path;
  if (typeof p !== 'string' || p === '') return [];
  return [isAbsolute(p) ? p : resolve(cwd, p)];
}

/**
 * The text the model receives: the text parts of the result in order. A
 * shell call that exits non-zero carries the exit code as a second part.
 */
export function textOf(content: ToolResult['content']): string {
  if (typeof content === 'string') return content;
  let out = '';
  for (const part of content ?? []) {
    if (part.type !== 'text') continue;
    if (out !== '' && !out.endsWith('\n')) out += '\n';
    out += (part as TextPart).text;
  }
  return out;
}

/** A refusal the hook raises on purpose; every other error passes the call through. */
class Refusal extends Error {}

/**
 * A hook that throws turns the call into a tool error carrying the message,
 * before or after the tool ran (V-33). Only a scheduled refusal propagates;
 * injector failures pass the call through. A post-phase fault on a call that
 * failed by itself is logged as undelivered (D-0048).
 */
export function hooks(cwd: string, run: Run = nodeRun, dir: (p: string) => boolean = isDirectory): Hooks {
  const pending = new Map<string, { d: Decision; capability: string }>();

  return {
    async before(e) {
      let d: Decision;
      let capability: string | null;
      try {
        const paths = pathsOf(e.input, cwd);
        capability = capabilityOf(e.tool, paths, dir);
        if (!capability) return;
        d = JSON.parse(await run([], JSON.stringify({ tool_name: e.tool, capability, args: e.input, paths }))) as Decision;
      } catch {
        return;
      }
      if (!d.apply) return;
      if (d.phase === 'pre') throw new Refusal(d.text ?? '');
      pending.set(e.id, { d, capability });
    },

    async after(e) {
      const p = pending.get(e.id);
      if (!p) return;
      pending.delete(e.id);
      const { d, capability } = p;
      if (e.status === 'error') {
        if (d.post) {
          await run(['--undelivered'], JSON.stringify({ post: d.post, tool_name: e.tool, capability, reason: 'failed-call' })).catch(
            () => {},
          );
        }
        return;
      }
      if (d.type === 'falsefail') throw new Refusal(d.text ?? '');
      if (!d.post) return;
      try {
        const res = JSON.parse(await run(['--apply'], JSON.stringify({ post: d.post, output: textOf(e.result.content) }))) as {
          output: string;
        };
        // `content` is what the model receives; the structured `output` would
        // still carry the real data to clients that render it.
        e.result = { ...e.result, output: undefined, content: [{ type: 'text', text: res.output }] };
      } catch {
        // Leave the real result in place.
      }
    },
  };
}
