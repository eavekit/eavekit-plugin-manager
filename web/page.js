// 现成的管理页，颜色跟着站点的变量走，见 page.css。站点可以不用它，自己照 index.js 写。
import { h, nextTick, reactive, watch } from 'vue'
import { called, createManager, languages, marks, newer, ordered, paged, readSource, search, updates } from './index.js'
import { inZone, page, stamp } from './parts.js'
import { words } from './text.js'

const LINK = '链接' // i18n: 后端存着的来源名

export const createPage = (host, options = {}) => {
  inZone(host)
  const t = words(host)
  // 站点自己的验证窗口可能被这里的弹窗盖住，验证的时候先让开
  const verify = host.verify && (async what => { s.away = true; try { return await host.verify(what) } finally { s.away = false } })
  const manager = createManager({ api: host.api, verify, get lang() { return host.lang } }, options)
  const may = host.can?.('manager:install') ?? true
  const s = reactive({ away: false, spent: 0, picked: {}, tab: 'here', plugins: [], gone: [], purge: false, can: false, list: [], bad: [], names: {}, at: 0, busy: '', ask: null, find: '', tag: '', tongue: '', page: 1, also: true, turning: '', failed: null, sources: [], authors: [], from: '', url: '', called: '', open: '', back: 0, lost: {}, credits: {}, tags: {}, given: '', github: null, line: '', shop: { name: '', url: '', key: '' } })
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
    const own = gone.map(p => ({ notes: '', suggests: [], ...p, source: '', problems: [], versions: [], own: true, languages: there.plugins.find(x => x.name === p.name && x.version === p.version)?.languages }))
    // 装着的，官方清单里有的，标签、作者和其他语言都照清单，和市场里一样
    const told = p => { const c = there.credits?.[p.name]; return c ? { ...p, authors: c.authors, ...c.tags && { tags: c.tags, i18n: p.i18n ?? c.i18n } } : p }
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
    if (last.left) { await options.changed?.(); ended(t('done.left'), t('done.leftWhy', { why: last.left }), true) } else if (last.state === 'done') { await options.changed?.(); ended(good, t('done.fine', { n: last.stopped })) } else if (last.state === 'refused') ended(bad, t('done.refused', { why: last.why }), true)
    else ended(bad, last.back ? last.restored ? t('done.restored', { why: last.why }) : t('done.back', { why: last.why }) : t('done.stuck', { why: last.why }), true)
  }
  // 设置的表单是站点的，这里只放一个按钮。站点没给，或者这个插件没有设置，就不放。每次画的时候都重新问
  const settable = name => !!options.settings && !!options.settable?.(name)
  // 做到哪一步、用了几秒。后台停着的那几秒问不到，照最后听到的那一步接着数
  const STEPS = ['check', 'stop', 'backup', 'upgrade', 'restart']
  const clock = () => {
    const mine = s.ask, began = Date.now(), tick = () => { if (!gone && s.ask === mine) { s.spent = Math.round((Date.now() - began) / 1000); setTimeout(tick, 1000) } }
    tick()
  }
  const progress = last => { if (s.ask?.kind === 'busy' && last.step) Object.assign(s.ask, { step: last.step, usual: last.usual ?? {} }) }
  const lasted = () => {
    const usual = Math.round(Object.values(s.ask.usual ?? {}).reduce((a, b) => a + b, 0))
    return h('p', { class: 'eave-spent', 'aria-hidden': true }, usual > s.spent ? t('spent.of', { n: s.spent, usual }) : t('spent', { n: s.spent }))
  }
  // 真的动手：弹窗换成“正在”，做完在同一个弹窗里说结果。中途收起了，有结果时再弹出来。does 是 install、update 或 remove，n 是一共几个
  const act = (name, { title, n = 1 }, does, good, what, one) => run(name, async () => {
    const bad = t(`failed.${does}`, { title, n })
    s.ask = { kind: 'busy', title: t(`doing.${does}`, { title, n }), step: '', usual: {} }
    clock()
    try { await told(good, bad, await what(progress)) } catch (e) { ended(bad, e.message, true) }
    if (one && !s.ask.bad) s.ask.fresh = name // 只装了一个的，接着就能去设置
  })
  // 开关等真的改好了才拨过去，没成就弹回来，原因写在那一行：手机上往下翻了，看不到最上面那句
  const turn = p => run(p.name, async () => {
    const also = p.on ? p.along ?? [] : [], all = list([p.title, ...also.map(title)])
    Object.assign(s, { ask: null, turning: p.name, failed: null })
    try {
      await manager.turn(p.name, !p.on, all, also)
      await options.changed?.()
      await load()
      say(p.on ? t('turned.off', { plugins: all }) : t('turned.on', { plugins: all }))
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
    const mine = Symbol('plan')
    let next
    s.ask = { kind: 'look', title, mine }
    clock()
    try {
      const plan = await what()
      next = plan.state !== 'refused' ? { kind: 'plan', plan, link } : plan.author ? { ...plan.author, kind: 'stranger', why: plan.why, again } : { kind: 'done', title: t('cannot'), text: plan.why, bad: true }
    } catch (e) { next = { kind: 'done', title: t('cannot'), text: e.message, bad: true } }
    if (s.ask?.mine !== mine) return
    s.ask = next
    if (next.kind === 'stranger') s.called = next.authors?.[0] ?? ''
  }
  const look = (p, version, source, force = false) => run(p.name, () => reckon(`${p.title} ${version}`, () => manager.plan({ name: p.name, version, source, force }), false, () => look(p, version, source, force)))
  // 勾了几个的，一张单子、确认一次、停一次
  const together = all => run('together', () => reckon(t('chosen.title', { n: all.length }), () => { const [first, ...more] = all; return manager.plan({ ...first, more }) }, false, () => together(all)))
  const install = (plan, title, n, does) => act(plan.name, { title, n }, does, t(`did.${does}`, { title, n }), async seen => {
    const last = await manager.install(plan, seen)
    if (last.state === 'done') s.picked = Object.fromEntries(Object.entries(s.picked).filter(([, x]) => !plan.items.some(y => y.name === x.name))) // 没装的还勾着
    return last
  }, does === 'install' && n === 1)
  const remove = p => {
    const { also, purge } = s
    return act(p.name, p, 'remove', purge ? t('did.purge', { title: p.title }) : t('did.remove', { title: p.title }), seen => manager.remove(p.name, p.title, also ? p.lone : [], seen, purge))
  }
  // 卸掉的内置插件，装回来不用下载
  const bring = p => act(p.name, p, 'install', t('did.install', { title: p.title, n: 1 }), seen => manager.bring(p.name, p.title, seen), true)
  const refresh = () => run('refresh', async () => {
    const before = (await manager.available()).at // 页面上记着的可能旧了，不能拿来比
    await manager.refresh()
    for (let n = 0; n < 20 && s.at === before; n++) { await wait(500); s.at = (await manager.available()).at }
  })

  // 贴命令或链接：先取下来看是谁签的，再和别的一样看单子
  const paste = () => run('link', () => reckon(t('link.title'), () => manager.link(s.url.trim()), true, paste))
  // 改来源和作者，服务不停
  const shift = (busy, done, what, after) => run(busy, async () => {
    s.ask = null
    const last = await what()
    if (last.state === 'done') { say(done); after?.() } else ended(t('done.nothing'), last.why, true)
  })
  const welcome = async () => {
    const { key, again, shop, drop } = s.ask, name = s.called.trim()
    let fine = false
    await shift('link', t('author.trusted', { name }), () => manager.welcome({ name, key, shop, drop }), () => { s.called = ''; fine = true })
    if (fine) await again?.()
  }

  const icon = p => h('span', { class: 'eave-icon', 'aria-hidden': true, innerHTML: p.icon || '<svg viewBox="0 0 24 24"><path fill="none" stroke="currentColor" stroke-width="2" d="M4 4h16v16H4z"/></svg>' })
  const button = (text, onClick, more = {}) => h('button', { type: 'button', disabled: !!s.busy, onClick, ...more }, text)
  const small = (text, bad) => text && h('small', { class: bad && 'eave-bad' }, text)
  const list = all => t('list', { all })
  // 标签存着的是中文，英文名在标签表里
  const label = x => s.tags[x]?.[host.lang] ?? x
  const tagged = p => (p.tags ?? []).map(x => h('i', { key: x }, label(x)))
  const about = p => p.about && h('span', p.about)
  const name = (p, c) => h('div', { class: 'eave-name' }, [h('strong', p.title), passed(c), ...tagged(p)])
  // 谁写的、源码在哪、从哪个更新源装。只是链接，不去问 GitHub。官方清单里没有的，都是插件自己写的，要说明
  const away = (text, href) => h('a', { href, target: '_blank', rel: 'noopener noreferrer' }, text)
  const people = all => all?.length ? all.flatMap((x, n) => [n ? t('list.mark') : '', away(x, `https://github.com/${encodeURIComponent(x)}`)]) : [t('author.none')]
  const code = c => c.repository && away(c.repository.replace('https://github.com/', ''), c.repository)
  const credited = p => s.credits[p.name] ?? { authors: [], repository: '' }
  const own = c => c.kind === 'other' || c.listed === false && c.authors?.length > 0
  const by = c => c && h('small', { class: 'eave-by' }, [t('by'), ...people(c.authors), ...code(c) ? [' · ', t('code'), code(c)] : [], own(c) && ` ${t('by.own')}`])
  // 只有官方签名清单里的才有，后台照签名的公钥判断，插件和别的来源写什么都不算
  const passed = c => c?.kind === 'official' && h('b', { class: 'eave-passed', title: t('passed.why') }, t('passed'))
  const kept = list => s.tag ? list.filter(p => p.tags?.includes(s.tag)) : list
  // 只看带某个标签的，再点一下放开
  const pick = list => {
    const all = marks(list, s.tags)
    return all.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': t('tags.label') }, all.map(x => button(label(x), () => { s.tag = s.tag === x ? '' : x; s.page = 1 }, { key: x, 'aria-pressed': s.tag === x, disabled: false })))
  }
  // 只看界面有某种语言的，可以和搜索、标签一起用。都是同一种语言，或者清单没写，就不放
  const speaks = list => {
    const all = languages(list)
    return all.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': t('languages.label') }, all.map(x => button(called(x), () => { s.tongue = s.tongue === x ? '' : x; s.page = 1 }, { key: x, lang: x, 'aria-pressed': s.tongue === x, disabled: false })))
  }
  // 不能停的也画开关，灰着，旁边写为什么。旧版后台不说 along，有插件依赖的照旧不给停
  const held = p => p.fixed || p.needed ? t('held', { why: p.needed || t('held.core') }) : p.on && p.keeps?.length ? t('held.keeps', { plugins: p.keeps.map(title) })
    : p.on && p.users.length && !p.along ? t('held.users', { plugins: p.users.map(title) }) : ''
  const noted = p => held(p) || (p.on && p.users.length ? t('held.first', { plugins: p.users.map(title) }) : '')
  const toggle = p => h('input', {
    type: 'checkbox', role: 'switch', checked: p.on, disabled: !!held(p) || !!p.why || (!!s.busy && s.turning !== p.name), 'aria-label': p.title, 'aria-busy': s.turning === p.name || undefined,
    'aria-describedby': noted(p) ? `eave-held-${p.name}` : undefined, onClick: e => { e.preventDefault(); flick(p) }
  })
  const find = hint => h('label', { class: 'eave-find' }, [h('span', t('find')), h('input', { type: 'search', value: s.find, placeholder: hint, onInput: e => { s.find = e.target.value; s.page = 1 } })])
  // 一页页看。第几页记在 s 里，去了别的页面再回来还在这一页
  let top
  const flip = to => { s.page = to; s.ask = null; nextTick(() => { top?.focus({ preventScroll: true }); top?.scrollIntoView({ block: 'start' }) }) }
  const pages = (list, line) => {
    const { pages, now, rows } = paged(list, s.page, 10)
    return [
      h('ul', { ref: el => { top = el }, tabindex: -1, 'aria-label': pages > 1 ? t('pages.at', { now, pages }) : undefined }, rows.map(line)),
      pages > 1 && h('nav', { class: 'eave-pages', 'aria-label': t('pages') }, [
        button(t('pages.back'), () => flip(now - 1), { disabled: now === 1 }),
        h('span', `${now} / ${pages}`),
        button(t('pages.next'), () => flip(now + 1), { disabled: now === pages })
      ])
    ]
  }
  const field = (label, value, onInput, more = {}) => h('label', { class: 'eave-find' }, [h('span', label), h('input', { value, onInput: e => onInput(e.target.value), autocomplete: 'off', autocapitalize: 'off', spellcheck: false, required: true, ...more })])
  const form = (yes, go, inside) => h('form', { onSubmit: e => { e.preventDefault(); go() } }, [...inside, h('div', [h('button', { class: 'eave-main', disabled: !!s.busy }, yes)])])
  const when = at => stamp(at * 1000)
  const state = x => x.at ? t('state.at', { state: t(`state.${x.state}`), at: when(x.at) }) : t(`state.${x.state}`)
  const news = v => h('div', { class: 'eave-news' }, [h('b', v.version), h('pre', v.notes)])
  // 来源给人看的名字，去掉了的来源只剩代号
  const from = name => s.sources.find(x => x.name === name)?.title ?? (name === LINK ? t('source.link') : name)
  const title = name => s.plugins.find(p => p.name === name)?.title ?? name

  const needed = all => list(all.map(x => { const project = x.split(/[\s<>=!~]/)[0]; return s.plugins.find(p => p.project === project)?.title ?? s.list.find(p => p.project === project)?.title ?? project })) || t('none')

  // 弹窗里放什么。点了安装、更新、卸掉，什么都还没动，要在这里确认；算单子、正在装、装好没有，也在这里说
  const plan = () => {
    const { plan, link } = s.ask, able = Object.values(plan.able ?? {}).flat(), does = plan.items.every(x => x.from) ? 'update' : 'install'
    const asked = [plan, ...plan.more ?? []].map(x => x.name), main = plan.items.find(x => x.name === plan.name), n = asked.length
    const skipped = x => updates(s.plugins, s.list).find(u => u.name === x.name && u.version === x.version)?.skipped ?? [x]
    return {
      title: t(`ask.${does}`, { title: main.title, version: main.version, n }), lead: t(`lead.${does}`),
      yes: t(`yes.${does}`, { n: plan.items.length }), go: () => install(plan, main.title, n, does),
      body: [
        plan.by && h('p', [h('b', t('plan.signed', { name: plan.by.name })), ' ', small(t('mark', { mark: plan.by.mark }))]),
        plan.depends && small(t('plan.depends', { plugins: needed(plan.depends) })),
        plan.by && able.length > 0 && small(t('plan.able', { all: [...new Set(able)].map(c => s.names[c] ?? c) })),
        h('p', t(`plan.${does}`)),
        plan.versions.length > 0 && h('div', { class: 'eave-bad' }, [h('b', t('plan.force')), ...plan.versions.map(f => h('div', f)), h('div', t('plan.forceMore'))]),
        plan.stops.length > 0 && h('div', { class: 'eave-bad' }, [h('b', t('plan.stops', { n: plan.stops.length })), ...plan.stops.map(x => h('div', x.because ? t('plan.because', { title: x.title, other: title(x.because) }) : t('about', { title: x.title, why: x.why })))]),
        plan.unsure.length > 0 && small(t('plan.unsure', { plugins: plan.unsure })),
        plan.opens.length > 0 && h('p', t('plan.opens', { plugins: plan.opens.map(x => x.title) })),
        h('ol', { class: 'eave-plan' }, plan.items.map(x => h('li', { key: x.name }, [
          h('div', [h('b', x.title), ' ', passed(plan.credits?.[x.name]), ` ${x.from ? `${x.from} → ${x.version}` : x.version}`, h('small', ` ${t('from', { source: from(x.source) })}`)]),
          by(plan.credits?.[x.name]),
          !asked.includes(x.name) && [!x.from && small(x.about), small(x.why)],
          x.essential && small(x.now_essential ? t('plan.nowEssential') : t('plan.essential'), true),
          // 头一回装的，更新内容在后面那一页写着，贴链接的没有那一页
          ...(x.from ? skipped(x) : link ? [x] : []).map(news)
        ]))),
        plan.suggests.length > 0 && small(t('plan.suggests', { plugins: plan.suggests }))
      ]
    }
  }
  const popup = {
    look: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, t('looking')), s.spent > 1 && lasted()], no: t('cancel') }),
    plan,
    out: () => {
      const p = s.ask.plugin
      return {
        title: t('out.ask', { title: p.title }), lead: s.purge ? t('out.leadPurge') : t('out.lead'), yes: s.purge ? t('out.purge') : t('out.yes'), go: () => remove(p),
        body: [
          !s.purge && h('p', t('out.keep')), !p.here && h('p', t('out.again')),
          p.helps?.length > 0 && h('p', t('out.helps', { plugins: p.helps })),
          h('label', { class: 'eave-also' }, [h('input', { type: 'checkbox', checked: s.purge, onChange: e => { s.purge = e.target.checked } }), ` ${t('out.data')}`]),
          s.purge && h('p', { class: 'eave-bad', role: 'alert' }, t('out.gone', { plugins: [p.title, ...s.also ? p.lone.map(title) : []] })),
          p.lone.length > 0 && h('label', { class: 'eave-also' }, [h('input', { type: 'checkbox', checked: s.also, onChange: e => { s.also = e.target.checked } }), ` ${t('out.also', { plugins: p.lone.map(title) })}`])
        ]
      }
    },
    off: () => {
      const p = s.ask.plugin
      return {
        title: t('off.ask', { title: p.title }), lead: s.ask.again && t('off.again'), yes: t('off.yes'), go: () => turn(p),
        body: [h('p', t('off.along', { plugins: p.along.map(title) })), h('p', t('off.keep'))]
      }
    },
    bring: () => ({
      title: t('ask.install', { title: s.ask.plugin.title, version: s.ask.plugin.version, n: 1 }), lead: t('lead.install'), yes: t('yes.install', { n: 1 }), go: () => bring(s.ask.plugin),
      body: [h('p', t('bring.about'))]
    }),
    drop: () => ({ title: s.ask.title, body: [h('p', s.ask.what)], yes: s.ask.yes, go: s.ask.go }),
    stranger: () => ({
      title: s.ask.known ? t('stranger.known') : t('stranger.ask'), body: [
        h('p', s.ask.known ? t('stranger.knownWhy') : s.ask.why),
        s.ask.was?.length > 0 && h('p', { class: 'eave-bad', role: 'alert' }, [h('b', t('stranger.was', { was: s.ask.was, now: s.ask.mark })), s.ask.drop && h('p', t('stranger.drop'))]),
        h('dl', [
          ...s.ask.plugin ? [h('dt', t('word.plugin')), h('dd', `${s.ask.plugin.title} ${s.ask.plugin.version}`), h('dt', t('word.depends')), h('dd', needed(s.ask.plugin.depends))] : [],
          h('dt', t('word.author')), h('dd', [...people(s.ask.authors), ` ${t('by.own')}`]), ...s.ask.repository ? [h('dt', t('word.code')), h('dd', [code(s.ask)])] : [],
          ...s.ask.source ? [h('dt', t('word.source')), h('dd', from(s.ask.source))] : [], h('dt', t('word.mark')), h('dd', h('b', s.ask.mark))
        ]),
        h('p', h('b', t('stranger.danger'))), h('p', t('stranger.check')), h('p', t('stranger.after')), field(t('stranger.name'), s.called, v => { s.called = v }, { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' })],
      yes: s.ask.known ? t('source.add') : t('stranger.yes'), go: welcome
    }),
    busy: () => ({ title: s.ask.title, body: [h('p', { role: 'status' }, STEPS.includes(s.ask.step) ? t(`step.${s.ask.step}`) : t('busy')), lasted()], no: t('busy.close') }),
    done: () => ({ title: s.ask.title, bad: s.ask.bad, body: [h('p', { role: 'status' }, s.ask.text)], no: t('close'),
      ...(s.ask.fresh && settable(s.ask.fresh) ? { yes: t('settings'), go: () => { const { fresh } = s.ask; s.ask = null; nextTick(() => options.settings(fresh)) } } : {}) })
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
        button(it.no ?? t('cancel'), () => { s.ask = null }, { disabled: false, class: s.ask.kind === 'done' && !it.yes && 'eave-main' }),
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
        name(p, c), about(p), by(c), c.stranger && small(t('row.stranger'), true), h('small', [p.version, p.here ? t('from', { source: from(p.source) }) : t('row.own'), p.auto && t('row.auto'), !p.on && t('row.off')].filter(Boolean).join(' · ')),
        p.why && small(p.because ? t('row.because', { other: title(p.because) }) : t('row.broken', { why: p.why }), true),
        p.forced && small(t('row.forced'), true),
        noted(p) && h('small', { id: `eave-held-${p.name}` }, noted(p)),
        s.failed?.name === p.name && h('small', { class: 'eave-bad', role: 'alert' }, p.on ? t('row.offFailed', { why: s.failed.why }) : t('row.onFailed', { why: s.failed.why })),
        up && h('small', { class: 'eave-up' }, t('row.up', { version: up.version }))
      ]),
      s.busy === p.name && !s.turning ? h('span', { class: 'eave-busy', role: 'status' }, t('working')) : (settable(p.name) || may && (up || out(p))) && h('div', { class: 'eave-acts' }, [
        may && up && button(t('update'), () => look(p, up.version, up.source), { class: 'eave-main' }),
        settable(p.name) && button(t('settings'), () => options.settings(p.name), { 'aria-label': t('settings.of', { title: p.title }) }),
        may && out(p) && button(t('remove'), () => { Object.assign(s, { also: true, purge: false }); s.ask = { kind: 'out', plugin: p } }, { 'aria-label': t('remove.of', { title: p.title }), disabled: !!s.busy || p.users.length > 0 })
      ]),
      toggle(p)
    ])
  }
  const linked = () => h('div', { class: 'eave-link' }, form(s.busy === 'link' ? t('link.busy') : t('link.go'), paste, [field(t('link.label'), s.url, v => { s.url = v }, { maxlength: 2000, placeholder: 'eavekit install drive' })]))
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
    if (!have) return p.problems.length ? { text: t('at.bad'), bad: true } : { text: p.version }
    return updates([have], s.list).some(u => u.source === p.source) ? { text: t('at.up'), up: true } : { text: have.here || have.core ? t('at.here') : t('row.own'), have }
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
      p.authors && h('span', h('small', `${t('by')}${list(p.authors) || t('author.none')}`)),
      h('span', { class: 'eave-name' }, [passed(p), ...tagged(p)])
    ]), p.own && may && h('div', { class: 'eave-do' }, [h('small', t('row.own')), button(t('install'), () => { s.ask = { kind: 'bring', plugin: p } }, { 'aria-label': t('install.of', { title: p.title }) })]), can && h('div', { class: 'eave-do' }, [
      h('label', [h('input', { type: 'checkbox', checked: on, disabled: !!s.busy || !on && Object.keys(s.picked).length >= 20, 'aria-label': t('choose.of', { title: p.title }), onChange: () => choose(p, can) }), ` ${t('choose')}`]),
      button(can.up ? t('update') : t('install'), () => look(p, can.version, can.source), { 'aria-label': can.up ? t('update.of', { title: p.title }) : t('install.of', { title: p.title }) })
    ])])
  }
  const wants = p => {
    const say = all => list(all.map(c => s.names[c] ?? c))
    const needs = p.depends.map(line => {
      const project = line.split(/[\s<>=!~]/)[0], mine = s.plugins.find(x => x.project === project)
      return h('li', { key: line }, [mine?.title ?? s.list.find(x => x.project === project)?.title ?? project, small(mine ? t('at.here') : t('needs.too'))])
    })
    const line = (what, text) => text && [h('dt', what), h('dd', text)]
    return h('dl', [
      line(t('needs.must'), say(p.needs)), line(t('needs.may'), say(p.uses)), line(t('needs.gives'), say(p.provides)), line(t('word.depends'), needs.length > 0 && h('ul', needs)),
      line(t('word.project'), !p.authors && p.project)
    ])
  }
  const detail = all => {
    const p = best(all), at = standing(p), stuck = p.problems.length > 0, now = [...all].sort((a, b) => newer(b.version, a.version)), [first, ...rest] = now
    const have = s.plugins.find(x => x.name === p.name), up = at.up && updates([have], s.list)[0]
    return h('article', { class: 'eave-detail', ref: el => { top = el }, tabindex: -1, 'aria-label': p.title }, [
      button(t('detail.back'), close),
      h('header', [icon(p), h('div', { class: 'eave-what' }, [h('h2', p.title), about(p), (p.tags?.length > 0 || p.kind === 'official') && h('div', { class: 'eave-name' }, [passed(p), ...tagged(p)]), p.authors && by(p), small(`${p.version} · ${p.own ? t('row.own') : t('from', { source: from(p.source) })}`), p.languages?.length > 0 && small(t('languages', { all: list(p.languages.map(called)) }))]),
        s.busy === p.name ? h('span', { class: 'eave-busy', role: 'status' }, t('working')) : have && !up ? h('span', { class: 'eave-busy' }, at.text)
          : may && p.own ? button(t('install'), () => { s.ask = { kind: 'bring', plugin: p } }, { class: 'eave-main' }) : may && button(up ? t('update') : !stuck && p.versions.length ? t('detail.force') : t('install'), () => look(p, up?.version ?? p.version, p.source, !up && !stuck && p.versions.length > 0), { class: 'eave-main', disabled: !!s.busy || stuck }),
        have && settable(p.name) && button(t('settings'), () => options.settings(p.name))]),
      ...p.problems.map(w => small(t('detail.stuck', { why: w }), true)), ...p.versions.map(w => small(t('detail.versions', { why: w }), true)),
      shots(p).length > 0 && h('div', { class: 'eave-shots', tabindex: 0, role: 'group', 'aria-label': t('detail.shots') }, shots(p).map((x, n) => image(x, { alt: t('detail.shot', { title: p.title, n: n + 1 }) }))),
      ...p.own ? [] : [h('h3', t('detail.news')), news(first)],
      rest.length > 0 && h('details', [h('summary', t('detail.old', { n: rest.length })), ...rest.map(news)]),
      h('h3', t('detail.needs')), wants(p)
    ])
  }
  const shop = () => {
    const live = s.sources.filter(x => x.state !== 'off'), one = live.find(x => x.name === s.from)
    const every = s.list.filter(p => p.name !== 'eavekit' && p.name !== 'manager' && (!one || p.source === one.name))
    const seen = every.filter(p => key(p) === s.open)
    if (seen.length) return [detail(seen)]
    const chosen = Object.values(s.picked)
    // 语言每版可能不同，看卡片上显示的那一版
    const grouped = list => [...new Set(list.map(key))].map(k => best(list.filter(p => key(p) === k)))
    const cards = grouped(kept(search(every, s.find, s.names, s.tags))).filter(p => !s.tongue || p.languages?.includes(s.tongue))
    cards.sort((a, b) => !!s.plugins.find(x => x.name === a.name) - !!s.plugins.find(x => x.name === b.name))
    const only = (text, name) => button(text, () => { Object.assign(s, { from: name, tag: '', tongue: '', page: 1, ask: null }) }, { key: name, 'aria-pressed': (one?.name ?? '') === name, disabled: false })
    return [
      find(t('find.market')),
      live.length > 1 && h('div', { class: 'eave-tags', role: 'group', 'aria-label': t('word.source') }, [only(t('source.all'), ''), ...live.map(x => only(from(x.name), x.name))]),
      one && h('p', { class: ['eave-state', { 'eave-bad': one.state === 'bad' }] }, state(one)),
      pick(every),
      speaks(grouped(every)),
      cards.length ? h('div', { class: 'eave-market' }, pages(cards, card)) : h('p', { class: 'none' }, s.list.length ? t('none.match') : t('none.market')),
      chosen.length > 0 && h('div', { class: 'eave-chosen', role: 'group', 'aria-label': t('chosen') }, [
        h('span', { role: 'status' }, t('chosen.n', { n: chosen.length })), button(t('chosen.clear'), () => { s.picked = {} }), button(t('chosen.install'), () => together(chosen), { class: 'eave-main' })
      ]),
      s.sources.length > 0 && may && linked()
    ]
  }
  const here = () => {
    const found = kept(search(ordered(s.plugins), s.find, s.names, s.tags))
    if (!s.plugins.length) return [h('p', { class: 'none' }, t('none.here'))]
    return [find(t('find.here')), pick(s.plugins), found.length ? pages(found, row) : h('p', { class: 'none' }, t('none.match'))]
  }
  // GitHub 那一行：贴链接装的从那里下，能选走哪条线路
  const speed = n => n == null ? '' : n < 1 ? t('line.failed') : n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KB/s` : `${(n / 1048576).toFixed(1)} MB/s`
  const github = () => {
    const { mirror, at, lines, can_test } = s.github, now = lines.find(x => x.id === mirror), fast = lines.reduce((a, b) => (b.speed ?? 0) > (a?.speed ?? 0) ? b : a, null)
    const says = mirror === 'auto' ? fast ? t('line.fastest', { line: fast.name, speed: speed(fast.speed) }) : t('line.autoWhy') : now ? now.name : t('line.lost', { line: mirror })
    return h('li', { key: 'github /' }, [
      h('div', { class: 'eave-what' }, [h('strong', 'GitHub'), small(t('line.about')), small(t('line.now', { line: says }), mirror !== 'auto' && !now)]),
      may && h('div', { class: 'eave-acts' }, button(t('line.change'), () => { s.ask = s.ask?.kind === 'line' ? null : { kind: 'line' }; s.line = mirror }, { 'aria-expanded': s.ask?.kind === 'line' })),
      s.ask?.kind === 'line' && h('form', { class: 'eave-ask', onSubmit: e => { e.preventDefault(); shift('line', t('line.changed'), () => manager.line(s.line)) } }, [
        h('fieldset', { class: 'eave-lines', disabled: !!s.busy }, [h('legend', t('line.title')), ...[{ id: 'auto', name: t('line.auto') }, ...lines].map(x => h('label', { key: x.id }, [
          h('input', { type: 'radio', name: 'eave-line', value: x.id, checked: s.line === x.id, onChange: () => { s.line = x.id } }), h('span', x.name), x.id === 'auto' ? small(t('line.autoWhy')) : small(speed(x.speed), x.speed === 0)
        ]))]),
        at > 0 && small(t('line.at', { at: when(at) })),
        h('div', [
          h('button', { class: 'eave-main', disabled: !!s.busy }, t('save')),
          can_test && button(s.busy === 'line-test' ? t('line.testing') : t('line.test'), () => run('line-test', async () => {
            const last = await manager.testLines()
            say(last.state === 'done' ? t('line.tested') : t('line.untested', { why: last.why }), last.state !== 'done')
          })),
          button(t('cancel'), () => { s.ask = null })
        ])
      ])
    ])
  }
  const sources = () => {
    const drop = (verb, ask) => h('div', { class: 'eave-acts' }, button(verb, () => { s.ask = { kind: 'drop', ...ask } }))
    const add = () => shift('add', t('source.added', { name: s.shop.name.trim() }), () => manager.addSource({ name: s.shop.name.trim(), url: s.shop.url.trim(), key: s.shop.key.trim() }), () => { s.shop = { name: '', url: '', key: '' } })
    const set = k => v => { s.shop[k] = v }
    return [
      h('ul', { class: 'eave-from' }, s.sources.map(x => h('li', { key: x.name, class: { off: x.state === 'off' } }, [
        h('div', { class: 'eave-what' }, [
          h('strong', from(x.name)), h('small', x.url || t('source.folder')), small(state(x), x.state === 'bad'), x.why && small(x.why, true), small(t('mark', { mark: x.mark })), x.trusted === false && small(t('source.stranger'))
        ]),
        may && !x.written && drop(t('source.remove'), { title: t('source.removeAsk', { name: from(x.name) }), what: t('source.removeWhat'), yes: t('source.removeYes'), go: () => shift('drop', t('source.removed', { name: from(x.name) }), () => manager.removeSource(x.name)) }),
        h('input', {
          type: 'checkbox', role: 'switch', checked: x.state !== 'off', disabled: !may || (!!s.busy && s.busy !== `source ${x.name}`), 'aria-label': t('source.of', { name: from(x.name) }), 'aria-busy': s.busy === `source ${x.name}` || undefined,
          onClick: e => { e.preventDefault(); const on = x.state === 'off'; shift(`source ${x.name}`, on ? t('source.on', { name: from(x.name) }) : t('source.off', { name: from(x.name) }), () => manager.turnSource(x.name, on, from(x.name))) }
        })
      ])).concat(s.github?.lines.length ? [github()] : [])),
      may && h('div', { class: 'eave-add' }, [h('h3', t('source.add')), h('p', t('source.addWhy')), form(s.busy === 'add' ? t('saving') : t('save'), add, [
        field(t('source.paste'), s.given, v => { const got = readSource(v); s.given = got ? '' : v; if (got) s.shop = got }, { required: false, placeholder: t('source.pasteHint'), 'aria-describedby': 'eave-given' }),
        s.given.trim() && h('small', { id: 'eave-given', class: 'eave-bad', role: 'alert' }, t('source.pasteBad')),
        field(t('source.name'), s.shop.name, set('name'), { maxlength: 40, pattern: '[\\p{L}\\p{N}_.\\-]+' }),
        field(t('source.url'), s.shop.url, set('url'), { type: 'url', pattern: 'https://.*', placeholder: 'https://' }),
        field(t('source.key'), s.shop.key, set('key'), { pattern: '[A-Za-z0-9+/]{43}=' })
      ])]),
      s.authors.length > 0 && h('h3', t('authors')),
      s.authors.length > 0 && h('p', t('authors.about')),
      s.authors.length > 0 && h('ul', { class: 'eave-from' }, s.authors.map(x => h('li', { key: x.mark }, [
        h('div', { class: 'eave-what' }, [h('strong', x.name), small(t('mark', { mark: x.mark }))]),
        may && drop(t('author.drop'), { title: t('author.dropAsk', { name: x.name }), what: t('author.dropWhat'), yes: t('author.dropYes'), go: () => shift('drop', t('author.dropped', { name: x.name }), () => manager.removeAuthor(x)) })
      ])))
    ]
  }
  const tab = (text, name) => button(text, () => { Object.assign(s, { tab: name, ask: null, tag: '', tongue: '', find: '', page: 1, open: '' }); say('') }, { 'aria-pressed': s.tab === name, disabled: false })
  return page('manager', () => t('page.title'), {
    load, leave: () => { gone = true },
    enter: k => {
      frame = k; gone = false
      // 离开时正在装，回来后接着显示
      watch(() => k.s.ready && !!s.ask && s.ask.kind !== 'line' && !s.away, on => { if (on && !dialog.open) dialog.showModal(); else if (!on && dialog?.open) dialog.close() }, { flush: 'post' })
    },
    view: () => h('section', { class: 'eave-manager' }, [
      h('nav', [tab(t('tab.here'), 'here'), s.can && tab(t('tab.market'), 'shop'), s.can && s.sources.length > 0 && tab(t('tab.sources'), 'sources'), s.can && button(s.busy === 'refresh' ? t('link.busy') : t('refresh'), refresh, { class: 'eave-look' })]),
      ...(s.tab === 'sources' ? [] : s.bad).map(b => h('p', { class: 'eave-bad' }, b)),
      ...{ here, shop, sources }[s.tab](),
      pop()
    ])
  })
}
