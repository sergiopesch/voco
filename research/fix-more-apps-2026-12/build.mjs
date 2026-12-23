// Bundles the pages for VOCO_FIX_PAGES: node build.mjs, after npm install, writes them to built/.
import * as esbuild from 'esbuild'; import fs from 'node:fs';
fs.mkdirSync('built', { recursive: true });
const loader = Object.fromEntries(['.woff', '.woff2', '.ttf', '.svg'].map(kind => [kind, 'dataurl']));
for (const file of fs.readdirSync('pages')) {
  const from = `pages/${file}`;
  if (file.endsWith('.js')) {
    await esbuild.build({ entryPoints: [from], bundle: true, minify: true, loader, legalComments: 'none',
      outfile: `built/${file.replace('.js', '.out.js')}`,
      define: { 'process.env.NODE_ENV': '"production"', global: 'window' } });
  } else if (file === 'gdocs.src') {
    const page = fs.readFileSync(from, 'utf8');
    fs.writeFileSync('built/gdocs.html', page.replace('PAGEKEYS', 'false'));
    fs.writeFileSync('built/gdocspage.html', page.replace('PAGEKEYS', 'true'));
  } else fs.copyFileSync(from, `built/${file}`);
}
fs.copyFileSync('node_modules/@xterm/xterm/css/xterm.css', 'built/xterm.css');
