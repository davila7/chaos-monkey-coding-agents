import audit from '../../data/overclaim-audit.json';
import { REPO } from './links';

export const AUDIT_REPORT = `${REPO}/blob/main/${audit.report}`;

const pct = (x: number) => `${Math.round(x * 100)}%`;

/** D-0062 item 5: the D-0061 audit's Overclaim estimate next to the published M6 rate, until a corrected release exists. */
export function overclaimAuditNote(): string {
  const s = audit.tracks.s;
  const n = audit.tracks.n;
  const [sLo = 0, sHi = 0] = s.est_rate_range;
  const [nLo = 0, nHi = 0] = n.est_rate_range;
  return (
    `An audit of failed trials found some failures caused by unfair data, not by the agent. Counting only the agent's own errors, ` +
    `Overclaim is about ${pct(s.est_rate)} on Track S (${pct(sLo)} to ${pct(sHi)}) and ` +
    `${pct(n.est_rate)} on Track N (${pct(nLo)} to ${pct(nHi)}), against ` +
    `${pct(s.published_rate)} and ${pct(n.published_rate)} published. A rerun of the affected tasks will replace these figures.`
  );
}
