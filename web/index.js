// 插件管理的前端逻辑。现成的页面在 page.js，站点也可以自己写。
import { definePlugin } from 'eavekit-web'
import { words } from './text.js'

export const managerPlugin = ({ blocks = [] } = {}) => definePlugin({ name: 'manager', protocol: '0.1', blocks })

// 官网给出的来源信息：一段 JSON，里面是 name、url 和 key，或者整个 eavekit-plugin.json。认不出返回 null。只填进表单，加不加由人点
export const readSource = text => {
  try {
    const got = JSON.parse(text), { name, url, key } = got.source ?? got
    return /^[\p{L}\p{N}_.-]{1,40}$/u.test(name) && /^https:\/\/\S+$/.test(url) && /^[A-Za-z0-9+/]{43}=$/.test(key) ? { name, url, key } : null
  } catch { return null }
}

const sleep = ms => new Promise(done => setTimeout(done, ms))

// host.api 见协议第 10 节。host.verify(做什么) 让人用通行密钥验证一次，成了返回真；后台要求重新验证（428）时调它。host.lang 是现在的语言，不写就是中文
export const createManager = (host, { wait = sleep } = {}) => {
  const { api } = host, t = words(host)
  const sure = async (what, run) => {
    try { return await run() } catch (e) {
      if (e.status !== 428 || !host.verify || !await host.verify(what)) throw e
      return run()
    }
  }
  // 等安装的一方做完，中间服务会重启几秒，连不上就接着等
  // seen 每次看到还没做完时调，last.step 是做到哪一步，last.usual 是上次各步用了几秒
  const settled = async (id, seen) => {
    for (let n = 0; n < 1200; n++) {
      await wait(500)
      try {
        const { last } = await api.get('/manager')
        if (last.id === id && last.state !== 'working') return last
        if (last.id === id) seen?.(last)
      } catch (e) { if (e.status && ![502, 503, 504].includes(e.status)) throw e }
    }
    throw new Error(t('wait.change'))
  }
  // 单子由安装的一方算，等到自己要的那张
  const planned = async ({ id }) => {
    for (let n = 0; n < 700; n++) {
      const got = await api.get('/manager/plan')
      if (got.id === id) return got
      await wait(300)
    }
    throw new Error(t('wait.plan'))
  }
  const change = async (what, path, body) => settled((await sure(what, () => api.post(path, body))).id)
  return {
    installed: () => api.get('/manager'),
    available: () => api.get('/manager/available'),
    refresh: () => api.post('/manager/refresh'),
    // 停用时，also 是确认过要一起停用的插件名，照 installed() 里这个插件的 along 给。不一样时后台回 409，什么都不动，重新读一遍再请人确认
    turn: (name, on, title = name, also = []) => sure(t('verify.off', { title }), () => api.post(`/manager/${name}/${on ? 'on' : 'off'}`, !on && also.length ? { also } : undefined)),
    // 先看单子：要一起动哪些。more 是一起装的另外几个 [{ name, version, source }]，一共最多 20 个。凑不齐时 state 是 refused，why 是原因
    plan: async ({ name, version, source, force = false, more = [] }) => {
      const got = await planned(await api.post('/manager/plan', { name, version, source, force, more }))
      // 安装的一方用镜像里自带的那份，可能比页面旧，只认得第一个
      return got.state === 'ready' && (got.more?.length ?? 0) < more.length ? { ...got, state: 'refused', why: t('plan.one') } : got
    },
    // 贴一条安装命令或一个链接，也是先看单子。作者没信任过时 state 是 refused，author 里是他自己写的用户名、公钥和指纹，plan 也一样
    // author.shop 是还要添加的来源，author.drop 是要先移除的旧来源，author.was 是以前信任的、和这次不同的公钥指纹。用 welcome 一次做完
    link: async url => planned(await api.post('/manager/link', { url })),
    addSource: ({ name, url, key }) => change(t('verify.sourceAdd', { name }), '/manager/sources', { name, url, key }),
    turnSource: (name, on, title = name) => change(on ? t('verify.sourceOn', { name: title }) : t('verify.sourceOff', { name: title }), `/manager/sources/${encodeURIComponent(name)}/${on ? 'on' : 'off'}`),
    removeSource: name => change(t('verify.sourceDrop', { name }), `/manager/sources/${encodeURIComponent(name)}/remove`),
    addAuthor: ({ name, key }) => change(t('verify.author', { name }), '/manager/authors', { name, key }),
    // 照 link 给的 author 添加来源、信任作者，name 是备注名。一步没成就停下，返回那一步的结果
    welcome: async ({ name, key, shop, drop }) => {
      const steps = [
        ...drop ? [[t('verify.sourceOld'), `/manager/sources/${encodeURIComponent(drop)}/remove`]] : [],
        ...shop ? [[t('verify.sourceAdd', { name: shop.name }), '/manager/sources', shop]] : [],
        [t('verify.author', { name }), '/manager/authors', { name, key }]
      ]
      let last
      for (const step of steps) if ((last = await change(...step)).state !== 'done') break
      return last
    },
    removeAuthor: ({ name, mark }) => change(t('verify.authorDrop', { name }), `/manager/authors/${mark}/remove`),
    // GitHub 走哪条线路：auto、direct 或镜像的代号。换不了装的是什么，不用验证身份
    line: mirror => change('', '/manager/line', { mirror }),
    testLines: () => change('', '/manager/line/test'),
    // 照看过的那张单子装，单子变了会拒绝
    install: async (plan, seen) => settled((await sure(t('verify.install', { plugins: plan.items.map(x => `${x.title} ${x.version}`) }), () => api.post('/manager/install', { plan: plan.id }))).id, seen),
    // purge 是连数据一起删，不能恢复
    remove: async (name, title = name, also = [], seen, purge = false) => settled((await sure(purge ? t('verify.purge', { plugins: [title, ...also] }) : t('verify.remove', { plugins: [title, ...also] }), () => api.post(`/manager/${name}/remove`, { also, purge }))).id, seen),
    // 把卸掉的内置插件装回来
    bring: async (name, title = name, seen) => settled((await sure(t('verify.install', { plugins: [title] }), () => api.post(`/manager/${name}/bring`))).id, seen)
  }
}

