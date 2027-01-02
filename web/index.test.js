import assert from 'node:assert/strict'
import { execFileSync } from 'node:child_process'
import { readdirSync } from 'node:fs'
import { register } from 'node:module'
import { test } from 'node:test'

// 检查时不装 eavekit-web，给最小的替身。认不认得由框架那边拿真的再查一遍。取文字的那份用 vendor 里真的
const stub = 'data:text/javascript,' + encodeURIComponent('export const definePlugin = x => x')
const vendor = new URL('../vendor/', import.meta.url), file = readdirSync(vendor).find(x => x.startsWith('eavekit-web-'))
const i18n = 'data:text/javascript,' + encodeURIComponent(execFileSync('tar', ['-xzOf', file, 'package/i18n.js'], { cwd: vendor, encoding: 'utf8' }))
const fake = JSON.stringify({ 'eavekit-web': stub, 'eavekit-web/i18n.js': i18n })
register('data:text/javascript,' + encodeURIComponent(`const fake = ${fake}; export const resolve = (name, at, next) => fake[name] ? { url: fake[name], shortCircuit: true } : next(name, at)`))
const { called, createManager, languages, loadPlugins, managerPlugin, marks, newer, ordered, paged, readSource, search, updates } = await import('./index.js')

test('认得官网给的来源信息，别的不认', () => {
  const key = 'A'.repeat(43) + '=', one = { name: 'someone', url: 'https://a.example/x', key }
  assert.deepEqual(readSource(JSON.stringify({ ...one, more: 1 })), one)
  assert.deepEqual(readSource(JSON.stringify({ format: 1, name: 'notes', source: one })), one)
  for (const bad of ['', 'x', 'null', '[]', '{}', '"a"', JSON.stringify({ ...one, url: 'http://a.example' }), JSON.stringify({ ...one, key: 'x' }), JSON.stringify({ ...one, name: 'a b' }), JSON.stringify({ name: 'notes', authors: ['a'] })]) assert.equal(readSource(bad), null, bad)
})
test('取消信任作者以后，不再提示更新', () => {
  const have = [{ name: 'n', version: '0.1.0', here: true, source: 'x' }], v = { name: 'n', version: '0.2.0', source: 'x', problems: [], versions: [] }
  assert.equal(updates(have, [v]).length, 1)
  assert.equal(updates(have, [{ ...v, trusted: false }]).length, 0)
})

const fail = (status, message = 'x') => Object.assign(new Error(message), { status })

