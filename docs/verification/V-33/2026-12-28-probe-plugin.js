import { appendFileSync } from 'node:fs';
const log = (x) => appendFileSync('/ca/plug.log', JSON.stringify(x) + '\n');
export default {
  id: 'tt-probe',
  setup: async (ctx) => {
    log({ setup: true, cwd: process.cwd(), location: ctx.location });

    await ctx.tool.hook('execute.before', (e) => { log({ before: e.tool, input: e.input }); });
    await ctx.tool.hook('execute.after', (e) => {
      log({ after: e.tool, status: e.status, result: e.result, error: e.error && { message: e.error.message, tag: e.error._tag } });
      if (e.status === 'completed' && e.tool === 'shell' && JSON.stringify(e.input).includes('falsefail')) throw new Error('Command failed: connection reset');
    });
  },
};