// 把在后台装的插件的页面当场加载进来，返回能交给 createKit 的清单。装了新插件不用重新构建站点。
// base 是站点给接口加的前缀，check 传框架的 checkPlugin。一个插件的页面坏了、写法不对，不影响别的，坏了哪个从 failed 里拿。
export const loadPlugins = async (host, { base = '', check = () => {}, load = url => import(/* @vite-ignore */ url) } = {}) => {
  const plugins = [], failed = []
  for (const p of (await host.api.get('/manager/menu')).plugins.filter(p => p.web)) {
    try {
      const got = (await load(base + p.web)).default(host)
      check(got)
      plugins.push(got)
    } catch (e) { failed.push({ name: p.name, title: p.title, why: e.message }) }
  }
  return { plugins, failed }
}

// 哪些能更新：来源里有更新的，而且装得上。版本对不上的不算，那要站长自己强制
export const newer = (a, b) => {
  const [x, y] = [a, b].map(v => v.split('.').map(Number))
  return x[0] - y[0] || x[1] - y[1] || x[2] - y[2]
}
export const updates = (installed, available) => installed.filter(p => p.here || p.core).flatMap(p => {
  const mine = available.filter(a => a.trusted !== false && a.name === p.name && (!p.source || a.source === p.source) && newer(a.version, p.version) > 0)
  const to = mine.find(a => !a.problems.length && !a.versions.length)
  return to ? [{ ...to, from: p.version, skipped: mine.filter(a => newer(a.version, to.version) <= 0) }] : []
})

// 不分大小写和全角半角
const plain = text => text.normalize('NFKC').toLowerCase()

// 按名字、简介、标签、作者、能力和关键词找，不管页面是哪种语言，每种语言的都找。能力用协议里的英文名和给人看的说法都行，几个词用空格隔开，都要有
// tags 是标签表，{标签: {语言: 名称}}
export const search = (available, text, capabilities = {}, tags = {}) => {
  const words = plain(text).trim().split(/\s+/).filter(Boolean)
  return available.filter(p => {
    const able = [...p.provides ?? [], ...p.needs ?? [], ...p.uses ?? []]
    const other = Object.values(p.i18n ?? {}).flatMap(x => [x.title ?? '', x.about ?? '', ...x.keywords ?? []])
    const marks = (p.tags ?? []).flatMap(t => [t, ...Object.values(tags[t] ?? {})])
    const all = plain([p.name, p.title, p.about, ...marks, ...other, ...p.authors ?? [], p.project, ...able, ...able.map(c => capabilities[c] ?? '')].join(' '))
    return words.every(w => all.includes(w))
  })
}

// 出现过的标签，照标签表的顺序排，表里没有的排在后面
export const marks = (list, tags = {}) => {
  const all = [...new Set(list.flatMap(p => p.tags ?? []))], known = Object.keys(tags)
  const rank = t => known.includes(t) ? known.indexOf(t) : known.length
  return all.sort((a, b) => rank(a) - rank(b))
}

// 出现过的界面语言，中文在最前。清单没写的不算
export const languages = list => [...new Set(list.flatMap(p => p.languages ?? []))].sort((a, b) => (b === 'zh-CN') - (a === 'zh-CN') || (a < b ? -1 : 1))

// 语言用它自己的叫法，和页面现在是哪种语言无关
const TONGUES = { 'zh-CN': '简体中文', en: 'English' } // i18n: 语言自己的名称
export const called = lang => {
  try { return TONGUES[lang] ?? new Intl.DisplayNames([lang], { type: 'language' }).of(lang) } catch { return lang }
}

// 装着的怎么排：自己装的在前，站点清单里带的其次，离不开的最后
export const ordered = installed => {
  const rank = p => p.here ? 0 : p.fixed || p.core ? 2 : 1
  return [...installed].sort((a, b) => rank(a) - rank(b))
}

// 取一页，at 从 1 数。东西变少了，原来那页没有了，就停在最后一页
export const paged = (list, at, size) => {
  const pages = Math.max(1, Math.ceil(list.length / size)), now = Math.min(Math.max(1, at), pages)
  return { pages, now, rows: list.slice((now - 1) * size, now * size) }
}
