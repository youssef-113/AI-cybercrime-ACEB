import axios from 'axios'
import { sanitizeAPIRequest } from '../utils/security'

// VITE_API_URL points at the monolith host (e.g. https://cyber-crime-production.up.railway.app/).
// All frontend traffic is routed through the API gateway, which is mounted
// at /api on the monolith and is the only layer that enforces auth + persists
// to the database. Sub-app mounts (/chat, /ocr, /rag, ...) bypass that layer,
// so the client must always target /api.
function resolveBaseUrl() {
  const configured = import.meta.env.VITE_API_URL
  if (configured) {
    const raw = configured.replace(/\/+$/, '')
    return raw.endsWith('/api') ? raw : `${raw}/api`
  }

  if (import.meta.env.PROD) {
    const hostname = window.location.hostname
    // If deployed on a non-local host, use the current origin + /api
    if (hostname !== 'localhost' && hostname !== '127.0.0.1') {
      return `${window.location.origin}/api`
    }
  }

  // Default dev fallback
  return 'http://localhost:8000/api'
}

const API_BASE_URL = resolveBaseUrl()

const client = axios.create({
  baseURL: API_BASE_URL,
  timeout: 120000,
  headers: {
    'Content-Type': 'application/json',
  },
})

client.interceptors.request.use(
  (config) => {
    // Sanitize request data to prevent XSS and injection attacks
    if (config.data) {
      try {
        config.data = sanitizeAPIRequest(config.data)
      } catch (error) {
        console.error('Request sanitization error:', error)
        return Promise.reject(error)
      }
    }

    const token = localStorage.getItem('cybercrime_access_token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }

    // Inject session ID if available
    const sessionId = localStorage.getItem('cybercrime_session_id')
    if (sessionId) {
      config.headers['X-Session-ID'] = sessionId
    }

    // Inject tenant ID for RAG isolation
    const tenantId = localStorage.getItem('cybercrime_tenant_id')
    if (tenantId) {
      config.headers['X-Tenant-ID'] = tenantId
    }

    return config
  },
  (error) => Promise.reject(error)
)

client.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error.config
    const status = error.response?.status

    if (status === 429) {
      console.warn('[API] Rate limit exceeded. Please wait before retrying.')
    }
    if (status === 413) {
      console.warn('[API] File too large. Maximum 10MB per file.')
    }

    // 403 Forbidden: user IS authenticated but lacks permission.
    // Do NOT trigger token refresh or redirect to login.
    if (status === 403) {
      console.warn('[API] Access denied:', originalRequest.url)
      // Propagate the error so calling code can show an "Access Denied" message
      return Promise.reject(error)
    }

    // 401 Unauthenticated: attempt a token refresh once.
    const isDemo = localStorage.getItem('cybercrime_demo_mode') === 'true'
    if (
      status === 401 &&
      !originalRequest._retry &&
      !originalRequest.url?.includes('/auth/') &&
      !isDemo
    ) {
      originalRequest._retry = true
      const refreshToken = localStorage.getItem('cybercrime_refresh_token')
      if (refreshToken) {
        try {
          const resp = await client.post('/auth/refresh', { refresh_token: refreshToken })
          const { access_token, refresh_token: newRefresh } = resp.data
          localStorage.setItem('cybercrime_access_token', access_token)
          localStorage.setItem('cybercrime_refresh_token', newRefresh || refreshToken)
          originalRequest.headers.Authorization = `Bearer ${access_token}`
          return client(originalRequest)
        } catch {
          // Refresh failed — clear session and redirect to login
          localStorage.removeItem('cybercrime_access_token')
          localStorage.removeItem('cybercrime_refresh_token')
          localStorage.removeItem('cybercrime_user')
          localStorage.removeItem('cybercrime_session_id')
          localStorage.removeItem('cybercrime_tenant_id')
          window.location.href = '/login'
        }
      }
    }

    return Promise.reject(error)
  }
)

export default client