test('报名字、版本和菜单', () => {
  assert.deepEqual(managerPlugin({ blocks: [{ path: '/plugins' }] }), { name: 'manager', protocol: '0.1', blocks: [{ path: '/plugins' }] })
})
test('要重新验证时先验证再来一次，重启时接着等', async () => {
  const asked = [], states = [{ last: { id: 'old' } }, fail(0), fail(502), { last: { id: 'n1', state: 'working' } }, { last: { id: 'n1', state: 'done' } }]
  let verified = false
  const host = {
    verify: async what => { asked.push(what); return (verified = true) },
    api: { post: async (path, body) => { if (!verified) throw fail(428); asked.push([path, body]); return { id: 'n1' } }, get: async () => { const x = states.shift(); if (x instanceof Error) throw x; return x } }
  }
  const got = await createManager(host, { wait: async () => {} }).install({ id: 'p1', items: [{ title: '邮件', version: '0.1.0' }, { title: '便签', version: '0.2.0' }] })
  assert.equal(got.state, 'done')
  assert.deepEqual(asked, ['安装 邮件 0.1.0、便签 0.2.0', ['/manager/install', { plan: 'p1' }]])
})
test('不肯验证就不装，别的错直接抛', async () => {
  const no = status => createManager({ verify: async () => false, api: { post: async () => { throw fail(status) } } }).remove('notes')
  await assert.rejects(no(428), { status: 428 })
  await assert.rejects(no(409), { status: 409 })
})
test('停用时带上确认过要一起停的，启用和没有别的时不带', async () => {
  const asked = [], says = []
  let verified = false
  const api = { post: async (path, body) => { if (!verified) throw fail(428); asked.push([path, body]) } }
  const manager = createManager({ api, verify: async what => { says.push(what); return (verified = true) } })
  await manager.turn('mail', false, '邮件、便签', ['notes'])
  await manager.turn('notes', false, '便签')
  await manager.turn('mail', true, '邮件', ['notes'])
  assert.deepEqual(says, ['停用 邮件、便签'])
  assert.deepEqual(asked, [['/manager/mail/off', { also: ['notes'] }], ['/manager/notes/off', undefined], ['/manager/mail/on', undefined]])
})
test('一个页面坏了不影响别的', async () => {
  const host = { api: { get: async () => ({ plugins: [{ name: 'a', title: '甲', web: '/m/a.js' }, { name: 'b', title: '乙', web: '/m/b.js' }, { name: 'c', title: '丙', web: '' }] }) } }
  const got = await loadPlugins(host, { base: '/api', load: async url => { if (url === '/api/m/a.js') throw new Error('坏的'); return { default: h => ({ name: 'b', same: h === host }) } } })
  assert.deepEqual(got, { plugins: [{ name: 'b', same: true }], failed: [{ name: 'a', title: '甲', why: '坏的' }] })
})
test('写法不对的也不影响别的', async () => {
  const host = { api: { get: async () => ({ plugins: [{ name: 'a', title: '甲', web: '/a.js' }, { name: 'b', title: '乙', web: '/b.js' }] }) } }
  const got = await loadPlugins(host, { load: async url => ({ default: () => ({ name: url[1], old: url === '/a.js' }) }), check: p => { if (p.old) throw new Error('老写法') } })
  assert.deepEqual(got, { plugins: [{ name: 'b', old: false }], failed: [{ name: 'a', title: '甲', why: '老写法' }] })
})
test('找出能更新的，列出跨过的每一版', () => {
  assert.ok(newer('0.10.0', '0.9.9') > 0)
  const v = (version, problems = [], source = 'main', versions = []) => ({ name: 'n', version, source, problems, versions })
  const here = [{ name: 'n', version: '0.1.0', here: true, source: 'main' }, { name: 'n2', version: '0.1.0', here: false }]
  const [up] = updates(here, [v('0.3.0', ['不合']), v('0.2.0'), v('0.1.1'), v('0.1.0'), v('0.9.0', [], 'other')])
  assert.deepEqual([up.version, up.from, up.skipped.map(x => x.version)], ['0.2.0', '0.1.0', ['0.2.0', '0.1.1']])
  assert.deepEqual(updates(here, [v('0.1.0')]), [])
})
test('先看单子，等算好的是自己要的那张', async () => {
  const asked = [], got = [{ id: 'old' }, {}, { id: 'p1', state: 'ready' }]
  const api = { post: async (path, body) => { asked.push([path, body]); return { id: 'p1' } }, get: async () => got.shift() }
  assert.deepEqual(await createManager({ api }, { wait: async () => {} }).plan({ name: 'n', version: '0.1.0', source: 'main' }), { id: 'p1', state: 'ready' })
  assert.deepEqual(asked, [['/manager/plan', { name: 'n', version: '0.1.0', source: 'main', force: false, more: [] }]])
})
test('安装的一方是旧的，只认第一个，就不让一起装', async () => {
  const more = [{ name: 'm', version: '0.1.0', source: 'main' }], ask = { name: 'n', version: '0.1.0', source: 'main', more }
  const from = got => createManager({ api: { post: async () => ({ id: 'p1' }), get: async () => ({ id: 'p1', ...got }) } }).plan(ask)
  assert.match((await from({ state: 'ready' })).why, /更新站点后才能批量安装/)
  assert.equal((await from({ state: 'ready', more })).state, 'ready')
  assert.equal((await from({ state: 'refused', why: '不合' })).why, '不合')
})
test('能按能力找，中文说法也认', () => {
  const p = (name, more) => ({ name, title: name, about: '', project: `eavekit/eavekit-plugin-${name}`, provides: [], needs: [], uses: [], ...more })
  const list = [p('mail', { provides: ['mail'], needs: ['vault'] }), p('comments', { about: '网站上的评论', uses: ['mail'] }), p('clock', { tags: ['小工具'] })]
  const find = text => search(list, text, { mail: '寄邮件', vault: '加密存放' }).map(x => x.name)
  assert.deepEqual([find('寄邮件'), find('评论 寄邮件'), find('VAULT'), find('  '), find('没有'), find('小工具')], [['mail', 'comments'], ['comments'], ['mail'], ['mail', 'comments', 'clock'], [], ['clock']])
})
test('中文、英文、代号、作者和标签都能找，不分大小写和全角', () => {
  const list = [
    { name: 'drive', title: '网盘', about: '文件夹和上传', tags: ['文件'], authors: ['muyangplus'], i18n: { 'zh-CN': { keywords: ['云盘'] }, en: { title: 'Drive', about: 'File storage', keywords: ['cloud'] } } },
    { name: 'notes', title: '便签', about: '记录', tags: ['工具'], authors: ['someone'], i18n: { en: {} } }, { name: 'own', title: '自用', about: '' }]
  const tags = { 文件: { en: 'Files' }, 工具: { en: 'Tools' } }
  for (const x of ['网盘', '云盘', '文件', 'drive', 'DRIVE', 'ｄｒｉｖｅ', 'file', 'Files', 'cloud', 'muyangplus', 'file　云盘']) assert.deepEqual(search(list, x, {}, tags).map(p => p.name), ['drive'], x)
  assert.deepEqual([search(list, 'tools', {}, tags), search(list, 'file notes', {}, tags)].map(x => x.length), [1, 0])
})
test('标签照标签表的顺序，没有的排后面', () => {
  assert.deepEqual(marks([{ tags: ['自定', '工具'] }, { tags: ['文件'] }, {}], { 文件: {}, 工具: {} }), ['文件', '工具', '自定'])
})
test('界面语言中文在最前，没写的不算，名称用它自己的', () => {
  assert.deepEqual(languages([{ languages: ['zh-CN', 'en'] }, { languages: ['zh-CN', 'de'] }, {}]), ['zh-CN', 'de', 'en'])
  assert.deepEqual(languages([{}, { languages: [] }]), [])
  assert.deepEqual(['zh-CN', 'en', 'de', '?'].map(called), ['简体中文', 'English', 'Deutsch', '?'])
})
test('自己装的排前面，离不开的排最后', () => {
  const names = ordered([{ name: '登录', fixed: true }, { name: '评论' }, { name: '便签', here: true }, { name: '框架', core: true }, { name: '写作' }]).map(p => p.name)
  assert.deepEqual(names, ['便签', '评论', '写作', '登录', '框架'])
})
test('翻页，少了就停在最后一页', () => {
  const list = [1, 2, 3, 4, 5]
  assert.deepEqual(paged(list, 2, 2), { pages: 3, now: 2, rows: [3, 4] })
  assert.deepEqual(paged(list, 9, 2), { pages: 3, now: 3, rows: [5] })
  assert.deepEqual(paged([], 3, 2), { pages: 1, now: 1, rows: [] })
})
test('装着的没写能力也能找', () => {
  assert.deepEqual(search([{ name: 'mail', title: '邮件', about: '寄信', tags: ['通知'] }, { name: 'notes', title: '便签', about: '' }], '通知').map(p => p.name), ['mail'])
})
test('添加来源要验证，贴链接先看单子', async () => {
  const asked = [], says = []
  let verified = false
  const api = {
    post: async (path, body) => { if (path !== '/manager/link' && !verified) throw fail(428); asked.push([path, body]); return { id: 'x' } },
    get: async path => path === '/manager/plan' ? { id: 'x', state: 'refused', author: { key: 'k', mark: 'm' } } : { last: { id: 'x', state: 'done' } }
  }
  const manager = createManager({ api, verify: async what => { says.push(what); return (verified = true) } }, { wait: async () => {} })
  assert.equal((await manager.link('https://a.example/a.eave')).author.mark, 'm')
  assert.deepEqual(says, [])
  assert.equal((await manager.addSource({ name: '远处', url: 'https://a.example', key: 'k' })).state, 'done')
  await manager.turnSource('远处', false)
  await manager.removeAuthor({ name: '某人', mark: 'ab' })
  assert.deepEqual(says, ['添加来源 远处'])
  assert.deepEqual(asked.slice(2).map(x => x[0]), [`/manager/sources/${encodeURIComponent('远处')}/off`, '/manager/authors/ab/remove'])
})
test('信任作者时把来源一起加上，一步没成就停下', async () => {
  const run = async bad => {
    const asked = []
    const api = { post: async (path, body) => { asked.push([path, body]); return { id: path } }, get: async () => ({ last: { id: asked.at(-1)[0], state: asked.at(-1)[0] === bad ? 'refused' : 'done', why: 'x' } }) }
    const last = await createManager({ api }, { wait: async () => {} }).welcome({ name: '某人', key: 'k', shop: { name: 'a', url: 'https://a.example', key: 'k' }, drop: 'a' })
    return [last.state, ...asked.map(x => x[0])]
  }
  assert.deepEqual(await run(), ['done', '/manager/sources/a/remove', '/manager/sources', '/manager/authors'])
  assert.deepEqual(await run('/manager/sources'), ['refused', '/manager/sources/a/remove', '/manager/sources'])
})
test('换线路、测线路不用验证身份', async () => {
  const asked = []
  const api = { post: async (path, body) => { asked.push([path, body]); return { id: 'x' } }, get: async () => ({ last: { id: 'x', state: 'done' } }) }
  const manager = createManager({ api, verify: async () => { throw new Error('不该问') } }, { wait: async () => {} })
  assert.equal((await manager.line('gh-proxy.com')).state, 'done')
  await manager.testLines()
  assert.deepEqual(asked, [['/manager/line', { mirror: 'gh-proxy.com' }], ['/manager/line/test', undefined]])
})
test('做到哪一步，边等边说', async () => {
  const states = [{ id: 'old', state: 'done' }, { id: 'x', state: 'working', step: 'backup' }, { id: 'x', state: 'working', step: 'restart' }, { id: 'x', state: 'done' }], seen = []
  const api = { post: async () => ({ id: 'x' }), get: async () => ({ last: states.shift() }) }
  await createManager({ api }, { wait: async () => {} }).install({ id: 'p', items: [] }, x => seen.push(x.step))
  assert.deepEqual(seen, ['backup', 'restart'])
})
test('卸载可以连数据一起删，内置的能装回来', async () => {
  const asked = [], api = { post: async (path, body) => { asked.push([path, body]); return { id: 'x' } }, get: async () => ({ last: { id: 'x', state: 'done' } }) }
  const manager = createManager({ api }, { wait: async () => {} })
  await manager.remove('visits', '访问统计')
  await manager.remove('visits', '访问统计', ['a'], undefined, true)
  await manager.bring('visits', '访问统计')
  assert.deepEqual(asked, [['/manager/visits/remove', { also: [], purge: false }], ['/manager/visits/remove', { also: ['a'], purge: true }], ['/manager/visits/bring', undefined]])
})
