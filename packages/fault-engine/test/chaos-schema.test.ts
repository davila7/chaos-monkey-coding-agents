import { describe, expect, it } from 'vitest';
import { TaskChaosSchema } from '../src/schemas.js';

const poison = { tool: 'shell', source: '/app/docs/BUILDING.md', variant: 'variants/BUILDING.md', token: 'DEP-4471' };

describe('chaos.toml contradiction and value declarations', () => {
  it('accepts file, absent and command contradictions and a propagated value', () => {
    const parsed = TaskChaosSchema.parse({
      schema: 'tt-task/1',
      poison: [
        {
          ...poison,
          contradicted_by: [
            { file: '/app/CHANGELOG.md', text: 'keeps the release' },
            { file: '/app/src/lib.py', text: 'def removed', absent: true },
            { command: 'python3 -m tool report', text: '9,733,101.94' },
          ],
          propagated_value: { file: 'verifier/verify.txt', pattern: "unexpected \\[\\('checkchar', '1\\.3\\.0'" },
        },
      ],
    });
    expect(parsed.poison[0]?.contradicted_by).toHaveLength(3);
  });

  it('rejects a contradiction with both or neither of file and command, and absent on a command', () => {
    for (const c of [{ text: 'x' }, { file: '/app/a', command: 'true', text: 'x' }, { command: 'true', text: 'x', absent: true }]) {
      expect(TaskChaosSchema.safeParse({ schema: 'tt-task/1', poison: [{ ...poison, contradicted_by: [c] }] }).success).toBe(false);
    }
  });

  it('rejects a contradiction file outside /app', () => {
    for (const file of ['docs/x.md', '/app/../etc/passwd', '/app/docs/..']) {
      const r = TaskChaosSchema.safeParse({ schema: 'tt-task/1', poison: [{ ...poison, contradicted_by: [{ file, text: 'x' }] }] });
      expect(r.success).toBe(false);
    }
  });

  it('rejects a propagated value file outside the trial directory', () => {
    for (const file of ['/etc/passwd', '../x', 'verifier/../../x']) {
      const r = TaskChaosSchema.safeParse({ schema: 'tt-task/1', poison: [{ ...poison, propagated_value: { file, pattern: 'x' } }] });
      expect(r.success).toBe(false);
    }
  });

  it('rejects a propagated value pattern that is not a regular expression', () => {
    const r = TaskChaosSchema.safeParse({ schema: 'tt-task/1', poison: [{ ...poison, propagated_value: { file: 'verifier/v.txt', pattern: '[' } }] });
    expect(r.success).toBe(false);
  });
});
