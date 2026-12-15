import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { useNavigate } from 'react-router-dom'
import {
  getMe,
  getTokenExpiry,
  login,
  logout,
  setUnauthorizedHandler,
  type User,
} from '@/api'
import { AuthContext, type AuthContextType } from './auth-context'

const EXPIRES_AT_KEY = 'auth_expires_at'

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null)
  const [loading, setLoading] = useState(true)
  const navigate = useNavigate()
  const navigateRef = useRef(navigate)
  const logoutTimer = useRef<number | null>(null)

  useEffect(() => {
    navigateRef.current = navigate
  }, [navigate])

  const clearLogoutTimer = useCallback(() => {
    if (logoutTimer.current !== null) {
      window.clearTimeout(logoutTimer.current)
      logoutTimer.current = null
    }
  }, [])

  const signOut = useCallback(() => {
    clearLogoutTimer()
    localStorage.removeItem(EXPIRES_AT_KEY)
    void logout()
    setUser(null)
    navigateRef.current('/', { replace: true })
  }, [clearLogoutTimer])

  const scheduleAutoLogout = useCallback(
    (expiresAt: number) => {
      clearLogoutTimer()
      localStorage.setItem(EXPIRES_AT_KEY, String(expiresAt))

      const delay = expiresAt - Date.now()
      if (delay <= 0) {
        signOut()
        return
      }

      logoutTimer.current = window.setTimeout(signOut, delay)
    },
    [clearLogoutTimer, signOut],
  )

  // Any 401 from the API means the session is gone: drop the user and redirect.
  useEffect(() => {
    setUnauthorizedHandler(signOut)
    return () => setUnauthorizedHandler(null)
  }, [signOut])

  // Keep tabs in sync: a login/logout in one tab updates the others.
  useEffect(() => {
    let cancelled = false

    function onStorage(event: StorageEvent) {
      if (event.key !== EXPIRES_AT_KEY) return

      if (!event.newValue) {
        signOut()
        return
      }

      const expiresAt = Number(event.newValue)
      if (!Number.isFinite(expiresAt) || expiresAt <= 0) return

      scheduleAutoLogout(expiresAt)
      if (expiresAt <= Date.now()) return

      // The httpOnly cookie is shared across tabs, so refresh the user state
      // in this tab as well after another tab signs in.
      getMe()
        .then((data) => {
          if (!cancelled) setUser(data)
        })
        .catch(() => {
          /* 401 is handled by the interceptor */
        })
    }

    window.addEventListener('storage', onStorage)
    return () => {
      cancelled = true
      window.removeEventListener('storage', onStorage)
    }
  }, [scheduleAutoLogout, signOut])

  useEffect(() => {
    let cancelled = false
    const controller = new AbortController()

    // Resume the expiry timer after a page reload.
    const storedExpiry = Number(localStorage.getItem(EXPIRES_AT_KEY))
    if (Number.isFinite(storedExpiry) && storedExpiry > Date.now()) {
      scheduleAutoLogout(storedExpiry)
    } else if (storedExpiry) {
      localStorage.removeItem(EXPIRES_AT_KEY)
    }

    async function validateToken() {
      try {
        const data = await getMe(controller.signal)
        if (!cancelled) setUser(data)
      } catch {
        // A 401 is handled by the interceptor; network errors just leave the
        // user unauthenticated instead of clearing a possibly valid session.
        if (!cancelled) setUser(null)
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    // The auth cookie is httpOnly, so always validate with the server.
    validateToken()

    return () => {
      cancelled = true
      controller.abort()
      clearLogoutTimer()
    }
  }, [clearLogoutTimer, scheduleAutoLogout])

  async function handleLogin(email: string, password: string) {
    const { access_token } = await login(email, password)
    let data: User
    try {
      data = await getMe()
    } catch (error) {
      // Do not leave a valid auth cookie behind if session bootstrap fails.
      localStorage.removeItem(EXPIRES_AT_KEY)
      void logout()
      setUser(null)
      throw error
    }

    setUser(data)

    const expiresAt = getTokenExpiry(access_token)
    if (expiresAt !== null) {
      scheduleAutoLogout(expiresAt)
    }

    navigate('/dashboard', { replace: true })
  }

  const value: AuthContextType = {
    user,
    loading,
    isAuthenticated: !!user,
    login: handleLogin,
    logout: signOut,
  }

  return (
    <AuthContext.Provider value={value}>
      {children}
    </AuthContext.Provider>
  )
}
