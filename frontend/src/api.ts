import axios from 'axios'

const api = axios.create({
    baseURL: import.meta.env.VITE_API_URL ?? 'http://localhost:8000',
    // Browser sends the httpOnly auth cookie set by /login.
    withCredentials: true,
    timeout: 20000,
})

type UnauthorizedHandler = () => void

let unauthorizedHandler: UnauthorizedHandler | null = null

/** Register the callback that runs when the server rejects the session (401). */
export function setUnauthorizedHandler(handler: UnauthorizedHandler | null) {
    unauthorizedHandler = handler
}

api.interceptors.response.use(
    (response) => response,
    (error) => {
        if (axios.isAxiosError(error) && error.response?.status === 401) {
            const url = error.config?.url ?? ''
            // A failed login attempt is not an expired session.
            if (!url.includes('/login')) {
                unauthorizedHandler?.()
            }
        }
        return Promise.reject(error)
    },
)

export type LoginResponse = {
    access_token: string
    token_type: string
}

export type User = {
    id: number
    email: string
    role: 'admin' | 'staff'
    is_active?: boolean
}

export async function login(email: string, password: string) {
    try {
        const { data } = await api.post<LoginResponse>('/login', { email, password })
        return data
    } catch (error) {
        throw new Error(parseApiError(error, 'Login failed. Please try again.').message)
    }
}

export async function getMe(signal?: AbortSignal) {
    const { data } = await api.get<User>('/me', { signal })
    return data
}

/** Read the expiry timestamp (ms since epoch) from a JWT without verifying it. */
export function getTokenExpiry(token: string): number | null {
    try {
        const base64 = token
            .split('.')[1]
            .replace(/-/g, '+')
            .replace(/_/g, '/')
        const padded = base64.padEnd(Math.ceil(base64.length / 4) * 4, '=')
        const payload = JSON.parse(atob(padded)) as { exp?: unknown }
        return typeof payload.exp === 'number' ? payload.exp * 1000 : null
    } catch {
        return null
    }
}

export async function logout() {
    // Clears the httpOnly auth cookie and revokes the token server-side.
    try {
        await api.post('/logout')
    } catch {
        /* network errors shouldn't block local sign-out */
    }
}

export async function healthCheck() {
    const { data } = await api.get<{ status: string }>('/health')
    return data
}

// ---------------------------------------------------------------------------
// Student management
// ---------------------------------------------------------------------------

export type Student = {
    id: number
    admission_number: string
    full_name: string
    normalized_name: string
    admission_date: string
    date_of_birth: string
    address: string | null
    telephone_number: string | null
    email: string | null
    gender: string | null
    guardian_name: string | null
    guardian_contact: string | null
    additional_information: string | null
    created_at: string
    updated_at: string
}

export type StudentPayload = {
    full_name: string
    admission_date: string
    date_of_birth: string
    address?: string | null
    telephone_number?: string | null
    email?: string | null
    gender?: string | null
    guardian_name?: string | null
    guardian_contact?: string | null
    additional_information?: string | null
    confirm_duplicate?: boolean
}

export type StudentListParams = {
    search?: string
    admission_year?: number
    sort_by?: string
    sort_order?: 'asc' | 'desc'
    page?: number
    page_size?: number
}

export type StudentDuplicateMatch = {
    id: number
    admission_number: string
    full_name: string
    date_of_birth: string
    admission_date: string
    telephone_number: string | null
    email: string | null
}

export type DuplicateCheckResponse = {
    is_duplicate: boolean
    message: string | null
    matches: StudentDuplicateMatch[]
}

export type StudentListResponse = {
    items: Student[]
    total: number
    total_students: number
    page: number
    page_size: number
    pages: number
    admission_years: number[]
}

type ApiErrorDetail = {
    code?: string
    message?: string
    matches?: StudentDuplicateMatch[]
}

type ValidationIssue = {
    loc?: (string | number)[]
    field?: string
    msg?: string
    type?: string
}

type ApiErrorBody = {
    detail?: string | ApiErrorDetail | ValidationIssue[]
}

