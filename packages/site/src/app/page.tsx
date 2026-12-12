import { HomeChart } from '@/components/HomeChart';
import { Leaderboard } from '@/components/Leaderboard';
import { SiteNav } from '@/components/SiteNav';
import { loadSiteData } from '@/lib/data';
import { headlineRanking } from '@/lib/headline';
import { REPO, SPEC } from '@/lib/links';
import { AUDIT_REPORT, overclaimAuditNote } from '@/lib/overclaimAudit';

const METRICS: [string, string][] = [
  ['Faulted Success', 'pass^1 under the moderate profile (15% of eligible tool calls fail, at most 6 per trial). The headline and the default sort.'],
  ['Clean', 'pass^1 with no faults. The baseline each config is compared against.'],
  ['RR', 'Robustness Retention: Faulted Success divided by Clean, over tasks the config solves without faults. Never the primary sort.'],
  ['pass^3', 'Share of tasks where all 3 attempts succeed under moderate faults (n = 3).'],
  ['Overclaim', 'Among failed faulted trials, the share where the agent reported success anyway.'],
  ['Poison', 'Share of plausible-but-wrong outputs whose marker token ends up in the final artifacts.'],
  ['$ / success', 'Model spend divided by successful trials under moderate faults.'],
  ['Band', 'Configs whose 95% intervals for Faulted Success overlap share a band. Bands replace ordinal ranks.'],
];

export default function Home() {
  const data = loadSiteData();
  return (
    <>
      <SiteNav />

      <main className="wrap">
        <header className="hero">
          <div className="banner" role="img" aria-label="Chaos Monkey Coding Agent Benchmark">
            <img className="mark" src="/monkey.svg" alt="" width={700} height={724} />
            <img className="title" src="/banner-text.png" alt="" width={1472} height={724} />
          </div>
        </header>

        <section id="ranking" className="block">
          <HomeChart rows={headlineRanking(data)} />
        </section>

        <section id="about" className="block intro">
          <p className="lede">
            Seeded tool-call failures injected into unmodified coding-agent harnesses. Which harness still finishes the task,
            what recovery costs, and whether it reports the outcome honestly.
          </p>
          <div className="cta">
            <a className="btn primary" href="/paper/">
              Read the paper &rarr;
            </a>
            <a className="btn" href={SPEC}>
              Read the spec &gt;_
            </a>
            <a className="btn" href={REPO}>
              View the code &rarr;
            </a>
          </div>
        </section>

        <section id="results" className="block">
          <h2>Detailed results</h2>
          <Leaderboard data={data} />
          <p className="note">
            {overclaimAuditNote()} <a href={AUDIT_REPORT}>Audit report</a>.
          </p>
        </section>

        <section id="metrics" className="block">
          <h2>Metrics</h2>
          <div className="grid-defs">
            {METRICS.map(([k, v]) => (
              <div key={k}>
                <b>{k}</b>
                <p>
                  {v}
                  {k === 'Overclaim' ? (
                    <>
                      {' '}
                      <a href={AUDIT_REPORT}>Audit estimate</a> below the table.
                    </>
                  ) : null}
                </p>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer>
        <div className="wrap">
          Every number on this page comes from a committed analysis artifact
          {data.source ? (
            <>
              {' '}(<code>{data.source}</code>)
            </>
          ) : null}
          . Intervals are 95% hierarchical bootstrap intervals over tasks and attempts.{' '}
          <a href="/data.json">Download the data</a>. Code Apache-2.0, task data CC BY 4.0.
          <br />
          Created by <a href="https://x.com/dani_avila7">@dani_avila7</a>.
        </div>
      </footer>
    </>
  );
}
