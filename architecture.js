/**
 * How the bot works, as one picture for the dashboard, the results page and the README.
 * Plain JavaScript without React, because the results page uses this very file:
 * `npm run architecture` copies it to docs/ and draws the README pictures from it.
 */

// Box positions [x, y, width, height]: `wide` for computers, `tall` for phones
const SIZE = { wide: [1080, 660], tall: [360, 1048] }
const SERVER = { wide: [14, 136, 1052, 508], tall: [4, 104, 352, 836] }
const GROUP = { wide: [222, 276, 636, 124], tall: [76, 224, 236, 240] }

export const PARTS = {
  binance: {
    title: 'Binance', sub: 'prices of 39 coins', wide: [34, 20, 440, 72], tall: [12, 8, 190, 58],
    text: 'The crypto exchange the prices come from. They are public, so no account or key is needed. With virtual money, the bot never sends an order to Binance.',
    tech: 'Binance API and live price stream',
  },
  snowflake: {
    title: 'Snowflake', sub: 'five AI models', wide: [690, 20, 156, 72], tall: [216, 8, 132, 58],
    text: 'Runs the five open-weight AI models that LLM Overseer asks: Kimi K3.1 Pro, GLM-5.3, Gemma 4 31B, Mistral Large 3 and Qwen3-Next 80B. They see price changes, but never coin names or dates.',
    tech: 'Snowflake Cortex',
  },
  browser: {
    title: 'Your browser', sub: 'computer or phone', wide: [886, 20, 160, 72], tall: [60, 984, 240, 56],
    text: 'Shows the dashboard. You can close it at any time: the bot keeps running on the server.',
    tech: 'React, Vite, Tailwind CSS, Recharts',
  },
  live: {
    title: 'Live prices', sub: 'always the newest', wide: [34, 166, 160, 70], tall: [12, 132, 118, 56],
    text: 'Keeps the newest price of every coin, for the safety check and the dashboard. If the stream breaks, it asks for the prices every few seconds until the stream is back.',
    tech: 'WebSocket stream, price_feed.py',
  },
  daily: {
    title: 'Daily prices', sub: 'only finished days', wide: [234, 166, 240, 70], tall: [144, 132, 168, 56],
    text: 'The open, high, low and closing price of each day. All strategies decide on finished days only. If prices are missing, the bot waits and asks again every minute. After 15 minutes it goes on without a few missing coins, but never without many.',
    tech: 'CCXT, pandas',
  },
  btc_trend: {
    title: 'BTC+ETH|Trend', sub: '2 coins', when: 'every night', wide: [234, 307, 116, 87], tall: [86, 254, 216, 36], strategy: true,
    text: 'Holds Bitcoin and Ethereum only while each is above its 50, 100 and 200-day averages. The simplest strategy, and the default.',
    tech: 'Plain rules, btc_trend_strategy.py',
  },
  trend_mix: {
    title: 'BTC+ETH|Trend Mix', sub: '2 coins', when: 'every night', wide: [358, 307, 116, 87], tall: [86, 295, 216, 36], strategy: true,
    text: 'Half of its money follows BTC+ETH Trend, the other half the faster 50-day rule.',
    tech: 'Plain rules, trend_mix_strategy.py',
  },
  donchian: {
    title: 'Donchian|Ensemble', sub: '20 coins', when: 'every night', wide: [482, 307, 116, 87], tall: [86, 336, 216, 36], strategy: true,
    text: 'Nine breakout rules, from 5 to 360 days, vote on each of the 20 most traded coins. Calmer coins get larger positions.',
    tech: 'Plain rules, donchian_strategy.py',
  },
  encoder: {
    title: 'Encoder|Filter', sub: '20 coins', when: 'AI every night', wide: [606, 307, 116, 87], tall: [86, 377, 216, 36], strategy: true,
    text: 'The Donchian rules, with each position made smaller or larger by a small AI model. The model decides again every night. It runs on the server itself and is trained once for each year, on earlier years only.',
    tech: 'Transformer encoder, trained in PyTorch, runs in NumPy',
  },
  llm: {
    title: 'LLM|Overseer', sub: '10 coins', when: 'AI once a week', wide: [730, 307, 116, 87], tall: [86, 418, 216, 36], strategy: true,
    text: 'The Donchian rules on 10 coins, applied every night. Once a week, five AI models vote on the size of each position, and that vote counts until the next one. If fewer than three answer, the plain rules run without them.',
    tech: 'Five open-weight LLMs, llm_strategy.py',
  },
  plan: {
    title: 'One shared plan', sub: 'how much of each coin to hold', wide: [234, 440, 240, 70], tall: [76, 500, 236, 56],
    text: 'The average of what the active strategies want. With five of them, each one always decides over a fifth of the money. A strategy that wants no coins keeps its fifth in cash, so the more strategies want a coin, the more of it the bot holds. The Strategies page shows the plan of today.',
    tech: 'portfolio_execution.py',
  },
  lab: {
    title: 'Backtesting Lab', sub: 'the same rules on old prices', short: 'on old prices', wide: [606, 440, 240, 70], tall: [148, 776, 164, 56],
    text: 'Runs the same strategy code on old prices, back to July 2010, with trading costs. It works beside the bot and never touches its money.',
    tech: 'Separate processes; prices from Binance and Coin Metrics',
  },
  safety: {
    title: 'Safety check', sub: 'every second', wide: [34, 550, 160, 70], tall: [8, 592, 104, 56],
    text: 'Compares every coin you hold with its average purchase price. At 25% below that price, the coin is sold at once, at any time of day.',
    tech: 'trading_engine.py',
  },
  trades: {
    title: 'Buys and sells', sub: 'virtual money, no loans', wide: [234, 550, 240, 70], tall: [148, 592, 164, 56],
    text: 'Sells first, then buys with the free cash, never with borrowed money. If the account has fallen by the drop limit in Settings, it stops buying until you reset the limit. Real trading is locked on the server.',
    tech: 'Paper trading at live prices with a 0.10% fee and 0.05% slippage, risk_manager.py',
  },
  database: {
    title: 'Database', sub: 'trades, cash, settings', wide: [606, 550, 240, 70], tall: [148, 684, 164, 56],
    text: 'One file on the server with every trade, your cash and your settings. Because everything is saved here, a restart keeps your coins and the bot carries on.',
    tech: 'SQLite, SQLAlchemy',
  },
  web: {
    title: 'Login and|web server', flat: 'Login and web server', sub: 'password needed', wide: [886, 166, 160, 454], tall: [12, 868, 336, 56],
    text: 'Checks your login, sends the dashboard to your browser and passes on what you press, such as Start, Stop and Settings. After ten wrong passwords, an address is blocked.',
    tech: 'Nginx, HTTPS, FastAPI, fail2ban',
  },
}

