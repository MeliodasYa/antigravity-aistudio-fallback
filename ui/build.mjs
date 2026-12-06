import esbuild from 'esbuild';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const srcDir = path.join(__dirname, 'src');
const distDir = path.join(__dirname, 'dist');
fs.mkdirSync(distDir, { recursive: true });

const css = fs.readFileSync(path.join(srcDir, 'styles.css'), 'utf8');

const result = await esbuild.build({
  entryPoints: [path.join(srcDir, 'app.ts')],
  bundle: true,
  write: false,
  format: 'iife',
  platform: 'browser',
  target: ['es2020'],
  minify: true,
});

const js = result.outputFiles[0].text;

const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>AI Studio 备用工作台</title>
<style>
${css}
</style>
</head>
<body>
<div id="app"></div>
<script>
${js}
</script>
</body>
</html>
`;

const outPath = path.join(distDir, 'app.html');
fs.writeFileSync(outPath, html, 'utf8');
console.log(`Built single-file MCP App: ${outPath} (${Buffer.byteLength(html, 'utf8')} bytes)`);
