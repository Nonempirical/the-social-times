import { locale, t, tServer } from './i18n.js'

// Tiny API client. The participant code is the only "credential" (study prototype, no real auth).
export const getCode = () => localStorage.getItem('st_code') || ''
export const setCode = (c) => (c ? localStorage.setItem('st_code', c) : localStorage.removeItem('st_code'))

export async function api(path, { method = 'GET', body } = {}) {
  const res = await fetch(`/api${path}`, {
    method,
    headers: { 'Content-Type': 'application/json', 'X-Participant': getCode() },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  })
  if (res.status === 401) {
    setCode('')
    window.location.href = '/login'
    throw new Error(t('Please log in again'))
  }
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(tServer(typeof data.detail === 'string' ? data.detail : 'Something went wrong'))
  return data
}

export const withCode = (url) => `${url}${url.includes('?') ? '&' : '?'}p=${encodeURIComponent(getCode())}`

export const fmtDate = (iso) =>
  iso ? new Date(iso).toLocaleDateString(locale(), { day: 'numeric', month: 'short', year: 'numeric' }) : '–'

export const INTERVALS = { day: 'daily', week: 'weekly', month: 'monthly' }
