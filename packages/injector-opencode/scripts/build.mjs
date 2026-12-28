// Lays out what the Harbor agent copies to /opt/tt:
//   bin/tt-decide.cjs   shared decision engine
//   oc/                 plugin directory that OpenCode 2.x loads from its `plugins` config:
//     package.json      entry point
//     index.js          one ES module
import { build } from 'esbuild';
import { copyFileSync, mkdirSync, rmSync, writeFileSync } from 'node:fs';

rmSync('dist', { recursive: true, force: true });
await build({
  entryPoints: ['src/plugin.ts'],
  outfile: 'dist/tt/oc/index.js',
  bundle: true,
  format: 'esm',
  platform: 'node',
  target: 'node22',
  legalComments: 'none',
  logLevel: 'warning',
});
// OpenCode 2.x ignores a plugin path that is not a directory (V-33).
writeFileSync(
  'dist/tt/oc/package.json',
  JSON.stringify({ name: 'tt-runtime', version: '0.0.0', type: 'module', exports: { '.': './index.js' } }, null, 2) + '\n',
);
mkdirSync('dist/tt/bin', { recursive: true });
copyFileSync('../fault-engine/dist/bin/tt-decide.cjs', 'dist/tt/bin/tt-decide.cjs');
