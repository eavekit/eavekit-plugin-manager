// 现成的管理页，颜色跟着站点的变量走，见 page.css。站点可以不用它，自己照 index.js 写。
import { h, nextTick, onBeforeUnmount, onMounted, reactive, watch } from 'vue'
import { createManager, newer, ordered, paged, search, updates } from './index.js'

export const createPage = (host, options = {}) => {
  // 站点自己的验证窗口可能被这里的弹窗盖住，验证的时候先让开
  const verify = host.verify && (async what => { s.away = true; try { return await host.verify(what) } finally { s.away = false } })
  const manager = createManager({ api: host.api, verify }, options)
  const may = host.can?.('manager:install') ?? true
  const s = reactive({ away: false, picked: {}, tab: 'here', plugins: [], can: false, list: [], bad: [], names: {}, at: 0, busy: '', said: '', wrong: false, ask: null, find: '', tag: '', page: 1, size: 10, also: true, turning: '', failed: null, sources: [], authors: [], from: '', url: '', called: '', open: '', back: 0, lost: {}, github: null, line: '', shop: { name: '', url: '', key: '' } })
  const say = (text, wrong = false) => { s.said = text; s.wrong = wrong }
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
    Object.assign(s, { plugins: here.plugins, can: here.can_install, list: there.plugins, bad: there.bad, sources: there.sources ?? [], authors: there.authors ?? [], github: there.github, at: there.at, drawing: !!there.drawing, names: there.capabilities })
    if (s.drawing && !watching) pictures()
  }
  const run = async (busy, what) => {
    if (s.busy) return
    Object.assign(s, { busy, said: '' })
    try { await what() } catch (e) { say(e.message, true) }
    s.busy = ''
    await load().catch(e => say(e.message, true))
  }
  const ended = (title, text, bad = false) => { s.ask = { kind: 'done', title, text, bad } }
  const told = async (good, bad, last) => {
    if (last.state === 'done') { await options.changed?.(); ended(good, `后台停了 ${last.stopped} 秒，现在好了。`) } else if (last.state === 'refused') ended(bad, `什么都没有动：${last.why}`, true)
    else ended(bad, `${last.why}。${last.back ? `已自动退回原来的样子${last.restored ? '，数据库也恢复了' : ''}` : '也没能退回，要到服务器上看'}。`, true)
  }
  // 设置的表单是站点的，这里只放一个按钮。站点没给，或者这个插件没有设置，就不放。每次画的时候都重新问
  const settable = name => !!options.settings && !!options.settable?.(name)
  // 真的动手：弹窗换成“正在”，做完在同一个弹窗里说结果。中途收起了，有结果时再弹出来
  const act = (name, title, does, good, what, one) => run(name, async () => {
    const bad = `${title}没有${does}`
    s.ask = { kind: 'busy', title: `正在${does}${title}` }
    try { await told(good, bad, await what()) } catch (e) { ended(bad, e.message, true) }
    if (one && !s.ask.bad) s.ask.fresh = name // 只装了一个的，接着就能去设置
  })
  // 开关等真的改好了才拨过去，没成就弹回来，原因写在那一行：手机上往下翻了，看不到最上面那句
  const turn = p => run(p.name, async () => {
    Object.assign(s, { ask: null, turning: p.name, failed: null })
    try {
      await manager.turn(p.name, !p.on, p.title).catch(e => { s.failed = { name: p.name, why: e.message } })
      if (!s.failed) { await options.changed?.(); await load(); say(`${p.title}${p.on ? '停用' : '打开'}了`) }
    } finally { s.turning = '' }
  })
  // 算单子要几秒，弹窗先开着。等的时候点了“先不”，算出来也不再弹
  const reckon = async (title, what, link = false) => {
    const mine = Symbol('单子')
    let next
    s.ask = { kind: 'look', title, mine }
    try {
      const plan = await what()
      next = plan.state !== 'refused' ? { kind: 'plan', plan, link } : plan.author ? { kind: 'stranger', ...plan.author, why: plan.why } : { kind: 'done', title: '装不了', text: plan.why, bad: true }
    } catch (e) { next = { kind: 'done', title: '装不了', text: e.message, bad: true } }
    if (s.ask?.mine === mine) s.ask = next
  }
  const look = (p, version, source, force = false) => run(p.name, () => reckon(`${p.title} ${version}`, () => manager.plan({ name: p.name, version, source, force })))
  // 勾了几个的，一张单子、确认一次、停一次
  const together = all => run('together', () => reckon(`选中的 ${all.length} 个`, () => { const [first, ...more] = all; return manager.plan({ ...first, more }) }))
  const install = (plan, title, does) => act(plan.name, title, does, `${title}${does}好了`, async () => {
    const last = await manager.install(plan)
    if (last.state === 'done') s.picked = Object.fromEntries(Object.entries(s.picked).filter(([, x]) => !plan.items.some(y => y.name === x.name))) // 没装的还勾着
    return last
  }, does === '安装' && !plan.more?.length)
  const remove = p => act(p.name, ` ${p.title} `, '卸掉', `${p.title} 卸掉了，数据还在`, () => manager.remove(p.name, p.title, s.also ? p.lone : []))
  const refresh = () => run('refresh', async () => {
    const before = (await manager.available()).at // 页面上记着的可能旧了，不能拿来比
    await manager.refresh()
    for (let n = 0; n < 20 && s.at === before; n++) { await wait(500); s.at = (await manager.available()).at }
  })

  // 贴链接：先取下来看是谁签的，再和别的一样看单子
  const paste = () => run('link', () => reckon('贴的链接', () => manager.link(s.url.trim()), true))
  // 改来源和作者，服务不停
  const shift = (busy, done, what, after) => run(busy, async () => {
    s.ask = null
    const last = await what()
    if (last.state === 'done') { say(done); after?.() } else ended('没有动', last.why, true)
  })
  const welcome = async () => {
    const { key } = s.ask, name = s.called.trim()
    let fine = false
    await shift('link', `登记了 ${name}`, () => manager.addAuthor({ name, key }), () => { s.called = ''; fine = true })
    if (fine) await paste()
  }

  const icon = p => h('span', { class: 'eave-icon', 'aria-hidden': true, innerHTML: p.icon || '<svg viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" d="M4 4h16v16H4z"/></svg>' })
  const button = (text, onClick, more = {}) => h('button', { type: 'button', disabled: !!s.busy, onClick, ...more }, text)
  const small = (text, bad) => text && h('small', { class: bad && 'eave-bad' }, text)
  const about = p => p.about && h('span', p.about)
  const name = p => h('div', { class: 'eave-name' }, [h('strong', p.title), ...(p.tags ?? []).map(t => h('i', { key: t }, t))])
  const kept = list => s.tag ? list.filter(p => p.tags?.includes(s.tag)) : list
  // 只看带某个标签的，再点一下放开
  const pick = list => {
    const all = [...new Set(list.flatMap(p => p.tags ?? []))]
    return all.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': '只看' }, all.map(t => button(t, () => { s.tag = s.tag === t ? '' : t; s.page = 1 }, { key: t, 'aria-pressed': s.tag === t, disabled: false })))
  }
  // 不能停的也画开关，灰着，旁边写为什么
  const held = p => p.fixed ? '后台离不开它，不能停' : p.on && p.users.length ? `${p.users.map(title).join('、')} 要用它，不能停` : ''
  const toggle = p => h('input', {
    type: 'checkbox', role: 'switch', checked: p.on, disabled: !!held(p) || !!p.why || (!!s.busy && s.turning !== p.name), 'aria-label': p.title, 'aria-busy': s.turning === p.name || undefined,
    'aria-describedby': held(p) ? `eave-held-${p.name}` : undefined, onClick: e => { e.preventDefault(); turn(p) }
  })
  const find = hint => h('label', { class: 'eave-find' }, [h('span', '找插件'), h('input', { type: 'search', value: s.find, placeholder: hint, onInput: e => { s.find = e.target.value; s.page = 1 } })])
  // 一页页看。第几页记在 s 里，去了别的页面再回来还在这一页
  let top
  const flip = to => { s.page = to; s.ask = null; nextTick(() => { top?.focus({ preventScroll: true }); top?.scrollIntoView({ block: 'start' }) }) }
  const pages = (list, line) => {
    const { pages, now, rows } = paged(list, s.page, s.size)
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
  const when = at => new Date(at * 1000).toLocaleString('zh-CN', { timeZone: host.zone, month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' })
  const state = x => ({ ok: '连得上', off: '停用着', bad: '没有看成' })[x.state] + (x.at ? `，上次看到是 ${when(x.at)}` : '')
  const news = v => h('div', { class: 'eave-news' }, [h('b', v.version), h('pre', v.notes)])
  // 来源给人看的名字，去掉了的来源只剩代号
  const from = name => s.sources.find(x => x.name === name)?.title ?? name
  const title = name => s.plugins.find(p => p.name === name)?.title ?? name

  // 弹窗里放什么。点了安装、更新、卸掉，什么都还没动，要在这里确认；算单子、正在装、装好没有，也在这里说
  const plan = () => {
    const { plan, link } = s.ask, able = Object.values(plan.able ?? {}).flat(), up = plan.items.every(x => x.from), does = up ? '更新' : '安装'
    const asked = [plan, ...plan.more ?? []].map(x => x.name), main = plan.items.find(x => x.name === plan.name), many = asked.length > 1 && `这 ${asked.length} 个插件`
    const skipped = x => updates(s.plugins, s.list).find(u => u.name === x.name && u.version === x.version)?.skipped ?? [x]
    return {
      title: many ? `${does}${many}？` : `${does} ${main.title} ${main.version}？`, lead: `还没开始，点“确认${does}”才会动。`,
      yes: plan.items.length > 1 ? `确认${does}，一共 ${plan.items.length} 个` : `确认${does}`, go: () => install(plan, many || ` ${main.title} `, does),
      body: [
        plan.by && h('p', [h('b', `${plan.by.name} 签的名`), ' ', small(`指纹 ${plan.by.mark}`)]),
        plan.by && able.length > 0 && small(`用到的能力：${[...new Set(able)].map(c => s.names[c] ?? c).join('、')}`),
        h('p', up ? '会先备份，停几秒；不行就自动退回。' : '装上以后就在这台服务器上跑，看得到全部数据，只装信得过的。会先备份，停几秒；不行就自动退回。'),
        plan.versions.length > 0 && h('div', { class: 'eave-bad' }, [h('b', '版本没有对上，这是强制加载：'), ...plan.versions.map(f => h('div', f)), h('div', '起不来会退回现在的样子。插件或框架换了版本，要重新确认。')]),
        plan.stops.length > 0 && h('div', { class: 'eave-bad' }, [h('b', `换了以后这 ${plan.stops.length} 个会先停着，数据不动，等有支持的新版：`), ...plan.stops.map(x => h('div', x.because ? `${x.title}：因为 ${title(x.because)} 停了` : `${x.title}：${x.why}`))]),
        plan.unsure.length > 0 && small(`没写明支不支持：${plan.unsure.join('、')}。哪个起不来，就整组退回，不换框架`),
        plan.opens.length > 0 && h('p', `${plan.opens.map(x => x.title).join('、')} 停用着，会先打开。`),
        h('ol', { class: 'eave-plan' }, plan.items.map(x => h('li', { key: x.name }, [
          h('div', [h('b', x.title), ` ${x.from ? `${x.from} → ${x.version}` : x.version}`, h('small', ` 来自 ${from(x.source)}`)]),
          !asked.includes(x.name) && [!x.from && small(x.about), small(x.why)],
          x.essential && small(x.now_essential ? '从这一版起，它坏了后台会停' : '它坏了，后台会停', true),
          // 头一回装的，更新内容在后面那一页写着，贴链接的没有那一页
          ...(x.from ? skipped(x) : link ? [x] : []).map(news)
        ]))),
        plan.suggests.length > 0 && small(`一起装更好：${plan.suggests.join('、')}`)
      ]
    }
  }
  const popup = {
    look: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, '正在核对，马上让你确认。')], no: '先不' }),
    plan,
    out: () => {
      const p = s.ask.plugin
      return {
        title: `卸掉 ${p.title}？`, lead: '还没开始，点“确认卸掉”才会动。', yes: '确认卸掉', go: () => remove(p),
        body: [
          h('p', '卸掉以后数据和设置都留着，重新装上接着用。'),
          p.lone.length > 0 && h('label', { class: 'eave-also' }, [h('input', { type: 'checkbox', checked: s.also, onChange: e => { s.also = e.target.checked } }), ` 当初顺带装上的 ${p.lone.map(title).join('、')} 没人用了，一起卸掉`])
        ]
      }
    },
    drop: () => ({ title: `去掉 ${s.ask.title}？`, body: [h('p', s.ask.what)], yes: '确认去掉', go: s.ask.go }),
    stranger: () => ({
      title: '还不认识这个作者', body: [h('p', s.ask.why), h('p', '登记以后，这个人签过名的插件都能装。先找本人核对指纹。'), field('起个名字', s.called, v => { s.called = v }, { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' })],
      yes: '登记这个作者', go: welcome
    }),
    busy: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, '后台会停几秒，好了在这里告诉你。')], no: '收起' }),
    done: () => ({ title: s.ask.title, bad: s.ask.bad, body: [h('p', { role: 'status' }, s.ask.text)], no: '知道了',
      ...(s.ask.fresh && settable(s.ask.fresh) ? { yes: '去设置', go: () => { const { fresh } = s.ask; s.ask = null; nextTick(() => options.settings(fresh)) } } : {}) })
  }
  let dialog
  const pop = () => {
    const it = s.ask && popup[s.ask.kind]?.()
    return h('dialog', {
      class: 'eave-dialog', 'aria-labelledby': 'eave-dialog-title', ref: el => { dialog = el },
      onKeydown: e => e.stopPropagation(), // 弹窗开着，站点的快捷键别跟着动
      onClose: () => { if (!dialog?.open && s.ask && !s.away) s.ask = null }
    }, it && h('form', { onSubmit: e => { e.preventDefault(); it.go?.() } }, h('div', { class: 'eave-sheet' }, [
      h('h2', { id: 'eave-dialog-title', class: it.bad && 'eave-bad' }, it.title),
      h('div', { class: 'eave-body', tabindex: 0 }, [it.lead && h('p', h('b', it.lead)), ...it.body]),
      h('div', { class: 'eave-foot' }, [
        button(it.no ?? '先不', () => { s.ask = null }, { disabled: false, class: s.ask.kind === 'done' && !it.yes && 'eave-main' }),
        it.yes && h('button', { class: 'eave-main', disabled: !!s.busy }, it.yes)
      ])
    ])))
  }
  const row = p => {
    const up = updates(s.plugins, s.list).find(u => u.name === p.name)
    return h('li', { key: p.name, class: { off: !p.on || p.why } }, [
      icon(p),
      h('div', { class: 'eave-what' }, [
        name(p), about(p), h('small', [p.version, p.here ? ` · 来自 ${from(p.source)}` : ' · 自带', p.auto ? ' · 顺带装上的' : '', p.on ? '' : ' · 已停用']),
        p.why && small(p.because ? `没有启动，因为 ${title(p.because)} 没启动` : `没有启动：${p.why}`, true),
        p.forced && small('强制加载着，版本没有对上', true),
        held(p) && h('small', { id: `eave-held-${p.name}` }, held(p)),
        s.failed?.name === p.name && h('small', { class: 'eave-bad', role: 'alert' }, `没有${p.on ? '停用' : '打开'}：${s.failed.why}`),
        up && h('small', { class: 'eave-up' }, `有新版 ${up.version}`)
      ]),
      s.busy === p.name && !s.turning ? h('span', { class: 'eave-busy', role: 'status' }, '正在处理') : (settable(p.name) || may && (up || (p.here && !p.fixed))) && h('div', { class: 'eave-acts' }, [
        may && up && button('更新', () => look(p, up.version, up.source), { class: 'eave-main' }),
        settable(p.name) && button('设置', () => options.settings(p.name), { 'aria-label': `设置 ${p.title}` }),
        may && p.here && !p.fixed && button('卸掉', () => { s.also = true; s.ask = { kind: 'out', plugin: p } }, { disabled: !!s.busy || p.users.length > 0 })
      ]),
      toggle(p)
    ])
  }
  const linked = () => h('div', { class: 'eave-link' }, form(s.busy === 'link' ? '正在看' : '看看', paste, [field('贴链接安装', s.url, v => { s.url = v }, { type: 'url', pattern: 'https://.*', placeholder: '.eave 文件或 GitHub 发布页' })]))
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
    if (!have) return p.problems.length ? { text: '装不上', bad: true } : { text: p.version }
    return updates([have], s.list).some(u => u.source === p.source) ? { text: '有新版', up: true } : { text: have.here || have.core ? '装好了' : '自带', have }
  }
  // 列表里就能装。要强制的不在这里装，点进去看清楚
  const ready = p => {
    const at = standing(p), up = at.up && updates(s.plugins.filter(x => x.name === p.name), s.list)[0]
    return at.have || at.bad || !up && p.versions.length ? null : { name: p.name, version: up?.version ?? p.version, source: p.source, up: !!up }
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
      h('span', { class: 'eave-name' }, (p.tags ?? []).map(t => h('i', { key: t }, t)))
    ]), can && h('div', { class: 'eave-do' }, [
      h('label', [h('input', { type: 'checkbox', checked: on, disabled: !!s.busy || !on && Object.keys(s.picked).length >= 20, 'aria-label': `选上 ${p.title}`, onChange: () => choose(p, can) }), ' 选上']),
      button(can.up ? '更新' : '安装', () => look(p, can.version, can.source), { 'aria-label': `${can.up ? '更新' : '安装'} ${p.title}` })
    ])])
  }
  const wants = p => {
    const say = list => list.map(c => s.names[c] ?? c).join('、')
    const needs = p.depends.map(line => {
      const project = line.split(/[\s<>=!~]/)[0], mine = s.plugins.find(x => x.project === project)
      return h('li', { key: line }, [mine?.title ?? s.list.find(x => x.project === project)?.title ?? project, small(mine ? '装着' : '会一起装')])
    })
    const line = (what, text) => text && [h('dt', what), h('dd', text)]
    return h('dl', [
      line('一定要用', say(p.needs)), line('有就用上', say(p.uses)), line('给别的插件用', say(p.provides)), line('依赖', needs.length > 0 && h('ul', needs)),
      line('项目', p.project)
    ])
  }
  const detail = all => {
    const p = best(all), at = standing(p), stuck = p.problems.length > 0, now = [...all].sort((a, b) => newer(b.version, a.version)), [first, ...rest] = now
    const have = s.plugins.find(x => x.name === p.name), up = at.up && updates([have], s.list)[0]
    return h('article', { class: 'eave-detail', ref: el => { top = el }, tabindex: -1, 'aria-label': p.title }, [
      button('回到市场', close),
      h('header', [icon(p), h('div', { class: 'eave-what' }, [h('h2', p.title), about(p), p.tags?.length > 0 && h('div', { class: 'eave-name' }, p.tags.map(t => h('i', { key: t }, t))), small(`${p.version} · ${from(p.source)}`)]),
        s.busy === p.name ? h('span', { class: 'eave-busy', role: 'status' }, '正在处理') : have && !up ? h('span', { class: 'eave-busy' }, at.text)
          : may && button(up ? '更新' : !stuck && p.versions.length ? '强制安装' : '安装', () => look(p, up?.version ?? p.version, p.source, !up && !stuck && p.versions.length > 0), { class: 'eave-main', disabled: !!s.busy || stuck }),
        have && settable(p.name) && button('设置', () => options.settings(p.name))]),
      ...p.problems.map(w => small(`装不上：${w}`, true)), ...p.versions.map(w => small(`版本对不上：${w}`, true)),
      shots(p).length > 0 && h('div', { class: 'eave-shots', tabindex: 0, role: 'group', 'aria-label': '截图' }, shots(p).map((x, n) => image(x, { alt: `${p.title}的截图 ${n + 1}` }))),
      h('h3', '更新内容'), news(first),
      rest.length > 0 && h('details', [h('summary', `以前的 ${rest.length} 版`), ...rest.map(news)]),
      h('h3', '能力和依赖'), wants(p)
    ])
  }
  const shop = () => {
    const live = s.sources.filter(x => x.state !== 'off'), one = live.find(x => x.name === s.from)
    const every = s.list.filter(p => p.name !== 'eavekit' && p.name !== 'manager' && (!one || p.source === one.name))
    const seen = every.filter(p => key(p) === s.open)
    if (seen.length) return [detail(seen)]
    const chosen = Object.values(s.picked)
    const found = kept(search(every, s.find, s.names)), cards = [...new Set(found.map(key))].map(k => best(found.filter(p => key(p) === k)))
    cards.sort((a, b) => !!s.plugins.find(x => x.name === a.name) - !!s.plugins.find(x => x.name === b.name))
    const only = (text, name) => button(text, () => { Object.assign(s, { from: name, tag: '', page: 1, ask: null }) }, { key: name, 'aria-pressed': (one?.name ?? '') === name, disabled: false })
    return [
      find('名字、简介、标签或能力，例如 寄邮件'),
      live.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': '来源' }, [only('全部来源', ''), ...live.map(x => only(from(x.name), x.name))]),
      one && h('p', { class: ['eave-state', { 'eave-bad': one.state === 'bad' }] }, state(one)),
      pick(every),
      cards.length ? h('div', { class: 'eave-market' }, pages(cards, card)) : h('p', s.list.length ? '没有找到。' : '来源里还没有插件。'),
      chosen.length > 0 && h('div', { class: 'eave-chosen', role: 'group', 'aria-label': '选中的' }, [
        h('span', { role: 'status' }, `选了 ${chosen.length} 个`), button('不选了', () => { s.picked = {} }), button('一起装', () => together(chosen), { class: 'eave-main' })
      ]),
      s.sources.length > 0 && may && linked()
    ]
  }
  const here = () => {
    const found = kept(search(ordered(s.plugins), s.find))
    return [find('名字、简介或标签'), pick(s.plugins), found.length || !s.plugins.length ? pages(found, row) : h('p', '没有找到。')]
  }
  // GitHub 那一行：贴链接装的从那里下，能选走哪条线路
  const speed = n => n == null ? '' : n < 1 ? '没连上' : n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB/s` : `${(n / 1048576).toFixed(1)} MB/s`
  const github = () => {
    const { mirror, at, lines, can_test } = s.github, now = lines.find(x => x.id === mirror), fast = lines.reduce((a, b) => (b.speed ?? 0) > (a?.speed ?? 0) ? b : a, null)
    const says = mirror === 'auto' ? `自动${fast ? `，最快的是 ${fast.name}，${speed(fast.speed)}` : '挑最快的'}` : now ? `只走 ${now.name}` : `只走 ${mirror}，它不在名单里了，要换一条`
    return h('li', { key: 'github /' }, [
      h('div', { class: 'eave-what' }, [h('strong', 'GitHub'), small('贴链接装的插件'), small(`线路：${says}`, mirror !== 'auto' && !now)]),
      may && h('div', { class: 'eave-acts' }, button('换线路', () => { s.ask = s.ask?.kind === 'line' ? null : { kind: 'line' }; s.line = mirror }, { 'aria-expanded': s.ask?.kind === 'line' })),
      s.ask?.kind === 'line' && h('form', { class: 'eave-ask', onSubmit: e => { e.preventDefault(); shift('line', 'GitHub 的线路换好了', () => manager.line(s.line)) } }, [
        h('fieldset', { class: 'eave-lines', disabled: !!s.busy }, [h('legend', 'GitHub 走哪条线路'), ...[{ id: 'auto', name: '自动' }, ...lines].map(x => h('label', { key: x.id }, [
          h('input', { type: 'radio', name: 'eave-line', value: x.id, checked: s.line === x.id, onChange: () => { s.line = x.id } }), h('span', x.name), x.id === 'auto' ? small('挑最快的') : small(speed(x.speed), x.speed === 0)
        ]))]),
        at > 0 && small(`${when(at)} 从服务器测的`),
        h('div', [
          h('button', { class: 'eave-main', disabled: !!s.busy }, '用这条'),
          can_test && button(s.busy === 'line-test' ? '正在测' : '再测一遍', () => run('line-test', async () => {
            const last = await manager.testLines()
            say(last.state === 'done' ? '测好了' : `没有测：${last.why}`, last.state !== 'done')
          })),
          button('先不', () => { s.ask = null })
        ])
      ])
    ])
  }
  const sources = () => {
    const drop = (title, what, go) => h('div', { class: 'eave-acts' }, button('去掉', () => { s.ask = { kind: 'drop', title, what, go } }))
    const add = () => shift('add', `加了来源 ${s.shop.name.trim()}`, () => manager.addSource({ name: s.shop.name.trim(), url: s.shop.url.trim(), key: s.shop.key.trim() }), () => { s.shop = { name: '', url: '', key: '' } })
    const set = k => v => { s.shop[k] = v }
    return [
      h('ul', { class: 'eave-from' }, s.sources.map(x => h('li', { key: x.name, class: { off: x.state === 'off' } }, [
        h('div', { class: 'eave-what' }, [
          h('strong', from(x.name)), h('small', x.url || '服务器上的文件夹'), small(state(x), x.state === 'bad'), x.why && small(x.why, true), small(`公钥指纹 ${x.mark}`)
        ]),
        may && !x.written && drop(`来源 ${from(x.name)}`, '从这里装的插件还在，只是看不到新版。它的作者还留在下面，不想再认就也去掉。', () => shift('drop', `来源 ${from(x.name)} 去掉了`, () => manager.removeSource(x.name))),
        h('input', {
          type: 'checkbox', role: 'switch', checked: x.state !== 'off', disabled: !may || (!!s.busy && s.busy !== `source ${x.name}`), 'aria-label': `来源 ${from(x.name)}`, 'aria-busy': s.busy === `source ${x.name}` || undefined,
          onClick: e => { e.preventDefault(); const on = x.state === 'off'; shift(`source ${x.name}`, `来源 ${from(x.name)} ${on ? '打开' : '停用'}了`, () => manager.turnSource(x.name, on, from(x.name))) }
        })
      ])).concat(s.github?.lines.length ? [github()] : [])),
      may && h('div', { class: 'eave-add' }, [h('h3', '加一个来源'), form(s.busy === 'add' ? '正在加' : '加上', add, [
        field('名字', s.shop.name, set('name'), { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' }),
        field('地址', s.shop.url, set('url'), { type: 'url', pattern: 'https://.*', placeholder: 'https://' }),
        field('发布的人给的公钥', s.shop.key, set('key'), { pattern: '[A-Za-z0-9+/]{43}=' })
      ])]),
      s.authors.length > 0 && h('h3', '认得的作者'),
      s.authors.length > 0 && h('ul', { class: 'eave-from' }, s.authors.map(x => h('li', { key: x.mark }, [
        h('div', { class: 'eave-what' }, [h('strong', x.name), small(`公钥指纹 ${x.mark}`)]),
        may && !x.used && drop(`作者 ${x.name}`, '这个人签的插件，装着的还在，新的不能装了。', () => shift('drop', `不再认 ${x.name}`, () => manager.removeAuthor(x)))
      ])))
    ]
  }
  return {
    name: 'EavekitManager',
    setup() {
      const small = matchMedia('(max-width: 600px)'), fit = () => { s.size = small.matches ? 8 : 10 }
      fit()
      watch(() => !!s.ask && s.ask.kind !== 'line' && !s.away, on => { if (on && !dialog.open) dialog.showModal(); else if (!on && dialog.open) dialog.close() }, { flush: 'post' })
      onMounted(() => { gone = false; small.addEventListener('change', fit); load().catch(e => say(e.message, true)) })
      onBeforeUnmount(() => { gone = true; small.removeEventListener('change', fit) })
      const tab = (text, name) => button(text, () => { Object.assign(s, { tab: name, ask: null, tag: '', find: '', page: 1, open: '' }); say('') }, { 'aria-pressed': s.tab === name, disabled: false })
      return () => h('section', { class: 'eave-manager' }, [
        h('nav', [tab('装着的', 'here'), s.can && tab('市场', 'shop'), s.can && s.sources.length > 0 && tab('来源', 'sources'), s.can && button(s.busy === 'refresh' ? '正在看' : '看看有没有新的', refresh, { class: 'eave-look' })]),
        h('p', { class: ['eave-said', { 'eave-bad': s.wrong }], role: 'status' }, s.said),
        ...(s.tab === 'sources' ? [] : s.bad).map(b => h('p', { class: 'eave-bad' }, b)),
        ...{ here, shop, sources }[s.tab](),
        pop()
      ])
    }
  }
}
