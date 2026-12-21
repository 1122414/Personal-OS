export const acceptFiles = 'image/png,image/jpeg,image/webp,image/gif,application/pdf,.txt,.md,.markdown,.csv,.json,.log'
export const attachmentHint = '图片、PDF、文本或 Markdown，最多 6 件，合计 12 MB'
export const fileMessage = (text, files) => text.trim() || (files.length ? '请查看附件，简要说明其中的内容。' : '')
export const fileFields = files => files.length ? { attachments: files } : {}
export const canAttach = runtime => ['codex', 'kimi', 'claude', 'glm'].includes(runtime)

export function fileProblem(files) {
  if (files.length > 6) return '每条消息最多 6 个附件'
  if (files.reduce((sum, f) => sum + f.size, 0) > 12 * 1024 * 1024) return '附件合计不能超过 12 MB'
  for (const f of files) {
    if (!f.size) return f.name + ' 是空文件'
    if (!/\.(png|jpe?g|webp|gif|pdf|txt|md|markdown|csv|json|log)$/i.test(f.name) &&
      !/^image\/(png|jpeg|webp|gif)$/.test(f.type)) return '暂不支持 ' + f.name + '。' + attachmentHint
  }
  return ''
}

export function transferFiles(data) {
  if (data?.files?.length) return Array.from(data.files)
  return Array.from(data?.items || []).filter(item => item.kind === 'file').map(item => item.getAsFile()).filter(Boolean)
}

export const fileUrl = file => '/api/input_file/' + encodeURIComponent(file.id)
