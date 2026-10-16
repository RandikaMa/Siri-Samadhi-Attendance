import axios from 'axios'

const TOKEN_KEY = 'attendance_token'

const api = axios.create({
    baseURL: import.meta.env.VITE_API_URL ?? 'http://localhost:8000',
})

api.interceptors.request.use((config) => {
    const token = localStorage.getItem(TOKEN_KEY)
    if (token) {
        config.headers.Authorization = `Bearer ${token}`
    }
    return config
})

export type LoginResponse = {
    access_token: string
    token_type: string
    username: string
}

export async function login(username: string, password: string) {
    const { data } = await api.post<LoginResponse>('/api/auth/login', { username, password })
    localStorage.setItem(TOKEN_KEY, data.access_token)
    return data
}

export function logout() {
    localStorage.removeItem(TOKEN_KEY)
}

export function isAuthenticated() {
    return Boolean(localStorage.getItem(TOKEN_KEY))
}

export async function healthCheck() {
    const { data } = await api.get<{ status: string }>('/api/health')
    return data
}

export default api