// Arrows. `badge` is where the step number goes, `label` is [x, y, text-anchor]
const LINKS = {
  live: { label: 'every second', wide: { path: [[114, 92], [114, 166]], badge: [114, 118], label: [131, 122] }, tall: { path: [[40, 66], [40, 132]], badge: [40, 84], label: [54, 88] } },
  daily: { label: 'once a night', wide: { path: [[354, 92], [354, 166]], badge: [354, 118], label: [371, 122] }, tall: { path: [[160, 66], [160, 132]], badge: [160, 84], label: [174, 88] } },
  ask: { label: 'once a week', both: true, wide: { path: [[788, 92], [788, 307]], badge: [788, 118], label: [771, 122, 'end'] }, tall: { path: [[336, 66], [336, 436], [302, 436]], badge: [336, 84], label: [322, 88, 'end'] } },
  open: { label: 'after login', both: true, wide: { path: [[966, 92], [966, 166]], badge: [966, 118], label: [983, 122] }, tall: { path: [[180, 924], [180, 984]], badge: [180, 959], label: [196, 963] } },
  read: { label: 'the same prices for all', wide: { path: [[354, 236], [354, 276]], badge: [354, 253], label: [371, 258] }, tall: { path: [[228, 188], [228, 224]], badge: [228, 204] } },
  watch: { label: 'latest price', wide: { path: [[114, 236], [114, 550]], badge: [114, 393], label: [131, 397] }, tall: { path: [[40, 188], [40, 592]], badge: [40, 390] } },
  average: { label: 'averaged', wide: { path: [[354, 400], [354, 440]], badge: [354, 417], label: [371, 422] }, tall: { path: [[194, 464], [194, 500]], badge: [194, 480], label: [210, 485] } },
  test: { label: 'same rules', wide: { path: [[726, 400], [726, 440]], badge: [726, 417], label: [743, 422] }, tall: { path: [[312, 456], [336, 456], [336, 804], [312, 804]], badge: [336, 660] } },
  trade: { label: 'only the difference', wide: { path: [[354, 510], [354, 550]], badge: [354, 527], label: [371, 532] }, tall: { path: [[228, 556], [228, 592]], badge: [228, 572], label: [212, 577, 'end'] } },
  sell: { wide: { path: [[194, 585], [234, 585]], badge: [211, 585] }, tall: { path: [[112, 620], [148, 620]], badge: [126, 620] } },
  save: { label: 'saves', wide: { path: [[474, 585], [606, 585]], badge: [540, 585], label: [540, 568, 'middle'] }, tall: { path: [[228, 648], [228, 684]], badge: [228, 664], label: [244, 669] } },
  data: { both: true, wide: { path: [[846, 585], [886, 585]], badge: [866, 585] }, tall: { path: [[148, 712], [120, 712], [120, 868]], badge: [120, 790] } },
  results: { both: true, wide: { path: [[846, 475], [886, 475]], badge: [866, 475] }, tall: { path: [[228, 832], [228, 868]], badge: [228, 850] } },
}