function validationMessage(issue: ValidationIssue | undefined): string | null {
    if (!issue?.msg) return null
    const field =
        issue.field ??
        issue.loc
            ?.filter((part) => !['body', 'query', 'path'].includes(String(part)))
            .map(String)
            .join('.')
    if (field && field !== 'request') {
        return `${field}: ${issue.msg}`
    }
    return issue.msg
}

export function parseApiError(
    error: unknown,
    fallback = 'Something went wrong. Please try again.',
): { message: string; code?: string; matches?: StudentDuplicateMatch[] } {
    if (axios.isAxiosError<ApiErrorBody>(error)) {
        if (!error.response) {
            if (error.code === 'ECONNABORTED') {
                return { message: 'The request timed out. Please try again.' }
            }
            return { message: 'Cannot connect to the server. Please try again.' }
        }

        const { status, data } = error.response
        const detail = data?.detail

        if (typeof detail === 'string') {
            return { message: detail }
        }

        if (Array.isArray(detail)) {
            return {
                message: validationMessage(detail[0]) ?? fallback,
                code: 'validation_error',
            }
        }

        if (detail && typeof detail === 'object') {
            return {
                message: detail.message ?? fallback,
                code: detail.code,
                matches: detail.matches,
            }
        }

        if (status === 401) {
            return { message: 'Your session has expired. Please sign in again.' }
        }
        if (status === 403) {
            return { message: 'You do not have permission to perform this action.' }
        }
        if (status === 404) {
            return { message: 'The requested record was not found.' }
        }
        if (status >= 500) {
            return { message: 'The server encountered an error. Please try again.' }
        }
    }

    if (error instanceof Error) {
        return { message: error.message }
    }

    return { message: fallback }
}

export async function listStudents(
    params: StudentListParams = {},
    signal?: AbortSignal,
) {
    const { data } = await api.get<StudentListResponse>('/api/students', {
        params,
        signal,
    })
    return data
}

export type StudentSummary = {
    total_students: number
    admitted_this_year: number
    latest_admission_number: string | null
    recent: Student[]
}

export async function getStudentSummary(year: number, signal?: AbortSignal) {
    const { data } = await api.get<StudentSummary>('/api/students/summary', {
        params: { year },
        signal,
    })
    return data
}

export async function getStudent(id: number, signal?: AbortSignal) {
    const { data } = await api.get<Student>(`/api/students/${id}`, { signal })
    return data
}

export async function createStudent(payload: StudentPayload) {
    const { data } = await api.post<Student>('/api/students', payload)
    return data
}

export async function updateStudent(id: number, payload: StudentPayload) {
    const { data } = await api.put<Student>(`/api/students/${id}`, payload)
    return data
}

export async function deleteStudent(id: number) {
    await api.delete(`/api/students/${id}`)
}

export type StudentImportRow = {
    row: number
    admission_number?: string | null
    full_name?: string | null
    message?: string | null
}

export type StudentImportResult = {
    imported: number
    failed: number
    skipped_duplicates: number
    total_rows: number
    rows: StudentImportRow[]
    errors: StudentImportRow[]
    duplicates: StudentImportRow[]
}

export async function importStudents(file: File, allowDuplicates = false) {
    const form = new FormData()
    form.append('file', file)
    form.append('allow_duplicates', String(allowDuplicates))
    const { data } = await api.post<StudentImportResult>('/api/students/import', form, {
        timeout: 60000,
    })
    return data
}

export const STUDENT_IMPORT_TEMPLATE_URL =
    `${import.meta.env.VITE_API_URL ?? 'http://localhost:8000'}/api/students/import-template`

export async function checkStudentDuplicate(
    fullName: string,
    dateOfBirth: string,
    excludeId?: number,
) {
    const { data } = await api.get<DuplicateCheckResponse>(
        '/api/students/check-duplicate',
        {
            params: {
                full_name: fullName,
                date_of_birth: dateOfBirth,
                exclude_id: excludeId,
            },
        },
    )
    return data
}

export default api