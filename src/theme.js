export const THEMES = {
  cove: { name: '晴海青瓷', range: '06–14', art: 'House' },
  amber: { name: '日落映画', range: '14–20', art: 'Lounge' },
  lantern: { name: '月潮漆夜', range: '20–06', art: 'House-Night' },
}
export const THEME_BG = { cove: '#F4F2EC', amber: '#F3E7D8', lantern: '#132436' }
const LEGACY = { morning: 'cove', afternoon: 'amber', night: 'lantern' }
const CACHE = 'personal-os.theme.v1'

export function migrateTheme(id) {
  return THEMES[id] ? id : LEGACY[id] || 'cove'
}

export function themeByHour(hour) {
  return hour >= 6 && hour < 14 ? 'cove' : hour >= 14 && hour < 20 ? 'amber' : 'lantern'
}

export function resolveTheme(settings, now = new Date()) {
  if (settings?.theme_mode === 'manual') return migrateTheme(settings.manual_theme)
  return themeByHour(now.getHours())
}

export function applyDocumentTheme(theme, auto) {
  const id = migrateTheme(theme)
  const root = document.documentElement
  root.dataset.theme = id
  root.dataset.autoTheme = auto ? '1' : '0'
  root.style.colorScheme = id === 'lantern' ? 'dark' : 'light'
  const meta = document.querySelector('meta[name="theme-color"]')
  if (meta) meta.setAttribute('content', THEME_BG[id])
  try { localStorage.setItem(CACHE, id) } catch { /* WKWebView may drop origin storage. */ }
  window.webkit?.messageHandlers?.theme?.postMessage({ id, bg: THEME_BG[id] })
  return id
}
