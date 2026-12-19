// Build two offline entry points. The single-file version can be shared on its own.
const fs = require('node:fs')
const path = require('node:path')
const {buildSync} = require('esbuild')
process.chdir(__dirname)
const lib = path.dirname(require.resolve('three'))
const license = fs.readFileSync(path.join(lib, '..', 'LICENSE'), 'utf8')
const output = buildSync({
  entryPoints: ['farm.js'],
  bundle: true,
  minify: true,
  write: false
})
const bundle = '/*\n' + license + '\n*/\n' + output.outputFiles[0].text
const still = fs.readFileSync('farm.webp').toString('base64')
const source = fs.readFileSync('farm-view.html', 'utf8')
const html = source
  .replace('src="farm.webp"', 'src="data:image/webp;base64,' + still + '"')
  .replace(/<script src="farm\.bundle\.js"[^>]*><\/script>/, () =>
    '<script>' + bundle.replace(/<\/script/gi, '<\\/script') + '</script>')
if (html.includes('src="farm.bundle.js"') || !html.includes(still)) {
  throw new Error('Missing embedded farm assets')
}
fs.writeFileSync('farm.bundle.js', bundle)
fs.writeFileSync('../FarmSaathi.html', html)
