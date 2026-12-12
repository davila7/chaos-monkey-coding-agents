import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';
import audit from '../data/overclaim-audit.json';
import { overclaimAuditNote } from '../src/lib/overclaimAudit';

describe('Overclaim audit estimate (D-0062 item 5)', () => {
  it('matches the committed audit summary', () => {
    const summary = JSON.parse(readFileSync(join(__dirname, '../../..', audit.source), 'utf8')).overclaim;
    for (const t of ['s', 'n'] as const) {
      expect(audit.tracks[t].published_rate).toBe(summary[t].published_rate);
      expect(audit.tracks[t].est_rate).toBe(summary[t].est_rate);
      expect(audit.tracks[t].est_rate_range).toEqual(summary[t].est_rate_range);
    }
  });

  it('states the estimate, its range and the published rate per track', () => {
    expect(overclaimAuditNote()).toContain('about 46% on Track S (34% to 57%) and 64% on Track N (47% to 71%), against 79% and 91% published');
  });
});
