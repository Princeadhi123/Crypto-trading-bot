import React from 'react'
import { Link } from 'react-router-dom'
import { LineChart, Line, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, ReferenceArea, Legend } from 'recharts'
import { PageHeader } from '../components/ui'
import data from '../data/periods.json'      // written by backend/research/periods.py
import hourly from '../data/hourly.json'     // written by backend/research/hourly.py

const { results, groups, windows } = data
const TREND = results.btc_trend
const HOLD = results.hold_btc
const PERIODS = [['1y', '1 year'], ['5y', '5 years'], ['10y', '10 years'], ['13y', '13 years'], ['all', 'Since Bitcoin began']]
const BLUE = '#3b82f6'
const GREY = '#94a3b8'

const fmtDay = (day) => new Date(`${day}T00:00:00`).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' })
const fmtMonth = (day) => new Date(day).toLocaleDateString('en-GB', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const times = (multiple) => `×${Number(multiple.toPrecision(3)).toLocaleString('en-US')}`
const signed = (pct) => `${pct < 0 ? '−' : '+'}${Math.abs(pct).toLocaleString('en-US', { maximumFractionDigits: 0 })}%`
/** Up to five years in percent, longer periods as a multiple of the money: +50,639% is ×506 */
const fmtReturn = (pct, period) => ['1y', '5y'].includes(period) ? signed(pct) : times(1 + pct / 100)

// When holding Bitcoin was the better choice, by the month you started
const byStart = data.by_start_month.map(([day, trend, hold]) => ({ time: Date.parse(day), trend, hold }))
const lastEarlyWin = byStart.findIndex(m => m.trend > m.hold && m.time > Date.parse('2012-01-01'))
const trendAhead = byStart.filter(m => m.trend > m.hold).length

const LLM_ROWS = [
  ['Five newer LLMs vote (used now)', '+36%', '+38%'],
  ['Llama 3.3 70B alone (replaced)', '+15%', '+25%'],
  ['Encoder that also resizes up (used now)', '+18%', '+51%'],
  ['Encoder that could only cut (replaced)', '−2%', '+38%'],
  ['Encoder that chose positions itself (removed)', '−36%', '+51%'],
  ['Kronos, a ready-made price forecaster (never added)', '−29%', '+31%'],
]

const MIX_PARTS = [
  ['Half of the money', 'BTC+ETH Trend', 'Holds a coin only while its price is above its 50, 100 and 200-day averages.', 'Careful: it stays out of most crashes, but comes back late.'],
  ['The other half', 'The 50-day rule', 'Holds a coin while its price is above its 50-day average.', 'Fast: it comes back early, but is fooled more often by short rises.'],
]
const MIX_STATES = [
  ['Above all three averages', 'both rules say yes, so it holds the full share.'],
  ['Above its 50-day average, but not all three', 'only the 50-day rule says yes, so it holds half of the share.'],
  ['Below its 50-day average', 'both rules say no, so it holds cash.'],
]
const MIX_REASONS = [
  'Alone, it earned more than the mix in four of the five periods. But its largest drop was bigger in all five: 40% against 30% over 5 years, and 55% against 42% over 10 and 13 years.',
  'Bad years hurt much more: in 2022 the 50-day rule lost 40%, the mix 22% and BTC+ETH Trend 2%.',
  'Over the last five years the extra risk did not pay: +177%, against +185% for the mix.',
  'So the mix gives up some profit for much smaller drops.',
]
// From backend/research/trend_mix.py
const MIX_TESTS = [
  ['Is 50 days just a lucky number?', 'Passed. 40 days beat BTC+ETH Trend in 4 of the 5 periods and 60 days in 3. From 70 days on, the lead is mostly gone.'],
  ['Does it survive higher costs?', 'Passed. With doubled and even tripled trading costs, the 50-day rule still won 4 of 5.'],
  ['Does half and half fall less than the 50-day rule alone?', 'Passed, in every period.'],
]
const MIX_LIMITS = [
  'The last five years are a tie. With doubled costs, the mix falls slightly behind there.',
  'Bad years hurt more: in 2022 it lost 22%, and BTC+ETH Trend 2%.',
  'It was chosen after seeing these same years, so part of its lead can be luck. Only new prices can prove it.',
]

// What each hourly rule does, with the settings that did best in 2019-2022
const HOURLY_HOW = {
  'Buy at a new high': 'Buys when the price reaches its highest point of the last 7 days, and sells at a new 3½-day low.',
  'Two moving averages': 'Holds while the average of the last 24 hours is above the average of the last 7 days.',
  'Dip in a rising market': 'Buys an unusually deep dip while the price is above its 50-day average, and sells once it is back to normal.',
  'Breakout, sold the same day': 'Buys when the price rises clearly more than usual since midnight, and sells at the end of the day.',
  'Buy after a sharp fall': 'Buys when the RSI, a measure of recent rises and falls, drops below 15, and sells when it is back above 50.',
  'The morning decides the day': 'Buys if the price rose over 1% in the first 8 hours of the day, and sells at the end of the day.',
  'Buy what just rose': 'Holds while the price is higher than 7 days earlier.',
  'The same hours every day': 'Buys and sells at the same time every day, and holds for 8 hours.',
}
const HOURLY_ROWS = [
  ['BTC+ETH Trend', 'The bot\u2019s daily rule, for comparison.', hourly.compare.btc_trend],
  ['Hold Bitcoin and Ethereum', 'Buys once and never sells, for comparison.', hourly.compare.hold],
  ...hourly.rules.map(r => [r.rule, HOURLY_HOW[r.rule], r]),
]
const shareOf = (count) => `${Math.round(count / hourly.counts.versions * 100)}%`

const REMOVED = [
  ['Trading every minute', 'RSI, MACD, Bollinger Bands, fast moving averages and BTC/ETH pairs trading.',
    '888 paper trades lost $2,803. About half of them won, but the average win was $5.73 and the average loss $12.58. Fees ate about a third of every stop.'],
  ['Other exits for those trades', '600 combinations of stop losses, profit targets and time limits, replayed on real prices.',
    '97.5% still lost money. The few that made a profit did so in only one half of the test.'],
  ['15-minute and 1-hour candles', 'Several strategies on six coins.', 'Every one lost money in 2025–2026.'],
  ['Trend following on 4-hour candles', 'Moving averages with a trailing stop, on six coins.',
    '+35% in 2022–2026, against +187% for BTC+ETH Trend. Running both together lowered the 5-year result from about +192% to about +115%.'],
  ['Moving into the strongest coins', 'Coin rotation: always holding the two or three coins that rose the most.',
    'Grew 50 to 130 times in 2019–2023, the years it was tuned on. After that it made between −17% and +64%, with drops of 50–65%.'],
  ['A fixed profit target', 'Selling every winner at +75%.', 'Cut the 4-hour result from +80% to +14%, because a few very large wins carry a trend strategy.'],
  ['Machine-learning filter', 'A model trained on 519 old trades that blocked weak-looking ones.',
    'In its own test it would have cut the losses by 76%, but there was no profit to protect. Removed with the one-minute strategies.'],
  ['Fear & Greed index and funding rates', 'Extra signals that could block a trade.', 'Only used by the one-minute strategies, and removed with them.'],
  ['Market regime detection', 'Labels such as "trending" or "ranging".', 'Never changed a single trade.'],
]

function Section({ title, intro, children }) {
  return (
    <section className="card">
      <h2 className="text-[15px] font-semibold" style={{ color: 'var(--text-primary)' }}>{title}</h2>
      {intro && <p className="text-[13px] leading-relaxed mt-1.5 max-w-3xl text-slate-400">{intro}</p>}
      <div className="mt-4">{children}</div>
    </section>
  )
}

function Finding({ title, children }) {
  return (
    <div className="stat-card">
      <div className="text-[14px] font-semibold leading-snug" style={{ color: 'var(--text-primary)' }}>{title}</div>
      <p className="text-[12px] leading-relaxed mt-1.5 text-slate-400">{children}</p>
    </div>
  )
}

const Note = ({ children }) => <p className="text-[12px] leading-relaxed mt-3 max-w-3xl text-slate-400">{children}</p>

/** Return and largest drop for each period. A green arrow marks everything that beat BTC+ETH Trend. */
function PeriodTable({ keys }) {
  return (
    <>
      <div className="-mx-4 md:mx-0 overflow-x-auto">
        <table className="data-table stacked">
          <thead>
            <tr><th>Strategy</th>{PERIODS.map(([id, label]) => <th key={id}>{label}</th>)}</tr>
          </thead>
          <tbody>
            {keys.map(key => (
              <tr key={key}>
                <td className="col-span-6 md:min-w-[240px] font-semibold" style={{ color: key === 'btc_trend' ? '#60a5fa' : 'var(--text-primary)' }}>
                  <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                    {results[key].name}
                    <span className="badge badge-closed !font-medium">{results[key].coins}</span>
                  </div>
                  <div className="text-[12px] font-normal leading-relaxed mt-0.5 max-w-lg text-slate-400">{results[key].how}</div>
                </td>
                {PERIODS.map(([id, label]) => {
                  const cell = results[key][id]
                  return (
                    <td key={id} data-label={label} className="mono whitespace-nowrap">
                      <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>{fmtReturn(cell.return_pct, id)}</span>
                      {cell.return_pct > TREND[id].return_pct &&
                        <span role="img" aria-label="earned more than BTC+ETH Trend" className="ml-1 text-[10px] text-green-400">▲</span>}
                      <div className="text-[11px] text-slate-400">drop {signed(cell.drop_pct)}</div>
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Note>
        <span className="text-green-400">▲</span> earned more than BTC+ETH Trend. &ldquo;Drop&rdquo; is the largest fall from a
        high point. ×507 means $10,000 became $5.07 million.
      </Note>
    </>
  )
}

function StartChart() {
  return (
    <ResponsiveContainer width="100%" height={300}>
      <LineChart data={byStart} margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
        <CartesianGrid stroke="rgba(100,116,139,0.12)" vertical={false} />
        <ReferenceArea x1={byStart[0].time} x2={byStart[lastEarlyWin].time} fill={GREY} fillOpacity={0.12} />
        <XAxis dataKey="time" type="number" domain={['dataMin', 'dataMax']} minTickGap={24} tickLine={false}
          ticks={[2012, 2014, 2016, 2018, 2020, 2022, 2024].map(y => Date.UTC(y, 0, 1))}
          tickFormatter={t => new Date(t).getUTCFullYear()} tick={{ fontSize: 11, fill: GREY }} />
        <YAxis scale="log" domain={[0.1, 1e6]} ticks={[1, 10, 100, 1000, 1e4, 1e5, 1e6]} allowDataOverflow
          tickFormatter={v => `×${v.toLocaleString('en-US')}`} tick={{ fontSize: 11, fill: GREY }} width={74} tickLine={false} axisLine={false} />
        <Tooltip labelFormatter={t => `Started in ${fmtMonth(t)}`} formatter={times}
          contentStyle={{ backgroundColor: '#0f172a', border: '1px solid rgba(100,116,139,0.3)', borderRadius: 8, fontSize: 12 }}
          itemStyle={{ color: '#f1f5f9' }} />
        <Legend verticalAlign="top" align="left" height={30} iconType="plainline"
          formatter={name => <span className="text-[12px] text-slate-300">{name}</span>} />
        <Line name="BTC+ETH Trend" dataKey="trend" stroke={BLUE} strokeWidth={2} dot={false} isAnimationActive={false} />
        <Line name="Hold Bitcoin" dataKey="hold" stroke={GREY} strokeWidth={2} dot={false} isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  )
}

function YearTable() {
  return (
    <table className="w-full text-[13px] mono">
      <thead>
        <tr className="text-[11px] text-slate-400 text-right">
          <th className="py-1.5 text-left font-medium">Year</th>
          <th className="py-1.5 font-medium">BTC+ETH Trend</th>
          <th className="py-1.5 font-medium">Hold Bitcoin</th>
        </tr>
      </thead>
      <tbody>
        {Object.keys(TREND.by_year_pct).map(year => {
          const trend = TREND.by_year_pct[year], hold = HOLD.by_year_pct[year]
          const style = (wins) => ({ color: wins ? 'var(--text-primary)' : GREY, fontWeight: wins ? 600 : 400 })
          return (
            <tr key={year} className="border-t text-right" style={{ borderColor: 'var(--border)' }}>
              <td className="py-1.5 text-left text-slate-400">{year}</td>
              <td className="py-1.5" style={style(trend > hold)}>{signed(trend)}</td>
              <td className="py-1.5" style={style(hold > trend)}>{signed(hold)}</td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

function WindowTable() {
  return (
    <table className="w-full text-[13px] mono">
      <thead>
        <tr className="text-[11px] text-slate-400 text-right">
          <th className="py-1.5 text-left font-medium">Kept for</th>
          <th className="py-1.5 font-medium">BTC+ETH Trend ahead</th>
        </tr>
      </thead>
      <tbody>
        {Object.entries(windows).map(([years, { tests, trend_won: won }]) => (
          <tr key={years} className="border-t text-right" style={{ borderColor: 'var(--border)' }}>
            <td className="py-1.5 text-left text-slate-400">{years} year{years === '1' ? '' : 's'}</td>
            <td className="py-1.5">
              <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>{Math.round(won / tests * 100)}%</span>
              <span className="text-slate-400"> ({won} of {tests} start months)</span>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

export default function Research() {
  return (
    <div className="p-4 md:p-6 space-y-5">
      <PageHeader title="Research Notes" subtitle={`Everything tried for this bot, and how it did. Prices up to ${fmtDay(data.last_day)}.`} />

      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Finding title="BTC+ETH Trend beat Donchian and both AI strategies in every period">
          Over 1, 5, 10 and 13 years and since Bitcoin began.
        </Finding>
        <Finding title="Holding Bitcoin only wins if you started very early">
          Counted until today, it is mostly ahead for people who bought before August 2012. For {trendAhead} of {byStart.length} start
          months, BTC+ETH Trend is ahead.
        </Finding>
        <Finding title="No other single trend rule won in every period">
          Fifteen were tested. Mixing one of them half and half with BTC+ETH Trend did a little better, but that is not proven yet.
        </Finding>
        <Finding title="The AI has not added profit">
          The LLMs and the encoder both earned less than the same rules without them.
        </Finding>
      </div>

      <Section title="The bot's strategies in every period"
        intro="Each test starts with $10,000 and pays a 0.10% fee and 0.05% for worse prices on every trade. These are the same periods as in the Backtesting Lab.">
        <PeriodTable keys={[...groups.strategies, ...groups.holds]} />
        <Note>
          Running all five strategies together, as the live bot does now, earned less than BTC+ETH Trend alone in every period, but
          its largest drops over 5 years and longer were smaller.
        </Note>
      </Section>

      <Section title="When does holding Bitcoin win?"
        intro={`What your money became by ${fmtDay(data.last_day)}, depending on the month you started. Each step up is ten times more. In the grey area, holding Bitcoin was mostly ahead.`}>
        <StartChart />
        <Note>
          Nobody could really have earned the results from 2010 to 2012. All Bitcoin trading was about $4,600 a day in early 2011,
          and Mt. Gox, the largest exchange, collapsed in 2014 with its customers&rsquo; coins. Holding also meant watching your money
          fall by {Math.abs(Math.round(HOLD.all.drop_pct))}% on the way, against {Math.abs(Math.round(TREND.all.drop_pct))}% for BTC+ETH Trend.
        </Note>
        <div className="grid gap-x-10 gap-y-6 md:grid-cols-2 mt-6">
          <div>
            <h3 className="text-[13px] font-semibold mb-2" style={{ color: 'var(--text-primary)' }}>Year by year</h3>
            <YearTable />
          </div>
          <div>
            <h3 className="text-[13px] font-semibold mb-2" style={{ color: 'var(--text-primary)' }}>If you stop after a fixed time</h3>
            <WindowTable />
            <Note>
              Holding won 6 of these 13 years, including 2023 and 2024. BTC+ETH Trend gets ahead by
              staying out of the crashes of 2014, 2018, 2022 and 2026. Today&rsquo;s result also flatters it, because Bitcoin has just
              fallen by more than half.
            </Note>
          </div>
        </div>
      </Section>

      <Section title="Other trend rules"
        intro="Fifteen other well-known rules. Once a day, each one decides whether to hold a coin or wait in cash. An average is the coin's usual price over that many days, so a price above it means the coin has been rising. The label next to each name shows which coins it trades. Each coin is judged on its own, and Bitcoin + Ethereum means half of the money for each.">
        <PeriodTable keys={['btc_trend', ...groups.rules]} />
        <Note>
          Why not switch to one with more green arrows? The six rules that won over 13 years all did worse in the last five, and five of
          them had larger drops. Picking the winner of fifteen after seeing the answers is also partly luck. The same goes for BTC+ETH
          Trend, which was itself chosen after comparing several rules. Using only Bitcoin did better in the last five years
          and worse over 10 and 13.
        </Note>
      </Section>

      <Section title="The newest idea: half and half"
        intro="BTC+ETH Trend Mix combines two rules. Each one gets half of the money and decides on its own, for Bitcoin and Ethereum separately.">
        <div className="grid gap-3 md:grid-cols-2 max-w-4xl mb-5">
          {MIX_PARTS.map(([half, name, rule, character]) => (
            <div key={half} className="rounded-lg p-3 text-[13px] leading-relaxed" style={{ border: '1px solid var(--border)' }}>
              <div className="text-[11px] text-slate-400">{half}</div>
              <div className="font-semibold" style={{ color: 'var(--text-primary)' }}>{name}</div>
              <p className="mt-1 text-slate-300">{rule}</p>
              <p className="mt-1 text-slate-400">{character}</p>
            </div>
          ))}
        </div>
        <h3 className="text-[13px] font-semibold mb-2" style={{ color: 'var(--text-primary)' }}>What that means for each coin</h3>
        <ul className="list-disc pl-5 mb-5 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          {MIX_STATES.map(([when, holds]) => <li key={when}><b className="font-semibold text-slate-300">{when}:</b> {holds}</li>)}
        </ul>
        <PeriodTable keys={['btc_trend', 'sma50', 'trend_mix']} />
        <h3 className="text-[13px] font-semibold mt-6 mb-2" style={{ color: 'var(--text-primary)' }}>Why not simply the 50-day rule?</h3>
        <ul className="list-disc pl-5 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          {MIX_REASONS.map(text => <li key={text}>{text}</li>)}
        </ul>
        <h3 className="text-[13px] font-semibold mt-6 mb-2" style={{ color: 'var(--text-primary)' }}>Three tests, with the pass marks set before looking</h3>
        <ul className="list-disc pl-5 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          {MIX_TESTS.map(([test, result]) => <li key={test}><b className="font-semibold text-slate-300">{test}</b> {result}</li>)}
        </ul>
        <h3 className="text-[13px] font-semibold mt-6 mb-2" style={{ color: 'var(--text-primary)' }}>Why it is not the default</h3>
        <ul className="list-disc pl-5 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          {MIX_LIMITS.map(text => <li key={text}>{text}</li>)}
        </ul>
      </Section>

      <Section title="Ideas with AI"
        intro="Each AI idea next to the same or the closest rules without AI. Results from 2024 to December 2026, on data the encoder had never seen.">
        <div className="-mx-4 md:mx-0 overflow-x-auto">
          <table className="data-table stacked">
            <thead><tr><th>Idea</th><th>With AI</th><th>Without AI</th></tr></thead>
            <tbody>
              {LLM_ROWS.map(([idea, withAi, without]) => (
                <tr key={idea}>
                  <td className="col-span-6 font-semibold" style={{ color: 'var(--text-primary)' }}>{idea}</td>
                  <td data-label="With AI" className="col-span-3 mono text-slate-300">{withAi}</td>
                  <td data-label="Without AI" className="col-span-3 mono text-slate-300">{without}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <Note>
          Start dates differ a little, so compare only the two numbers in one row. Kronos starts in July 2024. The LLMs came out in
          2025 and 2026 and may know these years, so their results may even be too good.
        </Note>
      </Section>

      <Section title="Would trading Bitcoin and Ethereum every hour do better?"
        intro={`No. Eight common kinds of rules were tested on hourly prices, in ${hourly.counts.versions} versions. The settings of each rule were chosen on 2019–2022 and then judged on 2023–2026, years they had not seen. Half of the money went to Bitcoin and half to Ethereum, with the usual 0.15% cost for every buy or sell.`}>
        <div className="-mx-4 md:mx-0 overflow-x-auto">
          <table className="data-table stacked">
            <thead><tr><th>Rule</th><th>2019–2022</th><th>2023–2026</th><th>Buys per coin, 2023–2026</th></tr></thead>
            <tbody>
              {HOURLY_ROWS.map(([name, how, r], i) => (
                <tr key={name}>
                  <td className="col-span-6 md:min-w-[240px] font-semibold" style={{ color: i === 0 ? '#60a5fa' : 'var(--text-primary)' }}>
                    {name}
                    <div className="text-[12px] font-normal leading-relaxed mt-0.5 max-w-lg text-slate-400">{how}</div>
                  </td>
                  <td data-label="2019–2022" className="mono whitespace-nowrap text-slate-400">{signed(r.train.return_pct)}</td>
                  <td data-label="2023–2026" className="mono whitespace-nowrap">
                    <span className="font-semibold" style={{ color: 'var(--text-primary)' }}>{signed(r.test.return_pct)}</span>
                    <div className="text-[11px] text-slate-400">drop {signed(r.test.drop_pct)}</div>
                  </td>
                  <td data-label="Buys per coin" className="mono whitespace-nowrap text-slate-400">{r.trades_per_coin.toLocaleString('en-US')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <ul className="list-disc pl-5 mt-4 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          <li><b className="font-semibold text-slate-300">{shareOf(hourly.counts.lost_money)} of all versions lost money</b> in 2023–2026, and none beat BTC+ETH Trend.</li>
          <li><b className="font-semibold text-slate-300">Fees are the main reason.</b> Without any costs, {shareOf(hourly.counts.made_money_without_costs)} would have made money, but the gain per trade was too small to pay for them.</li>
          <li><b className="font-semibold text-slate-300">The best rule is hardly day trading.</b> It held its coins for days, and still lost money in 2025 and 2026.</li>
          <li><b className="font-semibold text-slate-300">Betting on falling prices as well did not help.</b> It made most of the rules worse. Trading ten coins instead of two did not beat BTC+ETH Trend either.</li>
        </ul>
        <Note>
          These are common rules, not every possible idea. BTC+ETH Trend also has a small advantage here, because it was chosen with
          some of these years already known.
        </Note>
      </Section>

      <Section title="Tried and dropped" intro="The bot started with fast trading. None of this is in the bot now.">
        <div className="-mx-4 md:mx-0">
          <table className="data-table stacked">
            <thead><tr><th>Idea</th><th>What it did</th><th>What happened</th></tr></thead>
            <tbody>
              {REMOVED.map(([idea, what, result]) => (
                <tr key={idea} className="align-top">
                  <td className="col-span-6 font-semibold" style={{ color: 'var(--text-primary)' }}>{idea}</td>
                  <td data-label="What it did" className="col-span-6 text-slate-400">{what}</td>
                  <td data-label="What happened" className="col-span-6 text-slate-300">{result}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Section>

      <Section title="Keep in mind">
        <ul className="list-disc pl-5 space-y-1.5 text-[13px] leading-relaxed max-w-3xl text-slate-400">
          <li>These are tests on old prices, not real profits. Past results do not predict future ones.</li>
          <li>One year is very short: BTC+ETH Trend made only {TREND['1y'].trades} trades in the last one.</li>
          <li>Ethereum had no price before August 2015, so until then half of the BTC+ETH Trend money stayed in cash.</li>
          <li>Prices before September 2018 are daily closes from Coin Metrics, and no trade was larger than 10% of a coin&rsquo;s volume that day.</li>
          <li>This is for information only and is not investment advice.</li>
        </ul>
        <p className="text-[13px] mt-4 flex flex-wrap gap-x-5 gap-y-2" style={{ color: '#60a5fa' }}>
          <Link to="/backtest" className="hover:underline">Test it yourself in the Backtesting Lab</Link>
          <a href="https://github.com/Princeadhi123/Crypto-trading-bot/blob/master/backend/research/README.md"
            target="_blank" rel="noreferrer" className="hover:underline">Full method and limits</a>
        </p>
      </Section>
    </div>
  )
}
