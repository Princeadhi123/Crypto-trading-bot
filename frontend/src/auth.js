/**
 * Auth helpers — JWT token management for the login system.
 * JWT is stored in sessionStorage (cleared when browser tab closes).
 */

const _SESSION_KEY = 'cryptobot_jwt'

const expiryOf = (token) => {
  try {
    const payload = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/')
    return JSON.parse(atob(payload)).exp * 1000
  } catch {
    return 0
  }
}

/** The stored login token, or null when there is none or it has expired */
export function getAuthToken() {
  const token = sessionStorage.getItem(_SESSION_KEY)
  return token && expiryOf(token) > Date.now() ? token : null
}

/** Store a JWT received from /api/auth/login */
export function setAuthToken(token) {
  sessionStorage.setItem(_SESSION_KEY, token)
}

/** Clear stored JWT (logout) */
export function clearAuthToken() {
  sessionStorage.removeItem(_SESSION_KEY)
}

/** True if user has a valid non-expired JWT */
export const isAuthenticated = () => getAuthToken() !== null
