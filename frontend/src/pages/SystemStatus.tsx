import { useCallback, useEffect, useState, type FormEvent } from "react"
import {
  AlertTriangle,
  CheckCircle2,
  Cloud,
  Copy,
  DatabaseBackup,
  Download,
  HardDrive,
  Loader2,
  RefreshCw,
  RotateCcw,
  ShieldAlert,
  WifiOff,
} from "lucide-react"

import { DashboardLayout } from "@/components/DashboardLayout"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogMedia,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Skeleton } from "@/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { useToast } from "@/components/ui/toast"
import { useAuth } from "@/context/auth-context"
import { useSystemStatus } from "@/hooks/use-system-status"
import {
  createBackup,
  createSyncSite,
  downloadBackup,
  getSystemStatus,
  listBackups,
  listSyncConflicts,
  listSyncSites,
  parseApiError,
  resolveSyncConflict,
  restoreBackup,
  runSyncNow,
  setSyncSiteActive,
  type BackupItem,
  type CreatedSyncSite,
  type SyncConflict,
  type SyncSite,
} from "@/api"
import { formatDateTime } from "@/lib/format"
import {
  formatBytes,
  formatConflictValue,
  getSyncPresentation,
  labelForField,
  TONE_DOT_CLASS,
  type StatusTone,
} from "@/lib/system-status"

const TONE_BADGE_CLASS: Record<StatusTone, string> = {
  success:
    "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950 dark:text-emerald-300",
  warning:
    "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950 dark:text-amber-300",
  danger:
    "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950 dark:text-rose-300",
  info: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950 dark:text-sky-300",
  muted: "border-border bg-muted text-muted-foreground",
}

function conflictFieldValue(conflict: SyncConflict, side: "local" | "remote", field: string) {
  const operation =
    side === "local" ? conflict.local_operation : conflict.remote_operation
  const payload =
    side === "local" ? conflict.local_payload : conflict.remote_payload
  if (field === "deleted_at" && operation === "delete") return "Deleted"
  return formatConflictValue(field, payload[field])
}

function conflictFields(conflict: SyncConflict): string[] {
  const fields = new Set<string>([
    ...conflict.local_changed_fields,
    ...conflict.remote_changed_fields,
  ])
  if (fields.size === 0) {
    fields.add("full_name")
  }
  return Array.from(fields)
}

function entityTitle(conflict: SyncConflict): string {
  const payload = conflict.local_payload ?? conflict.remote_payload ?? {}
  if (conflict.entity_type === "student") {
    const name = payload.full_name
    const admission = payload.admission_number
    if (typeof name === "string" && name.trim()) {
      return typeof admission === "string"
        ? `${name} (${admission})`
        : name
    }
    return "Student record"
  }
  if (conflict.entity_type === "user") {
    const email = payload.email
    return typeof email === "string" && email ? `User ${email}` : "User account"
  }
  return `${conflict.entity_type} record`
}

function operationLabel(operation: string) {
  if (operation === "create") return "Created"
  if (operation === "delete") return "Deleted"
  return "Edited"
}

