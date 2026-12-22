import axios from 'axios'
import { clearAuthToken, getAuthToken } from './auth'

const apiClient = axios.create({
  baseURL: '/api',
  timeout: 10000,
})

// Attach Bearer token to every authenticated request using the stored JWT
apiClient.interceptors.request.use((config) => {
  const token = getAuthToken()
  if (token) {
    config.headers['Authorization'] = `Bearer ${token}`
  }
  return config
})

// The session has ended: go back to the login page (App.jsx listens)
apiClient.interceptors.response.use(undefined, (error) => {
  if (error.response?.status === 401) {
    clearAuthToken()
    window.dispatchEvent(new Event('session-ended'))
  }
  return Promise.reject(error)
})

/** Readable message for a failed request; rejected input comes back as a list. */
export const errorText = (error, fallback) => {
  const detail = error?.response?.data?.detail
  if (Array.isArray(detail)) return detail.map(d => `${d.loc?.at(-1)}: ${d.msg}`).join('; ')
  return detail || fallback
}

export const botApi = {
  login: (username, password) => axios.post('/api/auth/login', { username, password }),
  authStatus: () => axios.get('/api/auth/status'),
  getStatus: () => apiClient.get('/status'),
  startBot: () => apiClient.post('/bot/start'),
  stopBot: () => apiClient.post('/bot/stop'),
  resetDrawdown: () => apiClient.post('/bot/reset-drawdown'),
  getSettings: () => apiClient.get('/settings'),
  updateSettings: (settings) => apiClient.put('/settings', settings),
  getPortfolio: () => apiClient.get('/portfolio'),
  getPositions: () => apiClient.get('/positions'),
  closePosition: (symbol) => apiClient.post('/positions/close', null, { params: { symbol } }),
  getTrades: (params) => apiClient.get('/trades', { params }),
  getTradeCount: (params) => apiClient.get('/trades/count', { params }),
  getMarketPrices: () => apiClient.get('/market/prices'),
  getRecentSignals: () => apiClient.get('/signals/recent'),
  getStrategies: () => apiClient.get('/strategies'),
  getPortfolioPlan: () => apiClient.get('/strategies/plan'),
  toggleStrategy: (id) => apiClient.patch(`/strategies/${id}/toggle`),
  getPnlChart: (days) => apiClient.get('/analytics/pnl-chart', { params: { days } }),
  getStrategyPerformance: () => apiClient.get('/analytics/strategy-performance'),
  getLivePerformance: () => apiClient.get('/analytics/live-performance'),
  runBacktest: (config) => apiClient.post('/backtest/run', config),
  getBacktestJobs: () => apiClient.get('/backtest/jobs'),
  getBacktestJob: (jobId) => apiClient.get(`/backtest/jobs/${jobId}`),
  applyBacktestWinner: (jobId) => apiClient.post(`/backtest/apply/${jobId}`),
}

export default apiClient
