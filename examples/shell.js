// 站点的外壳：菜单、当前页和“再验证一次”的弹窗。装了新插件不用重新构建
import { createApp, h, nextTick, reactive, ref, shallowRef } from 'vue'
import { createT, pick as near } from 'eavekit-web/i18n.js'
import { checkPlugin, createKit } from 'eavekit-web'
import { loadPlugins, managerPlugin } from '/shell/index.js'
import { createPage } from '/shell/page.js'

// 站点自己的文字。真的站点也放进 locales/ 里
const LANGUAGES = { 'zh-CN': '中文', en: 'English' }
const t = createT({
  'zh-CN': { name: '屋檐小样', plugins: '插件', language: '语言', offline: '没连上', wrong: '出错了', failed: '{title} 的页面没有加载出来：{why}', verify: '请先验证身份', todo: '要做的事：{what}', passkey: '用通行密钥验证（假的）', cancel: '取消' },
  en: { name: 'EaveKit demo', plugins: 'Plugins', language: 'Language', offline: 'Couldn’t connect', wrong: 'Something went wrong', failed: 'Couldn’t load the page of {title}: {why}', verify: 'Verify your identity', todo: 'To do: {what}', passkey: 'Use a passkey (demo)', cancel: 'Cancel' }
}, () => host.lang)

const ask = async (method, path, body) => {
  let r
  try { r = await fetch(`/api${path}`, { method, headers: { 'content-type': 'application/json', 'accept-language': host.lang }, body: body && JSON.stringify(body) }) } catch { throw Object.assign(new Error(t('offline')), { status: 0 }) }
  const got = await r.json().catch(() => null)
  if (!r.ok) throw Object.assign(new Error(got?.detail || t('wrong')), { status: r.status })
  return got
}
const checking = ref(null), box = ref(null)
const host = reactive({
  lang: near(localStorage.lang ?? navigator.languages.join(), Object.keys(LANGUAGES)), // 插件的文字跟着它变
  api: { get: path => ask('GET', path), post: (path, body) => ask('POST', path, body) },
  can: () => true,
  // 真的站点在这里请人用通行密钥
  verify: what => new Promise(done => { checking.value = { what, done }; nextTick(() => box.value.showModal()) })
})
const answer = yes => {
  if (yes) document.cookie = `verified=${Date.now() / 1000}; path=/; samesite=strict`
  checking.value.done(yes)
  box.value.close()
  checking.value = null
}

const s = reactive({ menus: [], at: location.hash.slice(1) || '/plugins', failed: [] }), now = shallowRef(null)
const pick = () => { s.at = location.hash.slice(1) || '/plugins'; now.value = s.menus.find(m => m.path === s.at) ?? s.menus[0] }
const load = async () => {
  const { plugins, failed } = await loadPlugins(host, { base: '/api', check: checkPlugin })
  s.failed = failed
  s.menus = createKit({ host, plugins: [managerPlugin({ blocks: [{ id: 'all', path: '/plugins', title: '插件', label: () => t('plugins'), component: manager, fits: ['page'] }] }), ...plugins] }).arrange().map(x => x.block)
  pick()
}
const manager = createPage(host, { base: '/api', changed: load })
addEventListener('hashchange', pick)

createApp({
  render: () => [
    h('header', [h('strong', t('name')), h('nav', s.menus.map(m => h('a', { href: `#${m.path}`, 'aria-current': m.path === now.value?.path ? 'page' : undefined }, m.label?.() ?? m.title))),
      h('select', { 'aria-label': t('language'), value: host.lang, onChange: e => { host.lang = localStorage.lang = document.documentElement.lang = e.target.value } }, Object.entries(LANGUAGES).map(([k, x]) => h('option', { value: k }, x)))]),
    h('main', [s.failed.map(f => h('p', t('failed', f))), now.value && h('div', { key: now.value.path }, h(now.value.component))]),
    h('dialog', { ref: box, onCancel: e => { e.preventDefault(); answer(false) } }, checking.value && [h('h2', t('verify')), h('p', t('todo', checking.value)), h('button', { class: 'main', onClick: () => answer(true) }, t('passkey')), h('button', { onClick: () => answer(false) }, t('cancel'))])
  ]
}).mount('#app')
load()
