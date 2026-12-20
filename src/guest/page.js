// The site receives only a static page and these two optional, explicitly selected images.
export const publicScenes = ['Guest', 'Lounge']

export function guestPage(template, art = {}) {
  return template.replace(/<!-- scene:(Guest|Lounge) -->/g, (_, name) => {
    const png = art[name]
    if (!png) return ''
    if (typeof png !== 'string' || png.length > 8 * 1024 * 1024 ||
        !png.startsWith('data:image/png;base64,iVBORw0KGgo') || /[^A-Za-z0-9+/=]/.test(png.slice(22))) {
      throw new Error('访客插图必须是小于 6 MB 的 PNG')
    }
    const description = name === 'Guest' ? '晴和砚在门廊前迎接你' : '晴和砚坐在面海的客厅里'
    return '<img class="' + name + '" src="' + png + '" alt="' + description + '">'
  })
}