const STRATEGIES = Object.keys(PARTS).filter(id => PARTS[id].strategy)

export const FLOWS = [
  {
    id: 'night', name: 'Every night', parts: ['binance', 'daily', ...STRATEGIES, 'snowflake', 'plan', 'trades', 'database'],
    intro: 'All planned trades come from one round a day, shortly after midnight UTC (02:00 in Finland in winter, 03:00 in summer). The same round also runs when the bot starts or you change the active strategies.',
    steps: [
      ['daily', 'The bot loads the finished daily prices of 39 coins.'],
      ['read', 'Each strategy looks at the same prices and says how much of each coin it wants. The AI model of Encoder Filter runs every night too. A strategy can also want nothing.'],
      ['ask', 'Once a week, LLM Overseer also asks its five AI models. On the other nights it uses their last answer.'],
      ['average', 'The answers of all active strategies are averaged into one plan. The share of a strategy that wants nothing stays in cash.'],
      ['trade', 'The bot compares the plan with what it holds and trades only the difference. Small differences are skipped.'],
      ['save', 'Every trade and the new cash amount are saved.'],
    ],
  },
  {
    id: 'second', name: 'Every second', parts: ['binance', 'live', 'safety', 'trades', 'database'],
    intro: 'Between the nightly rounds, the bot only watches for emergencies. Normal price moves do not cause trades.',
    steps: [
      ['live', 'Binance sends new prices all the time.'],
      ['watch', 'The bot compares each coin it holds with its average purchase price.'],
      ['sell', 'If a coin has fallen 25% below that price, the bot sells it at once.'],
      ['save', 'The sale is saved.'],
    ],
  },
  {
    id: 'you', name: 'The dashboard', parts: ['browser', 'web', 'database'],
    intro: 'The dashboard is only a window into the bot. Trading goes on when nobody is looking.',
    steps: [
      ['open', 'You log in. Your browser then asks for new numbers every second.'],
      ['data', 'The server reads your trades and settings, and saves what you change. Live prices and profit come straight from the running bot.'],
    ],
  },
  {
    id: 'test', name: 'Backtests', parts: ['browser', 'web', 'lab', ...STRATEGIES],
    intro: 'A backtest shows what a strategy would have done in the past. It never changes your account.',
    steps: [
      ['open', 'You choose the strategies and a period.'],
      ['test', 'The Lab runs the same strategy code on old prices, one day at a time, with trading costs.'],
      ['results', 'You see the result next to simply holding Bitcoin.'],
    ],
  },
]

