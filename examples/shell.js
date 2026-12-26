// 站点的外壳：菜单、当前页和“再验证一次”的弹窗。装了新插件不用重新构建
import { createApp, h, nextTick, reactive, ref, shallowRef } from 'vue'
import { checkPlugin, createKit } from 'eavekit-web'
import { loadPlugins, managerPlugin } from '/shell/index.js'
import { createPage } from '/shell/page.js'

const ask = async (method, path, body) => {
  let r
  try { r = await fetch(`/api${path}`, { method, headers: { 'content-type': 'application/json' }, body: body && JSON.stringify(body) }) } catch { throw Object.assign(new Error('没连上'), { status: 0 }) }
  const got = await r.json().catch(() => null)
  if (!r.ok) throw Object.assign(new Error(got?.detail || '出错了'), { status: r.status })
  return got
}
const checking = ref(null), box = ref(null)
const host = {
  api: { get: path => ask('GET', path), post: (path, body) => ask('POST', path, body) },
  can: () => true,
  // 真的站点在这里请人用通行密钥
  verify: what => new Promise(done => { checking.value = { what, done }; nextTick(() => box.value.showModal()) })
}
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
  s.menus = createKit({ host, plugins: [managerPlugin({ blocks: [{ id: 'all', path: '/plugins', title: '插件', component: manager, fits: ['page'] }] }), ...plugins] }).arrange().map(x => x.block)
  pick()
}
const manager = createPage(host, { base: '/api', changed: load })
addEventListener('hashchange', pick)

createApp({
  render: () => [
    h('header', [h('strong', '屋檐小样'), h('nav', s.menus.map(m => h('a', { href: `#${m.path}`, 'aria-current': m.path === now.value?.path ? 'page' : undefined }, m.title)))]),
    h('main', [s.failed.map(f => h('p', `${f.title} 的页面没有加载出来：${f.why}`)), now.value && h('div', { key: now.value.path }, h(now.value.component))]),
    h('dialog', { ref: box, onCancel: e => { e.preventDefault(); answer(false) } }, checking.value && [h('h2', '请先验证身份'), h('p', `要做的事：${checking.value.what}`), h('button', { class: 'main', onClick: () => answer(true) }, '用通行密钥验证（假的）'), h('button', { onClick: () => answer(false) }, '取消')])
  ]
}).mount('#app')
load()