export default function SystemStatus() {
  const { user } = useAuth()
  const { toast } = useToast()
  const isAdmin = user?.role === "admin"
  const { status, error: statusError, loading, refresh } = useSystemStatus(10000)

  const [conflicts, setConflicts] = useState<SyncConflict[]>([])
  const [conflictsLoading, setConflictsLoading] = useState(false)
  const [conflictsError, setConflictsError] = useState("")
  const [backups, setBackups] = useState<BackupItem[]>([])
  const [backupsLoading, setBackupsLoading] = useState(false)
  const [backupsError, setBackupsError] = useState("")
  const [busy, setBusy] = useState<string | null>(null)
  const [resolving, setResolving] = useState<{
    conflict: SyncConflict
    resolution: "local" | "remote"
  } | null>(null)
  const [restoring, setRestoring] = useState<BackupItem | null>(null)
  const [sites, setSites] = useState<SyncSite[]>([])
  const [sitesLoading, setSitesLoading] = useState(false)
  const [sitesError, setSitesError] = useState("")
  const [newSiteId, setNewSiteId] = useState("")
  const [newSiteName, setNewSiteName] = useState("")
  const [createdSite, setCreatedSite] = useState<CreatedSyncSite | null>(null)
  const isCentral = status?.mode === "central"

  const loadConflicts = useCallback(async () => {
    if (!isAdmin) return
    setConflictsLoading(true)
    setConflictsError("")
    try {
      setConflicts(await listSyncConflicts())
    } catch (err: unknown) {
      setConflictsError(parseApiError(err, "Unable to load conflicts.").message)
    } finally {
      setConflictsLoading(false)
    }
  }, [isAdmin])

  const loadBackups = useCallback(async () => {
    if (!isAdmin) return
    setBackupsLoading(true)
    setBackupsError("")
    try {
      const data = await listBackups()
      setBackups(data.items)
    } catch (err: unknown) {
      setBackupsError(parseApiError(err, "Unable to load backups.").message)
    } finally {
      setBackupsLoading(false)
    }
  }, [isAdmin])

  const loadSites = useCallback(async () => {
    if (!isAdmin || !isCentral) return
    setSitesLoading(true)
    setSitesError("")
    try {
      setSites(await listSyncSites())
    } catch (err: unknown) {
      setSitesError(parseApiError(err, "Unable to load sites.").message)
    } finally {
      setSitesLoading(false)
    }
  }, [isAdmin, isCentral])

  useEffect(() => {
    void loadConflicts()
    void loadBackups()
  }, [loadConflicts, loadBackups])

  useEffect(() => {
    void loadSites()
  }, [loadSites])

  const refreshAll = useCallback(async () => {
    await Promise.all([refresh(), loadConflicts(), loadBackups(), loadSites()])
    try {
      // Keep the local snapshot fresh if the hook update is asynchronous.
      await getSystemStatus()
    } catch {
      // The hook already surfaces connection errors.
    }
  }, [refresh, loadConflicts, loadBackups, loadSites])

  async function handleCreateSite(event: FormEvent) {
    event.preventDefault()
    setBusy("site-create")
    try {
      const site = await createSyncSite(newSiteId.trim(), newSiteName.trim())
      setCreatedSite(site)
      setNewSiteId("")
      setNewSiteName("")
      toast({
        title: "Office location added",
        description: `Site ${site.site_id} can now synchronize. Copy its token now.`,
        variant: "success",
      })
      await loadSites()
    } catch (err: unknown) {
      toast({
        title: "Could not add office location",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleToggleSite(site: SyncSite) {
    setBusy(`site-toggle-${site.site_id}`)
    try {
      await setSyncSiteActive(site.site_id, !site.is_active)
      toast({
        title: site.is_active ? "Office location disabled" : "Office location enabled",
        description: site.name,
        variant: "success",
      })
      await loadSites()
    } catch (err: unknown) {
      toast({
        title: "Could not update office location",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleCopyToken() {
    if (!createdSite) return
    try {
      await navigator.clipboard.writeText(createdSite.token)
      toast({ title: "Site token copied", variant: "success" })
    } catch {
      toast({
        title: "Could not copy automatically",
        description: "Select the token and copy it manually.",
        variant: "info",
      })
    }
  }

  async function handleSyncNow() {
    setBusy("sync")
    try {
      await runSyncNow()
      toast({
        title: "Synchronization requested",
        description:
          "The office server is checking for changes. This page updates shortly.",
        variant: "info",
      })
      // Give the worker a moment to finish before refreshing.
      window.setTimeout(() => {
        void refresh()
      }, 1500)
    } catch (err: unknown) {
      toast({
        title: "Could not start synchronization",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleConfirmResolve() {
    if (!resolving) return
    const { conflict, resolution } = resolving
    setBusy(`conflict-${conflict.id}`)
    try {
      await resolveSyncConflict(conflict.id, resolution)
      toast({
        title: "Conflict resolved",
        description:
          resolution === "local"
            ? "This computer's version will be sent to the central server."
            : "The central server's version has been applied to this computer.",
        variant: "success",
      })
      setResolving(null)
      await refreshAll()
    } catch (err: unknown) {
      toast({
        title: "Could not resolve conflict",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleCreateBackup() {
    setBusy("backup-create")
    try {
      const item = await createBackup()
      toast({
        title: "Backup created",
        description: item.name,
        variant: "success",
      })
      await refreshAll()
    } catch (err: unknown) {
      toast({
        title: "Backup failed",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleDownloadBackup(item: BackupItem) {
    setBusy(`backup-download-${item.name}`)
    try {
      await downloadBackup(item.name)
    } catch (err: unknown) {
      toast({
        title: "Download failed",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  async function handleConfirmRestore() {
    if (!restoring) return
    const item = restoring
    setBusy(`backup-restore-${item.name}`)
    try {
      await restoreBackup(item.name)
      toast({
        title: "Backup restored",
        description:
          "The selected backup is now the active data. A safety backup of the previous data was created first.",
        variant: "success",
      })
      setRestoring(null)
      await refreshAll()
    } catch (err: unknown) {
      toast({
        title: "Restore failed",
        description: parseApiError(err, "Please try again.").message,
        variant: "error",
      })
    } finally {
      setBusy(null)
    }
  }

  const presentation = getSyncPresentation(status)
  const openConflicts = conflicts.filter((item) => item.status === "open")
  const sync = status?.sync

  return (
    <DashboardLayout
      title="System & Sync"
      description="Connection, synchronization and backup health for this office computer."
      actions={
        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => void refreshAll()}
            disabled={loading}
          >
            <RefreshCw className={loading ? "animate-spin" : undefined} />
            Refresh
          </Button>
          {isAdmin && sync?.enabled && (
            <Button
              size="sm"
              onClick={() => void handleSyncNow()}
              disabled={busy === "sync" || sync.state === "syncing"}
            >
              {busy === "sync" || sync.state === "syncing" ? (
                <Loader2 className="animate-spin" />
              ) : (
                <Cloud />
              )}
              Sync now
            </Button>
          )}
        </div>
      }
    >
      <div className="space-y-6">
        {statusError && (
          <Alert variant="destructive">
            <WifiOff />
            <AlertTitle>Cannot reach the local office server</AlertTitle>
            <AlertDescription>
              {statusError}. Check that this computer is connected to the school
              network and the office server is running.
            </AlertDescription>
          </Alert>
        )}

        {status && sync && (
          <Card className="overflow-visible">
            <CardContent className="flex flex-col gap-4 p-5 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-4">
                <span
                  className={`mt-1.5 inline-flex size-3 shrink-0 rounded-full ${TONE_DOT_CLASS[presentation.tone]}`}
                  aria-hidden
                />
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="text-base font-semibold text-foreground">
                      {presentation.label}
                    </p>
                    <Badge
                      variant="outline"
                      className={TONE_BADGE_CLASS[presentation.tone]}
                    >
                      {status.mode === "office"
                        ? "Office server"
                        : status.mode === "central"
                          ? "Central hub"
                          : "Standalone"}
                    </Badge>
                    {sync.open_conflicts > 0 && (
                      <Badge variant="destructive">
                        {sync.open_conflicts} conflict
                        {sync.open_conflicts === 1 ? "" : "s"} to review
                      </Badge>
                    )}
                  </div>
                  <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
                    {presentation.detail}
                  </p>
                  {status.mode === "office" && sync.last_error && (
                    <p className="mt-2 max-w-2xl text-xs text-muted-foreground">
                      Last message: {sync.last_error}
                    </p>
                  )}
                </div>
              </div>
              <div className="grid shrink-0 grid-cols-2 gap-3 text-sm sm:grid-cols-4">
                <div className="rounded-lg bg-muted/50 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">
                    Pending
                  </p>
                  <p className="font-semibold text-foreground">
                    {sync.pending_changes}
                  </p>
                </div>
                <div className="rounded-lg bg-muted/50 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">
                    Failed
                  </p>
                  <p className="font-semibold text-foreground">
                    {sync.failed_changes}
                  </p>
                </div>
                <div className="rounded-lg bg-muted/50 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">
                    Conflicts
                  </p>
                  <p className="font-semibold text-foreground">
                    {sync.open_conflicts}
                  </p>
                </div>
                <div className="rounded-lg bg-muted/50 px-3 py-2">
                  <p className="text-[11px] uppercase tracking-wide text-muted-foreground">
                    Backups
                  </p>
                  <p className="font-semibold text-foreground">
                    {status.backup.count}
                  </p>
                </div>
              </div>
            </CardContent>
          </Card>
        )}

        <div className="grid gap-4 lg:grid-cols-3">
          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <Cloud className="size-4 text-muted-foreground" />
                Synchronization
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {!status ? (
                <Skeleton className="h-16 w-full" />
              ) : (
                <>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Server mode</span>
                    <span className="font-medium capitalize">{status.mode}</span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Last successful sync</span>
                    <span className="text-right font-medium">
                      {formatDateTime(sync?.last_success_at)}
                    </span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Last attempt</span>
                    <span className="text-right font-medium">
                      {formatDateTime(sync?.last_attempt_at)}
                    </span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Local server time</span>
                    <span className="text-right font-medium">
                      {formatDateTime(status.server_time)}
                    </span>
                  </div>
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <DatabaseBackup className="size-4 text-muted-foreground" />
                Automatic backups
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {!status ? (
                <Skeleton className="h-16 w-full" />
              ) : (
                <>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Last backup</span>
                    <span className="text-right font-medium">
                      {formatDateTime(status.backup.last_backup_at)}
                    </span>
                  </div>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Latest file</span>
                    <span className="max-w-[60%] truncate text-right font-medium">
                      {status.backup.last_backup_file ?? "—"}
                    </span>
                  </div>
                  {status.backup.last_error ? (
                    <p className="rounded-md bg-destructive/10 p-2 text-xs text-destructive">
                      {status.backup.last_error}
                    </p>
                  ) : (
                    <p className="text-xs text-muted-foreground">
                      Backups run automatically in the background. Restore never
                      replaces good data with an unverified file.
                    </p>
                  )}
                </>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-sm">
                <HardDrive className="size-4 text-muted-foreground" />
                Application version
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              {!status ? (
                <Skeleton className="h-16 w-full" />
              ) : (
                <>
                  <div className="flex justify-between gap-3">
                    <span className="text-muted-foreground">Installed version</span>
                    <span className="font-semibold">{status.version}</span>
                  </div>
                  <p className="text-xs text-muted-foreground">
                    To update, run the new installer on the office server (and on
                    each office computer for the desktop app). Your data and
                    settings are kept. Ask your administrator before updating
                    during school hours.
                  </p>
                </>
              )}
            </CardContent>
          </Card>
        </div>

        {isAdmin ? (
          <>
            {isCentral && (
              <Card>
                <CardHeader>
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <CardTitle className="flex items-center gap-2 text-base">
                        <Cloud className="size-4 text-muted-foreground" />
                        Office locations
                      </CardTitle>
                      <CardDescription>
                        Register each office server here, then enter its site ID,
                        token and this server&apos;s HTTPS address in the office
                        server installer. Disabled locations keep their local data
                        but cannot synchronize.
                      </CardDescription>
                    </div>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void loadSites()}
                      disabled={sitesLoading}
                    >
                      <RefreshCw
                        className={sitesLoading ? "animate-spin" : undefined}
                      />
                      Reload
                    </Button>
                  </div>
                </CardHeader>
                <CardContent className="space-y-4">
                  {sitesError && (
                    <Alert variant="destructive">
                      <AlertTriangle />
                      <AlertTitle>Could not load office locations</AlertTitle>
                      <AlertDescription>{sitesError}</AlertDescription>
                    </Alert>
                  )}
                  {createdSite && (
                    <Alert className="border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-200">
                      <ShieldAlert />
                      <AlertTitle>Copy this site token now — it is shown only once</AlertTitle>
                      <AlertDescription className="space-y-2 text-amber-900 dark:text-amber-200">
                        <p>
                          Site ID: <code>{createdSite.site_id}</code>
                        </p>
                        <div className="flex flex-wrap items-center gap-2">
                          <code className="max-w-full break-all rounded bg-white/70 px-2 py-1 text-xs dark:bg-black/30">
                            {createdSite.token}
                          </code>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => void handleCopyToken()}
                          >
                            <Copy />
                            Copy
                          </Button>
                        </div>
                        <p className="text-xs">
                          Enter this token and the site ID in the office server
                          installer together with this server&apos;s HTTPS address.
                        </p>
                      </AlertDescription>
                    </Alert>
                  )}
                  <form
                    onSubmit={(event) => void handleCreateSite(event)}
                    className="grid gap-3 rounded-xl border border-border p-4 sm:grid-cols-[1fr_1.4fr_auto] sm:items-end"
                  >
                    <div className="space-y-1.5">
                      <Label htmlFor="new-site-id">Site ID</Label>
                      <Input
                        id="new-site-id"
                        value={newSiteId}
                        onChange={(event) => setNewSiteId(event.target.value)}
                        placeholder="kandy"
                        autoComplete="off"
                        required
                      />
                    </div>
                    <div className="space-y-1.5">
                      <Label htmlFor="new-site-name">Location name</Label>
                      <Input
                        id="new-site-name"
                        value={newSiteName}
                        onChange={(event) => setNewSiteName(event.target.value)}
                        placeholder="Kandy Office"
                        autoComplete="off"
                        required
                      />
                    </div>
                    <Button
                      type="submit"
                      disabled={busy === "site-create"}
                    >
                      {busy === "site-create" && (
                        <Loader2 className="animate-spin" />
                      )}
                      Add location
                    </Button>
                    <p className="text-xs text-muted-foreground sm:col-span-3">
                      Site ID: 2–63 characters using lowercase letters, digits,
                      hyphens or underscores.
                    </p>
                  </form>
                  {sites.length === 0 ? (
                    <div className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                      No office locations registered yet.
                    </div>
                  ) : (
                    <Table>
                      <TableHeader>
                        <TableRow>
                          <TableHead>Site</TableHead>
                          <TableHead>Status</TableHead>
                          <TableHead>Last contact</TableHead>
                          <TableHead className="text-right">Actions</TableHead>
                        </TableRow>
                      </TableHeader>
                      <TableBody>
                        {sites.map((site) => (
                          <TableRow key={site.site_id}>
                            <TableCell>
                              <p className="font-medium">{site.name}</p>
                              <p className="text-xs text-muted-foreground">
                                {site.site_id}
                              </p>
                            </TableCell>
                            <TableCell>
                              <Badge
                                variant="outline"
                                className={
                                  site.is_active
                                    ? TONE_BADGE_CLASS.success
                                    : TONE_BADGE_CLASS.muted
                                }
                              >
                                {site.is_active ? "Active" : "Disabled"}
                              </Badge>
                            </TableCell>
                            <TableCell>
                              {formatDateTime(site.last_seen_at)}
                            </TableCell>
                            <TableCell>
                              <div className="flex justify-end">
                                <Button
                                  size="sm"
                                  variant="outline"
                                  onClick={() => void handleToggleSite(site)}
                                  disabled={
                                    busy === `site-toggle-${site.site_id}`
                                  }
                                >
                                  {site.is_active ? "Disable" : "Enable"}
                                </Button>
                              </div>
                            </TableCell>
                          </TableRow>
                        ))}
                      </TableBody>
                    </Table>
                  )}
                </CardContent>
              </Card>
            )}
            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <ShieldAlert className="size-4 text-muted-foreground" />
                      Conflicts requiring review
                    </CardTitle>
                    <CardDescription>
                      These records were edited in two places at the same time.
                      Nothing is overwritten until you choose which version to
                      keep.
                    </CardDescription>
                  </div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() => void loadConflicts()}
                    disabled={conflictsLoading}
                  >
                    <RefreshCw
                      className={conflictsLoading ? "animate-spin" : undefined}
                    />
                    Reload
                  </Button>
                </div>
              </CardHeader>
              <CardContent>
                {conflictsError && (
                  <Alert variant="destructive" className="mb-4">
                    <AlertTriangle />
                    <AlertTitle>Could not load conflicts</AlertTitle>
                    <AlertDescription>{conflictsError}</AlertDescription>
                  </Alert>
                )}
                {conflictsLoading && openConflicts.length === 0 ? (
                  <Skeleton className="h-20 w-full" />
                ) : openConflicts.length === 0 ? (
                  <div className="flex items-center gap-2 rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                    <CheckCircle2 className="size-4 text-emerald-600" />
                    No open conflicts. Everything is in sync.
                  </div>
                ) : (
                  <div className="space-y-4">
                    {openConflicts.map((conflict) => {
                      const fields = conflictFields(conflict)
                      return (
                        <div
                          key={conflict.id}
                          className="rounded-xl border border-border p-4"
                        >
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div>
                              <p className="font-semibold text-foreground">
                                {entityTitle(conflict)}
                              </p>
                              <p className="mt-0.5 text-xs text-muted-foreground">
                                Opened {formatDateTime(conflict.created_at)} ·{" "}
                                {conflict.entity_type} · base version{" "}
                                {conflict.base_version}
                              </p>
                            </div>
                            <div className="flex flex-wrap gap-2">
                              <Button
                                size="sm"
                                variant="outline"
                                onClick={() =>
                                  setResolving({
                                    conflict,
                                    resolution: "remote",
                                  })
                                }
                                disabled={busy === `conflict-${conflict.id}`}
                              >
                                Use central version
                              </Button>
                              <Button
                                size="sm"
                                onClick={() =>
                                  setResolving({
                                    conflict,
                                    resolution: "local",
                                  })
                                }
                                disabled={busy === `conflict-${conflict.id}`}
                              >
                                Keep this computer&apos;s version
                              </Button>
                            </div>
                          </div>
                          <div className="mt-4 overflow-x-auto">
                            <Table>
                              <TableHeader>
                                <TableRow>
                                  <TableHead className="w-44">Field</TableHead>
                                  <TableHead>
                                    This computer (
                                    {operationLabel(conflict.local_operation)})
                                  </TableHead>
                                  <TableHead>
                                    Central server (
                                    {operationLabel(conflict.remote_operation)})
                                  </TableHead>
                                </TableRow>
                              </TableHeader>
                              <TableBody>
                                {fields.map((field) => (
                                  <TableRow key={field}>
                                    <TableCell className="font-medium">
                                      {labelForField(field)}
                                    </TableCell>
                                    <TableCell className="break-words">
                                      {conflictFieldValue(conflict, "local", field)}
                                    </TableCell>
                                    <TableCell className="break-words">
                                      {conflictFieldValue(conflict, "remote", field)}
                                    </TableCell>
                                  </TableRow>
                                ))}
                              </TableBody>
                            </Table>
                          </div>
                        </div>
                      )
                    })}
                  </div>
                )}
              </CardContent>
            </Card>

            <Card>
              <CardHeader>
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <CardTitle className="flex items-center gap-2 text-base">
                      <DatabaseBackup className="size-4 text-muted-foreground" />
                      Backups
                    </CardTitle>
                    <CardDescription>
                      Snapshots of this server&apos;s database. Keep the automatic
                      schedule running and download a copy for off-site storage
                      regularly.
                    </CardDescription>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void loadBackups()}
                      disabled={backupsLoading}
                    >
                      <RefreshCw
                        className={backupsLoading ? "animate-spin" : undefined}
                      />
                      Reload
                    </Button>
                    <Button
                      size="sm"
                      onClick={() => void handleCreateBackup()}
                      disabled={busy === "backup-create"}
                    >
                      {busy === "backup-create" ? (
                        <Loader2 className="animate-spin" />
                      ) : (
                        <DatabaseBackup />
                      )}
                      Back up now
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent>
                {backupsError && (
                  <Alert variant="destructive" className="mb-4">
                    <AlertTriangle />
                    <AlertTitle>Could not load backups</AlertTitle>
                    <AlertDescription>{backupsError}</AlertDescription>
                  </Alert>
                )}
                {backupsLoading && backups.length === 0 ? (
                  <Skeleton className="h-24 w-full" />
                ) : backups.length === 0 ? (
                  <div className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
                    No backups yet. Use &ldquo;Back up now&rdquo; to create the first
                    one.
                  </div>
                ) : (
                  <Table>
                    <TableHeader>
                      <TableRow>
                        <TableHead>File</TableHead>
                        <TableHead>Created</TableHead>
                        <TableHead>Size</TableHead>
                        <TableHead className="text-right">Actions</TableHead>
                      </TableRow>
                    </TableHeader>
                    <TableBody>
                      {backups.map((item) => (
                        <TableRow key={item.name}>
                          <TableCell className="font-medium break-all">
                            {item.name}
                          </TableCell>
                          <TableCell>{formatDateTime(item.created_at)}</TableCell>
                          <TableCell>{formatBytes(item.size_bytes)}</TableCell>
                          <TableCell>
                            <div className="flex justify-end gap-2">
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => void handleDownloadBackup(item)}
                                disabled={busy === `backup-download-${item.name}`}
                              >
                                <Download />
                                Download
                              </Button>
                              <Button
                                variant="outline"
                                size="sm"
                                onClick={() => setRestoring(item)}
                                disabled={busy === `backup-restore-${item.name}`}
                              >
                                <RotateCcw />
                                Restore
                              </Button>
                            </div>
                          </TableCell>
                        </TableRow>
                      ))}
                    </TableBody>
                  </Table>
                )}
              </CardContent>
            </Card>
          </>
        ) : (
          <Alert>
            <ShieldAlert />
            <AlertTitle>Administrator access required</AlertTitle>
            <AlertDescription>
              You can see the connection status, but only an administrator can run
              synchronization, resolve conflicts or manage backups. If you see a
              conflict or backup warning, please contact your administrator.
            </AlertDescription>
          </Alert>
        )}
      </div>

      <AlertDialog
        open={resolving !== null}
        onOpenChange={(open) => {
          if (!open) setResolving(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogMedia>
              <ShieldAlert />
            </AlertDialogMedia>
            <AlertDialogTitle>Resolve this conflict?</AlertDialogTitle>
            <AlertDialogDescription>
              {resolving &&
                (resolving.resolution === "local"
                  ? `The version currently on this computer for ${entityTitle(
                      resolving.conflict,
                    )} will be kept and sent to the central server. The other version is replaced.`
                  : `The version currently on the central server for ${entityTitle(
                      resolving.conflict,
                    )} will replace the data on this computer.`)}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => void handleConfirmResolve()}
              disabled={busy !== null}
            >
              {busy?.startsWith("conflict-") && (
                <Loader2 className="animate-spin" />
              )}
              Confirm choice
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={restoring !== null}
        onOpenChange={(open) => {
          if (!open) setRestoring(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogMedia>
              <RotateCcw />
            </AlertDialogMedia>
            <AlertDialogTitle>Restore this backup?</AlertDialogTitle>
            <AlertDialogDescription>
              The database will be replaced with{" "}
              {restoring?.name ?? "the selected backup"}. Any changes made after
              that backup was taken will no longer appear in the active data. A
              safety backup of the current data is created first. If you are
              unsure, download a copy of the latest backup before restoring.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => void handleConfirmRestore()}
              disabled={busy !== null}
            >
              {busy?.startsWith("backup-restore-") && (
                <Loader2 className="animate-spin" />
              )}
              Restore backup
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </DashboardLayout>
  )
}