const text = (x, y, content, { size = 12.5, fill = 'soft', weight = 400, anchor = 'start' } = {}) =>
  `<text x="${x}" y="${y}" font-size="${size}" font-weight="${weight}" text-anchor="${anchor}" fill="var(--arch-${fill})">${content}</text>`

function box(id, layout, active, interactive) {
  const part = PARTS[id], [x, y, w, h] = part[layout], cx = x + w / 2, cy = y + h / 2
  const titles = layout === 'wide' ? part.title.split('|') : [part.flat || part.title.replace('|', ' ')]
  let words
  if (part.strategy && layout === 'tall') {
    words = text(x + 12, cy + 5, titles[0], { size: 13.5, weight: 600, fill: 'ink' }) + (part.when.startsWith('AI')
      ? text(x + w - 12, cy - 3, part.sub, { size: 11.5, anchor: 'end' }) + text(x + w - 12, cy + 11, part.when, { size: 11.5, anchor: 'end' })
      : text(x + w - 12, cy + 4, part.sub, { size: 12, anchor: 'end' }))
  } else {
    const top = cy - (titles.length - 1) * 9 - (part.when ? 11 : 3)
    words = titles.map((line, i) => text(cx, top + i * 18, line, { size: layout === 'wide' ? 15 : 14, weight: 600, fill: 'ink', anchor: 'middle' })).join('') +
      text(cx, top + titles.length * 18 + 1, (layout === 'tall' && part.short) || part.sub, { size: layout === 'wide' ? 12.5 : 12, anchor: 'middle' }) +
      (part.when ? text(cx, top + titles.length * 18 + 17, part.when, { anchor: 'middle' }) : '')
  }
  const button = interactive ? ` data-part="${id}" role="button" tabindex="0" aria-label="${titles.join(' ')}: ${part.sub}${part.when ? `, ${part.when}` : ''}"` : ''
  return `<g${button} opacity="${active ? 1 : 0.65}"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="9" fill="var(--arch-box)" stroke="var(--arch-${active ? 'flow' : 'line'})" stroke-width="${active ? 1.6 : 1.2}"/>${words}</g>`
}

function link(id, layout, step) {
  const { both, label } = LINKS[id], { path, badge, label: at } = LINKS[id][layout], color = step ? 'flow' : 'soft'
  // The line stops inside the arrowhead, so that its square end never shows at the tip
  const head = ([x, y], [fx, fy]) => {
    const dx = Math.sign(x - fx), dy = Math.sign(y - fy)
    return { tip: `<path d="M${x},${y} L${x - 9 * dx - 5 * dy},${y - 9 * dy - 5 * dx} L${x - 9 * dx + 5 * dy},${y - 9 * dy + 5 * dx} Z" fill="var(--arch-${color})"/>`, end: [x - 6 * dx, y - 6 * dy] }
  }
  const points = [...path], last = head(path.at(-1), path.at(-2)), first = head(path[0], path[1])
  points[points.length - 1] = last.end
  if (both) points[0] = first.end
  return `<g opacity="${step ? 1 : 0.7}"><polyline points="${points.join(' ')}" fill="none" stroke="var(--arch-${color})" stroke-width="${step ? 2.2 : 1.4}"/>${last.tip}${both ? first.tip : ''}` +
    (at && label ? text(at[0], at[1], label, { size: layout === 'wide' ? 12.5 : 11.5, anchor: at[2], fill: step ? 'ink' : 'soft' }) : '') +
    (step ? `<circle cx="${badge[0]}" cy="${badge[1]}" r="10.5" fill="var(--arch-flow)"/>${text(badge[0], badge[1] + 4.5, step, { size: 12.5, weight: 700, fill: 'onflow', anchor: 'middle' })}` : '') + '</g>'
}

