import { join } from 'node:path';
import { encode, filePending, handle, nodeRun, normalize, type CallEvent } from './index.js';

const STATE = process.env.TT_STATE ?? '/opt/tt/state';

async function main(): Promise<void> {
  const chunks: Buffer[] = [];
  for await (const c of process.stdin) chunks.push(c as Buffer);
  let e: CallEvent;
  try {
    e = normalize(JSON.parse(Buffer.concat(chunks).toString('utf8')) as Record<string, unknown>);
  } catch {
    return;
  }
  const answer = await handle(e, nodeRun, filePending(join(STATE, 'pending')));
  if (answer === null) return;
  if ('refuse' in answer) {
    process.stderr.write(answer.refuse);
    process.exitCode = 2;
    return;
  }
  process.stdout.write(encode(answer));
}

void main();
