import { lstat, mkdir, readFile, writeFile } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import { guestPage, publicScenes } from '../src/guest/page.js'

const root = new URL('../', import.meta.url)
const args = process.argv.slice(2)
if (args.length && (args[0] !== '--with-local-art' || args.length !== 1)) {
  throw new Error('仅支持 --with-local-art，将额外包含门廊和客厅两幅插图')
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
for (const relative of ['build', 'build/guest']) {
  const directory = new URL(relative, root)
  await mkdir(directory, { recursive: true })
  if (!(await lstat(directory)).isDirectory()) throw new Error('导出目录不能是链接')
}
const target = new URL(args.length ? 'build/guest/illustrated.html' : 'build/guest/index.html', root)
try {
  await writeFile(target, html, { flag: 'wx' })
} catch (err) {
  if (err.code !== 'EEXIST') throw err
  if (!(await lstat(target)).isFile() || await readFile(target, 'utf8') !== html) {
    throw new Error('导出目标已有其他内容，请先移走之前的文件')
  }
}
console.log('已生成本地静态访客页，尚未发布', fileURLToPath(target))
