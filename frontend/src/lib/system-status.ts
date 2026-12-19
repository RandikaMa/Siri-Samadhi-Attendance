import type { SystemStatus } from '@/api'

export type StatusTone = 'success' | 'warning' | 'danger' | 'info' | 'muted'

export type SyncPresentation = {
  label: string
  detail: string
  tone: StatusTone
}

/** Human-friendly wording for non-technical office staff. */
export function getSyncPresentation(
  status: SystemStatus | null,
): SyncPresentation {
  if (!status) {
    return {
      label: 'Checking system…',
      detail: 'Reading the local server status.',
      tone: 'muted',
    }
  }

  if (status.mode === 'central') {
    return {
      label: 'Central hub',
      detail: 'This server stores the shared online data for all locations.',
      tone: 'info',
    }
  }

  if (status.mode === 'standalone' || !status.sync.enabled) {
    return {
      label: 'Local only',
      detail: 'Synchronization is not enabled. All data stays on this computer.',
      tone: 'muted',
    }
  }

  if (!status.sync.configured) {
    return {
      label: 'Sync needs setup',
      detail: 'Synchronization is enabled but not configured completely.',
      tone: 'warning',
    }
  }

  const { state } = status.sync
  if (state === 'syncing') {
    return {
      label: 'Syncing…',
      detail: 'Sending and receiving changes safely.',
      tone: 'info',
    }
  }
  if (state === 'starting') {
    return {
      label: 'Connecting…',
      detail: 'Waiting for the first synchronization check.',
      tone: 'info',
    }
  }
  if (state === 'synchronized') {
    return {
      label: 'All changes synced',
      detail:
        status.sync.pending_changes > 0
          ? `${status.sync.pending_changes} change(s) are waiting to be sent.`
          : 'This office is up to date with the central server.',
      tone: 'success',
    }
  }
  if (state === 'offline') {
    return {
      label: 'Offline — changes saved',
      detail:
        'The internet is unavailable. Your work is stored safely and will sync automatically when the connection returns.',
      tone: 'warning',
    }
  }
  if (state === 'failed') {
    return {
      label: 'Sync needs attention',
      detail:
        status.sync.last_error ??
        'Synchronization could not be completed. Local data is safe.',
      tone: 'danger',
    }
  }
  return {
    label: 'Local only',
    detail: 'Synchronization is currently disabled.',
    tone: 'muted',
  }
}

export const TONE_DOT_CLASS: Record<StatusTone, string> = {
  success: 'bg-emerald-400',
  warning: 'bg-amber-400',
  danger: 'bg-rose-400',
  info: 'bg-sky-400',
  muted: 'bg-white/35',
}

export const TONE_TEXT_CLASS: Record<StatusTone, string> = {
  success: 'text-emerald-700 dark:text-emerald-300',
  warning: 'text-amber-700 dark:text-amber-300',
  danger: 'text-rose-700 dark:text-rose-300',
  info: 'text-sky-700 dark:text-sky-300',
  muted: 'text-muted-foreground',
}

export function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

export function labelForField(field: string): string {
  const labels: Record<string, string> = {
    full_name: 'Full name',
    normalized_name: 'Normalised name',
    admission_number: 'Admission number',
    admission_date: 'Admission date',
    date_of_birth: 'Date of birth',
    telephone_number: 'Telephone number',
    address: 'Address',
    email: 'Email',
    gender: 'Gender',
    guardian_name: 'Guardian name',
    guardian_contact: 'Guardian contact',
    additional_information: 'Additional information',
    deleted_at: 'Record status',
    role: 'Role',
    is_active: 'Account status',
  }
  return labels[field] ?? field.replaceAll('_', ' ')
}

export function formatConflictValue(field: string, value: unknown): string {
  if (field === 'deleted_at') {
    return value === null || value === undefined || value === '' ? 'Active' : 'Deleted'
  }
  if (field === 'is_active') {
    return value ? 'Active' : 'Inactive'
  }
  if (value === null || value === undefined || value === '') return '—'
  return String(value)
}
