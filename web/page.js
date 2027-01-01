// 现成的管理页，颜色跟着站点的变量走，见 page.css。站点可以不用它，自己照 index.js 写。
import { h, nextTick, reactive, watch } from 'vue'
import { createManager, marks, newer, ordered, paged, readSource, search, updates } from './index.js'
import { inZone, page, stamp } from './parts.js'

export const createPage = (host, options = {}) => {
  inZone(host)
  // 站点自己的验证窗口可能被这里的弹窗盖住，验证的时候先让开
  const verify = host.verify && (async what => { s.away = true; try { return await host.verify(what) } finally { s.away = false } })
  const manager = createManager({ api: host.api, verify }, options)
  const may = host.can?.('manager:install') ?? true
  const s = reactive({ away: false, spent: 0, picked: {}, tab: 'here', plugins: [], gone: [], purge: false, can: false, list: [], bad: [], names: {}, at: 0, busy: '', ask: null, find: '', tag: '', page: 1, also: true, turning: '', failed: null, sources: [], authors: [], from: '', url: '', called: '', open: '', back: 0, lost: {}, credits: {}, tags: {}, given: '', github: null, line: '', shop: { name: '', url: '', key: '' } })
  // 提示和报错由外框显示。换了页面再回来，外框是新的
  let frame
  const say = (text, wrong = false) => Object.assign(frame.s, { said: wrong ? '' : text, wrong: wrong ? text : '' })
  // 截图在清单后面才到，到了再看一眼
  let gone = false, watching = false
  const wait = options.wait ?? (ms => new Promise(r => setTimeout(r, ms)))
  const pictures = async () => {
    watching = true
    for (let n = 0; n < 40 && s.drawing && !gone; n++) { await wait(2000); if (!s.busy && !gone) await load().catch(() => {}) }
    watching = false
  }
  const load = async () => {
    const [here, there] = await Promise.all([manager.installed(), manager.available()])
    const gone = here.gone ?? []
    // 卸掉的内置插件也排在市场里，来源是空的。来源里要是也有它，只留内置的
    const own = gone.map(p => ({ notes: '', suggests: [], ...p, source: '', problems: [], versions: [], own: true }))
    // 装着的，官方清单里有的，标签、作者和其他语言都照清单，和市场里一样
    const told = p => { const c = there.credits?.[p.name]; return c ? { ...p, authors: c.authors, ...c.tags && { tags: c.tags, i18n: c.i18n } } : p }
    Object.assign(s, { plugins: here.plugins.map(told), gone, can: here.can_install, list: [...own, ...there.plugins.filter(p => !gone.some(x => x.name === p.name))], bad: there.bad, sources: there.sources ?? [], authors: there.authors ?? [], credits: there.credits ?? {}, tags: there.tag_names ?? {}, github: there.github, at: there.at, drawing: !!there.drawing, names: there.capabilities })
    if (s.drawing && !watching) pictures()
  }
  const run = async (busy, what) => {
    if (s.busy) return
    s.busy = busy
    say('')
    try { await what() } catch (e) { say(e.message, true) }
    s.busy = ''
    await load().catch(e => say(e.message, true))
  }
  const ended = (title, text, bad = false) => { s.ask = { kind: 'done', title, text, bad } }
  const told = async (good, bad, last) => {
    if (last.left) { await options.changed?.(); ended('已卸载，但数据删除失败', `${last.left}。可能还有数据没删完，可重新安装后再次卸载并删除。`, true) } else if (last.state === 'done') { await options.changed?.(); ended(good, `操作完成，后台中断 ${last.stopped} 秒。`) } else if (last.state === 'refused') ended(bad, `未做任何更改：${last.why}`, true)
    else ended(bad, `${last.why}。${last.back ? `已自动回退${last.restored ? '，数据库已恢复' : ''}` : '自动回退失败，请在服务器上处理'}。`, true)
  }
  // 设置的表单是站点的，这里只放一个按钮。站点没给，或者这个插件没有设置，就不放。每次画的时候都重新问
  const settable = name => !!options.settings && !!options.settable?.(name)
  // 做到哪一步、用了几秒。后台停着的那几秒问不到，照最后听到的那一步接着数
  const STEPS = { check: '检查兼容性', stop: '停止后台', backup: '备份', upgrade: '升级数据库', restart: '重启后台' }
  const clock = () => {
    const mine = s.ask, began = Date.now(), tick = () => { if (!gone && s.ask === mine) { s.spent = Math.round((Date.now() - began) / 1000); setTimeout(tick, 1000) } }
    tick()
  }
  const progress = last => { if (s.ask?.kind === 'busy' && last.step) Object.assign(s.ask, { step: last.step, usual: last.usual ?? {} }) }
  const lasted = () => {
    const usual = Math.round(Object.values(s.ask.usual ?? {}).reduce((a, b) => a + b, 0))
    return h('p', { class: 'eave-spent', 'aria-hidden': true }, `已用 ${s.spent} 秒${usual > s.spent ? `，预计约 ${usual} 秒` : ''}`)
  }
  // 真的动手：弹窗换成“正在”，做完在同一个弹窗里说结果。中途收起了，有结果时再弹出来
  const act = (name, title, does, good, what, one) => run(name, async () => {
    const bad = `${title}${does}失败`
    s.ask = { kind: 'busy', title: `正在${does}${title}`, step: '', usual: {} }
    clock()
    try { await told(good, bad, await what(progress)) } catch (e) { ended(bad, e.message, true) }
    if (one && !s.ask.bad) s.ask.fresh = name // 只装了一个的，接着就能去设置
  })
  // 开关等真的改好了才拨过去，没成就弹回来，原因写在那一行：手机上往下翻了，看不到最上面那句
  const turn = p => run(p.name, async () => {
    const also = p.on ? p.along ?? [] : [], all = [p.title, ...also.map(title)].join('、')
    Object.assign(s, { ask: null, turning: p.name, failed: null })
    try {
      await manager.turn(p.name, !p.on, all, also)
      await options.changed?.()
      await load()
      say(`${all} 已${p.on ? '停用' : '启用'}`)
    } catch (e) {
      // 打开页面以后，别人又开关过依赖它的插件：照现在的情况重新请人确认
      if (e.status === 409 && p.on) await load().catch(() => {})
      const now = s.plugins.find(x => x.name === p.name)
      if (e.status === 409 && p.on && now?.on && now.along?.length && !now.keeps?.length && now.along.join() !== also.join()) s.ask = { kind: 'off', plugin: now, again: true }
      else s.failed = { name: p.name, why: e.message }
    } finally { s.turning = '' }
  })
  // 有插件依赖它的，先说清楚会一起停用哪些，确认了再停
  const flick = p => { if (p.on && p.along?.length) s.ask = { kind: 'off', plugin: p }; else turn(p) }
  // 算单子要几秒，弹窗先开着。等的时候点了“先不”，算出来也不再弹
  const reckon = async (title, what, link = false, again = null) => {
    const mine = Symbol('单子')
    let next
    s.ask = { kind: 'look', title, mine }
    clock()
    try {
      const plan = await what()
      next = plan.state !== 'refused' ? { kind: 'plan', plan, link } : plan.author ? { ...plan.author, kind: 'stranger', why: plan.why, again } : { kind: 'done', title: '无法安装', text: plan.why, bad: true }
    } catch (e) { next = { kind: 'done', title: '无法安装', text: e.message, bad: true } }
    if (s.ask?.mine !== mine) return
    s.ask = next
    if (next.kind === 'stranger') s.called = next.authors?.[0] ?? ''
  }
  const look = (p, version, source, force = false) => run(p.name, () => reckon(`${p.title} ${version}`, () => manager.plan({ name: p.name, version, source, force }), false, () => look(p, version, source, force)))
  // 勾了几个的，一张单子、确认一次、停一次
  const together = all => run('together', () => reckon(`所选的 ${all.length} 个插件`, () => { const [first, ...more] = all; return manager.plan({ ...first, more }) }, false, () => together(all)))
  const install = (plan, title, does) => act(plan.name, title, does, `${title}已${does}`, async seen => {
    const last = await manager.install(plan, seen)
    if (last.state === 'done') s.picked = Object.fromEntries(Object.entries(s.picked).filter(([, x]) => !plan.items.some(y => y.name === x.name))) // 没装的还勾着
    return last
  }, does === '安装' && !plan.more?.length)
  const remove = p => {
    const { also, purge } = s
    return act(p.name, ` ${p.title} `, '卸载', `${p.title} 已卸载，数据已${purge ? '删除' : '保留'}`, seen => manager.remove(p.name, p.title, also ? p.lone : [], seen, purge))
  }
  // 卸掉的内置插件，装回来不用下载
  const bring = p => act(p.name, ` ${p.title} `, '安装', `${p.title} 已安装`, seen => manager.bring(p.name, p.title, seen), true)
  const refresh = () => run('refresh', async () => {
    const before = (await manager.available()).at // 页面上记着的可能旧了，不能拿来比
    await manager.refresh()
    for (let n = 0; n < 20 && s.at === before; n++) { await wait(500); s.at = (await manager.available()).at }
  })

  // 贴命令或链接：先取下来看是谁签的，再和别的一样看单子
  const paste = () => run('link', () => reckon('安装插件', () => manager.link(s.url.trim()), true, paste))
  // 改来源和作者，服务不停
  const shift = (busy, done, what, after) => run(busy, async () => {
    s.ask = null
    const last = await what()
    if (last.state === 'done') { say(done); after?.() } else ended('操作未执行', last.why, true)
  })
  const welcome = async () => {
    const { key, again, shop, drop } = s.ask, name = s.called.trim()
    let fine = false
    await shift('link', `已信任 ${name}`, () => manager.welcome({ name, key, shop, drop }), () => { s.called = ''; fine = true })
    if (fine) await again?.()
  }

  const icon = p => h('span', { class: 'eave-icon', 'aria-hidden': true, innerHTML: p.icon || '<svg viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" d="M4 4h16v16H4z"/></svg>' })
  const button = (text, onClick, more = {}) => h('button', { type: 'button', disabled: !!s.busy, onClick, ...more }, text)
  const small = (text, bad) => text && h('small', { class: bad && 'eave-bad' }, text)
  const about = p => p.about && h('span', p.about)
  const name = (p, c) => h('div', { class: 'eave-name' }, [h('strong', p.title), passed(c), ...(p.tags ?? []).map(t => h('i', { key: t }, t))])
  // 谁写的、源码在哪、从哪个更新源装。只是链接，不去问 GitHub。官方清单里没有的，都是插件自己写的，要说明
  const away = (text, href) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text)
  const people = list => list?.length ? list.flatMap((x, n) => [n ? '、' : '', away(x, `https://github.com/${encodeURIComponent(x)}`)]) : ['未注明']
  const code = c => c.repository && away(c.repository.replace('https://github.com/', ''), c.repository)
  const credited = p => s.credits[p.name] ?? { authors: [], repository: '' }
  const own = c => c.kind === 'other' || c.listed === false && c.authors?.length > 0
  const by = c => c && h('small', { class: 'eave-by' }, ['作者：', ...people(c.authors), ...code(c) ? [' · 源码：', code(c)] : [], own(c) && '（由插件自己填写）'])
  // 只有官方签名清单里的才有，后台照签名的公钥判断，插件和别的来源写什么都不算
  const passed = c => c?.kind === 'official' && h('b', { class: 'eave-passed', title: '收录时检查过，不担保没有问题' }, '已审核')
  const kept = list => s.tag ? list.filter(p => p.tags?.includes(s.tag)) : list
  // 只看带某个标签的，再点一下放开
  const pick = list => {
    const all = marks(list, s.tags)
    return all.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': '按标签筛选' }, all.map(t => button(t, () => { s.tag = s.tag === t ? '' : t; s.page = 1 }, { key: t, 'aria-pressed': s.tag === t, disabled: false })))
  }
  // 不能停的也画开关，灰着，旁边写为什么。旧版后台不说 along，有插件依赖的照旧不给停
  const held = p => p.fixed || p.needed ? `必需：${p.needed || '后台运行必需'}` : p.on && p.keeps?.length ? `${p.keeps.map(title).join('、')} 依赖此插件，且为后台必需，不能停用或卸载`
    : p.on && p.users.length && !p.along ? `${p.users.map(title).join('、')} 依赖此插件，不能停用或卸载` : ''
  const noted = p => held(p) || (p.on && p.users.length ? `${p.users.map(title).join('、')} 依赖此插件，停用后才能卸载` : '')
  const toggle = p => h('input', {
    type: 'checkbox', role: 'switch', checked: p.on, disabled: !!held(p) || !!p.why || (!!s.busy && s.turning !== p.name), 'aria-label': p.title, 'aria-busy': s.turning === p.name || undefined,
    'aria-describedby': noted(p) ? `eave-held-${p.name}` : undefined, onClick: e => { e.preventDefault(); flick(p) }
  })
  const find = hint => h('label', { class: 'eave-find' }, [h('span', '搜索插件'), h('input', { type: 'search', value: s.find, placeholder: hint, onInput: e => { s.find = e.target.value; s.page = 1 } })])
  // 一页页看。第几页记在 s 里，去了别的页面再回来还在这一页
  let top
  const flip = to => { s.page = to; s.ask = null; nextTick(() => { top?.focus({ preventScroll: true }); top?.scrollIntoView({ block: 'start' }) }) }
  const pages = (list, line) => {
    const { pages, now, rows } = paged(list, s.page, 10)
    return [
      h('ul', { ref: el => { top = el }, tabindex: -1, 'aria-label': pages > 1 ? `第 ${now} 页，共 ${pages} 页` : undefined }, rows.map(line)),
      pages > 1 && h('nav', { class: 'eave-pages', 'aria-label': '翻页' }, [
        button('上一页', () => flip(now - 1), { disabled: now === 1 }),
        h('span', `${now} / ${pages}`),
        button('下一页', () => flip(now + 1), { disabled: now === pages })
      ])
    ]
  }
  const field = (label, value, onInput, more = {}) => h('label', { class: 'eave-find' }, [h('span', label), h('input', { value, onInput: e => onInput(e.target.value), autocomplete: 'off', autocapitalize: 'off', spellcheck: false, required: true, ...more })])
  const form = (yes, go, inside) => h('form', { onSubmit: e => { e.preventDefault(); go() } }, [...inside, h('div', [h('button', { class: 'eave-main', disabled: !!s.busy }, yes)])])
  const when = at => stamp(at * 1000)
  const state = x => ({ ok: '连接正常', off: '已停用', bad: '检查失败' })[x.state] + (x.at ? `，上次检查：${when(x.at)}` : '')
  const news = v => h('div', { class: 'eave-news' }, [h('b', v.version), h('pre', v.notes)])
  // 来源给人看的名字，去掉了的来源只剩代号
  const from = name => s.sources.find(x => x.name === name)?.title ?? name
  const title = name => s.plugins.find(p => p.name === name)?.title ?? name

  const needed = list => list.map(x => { const project = x.split(/[\s<>=!~]/)[0]; return s.plugins.find(p => p.project === project)?.title ?? s.list.find(p => p.project === project)?.title ?? project }).join('、') || '无'

  // 弹窗里放什么。点了安装、更新、卸掉，什么都还没动，要在这里确认；算单子、正在装、装好没有，也在这里说
  const plan = () => {
    const { plan, link } = s.ask, able = Object.values(plan.able ?? {}).flat(), up = plan.items.every(x => x.from), does = up ? '更新' : '安装'
    const asked = [plan, ...plan.more ?? []].map(x => x.name), main = plan.items.find(x => x.name === plan.name), many = asked.length > 1 && `这 ${asked.length} 个插件`
    const skipped = x => updates(s.plugins, s.list).find(u => u.name === x.name && u.version === x.version)?.skipped ?? [x]
    return {
      title: many ? `${does}${many}？` : `${does} ${main.title} ${main.version}？`, lead: `尚未开始${does}，点击“确认${does}”后执行。`,
      yes: plan.items.length > 1 ? `确认${does}，一共 ${plan.items.length} 个` : `确认${does}`, go: () => install(plan, many || ` ${main.title} `, does),
      body: [
        plan.by && h('p', [h('b', `${plan.by.name} 签名`), ' ', small(`公钥指纹 ${plan.by.mark}`)]),
        plan.depends && small(`依赖插件：${needed(plan.depends)}`),
        plan.by && able.length > 0 && small(`涉及的能力：${[...new Set(able)].map(c => s.names[c] ?? c).join('、')}`),
        h('p', up ? '更新前会自动备份，后台将中断几秒；失败时自动回退。' : '插件将在此服务器上运行，并可访问全部数据，请只安装可信的插件。安装前会自动备份，后台将中断几秒；失败时自动回退。'),
        plan.versions.length > 0 && h('div', { class: 'eave-bad' }, [h('b', '版本不兼容，将强制安装：'), ...plan.versions.map(f => h('div', f)), h('div', '启动失败时自动回退。插件或框架版本变化后需要重新确认。')]),
        plan.stops.length > 0 && h('div', { class: 'eave-bad' }, [h('b', `更新后，以下 ${plan.stops.length} 个插件将停用，数据保留，待有兼容版本后恢复：`), ...plan.stops.map(x => h('div', x.because ? `${x.title}：依赖的 ${title(x.because)} 已停用` : `${x.title}：${x.why}`))]),
        plan.unsure.length > 0 && small(`兼容性未知：${plan.unsure.join('、')}。任一插件启动失败，将全部回退，不更新框架`),
        plan.opens.length > 0 && h('p', `${plan.opens.map(x => x.title).join('、')} 已停用，安装时将自动启用。`),
        h('ol', { class: 'eave-plan' }, plan.items.map(x => h('li', { key: x.name }, [
          h('div', [h('b', x.title), ' ', passed(plan.credits?.[x.name]), ` ${x.from ? `${x.from} → ${x.version}` : x.version}`, h('small', ` 来自 ${from(x.source)}`)]),
          by(plan.credits?.[x.name]),
          !asked.includes(x.name) && [!x.from && small(x.about), small(x.why)],
          x.essential && small(x.now_essential ? '从此版本起，该插件出错时后台将停止运行' : '该插件出错时后台将停止运行', true),
          // 头一回装的，更新内容在后面那一页写着，贴链接的没有那一页
          ...(x.from ? skipped(x) : link ? [x] : []).map(news)
        ]))),
        plan.suggests.length > 0 && small(`建议一并安装：${plan.suggests.join('、')}`)
      ]
    }
  }
  const popup = {
    look: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, '正在检查，请稍候。'), s.spent > 1 && lasted()], no: '取消' }),
    plan,
    out: () => {
      const p = s.ask.plugin
      return {
        title: `卸载 ${p.title}？`, lead: `尚未开始卸载，点击“${s.purge ? '卸载并删除数据' : '确认卸载'}”后执行。`, yes: s.purge ? '卸载并删除数据' : '确认卸载', go: () => remove(p),
        body: [
          h('p', `${s.purge ? '' : '卸载后保留数据和设置，重新安装后可继续使用。'}${p.here ? '' : '可随时在“市场”中重新安装，更新站点不会自动装回。'}`),
          p.helps?.length > 0 && h('p', `${p.helps.join('、')} 会用到此插件，卸载后相关功能不可用。`),
          h('label', { class: 'eave-also' }, [h('input', { type: 'checkbox', checked: s.purge, onChange: e => { s.purge = e.target.checked } }), ' 同时删除数据']),
          s.purge && h('p', { class: 'eave-bad', role: 'alert' }, `${p.title}${s.also && p.lone.length ? `、${p.lone.map(title).join('、')}` : ''} 的所有数据将被永久删除，无法恢复。`),
          p.lone.length > 0 && h('label', { class: 'eave-also' }, [h('input', { type: 'checkbox', checked: s.also, onChange: e => { s.also = e.target.checked } }), ` 同时卸载不再需要的依赖插件：${p.lone.map(title).join('、')}`])
        ]
      }
    },
    off: () => {
      const p = s.ask.plugin
      return {
        title: `停用 ${p.title}？`, lead: s.ask.again && '依赖情况已变化，尚未停用，请重新确认。', yes: '确认停用', go: () => turn(p),
        body: [h('p', `${p.along.map(title).join('、')} 依赖它，也会被一起停用。`), h('p', '停用后数据保留。重新启用时，需要逐个启用。')]
      }
    },
    bring: () => ({
      title: `安装 ${s.ask.plugin.title} ${s.ask.plugin.version}？`, lead: '尚未开始安装，点击“确认安装”后执行。', yes: '确认安装', go: () => bring(s.ask.plugin),
      body: [h('p', '此插件为站点内置，无需下载。如保留了数据和设置，可继续使用。')]
    }),
    drop: () => ({ title: `${s.ask.verb}${s.ask.title}？`, body: [h('p', s.ask.what)], yes: `确认${s.ask.verb}`, go: s.ask.go }),
    stranger: () => ({
      title: s.ask.known ? '添加此作者的来源？' : '信任此作者？', body: [
        h('p', s.ask.known ? '作者已受信任，添加来源后才能安装和更新此插件。' : s.ask.why),
        s.ask.was?.length > 0 && h('p', { class: 'eave-bad', role: 'alert' }, h('b', `公钥已变更。以前信任的指纹为 ${s.ask.was.join('、')}，这次为 ${s.ask.mark}。可能是作者更换了密钥，也可能是有人冒充，请先向作者本人核对，未确认前不要继续。${s.ask.drop ? '继续后将替换原来的来源。' : ''}`)),
        h('dl', [
          ...s.ask.plugin ? [h('dt', '插件'), h('dd', `${s.ask.plugin.title} ${s.ask.plugin.version}`), h('dt', '依赖插件'), h('dd', needed(s.ask.plugin.depends))] : [],
          h('dt', '作者'), h('dd', [...people(s.ask.authors), '（由插件自己填写）']), ...s.ask.repository ? [h('dt', '源码'), h('dd', [code(s.ask)])] : [],
          ...s.ask.source ? [h('dt', '来源'), h('dd', from(s.ask.source))] : [], h('dt', '公钥指纹'), h('dd', h('b', s.ask.mark))
        ]),
        h('p', h('b', '插件会在此服务器上运行，可以读取和修改网站的全部数据，请先确认信任作者。')), h('p', '用户名可以冒充，公钥指纹不能。请先向作者本人核对指纹。'), h('p', '信任后，可以安装此作者签名的所有插件和更新，不再询问；每次安装仍需确认。可以随时在“来源”中取消信任。'), field('备注名', s.called, v => { s.called = v }, { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' })],
      yes: s.ask.known ? '添加来源' : '信任此作者', go: welcome
    }),
    busy: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, STEPS[s.ask.step] ? `正在${STEPS[s.ask.step]}` : '后台将中断几秒，完成后在此显示结果。'), lasted()], no: '关闭（在后台继续）' }),
    done: () => ({ title: s.ask.title, bad: s.ask.bad, body: [h('p', { role: 'status' }, s.ask.text)], no: '关闭',
      ...(s.ask.fresh && settable(s.ask.fresh) ? { yes: '设置', go: () => { const { fresh } = s.ask; s.ask = null; nextTick(() => options.settings(fresh)) } } : {}) })
  }
  let dialog
  const pop = () => {
    const it = s.ask && popup[s.ask.kind]?.()
    return h('dialog', {
      class: 'eave-dialog', 'aria-labelledby': 'eave-dialog-title', ref: el => { dialog = el },
      onKeydown: e => e.stopPropagation(), // 弹窗开着，站点的快捷键别跟着动
      onClose: () => { if (!dialog?.open && s.ask && !s.away) s.ask = null }
    }, it && h('form', { onSubmit: e => { e.preventDefault(); it.go?.() } }, h('div', { class: 'eave-sheet' }, [
      h('h2', { id: 'eave-dialog-title', tabindex: -1, autofocus: true, class: it.bad && 'eave-bad' }, it.title),
      h('div', { class: 'eave-body', tabindex: 0 }, [it.lead && h('p', h('b', it.lead)), ...it.body]),
      h('div', { class: 'eave-foot' }, [
        button(it.no ?? '取消', () => { s.ask = null }, { disabled: false, class: s.ask.kind === 'done' && !it.yes && 'eave-main' }),
        it.yes && h('button', { class: 'eave-main', disabled: !!s.busy }, it.yes)
      ])
    ])))
  }
  const out = p => p.here && !p.fixed || s.can && !p.core && !p.fixed && p.needed === '' // 旧版后台不说 needed，内置的就照旧不给卸
  const row = p => {
    const up = updates(s.plugins, s.list).find(u => u.name === p.name)
    const c = credited(p)
    return h('li', { key: p.name, class: { off: !p.on || p.why } }, [
      icon(p),
      h('div', { class: 'eave-what' }, [
        name(p, c), about(p), by(c), c.stranger && small('已取消信任作者，不能再更新。插件仍在运行，不再需要时请停用或卸载', true), h('small', [p.version, p.here ? ` · 来自 ${from(p.source)}` : ' · 内置', p.auto ? ' · 依赖安装' : '', p.on ? '' : ' · 已停用']),
        p.why && small(p.because ? `未启动：依赖的 ${title(p.because)} 未启动` : `未启动：${p.why}`, true),
        p.forced && small('已强制安装，版本不兼容', true),
        noted(p) && h('small', { id: `eave-held-${p.name}` }, noted(p)),
        s.failed?.name === p.name && h('small', { class: 'eave-bad', role: 'alert' }, `${p.on ? '停用' : '启用'}失败：${s.failed.why}`),
        up && h('small', { class: 'eave-up' }, `可更新到 ${up.version}`)
      ]),
      s.busy === p.name && !s.turning ? h('span', { class: 'eave-busy', role: 'status' }, '处理中') : (settable(p.name) || may && (up || out(p))) && h('div', { class: 'eave-acts' }, [
        may && up && button('更新', () => look(p, up.version, up.source), { class: 'eave-main' }),
        settable(p.name) && button('设置', () => options.settings(p.name), { 'aria-label': `设置 ${p.title}` }),
        may && out(p) && button('卸载', () => { Object.assign(s, { also: true, purge: false }); s.ask = { kind: 'out', plugin: p } }, { 'aria-label': `卸载 ${p.title}`, disabled: !!s.busy || p.users.length > 0 })
      ]),
      toggle(p)
    ])
  }
  const linked = () => h('div', { class: 'eave-link' }, form(s.busy === 'link' ? '检查中' : '检查', paste, [field('通过命令或链接安装', s.url, v => { s.url = v }, { maxlength: 2000, placeholder: 'eavekit install drive' })]))
  // 市场：一张张卡片，点进去看清楚再装。同一个插件几家都有的，各占一张
  const key = p => `${p.source} ${p.name}`
  const best = all => all.find(x => !x.problems.length && !x.versions.length) ?? all.find(x => !x.problems.length) ?? all[0]
  const picture = x => options.shot?.(x) ?? `${options.base ?? ''}/manager/shots/${x}`
  // 取不到的图不画，换成图标
  const shots = p => (p.shots ?? []).filter(x => !s.lost[x])
  const image = (x, more) => h('img', { key: x, src: picture(x), loading: 'lazy', onError: () => { s.lost[x] = true }, ...more })
  const open = p => { Object.assign(s, { open: key(p), back: scrollY, ask: null }); say(''); nextTick(() => { top?.focus({ preventScroll: true }); top?.scrollIntoView({ block: 'start' }) }) }
  const close = () => { const last = s.open; Object.assign(s, { open: '', ask: null }); say(''); nextTick(() => { scrollTo(0, s.back); document.getElementById(`eave-card-${last}`)?.focus({ preventScroll: true }) }) }
  // 装着的写装着，有新版的写有新版，装不上的写装不上
  const standing = p => {
    const have = s.plugins.find(x => x.name === p.name)
    if (!have) return p.problems.length ? { text: '不兼容', bad: true } : { text: p.version }
    return updates([have], s.list).some(u => u.source === p.source) ? { text: '可更新', up: true } : { text: have.here || have.core ? '已安装' : '内置', have }
  }
  // 列表里就能装。要强制的不在这里装，点进去看清楚
  const ready = p => {
    const at = standing(p), up = at.up && updates(s.plugins.filter(x => x.name === p.name), s.list)[0]
    return p.own || at.have || at.bad || !up && p.versions.length ? null : { name: p.name, version: up?.version ?? p.version, source: p.source, up: !!up }
  }
  const choose = (p, { name, version, source }) => {
    const { [key(p)]: was, ...rest } = s.picked
    s.picked = was ? rest : { ...Object.fromEntries(Object.entries(rest).filter(([, x]) => x.name !== name)), [key(p)]: { name, version, source } } // 几家都有的只选一家
  }
  const card = p => {
    const at = standing(p), can = may && ready(p), on = !!s.picked[key(p)]
    return h('li', { key: key(p), class: { picked: on } }, [h('button', { type: 'button', style: 'padding: 0 0 12px; font-weight: 400', id: `eave-card-${key(p)}`, class: ['eave-card', { plain: !shots(p).length }], onClick: () => open(p) }, [
      h('span', { class: 'eave-cover' }, shots(p).length ? image(shots(p)[0], { alt: '' }) : icon(p)),
      h('span', { class: 'eave-top' }, [icon(p), h('strong', p.title), h('small', { class: { 'eave-up': at.up, 'eave-bad': at.bad } }, at.text)]),
      h('span', { class: 'eave-brief' }, p.about),
      p.authors && h('span', h('small', `作者：${p.authors.join('、') || '未注明'}`)),
      h('span', { class: 'eave-name' }, [passed(p), ...(p.tags ?? []).map(t => h('i', { key: t }, t))])
    ]), p.own && may && h('div', { class: 'eave-do' }, [h('small', '内置'), button('安装', () => { s.ask = { kind: 'bring', plugin: p } }, { 'aria-label': `安装 ${p.title}` })]), can && h('div', { class: 'eave-do' }, [
      h('label', [h('input', { type: 'checkbox', checked: on, disabled: !!s.busy || !on && Object.keys(s.picked).length >= 20, 'aria-label': `选择 ${p.title}`, onChange: () => choose(p, can) }), ' 选择']),
      button(can.up ? '更新' : '安装', () => look(p, can.version, can.source), { 'aria-label': `${can.up ? '更新' : '安装'} ${p.title}` })
    ])])
  }
  const wants = p => {
    const say = list => list.map(c => s.names[c] ?? c).join('、')
    const needs = p.depends.map(line => {
      const project = line.split(/[\s<>=!~]/)[0], mine = s.plugins.find(x => x.project === project)
      return h('li', { key: line }, [mine?.title ?? s.list.find(x => x.project === project)?.title ?? project, small(mine ? '已安装' : '将一并安装')])
    })
    const line = (what, text) => text && [h('dt', what), h('dd', text)]
    return h('dl', [
      line('必需依赖', say(p.needs)), line('可选依赖', say(p.uses)), line('提供的能力', say(p.provides)), line('依赖插件', needs.length > 0 && h('ul', needs)),
      line('项目', !p.authors && p.project)
    ])
  }
  const detail = all => {
    const p = best(all), at = standing(p), stuck = p.problems.length > 0, now = [...all].sort((a, b) => newer(b.version, a.version)), [first, ...rest] = now
    const have = s.plugins.find(x => x.name === p.name), up = at.up && updates([have], s.list)[0]
    return h('article', { class: 'eave-detail', ref: el => { top = el }, tabindex: -1, 'aria-label': p.title }, [
      button('返回市场', close),
      h('header', [icon(p), h('div', { class: 'eave-what' }, [h('h2', p.title), about(p), (p.tags?.length > 0 || p.kind === 'official') && h('div', { class: 'eave-name' }, [passed(p), ...(p.tags ?? []).map(t => h('i', { key: t }, t))]), p.authors && by(p), small(`${p.version} · ${p.own ? '内置' : `来自 ${from(p.source)}`}`)]),
        s.busy === p.name ? h('span', { class: 'eave-busy', role: 'status' }, '处理中') : have && !up ? h('span', { class: 'eave-busy' }, at.text)
          : may && p.own ? button('安装', () => { s.ask = { kind: 'bring', plugin: p } }, { class: 'eave-main' }) : may && button(up ? '更新' : !stuck && p.versions.length ? '强制安装' : '安装', () => look(p, up?.version ?? p.version, p.source, !up && !stuck && p.versions.length > 0), { class: 'eave-main', disabled: !!s.busy || stuck }),
        have && settable(p.name) && button('设置', () => options.settings(p.name))]),
      ...p.problems.map(w => small(`无法安装：${w}`, true)), ...p.versions.map(w => small(`版本不兼容：${w}`, true)),
      shots(p).length > 0 && h('div', { class: 'eave-shots', tabindex: 0, role: 'group', 'aria-label': '截图' }, shots(p).map((x, n) => image(x, { alt: `${p.title}的截图 ${n + 1}` }))),
      ...p.own ? [] : [h('h3', '更新内容'), news(first)],
      rest.length > 0 && h('details', [h('summary', `历史版本（${rest.length}）`), ...rest.map(news)]),
      h('h3', '能力和依赖'), wants(p)
    ])
  }
  const shop = () => {
    const live = s.sources.filter(x => x.state !== 'off'), one = live.find(x => x.name === s.from)
    const every = s.list.filter(p => p.name !== 'eavekit' && p.name !== 'manager' && (!one || p.source === one.name))
    const seen = every.filter(p => key(p) === s.open)
    if (seen.length) return [detail(seen)]
    const chosen = Object.values(s.picked)
    const found = kept(search(every, s.find, s.names, s.tags)), cards = [...new Set(found.map(key))].map(k => best(found.filter(p => key(p) === k)))
    cards.sort((a, b) => !!s.plugins.find(x => x.name === a.name) - !!s.plugins.find(x => x.name === b.name))
    const only = (text, name) => button(text, () => { Object.assign(s, { from: name, tag: '', page: 1, ask: null }) }, { key: name, 'aria-pressed': (one?.name ?? '') === name, disabled: false })
    return [
      find('名称、作者、标签或能力，中英文均可'),
      live.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': '来源' }, [only('全部来源', ''), ...live.map(x => only(from(x.name), x.name))]),
      one && h('p', { class: ['eave-state', { 'eave-bad': one.state === 'bad' }] }, state(one)),
      pick(every),
      cards.length ? h('div', { class: 'eave-market' }, pages(cards, card)) : h('p', { class: 'none' }, s.list.length ? '未找到匹配的插件' : '来源中暂无插件'),
      chosen.length > 0 && h('div', { class: 'eave-chosen', role: 'group', 'aria-label': '已选插件' }, [
        h('span', { role: 'status' }, `已选 ${chosen.length} 个`), button('取消选择', () => { s.picked = {} }), button('批量安装', () => together(chosen), { class: 'eave-main' })
      ]),
      s.sources.length > 0 && may && linked()
    ]
  }
  const here = () => {
    const found = kept(search(ordered(s.plugins), s.find, s.names, s.tags))
    if (!s.plugins.length) return [h('p', { class: 'none' }, '暂无插件')]
    return [find('名称、作者或标签，中英文均可'), pick(s.plugins), found.length ? pages(found, row) : h('p', { class: 'none' }, '未找到匹配的插件')]
  }
  // GitHub 那一行：贴链接装的从那里下，能选走哪条线路
  const speed = n => n == null ? '' : n < 1 ? '连接失败' : n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB/s` : `${(n / 1048576).toFixed(1)} MB/s`
  const github = () => {
    const { mirror, at, lines, can_test } = s.github, now = lines.find(x => x.id === mirror), fast = lines.reduce((a, b) => (b.speed ?? 0) > (a?.speed ?? 0) ? b : a, null)
    const says = mirror === 'auto' ? `自动${fast ? `，当前最快：${fast.name}，${speed(fast.speed)}` : '选择最快线路'}` : now ? now.name : `${mirror}（已失效，请重新选择）`
    return h('li', { key: 'github /' }, [
      h('div', { class: 'eave-what' }, [h('strong', 'GitHub'), small('用于通过链接安装的插件'), small(`线路：${says}`, mirror !== 'auto' && !now)]),
      may && h('div', { class: 'eave-acts' }, button('切换线路', () => { s.ask = s.ask?.kind === 'line' ? null : { kind: 'line' }; s.line = mirror }, { 'aria-expanded': s.ask?.kind === 'line' })),
      s.ask?.kind === 'line' && h('form', { class: 'eave-ask', onSubmit: e => { e.preventDefault(); shift('line', '已切换 GitHub 下载线路', () => manager.line(s.line)) } }, [
        h('fieldset', { class: 'eave-lines', disabled: !!s.busy }, [h('legend', 'GitHub 下载线路'), ...[{ id: 'auto', name: '自动' }, ...lines].map(x => h('label', { key: x.id }, [
          h('input', { type: 'radio', name: 'eave-line', value: x.id, checked: s.line === x.id, onChange: () => { s.line = x.id } }), h('span', x.name), x.id === 'auto' ? small('自动选择最快线路') : small(speed(x.speed), x.speed === 0)
        ]))]),
        at > 0 && small(`测试时间：${when(at)}（服务器）`),
        h('div', [
          h('button', { class: 'eave-main', disabled: !!s.busy }, '保存'),
          can_test && button(s.busy === 'line-test' ? '测试中' : '重新测试', () => run('line-test', async () => {
            const last = await manager.testLines()
            say(last.state === 'done' ? '测试完成' : `测试失败：${last.why}`, last.state !== 'done')
          })),
          button('取消', () => { s.ask = null })
        ])
      ])
    ])
  }
  const sources = () => {
    const drop = (verb, title, what, go) => h('div', { class: 'eave-acts' }, button(verb, () => { s.ask = { kind: 'drop', verb, title, what, go } }))
    const add = () => shift('add', `已添加来源 ${s.shop.name.trim()}`, () => manager.addSource({ name: s.shop.name.trim(), url: s.shop.url.trim(), key: s.shop.key.trim() }), () => { s.shop = { name: '', url: '', key: '' } })
    const set = k => v => { s.shop[k] = v }
    return [
      h('ul', { class: 'eave-from' }, s.sources.map(x => h('li', { key: x.name, class: { off: x.state === 'off' } }, [
        h('div', { class: 'eave-what' }, [
          h('strong', from(x.name)), h('small', x.url || '服务器上的文件夹'), small(state(x), x.state === 'bad'), x.why && small(x.why, true), small(`公钥指纹 ${x.mark}`), x.trusted === false && small('作者尚未受信任，首次安装时确认')
        ]),
        may && !x.written && drop('移除', `来源 ${from(x.name)}`, '从此来源安装的插件会保留，但不再收到更新。已信任的作者不变，不再需要时请另外取消信任。', () => shift('drop', `已移除来源 ${from(x.name)}`, () => manager.removeSource(x.name))),
        h('input', {
          type: 'checkbox', role: 'switch', checked: x.state !== 'off', disabled: !may || (!!s.busy && s.busy !== `source ${x.name}`), 'aria-label': `来源 ${from(x.name)}`, 'aria-busy': s.busy === `source ${x.name}` || undefined,
          onClick: e => { e.preventDefault(); const on = x.state === 'off'; shift(`source ${x.name}`, `来源 ${from(x.name)} 已${on ? '启用' : '停用'}`, () => manager.turnSource(x.name, on, from(x.name))) }
        })
      ])).concat(s.github?.lines.length ? [github()] : [])),
      may && h('div', { class: 'eave-add' }, [h('h3', '添加来源'), h('p', '添加后可以看到其中的插件，首次安装时再确认是否信任作者。'), form(s.busy === 'add' ? '保存中' : '保存', add, [
        field('粘贴来源信息（可选）', s.given, v => { const got = readSource(v); s.given = got ? '' : v; if (got) s.shop = got }, { required: false, placeholder: '粘贴后自动填写下面三项', 'aria-describedby': 'eave-given' }),
        s.given.trim() && h('small', { id: 'eave-given', class: 'eave-bad', role: 'alert' }, '无法识别，请检查内容是否完整，或逐项填写'),
        field('名称', s.shop.name, set('name'), { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' }),
        field('地址', s.shop.url, set('url'), { type: 'url', pattern: 'https://.*', placeholder: 'https://' }),
        field('作者公钥', s.shop.key, set('key'), { pattern: '[A-Za-z0-9+/]{43}=' })
      ])]),
      s.authors.length > 0 && h('h3', '受信任的作者'),
      s.authors.length > 0 && h('p', '官方来源和服务器配置文件中的来源默认受信任，不在此列出。'),
      s.authors.length > 0 && h('ul', { class: 'eave-from' }, s.authors.map(x => h('li', { key: x.mark }, [
        h('div', { class: 'eave-what' }, [h('strong', x.name), small(`公钥指纹 ${x.mark}`)]),
        may && drop('取消信任', `作者 ${x.name}`, '已安装的插件会继续运行，但不能再安装或更新此作者的插件。不再需要时，请自行停用或卸载。', () => shift('drop', `已取消信任 ${x.name}`, () => manager.removeAuthor(x)))
      ])))
    ]
  }
  const tab = (text, name) => button(text, () => { Object.assign(s, { tab: name, ask: null, tag: '', find: '', page: 1, open: '' }); say('') }, { 'aria-pressed': s.tab === name, disabled: false })
  return page('manager', '插件', {
    load, leave: () => { gone = true },
    enter: k => {
      frame = k; gone = false
      // 离开时正在装，回来后接着显示
      watch(() => k.s.ready && !!s.ask && s.ask.kind !== 'line' && !s.away, on => { if (on && !dialog.open) dialog.showModal(); else if (!on && dialog?.open) dialog.close() }, { flush: 'post' })
    },
    view: () => h('section', { class: 'eave-manager' }, [
      h('nav', [tab('已安装', 'here'), s.can && tab('市场', 'shop'), s.can && s.sources.length > 0 && tab('来源', 'sources'), s.can && button(s.busy === 'refresh' ? '检查中' : '检查更新', refresh, { class: 'eave-look' })]),
      ...(s.tab === 'sources' ? [] : s.bad).map(b => h('p', { class: 'eave-bad' }, b)),
      ...{ here, shop, sources }[s.tab](),
      pop()
    ])
  })
}
