import { useCallback, useEffect, useState } from 'react'
import { botApi, errorText } from './api'

/** Whether each price went up or down when it last changed */
const trends = (old, prices) => Object.fromEntries(Object.entries(prices).map(([symbol, price]) => {
  const before = old?.prices[symbol]
  return [symbol, price > before ? 'up' : price < before ? 'down' : old?.trends[symbol]]
}))

/**
 * The account, positions and prices, asked for every second while `enabled`.
 * `overview` is null until the first answer, and `problem` says why the numbers are old.
 */
export function useOverview(enabled) {
  const [overview, setOverview] = useState(null)
  const [problem, setProblem] = useState(null)
  const show = useCallback((data) => setOverview(old => ({ ...data, trends: trends(old, data.prices) })), [])
  const refresh = useCallback(() => botApi.getOverview().then(show).catch(() => { /* the next one is a second away */ }), [show])

  useEffect(() => {
    if (!enabled) return
    let stopped = false, timer, failures = 0, answered = null
    const ask = async () => {
      try {
        const data = await botApi.getOverview()
        if (stopped) return
        show(data)
        setProblem(null)
        failures = 0
        answered = new Date()
      } catch (error) {
        if (stopped) return
        failures += 1
        const reason = error.response?.status === 503 && errorText(error, '')
        if (failures > 1) {
          setProblem(reason || (answered
            ? `No answer from the bot since ${answered.toLocaleTimeString()}. The numbers on this page are old.`
            : 'No answer from the bot. Trying again…'))
        }
      }
      timer = setTimeout(ask, 1000)
    }
    ask()
    return () => { stopped = true; clearTimeout(timer); setOverview(null); setProblem(null) }
  }, [enabled, show])

  return { overview, problem, refresh }
}

/**
 * Loads data now, when `deps` change, and every `everyMs` (null: only once). After an error it tries again,
 * and an answer that arrives too late, for earlier `deps`, is ignored.
 */
export function useData(load, deps = [], everyMs = 60_000) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [asked, setAsked] = useState(0)             // goes up with every press of a Refresh button
  const refresh = useCallback(() => setAsked(n => n + 1), [])

  useEffect(() => {
    let current = true, timer
    const run = async () => {
      let news
      try { news = { data: await load(), error: null } } catch (error) { news = { error } }
      if (!current) return
      setState(old => ({ ...old, ...news, loading: false }))
      if (news.error || everyMs) timer = setTimeout(run, news.error ? 5_000 : everyMs)
    }
    setState(old => ({ ...old, loading: true }))
    run()
    return () => { current = false; clearTimeout(timer) }
  }, [...deps, asked])

  return { ...state, refresh }
}