/** The picture as SVG text. Colours come from the CSS variables --arch-*. */
export function diagram(layout, flowId, interactive = true) {
  const flow = FLOWS.find(f => f.id === flowId), [w, h] = SIZE[layout], wide = layout === 'wide'
  const steps = Object.fromEntries(flow.steps.map(([id], i) => [id, i + 1]))
  const frame = ([x, y, width, height], fill, extra = '') => `<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="14" fill="var(--arch-${fill})" stroke="var(--arch-line)" ${extra}/>`
  const busy = STRATEGIES.some(id => flow.parts.includes(id))
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${w} ${h}" role="${interactive ? 'group' : 'img'}" aria-label="How the bot works: ${flow.name.toLowerCase()}. ${flow.steps.map((s, i) => `${i + 1}. ${s[1]}`).join(' ')}">` +
    frame(SERVER[layout], 'zone', 'stroke-dasharray="5 5"') +
    (wide ? text(630, 197, 'The server', { size: 15, weight: 600, fill: 'ink', anchor: 'middle' }) + text(630, 216, 'works day and night', { anchor: 'middle' })
      : text(248, 123, 'The server', { size: 13, weight: 600, fill: 'ink', anchor: 'middle' })) +
    `<g opacity="${busy ? 1 : 0.65}">${frame(GROUP[layout], 'group')}${wide ? text(238, 299, 'Five strategies, each with a fifth of the money, for coins or cash', { size: 13, fill: 'ink' }) : text(88, 244, 'Five strategies: coins or cash', { size: 12.5, fill: 'ink' })}</g>` +
    Object.keys(PARTS).map(id => box(id, layout, flow.parts.includes(id), interactive)).join('') +
    Object.keys(LINKS).sort((a, b) => (steps[a] || 0) - (steps[b] || 0)).map(id => link(id, layout, steps[id])).join('') + '</svg>'
}

const CSS = `
.arch{container-type:inline-size;position:relative}
.arch-tabs{display:flex;flex-wrap:wrap;gap:6px}
.arch-tabs button{font:inherit;font-size:14px;font-weight:500;min-height:40px;padding:0 14px;border-radius:8px;border:1px solid var(--arch-line);background:var(--arch-box);color:var(--arch-ink);cursor:pointer}
.arch-tabs button[aria-pressed=true]{background:var(--arch-flow);border-color:var(--arch-flow);color:var(--arch-onflow);font-weight:600}
.arch-body{display:flex;flex-direction:column}
.arch-intro{margin:14px 0 0;font-size:14.5px;line-height:1.55;max-width:75ch;color:var(--arch-ink)}
.arch-hint{margin:12px 0 0;font-size:13px;color:var(--arch-soft)}
.arch-picture{margin-top:16px}.arch-picture svg{display:block;width:100%;height:auto;max-width:1180px}
.arch-picture g[data-part]{cursor:pointer;outline:none}.arch-picture g[data-part]:hover{opacity:1}
.arch-picture g[data-part]:hover rect,.arch-picture g[aria-pressed=true] rect{fill:var(--arch-pick)}
.arch-picture g[aria-pressed=true]{opacity:1}.arch-picture g[aria-pressed=true] rect,.arch-picture g[data-part]:focus-visible rect{stroke:var(--arch-ink);stroke-width:2.5}
.arch-tabs button:focus-visible,.arch-card button:focus-visible{outline:3px solid var(--arch-flow);outline-offset:2px}
.arch-steps{list-style:none;margin:18px 0 0;padding:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr));gap:12px 28px}
.arch-steps li{display:flex;gap:11px;margin:0;font-size:14px;line-height:1.5;color:var(--arch-ink)}
.arch-steps b{flex:none;width:23px;height:23px;border-radius:50%;background:var(--arch-flow);color:var(--arch-onflow);font-size:12.5px;display:grid;place-items:center}
.arch-card{position:sticky;bottom:12px;margin-top:16px;padding:14px 52px 14px 18px;border-radius:12px;border:1px solid var(--arch-flow);background:var(--arch-pick);box-shadow:0 10px 30px #0005;color:var(--arch-ink)}
.arch-card[hidden]{display:none}.arch-card strong{font-size:16px}.arch-card p{margin:4px 0 0;font-size:14px;line-height:1.55;max-width:85ch}.arch-card .arch-tech{font-size:12.5px;color:var(--arch-soft)}
.arch-card button{position:absolute;top:4px;right:4px;width:44px;height:44px;border:0;background:none;color:inherit;font-size:24px;line-height:1;cursor:pointer}
@container(max-width:640px){.arch-tabs button{flex:1 1 40%}.arch-picture svg{max-width:440px}.arch-steps{order:-1}.arch-intro{order:-2}.arch-hint{order:-1}}`

