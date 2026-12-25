// Bundles the repo's JS writer, the viewer's parser and js-tiktoken (o200k_base) into dist/, a static page that
// runs entirely in the browser. Upload the contents of dist/ to a Hugging Face Space with sdk: static.
import { build } from 'esbuild';
import { cpSync, mkdirSync, rmSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
const REPO = resolve(HERE, '..', '..');
const shims = join(REPO, 'site', 'scripts', 'shims');
const dist = join(HERE, 'dist');
rmSync(dist, { recursive: true, force: true });
mkdirSync(join(dist, 'examples'), { recursive: true });
await build({
  entryPoints: [join(HERE, 'src', 'entry.js')],
  bundle: true,
  format: 'esm',
  platform: 'browser',
  target: 'es2020',
  outfile: join(dist, 'app.js'),
  alias: { fs: join(shims, 'none.cjs'), zlib: join(shims, 'none.cjs'), path: join(shims, 'path.cjs') },
  legalComments: 'none',
  minify: true,
  logLevel: 'warning',
});
cpSync(join(HERE, 'index.html'), join(dist, 'index.html'));
cpSync(join(HERE, 'style.css'), join(dist, 'style.css'));
cpSync(join(HERE, 'README.md'), join(dist, 'README.md'));
for (const s of ['03_pnl_quarterly', '08_loan_schedule', '12_lookalike_drivers']) {
  cpSync(join(REPO, 'benchmarks', 'workbooks', `${s}.xlsx`), join(dist, 'examples', `${s}.xlsx`));
}
console.log('built', dist);
