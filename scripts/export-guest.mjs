import { lstat, mkdir, readFile, readdir, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { guestPage, publicScenes } from '../src/guest/page.js'

const root = new URL('../', import.meta.url)
const args = process.argv.slice(2)
const island = args[0] === '--for-island'
if (args.length && ((!island && args[0] !== '--with-local-art') || args.length !== 1)) {
  throw new Error('可选 --with-local-art 导出插画版，或 --for-island 仅导出门廊和客厅两幅插图')
}

const template = await readFile(new URL('src/guest/house.html', root), 'utf8')
const art = {}
if (args.length) {
  const folder = new URL('src/private-theme/', root)
  if (!(await lstat(folder)).isDirectory()) throw new Error('未找到本机主题目录')
  for (const name of publicScenes) {
    const source = new URL(name + '.png', folder)
    const info = await lstat(source)
    if (!info.isFile() || info.nlink !== 1 || info.size > 6 * 1024 * 1024) throw new Error('访客插图无效')
    art[name] = 'data:image/png;base64,' + await readFile(source, 'base64')
  }
}
const html = guestPage(template, art)
for (const relative of ['build', 'build/guest', ...(island ? ['build/guest/public-house'] : [])]) {
  const directory = new URL(relative, root)
  await mkdir(directory, { recursive: true })
  if (!(await lstat(directory)).isDirectory()) throw new Error('导出目录不能是链接')
}
async function saveFile(target, bytes) {
  try {
    await writeFile(target, bytes, { flag: 'wx' })
  } catch (err) {
    if (err.code !== 'EEXIST') throw err
    if (!(await lstat(target)).isFile() || !(await readFile(target)).equals(bytes)) {
      throw new Error('导出目标已有其他内容，请先移走之前的文件')
    }
  }
}
if (island) {
  const folder = new URL('build/guest/public-house/', root)
  const allowed = new Set(publicScenes.map(name => name + '.png'))
  if ((await readdir(folder)).some(name => !allowed.has(name))) throw new Error('公开目录含其他文件，请先核对')
  for (const name of publicScenes) {
    await saveFile(new URL(name + '.png', folder), Buffer.from(art[name].split(',')[1], 'base64'))
  }
  console.log('已导出两幅公开场景，尚未发布', fileURLToPath(folder))
} else {
  const target = new URL(args.length ? 'build/guest/illustrated.html' : 'build/guest/index.html', root)
  await saveFile(target, Buffer.from(html))
  console.log('已生成本地静态访客页，尚未发布', fileURLToPath(target))
}