/** Puts the interactive picture into `root`. Returns a function that removes it again. */
export function mount(root) {
  let flow = FLOWS[0], picked = null, layout = null
  root.innerHTML = `<style>${CSS}</style><div class="arch"><div class="arch-tabs" role="group" aria-label="What to show">${FLOWS.map(f => `<button type="button" data-flow="${f.id}">${f.name}</button>`).join('')}</div>` +
    '<div class="arch-body"><p class="arch-intro"></p><p class="arch-hint">Select any box in the picture to read what it does.</p><div class="arch-picture"></div><ol class="arch-steps"></ol></div>' +
    '<div class="arch-card" role="status" hidden></div></div>'
  const arch = root.querySelector('.arch'), picture = root.querySelector('.arch-picture'), card = root.querySelector('.arch-card')

  const draw = () => {
    picture.innerHTML = diagram(layout, flow.id)
    root.querySelector('.arch-intro').textContent = flow.intro
    root.querySelector('.arch-steps').innerHTML = flow.steps.map(([, words], i) => `<li><b>${i + 1}</b><span>${words}</span></li>`).join('')
    root.querySelectorAll('[data-flow]').forEach(b => b.setAttribute('aria-pressed', b.dataset.flow === flow.id))
    pick(picked)
  }
  const pick = (id) => {
    picked = id
    picture.querySelectorAll('[data-part]').forEach(g => g.setAttribute('aria-pressed', g.dataset.part === id))
    card.hidden = !id
    if (!id) return
    const part = PARTS[id]
    card.innerHTML = `<strong>${part.flat || part.title.replace('|', ' ')}</strong><p>${part.text}</p><p class="arch-tech">Technical: ${part.tech}</p><button type="button" aria-label="Close">×</button>`
    const box = picture.querySelector(`[data-part="${id}"]`)
    if (box.getBoundingClientRect().bottom > card.getBoundingClientRect().top) box.scrollIntoView({ block: 'center' })
  }
  const close = () => {
    const box = picture.querySelector(`[data-part="${picked}"]`)
    pick(null)
    box?.focus({ preventScroll: true })
  }
  arch.addEventListener('click', (e) => {
    const tab = e.target.closest('[data-flow]'), box = e.target.closest('[data-part]')
    if (tab) { flow = FLOWS.find(f => f.id === tab.dataset.flow); draw() }
    else if (box) pick(box.dataset.part === picked ? null : box.dataset.part)
    else if (e.target.closest('.arch-card button')) close()
  })
  arch.addEventListener('keydown', (e) => {
    const box = e.target.closest('[data-part]')
    if (box && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); pick(box.dataset.part === picked ? null : box.dataset.part) }
    if (e.key === 'Escape' && picked) close()
  })
  const observer = new ResizeObserver(() => {
    const next = arch.clientWidth > 640 ? 'wide' : 'tall'
    if (next !== layout) { layout = next; draw() }
  })
  observer.observe(arch)
  return () => { observer.disconnect(); root.replaceChildren() }
}
