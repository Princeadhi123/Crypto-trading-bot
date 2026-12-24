import axios from 'axios'
import { clearAuthToken, getAuthToken } from './auth'

const client = axios.create({ baseURL: '/api', timeout: 10_000 })
const SLOW = { timeout: 120_000 }        // selling many coins with real money takes a while

client.interceptors.request.use((config) => {
  const token = getAuthToken()
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

client.interceptors.response.use((response) => response.data, (error) => {
  // The session has ended: go back to the login page (App.jsx listens)
  if (error.response?.status === 401) {
    clearAuthToken()
    window.dispatchEvent(new Event('session-ended'))
  }
  return Promise.reject(error)
})

/** Readable message for a failed request; rejected input comes back as a list. */
export const errorText = (error, fallback = 'The bot does not answer. Please try again in a minute.') => {
  const { status, data } = error?.response || {}
  if (Array.isArray(data?.detail)) return data.detail.map(d => `${d.loc?.at(-1)}: ${d.msg}`).join('; ')
  return data?.detail || (status === 429 ? 'Too many requests. Please wait a minute.' : fallback)
}

/** Every function returns the answer's content, and throws if the request failed. */
export const botApi = {
  login: (username, password) => axios.post('/api/auth/login', { username, password }, { timeout: 20_000 }),
  authStatus: () => client.get('/auth/status'),
  getOverview: () => client.get('/overview', { timeout: 5_000 }),
  startBot: () => client.post('/bot/start', null, SLOW),
  stopBot: () => client.post('/bot/stop', null, SLOW),
  resetDrawdown: () => client.post('/bot/reset-drawdown'),
  sellCoin: (symbol) => client.post('/positions/close', null, { ...SLOW, params: { symbol } }),
  sellAll: () => client.post('/positions/close-all', null, SLOW),
  getSettings: () => client.get('/settings'),
  saveSettings: (settings) => client.put('/settings', settings),
  getTrades: (params) => client.get('/trades', { params }),
  getTradeCount: (params) => client.get('/trades/count', { params }),
  getSummary: () => client.get('/analytics/summary'),
  getPnlChart: (days) => client.get('/analytics/pnl-chart', { params: { days } }),
  getStrategyResults: () => client.get('/analytics/strategy-performance'),
  getStrategies: () => client.get('/strategies'),
  getPlan: () => client.get('/strategies/plan'),
  toggleStrategy: (id) => client.patch(`/strategies/${id}/toggle`),
  runBacktest: (config) => client.post('/backtest/run', config),
  getBacktestJobs: () => client.get('/backtest/jobs'),
  getBacktestJob: (id) => client.get(`/backtest/jobs/${id}`),
  deployBacktest: (id) => client.post(`/backtest/apply/${id}`),
}
