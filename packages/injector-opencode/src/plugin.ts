import { hooks } from './index.js';

interface Context {
  location: { directory: string };
  tool: { hook: (name: string, fn: (e: never) => Promise<void>) => Promise<unknown> };
}

// OpenCode 2.x loads a plugin directory through its package.json and calls
// `setup` once per server (V-33).
export default {
  id: 'tt-runtime',
  setup: async (context: Context) => {
    const h = hooks(context.location?.directory ?? process.cwd());
    await context.tool.hook('execute.before', h.before as (e: never) => Promise<void>);
    await context.tool.hook('execute.after', h.after as (e: never) => Promise<void>);
  },
};
